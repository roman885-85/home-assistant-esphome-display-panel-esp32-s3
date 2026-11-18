// Обробка звуку панелі — перенесено з ПОТУЖНОГО РАДІО (yoDsp.cpp); див. panel_dsp.h. Гаряча точка: десятки множень на відлік.
#pragma GCC optimize("O2")
#include "panel_dsp.h"
#include <cmath>
#include <cstring>
#include "esp_timer.h"

namespace esphome::duplex_i2s {

const uint16_t PanelDsp::BAND_HZ[EQ_BANDS] = {31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000};

const char *const PanelDsp::PRESET_NAME[EQ_PRESETS] = {"свій", "рівно", "голос", "музика", "бас", "ніч", "яскраво", "тепло"};

// Пресети радіо — дБ по смугах 31 Гц … 16 кГц
const int8_t PanelDsp::PRESET[EQ_PRESETS][EQ_BANDS] = {
    {0, 0, 0, 0, 0, 0, 0, 0, 0, 0},          // свій — не застосовується
    {0, 0, 0, 0, 0, 0, 0, 0, 0, 0},          // рівно
    {-6, -5, -3, -1, 0, 2, 4, 3, 1, -1},     // голос: розбірливість
    {3, 3, 2, 0, -1, -1, 0, 2, 3, 3},        // музика
    {6, 6, 5, 3, 1, 0, 0, 0, 0, 0},          // бас
    {-4, -3, -2, 0, 1, 2, 2, 0, -2, -4},     // ніч: м'яко, без гуркоту й шипіння
    {0, 0, 0, -1, -1, 0, 2, 4, 5, 5},        // яскраво
    {2, 2, 3, 2, 1, 0, -1, -2, -3, -4},      // тепло
};

static const float EQ_Q = 1.2f;   // октавні смуги, що плавно зливаються (радіо)

// ---------------------------------------------------------------- біквадратні фільтри, «Audio EQ Cookbook» (R. Bristow-Johnson)
void PanelDsp::peak_(Bq &q, float fs, float f, float Q, float db) {
  float A = powf(10.0f, db / 40.0f), w = 2.0f * (float) M_PI * f / fs, c = cosf(w), al = sinf(w) / (2.0f * Q);
  float a0 = 1.0f + al / A;
  q.b0 = (1.0f + al * A) / a0;
  q.b1 = -2.0f * c / a0;
  q.b2 = (1.0f - al * A) / a0;
  q.a1 = -2.0f * c / a0;
  q.a2 = (1.0f - al / A) / a0;
}

void PanelDsp::low_shelf_(Bq &q, float fs, float f, float db) {
  float A = powf(10.0f, db / 40.0f), w = 2.0f * (float) M_PI * f / fs, c = cosf(w), s = sinf(w);
  float al = s / 2.0f * sqrtf(2.0f), sA = 2.0f * sqrtf(A) * al;   // нахил S = 1
  float a0 = (A + 1) + (A - 1) * c + sA;
  q.b0 = A * ((A + 1) - (A - 1) * c + sA) / a0;
  q.b1 = 2 * A * ((A - 1) - (A + 1) * c) / a0;
  q.b2 = A * ((A + 1) - (A - 1) * c - sA) / a0;
  q.a1 = -2 * ((A - 1) + (A + 1) * c) / a0;
  q.a2 = ((A + 1) + (A - 1) * c - sA) / a0;
}

void PanelDsp::high_shelf_(Bq &q, float fs, float f, float db) {
  float A = powf(10.0f, db / 40.0f), w = 2.0f * (float) M_PI * f / fs, c = cosf(w), s = sinf(w);
  float al = s / 2.0f * sqrtf(2.0f), sA = 2.0f * sqrtf(A) * al;
  float a0 = (A + 1) - (A - 1) * c + sA;
  q.b0 = A * ((A + 1) + (A - 1) * c + sA) / a0;
  q.b1 = -2 * A * ((A - 1) + (A + 1) * c) / a0;
  q.b2 = A * ((A + 1) + (A - 1) * c - sA) / a0;
  q.a1 = 2 * ((A - 1) - (A + 1) * c) / a0;
  q.a2 = ((A + 1) - (A - 1) * c - sA) / a0;
}

void PanelDsp::hpf_(Bq &q, float fs, float f, float Q) {
  float w = 2.0f * (float) M_PI * f / fs, c = cosf(w), al = sinf(w) / (2.0f * Q), a0 = 1.0f + al;
  q.b0 = (1.0f + c) / 2.0f / a0;
  q.b1 = -(1.0f + c) / a0;
  q.b2 = q.b0;
  q.a1 = -2.0f * c / a0;
  q.a2 = (1.0f - al) / a0;
}

void PanelDsp::lpf_(Bq &q, float fs, float f, float Q) {
  float w = 2.0f * (float) M_PI * f / fs, c = cosf(w), al = sinf(w) / (2.0f * Q), a0 = 1.0f + al;
  q.b0 = (1.0f - c) / 2.0f / a0;
  q.b1 = (1.0f - c) / a0;
  q.b2 = q.b0;
  q.a1 = -2.0f * c / a0;
  q.a2 = (1.0f - al) / a0;
}

float PanelDsp::mag_db_(const Bq &q, float fs, float hz) {
  double w = 2.0 * M_PI * hz / fs, c1 = cos(w), s1 = sin(w), c2 = cos(2 * w), s2 = sin(2 * w);
  double nr = q.b0 + q.b1 * c1 + q.b2 * c2, ni = -(q.b1 * s1 + q.b2 * s2);
  double dr = 1.0 + q.a1 * c1 + q.a2 * c2, di = -(q.a1 * s1 + q.a2 * s2);
  double num = nr * nr + ni * ni, den = dr * dr + di * di;
  if (den < 1e-30) den = 1e-30;
  if (num < 1e-30) num = 1e-30;
  return (float) (10.0 * log10(num / den));
}

// ---------------------------------------------------------------- ланцюг за налаштуваннями (радіо: _build)
static float guard_hz(uint8_t g) { return g >= 2 ? 160.0f : 100.0f; }

uint8_t PanelDsp::build_(Bq *q, float fs, const DspSettings &e, uint8_t *n_guard) {
  uint8_t n = 0;
  // 1. захист динаміка: Баттерворт 2-го порядку (м'який) або 4-го (сильний). Динамік у панелі вбудований — завжди «динамік»
  if (e.guard) {
    const float f = guard_hz(e.guard);
    if (e.guard >= 2) {
      hpf_(q[n++], fs, f, 0.5412f);
      hpf_(q[n++], fs, f, 1.3066f);
    } else {
      hpf_(q[n++], fs, f, 0.7071f);
    }
  }
  if (n_guard) *n_guard = n;
  // 2. еквалайзер і поправка під кімнату — у тих самих смугах
  for (int b = 0; b < EQ_BANDS; b++) {
    float db = 0;
    if (e.eq_on) db += e.eq[b];
    if (e.room_on) db += e.room[b];
    if (db > 18) db = 18;
    if (db < -18) db = -18;
    if (fabsf(db) < 0.25f || BAND_HZ[b] > fs * 0.45f) continue;   // рівна смуга — без ланки
    peak_(q[n++], fs, BAND_HZ[b], EQ_Q, db);
  }
  // 3. тонкомпенсація: чим тихіше, тим більше низу й верху (ISO 226 наближено). Ланки стоять завжди (на повній гучності —
  // з нулем дБ): коли вони з'являлись і зникали від гучності, мінявся склад ланок — і звук клацав (радіо).
  if (e.loud) {
    const float att = e.att_db < 0 ? 0 : e.att_db;
    const bool strong = e.loud >= 2;
    float lo = att * (strong ? 0.40f : 0.25f), hi = att * (strong ? 0.15f : 0.10f);
    if (lo > (strong ? 12.0f : 8.0f)) lo = strong ? 12.0f : 8.0f;
    if (hi > (strong ? 5.0f : 3.0f)) hi = strong ? 5.0f : 3.0f;
    low_shelf_(q[n++], fs, 180.0f, lo);
    if (8000.0f < fs * 0.45f) high_shelf_(q[n++], fs, 8000.0f, hi);
  }
  return n;
}

void PanelDsp::configure(const DspSettings &s, float fs) {
  Coefs c;
  uint8_t ng = 0;
  c.n = build_(c.q, fs, s, &ng);
  c.n_guard = ng;
  // віртуальний бас: низ, що зрізано, — його гармоніками (двополуперіодне випрямлення, MaxxBass / Larsen & Aarts)
  if (s.vbass && s.vbass <= 3) {
    const float f = s.guard ? guard_hz(s.guard) : 120.0f;
    lpf_(c.vb_lo[0], fs, f, 0.5412f);
    lpf_(c.vb_lo[1], fs, f, 1.3066f);
    hpf_(c.vb_hi[0], fs, f * 1.2f, 0.7071f);
    lpf_(c.vb_hi[1], fs, f * 4.0f, 0.7071f);
    static const float K[4] = {0, 0.9f, 1.6f, 2.6f};
    c.vb_k = K[s.vbass];
  }
  // Запас під підйоми (радіо: «не за найбільшим підйомом узагалі, а за тим, наскільки він здатен підняти пік справжнього
  // сигналу» — музика вище 1 кГц слабшає ~2 дБ на октаву). Тонкомпенсацію не рахуємо: вона велика лише тихо, де запасу досить.
  DspSettings flat = s;
  flat.loud = 0;
  Bq q[MAXQ];
  uint8_t n2 = build_(q, fs, flat, nullptr);
  auto head = [](float f) -> float {
    if (f <= 1000.0f) return 0.0f;
    float d = 2.0f * log2f(f / 1000.0f);
    return d > 12.0f ? 12.0f : d;
  };
  float mx = 0;
  for (float f = 25.0f; f < 20000.0f; f *= 1.26f) {
    float r = -head(f);
    for (uint8_t i = 0; i < n2; i++) r += mag_db_(q[i], fs, f);
    if (r > mx) mx = r;
  }
  for (int b = 0; b < EQ_BANDS; b++) {
    float r = -head((float) BAND_HZ[b]);
    for (uint8_t i = 0; i < n2; i++) r += mag_db_(q[i], fs, BAND_HZ[b]);
    if (r > mx) mx = r;
  }
  if (c.vb_k > 0 && mx < 3.0f) mx = 3.0f;   // гармоніки басу додаються до сигналу — трохи запасу й на них
  c.head = powf(10.0f, -mx / 20.0f);
  c.on = c.n > 0 || c.vb_k > 0;
  portENTER_CRITICAL(&this->mux_);
  this->pub_ = c;
  this->fs_ = fs;
  portEXIT_CRITICAL(&this->mux_);
  this->last_ = s;
  this->mx_db_ = mx;
  this->ver_.fetch_add(1);
  this->active_.store(c.on);
}

float PanelDsp::response_db(float hz) const {
  Bq q[MAXQ];
  const uint8_t n = build_(q, this->fs_, this->last_, nullptr);
  float r = 0;
  for (uint8_t i = 0; i < n; i++) r += mag_db_(q[i], this->fs_, hz);
  return r;
}

void PanelDsp::process(int16_t *stereo, size_t frames, float g0, float g1) {
  const uint32_t v = this->ver_.load(std::memory_order_acquire);
  if (v != this->cur_ver_) {
    Coefs c;
    portENTER_CRITICAL(&this->mux_);
    c = this->pub_;
    portEXIT_CRITICAL(&this->mux_);
    // склад ланок змінився — старий стан не пасує (радіо: fresh)
    if (c.n != this->cur_.n || c.n_guard != this->cur_.n_guard) {
      memset(this->z1_, 0, sizeof(this->z1_));
      memset(this->z2_, 0, sizeof(this->z2_));
    }
    if ((c.vb_k > 0) != (this->cur_.vb_k > 0)) {
      memset(this->vz1_, 0, sizeof(this->vz1_));
      memset(this->vz2_, 0, sizeof(this->vz2_));
    }
    this->cur_ = c;
    this->cur_ver_ = v;
  }
  const bool timing = (++this->n_ & 63) == 0;
  const int64_t t0 = timing ? esp_timer_get_time() : 0;
  const Coefs &c = this->cur_;
  const uint8_t nq = c.n, ng = c.n_guard;
  const float vbk = c.vb_k;
  // запас під підйоми — лише той, якого не дає гучність радіо: 0,16 від повної (40 %) і так тихіше на 16 дБ (радіо:
  // «на повній гучності — як було, нижче — без ослаблення»); плавно, щоб не клацало
  const float gm = (g0 > g1 ? g0 : g1) > 1e-3f ? (g0 > g1 ? g0 : g1) : 1e-3f;
  float pre_t = c.head / gm;
  if (pre_t > 1.0f) pre_t = 1.0f;
  if (this->pre_ < 0) this->pre_ = pre_t;
  float pre = this->pre_;
  const float pre_k = 1.0f / (0.02f * this->fs_);              // ~20 мс
  const float lim_rel = 1.0f / (0.12f * this->fs_);            // відпускання обмежувача ~120 мс
  const float gk = frames ? (g1 - g0) / (float) frames : 0.0f;
  float lim = this->lim_;
  const float K = 1.0f / 32768.0f, T = 0.97f;
  for (size_t i = 0; i < frames; i++) {
    float x = (float) stereo[2 * i] * K;
    float vb = 0;
    if (vbk > 0) {
      float m = x;
      for (int k = 0; k < 2; k++) {
        const Bq &q = c.vb_lo[k];
        const float y = q.b0 * m + this->vz1_[k];
        this->vz1_[k] = q.b1 * m - q.a1 * y + this->vz2_[k];
        this->vz2_[k] = q.b2 * m - q.a2 * y;
        m = y;
      }
      if (m < 0) m = -m;   // випрямлення: гармоніки 2f, 4f…
      for (int k = 0; k < 2; k++) {
        const Bq &q = c.vb_hi[k];
        const float y = q.b0 * m + this->vz1_[2 + k];
        this->vz1_[2 + k] = q.b1 * m - q.a1 * y + this->vz2_[2 + k];
        this->vz2_[2 + k] = q.b2 * m - q.a2 * y;
        m = y;
      }
      vb = m * vbk;
    }
    for (uint8_t s = 0; s < nq; s++) {
      if (s == ng) x += vb;
      const Bq &q = c.q[s];
      const float y = q.b0 * x + this->z1_[s];
      this->z1_[s] = q.b1 * x - q.a1 * y + this->z2_[s];
      this->z2_[s] = q.b2 * x - q.a2 * y;
      x = y;
    }
    if (ng == nq) x += vb;
    pre += (pre_t - pre) * pre_k;
    x *= pre * (g0 + gk * (float) (i + 1));
    // обмежувач: миттєвий напад, відпускання ~120 мс (радіо)
    const float a = x < 0 ? -x : x;
    if (a * lim > T) {
      lim = T / a;
      this->lim_hits_++;
    } else if (lim < 1.0f) {
      lim += (1.0f - lim) * lim_rel;
      if (lim > 1.0f) lim = 1.0f;
    }
    x *= lim;
    int32_t o = (int32_t) lrintf(x * 32767.0f);
    if (o > 32767) o = 32767;
    else if (o < -32768) o = -32768;
    stereo[2 * i] = stereo[2 * i + 1] = (int16_t) o;
  }
  this->lim_ = lim;
  this->pre_ = pre;
  if (timing && frames) {
    const float us = (float) (esp_timer_get_time() - t0) / (float) frames;
    this->us_avg_ += (us - this->us_avg_) * 0.1f;
  }
}

float PanelDsp::bench(uint32_t frames) {
  int16_t buf[2 * 64];
  uint32_t r = 12345, done = 0;
  const int64_t t0 = esp_timer_get_time();
  while (done < frames) {
    for (int i = 0; i < 64; i++) {
      r = r * 1664525UL + 1013904223UL;
      buf[2 * i] = buf[2 * i + 1] = (int16_t) (r >> 17);
    }
    this->process(buf, 64, 1.0f, 1.0f);
    done += 64;
  }
  return (float) (esp_timer_get_time() - t0) / (float) done;
}

}  // namespace esphome::duplex_i2s
