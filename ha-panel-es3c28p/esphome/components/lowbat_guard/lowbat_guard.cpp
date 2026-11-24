// Сон панелі при розрядженому акумуляторі — залізо плати ES3C28P (власник 15.11.2026; правила — lowbat_logic.h).
//
// Взято з ПОТУЖНОГО РАДІО (та сама плата; source/yoRadio/src/extras/yoExtras.cpp: _powerOff, earlyBoot): сенсор FT6336
// будить дотиком (його INT на GPIO17 — вивід RTC — у нулі, поки палець на екрані; режим опитування 0xA4=0, сам у
// ощадливий режим через 1 с — 0x86=1, 0x87=1), виводи, що мусять тримати рівень уві сні, фіксуються (gpio_hold): підсилювач
// вимкнено, підсвітка й світлодіод у нулі, лінії звуку в нулі; кодек ES8311 знеструмлюється (es8311_suspend).
// Нове тут: пробудження раз на хвилину для виміру й значок на дотик без решти прошивки — матрицю ILI9341 будимо й
// ініціалізуємо самі (та сама послідовність, що в mipi_spi), малюємо прямокутники ICON і світимо підсвіткою 20 % (за
// шкалою панелі: світло backlight має гаму 2,8 — шпаруватість 0,2^2,8).
#include "lowbat_guard.h"
#ifdef USE_ESP32
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <driver/gpio.h>
#include <driver/ledc.h>
#include <driver/rtc_io.h>
#include <driver/spi_master.h>
#include <esp_adc/adc_cali.h>
#include <esp_adc/adc_cali_scheme.h>
#include <esp_adc/adc_oneshot.h>
#include <esp_heap_caps.h>
#include <esp_ota_ops.h>
#include <esp_rom_gpio.h>
#include <esp_rom_sys.h>
#include <esp_sleep.h>
#include <esp_system.h>
#include <esp_timer.h>
#include "soc/ledc_struct.h"
#include "soc/rtc_cntl_reg.h"
#include "ulp.h"
#include "ulp_adc.h"
#include "ulp_common.h"
#include <esp_task_wdt.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <nvs.h>
#include <sys/time.h>
#include "esphome/core/application.h"
#include "esphome/core/log.h"

namespace esphome::lowbat_guard {

static const char *const TAG = "lowbat";

// переживає глибокий сон І програмний перезапуск (16.11: RTC_DATA_ATTR після esp_restart завантажувач переписує
// початковим значенням — звіт і позначка «після анімації» губились; перевірка 10:27). Після подачі живлення —
// сміття: early_boot чистить, а все читається лише з MAGIC
RTC_NOINIT_ATTR static lowbat::Rtc g_rtc;
// 16.11 (власник: «после прошивки и перезапуска не определяет подключённую зарядку»): чи було живлення ззовні перед
// програмним перезапуском (оновлення прошивки, перезапуск з HA). Зарядку видно лише зі стрибка напруги чи ходу за 5 хв
// (panel_battery.h) — після перезапуску на вже підключеній зарядці стрибка немає, і хвилин п'ять панель вважала, що
// живлення немає. Пишеться кожні 4 с (пам'ять RTC, не флеш), читається на старті.
struct PwrMemo {
  uint32_t magic;
  uint16_t mv;
  uint8_t power, full;
};
static constexpr uint32_t PWR_MAGIC = 0x50575231u;   // «PWR1»
RTC_NOINIT_ATTR static PwrMemo g_pwr;
static PwrMemo g_pwr_boot{};   // що лишилось від попереднього запуску (лише після програмного перезапуску)
static std::string g_report;
static bool g_woke_charge = false;
static bool g_seen_above = false;   // у роботі було вище порога (lowbat::Run::above; для журналу)
static bool g_after_anim = false;   // цей запуск — продовження пробудження після анімації зарядки (чистий перезапуск)
static int g_boot_mv = -1;
static esp_reset_reason_t g_rr = ESP_RST_UNKNOWN;
static int8_t g_enabled = -1;

// Виводи плати (ha-panel.yaml; ПОТУЖНЕ РАДІО myoptions.h)
static constexpr gpio_num_t P_INT = GPIO_NUM_17, P_BL = GPIO_NUM_45, P_AMP = GPIO_NUM_1, P_LED = GPIO_NUM_42,
                            P_TSRST = GPIO_NUM_18, P_CS = GPIO_NUM_10, P_DC = GPIO_NUM_46, P_CLK = GPIO_NUM_12,
                            P_MOSI = GPIO_NUM_11, P_SDA = GPIO_NUM_16, P_SCL = GPIO_NUM_15;
struct Hold {
  gpio_num_t pin;
  uint8_t level;
};
// уві сні: підсилювач вимкнено (високий), підсвітка 0, сенсор не в скиданні, світлодіод 0, екран не вибрано (CS високий —
// шум на лініях не стане командою), лінії звуку MCLK/BCLK/LRCK/DOUT у нулі (DIN — вхід, веде кодек)
static const Hold HOLDS[] = {{P_AMP, 1}, {P_BL, 0}, {P_TSRST, 1}, {P_LED, 0}, {P_CS, 1},
                             {GPIO_NUM_4, 0}, {GPIO_NUM_5, 0}, {GPIO_NUM_7, 0}, {GPIO_NUM_8, 0}};

static void feed() {
  if (esp_task_wdt_status(nullptr) == ESP_OK) esp_task_wdt_reset();
}

// ---------------------------------------------------------------- вимикач (свій запис NVS)
bool enabled() {
  if (g_enabled < 0) {
    uint8_t v = 1;
    nvs_handle_t h;
    if (nvs_open("lowbat", NVS_READONLY, &h) == ESP_OK) {
      nvs_get_u8(h, "on", &v);
      nvs_close(h);
    }
    g_enabled = v ? 1 : 0;
  }
  return g_enabled != 0;
}
void set_enabled(bool on) {
  if (enabled() == on) return;
  g_enabled = on ? 1 : 0;
  nvs_handle_t h;
  if (nvs_open("lowbat", NVS_READWRITE, &h) == ESP_OK) {
    nvs_set_u8(h, "on", on ? 1 : 0);
    nvs_commit(h);
    nvs_close(h);
  }
  ESP_LOGI(TAG, "сон при розряді: %s", on ? "увімкнено" : "вимкнено");
}
const std::string &report() { return g_report; }
bool woke_on_charge() { return g_woke_charge; }
void seen_above() { g_seen_above = true; }
void remember_power(bool power, bool full, uint16_t mv) {
  g_pwr.mv = mv;
  g_pwr.power = power;
  g_pwr.full = full;
  g_pwr.magic = PWR_MAGIC;
}
bool power_before_restart(uint16_t &mv, bool &full) {
  if (g_pwr_boot.magic != PWR_MAGIC || !g_pwr_boot.power) return false;
  mv = g_pwr_boot.mv;
  full = g_pwr_boot.full;
  return true;
}
int boot_mv() { return g_boot_mv; }
const char *boot_reason() {
  if (g_after_anim) return "увімкнулась на зарядці (після анімації)";
  switch (g_rr) {
    case ESP_RST_POWERON: return "подача живлення";
    case ESP_RST_EXT: return "кнопка скидання";
    case ESP_RST_SW: return "перезапуск програмою";
    case ESP_RST_PANIC: return "збій програми";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT: return "сторож (зависання)";
    case ESP_RST_DEEPSLEEP: return "після сну";
    case ESP_RST_BROWNOUT: return "просадка живлення";
    case ESP_RST_USB: return "USB";
    default: return "невідомо";
  }
}

// ---------------------------------------------------------------- вимір акумулятора (IO9 = ADC1 канал 8, дільник 1:2)
// як АЦП ESPHome у battery.yaml: послаблення 12 дБ, калібрування кривою; 32 відліки
static int read_mv(int *raw_avg = nullptr) {
  if (raw_avg) *raw_avg = -1;
  adc_oneshot_unit_handle_t u = nullptr;
  adc_oneshot_unit_init_cfg_t uc = {};
  uc.unit_id = ADC_UNIT_1;
  if (adc_oneshot_new_unit(&uc, &u) != ESP_OK) return -1;
  int mv = -1;
  adc_oneshot_chan_cfg_t cc = {};
  cc.atten = ADC_ATTEN_DB_12;
  cc.bitwidth = ADC_BITWIDTH_DEFAULT;
  if (adc_oneshot_config_channel(u, ADC_CHANNEL_8, &cc) == ESP_OK) {
    adc_cali_handle_t cal = nullptr;
    adc_cali_curve_fitting_config_t cf = {};
    cf.unit_id = ADC_UNIT_1;
    cf.chan = ADC_CHANNEL_8;
    cf.atten = ADC_ATTEN_DB_12;
    cf.bitwidth = ADC_BITWIDTH_DEFAULT;
    const bool ok_cal = adc_cali_create_scheme_curve_fitting(&cf, &cal) == ESP_OK;
    int acc = 0, n = 0, racc = 0;
    for (int i = 0; i < 32; i++) {
      int raw = 0, v = 0;
      if (adc_oneshot_read(u, ADC_CHANNEL_8, &raw) != ESP_OK) continue;
      racc += raw;
      if (ok_cal) {
        if (adc_cali_raw_to_voltage(cal, raw, &v) != ESP_OK) continue;
      } else {
        v = raw * 3100 / 4095;
      }
      acc += v;
      n++;
      esp_rom_delay_us(150);
    }
    if (ok_cal) adc_cali_delete_scheme_curve_fitting(cal);
    if (n) mv = acc / n * 2;
    if (n && raw_avg) *raw_avg = racc / n;
  }
  adc_oneshot_del_unit(u);
  return mv;
}

// ---------------------------------------------------------------- сторож зарядки: співпроцесор ULP (FSM)
// 16.11 (власник: «анимация должна появиться сразу без касания на 10 сек, как только подключится зарядка»). Програма —
// макросами ESP-IDF (як приклад system/ulp/ulp_fsm/ulp_adc, що підтримує ESP32-S3): кожні ULP_PERIOD_US — 8 вимірів
// АЦП1 канал 8 (IO9), середнє. Виросло від попереднього на поріг — запам'ятати основу й рахувати; тримається (≥ основа +
// поріг) ще ULP_HOLD−1 вимірів — перевірити, чи чип готовий прокинутись, розбудити й зупинити свій таймер; упало —
// завада: скинути. Інакше середнє — новий попередній. Та сама логіка — lowbat::UlpModel (перевірка на комп'ютері).
// Змінні — у зарезервованій пам'яті RTC за програмою (слова по 32 біти, ULP бачить нижні 16).
static constexpr uint32_t ULP_VAR = 100;   // програма ~60 слів; резерв — 512 Б = 128 слів (CONFIG_ULP_COPROC_RESERVE_MEM)
enum : uint32_t { V_PREV = 0, V_THR = 1, V_LAST = 2, V_RUNS = 3, V_TRIG = 4, V_BASE = 5, V_CNT = 6 };
static const ulp_insn_t ULP_PROG[] = {
    I_MOVI(R3, ULP_VAR),
    I_LD(R0, R3, V_RUNS), I_ADDI(R0, R0, 1), I_ST(R0, R3, V_RUNS),   // лічильник вимірів
    I_MOVI(R1, 0),
    I_ADC(R0, 0, 8), I_ADDR(R1, R1, R0), I_ADC(R0, 0, 8), I_ADDR(R1, R1, R0),
    I_ADC(R0, 0, 8), I_ADDR(R1, R1, R0), I_ADC(R0, 0, 8), I_ADDR(R1, R1, R0),
    I_ADC(R0, 0, 8), I_ADDR(R1, R1, R0), I_ADC(R0, 0, 8), I_ADDR(R1, R1, R0),
    I_ADC(R0, 0, 8), I_ADDR(R1, R1, R0), I_ADC(R0, 0, 8), I_ADDR(R1, R1, R0),
    I_RSHI(R1, R1, 3),                // R1 — середнє
    I_ST(R1, R3, V_LAST),
    I_LD(R0, R3, V_CNT), M_BL(10, 1), // не підтверджуємо — звичайний вимір
    // підтвердження: тримається ≥ основа + поріг?
    I_LD(R2, R3, V_BASE),
    I_SUBR(R0, R1, R2), M_BXF(11),    // нижче основи — завада
    I_LD(R2, R3, V_THR),
    I_SUBR(R0, R0, R2), M_BXF(11),    // виросло менше за поріг — завада
    I_LD(R0, R3, V_CNT), I_ADDI(R0, R0, 1), I_ST(R0, R3, V_CNT),
    M_BL(12, lowbat::ULP_HOLD),       // ще мало вимірів поспіль
    I_RD_REG(RTC_CNTL_LOW_POWER_ST_REG, RTC_CNTL_RDY_FOR_WAKEUP_S, RTC_CNTL_RDY_FOR_WAKEUP_S),
    I_ANDI(R0, R0, 1), M_BXZ(12),     // чип ще не готовий прокинутись — наступного разу
    I_ST(R1, R3, V_TRIG),
    I_WAKE(), I_END(), I_HALT(),      // розбудити, зупинити свій таймер
    M_LABEL(11),                      // завада: скинути, середнє — новий попередній
    I_MOVI(R0, 0), I_ST(R0, R3, V_CNT),
    I_ST(R1, R3, V_PREV),
    I_HALT(),
    M_LABEL(10),                      // звичайний вимір
    I_LD(R2, R3, V_PREV),
    I_MOVR(R0, R2), M_BL(13, 1),      // попереднього ще немає — запам'ятати
    I_SUBR(R0, R1, R2), M_BXF(13),    // упало — запам'ятати
    I_LD(R2, R3, V_THR),
    I_SUBR(R0, R0, R2), M_BXF(13),    // виросло менше за поріг — запам'ятати
    I_LD(R2, R3, V_PREV), I_ST(R2, R3, V_BASE),   // стрибок: основа — попереднє, почати підтвердження
    I_MOVI(R0, 1), I_ST(R0, R3, V_CNT),
    I_HALT(),
    M_LABEL(13), I_ST(R1, R3, V_PREV),
    M_LABEL(12), I_HALT(),
};

static bool ulp_arm() {
  if (g_rtc.ulp_off || lowbat::old_test(g_rtc)) return false;
  size_t n = sizeof(ULP_PROG) / sizeof(ULP_PROG[0]);
  if (ulp_process_macros_and_load(0, ULP_PROG, &n) != ESP_OK) return false;
  ulp_adc_cfg_t cfg = {};
  cfg.adc_n = ADC_UNIT_1;
  cfg.channel = ADC_CHANNEL_8;
  cfg.atten = ADC_ATTEN_DB_12;
  cfg.width = ADC_BITWIDTH_DEFAULT;
  cfg.ulp_mode = ADC_ULP_MODE_FSM;
  if (ulp_adc_init(&cfg) != ESP_OK) return false;
  RTC_SLOW_MEM[ULP_VAR + V_PREV] = 0;
  RTC_SLOW_MEM[ULP_VAR + V_THR] = lowbat::ULP_THR_LSB;
  RTC_SLOW_MEM[ULP_VAR + V_TRIG] = 0;
  RTC_SLOW_MEM[ULP_VAR + V_BASE] = 0;
  RTC_SLOW_MEM[ULP_VAR + V_CNT] = 0;
  ulp_set_wakeup_period(0, lowbat::ULP_PERIOD_US);
  if (ulp_run(0) != ESP_OK) return false;
  esp_sleep_enable_ulp_wakeup();
  esp_sleep_pd_config(ESP_PD_DOMAIN_RTC_PERIPH, ESP_PD_OPTION_ON);   // налаштування АЦП уві сні (як у прикладі ESP-IDF)
  g_rtc.ulp_armed = 1;
  return true;
}
static inline void ulp_runs_reset() { RTC_SLOW_MEM[ULP_VAR + V_RUNS] = 0; }

// ---------------------------------------------------------------- виводи
static void drive(gpio_num_t p, uint8_t level) {
  gpio_set_level(p, level);           // спершу регістр — тоді перемикання на GPIO без проміжного рівня
  esp_rom_gpio_pad_select_gpio(p);
  gpio_set_direction(p, GPIO_MODE_OUTPUT);
}
static void hold_all() {
  for (const auto &h : HOLDS) {
    drive(h.pin, h.level);   // уже зафіксований вивід від цього не зміниться
    gpio_hold_en(h.pin);
  }
  gpio_deep_sleep_hold_en();
}
// після сну: ті самі рівні в регістр, тоді зняти фіксацію (без «стрибка»: підсилювач не клацне, підсвітка не блимне);
// далі виводи забирають компоненти ESPHome
static void release_all(bool from_sleep) {
  if (from_sleep)
    for (const auto &h : HOLDS) drive(h.pin, h.level);
  gpio_deep_sleep_hold_dis();
  for (const auto &h : HOLDS) gpio_hold_dis(h.pin);
  if (from_sleep) rtc_gpio_deinit(P_INT);
}

static int64_t now_us() {   // час системи: його веде RTC і під час глибокого сну
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  return (int64_t) tv.tv_sec * 1000000LL + tv.tv_usec;
}

// Палець ще на екрані — дочекатись (до 3 с), інакше прокинулась би тієї ж миті. Вимкнення через розряд: INT так і
// лишився внизу (сенсор «завис») — дотик не розбудить, тоді таймер раз на STUCK_S (інакше — назавжди). Вимкнення кнопкою
// (лише дотик): дотик будить завжди — навіть при «завислому» INT (тоді прокинеться одразу, а не ніколи).
// timer_s — таймер (0 — немає: 16.11 власник: «при отключенном режиме ничего работать не должно … слушает только касания»).
[[noreturn]] static void arm_and_sleep(uint32_t timer_s, bool manual = false) {
  rtc_gpio_init(P_INT);
  rtc_gpio_set_direction(P_INT, RTC_GPIO_MODE_INPUT_ONLY);
  rtc_gpio_pullup_en(P_INT);
  rtc_gpio_pulldown_dis(P_INT);
  esp_rom_delay_us(200);
  for (int i = 0; i < 300 && rtc_gpio_get_level(P_INT) == 0; i++) {
    vTaskDelay(pdMS_TO_TICKS(10));
    feed();
  }
  const bool int_ok = rtc_gpio_get_level(P_INT) != 0;
  if (manual || int_ok) esp_sleep_enable_ext0_wakeup(P_INT, 0);
  if (!timer_s && !manual && !int_ok) timer_s = lowbat::STUCK_S;
  if (timer_s) esp_sleep_enable_timer_wakeup((uint64_t) timer_s * 1000000ULL);
  g_rtc.t_sleep_us = now_us();
  esp_deep_sleep_start();
}

// ---------------------------------------------------------------- значок без прошивки
// Послідовність ініціалізації ILI9341 — та сама, що mipi_spi (згенерований main.cpp: mipi_spi_init_sequence): пари
// «команда, кількість аргументів» з аргументами; «N, 0xFF» — пауза N мс (0 — до 120 мс від скидання). Далі MADCTL 0x28 —
// поворот 90° (0x48 ^ MX ^ MV, як reset_params_ у mipi_spi); інверсія кольорів (0x21) — уже в послідовності.
static const uint8_t ILI_INIT[] = {
    1, 0, 10, 255, 239, 3, 3, 128, 2, 207, 3, 0, 193, 48, 237, 4, 100, 3, 18, 129, 232, 3, 133, 0, 120, 203, 5, 57, 44, 0,
    52, 2, 247, 1, 32, 234, 2, 0, 0, 192, 1, 35, 193, 1, 16, 197, 2, 62, 40, 199, 1, 134, 55, 1, 0, 177, 2, 0, 24, 182, 3,
    8, 130, 39, 242, 1, 0, 38, 1, 1, 224, 15, 15, 49, 43, 12, 14, 8, 78, 241, 55, 7, 16, 3, 14, 9, 0, 225, 15, 0, 14, 20,
    3, 17, 7, 49, 193, 72, 8, 15, 12, 49, 54, 15, 58, 1, 85, 33, 0, 0, 255, 17, 0, 10, 255, 41, 0, 10, 255};

static constexpr uint16_t rgb565(uint32_t c) {
  return (uint16_t) (((c >> 8) & 0xF800) | ((c >> 5) & 0x07E0) | ((c >> 3) & 0x001F));   // як pui::c565
}

struct Lcd {
  spi_device_handle_t dev = nullptr;
  uint8_t *arg = nullptr;    // аргументи команд — у пам'яті DMA (константи з флешу DMA не читає)
  uint16_t *px = nullptr;    // смуга пікселів
  static constexpr int PX_N = 320 * 8;
  void tx(const void *p, size_t n, bool data, bool keep) {
    gpio_set_level(P_DC, data ? 1 : 0);
    spi_transaction_t t = {};
    t.length = n * 8;
    t.tx_buffer = p;
    t.flags = keep ? SPI_TRANS_CS_KEEP_ACTIVE : 0;
    spi_device_polling_transmit(this->dev, &t);
  }
  void cmd(uint8_t c, const uint8_t *a, int n, bool keep = false) {
    this->arg[0] = c;
    this->tx(this->arg, 1, false, n > 0 || keep);
    if (n > 0) {
      memcpy(this->arg + 1, a, (size_t) n);
      this->tx(this->arg + 1, (size_t) n, true, keep);
    }
  }
  void fill(int x, int y, int w, int h, uint16_t c) {
    const uint16_t sw = (uint16_t) ((c << 8) | (c >> 8));   // старший байт першим
    const int x2 = x + w - 1, y2 = y + h - 1;
    const uint8_t ca[4] = {(uint8_t) (x >> 8), (uint8_t) x, (uint8_t) (x2 >> 8), (uint8_t) x2};
    const uint8_t ra[4] = {(uint8_t) (y >> 8), (uint8_t) y, (uint8_t) (y2 >> 8), (uint8_t) y2};
    this->cmd(0x2A, ca, 4);
    this->cmd(0x2B, ra, 4);
    int left = w * h;
    const int chunk = std::min(left, PX_N);
    for (int i = 0; i < chunk; i++) this->px[i] = sw;
    this->cmd(0x2C, nullptr, 0, true);
    while (left > 0) {
      const int n = std::min(left, PX_N);
      left -= n;
      this->tx(this->px, (size_t) n * 2, true, left > 0);
    }
  }
};

static void backlight(float level) {
  if (level <= 0) {
    ledc_stop(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0, 0);
    drive(P_BL, 0);
    return;
  }
  drive(P_BL, 0);
  gpio_hold_dis(P_BL);
  ledc_timer_config_t t = {};
  t.speed_mode = LEDC_LOW_SPEED_MODE;
  t.duty_resolution = LEDC_TIMER_13_BIT;
  t.timer_num = LEDC_TIMER_0;
  t.freq_hz = 5000;   // як вихід bl_out
  // як ESPHome (ledc_output.cpp: на S3 — LEDC_USE_APB_CLK): після анімації зарядки прошивка запускається й налаштовує
  // той самий таймер 0 — джерело тактів у таймерів «повільного» режиму спільне, хай не розходиться
  t.clk_cfg = LEDC_USE_APB_CLK;
  ledc_timer_config(&t);
  ledc_channel_config_t c = {};
  c.gpio_num = P_BL;
  c.speed_mode = LEDC_LOW_SPEED_MODE;
  c.channel = LEDC_CHANNEL_0;
  c.intr_type = LEDC_INTR_DISABLE;
  c.timer_sel = LEDC_TIMER_0;
  c.duty = (uint32_t) lroundf(powf(level, 2.8f) * 8191.0f);
  c.hpoint = 0;
  ledc_channel_config(&c);
}

// Екран без прошивки: шина, пам'ять DMA, ініціалізація ILI9341, чорне тло. 0 — готово; інакше крок, на якому не вдалося
// (тоді lcd_close усе одно звільняє, що встигли взяти).
static uint8_t lcd_open(Lcd &l) {
  spi_bus_config_t bc = {};
  bc.mosi_io_num = P_MOSI;
  bc.miso_io_num = -1;
  bc.sclk_io_num = P_CLK;
  bc.quadwp_io_num = -1;
  bc.quadhd_io_num = -1;
  bc.max_transfer_sz = Lcd::PX_N * 2;
  if (spi_bus_initialize(SPI2_HOST, &bc, SPI_DMA_CH_AUTO) != ESP_OK) return 1;
  drive(P_CS, 1);
  gpio_hold_dis(P_CS);
  spi_device_interface_config_t dc = {};
  dc.clock_speed_hz = 20 * 1000 * 1000;
  dc.mode = 0;
  dc.spics_io_num = P_CS;
  dc.queue_size = 1;
  if (spi_bus_add_device(SPI2_HOST, &dc, &l.dev) != ESP_OK) {
    l.dev = nullptr;
    spi_bus_free(SPI2_HOST);
    return 2;
  }
  l.arg = (uint8_t *) heap_caps_malloc(64, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
  l.px = (uint16_t *) heap_caps_malloc(Lcd::PX_N * 2, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
  if (l.arg == nullptr || l.px == nullptr) return 3;
  drive(P_DC, 0);
  spi_device_acquire_bus(l.dev, portMAX_DELAY);
  const uint32_t t0 = (uint32_t) (esp_timer_get_time() / 1000);
  size_t i = 0;
  while (i + 1 < sizeof(ILI_INIT)) {
    const uint8_t c = ILI_INIT[i++], x = ILI_INIT[i++];
    if (x == 0xFF) {
      int d = c;
      if (c == 0) d = 120 - (int) ((uint32_t) (esp_timer_get_time() / 1000) - t0);
      if (d > 0) vTaskDelay(pdMS_TO_TICKS(d));
      continue;
    }
    const int n = x & 0x7F;
    if (i + n > sizeof(ILI_INIT)) break;
    l.cmd(c, ILI_INIT + i, n);
    i += (size_t) n;
  }
  const uint8_t madctl = 0x28;
  l.cmd(0x36, &madctl, 1);
  l.fill(0, 0, 320, 240, rgb565(lowbat::ICON_BG));
  return 0;
}
static void lcd_close(Lcd &l, uint8_t err) {
  if (err == 0) {
    backlight(0);
    l.cmd(0x28, nullptr, 0);   // DISPOFF
    l.cmd(0x10, nullptr, 0);   // SLPIN
    vTaskDelay(pdMS_TO_TICKS(6));
    spi_device_release_bus(l.dev);
  }
  if (l.arg) heap_caps_free(l.arg);
  if (l.px) heap_caps_free(l.px);
  if (err == 0 || err == 3) spi_bus_remove_device(l.dev);
  if (err != 1 && err != 2) spi_bus_free(SPI2_HOST);
}
static void wait_ms(uint32_t ms) {
  for (uint32_t w = 0; w < ms; w += 50) {
    vTaskDelay(pdMS_TO_TICKS(50));
    feed();
  }
}

// Значок розряду (дотик уві сні). 0 — показано; інакше крок, на якому не вдалося
static uint8_t show_icon(uint32_t ms) {
  Lcd l;
  const uint8_t err = lcd_open(l);
  if (err == 0) {
    for (int k = 0; k < lowbat::ICON_N; k++) {
      const auto &r = lowbat::ICON[k];
      l.fill(r.x, r.y, r.w, r.h, rgb565(r.rgb));
    }
    backlight(lowbat::ICON_BRIGHT);
    wait_ms(ms);
  }
  lcd_close(l, err);
  return err;
}

// Поділка анімації: увімкнена — зелена, вимкнена — тло; рядки, що перетинають облямівку блискавки, — без неї (блискавка
// не блимає, бо поверх неї ніщо не малюється)
static void chg_seg(Lcd &l, int k, bool on) {
  const auto &s = lowbat::CHG_SEG[k];
  const uint16_t c = rgb565(on ? s.rgb : lowbat::ICON_BG);
  for (int y = s.y; y < s.y + s.h; y++) {
    int h0, h1;
    if (!lowbat::halo_row(y, h0, h1) || h1 <= s.x || h0 >= s.x + s.w) {
      // увесь рядок поза блискавкою: далі — суцільно, доки так і є
      int y2 = y + 1;
      while (y2 < s.y + s.h && (!lowbat::halo_row(y2, h0, h1) || h1 <= s.x || h0 >= s.x + s.w)) y2++;
      l.fill(s.x, y, s.w, y2 - y, c);
      y = y2 - 1;
      continue;
    }
    if (h0 > s.x) l.fill(s.x, y, h0 - s.x, 1, c);
    if (h1 < s.x + s.w) l.fill(h1, y, s.x + s.w - h1, 1, c);
  }
}

// Анімація зарядки (пробудження від зарядки). 0 — показано; інакше крок, на якому не вдалося
static uint8_t show_charge(uint32_t ms) {
  Lcd l;
  const uint8_t err = lcd_open(l);
  if (err == 0) {
    for (int k = 0; k < lowbat::FRAME_N; k++) {
      const auto &r = lowbat::ICON[k];
      l.fill(r.x, r.y, r.w, r.h, rgb565(r.rgb));
    }
    for (int y = lowbat::BOLT_Y0 - lowbat::HALO; y < lowbat::BOLT_Y1 + lowbat::HALO; y++) {
      int a, b;
      if (lowbat::halo_row(y, a, b)) l.fill(a, y, b - a, 1, rgb565(lowbat::ICON_BG));
      if (lowbat::bolt_row(y, a, b)) l.fill(a, y, b - a, 1, rgb565(lowbat::CHG_BOLT));
    }
    backlight(lowbat::ICON_BRIGHT);
    int lit = 0;
    for (uint32_t t = 0; t < ms; t += lowbat::CHG_STEP_MS) {
      if (lit == lowbat::CHG_SEGS) {
        for (int k = 0; k < lowbat::CHG_SEGS; k++) chg_seg(l, k, false);
        lit = 0;
      } else {
        chg_seg(l, lit++, true);
      }
      wait_ms(lowbat::CHG_STEP_MS);
    }
  }
  lcd_close(l, err);
  return err;
}

// ---------------------------------------------------------------- сенсор без шини ESPHome (лише на старті з розрядженим)
// Після подачі живлення FT6336 у типовому режимі: налаштувати так само, як перед сном із роботи (дві ноги, ~100 кГц).
static void bb_wait() { esp_rom_delay_us(5); }
static void bb_byte(uint8_t b) {
  for (int i = 7; i >= 0; i--) {
    gpio_set_level(P_SDA, (b >> i) & 1);
    bb_wait();
    gpio_set_level(P_SCL, 1);
    bb_wait();
    gpio_set_level(P_SCL, 0);
    bb_wait();
  }
  gpio_set_level(P_SDA, 1);   // підтвердження (не перевіряємо)
  bb_wait();
  gpio_set_level(P_SCL, 1);
  bb_wait();
  gpio_set_level(P_SCL, 0);
  bb_wait();
}
static void touch_setup_bitbang() {
  drive(P_TSRST, 1);
  vTaskDelay(pdMS_TO_TICKS(320));   // сенсору ~300 мс після скидання (як on_boot прошивки)
  for (gpio_num_t p : {P_SDA, P_SCL}) {
    gpio_set_level(p, 1);
    esp_rom_gpio_pad_select_gpio(p);
    gpio_set_pull_mode(p, GPIO_PULLUP_ONLY);
    gpio_set_direction(p, GPIO_MODE_INPUT_OUTPUT_OD);
  }
  static const uint8_t regs[][2] = {{0xA4, 0x00}, {0x86, 0x01}, {0x87, 0x01}};
  for (const auto &r : regs) {
    gpio_set_level(P_SDA, 0);   // старт
    bb_wait();
    gpio_set_level(P_SCL, 0);
    bb_wait();
    bb_byte(0x38 << 1);
    bb_byte(r[0]);
    bb_byte(r[1]);
    gpio_set_level(P_SDA, 0);   // стоп
    bb_wait();
    gpio_set_level(P_SCL, 1);
    bb_wait();
    gpio_set_level(P_SDA, 1);
    bb_wait();
  }
}

static bool image_pending() {
  const esp_partition_t *p = esp_ota_get_running_partition();
  esp_ota_img_states_t st;
  return p != nullptr && esp_ota_get_state_partition(p, &st) == ESP_OK && st == ESP_OTA_IMG_PENDING_VERIFY;
}

// ---------------------------------------------------------------- старт
void early_boot() {
  g_rr = esp_reset_reason();
  if (g_rr == ESP_RST_SW && g_pwr.magic == PWR_MAGIC) g_pwr_boot = g_pwr;   // 16.11: живлення до перезапуску
  g_pwr.magic = 0;
  // живлення, кнопка скидання, збій, сторож — почати з чистого (пам'ять RTC_NOINIT тоді або сміття, або давнє)
  if (g_rr != ESP_RST_DEEPSLEEP && g_rr != ESP_RST_SW) g_rtc = lowbat::Rtc{};
  // після анімації зарядки міні-завантажувач перезапустив чип — це продовження пробудження: рішення вже ухвалене
  if (g_rr == ESP_RST_SW && g_rtc.magic == lowbat::MAGIC && g_rtc.restart == lowbat::MAGIC) {
    g_rtc.restart = 0;
    g_after_anim = true;
    g_woke_charge = lowbat::charge_why(g_rtc.woke_why);
    release_all(true);
    g_boot_mv = read_mv();
    return;
  }
  const bool from_sleep = g_rr == ESP_RST_DEEPSLEEP;
  const bool en = enabled();
  if (from_sleep && lowbat::active(g_rtc)) {
    const esp_sleep_wakeup_cause_t cause = esp_sleep_get_wakeup_cause();
    if (g_rtc.ulp_armed) {   // сторож міряв — зупинити, перш ніж міряти самому (АЦП один)
      ulp_timer_stop();
      g_rtc.ulp_armed = 0;
      esp_rom_delay_us(1000);
    }
    g_rtc.ulp_runs = (uint16_t) (RTC_SLOW_MEM[ULP_VAR + V_RUNS] & 0xFFFF);
    const bool ulp = cause == ESP_SLEEP_WAKEUP_ULP;
    int mv = read_mv();
    const int64_t dt = g_rtc.t0_us ? (now_us() - g_rtc.t0_us) / 1000000LL : 0;
    const uint32_t slept = dt > 0 ? (uint32_t) dt : 0;
    lowbat::Act a = lowbat::on_wake(g_rtc, cause == ESP_SLEEP_WAKEUP_EXT0, cause == ESP_SLEEP_WAKEUP_TIMER, ulp, mv, en, slept);
    if (a == lowbat::A_ICON) {
      g_rtc.icon_n++;
      g_rtc.icon_err = show_icon(5000);
      // поки горів значок, зарядку могли підключити (сторож стоїть) — поміряти ще раз
      const int mv2 = read_mv();
      if (lowbat::plausible(mv2) && !lowbat::old_test(g_rtc) && lowbat::charge_now(g_rtc, mv2, slept + 6)) {
        a = lowbat::wake_as(g_rtc, lowbat::W_CHARGE_PLUG, mv2);
        mv = mv2;
      }
    }
    if (a != lowbat::A_WAKE) {
      hold_all();
      ulp_arm();
      arm_and_sleep(lowbat::next_s(g_rtc));
    }
    g_woke_charge = lowbat::charge_why(g_rtc.woke_why);
    // 15.11 (власник: «при подключении зарядки, розряженный модуль должен показывать анимацию зарядки»): дотик на зарядці —
    // анімація; наприкінці старої перевірки («lowbat test») — теж (перевірка малювання на залізі). Далі — ЧИСТИЙ
    // перезапуск у прошивку (16.11, власник: «миниатюрный бутлоадер … должен работать независимо»): драйвер ШІМ ESP-IDF
    // пам'ятає джерело тактів, а ESPHome скидає саму периферію LEDC — без перезапуску таймер підсвітки стояв, екран
    // лишався темним (16.11 00:07 і 10:00). Пам'ять RTC (звіт, чому прокинулась) перезапуск переживає.
    if (g_woke_charge || (g_rtc.woke_why == lowbat::W_TEST_END && !g_rtc.test_real)) {
      g_rtc.chg_err = show_charge(lowbat::CHG_MS);
      g_rtc.restart = lowbat::MAGIC;
      esp_restart();
    }
    g_boot_mv = mv;
    release_all(true);
    return;   // прокинулась — далі звичайний запуск (рішення вже ухвалене, on_boot не питаємо)
  }
  // 15.11: вимкнули кнопкою «Вимкнути панель» — будь-яке пробудження (дотик; у перевірці — таймер) = увімкнення. Далі —
  // звичайний запуск разом із перевіркою заряду: розбудили з розрядженим акумулятором — сон при розряді, а не цикл
  if (from_sleep && g_rtc.magic == lowbat::MAGIC && g_rtc.mode == 2) {
    const esp_sleep_wakeup_cause_t cause = esp_sleep_get_wakeup_cause();
    g_rtc.mode = 0;
    g_rtc.report = lowbat::MAGIC;
    g_rtc.woke_why = cause == ESP_SLEEP_WAKEUP_EXT0 ? lowbat::W_TOUCH_ON : lowbat::W_TEST_END;
    g_rtc.slept_s = g_rtc.t_sleep_us ? (uint32_t) ((now_us() - g_rtc.t_sleep_us) / 1000000LL) : 0;
  }
  release_all(from_sleep);
  g_boot_mv = read_mv();
  const uint8_t why = lowbat::on_boot(g_rr == ESP_RST_BROWNOUT, g_boot_mv, en, image_pending());
  if (why == lowbat::R_NONE) return;
  // акумулятор сів, а панель саме запускається (подали живлення, просадка) — далі не йти: ні Wi-Fi, ні safe_mode
  touch_setup_bitbang();
  lowbat::begin(g_rtc, why, (uint16_t) g_boot_mv, 0, 0);
  g_rtc.t0_us = now_us();
  ulp_runs_reset();
  hold_all();
  ulp_arm();
  arm_and_sleep(lowbat::next_s(g_rtc));
}

// ---------------------------------------------------------------- із роботи
void sleep_now(uint8_t reason, uint16_t mv, uint8_t test_wakes, uint8_t check_s, i2c::I2CBus *bus, uint32_t test_real_s) {
  ESP_LOGW(TAG, "вимикаюсь: %s, %u мВ%s%s", lowbat::reason_text(reason), (unsigned) mv,
           test_wakes ? " (перевірка)" : (test_real_s ? " (перевірка за справжніми правилами)" : ""),
           g_seen_above ? "" : "; вище порога цього запуску не було");
  if (bus != nullptr) {
    static const uint8_t ft[][2] = {{0xA4, 0x00}, {0x86, 0x01}, {0x87, 0x01}};
    for (const auto &w : ft) bus->write(0x38, w, 2);
    static const uint8_t es[][2] = {{0x32, 0x00}, {0x17, 0x00}, {0x0E, 0xFF}, {0x12, 0x02}, {0x14, 0x00},
                                    {0x0D, 0xFA}, {0x15, 0x00}, {0x37, 0x08}, {0x45, 0x01}};
    for (const auto &w : es) bus->write(0x18, w, 2);
  }
  App.run_safe_shutdown_hooks();   // Wi-Fi і HA — чемно; лічильник safe_mode — «запуск вдалий»; прошивку підтверджено
  // цей запуск почався з пробудження сторожем, а вище порога так і не було — цього разу без сторожа (lowbat_logic.h:
  // ulp_fruitless; 16.11 ~14:00 — лише для запуску, що САМ почався з того пробудження)
  const bool fruitless = lowbat::ulp_fruitless(reason, g_after_anim, g_rtc, g_seen_above);
  lowbat::begin(g_rtc, reason, mv, test_wakes, check_s, fruitless);
  if (test_real_s) {
    g_rtc.test_real = 1;
    g_rtc.test_until_s = test_real_s;
  }
  g_rtc.t0_us = now_us();
  ulp_runs_reset();   // сторож запуститься з першим виміром-орієнтиром (через 3 с): поки працює прошивка, АЦП тримає вона
  hold_all();
  arm_and_sleep(lowbat::next_s(g_rtc));
}

// 15.11 (власник: «в настройки добавь кнопку отключения, которая переводит устройство в глубокий сон и отзывается только
// на касание дисплея для включения»): те саме гасіння, що й сон при розряді (радіо: _powerOff), але будить лише дотик і
// після нього — звичайний запуск. test_timer_s > 0 — перевірка без рук: ще й таймер.
void power_off(i2c::I2CBus *bus, uint8_t test_timer_s) {
  ESP_LOGW(TAG, "вимкнення кнопкою: сон до дотику%s", test_timer_s ? " (перевірка: ще й таймер)" : "");
  if (bus != nullptr) {
    static const uint8_t ft[][2] = {{0xA4, 0x00}, {0x86, 0x01}, {0x87, 0x01}};
    for (const auto &w : ft) bus->write(0x38, w, 2);
    static const uint8_t es[][2] = {{0x32, 0x00}, {0x17, 0x00}, {0x0E, 0xFF}, {0x12, 0x02}, {0x14, 0x00},
                                    {0x0D, 0xFA}, {0x15, 0x00}, {0x37, 0x08}, {0x45, 0x01}};
    for (const auto &w : es) bus->write(0x18, w, 2);
  }
  App.run_safe_shutdown_hooks();
  g_rtc = lowbat::Rtc{};
  g_rtc.magic = lowbat::MAGIC;
  g_rtc.mode = 2;
  g_rtc.reason = lowbat::R_MANUAL;
  g_rtc.check_s = test_timer_s;
  hold_all();
  arm_and_sleep(test_timer_s, true);
}

// ---------------------------------------------------------------- звіт
static void volts(char *b, size_t n, int mv) {
  if (mv <= 0) {
    snprintf(b, n, "—");
    return;
  }
  const int c = (mv + 5) / 10;
  snprintf(b, n, "%d,%02d В", c / 100, c % 100);
}

// Помилка малювання без прошивки (show_icon / show_charge)
static const char *lcd_err(uint8_t e) {
  return e == 1 ? " (екран: шина)" : (e == 2 ? " (екран: пристрій)" : (e ? " (екран: пам'ять)" : ""));
}

void LowBatGuard::setup() {
  if (g_rtc.report == lowbat::MAGIC) {
    g_rtc.report = 0;
    char vs[16], vw[16], vlo[16], vhi[16], vr[16], vu[16], an[96], b[640];   // кирилиця — 2 байти на літеру (an: до 65 байтів)
    volts(vs, sizeof vs, g_rtc.sleep_mv);
    volts(vw, sizeof vw, g_rtc.woke_mv);
    volts(vlo, sizeof vlo, g_rtc.min_mv);
    volts(vhi, sizeof vhi, g_rtc.max_mv);
    volts(vr, sizeof vr, g_rtc.ref_mv);
    // останнє середнє сторожа (сирий відлік → мВ акумулятора приблизно): чи АЦП у співпроцесора справді міряє
    volts(vu, sizeof vu, (int) lroundf((float) (RTC_SLOW_MEM[ULP_VAR + V_LAST] & 0xFFFF) * lowbat::BAT_MV_PER_LSB));
    const unsigned m = g_rtc.slept_s / 60, s = g_rtc.slept_s % 60;
    if (g_rtc.chg_err == 0xFF) an[0] = 0;
    else snprintf(an, sizeof an, "; анімація зарядки%s", g_rtc.chg_err ? lcd_err(g_rtc.chg_err) : " — так");
    if (g_rtc.reason == lowbat::R_MANUAL)   // вимикали кнопкою: скільки була вимкнена й чим увімкнули
      snprintf(b, sizeof b, "вимкнули кнопкою; була вимкнена %u год %02u хв; %s", m / 60, m % 60, lowbat::why_text(g_rtc.woke_why));
    else
      snprintf(b, sizeof b, "%s, вимкнулась з %s; була вимкнена %u хв %02u с; увімкнулась: %s, %s%s; без навантаження %s…%s, "
               "орієнтир %s, вимірів %u, сторож %u (останній ≈%s), дотиків %u, значок %u раз%s%s",
               lowbat::reason_text(g_rtc.reason), vs, m, s, lowbat::why_text(g_rtc.woke_why), vw, an, vlo, vhi, vr,
               (unsigned) g_rtc.timer_n, (unsigned) g_rtc.ulp_runs, vu, (unsigned) g_rtc.touch_n, (unsigned) g_rtc.icon_n,
               lcd_err(g_rtc.icon_err), g_rtc.ulp_off ? "; без сторожа (минулого разу розбудив не від зарядки)" : "");
    // стан у HA — до 255 літер (довший HA відкидає): обрізати по літері, не посеред її байтів
    size_t chars = 0, cut = 0;
    for (size_t i = 0; b[i]; i++) {
      if ((b[i] & 0xC0) != 0x80) {
        if (++chars == 251) {
          cut = i;
          break;
        }
      }
    }
    if (cut) strcpy(b + cut, "…");
    g_report = b;
    ESP_LOGW(TAG, "після сну: %s", b);
  }
  char v[16];
  volts(v, sizeof v, g_boot_mv);
  ESP_LOGI(TAG, "старт: %s, акумулятор %s (до Wi-Fi)%s", boot_reason(), v, enabled() ? "" : "; сон при розряді вимкнено");
}

void LowBatGuard::dump_config() {
  ESP_LOGCONFIG(TAG, "Вимкнення при розряді: %s (%d %% і менше без живлення — нижче %u мВ; вимкнено — лише дотик: на зарядці "
                "(орієнтир + %u мВ або %u мВ) — анімація й запуск, інакше значок розряду)", enabled() ? "увімкнено" : "вимкнено",
                lowbat::CUT_PCT, (unsigned) lowbat::CUT_MV, (unsigned) lowbat::CHG_DELTA_MV, (unsigned) lowbat::WAKE_MV);
}

// Стан ШІМ підсвітки (консоль «bl regs», 16.11): джерело тактів таймерів (1 — APB), таймер 0 (дільник, розрядність, пауза,
// скидання, лічильник двічі через 2 мс — чи йде), канал 0 (вихід, рівень спокою, шпаруватість)
std::string ledc_state() {
  const uint32_t c1 = LEDC.timer_group[0].timer[0].value.timer_cnt;
  esp_rom_delay_us(2000);
  const uint32_t c2 = LEDC.timer_group[0].timer[0].value.timer_cnt;
  const auto &tc = LEDC.timer_group[0].timer[0].conf;
  const auto &ch = LEDC.channel_group[0].channel[0];
  char b[200];
  snprintf(b, sizeof b, "clk_sel=%u clk_en=%u | t0 div=%u res=%u pause=%u rst=%u cnt %u→%u | ch0 out=%u idle=%u tsel=%u duty=%u",
           (unsigned) LEDC.conf.apb_clk_sel, (unsigned) LEDC.conf.clk_en, (unsigned) tc.clock_divider,
           (unsigned) tc.duty_resolution, (unsigned) tc.pause, (unsigned) tc.rst, (unsigned) c1, (unsigned) c2,
           (unsigned) ch.conf0.sig_out_en, (unsigned) ch.conf0.idle_lv, (unsigned) ch.conf0.timer_sel,
           (unsigned) (ch.duty_rd.duty_read >> 4));
  return b;
}

}  // namespace esphome::lowbat_guard
#endif
