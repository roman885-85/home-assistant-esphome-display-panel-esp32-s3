#pragma once

#include "esphome/core/defines.h"

#ifdef USE_VOICE_ASSISTANT

#include "esphome/core/automation.h"
#include "esphome/core/component.h"
#include "esphome/core/helpers.h"

#include "esphome/components/api/api_connection.h"
#include "esphome/components/audio/audio_transfer_buffer.h"
#include "esphome/components/ring_buffer/ring_buffer.h"
#include "esphome/components/api/api_pb2.h"
#include "esphome/components/microphone/microphone_source.h"
#ifdef USE_MEDIA_PLAYER
#include "esphome/components/media_player/media_player.h"
#endif
#ifdef USE_MICRO_WAKE_WORD
#include "esphome/components/micro_wake_word/micro_wake_word.h"
#endif
#ifdef USE_SPEAKER
#include "esphome/components/speaker/speaker.h"
#endif
#include "esphome/components/socket/socket.h"

#include <span>
#include <vector>

namespace esphome::voice_assistant {

// Версія 1: початкова версія
// Версія 2: додано підтримку сирого звуку на динамік
static const uint32_t LEGACY_INITIAL_VERSION = 1;
static const uint32_t LEGACY_SPEAKER_SUPPORT = 2;

enum VoiceAssistantFeature : uint32_t {
  FEATURE_VOICE_ASSISTANT = 1 << 0,
  FEATURE_SPEAKER = 1 << 1,
  FEATURE_API_AUDIO = 1 << 2,
  FEATURE_TIMERS = 1 << 3,
  FEATURE_ANNOUNCE = 1 << 4,
  FEATURE_START_CONVERSATION = 1 << 5,
  FEATURE_MULTI_CHANNEL_AUDIO = 1 << 6,
};

enum class State : uint8_t {
  IDLE,
  START_MICROPHONE,
  STARTING_MICROPHONE,
  WAIT_FOR_VAD,
  WAITING_FOR_VAD,
  START_PIPELINE,
  STARTING_PIPELINE,
  STREAMING_MICROPHONE,
  STOP_MICROPHONE,
  STOPPING_MICROPHONE,
  AWAITING_RESPONSE,
  STREAMING_RESPONSE,
  RESPONSE_FINISHED,
};

enum AudioMode : uint8_t {
  AUDIO_MODE_UDP,
  AUDIO_MODE_API,
};

struct Timer {
  std::string id;
  std::string name;
  uint32_t total_seconds;
  uint32_t seconds_left;
  bool is_active;

  /// Розмір буфера для to_str() — достатній для типових назв таймерів
  static constexpr size_t TO_STR_BUFFER_SIZE = 128;
  /// Форматує в буфер, повертає вказівник на буфер (довгі назви може обрізати)
  const char *to_str(std::span<char, TO_STR_BUFFER_SIZE> buffer) const {
    snprintf(buffer.data(), buffer.size(),
             "Timer(id=%s, name=%s, total_seconds=%" PRIu32 ", seconds_left=%" PRIu32 ", is_active=%s)",
             this->id.c_str(), this->name.c_str(), this->total_seconds, this->seconds_left, YESNO(this->is_active));
    return buffer.data();
  }
};

struct WakeWord {
  std::string id;
  std::string wake_word;
  std::vector<std::string> trained_languages;
};

struct Configuration {
  std::vector<WakeWord> available_wake_words;
  std::vector<std::string> active_wake_words;
  uint32_t max_active_wake_words;
};

#ifdef USE_MEDIA_PLAYER
enum class MediaPlayerResponseState : uint8_t {
  IDLE,
  URL_SENT,
  PLAYING,
  FINISHED,
};
#endif

class VoiceAssistant final : public Component {
 public:
  VoiceAssistant();

  void loop() override;
  void setup() override;
  float get_setup_priority() const override;
  void start_streaming();
  void start_streaming(struct sockaddr_storage *addr, uint16_t port);
  void failed_to_start();

  void set_microphone_source(microphone::MicrophoneSource *mic_source) { this->mic_source_ = mic_source; }
  void set_microphone_source2(microphone::MicrophoneSource *mic_source2) { this->mic_source2_ = mic_source2; }
#ifdef USE_MICRO_WAKE_WORD
  void set_micro_wake_word(micro_wake_word::MicroWakeWord *mww) { this->micro_wake_word_ = mww; }
#endif
#ifdef USE_SPEAKER
  void set_speaker(speaker::Speaker *speaker) {
    this->speaker_ = speaker;
    this->local_output_ = true;
  }
#endif
#ifdef USE_MEDIA_PLAYER
  void set_stream_tts(bool on) { this->stream_tts_ = on; }
  void set_media_player(media_player::MediaPlayer *media_player) {
    this->media_player_ = media_player;
    this->local_output_ = true;
  }
#endif

  uint32_t get_legacy_version() const {
#ifdef USE_SPEAKER
    if (this->speaker_ != nullptr) {
      return LEGACY_SPEAKER_SUPPORT;
    }
#endif
    return LEGACY_INITIAL_VERSION;
  }

  uint32_t get_feature_flags() const {
    uint32_t flags = 0;
    flags |= VoiceAssistantFeature::FEATURE_VOICE_ASSISTANT;
    flags |= VoiceAssistantFeature::FEATURE_API_AUDIO;
    if (this->mic_source2_ != nullptr) {
      flags |= VoiceAssistantFeature::FEATURE_MULTI_CHANNEL_AUDIO;
    }
#ifdef USE_SPEAKER
    if (this->speaker_ != nullptr) {
      flags |= VoiceAssistantFeature::FEATURE_SPEAKER;
    }
#endif

    if (this->has_timers_) {
      flags |= VoiceAssistantFeature::FEATURE_TIMERS;
    }

#ifdef USE_MEDIA_PLAYER
    if (this->media_player_ != nullptr) {
      flags |= VoiceAssistantFeature::FEATURE_ANNOUNCE;
      flags |= VoiceAssistantFeature::FEATURE_START_CONVERSATION;
    }
#endif

    return flags;
  }

  void request_start(bool continuous, bool silence_detection);
  void request_stop();
  // Т88 (10.11): відпустити розмову, поки відповідь ще звучить, — плеєр догравує сам, помічник вільний для перехоплення тиші
  void release_response();
  // Т88 (10.11 22:2x): «кінець звуку» від панелі — HA розпізнає вже надіслане й відповідає (aioesphomeapi 46.6:
  // VoiceAssistantAudio.end → handle_stop(False) → _stop_pipeline). request_stop шле VoiceAssistantRequest(start=false) →
  // handle_stop(True) → _abort_pipeline: запит скасовується без розпізнавання. Для свого кінця фрази (duplex_i2s)
  bool end_audio();
  // Т99 (12.11): завислий помічник. 12.11 00:33 HA закінчив «тихий» сеанс за 18 мс після кінця мови — поки панель ще
  // вимикала мікрофон; «кінець сеансу» тоді не обробився, стан дійшов до AWAITING_RESPONSE і чекав подій, яких уже не буде.
  // is_running() — назавжди true: слово-пробудження не вмикалось, кнопка «Говорити» лише слала «стоп», до перезапуску.
  // force_idle — скинути розмову з будь-якого стану (HA — «стоп», мікрофон — вимкнути, end — якщо notify_end).
  void force_idle(const char *why, bool notify_end);
  // сторож: стан, що чекає HA чи мікрофон, без зрушень довше межі — скинути (вимикач «Самовідновлення голосу»)
  void set_stuck_guard(bool on) { this->stuck_guard_ = on; }
  uint32_t stuck_resets() const { return this->stuck_resets_; }
  // Т101: події старого сеансу, пропущені до початку нового, і висячі сеанси HA, які панель закрила — для датчика
  uint32_t stale_events() const { return this->stale_events_; }
  uint32_t orphan_stops() const { return this->orphan_stops_; }
  // Т101: перевірки без людини й без залежності від таймінгу HA (дія API va_event_test): одразу після наступного запиту сеансу
  // підкинути собі «кінець сеансу», ніби від старого; або підкинути подію зараз (як від HA)
  void test_stale_end_on_next_start() { this->test_stale_end_ = true; }
  // перевірка Т111: ніби «кінець» зупиненого сеансу від HA ще не прийшов (новий запит має його дочекатись або піти без нього)
  void test_owe_end() {
    this->closing_ = true;
    this->closing_ms_ = millis();
    ESP_LOGW("voice_assistant", "перевірка Т111: «кінець» попереднього сеансу вважається ще не отриманим");
  }
  // Т111: розмова вже закінчується (мікрофон вимикається, далі — вільний): натиск «Говорити» в цю мить — нова розмова
  bool is_ending() const {
    return (this->state_ == State::STOP_MICROPHONE || this->state_ == State::STOPPING_MICROPHONE) && this->desired_state_ == State::IDLE;
  }
  void test_event(int32_t type) {
    api::VoiceAssistantEventResponse ev;
    ev.event_type = (api::enums::VoiceAssistantEvent) type;
    ESP_LOGW("voice_assistant", "перевірка Т101: підкинуто подію %d (стан %s)", (int) type, this->state_name());
    this->on_event(ev);
  }
  uint32_t state_age_ms() const;
  const char *state_name() const;

  void on_event(const api::VoiceAssistantEventResponse &msg);
  void on_audio(const api::VoiceAssistantAudio &msg);
  void on_timer_event(const api::VoiceAssistantTimerEventResponse &msg);
  void on_announce(const api::VoiceAssistantAnnounceRequest &msg);
  void on_set_configuration(const std::vector<std::string> &active_wake_words);
  const Configuration &get_configuration();

  bool is_running() const { return this->state_ != State::IDLE; }
  void set_continuous(bool continuous) { this->continuous_ = continuous; }
  bool is_continuous() const { return this->continuous_; }
  /// Умова voice_assistant.is_running: конвеєр працює або безперервний режим запускає їх один за одним.
  bool is_running_or_continuous() const { return this->is_running() || this->is_continuous(); }

  void set_use_wake_word(bool use_wake_word) { this->use_wake_word_ = use_wake_word; }

  void set_noise_suppression_level(uint8_t noise_suppression_level) {
    this->noise_suppression_level_ = noise_suppression_level;
  }
  void set_auto_gain(uint8_t auto_gain) { this->auto_gain_ = auto_gain; }
  void set_volume_multiplier(float volume_multiplier) { this->volume_multiplier_ = volume_multiplier; }
  void set_conversation_timeout(uint32_t conversation_timeout) { this->conversation_timeout_ = conversation_timeout; }
  void reset_conversation_id();

  Trigger<> *get_intent_end_trigger() { return &this->intent_end_trigger_; }
  Trigger<> *get_intent_start_trigger() { return &this->intent_start_trigger_; }
  Trigger<std::string> *get_intent_progress_trigger() { return &this->intent_progress_trigger_; }
  Trigger<> *get_listening_trigger() { return &this->listening_trigger_; }
  Trigger<> *get_end_trigger() { return &this->end_trigger_; }
  Trigger<> *get_start_trigger() { return &this->start_trigger_; }
  Trigger<> *get_stt_vad_end_trigger() { return &this->stt_vad_end_trigger_; }
  Trigger<> *get_stt_vad_start_trigger() { return &this->stt_vad_start_trigger_; }
#ifdef USE_SPEAKER
  Trigger<> *get_tts_stream_start_trigger() { return &this->tts_stream_start_trigger_; }
  Trigger<> *get_tts_stream_end_trigger() { return &this->tts_stream_end_trigger_; }
#endif
  Trigger<> *get_wake_word_detected_trigger() { return &this->wake_word_detected_trigger_; }
  Trigger<std::string> *get_stt_end_trigger() { return &this->stt_end_trigger_; }
  Trigger<std::string> *get_tts_end_trigger() { return &this->tts_end_trigger_; }
  Trigger<std::string> *get_tts_start_trigger() { return &this->tts_start_trigger_; }
  Trigger<std::string, std::string> *get_error_trigger() { return &this->error_trigger_; }
  Trigger<> *get_idle_trigger() { return &this->idle_trigger_; }

  Trigger<> *get_client_connected_trigger() { return &this->client_connected_trigger_; }
  Trigger<> *get_client_disconnected_trigger() { return &this->client_disconnected_trigger_; }

  void client_subscription(api::APIConnection *client, bool subscribe);
  api::APIConnection *get_api_connection() const { return this->api_client_; }

  void set_wake_word(const std::string &wake_word) { this->wake_word_ = wake_word; }

  Trigger<Timer> *get_timer_started_trigger() { return &this->timer_started_trigger_; }
  Trigger<Timer> *get_timer_updated_trigger() { return &this->timer_updated_trigger_; }
  Trigger<Timer> *get_timer_cancelled_trigger() { return &this->timer_cancelled_trigger_; }
  Trigger<Timer> *get_timer_finished_trigger() { return &this->timer_finished_trigger_; }
  Trigger<const std::vector<Timer> &> *get_timer_tick_trigger() { return &this->timer_tick_trigger_; }
  void set_has_timers(bool has_timers) { this->has_timers_ = has_timers; }
  const std::vector<Timer> &get_timers() const { return this->timers_; }

 protected:
  bool allocate_buffers_();
  void clear_buffers_();
  void deallocate_buffers_();

  void set_state_(State state);
  void set_state_(State state, State desired_state);
  bool start_udp_socket_();
  void signal_stop_();
  void start_playback_timeout_();
  void send_announce_finished_();   // Панель HA (16.11): «оголошення закінчено» в HA (і знято борг announce_owed_)

  // Вибирає наданий звук мікрофона й надсилає його в Home Assistant через API за один прохід loop().
  void stream_api_audio_();
  // Обробляє прохід, у якому хоча б один налаштований канал не має наданого звуку, і за тайм-аутом
  // зупиняє канал, що застряг. Див. audio_channel_stall_start_.
  void handle_channel_stall_(size_t available, size_t available2);

  std::unique_ptr<socket::Socket> socket_ = nullptr;
  struct sockaddr_storage dest_addr_;

  Trigger<> intent_end_trigger_;
  Trigger<> intent_start_trigger_;
  Trigger<> listening_trigger_;
  Trigger<> end_trigger_;
  Trigger<> start_trigger_;
  Trigger<> stt_vad_start_trigger_;
  Trigger<> stt_vad_end_trigger_;
#ifdef USE_SPEAKER
  Trigger<> tts_stream_start_trigger_;
  Trigger<> tts_stream_end_trigger_;
#endif
  Trigger<std::string> intent_progress_trigger_;
  Trigger<> wake_word_detected_trigger_;
  Trigger<std::string> stt_end_trigger_;
  Trigger<std::string> tts_end_trigger_;
  Trigger<std::string> tts_start_trigger_;
  Trigger<std::string, std::string> error_trigger_;
  Trigger<> idle_trigger_;

  Trigger<> client_connected_trigger_;
  Trigger<> client_disconnected_trigger_;

  api::APIConnection *api_client_{nullptr};

  std::vector<Timer> timers_;
  void timer_tick_();
  Trigger<Timer> timer_started_trigger_;
  Trigger<Timer> timer_finished_trigger_;
  Trigger<Timer> timer_updated_trigger_;
  Trigger<Timer> timer_cancelled_trigger_;
  Trigger<const std::vector<Timer> &> timer_tick_trigger_;

  microphone::MicrophoneSource *mic_source_{nullptr};
  microphone::MicrophoneSource *mic_source2_{nullptr};
#ifdef USE_SPEAKER
  void write_speaker_();
  speaker::Speaker *speaker_{nullptr};
  uint8_t *speaker_buffer_{nullptr};
  size_t speaker_buffer_index_{0};
  size_t speaker_buffer_size_{0};
  size_t speaker_bytes_received_{0};
#endif
#ifdef USE_MEDIA_PLAYER
  media_player::MediaPlayer *media_player_{nullptr};
  std::string tts_response_url_;
#endif

  std::string conversation_id_;

  std::string wake_word_;

  // Джерела без копіювання, що читають просто з внутрішнього сховища кільцевого буфера кожного каналу мікрофона.
  // Кожне джерело володіє своїм кільцевим буфером; відповідний weak_ptr ``ring_buffer_``/``ring_buffer2_``
  // використовує зворотний виклик мікрофона (інший потік), щоб писати в нього.
  std::unique_ptr<audio::RingBufferAudioSource> audio_source_;
  std::unique_ptr<audio::RingBufferAudioSource> audio_source2_;
  std::weak_ptr<ring_buffer::RingBuffer> ring_buffer_;
  std::weak_ptr<ring_buffer::RingBuffer> ring_buffer2_;

  // Коли передаються кілька каналів, цикл надсилання тримає наданий фрагмент одного каналу, доки інший
  // канал теж не матиме звуку, щоб канали завжди йшли разом (порожні дані для Home Assistant виглядають
  // як кінець потоку). У Home Assistant немає тайм-ауту потоку, тож канал, що зовсім перестав давати
  // звук, завісив би передачу назавжди. Тут записано, коли почався такий дисбаланс, щоб тривалий
  // можна було виявити й зупинити; 0 — дисбаланс зараз не відстежується.
  uint32_t audio_channel_stall_start_{0};

  // Т99: коли змінився стан і коли востаннє щось зрушило (подія HA, звук відповіді) — для сторожа завислого стану
  uint32_t state_since_ms_{0};
  uint32_t progress_ms_{0};
  uint32_t stuck_resets_{0};
  bool stuck_guard_{true};
  // Т101 (12.11): запит на новий сеанс надіслано, а «початку сеансу» (RUN_START) від HA ще не було — події до нього належать
  // попередньому сеансу (HA обриває його, коли приходить новий запит, і шле його RUN_END). Протокол без номерів сеансів.
  bool awaiting_run_start_{false};
  uint32_t stale_events_{0};
  uint32_t orphan_stops_{0};   // скільки разів панель закривала висячий сеанс HA
  bool test_stale_end_{false};
  // Т111 (12.11): сеанс HA, який панель зупинила сама, ще має прислати свій «кінець» (HA шле його після закриття запису
  // звуку: зазвичай 7–400 мс, під навантаженням — секунди; 12.11 20:06 — 3,2 с і ще 1,9 с дорогою)
  bool ha_run_open_{false};        // запит надіслано, «кінця» цього сеансу від HA ще не було
  bool closing_{false};            // «кінець» зупиненого сеансу ще не прийшов
  uint32_t closing_ms_{0};
  bool session_progress_{false};   // у поточному сеансі мова вже скінчилась / є текст / відповідь (його «кінець» — справді його)
  bool start_after_stop_{false};   // запит розмови прийшов, поки вимикався мікрофон попередньої
  bool pending_continuous_{false};
  bool pending_silence_{true};
  void mark_closing_();

  float volume_multiplier_;
  uint32_t conversation_timeout_;

  Configuration config_{};

#ifdef USE_MICRO_WAKE_WORD
  micro_wake_word::MicroWakeWord *micro_wake_word_{nullptr};
#endif

  // Поля по 1 байту зібрано в кінці, щоб вони ділили байти вирівнювання, а не займали кожне по слову
  State state_{State::IDLE};
  State desired_state_{State::IDLE};
  AudioMode audio_mode_{AUDIO_MODE_UDP};
  bool has_timers_{false};
  bool timer_tick_running_{false};
#ifdef USE_SPEAKER
  bool wait_for_stream_end_{false};
  bool stream_ended_{false};
#endif
#ifdef USE_MEDIA_PLAYER
  MediaPlayerResponseState media_player_response_state_{MediaPlayerResponseState::IDLE};
  bool started_streaming_tts_{false};
  bool stream_tts_{false};   // грати відповідь потоком (tts_start_streaming) чи чекати цілий файл (TTS_END)
  // Панель HA ES3C28P (16.11.2026): оголошення з HA (assist_satellite.announce), про кінець якого HA ще не сказано
  bool announce_owed_{false};
  uint32_t announce_owed_ms_{0};      // коли прийшло
  uint32_t announce_quiet_ms_{0};     // з якого часу плеєр не оголошує (0 — оголошує)
#endif
  bool local_output_{false};
  bool use_wake_word_;
  uint8_t noise_suppression_level_;
  uint8_t auto_gain_;
  bool continuous_{false};
  bool silence_detection_;
  bool continue_conversation_{false};
  bool udp_socket_running_{false};
};

extern VoiceAssistant *global_voice_assistant;  // NOLINT(cppcoreguidelines-avoid-non-const-global-variables)

}  // namespace esphome::voice_assistant

#endif  // USE_VOICE_ASSISTANT
