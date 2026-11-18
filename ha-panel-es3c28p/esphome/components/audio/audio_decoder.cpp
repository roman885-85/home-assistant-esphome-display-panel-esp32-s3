#include "audio_decoder.h"

#ifdef USE_ESP32

#include "esphome/core/hal.h"
#include "esphome/core/log.h"

namespace esphome::audio {

static const char *const TAG = "audio.decoder";

static const uint32_t READ_WRITE_TIMEOUT_MS = 20;  // Тайм-аут передавання аудіоданих

// Найбільша кількість ітерацій декодування поспіль, які споживають вхідні дані, але нічого не видають (наприклад,
// пропуск великого блоку метаданих), перш ніж поступитися процесором і повернутися.
static const uint8_t MAX_NO_OUTPUT_ITERATIONS = 32;

static const uint32_t MAX_POTENTIALLY_FAILED_COUNT = 10;

AudioDecoder::AudioDecoder(size_t input_buffer_size, size_t output_buffer_size)
    : input_buffer_size_(input_buffer_size) {
  this->output_transfer_buffer_ = AudioSinkTransferBuffer::create(output_buffer_size);
}

esp_err_t AudioDecoder::add_source(std::weak_ptr<ring_buffer::RingBuffer> &input_ring_buffer) {
  // Джерело без копіювання, що читає просто з внутрішнього сховища кільцевого буфера. Сирі дані файлу
  // вирівняні по байту, тож вирівнювання по кадру не потрібне.
  auto source = RingBufferAudioSource::create(input_ring_buffer.lock(), this->input_buffer_size_);
  if (source == nullptr) {
    // create() повертає nullptr лише за хибних аргументів (кільцевий буфер уже не існує або нульовий розмір буфера)
    return ESP_ERR_INVALID_ARG;
  }
  this->input_buffer_ = std::move(source);
  return ESP_OK;
}

esp_err_t AudioDecoder::add_source(const uint8_t *data_pointer, size_t length) {
  auto source = make_unique<ConstAudioSourceBuffer>();
  source->set_data(data_pointer, length);
  this->input_buffer_ = std::move(source);
  return ESP_OK;
}

esp_err_t AudioDecoder::add_sink(std::weak_ptr<ring_buffer::RingBuffer> &output_ring_buffer) {
  if (this->output_transfer_buffer_ != nullptr) {
    this->output_transfer_buffer_->set_sink(output_ring_buffer);
    return ESP_OK;
  }
  return ESP_ERR_NO_MEM;
}

#ifdef USE_SPEAKER
esp_err_t AudioDecoder::add_sink(speaker::Speaker *speaker) {
  if (this->output_transfer_buffer_ != nullptr) {
    this->output_transfer_buffer_->set_sink(speaker);
    return ESP_OK;
  }
  return ESP_ERR_NO_MEM;
}
#endif

esp_err_t AudioDecoder::add_sink(AudioSinkCallback *callback) {
  if (this->output_transfer_buffer_ != nullptr) {
    this->output_transfer_buffer_->set_sink(callback);
    return ESP_OK;
  }
  return ESP_ERR_NO_MEM;
}

esp_err_t AudioDecoder::start(AudioFileType audio_file_type) {
  if (this->output_transfer_buffer_ == nullptr) {
    return ESP_ERR_NO_MEM;
  }

  this->audio_file_type_ = audio_file_type;

  this->potentially_failed_count_ = 0;
  this->end_of_file_ = false;

  switch (this->audio_file_type_) {
#ifdef USE_AUDIO_FLAC_SUPPORT
    case AudioFileType::FLAC:
      this->flac_decoder_ = make_unique<micro_flac::FLACDecoder>();
      this->free_buffer_required_ =
          this->output_transfer_buffer_->capacity();  // Уточнюється й перевиділяється після читання заголовка
      break;
#endif
#ifdef USE_AUDIO_MP3_SUPPORT
    case AudioFileType::MP3:
      this->mp3_decoder_ = make_unique<micro_mp3::Mp3Decoder>();
      this->free_buffer_required_ =
          this->output_transfer_buffer_->capacity();  // Уточнюється й перевиділяється після читання заголовка
      break;
#endif
#ifdef USE_AUDIO_OPUS_SUPPORT
    case AudioFileType::OPUS:
      this->opus_decoder_ = make_unique<micro_opus::OggOpusDecoder>();
      this->free_buffer_required_ =
          this->output_transfer_buffer_->capacity();  // Уточнюється й перевиділяється після читання заголовка
      break;
#endif
#ifdef USE_AUDIO_WAV_SUPPORT
    case AudioFileType::WAV:
      this->wav_decoder_ = make_unique<micro_wav::WAVDecoder>();
      // 1 KiB вистачає, щоб декодування завжди просувалося і процесор не крутився марно
      this->free_buffer_required_ = 1024;
      if (this->output_transfer_buffer_->capacity() < this->free_buffer_required_) {
        this->output_transfer_buffer_->reallocate(this->free_buffer_required_);
      }
      break;
#endif
    case AudioFileType::NONE:
    default:
      return ESP_ERR_NOT_SUPPORTED;
      break;
  }

  return ESP_OK;
}

AudioDecoderState AudioDecoder::decode(bool stop_gracefully) {
  if (this->input_buffer_ == nullptr) {
    return AudioDecoderState::FAILED;
  }

  if (stop_gracefully) {
    if (this->output_transfer_buffer_->available() == 0) {
      if (this->end_of_file_) {
        // Декодер файлу повідомив, що дійшов до кінця файлу
        return AudioDecoderState::FINISHED;
      }

      if (!this->input_buffer_->has_buffered_data()) {
        // Якщо всі внутрішні буфери порожні, декодування завершено
        return AudioDecoderState::FINISHED;
      }
    }
  }

  if (this->potentially_failed_count_ > MAX_POTENTIALLY_FAILED_COUNT) {
    if (stop_gracefully) {
      // Нових даних більше не надійде, тож декодування завершено
      return AudioDecoderState::FINISHED;
    }
    return AudioDecoderState::FAILED;
  }

  FileDecoderState state = FileDecoderState::MORE_TO_PROCESS;
  uint8_t no_output_iterations = 0;

  while (state == FileDecoderState::MORE_TO_PROCESS) {
    // Передаємо декодоване далі
    if (!this->pause_output_) {
      // Ніколи не зсуваємо дані у вихідному буфері передачі, щоб уникнути зайвих повільних переміщень
      size_t bytes_written =
          this->output_transfer_buffer_->transfer_data_to_sink(pdMS_TO_TICKS(READ_WRITE_TIMEOUT_MS), false);

      if (this->audio_stream_info_.has_value()) {
        this->accumulated_frames_written_ += this->audio_stream_info_.value().bytes_to_frames(bytes_written);
        this->playback_ms_ +=
            this->audio_stream_info_.value().frames_to_milliseconds_with_remainder(&this->accumulated_frames_written_);
      }

      if ((bytes_written > 0) && (this->output_transfer_buffer_->available() == 0)) {
        // Увесь декодований звук передано приймачу; повертаємося, щоб викликач міг відреагувати на stop/pause
        // до декодування наступної порції
        return AudioDecoderState::DECODING;
      }
    } else {
      // На паузі блокуємося, щоб не марнувати ресурси процесора
      delay(READ_WRITE_TIMEOUT_MS);
    }

    if (this->output_transfer_buffer_->available() > 0) {
      // Вихідний буфер передачі сигналізує про зворотний тиск (приймач не встигає); повертаємося, щоб викликач
      // обробив інші події (наприклад, stop/pause), перш ніж пробувати знову
      return AudioDecoderState::DECODING;
    }

    // Якщо дійшли сюди, декодованого виходу в очікуванні немає (інакше повернулися б вище). Обмежуємо довгі
    // відрізки без виходу (наприклад, пропуск великого блоку метаданих), щоб джерело, яке тримає кільцевий
    // буфер повним, не крутило цей цикл, не поступаючись процесором, і щоб не спрацював сторожовий таймер.
    // Затримка дає іншим задачам скинути сторожовий таймер, а повернення зберігає реакцію на stop/pause.
    if (++no_output_iterations >= MAX_NO_OUTPUT_ITERATIONS) {
      delay(1);
      return AudioDecoderState::DECODING;
    }

    // Надаємо наступний фрагмент даних файлу. Кожен декодер має внутрішній буфер і споживає лише те, що
    // обробив, тож джерелу не треба накопичувати чи зшивати фрагменти між викликами fill().
    this->input_buffer_->fill(pdMS_TO_TICKS(READ_WRITE_TIMEOUT_MS), false);

    const size_t available_before_decode = this->input_buffer_->available();

    if (available_before_decode == 0) {
      // Даних для декодування немає — спробуємо отримати більше наступного разу
      state = FileDecoderState::IDLE;
    } else {
      switch (this->audio_file_type_) {
#ifdef USE_AUDIO_FLAC_SUPPORT
        case AudioFileType::FLAC:
          state = this->decode_flac_();
          break;
#endif
#ifdef USE_AUDIO_MP3_SUPPORT
        case AudioFileType::MP3:
          state = this->decode_mp3_();
          break;
#endif
#ifdef USE_AUDIO_OPUS_SUPPORT
        case AudioFileType::OPUS:
          state = this->decode_opus_();
          break;
#endif
#ifdef USE_AUDIO_WAV_SUPPORT
        case AudioFileType::WAV:
          state = this->decode_wav_();
          break;
#endif
        case AudioFileType::NONE:
        default:
          state = FileDecoderState::IDLE;
          break;
      }
    }

    if (state == FileDecoderState::POTENTIALLY_FAILED) {
      ++this->potentially_failed_count_;
    } else if (state == FileDecoderState::END_OF_FILE) {
      this->end_of_file_ = true;
    } else if (state == FileDecoderState::FAILED) {
      return AudioDecoderState::FAILED;
    } else if (state == FileDecoderState::MORE_TO_PROCESS) {
      // Скидаємо запобіжний лічильник, лише якщо ітерація просунулася: вхід спожито або вихід створено
      // (output_transfer_buffer_ вище спорожнено, тож будь-які доступні байти — нові). MORE_TO_PROCESS, що
      // не споживає входу й не дає виходу, означає, що декодер застряг; зараховуємо його до лічильника, щоб
      // завислий потік зрештою завершився станом FAILED, а не крутився в циклі безкінечно.
      if ((this->input_buffer_->available() < available_before_decode) ||
          (this->output_transfer_buffer_->available() > 0)) {
        this->potentially_failed_count_ = 0;
      } else {
        ++this->potentially_failed_count_;
      }
    }
  }
  return AudioDecoderState::DECODING;
}

#ifdef USE_AUDIO_FLAC_SUPPORT
FileDecoderState AudioDecoder::decode_flac_() {
  size_t bytes_consumed, samples_decoded;

  micro_flac::FLACDecoderResult result = this->flac_decoder_->decode(
      this->input_buffer_->data(), this->input_buffer_->available(), this->output_transfer_buffer_->get_buffer_end(),
      this->output_transfer_buffer_->free(), bytes_consumed, samples_decoded);

  if (result == micro_flac::FLAC_DECODER_SUCCESS) {
    if (samples_decoded > 0 && this->audio_stream_info_.has_value()) {
      this->output_transfer_buffer_->increase_buffer_length(
          this->audio_stream_info_.value().samples_to_bytes(samples_decoded));
    }
    this->input_buffer_->consume(bytes_consumed);
  } else if (result == micro_flac::FLAC_DECODER_HEADER_READY) {
    // Заголовок щойно розібрано, параметри потоку вже відомі
    const auto &info = this->flac_decoder_->get_stream_info();
    this->audio_stream_info_ = audio::AudioStreamInfo(info.bits_per_sample(), info.num_channels(), info.sample_rate());

    // Перевиділяємо вихідний буфер передачі до потрібного розміру
    this->free_buffer_required_ = this->flac_decoder_->get_output_buffer_size_samples() * info.bytes_per_sample();
    if (!this->output_transfer_buffer_->reallocate(this->free_buffer_required_)) {
      return FileDecoderState::FAILED;
    }
    this->input_buffer_->consume(bytes_consumed);
  } else if (result == micro_flac::FLAC_DECODER_END_OF_STREAM) {
    this->input_buffer_->consume(bytes_consumed);
    return FileDecoderState::END_OF_FILE;
  } else if (result == micro_flac::FLAC_DECODER_NEED_MORE_DATA) {
    this->input_buffer_->consume(bytes_consumed);
    return FileDecoderState::MORE_TO_PROCESS;
  } else if (result == micro_flac::FLAC_DECODER_ERROR_OUTPUT_TOO_SMALL) {
    // Перевиділяємо, щоб декодувати кадр під час наступного виклику
    const auto &info = this->flac_decoder_->get_stream_info();
    this->free_buffer_required_ = this->flac_decoder_->get_output_buffer_size_samples() * info.bytes_per_sample();
    if (!this->output_transfer_buffer_->reallocate(this->free_buffer_required_)) {
      return FileDecoderState::FAILED;
    }
  } else {
    ESP_LOGE(TAG, "FLAC decoder failed: %d", static_cast<int>(result));
    return FileDecoderState::POTENTIALLY_FAILED;
  }

  return FileDecoderState::MORE_TO_PROCESS;
}
#endif

#ifdef USE_AUDIO_MP3_SUPPORT
// Панель HA ES3C28P (14.11.2026, власник: «часть станций работает как в зажеванной касете»). Довжина кадру MPEG Layer III
// за його заголовком; 0 — це не заголовок.
static int mp3_frame_len(const uint8_t *h) {
  if (h[0] != 0xFF || (h[1] & 0xE0) != 0xE0) return 0;
  const int ver = (h[1] >> 3) & 3, layer = (h[1] >> 1) & 3;
  if (ver == 1 || layer != 1) return 0;   // лише Layer III
  const int bi = (h[2] >> 4) & 15, si = (h[2] >> 2) & 3, pad = (h[2] >> 1) & 1;
  if (bi == 0 || bi == 15 || si == 3) return 0;
  static const uint16_t BR1[15] = {0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320};
  static const uint16_t BR2[15] = {0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160};
  static const uint32_t SR[4][3] = {{11025, 12000, 8000}, {0, 0, 0}, {22050, 24000, 16000}, {44100, 48000, 32000}};
  const uint32_t br = (uint32_t) (ver == 3 ? BR1[bi] : BR2[bi]) * 1000u;
  return (int) ((ver == 3 ? 144u : 72u) * br / SR[ver][si]) + pad;
}

// Перший кадр, за яким підряд ідуть ще два з тією самою версією, шаром і частотою. ≥ 0 — зсув; −1 — у цих даних немає;
// −2 — кандидат є, але даних замало, щоб звірити наступні кадри.
static int mp3_find_frame(const uint8_t *p, size_t n) {
  bool short_data = false;
  for (size_t i = 0; i + 4 <= n; i++) {
    if (p[i] != 0xFF) continue;
    const int l1 = mp3_frame_len(p + i);
    if (l1 < 24) continue;
    if (i + l1 + 4 > n) {
      short_data = true;
      continue;
    }
    const uint8_t *b = p + i + l1;
    const int l2 = mp3_frame_len(b);
    if (l2 < 24 || b[1] != p[i + 1] || (b[2] & 0x0C) != (p[i + 2] & 0x0C)) continue;
    if (i + l1 + l2 + 4 > n) {
      short_data = true;
      continue;
    }
    const uint8_t *c = b + l2;
    if (mp3_frame_len(c) < 24 || c[1] != p[i + 1] || (c[2] & 0x0C) != (p[i + 2] & 0x0C)) continue;
    return (int) i;
  }
  return short_data ? -2 : -1;
}

FileDecoderState AudioDecoder::decode_mp3_() {
  // Панель HA ES3C28P (14.11.2026): вирівняти початок потоку по межі кадру. Живе радіо підключає нас посеред кадру, і
  // розбір (microMP3) тоді (а) шукає перший кадр 3–9 с — стільки тиші після вибору станції (замір на записаному ефірі: з межі
  // кадру звук за 0,5 с, з середини — за 3,5 с), (б) інколи бере за заголовок випадкові байти й оголошує не ту частоту
  // («Армія FM», 44,1 кГц, грала як 32 кГц — «зажована касета»). Тут усе до першого кадру, за яким підряд ідуть ще два такі
  // самі, відкидається; файл із міткою ID3 і потік, де такого кадру за 6 КБ не знайшлось, ідуть у розбір як є.
  if (!this->mp3_aligned_) {
    const uint8_t *p = this->input_buffer_->data();
    const size_t n = this->input_buffer_->available();
    if (n >= 3 && p[0] == 'I' && p[1] == 'D' && p[2] == '3') {
      this->mp3_aligned_ = true;
    } else {
      const int off = mp3_find_frame(p, n);
      if (off >= 0) {
        this->mp3_aligned_ = true;
        if (off > 0) {
          this->input_buffer_->consume((size_t) off);
          return FileDecoderState::MORE_TO_PROCESS;
        }
      } else if (n >= 6144 || this->input_buffer_->free() == 0 || ++this->mp3_align_waits_ > 50) {
        this->mp3_aligned_ = true;
      } else {
        return FileDecoderState::IDLE;   // даних ще мало — наступна порція
      }
    }
  }

  // У microMP3 значення samples_decoded — це відліки на канал, тобто те, що в ESPHome зазвичай звуть аудіокадром.
  // microMP3 називає кадром кадр MP3 — закодований пакет, що містить багато аудіокадрів.
  size_t bytes_consumed = 0;
  size_t samples_decoded = 0;

  // microMP3 буферизує сам: бере дані з нашого вхідного буфера у своєму темпі, а розібравши заголовок першого
  // кадру, повертає MP3_STREAM_INFO_READY і лише тоді видає PCM. Сам шукає синхрослово й пропускає мітки ID3v2.
  micro_mp3::Mp3Result result = this->mp3_decoder_->decode(
      this->input_buffer_->data(), this->input_buffer_->available(), this->output_transfer_buffer_->get_buffer_end(),
      this->output_transfer_buffer_->free(), bytes_consumed, samples_decoded);

  this->input_buffer_->consume(bytes_consumed);

  if (result == micro_mp3::MP3_OK) {
    if (samples_decoded > 0 && this->audio_stream_info_.has_value()) {
      this->output_transfer_buffer_->increase_buffer_length(
          this->audio_stream_info_.value().frames_to_bytes(samples_decoded));
    }
  } else if (result == micro_mp3::MP3_STREAM_INFO_READY || result == micro_mp3::MP3_STREAM_INFO_CHANGED) {
    // Заголовок розібрано: запам'ятовуємо параметри потоку й змінюємо розмір вихідного буфера під один повний кадр.
    // microMP3 завжди видає 16-бітний PCM. MP3_STREAM_INFO_CHANGED обробляється так само: попри від'ємне
    // значення, за документацією це відновлювана ситуація, тож вона не має потрапити в загальну гілку нижче.
    this->audio_stream_info_ =
        audio::AudioStreamInfo(16, this->mp3_decoder_->get_channels(), this->mp3_decoder_->get_sample_rate());
    this->free_buffer_required_ =
        this->mp3_decoder_->get_samples_per_frame() * this->mp3_decoder_->get_channels() * sizeof(int16_t);
    if (!this->output_transfer_buffer_->reallocate(this->free_buffer_required_)) {
      return FileDecoderState::FAILED;
    }
  } else if (result == micro_mp3::MP3_NEED_MORE_DATA) {
    return FileDecoderState::MORE_TO_PROCESS;
  } else if (result == micro_mp3::MP3_OUTPUT_BUFFER_TOO_SMALL) {
    // Запасний варіант — розмір для найгіршого випадку
    this->free_buffer_required_ = this->mp3_decoder_->get_min_output_buffer_bytes();
    if (!this->output_transfer_buffer_->reallocate(this->free_buffer_required_)) {
      return FileDecoderState::FAILED;
    }
  } else if (result == micro_mp3::MP3_DECODE_ERROR) {
    // Пошкоджений кадр пропущено; це виправно, повторимо під час наступного виклику
    ESP_LOGW(TAG, "MP3 decoder skipped a corrupt frame");
    return FileDecoderState::POTENTIALLY_FAILED;
  } else {
    // MP3_ALLOCATION_FAILED, MP3_INPUT_INVALID чи будь-яка майбутня помилка — невиправні
    ESP_LOGE(TAG, "MP3 decoder failed: %d", static_cast<int>(result));
    return FileDecoderState::FAILED;
  }

  return FileDecoderState::MORE_TO_PROCESS;
}
#endif

#ifdef USE_AUDIO_OPUS_SUPPORT
FileDecoderState AudioDecoder::decode_opus_() {
  bool processed_header = this->opus_decoder_->is_initialized();

  size_t bytes_consumed, samples_decoded;

  micro_opus::OggOpusResult result = this->opus_decoder_->decode(
      this->input_buffer_->data(), this->input_buffer_->available(), this->output_transfer_buffer_->get_buffer_end(),
      this->output_transfer_buffer_->free(), bytes_consumed, samples_decoded);

  if (result == micro_opus::OGG_OPUS_OK) {
    if (!processed_header && this->opus_decoder_->is_initialized()) {
      // Заголовок оброблено, параметри потоку відомі
      this->audio_stream_info_ =
          audio::AudioStreamInfo(this->opus_decoder_->get_bit_depth(), this->opus_decoder_->get_channels(),
                                 this->opus_decoder_->get_sample_rate());
    }
    if (samples_decoded > 0 && this->audio_stream_info_.has_value()) {
      // Частину звуку оброблено
      this->output_transfer_buffer_->increase_buffer_length(
          this->audio_stream_info_.value().frames_to_bytes(samples_decoded));
    }
    this->input_buffer_->consume(bytes_consumed);
  } else if (result == micro_opus::OGG_OPUS_OUTPUT_BUFFER_TOO_SMALL) {
    // Перевиділяємо, щоб декодувати пакет під час наступного виклику
    this->free_buffer_required_ = this->opus_decoder_->get_required_output_buffer_size();
    if (!this->output_transfer_buffer_->reallocate(this->free_buffer_required_)) {
      // Не вдалося перевиділити вихідний буфер
      return FileDecoderState::FAILED;
    }
  } else {
    ESP_LOGE(TAG, "Opus decoder failed: %" PRId8, result);
    return FileDecoderState::POTENTIALLY_FAILED;
  }
  return FileDecoderState::MORE_TO_PROCESS;
}
#endif

#ifdef USE_AUDIO_WAV_SUPPORT
FileDecoderState AudioDecoder::decode_wav_() {
  // У microWAV samples_decoded рахує окремі відліки каналів; наприклад, для
  // 16-бітного стерео 4 вхідні байти дають 2 samples_decoded.
  size_t bytes_consumed = 0;
  size_t samples_decoded = 0;

  micro_wav::WAVDecoderResult result = this->wav_decoder_->decode(
      this->input_buffer_->data(), this->input_buffer_->available(), this->output_transfer_buffer_->get_buffer_end(),
      this->output_transfer_buffer_->free(), bytes_consumed, samples_decoded);

  this->input_buffer_->consume(bytes_consumed);

  if (result == micro_wav::WAV_DECODER_SUCCESS) {
    if (samples_decoded > 0 && this->audio_stream_info_.has_value()) {
      this->output_transfer_buffer_->increase_buffer_length(
          this->audio_stream_info_.value().samples_to_bytes(samples_decoded));
    }
  } else if (result == micro_wav::WAV_DECODER_HEADER_READY) {
    // Після HEADER_READY get_bits_per_sample() повертає розрядність виходу
    // (16 для A-law/mu-law, 32 для IEEE float, для PCM — початкове значення).
    this->audio_stream_info_ =
        audio::AudioStreamInfo(this->wav_decoder_->get_bits_per_sample(), this->wav_decoder_->get_channels(),
                               this->wav_decoder_->get_sample_rate());
  } else if (result == micro_wav::WAV_DECODER_NEED_MORE_DATA) {
    return FileDecoderState::MORE_TO_PROCESS;
  } else if (result == micro_wav::WAV_DECODER_END_OF_STREAM) {
    return FileDecoderState::END_OF_FILE;
  } else {
    ESP_LOGE(TAG, "WAV decoder failed: %d", static_cast<int>(result));
    return FileDecoderState::FAILED;
  }

  return FileDecoderState::MORE_TO_PROCESS;
}
#endif

}  // namespace esphome::audio

#endif
