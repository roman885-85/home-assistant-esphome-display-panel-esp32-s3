#pragma once
// Вимкнення панелі при розрядженому акумуляторі — рішення без заліза (перевіряються на комп'ютері: tools/lowbattest).
//
// Власник 15.11.2026: «при заряде ниже 2 процентов, производить автоматическое отключение панели в глубокий спящий режим
// и не включать, пока не начнется зарядка. если коснуться экрана при разряженной батарее, отобразить на экране значек
// разряженного аккумулятора с яркостью 20 процентов в течении 5 секунд и снова отключить. Все это для того, чтобы при
// севшем аккумуляторе не происходило циклического перезапуска устройства и оно не испортилось».
// 15.11 23:1x: «панель должна отключаться уже при 2 процентах заряда»; 23:4x: «при подключении зарядки, розряженный
// модуль должен показывать анимацию зарядки».
// 16.11 ~10:30: «при отключенном режиме ничего работать не должно, всеотключено вообще, слушает только касания, а при
// показе индикатора батареи или ее анимации зарядки должен запускаться миниатюрный бутлоадер, который не будет иметь
// оношение к работе устройства и его периферии, он должен работать независимо и запуска периверии кроме отображения
// быть не должно»; «измени отключения при 5 процентах».
// 16.11 ~11:05: «анимация должна появиться сразу без касания на 10 сек, как только подключится зарядка и каждый раз как
// подключается зарядка» — вимкнену панель стереже співпроцесор ULP (нижче).
//
// Як це влаштовано (lowbat_guard.cpp — залізо):
//  • Робота: заряд за кривою panel_battery.h 5 % і менше (напруга під навантаженням < 3,534 В) 60 с поспіль → вимкнення
//    (глибокий сон). Живлення ззовні для рішення — лише кадри USB комп'ютера (здогадка з напруги на дні — від шуму).
//  • Вимкнено: працює лише сенсор дотику (INT FT6336 → GPIO17 будить). Таймер — лише двічі: через REF_S і через REF2_S
//    після вимкнення мовчки поміряти напругу без навантаження (орієнтир; екран, Wi-Fi і решта не вмикаються).
//  • Дотик → «міні-завантажувач» (lowbat_guard::early_boot — до будь-якого компонента прошивки й до лічильника safe_mode):
//    вмикає лише екран і АЦП. Напруга вища за орієнтир (останній вимір таймером) на поріг (charge_thr: CHG_DELTA_MV + очікувана релаксація банки між
//    виміром орієнтира й дотиком — без навантаження банка ще хвилини підростає, до RELAX_MV) або ≥ WAKE_MV — зарядка
//    (зарядник додає I·R одразу: на цій банці +90…+240 мВ): анімація зарядки 3,6 с і ЧИСТИЙ ПЕРЕЗАПУСК у прошивку (жоден стан міні-завантажувача —
//    шина екрана, ШІМ підсвітки — у прошивку не переходить: 16.11 00:07 і 10:00 після анімації без перезапуску екран
//    лишався темним — драйвер ШІМ ESP-IDF пам'ятав вибране джерело тактів, а ESPHome скидав саму периферію). Інакше —
//    значок розряду 5 с при 20 % і знову вимкнено.
//  • Сторож зарядки — співпроцесор ULP (FSM; основний процесор, екран, Wi-Fi вимкнені): кожні ULP_PERIOD_US — 8 вимірів
//    АЦП, середнє; виросло від попереднього на ULP_THR_LSB+ (≈ 60 мВ на акумуляторі за 0,1 с — релаксація так не вміє,
//    зарядник дає +90…+240 мВ одразу) — і так тримається ще ULP_HOLD вимірів (одиночна завада — ні) — будить основний
//    процесор: «підключили зарядку» — анімація 10 с і запуск. Інакше середнє — новий попередній (повільні зміни, зокрема
//    саморозряд за довгий сон, сторож іде слідом). Усе — у шкалі самого сторожа: його сирі відліки з відліками процесора
//    не порівнюємо (16.11 11:45: «останній ≈3,32 В» при 3,64–3,78 В). Розбудив сторож, а під навантаженням так і не
//    було вище порога (то не зарядка) — наступного вимкнення сторожа немає, лишається дотик.
//  • Зарядку підключили, поки горів значок розряду (5 с; сторож тоді стоїть і потім бере нову напругу за вихідну) —
//    після значка процесор міряє ще раз: на зарядці — анімація й запуск (16.11 11:43 так і загубилось).
//    Сторож вмикається з першим виміром-орієнтиром (через 3 с: у роботі АЦП тримає прошивка).
//  • Перевірка стоїть у main.cpp ПЕРЕД лічильником safe_mode і перед Wi-Fi: дотики — не «цикл перезапусків».
//  • Звичайний запуск (живлення подали, кнопка скидання, просадка): спершу вимір; нижче порога — одразу вимкнено, не
//    вмикаючи Wi-Fi. Перезапуск від просадки живлення (brownout) при напрузі < WAKE_MV — теж: це і є «циклічний перезапуск».
#include <cmath>
#include <cstdint>

namespace lowbat {

constexpr uint32_t MAGIC = 0x4C424133u;   // «LBA3» (16.11: інша будова Rtc — стара пам'ять RTC не читається як нова)
// Поріг — те, що показує екран: крива liion_pct (3500 → 4 %, 3600 → 10 %) дає 5 % на 3517–3533 мВ, тож «5 % і менше» =
// «нижче 3534 мВ» (на комп'ютері перевіряється вся крива: tools/lowbattest).
constexpr int CUT_PCT = 5;                // заряд на екрані: стільки й менше — вимикатись
constexpr uint16_t CUT_MV = 3534;         // те саме в мілівольтах: менше — вимикатись (запуск міряє до Wi-Fi, без кривої)
constexpr uint16_t WAKE_MV = 3800;        // напевно зарядник (банка на 5 % без зарядника такої не дає)
constexpr uint16_t CHG_DELTA_MV = 60;     // дотик: вище орієнтира на стільки (+ очікувана релаксація) — зарядка
constexpr float RELAX_MV = 50.0f;         // релаксація банки після зняття навантаження — до стількох мВ, τ = RELAX_TAU_S
constexpr float RELAX_TAU_S = 360.0f;
constexpr uint16_t CHG_FIRST_MV = 130;    // дотик раніше за орієнтир (перші секунди): від напруги під навантаженням
constexpr uint8_t REF_S = 3;              // орієнтир — через стільки секунд після вимкнення
constexpr uint32_t REF2_S = 1200;         // і ще раз — через 20 хв (релаксація вже скінчилась); далі таймера немає
constexpr uint8_t STUCK_S = 60;           // INT сенсора «завис» унизу (дотик не розбудить) — тоді перевіряти раз на хвилину
constexpr uint16_t MV_MIN = 2900, MV_MAX = 4500;   // правдоподібний вимір (інакше — збій АЦП, не рішення)
constexpr uint8_t BAD_MAX = 5;            // неправдоподібних вимірів поспіль — тоді прокинутись (краще працювати, ніж спати навіки)
constexpr uint32_t RUN_HOLD_MS = 60000;   // у роботі: скільки триматись на 5 % і нижче, перш ніж вимкнутись
constexpr uint32_t CHG_MS = 10000;        // анімація зарядки (власник 16.11: «на 10 сек»)
constexpr uint32_t CHG_STEP_MS = 300;     // крок анімації (ще одна поділка)
// Сторож ULP: сирі відліки АЦП (12 біт, послаблення 12 дБ — ~0,76 мВ на виводі, дільник 1:2 → ~1,5 мВ акумулятора)
constexpr uint32_t ULP_PERIOD_US = 100000;
constexpr uint16_t ULP_THR_LSB = 40;      // ≈ 60 мВ акумулятора за один період
constexpr uint16_t ULP_HOLD = 3;          // стільки вимірів поспіль стрибок має триматись (0,2–0,3 с)
constexpr float BAT_MV_PER_LSB = 1.52f;   // для моделі на комп'ютері

enum Reason : uint8_t { R_NONE = 0, R_RUN = 1, R_BOOT = 2, R_BROWNOUT = 3, R_TEST = 4, R_MANUAL = 5 };
enum Why : uint8_t {
  W_NONE = 0, W_CHARGE_ABS = 1, W_TEST_END = 3, W_DISABLED = 4, W_ADC = 5, W_TOUCH_ON = 6, W_CHARGE_TOUCH = 8, W_CHARGE_PLUG = 9
};
enum Act : uint8_t { A_SLEEP = 0, A_ICON = 1, A_WAKE = 2 };

inline bool charge_why(uint8_t w) { return w == W_CHARGE_ABS || w == W_CHARGE_TOUCH || w == W_CHARGE_PLUG; }

// Пам'ять RTC — переживає глибокий сон і програмний перезапуск (після подачі живлення й кнопки скидання — нулі)
struct Rtc {
  uint32_t magic;
  uint8_t mode;        // 1 — вимкнено через розряд; 2 — вимкнули кнопкою («Вимкнути панель»), будить лише дотик
  uint8_t reason;      // Reason
  uint8_t test_left;   // стара перевірка («lowbat test»): пробуджень таймером до кінця (0 — ні)
  uint8_t bad_n;       // неправдоподібних вимірів поспіль
  uint8_t check_s;     // інтервал старої перевірки, с
  uint8_t woke_why;    // Why — чому прокинулись (для звіту)
  uint8_t icon_err;    // значок розряду: 0 — показано; інакше код помилки шини екрана
  uint8_t chg_err;     // анімація зарядки: 0 — показано; 0xFF — не показувалась; інакше код помилки
  uint8_t test_real;   // 1 — перевірка за справжніми правилами («lowbat charge test»), кінець — test_until_s
  uint8_t pad3_;
  uint8_t ulp_off;     // 1 — сторожа немає (минулого разу розбудив не від зарядки) — лишається дотик
  uint8_t ulp_armed;   // сторож запущений (після пробудження — зупинити, перш ніж міряти самому)
  uint16_t ulp_runs;   // скільки разів сторож міряв (для звіту)
  uint16_t sleep_mv;   // з якою напругою вимкнулась (під навантаженням)
  uint16_t ref_mv;     // орієнтир без навантаження (0 — ще не міряли) — останній вимір без зарядки
  uint16_t pad2_;
  uint32_t ref_s;      // коли його взяли (с від вимкнення)
  uint16_t min_mv, max_mv;
  uint16_t woke_mv;
  uint16_t timer_n, touch_n, icon_n;
  uint32_t slept_s;    // скільки була вимкнена (час системи — RTC; ±5 %)
  uint32_t test_until_s;
  uint32_t report;     // MAGIC — після пробудження є що розповісти
  uint32_t restart;    // MAGIC — після анімації програмний перезапуск у прошивку (наступний запуск — продовження пробудження)
  int64_t t_sleep_us;  // вимкнення кнопкою: коли заснули
  int64_t t0_us;       // вимкнення через розряд: коли (час системи — його веде RTC і уві сні)
};

inline bool plausible(int mv) { return mv >= MV_MIN && mv <= MV_MAX; }

// ulp_off — минулого разу сторож розбудив, а то була не зарядка: цього разу без нього (лише дотик)
inline void begin(Rtc &r, uint8_t reason, uint16_t mv, uint8_t test_wakes, uint8_t check_s, bool ulp_off = false) {
  r = Rtc{};
  r.magic = MAGIC;
  r.mode = 1;
  r.reason = reason;
  r.test_left = test_wakes;
  r.check_s = check_s ? check_s : 20;
  r.sleep_mv = mv;
  r.min_mv = r.max_mv = mv;
  r.chg_err = 0xFF;
  r.ulp_off = ulp_off ? 1 : 0;
}

inline bool active(const Rtc &r) { return r.magic == MAGIC && r.mode == 1; }
inline bool old_test(const Rtc &r) { return r.test_left && !r.test_real; }

// Через скільки секунд розбудити таймером (0 — таймера немає, лише дотик)
inline uint32_t next_s(const Rtc &r) {
  if (old_test(r)) return r.check_s;
  uint32_t t = 0;
  if (!r.timer_n) t = REF_S;                                         // орієнтир
  else if (r.timer_n == 1 && r.slept_s < REF2_S) t = REF2_S - r.slept_s;   // другий орієнтир
  if (r.test_real && r.test_until_s > r.slept_s && (!t || r.test_until_s - r.slept_s < t)) t = r.test_until_s - r.slept_s;
  return t;
}

// Поріг «на зарядці» для дотику в момент t (с від вимкнення), коли орієнтир узято в момент ref_s: CHG_DELTA_MV + те, на
// скільки банка без зарядки ще могла підрости між ними (релаксація ~ RELAX_MV·(1 − e^(−t/τ)))
inline int charge_thr(uint32_t ref_s, uint32_t t) {
  const float g = RELAX_MV * (expf(-(float) ref_s / RELAX_TAU_S) - expf(-(float) t / RELAX_TAU_S));
  return CHG_DELTA_MV + (g > 0 ? (int) (g + 0.5f) : 0);
}

// На зарядці? (дотик, сторож, вимір після значка): вище орієнтира на поріг (з релаксацією) чи ≥ WAKE_MV
// Сон з роботи: чи вимкнути цього разу сторожа зарядки (ULP). Запуск почався з пробудження сторожем («підключили
// зарядку»), а під навантаженням вище порога так і не було — то була завада, і будити по колу не треба (лишається
// дотик). 16.11 ~14:00: лише якщо САМЕ ЦЕЙ запуск почався з того пробудження (after_anim — чистий перезапуск після
// анімації). Відмітка woke_why у пам'яті RTC переживає програмні перезапуски (оновлення прошивки): о 13:54 відмітка
// ранкової перевірки Т152 (кілька оновлень тому) вимкнула сторожа — зарядка не будила, довелось торкатись («сторож 0»).
inline bool ulp_fruitless(uint8_t reason, bool after_anim, const Rtc &r, bool seen_above) {
  return reason == R_RUN && after_anim && r.magic == MAGIC && r.woke_why == W_CHARGE_PLUG && !seen_above;
}

inline bool charge_now(const Rtc &r, int mv, uint32_t slept_s) {
  if (mv >= WAKE_MV) return true;
  return r.ref_mv ? mv >= (int) r.ref_mv + charge_thr(r.ref_s, slept_s) : mv >= (int) r.sleep_mv + CHG_FIRST_MV;
}
inline Act wake_as(Rtc &r, Why w, int mv) {
  r.mode = 0;
  r.woke_why = w;
  r.woke_mv = mv > 0 ? (uint16_t) mv : 0;
  r.report = MAGIC;
  return A_WAKE;
}

// Пробудження з вимкненого стану. touch — від дотику, timer — від таймера, ulp — розбудив сторож; mv — вимір (−1 — не
// вдалося); slept_s — скільки минуло від вимкнення (час системи).
inline Act on_wake(Rtc &r, bool touch, bool timer, bool ulp, int mv, bool enabled, uint32_t slept_s) {
  auto wake = [&](Why w) { return wake_as(r, w, mv); };
  r.slept_s = slept_s;
  if (plausible(mv)) {
    if (mv < r.min_mv || !r.min_mv) r.min_mv = (uint16_t) mv;
    if (mv > r.max_mv) r.max_mv = (uint16_t) mv;
  }
  if (!enabled) return wake(W_DISABLED);
  if (timer) r.timer_n++;
  if (touch) r.touch_n++;
  // стара перевірка: напруга справжня (на USB ~4,1 В) — рішення лише за відліком; на 2-му пробудженні — значок, ніби торкнулись
  if (old_test(r)) {
    if (timer && --r.test_left == 0) return wake(W_TEST_END);
    if (touch || (timer && r.timer_n == 2)) return A_ICON;
    return A_SLEEP;
  }
  if (!plausible(mv)) {
    if (++r.bad_n >= BAD_MAX) return wake(W_ADC);
    return touch ? A_ICON : A_SLEEP;
  }
  r.bad_n = 0;
  if (ulp && !touch) return wake(W_CHARGE_PLUG);   // сторож бачив стрибок, що тримався ULP_HOLD вимірів
  if (!touch) {
    // орієнтир (через REF_S і REF2_S після вимкнення; чи «завислий» INT — раз на хвилину): зарядку тут не шукаємо —
    // таймер лише міряє (16.11, власник: «слушает только касания»). Але якщо напруга вже вища, ніж дає релаксація (зарядку
    // підключили без дотику), орієнтиром її не брати — інакше дотик потім не побачив би стрибка
    const bool rise = r.ref_mv ? mv >= (int) r.ref_mv + charge_thr(r.ref_s, slept_s) : mv >= (int) r.sleep_mv + CHG_FIRST_MV;
    // зарядку підключили до запуску сторожа (перші 3 с) чи між вимірами — вимір її бачить: анімація й запуск
    if (mv >= WAKE_MV) return wake(W_CHARGE_ABS);
    if (rise) return wake(W_CHARGE_PLUG);
    r.ref_mv = (uint16_t) mv;
    r.ref_s = slept_s;
    if (r.test_real && r.test_until_s && slept_s >= r.test_until_s) return wake(W_TEST_END);
    return A_SLEEP;
  }
  // дотик
  if (mv >= WAKE_MV) return wake(W_CHARGE_ABS);
  if (r.ref_mv ? mv >= (int) r.ref_mv + charge_thr(r.ref_s, slept_s) : mv >= (int) r.sleep_mv + CHG_FIRST_MV)
    return wake(W_CHARGE_TOUCH);
  // перші 20 хв (релаксація ще йде) дотик без зарядки — новий орієнтир: так релаксацію, більшу за модель порога, видно
  // кроками між дотиками. Потім — ні: орієнтир лишається від другого виміру (20 хв), і слабкий зарядник (стрибок менший за
  // поріг сторожа) видно на наступних дотиках — напруга росте від орієнтира, взятого ще без зарядки
  if (slept_s < REF2_S) {
    r.ref_mv = (uint16_t) mv;
    r.ref_s = slept_s;
  }
  return A_ICON;
}

// Сторож ULP — та сама логіка, що в програмі співпроцесора (lowbat_guard.cpp, ULP_PROG), для перевірки на комп'ютері: true —
// розбудити. Стрибок (≥ thr від попереднього) — запам'ятати основу й рахувати; тримається (≥ основа + thr) ULP_HOLD
// вимірів поспіль — будити; впав — завада: скинути, середнє — новий попередній.
struct UlpModel {
  uint16_t prev = 0, base = 0, cnt = 0;
  bool step(uint16_t avg, uint16_t thr) {
    if (cnt) {
      if (avg >= base && (uint16_t) (avg - base) >= thr) return ++cnt >= ULP_HOLD;
      cnt = 0;
      prev = avg;
      return false;
    }
    if (prev && avg >= prev && (uint16_t) (avg - prev) >= thr) {
      base = prev;
      cnt = 1;
      return false;
    }
    prev = avg;
    return false;
  }
};

// Звичайний запуск: R_NONE — запускатись далі; інакше — одразу вимкнутись із цією причиною.
// pending — нова прошивка ще не підтверджена (відкат OTA): спати не можна, інакше завантажувач поверне стару.
inline uint8_t on_boot(bool brownout, int mv, bool enabled, bool pending) {
  if (!enabled || pending || !plausible(mv)) return R_NONE;
  if (brownout && mv < WAKE_MV) return R_BROWNOUT;
  if (mv < CUT_MV) return R_BOOT;
  return R_NONE;
}

// Робота, кожні 4 с (вимір panel_battery.h): true — пора вимикатись.
// usb_host — кадри USB від комп'ютера: тоді не вимикатись (відлік не скидає — лише не дає). Здогадку «заряджається» з
// напруги рішення не бере: на дні вона вмикається від шуму (15.11 23:16:05, без зарядника), а справжній зарядник піднімає
// напругу під навантаженням далеко вище порога (15.11 23:29: 3,66 В — «18 %»); якщо ж і з ним низько — банка не набирає
// заряду, і вимкнення правильне.
struct Run {
  uint32_t since = 0;
  bool above = false;   // під навантаженням було вище порога (для звіту)
};
inline bool on_tick(Run &s, uint32_t now, bool enabled, uint16_t mv, int pct, bool usb_host) {
  if (mv >= 2800 && pct > CUT_PCT) s.above = true;
  const bool low = enabled && mv >= 2800 && pct >= 0 && pct <= CUT_PCT;
  if (!low) {
    s.since = 0;
    return false;
  }
  if (!s.since) s.since = now ? now : 1;
  return !usb_host && now - s.since >= RUN_HOLD_MS;
}

// Значок розрядженого акумулятора: прямокутники в альбомних координатах 320×240 — однакові для pui (знімок по мережі) і
// для малювання без прошивки (міні-завантажувач). Колір — RGB888.
struct Rect {
  int16_t x, y, w, h;
  uint32_t rgb;
};
constexpr uint32_t ICON_BG = 0x000000, ICON_FRAME = 0xB4C0CA, ICON_RED = 0xE74C3C;
constexpr Rect ICON[] = {
    {88, 78, 136, 7, ICON_FRAME},    // корпус: верх
    {88, 155, 136, 7, ICON_FRAME},   // низ
    {88, 85, 7, 70, ICON_FRAME},     // лівий бік
    {217, 85, 7, 70, ICON_FRAME},    // правий бік
    {224, 103, 12, 34, ICON_FRAME},  // носик
    {101, 91, 18, 58, ICON_RED},     // залишок заряду — червона смужка
};
constexpr int ICON_N = sizeof(ICON) / sizeof(ICON[0]);
constexpr int FRAME_N = 5;             // перші п'ять — корпус (спільний зі значком зарядки)
constexpr float ICON_BRIGHT = 0.20f;   // яскравість 20 % — за шкалою панелі (світло backlight, гамма 2,8)

// Анімація зарядки (власник 15.11: «при подключении зарядки, розряженный модуль должен показывать анимацию зарядки»):
// той самий корпус, усередині чотири зелені поділки загоряються по одній (кожні CHG_STEP_MS), поверх — біла блискавка в
// чорній облямівці. Кадр k (0…CHG_SEGS): горить k поділок.
constexpr uint32_t CHG_GREEN = 0x2ECC71, CHG_BOLT = 0xFFFFFF;
constexpr int CHG_SEGS = 4;
constexpr Rect CHG_SEG[CHG_SEGS] = {
    {100, 91, 24, 58, CHG_GREEN}, {129, 91, 24, 58, CHG_GREEN}, {158, 91, 24, 58, CHG_GREEN}, {187, 91, 24, 58, CHG_GREEN}};
// блискавка — многокутник, у кожному рядку рівно один відрізок (перевіряється на комп'ютері)
struct Pt {
  int16_t x, y;
};
constexpr Pt BOLT[] = {{166, 92}, {140, 124}, {154, 124}, {146, 148}, {172, 114}, {158, 114}};
constexpr int BOLT_N = sizeof(BOLT) / sizeof(BOLT[0]);
constexpr int BOLT_Y0 = 92, BOLT_Y1 = 148;   // рядки, де вона є: [Y0, Y1)
constexpr int HALO = 2;                      // облямівка, пікселів

// Рядок y блискавки: [x0, x1) (true — є). Перетини ребер із серединою рядка (y + 0,5), заокруглення до цілих.
inline bool bolt_row(int y, int &x0, int &x1) {
  if (y < BOLT_Y0 || y >= BOLT_Y1) return false;
  const float yc = (float) y + 0.5f;
  float xs[4];
  int n = 0;
  for (int i = 0; i < BOLT_N && n < 4; i++) {
    const Pt a = BOLT[i], b = BOLT[(i + 1) % BOLT_N];
    if ((a.y <= yc && b.y > yc) || (b.y <= yc && a.y > yc))
      xs[n++] = (float) a.x + (yc - (float) a.y) * (float) (b.x - a.x) / (float) (b.y - a.y);
  }
  if (n != 2) return false;
  const float lo = xs[0] < xs[1] ? xs[0] : xs[1], hi = xs[0] < xs[1] ? xs[1] : xs[0];
  x0 = (int) (lo + 0.5f);
  x1 = (int) (hi + 0.5f);
  return x1 > x0;
}
// Облямівка: об'єднання рядків y−HALO…y+HALO, ширше на HALO з кожного боку
inline bool halo_row(int y, int &x0, int &x1) {
  bool any = false;
  for (int k = y - HALO; k <= y + HALO; k++) {
    int a, b;
    if (!bolt_row(k, a, b)) continue;
    if (!any || a < x0) x0 = a;
    if (!any || b > x1) x1 = b;
    any = true;
  }
  if (any) {
    x0 -= HALO;
    x1 += HALO;
  }
  return any;
}

// Текст для звіту після пробудження («Акумулятор панелі: сон»)
inline const char *why_text(uint8_t w) {
  switch (w) {
    case W_CHARGE_ABS: return "на зарядці (напруга 3,80 В+)";
    case W_CHARGE_TOUCH: return "дотик на зарядці";
    case W_CHARGE_PLUG: return "підключили зарядку";
    case W_TEST_END: return "кінець перевірки";
    case W_DISABLED: return "захист вимкнено";
    case W_ADC: return "вимір не вдається — увімкнулась про всяк випадок";
    case W_TOUCH_ON: return "увімкнули дотиком";
    default: return "—";
  }
}
inline const char *reason_text(uint8_t r) {
  switch (r) {
    case R_RUN: return "заряд дійшов до 5 % без живлення";
    case R_BOOT: return "запуск із розрядженим акумулятором";
    case R_BROWNOUT: return "перезапуск від просадки живлення";
    case R_TEST: return "перевірка";
    case R_MANUAL: return "вимкнули кнопкою";
    default: return "—";
  }
}

}  // namespace lowbat
