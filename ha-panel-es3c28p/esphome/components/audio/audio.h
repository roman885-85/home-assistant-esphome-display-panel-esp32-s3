#pragma once

#include "esphome/core/defines.h"
#include "esphome/core/helpers.h"  // для ESPDEPRECATED

#include <cstddef>
#include <cstdint>

namespace esphome::audio {

class AudioStreamInfo {
  /* Клас, що зберігає важливі параметри аудіопотоку й надає допоміжні функції для перетворення між
   * різними одиницями виміру звуку.
   *
   *  - Відлік (sample) — одиниця звуку для одного каналу.
   *  - Кадр (frame) — одиниця звуку з відліком для кожного каналу.
   *
   * Загалом перетворення між байтами, відліками й кадрами не дає похибок округлення, якщо основною одиницею
   * під час передавання аудіоданих є кадри. Тривалості для деяких частот дискретизації можуть округлюватися,
   * наприклад для 44.1 KHz. Для точності слід використовувати функцію ``frames_to_milliseconds_with_remainder``:
   * вона враховує остачу, а не просто ігнорує округлення.
   */
 public:
  AudioStreamInfo()
      : AudioStreamInfo(16, 1, 16000){};  // Типові значення — історичні для аудіокомпонентів ESPHome
  AudioStreamInfo(uint8_t bits_per_sample, uint8_t channels, uint32_t sample_rate);

  uint8_t get_bits_per_sample() const { return this->bits_per_sample_; }
  uint8_t get_channels() const { return this->channels_; }
  uint32_t get_sample_rate() const { return this->sample_rate_; }

  /// @brief Перетворює байти на тривалість у мілісекундах.
  /// @param bytes Кількість байтів для перетворення
  /// @return Тривалість (у мілісекундах) звуку, що вміщується в `bytes` байтах. Для деяких частот дискретизації
  ///         або значень `bytes` може округлюватися вниз.
  uint32_t bytes_to_ms(size_t bytes) const {
    return bytes * 1000 / (this->sample_rate_ * this->bytes_per_sample_ * this->channels_);
  }

  /// @brief Перетворює байти на кадри.
  /// @param bytes Кількість байтів для перетворення
  /// @return Кількість кадрів звуку в `bytes` байтах.
  uint32_t bytes_to_frames(size_t bytes) const { return (bytes / (this->bytes_per_sample_ * this->channels_)); }

  /// @brief Перетворює байти на відліки.
  /// @param bytes Кількість байтів для перетворення
  /// @return Кількість відліків звуку в `bytes` байтах.
  uint32_t bytes_to_samples(size_t bytes) const { return (bytes / this->bytes_per_sample_); }

  /// @brief Перетворює кадри на байти.
  /// @param frames Кількість кадрів для перетворення.
  /// @return Кількість байтів, яку займають `frames` кадрів звуку.
  size_t frames_to_bytes(uint32_t frames) const { return frames * this->bytes_per_sample_ * this->channels_; }

  /// @brief Перетворює відліки на байти.
  /// @param samples Кількість відліків для перетворення.
  /// @return Кількість байтів, яку займають `samples` відліків звуку.
  size_t samples_to_bytes(uint32_t samples) const { return samples * this->bytes_per_sample_; }

  /// @brief Перетворює тривалість на кадри.
  /// @param ms Тривалість у мілісекундах
  /// @return Кількість кадрів у `ms` мілісекундах звуку. Для деяких частот дискретизації може округлюватися вниз.
  uint32_t ms_to_frames(uint32_t ms) const { return (ms * this->sample_rate_) / 1000; }

  /// @brief Перетворює тривалість на відліки.
  /// @param ms Тривалість у мілісекундах
  /// @return Кількість відліків у `ms` мілісекундах звуку. Для деяких частот дискретизації може округлюватися вниз.
  uint32_t ms_to_samples(uint32_t ms) const { return (ms * this->channels_ * this->sample_rate_) / 1000; }

  /// @brief Перетворює тривалість на байти. Для деяких частот дискретизації може округлюватися вниз.
  /// @param ms Тривалість у мілісекундах
  /// @return Кількість байтів у `ms` мілісекундах звуку. Для деяких частот дискретизації може округлюватися вниз.
  size_t ms_to_bytes(uint32_t ms) const {
    return (ms * this->bytes_per_sample_ * this->channels_ * this->sample_rate_) / 1000;
  }

  /// @brief Обчислює тривалість у мікросекундах, що відповідає заданій кількості кадрів.
  /// @param frames Кількість кадрів звуку
  /// @return Тривалість `frames` кадрів у мікросекундах. Для деяких частот дискретизації може бути трохи неточною
  ///         через округлення під час цілочисельного ділення.
  uint32_t frames_to_microseconds(uint32_t frames) const;

  /// @brief Обчислює тривалість у мілісекундах, що відповідає заданій кількості кадрів. Щоб похибки
  /// округлення не накопичувалися, після перетворення записує в `frames` остачу.
  /// @param frames Вказівник на uint32_t з кількістю кадрів звуку. Замінюється остачею.
  /// @return Тривалість `frames` кадрів у мілісекундах. Через округлення завжди менша за справжнє значення
  ///         або дорівнює йому.
  uint32_t frames_to_milliseconds_with_remainder(uint32_t *frames) const;

  // Оператори порівняння класу
  bool operator==(const AudioStreamInfo &rhs) const;
  bool operator!=(const AudioStreamInfo &rhs) const { return !operator==(rhs); }

 protected:
  uint8_t bits_per_sample_;
  uint8_t channels_;
  uint32_t sample_rate_;

  // Найбільший спільний дільник 1000 ms = 1 секунда та частоти дискретизації. Потрібен, щоб похибка не
  // накопичувалася під час перетворення кадрів на тривалість. Обчислюється в конструкторі.
  uint32_t ms_sample_rate_gcd_;

  // Коефіцієнт перетворення, виведений із кількості бітів на відлік. Припускає, що аудіодані вирівняні по байту.
  // Обчислюється в конструкторі.
  size_t bytes_per_sample_;
};

enum class AudioFileType : uint8_t {
  NONE = 0,
#ifdef USE_AUDIO_FLAC_SUPPORT
  FLAC,
#endif
#ifdef USE_AUDIO_MP3_SUPPORT
  MP3,
#endif
#ifdef USE_AUDIO_OPUS_SUPPORT
  OPUS,
#endif
#ifdef USE_AUDIO_WAV_SUPPORT
  WAV,
#endif
};

struct AudioFile {
  const uint8_t *data;
  size_t length;
  AudioFileType file_type;
};

/// @brief Допоміжна функція: перетворює тип файлу на рядок const char
/// @param file_type
/// @return Вказівник const char на зрозумілу назву типу файлу
const char *audio_file_type_to_string(AudioFileType file_type);

/// @brief Визначає тип аудіофайлу за значенням заголовка Content-Type і/або розширенням у URL.
/// Спершу пробує Content-Type, потім — розширення в URL. Будь-який із параметрів може бути null.
/// @param content_type Значення заголовка Content-Type (може бути null або порожнім)
/// @param url URL, у якому шукати розширення файлу (може бути null або порожнім)
/// @return Визначений AudioFileType або NONE, якщо тип невідомий
AudioFileType detect_audio_file_type(const char *content_type, const char *url);

/// @brief Масштабує відліки звуку з фіксованою комою Q15. Якщо audio_samples == output_buffer, масштабує на місці.
/// @param audio_samples Відліки звуку PCM int16
/// @param output_buffer Буфер для масштабованих відліків
/// @param scale_factor Коефіцієнт масштабування з фіксованою комою Q15
/// @param samples_to_scale Кількість відліків для масштабування
// Прибрати до версії 2026.12.0
ESPDEPRECATED("Use esp_audio_libs::gain::apply() (from <gain.h>) instead. Removed in 2026.12.0.", "2026.6.0")
void scale_audio_samples(const int16_t *audio_samples, int16_t *output_buffer, int16_t scale_factor,
                         size_t samples_to_scale);

/// @brief Розпаковує квантований відлік звуку в число з фіксованою комою Q31.
/// @param data Вказівник на масив uint8_t з відліком звуку
/// @param bytes_per_sample Кількість байтів на відлік
/// @return Відлік у форматі Q31
inline int32_t unpack_audio_sample_to_q31(const uint8_t *data, size_t bytes_per_sample) {
  int32_t sample = 0;
  if (bytes_per_sample == 1) {
    sample |= data[0] << 24;
  } else if (bytes_per_sample == 2) {
    sample |= data[0] << 16;
    sample |= data[1] << 24;
  } else if (bytes_per_sample == 3) {
    sample |= data[0] << 8;
    sample |= data[1] << 16;
    sample |= data[2] << 24;
  } else if (bytes_per_sample == 4) {
    sample |= data[0];
    sample |= data[1] << 8;
    sample |= data[2] << 16;
    sample |= data[3] << 24;
  }

  return sample;
}

/// @brief Пакує число з фіксованою комою Q31 у відлік звуку із заданою кількістю байтів на відлік.
/// Пакуються старші біти — дизеринг не застосовується.
/// @param sample Число з фіксованою комою Q31 для пакування
/// @param data Вказівник на масив, куди записати дані
/// @param bytes_per_sample Кількість байтів на відлік в аудіоданих
inline void pack_q31_as_audio_sample(int32_t sample, uint8_t *data, size_t bytes_per_sample) {
  if (bytes_per_sample == 1) {
    data[0] = static_cast<uint8_t>(sample >> 24);
  } else if (bytes_per_sample == 2) {
    data[0] = static_cast<uint8_t>(sample >> 16);
    data[1] = static_cast<uint8_t>(sample >> 24);
  } else if (bytes_per_sample == 3) {
    data[0] = static_cast<uint8_t>(sample >> 8);
    data[1] = static_cast<uint8_t>(sample >> 16);
    data[2] = static_cast<uint8_t>(sample >> 24);
  } else if (bytes_per_sample == 4) {
    data[0] = static_cast<uint8_t>(sample);
    data[1] = static_cast<uint8_t>(sample >> 8);
    data[2] = static_cast<uint8_t>(sample >> 16);
    data[3] = static_cast<uint8_t>(sample >> 24);
  }
}

}  // namespace esphome::audio
