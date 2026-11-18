#pragma once

#ifdef USE_ESP32

#include "audio.h"
#include "audio_transfer_buffer.h"

#include "esphome/components/ring_buffer/ring_buffer.h"
#include "esphome/core/defines.h"
#include "esphome/core/helpers.h"

#ifdef USE_SPEAKER
#include "esphome/components/speaker/speaker.h"
#endif

#include "esp_err.h"

// micro-flac
#ifdef USE_AUDIO_FLAC_SUPPORT
#include <micro_flac/flac_decoder.h>
#endif

// micro-mp3
#ifdef USE_AUDIO_MP3_SUPPORT
#include <micro_mp3/mp3_decoder.h>
#endif

// micro-opus
#ifdef USE_AUDIO_OPUS_SUPPORT
#include <micro_opus/ogg_opus_decoder.h>
#endif

// micro-wav
#ifdef USE_AUDIO_WAV_SUPPORT
#include <micro_wav/wav_decoder.h>
#endif

namespace esphome::audio {

enum class AudioDecoderState : uint8_t {
  DECODING = 0,  // Є ще дані для декодування
  FINISHED,      // Усі дані файлу декодовано й передано
  FAILED,        // Сталася помилка
};

// Використовується лише всередині класу AudioDecoder; передає стан декодера конкретного типу файлу
enum class FileDecoderState : uint8_t {
  MORE_TO_PROCESS,     // Фрагмент файлу успішно прочитано, і є ще дані для декодування
  IDLE,                // Замало даних для декодування, чекаємо, доки надійде більше
  POTENTIALLY_FAILED,  // Декодер натрапив на помилку, можливо, виправну, якщо надійде більше даних файлу
  FAILED,              // Декодер натрапив на невиправну помилку
  END_OF_FILE,         // Декодер конкретного типу файлу визначив, що файл скінчився
};

class AudioDecoder {
  /*
   * @brief Клас, що забезпечує декодування аудіофайлу.
   * Аудіофайл читається з джерела (кільцевого буфера або вказівника на константні дані), декодується й надсилається
   * до приймача звуку (кільцевого буфера, компонента speaker або зворотного виклику).
   * Підтримує формати flac, mp3, ogg opus і wav (кожен вмикається окремо під час компіляції).
   */
 public:
  /// @brief Виділяє вихідний буфер передачі й запам'ятовує розмір вхідного буфера для подальшого add_source()
  /// @param input_buffer_size М'яка межа: скільки байтів джерело з кільцевого буфера надає за одне заповнення.
  /// @param output_buffer_size Розмір вихідного буфера передачі в байтах.
  AudioDecoder(size_t input_buffer_size, size_t output_buffer_size);

  ~AudioDecoder() = default;

  /// @brief Додає кільцевий буфер-джерело сирих даних файлу. Володіє ним спільно через shared_ptr.
  /// Декодер читає просто з внутрішнього сховища кільцевого буфера через RingBufferAudioSource без копіювання.
  /// @param input_ring_buffer weak_ptr на кільцевий буфер-джерело, з якого читати
  /// @return ESP_OK у разі успіху, ESP_ERR_INVALID_ARG, якщо кільцевого буфера вже немає або розмір буфера нульовий
  esp_err_t add_source(std::weak_ptr<ring_buffer::RingBuffer> &input_ring_buffer);

  /// @brief Додає кільцевий буфер-приймач для декодованого звуку. Бере його у спільне володіння (shared_ptr).
  /// @param output_ring_buffer weak_ptr на shared_ptr кільцевого буфера-приймача, через який передається володіння
  /// @return ESP_OK у разі успіху, ESP_ERR_NO_MEM, якщо буфер передачі не виділено
  esp_err_t add_sink(std::weak_ptr<ring_buffer::RingBuffer> &output_ring_buffer);

#ifdef USE_SPEAKER
  /// @brief Додає динамік-приймач для декодованого звуку.
  /// @param speaker вказівник на компонент speaker
  /// @return ESP_OK у разі успіху, ESP_ERR_NO_MEM, якщо буфер передачі не виділено
  esp_err_t add_sink(speaker::Speaker *speaker);
#endif

  /// @brief Додає вказівник на константні дані як джерело сирих даних файлу. Буфер передачі не виділяє.
  /// @param data_pointer Вказівник на константні аудіодані (наприклад, у флеш-пам'яті)
  /// @param length Розмір даних у байтах
  /// @return ESP_OK
  esp_err_t add_source(const uint8_t *data_pointer, size_t length);

  /// @brief Додає зворотний виклик як приймач декодованого звуку.
  /// @param callback Вказівник на реалізацію AudioSinkCallback
  /// @return ESP_OK у разі успіху, ESP_ERR_NO_MEM, якщо буфер передачі не виділено
  esp_err_t add_sink(AudioSinkCallback *callback);

  /// @brief Готує декодування файлу
  /// @param audio_file_type AudioFileType файлу
  /// @return ESP_OK у разі успіху, ESP_ERR_NO_MEM, якщо не вдалося виділити буфери передачі, або
  /// ESP_ERR_NOT_SUPPORTED, якщо формат не підтримується.
  esp_err_t start(AudioFileType audio_file_type);

  /// @brief Декодує звук із кільцевого буфера-джерела й записує в приймач.
  /// @param stop_gracefully Якщо true — джерело файлу вичерпано. Декодер декодує всі дані,
  /// що лишилися, і завершиться.
  /// @return AudioDecoderState
  AudioDecoderState decode(bool stop_gracefully);

  /// @brief Повертає параметри аудіопотоку, якщо їх уже розібрано із заголовка файлу
  /// @return optional<AudioStreamInfo> з параметрами звуку. Якщо їх ще немає — порожнє значення.
  const optional<audio::AudioStreamInfo> &get_audio_stream_info() const { return this->audio_stream_info_; }

  /// @brief Повертає тривалість звуку (у мілісекундах), декодованого й надісланого до приймача
  /// @return Тривалість декодованого звуку в мілісекундах
  uint32_t get_playback_ms() const { return this->playback_ms_; }

  /// @brief Призупиняє надсилання звуку після ресемплера до приймача. На паузі внутрішні буфери обробляються далі.
  /// @param pause_state Якщо true, аудіодані не надсилаються до приймача.
  void set_pause_output_state(bool pause_state) { this->pause_output_ = pause_state; }

 protected:
#ifdef USE_AUDIO_FLAC_SUPPORT
  FileDecoderState decode_flac_();
  std::unique_ptr<micro_flac::FLACDecoder> flac_decoder_;
#endif
#ifdef USE_AUDIO_MP3_SUPPORT
  FileDecoderState decode_mp3_();
  std::unique_ptr<micro_mp3::Mp3Decoder> mp3_decoder_;
  // Панель HA ES3C28P (14.11.2026): початок потоку вирівняно по межі кадру (див. decode_mp3_)
  bool mp3_aligned_{false};
  uint8_t mp3_align_waits_{0};
#endif
#ifdef USE_AUDIO_OPUS_SUPPORT
  FileDecoderState decode_opus_();
  std::unique_ptr<micro_opus::OggOpusDecoder> opus_decoder_;
#endif
#ifdef USE_AUDIO_WAV_SUPPORT
  FileDecoderState decode_wav_();
  std::unique_ptr<micro_wav::WAVDecoder> wav_decoder_;
#endif

  std::unique_ptr<AudioReadableBuffer> input_buffer_;
  std::unique_ptr<AudioSinkTransferBuffer> output_transfer_buffer_;

  AudioFileType audio_file_type_{AudioFileType::NONE};
  optional<AudioStreamInfo> audio_stream_info_{};

  size_t input_buffer_size_{0};
  size_t free_buffer_required_{0};

  uint32_t potentially_failed_count_{0};
  uint32_t accumulated_frames_written_{0};
  uint32_t playback_ms_{0};

  bool end_of_file_{false};

  bool pause_output_{false};
};
}  // namespace esphome::audio

#endif
