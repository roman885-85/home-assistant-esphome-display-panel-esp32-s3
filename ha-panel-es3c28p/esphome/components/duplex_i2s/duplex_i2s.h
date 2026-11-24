#pragma once
// Повнодуплексний I2S (ES3C28P / ES8311): мікрофон і динамік одночасно — див. __init__.py.
#ifdef USE_ESP32
#include <driver/i2s_std.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <atomic>
#include <memory>
#include <vector>
#include "esphome/components/audio/audio.h"
#include "esphome/components/microphone/microphone.h"
#include "esphome/components/ring_buffer/ring_buffer.h"
#include "esphome/components/speaker/speaker.h"
#include "panel_dsp.h"
#include "room_sweep.h"
#include "room_tune.h"
#include "esphome/core/component.h"

namespace esphome::duplex_i2s {

class DuplexSpeaker;
class DuplexMicrophone;

class DuplexI2S : public Component {
 public:
  void setup() override;
  void dump_config() override;
  // після кодека (audio_dac, DATA) — кодек налаштовано, такти можна давати
  float get_setup_priority() const override { return setup_priority::PROCESSOR; }
  void set_pins(int mclk, int bclk, int ws, int dout, int din) {
    mclk_ = mclk; bclk_ = bclk; ws_ = ws; dout_ = dout; din_ = din;
  }
  void set_sample_rate(uint32_t sr) { sample_rate_ = sr; }
  void set_mic_right(bool right) { mic_right_ = right; }
  void set_speaker(DuplexSpeaker *s) { speaker_ = s; }
  void set_microphone(DuplexMicrophone *m) { microphone_ = m; }
  // Т88 (10.11): окремий вхід мікрофона для помічника. Звичайно — те саме, що й основний; у режимі перехоплення тиші
  // (поки панель говорить) — лише коли говорить людина (з передзаписом 0,32 с), а після фрази ~1 с нулів: HA бачить кінець
  // фрази, і відлуння панелі в HA не йде зовсім
  void set_microphone_va(DuplexMicrophone *m) { mic_va_ = m; }
  void set_va_gate(bool barge) { this->gate_req_.store(barge ? 1 : 0); }
  uint32_t va_gate_events() const { return this->vad_events_.load(); }
  // Т88 (10.11): свій кінець фрази на вході помічника — скільки разів спрацював з минулого виклику (обнуляє). Голосовий
  // помічник тоді шле HA «кінець звуку» (VoiceAssistant::end_audio): HA (micro-vad) не завжди бачить мову — 10.11 21:44
  // «Стоп.» закінчилось лише 15-секундним тайм-аутом, а під час оголошення (перехоплення тиші) — жодного разу
  uint32_t take_phrase_end() { return this->phrase_end_.exchange(0); }
  uint32_t get_sample_rate() const { return sample_rate_; }
  // Самоперевірка звуку без вух: тон у динамік (повз медіаплеєр) і рівні за останні 2 с вікнами по 100 мс —
  // що пішло на ЦАП (tx), що кодек віддав назад із ЦАП у правому слоті АЦП (ref, REG44) і що чує мікрофон (mic).
  // ref > 0 — звук доходить до кодека; mic помітно вище тиші під час звуку — підсилювач і динамік справді звучать.
  void beep(uint32_t ms, uint32_t hz) { beep_hz_ = hz; beep_left_ = ms * (sample_rate_ / 1000); }
  std::string levels() const;
  // «Дзвіночок» для тесту звуку: до 4 нот із плавним наростанням (4 мс) і згасанням, підмішується до звуку
  // медіаплеєра (не замість нього); level — частка повної шкали (0,25 ≈ −12 дБ), гучність медіаплеєра не діє.
  void chime(const uint16_t *hz, const uint16_t *ms, uint8_t n, float level);
  bool chime_busy() const { return chime_on_.load(); }
  // найбільші рівні (RMS вікон по 100 мс) за останні `windows` вікон: ЦАП, його відгук у кодеку, мікрофон
  void peaks(uint8_t windows, uint16_t &tx, uint16_t &ref, uint16_t &mic) const;
  // тиша мікрофона: найменший RMS за останні `windows` вікон (рівень шуму кімнати)
  uint16_t mic_floor(uint8_t windows) const;
  // Діагностика шини з останнього виклику (і скидання): найдовший цикл аудіозадачі (норма 10 мс; понад 30 мс буфер
  // DMA порожніє і в динамік ідуть нулі — «заїкання»), скільки циклів понад 20 мс і скільки записів у шину не вмістилось.
  void take_bus_stats(uint32_t &max_us, uint32_t &slow, uint32_t &tx_short) {
    max_us = cyc_max_us_.exchange(0);
    slow = cyc_slow_.exchange(0);
    tx_short = tx_short_.exchange(0);
  }
  // ---- Віднімання луни (власник 10.11: «в режиме работы голосового оповещения шумодав должен глушить для себя оповещение
  // и слышать пользователя»). esp_aec (ESP-SR 2.2.0, як у ПОТУЖНОМУ РАДІО): з мікрофона віднімається те, що панель сама
  // зараз грає (опора — ЦАП у правому слоті АЦП кодека), тож слово-пробудження й «стоп» чути й під час мовлення.
  // Працює лише поки грає звук (і 1 с після — «хвіст»), решту часу мікрофон іде як був (обробка не витрачає процесор).
  void set_aec(uint8_t mode, uint8_t len) {
    this->aec_cfg_ = true;
    this->aec_mode_ = mode;
    this->aec_len_ = len;
  }
  void set_aec_enabled(bool on) { this->aec_en_.store(on); }   // вимикач «Чути мене, коли панель говорить»
  bool aec_configured() const { return this->aec_cfg_; }
  bool aec_ready() const { return this->aec_ok_.load(); }      // esp_aec створено (інакше мікрофон — як був)
  bool aec_active() const { return this->aec_act_.load(); }    // саме зараз віднімає
  // Т88: рівень останнього блоку мікрофона після віднімання луни, дБ повної шкали ×10 (для кінця фрази під час оголошення)
  int out_db10() const { return this->out_db10_.load(std::memory_order_relaxed); }
  // Підсумок одного «мовлення» (від першого звуку до тиші): скільки тривало, рівні мікрофона до й після віднімання
  // (дБ повної шкали, лише блоки, де грав звук), на скільки дБ стало тихіше (луна — без голосу людини це й є придушення),
  // середній і найдовший час обробки блоку 32 мс, скільки блоків пропало (обробка не встигала). Забирає й скидає.
  struct AecSummary {
    uint32_t ms{0}, blocks{0}, avg_us{0}, max_us{0}, dropped{0}, clipped{0};   // clipped — відліків мікрофона на межі шкали
    uint32_t skipped{0};   // блоків без віднімання: обробка відстала й наздоганяла
    float in_db{-90}, out_db{-90}, cut_db{0}, ref_db{-90};
  };
  bool take_aec_summary(AecSummary &s);
  // Перевірка без людини (10.11): підмішати запис (16 кГц моно) у мікрофон — до віднімання луни, як голос людини в
  // кімнаті, поки панель сама говорить. gain — множник записаного звуку. Дія API mic_inject (ha-panel.yaml).
  void inject(const int16_t *pcm, uint32_t n, float gain) {
    if (this->inj_on_.load()) return;
    this->inj_pcm_ = pcm;
    this->inj_n_ = n;
    this->inj_gain_ = gain;
    this->inj_pos_ = 0;
    this->inj_on_.store(true, std::memory_order_release);
  }
  bool inject_busy() const { return this->inj_on_.load(); }
  // Т105 (13.11): знімок для розбору луни на музиці — мікрофон, опора й те, що віддало esp_aec (по 16 кГц моно; трійками
  // int16: мікрофон, опора, вихід) за `seconds` секунд у PSRAM. Потім панель 3 хв чекає з'єднання на порту 8099 і віддає
  // знімок як є (на комп'ютері: nc <панель> 8099 > файл). Стан: 0 — немає, 1 — пишу, 2 — чекаю забирача, 3 — віддано, −1 — помилка.
  bool capture(uint32_t seconds);
  int capture_state() const { return this->cap_state_.load(); }
  // 15.11 «Під кімнату»: тони заміру й слух мікрофоном — тут, у задачі шини (room_sweep.h); процедура — DuplexSpeaker::room()
  RoomSweep &sweep() { return this->sweep_; }

 protected:
  RoomSweep sweep_;
  void cap_add_(const int16_t *m, const int16_t *r, const int16_t *o, int n);
  static void cap_serve_(void *arg);
  int16_t *cap_{nullptr};
  uint32_t cap_n_{0}, cap_w_{0};
  std::atomic<int> cap_state_{0};
  static void task_entry_(void *arg);
  void run_();
  int mclk_{-1}, bclk_{-1}, ws_{-1}, dout_{-1}, din_{-1};
  uint32_t sample_rate_{48000};
  bool mic_right_{false};
  DuplexSpeaker *speaker_{nullptr};
  DuplexMicrophone *microphone_{nullptr};
  i2s_chan_handle_t tx_{nullptr}, rx_{nullptr};
  TaskHandle_t task_{nullptr};
  std::atomic<uint32_t> loops_{0}, rx_short_{0};
  std::atomic<uint32_t> cyc_max_us_{0}, cyc_slow_{0}, tx_short_{0};
  std::atomic<uint32_t> beep_left_{0};
  uint32_t beep_hz_{1000}, beep_ph_{0};
  std::atomic<bool> chime_on_{false};
  uint16_t chime_hz_[4]{}, chime_ms_[4]{};
  uint8_t chime_n_{0}, chime_i_{0};
  uint32_t chime_t_{0};
  float chime_level_{0.25f};
  // віднімання луни: кільце 16 кГц (мікрофон і опора) від задачі шини до задачі обробки
  const int16_t *inj_pcm_{nullptr};
  uint32_t inj_n_{0}, inj_pos_{0};
  float inj_gain_{1.0f};
  std::atomic<bool> inj_on_{false};
  void aec_setup_();
  void aec_push_(const int16_t *mic, const int16_t *ref, size_t n);
  static void aec_entry_(void *arg);
  void aec_run_();
  void aec_finish_(uint32_t now);
  bool aec_cfg_{false};
  uint8_t aec_mode_{0}, aec_len_{4};
  std::atomic<bool> aec_en_{true}, aec_ok_{false}, aec_act_{false};
  std::atomic<int> out_db10_{-900};
  void feed_va_(const int16_t *pcm, const int16_t *in, int n);
  DuplexMicrophone *mic_va_{nullptr};
  std::atomic<int> gate_req_{-1};
  std::atomic<uint32_t> vad_events_{0};
  std::atomic<uint32_t> phrase_end_{0};
  // звичайна розмова (без перехоплення): мова — блоки гучніші −50 дБ, кінець — ~1 с тиші після неї; раз за сеанс
  bool nv_run_{false}, nv_done_{false}, nv_speech_{false};
  int nv_spk_{0}, nv_quiet_{0};
  bool va_barge_{false}, vad_speech_{false};
  int vad_floor_{-700}, vad_spk_{0}, vad_quiet_{0}, vad_len_{0}, vad_t0_{0}, zeros_left_{0}, pre_w_{0}, pre_n_{0};
  int16_t *pre_{nullptr}, *zero_{nullptr};
  TaskHandle_t aec_task_{nullptr};
  void *aec_{nullptr};                 // aec_handle_t* (esp_aec.h — лише в .cpp)
  int aec_chunk_{512};                 // блок esp_aec: 512 відліків = 32 мс
  int16_t *aec_bm_{nullptr}, *aec_br_{nullptr}, *aec_bo_{nullptr};
  int16_t *q_mic_{nullptr}, *q_ref_{nullptr};
  std::atomic<uint32_t> q_w_{0}, q_r_{0}, q_drop_{0};
  // підсумок поточного й останнього мовлення (пише лише задача обробки; забирає головна через aec_sum_ready_)
  uint32_t as_t0_{0}, as_blocks_{0}, as_us_max_{0}, as_loud_{0}, as_clip_{0}, as_skip_{0};
  uint64_t as_us_sum_{0};
  double as_e_in_{0}, as_e_out_{0}, as_e_ref_{0};
  uint32_t as_drop0_{0};
  AecSummary aec_sum_{};
  std::atomic<bool> aec_sum_ready_{false};
  struct Lv { uint16_t tx, ref, mic; };
  Lv lv_[20]{};
  int lv_i_{0};
  uint64_t acc_tx_{0}, acc_ref_{0}, acc_mic_{0};
  uint32_t acc_n_{0};
};

class DuplexSpeaker : public speaker::Speaker, public Component {
 public:
  void setup() override;
  void loop() override;
  float get_setup_priority() const override { return setup_priority::PROCESSOR; }
  void set_buffer_duration(uint32_t ms) { buffer_ms_ = ms; }
  size_t play(const uint8_t *data, size_t length, TickType_t ticks_to_wait) override;
  size_t play(const uint8_t *data, size_t length) override { return this->play(data, length, 0); }
  void start() override;
  void stop() override;
  void finish() override;
  bool has_buffered_data() const override;
  void set_pause_state(bool p) override { paused_ = p; }
  bool get_pause_state() const override { return paused_; }
  // 15.11 «Під кімнату»: поки йде замір, кодек тримається на 0 дБ без приглушення — гучність і приглушення, які ставить
  // плеєр, запам'ятовуються й застосовуються наприкінці заміру (інакше рух повзунка гучності зіпсував би замір)
  void set_volume(float volume) override;
  void set_mute_state(bool mute_state) override;
  // «Під кімнату» — процедура (room_tune.h): YAML запускає й забирає результат, меню показує стан
  RoomTune &room() { return this->room_; }
  // з аудіозадачі шини: заповнити `frames` стереокадрів (L,R int16); повертає, скільки кадрів узято з буфера
  size_t pull(int16_t *stereo, size_t frames);
  // коли востаннє прийшли дані для відтворення (millis) — для сторожа завислих оголошень (voice_duplex.yaml)
  uint32_t last_data_ms() const { return last_data_ms_; }
  void set_bus(DuplexI2S *b) { bus_ = b; }
  // підсумок останнього потоку і поточного (консоль «aud»)
  std::string report() const;
  // коротко для HA (до 255 знаків): тривалість, провали, шина; номер — щоб не публікувати той самий потік двічі
  std::string short_report() const;
  uint32_t report_seq() const { return this->report_seq_.load(); }
  // Т105 (13.11, радіо): програмна гучність потоку — множник 0…1 поверх гучності плеєра (радіо тихіше за оголошення, а
  // гучність оголошень не чіпається й у флеш нічого не пишеться). На початку потоку береться одразу, далі міняється
  // плавно (не більше 0,06 за 10 мс) — повзунок без клацання.
  void set_gain(float g) { this->gain_target_.store(g < 0.0f ? 0.0f : (g > 1.0f ? 1.0f : g), std::memory_order_relaxed); }
  float gain() const { return this->gain_target_.load(std::memory_order_relaxed); }
  // 14.11 (власник: «добавь все настройки звука с радио»): обробка ПОТУЖНОГО РАДІО (еквалайзер, захист динаміка,
  // віртуальний бас, тонкомпенсація, поправка під кімнату) — panel_dsp.h. Діє лише на радіо (dsp_enable з плеєра, як
  // і програмна гучність): голос помічника й оголошення лишаються як були — розбірливими й на своїй гучності.
  PanelDsp &dsp() { return this->dsp_; }
  void dsp_enable(bool on) { this->dsp_on_.store(on, std::memory_order_relaxed); }
  bool dsp_enabled() const { return this->dsp_on_.load(std::memory_order_relaxed); }
  // запас звуку в буфері просто зараз, мс (для стану радіо)
  uint32_t fill_ms() const;
  // Живі риски «зараз грає» (14.11, меню радіо як у ПОТУЖНОМУ РАДІО): рівень того, що йде на динамік, у п'яти смугах
  // (до 150 Гц, 150–600, 600–2400 Гц, 2,4–8 кГц, вище) — 0…1, до програмної гучності (риски не залежать від гучності
  // радіо). Оновлюється кожні 50 мс; звук мовчить понад 0,2 с — нулі.
  void bands(float *out5) const;
  // Перевірка рисок (команда консолі «bars»): останні 64 оновлення (3,2 с) однієї смуги — рівень у дБ (lv=false)
  // або висота риски у відсотках (lv=true), від найдавнішого до найновішого.
  std::string meter_trace(int band, bool lv) const;
  uint32_t stream_rate() const { return this->buf_fmt_.load() >> 2; }
  uint8_t stream_channels() const { return (uint8_t) (this->buf_fmt_.load() & 3); }
  // Т105: замовкнути негайно. Плеєр на «стоп» спершу зупиняє свої задачі читання й розбору і лише потім кличе stop() —
  // а доти дограє те, що в буфері (до 1 с), і те, що розбір ще встигне дописати: після слова-пробудження радіо звучало
  // ще ~2 с просто у вухо помічнику. Тут буфер скидається одразу, а все, що дописують, відкидається — до stop() чи
  // початку наступного потоку (і не довше 1,5 с: якщо «стоп» так і не дійде, звук не має зникнути надовго).
  void hush();

 protected:
  void apply_gain_(int16_t *stereo, size_t frames);
  void meter_(const int16_t *stereo, size_t frames);
  float mt_lp_[4]{};
  float mt_e_[5]{};
  float mt_ref_[5]{-48.0f, -48.0f, -48.0f, -48.0f, -48.0f};
  float mt_sm_[5]{};
  uint32_t mt_n_{0};
  std::atomic<uint8_t> mt_lv_[5]{};
  int8_t mt_tr_db_[64][5]{};
  uint8_t mt_tr_lv_[64][5]{};
  uint8_t mt_tr_i_{0};
  std::atomic<uint32_t> mt_ms_{0};
  std::atomic<bool> hush_{false};
  uint32_t hush_ms_{0};
  std::atomic<float> gain_target_{1.0f};
  std::atomic<bool> gain_snap_{true};
  float gain_cur_{1.0f};
  PanelDsp dsp_;
  std::atomic<bool> dsp_on_{false};
  RoomTune room_;
  bool room_bound_{false};
  void room_codec_(bool test);
  // Діагностика провалів (04.11, власник: «тест звука тормозит, работает через раз и заикается часто»). Провал — потік
  // іде (дані вже приходили, finish() ще не було), а буфер порожній: у динамік іде тиша. Рахується, коли дані пішли
  // знову (тиша наприкінці потоку — не провал). Підсумок кожного потоку — у журнал (loop(): журнал лише з головної задачі).
  struct Report {
    uint32_t ms, starve_n, starve_ms, starve_max_ms, min_fill_ms, play_gap_max_ms, bus_max_us, bus_slow, bus_tx_short;
    uint32_t rate;
    bool interrupted;
  };
  size_t account_(size_t want, size_t out);
  void open_stream_();
  void close_stream_(bool interrupted);
  static std::string format_(const Report &r);
  DuplexI2S *bus_{nullptr};
  uint32_t st_frames_{0}, st_starve_n_{0}, st_starve_fr_{0}, st_run_{0}, st_run_max_{0};
  uint32_t st_min_fill_ms_{0xFFFFFFFFu}, st_play_gap_max_{0}, st_last_play_{0};
  bool st_primed_{false}, st_open_{false};
  Report last_{};
  std::atomic<bool> report_pending_{false};
  std::atomic<uint32_t> report_seq_{0};
  std::unique_ptr<ring_buffer::RingBuffer> rb_;
  uint32_t buffer_ms_{500};
  std::atomic<bool> finishing_{false};
  std::atomic<bool> paused_{false};
  uint32_t empty_since_{0};
  uint32_t last_data_ms_{0};
  // Формат даних, що зараз лежать у буфері (частота·4 + канали), — його бере pull(), а не audio_stream_info_ (08.11,
  // власник: «голос становится в разы ниже, замирает, меняется на другой голос»): коли новий потік з іншою частотою
  // (фраза панелі FLAC 16 кГц) перебивав відповідь (MP3 24 кГц), залишок старого звуку в буфері перераховувався вже з
  // новою частотою — голос сповільнювався в 1,5 раза. Тепер новий формат у play() відкидає залишок старого потоку.
  std::atomic<uint32_t> buf_fmt_{0};
  std::atomic<bool> interp_reset_{false};
  std::atomic<uint32_t> dropped_{0};   // скільки байтів старого потоку відкинуто (журнал — у loop())
  // перерахунок частоти в 48 кГц (pull): вікно з 4 відліків на канал і позиція між ними
  int16_t h_[2][4]{};
  float pos_{1.0f};
  std::vector<int16_t> tmp_;
};

class DuplexMicrophone : public microphone::Microphone, public Component {
 public:
  void setup() override;
  float get_setup_priority() const override { return setup_priority::PROCESSOR; }
  void start() override;
  void stop() override;
  // з аудіозадачі шини: 16 кГц моно int16
  void feed(const int16_t *pcm, size_t samples);

 protected:
  std::vector<uint8_t> out_;
};

}  // namespace esphome::duplex_i2s
#endif  // USE_ESP32
