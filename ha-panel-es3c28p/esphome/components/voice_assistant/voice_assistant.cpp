#include "voice_assistant.h"
#include "esphome/core/defines.h"

#ifdef USE_VOICE_ASSISTANT

#include "esphome/components/socket/socket.h"
#include "esphome/core/application.h"
#include "esphome/core/log.h"

#include <cinttypes>
#include <cstdio>

namespace esphome::voice_assistant {

static const char *const TAG = "voice_assistant";

#ifdef SAMPLE_RATE_HZ
#undef SAMPLE_RATE_HZ
#endif

static const size_t SAMPLE_RATE_HZ = 16000;

static const size_t RING_BUFFER_SAMPLES = 512 * SAMPLE_RATE_HZ / 1000;  // 512 ms * 16 kHz/ 1000 ms
static const size_t RING_BUFFER_SIZE = RING_BUFFER_SAMPLES * sizeof(int16_t);
static const size_t SEND_BUFFER_SAMPLES = 32 * SAMPLE_RATE_HZ / 1000;  // 32ms * 16kHz / 1000ms
static const size_t SEND_BUFFER_SIZE = SEND_BUFFER_SAMPLES * sizeof(int16_t);
static const size_t RECEIVE_SIZE = 1024;
static const size_t SPEAKER_BUFFER_SIZE = 16 * RECEIVE_SIZE;

// Якщо один канал мікрофона далі дає звук, а інший налаштований канал стільки часу не дає нічого,
// вважаємо мовчазний канал несправним і зупиняємо потік. Справний мікрофон надає фрагмент кожні
// SEND_BUFFER_SAMPLES (32 ms), тож це значно довше за будь-яку нормальну паузу між фрагментами.
static const uint32_t AUDIO_CHANNEL_STALL_TIMEOUT_MS = 2000;
// Т111 (12.11): скільки новий запит чекає «кінець» попереднього (зупиненого панеллю) сеансу від HA і скільки такий «кінець»
// ще вважається можливим. Заміри 12.11: зазвичай 57–650 мс, під навантаженням HA — 3,2 с + 1,9 с дорогою.
static const uint32_t CLOSING_WAIT_MS = 2500;
static const uint32_t CLOSING_FORGET_MS = 10000;

VoiceAssistant::VoiceAssistant() { global_voice_assistant = this; }

void VoiceAssistant::setup() {
  this->mic_source_->add_data_callback([this](const std::vector<uint8_t> &data) {
    std::shared_ptr<ring_buffer::RingBuffer> temp_ring_buffer = this->ring_buffer_.lock();
    if (temp_ring_buffer != nullptr) {
      temp_ring_buffer->write((void *) data.data(), data.size());
    }
  });

  // Другий канал мікрофона
  if (this->mic_source2_ != nullptr) {
    this->mic_source2_->add_data_callback([this](const std::vector<uint8_t> &data) {
      std::shared_ptr<ring_buffer::RingBuffer> temp_ring_buffer = this->ring_buffer2_.lock();
      if (temp_ring_buffer != nullptr) {
        temp_ring_buffer->write((void *) data.data(), data.size());
      }
    });
  }

#ifdef USE_MEDIA_PLAYER
  if (this->media_player_ != nullptr) {
    this->media_player_->add_on_state_callback([this](media_player::MediaPlayerState state) {
      switch (state) {
        case media_player::MediaPlayerState::MEDIA_PLAYER_STATE_ANNOUNCING:
          if (this->media_player_response_state_ == MediaPlayerResponseState::URL_SENT) {
            // Отримавши url, плеєр перейшов у стан оголошення
            this->media_player_response_state_ = MediaPlayerResponseState::PLAYING;
          }
          break;
        default:
          if (this->media_player_response_state_ == MediaPlayerResponseState::PLAYING) {
            // Плеєр більше не оголошує відповідь TTS
            this->media_player_response_state_ = MediaPlayerResponseState::FINISHED;
          }
          break;
      }
    });
  }
#endif
}

float VoiceAssistant::get_setup_priority() const { return setup_priority::AFTER_CONNECTION; }

bool VoiceAssistant::start_udp_socket_() {
  this->socket_ = socket::socket(AF_INET, SOCK_DGRAM, IPPROTO_IP);
  if (this->socket_ == nullptr) {
    ESP_LOGE(TAG, "Could not create socket");
    this->mark_failed();
    return false;
  }
  int enable = 1;
  int err = this->socket_->setsockopt(SOL_SOCKET, SO_REUSEADDR, &enable, sizeof(int));
  if (err != 0) {
    ESP_LOGW(TAG, "Socket unable to set reuseaddr: errno %d", err);
    // працювати далі все одно можна
  }
  err = this->socket_->setblocking(false);
  if (err != 0) {
    ESP_LOGE(TAG, "Socket unable to set nonblocking mode: errno %d", err);
    this->mark_failed();
    return false;
  }

#ifdef USE_SPEAKER
  if (this->speaker_ != nullptr) {
    struct sockaddr_storage server;

    socklen_t sl = socket::set_sockaddr_any((struct sockaddr *) &server, sizeof(server), 6055);
    if (sl == 0) {
      ESP_LOGE(TAG, "Socket unable to set sockaddr: errno %d", errno);
      this->mark_failed();
      return false;
    }

    err = this->socket_->bind((struct sockaddr *) &server, sizeof(server));
    if (err != 0) {
      ESP_LOGE(TAG, "Socket unable to bind: errno %d", errno);
      this->mark_failed();
      return false;
    }
  }
#endif
  this->udp_socket_running_ = true;
  return true;
}

bool VoiceAssistant::allocate_buffers_() {
#ifdef USE_SPEAKER
  if ((this->speaker_ != nullptr) && (this->speaker_buffer_ == nullptr)) {
    RAMAllocator<uint8_t> speaker_allocator;
    this->speaker_buffer_ = speaker_allocator.allocate(SPEAKER_BUFFER_SIZE);
    if (this->speaker_buffer_ == nullptr) {
      ESP_LOGW(TAG, "Could not allocate speaker buffer");
      return false;
    }
  }
#endif

  if (this->audio_source_ == nullptr) {
    std::shared_ptr<ring_buffer::RingBuffer> temp_ring_buffer = ring_buffer::RingBuffer::create(RING_BUFFER_SIZE);
    if (temp_ring_buffer == nullptr) {
      ESP_LOGE(TAG, "Could not allocate ring buffer");
      return false;
    }
    // Джерело без копіювання, що читає просто з кільцевого буфера; вирівняне по кадру, щоб не розрізати відлік int16.
    this->audio_source_ = audio::RingBufferAudioSource::create(temp_ring_buffer, SEND_BUFFER_SIZE, sizeof(int16_t));
    if (this->audio_source_ == nullptr) {
      ESP_LOGE(TAG, "Could not allocate audio source");
      return false;
    }
    this->ring_buffer_ = temp_ring_buffer;
  }

  // Другий канал мікрофона
  if ((this->mic_source2_ != nullptr) && (this->audio_source2_ == nullptr)) {
    std::shared_ptr<ring_buffer::RingBuffer> temp_ring_buffer = ring_buffer::RingBuffer::create(RING_BUFFER_SIZE);
    if (temp_ring_buffer == nullptr) {
      ESP_LOGE(TAG, "Could not allocate second ring buffer");
      return false;
    }
    this->audio_source2_ = audio::RingBufferAudioSource::create(temp_ring_buffer, SEND_BUFFER_SIZE, sizeof(int16_t));
    if (this->audio_source2_ == nullptr) {
      ESP_LOGE(TAG, "Could not allocate second audio source");
      return false;
    }
    this->ring_buffer2_ = temp_ring_buffer;
  }

  return true;
}

void VoiceAssistant::clear_buffers_() {
  if (this->audio_source_ != nullptr) {
    this->audio_source_->clear_buffered_data();
  }

  // Другий канал мікрофона
  if (this->audio_source2_ != nullptr) {
    this->audio_source2_->clear_buffered_data();
  }

  // Скидаємо сторож застрягання каналу в багатоканальному режимі (див. audio_channel_stall_start_).
  this->audio_channel_stall_start_ = 0;

#ifdef USE_SPEAKER
  if ((this->speaker_ != nullptr) && (this->speaker_buffer_ != nullptr)) {
    memset(this->speaker_buffer_, 0, SPEAKER_BUFFER_SIZE);

    this->speaker_buffer_size_ = 0;
    this->speaker_buffer_index_ = 0;
    this->speaker_bytes_received_ = 0;
  }
#endif
}

void VoiceAssistant::deallocate_buffers_() {
  // Знищення джерела звільняє його кільцевий буфер; відповідний weak_ptr після цього сам стає недійсним.
  this->audio_source_.reset();

  // Другий канал мікрофона
  this->audio_source2_.reset();

#ifdef USE_SPEAKER
  if ((this->speaker_ != nullptr) && (this->speaker_buffer_ != nullptr)) {
    RAMAllocator<uint8_t> speaker_deallocator;
    speaker_deallocator.deallocate(this->speaker_buffer_, SPEAKER_BUFFER_SIZE);
    this->speaker_buffer_ = nullptr;
  }
#endif
}

void VoiceAssistant::reset_conversation_id() {
  this->conversation_id_ = "";
  ESP_LOGD(TAG, "reset conversation ID");
}

void VoiceAssistant::stream_api_audio_() {
  // Обидва канали мікрофона (якщо налаштовано обидва) надсилаються разом. Home Assistant подає один із
  // каналів у свій потік розпізнавання мовлення (speech-to-text) і вважає порожні дані на цьому каналі
  // кінцем потоку, а пристрій не може знати, який канал вибрано, тож надсилаємо, лише коли кожен
  // налаштований канал має наданий звук, і завжди всі разом. Певного розміру повідомлення не
  // добиваємося: Home Assistant сам переділяє звук на фрагменти, а кожен fill() надає щонайбільше
  // SEND_BUFFER_SIZE байтів.
  while (true) {
    // fill() надає новий фрагмент або повертає 0, якщо попередній фрагмент ще наданий; available()
    // у будь-якому разі повідомляє, скільки байтів надано зараз.
    this->audio_source_->fill(0, false);
    size_t available = this->audio_source_->available();
    size_t available2 = 0;
    if (this->audio_source2_ != nullptr) {
      this->audio_source2_->fill(0, false);
      available2 = this->audio_source2_->available();
    }

    const bool channel_empty = (available == 0);
    const bool channel2_empty = (this->audio_source2_ != nullptr) && (available2 == 0);
    if (channel_empty || channel2_empty) {
      // Один із налаштованих каналів ще не має звуку, тож фрагмент, наданий на іншому каналі, лишаємо до
      // наступного проходу, а не надсилаємо порожні дані.
      this->handle_channel_stall_(available, available2);
      break;
    }

    // Обидва канали мають наданий звук; скидаємо таймер застрягання, якщо він іде.
    this->audio_channel_stall_start_ = 0;

    api::VoiceAssistantAudio msg;
    // Без копіювання: send_message() копіює дані собі, перш ніж ми їх споживемо.
    msg.data = this->audio_source_->data();
    msg.data_len = available;
    if (this->audio_source2_ != nullptr) {
      msg.data2 = this->audio_source2_->data();
      msg.data2_len = available2;
    }

    if (!this->api_client_->send_message(msg)) {
      // Лишаємо фрагмент наданим і повторюємо на наступному проході, так само як
      // APIConnection::try_send_camera_image_(): шматок губиться лише тоді, коли
      // кільцевий буфер переповниться раніше, ніж звільниться буфер TCP, а не
      // за кожної відмови. Шар api вже повідомляє про відмову на рівні V.
      return;
    }

    this->audio_source_->consume(available);
    if (this->audio_source2_ != nullptr) {
      this->audio_source2_->consume(available2);
    }
  }
}

void VoiceAssistant::handle_channel_stall_(size_t available, size_t available2) {
  // Викликається, коли хоча б один налаштований канал не має наданого звуку. Коли один канал має дані, а
  // інший — ні, стежимо, як довго порожній канал лишається без даних: у Home Assistant немає тайм-ауту
  // потоку, і він ніколи не скаже нам зупинитися, тож канал, що зовсім відмовив, інакше завісив би передачу
  // назавжди, тримаючи фрагмент живого каналу. Після тривалого дисбалансу зупиняємо потік із помилкою.
  if ((available == 0) && (available2 == 0)) {
    // Обидва канали простоюють (звуку в буфері ще немає); це нормально, канал не застряг.
    this->audio_channel_stall_start_ = 0;
    return;
  }

  const uint32_t now = App.get_loop_component_start_time();
  if (this->audio_channel_stall_start_ == 0) {
    this->audio_channel_stall_start_ = now;
  } else if ((now - this->audio_channel_stall_start_) >= AUDIO_CHANNEL_STALL_TIMEOUT_MS) {
    ESP_LOGW(TAG, "Mic channel %d stalled, stopping stream", (available == 0) ? 0 : 1);
    this->audio_channel_stall_start_ = 0;
    this->signal_stop_();
    this->set_state_(State::STOP_MICROPHONE, State::IDLE);
    this->defer([this]() {
      this->error_trigger_.trigger("mic-channel-stalled", "A microphone channel stopped producing audio");
    });
  }
}

void VoiceAssistant::loop() {
#ifdef USE_MEDIA_PLAYER
  // Панель HA ES3C28P (16.11.2026): оголошення HA, яке панель «відпустила» (перехоплення тиші, Т88: release_response — плеєр
  // догравує, а кінця вже не чекаємо), скинула (force_idle) чи зупинила («стоп»), — HA так і не отримував «оголошення
  // закінчено» і до ~5 хв вважав супутник зайнятим: кожне нове оголошення — «SatelliteBusyError» (HTTP 500; 16.11 14:44–14:57
  // після кожного «стоп»). Тепер — дослати, щойно плеєр 0,6 с поспіль не оголошує (між дзвінком і словами він на мить
  // вільний — це ще не кінець).
  if (this->announce_owed_ && this->media_player_ != nullptr &&
      this->media_player_response_state_ == MediaPlayerResponseState::IDLE) {
    const uint32_t now = millis();
    if (this->media_player_->state == media_player::MediaPlayerState::MEDIA_PLAYER_STATE_ANNOUNCING) {
      this->announce_quiet_ms_ = 0;
    } else if (now - this->announce_owed_ms_ > 500) {
      if (this->announce_quiet_ms_ == 0) {
        this->announce_quiet_ms_ = now | 1;
      } else if (now - this->announce_quiet_ms_ >= 600) {
        ESP_LOGI(TAG, "оголошення HA скінчилось після «відпустити» чи зупинки — кажу HA «закінчено»");
        this->send_announce_finished_();
      }
    }
  }
#endif
  if (this->api_client_ == nullptr && this->state_ != State::IDLE && this->state_ != State::STOP_MICROPHONE &&
      this->state_ != State::STOPPING_MICROPHONE) {
    if (this->mic_source_->is_running() || (this->mic_source2_ && this->mic_source2_->is_running()) ||
        this->state_ == State::STARTING_MICROPHONE) {
      this->set_state_(State::STOP_MICROPHONE, State::IDLE);
    } else {
      this->set_state_(State::IDLE, State::IDLE);
    }
    this->continuous_ = false;
    this->signal_stop_();
    this->clear_buffers_();
    this->ha_run_open_ = false;   // Т111: HA від'єднався — «кінця» від нього вже не буде
    this->closing_ = false;
    this->start_after_stop_ = false;
    return;
  }
  // Т99 (12.11): сторож завислого стану. Кожен стан, що чекає HA або мікрофон, має межу без зрушень (подія HA, звук
  // відповіді); далі — скинути розмову, інакше is_running() лишається true назавжди (слово-пробудження не вмикається,
  // «Говорити» не запускає), як 12.11 00:33–10:50. Межі — більші за звичайні паузи: онлайн-помічник думає до ~30 с,
  // сторож вікна в yaml (30 с) спрацьовує раніше й закриває вікно сам.
  if (this->state_ != State::IDLE) {
    uint32_t limit;
    switch (this->state_) {
      case State::START_PIPELINE:
      case State::STARTING_PIPELINE:
        limit = 15000;
        break;
      case State::AWAITING_RESPONSE:
        limit = 45000;
        break;
      case State::STREAMING_MICROPHONE:
      case State::STREAMING_RESPONSE:
        limit = 60000;
        break;
      default:   // мікрофон вмикається/вимикається, відповідь дограла — це мить
        limit = 10000;
        break;
    }
    const uint32_t idle_for = millis() - this->progress_ms_;
    if (idle_for > limit) {
      if (this->stuck_guard_) {
        this->force_idle("сторож", true);
        return;
      }
      static uint32_t warned_for = 0;   // вимикач «Самовідновлення голосу» вимкнено — лише сказати раз за стан
      if (warned_for != this->state_since_ms_) {
        warned_for = this->state_since_ms_;
        ESP_LOGW(TAG, "Т99: стан %s без зрушень %u с — самовідновлення вимкнено, не скидаю", this->state_name(),
                 (unsigned) (idle_for / 1000));
      }
    }
  }
  switch (this->state_) {
    case State::IDLE: {
      if (this->start_after_stop_) {   // Т111: «Говорити» натиснули, поки вимикався мікрофон попередньої розмови
        this->start_after_stop_ = false;
        this->request_start(this->pending_continuous_, this->pending_silence_);
        break;
      }
      if (this->continuous_ && this->desired_state_ == State::IDLE) {
        this->idle_trigger_.trigger();
        this->awaiting_run_start_ = true;   // Т101
        this->set_state_(State::START_MICROPHONE, State::START_PIPELINE);
      } else {
        this->deallocate_buffers_();
      }
      break;
    }
    case State::START_MICROPHONE: {
      ESP_LOGD(TAG, "Starting Microphone");
      if (!this->allocate_buffers_()) {
        this->status_set_error(LOG_STR("Failed to allocate buffers"));
        return;
      }
      if (this->status_has_error()) {
        this->status_clear_error();
      }
      this->clear_buffers_();

      this->mic_source_->start();
      if (this->mic_source2_) {
        this->mic_source2_->start();
      }
      this->set_state_(State::STARTING_MICROPHONE);
      break;
    }
    case State::STARTING_MICROPHONE: {
      if (this->mic_source_->is_running() && (!this->mic_source2_ || this->mic_source2_->is_running())) {
        this->set_state_(this->desired_state_);
      }
      break;
    }
    case State::START_PIPELINE: {
      // Т111 (12.11): сеанси — строго по черзі. HA не має номерів сеансів: «кінець» зупиненого сеансу, що прийде вже після
      // «початку» нового, закрив би на панелі НОВИЙ (панель вільна, HA «слухає» — саме так голос ставав «недоступним»).
      // Тож новий запит іде лише після «кінця» попереднього; мікрофон уже ввімкнено, мова копиться в кільці й піде в HA.
      if (this->closing_) {
        const uint32_t waited = millis() - this->closing_ms_;
        if (waited < CLOSING_WAIT_MS)
          break;
        if (waited < CLOSING_FORGET_MS) {
          static uint32_t warned = 0;
          if (warned != this->closing_ms_) {
            warned = this->closing_ms_;
            ESP_LOGW(TAG, "Т111: «кінець» попереднього сеансу від HA не прийшов за %u мс — починаю новий без нього",
                     (unsigned) waited);
          }
        } else {
          this->closing_ = false;   // давно — HA його вже не пришле
        }
      }
      ESP_LOGD(TAG, "Requesting start");
      uint32_t flags = 0;
      if (!this->continue_conversation_ && this->use_wake_word_)
        flags |= api::enums::VOICE_ASSISTANT_REQUEST_USE_WAKE_WORD;
      if (this->silence_detection_)
        flags |= api::enums::VOICE_ASSISTANT_REQUEST_USE_VAD;
      api::VoiceAssistantAudioSettings audio_settings;
      audio_settings.noise_suppression_level = this->noise_suppression_level_;
      audio_settings.auto_gain = this->auto_gain_;
      audio_settings.volume_multiplier = this->volume_multiplier_;

      api::VoiceAssistantRequest msg;
      msg.start = true;
      msg.conversation_id = StringRef(this->conversation_id_);
      msg.flags = flags;
      msg.audio_settings = audio_settings;
      msg.wake_word_phrase = StringRef(this->wake_word_);

      // Скидаємо відстеження стану медіаплеєра
#ifdef USE_MEDIA_PLAYER
      if (this->media_player_ != nullptr) {
        this->media_player_response_state_ = MediaPlayerResponseState::IDLE;
      }
#endif

      if (this->api_client_ == nullptr || !this->api_client_->send_message(msg)) {
        ESP_LOGW(TAG, "Could not request start");
        this->error_trigger_.trigger("not-connected", "Could not request start");
        this->continuous_ = false;
        this->set_state_(State::IDLE, State::IDLE);
        break;
      }
      this->awaiting_run_start_ = true;   // Т101: до RUN_START нового сеансу — події старого не наші
      this->ha_run_open_ = true;          // Т111
      this->session_progress_ = false;
      this->set_state_(State::STARTING_PIPELINE);
      if (this->test_stale_end_) {   // перевірка Т101: «кінець» старого сеансу одразу після нашого запиту
        this->test_stale_end_ = false;
        api::VoiceAssistantEventResponse ev;
        ev.event_type = api::enums::VOICE_ASSISTANT_RUN_END;
        ESP_LOGW(TAG, "перевірка Т101: запит надіслано — підкидаю «кінець сеансу», ніби від старого");
        this->on_event(ev);
      }
      this->set_timeout("reset-conversation_id", this->conversation_timeout_,
                        [this]() { this->reset_conversation_id(); });
      break;
    }
    case State::STARTING_PIPELINE: {
      break;  // Стан змінюється, коли надійде порт сервера udp
    }
    case State::STREAMING_MICROPHONE: {
      // RingBufferAudioSource ігнорує pre_shift (немає проміжного буфера передачі, який треба ущільнювати).
      if (this->audio_mode_ == AUDIO_MODE_API) {
        this->stream_api_audio_();
      } else {
        // UDP (згодом буде оголошено застарілим)
        // Використовується лише основний канал мікрофона
        while (true) {
          this->audio_source_->fill(0, false);
          size_t available = this->audio_source_->available();
          if (available == 0) {
            break;
          }
          if (!this->udp_socket_running_) {
            if (!this->start_udp_socket_()) {
              this->set_state_(State::STOP_MICROPHONE, State::IDLE);
              break;
            }
          }
          this->socket_->sendto(this->audio_source_->data(), available, 0, (struct sockaddr *) &this->dest_addr_,
                                sizeof(this->dest_addr_));
          this->audio_source_->consume(available);
        }
      }  // режим звуку
      break;
    }
    case State::STOP_MICROPHONE: {
      // Перевіряємо обидва канали мікрофона
      bool is_running = this->mic_source_->is_running();
      bool is_running2 = false;
      if (this->mic_source2_) {
        is_running2 = this->mic_source2_->is_running();
      }
      if (is_running || is_running2) {
        if (is_running) {
          this->mic_source_->stop();
        }
        if (is_running2) {
          this->mic_source2_->stop();
        }
        this->set_state_(State::STOPPING_MICROPHONE);
      } else {
        this->set_state_(this->desired_state_);
      }
      break;
    }
    case State::STOPPING_MICROPHONE: {
      // Перевіряємо обидва канали мікрофона
      bool is_stopped = this->mic_source_->is_stopped();
      bool is_stopped2 = true;
      if (this->mic_source2_) {
        is_stopped2 = this->mic_source2_->is_stopped();
      }
      if (is_stopped && is_stopped2) {
        this->set_state_(this->desired_state_);
      }
      break;
    }
    case State::AWAITING_RESPONSE: {
      break;  // Стан змінюють події
    }
    case State::STREAMING_RESPONSE: {
      bool playing = false;
#ifdef USE_SPEAKER
      if (this->speaker_ != nullptr) {
        ssize_t received_len = 0;
        if (this->audio_mode_ == AUDIO_MODE_UDP) {
          if (this->speaker_buffer_index_ + RECEIVE_SIZE < SPEAKER_BUFFER_SIZE) {
            received_len = this->socket_->read(this->speaker_buffer_ + this->speaker_buffer_index_, RECEIVE_SIZE);
            if (received_len > 0) {
              this->speaker_buffer_index_ += received_len;
              this->speaker_buffer_size_ += received_len;
              this->speaker_bytes_received_ += received_len;
            }
          } else {
            ESP_LOGD(TAG, "Receive buffer full");
          }
        }
        // Накопичуємо невеликий буфер звуку, перш ніж надсилати на динамік
        bool end_of_stream = this->stream_ended_ && (this->audio_mode_ == AUDIO_MODE_API || received_len < 0);
        if (this->speaker_bytes_received_ > RECEIVE_SIZE * 4 || end_of_stream)
          this->write_speaker_();
        if (this->wait_for_stream_end_) {
          this->cancel_timeout("playing");
          if (end_of_stream) {
            ESP_LOGD(TAG, "End of audio stream received");
            this->cancel_timeout("speaker-timeout");
            this->set_state_(State::RESPONSE_FINISHED, State::RESPONSE_FINISHED);
          }
          break;  // Тут тайм-аут не потрібен: про це подбає подія STREAM_END.
        }
        playing = this->speaker_->is_running();
      }
#endif
#ifdef USE_MEDIA_PLAYER
      if (this->media_player_ != nullptr) {
        playing = (this->media_player_response_state_ == MediaPlayerResponseState::PLAYING);

        if (this->media_player_response_state_ == MediaPlayerResponseState::FINISHED) {
          this->media_player_response_state_ = MediaPlayerResponseState::IDLE;
          this->cancel_timeout("playing");
          ESP_LOGD(TAG, "Announcement finished playing");
          this->set_state_(State::RESPONSE_FINISHED, State::RESPONSE_FINISHED);

          this->send_announce_finished_();
          break;
        }
      }
#endif
      if (playing) {
        this->start_playback_timeout_();
        this->progress_ms_ = millis();   // Т99: відповідь звучить — це зрушення (довгі відповіді до ~45 с)
      }
      break;
    }
    case State::RESPONSE_FINISHED: {
#ifdef USE_SPEAKER
      if (this->speaker_ != nullptr) {
        if (this->speaker_buffer_size_ > 0) {
          this->write_speaker_();
          break;
        }
        if (this->speaker_->has_buffered_data() || this->speaker_->is_running()) {
          break;
        }
        ESP_LOGD(TAG, "Speaker has finished outputting all audio");
        this->speaker_->stop();
        this->cancel_timeout("speaker-timeout");
        this->cancel_timeout("playing");

        this->clear_buffers_();

        this->wait_for_stream_end_ = false;
        this->stream_ended_ = false;

        this->tts_stream_end_trigger_.trigger();
      }
#endif
      if (this->continue_conversation_) {
        this->awaiting_run_start_ = true;   // Т101
        this->set_state_(State::START_MICROPHONE, State::START_PIPELINE);
      } else {
        this->set_state_(State::IDLE, State::IDLE);
      }
      break;
    }
    default:
      break;
  }
}

#ifdef USE_SPEAKER
void VoiceAssistant::write_speaker_() {
  if ((this->speaker_ != nullptr) && (this->speaker_buffer_ != nullptr)) {
    if (this->speaker_buffer_size_ > 0) {
      size_t write_chunk = std::min<size_t>(this->speaker_buffer_size_, 4 * 1024);
      size_t written = this->speaker_->play(this->speaker_buffer_, write_chunk);
      if (written > 0) {
        memmove(this->speaker_buffer_, this->speaker_buffer_ + written, this->speaker_buffer_size_ - written);
        this->speaker_buffer_size_ -= written;
        this->speaker_buffer_index_ -= written;
        this->set_timeout("speaker-timeout", 5000, [this]() { this->speaker_->stop(); });
      } else {
        ESP_LOGV(TAG, "Speaker buffer full, trying again next loop");
      }
    }
  }
}
#endif

void VoiceAssistant::client_subscription(api::APIConnection *client, bool subscribe) {
  if (!subscribe) {
    if (this->api_client_ == nullptr || client != this->api_client_) {
      ESP_LOGE(TAG, "Client attempting to unsubscribe that is not the current API Client");
      return;
    }
    this->api_client_ = nullptr;
    this->client_disconnected_trigger_.trigger();
    return;
  }

  if (this->api_client_ != nullptr) {
    char current_peername[socket::SOCKADDR_STR_LEN];
    char new_peername[socket::SOCKADDR_STR_LEN];
    ESP_LOGE(TAG,
             "Multiple API Clients attempting to connect to Voice Assistant\n"
             "  Current client: %s (%s)\n"
             "  New client: %s (%s)",
             this->api_client_->get_name(), this->api_client_->get_peername_to(current_peername), client->get_name(),
             client->get_peername_to(new_peername));
    return;
  }

  this->api_client_ = client;
  this->client_connected_trigger_.trigger();
}

static const LogString *voice_assistant_state_to_string(State state) {
  switch (state) {
    case State::IDLE:
      return LOG_STR("IDLE");
    case State::START_MICROPHONE:
      return LOG_STR("START_MICROPHONE");
    case State::STARTING_MICROPHONE:
      return LOG_STR("STARTING_MICROPHONE");
    case State::WAIT_FOR_VAD:
      return LOG_STR("WAIT_FOR_VAD");
    case State::WAITING_FOR_VAD:
      return LOG_STR("WAITING_FOR_VAD");
    case State::START_PIPELINE:
      return LOG_STR("START_PIPELINE");
    case State::STARTING_PIPELINE:
      return LOG_STR("STARTING_PIPELINE");
    case State::STREAMING_MICROPHONE:
      return LOG_STR("STREAMING_MICROPHONE");
    case State::STOP_MICROPHONE:
      return LOG_STR("STOP_MICROPHONE");
    case State::STOPPING_MICROPHONE:
      return LOG_STR("STOPPING_MICROPHONE");
    case State::AWAITING_RESPONSE:
      return LOG_STR("AWAITING_RESPONSE");
    case State::STREAMING_RESPONSE:
      return LOG_STR("STREAMING_RESPONSE");
    case State::RESPONSE_FINISHED:
      return LOG_STR("RESPONSE_FINISHED");
    default:
      return LOG_STR("UNKNOWN");
  }
};

void VoiceAssistant::set_state_(State state) {
  State old_state = this->state_;
  this->state_ = state;
  if (old_state != state) {   // Т99: для сторожа завислого стану
    this->state_since_ms_ = millis();
    this->progress_ms_ = this->state_since_ms_;
  }
  if (state == State::IDLE) this->awaiting_run_start_ = false;   // Т101: запуск скасовано/розмова скінчилась
  ESP_LOGD(TAG, "State changed from %s to %s", LOG_STR_ARG(voice_assistant_state_to_string(old_state)),
           LOG_STR_ARG(voice_assistant_state_to_string(state)));
}

uint32_t VoiceAssistant::state_age_ms() const { return millis() - this->state_since_ms_; }

const char *VoiceAssistant::state_name() const { return LOG_STR_ARG(voice_assistant_state_to_string(this->state_)); }

void VoiceAssistant::force_idle(const char *why, bool notify_end) {
  if (this->state_ == State::IDLE) return;
  this->stuck_resets_++;
  ESP_LOGW(TAG, "Т99: розмова скинута (%s): стан %s, без зрушень %u мс; скинуто з запуску: %u", why, this->state_name(),
           (unsigned) (millis() - this->progress_ms_), (unsigned) this->stuck_resets_);
  this->continuous_ = false;
  this->continue_conversation_ = false;
  // HA, можливо, ще веде цей сеанс — сказати «стоп» (сеанс, якого вже немає, HA просто ігнорує)
  if (this->state_ != State::START_MICROPHONE && this->state_ != State::STARTING_MICROPHONE) this->signal_stop_();
  this->mark_closing_();
  this->start_after_stop_ = false;
  this->cancel_timeout("playing");
  this->cancel_timeout("speaker-timeout");
#ifdef USE_MEDIA_PLAYER
  this->media_player_response_state_ = MediaPlayerResponseState::IDLE;
  this->started_streaming_tts_ = false;
#endif
  if (this->mic_source_->is_running()) this->mic_source_->stop();
  if (this->mic_source2_ != nullptr && this->mic_source2_->is_running()) this->mic_source2_->stop();
  this->clear_buffers_();
  this->set_state_(State::IDLE, State::IDLE);
  if (notify_end) this->defer([this]() { this->end_trigger_.trigger(); });
}

void VoiceAssistant::set_state_(State state, State desired_state) {
  this->set_state_(state);
  this->desired_state_ = desired_state;
  ESP_LOGD(TAG, "Desired state set to %s", LOG_STR_ARG(voice_assistant_state_to_string(desired_state)));
}

void VoiceAssistant::failed_to_start() {
  ESP_LOGE(TAG, "Failed to start server. See Home Assistant logs for more details.");
  this->error_trigger_.trigger("failed-to-start", "Failed to start server. See Home Assistant logs for more details.");
  this->set_state_(State::STOP_MICROPHONE, State::IDLE);
}

void VoiceAssistant::start_streaming() {
  if (this->state_ != State::STARTING_PIPELINE) {
    this->signal_stop_();
    return;
  }

  ESP_LOGD(TAG, "Client started, streaming microphone");
  this->audio_mode_ = AUDIO_MODE_API;

  // Обидва канали мікрофона
  if (this->mic_source_->is_running() && (!this->mic_source2_ || this->mic_source2_->is_running())) {
    this->set_state_(State::STREAMING_MICROPHONE, State::STREAMING_MICROPHONE);
  } else {
    this->set_state_(State::START_MICROPHONE, State::STREAMING_MICROPHONE);
  }
}

void VoiceAssistant::start_streaming(struct sockaddr_storage *addr, uint16_t port) {
  if (this->state_ != State::STARTING_PIPELINE) {
    this->signal_stop_();
    return;
  }

  ESP_LOGD(TAG, "Client started, streaming microphone");
  this->audio_mode_ = AUDIO_MODE_UDP;

  if (this->mic_source2_ != nullptr) {
    ESP_LOGW(TAG, "UDP audio mode does not support a second microphone channel; only the primary will be streamed");
  }

  memcpy(&this->dest_addr_, addr, sizeof(this->dest_addr_));
  if (this->dest_addr_.ss_family == AF_INET) {
    ((struct sockaddr_in *) &this->dest_addr_)->sin_port = htons(port);
  }
#if LWIP_IPV6
  else if (this->dest_addr_.ss_family == AF_INET6) {
    ((struct sockaddr_in6 *) &this->dest_addr_)->sin6_port = htons(port);
  }
#endif
  else {
    ESP_LOGW(TAG, "Unknown address family: %d", this->dest_addr_.ss_family);
    return;
  }

  // Через UDP — лише основний канал мікрофона
  if (this->mic_source_->is_running()) {
    this->set_state_(State::STREAMING_MICROPHONE, State::STREAMING_MICROPHONE);
  } else {
    this->set_state_(State::START_MICROPHONE, State::STREAMING_MICROPHONE);
  }
}

void VoiceAssistant::request_start(bool continuous, bool silence_detection) {
  if (this->api_client_ == nullptr) {
    ESP_LOGE(TAG, "No API client connected");
    this->set_state_(State::IDLE, State::IDLE);
    this->continuous_ = false;
    return;
  }
  if (this->state_ == State::IDLE) {
    this->continuous_ = continuous;
    this->silence_detection_ = silence_detection;

    // Т101: від цієї миті й до RUN_START нового сеансу будь-яка інша подія HA — від попереднього сеансу (його HA обриває
    // перед новим і шле його «кінець»): і поки вмикається мікрофон, і після відправки запиту
    this->awaiting_run_start_ = true;
    this->set_state_(State::START_MICROPHONE, State::START_PIPELINE);
  } else if (this->is_ending()) {
    // Т111: попередня розмова ще вимикає мікрофон (~0,1 с) — почати нову, щойно звільниться (раніше запит губився)
    this->start_after_stop_ = true;
    this->pending_continuous_ = continuous;
    this->pending_silence_ = silence_detection;
  }
}

void VoiceAssistant::mark_closing_() {
  if (!this->ha_run_open_)
    return;
  this->ha_run_open_ = false;
  this->closing_ = true;
  this->closing_ms_ = millis();
}

void VoiceAssistant::release_response() {
  if (this->state_ != State::STREAMING_RESPONSE || this->continue_conversation_) return;
#ifdef USE_MEDIA_PLAYER
  if (this->media_player_ == nullptr || this->started_streaming_tts_) return;
  if (this->media_player_response_state_ != MediaPlayerResponseState::PLAYING) return;   // ще не почала звучати
  this->media_player_response_state_ = MediaPlayerResponseState::IDLE;   // кінця цієї відповіді більше не чекаємо
  this->cancel_timeout("playing");
  ESP_LOGD(TAG, "Response released, media player keeps playing");
  this->set_state_(State::RESPONSE_FINISHED, State::RESPONSE_FINISHED);
#endif
}

bool VoiceAssistant::end_audio() {
  if (this->state_ != State::STREAMING_MICROPHONE || this->audio_mode_ != AUDIO_MODE_API || this->api_client_ == nullptr)
    return false;
  this->stream_api_audio_();   // дослати те, що вже лежить у кільці, — щоб хвіст фрази не загубився
  api::VoiceAssistantAudio msg;
  msg.end = true;
  if (!this->api_client_->send_message(msg)) {
    API_LOG_MSG_DROPPED(TAG, "Audio end");
    return false;
  }
  ESP_LOGD(TAG, "Audio end sent (own end of phrase)");
  this->set_state_(State::STOP_MICROPHONE, State::AWAITING_RESPONSE);
  return true;
}

void VoiceAssistant::request_stop() {
  this->continuous_ = false;
  this->continue_conversation_ = false;
  this->start_after_stop_ = false;
  // Т101: зупинка скасовує й очікування нового сеансу. Якщо «стоп» пішов за кілька мс після «старт» (подвійний дотик —
  // перевірка 19:41:33: 56 мс), HA його не бачить (сеанс у нього ще не створено) і сеанс таки починає: його «початок» /
  // «слухаю» тепер упізнаються як зайві (нижче, on_event) — і HA отримує «стоп» ще раз
  this->awaiting_run_start_ = false;

  // Т111 (12.11): розмову, зупинену на панелі, панель і закінчує — одразу, не чекаючи «кінця» від HA. Раніше вікно
  // «Слухаю…» лишалось до «кінця» від HA, а він 12.11 20:06:36 прийшов через 5 с: сторож вікна (3 с) устиг сказати
  // «Помічник не запустився», хоча розмову зупинив сам користувач. До запиту в HA (мікрофон ще вмикався) «кінця» від HA
  // не було взагалі — та сама фраза щоразу.
  bool ended_here = false;
  switch (this->state_) {
    case State::IDLE:
      break;
    case State::START_MICROPHONE:
    case State::STARTING_MICROPHONE:
    case State::WAIT_FOR_VAD:
    case State::WAITING_FOR_VAD:
    case State::START_PIPELINE:
      this->set_state_(State::STOP_MICROPHONE, State::IDLE);
      ended_here = true;
      break;
    case State::STARTING_PIPELINE:
    case State::STREAMING_MICROPHONE:
      this->signal_stop_();
      this->set_state_(State::STOP_MICROPHONE, State::IDLE);
      ended_here = true;
      break;
    case State::STOP_MICROPHONE:
    case State::STOPPING_MICROPHONE:
      if (this->desired_state_ != State::IDLE) {
        // мова вже скінчилась, HA її обробляє — скасувати й там (раніше відповідь однаково приходила й звучала)
        if (this->ha_run_open_)
          this->signal_stop_();
        this->desired_state_ = State::IDLE;
        ended_here = true;
      }
      break;
    case State::AWAITING_RESPONSE:
      this->signal_stop_();
      // Т99 (12.11): після «стоп» HA сеанс скасовує (_abort_pipeline) і подій більше не шле — чекати їх у
      // AWAITING_RESPONSE означало зависнути назавжди (сторож вікна yaml «30 с без подій» кличе саме request_stop)
      this->set_state_(State::IDLE, State::IDLE);
      ended_here = true;
      break;
    case State::STREAMING_RESPONSE:
#ifdef USE_MEDIA_PLAYER
      // Зупиняємо оголошення медіаплеєра, якщо воно триває
      if (this->media_player_ != nullptr) {
        this->media_player_->make_call()
            .set_command(media_player::MEDIA_PLAYER_COMMAND_STOP)
            .set_announcement(true)
            .perform();
      }
      if (this->started_streaming_tts_) {
        // Етапу TTS_END ще не досягнуто, тож надсилаємо HA сигнал зупинки.
        this->signal_stop_();
      }
#endif
      break;
    case State::RESPONSE_FINISHED:
      break;  // Даємо вхідному аудіопотоку завершитися, після чого буде перехід у стан очікування (idle).
  }
  if (ended_here) {
    this->mark_closing_();
    this->defer([this]() { this->end_trigger_.trigger(); });
  }
}

void VoiceAssistant::signal_stop_() {
  memset(&this->dest_addr_, 0, sizeof(this->dest_addr_));
  if (this->api_client_ == nullptr) {
    return;
  }
  ESP_LOGD(TAG, "Signaling stop");
  api::VoiceAssistantRequest msg;
  msg.start = false;
  if (!this->api_client_->send_message(msg)) {
    API_LOG_MSG_DROPPED(TAG, "Stop request");
  }
}

void VoiceAssistant::start_playback_timeout_() {
  this->set_timeout("playing", 2000, [this]() {
    this->cancel_timeout("speaker-timeout");
    this->set_state_(State::RESPONSE_FINISHED, State::RESPONSE_FINISHED);
    this->send_announce_finished_();
  });
}

void VoiceAssistant::send_announce_finished_() {
#ifdef USE_MEDIA_PLAYER
  this->announce_owed_ = false;
  this->announce_quiet_ms_ = 0;
#endif
  if (this->api_client_ == nullptr)
    return;
  api::VoiceAssistantAnnounceFinished msg;
  msg.success = true;
  if (!this->api_client_->send_message(msg)) {
    API_LOG_MSG_DROPPED(TAG, "Announce-finished");
  }
}

void VoiceAssistant::on_event(const api::VoiceAssistantEventResponse &msg) {
  ESP_LOGD(TAG, "Event Type: %" PRId32, msg.event_type);
  // Т101 (12.11, власник: «опять голос не доступен»): новий запит обриває в HA попередній сеанс, і його RUN_END приходить уже
  // після нашого запиту — раніше він закривав НОВИЙ сеанс: панель ставала вільною, а новий сеанс у HA лишався «слухаю» без звуку
  // (18:54–19:00 — «Помічник не запустився» щоразу, бо кожен наступний запит знову обривав висячий). Тепер усе до RUN_START
  // нового сеансу — події попереднього: пропустити (крім помилки — її HA шле й тоді, коли новий сеанс не стартує).
  // Т111: «кінець» сеансу, який панель зупинила сама (розмову вона вже закінчила в request_stop). Якщо тим часом почався
  // новий сеанс і він ще лише слухає (мова не скінчилась, тексту й помилки не було) — цей «кінець» не його.
  if (msg.event_type == api::enums::VOICE_ASSISTANT_RUN_END && this->closing_) {
    this->closing_ = false;
    const bool fresh = millis() - this->closing_ms_ < CLOSING_FORGET_MS;
    const bool new_session_early =
        this->state_ == State::IDLE || this->state_ == State::START_MICROPHONE || this->state_ == State::STARTING_MICROPHONE ||
        this->state_ == State::START_PIPELINE || this->state_ == State::STARTING_PIPELINE ||
        ((this->state_ == State::STOP_MICROPHONE || this->state_ == State::STOPPING_MICROPHONE) &&
         this->desired_state_ == State::IDLE) ||
        (this->state_ == State::STREAMING_MICROPHONE && !this->session_progress_);
    if (fresh && new_session_early) {
      ESP_LOGI(TAG, "Т111: «кінець» зупиненого сеансу від HA через %u мс після зупинки (стан %s) — прийнято",
               (unsigned) (millis() - this->closing_ms_), this->state_name());
      return;
    }
  }
  if (this->awaiting_run_start_) {
    if (msg.event_type == api::enums::VOICE_ASSISTANT_RUN_START) {
      this->awaiting_run_start_ = false;
    } else if (msg.event_type != api::enums::VOICE_ASSISTANT_ERROR) {
      this->stale_events_++;
      ESP_LOGW(TAG, "Т101: подія %" PRId32 " попереднього сеансу (до початку нового) — пропускаю; таких з запуску: %u",
               msg.event_type, (unsigned) this->stale_events_);
      return;
    }
  }
  // Т101: самолікування — панель вільна (або вже зупиняється) й нового сеансу не чекає, а HA починає/веде сеанс (початок,
  // «слухаю», мова) — це висячий сеанс HA (у ньому HA «слухає» вічно, а наступні запити ламаються). Одразу попросити HA
  // закрити його; подія далі не йде (вікна «Слухаю…» від чужого сеансу немає).
  const bool not_wanted = !this->awaiting_run_start_ &&
                          (this->state_ == State::IDLE ||
                           ((this->state_ == State::STOP_MICROPHONE || this->state_ == State::STOPPING_MICROPHONE) &&
                            this->desired_state_ == State::IDLE));
  if (not_wanted &&
      (msg.event_type == api::enums::VOICE_ASSISTANT_RUN_START || msg.event_type == api::enums::VOICE_ASSISTANT_STT_START ||
       msg.event_type == api::enums::VOICE_ASSISTANT_STT_VAD_START)) {
    this->orphan_stops_++;
    ESP_LOGW(TAG, "Т101: HA веде сеанс, якого панель не запускала (подія %" PRId32 ") — прошу HA закрити; таких з запуску: %u",
             msg.event_type, (unsigned) this->orphan_stops_);
    this->signal_stop_();
    this->closing_ = true;   // Т111: «кінець» цього чужого сеансу ще прийде — новий запит його дочекається
    this->closing_ms_ = millis();
    return;
  }
  this->progress_ms_ = millis();   // Т99: подія від HA — розмова жива
  // Т111: подія прийнята як подія поточного сеансу
  if (msg.event_type == api::enums::VOICE_ASSISTANT_RUN_END) {
    this->ha_run_open_ = false;
  } else if (msg.event_type != api::enums::VOICE_ASSISTANT_RUN_START && msg.event_type != api::enums::VOICE_ASSISTANT_STT_START &&
             msg.event_type != api::enums::VOICE_ASSISTANT_STT_VAD_START && msg.event_type != api::enums::VOICE_ASSISTANT_WAKE_WORD_START &&
             msg.event_type != api::enums::VOICE_ASSISTANT_WAKE_WORD_END) {
    this->session_progress_ = true;   // мова скінчилась / текст / відповідь / помилка — сеанс пішов далі слухання
  }
  switch (msg.event_type) {
    case api::enums::VOICE_ASSISTANT_RUN_START:
      ESP_LOGD(TAG, "Assist Pipeline running");
#ifdef USE_MEDIA_PLAYER
      this->started_streaming_tts_ = false;
      for (const auto &arg : msg.data) {
        if (arg.name == "url") {
          this->tts_response_url_ = arg.value;
        }
      }
#endif
      this->defer([this]() { this->start_trigger_.trigger(); });
      break;
    case api::enums::VOICE_ASSISTANT_WAKE_WORD_START:
      break;
    case api::enums::VOICE_ASSISTANT_WAKE_WORD_END: {
      ESP_LOGD(TAG, "Wake word detected");
      this->defer([this]() { this->wake_word_detected_trigger_.trigger(); });
      break;
    }
    case api::enums::VOICE_ASSISTANT_STT_START:
      ESP_LOGD(TAG, "STT started");
      this->defer([this]() { this->listening_trigger_.trigger(); });
      break;
    case api::enums::VOICE_ASSISTANT_STT_END: {
      std::string text;
      for (const auto &arg : msg.data) {
        if (arg.name == "text") {
          text = arg.value;
        }
      }
      if (text.empty()) {
        ESP_LOGW(TAG, "No text in STT_END event");
        return;
      } else if (text.length() > 500) {
        {
          size_t n = 497;   // не розрізати літеру (10.11)
          while (n > 0 && (((uint8_t) text[n]) & 0xC0) == 0x80) n--;
          text.resize(n);
        }
        text += "...";
      }
      ESP_LOGD(TAG, "Speech recognised as: \"%s\"", text.c_str());
      this->defer([this, text]() { this->stt_end_trigger_.trigger(text); });
      break;
    }
    case api::enums::VOICE_ASSISTANT_INTENT_START:
      ESP_LOGD(TAG, "Intent started");
      this->defer([this]() { this->intent_start_trigger_.trigger(); });
      break;
    case api::enums::VOICE_ASSISTANT_INTENT_PROGRESS: {
      ESP_LOGD(TAG, "Intent progress");
      std::string tts_url_for_trigger;
#ifdef USE_MEDIA_PLAYER
      if (this->media_player_ != nullptr) {
        for (const auto &arg : msg.data) {
          if (this->stream_tts_ && (arg.name == "tts_start_streaming") && (arg.value == "1") && !this->tts_response_url_.empty()) {
            this->media_player_response_state_ = MediaPlayerResponseState::URL_SENT;

            this->media_player_->make_call().set_media_url(this->tts_response_url_).set_announcement(true).perform();

            this->started_streaming_tts_ = true;
            this->start_playback_timeout_();

            tts_url_for_trigger = this->tts_response_url_;
            this->tts_response_url_.clear();  // Скидаємо URL потоку
            this->set_state_(State::STREAMING_RESPONSE, State::STREAMING_RESPONSE);
          }
        }
      }
#endif
      this->defer([this, tts_url_for_trigger]() { this->intent_progress_trigger_.trigger(tts_url_for_trigger); });
      break;
    }
    case api::enums::VOICE_ASSISTANT_INTENT_END: {
      for (const auto &arg : msg.data) {
        if (arg.name == "conversation_id") {
          this->conversation_id_ = arg.value;
        } else if (arg.name == "continue_conversation") {
          this->continue_conversation_ = (arg.value == "1");
        }
      }
      this->defer([this]() { this->intent_end_trigger_.trigger(); });
      break;
    }
    case api::enums::VOICE_ASSISTANT_TTS_START: {
      std::string text;
      for (const auto &arg : msg.data) {
        if (arg.name == "text") {
          text = arg.value;
        }
      }
      if (text.empty()) {
        ESP_LOGW(TAG, "No text in TTS_START event");
        return;
      }
      if (text.length() > 500) {
        {
          size_t n = 497;   // не розрізати літеру (10.11)
          while (n > 0 && (((uint8_t) text[n]) & 0xC0) == 0x80) n--;
          text.resize(n);
        }
        text += "...";
      }
      ESP_LOGD(TAG, "Response: \"%s\"", text.c_str());
      this->defer([this, text]() {
        this->tts_start_trigger_.trigger(text);
#ifdef USE_SPEAKER
        if (this->speaker_ != nullptr) {
          this->speaker_->start();
        }
#endif
      });
      break;
    }
    case api::enums::VOICE_ASSISTANT_TTS_END: {
      std::string url;
      for (const auto &arg : msg.data) {
        if (arg.name == "url") {
          url = arg.value;
        }
      }
      if (url.empty()) {
        ESP_LOGW(TAG, "No url in TTS_END event");
        return;
      }
      ESP_LOGD(TAG, "Response URL: \"%s\"", url.c_str());
      this->defer([this, url]() {
#ifdef USE_MEDIA_PLAYER
        if ((this->media_player_ != nullptr) && (!this->started_streaming_tts_)) {
          this->media_player_response_state_ = MediaPlayerResponseState::URL_SENT;

          this->media_player_->make_call().set_media_url(url).set_announcement(true).perform();

          this->start_playback_timeout_();
        }
        this->started_streaming_tts_ = false;  // Допомагає позначити, що етап TTS_END досягнуто
#endif
        this->tts_end_trigger_.trigger(url);
      });
      State new_state = this->local_output_ ? State::STREAMING_RESPONSE : State::IDLE;
      if (new_state != this->state_) {
        // Не змінюємо стан без потреби. Етап intent progress міг уже змінити стан на
        // потокове відтворення відповіді.
        this->set_state_(new_state, new_state);
      }
      break;
    }
    case api::enums::VOICE_ASSISTANT_RUN_END: {
      ESP_LOGD(TAG, "Assist Pipeline ended");
      if ((this->state_ == State::START_PIPELINE) || (this->state_ == State::STARTING_PIPELINE) ||
          (this->state_ == State::STREAMING_MICROPHONE)) {
        // Мікрофон працює — зупиняємо його
        this->set_state_(State::STOP_MICROPHONE, State::IDLE);
      } else if ((this->state_ == State::STOP_MICROPHONE) || (this->state_ == State::STOPPING_MICROPHONE)) {
        // Т99 (12.11): сеанс закінчився, поки мікрофон ще вимикається після кінця мови. Тиша: HA відповідає без
        // розпізнавання й без голосу — «кінець сеансу» через 18 мс після «кінця мови» (00:33), в одному пакеті з ним.
        // Раніше тут нічого не робилось: після мікрофона стан ішов у AWAITING_RESPONSE і чекав вічно.
        if (this->desired_state_ == State::AWAITING_RESPONSE) {
          ESP_LOGI(TAG, "сеанс HA закінчився, поки вимикався мікрофон — далі вільний (Т99)");
          this->desired_state_ = State::IDLE;
        }
      } else if (this->state_ == State::AWAITING_RESPONSE) {
        // Події початку TTS не було ("nevermind")
        this->set_state_(State::IDLE, State::IDLE);
      }
      this->defer([this]() { this->end_trigger_.trigger(); });
      break;
    }
    case api::enums::VOICE_ASSISTANT_ERROR: {
      std::string code;
      std::string message;
      for (const auto &arg : msg.data) {
        if (arg.name == "code") {
          code = arg.value;
        } else if (arg.name == "message") {
          message = arg.value;
        }
      }
      if (code == "wake-word-timeout" || code == "wake_word_detection_aborted" || code == "no_wake_word") {
        // Тут стан не змінюємо: це зробить подія "tts-end" або "run-end".
        return;
      } else if (code == "wake-provider-missing" || code == "wake-engine-missing") {
        // Слово-пробудження в Home Assistant не налаштоване чи не готове: зупинка без повторів до нового запуску.
        this->defer([this, code, message]() {
          this->request_stop();
          this->error_trigger_.trigger(code, message);
        });
        return;
      }
      ESP_LOGE(TAG, "Error: %s - %s", code.c_str(), message.c_str());
      if (this->state_ != State::IDLE) {
        this->signal_stop_();
        this->set_state_(State::STOP_MICROPHONE, State::IDLE);
      }
      this->defer([this, code, message]() { this->error_trigger_.trigger(code, message); });
      break;
    }
    case api::enums::VOICE_ASSISTANT_TTS_STREAM_START: {
#ifdef USE_SPEAKER
      if (this->speaker_ != nullptr) {
        this->wait_for_stream_end_ = true;
        ESP_LOGD(TAG, "TTS stream start");
        this->defer([this] { this->tts_stream_start_trigger_.trigger(); });
      }
#endif
      break;
    }
    case api::enums::VOICE_ASSISTANT_TTS_STREAM_END: {
#ifdef USE_SPEAKER
      if (this->speaker_ != nullptr) {
        this->stream_ended_ = true;
        ESP_LOGD(TAG, "TTS stream end");
      }
#endif
      break;
    }
    case api::enums::VOICE_ASSISTANT_STT_VAD_START:
      ESP_LOGD(TAG, "Starting STT by VAD");
      this->defer([this]() { this->stt_vad_start_trigger_.trigger(); });
      break;
    case api::enums::VOICE_ASSISTANT_STT_VAD_END:
      ESP_LOGD(TAG, "STT by VAD end");
      // Т99: запізніла подія розмови, яку вже скинуто/зупинено, — не чекати відповіді в AWAITING_RESPONSE
      if (this->state_ != State::IDLE)
        this->set_state_(State::STOP_MICROPHONE, State::AWAITING_RESPONSE);
      this->defer([this]() { this->stt_vad_end_trigger_.trigger(); });
      break;
    default:
      ESP_LOGD(TAG, "Unhandled event type: %" PRId32, msg.event_type);
      break;
  }
}

void VoiceAssistant::on_audio(const api::VoiceAssistantAudio &msg) {
#ifdef USE_SPEAKER  // Без динаміка ця функція й так ніколи не мала б викликатися
  if ((this->speaker_ != nullptr) && (this->speaker_buffer_ != nullptr)) {
    if (this->speaker_buffer_index_ + msg.data_len <= SPEAKER_BUFFER_SIZE) {
      memcpy(this->speaker_buffer_ + this->speaker_buffer_index_, msg.data, msg.data_len);
      this->speaker_buffer_index_ += msg.data_len;
      this->speaker_buffer_size_ += msg.data_len;
      this->speaker_bytes_received_ += msg.data_len;
      this->write_speaker_();
      ESP_LOGV(TAG, "Received audio: %u bytes from API", msg.data_len);
    } else {
      ESP_LOGE(TAG, "Cannot receive audio, buffer is full");
    }
  }
#endif
}

void VoiceAssistant::on_timer_event(const api::VoiceAssistantTimerEventResponse &msg) {
  // Шукаємо наявний таймер або додаємо новий
  auto it = this->timers_.begin();
  for (; it != this->timers_.end(); ++it) {
    if (it->id == msg.timer_id)
      break;
  }
  if (it == this->timers_.end()) {
    this->timers_.push_back({});
    it = this->timers_.end() - 1;
  }
  it->id = msg.timer_id;
  it->name = msg.name;
  it->total_seconds = msg.total_seconds;
  it->seconds_left = msg.seconds_left;
  it->is_active = msg.is_active;

  char timer_buf[Timer::TO_STR_BUFFER_SIZE];
  ESP_LOGD(TAG,
           "Timer Event\n"
           "  Type: %" PRId32 "\n"
           "  %s",
           msg.event_type, it->to_str(timer_buf));

  switch (msg.event_type) {
    case api::enums::VOICE_ASSISTANT_TIMER_STARTED:
      this->timer_started_trigger_.trigger(*it);
      break;
    case api::enums::VOICE_ASSISTANT_TIMER_UPDATED:
      this->timer_updated_trigger_.trigger(*it);
      break;
    case api::enums::VOICE_ASSISTANT_TIMER_CANCELLED:
      this->timer_cancelled_trigger_.trigger(*it);
      this->timers_.erase(it);
      break;
    case api::enums::VOICE_ASSISTANT_TIMER_FINISHED:
      this->timer_finished_trigger_.trigger(*it);
      this->timers_.erase(it);
      break;
  }

  if (this->timers_.empty()) {
    this->cancel_interval("timer-event");
    this->timer_tick_running_ = false;
  } else if (!this->timer_tick_running_) {
    this->set_interval("timer-event", 1000, [this]() { this->timer_tick_(); });
    this->timer_tick_running_ = true;
  }
}

void VoiceAssistant::timer_tick_() {
  for (auto &timer : this->timers_) {
    if (timer.is_active && timer.seconds_left > 0) {
      timer.seconds_left--;
    }
  }
  this->timer_tick_trigger_.trigger(this->timers_);
}

void VoiceAssistant::on_announce(const api::VoiceAssistantAnnounceRequest &msg) {
#ifdef USE_MEDIA_PLAYER
  if (this->media_player_ != nullptr) {
    this->tts_start_trigger_.trigger(msg.text);

    this->media_player_response_state_ = MediaPlayerResponseState::URL_SENT;
    this->announce_owed_ = true;   // Панель HA (16.11): HA чекає «оголошення закінчено» (див. loop)
    this->announce_owed_ms_ = millis();
    this->announce_quiet_ms_ = 0;

    if (!msg.preannounce_media_id.empty()) {
      this->media_player_->make_call().set_media_url(msg.preannounce_media_id).set_announcement(true).perform();
      // Додавання URL у чергу з порожнім списком відтворення однаково відтворить файл одразу
      this->media_player_->make_call()
          .set_command(media_player::MEDIA_PLAYER_COMMAND_ENQUEUE)
          .set_media_url(msg.media_id)
          .set_announcement(true)
          .perform();
    } else {
      // Панель HA ES3C28P (03.11.2026): з одним конвеєром медіаплеєра (лише announcement_pipeline) поставлене в чергу
      // оголошення лунало менше секунди («оголошення → тиша → оголошення»), а та сама адреса звичайною командою —
      // повністю. Без попереднього дзвінка — звичайна команда.
      this->media_player_->make_call().set_media_url(msg.media_id).set_announcement(true).perform();
    }
    this->continue_conversation_ = msg.start_conversation;

    this->start_playback_timeout_();

    if (this->continuous_) {
      this->set_state_(State::STOP_MICROPHONE, State::STREAMING_RESPONSE);
    } else {
      this->set_state_(State::STREAMING_RESPONSE, State::STREAMING_RESPONSE);
    }

    this->tts_end_trigger_.trigger(msg.media_id);
    this->end_trigger_.trigger();
  }
#endif
}

void VoiceAssistant::on_set_configuration(const std::vector<std::string> &active_wake_words) {
#ifdef USE_MICRO_WAKE_WORD
  if (this->micro_wake_word_) {
    // Спершу вимикаємо всі слова-пробудження
    for (auto &model : this->micro_wake_word_->get_wake_words()) {
      model->disable();
    }

    // Вмикаємо лише активні слова-пробудження
    for (const auto &ww_id : active_wake_words) {
      for (auto &model : this->micro_wake_word_->get_wake_words()) {
        if (model->get_id() == ww_id) {
          model->enable();
          ESP_LOGD(TAG, "Enabled wake word: %s (id=%s)", model->get_wake_word().c_str(), model->get_id().c_str());
        }
      }
    }
  }
#endif
};

const Configuration &VoiceAssistant::get_configuration() {
  this->config_.available_wake_words.clear();
  this->config_.active_wake_words.clear();

#ifdef USE_MICRO_WAKE_WORD
  if (this->micro_wake_word_) {
    this->config_.max_active_wake_words = 1;

    for (auto &model : this->micro_wake_word_->get_wake_words()) {
      if (model->is_enabled()) {
        this->config_.active_wake_words.push_back(model->get_id());
      }

      WakeWord wake_word;
      wake_word.id = model->get_id();
      wake_word.wake_word = model->get_wake_word();
      for (const auto &lang : model->get_trained_languages()) {
        wake_word.trained_languages.push_back(lang);
      }
      this->config_.available_wake_words.push_back(std::move(wake_word));
    }
  } else {
#endif
    // Без microWakeWord
    this->config_.max_active_wake_words = 0;
#ifdef USE_MICRO_WAKE_WORD
  }
#endif

  return this->config_;
};

VoiceAssistant *global_voice_assistant = nullptr;  // NOLINT(cppcoreguidelines-avoid-non-const-global-variables)

}  // namespace esphome::voice_assistant

#endif  // USE_VOICE_ASSISTANT
