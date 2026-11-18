#pragma once
// Екран панелі без LVGL (власник 07.11: «путь один — lvgl вырезать полностью … используй векторное ускорение и
// оптимизацию как в радио»; «также быстро работает графика в проекте для глухих»).
//
// Як у приймачі hearing-link (rxstrip.h) і ПОТУЖНОМУ РАДІО (m2gfx): окрема задача дисплея малює сцену в кадр у PSRAM
// згладженими примітивами m2::Gfx (дробові координати — рух без кроків по пікселю), порівнює кадр із тим, що вже на
// екрані, плитками 32×16 і шле лише змінені шматки двома смугами DMA. Переходи між сторінками — зсувом двох знімків
// (старий екран і заздалегідь намальована нова сторінка), кадри йдуть упритул. Головний цикл ESPHome нічого не
// малює: YAML лише записує дані в модель (написи, числа, прапорці), задача дисплея бере знімок моделі й малює.
// Дотики приходять із touch_latch; натиски й жести розпізнає задача дисплея, дії (перейти, увімкнути світло…)
// повертаються в головний цикл чергою — у YAML (pui::on_action).
#include <cstdint>
#include <functional>
#include <string>
#include "esphome/core/component.h"
#include "esphome/components/font/font.h"
#include "esphome/components/touch_latch/touch_latch.h"
#include "pui_lcd.h"

namespace esphome::pui {

// ---------------------------------------------------------------- сторінки (номери — як були в LVGL)
enum : int { PG_ENERGY = 0, PG_BMS = 1, PG_HOME = 2, PG_SETTINGS = 4, PG_BMSMORE = 8, PG_SAVER = 9, PG_FC = 10, PG_FCD = 11,
             PG_STATS = 12,     // 09.11: «Споживання» — 7 діб стовпчиками (дотик по дому на «Енергії»)
             PG_LOG = 13 };     // 18.11 (Т170, крок 3): «Графіки» — з чорної скриньки на карті (праворуч від «Споживання»)

// ---------------------------------------------------------------- «Графіки» (18.11, Т170 крок 3, власник: «графики и
// панели»): тиждень і місяць зі записів чорної скриньки (panel_sd рахує з файлів днів і віддає сюди). День — 144 відрізки
// по 10 хв (скільки хвилин світло було / не було; решта — невідомо: HA не на зв'язку чи панель вимкнена) і 24 години
// (заряд BMS мін/макс/останній, напруга мережі мін/макс і хвилин поза 207…253 В, енергія батареї).
struct LogHour {
  uint8_t s_min{255}, s_max{255}, s_last{255};   // заряд, %; 255 — немає
  uint8_t lo{0}, hi{0};                          // хвилин нижче 207 В / вище 253 В
  uint16_t v_min{0}, v_max{0};                   // мережа, В; 0 — немає (світла немає чи HA не на зв'язку)
  uint16_t e_in{0}, e_out{0};                    // батарея: заряджено / віддано, Вт·год
};
struct LogDay {
  uint16_t y{0};
  uint8_t mo{0}, d{0}, wd{0};                    // місяць, день, день тижня (0 — неділя)
  uint8_t has{0};                                // є хоч один щохвилинний рядок
  uint8_t on[144]{}, off[144]{};                 // хвилин зі світлом / без у кожних 10 хв
  LogHour h[24];
};
static constexpr int LOG_DAYS = 31;
// стан: 0 — ще не читали, 1 — читаю, 2 — готово, 3 — карти немає, 4 — карта не підготовлена, 6 — годинник ще не виставлено
enum : int { LOG_NONE = 0, LOG_READING = 1, LOG_READY = 2, LOG_NOCARD = 3, LOG_UNPREP = 4, LOG_NOTIME = 6 };
void log_data(const LogDay *days, int n, int state);   // n ≤ LOG_DAYS, від найстарішого до сьогодні (копіюється)
void log_state(int state);
void log_demo();                                       // консоль «lg demo»: вигадані 31 день — перевірка знімком без карти

// ---------------------------------------------------------------- написи (те, що в LVGL було label)
enum : uint16_t {
  // рядок стану
  T_CLOCK, T_DATE, T_SB_TMR_IC, T_SB_TMR, T_SB_ROOM_IC, T_SB_ROOM, T_IC_ALARM, T_IC_GRID, T_IC_RADIO, T_IC_MIC, T_IC_BT, T_IC_WIFI,
  // «Енергія»
  T_SOC_SUB, T_SOC_SUB2, T_LBL_BATT, T_IC_GRID_N, T_LB_GRID, T_LB_HOUSE, T_IC_BATT_N, T_LB_BATT_N, T_LB_MODE,
  // BMS
  T_BM_STATE, T_BM_P, T_BC_BAL_IC, T_BC_DL, T_BC_V1, T_BC_V2, T_BC_V3, T_BC_V4, T_BC_V5, T_BC_V6,
  T_BM_T, T_BM_TM, T_BM_C, T_BM_CYC, T_BM_BAL, T_BM_BT, T_BM_SW,
  // BMS не на зв'язку
  T_BO_HEAD, T_BO_R1, T_BO_R2, T_BO_R3, T_BO_HINT,
  // «Дім»
  T_AL_ICON, T_AL_TITLE, T_W_TEMP, T_W_COND, T_W_MORE, T_BTN_LIGHT_IC, T_LB_LIGHT_BR, T_BTN_MIC_LBL,
  // заставка
  T_SV_H, T_SV_M, T_SV_DATE, T_SV_WTEMP, T_SV_WCOND, T_SV_ROOM,
  // «Прогноз» (сторінка): назва дня, температура, вночі, опади — по 3; години: значок і «15 · 4°» — по 6
  T_FP_N0, T_FP_N1, T_FP_N2, T_FP_T0, T_FP_T1, T_FP_T2, T_FP_L0, T_FP_L1, T_FP_L2, T_FP_P0, T_FP_P1, T_FP_P2,
  T_FP_V0, T_FP_V1, T_FP_V2, T_FP_V3, T_FP_V4, T_FP_V5, T_FP_H0, T_FP_H1, T_FP_H2, T_FP_H3, T_FP_H4, T_FP_H5,
  // вікно прогнозу над «Дім»: години (час, значок, t) і 4 дні (назва, значок, t, опади)
  T_FH_T0, T_FH_T1, T_FH_T2, T_FH_T3, T_FH_T4, T_FH_T5, T_FH_I0, T_FH_I1, T_FH_I2, T_FH_I3, T_FH_I4, T_FH_I5,
  T_FH_V0, T_FH_V1, T_FH_V2, T_FH_V3, T_FH_V4, T_FH_V5,
  T_FD_N0, T_FD_N1, T_FD_N2, T_FD_N3, T_FD_I0, T_FD_I1, T_FD_I2, T_FD_I3, T_FD_T0, T_FD_T1, T_FD_T2, T_FD_T3,
  T_FD_P0, T_FD_P1, T_FD_P2, T_FD_P3,
  // «День по годинах»: заголовок і 8 рядків × 6 (година, значок, t, стан, опади, вітер)
  T_FCD_TITLE, T_FCD_C0, T_FCD_END = T_FCD_C0 + 48,
  // голос, калібрування
  T_VA_STATE = T_FCD_END, T_VA_ICON, T_CAL_HINT,
  // «Споживання» (09.11): зараз, підсумок, 7 днів × (назва дня, число над стовпчиком)
  T_ST_NOW, T_ST_SUM, T_ST_D0, T_ST_D6 = T_ST_D0 + 6, T_ST_V0, T_ST_V6 = T_ST_V0 + 6,
  // 10.11 (власник: «статистика в панели дисплея не информативна»): картка вибраного дня — дата, усе, мережа, батарея
  T_ST_CAP, T_ST_TOT, T_ST_G, T_ST_B,
  T_COUNT
};
// числа, що плавно перелічуються (num_to у LVGL-версії)
enum : uint8_t { N_BM_SOC, N_BM_V, N_BM_I, N_COUNT };
// прапорці
enum : uint32_t {
  F_ANIM = 1u << 0,        // «Анімації» (Б74)
  F_ALARM = 1u << 1,       // картка тривоги «дихає» червоним
  F_LIGHT_ON = 1u << 2,    // «Світло» увімкнено
  F_LIGHT_KNOWN = 1u << 3, // світильник на зв'язку
  F_MIC_ON = 1u << 4,      // «Говорити» світиться (іде розмова)
  F_BMS_OFF = 1u << 5,     // картка «BMS не на зв'язку»
  F_BO_SPIN = 1u << 6,     // крутилка на ній
  F_FCBOX = 1u << 7,       // вікно прогнозу над «Дім»
  F_ONLINE = 1u << 8,      // розмова з онлайн-помічником (кнопка ✦ на «Дім» світиться)
};
// сцени погоди (Б79): «Дім», заставка, три дні на «Прогноз»
enum : uint8_t { SC_HOME, SC_SAVER, SC_FP0, SC_FP1, SC_FP2, SC_COUNT };
// дії з екрана → головний цикл (YAML: pui::on_action)
enum : int {
  A_NAV = 1,          // arg — сторінка (4 — «Налаштування»)
  A_TALK,             // «Говорити» / значок мікрофона
  A_TALK_CLOSE,       // дотик по вікну голосу
  A_LIGHT,            // «Світло»
  A_LIGHT_SET,        // повзунок світла відпущено: arg — %
  A_WCARD,            // картка погоди
  A_FC_DAY,           // день на «Прогноз»: arg 0…2
  A_BMS_RECONNECT,    // «Перепідключити»
  A_MSG_OK,           // вікно повідомлення: OK
  A_MSG_REPEAT,       // … «Повторити»
  A_FCBOX_CLOSE,      // вікно прогнозу: закрити
  A_INFO,             // значок → вікно з подробицями: arg 1 таймер, 2 кімната, 3 мережа, 4 дім, 5 немає HA, 6 акумулятор панелі
  A_WIFI,             // значок Wi-Fi → меню «Wi-Fi»
  A_SAVER,            // годинник у рядку стану → заставка (великий годинник)
  A_SAVER_HIDE,       // дотик по заставці (не по кнопках) → назад на сторінку, з якої вона з'явилась
  A_TALK_ONLINE,      // кнопка ✦ на «Дім» — онлайн-помічник (конвеєр «Розумний»), удруге — зупинити
  A_ST_SEL,           // «Споживання»: дотик по стовпчику дня — arg 0…6
  A_RADIO,            // Т105: значок радіо в рядку стану → меню «Радіо»
};

// ---------------------------------------------------------------- для YAML (головний цикл)
void txt(uint16_t id, const char *s);
inline void txt(uint16_t id, const std::string &s) { txt(id, s.c_str()); }
void col(uint16_t id, uint32_t rgb);
void hide(uint16_t id, bool h);
void pulse(uint16_t id, bool on, uint8_t lo = 70, uint16_t ms = 650);   // «дихання» прозорістю (lo — нижня, 0…255)
void bounce(uint16_t id);                                                // одноразове підстрибування (подія)
void num(uint8_t id, float v, int dec, const char *unit, bool plus = false);
void flag(uint32_t f, bool on);
bool flag(uint32_t f);
void soc(float pct);                                     // кільце заряду (NAN — невідомо)
void charge(int dir, float soc_pct, float power_w);       // відблиск, що біжить по кільцю
void lane(int i, bool on, float watts, uint32_t rgb);     // потоки енергії: 0 мережа→дім, 1 мережа→батарея, 2 батарея→дім
void cell(int i, float pct, uint32_t rgb);                // стовпчик комірки 0…5
void light(int pct);                                      // повзунок світла (якщо його не тягнуть)
void scene(uint8_t sc, const std::string &cond);          // погода сценою
void voice(int phase, const std::string &text);           // 0 чекаю, 1 слухаю, 2 думаю, 3 відповідаю, 4 помилка, 5/6 — немає
void msg(const std::string &title, const std::string &text, bool repeat = true);   // вікно (repeat — кнопка «Повторити»)
void msg_text(const std::string &text);                   // лише текст (вікно лишається)
void msg_hide();
bool msg_shown();
// 17.11 (Т171): вікно-питання — те саме вікно, кнопки «yes» (червона, ліворуч; дія A_MSG_REPEAT) і «no» (праворуч, на
// місці OK; дія A_MSG_OK). Що робити — вирішує той, хто питав (ha-panel.yaml: msg_question() у цих діях)
void ask(const std::string &title, const std::string &text, const char *yes, const char *no);
bool msg_question();   // показане вікно — питання
std::string msg_title_str();
std::string msg_text_str();
void fcd(const std::string &title, const std::string &data);   // «День по годинах»: рядки «год|стан|t|опади|вітер;…»
void cal(bool on, int step);                              // калібрування: хрестик step (0…3)
void bars(int n, const float *house, const float *grid, const float *batt);   // «Споживання»: n ≤ 7 діб, кВт·год (NAN — немає)
void stats_sel(int i);                                    // «Споживання»: вибраний день (підсвітка стовпчика)
// 15.11: акумулятор самої панелі (esphome/panel_battery.h — код ПОТУЖНОГО РАДІО): значок у рядку стану ліворуч від Wi-Fi.
// show — показувати; pct — заряд 0…100; power — живлення ззовні (зелена блискавка); low — сідає (червоний)
// full — заряджено (власник 15.11: «после полного заряда, должен измениться индикатор батареи на питание от usb»):
// замість акумулятора з блискавкою — значок USB
void battery(bool show, int pct, bool power, bool low, bool full = false);
// 15.11, сон при розряді (components/lowbat_guard): увесь екран — значок розрядженого акумулятора (ті самі прямокутники,
// що малюються без прошивки на дотик уві сні — lowbat_logic.h ICON); lcd_off — зупинити малювання й приспати матрицю
// (DISPOFF, SLPIN) перед глибоким сном; назад не вмикається.
void lowbat_screen(bool on);
// 15.11, 23:4x: анімація зарядки на весь екран (кадр level: 0…4 поділки; −1 — прибрати) — той самий малюнок, що без
// прошивки на пробудженні від зарядки (lowbat_logic.h CHG_SEG, BOLT); тут — для перевірки знімком
void charge_screen(int level);
// 16.11 (Т155, власник: «при прошивке на дисплее должно быть видно, что идет прошивка и ход событий»): екран оновлення
// на весь екран — етап, відсоток, смуга, скільки йде, підсумок. stage — OTA_*; pct < 0 — лишити, як був; src: 0 — з
// комп'ютера в мережі (OTA ESPHome), 1 — з Home Assistant (оновлення HA); err — код помилки OTA (етап OTA_FAIL).
enum : uint8_t { OTA_OFF = 0, OTA_RECV = 1, OTA_CHECK = 2, OTA_DONE = 3, OTA_FAIL = 4 };
void ota_screen(uint8_t stage, float pct, uint8_t src, int err = 0);
// 17.11 (Т171, власник: «по нажатию которого произойдет форматирование с подробным ходом выполнения»): той самий екран
// ходу — для підготовки карти пам'яті: stage — OTA_RECV (іде), OTA_DONE, OTA_FAIL, OTA_OFF (прибрати); pct < 0 — лишити;
// sub — яка карта (під заголовком), line — етап («Форматую: 12,3 з 24,0 МБ», «Готово…», «Не вдалося…»). Поки йде
// оновлення прошивки — не втручається
void job_screen(uint8_t stage, float pct, const std::string &sub, const std::string &line);
bool ota_active();          // 16.11 (Т160): екран оновлення показано (яскравість — без пригашення)
std::string ota_trace();    // 16.11 (Т160): що показав екран під час оновлення перед цим запуском (консоль «ota trace»)
void lcd_off();

// погода: значок MDI, назва, коротко (для «по годинах»)
const char *wx_icon(const std::string &w);
const char *wx_name(const std::string &w);
const char *wx_short(const std::string &w);

// Т105 (13.11): темп кадрів анімації, мс на кадр (типово 16 ≈ 60 кадр/с; заставка з рухом забирає тоді ~2/3 ядра 0). Поки
// грає радіо — 50 (20 кадр/с): процесор — розбору звуку, слову-пробудженню й мережі. Переходи між сторінками й меню — як були.
void pace(uint8_t ms);
int page();                    // поточна сторінка (або та, куди вже йде перехід)
void go(int idx);              // перейти (зсув у бік сторінки; BMS↔подробиці, прогноз↔години — по вертикалі)
void show_saver();             // заставка — плавною появою
uint32_t idle_ms();            // з останнього дотику
void activity();               // дотик (скидає простій)
using ActionFn = std::function<void(int act, int arg)>;
void on_action(ActionFn f);

// консоль
std::string perf_report();
void pop_mode(bool on);   // Т168: поява вікон по-новому (true, типово) чи по-старому (для заміру); консоль «pop 1|0»
void scroll_mode(bool on);   // Т169: прокрутка вікна по-новому (true, типово) чи по-старому; консоль «scr 1|0»
bool snapshot(uint16_t *out);  // що зараз на екрані (кадр; при відкритому меню — читанням пам'яті екрана)
bool read_lcd(uint16_t *out);  // пам'ять самого екрана (RAMRD)

// ---------------------------------------------------------------- стик із меню радіо (components/m2menu)
struct MenuHooks {
  bool (*active)() = nullptr;                  // меню відкрите (екран веде воно)
  bool (*fading)() = nullptr;                  // меню гасне/світлішає (кадри меню ще потрібні)
  bool (*animating)() = nullptr;               // у меню щось рухається (прокрутка, накат, хвиля) — кадри впритул
  void (*render)() = nullptr;                  // кадр меню (задача дисплея)
  bool (*touch)(uint8_t, int16_t, int16_t) = nullptr;   // дотик: true — забрало меню
};
void set_menu_hooks(const MenuHooks &h);
void menu_closed();            // меню закрилось (задача дисплея): екран — знову сторінки
// 16.11 (Т153): кадр сторінок — у копію екрана, на екран не слати (меню закривається зсувом униз; задача дисплея)
void render_mirror();
Lcd *lcd();

class Pui : public Component {
 public:
  void setup() override;
  void loop() override;
  void dump_config() override;
  // після екрана (mipi_spi — ініціалізація матриці) і touch_latch
  float get_setup_priority() const override { return setup_priority::PROCESSOR - 20.0f; }
  void set_touch(touch_latch::TouchLatch *t) { tl_ = t; }
  void set_pins(int cs, int dc) { cs_ = cs; dc_ = dc; }
  void set_data_rate(uint32_t hz) { hz_ = hz; }
  void set_lines(int n) { lines_ = n; }
  void set_fonts(font::Font *s, font::Font *m, font::Font *t, font::Font *xl, font::Font *icon, font::Font *big,
                 font::Font *wm, font::Font *wl, font::Font *wps, font::Font *wpl);

 protected:
  touch_latch::TouchLatch *tl_{nullptr};
  int cs_{10}, dc_{46};
  uint32_t hz_{40000000};
  int lines_{17};
};

}  // namespace esphome::pui
