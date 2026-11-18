#include "duplex_i2s.h"
#include <algorithm>
#include <cmath>
#include <string>
#ifdef USE_ESP32
#include <cmath>
#include <cstring>
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "esphome/core/hal.h"
#include "esphome/core/helpers.h"
#include "esphome/core/log.h"
#include "esphome/core/defines.h"
#include "freertos/idf_additions.h"
#include <lwip/sockets.h>
#ifdef USE_DUPLEX_AEC
#include "esp_aec.h"
#endif

namespace esphome::duplex_i2s {

static const char *const TAG = "duplex_i2s";
static constexpr size_t FRAMES = 480;   // 10 мс при 48 кГц
static constexpr int DEC = 3;           // 48 → 16 кГц
static constexpr int TAPS = 31;         // ФНЧ перед проріджуванням (зріз ≈ 7 кГц)
// Віднімання луни: кільце 16 кГц між задачею шини й задачею обробки (256 мс), поріг «грає звук» за опорою і «хвіст» після
// останнього звуку (луна кімнати й адаптивний фільтр мають дограти на тиші, інакше на наступному звуці в ньому старі дані)
static constexpr uint32_t QN = 4096, QMASK = QN - 1;
static constexpr int REF_ON = 64;          // пік опори понад −54 дБ повної шкали — панель щось грає
static constexpr uint32_t AEC_HANG_MS = 1000;

// ---------------------------------------------------------------- шина
void DuplexI2S::setup() {
  i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
  chan_cfg.dma_desc_num = 6;
  chan_cfg.dma_frame_num = 240;   // 6×240 кадрів = 30 мс у кожен бік
  chan_cfg.auto_clear = true;     // коли писати нічого — у динамік ідуть нулі
  esp_err_t err = i2s_new_channel(&chan_cfg, &this->tx_, &this->rx_);   // ОДНА пара: спільні такти
  if (err != ESP_OK) {
    ESP_LOGE(TAG, "i2s_new_channel: %s", esp_err_to_name(err));
    this->mark_failed();
    return;
  }
  i2s_std_config_t std_cfg = {
      .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(this->sample_rate_),   // MCLK = 256·fs, як чекає es8311 (use_mclk)
      .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO),
      .gpio_cfg =
          {
              .mclk = (gpio_num_t) this->mclk_,
              .bclk = (gpio_num_t) this->bclk_,
              .ws = (gpio_num_t) this->ws_,
              .dout = (gpio_num_t) this->dout_,
              .din = (gpio_num_t) this->din_,
              .invert_flags = {.mclk_inv = false, .bclk_inv = false, .ws_inv = false},
          },
  };
  if ((err = i2s_channel_init_std_mode(this->tx_, &std_cfg)) != ESP_OK ||
      (err = i2s_channel_init_std_mode(this->rx_, &std_cfg)) != ESP_OK ||
      (err = i2s_channel_enable(this->tx_)) != ESP_OK || (err = i2s_channel_enable(this->rx_)) != ESP_OK) {
    ESP_LOGE(TAG, "I2S init: %s", esp_err_to_name(err));
    this->mark_failed();
    return;
  }
  this->aec_setup_();
  // Пріоритет вищий за micro_wake_word і LVGL: звук не має чекати на екран.
  if (xTaskCreate(DuplexI2S::task_entry_, "duplex_i2s", 6144, this, 19, &this->task_) != pdPASS) {
    ESP_LOGE(TAG, "task create failed");
    this->mark_failed();
    return;
  }
  if (this->speaker_ != nullptr) this->speaker_->set_bus(this);
  ESP_LOGI(TAG, "Повний дуплекс: %u Гц, мікрофон — %s канал", (unsigned) this->sample_rate_, this->mic_right_ ? "правий" : "лівий");
}

// Віднімання луни — до запуску задачі шини: вона на старті бачить, чи є задача обробки, і тоді зводить до 16 кГц і опору.
// Будь-яка невдача тут — мікрофон працює як раніше, без віднімання (звук і слово не страждають).
void DuplexI2S::aec_setup_() {
#ifdef USE_DUPLEX_AEC
  if (!this->aec_cfg_ || this->microphone_ == nullptr) return;
  {
    // Усе робоче — у PSRAM, як у радіо (внутрішньої пам'яті панелі обмаль: її беруть Wi-Fi, Bluetooth, HTTP).
    // Стек задачі — теж у PSRAM: обробка блоку важка, але рідка (раз на 32 мс), а внутрішні 8 КБ стеку дорожчі.
    const uint32_t caps = MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT;
    auto *aec = aec_create(16000, this->aec_len_, 1, (aec_mode_t) this->aec_mode_);
    const int chunk = aec != nullptr ? aec_get_chunksize(aec) : 0;
    if (aec == nullptr || chunk <= 0 || chunk > 2048) {
      ESP_LOGE(TAG, "Віднімання луни: esp_aec не створено (блок %d) — мікрофон без віднімання", chunk);
      if (aec != nullptr) aec_destroy(aec);
      return;
    }
    this->aec_chunk_ = chunk;
    this->q_mic_ = (int16_t *) heap_caps_malloc(QN * sizeof(int16_t), caps);
    this->q_ref_ = (int16_t *) heap_caps_malloc(QN * sizeof(int16_t), caps);
    this->aec_bm_ = (int16_t *) heap_caps_aligned_alloc(16, chunk * sizeof(int16_t), caps);
    this->aec_br_ = (int16_t *) heap_caps_aligned_alloc(16, chunk * sizeof(int16_t), caps);
    this->aec_bo_ = (int16_t *) heap_caps_aligned_alloc(16, chunk * sizeof(int16_t), caps);
    if (!this->q_mic_ || !this->q_ref_ || !this->aec_bm_ || !this->aec_br_ || !this->aec_bo_) {
      ESP_LOGE(TAG, "Віднімання луни: немає пам'яті — мікрофон без віднімання");
      aec_destroy(aec);
      return;
    }
    this->aec_ = aec;
    this->aec_ok_.store(true);
    // Пріоритет нижчий за шину (19) і мережу, вищий за слово-пробудження (3): мікрофон має приходити вчасно, а звук і
    // Wi-Fi — не чекати на обробку. Ядро 1: на ядрі 0 малює екран (pui, пріоритет 4) — обробка (~кілька мс кожні 32 мс)
    // не має смикати анімації під час оголошень (у радіо віднімання луни на ядрі 0 «забирало остаток ядра», 14.09).
    if (xTaskCreatePinnedToCoreWithCaps(DuplexI2S::aec_entry_, "duplex_aec", 8192, this, 8, &this->aec_task_, 1, caps) !=
        pdPASS) {
      this->aec_task_ = nullptr;
      this->aec_ok_.store(false);
      ESP_LOGE(TAG, "Віднімання луни: задача не створилась — мікрофон без віднімання");
      return;
    }
    ESP_LOGI(TAG, "Віднімання луни: esp_aec, режим %u, фільтр %u, блок %d відліків (%d мс)", (unsigned) this->aec_mode_,
             (unsigned) this->aec_len_, chunk, chunk / 16);
  }
#endif
}

void DuplexI2S::dump_config() {
  ESP_LOGCONFIG(TAG, "Duplex I2S: MCLK %d BCLK %d WS %d DOUT %d DIN %d, %u Hz", this->mclk_, this->bclk_, this->ws_,
                this->dout_, this->din_, (unsigned) this->sample_rate_);
  if (this->aec_cfg_)
    ESP_LOGCONFIG(TAG, "  Віднімання луни: %s, режим %u, фільтр %u", this->aec_ok_.load() ? "так" : "НЕ ПРАЦЮЄ",
                  (unsigned) this->aec_mode_, (unsigned) this->aec_len_);
}

void DuplexI2S::task_entry_(void *arg) { static_cast<DuplexI2S *>(arg)->run_(); }

void DuplexI2S::run_() {
  // буфери — у внутрішній пам'яті (DMA-копіювання з PSRAM повільне)
  auto *rx = (int16_t *) heap_caps_malloc(FRAMES * 4, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
  auto *tx = (int16_t *) heap_caps_malloc(FRAMES * 4, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
  float *hist = (float *) heap_caps_malloc((TAPS - 1 + FRAMES) * sizeof(float), MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
  int16_t out[FRAMES / DEC];
  // опора для віднімання луни — той самий фільтр і ті самі моменти відліку, що й мікрофон (як у радіо: лінійний фільтр
  // луни має бачити обидва сигнали одним шляхом)
  float *hist_r = nullptr;
  int16_t out_r[FRAMES / DEC];
  if (this->aec_task_ != nullptr) {
    // у PSRAM: внутрішньої (особливо DMA) пам'яті обмаль — її просять TLS, екран, Wi-Fi (10.11)
    hist_r = (float *) heap_caps_malloc((TAPS - 1 + FRAMES) * sizeof(float), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (hist_r == nullptr) hist_r = (float *) heap_caps_malloc((TAPS - 1 + FRAMES) * sizeof(float), MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    if (hist_r != nullptr) memset(hist_r, 0, (TAPS - 1) * sizeof(float));
  }
  if (!rx || !tx || !hist) {
    ESP_LOGE(TAG, "no memory");
    vTaskDelete(nullptr);
    return;
  }
  // ФНЧ: віконна sinc (Хеммінг), зріз 7 кГц при 48 кГц
  float h[TAPS];
  const float fc = 7000.0f / 48000.0f;
  float sum = 0;
  for (int i = 0; i < TAPS; i++) {
    int m = i - (TAPS - 1) / 2;
    float s = m == 0 ? 2 * fc : sinf(2 * (float) M_PI * fc * m) / ((float) M_PI * m);
    float w = 0.54f - 0.46f * cosf(2 * (float) M_PI * i / (TAPS - 1));
    h[i] = s * w;
    sum += h[i];
  }
  for (int i = 0; i < TAPS; i++) h[i] /= sum;
  memset(hist, 0, (TAPS - 1) * sizeof(float));
  int phase = 0;   // зсув проріджування між блоками
  const int ch = this->mic_right_ ? 1 : 0;

  int64_t prev_us = 0;
  for (;;) {
    size_t got = 0;
    i2s_channel_read(this->rx_, rx, FRAMES * 4, &got, pdMS_TO_TICKS(100));
    const int64_t now_us = esp_timer_get_time();
    if (prev_us != 0) {   // цикл — від читання до читання: норма 10 мс; довше — задачу щось затримало
      const uint32_t d = (uint32_t) (now_us - prev_us);
      if (d > this->cyc_max_us_.load(std::memory_order_relaxed)) this->cyc_max_us_.store(d, std::memory_order_relaxed);
      if (d > 20000) this->cyc_slow_++;
    }
    prev_us = now_us;
    size_t frames = got / 4;
    if (frames < FRAMES) this->rx_short_++;
    this->loops_++;
    if (frames > 0 && this->microphone_ != nullptr) {
      // hist: [TAPS-1 попередніх][frames нових]
      for (size_t i = 0; i < frames; i++) hist[TAPS - 1 + i] = rx[2 * i + ch];
      if (hist_r != nullptr)
        for (size_t i = 0; i < frames; i++) hist_r[TAPS - 1 + i] = rx[2 * i + (1 - ch)];
      size_t n = 0;
      int i = phase;
      for (; i < (int) frames; i += DEC) {
        const float *x = &hist[i];   // hist[i .. i+TAPS-1] закінчується поточним відліком
        float acc = 0;
        for (int k = 0; k < TAPS; k++) acc += h[k] * x[k];
        int v = (int) lroundf(acc);
        out[n] = (int16_t) (v > 32767 ? 32767 : (v < -32768 ? -32768 : v));
        if (hist_r != nullptr) {
          const float *xr = &hist_r[i];
          float ar = 0;
          for (int k = 0; k < TAPS; k++) ar += h[k] * xr[k];
          int vr = (int) lroundf(ar);
          out_r[n] = (int16_t) (vr > 32767 ? 32767 : (vr < -32768 ? -32768 : vr));
        }
        n++;
      }
      phase = i - (int) frames;
      memmove(hist, &hist[frames], (TAPS - 1) * sizeof(float));
      if (this->inj_on_.load(std::memory_order_acquire)) {   // перевірка: «голос людини» поверх того, що чує мікрофон
        uint32_t p = this->inj_pos_;
        for (size_t k = 0; k < n && p < this->inj_n_; k++, p++) {
          const int32_t v = (int32_t) out[k] + (int32_t) lroundf((float) this->inj_pcm_[p] * this->inj_gain_);
          out[k] = (int16_t) (v > 32767 ? 32767 : (v < -32768 ? -32768 : v));
        }
        this->inj_pos_ = p;
        if (p >= this->inj_n_) this->inj_on_.store(false, std::memory_order_release);
      }
      if (hist_r != nullptr) {
        memmove(hist_r, &hist_r[frames], (TAPS - 1) * sizeof(float));
        this->aec_push_(out, out_r, n);   // далі — задача обробки (вона ж віддає мікрофон слову й помічнику)
      } else {
        this->microphone_->feed(out, n);
        if (this->mic_va_ != nullptr) this->mic_va_->feed(out, n);   // без віднімання луни — помічнику те саме
      }
    }
    const size_t want = frames > 0 ? frames : FRAMES;
    size_t have = this->speaker_ != nullptr ? this->speaker_->pull(tx, want) : 0;
    if (have < want) memset(&tx[2 * have], 0, (want - have) * 4);
    // 15.11 «Під кімнату»: тони заміру замість тиші, слух — мікрофон цього ж блоку на 48 кГц (до проріджування). Щось інше
    // просилось у динамік (оголошення, радіо) — замір переривається, і звучить те. Дзвіночки дотиків і самоперевірку на час
    // заміру не підмішуємо: клацання посеред тону зіпсувало б його рівень.
    const bool sweeping = this->sweep_.running();
    if (sweeping) {
      if (this->sweep_.block(tx, want, rx, frames, ch, have > 0, (float) this->sample_rate_) && this->sweep_.dsp() &&
          this->speaker_ != nullptr)
        this->speaker_->dsp().process(tx, want, this->sweep_.gain(), this->sweep_.gain());   // той самий шлях, що й радіо
      this->beep_left_ = 0;
      if (this->chime_on_.load(std::memory_order_relaxed)) this->chime_on_.store(false, std::memory_order_release);
    }
    if (!sweeping && this->beep_left_ > 0) {   // самоперевірка: синус ≈ −12 дБ повної шкали в обидва канали
      const float w = 2.0f * (float) M_PI * this->beep_hz_ / this->sample_rate_;
      for (size_t i = 0; i < want; i++) {
        int16_t v = (int16_t) (8000.0f * sinf(w * (float) (this->beep_ph_++)));
        tx[2 * i] = tx[2 * i + 1] = v;
      }
      uint32_t left = this->beep_left_;
      this->beep_left_ = left > want ? left - (uint32_t) want : 0;
    }
    if (!sweeping && this->chime_on_.load(std::memory_order_acquire)) {   // тест звуку: ноти з наростанням і згасанням, поверх звуку
      const float sr = (float) this->sample_rate_;
      for (size_t i = 0; i < want && this->chime_i_ < this->chime_n_; i++) {
        const uint32_t len = (uint32_t) this->chime_ms_[this->chime_i_] * (this->sample_rate_ / 1000);
        const float t = (float) this->chime_t_ / sr;
        const float att = std::min(1.0f, t / 0.004f);
        const float dec = expf(-t / (0.35f * (float) len / sr));                 // «дзвін»: згасає до ~6 % на кінці ноти
        const float rel = std::min(1.0f, (float) (len - this->chime_t_) / (0.004f * sr));   // без клацання в кінці
        const float v = this->chime_level_ * 32767.0f * att * dec * rel *
                        sinf(2.0f * (float) M_PI * (float) this->chime_hz_[this->chime_i_] * t);
        const int32_t a = (int32_t) tx[2 * i] + (int32_t) v;
        tx[2 * i] = tx[2 * i + 1] = (int16_t) (a > 32767 ? 32767 : (a < -32768 ? -32768 : a));
        if (++this->chime_t_ >= len) {
          this->chime_t_ = 0;
          this->chime_i_++;
        }
      }
      if (this->chime_i_ >= this->chime_n_) this->chime_on_.store(false, std::memory_order_release);
    }
    // рівні: що пішло на ЦАП, що повернув кодек (ЦАП у правому слоті АЦП) і що чує мікрофон (лівий слот)
    for (size_t i = 0; i < want; i++) {
      const int32_t t = tx[2 * i];
      this->acc_tx_ += (uint64_t) (t * t);
    }
    for (size_t i = 0; i < frames; i++) {
      const int32_t m = rx[2 * i + ch], r = rx[2 * i + (1 - ch)];
      this->acc_mic_ += (uint64_t) (m * m);
      this->acc_ref_ += (uint64_t) (r * r);
    }
    this->acc_n_ += (uint32_t) want;
    if (this->acc_n_ >= this->sample_rate_ / 10) {
      auto rms = [](uint64_t a, uint32_t n) { return (uint16_t) std::min(65535.0f, sqrtf((float) a / (float) n)); };
      Lv &v = this->lv_[this->lv_i_];
      v.tx = rms(this->acc_tx_, this->acc_n_);
      v.ref = rms(this->acc_ref_, this->acc_n_);
      v.mic = rms(this->acc_mic_, this->acc_n_);
      this->lv_i_ = (this->lv_i_ + 1) % 20;
      this->acc_tx_ = this->acc_ref_ = this->acc_mic_ = 0;
      this->acc_n_ = 0;
    }
    size_t written = 0;
    i2s_channel_write(this->tx_, tx, want * 4, &written, pdMS_TO_TICKS(100));
    if (written < want * 4) this->tx_short_++;
  }
}

// ---------------------------------------------------------------- віднімання луни
void DuplexI2S::aec_push_(const int16_t *mic, const int16_t *ref, size_t n) {
  const uint32_t w = this->q_w_.load(std::memory_order_relaxed), r = this->q_r_.load(std::memory_order_acquire);
  if (QN - (w - r) < n) {   // обробка не встигає — краще пропустити шматок, ніж затримати шину
    this->q_drop_++;
    return;
  }
  for (size_t i = 0; i < n; i++) {
    this->q_mic_[(w + i) & QMASK] = mic[i];
    this->q_ref_[(w + i) & QMASK] = ref[i];
  }
  this->q_w_.store(w + (uint32_t) n, std::memory_order_release);
  if (w + (uint32_t) n - r >= (uint32_t) this->aec_chunk_) xTaskNotifyGive(this->aec_task_);
}

void DuplexI2S::aec_entry_(void *arg) { static_cast<DuplexI2S *>(arg)->aec_run_(); }

// Задача обробки: блоками по 32 мс. Поки грає звук (пік опори понад REF_ON) і ще AEC_HANG_MS після — esp_aec віднімає
// луну; решту часу мікрофон іде як є (той самий блоковий шлях — затримка однакова, порядок відліків не міняється).
void DuplexI2S::aec_run_() {
#ifdef USE_DUPLEX_AEC
  auto *aec = static_cast<aec_handle_t *>(this->aec_);
  const int chunk = this->aec_chunk_;
  int16_t *bm = this->aec_bm_, *br = this->aec_br_, *bo = this->aec_bo_;
  uint32_t last_ref = 0;
  bool have_ref = false;   // 10.11: було last_ref = now | 1 — за парного millis() різниця now − last_ref ставала −1 (0xFFFFFFFF),
                           // і віднімання вмикалось/вимикалось через блок: половину часу мікрофон чув власний голос панелі
  bool act = false;
  for (;;) {
    ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(100));
    for (;;) {
      const uint32_t r = this->q_r_.load(std::memory_order_relaxed), w = this->q_w_.load(std::memory_order_acquire);
      if (w - r < (uint32_t) chunk) break;
      // 10.11 (падіння «сторож задач» під час довгої відповіді): обробка блоку зазвичай 6–7 мс із 32, але в тісноті PSRAM
      // буває й під 30 мс — тоді задача (пріоритет 8) не встигала, крутилась без пауз і не пускала на ядро головний цикл.
      // Тепер: відстали понад 2 блоки — цей блок без віднімання (лише передати далі), щоб наздогнати; після кожного
      // обробленого блоку — пауза 1 мс для нижчих задач.
      const bool behind = (w - r) > 3u * (uint32_t) chunk;
      int pk = 0;
      for (int i = 0; i < chunk; i++) {
        bm[i] = this->q_mic_[(r + i) & QMASK];
        const int16_t v = this->q_ref_[(r + i) & QMASK];
        br[i] = v;
        const int a = v < 0 ? -(int) v : (int) v;
        if (a > pk) pk = a;
      }
      this->q_r_.store(r + (uint32_t) chunk, std::memory_order_release);
      const uint32_t now = millis();
      if (pk > REF_ON) {
        last_ref = now;
        have_ref = true;
      }
      const bool want = this->aec_en_.load(std::memory_order_relaxed) && have_ref && (now - last_ref) < AEC_HANG_MS;
      if (want && !act) {   // почалось мовлення — новий підсумок
        this->as_t0_ = now;
        this->as_blocks_ = 0;
        this->as_us_max_ = 0;
        this->as_us_sum_ = 0;
        this->as_e_in_ = this->as_e_out_ = this->as_e_ref_ = 0;
        this->as_loud_ = 0;
        this->as_clip_ = 0;
        this->as_skip_ = 0;
        this->as_drop0_ = this->q_drop_.load();
      } else if (!want && act) {
        this->aec_finish_(now);
        // 16.11 (Т158): знімок, не дописаний до кінця (мовлення обірвалось раніше — «стоп»), — віддати те, що є (≥ 1 с)
        if (this->cap_state_.load(std::memory_order_acquire) == 1 && this->cap_w_ >= 16000) {
          this->cap_n_ = this->cap_w_;
          this->cap_state_.store(2, std::memory_order_release);
          if (xTaskCreatePinnedToCore(cap_serve_, "capsrv", 4096, this, 1, nullptr, 0) != pdPASS) this->cap_state_.store(-1);
        }
      }
      act = want;
      this->aec_act_.store(act, std::memory_order_relaxed);
      if (act && behind) {
        this->as_skip_++;
        this->cap_add_(bm, br, bm, chunk);
        this->microphone_->feed(bm, chunk);
        this->feed_va_(bm, bm, chunk);
      } else if (act) {
        const int64_t t0 = esp_timer_get_time();
        aec_process(aec, bm, br, bo);
        const uint32_t dt = (uint32_t) (esp_timer_get_time() - t0);
        this->as_blocks_++;
        this->as_us_sum_ += dt;
        if (dt > this->as_us_max_) this->as_us_max_ = dt;
        if (pk > REF_ON) {   // рівні — лише там, де справді грало
          double ei = 0, eo = 0, er = 0;
          for (int i = 0; i < chunk; i++) {
            ei += (double) bm[i] * bm[i];
            eo += (double) bo[i] * bo[i];
            er += (double) br[i] * br[i];
            if (bm[i] >= 32000 || bm[i] <= -32000) this->as_clip_++;   // мікрофон перевантажено — луну не відняти
          }
          this->as_e_in_ += ei;
          this->as_e_out_ += eo;
          this->as_e_ref_ += er;
          this->as_loud_++;
        }
        {
          double e = 0;
          for (int i = 0; i < chunk; i++) e += (double) bo[i] * bo[i];
          this->out_db10_.store(e > 0 ? (int) (100.0 * log10(e / chunk) - 903.09) : -900, std::memory_order_relaxed);
        }
        this->cap_add_(bm, br, bo, chunk);
        this->microphone_->feed(bo, chunk);
        this->feed_va_(bo, bm, chunk);
        vTaskDelay(1);
      } else {
        this->microphone_->feed(bm, chunk);
        this->feed_va_(bm, bm, chunk);
      }
    }
  }
#else
  vTaskDelete(nullptr);
#endif
}

// Т88: вхід помічника (див. set_microphone_va). Викликається з аудіозадачі на кожен блок (512 відліків = 32 мс).
void DuplexI2S::feed_va_(const int16_t *pcm, const int16_t *in, int n) {
  static constexpr int PRE = 10;   // передзапис 0,32 с — щоб не втратити початок слова
  if (this->mic_va_ == nullptr) return;
  const int req = this->gate_req_.exchange(-1);
  if (req >= 0) {
    this->va_barge_ = req == 1;
    this->vad_speech_ = false;
    this->vad_spk_ = this->vad_quiet_ = this->vad_len_ = this->vad_t0_ = this->zeros_left_ = this->pre_n_ = this->pre_w_ = 0;
    this->vad_floor_ = -700;
    if (this->va_barge_ && this->pre_ == nullptr) {
      this->pre_ = (int16_t *) heap_caps_malloc(PRE * n * 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
      this->zero_ = (int16_t *) heap_caps_calloc(n, 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    }
  }
  double e = 0, ei = 0;
  for (int i = 0; i < n; i++) {
    e += (double) pcm[i] * pcm[i];
    ei += (double) in[i] * in[i];
  }
  const int lv = e > 0 ? (int) (100.0 * log10(e / n) - 903.09) : -900;    // після віднімання луни, дБ×10
  const int li = ei > 0 ? (int) (100.0 * log10(ei / n) - 903.09) : -900;  // мікрофон до віднімання
  // 10.11 21:40: людина — коли віднімання майже не глушить блок (відлуння воно глушить на 20–30 дБ, голос у кімнаті — ні)
  // і блок гучніший −50 дБ (поріг «підлоги» з повільним підйомом не годився — підлога доганяла голос за 2–3 с)
  const bool voice = lv > -500 && (li - lv) < 100;
  if (!this->va_barge_ || this->pre_ == nullptr || this->zero_ == nullptr) {
    this->mic_va_->feed(pcm, n);   // звичайна розмова — увесь звук
    // Т88 (10.11): свій кінець фрази й тут — після мови (≥ 0,1 с) ~1 с тиші: «кінець звуку» в HA. HA (micro-vad) кінчає
    // фразу за 0,7 с тиші, тож зазвичай він перший; цей сигнал — коли HA мови не побачив (21:44 «Стоп.» — 15 с тайм-ауту).
    // Шумно (тиша ніколи не нижча −50 дБ) або тихий голос (нижче −50 дБ) — сигналу немає, усе як було
    const bool run = this->mic_va_->is_running();
    if (run && !this->nv_run_) {
      this->nv_done_ = this->nv_speech_ = false;
      this->nv_spk_ = this->nv_quiet_ = 0;
    }
    this->nv_run_ = run;
    if (!run || this->nv_done_) return;
    if (!this->nv_speech_) {
      this->nv_spk_ = voice ? this->nv_spk_ + 1 : 0;
      if (this->nv_spk_ >= 3) {
        this->nv_speech_ = true;
        this->nv_quiet_ = 0;
      }
    } else {
      this->nv_quiet_ = voice ? 0 : this->nv_quiet_ + 1;
      if (this->nv_quiet_ >= 31) {   // 31 × 32 мс ≈ 1 с
        this->nv_done_ = true;
        this->phrase_end_.fetch_add(1);
      }
    }
    return;
  }
  memcpy(this->pre_ + this->pre_w_ * n, pcm, n * 2);
  this->pre_w_ = (this->pre_w_ + 1) % PRE;
  if (this->pre_n_ < PRE) this->pre_n_++;
  if (!this->vad_speech_) {
    if (this->zeros_left_ > 0) {   // після фрази — тиша, щоб HA побачив кінець фрази
      this->zeros_left_--;
      this->mic_va_->feed(this->zero_, n);
      return;
    }
    this->vad_spk_ = voice ? this->vad_spk_ + 1 : 0;
    if (this->vad_spk_ >= 3) {   // ~0,1 с поспіль — людина: передзапис від найстарішого, далі живий звук
      this->vad_speech_ = true;
      this->vad_quiet_ = this->vad_len_ = 0;
      this->vad_events_.fetch_add(1);
      const int start = (this->pre_w_ - this->pre_n_ + PRE) % PRE;
      for (int k = 0; k < this->pre_n_; k++) this->mic_va_->feed(this->pre_ + ((start + k) % PRE) * n, n);
      this->pre_n_ = 0;
    }
    return;
  }
  this->mic_va_->feed(pcm, n);
  this->vad_quiet_ = voice ? 0 : this->vad_quiet_ + 1;
  if (this->vad_quiet_ >= 15 || ++this->vad_len_ > 156) {   // ~0,5 с тиші або понад 5 с — кінець фрази
    this->vad_speech_ = false;
    this->vad_spk_ = this->vad_len_ = 0;
    this->zeros_left_ = 32;   // ~1 с нулів
    this->phrase_end_.fetch_add(1);   // 10.11 22:2x: і «кінець звуку» в HA — його VAD поверх відлуння фрази не бачив
  }
}

void DuplexI2S::aec_finish_(uint32_t now) {
  AecSummary s;
  s.ms = now - this->as_t0_;
  s.blocks = this->as_blocks_;
  s.avg_us = this->as_blocks_ ? (uint32_t) (this->as_us_sum_ / this->as_blocks_) : 0;
  s.max_us = this->as_us_max_;
  s.dropped = this->q_drop_.load() - this->as_drop0_;
  s.clipped = this->as_clip_;
  s.skipped = this->as_skip_;
  const double n = (double) this->as_loud_ * this->aec_chunk_;
  // дБ повної шкали: 20·lg(RMS/32768) = 10·lg(E/n) − 90,31
  auto db = [n](double e) { return n > 0 && e > 0 ? (float) (10.0 * log10(e / n) - 90.309) : -90.0f; };
  s.in_db = db(this->as_e_in_);
  s.out_db = db(this->as_e_out_);
  s.ref_db = db(this->as_e_ref_);
  s.cut_db = (n > 0 && this->as_e_out_ > 0) ? s.in_db - s.out_db : 0.0f;
  this->aec_sum_ = s;
  this->aec_sum_ready_.store(true, std::memory_order_release);
}

bool DuplexI2S::take_aec_summary(AecSummary &s) {
  if (!this->aec_sum_ready_.load(std::memory_order_acquire)) return false;
  s = this->aec_sum_;
  this->aec_sum_ready_.store(false, std::memory_order_release);
  return true;
}

void DuplexI2S::chime(const uint16_t *hz, const uint16_t *ms, uint8_t n, float level) {
  if (this->chime_on_.load()) return;   // ще грає попередній
  n = std::min<uint8_t>(n, 4);
  for (uint8_t i = 0; i < n; i++) {
    this->chime_hz_[i] = hz[i];
    this->chime_ms_[i] = ms[i];
  }
  this->chime_n_ = n;
  this->chime_i_ = 0;
  this->chime_t_ = 0;
  this->chime_level_ = std::max(0.0f, std::min(0.9f, level));
  this->chime_on_.store(true, std::memory_order_release);
}

void DuplexI2S::peaks(uint8_t windows, uint16_t &tx, uint16_t &ref, uint16_t &mic) const {
  tx = ref = mic = 0;
  windows = std::min<uint8_t>(windows, 20);
  for (uint8_t k = 1; k <= windows; k++) {
    const Lv &v = this->lv_[(this->lv_i_ + 20 - k) % 20];
    tx = std::max(tx, v.tx);
    ref = std::max(ref, v.ref);
    mic = std::max(mic, v.mic);
  }
}

uint16_t DuplexI2S::mic_floor(uint8_t windows) const {
  uint16_t m = 65535;
  windows = std::min<uint8_t>(windows, 20);
  for (uint8_t k = 1; k <= windows; k++) m = std::min(m, this->lv_[(this->lv_i_ + 20 - k) % 20].mic);
  return m;
}

std::string DuplexI2S::levels() const {
  std::string s = "tx/ref/mic (RMS за 100 мс, від старих до нових):";
  for (int k = 0; k < 20; k++) {
    const Lv &v = this->lv_[(this->lv_i_ + k) % 20];
    char b[24];
    snprintf(b, sizeof b, " %u/%u/%u", (unsigned) v.tx, (unsigned) v.ref, (unsigned) v.mic);
    s += b;
  }
  return s;
}

// ---------------------------------------------------------------- знімок для розбору луни (Т105)
bool DuplexI2S::capture(uint32_t seconds) {
  const int st = this->cap_state_.load();
  if (st == 1 || st == 2) return false;
  if (seconds < 1) seconds = 1;
  if (seconds > 40) seconds = 40;
  const uint32_t n = seconds * 16000u;
  auto *buf = (int16_t *) heap_caps_malloc((size_t) n * 3 * sizeof(int16_t), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (buf == nullptr) {
    this->cap_state_.store(-1);
    return false;
  }
  this->cap_ = buf;
  this->cap_n_ = n;
  this->cap_w_ = 0;
  this->cap_state_.store(1, std::memory_order_release);
  return true;
}

// із задачі обробки луни: блок трійками у знімок; повний — окрема задача чекає забирача
void DuplexI2S::cap_add_(const int16_t *m, const int16_t *r, const int16_t *o, int n) {
  if (this->cap_state_.load(std::memory_order_acquire) != 1) return;
  uint32_t w = this->cap_w_;
  for (int i = 0; i < n && w < this->cap_n_; i++, w++) {
    this->cap_[3 * w] = m[i];
    this->cap_[3 * w + 1] = r[i];
    this->cap_[3 * w + 2] = o[i];
  }
  this->cap_w_ = w;
  if (w >= this->cap_n_) {
    this->cap_state_.store(2, std::memory_order_release);
    if (xTaskCreatePinnedToCore(cap_serve_, "capsrv", 4096, this, 1, nullptr, 0) != pdPASS) this->cap_state_.store(-1);
  }
}

void DuplexI2S::cap_serve_(void *arg) {
  auto *self = static_cast<DuplexI2S *>(arg);
  int res = -1;
  const int ls = lwip_socket(AF_INET, SOCK_STREAM, 0);
  if (ls >= 0) {
    int one = 1;
    lwip_setsockopt(ls, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    struct sockaddr_in a = {};
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_ANY);
    a.sin_port = htons(8099);
    if (lwip_bind(ls, (struct sockaddr *) &a, sizeof(a)) == 0 && lwip_listen(ls, 1) == 0) {
      fd_set rs;
      FD_ZERO(&rs);
      FD_SET(ls, &rs);
      struct timeval tv = {180, 0};
      if (lwip_select(ls + 1, &rs, nullptr, nullptr, &tv) > 0) {
        const int cs = lwip_accept(ls, nullptr, nullptr);
        if (cs >= 0) {
          const auto *p = (const uint8_t *) self->cap_;
          size_t left = (size_t) self->cap_n_ * 3 * sizeof(int16_t);
          res = 3;
          while (left > 0) {
            const int k = lwip_send(cs, p, left > 2048 ? 2048 : left, 0);
            if (k <= 0) {
              res = -1;
              break;
            }
            p += k;
            left -= (size_t) k;
          }
          lwip_shutdown(cs, SHUT_RDWR);
          lwip_close(cs);
        }
      }
    }
    lwip_close(ls);
  }
  heap_caps_free(self->cap_);
  self->cap_ = nullptr;
  self->cap_state_.store(res);
  vTaskDelete(nullptr);
}

// ---------------------------------------------------------------- динамік
void DuplexSpeaker::setup() {
  // 48 кГц · 2 байти · 2 канали — запас і на стерео
  size_t bytes = (size_t) 48000 * 4 * this->buffer_ms_ / 1000;
  this->rb_ = ring_buffer::RingBuffer::create(bytes);
  if (this->rb_ == nullptr) {
    ESP_LOGE(TAG, "speaker ring buffer");
    this->mark_failed();
    return;
  }
  this->tmp_.resize(FRAMES * 2);
  this->set_volume(this->volume_);
  this->set_mute_state(this->mute_state_);
}

// 15.11 «Під кімнату»: гучність і приглушення від плеєра під час заміру — лише запам'ятати (кодек тримає замір)
void DuplexSpeaker::set_volume(float volume) {
  if (this->room_.busy()) {
    this->volume_ = volume;
    return;
  }
  speaker::Speaker::set_volume(volume);
}

void DuplexSpeaker::set_mute_state(bool mute_state) {
  if (this->room_.busy()) {
    this->mute_state_ = mute_state;
    return;
  }
  speaker::Speaker::set_mute_state(mute_state);
}

// кодек на час заміру: 0 дБ без приглушення (як ES8311_VOLUME 75 = 0xBF у радіо); потім — гучність і приглушення людини
void DuplexSpeaker::room_codec_(bool test) {
#ifdef USE_AUDIO_DAC
  if (this->audio_dac_ == nullptr) return;
  if (test) {
    this->audio_dac_->set_mute_off();
    this->audio_dac_->set_volume(0.751f);   // 0,751 × 255 = 191,5 → регістр 0xBF = 0 дБ
  } else {
    speaker::Speaker::set_volume(this->volume_);   // і приглушення — за станом людини
  }
#endif
}

void DuplexSpeaker::loop() {
  // «Під кімнату»: кроки процедури — тут, у головному циклі (тони й слух — у задачі шини, room_sweep)
  if (!this->room_bound_ && this->bus_ != nullptr) {
    this->room_bound_ = true;
    this->room_.bind(&this->bus_->sweep(), &this->dsp_);
    this->room_.codec_test = [this](bool test) { this->room_codec_(test); };
    this->room_.playing = [this]() { return this->state_ == speaker::STATE_RUNNING || this->has_buffered_data(); };
    this->room_.log = [](const char *s) { ESP_LOGI("room", "%s", s); };
  }
  this->room_.tick(millis());
  if (this->report_pending_.exchange(false)) ESP_LOGI(TAG, "%s", format_(this->last_).c_str());
  if (const uint32_t d = this->dropped_.exchange(0))
    ESP_LOGI(TAG, "новий потік %u Гц: відкинуто %u Б залишку попереднього (інша частота)", (unsigned) (this->buf_fmt_.load() >> 2),
             (unsigned) d);
  // «доіграти й зупинитись»: буфер порожній 150 мс поспіль — зупинка (шина й далі видає тишу). Перетворювач частоти
  // (resampler) кличе finish() ще до того, як передав останні дані, тож запис після finish() прапорця не скидає, а
  // 150 мс перекривають паузи між його шматками. Раніше play() скидав прапорець — і звук не закінчувався ніколи:
  // медіаплеєр лишався «грає», наступні оголошення не звучали (03.11).
  if (this->state_ != speaker::STATE_RUNNING || !this->finishing_) {
    this->empty_since_ = 0;
    return;
  }
  if (this->has_buffered_data()) {
    this->empty_since_ = 0;
    return;
  }
  const uint32_t now = millis();
  if (this->empty_since_ == 0) {
    this->empty_since_ = now;
  } else if (now - this->empty_since_ >= 150) {
    this->finishing_ = false;
    this->empty_since_ = 0;
    this->state_ = speaker::STATE_STOPPED;
    this->close_stream_(false);
  }
}

void DuplexSpeaker::hush() {
  if (this->state_ != speaker::STATE_RUNNING) return;   // нічого не грає — глушити нічого
  // Потік уже дочитано й він лише дограє з буфера (finish()) — писати в динамік більше нікому, тож просто обірвати хвіст.
  // Інакше наступний потік, запущений у цю мить, втратив би початок: «глушіння» знімає лише stop() чи новий старт, а плеєр
  // у цьому випадку stop() не кличе.
  if (this->finishing_) {
    this->stop();
    return;
  }
  this->hush_ms_ = millis();
  this->hush_.store(true, std::memory_order_release);
  if (this->rb_) this->rb_->reset();
}

void DuplexSpeaker::start() {
  if (this->is_failed()) return;
  this->finishing_ = false;
  this->empty_since_ = 0;
  if (this->state_ != speaker::STATE_RUNNING) this->hush_ = false;   // новий потік звучить
  if (this->state_ != speaker::STATE_RUNNING) {   // новий потік — інтерполяція з нуля
    this->pos_ = 1.0f;
    memset(this->h_, 0, sizeof(this->h_));
    this->gain_snap_ = true;   // Т105: гучність нового потоку — одразу, без плавного переходу від попереднього
    this->open_stream_();
  }
  if (this->state_ != speaker::STATE_RUNNING) {
    this->state_ = speaker::STATE_RUNNING;
#ifdef USE_AUDIO_DAC
    if (this->audio_dac_ != nullptr) this->audio_dac_->on_audio_started();
#endif
  }
}

void DuplexSpeaker::stop() {
  if (this->rb_) this->rb_->reset();
  this->hush_ = false;
  this->finishing_ = false;
  if (this->state_ == speaker::STATE_RUNNING) this->close_stream_(true);
  this->state_ = speaker::STATE_STOPPED;
}

void DuplexSpeaker::finish() {
  if (this->state_ == speaker::STATE_RUNNING) this->finishing_ = true;
}

size_t DuplexSpeaker::play(const uint8_t *data, size_t length, TickType_t ticks_to_wait) {
  if (this->is_failed() || this->rb_ == nullptr) return 0;
  if (this->state_ != speaker::STATE_RUNNING) this->start();
  if (this->hush_.load(std::memory_order_acquire)) {   // Т105: «замовкни» — залишки потоку, що зупиняється, відкинути
    if (millis() - this->hush_ms_ < 1500) return length;
    this->hush_ = false;
  }
  if (length > 0) {
    // формат потоку змінився — у буфері залишок попереднього (його частоти вже не знати): відкинути
    const uint32_t fmt = this->audio_stream_info_.get_sample_rate() * 4 + (this->audio_stream_info_.get_channels() == 2 ? 2 : 1);
    const uint32_t was = this->buf_fmt_.load();
    if (fmt != was) {
      const size_t left = this->rb_->available();
      if (was != 0 && left > 0) {
        this->rb_->reset();
        this->dropped_ += left;
      }
      this->interp_reset_ = true;
      this->buf_fmt_ = fmt;
    }
    const uint32_t now = millis();
    if (this->st_primed_ && !this->finishing_ && now - this->st_last_play_ > this->st_play_gap_max_)
      this->st_play_gap_max_ = now - this->st_last_play_;
    this->st_last_play_ = now;
    this->last_data_ms_ = now;
  }
  return this->rb_->write_without_replacement((void *) data, length, ticks_to_wait);
}

void DuplexSpeaker::open_stream_() {
  this->st_frames_ = this->st_starve_n_ = this->st_starve_fr_ = this->st_run_ = this->st_run_max_ = 0;
  this->st_min_fill_ms_ = 0xFFFFFFFFu;
  this->st_play_gap_max_ = 0;
  this->st_last_play_ = millis();
  this->st_primed_ = false;
  if (this->bus_ != nullptr) {   // шина — з початку цього потоку
    uint32_t a, b, c;
    this->bus_->take_bus_stats(a, b, c);
  }
  this->st_open_ = true;
}

void DuplexSpeaker::close_stream_(bool interrupted) {
  if (!this->st_open_) return;
  this->st_open_ = false;
  Report r{};
  r.ms = this->st_frames_ / 48;
  r.starve_n = this->st_starve_n_;
  r.starve_ms = this->st_starve_fr_ / 48;
  r.starve_max_ms = this->st_run_max_ / 48;
  r.min_fill_ms = this->st_min_fill_ms_ == 0xFFFFFFFFu ? 0 : this->st_min_fill_ms_;
  r.play_gap_max_ms = this->st_play_gap_max_;
  r.rate = this->audio_stream_info_.get_sample_rate();
  r.interrupted = interrupted;
  if (this->bus_ != nullptr) this->bus_->take_bus_stats(r.bus_max_us, r.bus_slow, r.bus_tx_short);
  this->last_ = r;
  this->report_pending_ = true;
  this->report_seq_++;
}

std::string DuplexSpeaker::short_report() const {
  const Report &r = this->last_;
  return str_sprintf("%u,%u с%s: провалів %u (%u мс); шина: найдовший цикл %u,%u мс, понад 20 мс %u, недописів %u",
                     (unsigned) (r.ms / 1000), (unsigned) (r.ms % 1000 / 100), r.interrupted ? ", перервано" : "",
                     (unsigned) r.starve_n, (unsigned) r.starve_ms, (unsigned) (r.bus_max_us / 1000),
                     (unsigned) (r.bus_max_us % 1000 / 100), (unsigned) r.bus_slow, (unsigned) r.bus_tx_short);
}

std::string DuplexSpeaker::format_(const Report &r) {
  return str_sprintf("звук: %u,%u с (%u Гц)%s — провалів %u (разом %u мс, найдовший %u мс), найменший запас %u мс, "
                     "найбільша пауза між порціями %u мс; шина: найдовший цикл %u,%u мс, циклів понад 20 мс %u, недописів %u",
                     (unsigned) (r.ms / 1000), (unsigned) (r.ms % 1000 / 100), (unsigned) r.rate,
                     r.interrupted ? ", перервано" : "", (unsigned) r.starve_n, (unsigned) r.starve_ms,
                     (unsigned) r.starve_max_ms, (unsigned) r.min_fill_ms, (unsigned) r.play_gap_max_ms,
                     (unsigned) (r.bus_max_us / 1000), (unsigned) (r.bus_max_us % 1000 / 100), (unsigned) r.bus_slow,
                     (unsigned) r.bus_tx_short);
}

std::string DuplexSpeaker::report() const {
  std::string s = "останній " + format_(this->last_);
  if (this->st_open_)
    s += str_sprintf(" | зараз: %u мс, провалів %u (%u мс)", (unsigned) (this->st_frames_ / 48), (unsigned) this->st_starve_n_,
                     (unsigned) (this->st_starve_fr_ / 48));
  return s;
}

// Облік провалів (див. Report у duplex_i2s.h): `want` — скільки кадрів просила шина, `out` — скільки дали.
size_t DuplexSpeaker::account_(size_t want, size_t out) {
  if (out > 0) {
    if (this->st_run_ > 0) {   // провал скінчився — дані пішли знову
      this->st_starve_n_++;
      this->st_starve_fr_ += this->st_run_;
      if (this->st_run_ > this->st_run_max_) this->st_run_max_ = this->st_run_;
      this->st_run_ = 0;
    }
    this->st_primed_ = true;
    this->st_frames_ += out;
  }
  if (this->st_primed_ && out < want && !this->finishing_) this->st_run_ += want - out;
  return out;
}

bool DuplexSpeaker::has_buffered_data() const { return this->rb_ != nullptr && this->rb_->available() > 0; }

size_t DuplexSpeaker::pull(int16_t *stereo, size_t frames) {
  if (this->rb_ == nullptr || this->paused_ || this->state_ != speaker::STATE_RUNNING) return 0;
  // частота й канали — ті, з якими дані лягли в буфер (play()), а не поточні audio_stream_info_
  const uint32_t fmt = this->buf_fmt_.load();
  const uint8_t chans = fmt != 0 ? (uint8_t) (fmt & 3) : (this->audio_stream_info_.get_channels() == 2 ? 2 : 1);
  const uint32_t rate = fmt != 0 ? (fmt >> 2) : this->audio_stream_info_.get_sample_rate();
  if (this->interp_reset_.exchange(false)) {   // новий потік — інтерполяція з нуля
    this->pos_ = 1.0f;
    memset(this->h_, 0, sizeof(this->h_));
  }
  if (this->st_primed_ && !this->finishing_) {   // запас у буфері перед читанням, мс
    const uint32_t ms = (uint32_t) ((uint64_t) this->rb_->available() * 1000 / ((uint64_t) (rate ? rate : 48000) * chans * 2));
    if (ms < this->st_min_fill_ms_) this->st_min_fill_ms_ = ms;
  }
  // Т105 (13.11): динамік один (ES8311 — моно, грає лівий слот) — стерео зводиться в моно (Л+П)/2, інакше з радіо
  // пропадало все, що зведено в правий канал; опора віднімання луни — те саме, що грає динамік.
  if (rate == 48000 || rate == 0) {
    size_t got = this->rb_->read(this->tmp_.data(), frames * chans * 2, 0) / (chans * 2);
    const int16_t *src = this->tmp_.data();
    if (chans == 2) {
      for (size_t i = 0; i < got; i++)
        stereo[2 * i] = stereo[2 * i + 1] = (int16_t) (((int32_t) src[2 * i] + (int32_t) src[2 * i + 1]) / 2);
    } else {
      for (size_t i = 0; i < got; i++) stereo[2 * i] = stereo[2 * i + 1] = src[i];
    }
    this->meter_(stereo, got);
    this->apply_gain_(stereo, got);
    return this->account_(frames, got);
  }
  // Перерахунок частоти в 48 кГц (шина завжди 48 кГц): озвучка Edge — MP3 24 кГц, і без цього звук ішов удвічі
  // швидше (03.11). Кубічна інтерполяція Катмулла — Рома між сусідніми відліками; вікно з 4 відліків на канал
  // тягнеться між викликами (h_), позиція між відліками — pos_ (0…1). Читаємо рівно стільки вхідних відліків,
  // скільки потрібно на `frames` вихідних, — у кільцевому буфері нічого не лишається «напіввзятим».
  const float step = (float) rate / 48000.0f;
  const size_t need = (size_t) floorf(this->pos_ + (float) (frames - 1) * step);
  const size_t cap = this->tmp_.size() / chans;
  size_t got = need > 0 ? this->rb_->read(this->tmp_.data(), std::min(need, cap) * chans * 2, 0) / (chans * 2) : 0;
  const int16_t *src = this->tmp_.data();
  // Т105: одне вікно на звук (стерео зведено в моно ще на вході) — удвічі менше рахунку, ніж два канали окремо
  int16_t *h = this->h_[0];
  size_t in = 0, out = 0;
  while (out < frames) {
    while (this->pos_ >= 1.0f) {
      if (in >= got) {
        this->meter_(stereo, out);
        this->apply_gain_(stereo, out);
        return this->account_(frames, out);
      }
      h[0] = h[1];
      h[1] = h[2];
      h[2] = h[3];
      h[3] = chans == 2 ? (int16_t) (((int32_t) src[in * 2] + (int32_t) src[in * 2 + 1]) / 2) : src[in];
      in++;
      this->pos_ -= 1.0f;
    }
    const float t = this->pos_, t2 = t * t, t3 = t2 * t;
    const float p0 = h[0], p1 = h[1], p2 = h[2], p3 = h[3];
    const float y = 0.5f * (2.0f * p1 + (-p0 + p2) * t + (2.0f * p0 - 5.0f * p1 + 4.0f * p2 - p3) * t2 +
                            (-p0 + 3.0f * p1 - 3.0f * p2 + p3) * t3);
    stereo[2 * out] = stereo[2 * out + 1] = (int16_t) (y > 32767.0f ? 32767 : (y < -32768.0f ? -32768 : y));
    out++;
    this->pos_ += step;
  }
  this->meter_(stereo, out);
  this->apply_gain_(stereo, out);
  return this->account_(frames, out);
}

// Рівні за смугами для живих рисок: чотири прості фільтри низьких частот (150, 600, 2400, 8000 Гц при 48 кГц) — смуги це
// різниці між ними. Раз на 50 мс — середній рівень кожної смуги в дБ. Шкала йде за гучністю, як у ПОТУЖНОМУ РАДІО
// (yoSpectrum.cpp): радіостанції стискають звук, і в сталій шкалі всі риски стояли під стелею (14.11, знімок
// shots/radio/02_player.png). Середина шкали кожної смуги — її власний середній рівень за останні ~2 с, риска показує
// відхилення від нього: +7,2 дБ — до верху, −4,8 дБ — до низу (вікно 12 дБ: широка смуга рівніша за вузькі відліки
// спектра в радіо, там вікно 30 дБ). Перший варіант (верх — недавній пік, вікно 10 дБ) на щільній музиці тримав риски
// біля верху (0,7–0,8 ± 0,1) — «живі індикатори мають рухатись»; цей на записах шести станцій дає 0,55–0,6 ± 0,2
// (музика; під стелею 1–12 % часу) і 0…1 (мова). Вужче вікно (8 дБ) тримало риски під стелею до третини часу.
// Тихіше −48 дБ — нуль: тиша лишається тишею. Рахує задача шини: ~15 дій на відлік. Перевірка: команда консолі «bars».
void DuplexSpeaker::meter_(const int16_t *stereo, size_t frames) {
  static const float A[4] = {0.01944f, 0.07553f, 0.26960f, 0.64900f};
  static const float TILT[5] = {0.0f, 2.0f, 6.0f, 10.0f, 14.0f};
  float l0 = this->mt_lp_[0], l1 = this->mt_lp_[1], l2 = this->mt_lp_[2], l3 = this->mt_lp_[3];
  float e0 = 0, e1 = 0, e2 = 0, e3 = 0, e4 = 0;
  for (size_t i = 0; i < frames; i++) {
    const float x = (float) stereo[2 * i];
    l0 += A[0] * (x - l0);
    l1 += A[1] * (x - l1);
    l2 += A[2] * (x - l2);
    l3 += A[3] * (x - l3);
    const float b1 = l1 - l0, b2 = l2 - l1, b3 = l3 - l2, b4 = x - l3;
    e0 += l0 * l0;
    e1 += b1 * b1;
    e2 += b2 * b2;
    e3 += b3 * b3;
    e4 += b4 * b4;
  }
  this->mt_lp_[0] = l0;
  this->mt_lp_[1] = l1;
  this->mt_lp_[2] = l2;
  this->mt_lp_[3] = l3;
  this->mt_e_[0] += e0;
  this->mt_e_[1] += e1;
  this->mt_e_[2] += e2;
  this->mt_e_[3] += e3;
  this->mt_e_[4] += e4;
  this->mt_n_ += (uint32_t) frames;
  if (this->mt_n_ < 2400) return;
  for (int k = 0; k < 5; k++) {
    const float rms = sqrtf(this->mt_e_[k] / (float) this->mt_n_);
    const float db = (rms > 1.0f ? 20.0f * log10f(rms / 32768.0f) : -90.0f) + TILT[k];
    float avg = this->mt_ref_[k];
    if (avg <= -47.5f && db > -42.0f) avg = db - 2.0f;        // звук щойно з'явився — середина одразу біля нього
    avg += ((db < -54.0f ? -54.0f : db) - avg) * 0.025f;      // середній рівень смуги за ~2 с (крок 50 мс)
    this->mt_ref_[k] = avg;
    float l = db < -48.0f ? 0.0f : 0.40f + (db - (avg < -48.0f ? -48.0f : avg)) / 12.0f;
    l = l < 0.0f ? 0.0f : (l > 1.0f ? 1.0f : l);
    float v = this->mt_sm_[k];
    v += (l - v) * (l > v ? 0.7f : 0.4f);    // угору швидко, униз м'якше — риска не сіпається
    this->mt_sm_[k] = v;
    this->mt_lv_[k].store((uint8_t) lroundf(v * 255.0f), std::memory_order_relaxed);
    this->mt_tr_db_[this->mt_tr_i_][k] = (int8_t) lroundf(db < -120.0f ? -120.0f : (db > 0.0f ? 0.0f : db));
    this->mt_tr_lv_[this->mt_tr_i_][k] = (uint8_t) lroundf(v * 99.0f);
    this->mt_e_[k] = 0;
  }
  this->mt_tr_i_ = (uint8_t) ((this->mt_tr_i_ + 1) & 63);
  this->mt_n_ = 0;
  this->mt_ms_.store(millis(), std::memory_order_relaxed);
}

std::string DuplexSpeaker::meter_trace(int band, bool lv) const {
  std::string s;
  if (band < 0 || band > 4) return s;
  const uint8_t at = this->mt_tr_i_;
  char b[8];
  for (int i = 0; i < 64; i++) {
    const int j = (at + i) & 63;
    snprintf(b, sizeof b, "%d ", lv ? (int) this->mt_tr_lv_[j][band] : (int) this->mt_tr_db_[j][band]);
    s += b;
  }
  return s;
}

void DuplexSpeaker::bands(float *out5) const {
  const uint32_t ms = this->mt_ms_.load(std::memory_order_relaxed);   // пише задача шини — порівнювати зі знаком
  const bool fresh = ms != 0 && (int32_t) (millis() - ms) < 200;
  for (int k = 0; k < 5; k++) out5[k] = fresh ? this->mt_lv_[k].load(std::memory_order_relaxed) / 255.0f : 0.0f;
}

// Т105: програмна гучність потоку (див. set_gain у duplex_i2s.h). Обидва слоти однакові — рахуємо один.
void DuplexSpeaker::apply_gain_(int16_t *stereo, size_t frames) {
  const float tgt = this->gain_target_.load(std::memory_order_relaxed);
  if (this->gain_snap_.exchange(false)) this->gain_cur_ = tgt;
  if (frames == 0) return;
  float g0 = this->gain_cur_;
  float d = tgt - g0;
  if (d > 0.06f) d = 0.06f;
  if (d < -0.06f) d = -0.06f;
  // 14.11: обробка звуку радіо (panel_dsp) — гучність і обмежувач усередині неї, тим самим плавним кроком
  if (this->dsp_on_.load(std::memory_order_relaxed) && this->dsp_.active()) {
    this->dsp_.process(stereo, frames, g0, g0 + d);
    this->gain_cur_ = g0 + d;
    return;
  }
  if (g0 == 1.0f && tgt == 1.0f) return;
  const float k = d / (float) frames;
  for (size_t i = 0; i < frames; i++) {
    const float g = g0 + k * (float) (i + 1);
    stereo[2 * i] = stereo[2 * i + 1] = (int16_t) lroundf((float) stereo[2 * i] * g);
  }
  this->gain_cur_ = g0 + d;
}

uint32_t DuplexSpeaker::fill_ms() const {
  if (this->rb_ == nullptr) return 0;
  const uint32_t fmt = this->buf_fmt_.load();
  const uint32_t rate = fmt != 0 ? (fmt >> 2) : 48000;
  const uint32_t chans = fmt != 0 ? (fmt & 3) : 1;
  return (uint32_t) ((uint64_t) this->rb_->available() * 1000 / ((uint64_t) (rate ? rate : 48000) * (chans ? chans : 1) * 2));
}

// ---------------------------------------------------------------- мікрофон
void DuplexMicrophone::setup() {
  this->audio_stream_info_ = audio::AudioStreamInfo(16, 1, 16000);
  this->out_.reserve(2048 * 2 + 4);   // блок 10 мс від шини або 32 мс від віднімання луни
}

void DuplexMicrophone::start() {
  if (!this->is_failed()) this->state_ = microphone::STATE_RUNNING;   // шина пише завжди — «старт» лише відкриває потік
}

// Мікрофон спільний для слова-пробудження (micro_wake_word) і помічника: кожен має свій MicrophoneSource, а той на
// своє «стоп» кличе stop() самого мікрофона. Якщо тут зупинятись, «стоп» одного глушить і другого: помічник закінчив —
// слово-пробудження лишалось без звуку (спрацьовувало лише раз після запуску), слово-пробудження зупинилось після
// розпізнавання — помічник застрягав на «вмикаю мікрофон» і не слухав (04.11). Шина й так працює завжди, тож мікрофон
// не зупиняється: кожне джерело саме вмикає й вимикає свій потік (MicrophoneSource::enabled_).
void DuplexMicrophone::stop() {}

void DuplexMicrophone::feed(const int16_t *pcm, size_t samples) {
  if (this->state_ != microphone::STATE_RUNNING || samples == 0) return;
  this->out_.assign((const uint8_t *) pcm, (const uint8_t *) pcm + samples * 2);
  this->data_callbacks_.call(this->out_);
}

}  // namespace esphome::duplex_i2s
#endif  // USE_ESP32
