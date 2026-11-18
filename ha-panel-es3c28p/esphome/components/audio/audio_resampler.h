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

#include <resampler.h>  // esp-audio-libs

namespace esphome::audio {

enum class AudioResamplerState : uint8_t {
  RESAMPLING,  // Є ще дані для перетворення частоти дискретизації
  FINISHED,    // Усі дані файлу перетворено й передано
  FAILED,      // Не вдалося виділити пам'ять під джерело звуку
};

class AudioResampler {
  /*
   * @brief Клас, що забезпечує перетворення частоти дискретизації звуку (ресемплер).
   * Аудіодані читаються з кільцевого буфера-джерела, перетворюються й надсилаються до приймача звуку (кільцевого
   * буфера або компонента speaker). Також уміє змінювати кількість бітів на відлік.
   */
 public:
  /// @brief Виділяє вихідний буфер передачі. Вхідне джерело створюється пізніше, у resample().
  /// @param input_buffer_size Найбільша кількість байтів, яку вхідне джерело без копіювання надає за виклик fill().
  /// @param output_buffer_size Розмір вихідного буфера передачі в байтах.
  AudioResampler(size_t input_buffer_size, size_t output_buffer_size);

  /// @brief Задає кільцевий буфер, з якого читається звук, і бере його у спільне володіння. RingBufferAudioSource
  /// без копіювання, що читає просто з його внутрішнього сховища, створюється відкладено під час першого виклику
  /// resample(), тож add_source() і start() можна викликати в будь-якому порядку.
  /// @param input_ring_buffer weak_ptr на shared_ptr кільцевого буфера-джерела, через який передається володіння
  /// @return ESP_OK у разі успіху, ESP_ERR_INVALID_STATE, якщо кільцевого буфера вже не існує
  esp_err_t add_source(std::weak_ptr<ring_buffer::RingBuffer> &input_ring_buffer);

  /// @brief Додає кільцевий буфер-приймач для звуку після ресемплера. Бере його у спільне володіння (shared_ptr).
  /// @param output_ring_buffer weak_ptr на shared_ptr кільцевого буфера-приймача, через який передається володіння
  /// @return ESP_OK у разі успіху, ESP_ERR_NO_MEM, якщо буфер передачі не виділено
  esp_err_t add_sink(std::weak_ptr<ring_buffer::RingBuffer> &output_ring_buffer);

#ifdef USE_SPEAKER
  /// @brief Додає динамік-приймач для декодованого звуку.
  /// @param speaker вказівник на компонент speaker
  /// @return ESP_OK у разі успіху, ESP_ERR_NO_MEM, якщо буфер передачі не виділено
  esp_err_t add_sink(speaker::Speaker *speaker);
#endif

  /// @brief Готує клас до перетворення частоти дискретизації.
  /// @param input_stream_info Вхідні частота дискретизації, кількість бітів на відлік і кількість каналів
  /// @param output_stream_info Бажані вихідні частота дискретизації, кількість бітів на відлік і кількість каналів
  /// @param number_of_taps Кількість відводів (коефіцієнтів) у кожному FIR-фільтрі
  /// @param number_of_filters Кількість FIR-фільтрів
  /// @return ESP_OK, якщо вхідний потік можна перетворити,
  ///         ESP_ERR_NO_MEM, якщо не вдалося виділити буфери передачі,
  ///         ESP_ERR_NOT_SUPPORTED, якщо потік неможливо перетворити.
  esp_err_t start(AudioStreamInfo &input_stream_info, AudioStreamInfo &output_stream_info, uint16_t number_of_taps,
                  uint16_t number_of_filters);

  /// @brief Перетворює частоту дискретизації звуку з кільцевого буфера-джерела й записує результат у приймач.
  /// @param stop_gracefully Якщо true — декодер файлу завершив роботу. Ресемплер перетворить увесь звук, що
  ///                        лишився, і завершиться.
  /// @param ms_differential Вказівник на змінну (int32_t), куди записується різниця в мілісекундах між
  ///                        тривалістю використаного вхідного й створеного вихідного звуку.
  /// @return AudioResamplerState
  AudioResamplerState resample(bool stop_gracefully, int32_t *ms_differential);

  /// @brief Призупиняє надсилання звуку після ресемплера до приймача. На паузі внутрішні буфери обробляються далі.
  /// @param pause_state Якщо true, аудіодані не надсилаються до приймача.
  void set_pause_output_state(bool pause_state) { this->pause_output_ = pause_state; }

 protected:
  std::shared_ptr<ring_buffer::RingBuffer> source_ring_buffer_;
  std::unique_ptr<RingBufferAudioSource> audio_source_;
  std::unique_ptr<AudioSinkTransferBuffer> output_transfer_buffer_;

  size_t input_buffer_size_;
  size_t output_buffer_size_;

  uint32_t accumulated_frames_used_{0};
  uint32_t accumulated_frames_generated_{0};

  bool pause_output_{false};

  AudioStreamInfo input_stream_info_;
  AudioStreamInfo output_stream_info_;

  std::unique_ptr<esp_audio_libs::resampler::Resampler> resampler_;
};

}  // namespace esphome::audio

#endif
