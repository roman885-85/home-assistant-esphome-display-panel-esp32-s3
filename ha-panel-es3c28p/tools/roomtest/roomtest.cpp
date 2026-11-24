// Перевірка «Під кімнату» на комп'ютері (15.11.2026): той самий код, що в прошивці (duplex_i2s/room_sweep, room_tune, panel_dsp),
// але замість шини ES8311 — модель: ЦАП → динамік і кімната (фільтри) → мікрофон (підсилення, шум, гул, упор у 16 біт),
// із затримкою шини туди й назад 60 мс. Блоки по 480 кадрів, як у задачі шини панелі: спершу прийом, потім передача.
//   tools/roomtest/run.sh
#include <cmath>
#include <cstdio>
#include <cstring>
#include <random>
#include <string>
#include <vector>
#include "panel_dsp.h"
#include "room_sweep.h"
#include "room_tune.h"

using namespace esphome::duplex_i2s;

static int fails = 0;
static void check(bool c, const char *m) {
  printf("%s %s\n", c ? "  ✓" : "  ✗", m);
  if (!c) fails++;
}

struct Bq {
  double b0 = 1, b1 = 0, b2 = 0, a1 = 0, a2 = 0, z1 = 0, z2 = 0;
  double run(double x) {
    double y = b0 * x + z1;
    z1 = b1 * x - a1 * y + z2;
    z2 = b2 * x - a2 * y;
    return y;
  }
  double mag_db(double f, double fs) const {
    double w = 2 * M_PI * f / fs;
    double nr = b0 + b1 * cos(w) + b2 * cos(2 * w), ni = -(b1 * sin(w) + b2 * sin(2 * w));
    double dr = 1 + a1 * cos(w) + a2 * cos(2 * w), di = -(a1 * sin(w) + a2 * sin(2 * w));
    return 10 * log10((nr * nr + ni * ni) / (dr * dr + di * di));
  }
};
static Bq peak(double fs, double f, double Q, double db) {
  Bq q;
  double A = pow(10, db / 40), w = 2 * M_PI * f / fs, c = cos(w), al = sin(w) / (2 * Q), a0 = 1 + al / A;
  q.b0 = (1 + al * A) / a0; q.b1 = -2 * c / a0; q.b2 = (1 - al * A) / a0; q.a1 = -2 * c / a0; q.a2 = (1 - al / A) / a0;
  return q;
}
static Bq hpf(double fs, double f, double Q) {
  Bq q;
  double w = 2 * M_PI * f / fs, c = cos(w), al = sin(w) / (2 * Q), a0 = 1 + al;
  q.b0 = (1 + c) / 2 / a0; q.b1 = -(1 + c) / a0; q.b2 = q.b0; q.a1 = -2 * c / a0; q.a2 = (1 - al) / a0;
  return q;
}
static Bq lpf(double fs, double f, double Q) {
  Bq q;
  double w = 2 * M_PI * f / fs, c = cos(w), al = sin(w) / (2 * Q), a0 = 1 + al;
  q.b0 = (1 - c) / 2 / a0; q.b1 = (1 - c) / a0; q.b2 = q.b0; q.a1 = -2 * c / a0; q.a2 = (1 - al) / a0;
  return q;
}
static Bq hshelf(double fs, double f, double db) {
  Bq q;
  double A = pow(10, db / 40), w = 2 * M_PI * f / fs, c = cos(w), s = sin(w), al = s / 2 * sqrt(2.0), sA = 2 * sqrt(A) * al;
  double a0 = (A + 1) - (A - 1) * c + sA;
  q.b0 = A * ((A + 1) + (A - 1) * c + sA) / a0; q.b1 = -2 * A * ((A - 1) + (A + 1) * c) / a0;
  q.b2 = A * ((A + 1) + (A - 1) * c - sA) / a0; q.a1 = 2 * ((A - 1) - (A + 1) * c) / a0; q.a2 = ((A + 1) - (A - 1) * c - sA) / a0;
  return q;
}

// Модель «ЦАП → динамік → кімната → мікрофон → АЦП»
struct Room {
  double fs = 48000;
  std::vector<Bq> chain;          // АЧХ динаміка й кімнати
  bool silent = false;            // динамік мовчить (підсилювач вимкнено)
  bool loopback = false;          // без кімнати: мікрофон = те, що пішло на ЦАП (перевірка точності)
  double couple_db = -18;         // ЦАП (повна шкала) → мікрофон (до підсилення) на 1 кГц
  double dac_db = 0;              // гучність кодека (ставить codec_test)
  int mic_step = 7;               // підсилення мікрофона, кроки по 6 дБ (ставить mic_gain)
  double noise_dbfs = -82;        // фон кімнати до підсилення, білий
  double hum_dbfs = -70;          // гул 50 Гц до підсилення
  double h2 = 0.01;               // друга гармоніка динаміка (частка амплітуди)
  size_t lat = 2880;              // затримка шини туди й назад, кадрів (60 мс)
  std::vector<double> dly;
  size_t dpos = 0;
  std::mt19937 rng{12345};
  std::normal_distribution<double> nd{0, 1};
  uint64_t n = 0;
  Room() { dly.assign(lat, 0.0); }
  double true_db(double f) const {   // справжня АЧХ (без зв'язку й підсилень)
    double r = 0;
    for (auto &q : chain) r += q.mag_db(f, fs);
    return r;
  }
  // один кадр: x — що пішло на ЦАП (частка повної шкали); повертає відлік мікрофона int16
  int16_t step(double x) {
    double in = dly[dpos];
    dly[dpos] = x;
    dpos = (dpos + 1) % dly.size();
    double y;
    if (loopback) {
      y = in;
    } else {
      double s = in * pow(10, dac_db / 20);
      if (silent) s = 0;
      for (auto &q : chain) s = q.run(s);
      s = s + h2 * s * s * 4;   // спотворення динаміка
      s *= pow(10, couple_db / 20);
      s += pow(10, noise_dbfs / 20) * nd(rng);
      s += pow(10, hum_dbfs / 20) * sin(2 * M_PI * 50 * (double) n / fs);
      y = s * pow(10, mic_step * 6.0 / 20);
    }
    n++;
    double v = y * 32768.0;
    if (v > 32767) v = 32767;
    if (v < -32768) v = -32768;
    return (int16_t) lrint(v);
  }
};

// Шина: блоки по 480 кадрів, спершу прийом (те, що грало раніше), потім передача — як DuplexI2S::run_()
struct Bus {
  Room &room;
  RoomSweep sw;
  PanelDsp dsp;
  std::vector<int16_t> tx = std::vector<int16_t>(960), rx = std::vector<int16_t>(960);
  std::vector<double> pending = std::vector<double>(480, 0.0);   // що пішло на ЦАП у попередньому блоці
  bool other = false;
  explicit Bus(Room &r) : room(r) {}
  void block() {
    for (int j = 0; j < 480; j++) rx[2 * j] = rx[2 * j + 1] = room.step(pending[j]);
    std::fill(tx.begin(), tx.end(), 0);
    if (sw.running()) {
      if (sw.block(tx.data(), 480, rx.data(), 480, 0, other, 48000.0f) && sw.dsp()) dsp.process(tx.data(), 480, sw.gain(), sw.gain());
    }
    for (int j = 0; j < 480; j++) pending[j] = tx[2 * j] / 32768.0;
  }
};

static void run_sweep(Bus &bus, int8_t dbfs, float gain, uint32_t mask, bool dsp) {
  check(bus.sw.start(dbfs, gain, mask, dsp) == nullptr, "замір почався");
  for (int k = 0; k < 4000 && bus.sw.state() == 1; k++) bus.block();
}

int main() {
  // ---- 1. точність двигуна: мікрофон = ЦАП (без кімнати)
  printf("1. Точність заміру (мікрофон = те, що пішло на ЦАП)\n");
  {
    Room r;
    r.loopback = true;
    Bus bus(r);
    DspSettings s;
    bus.dsp.configure(s);
    run_sweep(bus, -12, 0.35f, 0, false);
    check(bus.sw.state() == 2, "замір закінчився сам");
    const float want = -12.0f + 20.0f * log10f(0.35f);
    float worst = 0, worst_h = -200, worst_n = -200;
    for (int i = 0; i < RoomSweep::N; i++) {
      worst = std::max(worst, fabsf(bus.sw.db(i) - want));
      if (!std::isnan(bus.sw.h2(i))) worst_h = std::max(worst_h, bus.sw.h2(i));
      worst_n = std::max(worst_n, bus.sw.noise(i));
    }
    printf("    очікую %.2f дБ на всіх 25 частотах; найбільше відхилення %.3f дБ; гармоніки ≤ %.0f дБ; фон ≤ %.0f дБ\n", want,
           worst, worst_h, worst_n);
    check(worst < 0.15f, "рівень тону на всіх частотах точний (±0,15 дБ)");
    check(worst_h < -60, "гармонік немає (чистий тон)");
    check(worst_n < -100, "у тиші — тиша");
  }
  // ---- 2. через обробку: поправка +6 дБ на 1 кГц видна в замірі
  printf("2. Тони через обробку радіо (поправка +6 дБ на 1 кГц)\n");
  {
    Room r;
    r.loopback = true;
    Bus bus(r);
    DspSettings s;
    s.room_on = true;
    s.room[5] = 6;
    bus.dsp.configure(s);
    run_sweep(bus, -12, 0.35f, 0, true);
    const float base = -12.0f + 20.0f * log10f(0.35f);
    printf("    1 кГц: %.2f дБ (очікую %.2f), 250 Гц: %.2f, 8 кГц: %.2f\n", bus.sw.db(12), base + bus.dsp.response_db(1000),
           bus.sw.db(6), bus.sw.db(21));
    check(fabsf(bus.sw.db(12) - (base + bus.dsp.response_db(1000))) < 0.3f, "підйом обробки чути в замірі");
    check(fabsf(bus.sw.db(6) - (base + bus.dsp.response_db(250))) < 0.3f, "сусідні смуги — як АЧХ обробки");
  }
  // ---- 3. справжня процедура в «кімнаті»
  auto make_room = [](Room &r) {
    r.chain.push_back(hpf(48000, 330, 0.7));          // маленький динамік: басу немає
    r.chain.push_back(peak(48000, 800, 1.2, -6));     // провал кімнати
    r.chain.push_back(peak(48000, 2600, 1.6, 7));     // резонанс корпусу
    r.chain.push_back(hshelf(48000, 9000, -8));       // верх слабший
    r.chain.push_back(lpf(48000, 15000, 0.7));
  };
  auto band_spread = [](Room &r, PanelDsp *d) {      // справжня нерівність 500 Гц…16 кГц (смуги як у процедурі)
    static const int MAP[10][3] = {{-1, -1, -1}, {0, 1, -1}, {2, 3, 4}, {5, 6, 7}, {8, 9, 10}, {11, 12, 13}, {14, 15, 16}, {17, 18, 19}, {20, 21, 22}, {23, 24, -1}};
    double lv[10];
    for (int b = 4; b < 10; b++) {
      double pw = 0;
      int c = 0;
      for (int k = 0; k < 3; k++) {
        int i = MAP[b][k];
        if (i < 0) continue;
        double f = RoomSweep::hz(i), db = r.true_db(f) + (d ? d->response_db(f) : 0);
        pw += pow(10, db / 10);
        c++;
      }
      lv[b] = 10 * log10(pw / c);
    }
    double m = 0;
    for (int b = 4; b < 10; b++) m += lv[b];
    m /= 6;
    double v = 0;
    for (int b = 4; b < 10; b++) v += (lv[b] - m) * (lv[b] - m);
    return sqrt(v / 6);
  };
  auto tune = [&](Room &r, Bus &bus, RoomTune &t, DspSettings user, int max_blocks) {
    t.bind(&bus.sw, &bus.dsp);
    t.mic_gain = [&r](uint8_t s) { r.mic_step = s; };
    t.codec_test = [&r](bool on) { r.dac_db = on ? 0.0 : -12.0; };
    t.playing = []() { return false; };
    t.log = [](const char *s) { printf("    [журнал] %s\n", s); };
    bus.dsp.configure(user);
    const char *w = t.start(user, 0);
    check(w == nullptr, "процедура почалась");
    uint32_t now = 0;
    for (int k = 0; k < max_blocks && t.busy(); k++) {
      bus.block();
      now += 10;
      t.tick(now);
    }
    return now;
  };
  printf("3. «Під кімнату» в моделі кімнати (провал 800 Гц −6, резонанс 2,6 кГц +7, верх −8 дБ)\n");
  {
    Room r;
    make_room(r);
    Bus bus(r);
    RoomTune t;
    DspSettings user;
    user.guard = 1;       // захист динаміка людини має лишитись на час заміру
    user.eq_on = true;    // еквалайзер людини — на час заміру геть, потім назад
    user.eq[9] = 3;
    const uint32_t ms = tune(r, bus, t, user, 20000);
    int8_t room[10];
    bool on = false, ok = false;
    const bool got = t.take(room, on, ok);
    printf("    тривало %.1f с; стан %d; «%s»; поправка:", ms / 1000.0, t.state(), t.msg());
    for (int b = 0; b < 10; b++) printf(" %+d", room[b]);
    printf("\n");
    check(got && ok, "результат готовий і вдалий");
    check(on, "поправку ввімкнено");
    check(r.mic_step == 7 && r.dac_db == -12.0, "підсилення мікрофона й гучність людини повернуто");
    PanelDsp corr;
    DspSettings cs;
    cs.room_on = true;
    memcpy(cs.room, room, 10);
    corr.configure(cs);
    const double sb = band_spread(r, nullptr), sa = band_spread(r, &corr);
    printf("    справжня нерівність 500 Гц…16 кГц: було %.1f дБ, з поправкою %.1f дБ (процедура: %.1f → %.1f)\n", sb, sa,
           t.before(), t.after());
    check(sa < sb - 1.5, "звук справді рівніший (за справжньою АЧХ моделі)");
    check(room[2] == 0 && room[1] == 0, "низ, якого динамік не грає, не підіймаємо");
    check(room[4] > 0 || room[5] > 0, "провал біля 800 Гц піднято");
    check(room[6] < 0 || room[7] < 0, "резонанс 2,6 кГц прибрано");
    check(ms < 120000, "уклалась у дві хвилини");
  }
  printf("4. Мікрофон упирається в стелю на 24 дБ — процедура сама зменшує підсилення\n");
  {
    Room r;
    make_room(r);
    r.couple_db = 6;   // динамік упритул: на 24 дБ тон 1 кГц упирається в 16 біт
    Bus bus(r);
    RoomTune t;
    DspSettings user;
    tune(r, bus, t, user, 20000);
    int8_t room[10];
    bool on = false, ok = false;
    t.take(room, on, ok);
    printf("    «%s», підсилення після — крок %d\n", t.msg(), r.mic_step);
    check(ok, "вийшло і з гучним динаміком");
    check(r.mic_step == 7, "звичайне підсилення повернуто");
  }
  printf("5. Динамік мовчить — «мікрофон не чує тонів», налаштування людини як були\n");
  {
    Room r;
    make_room(r);
    r.silent = true;
    Bus bus(r);
    RoomTune t;
    DspSettings user;
    user.room_on = true;
    user.room[5] = 2;
    tune(r, bus, t, user, 20000);
    int8_t room[10];
    bool on = false, ok = true;
    t.take(room, on, ok);
    printf("    «%s»\n", t.msg());
    check(!ok && on && room[5] == 2, "не вийшло — стара поправка лишилась");
    check(r.mic_step == 7 && r.dac_db == -12.0, "підсилення й гучність повернуто");
  }
  printf("6. Посеред заміру панель заговорила — замір перервано, усе повернуто\n");
  {
    Room r;
    make_room(r);
    Bus bus(r);
    RoomTune t;
    DspSettings user;
    t.bind(&bus.sw, &bus.dsp);
    t.mic_gain = [&r](uint8_t s) { r.mic_step = s; };
    t.codec_test = [&r](bool on) { r.dac_db = on ? 0.0 : -12.0; };
    t.start(user, 0);
    uint32_t now = 0;
    for (int k = 0; k < 20000 && t.busy(); k++) {
      bus.other = now > 9000;
      bus.block();
      now += 10;
      t.tick(now);
    }
    printf("    «%s» на %.1f с\n", t.msg(), now / 1000.0);
    check(t.state() == 4, "не вийшло (перервано)");
    check(r.mic_step == 7 && r.dac_db == -12.0, "підсилення й гучність повернуто");
  }
  printf("7. Кнопка «Зупинити»\n");
  {
    Room r;
    make_room(r);
    Bus bus(r);
    RoomTune t;
    DspSettings user;
    t.bind(&bus.sw, &bus.dsp);
    t.mic_gain = [&r](uint8_t s) { r.mic_step = s; };
    t.codec_test = [&r](bool on) { r.dac_db = on ? 0.0 : -12.0; };
    t.start(user, 0);
    uint32_t now = 0;
    for (int k = 0; k < 20000 && t.busy(); k++) {
      if (now == 5000) t.abort();
      bus.block();
      now += 10;
      t.tick(now);
    }
    printf("    «%s» на %.1f с\n", t.msg(), now / 1000.0);
    check(t.state() == 4 && now < 6000, "зупинилось одразу");
  }
  printf("\n%s: %d помилок\n", fails ? "НЕ ПРОЙДЕНО" : "ПРОЙДЕНО", fails);
  return fails ? 1 : 0;
}
