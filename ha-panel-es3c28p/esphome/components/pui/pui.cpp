#include "pui.h"
#ifdef USE_ESP32
#pragma GCC optimize("O2")
#include <algorithm>
#include <atomic>
#include <cstdio>
#include <string>
#include <vector>
#include <esp_heap_caps.h>
#include <esp_timer.h>
#include <esp_cpu.h>
#include <esp_attr.h>
#include <esp_system.h>
#include <utility>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/semphr.h>
#include <freertos/task.h>
#include "esphome/core/hal.h"
#include "esphome/core/log.h"
#include "esphome/components/lowbat_guard/lowbat_logic.h"
#include "pui_int.h"
#include "pui_strip.h"

namespace esphome::pui {

static const char *const TAG = "pui";
Fonts F;

// 16.11 (Т160): слід останнього оновлення прошивки — що встиг показати екран до перезапуску (власник: «во время прошивки
// отсутствовала информация с ходом выполнения прошивки!»). Пам'ять RTC без обнулення переживає перезапуск після
// оновлення; новий запуск забирає копію — консоль «ota trace».
struct OtaTrace {
  uint32_t magic;
  uint16_t calls, frames;               // скільки подій оновлення дійшло до екрана; скільки кадрів з ним пішло на екран
  uint8_t src, stage, pct_set, pct_drawn, menu, pad_;
  uint32_t t_call, t_frame0, t_frame;   // millis: перша подія, перший і останній кадр
};
static constexpr uint32_t OTA_TR_MAGIC = 0x4F544131u;   // «OTA1»
static RTC_NOINIT_ATTR OtaTrace g_otr;
static OtaTrace s_otr_prev{};   // слід з попереднього запуску (лише якщо перезапуск — програмний, після оновлення)
static bool g_ota_anim = false;   // показаний відсоток ще доганяє ціль — кадри з темпом анімацій
static constexpr int OTA_BX = 30, OTA_BW = 260;   // смуга ходу на екрані оновлення

uint16_t mix565(uint16_t a, uint16_t b, float k) { return Gfx::blend(a, b, (uint8_t) (clamp01(k) * 255.0f + 0.5f)); }

// ================================================================ сховище
struct Tev {
  uint8_t kind;
  int16_t x, y;
  uint32_t t;
};
struct Act {
  int act, arg;
};
enum : uint8_t { TR_NONE, TR_LEFT, TR_RIGHT, TR_UP, TR_DOWN, TR_FADE };
struct Store {
  Model *live{nullptr}, *snap{nullptr};
  SemaphoreHandle_t mx{nullptr};
  QueueHandle_t actq{nullptr}, touchq{nullptr};
  TaskHandle_t task{nullptr};
  std::atomic<int> req_page{PG_ENERGY};   // як у LVGL: після запуску — «Енергія»
  std::atomic<bool> req_fade{false};
  std::atomic<uint32_t> last_touch{0};
  std::atomic<uint8_t> pace_ms{16};   // Т105: мс на кадр анімації (pace()); 16.11: знову 60 кадр/с (розпізнавач слова — на ядрі 1)
  std::atomic<bool> pause_req{false}, paused{false}, menu_closed{false};
  bool menu_touch{false};
  ActionFn act;
  MenuHooks hooks;
  Lcd lcd;
  Strips strips;
  uint16_t *fb3{nullptr}, *ovl{nullptr};
  bool ready{false};
  // заміри (команда perf)
  std::atomic<uint32_t> frames{0}, us_sum{0}, us_max{0}, slide_frames{0};
  // з чого складається кадр: повний (дані змінились), ділянки (рух), перехід; найдовший — окремо
  uint32_t n_full{0}, us_full{0}, mx_full{0}, n_dyn{0}, us_dyn{0}, mx_dyn{0}, n_tr{0}, us_tr{0}, mx_tr{0}, us_pre{0};
  // кадр руху по частинах: знімок моделі, малювання, порівняння й посилка, очікування DMA; ділянок і точок
  uint32_t us_snap{0}, n_snap{0}, us_draw{0}, us_send{0}, us_wait{0}, n_rect{0}, area{0};
};
static Store &S() {
  static Store s;
  return s;
}

static void init_label(Label &l, const char *t, uint32_t col, bool hidden = false) {
  strncpy(l.t, t, sizeof l.t - 1);
  l.t[sizeof l.t - 1] = 0;
  l.col = col;
  l.hidden = hidden;
}
// початкові написи й кольори — як були в розмітці LVGL
static void init_model(Model &m) {
  memset(&m, 0, sizeof m);
  const uint32_t TX = 0xE8EEF2, DM = 0xB4C0CA, BL = 0x3498DB, RD = 0xE74C3C, YE = 0xF1C40F, GR = 0x2ECC71;
  for (auto &l : m.L) init_label(l, "", TX);
  init_label(m.L[T_CLOCK], "--:--", TX);
  init_label(m.L[T_DATE], "", DM);
  init_label(m.L[T_SB_TMR_IC], "\U000F0151", BL, true);
  init_label(m.L[T_SB_TMR], "", BL, true);
  init_label(m.L[T_SB_ROOM_IC], "\U000F050F", DM, true);
  init_label(m.L[T_SB_ROOM], "", TX, true);
  init_label(m.L[T_IC_ALARM], "\U000F078F", RD, true);
  init_label(m.L[T_IC_GRID], "\U000F0241", TX, true);
  init_label(m.L[T_IC_RADIO], "\U000F0439", TX, true);   // Т105: радіо (видно, лише коли ввімкнене)
  init_label(m.L[T_IC_MIC], "\U000F036C", DM, true);
  init_label(m.L[T_IC_BT], "\U000F00AF", YE, true);
  init_label(m.L[T_IC_WIFI], "\U000F05AA", RD);
  init_label(m.L[T_SOC_SUB], "заряд", DM);
  init_label(m.L[T_SOC_SUB2], "", DM);
  init_label(m.L[T_LBL_BATT], "", DM);
  init_label(m.L[T_IC_GRID_N], "\U000F0D3E", DM);
  init_label(m.L[T_LB_GRID], "—", DM);
  init_label(m.L[T_LB_HOUSE], "—", TX);
  init_label(m.L[T_IC_BATT_N], "\U000F0079", TX);
  init_label(m.L[T_LB_BATT_N], "—", TX);
  init_label(m.L[T_LB_MODE], "", DM);
  init_label(m.L[T_BM_STATE], "", DM);
  init_label(m.L[T_BM_P], "—", TX);
  init_label(m.L[T_BC_BAL_IC], "\U000F04E1", BL, true);
  init_label(m.L[T_BC_DL], "", DM);
  for (int i = T_BC_V1; i <= T_BM_SW; i++) init_label(m.L[i], "—", TX);
  init_label(m.L[T_BO_HEAD], "BMS не на зв’язку", RD);
  for (int i = T_BO_R1; i <= T_BO_R3; i++) init_label(m.L[i], "—", TX);
  init_label(m.L[T_BO_HINT], "", DM);
  init_label(m.L[T_AL_ICON], "\U000F0565", GR);
  init_label(m.L[T_AL_TITLE], "Тривога: —", TX);
  init_label(m.L[T_W_TEMP], "—", TX);
  init_label(m.L[T_W_COND], "—", TX);
  init_label(m.L[T_W_MORE], "", DM);
  init_label(m.L[T_BTN_LIGHT_IC], "\U000F0336", TX);
  init_label(m.L[T_LB_LIGHT_BR], "—", DM);
  init_label(m.L[T_BTN_MIC_LBL], "Говорити", TX);
  init_label(m.L[T_SV_H], "--", TX);
  init_label(m.L[T_SV_M], "--", TX);
  init_label(m.L[T_SV_DATE], "", DM);
  init_label(m.L[T_SV_WTEMP], "—", TX);
  init_label(m.L[T_SV_WCOND], "", DM);
  init_label(m.L[T_SV_ROOM], "", TX);
  for (int j = 0; j < 3; j++) {
    init_label(m.L[T_FP_L0 + j], "", DM);
    init_label(m.L[T_FP_P0 + j], "", BL);
  }
  for (int i = 0; i < 6; i++) {
    init_label(m.L[T_FP_H0 + i], "", DM);
    init_label(m.L[T_FH_T0 + i], "", DM);
  }
  for (int j = 0; j < 4; j++) {
    init_label(m.L[T_FD_N0 + j], "", DM);
    init_label(m.L[T_FD_P0 + j], "", DM);
  }
  static const uint32_t fcd_col[6] = {DM, TX, TX, DM, BL, TX};
  for (int i = 0; i < 48; i++) init_label(m.L[T_FCD_C0 + i], "", fcd_col[i % 6]);
  init_label(m.L[T_VA_ICON], "\U000F036C", TX);
  init_label(m.L[T_CAL_HINT], "", DM);
  init_label(m.L[T_ST_NOW], "", DM);
  init_label(m.L[T_ST_SUM], "", DM);
  init_label(m.L[T_ST_CAP], "", DM);
  init_label(m.L[T_ST_TOT], "", TX);
  init_label(m.L[T_ST_G], "", TX);
  init_label(m.L[T_ST_B], "", TX);
  m.st_sel = 6;
  for (int i = 0; i < 7; i++) {
    init_label(m.L[T_ST_D0 + i], "", DM);
    init_label(m.L[T_ST_V0 + i], "", TX);
    m.st_h[i] = NAN;
    m.st_g[i] = NAN;
    m.st_b[i] = NAN;
  }
  m.soc = NAN;
  for (auto &n : m.N) n.v = NAN;
  m.flags = F_ANIM;
  m.va_phase = 6;
}

static bool ensure() {
  auto &s = S();
  if (s.live != nullptr) return true;
  s.live = (Model *) heap_caps_malloc(sizeof(Model), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  s.snap = (Model *) heap_caps_malloc(sizeof(Model), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (s.live == nullptr || s.snap == nullptr) return false;
  init_model(*s.live);
  memcpy(s.snap, s.live, sizeof(Model));
  s.snap->ver = 0xFFFFFFFFu;   // перший кадр — повний
  s.mx = xSemaphoreCreateMutex();
  s.actq = xQueueCreate(16, sizeof(Act));
  s.touchq = xQueueCreate(32, sizeof(Tev));
  return s.mx != nullptr;
}

static void wake_task() {
  auto &s = S();
  if (s.task != nullptr) xTaskNotifyGive(s.task);
}

// ================================================================ «Графіки» (18.11, Т170 крок 3)
// Окремо від моделі: модель копіюється цілком при кожній зміні (кадр), а дні — ~18 КБ, змінюються раз на хвилину. Пише
// задача карти (log_data), читає задача дисплея — свою копію бере, лише коли номер змінився (log_take).
struct LogStore {
  SemaphoreHandle_t mx{nullptr};
  LogDay *live{nullptr}, *snap{nullptr};
  int n_live{0}, st_live{LOG_NONE}, n_snap{0}, st_snap{LOG_NONE};
  uint32_t ver{0}, ver_snap{0};
};
static LogStore &LS() {
  static LogStore s;
  return s;
}
static bool log_ensure() {
  auto &l = LS();
  if (l.mx == nullptr) l.mx = xSemaphoreCreateMutex();
  if (l.live == nullptr) l.live = (LogDay *) heap_caps_calloc(LOG_DAYS, sizeof(LogDay), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (l.snap == nullptr) l.snap = (LogDay *) heap_caps_calloc(LOG_DAYS, sizeof(LogDay), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  return l.mx != nullptr && l.live != nullptr && l.snap != nullptr;
}
void log_data(const LogDay *days, int n, int state) {
  if (!log_ensure()) return;
  auto &l = LS();
  if (n > LOG_DAYS) n = LOG_DAYS;
  if (n < 0) n = 0;
  xSemaphoreTake(l.mx, portMAX_DELAY);
  if (days != nullptr && n > 0) memcpy(l.live, days, sizeof(LogDay) * n);
  l.n_live = n;
  l.st_live = state;
  l.ver++;
  xSemaphoreGive(l.mx);
  wake_task();
}
void log_state(int state) {
  if (!log_ensure()) return;
  auto &l = LS();
  xSemaphoreTake(l.mx, portMAX_DELAY);
  // «читаю» поверх уже готових даних не показувати — оновлення щохвилини не має блимати
  const bool keep = state == LOG_READING && l.st_live == LOG_READY;
  const bool ch = !keep && l.st_live != state;
  if (ch) {
    l.st_live = state;
    l.ver++;
  }
  xSemaphoreGive(l.mx);
  if (ch) wake_task();
}
// задача дисплея: свіжа копія (true — змінилась)
static bool log_take() {
  auto &l = LS();
  if (l.mx == nullptr || l.ver == l.ver_snap) return false;
  xSemaphoreTake(l.mx, portMAX_DELAY);
  if (l.n_live > 0) memcpy(l.snap, l.live, sizeof(LogDay) * l.n_live);
  l.n_snap = l.n_live;
  l.st_snap = l.st_live;
  l.ver_snap = l.ver;
  xSemaphoreGive(l.mx);
  return true;
}
const LogDay *log_view(int &n, int &state) {
  auto &l = LS();
  n = l.n_snap;
  state = l.st_snap;
  return l.snap;
}
// консоль «lg demo»: вигаданий місяць — відключення за графіком (двічі на добу по 4 год, зсув щодня), заряд падає без світла
// й росте зі світлом, напруга 205…245 В з провалами ввечері; кілька днів без записів (панель вимкнена) — перевірка знімком
void log_demo() {
  static LogDay *d = nullptr;
  if (d == nullptr) d = (LogDay *) heap_caps_calloc(LOG_DAYS, sizeof(LogDay), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (d == nullptr) return;
  uint32_t rnd = 12345;
  auto rn = [&rnd](int m) {
    rnd = rnd * 1103515245u + 12345u;
    return (int) ((rnd >> 16) % (uint32_t) m);
  };
  for (int i = 0; i < LOG_DAYS; i++) {
    LogDay &x = d[i];
    x = LogDay{};
    x.y = 2026;
    x.mo = i < 13 ? 10 : 11;          // 19.10…18.11
    x.d = i < 13 ? 19 + i : i - 12;
    x.wd = (uint8_t) ((1 + i) % 7);   // 19.10.2026 — понеділок
    if (i == 5 || i == 6 || i == 20) continue;   // панель вимкнена — днів немає
    x.has = 1;
    float soc = 80;
    const int sh = (i * 2) % 12;      // зсув графіка відключень, год
    for (int k = 0; k < 144; k++) {
      if (i == LOG_DAYS - 1 && k > 90) break;   // сьогодні — до 15:10
      const int hh = k / 6;
      const bool out = ((hh + 24 - sh) % 12) < 4;   // 4 год без світла кожні 12
      const bool unk = i == 12 && hh >= 9 && hh < 14;   // HA не на зв'язку
      if (!unk) (out ? x.off[k] : x.on[k]) = 10;
      LogHour &h = x.h[hh];
      soc += out ? -2.2f : 1.6f;
      soc = soc < 8 ? 8 : (soc > 100 ? 100 : soc);
      const uint8_t s = (uint8_t) lroundf(soc);
      if (h.s_min == 255 || s < h.s_min) h.s_min = s;
      if (h.s_max == 255 || s > h.s_max) h.s_max = s;
      h.s_last = s;
      if (!out && !unk) {
        const int v = 228 + rn(14) - ((hh >= 18 && hh <= 21) ? 18 + rn(12) : 0);
        if (h.v_min == 0 || v < h.v_min) h.v_min = (uint16_t) v;
        if (v > h.v_max) h.v_max = (uint16_t) v;
        if (v < 207) h.lo = (uint8_t) std::min(60, h.lo + 10);
      }
      (out ? h.e_out : h.e_in) += out ? 70 : 55;
    }
  }
  log_data(d, LOG_DAYS, LOG_READY);
}

// зміна моделі під замком; f повертає true, якщо щось змінилось
template<class Fn> static void edit(Fn f) {
  if (!ensure()) return;
  auto &s = S();
  xSemaphoreTake(s.mx, portMAX_DELAY);
  const bool ch = f(*s.live);
  if (ch) s.live->ver++;
  xSemaphoreGive(s.mx);
  if (ch) wake_task();
}
static bool cpy(char *dst, size_t cap, const char *src) {
  if (src == nullptr) src = "";
  if (strncmp(dst, src, cap - 1) == 0 && strlen(src) < cap) return false;
  // не рвати символ UTF-8 на межі
  size_t n = strlen(src);
  if (n >= cap) {
    n = cap - 1;
    while (n > 0 && ((uint8_t) src[n] & 0xC0) == 0x80) n--;
  }
  memcpy(dst, src, n);
  dst[n] = 0;
  return true;
}

// ================================================================ для YAML
void txt(uint16_t id, const char *s) {
  if (id >= T_COUNT) return;
  edit([&](Model &m) { return cpy(m.L[id].t, sizeof m.L[id].t, s); });
}
void col(uint16_t id, uint32_t rgb) {
  if (id >= T_COUNT) return;
  edit([&](Model &m) {
    if (m.L[id].col == rgb) return false;
    m.L[id].col = rgb;
    return true;
  });
}
void hide(uint16_t id, bool h) {
  if (id >= T_COUNT) return;
  edit([&](Model &m) {
    if ((bool) m.L[id].hidden == h) return false;
    m.L[id].hidden = h;
    return true;
  });
}
void pulse(uint16_t id, bool on, uint8_t lo, uint16_t ms) {
  if (id >= T_COUNT) return;
  edit([&](Model &m) {
    const uint8_t plo = on ? (lo == 0 ? 1 : lo) : 0;
    const uint16_t pms = on ? ms : 0;
    if (m.L[id].plo == plo && m.L[id].pms == pms) return false;
    m.L[id].plo = plo;
    m.L[id].pms = pms;
    return true;
  });
}
void bounce(uint16_t id) {
  if (id >= T_COUNT) return;
  edit([&](Model &m) {
    m.L[id].bounce++;
    return true;
  });
}
void num(uint8_t id, float v, int dec, const char *unit, bool plus) {
  if (id >= N_COUNT) return;
  edit([&](Model &m) {
    NumM &n = m.N[id];
    bool ch = n.dec != dec || n.plus != (uint8_t) plus;
    n.dec = (int8_t) dec;
    n.plus = plus;
    ch |= cpy(n.unit, sizeof n.unit, unit);
    if (!(std::isnan(v) && std::isnan(n.v)) && v != n.v) {
      n.v = v;
      ch = true;
    }
    return ch;
  });
}
void flag(uint32_t f, bool on) {
  edit([&](Model &m) {
    const uint32_t nf = on ? (m.flags | f) : (m.flags & ~f);
    if (nf == m.flags) return false;
    m.flags = nf;
    return true;
  });
}
bool flag(uint32_t f) {
  if (!ensure()) return false;
  return (S().live->flags & f) != 0;
}
void battery(bool show, int pct, bool power, bool low, bool full) {
  edit([&](Model &m) {
    const uint8_t s = show ? 1 : 0, p = power ? 1 : 0, l = low ? 1 : 0, f = (full && power) ? 1 : 0;
    const int8_t c = (int8_t) (pct < 0 ? 0 : (pct > 100 ? 100 : pct));
    if (m.bat_show == s && m.bat_pct == c && m.bat_pwr == p && m.bat_low == l && m.bat_full == f) return false;
    m.bat_show = s;
    m.bat_pct = c;
    m.bat_pwr = p;
    m.bat_low = l;
    m.bat_full = f;
    return true;
  });
}
void lowbat_screen(bool on) {
  edit([&](Model &m) {
    const uint8_t v = on ? 1 : 0;
    if (m.lowbat == v) return false;
    m.lowbat = v;
    return true;
  });
}
void ota_screen(uint8_t stage, float pct, uint8_t src, int err) {
  if (stage != OTA_OFF) {   // Т160: слід (див. OtaTrace)
    if (g_otr.magic != OTA_TR_MAGIC || g_otr.stage == OTA_OFF) {
      memset(&g_otr, 0, sizeof g_otr);
      g_otr.magic = OTA_TR_MAGIC;
      g_otr.t_call = millis();
      auto &s = S();
      g_otr.menu = s.hooks.active != nullptr && s.hooks.active();
    }
    g_otr.calls++;
    g_otr.src = src;
    g_otr.stage = stage;
    if (pct >= 0) g_otr.pct_set = (uint8_t) (pct > 100 ? 100 : pct);
  } else if (g_otr.magic == OTA_TR_MAGIC) {
    g_otr.stage = OTA_OFF;
  }
  edit([&](Model &m) {
    const uint8_t p = pct < 0 ? m.ota_pct : (uint8_t) (pct > 100 ? 100 : pct);
    if (m.ota == stage && m.ota_pct == p && m.ota_src == src && m.ota_err == err && m.ota_kind == 0) return false;
    if ((m.ota == OTA_OFF || m.ota_kind != 0) && stage != OTA_OFF) m.ota_t0 = millis();
    m.ota = stage;
    m.ota_pct = p;
    m.ota_src = src;
    m.ota_err = (int16_t) err;
    m.ota_kind = 0;   // Т171: оновлення прошивки бере екран і в підготовки карти
    return true;
  });
}
void job_screen(uint8_t stage, float pct, const std::string &sub, const std::string &line) {
  edit([&](Model &m) {
    if (m.ota != OTA_OFF && m.ota_kind == 0) return false;   // іде оновлення прошивки — екран його
    const uint8_t p = pct < 0 ? m.ota_pct : (uint8_t) (pct > 100 ? 100 : pct);
    bool ch = m.ota != stage || m.ota_pct != p || m.ota_kind != 1;
    if (m.ota == OTA_OFF && stage != OTA_OFF) m.ota_t0 = millis();
    m.ota = stage;
    m.ota_pct = p;
    m.ota_src = 0;
    m.ota_err = 0;
    m.ota_kind = stage == OTA_OFF ? 0 : 1;
    ch |= cpy(m.ota_sub, sizeof m.ota_sub, sub.c_str());
    ch |= cpy(m.ota_line, sizeof m.ota_line, line.c_str());
    return ch;
  });
}
void charge_screen(int level) {   // Model::lowbat: 2 + кадр
  edit([&](Model &m) {
    const uint8_t v = level < 0 ? 0 : (uint8_t) (2 + (level > lowbat::CHG_SEGS ? lowbat::CHG_SEGS : level));
    if (m.lowbat == v) return false;
    m.lowbat = v;
    return true;
  });
}
void soc(float pct) {
  edit([&](Model &m) {
    if ((std::isnan(pct) && std::isnan(m.soc)) || pct == m.soc) return false;
    m.soc = pct;
    return true;
  });
}
void charge(int dir, float soc_pct, float power_w) {
  edit([&](Model &m) {
    if (m.cdir == dir && m.csoc == soc_pct && m.cw == power_w) return false;
    m.cdir = (int8_t) dir;
    m.csoc = soc_pct;
    m.cw = power_w;
    return true;
  });
}
void lane(int i, bool on, float watts, uint32_t rgb) {
  if (i < 0 || i > 2) return;
  edit([&](Model &m) {
    if (m.lon[i] == (uint8_t) on && m.lw[i] == watts && m.lcol[i] == rgb) return false;
    m.lon[i] = on;
    m.lw[i] = watts;
    m.lcol[i] = rgb;
    return true;
  });
}
void cell(int i, float pct, uint32_t rgb) {
  if (i < 0 || i > 5) return;
  edit([&](Model &m) {
    if (m.cell[i] == pct && m.ccol[i] == rgb) return false;
    m.cell[i] = pct;
    m.ccol[i] = rgb;
    return true;
  });
}
void light(int pct) {
  edit([&](Model &m) {
    if (m.light_pct == pct) return false;
    m.light_pct = pct;
    return true;
  });
}
void scene(uint8_t sc, const std::string &cond) {
  if (sc >= SC_COUNT) return;
  edit([&](Model &m) { return cpy(m.sc[sc], sizeof m.sc[sc], cond.c_str()); });
}
void voice(int phase, const std::string &text) {
  edit([&](Model &m) {
    bool ch = m.va_phase != phase;
    m.va_phase = (int8_t) phase;
    ch |= cpy(m.va_txt, sizeof m.va_txt, text.c_str());
    return ch;
  });
}
void msg(const std::string &title, const std::string &text, bool repeat) {
  edit([&](Model &m) {
    cpy(m.msg_title, sizeof m.msg_title, title.c_str());
    cpy(m.msg_text, sizeof m.msg_text, text.c_str());
    m.msg_rep = repeat;
    m.msg_on = 1;
    m.msg_seq++;
    return true;
  });
}
void ask(const std::string &title, const std::string &text, const char *yes, const char *no) {
  edit([&](Model &m) {
    cpy(m.msg_title, sizeof m.msg_title, title.c_str());
    cpy(m.msg_text, sizeof m.msg_text, text.c_str());
    cpy(m.msg_yes, sizeof m.msg_yes, yes);
    cpy(m.msg_no, sizeof m.msg_no, no);
    m.msg_rep = 2;
    m.msg_on = 1;
    m.msg_seq++;
    return true;
  });
}
bool msg_question() { return ensure() && S().live->msg_on && S().live->msg_rep == 2; }
void msg_text(const std::string &text) {
  edit([&](Model &m) { return cpy(m.msg_text, sizeof m.msg_text, text.c_str()); });
}
void msg_hide() {
  edit([&](Model &m) {
    if (!m.msg_on) return false;
    m.msg_on = 0;
    return true;
  });
}
bool msg_shown() { return ensure() && S().live->msg_on; }
std::string msg_title_str() {
  if (!ensure()) return "";
  xSemaphoreTake(S().mx, portMAX_DELAY);
  std::string r = S().live->msg_title;
  xSemaphoreGive(S().mx);
  return r;
}
std::string msg_text_str() {
  if (!ensure()) return "";
  xSemaphoreTake(S().mx, portMAX_DELAY);
  std::string r = S().live->msg_text;
  xSemaphoreGive(S().mx);
  return r;
}
void bars(int n, const float *house, const float *grid, const float *batt) {
  if (n < 0) n = 0;
  if (n > 7) n = 7;
  edit([&](Model &m) {
    bool ch = m.st_n != n;
    for (int i = 0; i < 7; i++) {
      const float h = i < n ? house[i] : NAN, g = i < n ? grid[i] : NAN, b = i < n ? batt[i] : NAN;
      if (!(std::isnan(h) && std::isnan(m.st_h[i])) && h != m.st_h[i]) { m.st_h[i] = h; ch = true; }
      if (!(std::isnan(g) && std::isnan(m.st_g[i])) && g != m.st_g[i]) { m.st_g[i] = g; ch = true; }
      if (!(std::isnan(b) && std::isnan(m.st_b[i])) && b != m.st_b[i]) { m.st_b[i] = b; ch = true; }
    }
    m.st_n = (uint8_t) n;
    return ch;
  });
}
void stats_sel(int i) {
  if (i < 0) i = 0;
  if (i > 6) i = 6;
  edit([&](Model &m) {
    if (m.st_sel == i) return false;
    m.st_sel = (uint8_t) i;
    return true;
  });
}
void cal(bool on, int step) {
  char hint[64];
  snprintf(hint, sizeof hint, "Торкніться центру хрестика (%d з 4)", step + 1);
  edit([&](Model &m) {
    bool ch = m.cal_on != (uint8_t) on || m.cal_step != step;
    m.cal_on = on;
    m.cal_step = (int8_t) step;
    ch |= cpy(m.L[T_CAL_HINT].t, sizeof m.L[T_CAL_HINT].t, hint);
    return ch;
  });
}

// ---------------------------------------------------------------- погода: значок, назва, коротко
struct WxInfo {
  const char *k, *name, *icon, *shrt;
};
static const WxInfo WX[] = {
    {"clear-night", "ясно", "\U000F0594", "ясно"},
    {"cloudy", "хмарно", "\U000F0590", "хмарно"},
    {"exceptional", "небезпечно", "\U000F0026", "небезпечно"},
    {"fog", "туман", "\U000F0591", "туман"},
    {"hail", "град", "\U000F0592", "град"},
    {"lightning", "гроза", "\U000F0593", "гроза"},
    {"lightning-rainy", "гроза з дощем", "\U000F067E", "гроза, дощ"},
    {"partlycloudy", "мінлива хмарність", "\U000F0595", "мінливо"},
    {"pouring", "злива", "\U000F0596", "злива"},
    {"rainy", "дощ", "\U000F0597", "дощ"},
    {"snowy", "сніг", "\U000F0598", "сніг"},
    {"snowy-rainy", "сніг з дощем", "\U000F067F", "мокрий сніг"},
    {"sunny", "сонячно", "\U000F0599", "сонячно"},
    {"windy", "вітер", "\U000F059D", "вітер"},
    {"windy-variant", "вітер, хмари", "\U000F059E", "вітер"},
};
static const WxInfo *wx_find(const std::string &w) {
  for (auto &e : WX)
    if (w == e.k) return &e;
  return nullptr;
}
const char *wx_icon(const std::string &w) {
  auto *e = wx_find(w);
  return e ? e->icon : "\U000F0A39";
}
const char *wx_name(const std::string &w) {
  auto *e = wx_find(w);
  return e ? e->name : "";
}
const char *wx_short(const std::string &w) {
  auto *e = wx_find(w);
  return e ? e->shrt : "";
}

static std::vector<std::string> split(const std::string &s, char sep, bool skip_empty) {
  std::vector<std::string> out;
  size_t a = 0;
  while (a <= s.size()) {
    size_t b = s.find(sep, a);
    if (b == std::string::npos) b = s.size();
    if (!skip_empty || b > a) out.push_back(s.substr(a, b - a));
    a = b + 1;
  }
  return out;
}
void fcd(const std::string &title, const std::string &data) {
  auto rows = split(data, ';', true);
  std::string cells[48];
  for (int i = 0; i < 8; i++) {
    std::vector<std::string> f;
    if (i < (int) rows.size()) f = split(rows[i], '|', false);
    const bool ok = f.size() >= 5;
    std::string pr = ok ? f[3] : "";
    if (ok && (pr == "0.0" || pr == "0")) pr = "—";
    else if (ok) {
      for (auto &ch : pr)
        if (ch == '.') ch = ',';
      pr += " мм";
    }
    cells[i * 6 + 0] = ok ? f[0] + ":00" : (i == 0 && rows.empty() ? "по годинах даних немає" : "");
    cells[i * 6 + 1] = ok ? wx_icon(f[1]) : "";
    cells[i * 6 + 2] = ok ? f[2] + "°" : "";
    cells[i * 6 + 3] = ok ? wx_short(f[1]) : "";
    cells[i * 6 + 4] = pr;
    cells[i * 6 + 5] = ok ? f[4] + " м/с" : "";
  }
  edit([&](Model &m) {
    bool ch = cpy(m.L[T_FCD_TITLE].t, sizeof m.L[T_FCD_TITLE].t, title.c_str());
    for (int i = 0; i < 48; i++) ch |= cpy(m.L[T_FCD_C0 + i].t, sizeof m.L[0].t, cells[i].c_str());
    return ch;
  });
}

int page() { return S().req_page.load(); }
static bool page_ok(int p) {
  return p == PG_ENERGY || p == PG_BMS || p == PG_HOME || p == PG_BMSMORE || p == PG_SAVER || p == PG_FC || p == PG_FCD ||
         p == PG_STATS || p == PG_LOG;
}
void go(int idx) {
  if (!page_ok(idx)) return;
  S().req_fade = false;
  S().req_page = idx;
  wake_task();
}
void show_saver() {
  S().req_fade = true;
  S().req_page = PG_SAVER;
  wake_task();
}
uint32_t idle_ms() { return millis() - S().last_touch.load(); }
void pace(uint8_t ms) { S().pace_ms = ms < 12 ? 12 : ms; }
void activity() { S().last_touch = millis(); }
void on_action(ActionFn f) { S().act = std::move(f); }
void set_menu_hooks(const MenuHooks &h) { S().hooks = h; }
void menu_closed() {
  S().menu_closed = true;
}
Lcd *lcd() { return &S().lcd; }

static void post(int act, int arg) {
  Act a{act, arg};
  if (S().actq != nullptr) xQueueSend(S().actq, &a, 0);
}

// дотик із touch_latch (головний цикл): відкрите меню забирає дотик цілком, інакше — у чергу задачі дисплея
static bool touch_ext(uint8_t kind, int16_t x, int16_t y) {
  auto &s = S();
  // 17.11 (Т171): екран ходу (підготовка карти; прошивка) закриває все — дотик нікуди не йде: під ним відкрилось би меню
  // чи вікно (а меню малює себе поверх екрана ходу)
  const bool cover = s.live != nullptr && s.live->ota != OTA_OFF;
  if (kind == 1) {
    activity();
    if (cover) return true;
    s.menu_touch = s.hooks.touch != nullptr && s.hooks.touch(1, x, y);
    if (s.menu_touch) return true;
  } else if (s.menu_touch) {
    s.hooks.touch(kind, x, y);
    if (kind == 3) s.menu_touch = false;
    return true;
  } else if (cover) {
    return true;
  }
  Tev e{kind, x, y, millis()};
  if (s.touchq != nullptr) xQueueSend(s.touchq, &e, 0);
  wake_task();
  return true;
}

// ================================================================ задача дисплея
static View V;
struct Tr {
  uint8_t kind{TR_NONE};
  int from{0}, to{0};
  uint32_t t0{0}, ms{240};
  float nav0{20}, nav1{20};
  bool first{true};
};
static Tr TRN;
static bool g_full = true;
// ділянки, що змінились у моделі (перемалювати наступним кадром)
static Rect g_pend[64];
static int g_npend = 0;
static void pend(const Rect &r) {
  if (r.empty()) return;
  if (g_npend < 64) g_pend[g_npend++] = r;
  else g_full = true;
}
// тягнуті значення (твіни)
struct Tw {
  float from{0}, to{0};
  uint32_t t0{0}, ms{0};
  bool on{false};
};
static Tw tw_soc, tw_num[N_COUNT], tw_cell[6];
static float lane_speed[3]{}, lane_target[3]{};
static float c_speed{0}, c_target{0};
static uint32_t last_anim_t{0};
// дотик
static int t_id = W_NONE;
static int16_t t_x0, t_y0, t_x, t_y;
static uint32_t t_t0;
static bool t_moved = false, t_down = false;
static constexpr int CLICK_LIMIT = 24, SWIPE_MIN = 48;

static float tw_val(Tw &t, uint32_t now) {
  if (!t.on) return t.to;
  const float k = t.ms ? (float) (now - t.t0) / (float) t.ms : 1.0f;
  if (k >= 1) {
    t.on = false;
    return t.to;
  }
  return t.from + (t.to - t.from) * ease_out(k);
}
static void tw_go(Tw &t, float from, float to, uint32_t ms, uint32_t now) {
  t.from = from;
  t.to = to;
  t.t0 = now;
  t.ms = ms;
  t.on = from != to;
}
static int nav_index(int p) { return (p == PG_STATS || p == PG_LOG) ? 3 : (p == PG_BMSMORE ? 1 : ((p == PG_FC || p == PG_FCD || p == PG_SAVER) ? 2 : (p > 2 ? NAV_N - 1 : p))); }
static float nav_x_of(int p) {   // смужка 40 точок посередині вкладки
  const int i = nav_index(p);
  return nav_x0(i) + (nav_w(i) - 40) / 2.0f;
}

// модель змінилась: нові цілі для плавних змін
static void on_model(const Model &m, const Model &old, uint32_t now) {
  // значок розряду на весь екран — і назад: усе заново й без звірки з відбитками плиток (18:42 перший показ після запуску
  // лишив частину сторінки: відбитки не відповідали екрану, і ці плитки вважались «уже такими»)
  if (m.lowbat != old.lowbat || m.ota != old.ota) {
    g_full = true;
    S().strips.invalidate();
    if (m.ota != OTA_OFF && old.ota == OTA_OFF) {   // Т160: нове оновлення — хід з початку
      V.ota_disp = m.ota_pct;
      V.ota_rate = 0;
      V.ota_tk = now;
      V.ota_pk = m.ota_pct;
      V.ota_dp = V.ota_dw = -1;
    }
  }
  // 16.11 (Т160, власник: «в информационной строке хода прошивки артефакты в виде наплыва зон цифр друг на друга»):
  // відсоток змінився — раніше перемальовувався лише рядок секунд, і на цифрах лишалась суміш старих і нових (плитки, що
  // зачіпали рядок секунд, — нові, решта — старі; знімок shots/t160-before-55.png: «10 %» → «55 %» дало «50 %»).
  // Тепер: ціль для рівного ходу (step_anims), ділянки відсотка й смуги — у кадрі (frame)
  if (m.ota != OTA_OFF && m.ota_pct != old.ota_pct) {
    if (m.ota_pct + 5 < V.ota_disp) {   // новий хід нижче показаного (нова спроба, перевірка з консолі) — одразу туди
      V.ota_disp = m.ota_pct;
      V.ota_rate = 0;
    } else if (V.ota_pk > 0 && m.ota_pct > V.ota_pk && now - V.ota_tk >= 300) {
      // швидкість — з двох сусідніх повідомлень (перше після початку не рахується: туди входить з'єднання), згладжено
      const float r = (float) (m.ota_pct - V.ota_pk) / (float) (now - V.ota_tk);
      V.ota_rate = V.ota_rate > 0 ? V.ota_rate * 0.6f + r * 0.4f : r;
    }
    V.ota_pk = m.ota_pct;
    V.ota_tk = now;
  }
  if (m.ota != OTA_OFF && (m.ota_err != old.ota_err || m.ota_src != old.ota_src)) g_full = true;
  // Т171: екран ходу перейшов від прошивки до карти (чи навпаки) або змінився підпис (яка карта) — усе заново
  if (m.ota != OTA_OFF && (m.ota_kind != old.ota_kind || strcmp(m.ota_sub, old.ota_sub) != 0)) {
    g_full = true;
    S().strips.invalidate();
  }
  // 16.11 (Т165, власник: «во время и после заставки индикация показывает не то что есть на самом деле»): значок
  // акумулятора змінився — перемалювати рядок стану. Раніше рядок перемальовувався лише тоді, коли в ньому щось рухалось
  // (мигання значка тривоги, голос): без тривоги значок акумулятора лишався старим до будь-якої іншої зміни в рядку
  if (m.bat_show != old.bat_show || m.bat_pct != old.bat_pct || m.bat_pwr != old.bat_pwr || m.bat_low != old.bat_low ||
      m.bat_full != old.bat_full)
    pend(Rect(0, 0, 320, 26));

  // кільце: 0,45…1,15 с від показаного (як soc_to)
  if (!(std::isnan(m.soc) && std::isnan(old.soc)) && m.soc != old.soc) {
    if (std::isnan(m.soc)) {
      tw_soc.on = false;
      V.soc = NAN;
    } else {
      const float to = fminf(fmaxf(m.soc, 0), 100), from = std::isnan(V.soc) ? 0 : V.soc;
      const float d = fabsf(to - from) * 10.0f;
      tw_go(tw_soc, from, to, 450 + (uint32_t) ((d > 1000 ? 1000 : d) * 0.7f), now);
    }
  }
  for (int i = 0; i < N_COUNT; i++) {
    const float to = m.N[i].v, cur = V.num[i];
    if (std::isnan(to)) {
      tw_num[i].on = false;
      V.num[i] = NAN;
      continue;
    }
    const float eps = 0.5f * powf(10.0f, (float) -m.N[i].dec);
    if (std::isnan(cur) || fabsf(cur - to) < eps) {
      if (!tw_num[i].on || tw_num[i].to != to) {
        tw_num[i].on = false;
        tw_num[i].to = to;
        V.num[i] = to;
      }
    } else if (!tw_num[i].on || tw_num[i].to != to) {
      tw_go(tw_num[i], cur, to, 500, now);
    }
  }
  for (int i = 0; i < 6; i++)
    if (m.cell[i] != old.cell[i]) tw_go(tw_cell[i], V.cell[i], m.cell[i], 600, now);
  // потоки й відблиск: швидкість — як lane_set / charge_fx
  for (int i = 0; i < 3; i++) {
    const float a = std::isnan(m.lw[i]) ? 0 : fabsf(m.lw[i]);
    float ms = 2600.0f - 700.0f * log10f(fmaxf(a, 50.0f) / 50.0f);
    ms = ms < 900 ? 900 : (ms > 2600 ? 2600 : ms);
    lane_target[i] = m.lon[i] ? 1.0f / ms : 0;
    if (m.lon[i] && !old.lon[i]) {
      V.lphase[i] = 0;
      lane_speed[i] = lane_target[i];
    }
  }
  {
    const float p = std::isnan(m.cw) ? 100.0f : fabsf(m.cw);
    float ms = 5200.0f / (1.0f + p / 700.0f);
    if (ms < 1800) ms = 1800;
    c_target = 1.0f / ms;
    const int dir = (m.cdir == 0 || std::isnan(m.csoc) || m.csoc < 3) ? 0 : m.cdir;
    if (dir != 0 && V.cdir == 0) {
      V.cphase = 0;
      c_speed = c_target;
    }
    V.cdir = dir;
  }
  if (!V.sl_drag && (int32_t) (now - V.sl_hold) >= 0) V.light_pct = m.light_pct;
  // вікна
  if (m.msg_seq != old.msg_seq && m.msg_on) {
    V.msg.want = true;
    V.msg_t0 = now;
  }
  if (!m.msg_on) V.msg.want = false;
  V.fcb.want = (m.flags & F_FCBOX) != 0;
  const bool va = m.va_phase >= 1 && m.va_phase <= 4;
  if (m.va_phase != old.va_phase) {
    V.va_t0 = now;
    V.va_txt_t0 = now;
  }
  if (strcmp(m.va_txt, old.va_txt) != 0) V.va_txt_t0 = now;
  V.va.want = va;
  if (va) V.va_phase = m.va_phase;
  // підстрибування
  for (int i = 0; i < T_COUNT; i++)
    if (m.L[i].bounce != old.L[i].bounce) V.bt0[i] = now ? now : 1;
  // Що перемалювати: лише місця, де щось змінилось (власник 07.11: ривки — щоразу, як приходило нове значення, екран
  // малювався цілком, 30 мс). Повний кадр — лише якщо змінилось «усе» (анімації, калібрування).
  if (((m.flags ^ old.flags) & F_ANIM) || m.cal_on != old.cal_on || (m.cal_on && m.cal_step != old.cal_step)) {
    g_full = true;
    return;
  }
  const int pg = V.page;
  auto ovl_on = [](int w) { return (w == 0 ? V.msg.a : (w == 1 ? V.fcb.a : V.va.a)) > 0.001f; };
  for (int i = 0; i < T_COUNT; i++) {
    const Label &a = m.L[i], &b = old.L[i];
    if (a.col == b.col && a.hidden == b.hidden && a.plo == b.plo && a.pms == b.pms && strcmp(a.t, b.t) == 0) continue;
    if (i <= T_IC_WIFI) {   // рядок стану розкладається цілком (значки праворуч, дата/кімната ховаються, коли тісно)
      pend(Rect(0, 0, 320, 26));
      if (i == T_IC_RADIO) pend(Rect((int16_t) nav_x0(NAV_RADIO), 196, (int16_t) nav_w(NAV_RADIO), 44));   // вкладка «Радіо» — кольором стану
      continue;
    }
    // написи, що малюються не як звичайний напис (колір — від кнопки, текст — з перенесенням)
    if (i == T_BTN_LIGHT_IC) {
      if (pg == PG_HOME) pend(Rect(4, 124, 116, 40));
      continue;
    }
    if (i == T_BO_HINT) {
      if (pg == PG_BMS) pend(Rect(20, 118, 280, 38));
      continue;
    }
    if (GEO == nullptr) {
      g_full = true;
      return;
    }
    const Geo &q = GEO[i];
    if (q.f == nullptr) continue;   // ще ніде не малювався — отже, не на екрані
    const bool here = q.where == pg || (q.where >= WH_OVL0 && q.where < WH_OVL0 + 3 && ovl_on(q.where - WH_OVL0));
    if (here) pend(runion(label_rect(q.f, q.x, q.y, q.al, q.bw, b.t), label_rect(q.f, q.x, q.y, q.al, q.bw, a.t)));
  }
  if (m.va_phase != old.va_phase) {
    pend(Rect(0, 0, 320, 26));                       // значок мікрофона
    if (pg == PG_HOME) pend(Rect(124, 124, 192, 40));   // «Говорити» / «Зупинити» і ✦
    if (V.va.a > 0.001f) pend(overlay_rect(2));
  } else if (V.va.a > 0.001f && strcmp(m.va_txt, old.va_txt) != 0) {
    pend(Rect(52, 136, 220, 50));
  }
  if (V.msg.a > 0.001f && (strcmp(m.msg_text, old.msg_text) != 0 || strcmp(m.msg_title, old.msg_title) != 0))
    pend(overlay_rect(0));
  const uint32_t df = m.flags ^ old.flags;
  switch (pg) {
    case PG_ENERGY:
      if (m.cdir != old.cdir) pend(Rect(4, 30, 144, 144));
      for (int i = 0; i < 3; i++)
        if (m.lon[i] != old.lon[i] || m.lcol[i] != old.lcol[i]) pend(Rect(152, 28, 166, 166));
      break;
    case PG_BMS:
      if (df & F_BMS_OFF) pend(Rect(0, 26, 320, 170));
      if (df & F_BO_SPIN) pend(Rect(14, 28, 292, 30));
      for (int k = 0; k < 6; k++)
        if (m.ccol[k] != old.ccol[k]) pend(Rect(200, (int16_t) (58 + 21 * k + 4), 62, 11));
      for (int k = 0; k < N_COUNT; k++)
        if (m.N[k].dec != old.N[k].dec || m.N[k].plus != old.N[k].plus || strcmp(m.N[k].unit, old.N[k].unit) != 0)
          pend(Rect(4, 26, 168, 168));
      break;
    case PG_HOME:
      if (df & F_ALARM) pend(Rect(4, 28, 312, 44));
      if (df & (F_LIGHT_ON | F_LIGHT_KNOWN)) pend(Rect(4, 124, 116, 40));
      if (df & F_ONLINE) pend(Rect(124, 124, 192, 40));
      if (m.light_pct != old.light_pct) pend(Rect(0, 166, 320, 30));
      if (strcmp(m.sc[SC_HOME], old.sc[SC_HOME]) != 0) pend(Rect(8, 76, 48, 44));
      break;
    case PG_SAVER:
      if (strcmp(m.sc[SC_SAVER], old.sc[SC_SAVER]) != 0) pend(Rect(46, 100, 72, 64));
      break;
    case PG_FC:
      for (int j = 0; j < 3; j++)
        if (strcmp(m.sc[SC_FP0 + j], old.sc[SC_FP0 + j]) != 0) pend(Rect((int16_t) (29 + 106 * j), 62, 50, 46));
      break;
    case PG_STATS:
      if (m.st_n != old.st_n || m.st_sel != old.st_sel || memcmp(m.st_h, old.st_h, sizeof m.st_h) != 0 ||
          memcmp(m.st_g, old.st_g, sizeof m.st_g) != 0 || memcmp(m.st_b, old.st_b, sizeof m.st_b) != 0)
        pend(Rect(0, 26, 320, 170));
      break;
    default: break;
  }
}

// ---------------------------------------------------------------- Т168: поява й зникнення вікон без пропусків кадрів
// 17.11 (власник: «всплывающие окна в панели дисплея появляются с пропусками кадров»). Було дві причини: (1) кожен кадр
// руху (поява 220 мс, зникнення 180) малював заново сторінку під вікном, саме вікно (шрифти, таблиця) і змішував їх —
// журнал 16.11: «один кадр вікна голосу коштує ~40 мс», тобто 4–5 кадрів на всю появу; (2) перший крок рахувався від
// останнього кадру спокою, а в спокої задача дисплея спить до 200 мс — поява одразу перестрибувала до половини й далі.
// Тепер: на початку руху — дві картинки смуг під вікном на всю ширину (PSRAM): «без вікна» і «з вікном на місці» (одна —
// з копії екрана, якщо рух почався зі спокою, друга малюється раз); кожен кадр руху — лише змішування цих двох (вікно
// трохи нижче й підіймається на 10 точок, прозорість — як і було), без сторінки й шрифтів. Перший крок — один кадр
// (16 мс), крок не довший 40 мс. Консоль: «pop 0» — по-старому (для заміру), «pop 1» — по-новому (типово); після
// кожного руху в журналі — скільки кадрів і які довгі.
struct PopCache {
  uint16_t *bg{nullptr}, *fg{nullptr};   // W × POPC_ROWS, PSRAM
  int w{-1};                             // яке вікно: 0 повідомлення, 1 прогноз, 2 голос
  bool want{false};                      // напрямок руху, для якого зроблено
  int16_t y0{0}, y1{0};                  // рядки [y0, y1) — цілі смуги
  bool valid{false};
  uint32_t build_us{0};
};
static constexpr int POPC_ROWS = 208;    // найвище вікно (прогноз 28…194 + 12) у цілих смугах — 16…208
static PopCache g_popc;
static std::atomic<bool> g_pop_new{true};
struct PopStat {
  uint32_t n{0}, sum{0}, mx{0}, t0{0}, t1{0}, build{0}, draw{0}, send{0}, wait{0};
  int w{-1};
  bool want{false}, fast{false};
};
static PopStat g_pops;
static Pop *pop_of(int w) { return w == 0 ? &V.msg : (w == 1 ? &V.fcb : &V.va); }
static bool pop_moving(const Pop &p) { return (p.want && p.a < 1) || (!p.want && p.a > 0); }
void pop_mode(bool on) {
  g_pop_new = on;
  g_popc.valid = false;
  ESP_LOGI(TAG, "Т168: поява вікон — %s", on ? "по-новому (картинки, змішування)" : "по-старому (кожен кадр — усе)");
}

// показані значення на цей кадр
static void step_anims(uint32_t now) {
  float dt = last_anim_t ? (float) (now - last_anim_t) : 16.0f;
  last_anim_t = now;
  if (dt > 100) dt = 100;   // після паузи рух продовжується, а не стрибає
  if (tw_soc.on || !std::isnan(V.soc)) {
    if (tw_soc.on) V.soc = tw_val(tw_soc, now);
  }
  for (int i = 0; i < N_COUNT; i++)
    if (tw_num[i].on) V.num[i] = tw_val(tw_num[i], now);
  for (int i = 0; i < 6; i++) V.cell[i] = tw_val(tw_cell[i], now);
  auto phase = [dt](float &ph, float &sp, float target) {
    float k = dt / 500.0f;
    if (k > 1) k = 1;
    sp += (target - sp) * k;
    ph += sp * dt;
    ph -= floorf(ph);
  };
  for (int i = 0; i < 3; i++) phase(V.lphase[i], lane_speed[i], lane_target[i]);
  if (V.cdir != 0) phase(V.cphase, c_speed, c_target);
  // вікна: поява 220 мс, зникнення 180 мс
  auto pop = [now](Pop &p, uint32_t up, uint32_t down) {
    float d = p.t ? (float) (now - p.t) : 16.0f;
    // Т168: рух зі спокою — з одного кадру (а не з часу від останнього кадру спокою, до 200 мс); крок ≤ 30 мс (кадр руху
    // ~20–25 мс, а перший, з картинками, довший — щоб після нього не було стрибка)
    const bool rest = (p.want && p.a <= 0.0f) || (!p.want && p.a >= 1.0f);
    p.fresh = rest && g_pop_new;
    if (g_pop_new) {
      if (rest) d = 16.0f;
      if (d > 30.0f) d = 30.0f;
    }
    p.t = now;
    if (p.want) p.a = fminf(1, p.a + d / up);
    else p.a = fmaxf(0, p.a - d / down);
  };
  pop(V.msg, 220, 180);
  pop(V.va, 220, 180);
  pop(V.fcb, 220, 180);
  // 16.11 (Т160): рівний хід оновлення — ціль: останній відсоток + оцінена швидкість (не далі ніж на 1,5 с вперед: далі
  // чекаємо наступного повідомлення); показане наздоганяє ціль плавно й ніколи не йде назад
  g_ota_anim = false;
  if (V.m != nullptr && V.m->ota != OTA_OFF) {
    const Model &m = *V.m;
    float target = V.ota_disp;
    if (m.ota == OTA_CHECK || m.ota == OTA_DONE) {
      target = 100.0f;
    } else if (m.ota == OTA_RECV && m.ota_kind == 1) {
      target = (float) m.ota_pct;   // Т171: підготовка карти — хід приходить часто й етапами різної швидкості: без забігання
    } else if (m.ota == OTA_RECV) {
      target = (float) V.ota_pk;
      if (V.ota_rate > 0) target += V.ota_rate * (float) std::min<uint32_t>(now - V.ota_tk, 1500);
      if (target > 99.0f) target = 99.0f;   // 100 % — коли справді прийнято (етап «перевіряю»)
    }
    if (target > V.ota_disp + 0.005f) {
      V.ota_disp += (target - V.ota_disp) * (1.0f - expf(-dt / 150.0f));
      if (target - V.ota_disp < 0.02f) V.ota_disp = target;
      g_ota_anim = true;
    }
    if (m.ota == OTA_RECV && m.ota_kind == 0 && V.ota_rate > 0 && now - V.ota_tk < 1500) g_ota_anim = true;   // ціль сама рухається
  }
  // кінець руху — ще раз перемалювати те місце (щоб не лишилось сліду)
  if (V.rip_on && V.rip_up && now - V.rip_up_t > 260) {
    V.rip_on = false;
    pend(V.rip);
  }
  for (int i = 0; i < T_COUNT; i++)
    if (V.bt0[i] && now - V.bt0[i] > 450) {
      V.bt0[i] = 0;
      if (i <= T_IC_WIFI) pend(Rect(0, 0, 320, 26));
      else if (GEO != nullptr && GEO[i].f != nullptr && V.m != nullptr) {
        const Geo &q = GEO[i];
        pend(label_rect(q.f, q.x, q.y, q.al, q.bw, V.m->L[i].t));
      }
    }
  int w = 0;
  for (Pop *p : {&V.msg, &V.fcb, &V.va}) {
    const bool done = (p->want && p->a >= 1) || (!p->want && p->a <= 0);
    if (done && !p->settled) {
      Rect r = overlay_rect(w);
      r.h += 12;
      pend(r);
    }
    p->settled = done;
    w++;
  }
  if (!V.sl_drag && V.sl_hold && (int32_t) (now - V.sl_hold) >= 0) {
    V.sl_hold = 0;
    if (V.m != nullptr) V.light_pct = V.m->light_pct;
    pend(Rect(0, 166, 320, 30));
  }
}

// чи щось рухається (тоді кадри йдуть кожні 16 мс)
static bool moving(const Model &m) {
  if (m.ota != OTA_OFF) return g_full || g_ota_anim;   // Т160: під екраном оновлення сторінка не видна — рух лише його
  if (TRN.kind != TR_NONE || tw_soc.on || V.rip_on || V.sl_drag || g_npend || g_full) return true;
  for (auto &t : tw_num)
    if (t.on) return true;
  for (auto &t : tw_cell)
    if (t.on) return true;
  for (int i = 0; i < T_COUNT; i++)
    if (V.bt0[i]) return true;
  auto popping = [](const Pop &p) { return (p.want && p.a < 1) || (!p.want && p.a > 0); };
  if (popping(V.msg) || popping(V.va) || popping(V.fcb)) return true;
  Rect r[24];
  if (status_dyn(V, r, 24) || page_dyn(V, r, 24, false) || overlay_dyn(V, r, 24)) return true;
  return false;
}

// ---------------------------------------------------------------- малювання кадру
// 16.11 (Т155): екран оновлення прошивки — значок, назва, звідки, відсоток великими цифрами, смуга, етап і скільки йде,
// підказка. Колір: синій — іде, зелений — готово, червоний — помилка.
static const char *ota_err_text(int e) {   // коротко: рядок «Не вдалося: …» має влазити в 300 точок
  switch (e) {
    case 0x80: return "невідомий файл";
    case 0x81: return "запис не почався";
    case 0x82: return "невірний ключ";
    case 0x83: return "збій запису";
    case 0x84: return "збій завершення";
    case 0x89: return "замало місця";
    case 0x8A: return "немає розділу";
    case 0x8B: return "збій перевірки";
    case 0xFF: return "зв'язок перервався";
    default: return nullptr;
  }
}
static void draw_ota(Gfx &g, View &v) {
  const Model &m = *v.m;
  // 17.11 23:3x (власник: «окно с прошивкой на черном фоне должно быть, а не на сером»): тло — чорне C_PAGE (було C_BG
  // 0x0E1216 — на екрані сіре); смуга ходу лишається на сірій доріжці C_CARD
  g.fill(0, 0, 320, 240, C_PAGE);
  const bool fail = m.ota == OTA_FAIL, done = m.ota == OTA_DONE, job = m.ota_kind == 1;
  const uint16_t acc = fail ? C_RED : (done ? C_GREEN : C_BLUE);
  // Т171: підготовка карти пам'яті — значок карти (U+F0479 «sd») замість завантаження
  text(g, F.big, 160, 14, fail ? "\U000F0028" : (done ? "\U000F05E0" : (job ? "\U000F0479" : "\U000F01DA")), acc, AL_C);
  text(g, F.m, 160, 62, job ? "Підготовка карти пам'яті" : "Оновлення прошивки", C_TEXT, AL_C);
  text(g, F.s, 160, 84, job ? m.ota_sub : (m.ota_src ? "з Home Assistant" : "з комп'ютера в мережі"), C_DIM, AL_C);
  char b[96];
  // Т160: показаний відсоток — рівний хід (step_anims), а не останнє повідомлення
  const float d = v.ota_disp < 0 ? 0.0f : (v.ota_disp > 100 ? 100.0f : v.ota_disp);
  snprintf(b, sizeof b, "%u %%", (unsigned) d);
  text(g, F.xl, 160, 102, b, C_TEXT, AL_C);
  const int bx = OTA_BX, by = 154, bw = OTA_BW, bh = 12;
  g.box(bx, by, bw, bh, 6, C_CARD);
  const int fw = (int) ((float) bw * d / 100.0f);
  if (fw > 0) g.box(bx, by, fw < bh ? bh : fw, bh, 6, acc);
  if (job) {   // Т171: рядок етапу — від задачі карти (що саме робиться й скільки), підказка — що робити власникові
    text(g, F.m, 10, 176, m.ota_line, fail ? C_RED : C_TEXT, AL_C, 300);
    text(g, F.s, 160, 206,
         fail ? "Ще раз: Налаштування — Карта пам'яті" : (done ? "Карта готова — вікно закриється саме" : "Не виймайте карту"),
         C_DIM, AL_C);
    return;
  }
  const unsigned sec = m.ota_t0 ? (unsigned) ((v.now - m.ota_t0) / 1000) : 0;
  switch (m.ota) {
    case OTA_RECV: snprintf(b, sizeof b, "Приймаю й записую · %u с", sec); break;
    case OTA_CHECK: snprintf(b, sizeof b, "Перевіряю й завершую · %u с", sec); break;
    case OTA_DONE: snprintf(b, sizeof b, "Готово за %u с — перезапуск…", sec); break;
    default: {
      const char *t = ota_err_text(m.ota_err);
      if (t != nullptr) snprintf(b, sizeof b, "Не вдалося: %s", t);
      else snprintf(b, sizeof b, "Не вдалося (код %d)", (int) m.ota_err);
    }
  }
  text(g, F.m, 10, 176, b, fail ? C_RED : C_TEXT, AL_C, 300);
  text(g, F.s, 160, 206, fail ? "Працює попередня прошивка" : "Не вимикайте живлення", C_DIM, AL_C);
}

static void draw_all(Gfx &g) {
  auto &s = S();
  if (V.m->ota) {   // 16.11 (Т155): оновлення прошивки — увесь екран
    draw_ota(g, V);
    return;
  }
  if (V.m->lowbat) {   // 15.11: сон при розряді — лише значок (як без прошивки на дотик уві сні)
    g.fill(0, 0, 320, 240, c565(lowbat::ICON_BG));
    if (V.m->lowbat == 1) {
      for (int i = 0; i < lowbat::ICON_N; i++) {
        const auto &r = lowbat::ICON[i];
        g.fill(r.x, r.y, r.w, r.h, c565(r.rgb));
      }
      return;
    }
    // 15.11, 23:4x: кадр анімації зарядки (як без прошивки: корпус, поділки, облямівка й блискавка поверх)
    for (int i = 0; i < lowbat::FRAME_N; i++) {
      const auto &r = lowbat::ICON[i];
      g.fill(r.x, r.y, r.w, r.h, c565(r.rgb));
    }
    const int lit = V.m->lowbat - 2;
    for (int k = 0; k < lit && k < lowbat::CHG_SEGS; k++) {
      const auto &r = lowbat::CHG_SEG[k];
      g.fill(r.x, r.y, r.w, r.h, c565(r.rgb));
    }
    for (int y = lowbat::BOLT_Y0 - lowbat::HALO; y < lowbat::BOLT_Y1 + lowbat::HALO; y++) {
      int a, b;
      if (lowbat::halo_row(y, a, b)) g.fill(a, y, b - a, 1, c565(lowbat::ICON_BG));
      if (lowbat::bolt_row(y, a, b)) g.fill(a, y, b - a, 1, c565(lowbat::CHG_BOLT));
    }
    return;
  }
  // Т168: кадр руху вікна — лише змішування двох картинок (смуга цілком у них, без переходу між сторінками)
  if (g_popc.valid && g_pop_new && TRN.kind == TR_NONE) {
    const Rect cc = g.clipRect();
    Pop &p = *pop_of(g_popc.w);
    if (cc.y >= g_popc.y0 && cc.y + cc.h <= g_popc.y1 && cc.w > 0 && pop_moving(p) && p.want == g_popc.want) {
      const float e = ease_out(p.a);
      const int dy = (int) lroundf((1 - e) * 10.0f);   // вікно нижче на dy і підіймається, як і було
      // змішування на місці: 32 ступені прозорості, усі три канали одним множенням (Gfx::blend — виклик і три ділення)
      const uint32_t a32 = (uint32_t) lroundf(e * 32.0f), b32 = 32 - a32;
      const Rect r = overlay_rect(g_popc.w);
      int16_t tx, ty, tw;
      uint16_t *px = g.raw(tx, ty, tw);
      const int x0 = cc.x, x1 = cc.x + cc.w;
      const int wx0 = std::max<int>(r.x, x0), wx1 = std::min<int>(r.x + r.w, x1);
      for (int y = cc.y; y < cc.y + cc.h; y++) {
        const uint16_t *bg = g_popc.bg + (y - g_popc.y0) * W;
        uint16_t *d = px + (y - ty) * tw + (x0 - tx);
        memcpy(d, bg + x0, (size_t) (x1 - x0) * 2);
        const int sy = y - dy;   // рядок вікна (на місці), що зараз тут
        if (sy < r.y || sy >= r.y + r.h || wx1 <= wx0) continue;
        const uint16_t *fg = g_popc.fg + (sy - g_popc.y0) * W;
        for (int x = wx0; x < wx1; x++) {
          const uint32_t b = (bg[x] | ((uint32_t) bg[x] << 16)) & 0x07E0F81Fu;
          const uint32_t f = (fg[x] | ((uint32_t) fg[x] << 16)) & 0x07E0F81Fu;
          const uint32_t m = ((f * a32 + b * b32) >> 5) & 0x07E0F81Fu;
          d[x - x0] = (uint16_t) (m | (m >> 16));
        }
      }
      return;
    }
  }
  const Rect c = g.clipRect();
  // сторінка
  if (g.visible(0, 26, 320, 170)) {
    // Т169: під непрозорим вікном сторінки не видно — у рядках без заокруглених кутів вікна лише поля обабіч
    int ox0 = -1, ox1 = -1;
    if (g_scr_new) {
      static const uint8_t RAD[3] = {12, 12, 14};
      for (int w = 0; w < 3 && ox0 < 0; w++) {
        if (pop_of(w)->a < 0.999f) continue;
        const Rect r = overlay_rect(w);
        if (c.y >= r.y + RAD[w] && c.y + c.h <= r.y + r.h - RAD[w]) {
          ox0 = r.x;
          ox1 = r.x + r.w;
        }
      }
    }
    if (ox0 < 0) {
      g.fill(0, 26, 320, 170, C_PAGE);
      draw_page(g, V, V.page);
    } else {
      for (int k = 0; k < 2; k++) {
        const int x0 = k == 0 ? c.x : std::max<int>(c.x, ox1), x1 = k == 0 ? std::min<int>(c.x + c.w, ox0) : c.x + c.w;
        if (x1 <= x0) continue;
        const Rect prev = g.narrow((int16_t) (x0 - g.ox()), (int16_t) (c.y - g.oy()), (int16_t) (x1 - x0), c.h);
        g.fill(0, 26, 320, 170, C_PAGE);
        draw_page(g, V, V.page);
        g.restore(prev);
      }
    }
  }
  draw_status(g, V);
  draw_nav(g, V);
  // вікна (порядок шарів LVGL: повідомлення, прогноз, голос): повністю видимі — просто зверху; ті, що
  // з'являються чи зникають, — окремим шаром із прозорістю, трохи знизу
  for (int w = 0; w < 3; w++) {
    const float a = w == 0 ? V.msg.a : (w == 1 ? V.fcb.a : V.va.a);
    if (a <= 0.001f) continue;
    Rect r = overlay_rect(w);
    if (!g.visible(r.x, r.y, r.w, r.h + 12)) continue;
    if (a >= 0.999f || s.ovl == nullptr) {
      draw_overlay_one(g, V, w);
      continue;
    }
    const int x0 = std::max<int>(r.x, c.x), y0 = std::max<int>(r.y, c.y);
    const int x1 = std::min<int>(r.x + r.w, c.x + c.w), y1 = std::min<int>(r.y + r.h + 12, c.y + c.h);
    if (x1 <= x0 || y1 <= y0) continue;
    // те, що під вікном, — убік; вікно — поверх (трохи нижче); потім старе → нове з прозорістю
    int16_t tx, ty, tw;
    uint16_t *px = g.raw(tx, ty, tw);
    for (int y = y0; y < y1; y++)
      memcpy(s.ovl + (y - y0) * 320, px + (y - ty) * tw + (x0 - tx), (size_t) (x1 - x0) * 2);
    g.origin(0, (int16_t) lroundf((1 - ease_out(a)) * 10.0f));
    draw_overlay_one(g, V, w);
    g.origin(0, 0);
    const uint8_t al = (uint8_t) (ease_out(a) * 255.0f);
    for (int y = y0; y < y1; y++) {
      uint16_t *d = px + (y - ty) * tw + (x0 - tx);
      const uint16_t *o = s.ovl + (y - y0) * 320;
      for (int x = 0; x < x1 - x0; x++) d[x] = Gfx::blend(o[x], d[x], al);
    }
  }
  if (V.m->cal_on) draw_overlays(g, V, false, false, false, true);
  // хвиля від дотику — зверху на натиснутому
  if (V.rip_on) {
    const uint32_t now = V.now;
    const uint32_t start = V.rip_t0 + 60;
    if ((int32_t) (now - start) >= 0) {
      float k = (now - start) / 280.0f;
      const float e = ease_out(k);
      const float dxm = std::max(V.rip_x - V.rip.x, V.rip.x + V.rip.w - V.rip_x);
      const float dym = std::max(V.rip_y - V.rip.y, V.rip.y + V.rip.h - V.rip_y);
      const float rmax = sqrtf(dxm * dxm + dym * dym) + 2;
      const float rad = 8 + (rmax - 8) * e;
      int a = 58;
      if (V.rip_up) {
        const int32_t up = now - V.rip_up_t;
        a = up >= 260 ? 0 : (int) (58 * (1 - up / 260.0f));
      }
      if (a > 0) g.lighten(V.rip, V.rip_r, V.rip_x, V.rip_y, rad, (uint8_t) a);
    }
  }
}

// плитки, що зачіпає прямокутник, — у маску смуг (біт = плитка 32×16)
static void mark(uint16_t *mask, const Rect &r) {
  if (r.empty()) return;
  int x0 = r.x < 0 ? 0 : r.x, y0 = r.y < 0 ? 0 : r.y;
  int x1 = r.x + r.w, y1 = r.y + r.h;
  if (x1 > W) x1 = W;
  if (y1 > H) y1 = H;
  if (x1 <= x0 || y1 <= y0) return;
  const int t0 = x0 / TW, t1 = (x1 - 1) / TW;
  const uint16_t bits = (uint16_t) (((1u << (t1 - t0 + 1)) - 1) << t0);
  for (int st = y0 / SH; st <= (y1 - 1) / SH; st++) mask[st] |= bits;
}
// Т168: на початку руху вікна — картинки «без вікна» і «з вікном на місці» для смуг під ним (раз на рух). Повертає,
// яке вікно рухається (−1 — жодне; якщо рухаються кілька — картинок немає, кадри малюються по-старому).
static int pop_cache_prepare() {
  auto &s = S();
  int w = -1, cnt = 0;
  for (int i = 0; i < 3; i++)
    if (pop_moving(*pop_of(i))) {
      if (w < 0) w = i;
      cnt++;
    }
  if (w < 0) {
    g_popc.valid = false;
    return -1;
  }
  if (!g_pop_new || cnt != 1 || V.m->ota || V.m->lowbat || V.m->cal_on || TRN.kind != TR_NONE) {
    g_popc.valid = false;
    return w;
  }
  Pop &p = *pop_of(w);
  if (g_popc.valid && g_popc.w == w && g_popc.want == p.want) return w;   // картинки для цього руху вже є
  if (g_popc.bg == nullptr) {
    g_popc.bg = (uint16_t *) heap_caps_malloc((size_t) W * POPC_ROWS * 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    g_popc.fg = (uint16_t *) heap_caps_malloc((size_t) W * POPC_ROWS * 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (g_popc.bg == nullptr || g_popc.fg == nullptr) {
      ESP_LOGW(TAG, "Т168: немає пам'яті для картинок вікна — поява по-старому");
      g_pop_new = false;
      return w;
    }
  }
  const Rect r = overlay_rect(w);
  const int y0 = (r.y / SH) * SH, y1 = std::min(H, ((r.y + r.h + 12 + SH - 1) / SH) * SH);
  if (y1 - y0 > POPC_ROWS) {
    g_popc.valid = false;
    return w;
  }
  const int64_t t0 = esp_timer_get_time();
  g_popc.valid = false;   // поки малюємо — draw_all звичайним шляхом
  // кінець руху, який зараз на екрані (рух почався зі спокою, копія екрана справна), — з копії екрана
  const bool from_screen = p.fresh && s.strips.valid && s.lcd.fb() != nullptr;
  const int keep = from_screen ? (p.want ? 0 : 1) : -1;   // 0 — «без вікна» вже на екрані, 1 — «з вікном»
  if (keep >= 0) {
    uint16_t *dst = keep == 0 ? g_popc.bg : g_popc.fg;
    memcpy(dst, s.lcd.fb() + y0 * W, (size_t) W * (y1 - y0) * 2);
  }
  s.lcd.wait_all();   // смуга 0 вільна
  const float a_keep = p.a;
  const int rows = std::max<int>(1, (int) (s.lcd.strip_px() / W));
  // інших вікон на екрані немає — «з вікном» = «без вікна» (з екрана) + лише це вікно поверх, без сторінки
  bool others = V.m->cal_on;
  for (int i = 0; i < 3; i++)
    if (i != w && pop_of(i)->a > 0.001f) others = true;
  for (int pass = 0; pass < 2; pass++) {
    if (pass == keep) continue;
    p.a = pass == 0 ? 0.0f : 1.0f;   // 0 — без вікна, 1 — вікно на місці, непрозоре
    uint16_t *dst = pass == 0 ? g_popc.bg : g_popc.fg;
    const bool win_only = pass == 1 && keep == 0 && !others;
    for (int y = y0; y < y1; y += rows) {
      const int hh = std::min(rows, y1 - y);
      uint16_t *buf = s.lcd.strip(0);
      Gfx g;
      g.target(buf, 0, (int16_t) y, (int16_t) W, (int16_t) hh);
      if (win_only) {
        memcpy(buf, g_popc.bg + (y - y0) * W, (size_t) W * hh * 2);
        draw_overlay_one(g, V, w);
      } else {
        draw_all(g);
      }
      memcpy(dst + (y - y0) * W, buf, (size_t) W * hh * 2);
    }
  }
  p.a = a_keep;
  g_popc.w = w;
  g_popc.want = p.want;
  g_popc.y0 = (int16_t) y0;
  g_popc.y1 = (int16_t) y1;
  g_popc.valid = true;
  g_popc.build_us = (uint32_t) (esp_timer_get_time() - t0);
  return w;
}

// Т168: облік кадрів руху вікна; рух скінчився — рядок у журнал
static void pop_stat(int pw, uint32_t us, uint32_t draw, uint32_t send, uint32_t wait, uint32_t now) {
  if (pw >= 0) {
    g_pops.draw += draw;
    g_pops.send += send;
    g_pops.wait += wait;
    if (g_pops.n == 0 || g_pops.w != pw) {
      g_pops = PopStat();
      g_pops.w = pw;
      g_pops.want = pop_of(pw)->want;
      g_pops.t0 = now;
      g_pops.fast = g_pop_new && g_popc.valid;
      g_pops.build = g_popc.valid ? g_popc.build_us : 0;
    }
    g_pops.n++;
    g_pops.sum += us;
    if (us > g_pops.mx) g_pops.mx = us;
    g_pops.t1 = now;
    return;
  }
  if (g_pops.n == 0) return;
  // коротко: довший рядок журнал обрізає (кирилиця — 2 байти на літеру)
  static const char *const NM[] = {"повід", "прогн", "голос"};
  const uint32_t ms = g_pops.t1 - g_pops.t0;
  ESP_LOGI(TAG, "Т168 %s %s: %u кадр/%u мс %.0f/с, кадр %.1f/%.1f (мал %.1f пос %.1f шина %.1f), підгот %.1f, %s",
           NM[g_pops.w], g_pops.want ? "поява" : "зникн", (unsigned) g_pops.n, (unsigned) ms,
           ms > 0 ? (g_pops.n - 1) * 1000.0f / (float) ms : 0.0f, g_pops.sum / 1000.0f / g_pops.n, g_pops.mx / 1000.0f,
           g_pops.draw / 1000.0f / g_pops.n, g_pops.send / 1000.0f / g_pops.n, g_pops.wait / 1000.0f / g_pops.n,
           g_pops.build / 1000.0f, g_pops.fast ? "нов" : "стар");
  g_pops = PopStat();
}

// Т169: облік кадрів, поки вікно повідомлення відкрите й прокручується: щокадру — час і проміжок від попереднього кадру
// (саме великий проміжок видно як «гальмує»); раз на 6 с — рядок у журнал
struct ScrStat {
  uint32_t n{0}, sum{0}, mx{0}, t0{0}, last{0}, gap{0};
};
static ScrStat g_scrs;
void scroll_mode(bool on) {
  g_scr_new = on;
  ESP_LOGI(TAG, "Т169: прокрутка вікна — %s", on ? "по-новому (картинка вмісту, без сторінки під вікном)" : "по-старому");
}
static void scroll_stat(uint32_t us, uint32_t now) {
  const bool on = V.m != nullptr && !V.m->ota && V.msg.a >= 0.999f && msg_scrolling(V);
  if (on) {
    if (g_scrs.n == 0) g_scrs.t0 = now;
    else if (now - g_scrs.last > g_scrs.gap) g_scrs.gap = now - g_scrs.last;
    g_scrs.n++;
    g_scrs.sum += us;
    if (us > g_scrs.mx) g_scrs.mx = us;
    g_scrs.last = now;
    if (now - g_scrs.t0 < 6000) return;
  }
  if (g_scrs.n < 2) {
    g_scrs = ScrStat();
    return;
  }
  const uint32_t ms = g_scrs.last - g_scrs.t0;
  ESP_LOGI(TAG, "Т169 прокр: %u кадр/%u мс %.0f/с, кадр %.1f/%.1f мс, розрив до %u мс, %s", (unsigned) g_scrs.n,
           (unsigned) ms, ms > 0 ? (g_scrs.n - 1) * 1000.0f / (float) ms : 0.0f, g_scrs.sum / 1000.0f / g_scrs.n,
           g_scrs.mx / 1000.0f, (unsigned) g_scrs.gap, g_scr_new ? "нов" : "стар");
  g_scrs = ScrStat();
}

// рядки екрана як є (рядок стану, кнопки сторінок під час переходу): намалювати в смугу → у копію екрана → на екран
static void render_rows(int y, int h) {
  auto &s = S();
  const int rows = (int) (s.lcd.strip_px() / W);
  for (int yy = y; yy < y + h; yy += rows) {
    const int hh = std::min(rows, y + h - yy);
    uint16_t *buf = s.strips.take();
    Gfx g;
    g.target(buf, 0, (int16_t) yy, (int16_t) W, (int16_t) hh);
    draw_all(g);
    memcpy(s.lcd.fb() + yy * W, buf, (size_t) W * hh * 2);
    s.strips.put(0, yy, W, hh, buf);
  }
}

static void start_transition(int to, bool fade, uint32_t now) {
  auto &s = S();
  TRN.from = V.page;
  TRN.to = to;
  const int from = V.page;
  const bool vert = (to == PG_BMSMORE && from == PG_BMS) || (to == PG_BMS && from == PG_BMSMORE) ||
                    (to == PG_FCD && from == PG_FC) || (to == PG_FC && from == PG_FCD);
  if (fade) TRN.kind = TR_FADE;
  else if (vert) TRN.kind = (to == PG_BMSMORE || to == PG_FCD) ? TR_UP : TR_DOWN;
  else TRN.kind = to > from ? TR_LEFT : TR_RIGHT;
  TRN.ms = fade ? 400 : 240;
  TRN.t0 = now;
  if (to == PG_STATS) V.st_t0 = now + TRN.ms;   // стовпчики виростають, коли сторінка вже доїхала
  // старий екран — уже є (копія екрана); нова сторінка — малюється один раз (рухомі прикраси — у початковому стані)
  // вхід на сторінку: кільце й заряд BMS лічать з нуля (як при вході в LVGL-версії)
  if (to == PG_ENERGY && !std::isnan(V.m->soc)) {
    V.soc = 0;
    tw_soc.on = false;
  }
  if ((to == PG_BMS || to == PG_BMSMORE) && !std::isnan(V.m->N[N_BM_SOC].v)) {
    V.num[N_BM_SOC] = 0;
    tw_num[N_BM_SOC].on = false;
  }
  V.page = to;
  const int64_t p0 = esp_timer_get_time();
  // смугами у внутрішній пам'яті (швидко), у PSRAM — лише запис готових рядків
  V.pre = true;
  for (int y = 26, k = 0; y < 196; y += SH, k ^= 1) {
    const int h = std::min(SH, 196 - y);
    uint16_t *buf = s.lcd.strip(k);
    Gfx g;
    g.target(buf, 0, (int16_t) y, (int16_t) W, (int16_t) h);
    g.fill(0, 26, 320, 170, C_PAGE);
    draw_page(g, V, to);
    memcpy(s.fb3 + y * W, buf, (size_t) W * h * 2);
  }
  V.pre = false;
  s.us_pre = (uint32_t) (esp_timer_get_time() - p0);
  TRN.first = true;
  TRN.nav0 = V.nav_x;
  TRN.nav1 = nav_x_of(to);
  V.rip_on = false;
}

static void end_transition(uint32_t now) {
  auto &s = S();
  TRN.kind = TR_NONE;
  V.nav_x = TRN.nav1;
  // на екрані — нова сторінка (смуги переходу йшли повз кадр): кадр і відбитки — такі самі
  memcpy(s.lcd.fb() + 26 * 320, s.fb3 + 26 * 320, 320 * 170 * 2);
  s.strips.rehash();
  // плавні входи — після переходу (поки їхала, сторінка стояла)
  if (V.page == PG_ENERGY && !std::isnan(V.m->soc)) {
    const float to = fminf(fmaxf(V.m->soc, 0), 100);
    tw_go(tw_soc, 0, to, 450 + (uint32_t) (to * 7.0f), now);
  }
  if ((V.page == PG_BMS || V.page == PG_BMSMORE) && !std::isnan(V.m->N[N_BM_SOC].v))
    tw_go(tw_num[N_BM_SOC], 0, V.m->N[N_BM_SOC].v, 500, now);
  // вікна йшли лише в смуги (у кадрі їх немає) — домалювати; решту (рух) допише звичайний кадр
  for (int w = 0; w < 3; w++) {
    const float o = w == 0 ? V.msg.a : (w == 1 ? V.fcb.a : V.va.a);
    if (o > 0.001f) {
      Rect r = overlay_rect(w);
      r.h += 12;
      pend(r);
    }
  }
}

// Кадр переходу: смуга сторінок складається з копії екрана (старий) і нової сторінки (fb3) зі зсувом прямо в
// смугу DMA (кадр у PSRAM не пишеться й не читається вдруге) — і одразу на екран; поки одна смуга йде шиною, друга
// складається. Вікна (якщо видно) малюються в смугу зверху. Кнопки сторінок: першим кадром — цілі (нова підсвічена),
// далі — лише рядки вказівника; рядок стану — лише якщо щось у ньому рухається.
static void transition_frame(uint32_t now) {
  auto &s = S();
  const float t = (float) (now - TRN.t0) / (float) TRN.ms;
  const float e = ease_out(t);
  const uint16_t *a = s.lcd.fb(), *b = s.fb3;
  const int Y0 = 26, HB = 170;
  const int rows = (int) (s.lcd.strip_px() / W);
  const int offx = (int) lroundf(e * W), offy = (int) lroundf(e * HB);
  const uint8_t al = (uint8_t) (e * 255);
  const bool ov = V.msg.a > 0.001f || V.fcb.a > 0.001f || V.va.a > 0.001f;
  for (int y = Y0; y < Y0 + HB; y += rows) {
    const int hh = std::min(rows, Y0 + HB - y);
    uint16_t *buf = s.strips.take();
    for (int r = 0; r < hh; r++) {
      const int yy = y + r, k = yy - Y0;
      uint16_t *d = buf + r * W;
      switch (TRN.kind) {
        case TR_LEFT:
          memcpy(d, a + yy * W + offx, (size_t) (W - offx) * 2);
          memcpy(d + W - offx, b + yy * W, (size_t) offx * 2);
          break;
        case TR_RIGHT:
          memcpy(d, b + yy * W + W - offx, (size_t) offx * 2);
          memcpy(d + offx, a + yy * W, (size_t) (W - offx) * 2);
          break;
        case TR_UP:
          memcpy(d, k + offy < HB ? a + (Y0 + k + offy) * W : b + (Y0 + k + offy - HB) * W, W * 2);
          break;
        case TR_DOWN:
          memcpy(d, k < offy ? b + (Y0 + HB - offy + k) * W : a + (Y0 + k - offy) * W, W * 2);
          break;
        default: {
          const uint16_t *ra = a + yy * W, *rb = b + yy * W;
          for (int x = 0; x < W; x++) d[x] = Gfx::blend(ra[x], rb[x], al);
        }
      }
    }
    if (ov) {
      Gfx g;
      g.target(buf, 0, (int16_t) y, (int16_t) W, (int16_t) hh);
      for (int w = 0; w < 3; w++) {
        const float o = w == 0 ? V.msg.a : (w == 1 ? V.fcb.a : V.va.a);
        if (o > 0.001f) draw_overlay_one(g, V, w);
      }
    }
    s.strips.put(0, y, W, hh, buf);
  }
  V.nav_x = TRN.nav0 + (TRN.nav1 - TRN.nav0) * e;
  render_rows(196, TRN.first ? 44 : 3);
  Rect sr[2];
  if (TRN.first || status_dyn(V, sr, 2)) render_rows(0, 26);
  TRN.first = false;
  s.slide_frames++;
  if (t >= 1) end_transition(now);
}

// ---------------------------------------------------------------- дотик (задача дисплея)
static void tap(int id) {
  switch (id) {
    case W_NAV0: post(A_NAV, 0); break;
    case W_NAV1: post(A_NAV, 1); break;
    case W_NAV2: post(A_NAV, 2); break;
    case W_NAV3: post(A_NAV, PG_STATS); break;
    case W_NAV4: post(A_RADIO, 0); break;   // «Радіо» — не сторінка: одразу екран відтворення (меню з радіо)
    case W_NAV5: post(A_NAV, 4); break;
    case W_MIC_SB:   // немає зв'язку з HA (значок «роз'єднано» на місці мікрофона) — пояснення замість розмови
      if (V.m != nullptr && V.m->va_phase == 6) {
        post(A_INFO, 5);
        break;
      }
      post(A_TALK, 0);
      break;
    case W_MIC: post(A_TALK, 0); break;
    case W_ONLINE: post(A_TALK_ONLINE, 0); break;
    case W_VA: post(A_TALK_CLOSE, 0); break;
    case W_MSG_OK: post(A_MSG_OK, 0); break;
    case W_MSG_REP: post(A_MSG_REPEAT, 0); break;
    case W_FCB: post(A_FCBOX_CLOSE, 0); break;
    case W_BMS_CARD: post(A_NAV, PG_BMSMORE); break;
    case W_BMSMORE_CARD: post(A_NAV, PG_BMS); break;
    case W_BO_BTN: post(A_BMS_RECONNECT, 0); break;
    case W_WCARD: post(A_WCARD, 0); break;
    case W_LIGHT: post(A_LIGHT, 0); break;
    case W_FC_D0:
    case W_FC_D1:
    case W_FC_D2: post(A_FC_DAY, id - W_FC_D0); break;
    case W_FC_PAGE: post(A_NAV, PG_HOME); break;
    case W_SB_TMR: post(A_INFO, 1); break;
    case W_SB_ROOM: post(A_INFO, 2); break;
    case W_SB_ALARM: post(A_NAV, PG_HOME); break;
    case W_SB_GRID: post(A_INFO, 3); break;      // вікно «Мережа»: з «Енергії» перехід на неї ж нічого не показував
    case W_SB_CLOCK: post(A_SAVER, 0); break;
    case W_SB_DATE: post(A_NAV, PG_FC); break;
    case W_SAVER: post(A_SAVER_HIDE, 0); break;
    case W_SB_BT: post(A_NAV, PG_BMS); break;
    case W_SB_WIFI: post(A_WIFI, 0); break;
    case W_SB_RADIO: post(A_RADIO, 0); break;
    case W_SB_BAT: post(A_INFO, 6); break;      // 15.11: акумулятор панелі → вікно з зарядом і станом
    case W_E_GRID: post(A_INFO, 3); break;
    // 09.11: дім → «Споживання» (зміст колишнього вікна «Дім» — угорі сторінки)
    case W_E_HOUSE: post(A_NAV, PG_STATS); break;
    case W_E_BATT: post(A_NAV, PG_BMS); break;
    case W_FCD_PAGE: post(A_NAV, PG_FC); break;
    case W_ST_LOG: post(A_NAV, PG_LOG); break;   // 18.11 (Т170, крок 3): «Графіки ›»
    default:
      if (id >= W_ST_D0 && id <= W_ST_D6) post(A_ST_SEL, id - W_ST_D0);
      // «Графіки»: що показати й за скільки — тут же, у задачі дисплея (головному циклу робити нічого); дотик по графіку —
      // підсумок цього дня, той самий день удруге — знову за весь час
      else if (id >= W_LG_M0 && id <= W_LG_M2) {
        V.lg_metric = (int8_t) (id - W_LG_M0);
        pend(Rect(0, 26, 320, 170));
      } else if (id == W_LG_P0 || id == W_LG_P1) {
        const int8_t p = (int8_t) (id - W_LG_P0);
        if (p != V.lg_period) V.lg_sel = -1;   // інший період — інші дні
        V.lg_period = p;
        pend(Rect(0, 26, 320, 170));
      } else if (id >= W_LG_D0 && id <= W_LG_D30) {
        const int8_t d = (int8_t) (id - W_LG_D0);
        V.lg_sel = V.lg_sel == d ? -1 : d;
        pend(Rect(0, 26, 320, 170));
      }
      break;
  }
}
static void swipe(int dx, int dy) {
  const int cur = V.page;
  int n = -1;
  if (cur == PG_BMS && dy < 0) n = PG_BMSMORE;
  else if (cur == PG_BMSMORE && dy > 0) n = PG_BMS;
  else if (cur <= PG_HOME && dx != 0) {
    const int k = cur - dx;
    if (k >= 0 && k <= PG_HOME) n = k;
    else if (k == PG_HOME + 1) n = PG_STATS;   // 09.11: вкладка «Споживання» — праворуч від «Дім»
  } else if (cur == PG_FC && (dx != 0 || dy != 0)) n = PG_HOME;
  else if (cur == PG_FCD && (dx != 0 || dy != 0)) n = PG_FC;
  else if (cur == PG_STATS && dx > 0) n = PG_HOME;
  else if (cur == PG_STATS && dx < 0) n = PG_LOG;    // 18.11: «Графіки» — праворуч від «Споживання»
  else if (cur == PG_LOG && dx > 0) n = PG_STATS;
  if (n >= 0) post(A_NAV, n);
}
static int slider_val(int x) {
  int v = (int) lroundf((x - 42) * 100.0f / 216.0f);
  return v < 0 ? 0 : (v > 100 ? 100 : v);
}
static void touch_events(uint32_t now) {
  auto &s = S();
  Tev e;
  while (s.touchq != nullptr && xQueueReceive(s.touchq, &e, 0) == pdTRUE) {
    if (e.kind == 1) {
      t_down = true;
      t_moved = false;
      t_x0 = t_x = e.x;
      t_y0 = t_y = e.y;
      t_t0 = e.t;
      Rect r;
      uint8_t rad = 0;
      t_id = hit(V, e.x, e.y, r, rad);
      // під час переходу — лише кнопки сторінок
      if (TRN.kind != TR_NONE && !(t_id >= W_NAV0 && t_id <= W_NAV5)) t_id = W_NONE;
      if (t_id == W_SLIDER) {
        V.sl_drag = true;
        V.light_pct = slider_val(e.x);
      } else if (t_id != W_NONE && t_id != W_MSG_BOX && t_id != W_BO_CARD && t_id != W_SAVER) {
        V.rip_on = true;
        V.rip_up = false;
        V.rip = r;
        V.rip_r = rad;
        V.rip_x = e.x;
        V.rip_y = e.y;
        V.rip_t0 = now;
      }
    } else if (e.kind == 2 && t_down) {
      t_x = e.x;
      t_y = e.y;
      if (V.sl_drag) {
        V.light_pct = slider_val(e.x);
      } else if (!t_moved && (abs(e.x - t_x0) > CLICK_LIMIT || abs(e.y - t_y0) > CLICK_LIMIT)) {
        t_moved = true;
        if (V.rip_on && !V.rip_up) {
          V.rip_up = true;
          V.rip_up_t = now;
        }
      }
    } else if (e.kind == 3 && t_down) {
      t_down = false;
      t_x = e.x;
      t_y = e.y;
      if (V.sl_drag) {
        V.sl_drag = false;
        V.light_pct = slider_val(e.x);
        V.sl_hold = now + 4000;
        post(A_LIGHT_SET, V.light_pct);
        continue;
      }
      if (V.rip_on && !V.rip_up) {
        V.rip_up = true;
        V.rip_up_t = now;
      }
      const int dx = t_x - t_x0, dy = t_y - t_y0;
      const uint32_t dur = e.t - t_t0;
      const bool moved = t_moved || abs(dx) > CLICK_LIMIT || abs(dy) > CLICK_LIMIT;
      if (!moved) {
        if (t_id != W_NONE) tap(t_id);
      } else if (dur < 700 && TRN.kind == TR_NONE) {
        if (abs(dx) >= SWIPE_MIN && abs(dx) >= 2 * abs(dy)) swipe(dx < 0 ? -1 : 1, 0);
        else if (abs(dy) >= SWIPE_MIN && abs(dy) >= 2 * abs(dx)) swipe(0, dy < 0 ? -1 : 1);
      }
      t_id = W_NONE;
    }
  }
}

// ---------------------------------------------------------------- кадр
// знімок моделі (живої → для малювання) і реакція на зміни (плавні входи тощо)
static void take_snapshot(uint32_t now) {
  auto &s = S();
  if (s.snap->ver == s.live->ver) return;
  const int64_t q0 = esp_timer_get_time();
  static Model *old = nullptr;
  if (old == nullptr) old = (Model *) heap_caps_malloc(sizeof(Model), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (old != nullptr) memcpy(old, s.snap, sizeof(Model));
  xSemaphoreTake(s.mx, portMAX_DELAY);
  memcpy(s.snap, s.live, sizeof(Model));
  xSemaphoreGive(s.mx);
  V.m = s.snap;
  if (old != nullptr) on_model(*s.snap, *old, now);
  else g_full = true;
  s.us_snap += (uint32_t) (esp_timer_get_time() - q0);
  s.n_snap++;
}

// 16.11 (Т153, власник: «в настройках и в радио те же эффекты должны быть»): меню закривається зсувом униз — кадр
// сторінок потрібен у копії екрана ДО того, як він ляже на екран. Задача дисплея (з меню, під час його кадру): свіжа
// модель, усе — смугами в копію (на екран не шле), відбитки — з неї.
void render_mirror() {
  auto &s = S();
  uint16_t *fb = s.lcd.fb();
  if (fb == nullptr) return;
  s.lcd.wait_all();
  const uint32_t now = millis();
  take_snapshot(now);
  V.m = s.snap;
  V.now = now;
  const int rows = (int) (s.lcd.strip_px() / W);
  for (int y = 0; y < H; y += rows) {
    const int hh = std::min(rows, H - y);
    uint16_t *buf = s.lcd.strip(0);
    Gfx g;
    g.target(buf, 0, (int16_t) y, (int16_t) W, (int16_t) hh);
    draw_all(g);
    memcpy(fb + y * W, buf, (size_t) W * hh * 2);
  }
  s.strips.rehash();
}

static bool frame() {
  auto &s = S();
  if (s.pause_req) {
    s.lcd.wait_all();
    s.paused = true;
    while (s.pause_req) vTaskDelay(pdMS_TO_TICKS(2));
    s.paused = false;
  }
  const uint32_t now = millis();
  // меню з радіо: поки відкрите — екран веде воно (і затемнення на відкриття/закриття)
  const bool menu_open = s.hooks.active != nullptr && s.hooks.active();
  if (menu_open || (s.hooks.fading != nullptr && s.hooks.fading())) {
    if (s.hooks.render) s.hooks.render();
  }
  if (menu_open) {
    // дотики сторінкам у цей час не йдуть
    Tev e;
    while (s.touchq != nullptr && xQueueReceive(s.touchq, &e, 0) == pdTRUE) {
    }
    t_down = false;
    V.sl_drag = false;
    return true;
  }
  if (s.menu_closed.exchange(false)) {
    s.strips.invalidate();
    g_full = true;
  }
  // знімок моделі
  take_snapshot(now);
  V.m = s.snap;
  V.now = now;
  // «Графіки»: нові дані з карти — сторінку заново (якщо вона на екрані)
  if (log_take() && V.page == PG_LOG && TRN.kind == TR_NONE) pend(Rect(0, 26, 320, 170));
  touch_events(now);
  step_anims(now);
  // перехід між сторінками
  const int req = s.req_page.load();
  if (TRN.kind == TR_NONE && req != V.page) start_transition(req, s.req_fade.exchange(false), now);
  const int64_t f0 = esp_timer_get_time();
  auto note = [&](uint32_t &n, uint32_t &sum, uint32_t &mx) {
    const uint32_t us = (uint32_t) (esp_timer_get_time() - f0);
    n++;
    sum += us;
    if (us > mx) mx = us;
  };
  if (TRN.kind != TR_NONE) {
    transition_frame(now);
    s.lcd.wait_all();
    note(s.n_tr, s.us_tr, s.mx_tr);
    return true;
  }
  // Т168: вікно з'являється чи зникає — картинки для кадрів руху (раз на рух)
  const int pw = pop_cache_prepare();
  // які плитки перемалювати: усі (дані змінились «скрізь», меню закрилось) або ті, де рух і зміни
  uint16_t mask[STRIPS] = {0};
  const bool all = g_full || !s.strips.valid;
  int nr = 0;
  if (all) {
    g_full = false;
    g_npend = 0;
    for (auto &m : mask) m = (1u << TILES) - 1;
  } else if (V.m->ota != OTA_OFF) {
    // 16.11 (Т160): екран оновлення закриває все — лише його ділянки: рядок секунд (Т155) і, коли змінились ціле відсотка
    // чи ширина смуги, — відсоток (102…150) і смуга (154…166) цілком (а не плитки, що випадково зачепили рядок секунд)
    static Rect r[2];
    int n = 0;
    r[n++] = Rect(0, 172, 320, 30);
    const int dp = (int) V.ota_disp, dw = (int) ((float) OTA_BW * V.ota_disp / 100.0f);
    if (dp != V.ota_dp || dw != V.ota_dw) {
      r[n++] = Rect(0, 100, 320, 68);
      V.ota_dp = (int16_t) dp;
      V.ota_dw = (int16_t) dw;
    }
    g_npend = 0;
    for (int i = 0; i < n; i++) {
      mark(mask, r[i]);
      s.area += (uint32_t) r[i].w * r[i].h;
    }
    nr = n;
  } else {
    static Rect r[112];
    int n = status_dyn(V, r, 112);
    n += page_dyn(V, r + n, 112 - n, true);
    n += overlay_dyn(V, r + n, 112 - n);
    if (V.rip_on && n < 112) r[n++] = V.rip;
    if (V.sl_drag && n < 112) r[n++] = Rect(0, 166, 320, 30);
    for (int i = 0; i < g_npend && n < 112; i++) r[n++] = g_pend[i];
    g_npend = 0;
    for (int i = 0; i < n; i++) {
      mark(mask, r[i]);
      s.area += (uint32_t) r[i].w * r[i].h;
    }
    nr = n;
  }
  // смуга за смугою: намалювати у внутрішню пам'ять → порівняти плитки → змінене на екран (поки йде — наступна)
  int64_t td = 0, tsend = 0, strips = 0;
  for (int st = 0; st < STRIPS; st++) {
    if (!mask[st]) continue;
    const int tx0 = __builtin_ctz(mask[st]), tx1 = 31 - __builtin_clz((uint32_t) mask[st]);
    const int64_t a0 = esp_timer_get_time();
    uint16_t *buf = s.strips.take();
    Gfx g;
    g.target(buf, (int16_t) (tx0 * TW), (int16_t) (st * SH), (int16_t) ((tx1 - tx0 + 1) * TW), SH);
    draw_all(g);
    const int64_t a1 = esp_timer_get_time();
    // Т168: і кадр руху вікна — з відбитками: send_anim (усе підряд, без відбитків) виявився повільнішим — упор у шину
    // екрана, а відбитки відсіюють незмінні плитки (рядки під вікном, однотонні місця)
    s.strips.diff_send(buf, st, tx0, tx1);
    td += a1 - a0;
    tsend += esp_timer_get_time() - a1;
    strips++;
  }
  const int64_t w0 = esp_timer_get_time();
  s.lcd.wait_all();
  pop_stat(pw, (uint32_t) (esp_timer_get_time() - f0), (uint32_t) td, (uint32_t) tsend, (uint32_t) (esp_timer_get_time() - w0),
           now);   // Т168
  scroll_stat((uint32_t) (esp_timer_get_time() - f0), now);   // Т169
  if (V.m->ota != OTA_OFF) {
    if (all) {   // повний кадр уже показав поточний відсоток і смугу
      V.ota_dp = (int16_t) V.ota_disp;
      V.ota_dw = (int16_t) ((float) OTA_BW * V.ota_disp / 100.0f);
    }
    if (strips && g_otr.magic == OTA_TR_MAGIC && V.m->ota_kind == 0) {   // Т160: слід — кадр з екраном оновлення пішов на екран
      const uint32_t t = millis();
      if (!g_otr.t_frame0) g_otr.t_frame0 = t;
      g_otr.t_frame = t;
      if (g_otr.frames < 0xFFFF) g_otr.frames++;
      g_otr.pct_drawn = (uint8_t) V.ota_disp;
    }
  }
  if (all) {
    s.strips.valid = true;
    Rect dummy[40];
    page_dyn(V, dummy, 40, true);
    note(s.n_full, s.us_full, s.mx_full);
  } else if (strips) {
    s.us_draw += (uint32_t) td;
    s.us_send += (uint32_t) tsend;
    s.us_wait += (uint32_t) (esp_timer_get_time() - w0);
    s.n_rect += (uint32_t) nr;
    note(s.n_dyn, s.us_dyn, s.mx_dyn);
  }
  return moving(*V.m);
}

// Темп кадрів — як у задачі екрана ПОТУЖНОГО РАДІО (display.cpp: ядро 0, пріоритет 4): щойно вивели кадр меню чи
// переходу — наступний за 2 мс, а раз на чверть секунди безперервного руху — 8 мс («зовсім не віддавати ядро не можна:
// прокрутка без пауз не пускала задачу простою, і сторож задач перезавантажував радіо»). Рух на сторінках — не частіше
// за 60 кадр/с. Спокій — до сигналу (дані, дотик) або 200 мс; меню без руху — раз на 10 мс, як у радіо.
// 07.11 22:5x: на ядрі 1 (там головний цикл ESPHome, звук duplex_i2s і слово-пробудження) задача екрана не давала
// їм процесора — «назад» у меню підвисало, сторож перезавантажував панель; тепер ядро 0, як у радіо.
static void task(void *) {
  auto &s = S();
  uint32_t busy_t = 0;
  for (;;) {
    const int64_t t0 = esp_timer_get_time();
    const bool busy = frame();
    const int32_t d = (int32_t) ((esp_timer_get_time() - t0) / 1000);
    s.frames++;
    const uint32_t now = millis();
    const bool fading = s.hooks.fading != nullptr && s.hooks.fading();
    const bool menu = (s.hooks.active != nullptr && s.hooks.active()) || fading;
    const bool fast = TRN.kind != TR_NONE || fading || (menu && s.hooks.animating != nullptr && s.hooks.animating());
    if (fast || (busy && !menu)) {
      if (!busy_t) busy_t = now;
      const int32_t pc = s.pace_ms.load(std::memory_order_relaxed);   // 16 мс/кадр; поки грає радіо — 50 (Т105)
      uint32_t pause = fast ? 2 : (uint32_t) (d >= pc - 2 ? 2 : pc - d);
      if (now - busy_t > 250) {
        pause = 8;
        busy_t = now;
      }
      vTaskDelay(pdMS_TO_TICKS(pause));
      ulTaskNotifyTake(pdTRUE, 0);
      continue;
    }
    busy_t = 0;
    ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(menu ? 10 : 200));
  }
}

// ================================================================ компонент
void Pui::set_fonts(font::Font *s, font::Font *m, font::Font *t, font::Font *xl, font::Font *icon, font::Font *big,
                    font::Font *wm, font::Font *wl, font::Font *wps, font::Font *wpl) {
  F.s = s;
  F.m = m;
  F.t = t;
  F.xl = xl;
  F.icon = icon;
  F.big = big;
  F.wm = wm;
  F.wl = wl;
  F.wps = wps;
  F.wpl = wpl;
}

void Pui::setup() {
  auto &s = S();
  // Т160: слід оновлення до перезапуску — забрати (лише після програмного перезапуску: при ввімкненні там сміття) й очистити
  if (g_otr.magic == OTA_TR_MAGIC && g_otr.stage != OTA_OFF && esp_reset_reason() == ESP_RST_SW) s_otr_prev = g_otr;
  g_otr.magic = 0;
  if (s_otr_prev.magic == OTA_TR_MAGIC) ESP_LOGI(TAG, "%s", ota_trace().c_str());
  if (!ensure()) {
    ESP_LOGE(TAG, "немає пам'яті під модель екрана");
    this->mark_failed();
    return;
  }
  if (!s.lcd.begin(this->cs_, this->dc_, this->hz_, this->lines_, 320, 240)) {
    this->mark_failed();
    return;
  }
  s.fb3 = (uint16_t *) heap_caps_aligned_alloc(64, 320 * 240 * 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  s.ovl = (uint16_t *) heap_caps_aligned_alloc(64, 320 * 240 * 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (s.fb3 == nullptr || s.ovl == nullptr) {
    ESP_LOGE(TAG, "немає пам'яті під кадри переходу");
    this->mark_failed();
    return;
  }
  s.strips.begin(&s.lcd, s.lcd.fb());
  ring_init();
  GEO = (Geo *) heap_caps_calloc(T_COUNT, sizeof(Geo), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);   // PSRAM: внутрішньої мало
  V.m = s.snap;
  V.page = PG_ENERGY;
  V.nav_x = nav_x_of(PG_ENERGY);
  for (auto &n : V.num) n = NAN;
  s.req_page = PG_ENERGY;
  s.last_touch = millis();
  if (this->tl_ != nullptr) {
    this->tl_->set_external(touch_ext);
    this->tl_->set_on_activity(activity);
  }
  s.ready = true;
  // як задача екрана радіо: ядро 0 (там Wi-Fi і Bluetooth — вищі пріоритети), пріоритет 4; ядро 1 лишається головному
  // циклу ESPHome, звуку (duplex_i2s) і слову-пробудженню (mww)
  // 16.11 (Т158, власник: «ассистент не реагирует на команду СТОП»): пріоритет 2 — нижче за розпізнавач слів (micro_wake_word,
  // задача «mww», пріоритет 3). З пріоритетом 4 анімації (мигання значків тривоги й «немає мережі», точки потоку на «Енергії»)
  // забирали ядро 0 — буфер слова скидався (з анімаціями 16 скидань за 35 с, без — 0), «Стоп» під час оголошення не чувся.
  xTaskCreatePinnedToCore(task, "pui", 8192, nullptr, 2, &s.task, 0);
}

void Pui::loop() {
  auto &s = S();
  Act a;
  while (s.actq != nullptr && xQueueReceive(s.actq, &a, 0) == pdTRUE) {
    if (s.act) s.act(a.act, a.arg);
  }
}

void Pui::dump_config() {
  ESP_LOGCONFIG(TAG, "Екран без LVGL (pui): кадр 320×240 у PSRAM, плитки %d×%d, смуги DMA по %d рядків", TW, SH,
                this->lines_);
}

// ================================================================ консоль
std::string perf_report() {
  auto &s = S();
  const uint32_t sl = s.slide_frames.exchange(0);
  s.frames = 0;
  s.us_sum = 0;
  s.us_max = 0;
  const uint32_t px = s.strips.sentPx, sp = s.strips.spans;
  s.strips.sentPx = 0;
  s.strips.spans = 0;
  auto avg = [](uint32_t sum, uint32_t n) { return n ? sum / n : 0u; };
  char b[420];
  snprintf(b, sizeof b,
           "pui page=%d | повних %u (сер %u, макс %u мкс) | рух %u (сер %u, макс %u; малювання %u, посилка %u, DMA %u, "
           "ділянок %u, точок/кадр %u) | знімок моделі %u раз, сер %u | перехід %u (сер %u, макс %u, нова сторінка %u) | "
           "точок %u, шматків %u | int free=%u min=%u psram=%u",
           V.page, (unsigned) s.n_full, (unsigned) avg(s.us_full, s.n_full), (unsigned) s.mx_full, (unsigned) s.n_dyn,
           (unsigned) avg(s.us_dyn, s.n_dyn), (unsigned) s.mx_dyn, (unsigned) avg(s.us_draw, s.n_dyn),
           (unsigned) avg(s.us_send, s.n_dyn), (unsigned) avg(s.us_wait, s.n_dyn), (unsigned) avg(s.n_rect, s.n_dyn),
           (unsigned) avg(s.area, s.n_dyn), (unsigned) s.n_snap, (unsigned) avg(s.us_snap, s.n_snap), (unsigned) sl,
           (unsigned) avg(s.us_tr, s.n_tr), (unsigned) s.mx_tr, (unsigned) s.us_pre, (unsigned) px, (unsigned) sp,
           (unsigned) heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
           (unsigned) heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL),
           (unsigned) heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
  s.n_full = s.us_full = s.mx_full = s.n_dyn = s.us_dyn = s.mx_dyn = s.n_tr = s.us_tr = s.mx_tr = 0;
  s.us_snap = s.n_snap = s.us_draw = s.us_send = s.us_wait = s.n_rect = s.area = 0;
  return b;
}

// 16.11 (Т160): чи показано екран оновлення (яскравість — без пригашення, settings.yaml bl_apply)
bool ota_active() {
  auto &s = S();
  return s.live != nullptr && s.live->ota != OTA_OFF;
}
std::string ota_trace() {
  const OtaTrace &t = s_otr_prev;
  if (t.magic != OTA_TR_MAGIC) return "слід оновлення: немає (цей запуск — не після оновлення з екраном оновлення)";
  char b[640];   // кирилиця — 2 байти на літеру
  snprintf(b, sizeof b,
           "слід оновлення (%s): подій екрана %u (етап %u, останній %u %%), кадрів на екран %u (останній %u %%), "
           "перший кадр через %d мс після першої події, останній — на %u-й с; меню на початку %s",
           t.src ? "з HA" : "з комп'ютера в мережі", (unsigned) t.calls, (unsigned) t.stage, (unsigned) t.pct_set,
           (unsigned) t.frames, (unsigned) t.pct_drawn, t.t_frame0 ? (int) (t.t_frame0 - t.t_call) : -1,
           t.t_frame ? (unsigned) ((t.t_frame - t.t_call) / 1000) : 0u, t.menu ? "відкрите" : "закрите");
  return b;
}

static bool pause_display() {
  auto &s = S();
  if (s.task == nullptr) return true;
  s.pause_req = true;
  xTaskNotifyGive(s.task);
  for (int i = 0; i < 250 && !s.paused; i++) delay(2);
  return s.paused;
}
static void resume_display() { S().pause_req = false; }

// 15.11, сон при розряді: малювання зупинити (задача дисплея так і лишається на паузі) і матрицю приспати
void lcd_off() {
  auto &s = S();
  if (!s.ready) return;
  pause_display();
  s.lcd.sleep_in();
}

bool read_lcd(uint16_t *out) {
  auto &s = S();
  if (!s.ready) return false;
  if (!pause_display()) {
    resume_display();
    return false;
  }
  const bool ok = s.lcd.read_lcd(0, 0, 320, 240, out);
  resume_display();
  return ok;
}

bool snapshot(uint16_t *out) {
  auto &s = S();
  if (!s.ready) return false;
  if (s.hooks.active != nullptr && s.hooks.active()) return read_lcd(out);
  if (!pause_display()) {
    resume_display();
    return false;
  }
  memcpy(out, s.lcd.fb(), 320 * 240 * 2);
  resume_display();
  return true;
}

}  // namespace esphome::pui
#endif
