#include "speaker_media_player.h"

#ifdef USE_ESP32

#include "esphome/core/log.h"

#include "esphome/components/audio/audio.h"
#include "esphome/components/audio/audio_reader.h"
#ifdef USE_OTA
#include "esphome/components/ota/ota_backend.h"
#endif

namespace esphome::speaker {

// Архітектура:
//  - Медіаплеєр, що обробляє два потоки: один для медіа, другий для оголошень
//    - Кожен потік має окремий компонент динаміка для виведення
//  - Кожен потік обробляє об'єкт ``AudioPipeline`` із двох частин/задач
//    - ``AudioReader`` читає з джерела HTTP або з даних PROGMEM у флеш-пам'яті, заданих під час компіляції
//    - ``AudioDecoder`` декодує аудіофайл. Усі формати обмежено двома каналами й 16 бітами на
//    відлік.
//      Кожен формат вмикається окремо під час компіляції:
//      - FLAC
//      - MP3 (на основі декодера libhelix)
//      - Ogg Opus
//      - WAV
//    - Кожна задача працює, доки не обробить файл або не отримає команду зупинки
//    - Задачі обмінюються повідомленнями через групу подій FreeRTOS (Event Group)
//    - ``AudioPipeline`` створює кільцевий буфер між задачами зчитувача й декодера. Задача декодера виводить звук
//      безпосередньо в компонент динаміка.
//    - Внутрішній стан конвеєрів треба обробляти регулярними викликами ``process_state``.
//  - Загальні команди медіаплеєра надходять у функцію ``control``. Команди додаються до
//    ``media_control_command_queue_`` і обробляються в циклі компонента
//    - Відтворення локального файлу починає ``play_file``, додаючи його до ``media_control_command_queue_``
//    - Запуск потоку ініціалізує відповідний конвеєр або зупиняє його, якщо він уже працює
//    - Команди гучності й вимкнення звуку виконують функції ``mute``, ``unmute``, ``set_volume``.
//      - Команди гучності ігноруються, якщо черга керування медіа заповнена, щоб уникнути падіння за швидкого
//        збільшення/зменшення гучності.
//      - Усі ці функції передають динамікам відповідну інформацію для виконання.
//    - Пауза реалізована в задачі декодера, а також надсилається напряму компоненту динаміка медіа, щоб зменшити
//      затримку.
//  - Головний цикл компонента виконує службову роботу:
//    - Читає чергу керування медіа й одразу її обробляє
//    - Визначає загальний стан медіаплеєра з огляду на стан кожного конвеєра
//      - найвищий пріоритет має відтворення оголошень
//    - Обробляє списки відтворення й повтор, запускаючи потрібний файл, коли попередній закінчився
//  - Журнал пише лише задача головного циклу, щоб зменшити витрати пам'яті на стеки задач.

static const uint32_t MEDIA_CONTROLS_QUEUE_LENGTH = 20;

// Панель HA (16.11.2026, Т158): 3 — вище за задачу екрана (2) на тому самому ядрі 0: звук не чекає на кадр
static const UBaseType_t MEDIA_PIPELINE_TASK_PRIORITY = 3;
static const UBaseType_t ANNOUNCEMENT_PIPELINE_TASK_PRIORITY = 3;

static const char *const TAG = "speaker_media_player";

void SpeakerMediaPlayer::setup() {
#ifdef USE_SPEAKER_MEDIA_PLAYER_ON_OFF
  state = media_player::MEDIA_PLAYER_STATE_OFF;
#else
  state = media_player::MEDIA_PLAYER_STATE_IDLE;
#endif

  this->media_control_command_queue_ = xQueueCreate(MEDIA_CONTROLS_QUEUE_LENGTH, sizeof(MediaCallCommand));

  this->pref_ = this->make_entity_preference<VolumeRestoreState>();

  VolumeRestoreState volume_restore_state;
  if (this->pref_.load(&volume_restore_state)) {
    this->set_volume_(volume_restore_state.volume);
    this->set_mute_state_(volume_restore_state.is_muted);
  } else {
    this->set_volume_(this->volume_initial_);
    this->set_mute_state_(false);
  }

#ifdef USE_OTA_STATE_LISTENER
  ota::get_global_ota_callback()->add_global_state_listener(this);
#endif

  this->announcement_pipeline_ =
      make_unique<AudioPipeline>(this->announcement_speaker_, this->buffer_size_, this->task_stack_in_psram_, "ann",
                                 ANNOUNCEMENT_PIPELINE_TASK_PRIORITY);

  if (this->announcement_pipeline_ == nullptr) {
    ESP_LOGE(TAG, "Failed to create announcement pipeline");
    this->mark_failed();
  }

  if (!this->single_pipeline_()) {
    this->media_pipeline_ = make_unique<AudioPipeline>(this->media_speaker_, this->buffer_size_,
                                                       this->task_stack_in_psram_, "med", MEDIA_PIPELINE_TASK_PRIORITY);

    if (this->media_pipeline_ == nullptr) {
      ESP_LOGE(TAG, "Failed to create media pipeline");
      this->mark_failed();
    }
  }

  ESP_LOGI(TAG, "Set up speaker media player");
}

bool SpeakerMediaPlayer::last_stream_finite() const {
  return audio::audio_last_content_length.load(std::memory_order_relaxed) > 0;
}

// Т105: новий потік у конвеєрі оголошень — запам'ятати адресу й номер запуску, сказати прошивці (гучність радіо)
void SpeakerMediaPlayer::note_start_(const std::string &url) {
  this->current_url_ = url;
  this->play_seq_++;
  if (this->start_cb_) this->start_cb_(url);
}

void SpeakerMediaPlayer::set_playlist_delay_ms(AudioPipelineType pipeline_type, uint32_t delay_ms) {
  switch (pipeline_type) {
    case AudioPipelineType::ANNOUNCEMENT:
      this->announcement_playlist_delay_ms_ = delay_ms;
      break;
    case AudioPipelineType::MEDIA:
      this->media_playlist_delay_ms_ = delay_ms;
      break;
  }
}

void SpeakerMediaPlayer::stop_and_unpause_media_() {
  this->media_pipeline_->stop();
  this->unpause_media_remaining_ = 3;
  this->set_interval("unpause_med", 50, [this]() {
    if (this->media_pipeline_state_ == AudioPipelineState::STOPPED) {
      this->cancel_interval("unpause_med");
      this->media_pipeline_->set_pause_state(false);
      this->is_paused_ = false;
    } else if (--this->unpause_media_remaining_ == 0) {
      this->cancel_interval("unpause_med");
    }
  });
}

void SpeakerMediaPlayer::watch_media_commands_() {
  if (!this->is_ready()) {
    return;
  }

  MediaCallCommand media_command;

  if (xQueueReceive(this->media_control_command_queue_, &media_command, 0) == pdTRUE) {
    bool enqueue = media_command.enqueue.has_value() && media_command.enqueue.value();

    if (media_command.url.has_value() || media_command.file.has_value()) {
#ifdef USE_SPEAKER_MEDIA_PLAYER_ON_OFF
      if (this->state == media_player::MEDIA_PLAYER_STATE_OFF) {
        this->state = media_player::MEDIA_PLAYER_STATE_ON;
        publish_state();
      }
#endif
      PlaylistItem playlist_item;
      if (media_command.url.has_value()) {
        playlist_item.url = *media_command.url.value();
        delete media_command.url.value();
      }
      if (media_command.file.has_value()) {
        playlist_item.file = media_command.file;
      }

      if (this->single_pipeline_() || (media_command.announce.has_value() && media_command.announce.value())) {
        if (!enqueue) {
          // Наступний завантажений елемент не має почати грати: очищаємо чергу, запускаємо файл і знімаємо паузу
          this->cancel_timeout("next_ann");
          this->announcement_playlist_.clear();
          this->announcement_item_failed_ = false;
          if (media_command.file.has_value()) {
            this->note_start_("");
            this->announcement_pipeline_->start_file(playlist_item.file.value());
          } else if (media_command.url.has_value()) {
            this->note_start_(playlist_item.url.value());
            this->announcement_pipeline_->start_url(playlist_item.url.value());
          }
          this->announcement_pipeline_->set_pause_state(false);
        }
        this->announcement_playlist_.push_back(playlist_item);
      } else {
        if (!enqueue) {
          // Наступний завантажений елемент не має почати грати: очищаємо чергу, запускаємо файл і знімаємо паузу
          this->cancel_timeout("next_media");
          this->media_playlist_.clear();
          this->media_item_failed_ = false;
          if (this->is_paused_) {
            // Якщо на паузі — зупиняємо медіаконвеєр і знімаємо паузу, коли переконаємося, що він зупинився. Так не
            // програється короткий шматок призупиненого файлу перед початком нового.
            this->stop_and_unpause_media_();
          } else {
            // Не на паузі — просто одразу запускаємо файл
            if (media_command.file.has_value()) {
              this->media_pipeline_->start_file(playlist_item.file.value());
            } else if (media_command.url.has_value()) {
              this->media_pipeline_->start_url(playlist_item.url.value());
            }
            this->media_pipeline_->set_pause_state(false);
            this->is_paused_ = false;
          }
        }
        this->media_playlist_.push_back(playlist_item);
      }

      return;  // Далі нову команду відтворення файлу не обробляємо
    }

    if (media_command.volume.has_value()) {
      this->set_volume_(media_command.volume.value());
      this->publish_state();
    }

    if (media_command.command.has_value()) {
      switch (media_command.command.value()) {
        case media_player::MEDIA_PLAYER_COMMAND_PLAY:
#ifdef USE_SPEAKER_MEDIA_PLAYER_ON_OFF
          if (this->state == media_player::MEDIA_PLAYER_STATE_OFF) {
            this->state = media_player::MEDIA_PLAYER_STATE_ON;
            publish_state();
          }
#endif
          if ((this->media_pipeline_ != nullptr) && (this->is_paused_)) {
            this->media_pipeline_->set_pause_state(false);
          }
          this->is_paused_ = false;
          break;
        case media_player::MEDIA_PLAYER_COMMAND_PAUSE:
          if ((this->media_pipeline_ != nullptr) && (!this->is_paused_)) {
            this->media_pipeline_->set_pause_state(true);
          }
          this->is_paused_ = true;
          break;
#ifdef USE_SPEAKER_MEDIA_PLAYER_ON_OFF
        case media_player::MEDIA_PLAYER_COMMAND_TURN_ON:
          if (this->state == media_player::MEDIA_PLAYER_STATE_OFF) {
            this->state = media_player::MEDIA_PLAYER_STATE_ON;
            this->publish_state();
          }
          break;
        case media_player::MEDIA_PLAYER_COMMAND_TURN_OFF:
          this->is_turn_off_ = true;
          [[fallthrough]];
#endif
        case media_player::MEDIA_PLAYER_COMMAND_STOP:
          if (this->stop_cb_) this->stop_cb_();   // Т105: радіо — «зупинив користувач», а не обрив потоку
          // Конвеєри зупиняються не одразу після команди зупинки, тож перед зняттям паузи переконуємося в зупинці.
          // Так після команди зупинки в стані паузи не програється чутний короткий шматок.
#ifdef USE_SPEAKER_MEDIA_PLAYER_ON_OFF
          if (this->single_pipeline_() || (media_command.announce.has_value() && media_command.announce.value()) ||
              (this->is_turn_off_ && this->announcement_pipeline_state_ != AudioPipelineState::STOPPED)) {
#else
          if (this->single_pipeline_() || (media_command.announce.has_value() && media_command.announce.value())) {
#endif
            if (this->announcement_pipeline_ != nullptr) {
              this->cancel_timeout("next_ann");
              this->announcement_playlist_.clear();
              this->announcement_item_failed_ = false;
              this->announcement_pipeline_->stop();
              this->unpause_announcement_remaining_ = 3;
              this->set_interval("unpause_ann", 50, [this]() {
                if (this->announcement_pipeline_state_ == AudioPipelineState::STOPPED) {
                  this->cancel_interval("unpause_ann");
                  this->announcement_pipeline_->set_pause_state(false);
                } else if (--this->unpause_announcement_remaining_ == 0) {
                  this->cancel_interval("unpause_ann");
                }
              });
            }
          } else {
            if (this->media_pipeline_ != nullptr) {
              this->cancel_timeout("next_media");
              this->media_playlist_.clear();
              this->media_item_failed_ = false;
              this->stop_and_unpause_media_();
            }
          }

          break;
        case media_player::MEDIA_PLAYER_COMMAND_TOGGLE:
          if (this->media_pipeline_ != nullptr) {
            if (this->is_paused_) {
              this->media_pipeline_->set_pause_state(false);
              this->is_paused_ = false;
            } else {
              this->media_pipeline_->set_pause_state(true);
              this->is_paused_ = true;
            }
          }
          break;
        case media_player::MEDIA_PLAYER_COMMAND_MUTE: {
          this->set_mute_state_(true);

          this->publish_state();
          break;
        }
        case media_player::MEDIA_PLAYER_COMMAND_UNMUTE:
          this->set_mute_state_(false);
          this->publish_state();
          break;
        case media_player::MEDIA_PLAYER_COMMAND_VOLUME_UP:
          this->set_volume_(std::min(1.0f, this->volume + this->volume_increment_));
          this->publish_state();
          break;
        case media_player::MEDIA_PLAYER_COMMAND_VOLUME_DOWN:
          this->set_volume_(std::max(0.0f, this->volume - this->volume_increment_));
          this->publish_state();
          break;
        case media_player::MEDIA_PLAYER_COMMAND_REPEAT_ONE:
          if (this->single_pipeline_() || (media_command.announce.has_value() && media_command.announce.value())) {
            this->announcement_repeat_one_ = true;
          } else {
            this->media_repeat_one_ = true;
          }
          break;
        case media_player::MEDIA_PLAYER_COMMAND_REPEAT_OFF:
          if (this->single_pipeline_() || (media_command.announce.has_value() && media_command.announce.value())) {
            this->announcement_repeat_one_ = false;
          } else {
            this->media_repeat_one_ = false;
          }
          break;
        case media_player::MEDIA_PLAYER_COMMAND_CLEAR_PLAYLIST:
          if (this->single_pipeline_() || (media_command.announce.has_value() && media_command.announce.value())) {
            if (this->announcement_playlist_.empty()) {
              this->announcement_playlist_.resize(1);
            }
          } else {
            if (this->media_playlist_.empty()) {
              this->media_playlist_.resize(1);
            }
          }
          break;
        default:
          break;
      }
    }
  }
}

#ifdef USE_OTA_STATE_LISTENER
void SpeakerMediaPlayer::on_ota_global_state(ota::OTAState state, float progress, uint8_t error,
                                             ota::OTAComponent *comp) {
  if (state == ota::OTA_STARTED) {
    if (this->media_pipeline_ != nullptr) {
      this->media_pipeline_->suspend_tasks();
    }
    if (this->announcement_pipeline_ != nullptr) {
      this->announcement_pipeline_->suspend_tasks();
    }
  } else if (state == ota::OTA_ERROR) {
    if (this->media_pipeline_ != nullptr) {
      this->media_pipeline_->resume_tasks();
    }
    if (this->announcement_pipeline_ != nullptr) {
      this->announcement_pipeline_->resume_tasks();
    }
  }
}
#endif

void SpeakerMediaPlayer::loop() {
  this->watch_media_commands_();

  // Визначаємо стан медіаплеєра
  media_player::MediaPlayerState old_state = this->state;

  AudioPipelineState old_media_pipeline_state = this->media_pipeline_state_;
  if (this->media_pipeline_ != nullptr) {
    this->media_pipeline_state_ = this->media_pipeline_->process_state();
  }

  if (this->media_pipeline_state_ == AudioPipelineState::ERROR_READING) {
    ESP_LOGE(TAG, "The media pipeline's file reader encountered an error.");
    this->media_item_failed_ = true;
  } else if (this->media_pipeline_state_ == AudioPipelineState::ERROR_DECODING) {
    ESP_LOGE(TAG, "The media pipeline's audio decoder encountered an error.");
    this->media_item_failed_ = true;
  }

  AudioPipelineState old_announcement_pipeline_state = this->announcement_pipeline_state_;
  if (this->announcement_pipeline_ != nullptr) {
    this->announcement_pipeline_state_ = this->announcement_pipeline_->process_state();
  }

  if (this->announcement_pipeline_state_ == AudioPipelineState::ERROR_READING) {
    ESP_LOGE(TAG, "The announcement pipeline's file reader encountered an error.");
    this->announcement_item_failed_ = true;
  } else if (this->announcement_pipeline_state_ == AudioPipelineState::ERROR_DECODING) {
    ESP_LOGE(TAG, "The announcement pipeline's audio decoder encountered an error.");
    this->announcement_item_failed_ = true;
  }

  if (this->announcement_pipeline_state_ != AudioPipelineState::STOPPED) {
    this->state = media_player::MEDIA_PLAYER_STATE_ANNOUNCING;
  } else {
    if (!this->announcement_playlist_.empty()) {
      uint32_t timeout_ms = 0;
      if (this->announcement_item_failed_) {
        // Відкидаємо невдалий елемент навіть з увімкненим повтором; інакше його перезапустять, щойно конвеєр
        // зупиниться, а після помилки це зазвичай відбувається в наступному циклі
        this->announcement_item_failed_ = false;
        this->announcement_playlist_.pop_front();
      } else if (old_announcement_pipeline_state == AudioPipelineState::PLAYING) {
        // Поточний файл оголошення завершено
        if (!this->announcement_repeat_one_) {
          //  Якщо повтор вимкнено, знімаємо елемент зі списку відтворення
          this->announcement_playlist_.pop_front();
        }
        // Затримуємо старт відтворення, лише якщо переходимо до наступного елемента списку чи повторюємо поточний
        timeout_ms = this->announcement_playlist_delay_ms_;
      }

      if (!this->announcement_playlist_.empty()) {
        // Запускаємо наступний файл оголошення
        PlaylistItem playlist_item = this->announcement_playlist_.front();
        if (playlist_item.url.has_value()) {
          this->note_start_(playlist_item.url.value());
          this->announcement_pipeline_->start_url(playlist_item.url.value());
        } else if (playlist_item.file.has_value()) {
          this->note_start_("");
          this->announcement_pipeline_->start_file(playlist_item.file.value());
        }

        if (timeout_ms > 0) {
          // Внутрішньо ставимо конвеєр на паузу, щоб витримати затримку між елементами
          this->announcement_pipeline_->set_pause_state(true);
          // Після затримки між елементами списку внутрішньо знімаємо конвеєр з паузи. Оголошення не залежать від
          // стану паузи медіаплеєра.
          this->set_timeout("next_ann", timeout_ms, [this]() { this->announcement_pipeline_->set_pause_state(false); });
        }
      }
    } else {
      // Повторювати більше нічого
      this->announcement_item_failed_ = false;
      if (this->is_paused_) {
#ifdef USE_SPEAKER_MEDIA_PLAYER_ON_OFF
        if (this->state != media_player::MEDIA_PLAYER_STATE_OFF) {
          this->state = media_player::MEDIA_PLAYER_STATE_PAUSED;
        }
#else
        this->state = media_player::MEDIA_PLAYER_STATE_PAUSED;
#endif
      } else if (this->media_pipeline_state_ == AudioPipelineState::PLAYING) {
        this->state = media_player::MEDIA_PLAYER_STATE_PLAYING;
      } else if (this->media_pipeline_state_ == AudioPipelineState::STOPPED) {
        if (!media_playlist_.empty()) {
          uint32_t timeout_ms = 0;
          if (this->media_item_failed_) {
            // Відкидаємо невдалий елемент навіть з увімкненим повтором; інакше його перезапустять, щойно конвеєр
            // зупиниться. Прапорець охоплює й помилку, що сталася під час відтворення оголошення.
            this->media_item_failed_ = false;
            this->media_playlist_.pop_front();
          } else if (old_media_pipeline_state == AudioPipelineState::PLAYING) {
            // Поточний медіафайл завершено
            if (!this->media_repeat_one_) {
              // Якщо повтор вимкнено, знімаємо елемент зі списку відтворення
              this->media_playlist_.pop_front();
            }
            // Затримуємо старт відтворення, лише якщо переходимо до наступного елемента списку чи повторюємо поточний
            timeout_ms = this->media_playlist_delay_ms_;
          }
          if (!this->media_playlist_.empty()) {
            PlaylistItem playlist_item = this->media_playlist_.front();
            if (playlist_item.url.has_value()) {
              this->media_pipeline_->start_url(playlist_item.url.value());
            } else if (playlist_item.file.has_value()) {
              this->media_pipeline_->start_file(playlist_item.file.value());
            }

            if (timeout_ms > 0) {
              // Внутрішньо ставимо конвеєр на паузу, щоб витримати затримку між елементами
              this->media_pipeline_->set_pause_state(true);
              // Після затримки між елементами списку внутрішньо знімаємо конвеєр з паузи, якщо медіаплеєр не
              // на паузі.
              this->set_timeout("next_media", timeout_ms,
                                [this]() { this->media_pipeline_->set_pause_state(this->is_paused_); });
            }
          }
        } else {
          // Повторювати більше нічого
          this->media_item_failed_ = false;
#ifdef USE_SPEAKER_MEDIA_PLAYER_ON_OFF
          if (this->state != media_player::MEDIA_PLAYER_STATE_OFF) {
            this->state = media_player::MEDIA_PLAYER_STATE_IDLE;
          }
#else
          this->state = media_player::MEDIA_PLAYER_STATE_IDLE;
#endif
        }
      }
    }
  }

  if (this->state != old_state) {
    this->publish_state();
    ESP_LOGD(TAG, "State changed to %s", media_player::media_player_state_to_string(this->state));
  }
#ifdef USE_SPEAKER_MEDIA_PLAYER_ON_OFF
  if (this->is_turn_off_ && (this->state == media_player::MEDIA_PLAYER_STATE_PAUSED ||
                             this->state == media_player::MEDIA_PLAYER_STATE_IDLE)) {
    this->is_turn_off_ = false;
    if (this->state == media_player::MEDIA_PLAYER_STATE_PAUSED) {
      this->state = media_player::MEDIA_PLAYER_STATE_IDLE;
      this->publish_state();
      ESP_LOGD(TAG, "State changed to %s", media_player::media_player_state_to_string(this->state));
    }
    this->state = media_player::MEDIA_PLAYER_STATE_OFF;
    this->publish_state();
    ESP_LOGD(TAG, "State changed to %s", media_player::media_player_state_to_string(this->state));
  }
#endif
}

void SpeakerMediaPlayer::play_file(const audio::AudioFile *media_file, bool announcement, bool enqueue) {
  if (!this->is_ready()) {
    // Ігноруємо всі команди, надіслані до налаштування медіаплеєра
    return;
  }

  MediaCallCommand media_command;

  media_command.file = media_file;
  if (this->single_pipeline_() || announcement) {
    media_command.announce = true;
  } else {
    media_command.announce = false;
  }
  media_command.enqueue = enqueue;
  xQueueSend(this->media_control_command_queue_, &media_command, portMAX_DELAY);
}

void SpeakerMediaPlayer::control(const media_player::MediaPlayerCall &call) {
  if (!this->is_ready()) {
    // Ігноруємо всі команди, надіслані до налаштування медіаплеєра
    return;
  }

  MediaCallCommand media_command;

  auto ann = call.get_announcement();
  if (this->single_pipeline_() || (ann.has_value() && *ann)) {
    media_command.announce = true;
  } else {
    media_command.announce = false;
  }

  const auto &media_url = call.get_media_url();
  if (media_url.has_value()) {
    // Т105: не оголошення (HA: медіабраузер, «відтворити» на картці плеєра) — у режим радіо, якщо прошивка бере
    if (!(ann.has_value() && *ann) && this->media_cb_ && this->media_cb_(*media_url)) {
      return;
    }
    media_command.url =
        new std::string(*media_url);  // Після отримання media_command із черги треба видалити вручну

    auto cmd = call.get_command();
    if (cmd.has_value()) {
      if (*cmd == media_player::MEDIA_PLAYER_COMMAND_ENQUEUE) {
        media_command.enqueue = true;
      }
    }

    xQueueSend(this->media_control_command_queue_, &media_command, portMAX_DELAY);
    return;
  }

  auto vol = call.get_volume();
  if (vol.has_value()) {
    media_command.volume = vol;
    // Чекаємо на місце в черзі 0 тіків: зміни гучності не такі вже й важливі!
    xQueueSend(this->media_control_command_queue_, &media_command, 0);
    return;
  }

  auto cmd = call.get_command();
  if (cmd.has_value()) {
    media_command.command = cmd;
    TickType_t ticks_to_wait = portMAX_DELAY;
    if ((*cmd == media_player::MEDIA_PLAYER_COMMAND_VOLUME_UP) ||
        (*cmd == media_player::MEDIA_PLAYER_COMMAND_VOLUME_DOWN)) {
      ticks_to_wait = 0;  // Чекаємо на місце в черзі 0 тіків: зміни гучності не такі вже й важливі!
    }
    xQueueSend(this->media_control_command_queue_, &media_command, ticks_to_wait);
    return;
  }
}

media_player::MediaPlayerTraits SpeakerMediaPlayer::get_traits() {
  auto traits = media_player::MediaPlayerTraits();
  if (!this->single_pipeline_()) {
    traits.set_supports_pause(true);
  }
#ifdef USE_SPEAKER_MEDIA_PLAYER_ON_OFF
  traits.set_supports_turn_off_on(true);
#endif

  if (this->announcement_format_.has_value()) {
    traits.get_supported_formats().push_back(this->announcement_format_.value());
  }
  if (this->media_format_.has_value()) {
    traits.get_supported_formats().push_back(this->media_format_.value());
  } else if (this->single_pipeline_() && this->announcement_format_.has_value()) {
    // Визначено лише один конвеєр, тож для типового призначення беремо формат оголошень (якщо його задано)
    media_player::MediaPlayerSupportedFormat media_format = this->announcement_format_.value();
    media_format.purpose = media_player::MediaPlayerFormatPurpose::PURPOSE_DEFAULT;
    traits.get_supported_formats().push_back(media_format);
  }

  return traits;
};

void SpeakerMediaPlayer::save_volume_restore_state_() {
  VolumeRestoreState volume_restore_state;
  volume_restore_state.volume = this->volume;
  volume_restore_state.is_muted = this->is_muted_;
  this->pref_.save(&volume_restore_state);
}

void SpeakerMediaPlayer::set_mute_state_(bool mute_state) {
  if (this->media_speaker_ != nullptr) {
    this->media_speaker_->set_mute_state(mute_state);
  }
  if (this->announcement_speaker_ != nullptr) {
    this->announcement_speaker_->set_mute_state(mute_state);
  }

  bool old_mute_state = this->is_muted_;
  this->is_muted_ = mute_state;

  this->save_volume_restore_state_();

  if (old_mute_state != mute_state) {
    if (mute_state) {
      this->defer([this]() { this->mute_trigger_.trigger(); });
    } else {
      this->defer([this]() { this->unmute_trigger_.trigger(); });
    }
  }
}

void SpeakerMediaPlayer::set_volume_(float volume, bool publish) {
  // Перераховуємо гучність у налаштовані межі. Фактично нульову гучність передаємо як нуль, щоб динамік її
  // заглушив, інакше volume_min зробив би її чутною.
  float bounded_volume = (volume < SILENT_VOLUME_THRESHOLD)
                             ? 0.0f
                             : remap<float, float>(volume, 0.0f, 1.0f, this->volume_min_, this->volume_max_);

  if (this->media_speaker_ != nullptr) {
    this->media_speaker_->set_volume(bounded_volume);
  }

  if (this->announcement_speaker_ != nullptr) {
    this->announcement_speaker_->set_volume(bounded_volume);
  }

  if (publish) {
    this->volume = volume;
    this->save_volume_restore_state_();
  }

  this->defer([this, volume]() { this->volume_trigger_.trigger(volume); });
}

}  // namespace esphome::speaker

#endif
