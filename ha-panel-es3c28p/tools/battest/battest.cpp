// Перевірка panel_battery.h (акумулятор панелі, код ПОТУЖНОГО РАДІО) на комп'ютері: сценарії напруги на IO9 (до дільника 1:2).
//   tools/battest/run.sh
#include <cmath>
#include <cstdio>
#include "panel_battery.h"
static int fails = 0;
static void check(bool c, const char *m) { printf("%s %s\n", c ? "  ✓" : "  ✗", m); if (!c) fails++; }
static uint32_t now = 1000;
static bool host = false;
// v — напруга акумулятора, В; крутимо 250-мс відліки
static void run(float v, int seconds, float ripple = 0) {
  for (int i = 0; i < seconds * 4; i++) {
    if (host) USB_SERIAL_JTAG.fram_num.sof_frame_index = (USB_SERIAL_JTAG.fram_num.sof_frame_index + 250) & 0x7FF;
    const float r = ripple ? ripple * ((i % 2) ? 1 : -1) : 0;
    panel_bat::feed((v + r) / 2.0f, now);
    now += 250;
  }
}
int main() {
  using namespace panel_bat;
  printf("1. Крива заряду (радіо: liionPct)\n");
  check(liion_pct(3300) == 0 && liion_pct(4200) == 100 && liion_pct(3700) == 24 && liion_pct(3850) == 54, "точки кривої");
  printf("2. Старт від акумулятора 3,90 В, зарядки немає\n");
  run(3.90f, 12);
  printf("    %s; %s\n", state_text(true), info_text(true));
  check(st().pct == 62 && !st().power && shown(true) && !low(true), "62 %, від акумулятора, значок є");
  check(!shown(false), "вимикач «не показувати» — значка немає");
  printf("3. Під'єднали зарядний блок: напруга стрибнула на 0,10 В\n");
  run(4.00f, 8);
  printf("    %s\n", info_text(true));
  check(st().power && charging() && !st().host, "заряджається (зі стрибка), не комп'ютер");
  printf("4. Дозарядилось до 4,20 В\n");
  run(4.20f, 60);
  check(charged() && !charging(), "заряджено");
  printf("5. Кабель вийняли: −0,12 В\n");
  run(4.08f, 8);
  check(!st().power && !charged(), "від акумулятора");
  printf("6. Розряд до 3,55 В — менше 10 %%\n");
  for (float v = 4.05f; v > 3.55f; v -= 0.01f) run(v, 30);
  printf("    %s\n", state_text(true));
  check(st().pct < 10 && low(true), "сідає (червоний значок)");
  printf("7. Комп'ютер по USB (кадри SOF), напруга майже стоїть\n");
  host = true;
  run(3.57f, 8);
  printf("    %s\n", state_text(true));
  check(st().host && st().power && !low(true), "від USB комп'ютера — не «сідає»");
  host = false;
  printf("8. Акумулятора немає (зарядник тримає 4,1 В з брижами ±0,08 В)\n");
  run(4.10f, 20, 0.08f);
  printf("    значок: %s (як у радіо: вище 2,8 В — показує); %s\n", shown(true) ? "є" : "немає", state_text(true));
  check(shown(true), "сам не ховається — для цього вимикач (як у радіо)");
  // 16.11 (Т165, власник: «индикация зарядки должна реагировать в течении 2-3 секунд, не дольше»)
  printf("9. Швидко: підключили / відключили — за 3 с\n");
  reset(); now = 1000; host = false;
  run(3.90f, 12);
  check(!st().power, "старт від акумулятора");
  run(4.00f, 3);
  check(st().power, "підключили (+0,10 В) — «є» за 3 с");
  run(4.00f, 6);
  run(3.90f, 3);
  check(!st().power, "відключили (−0,10 В) — «немає» за 3 с");
  printf("10. Своє навантаження (підсвітка, підсилювач: заміри 16.11 — до ±26 мВ) — не зарядка\n");
  run(3.90f, 6);
  run(3.926f, 10);         // пригасили екран: +26 мВ
  check(!st().power, "пригасили екран (+26 мВ) — «немає», як і було");
  run(3.90f, 10);          // екран ожив
  check(!st().power, "екран ожив (−26 мВ) — «немає»");
  printf("11. Кабель підключили саме тоді, як екран ожив\n");
  run(4.024f, 4);          // +150 мВ від кабелю − 26 мВ від екрана
  check(st().power, "«є» за 4 с");
  printf("12. Під час звуку (навантаження скаче ±30 мВ) — без хибних змін\n");
  run(4.02f, 4);
  set_busy(true, now);
  for (int k = 0; k < 10; k++) { run(4.00f, 1); run(3.97f, 1); }
  check(st().power, "грає звук: на зарядці лишається «є»");
  set_busy(false, now);
  run(4.02f, 4);
  run(3.90f, 3);
  check(!st().power, "відключили — «немає»");
  set_busy(true, now);
  for (int k = 0; k < 10; k++) { run(3.90f, 1); run(3.93f, 1); }
  check(!st().power, "грає звук на акумуляторі (±30 мВ) — «немає»");
  run(4.04f, 4);           // під час звуку підключили: +0,14 В
  check(st().power, "підключили під час звуку (+0,14 В) — «є» за 4 с");
  set_busy(false, now);
  printf("13. Заряджено (4,17 В): відключення (заміри 16.11: −150…−172 мВ)\n");
  run(4.17f, 80);   // згладжена напруга (3:1 кожні 4 с) доходить до 4,165 В приблизно за хвилину
  printf("    mv %u, power %d, full %d, guess %d, host %d\n", (unsigned) st().mv, (int) st().power, (int) st().full,
         (int) st().charging_guess, (int) st().host);
  check(st().power && st().full, "заряджено");
  run(4.02f, 3);
  check(!st().power, "відключили від повного — «немає» за 3 с");
  printf("15. На зарядці секундні середні «гуляють» ±36 мВ (заміри 16.11) — без хибного «немає»\n");
  run(4.13f, 8);
  for (int k = 0; k < 30; k++) { run(4.13f + ((k % 3) - 1) * 0.036f, 1); }
  printf("    живлення: %s, змін %u\n", st().power ? "є" : "немає", (unsigned) st().fast_changes);
  check(st().power, "±36 мВ на зарядці — «є» без змін");
  printf("14. Повільний підйом після пригашення (+20 мВ за 5 хв) — не «зарядка»\n");
  reset(); now = 1000;
  run(3.85f, 12);
  for (int k = 0; k < 300; k++) run(3.85f + 0.02f * k / 300.0f, 1);
  check(!st().power, "+20 мВ за 5 хв — «немає» (хід за 5 хв знято)");

  printf("\n%s: %d помилок\n", fails ? "НЕ ПРОЙДЕНО" : "ПРОЙДЕНО", fails);
  return fails ? 1 : 0;
}
