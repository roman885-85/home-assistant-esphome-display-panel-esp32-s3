// «Під кімнату» — процедура (див. room_tune.h). Перенесено з YoDsp::roomTuneStart / roomTick / _rtFinish ПОТУЖНОГО РАДІО:
// ті самі кроки, пороги й частки. Відмінності панелі: налаштування людини живуть у YAML (тут — їхня копія, результат
// забирає take()), гучність і підсилення мікрофона ставлять зворотні виклики (кодек — компонент ESPHome).
#include "room_tune.h"
#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstring>

namespace esphome::duplex_i2s {

// Смуги еквалайзера ← терції заміру (радіо: ROOM_MAP). 31 Гц не міряється (тонів нижче 63 Гц немає).
static const int8_t ROOM_MAP[EQ_BANDS][3] = {{-1, -1, -1}, {0, 1, -1},    {2, 3, 4},    {5, 6, 7},    {8, 9, 10},
                                             {11, 12, 13}, {14, 15, 16}, {17, 18, 19}, {20, 21, 22}, {23, 24, -1}};

// Рівень кожної смуги — середня потужність її терцій, де тон вибивається з фону на 10 дБ; чутних смуг має бути хоч 5.
static bool sweep_bands(const RoomSweep &sw, float lvl[EQ_BANDS], bool ok[EQ_BANDS]) {
  int n = 0;
  for (int b = 0; b < EQ_BANDS; b++) {
    double pw = 0;
    int cnt = 0;
    for (int k = 0; k < 3; k++) {
      const int i = ROOM_MAP[b][k];
      if (i < 0) continue;
      const float d = sw.db(i), nz = sw.noise(i);
      if (std::isnan(d) || d - nz < 10.0f) continue;
      pw += pow(10.0, d / 10.0);
      cnt++;
    }
    ok[b] = cnt > 0;
    lvl[b] = cnt ? (float) (10.0 * log10(pw / cnt)) : 0.0f;
    if (cnt) n++;
  }
  return n >= 5;
}

// опора — середнє 500 Гц…4 кГц; нерівність — відхилення смуг 500 Гц…16 кГц (нижче маленький динамік не звучить)
static float bands_ref(const float *lvl, const bool *ok) {
  float r = 0;
  int c = 0;
  for (int b = 4; b <= 7; b++)
    if (ok[b]) {
      r += lvl[b];
      c++;
    }
  return c ? r / c : 0.0f;
}

static float bands_spread(const float *lvl, const bool *ok) {
  float m = 0;
  int c = 0;
  for (int b = 4; b < EQ_BANDS; b++)
    if (ok[b]) {
      m += lvl[b];
      c++;
    }
  if (c < 3) return 99.0f;
  m /= c;
  float v = 0;
  for (int b = 4; b < EQ_BANDS; b++)
    if (ok[b]) v += (lvl[b] - m) * (lvl[b] - m);
  return sqrtf(v / c);
}

// «6,1» — десяткова кома, як усюди на панелі
static void f1(char *out, size_t n, float v) {
  snprintf(out, n, "%.1f", v);
  for (char *p = out; *p; p++)
    if (*p == '.') *p = ',';
}

void RoomTune::logf_(const char *fmt, ...) {
  if (!this->log) return;
  char b[420];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(b, sizeof b, fmt, ap);
  va_end(ap);
  this->log(b);
}

int RoomTune::state() const {
  if (this->st_ == RT_IDLE) return 0;
  if (this->st_ < RT_DONE) return this->st_ == RT_STOP ? 1 : 2;
  return this->st_ == RT_DONE ? 3 : 4;
}

uint8_t RoomTune::progress() const {
  if (this->st_ >= RT_DONE) return 100;
  if (this->st_ == RT_IDLE || this->sw_ == nullptr) return 0;
  // лінійність 0–8 %, базовий 8–36 %, контрольні — по 21 % (радіо)
  const float in = this->sw_->state() == 1 ? (float) this->sw_->pos() / (float) RoomSweep::N : 0.0f;
  switch (this->st_) {
    case RT_STOP:
      return 0;
    case RT_LIN:
      return (uint8_t) (this->lin_step_ * 4);
    case RT_BASE:
      return (uint8_t) (8 + in * 28);
    case RT_VERIFY: {
      const int p = 36 + (this->iter_ - 1) * 21 + (int) (in * 21);
      return (uint8_t) (p > 99 ? 99 : p);
    }
    default:
      return 0;
  }
}

const char *RoomTune::start(const DspSettings &user, uint32_t now) {
  if (this->busy()) return "уже налаштовую";
  if (this->sw_ == nullptr || this->dsp_ == nullptr) return "звук панелі не запущено";
  this->user_ = user;
  memcpy(this->old_room_, user.room, EQ_BANDS);
  this->old_on_ = user.room_on;
  memcpy(this->room_, user.room, EQ_BANDS);
  this->room_on_ = user.room_on;
  this->st_ = RT_STOP;
  this->t_ = now;
  this->before_ = this->after_ = -1;
  this->res_ready_ = false;
  for (int b = 0; b < EQ_BANDS; b++) this->rel_[b] = NAN;
  snprintf(this->msg_, sizeof this->msg_, "зупиняю звук");
  return nullptr;
}

void RoomTune::abort() {
  if (this->st_ == RT_STOP) {
    this->finish_(false, "зупинено");
    return;
  }
  if (this->busy() && this->sw_ != nullptr) this->sw_->abort();
}

bool RoomTune::sweep_(int8_t level, uint32_t mask) {
  const char *why = this->sw_->start(level, this->test_gain_, mask, true);
  if (why != nullptr) {
    this->finish_(false, why);
    return false;
  }
  return true;
}

// поточна поправка → обробка на час заміру (рівно + захист динаміка + поправка)
void RoomTune::apply_room_(bool on) {
  memcpy(this->meas_.room, this->room_, EQ_BANDS);
  this->meas_.room_on = on;
  this->dsp_->configure(this->meas_);
}

// Кінець процедури: повернути людині підсилення мікрофона, гучність і обробку — і сказати, чим закінчилось (радіо: _rtFinish)
void RoomTune::finish_(bool ok, const char *msg) {
  if (this->mic_gain) this->mic_gain(this->mic_gain_normal);
  if (this->codec_test) this->codec_test(false);
  if (!ok) {
    memcpy(this->room_, this->old_room_, EQ_BANDS);
    this->room_on_ = this->old_on_;
  }
  DspSettings s = this->user_;
  memcpy(s.room, this->room_, EQ_BANDS);
  s.room_on = this->room_on_;
  if (this->dsp_ != nullptr) this->dsp_->configure(s);
  snprintf(this->msg_, sizeof this->msg_, "%s", msg);
  this->st_ = ok ? RT_DONE : RT_FAIL;
  this->res_ok_ = ok;
  this->res_ready_ = true;
  char a[12], b[12];
  f1(a, sizeof a, this->before_);
  f1(b, sizeof b, this->after_);
  this->logf_("під кімнату: %s (нерівність %s -> %s дБ); поправка %s: %d %d %d %d %d %d %d %d %d %d", msg, a, b,
              this->room_on_ ? "увімкнена" : "вимкнена", this->room_[0], this->room_[1], this->room_[2], this->room_[3],
              this->room_[4], this->room_[5], this->room_[6], this->room_[7], this->room_[8], this->room_[9]);
}

bool RoomTune::take(int8_t room[EQ_BANDS], bool &on, bool &ok) {
  if (!this->res_ready_) return false;
  this->res_ready_ = false;
  memcpy(room, this->room_, EQ_BANDS);
  on = this->room_on_;
  ok = this->res_ok_;
  return true;
}

void RoomTune::tick(uint32_t now) {
  if (this->st_ == RT_IDLE || this->st_ >= RT_DONE) return;
  if (this->st_ == RT_STOP) {
    if (this->playing && this->playing()) {
      if (now - this->t_ > 4000) this->finish_(false, "звук не зупиняється");
      return;
    }
    // рівно: еквалайзер, поправка, тонкомпенсація й віртуальний бас — на час заміру геть; захист динаміка лишається
    this->meas_ = this->user_;
    this->meas_.eq_on = false;
    this->meas_.loud = 0;
    this->meas_.vbass = 0;
    this->apply_room_(false);
    this->gain_step_ = 4;   // 24 дБ — типове підсилення мікрофона радіо (у панелі звичайно 42 дБ: впиралось би в стелю)
    if (this->mic_gain) this->mic_gain(this->gain_step_);
    if (this->codec_test) this->codec_test(true);
    this->test_gain_ = 0.35f;
    this->lin_step_ = 0;
    this->lin_tries_ = 0;
    this->st_ = RT_LIN;
    snprintf(this->msg_, sizeof this->msg_, "перевіряю мікрофон");
    this->sweep_(-12, 1u << 12);   // 1 кГц, гучніше
    return;
  }
  const int ss = this->sw_->state();
  if (ss == 1) return;   // замір ще йде
  if (ss != 2) {
    const char *w = this->sw_->why();
    this->finish_(false, (w != nullptr && *w) ? w : "перервано");
    return;
  }

  if (this->st_ == RT_LIN) {
    if (this->lin_step_ == 0) {
      this->lin_a_ = this->sw_->db(12);
      this->lin_peak_ = this->sw_->peak();
      this->lin_step_ = 1;
      this->sweep_(-24, 1u << 12);   // той самий тон на 12 дБ тихіше
      return;
    }
    const float diff = this->lin_a_ - this->sw_->db(12);
    const bool clip = this->lin_peak_ > 29000;
    const bool lin = !std::isnan(diff) && fabsf(diff - 12.0f) <= 2.0f && !clip;
    this->logf_("під кімнату: лінійність — різниця %.1f дБ (має бути 12), пік %d, підсилення мікрофона %u (%u дБ), гучність тонів %.3f",
                diff, this->lin_peak_, (unsigned) this->gain_step_, (unsigned) this->gain_step_ * 6u, this->test_gain_);
    if (!lin) {
      if (++this->lin_tries_ > 4) {
        this->finish_(false, "мікрофон спотворює звук");
        return;
      }
      // зменшуємо спершу підсилення мікрофона, далі — гучність тонів
      if (this->gain_step_ >= 2) {
        this->gain_step_ -= 2;
        if (this->mic_gain) this->mic_gain(this->gain_step_);
      } else if (this->test_gain_ > 0.06f) {
        this->test_gain_ *= 0.5f;
      } else {
        this->finish_(false, "мікрофон спотворює звук");
        return;
      }
      this->lin_step_ = 0;
      this->sweep_(-12, 1u << 12);
      return;
    }
    this->st_ = RT_BASE;
    snprintf(this->msg_, sizeof this->msg_, "слухаю тони");
    this->sweep_(-12, 0);
    return;
  }

  float lvl[EQ_BANDS];
  bool ok[EQ_BANDS];
  if (!sweep_bands(*this->sw_, lvl, ok)) {
    this->finish_(false, "мікрофон не чує тонів");
    return;
  }
  const float ref = bands_ref(lvl, ok), spread = bands_spread(lvl, ok);
  for (int b = 0; b < EQ_BANDS; b++) this->rel_[b] = ok[b] ? lvl[b] - ref : NAN;

  if (this->st_ == RT_BASE) {
    this->before_ = spread;
    {
      char line[360];
      int w = 0;
      for (int i = 0; i < RoomSweep::N && w < (int) sizeof line - 24; i++)
        w += snprintf(line + w, sizeof line - w, "%s%u:%.0f/%.0f", i ? " " : "", (unsigned) RoomSweep::hz(i), this->sw_->db(i),
                      this->sw_->noise(i));
      this->logf_("під кімнату: тони/фон, дБ — %s", line);
    }
    for (int b = 0; b < EQ_BANDS; b++) {
      this->can_[b] = ok[b] && lvl[b] - ref > -15.0f;   // тут динамік звучить — можна правити
      float c = this->can_[b] ? -(lvl[b] - ref) * 0.7f : 0.0f;
      if (c > 6) c = 6;
      if (c < -9) c = -9;
      this->corr_[b] = c;
      this->room_[b] = (int8_t) lroundf(c);
    }
    memcpy(this->best_, this->room_, EQ_BANDS);
    this->best_spread_ = this->before_;
    this->logf_("під кімнату: нерівність %.1f дБ; поправка %d %d %d %d %d %d %d %d %d %d", spread, this->room_[0], this->room_[1],
                this->room_[2], this->room_[3], this->room_[4], this->room_[5], this->room_[6], this->room_[7], this->room_[8],
                this->room_[9]);
    this->apply_room_(true);
    this->iter_ = 1;
    this->st_ = RT_VERIFY;
    snprintf(this->msg_, sizeof this->msg_, "перевіряю результат");
    this->sweep_(-12, 0);
    return;
  }

  if (this->st_ == RT_VERIFY) {
    this->logf_("під кімнату: прохід %u — нерівність %.1f дБ (було %.1f)", (unsigned) this->iter_, spread, this->before_);
    const bool better = spread < this->best_spread_ - 0.2f;
    if (better) {
      this->best_spread_ = spread;
      memcpy(this->best_, this->room_, EQ_BANDS);
    }
    if (this->iter_ < 3 && better) {
      // що лишилось нерівним — доправляємо (60 % залишку)
      for (int b = 0; b < EQ_BANDS; b++) {
        if (!this->can_[b] || !ok[b]) continue;
        float c = this->corr_[b] - (lvl[b] - ref) * 0.6f;
        if (c > 6) c = 6;
        if (c < -9) c = -9;
        this->corr_[b] = c;
        this->room_[b] = (int8_t) lroundf(c);
      }
      this->apply_room_(true);
      this->iter_++;
      snprintf(this->msg_, sizeof this->msg_, "уточнюю (%u)", (unsigned) this->iter_);
      this->sweep_(-12, 0);
      return;
    }
    memcpy(this->room_, this->best_, EQ_BANDS);
    this->after_ = this->best_spread_;
    char a[12], b[12], m[96];
    f1(a, sizeof a, this->before_);
    f1(b, sizeof b, this->best_spread_);
    if (this->best_spread_ <= this->before_ - 1.0f) {
      this->room_on_ = true;
      snprintf(m, sizeof m, "рівніше: було %s, стало %s дБ", a, b);
    } else {
      this->room_on_ = false;
      snprintf(m, sizeof m, "поправка не потрібна (%s дБ)", a);
    }
    this->finish_(true, m);
  }
}

}  // namespace esphome::duplex_i2s
