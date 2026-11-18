// Замір кімнати — «двигун» (див. room_sweep.h). Перенесено з yoMic::_sweep ПОТУЖНОГО РАДІО: той самий розклад, ті самі
// частоти, те саме вікно Ганна й та сама величина (амплітуда частоти, частка повної шкали). Різниця лише в тому, що відліки
// не записуються в пам'ять, а одразу додаються до сум (шина панелі не може стояти, поки рахується аналіз).
#pragma GCC optimize("O2")
#include "room_sweep.h"
#include <cmath>
#include <cstring>

namespace esphome::duplex_i2s {

static const uint16_t SW_HZ[RoomSweep::N] = {63,   80,   100,  125,  160,  200,  250,  315,   400,   500,   630,   800, 1000,
                                             1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000};

uint16_t RoomSweep::hz(int i) { return (i >= 0 && i < N) ? SW_HZ[i] : 0; }

void RoomSweep::Bin::init(float f, float fs) {
  const double w = 2.0 * M_PI * (double) f / (double) fs;
  this->cr = 1.0f;
  this->ci = 0.0f;
  this->sr = (float) cos(w);
  this->si = (float) -sin(w);
  this->ar = this->ai = 0.0f;
}

void RoomSweep::Bin::renorm() {
  const float m = this->cr * this->cr + this->ci * this->ci;
  if (m > 0.0f) {
    const float k = 1.0f / sqrtf(m);
    this->cr *= k;
    this->ci *= k;
  }
}

float RoomSweep::Bin::amp(float wsum) const {
  return wsum > 0.0f ? 2.0f * sqrtf(this->ar * this->ar + this->ai * this->ai) / wsum : 0.0f;
}

static float to_db(float a) { return a > 1e-7f ? 20.0f * log10f(a) : -140.0f; }

const char *RoomSweep::start(int8_t dbfs, float gain, uint32_t mask, bool dsp) {
  if (this->state_.load() == 1 || this->req_.load()) return "уже міряю";
  if (dbfs > -6) dbfs = -6;
  if (dbfs < -40) dbfs = -40;
  this->dbfs_ = dbfs;
  this->gain_ = gain < 0.0f ? 0.0f : (gain > 1.0f ? 1.0f : gain);
  this->mask_ = mask ? mask : 0x1FFFFFFu;
  this->dsp_ = dsp;
  this->why_ = "";
  this->stop_.store(false);
  this->pos_.store(0);
  this->req_.store(true, std::memory_order_release);
  this->state_.store(1, std::memory_order_release);
  return nullptr;
}

void RoomSweep::begin_(float fs) {
  this->fs_ = fs;
  for (int i = 0; i < N; i++) this->db_[i] = this->noise_[i] = this->h2_[i] = this->h3_[i] = NAN;
  this->peak_ = 0;
  this->amp_ = 32767.0f * powf(10.0f, (float) this->dbfs_ / 20.0f);
  this->seg_ = SEG_SETTLE;   // 200 мс тиші: підсилювач устоявся
  this->seg_t_ = 0;
  this->seg_len_ = (uint32_t) (fs / 5.0f);
  this->tone_ = -1;
  this->w0_ = this->wn_ = 0;
}

// вікно аналізу з початку: фазор Ганна cos(2πk/(W−1)) і сума ваг
static void win_reset(float &hc, float &hs, float &hwc, float &hws, float &wsum, uint32_t W) {
  const double a = 2.0 * M_PI / (double) (W > 1 ? W - 1 : 1);
  hc = 1.0f;
  hs = 0.0f;
  hwc = (float) cos(a);
  hws = (float) sin(a);
  wsum = 0.0f;
}

void RoomSweep::next_tone_(int from, float fs) {
  int i = from;
  while (i < N && !((this->mask_ >> i & 1u) && (float) SW_HZ[i] < fs * 0.45f)) i++;
  if (i >= N) {
    this->seg_ = SEG_DONE;
    this->wn_ = 0;
    return;
  }
  this->tone_ = i;
  this->seg_ = SEG_TONE;   // 600 мс тону; аналіз з 300-ї мс 250 мс (затримка шини туди й назад — до ~70 мс)
  this->seg_t_ = 0;
  this->seg_len_ = (uint32_t) (fs * 0.6f);
  this->w0_ = (uint32_t) (fs * 0.3f);
  this->wn_ = (uint32_t) (fs / 4.0f);
  const float f = (float) SW_HZ[i];
  const double w = 2.0 * M_PI * (double) f / (double) fs;
  this->gc_ = 1.0f;   // sin(0) = 0: тон починається з нуля, як у радіо (phase = 0)
  this->gs_ = 0.0f;
  this->gwc_ = (float) cos(w);
  this->gws_ = (float) sin(w);
  for (int k = 0; k < 3; k++) {
    const float fk = f * (float) (k + 1);
    this->tb_on_[k] = k == 0 || fk < fs * 0.48f;
    if (this->tb_on_[k]) this->tb_[k].init(fk, fs);
  }
  win_reset(this->hc_, this->hs_, this->hwc_, this->hws_, this->wsum_, this->wn_);
}

void RoomSweep::finish_tone_() {
  const int i = this->tone_;
  if (i < 0 || i >= N) return;
  const float a = this->tb_[0].amp(this->wsum_);
  this->db_[i] = to_db(a);
  if (this->tb_on_[1]) this->h2_[i] = to_db(this->tb_[1].amp(this->wsum_)) - this->db_[i];
  if (this->tb_on_[2]) this->h3_[i] = to_db(this->tb_[2].amp(this->wsum_)) - this->db_[i];
}

bool RoomSweep::block(int16_t *tx, size_t frames, const int16_t *rx, size_t rx_frames, int ch, bool other, float fs) {
  if (this->state_.load(std::memory_order_acquire) != 1) return false;
  if (this->req_.load(std::memory_order_acquire)) {
    this->begin_(fs);
    this->req_.store(false, std::memory_order_release);
  }
  if (other || this->stop_.load()) {
    this->why_ = other ? "у динамік пішов інший звук" : "зупинено";
    this->state_.store(3, std::memory_order_release);
    return false;
  }
  const float sfs = this->fs_;
  const uint32_t FADE = (uint32_t) (sfs / 100.0f);   // 10 мс наростання й спаду — без клацань
  const float gmul = this->dsp_ ? 1.0f : this->gain_;  // з обробкою множник дає вона (process(gain))
  const float K = 1.0f / 32768.0f;
  for (size_t j = 0; j < frames; j++) {
    // ---- звук
    float v = 0.0f;
    if (this->seg_ == SEG_TONE) {
      float g = 1.0f;
      if (this->seg_t_ < FADE) g = (float) this->seg_t_ / (float) FADE;
      else if (this->seg_len_ - this->seg_t_ < FADE) g = (float) (this->seg_len_ - this->seg_t_) / (float) FADE;
      v = this->amp_ * gmul * g * this->gs_;
      const float c = this->gc_ * this->gwc_ - this->gs_ * this->gws_;
      const float s = this->gs_ * this->gwc_ + this->gc_ * this->gws_;
      this->gc_ = c;
      this->gs_ = s;
    }
    const int32_t o = (int32_t) lrintf(v);
    tx[2 * j] = tx[2 * j + 1] = (int16_t) (o > 32767 ? 32767 : (o < -32768 ? -32768 : o));
    // ---- слух: вікно аналізу поточного сегмента (відлік, якого прийом недодав, — нуль, щоб час не з'їхав)
    if (this->wn_ != 0 && this->seg_t_ >= this->w0_ && this->seg_t_ < this->w0_ + this->wn_) {
      const int raw = j < rx_frames ? (int) rx[2 * j + ch] : 0;
      const float w = 0.5f - 0.5f * this->hc_;
      const float xw = (float) raw * K * w;
      this->wsum_ += w;
      const float c = this->hc_ * this->hwc_ - this->hs_ * this->hws_;
      this->hs_ = this->hs_ * this->hwc_ + this->hc_ * this->hws_;
      this->hc_ = c;
      const int a = raw < 0 ? -raw : raw;
      if (a > this->peak_) this->peak_ = a;   // упор АЦП — ознака спотворення
      if (this->seg_ == SEG_NOISE) {
        for (int i = 0; i < N; i++) {
          if (!(this->mask_ >> i & 1u)) continue;
          Bin &b = this->nb_[i];
          b.ar += xw * b.cr;
          b.ai += xw * b.ci;
          const float nc = b.cr * b.sr - b.ci * b.si;
          b.ci = b.cr * b.si + b.ci * b.sr;
          b.cr = nc;
        }
      } else {
        for (int k = 0; k < 3; k++) {
          if (!this->tb_on_[k]) continue;
          Bin &b = this->tb_[k];
          b.ar += xw * b.cr;
          b.ai += xw * b.ci;
          const float nc = b.cr * b.sr - b.ci * b.si;
          b.ci = b.cr * b.si + b.ci * b.sr;
          b.cr = nc;
        }
      }
    }
    // ---- час
    this->seg_t_++;
    if (this->wn_ != 0 && this->seg_t_ == this->w0_ + this->wn_) {   // вікно скінчилось — результат
      if (this->seg_ == SEG_NOISE) {
        for (int i = 0; i < N; i++)
          if (this->mask_ >> i & 1u) this->noise_[i] = to_db(this->nb_[i].amp(this->wsum_));
      } else if (this->seg_ == SEG_TONE) {
        this->finish_tone_();
      }
    }
    if (this->seg_t_ >= this->seg_len_) {
      switch (this->seg_) {
        case SEG_SETTLE:   // 300 мс тиші: фон кімнати з 50-ї мс 250 мс
          this->seg_ = SEG_NOISE;
          this->seg_t_ = 0;
          this->seg_len_ = (uint32_t) (sfs * 0.3f);
          this->w0_ = (uint32_t) (sfs / 20.0f);
          this->wn_ = (uint32_t) (sfs / 4.0f);
          for (int i = 0; i < N; i++)
            if (this->mask_ >> i & 1u) this->nb_[i].init((float) SW_HZ[i], sfs);
          win_reset(this->hc_, this->hs_, this->hwc_, this->hws_, this->wsum_, this->wn_);
          break;
        case SEG_NOISE:
          this->next_tone_(0, sfs);
          break;
        case SEG_TONE:   // 100 мс тиші між тонами
          this->seg_ = SEG_GAP;
          this->seg_t_ = 0;
          this->seg_len_ = (uint32_t) (sfs / 10.0f);
          this->wn_ = 0;
          break;
        case SEG_GAP:
          this->pos_.store(this->tone_ + 1);
          this->next_tone_(this->tone_ + 1, sfs);
          break;
        default:
          break;
      }
      if (this->seg_ == SEG_DONE) {
        for (size_t k = j + 1; k < frames; k++) tx[2 * k] = tx[2 * k + 1] = 0;
        this->pos_.store(N);
        this->state_.store(2, std::memory_order_release);
        return true;
      }
    }
  }
  // фазори — назад на одиничне коло (похибка множень за блок мізерна, але за 12 000 кроків накопичилась би)
  {
    const float m = this->gc_ * this->gc_ + this->gs_ * this->gs_;
    if (m > 0.0f) {
      const float k = 1.0f / sqrtf(m);
      this->gc_ *= k;
      this->gs_ *= k;
    }
    const float mh = this->hc_ * this->hc_ + this->hs_ * this->hs_;
    if (mh > 0.0f) {
      const float k = 1.0f / sqrtf(mh);
      this->hc_ *= k;
      this->hs_ *= k;
    }
  }
  if (this->seg_ == SEG_NOISE) {
    for (int i = 0; i < N; i++)
      if (this->mask_ >> i & 1u) this->nb_[i].renorm();
  } else if (this->seg_ == SEG_TONE) {
    for (int k = 0; k < 3; k++)
      if (this->tb_on_[k]) this->tb_[k].renorm();
  }
  return true;
}

}  // namespace esphome::duplex_i2s
