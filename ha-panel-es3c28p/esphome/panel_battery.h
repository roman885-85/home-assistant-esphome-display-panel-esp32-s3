#pragma once
// Акумулятор самої панелі (15.11.2026, власник: «подключен аккумулятор к модулю, добавь поддержку аккумулятора:
// отображение заряда и отключение отображения, если он не используется (все уже есть в радио — БЕРИ ОТ ТУДА КОД)»).
//
// Перенесено з ПОТУЖНОГО РАДІО (та сама плата ES3C28P), числа ті самі:
//   extras/yoExtras.cpp — liionPct (крива заряду), _batLoop (виміри, заряджання, «заряджено»), lowBattery;
//   m2/m2player.cpp     — значок у рядку стану (тут: components/pui, draw_status);
//   m2/m2pages_main.cpp — «Стан батареї» (vBattery) і рядок «Батарея» в «Про пристрій» (vBat2);
//   m2/m2pages_dev.cpp  — вимикач «Батарея на екрані» (тут: «Акумулятор панелі в рядку стану»).
// На панелі слово «батарея» — це батарея дому (BMS), тому тут скрізь «акумулятор панелі».
//
// Плата: зарядник TP4054, дільник 1:2 на IO9. Вивід CHRG зарядника й VBUS до ESP32 не заведено — заряджання видно лише
// з напруги (16.11, Т165: стрибок ≥ 40 мВ за 2 с у секундних середніх, з урахуванням подій свого навантаження) і з кадрів USB від комп'ютера (радіо: HWCDC::isPlugged;
// тут — лічильник кадрів SOF контролера USB Serial/JTAG: з комп'ютером він міняється щомілісекунди, від зарядного блока —
// стоїть). Заміри 08–15.11: без акумулятора зарядник тримає на виході 4,0–4,23 В, тож правило радіо «нижче 2,8 В —
// акумулятора немає» тоді не спрацьовує — сховати значок можна вимикачем (як у радіо).
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include "soc/usb_serial_jtag_struct.h"

namespace panel_bat {

// повний заряд (власник 15.11: «при 4.17v - полный заряд»): 4165 мВ і вище на екрані округлюється до «4,17 В»
constexpr uint16_t FULL_MV = 4165;

// Розрядна крива літій-іонної банки під малим навантаженням (радіо: liionPct)
inline int8_t liion_pct(uint16_t mv) {
  static const uint16_t V[] = {3300, 3500, 3600, 3700, 3750, 3800, 3900, 4000, 4100, 4200};
  static const uint8_t P[] = {0, 4, 10, 24, 35, 46, 62, 76, 88, 100};
  if (mv <= V[0]) return 0;
  for (uint8_t i = 1; i < sizeof(V) / sizeof(V[0]); i++)
    if (mv <= V[i]) return (int8_t) (P[i - 1] + (int) (P[i] - P[i - 1]) * (mv - V[i - 1]) / (V[i] - V[i - 1]));
  return 100;
}

struct State {
  uint16_t mv = 0;           // згладжена напруга акумулятора, мВ (0 — ще не міряли)
  uint32_t mv16 = 0;         // те саме ×16: ціле згладжування (3:1) «недотягувало» до входу на 1–3 мВ (4170 → 4167)
  int8_t pct = -1;
  bool power = false;        // живлення ззовні є (зарядний блок чи комп'ютер)
  bool full = false;         // дійшли до 4,18 В — заряджено
  bool charging_guess = false;   // здогадка з напруги (радіо: _charging)
  bool host = false;         // комп'ютер по USB (кадри SOF)
  uint16_t prev = 0;
  uint16_t mins[6] = {0};
  uint8_t min_n = 0;
  uint32_t min_t = 0;
  uint32_t acc = 0;
  uint8_t n = 0;
  uint16_t sof_last = 0xFFFF;
  bool sof_moved = false;
  uint16_t raw_lo = 0xFFFF, raw_hi = 0;   // розмах сирих відліків за останні 4 с (для перевірки «чи є акумулятор»)
  uint16_t last_lo = 0, last_hi = 0;
  uint32_t evals = 0;        // скільки разів пораховано (для сторінки: «вимірюю…»)
  // 16.11 (Т165, власник: «индикация зарядки должна реагировать в течении 2-3 секунд, не дольше»): швидке правило —
  // секундні середні (4 відліки по 250 мс); стрибок за 2 с і підтвердження наступної секунди → рішення за 2–3 с
  uint16_t f_raw[4] = {0};   // відліки поточної секунди
  uint8_t f_n = 0;
  uint16_t f_h[4] = {0};     // останні секундні середні, f_h[0] — найстаріше
  uint8_t f_hn = 0;
  int8_t f_cand = 0;         // +1 — схоже на підключення, −1 — на відключення (чекає підтвердження наступної секунди)
  uint16_t f_ref = 0;        // рівень до стрибка
  int16_t f_thr = 0;         // поріг, з яким його впізнано (підтвердження — на 10 мВ м'якше)
  bool busy = false;         // грає звук — навантаження скаче, поріг вищий
  uint16_t fast_mv = 0;      // останнє секундне середнє (журнал «bat trace»)
  int16_t fast_d = 0;        // його різниця з рівнем 2 с тому
  bool fast_new = false;     // нове секундне середнє (для журналу)
  uint16_t fast_changes = 0; // скільки разів швидке правило міняло «живлення» (журнал)
};
inline State &st() {
  static State s;
  return s;
}
inline void reset() { st() = State{}; }   // перевірки на комп'ютері: «щойно ввімкнули»

// 16.11 (Т165): звук — навантаження скаче (на акумуляторі підсилювач на гучності просаджує сильніше): поріг вищий.
// Інші події навантаження (підсвітка, підсилювач) окремо не враховуються: заміри 16.11 17:53–17:56 — зміна яскравості 30↔100 %
// і ввімкнення підсилювача зсувають напругу на акумуляторі не більш як на ±26 мВ, на зарядці — на ±16 мВ, а кабель —
// на 150–172 мВ. Перша версія з «утриманням» після кожної події губила справжні стрибки (відключення 17:53:52 —
// −172 мВ — зникло: подія скинула «кандидата», і рівень «до» взявся вже після стрибка).
inline void set_busy(bool b, uint32_t now) {
  (void) now;
  st().busy = b;
}

// швидке правило: секундне середнє a (мВ). Повертає true, якщо «живлення ззовні» змінилось
inline bool fast_step(State &s, uint16_t a, uint32_t now) {
  (void) now;
  if (s.f_hn < 4) {
    s.f_h[s.f_hn++] = a;
  } else {
    memmove(s.f_h, s.f_h + 1, 3 * sizeof(uint16_t));
    s.f_h[3] = a;
  }
  s.fast_mv = a;
  s.fast_d = 0;
  s.fast_new = true;
  if (s.f_hn < 3) return false;
  // поріг: на зарядці секундні середні «гуляють» до ±36 мВ (17:49–17:50, 4,13 В), кабель — 150–172 мВ
  const int thr = s.busy ? 100 : 70;
  const bool was = s.charging_guess;
  if (s.f_cand != 0) {   // підтвердження: і через секунду рівень так само далеко від того, що був до стрибка
    const int d2 = (int) a - (int) s.f_ref;
    s.fast_d = (int16_t) d2;
    const int conf = s.f_thr - 15;
    if (s.f_cand > 0 && d2 >= conf) s.charging_guess = true;
    else if (s.f_cand < 0 && d2 <= -conf) s.charging_guess = false;
    s.f_cand = 0;
  } else {
    const uint16_t ref = s.f_h[s.f_hn - 3];   // 2 с тому: стрибок посеред секунди ділиться на два середні
    const int d = (int) a - (int) ref;
    s.fast_d = (int16_t) d;
    if (!s.charging_guess && d >= thr) { s.f_cand = 1; s.f_ref = ref; s.f_thr = (int16_t) thr; }
    else if (s.charging_guess && !s.host && d <= -thr) { s.f_cand = -1; s.f_ref = ref; s.f_thr = (int16_t) thr; }
  }
  if (s.charging_guess == was) return false;
  s.fast_changes++;
  s.power = s.host || s.charging_guess;
  if (!s.power) s.full = false;
  return true;
}

// Кожні 250 мс: відлік АЦП на IO9, вольти (до дільника). Кожну секунду — швидке правило живлення (Т165); кожні 4 с
// (16 відліків) — напруга, відсоток, «заряджено» (радіо: _batLoop). Повертає true, коли варто оновити екран і HA.
inline bool feed(float adc_v, uint32_t now) {
  State &s = st();
  // комп'ютер: номер кадру SOF міняється між сусідніми відліками (250 мс — завжди інший номер, лічильник 11-бітний)
  const uint16_t f = (uint16_t) USB_SERIAL_JTAG.fram_num.sof_frame_index;
  if (s.sof_last != 0xFFFF && f != s.sof_last) s.sof_moved = true;
  s.sof_last = f;
  const uint16_t raw = (uint16_t) (adc_v * 1000.0f + 0.5f);
  if (raw < s.raw_lo) s.raw_lo = raw;
  if (raw > s.raw_hi) s.raw_hi = raw;
  s.acc += raw;
  s.f_raw[s.f_n] = raw;
  bool changed = false;
  if (++s.f_n >= 4) {
    // секундне середнє без найбільшого й найменшого з чотирьох відліків — поодинокі викиди АЦП (Wi-Fi, екран) не рахуються
    uint16_t lo = s.f_raw[0], hi = s.f_raw[0];
    uint32_t sum = 0;
    for (int i = 0; i < 4; i++) {
      sum += s.f_raw[i];
      if (s.f_raw[i] < lo) lo = s.f_raw[i];
      if (s.f_raw[i] > hi) hi = s.f_raw[i];
    }
    const uint16_t a = (uint16_t) (((sum - lo - hi) / 2) * 2);
    s.f_n = 0;
    if (s.evals > 0) changed = fast_step(s, a, now);   // перші 4 с — ще без рівня
  }
  if (++s.n < 16) return changed;   // 16 вимірів = 4 секунди
  const uint16_t mv = (uint16_t) ((s.acc / s.n) * 2);
  s.acc = 0;
  s.n = 0;
  s.last_lo = (uint16_t) (s.raw_lo * 2);
  s.last_hi = (uint16_t) (s.raw_hi * 2);
  s.raw_lo = 0xFFFF;
  s.raw_hi = 0;
  s.mv16 = s.mv16 ? (s.mv16 * 3 + (uint32_t) mv * 16) / 4 : (uint32_t) mv * 16;
  s.mv = (uint16_t) ((s.mv16 + 8) / 16);
  // 16.11 (Т165): стрибки — у швидкому правилі (щосекунди, з подіями навантаження). Хід за 5 хв (±20 мВ, радіо) знято:
  // після пригашення екрана напруга акумулятора хвилинами сама відновлюється (+20 мВ — «зарядка є», хоч кабелю немає),
  // а дозаряджений акумулятор на зарядці повільно сідає від 4,2 В (−20 мВ — «зарядки немає», хоч кабель є)
  if (!s.prev && mv >= FULL_MV) {
    // на старті: під навантаженням панелі (~0,2 А) акумулятор сам 4,17 В не тримає — це зарядник (радіо: 4,18 В; тут —
    // поріг повного заряду власника 15.11). Після перезапуску на USB стрибка немає, а кадрів SOF немає, поки порт ніхто
    // не відкрив (18:35: «power=0» на USB комп'ютера) — без цього правила значок USB після перезапуску не з'являвся б
    s.charging_guess = true;
  }
  s.prev = mv;
  if (!s.min_t || now - s.min_t >= 60000) {
    s.min_t = now ? now : 1;
    if (s.min_n == 6) {
      memmove(s.mins, s.mins + 1, 5 * sizeof(uint16_t));
      s.min_n = 5;
    }
    s.mins[s.min_n++] = mv;
    // 5 хв стоїть на рівні повного (≥ 4,165 В) і не сідає — живлення ззовні: від самого акумулятора під навантаженням
    // напруга з такої висоти за п'ять хвилин помітно опускається
    if (s.min_n == 6 && s.mins[0] >= FULL_MV && s.mins[5] >= FULL_MV) s.charging_guess = true;
  }
  s.host = s.sof_moved;
  s.sof_moved = false;
  s.power = s.host || s.charging_guess;
  // 15.11, власник: «при 4.17v - полный заряд» — на цьому акумуляторі з цим зарядником напруга, дійшовши до повного,
  // стоїть на 4,17 В (поріг радіо 4,18 В не досягався, і значок не мінявся на USB). Скидання — нижче 4,10 В.
  if (!s.power) s.full = false;
  else if (s.mv >= FULL_MV) s.full = true;
  else if (s.mv < FULL_MV - 65) s.full = false;   // нижче 4,10 В
  s.pct = liion_pct(s.mv);
  if (s.power && s.full) s.pct = 100;   // повний заряд — 100 %, хоч крива на 4,17 В дає 96
  s.evals++;
  return true;
}

// Прокинулись від зарядника (сон при розряді, components/lowbat_guard): заряджання вже відоме — інакше перша оцінка «від
// акумулятора» за хвилину знову приспала б панель на банці, яку щойно почали заряджати. Відчепили кабель — стрибок униз
// (швидке правило, Т165) скине це, як завжди.
inline void assume_charging() {
  State &s = st();
  s.charging_guess = true;
  s.power = true;
}

// Значок у рядку стану: увімкнено вимикачем і напруга схожа на акумулятор (радіо: batMv() >= 2800 && !noBat)
inline bool shown(bool setting) { return setting && st().mv >= 2800; }
// Заряджання — як просив власник радіо: живлення є — заряджається, дійшло до 4,2 В — заряджено
inline bool charging() { return st().power && !st().full; }
inline bool charged() { return st().power && st().full; }
// Сідає: менше 10 % і живлення ззовні немає (радіо: lowBattery)
inline bool low(bool setting) {
  const State &s = st();
  return setting && s.mv >= 2800 && s.pct >= 0 && s.pct < 10 && !s.power;
}

// «4,12 В» — десяткова кома, як усюди на панелі
inline void volts(char *b, size_t n, uint16_t mv) {
  const unsigned c = (mv + 5u) / 10u;   // сотні мілівольт з округленням (4165 → «4,17 В», як і поріг «заряджено»)
  snprintf(b, n, "%u,%02u В", c / 100u, c % 100u);
}

// «Стан» для меню («Екран» → «Стан акумулятора»; радіо: vBattery)
inline const char *state_text(bool setting) {
  static char b[64];
  const State &s = st();
  char v[16];
  volts(v, sizeof v, s.mv);
  if (!setting) snprintf(b, sizeof b, "не показується");
  else if (s.evals == 0) snprintf(b, sizeof b, "вимірюю…");
  else if (s.mv < 2800) snprintf(b, sizeof b, "не знайдено");
  else if (charged()) snprintf(b, sizeof b, "заряджено, живлення USB, %s", v);   // 15.11: значок USB
  else if (s.power) snprintf(b, sizeof b, "%s, %d %%, %s", s.host ? "USB комп'ютера" : "зарядка", (int) s.pct, v);
  else snprintf(b, sizeof b, "%d %%, %s", (int) s.pct, v);
  return b;
}

// Рядок «Акумулятор» у «Про пристрій» (радіо: vBat2)
inline const char *info_text(bool setting) {
  static char b[64];
  const State &s = st();
  char v[16];
  volts(v, sizeof v, s.mv);
  if (!setting) snprintf(b, sizeof b, "не показується");
  else if (s.mv < 2800) snprintf(b, sizeof b, "—");
  else snprintf(b, sizeof b, "%d %%, %s%s", (int) s.pct, v, charged() ? ", заряджено" : (charging() ? ", заряджається" : ""));
  return b;
}

}  // namespace panel_bat
