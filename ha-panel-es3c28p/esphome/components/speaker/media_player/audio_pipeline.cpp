#include "audio_pipeline.h"

#ifdef USE_ESP32

#include "esphome/core/defines.h"
#include "esphome/core/hal.h"
#include "esphome/core/helpers.h"
#include "esphome/core/log.h"

namespace esphome::speaker {

static const uint32_t INITIAL_BUFFER_MS = 1000;  // Починати відтворення, коли буферизовано таку тривалість файлу

static const uint32_t READ_TASK_STACK_SIZE = 5 * 1024;
// Декодування Opus потребує більше стека, ніж інші кодеки
#ifdef USE_AUDIO_OPUS_SUPPORT
static const uint32_t DECODE_TASK_STACK_SIZE = 5 * 1024;
#else
static const uint32_t DECODE_TASK_STACK_SIZE = 3 * 1024;
#endif

static const uint32_t INFO_ERROR_QUEUE_COUNT = 5;

static const char *const TAG = "speaker_media_player.pipeline";

enum EventGroupBits : uint32_t {
  // Біти MESSAGE_* встановлюють лише відповідні задачі

  // Зупиняє всю роботу елементів конвеєра; скидає process_state(), встановлює stop() або кожна задача
  PIPELINE_COMMAND_STOP = (1 << 0),

  // Читати звук із джерела HTTP; скидає задача зчитувача, встановлює start_url
  READER_COMMAND_INIT_HTTP = (1 << 4),
  // Читати звук з аудіофайлу у флеш-пам'яті; скидає задача зчитувача, встановлює start_file
  READER_COMMAND_INIT_FILE = (1 << 5),

  // Тип аудіофайлу прочитано й перевірено, що він підтримується; скидає задача декодера
  READER_MESSAGE_LOADED_MEDIA_TYPE = (1 << 6),
  // Зчитувач завершив роботу (через збій або просто кінець потоку); скидає задача зчитувача
  READER_MESSAGE_FINISHED = (1 << 7),
  // Помилка читання файлу; скидає process_state()
  READER_MESSAGE_ERROR = (1 << 8),

  // Декодер завершив роботу (через збій або кінець потоку); скидає задача декодера
  DECODER_MESSAGE_FINISHED = (1 << 12),
  // Помилка декодування файлу; скидає process_state(), встановлює задача декодера
  DECODER_MESSAGE_ERROR = (1 << 13),
};

AudioPipeline::AudioPipeline(speaker::Speaker *speaker, size_t buffer_size, bool task_stack_in_psram,
                             std::string base_name, UBaseType_t priority)
    : base_name_(std::move(base_name)),
      priority_(priority),
      task_stack_in_psram_(task_stack_in_psram),
      speaker_(speaker),
      buffer_size_(buffer_size) {
  this->allocate_communications_();
  this->transfer_buffer_size_ = std::min(buffer_size_ / 4, DEFAULT_TRANSFER_BUFFER_SIZE);
}

void AudioPipeline::start_url(const std::string &uri) {
  if (this->is_playing_) {
    xEventGroupSetBits(this->event_group_, PIPELINE_COMMAND_STOP);
  }
  this->current_uri_ = uri;
  this->pending_url_ = true;
}

void AudioPipeline::start_file(const audio::AudioFile *audio_file) {
  if (this->is_playing_) {
    xEventGroupSetBits(this->event_group_, PIPELINE_COMMAND_STOP);
  }
  this->current_audio_file_ = audio_file;
  this->pending_file_ = true;
}

esp_err_t AudioPipeline::stop() {
  xEventGroupSetBits(this->event_group_, EventGroupBits::PIPELINE_COMMAND_STOP);

  return ESP_OK;
}
void AudioPipeline::set_pause_state(bool pause_state) {
  this->speaker_->set_pause_state(pause_state);

  this->pause_state_ = pause_state;
}

void AudioPipeline::suspend_tasks() {
  if (this->read_task_.is_created()) {
    vTaskSuspend(this->read_task_.get_handle());
  }
  if (this->decode_task_.is_created()) {
    vTaskSuspend(this->decode_task_.get_handle());
  }
}

void AudioPipeline::resume_tasks() {
  if (this->read_task_.is_created()) {
    vTaskResume(this->read_task_.get_handle());
  }
  if (this->decode_task_.is_created()) {
    vTaskResume(this->decode_task_.get_handle());
  }
}

AudioPipelineState AudioPipeline::process_state() {
  /*
   * Записуємо в журнал елементи з черги інформації та помилок
   */
  InfoErrorEvent event;
  if (this->info_error_queue_ != nullptr) {
    while (xQueueReceive(this->info_error_queue_, &event, 0)) {
      switch (event.source) {
        case InfoErrorSource::READER:
          if (event.err.has_value()) {
            ESP_LOGE(TAG, "Media reader encountered an error: %s", esp_err_to_name(event.err.value()));
          } else if (event.file_type.has_value()) {
            ESP_LOGD(TAG, "Reading %s file type", audio_file_type_to_string(event.file_type.value()));
          }

          break;
        case InfoErrorSource::DECODER:
          if (event.err.has_value()) {
            ESP_LOGE(TAG, "Decoder encountered an error: %s", esp_err_to_name(event.err.value()));
          }

          if (event.audio_stream_info.has_value()) {
            // панель HA: рівень INFO (раз на потік; зміна формату посеред потоку — ще раз) — видно в журналі без налагодження
            ESP_LOGI(TAG, "Decoded audio has %d channels, %" PRId32 " Hz sample rate, and %d bits per sample",
                     event.audio_stream_info.value().get_channels(), event.audio_stream_info.value().get_sample_rate(),
                     event.audio_stream_info.value().get_bits_per_sample());
          }

          if (event.decoding_err.has_value()) {
            switch (event.decoding_err.value()) {
              case DecodingError::FAILED_HEADER:
                ESP_LOGE(TAG, "Failed to parse the file's header.");
                break;
              case DecodingError::INCOMPATIBLE_BITS_PER_SAMPLE:
                ESP_LOGE(TAG, "Incompatible bits per sample. Only 16 bits per sample is supported");
                break;
              case DecodingError::INCOMPATIBLE_CHANNELS:
                ESP_LOGE(TAG, "Incompatible number of channels. Only 1 or 2 channel audio is supported.");
                break;
            }
          }
          break;
      }
    }
  }

  /*
   * Визначаємо поточний стан за бітами групи подій і станом задач
   */

  EventBits_t event_bits = xEventGroupGetBits(this->event_group_);

  if (this->pending_url_ || this->pending_file_) {
    // Є відкладена команда ініціалізації
    if (!(event_bits & EventGroupBits::PIPELINE_COMMAND_STOP)) {
      // Запускаємо, лише якщо немає відкладеної команди зупинки
      if (!this->read_task_.is_created() || !this->decode_task_.is_created()) {
        // Принаймні одна задача не працює
        this->start_tasks_();
      }

      // Панель HA ES3C28P (14.11.2026, Т105): новий потік перебив старий (start_url/start_file під час відтворення). Старий
      // зупинено командою «стоп», але динамік про це не дізнавався: speaker_->stop() нижче виконується лише тоді, коли нового
      // потоку немає. Наслідки: залишок старого звуку дограв із буфера; позначка hard_stop_ лишалась і обривала вже КІНЕЦЬ
      // нового потоку (stop() замість finish() — до 1 с хвоста оголошення); а «тиша одразу» динаміка (hush) не знімалась, і
      // початок оголошення поверх радіо пропадав. Тепер динамік зупиняється й тут — до запуску нового потоку.
      if (this->hard_stop_) {
        this->speaker_->stop();
        this->hard_stop_ = false;
      }

      if (this->pending_url_) {
        xEventGroupSetBits(this->event_group_, EventGroupBits::READER_COMMAND_INIT_HTTP);
        this->playback_ms_ = 0;
        this->pending_url_ = false;
      } else if (this->pending_file_) {
        xEventGroupSetBits(this->event_group_, EventGroupBits::READER_COMMAND_INIT_FILE);
        this->playback_ms_ = 0;
        this->pending_file_ = false;
      }

      this->is_playing_ = true;
      return AudioPipelineState::PLAYING;
    }
  }

  if ((event_bits & EventGroupBits::READER_MESSAGE_ERROR)) {
    xEventGroupClearBits(this->event_group_, EventGroupBits::READER_MESSAGE_ERROR);
    return AudioPipelineState::ERROR_READING;
  }

  if ((event_bits & EventGroupBits::DECODER_MESSAGE_ERROR)) {
    xEventGroupClearBits(this->event_group_, EventGroupBits::DECODER_MESSAGE_ERROR);
    return AudioPipelineState::ERROR_DECODING;
  }

  if ((event_bits & EventGroupBits::READER_MESSAGE_FINISHED) &&
      (!(event_bits & EventGroupBits::READER_MESSAGE_LOADED_MEDIA_TYPE) &&
       (event_bits & EventGroupBits::DECODER_MESSAGE_FINISHED))) {
    // Задачі завершилися, і між зчитувачем і декодером медіа немає

    if (event_bits & EventGroupBits::PIPELINE_COMMAND_STOP) {
      // Команду зупинки повністю оброблено, тож скидаємо біт команди
      xEventGroupClearBits(this->event_group_, EventGroupBits::PIPELINE_COMMAND_STOP);
      this->hard_stop_ = true;
    }

    if (!this->is_playing_) {
      // Задачі стоять уже два виклики ``process_state`` поспіль, тож видаляємо їх
      if (this->read_task_.is_created() || this->decode_task_.is_created()) {
        // Щоразу пробуємо обидві; задачу, що ще виконується на іншому ядрі, звільнить один із наступних викликів,
        // а звільнення вже звільненої задачі вдається, нічого не роблячи
        bool read_task_freed = this->read_task_.deallocate();
        bool decode_task_freed = this->decode_task_.deallocate();
        if (!read_task_freed || !decode_task_freed) {
          // Задача ще виконується на іншому ядрі, тож лишаємо конвеєр у поточному стані й пробуємо
          // знову під час наступного виклику
          return AudioPipelineState::PLAYING;
        }
        if (this->hard_stop_) {
          // Надіслано команду зупинки, тож негайно завершуємо відтворення
          this->speaker_->stop();
          this->hard_stop_ = false;
        } else {
          // Увесь звук декодовано, тож даємо динаміку дограти перед зупинкою
          this->speaker_->finish();
        }
      }
    }
    this->is_playing_ = false;
    if (!this->speaker_->is_running()) {
      return AudioPipelineState::STOPPED;
    } else {
      this->is_finishing_ = true;
    }
  }

  if (this->pause_state_) {
    return AudioPipelineState::PAUSED;
  }

  if (this->is_finishing_) {
    if (!this->speaker_->is_running()) {
      this->is_finishing_ = false;
    } else {
      return AudioPipelineState::PLAYING;
    }
  }

  if (!this->read_task_.is_created() && !this->decode_task_.is_created()) {
    // Жодна задача не працює, тож конвеєр зупинено.
    xEventGroupClearBits(this->event_group_, EventGroupBits::PIPELINE_COMMAND_STOP);
    return AudioPipelineState::STOPPED;
  }

  this->is_playing_ = true;
  return AudioPipelineState::PLAYING;
}

esp_err_t AudioPipeline::allocate_communications_() {
  if (this->event_group_ == nullptr)
    this->event_group_ = xEventGroupCreate();

  if (this->event_group_ == nullptr) {
    return ESP_ERR_NO_MEM;
  }

  if (this->info_error_queue_ == nullptr)
    this->info_error_queue_ = xQueueCreate(INFO_ERROR_QUEUE_COUNT, sizeof(InfoErrorEvent));

  if (this->info_error_queue_ == nullptr)
    return ESP_ERR_NO_MEM;

  return ESP_OK;
}

esp_err_t AudioPipeline::start_tasks_() {
  if (!this->read_task_.is_created()) {
    // (Штатний ESPHome:) задача читача використовує клас AudioReader, а той — esp_http_client; на IDF 5.4 це падає, коли
    // стек задачі в PSRAM, тож штатно задачу читача завжди створюють у внутрішній пам'яті. У нас — інакше:
    // Панель HA ES3C28P (Т100, 12.11.2026): стек читача — у PSRAM, як і решта (task_stack_in_psram). 5 КБ внутрішньої пам'яті
    // на кожен звук лишали DMA-пам'яті 1–2 КБ (у спокої 8–10) — Wi-Fi не мав куди приймати, мережа панелі ставала на 1–2 хв:
    // відповіді й відбій тривоги 12.11 13:11 «грали» без звуку. Падіння на IDF 5.4 — апаратний AES з DMA зі стеку в PSRAM; тут
    // AES програмний (CONFIG_MBEDTLS_HARDWARE_AES n), а TLS каналу api_tunnel зі стеком у PSRAM працює з 10.11.
    // Панель HA (16.11.2026, Т158): читач і декодер — закріплені за ядром 0 (там екран з нижчим пріоритетом 2 і Wi-Fi). Без
    // прив'язки декодер прикріплювався до ядра першої плаваючої коми — часто до ядра 1, де розпізнавач слова й віднімання
    // луни: під час мовлення панелі ядро 1 було зайняте на 100 %, «стоп» не встигав
    if (!this->read_task_.create_pinned(read_task, (this->base_name_ + "_read").c_str(), READ_TASK_STACK_SIZE, (void *) this,
                                        this->priority_, this->task_stack_in_psram_, 0)) {
      return ESP_ERR_NO_MEM;
    }
  }

  if (!this->decode_task_.is_created()) {
    if (!this->decode_task_.create_pinned(decode_task, (this->base_name_ + "_decode").c_str(), DECODE_TASK_STACK_SIZE,
                                          (void *) this, this->priority_, this->task_stack_in_psram_, 0)) {
      return ESP_ERR_NO_MEM;
    }
  }

  return ESP_OK;
}

void AudioPipeline::read_task(void *params) {
  AudioPipeline *this_pipeline = (AudioPipeline *) params;

  while (true) {
    xEventGroupSetBits(this_pipeline->event_group_, EventGroupBits::READER_MESSAGE_FINISHED);

    // Чекаємо, доки конвеєр повідомить нам джерело медіафайлу
    EventBits_t event_bits = xEventGroupWaitBits(
        this_pipeline->event_group_,
        EventGroupBits::READER_COMMAND_INIT_FILE | EventGroupBits::READER_COMMAND_INIT_HTTP,  // Біти, на які чекаємо
        pdFALSE,                                                                              // Скидати біт на виході
        pdFALSE,                                                                              // Чекати всіх бітів,
        portMAX_DELAY);  // Безстроково чекати встановлення біта

    if (!(event_bits & EventGroupBits::PIPELINE_COMMAND_STOP)) {
      xEventGroupClearBits(this_pipeline->event_group_, EventGroupBits::READER_MESSAGE_FINISHED |
                                                            EventGroupBits::READER_COMMAND_INIT_FILE |
                                                            EventGroupBits::READER_COMMAND_INIT_HTTP);
      InfoErrorEvent event;
      event.source = InfoErrorSource::READER;
      esp_err_t err = ESP_OK;

      std::unique_ptr<audio::AudioReader> reader =
          make_unique<audio::AudioReader>(this_pipeline->transfer_buffer_size_);

      if (event_bits & EventGroupBits::READER_COMMAND_INIT_FILE) {
        err = reader->start(this_pipeline->current_audio_file_, this_pipeline->current_audio_file_type_);
      } else {
        err = reader->start(this_pipeline->current_uri_, this_pipeline->current_audio_file_type_);
      }

      if (err == ESP_OK) {
        size_t file_ring_buffer_size = this_pipeline->buffer_size_;

        std::shared_ptr<ring_buffer::RingBuffer> temp_ring_buffer = this_pipeline->raw_file_ring_buffer_.lock();

        if (temp_ring_buffer == nullptr) {
          temp_ring_buffer = ring_buffer::RingBuffer::create(file_ring_buffer_size);
          this_pipeline->raw_file_ring_buffer_ = temp_ring_buffer;
        }

        if (temp_ring_buffer == nullptr) {
          err = ESP_ERR_NO_MEM;
        } else {
          err = reader->add_sink(temp_ring_buffer);
        }
      }

      if (err != ESP_OK) {
        // Надсилаємо конкретне повідомлення про помилку
        event.err = err;
        xQueueSend(this_pipeline->info_error_queue_, &event, portMAX_DELAY);

        // Не вдалося налаштувати зчитувач, зупиняємо конвеєр
        xEventGroupSetBits(this_pipeline->event_group_,
                           EventGroupBits::READER_MESSAGE_ERROR | EventGroupBits::PIPELINE_COMMAND_STOP);
      } else {
        // Надсилаємо конвеєру тип файлу
        event.file_type = this_pipeline->current_audio_file_type_;
        xQueueSend(this_pipeline->info_error_queue_, &event, portMAX_DELAY);
        xEventGroupSetBits(this_pipeline->event_group_, EventGroupBits::READER_MESSAGE_LOADED_MEDIA_TYPE);
      }

      while (true) {
        event_bits = xEventGroupGetBits(this_pipeline->event_group_);

        if (event_bits & EventGroupBits::PIPELINE_COMMAND_STOP) {
          break;
        }

        audio::AudioReaderState reader_state = reader->read();

        if (reader_state == audio::AudioReaderState::FINISHED) {
          break;
        } else if (reader_state == audio::AudioReaderState::FAILED) {
          xEventGroupSetBits(this_pipeline->event_group_,
                             EventGroupBits::READER_MESSAGE_ERROR | EventGroupBits::PIPELINE_COMMAND_STOP);
          break;
        }
      }
      event_bits = xEventGroupGetBits(this_pipeline->event_group_);
      if ((event_bits & EventGroupBits::READER_MESSAGE_LOADED_MEDIA_TYPE) ||
          (this_pipeline->raw_file_ring_buffer_.use_count() == 1)) {
        // Задача декодера ще не запустилася, тож трохи чекаємо, перш ніж віддати володіння кільцевим буфером
        delay(10);
      }
    }
  }
}

void AudioPipeline::decode_task(void *params) {
  AudioPipeline *this_pipeline = (AudioPipeline *) params;

  while (true) {
    xEventGroupSetBits(this_pipeline->event_group_, EventGroupBits::DECODER_MESSAGE_FINISHED);

    // Чекаємо, доки зчитувач повідомить, що тип медіа відомий
    EventBits_t event_bits =
        xEventGroupWaitBits(this_pipeline->event_group_,
                            EventGroupBits::READER_MESSAGE_LOADED_MEDIA_TYPE,  // Біти, на які чекаємо
                            pdFALSE,                                           // Скидати біт на виході
                            pdFALSE,                                           // Чекати всіх бітів,
                            portMAX_DELAY);                                    // Безстроково чекати встановлення біта

    xEventGroupClearBits(this_pipeline->event_group_,
                         EventGroupBits::DECODER_MESSAGE_FINISHED | EventGroupBits::READER_MESSAGE_LOADED_MEDIA_TYPE);

    if (!(event_bits & EventGroupBits::PIPELINE_COMMAND_STOP)) {
      InfoErrorEvent event;
      event.source = InfoErrorSource::DECODER;

      std::unique_ptr<audio::AudioDecoder> decoder =
          make_unique<audio::AudioDecoder>(this_pipeline->transfer_buffer_size_, this_pipeline->transfer_buffer_size_);

      esp_err_t err = decoder->start(this_pipeline->current_audio_file_type_);
      if (err == ESP_OK) {
        err = decoder->add_source(this_pipeline->raw_file_ring_buffer_);
      }

      if (err != ESP_OK) {
        // Надсилаємо конкретне повідомлення про помилку
        event.err = err;
        xQueueSend(this_pipeline->info_error_queue_, &event, portMAX_DELAY);

        // Не вдалося налаштувати декодер, зупиняємо конвеєр
        xEventGroupSetBits(this_pipeline->event_group_,
                           EventGroupBits::DECODER_MESSAGE_ERROR | EventGroupBits::PIPELINE_COMMAND_STOP);
      }

      bool has_stream_info = false;
      bool started_playback = false;

      size_t initial_bytes_to_buffer = 0;

      while (true) {
        event_bits = xEventGroupGetBits(this_pipeline->event_group_);

        if (event_bits & EventGroupBits::PIPELINE_COMMAND_STOP) {
          break;
        }

        // Оновлюємо стан паузи
        if (!started_playback) {
          if (!(event_bits & EventGroupBits::READER_MESSAGE_FINISHED)) {
            decoder->set_pause_output_state(true);
          } else {
            started_playback = true;
          }
        } else {
          decoder->set_pause_output_state(this_pipeline->pause_state_);
        }

        // Якщо зчитувач завершив роботу, зупиняємося штатно
        audio::AudioDecoderState decoder_state = decoder->decode(event_bits & EventGroupBits::READER_MESSAGE_FINISHED);

        if ((decoder_state == audio::AudioDecoderState::DECODING) ||
            (decoder_state == audio::AudioDecoderState::FINISHED)) {
          this_pipeline->playback_ms_ = decoder->get_playback_ms();
        }

        if (decoder_state == audio::AudioDecoderState::FINISHED) {
          break;
        } else if (decoder_state == audio::AudioDecoderState::FAILED) {
          if (!has_stream_info) {
            event.decoding_err = DecodingError::FAILED_HEADER;
            xQueueSend(this_pipeline->info_error_queue_, &event, portMAX_DELAY);
          }
          xEventGroupSetBits(this_pipeline->event_group_,
                             EventGroupBits::DECODER_MESSAGE_ERROR | EventGroupBits::PIPELINE_COMMAND_STOP);
          break;
        }

        if (!has_stream_info && decoder->get_audio_stream_info().has_value()) {
          has_stream_info = true;

          this_pipeline->current_audio_stream_info_ = decoder->get_audio_stream_info().value();

          // Надсилаємо конвеєру відомості про потік
          event.audio_stream_info = this_pipeline->current_audio_stream_info_;

          if (this_pipeline->current_audio_stream_info_.get_bits_per_sample() != 16) {
            // Стан помилки: несумісна кількість бітів на відлік
            event.decoding_err = DecodingError::INCOMPATIBLE_BITS_PER_SAMPLE;
            xEventGroupSetBits(this_pipeline->event_group_,
                               EventGroupBits::DECODER_MESSAGE_ERROR | EventGroupBits::PIPELINE_COMMAND_STOP);
          } else if ((this_pipeline->current_audio_stream_info_.get_channels() > 2)) {
            // Стан помилки: несумісна кількість каналів
            event.decoding_err = DecodingError::INCOMPATIBLE_CHANNELS;
            xEventGroupSetBits(this_pipeline->event_group_,
                               EventGroupBits::DECODER_MESSAGE_ERROR | EventGroupBits::PIPELINE_COMMAND_STOP);
          } else {
            // Надсилаємо звук безпосередньо на динамік
            this_pipeline->speaker_->set_audio_stream_info(this_pipeline->current_audio_stream_info_);
            decoder->add_sink(this_pipeline->speaker_);
          }

          initial_bytes_to_buffer = std::min(this_pipeline->current_audio_stream_info_.ms_to_bytes(INITIAL_BUFFER_MS),
                                             this_pipeline->buffer_size_ * 3 / 4);

          switch (this_pipeline->current_audio_file_type_) {
#ifdef USE_AUDIO_MP3_SUPPORT
            case audio::AudioFileType::MP3:
              initial_bytes_to_buffer /= 8;  // Вважаємо, що коефіцієнт стиснення MP3 дорівнює 8
              break;
#endif
#ifdef USE_AUDIO_FLAC_SUPPORT
            case audio::AudioFileType::FLAC:
              initial_bytes_to_buffer /= 2;  // Вважаємо, що коефіцієнт стиснення FLAC дорівнює 2
              break;
#endif
#ifdef USE_AUDIO_OPUS_SUPPORT
            case audio::AudioFileType::OPUS:
              initial_bytes_to_buffer /= 8;  // Вважаємо, що коефіцієнт стиснення Opus дорівнює 8
              break;
#endif
            default:
              break;
          }
          xQueueSend(this_pipeline->info_error_queue_, &event, portMAX_DELAY);
        }

        // Панель HA ES3C28P (14.11.2026, власник: «часть станций работает как в зажеванной касете»). Формат звуку (частота,
        // канали) динамік отримував один раз — з першого розібраного кадру. Потік радіо, до якого підключились посеред кадру,
        // може почати з «кадру», якого немає (випадкові байти, схожі на заголовок): розбір бере з нього, скажімо, 32 кГц, на
        // першому справжньому кадрі сам виправляється (MP3_STREAM_INFO_CHANGED), а динамік лишався з хибною частотою — і вся
        // станція звучала повільніше й нижче (14.11 17:30 «Армія FM», 44,1 кГц, грала як 32 кГц). Так само — якщо станція
        // справді міняє формат посеред ефіру (вставки реклами). Тепер зміну формату динамік отримує одразу.
        if (has_stream_info && decoder->get_audio_stream_info().has_value() &&
            (decoder->get_audio_stream_info().value() != this_pipeline->current_audio_stream_info_)) {
          const audio::AudioStreamInfo changed = decoder->get_audio_stream_info().value();
          if ((changed.get_bits_per_sample() == 16) && (changed.get_channels() <= 2) && (changed.get_channels() >= 1) &&
              (changed.get_sample_rate() >= 8000)) {
            this_pipeline->current_audio_stream_info_ = changed;
            this_pipeline->speaker_->set_audio_stream_info(changed);
            InfoErrorEvent changed_event;
            changed_event.source = InfoErrorSource::DECODER;
            changed_event.audio_stream_info = changed;
            xQueueSend(this_pipeline->info_error_queue_, &changed_event, 0);
          }
        }

        if (!started_playback && has_stream_info) {
          // Перед початком відтворення перевіряємо, що даних достатньо
          std::shared_ptr<ring_buffer::RingBuffer> temp_ring_buffer = this_pipeline->raw_file_ring_buffer_.lock();
          if (temp_ring_buffer != nullptr && temp_ring_buffer->available() >= initial_bytes_to_buffer) {
            started_playback = true;
          }
        }
      }
    }
  }
}

}  // namespace esphome::speaker

#endif
