#pragma once

#ifdef USE_ESP32

#include <atomic>
#include "audio.h"
#include "audio_transfer_buffer.h"

#include "esphome/components/ring_buffer/ring_buffer.h"

#include "esp_err.h"

#include <esp_http_client.h>

namespace esphome::audio {

// підміна адреси звуку (api_tunnel: поза домом — зовнішня адреса HA замість homeassistant.local)
extern std::string (*audio_url_hook)(const std::string &);
// Т105 (14.11): довжина (Content-Length) останнього відкритого за адресою звуку: 0 — невідома (потік радіо, озвучка «на льоту»),
// більше — файл, що скінчиться. Режим радіо так відрізняє «файл дограв» від «потік обірвався».
extern std::atomic<int64_t> audio_last_content_length;
// 18.11 (Т170, крок 5 — медіатека на карті): файл із карти — адреса «file:///sd/Музика/пісня.mp3»; «#o=12345» у кінці —
// почати з цього байта (закладка аудіокниги, повернення після оголошення; лише MP3 — декодер сам знаходить наступний кадр,
// FLAC/WAV — з початку). Скільки байтів останнього відкритого файлу вже прочитано й скільки в ньому всього — для ходу й закладок
// (прочитане трохи попереду звуку: у буферах кілька секунд)
extern std::atomic<int64_t> audio_file_pos, audio_file_size;

enum class AudioReaderState : uint8_t {
  READING = 0,  // Є ще дані для читання
  FINISHED,     // Усі дані прочитано й передано
  FAILED,       // Сталася помилка
};

class AudioReader {
  /*
   * @brief Клас, що забезпечує читання сирого аудіофайлу.
   * Файли можна читати з флеш-пам'яті (у структурі AudioFile) або з джерела http.
   * Дані файлу надсилаються до кільцевого буфера-приймача.
   */
 public:
  /// @brief Створює об'єкт AudioReader.
  /// Буфер передачі тут не виділяється — лише за потреби (джерело http) у функції start.
  /// @param buffer_size Розмір буфера передачі в байтах.
  AudioReader(size_t buffer_size) : buffer_size_(buffer_size) {}
  ~AudioReader();

  /// @brief Додає кільцевий буфер-приймач для аудіоданих. Бере його у спільне володіння через shared_ptr
  /// @param output_ring_buffer weak_ptr на shared_ptr кільцевого буфера-приймача, через який передається володіння
  /// @return  ESP_OK у разі успіху, інакше ESP_ERR_INVALID_STATE
  esp_err_t add_sink(const std::weak_ptr<ring_buffer::RingBuffer> &output_ring_buffer);

  /// @brief Починає читати аудіофайл із джерела http. Буфер передачі виділяється тут.
  /// @param uri Веб-адреса файлу http.
  /// @param file_type Змінна AudioFileType (передається за посиланням), що вказує тип файлу, який читається.
  /// @return ESP_OK у разі успіху, інакше код ESP_ERR*.
  esp_err_t start(const std::string &uri, AudioFileType &file_type);

  /// @brief Починає читати аудіофайл із флеш-пам'яті. Буфер передачі не виділяється.
  /// @param audio_file Структура AudioFile, що містить файл.
  /// @param file_type Змінна AudioFileType (передається за посиланням), що вказує тип файлу, який читається.
  /// @return ESP_OK
  esp_err_t start(const AudioFile *audio_file, AudioFileType &file_type);

  /// @brief Читає нові дані файлу з джерела й надсилає до кільцевого буфера-приймача.
  /// @return AudioReaderState
  AudioReaderState read();

 protected:
  /// @brief Стежить за подіями клієнта http, щоб спробувати визначити тип файлу за заголовком Content-Type
  static esp_err_t http_event_handler(esp_http_client_event_t *evt);

  AudioReaderState file_read_();
  AudioReaderState http_read_();
  esp_err_t card_start_(const std::string &uri, AudioFileType &file_type);   // «file://…» — файл із карти (VFS /sd)
  AudioReaderState card_read_();
  int card_fd_{-1};
  bool card_eof_{false};

  std::shared_ptr<ring_buffer::RingBuffer> file_ring_buffer_;
  std::unique_ptr<AudioSinkTransferBuffer> output_transfer_buffer_;
  void cleanup_connection_();

  size_t buffer_size_;
  uint32_t last_data_read_ms_;
  uint32_t t_open_ms_{0};   // мітки часу для журналу (07.11)
  bool t_first_logged_{false};

  esp_http_client_handle_t client_{nullptr};

  const AudioFile *current_audio_file_{nullptr};
  AudioFileType audio_file_type_{AudioFileType::NONE};
  const uint8_t *file_current_{nullptr};
};
}  // namespace esphome::audio

#endif
