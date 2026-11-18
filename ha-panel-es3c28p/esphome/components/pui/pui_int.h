#pragma once
// Внутрішнє компонента pui: модель (що показати), стан задачі дисплея (що зараз показано й рухається), малювання.
#include <cmath>
#include <cstdint>
#include <cstring>
#include "pui.h"
#include "pui_text.h"
#include "esphome/components/m2menu/m2gfx.h"

namespace esphome::pui {

using m2::Gfx;
using m2::Rect;

// ---------------------------------------------------------------- модель (пише головний цикл під замком)
struct Label {
  char t[112];       // найдовше — підказка BMS (~110 байт UTF-8)
  uint32_t col;       // RGB888
  uint8_t hidden;
  uint8_t plo;        // «дихання»: нижня прозорість; 0 — не дихає
  uint16_t pms;       // півперіод «дихання», мс
  uint16_t bounce;    // лічильник подій «підстрибнути»
};
struct NumM {
  float v;
  int8_t dec;
  uint8_t plus;
  char unit[10];
};
struct Model {
  uint32_t ver;
  Label L[T_COUNT];
  NumM N[N_COUNT];
  float soc;
  int8_t cdir;
  float csoc, cw;
  uint8_t lon[3];
  float lw[3];
  uint32_t lcol[3];
  float cell[6];
  uint32_t ccol[6];
  uint32_t flags;
  int32_t light_pct;
  int8_t va_phase;
  char va_txt[1536];   // 08.11: відповіді онлайн-помічника до 700 знаків = до 1400 Б UTF-8 (було 320 Б ≈ 160 літер)
  char sc[SC_COUNT][20];
  char msg_title[96];
  char msg_text[640];
  uint16_t msg_seq;
  uint8_t msg_on;
  uint8_t msg_rep;      // 1 — «Повторити» (голосові сповіщення); 0 — лише OK (подробиці); 2 — питання (Т171, msg_yes/no)
  uint8_t cal_on;
  int8_t cal_step;
  float st_h[7];        // «Споживання»: усе спожите за добу, кВт·год (NAN — немає)
  float st_g[7];        // … з мережі (мережа → дім)
  float st_b[7];        // … від батареї (батарея → дім; 09.11, власник: «отдельно от батареи»)
  uint8_t st_n;
  uint8_t st_sel;       // вибраний день (картка вгорі, підсвітка стовпчика)
  // 15.11: акумулятор панелі — значок у рядку стану (як у ПОТУЖНОМУ РАДІО)
  uint8_t bat_show;
  int8_t bat_pct;
  uint8_t bat_pwr, bat_low;
  uint8_t bat_full;   // 15.11: заряджено й живлення ззовні — значок USB замість акумулятора
  uint8_t ota, ota_src, ota_pct;   // 16.11 (Т155): екран оновлення прошивки (OTA_*), звідки (0 — комп'ютер у мережі, 1 — HA), %
  int16_t ota_err;
  uint32_t ota_t0;    // коли почалось (millis)
  // 17.11 (Т171): той самий екран ходу — і для підготовки карти пам'яті (ota_kind 1): свій заголовок, підпис (ota_sub —
  // яка карта) і рядок етапу (ota_line — «Форматую: 12,3 з 24,0 МБ»); ota — етап (OTA_RECV іде, OTA_DONE, OTA_FAIL)
  uint8_t ota_kind;
  char ota_sub[64];
  char ota_line[112];
  // Т171: вікно-питання (msg_rep == 2): підписи кнопок «так» (червона, ліворуч) і «ні» (праворуч, на місці OK)
  char msg_yes[24];
  char msg_no[20];
  uint8_t lowbat;   // 15.11: весь екран — 1: значок розрядженого акумулятора (перед сном при розряді; перевірка знімком);
                      // 2…6: кадр анімації зарядки (2 + поділок; перевірка знімком — консоль «lowbat charge show»)
};
// значок акумулятора в рядку стану не напис — у переліку значків (View::sb_id) свій номер, поза T_*
static constexpr int16_t SB_BAT = 30000;

struct Fonts {
  font::Font *s{nullptr}, *m{nullptr}, *t{nullptr}, *xl{nullptr}, *icon{nullptr}, *big{nullptr};
  font::Font *wm{nullptr}, *wl{nullptr}, *wps{nullptr}, *wpl{nullptr};
};
extern Fonts F;

// ---------------------------------------------------------------- кольори панелі (ha-panel.yaml: c_*)
// Нижній рядок: NAV_N вкладок на всю ширину (320 точок; шість — по 53–54 точки), NAV_RADIO — вкладка «Радіо»
static constexpr int NAV_N = 6, NAV_RADIO = 4;
static constexpr int nav_x0(int i) { return i * 320 / NAV_N; }
static constexpr int nav_w(int i) { return nav_x0(i + 1) - nav_x0(i); }
// 17.11 23:4x (власник: «в самой программе тоже вместо серого фона (если он серый) сделай абсолютно черный фон (для
// лучшей контрастности изображения)»; о 23:53 уточнив: «полоски в меню снизу и сверху и другие элементы черными делать не
// нужно было - только фон»): C_PAGE — тло сторінок (і екрана прошивки) — чорне; усе інше як було: рядок стану й вкладки —
// C_BAR, C_BG (0x0E1216) — колір, від якого рахуються елементи (приглушені кнопки, потоки енергії)
static constexpr uint16_t C_PAGE = c565(0x000000);
static constexpr uint16_t C_BG = c565(0x0E1216), C_BAR = c565(0x161C22), C_CARD = c565(0x1C242C),
                          C_TEXT = c565(0xE8EEF2), C_DIM = c565(0xB4C0CA), C_GREEN = c565(0x2ECC71),
                          C_YELLOW = c565(0xF1C40F), C_RED = c565(0xE74C3C), C_BLUE = c565(0x3498DB),
                          C_ORANGE = c565(0xF39C12), C_TRACK = c565(0x2A333C), C_WIN = c565(0x263238),
                          C_ROW = c565(0x26313B);

// ---------------------------------------------------------------- віджети для дотику
enum : int {
  W_NONE = -1,
  // 09.11: п'ять вкладок — «Споживання» четвертою. 14.11: шість — «Радіо» п'ятою (власник: «выход на радио должен
  // быть не через настройки… а с главного меню снизу экрана отдельной пиктограммой»), «Налаштування» — шостою
  W_NAV0 = 0, W_NAV1, W_NAV2, W_NAV3, W_NAV4, W_NAV5,
  W_MIC_SB, W_VA, W_MSG_OK, W_MSG_REP, W_MSG_BOX, W_FCB,
  W_BMS_CARD, W_BMSMORE_CARD, W_BO_BTN, W_BO_CARD,
  W_WCARD, W_LIGHT, W_MIC, W_ONLINE, W_SLIDER,
  W_FC_D0, W_FC_D1, W_FC_D2, W_FC_PAGE, W_FCD_PAGE, W_SAVER,
  // значки рядка стану й схеми «Енергії» (власник 07.11 22:2x: «все значки должны быть тоже интерактивными»)
  W_SB_TMR, W_SB_ROOM, W_SB_ALARM, W_SB_GRID, W_SB_BT, W_SB_WIFI, W_SB_CLOCK, W_SB_DATE, W_SB_RADIO, W_SB_BAT,
  W_E_GRID, W_E_HOUSE, W_E_BATT,
  W_ST_D0, W_ST_D6 = W_ST_D0 + 6,   // «Споживання»: стовпчики днів (дотик — вибрати день)
  // 18.11 (Т170, крок 3): «Графіки ›» на «Споживанні»; на «Графіках» — що показати (світло, батарея, мережа), за скільки
  // (тиждень, місяць) і день (дотик по графіку — підсумок цього дня, удруге — знову за весь час)
  W_ST_LOG, W_LG_M0, W_LG_M2 = W_LG_M0 + 2, W_LG_P0, W_LG_P1, W_LG_D0, W_LG_D30 = W_LG_D0 + 30,
};

// ---------------------------------------------------------------- стан показу (лише задача дисплея)
struct Pop {
  bool want{false};      // має бути видно
  float a{0};            // 0…1 — наскільки з'явилось
  uint32_t t{0};         // останній крок
  bool settled{true};    // уже стоїть (повний кадр після кінця руху зроблено)
  bool fresh{false};     // Т168: рух щойно почався зі спокою (на екрані — один із кінців: без вікна чи з вікном)
};
// Т169: прокрутка вікна повідомлення по-новому (картинка вмісту, без сторінки під вікном); консоль «scr 0|1»
extern volatile bool g_scr_new;
struct View {
  const Model *m{nullptr};
  uint32_t now{0};
  int page{PG_HOME};
  bool pre{false};               // малюється нова сторінка для переходу (без рухомих прикрас)
  // показані значення
  float soc{NAN};                // %, NAN — «—»
  float num[N_COUNT]{};
  float cell[6]{};
  float lphase[3]{};
  float cphase{0};
  int cdir{0};
  int light_pct{0};
  bool sl_drag{false};
  uint32_t sl_hold{0};           // показувати значення з пальця до цього часу (HA ще не відповів)
  float nav_x{20};
  Pop msg, va, fcb;
  uint32_t va_t0{0};             // коли почалась поточна фаза голосу (анімації вікна)
  int va_phase{0};               // фаза, яку показує вікно (лишається під час зникнення)
  uint32_t msg_t0{0}, va_txt_t0{0};   // прокрутка довгого тексту
  // хвиля від дотику (як у меню радіо)
  bool rip_on{false}, rip_up{false};
  Rect rip;
  uint8_t rip_r{0};
  float rip_x{0}, rip_y{0};
  uint32_t rip_t0{0}, rip_up_t{0};
  // підстрибування
  uint32_t bt0[T_COUNT]{};
  // рядок стану: де значок мікрофона (для дотику)
  int16_t mic_x0{-1}, mic_x1{-1};
  // рядок стану: видимі значки (слот напису й межі по x) — для дотику
  int16_t sb_x0[14]{}, sb_x1[14]{}, sb_id[14]{};
  int sb_n{0};
  // що вже намальовано (ділянки перемальовуються, поки показане відрізняється)
  float d_soc{-1};
  float d_num[N_COUNT]{};
  float d_cell[6]{};
  Rect hl_prev;
  uint32_t st_t0{0};             // «Споживання»: коли увійшли (стовпчики виростають 600 мс)
  float d_st[7]{};               // що вже намальовано
  // 16.11 (Т160, власник: «неравномерное отображение хода прошивки»): відсоток оновлення приходить раз на секунду й
  // нерівними кроками (Wi-Fi) — показаний іде рівно між повідомленнями з оціненою швидкістю, назад не відкочується
  float ota_disp{0};               // показаний відсоток (дробовий: смуга рухається по точці)
  float ota_rate{0};               // оцінена швидкість, %/мс (0 — ще невідома)
  uint32_t ota_tk{0};              // коли прийшов останній відсоток (millis)
  uint8_t ota_pk{0};               // останній прийнятий відсоток
  int16_t ota_dp{-1}, ota_dw{-1};  // що вже на екрані: ціле відсотка й ширина смуги
  // 18.11 (Т170, крок 3): «Графіки» — що показано (лише задача дисплея)
  int8_t lg_metric{0};             // 0 світло, 1 батарея, 2 мережа
  int8_t lg_period{0};             // 0 тиждень, 1 місяць
  int8_t lg_sel{-1};               // вибраний день (індекс у періоді, від найстарішого); −1 — підсумок за весь час
};
// «Графіки»: копія даних для малювання (задача дисплея; pui.cpp)
const LogDay *log_view(int &n, int &state);

// ---------------------------------------------------------------- де намальовано кожен напис (щоб при зміні даних
// перемалювати лише його місце, а не весь екран — як у приймачі hearing-link)
enum : uint8_t { WH_NONE = 0xFF, WH_STATUS = 100, WH_OVL0 = 101 };
struct Geo {
  int16_t x, y, bw;
  uint8_t al, where;   // where — сторінка, WH_STATUS або WH_OVL0 + вікно
  Font *f;
};
extern Geo *GEO;        // [T_COUNT], внутрішня пам'ять
extern uint8_t g_where; // що зараз малюється
Rect label_rect(Font *f, int x, int y, uint8_t al, int bw, const char *t);
Rect runion(const Rect &a, const Rect &b);

// ---------------------------------------------------------------- малювання (pui_draw.cpp)
void draw_status(Gfx &g, View &v);
void draw_nav(Gfx &g, View &v);
void draw_page(Gfx &g, View &v, int page);
void draw_overlays(Gfx &g, View &v, bool msg, bool fcb, bool va, bool cal);
void draw_overlay_one(Gfx &g, View &v, int which);   // 0 повідомлення, 1 прогноз, 2 голос
Rect overlay_rect(int which);
// що зараз рухається на сторінці (ділянки для перемальовування); повертає кількість
int page_dyn(View &v, Rect *out, int max, bool commit);   // commit — запам'ятати як намальоване
int status_dyn(View &v, Rect *out, int max);
int overlay_dyn(View &v, Rect *out, int max);
bool msg_scrolling(View &v);   // Т169: вміст вікна повідомлення довший за вікно (прокручується)
// що під пальцем
int hit(View &v, int x, int y, Rect &r, uint8_t &rad);
// кільце заряду (таблиця точок кільця — будується раз)
void ring_init();

// допоміжне
inline float clamp01(float x) { return x < 0 ? 0 : (x > 1 ? 1 : x); }
inline float ease_out(float t) {
  t = clamp01(t);
  const float u = 1 - t;
  return 1 - u * u * u;
}
inline float ease_io(float t) {
  t = clamp01(t);
  return t < 0.5f ? 4 * t * t * t : 1 - powf(-2 * t + 2, 3) / 2;
}
// «дихання»: 255 → lo → 255 за 2·ms (косинус — без ривків на розворотах)
inline uint8_t pulse_opa(const Label &l, uint32_t now) {
  if (l.plo == 0 || l.pms == 0) return 255;
  const float ph = (float) (now % (2u * l.pms)) / (float) (2u * l.pms);
  const float k = 0.5f + 0.5f * cosf(ph * 6.2831853f);
  return (uint8_t) (l.plo + (255 - l.plo) * k);
}
uint16_t mix565(uint16_t a, uint16_t b, float k);   // k=0 → a, k=1 → b

}  // namespace esphome::pui
