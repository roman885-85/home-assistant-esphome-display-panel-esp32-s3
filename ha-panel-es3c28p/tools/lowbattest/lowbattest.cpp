// Перевірка сну при розряді на комп'ютері: components/lowbat_guard/lowbat_logic.h + panel_battery.h (ті самі, що в прошивці).
//   tools/lowbattest/run.sh
// Головне, від чого захищаємось (власник 15.11): циклічні перезапуски з розрядженим акумулятором. Тому окремо —
// модель банки (крива спокою, внутрішній опір, релаксація після зняття навантаження) і доба сну без зарядника: жодного
// пробудження, що вмикало б панель.
#include <algorithm>
#include <vector>
#include <cmath>
#include <cstdio>
#include "lowbat_logic.h"
#include "panel_battery.h"

static int fails = 0;
static void check(bool c, const char *m) {
  printf("%s %s\n", c ? "  ✓" : "  ✗", m);
  if (!c) fails++;
}

// ---------------------------------------------------------------- модель банки (1000 мА·год)
// Напруга спокою за зарядом (типова Li-ion), внутрішній опір r; після зміни струму напруга доходить ще й поляризацією:
// повільна (дифузія, ~6 хв, до 0,12 В на майже порожній банці) і швидка (перенос заряду, ~15 с, ~0,16 В на ампер).
// 15.11 23:29 на цій банці: зарядник під навантаженням панелі — +240 мВ (3,42 → 3,66 В), тобто r чималий (~0,4 Ом).
static float ocv(float soc) {   // soc 0…1
  static const float S[] = {0.00f, 0.03f, 0.06f, 0.10f, 0.20f, 0.30f, 0.40f, 0.50f, 0.60f, 0.70f, 0.80f, 0.90f, 1.00f};
  static const float V[] = {3.30f, 3.45f, 3.55f, 3.62f, 3.69f, 3.74f, 3.78f, 3.82f, 3.87f, 3.93f, 4.00f, 4.08f, 4.18f};
  if (soc <= 0) return V[0];
  for (int i = 1; i < 13; i++)
    if (soc <= S[i]) return V[i - 1] + (V[i] - V[i - 1]) * (soc - S[i - 1]) / (S[i] - S[i - 1]);
  return V[12];
}
struct Cell {
  float soc = 0.5f;
  float pol = 0;    // повільна поляризація, В (під навантаженням від'ємна)
  float polf = 0;   // швидка
  float r = 0.18f;
  float cap_mah = 1000;
  float fast_v_per_a = 0.16f, fast_tau = 15.0f;
  float slow_v_per_a = 0.45f;   // на майже порожній банці (soc < 10 %)
  // струм, А: + розряд, − заряд; dt — с (кроки ≤ кілька секунд для швидкої частини)
  float step(float amps, float dt) {
    soc -= amps * dt / 3600.0f / (cap_mah / 1000.0f);
    if (soc < 0) soc = 0;
    if (soc > 1) soc = 1;
    const float target = -amps * (soc < 0.1f ? slow_v_per_a : 0.25f);
    pol += (target - pol) * (1 - expf(-dt / 360.0f));
    polf += (-amps * fast_v_per_a - polf) * (1 - expf(-dt / fast_tau));
    return ocv(soc) + pol + polf - amps * r;
  }
  // сон: струм сталий, крок по 1 с — напруга в момент t
  float run(float amps, float secs) {
    float v = 0;
    for (float t = 0; t < secs; t += 1.0f) v = step(amps, 1.0f);
    return v;
  }
};

// Шум АЦП (детермінований): ±амплітуда, мВ акумулятора
static uint32_t g_lcg = 12345;
static int noise(int amp) {
  g_lcg = g_lcg * 1103515245u + 12345u;
  return amp ? (int) ((g_lcg >> 16) % (2 * amp + 1)) - amp : 0;
}
static uint16_t to_raw(float v_bat) { return (uint16_t) lroundf(v_bat * 1000.0f / lowbat::BAT_MV_PER_LSB); }

// Вимкнено з розрядженою банкою (16.11: сторож ULP кожні 0,1 с, два виміри-орієнтири, дотик). charger_at — коли підключили
// зарядник, с (−1 — ні), charge_a — його струм; touches — секунди дотиків (за зростанням). Крок моделі — 0,1 с.
struct SleepRun {
  int woke_ds = 0, wakes = 0, icons = 0, timers = 0, ulp_wakes = 0, ulp_false = 0;
  uint8_t why = 0;
  bool ulp_off = false;
  int woke_s() const { return woke_ds / 10; }
};
static SleepRun sleep_sim(Cell c, int charger_at, float charge_a, int limit_s, const std::vector<int> &touches,
                          float load_before = 0.12f, int ulp_noise = 3, int spike_every_s = 0) {
  using namespace lowbat;
  Rtc r;
  const uint16_t sleep_mv = (uint16_t) lroundf((ocv(c.soc) + c.pol + c.polf - load_before * c.r) * 1000);
  begin(r, R_RUN, sleep_mv, 0, 0);
  SleepRun out;
  UlpModel ulp;
  bool ulp_on = false;   // сторож запускається з першим виміром (як прошивка: у роботі АЦП тримає ESPHome)
  size_t ti = 0;
  uint32_t ns = next_s(r);
  int next_ds = ns ? (int) ns * 10 : -1;
  for (int ds = 1; ds <= limit_s * 10; ds++) {
    const int t = ds / 10;
    const bool ch = charger_at >= 0 && ds >= charger_at * 10;
    const float v = c.step((ch ? -charge_a : 0) + 0.0012f, 0.1f);
    bool ulp_trig = false;
    if (ulp_on && !r.ulp_off) {
      int spike = (spike_every_s && ds % (spike_every_s * 10) == 0) ? 120 : 0;   // завада на одному вимірі сторожа
      const uint16_t avg = to_raw(v + (noise(ulp_noise) + spike) / 1000.0f);
      ulp_trig = ulp.step(avg, ULP_THR_LSB);
    }
    const bool timer = next_ds > 0 && ds >= next_ds, touch = ti < touches.size() && ds >= touches[ti] * 10;
    if (!timer && !touch && !ulp_trig) continue;
    if (touch) ti++;
    if (timer) out.timers++;
    if (ulp_trig && !touch && !timer) out.ulp_wakes++;
    const int mv = (int) lroundf(v * 1000) + noise(1);
    const bool by_ulp = ulp_trig && !touch && !timer;
    Act a = on_wake(r, touch, timer, by_ulp, mv, true, (uint32_t) t);
    out.wakes++;
    if (a == A_ICON) {
      out.icons++;
      // значок горить ~6 с (сторож стоїть); потім процесор міряє ще раз — як прошивка
      float v2 = v;
      for (int k = 0; k < 60; k++) {
        ds++;
        const bool ch2 = charger_at >= 0 && ds >= charger_at * 10;
        v2 = c.step((ch2 ? -charge_a : 0) + 0.04f, 0.1f);
      }
      const int mv2 = (int) lroundf(v2 * 1000) + noise(1);
      if (!old_test(r) && charge_now(r, mv2, (uint32_t) (ds / 10))) a = wake_as(r, W_CHARGE_PLUG, mv2);
    }
    if (by_ulp && a == A_SLEEP) out.ulp_false++;
    if (a == A_WAKE) {
      out.woke_ds = ds;
      out.why = r.woke_why;
      out.ulp_off = r.ulp_off;
      return out;
    }
    ulp = UlpModel{};   // перед сном сторож запускається наново (попереднього немає)
    ulp_on = !old_test(r);
    ns = next_s(r);
    next_ds = ns ? ds + (int) ns * 10 : -1;
  }
  out.ulp_off = r.ulp_off;
  return out;
}

// Панель цілком: робота (panel_bat кожні 250 мс, on_tick) ↔ вимкнено (сторож ULP, орієнтири, дотик; увімкнулась від
// зарядки — анімація й чистий перезапуск: новий запуск з assume_charging, як прошивка). Крок — 1 с (уві сні — по 0,1 с).
struct PanelSim {
  Cell c;
  lowbat::Run run;
  lowbat::Rtc r{};
  lowbat::UlpModel ulp;
  bool asleep = false, ulp_on = false;
  int t = 0, t0 = 0, next = -1, sleeps = 0, boots = 1, charge_wakes = 0, icons = 0;
  uint8_t last_why = 0;
  uint32_t ms = 1000;
  float charge_a = 0.45f, load_a = 0.12f;
  PanelSim() { panel_bat::reset(); }
  void tick(bool ch, bool touch = false) {
    using namespace lowbat;
    if (!asleep) {
      const float v = c.step((ch ? -charge_a : 0) + load_a, 1.0f);
      for (int i = 0; i < 4; i++, ms += 250) {
        if (!panel_bat::feed(v / 2.0f, ms)) continue;
        const auto &s = panel_bat::st();
        if (on_tick(run, ms, true, s.mv, s.pct, s.host)) {
          begin(r, R_RUN, s.mv, 0, 0);
          asleep = true;
          ulp_on = false;
          sleeps++;
          t0 = t;
          const uint32_t ns = next_s(r);
          next = ns ? t + (int) ns : -1;
          break;
        }
      }
    } else {
      for (int k = 0; k < 10 && asleep; k++) {
        const float v = c.step((ch ? -charge_a : 0) + 0.0012f, 0.1f);
        bool trig = false;
        if (ulp_on && !r.ulp_off) trig = ulp.step(to_raw(v + noise(3) / 1000.0f), ULP_THR_LSB);
        const bool timer = k == 9 && next > 0 && t >= next, tch = k == 9 && touch;
        if (!timer && !tch && !trig) continue;
        const int mv = (int) lroundf(v * 1000);
        const Act a = on_wake(r, tch, timer, trig && !tch && !timer, mv, true, (uint32_t) (t - t0));
        if (a == A_ICON) icons++;
        if (a == A_WAKE) {
          last_why = r.woke_why;
          const bool chg = charge_why(r.woke_why);
          if (chg) charge_wakes++;
          panel_bat::reset();
          if (chg) panel_bat::assume_charging();
          run = Run{};
          asleep = false;
          boots++;
        } else {
          ulp = UlpModel{};
          ulp_on = true;
          const uint32_t ns = next_s(r);
          next = ns ? t + (int) ns : -1;
        }
      }
    }
    t++;
  }
};

int main() {
  using namespace lowbat;
  printf("0. Поріг = те, що на екрані (власник 16.11: «измени отключения при 5 процентах»)\n");
  {
    bool same = true;
    int first_bad = -1;
    for (int mv = 2800; mv <= 4500; mv++) {
      const bool by_pct = panel_bat::liion_pct((uint16_t) mv) <= CUT_PCT, by_mv = mv < CUT_MV;
      if (by_pct != by_mv && first_bad < 0) first_bad = mv;
      same &= by_pct == by_mv;
    }
    if (first_bad >= 0) printf("    розходяться на %d мВ\n", first_bad);
    check(same, "«5 % і менше» за кривою = «нижче CUT_MV» на всій шкалі 2,80–4,50 В (запуск міряє без кривої)");
    check(panel_bat::liion_pct(3533) == 5 && panel_bat::liion_pct(3534) == 6 && panel_bat::liion_pct(3517) == 5,
          "на екрані: 3,517–3,533 В — 5 %, 3,534 В — 6 %");
    Run r;
    bool early = false;
    for (uint32_t t = 1000; t < 60000; t += 4000) early |= on_tick(r, t, true, 3525, 5, false);
    check(!early && on_tick(r, 61001, true, 3525, 5, false), "5 % (3,525 В) — вимкнення через 60 с");
    Run r6;
    bool any6 = false;
    for (uint32_t t = 1000; t < 200000; t += 4000) any6 |= on_tick(r6, t, true, 3540, 6, false);
    check(!any6, "6 % — працює");
    Run rf;   // кадри USB комп'ютера ненадовго (12 с) — відлік не скидається
    uint32_t slept = 0;
    for (uint32_t t = 1000; t < 200000 && !slept; t += 4000) {
      const bool flicker = t >= 41000 && t < 53000;
      if (on_tick(rf, t, true, 3525, 5, flicker)) slept = t;
    }
    check(slept >= 60000 && slept <= 66000, "USB комп'ютера на 12 с не відкладає вимкнення: та сама 60-та секунда");
    Run rp;
    bool anyp = false;
    for (uint32_t t = 1000; t < 300000; t += 4000) anyp |= on_tick(rp, t, true, 3525, 5, true);
    check(!anyp && on_tick(rp, 301000, true, 3525, 5, false), "USB комп'ютера є — працює; від'єднали — вимкнення одразу");
  }

  printf("1. Робота: розряд без живлення — вимкнення лише після 60 с на 5 %% і нижче\n");
  {
    uint32_t now = 1000;
    Run run;
    bool fired = false;
    uint32_t fired_at = 0, low_at = 0;
    for (float v = 3.70f; v > 3.30f && !fired; v -= 0.0005f) {   // ~7,5 мВ/хв — як справжній розряд на дні
      for (int i = 0; i < 16; i++) {   // 4 с відліків
        if (panel_bat::feed(v / 2.0f, now)) {
          const auto &s = panel_bat::st();
          if (s.pct <= CUT_PCT && !low_at) low_at = now;
          if (on_tick(run, now, true, s.mv, s.pct, s.host)) {
            fired = true;
            fired_at = now;
          }
        }
        now += 250;
      }
    }
    printf("    5 %% з %u с, вимкнення на %u с (%u мВ, на екрані %d %%)\n", (unsigned) (low_at / 1000), (unsigned) (fired_at / 1000),
           (unsigned) panel_bat::st().mv, (int) panel_bat::st().pct);
    check(fired && fired_at - low_at >= 59000 && fired_at - low_at <= 66000, "вимкнулась через ~60 с після появи 5 %");
    check(fired && panel_bat::st().pct == 5, "вимикається ще на 5 %");
    Run r3;
    check(!on_tick(r3, 1000, false, 3390, 1, false) && !on_tick(r3, 90000, false, 3390, 1, false), "захист вимкнено — працює");
    Run r4;
    bool any = false;
    for (uint32_t t = 0; t < 50000; t += 4000) any |= on_tick(r4, t + 1, true, 3520, 5, false);
    any |= on_tick(r4, 54001, true, 3540, 6, false);   // піднялось до 6 % — відлік спочатку
    for (uint32_t t = 58000; t < 100000; t += 4000) any |= on_tick(r4, t, true, 3520, 5, false);
    check(!any, "короткі провали до 5 % (менше 60 с поспіль) — працює");
    Run r5;
    check(!on_tick(r5, 1000, true, 2500, 0, false) && !on_tick(r5, 99000, true, 2500, 0, false), "акумулятора немає (< 2,8 В) — працює");
  }

  printf("2. Доба вимкнена без зарядника: сторож не будить (і з шумом АЦП), орієнтирів два, дотики — значок\n");
  {
    Rtc r;
    begin(r, R_RUN, 3520, 0, 0);
    check(next_s(r) == REF_S, "перший таймер — орієнтир через 3 с");
    on_wake(r, false, true, false, 3560, true, 3);
    check(next_s(r) == REF2_S - 3, "другий — через 20 хв");
    on_wake(r, false, true, false, 3570, true, REF2_S);
    check(next_s(r) == 0 && r.ref_mv == 3570, "далі таймера немає — сторож і дотик");
    struct V {
      float r, slow, fast, load;
      int noise;
      const char *name;
    } vs[] = {{0.40f, 0.45f, 0.16f, 0.12f, 3, "як ця банка (0,4 Ом, 0,12 А), шум ±3 мВ"},
              {0.40f, 0.90f, 0.16f, 0.12f, 3, "повільна релаксація вдвічі більша"},
              {0.40f, 0.45f, 0.40f, 0.12f, 3, "швидка релаксація в 2,5 раза більша"},
              {0.40f, 0.45f, 0.16f, 0.12f, 12, "шум ±12 мВ на кожному вимірі сторожа"}};
    for (const auto &x : vs) {
      Cell c;
      c.soc = 0.05f;
      c.r = x.r;
      c.slow_v_per_a = x.slow;
      c.fast_v_per_a = x.fast;
      c.pol = -x.load * x.slow;
      c.polf = -x.load * x.fast;
      std::vector<int> touches;
      for (int t = 2; t < 24 * 3600; t += (t < 1800 ? 37 : 7 * 60)) touches.push_back(t);
      const SleepRun o = sleep_sim(c, -1, 0, 24 * 3600, touches, x.load, x.noise);
      printf("    %s: таймером %d, сторож будив %d, дотиків %zu, значків %d\n", x.name, o.timers, o.ulp_wakes, touches.size(), o.icons);
      check(o.woke_ds == 0 && o.timers == 2 && o.ulp_wakes == 0 && o.icons == (int) touches.size(),
            "жодного запуску й жодного хибного пробудження; кожен дотик — значок");
    }
  }

  printf("3. Підключили зарядку — без дотику: анімація й увімкнення одразу\n");
  {
    const int at[] = {1, 2, 5, 30, 120, 600, 1300, 3600, 10 * 3600};
    for (float rr : {0.40f, 0.25f, 0.15f}) {
      int worst_ds = 0;
      bool all = true;
      for (int t : at) {
        Cell c;
        c.soc = 0.05f;
        c.r = rr;
        c.pol = -0.12f * 0.45f;
        c.polf = -0.12f * 0.16f;
        // у перші 3 с (до сторожа) з малим опором стрибок ховається у виміру-орієнтирі — тоді другий орієнтир (20 хв)
        const bool early_low = t < (int) REF_S && rr < 0.2f;
        const SleepRun o = sleep_sim(c, t, 0.45f, t + (early_low ? (int) REF2_S + 60 : 60), {});
        const int lat = o.woke_ds ? o.woke_ds - t * 10 : 99999;
        if (!o.woke_ds || !charge_why(o.why)) {
          all = false;
          printf("    ✗ r %.2f, зарядка на %d-й с — не прокинулась\n", rr, t);
        }
        if (early_low) printf("    r %.2f, зарядка на %d-й с (до сторожа): прокинулась на %d-й с — %s\n", rr, t, o.woke_s(), why_text(o.why));
        else worst_ds = std::max(worst_ds, lat);
      }
      printf("    r %.2f Ом, 0,45 А: від підключення до анімації — щонайбільше %.1f с\n", rr, worst_ds / 10.0);
      check(all && worst_ds <= 30, "сама, без дотику: ≤ 3 с (у перші 3 с сну — вимір-орієнтир, далі — сторож за 0,1–0,2 с)");
    }
    Cell lo;   // дуже малий опір (0,10 Ом): стрибок ~45 мВ < порогу сторожа — тоді дотик
    lo.soc = 0.05f;
    lo.r = 0.10f;
    lo.fast_v_per_a = 0.08f;
    lo.pol = -0.054f;
    const SleepRun o = sleep_sim(lo, 2000, 0.45f, 2100, {2030});
    printf("    r 0,10 Ом: %s на %d-й с після підключення\n", why_text(o.why), o.woke_s() - 2000);
    check(o.woke_ds && charge_why(o.why) && o.woke_s() <= 2030, "малий стрибок — найпізніше дотик");
  }

  printf("3a. Зарядку підключили, поки горів значок розряду (сторож тоді стоїть)\n");
  {
    Cell c;
    c.soc = 0.05f;
    c.r = 0.40f;
    c.pol = -0.054f;
    const SleepRun o = sleep_sim(c, 302, 0.45f, 400, {300});
    printf("    дотик на 300-й с, зарядка на 302-й: %s на %d-й с\n", o.woke_ds ? why_text(o.why) : "не прокинулась", o.woke_s());
    check(o.icons == 1 && o.woke_ds && charge_why(o.why) && o.woke_s() <= 308, "одразу після значка — анімація й запуск, без другого дотику");
  }

  printf("3b. Завади: сплеск +120 мВ на одному вимірі сторожа — сторож не будить (стрибок має триматись 3 виміри)\n");
  {
    Cell c;
    c.soc = 0.05f;
    c.r = 0.40f;
    c.pol = -0.054f;
    const SleepRun o = sleep_sim(c, -1, 0, 12 * 3600, {}, 0.12f, 3, 30);
    printf("    сплеск кожні 30 с, 12 год: сторож будив %d разів\n", o.ulp_wakes);
    check(o.woke_ds == 0 && o.ulp_wakes == 0, "сплески не будять панель");
    // минулого разу розбудив сторож, а то була не зарядка — цього разу без нього: зарядку бачить лише дотик
    Rtc r;
    begin(r, R_RUN, 3520, 0, 0, true);
    check(r.ulp_off == 1 && next_s(r) == REF_S, "«без сторожа» — і далі два орієнтири й дотик");
  }

  printf("4. Слабкий зарядник (80 мА): стрибок малий — сторож мовчить, дотик впізнає, коли банка підросте\n");
  {
    Cell c;
    c.soc = 0.05f;
    c.r = 0.40f;
    c.pol = -0.054f;
    std::vector<int> touches;
    for (int t = 1900; t < 12 * 3600; t += 600) touches.push_back(t);
    const SleepRun o = sleep_sim(c, 1800, 0.08f, 12 * 3600, touches);
    printf("    підключено на 30-й хв: увімкнулась на %d-й хв (%s)\n", o.woke_s() / 60, why_text(o.why));
    check(o.woke_ds && charge_why(o.why) && o.woke_s() < 3600, "увімкнулась від зарядки на одному з перших дотиків");
  }

  printf("5. Як власник 16.11: вимкнулась на 5 %% → дотик (значок) → зарядка (сама анімація) → робота → вийняли → знову\n");
  {
    PanelSim p;
    p.c.soc = 0.08f;
    p.c.r = 0.40f;
    while (!p.asleep && p.t < 4 * 3600) p.tick(false);
    check(p.asleep && p.sleeps == 1, "вимкнулась від розряду");
    for (int i = 0; i < 30; i++) p.tick(false);
    p.tick(false, true);
    check(p.asleep && p.icons == 1, "дотик без зарядки — значок, далі вимкнено");
    for (int i = 0; i < 20; i++) p.tick(false);
    const int plug = p.t;
    while (p.asleep && p.t < plug + 60) p.tick(true);
    printf("    зарядку підключили — увімкнулась за %d с (%s)\n", p.t - plug, why_text(p.last_why));
    check(!p.asleep && p.charge_wakes == 1 && p.t - plug <= 2 && p.last_why == W_CHARGE_PLUG, "без дотику, одразу");
    for (int i = 0; i < 180; i++) p.tick(true);
    check(!p.asleep, "на зарядці працює");
    const int unplug = p.t;
    while (!p.asleep && p.t < unplug + 3600) p.tick(false);
    printf("    зарядку вийняли — вимкнулась через %d с\n", p.t - unplug);
    check(p.asleep && p.sleeps == 2, "без зарядки знову вимкнено");
    for (int i = 0; i < 2; i++) p.tick(false);   // зарядку повернули на 2-й секунді — ще до сторожа (вимір-орієнтир)
    const int plug2 = p.t;
    while (p.asleep && p.t < plug2 + 60) p.tick(true);
    printf("    одразу підключили знову — увімкнулась за %d с\n", p.t - plug2);
    check(!p.asleep && p.charge_wakes == 2 && p.t - plug2 <= 3, "і щоразу при підключенні");
    for (int i = 0; i < 4 * 3600; i++) p.tick(true);
    printf("    4 год на зарядці: запусків %d, вимкнень %d, заряд %.0f %%\n", p.boots, p.sleeps, p.c.soc * 100);
    check(!p.asleep && p.sleeps == 2 && p.boots == 3, "далі працює — без циклів");
  }

  printf("6. Збій виміру, вимкнений захист, дотик\n");
  {
    Rtc r;
    begin(r, R_RUN, 3520, 0, 0);
    on_wake(r, false, true, false, 3560, true, 3);
    check(on_wake(r, true, false, false, -1, true, 100) == A_ICON && active(r), "дотик, вимір не вдався — значок");
    for (int i = 0; i < 3; i++) on_wake(r, true, false, false, -1, true, 200 + i);
    Act a = on_wake(r, true, false, false, 0, true, 300);
    check(a == A_WAKE && r.woke_why == W_ADC, "5 невдалих поспіль — увімкнулась (краще працювати, ніж спати навіки)");
    begin(r, R_RUN, 3520, 0, 0);
    check(on_wake(r, true, false, false, 3560, false, 50) == A_WAKE && r.woke_why == W_DISABLED, "захист вимкнули — увімкнулась");
    begin(r, R_RUN, 3520, 0, 0);
    check(on_wake(r, true, false, false, 3850, true, 50) == A_WAKE && r.woke_why == W_CHARGE_ABS, "дотик на 3,85 В — увімкнулась");
    begin(r, R_RUN, 3520, 0, 0);
    check(on_wake(r, true, false, false, 3600, true, 1) == A_ICON, "дотик до орієнтира, +80 мВ — значок");
    begin(r, R_RUN, 3520, 0, 0);
    check(on_wake(r, true, false, false, 3700, true, 1) == A_WAKE, "дотик до орієнтира, +180 мВ — зарядка");
    begin(r, R_RUN, 3520, 0, 0);
    on_wake(r, false, true, false, 3560, true, 3);
    check(on_wake(r, false, false, true, 3562, true, 500) == A_WAKE && r.woke_why == W_CHARGE_PLUG,
          "розбудив сторож (стрибок тримався 3 виміри) — «підключили зарядку»");
    check(charge_thr(3, 3) == CHG_DELTA_MV && charge_thr(3, 600) > charge_thr(3, 60) && charge_thr(REF2_S, REF2_S + 600) <= CHG_DELTA_MV + 2,
          "поріг дотику: одразу — 60 мВ, за хвилини після вимкнення — вищий, після 20 хв — знову ~60");
    UlpModel u;
    check(!u.step(2300, 40) && !u.step(2320, 40) && !u.step(2310, 40) && !u.step(2350, 40) && !u.step(2352, 40) && u.step(2351, 40),
          "модель сторожа: повільно — слідом; +40 і тримається 3 виміри — будити");
    UlpModel u2;
    check(!u2.step(2300, 40) && !u2.step(2350, 40) && !u2.step(2301, 40) && u2.cnt == 0 && u2.prev == 2301 && !u2.step(2310, 40),
          "модель сторожа: сплеск на одному вимірі — скинути, не будити");
  }

  printf("7. Стара перевірка (lowbat test): 4 пробудження по 20 с, значок на 2-му, вихід сам\n");
  {
    Rtc r;
    begin(r, R_TEST, 4150, 4, 20);
    check(next_s(r) == 20, "кожні 20 с");
    Act a1 = on_wake(r, false, true, false, 4150, true, 20), a2 = on_wake(r, false, true, false, 4151, true, 40);
    Act t = on_wake(r, true, false, false, 4149, true, 45);
    Act a3 = on_wake(r, false, true, false, 4150, true, 65), a4 = on_wake(r, false, true, false, 4152, true, 85);
    check(a1 == A_SLEEP && a2 == A_ICON && t == A_ICON && a3 == A_SLEEP && a4 == A_WAKE, "сон, значок, (дотик — значок), сон, кінець");
    check(r.woke_why == W_TEST_END && r.timer_n == 4 && r.touch_n == 1 && r.slept_s == 85, "звіт перевірки");
    check(r.min_mv == 4149 && r.max_mv == 4152, "справжні виміри записано");
  }

  printf("12. Перевірка за справжніми правилами (lowbat charge test): кінець за 10 хв, зарядка — раніше\n");
  {
    Rtc r;
    begin(r, R_TEST, 3700, 0, 0);
    r.test_real = 1;
    r.test_until_s = 600;
    check(next_s(r) == REF_S, "перший таймер — орієнтир");
    on_wake(r, false, true, false, 3710, true, 3);
    check(next_s(r) == 597, "далі — кінець перевірки (раніше за другий орієнтир)");
    check(on_wake(r, true, false, false, 3715, true, 100) == A_ICON, "дотик без зарядки — значок");
    check(on_wake(r, false, true, false, 3712, true, 600) == A_WAKE && r.woke_why == W_TEST_END, "10 хв — кінець перевірки");
    begin(r, R_TEST, 3700, 0, 0);
    r.test_real = 1;
    r.test_until_s = 600;
    on_wake(r, false, true, false, 3710, true, 3);
    check(on_wake(r, false, false, true, 3860, true, 60) == A_WAKE && charge_why(r.woke_why), "сторож — увімкнулась");
  }

  printf("8. Звичайний запуск\n");
  {
    check(on_boot(true, 3600, true, false) == R_BROWNOUT, "просадка живлення при 3,60 В — спати");
    check(on_boot(true, 4150, true, false) == R_NONE, "просадка, але 4,15 В (зарядник) — працювати");
    check(on_boot(false, 3350, true, false) == R_BOOT, "живлення подали, 3,35 В — спати");
    check(on_boot(false, 3530, true, false) == R_BOOT, "живлення подали, 3,53 В (5 %) — вимкнено");
    check(on_boot(false, 3540, true, false) == R_NONE, "3,54 В (6 %) — працювати (далі вирішить робота)");
    check(on_boot(false, 3300, true, true) == R_NONE, "нова прошивка не підтверджена — не спати (відкат OTA)");
    check(on_boot(false, 3300, false, false) == R_NONE, "захист вимкнено");
    check(on_boot(false, 0, true, false) == R_NONE && on_boot(true, -1, true, false) == R_NONE, "вимір не вдався — працювати");
  }

  printf("10. Повний заряд — 4,17 В (власник 15.11): 100 %% і «заряджено» (значок USB)\n");
  {
    // з чистого стану: повний цикл (5) закінчується на зарядці, і якщо там уже дійшло до 4,17 В, «заряджено» тримається
    // до 4,10 В включно (так задумано) — тоді перша перевірка тут рахувала б залишок чужого сценарію (15.11 23:20)
    panel_bat::reset();
    uint32_t t = 90000000;
    auto feed = [&](float v, int sec) {
      for (int i = 0; i < sec * 4; i++) {
        USB_SERIAL_JTAG.fram_num.sof_frame_index = (USB_SERIAL_JTAG.fram_num.sof_frame_index + 250) & 0x7FF;   // комп'ютер
        panel_bat::feed(v / 2.0f, t);
        t += 250;
      }
    };
    feed(4.10f, 60);
    check(panel_bat::charging() && !panel_bat::charged(), "4,10 В на USB — заряджається");
    feed(4.17f, 60);
    printf("    %s; %s\n", panel_bat::state_text(true), panel_bat::info_text(true));
    check(panel_bat::charged() && panel_bat::st().pct == 100, "4,17 В — заряджено, 100 %");
    feed(4.12f, 60);
    check(panel_bat::charged(), "4,12 В — ще заряджено (поріг скидання 4,10 В)");
    feed(4.08f, 60);
    check(!panel_bat::charged() && panel_bat::charging(), "4,08 В — знову «заряджається»");
  }

  printf("11. Перезапуск на USB з повним акумулятором (кадрів SOF немає — порт ніхто не відкрив): значок USB одразу\n");
  {
    uint32_t t = 120000000;
    auto feed = [&](float v, int sec) {   // без комп'ютера: лічильник SOF стоїть
      for (int i = 0; i < sec * 4; i++) {
        panel_bat::feed(v / 2.0f, t);
        t += 250;
      }
    };
    panel_bat::reset();
    feed(4.172f, 8);
    check(panel_bat::charged() && panel_bat::st().pct == 100 && !panel_bat::st().host, "старт на 4,17 В — заряджено (USB), 100 %");
    feed(4.172f, 10 * 60);
    check(panel_bat::charged(), "10 хв на 4,17 В — так і лишається");
    feed(4.10f, 8);   // кабель вийняли: −70 мВ
    check(!panel_bat::st().power && !panel_bat::charged() && panel_bat::st().pct < 100, "вийняли кабель — від акумулятора");
    panel_bat::reset();
    feed(4.12f, 6 * 60);
    check(!panel_bat::st().power, "старт на 4,12 В без зарядника, стоїть — від акумулятора (нижче повного)");
    panel_bat::reset();
    float v = 4.150f;
    for (int m = 0; m < 6; m++) feed(v += 0.002f, 60);   // 4,152 → 4,162: розряд іде, повного немає
    check(!panel_bat::st().power, "4,15–4,16 В, ледь росте — не «заряджено»");
    panel_bat::reset();
    feed(4.160f, 60);
    for (int m = 0; m < 6; m++) feed(4.168f, 60);
    check(panel_bat::st().power && panel_bat::charged(), "5 хв стоїть на 4,168 В — живлення ззовні, заряджено");
  }

  printf("9. Значок і анімація зарядки: усе в межах корпусу\n");
  {
    bool ok = true;
    for (int i = 0; i < ICON_N; i++)
      ok &= ICON[i].x >= 0 && ICON[i].y >= 0 && ICON[i].x + ICON[i].w <= 320 && ICON[i].y + ICON[i].h <= 240;
    check(ok, "прямокутники значка");
    // нутро корпусу: між боками (x 95…217) і між верхом і низом (y 85…155)
    bool in = true, apart = true;
    for (int k = 0; k < CHG_SEGS; k++) {
      const auto &q = CHG_SEG[k];
      in &= q.x >= 95 && q.x + q.w <= 217 && q.y >= 85 && q.y + q.h <= 155;
      if (k) apart &= CHG_SEG[k - 1].x + CHG_SEG[k - 1].w < q.x;
    }
    check(in && apart, "поділки — усередині корпусу, з проміжками");
    // многокутник «монотонний по y»: у кожному рядку перетинів ребер 0 або 2 (не 4 — тоді bolt_row загубив би половину);
    // порожні рядки — лише на гострих кінцях (зверху й знизу), посередині — ні
    bool mono = true, halo_in = true, halo_cov = true;
    int wmax = 0, first = -1, last = -1, gaps = 0;
    for (int y = BOLT_Y0; y < BOLT_Y1; y++) {
      const float yc = (float) y + 0.5f;
      int n = 0;
      for (int i = 0; i < BOLT_N; i++) {
        const Pt p0 = BOLT[i], p1 = BOLT[(i + 1) % BOLT_N];
        if ((p0.y <= yc && p1.y > yc) || (p1.y <= yc && p0.y > yc)) n++;
      }
      mono &= n == 0 || n == 2;
      int a, b, ha, hb;
      if (!bolt_row(y, a, b)) continue;
      if (first < 0) first = y;
      if (last >= 0 && y != last + 1) gaps++;
      last = y;
      wmax = std::max(wmax, b - a);
      if (!halo_row(y, ha, hb) || ha > a - HALO || hb < b + HALO) halo_cov = false;
    }
    const bool rows = mono && gaps == 0 && first >= 0 && first <= BOLT_Y0 + 3 && last >= BOLT_Y1 - 4;   // гострі кінці: 1–3 рядки тонші за піксель
    for (int y = BOLT_Y0 - HALO; y < BOLT_Y1 + HALO; y++) {
      int ha, hb;
      if (halo_row(y, ha, hb)) halo_in &= ha >= 95 && hb <= 217 && y >= 85 && y < 155;
    }
    printf("    блискавка: рядки %d…%d, найширший %d пікс.\n", first, last, wmax);
    check(rows, "у кожному рядку блискавки — один відрізок, без дірок (порожні — лише гострі кінці)");
    check(halo_cov && halo_in, "облямівка охоплює блискавку й не виходить за корпус");
    int dummy0, dummy1;
    check(!bolt_row(BOLT_Y0 - 1, dummy0, dummy1) && !bolt_row(BOLT_Y1, dummy0, dummy1), "поза рядками — нічого");
  }

  {   // 16.11 ~14:00: сторожа вимикає лише запуск, що сам почався з його пробудження
    printf("\nсторож після хибного пробудження\n");
    Rtc r{};
    begin(r, R_RUN, 3520, 0, 0);
    r.woke_why = W_CHARGE_PLUG;   // відмітка ранкової перевірки — у пам'яті RTC після кількох оновлень прошивки
    check(!ulp_fruitless(R_RUN, false, r, false),
          "відмітка «розбудив сторож» з давнього запуску (між ними — оновлення прошивки) сторожа не вимикає");
    check(ulp_fruitless(R_RUN, true, r, false), "цей запуск почався з пробудження сторожем і вище порога не було — без сторожа");
    check(!ulp_fruitless(R_RUN, true, r, true), "вище порога було (справжня зарядка) — сторож лишається");
    r.woke_why = W_CHARGE_TOUCH;
    check(!ulp_fruitless(R_RUN, true, r, false), "розбудив дотик — сторож лишається");
    r.woke_why = W_CHARGE_PLUG;
    check(!ulp_fruitless(R_MANUAL, true, r, false), "вимкнули кнопкою — правило не стосується");
  }

  printf(fails ? "\nНЕ ПРОЙДЕНО: %d\n" : "\nУсе пройдено\n", fails);
  return fails ? 1 : 0;
}
