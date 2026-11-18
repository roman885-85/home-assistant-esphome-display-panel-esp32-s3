#pragma once

#ifdef USE_ESP32

#include "esphome/components/audio/audio.h"
#include "esphome/components/audio/audio_reader.h"
#include "esphome/components/audio/audio_decoder.h"
#include "esphome/components/ring_buffer/ring_buffer.h"
#include "esphome/components/speaker/speaker.h"

#include "esphome/core/static_task.h"
#include "esphome/components/duplex_i2s/pinned_task.h"

#include "esp_err.h"

#include <freertos/event_groups.h>
#include <freertos/queue.h>

namespace esphome::speaker {

// Внутрішні буфери приймача/джерела для зчитувача й декодера
static const size_t DEFAULT_TRANSFER_BUFFER_SIZE = 24 * 1024;

enum class AudioPipelineType : uint8_t {
  MEDIA,
  ANNOUNCEMENT,
};

enum class AudioPipelineState : uint8_t {
  STARTING_FILE,
  STARTING_URL,
  PLAYING,
  STOPPING,
  STOPPED,
  PAUSED,
  ERROR_READING,
  ERROR_DECODING,
};

enum class InfoErrorSource : uint8_t {
  READER = 0,
  DECODER,
};

enum class DecodingError : uint8_t {
  FAILED_HEADER = 0,
  INCOMPATIBLE_BITS_PER_SAMPLE,
  INCOMPATIBLE_CHANNELS,
};

// Для передавання інформації від кожної задачі.
struct InfoErrorEvent {
  InfoErrorSource source;
  optional<esp_err_t> err;
  optional<audio::AudioFileType> file_type;
  optional<audio::AudioStreamInfo> audio_stream_info;
  optional<DecodingError> decoding_err;
};

class AudioPipeline final {
 public:
  /// @param speaker Компонент динаміка ESPHome для виведення звуку конвеєра
  /// @param buffer_size Розмір буфера між зчитувачем і декодером у байтах
  /// @param task_stack_in_psram True, якщо стек задачі слід виділити в PSRAM, інакше false
  /// @param task_name Базова назва задачі FreeRTOS
  /// @param priority Пріоритет задачі FreeRTOS
  AudioPipeline(speaker::Speaker *speaker, size_t buffer_size, bool task_stack_in_psram, std::string base_name,
                UBaseType_t priority);

  /// @brief Запускає аудіоконвеєр для заданого URL медіа
  /// @param uri URL медіафайлу
  /// @return ESP_OK у разі успіху або відповідну помилку в разі невдачі
  void start_url(const std::string &uri);

  /// @brief Запускає аудіоконвеєр для заданого вказівника на AudioFile
  /// @param audio_file вказівник на об'єкт AudioFile
  /// @return ESP_OK у разі успіху або відповідну помилку в разі невдачі
  void start_file(const audio::AudioFile *audio_file);

  /// @brief Зупиняє конвеєр. Надсилає сигнал зупинки кожній задачі (якщо вона працює) і очищає кільцеві буфери.
  /// @return ESP_OK у разі успіху або ESP_ERR_TIMEOUT, якщо задачі не повідомили про зупинку
  esp_err_t stop();

  /// @brief Обробляє стан аудіоконвеєра на основі info_error_queue_ і event_group_. Створює й зупиняє
  /// задачі конвеєра. Його треба регулярно викликати, щоб оновлювати внутрішній стан конвеєра.
  /// @return AudioPipelineState
  AudioPipelineState process_state();

  /// @brief Призупиняє всі запущені задачі
  void suspend_tasks();
  /// @brief Відновлює всі запущені задачі
  void resume_tasks();

  uint32_t get_playback_ms() { return this->playback_ms_; }

  void set_pause_state(bool pause_state);

 protected:
  /// @brief Виділяє групу подій і чергу інформації та помилок.
  /// @return ESP_OK у разі успіху або ESP_ERR_NO_MEM, якщо не вдалося виділити всі частини
  esp_err_t allocate_communications_();

  /// @brief Спільний код запуску конвеєра незалежно від того, чи джерело — файл, чи URL.
  /// @return ESP_OK у разі успіху або відповідну помилку в разі невдачі
  esp_err_t start_tasks_();

  std::string base_name_;
  UBaseType_t priority_;

  uint32_t playback_ms_{0};

  bool hard_stop_{false};
  bool is_playing_{false};
  bool is_finishing_{false};
  bool pause_state_{false};
  bool task_stack_in_psram_;

  // Стан відкладеного запуску файлу: щоб конвеєр повністю зупинився, перш ніж пробувати запустити наступний файл
  bool pending_url_{false};
  bool pending_file_{false};

  speaker::Speaker *speaker_{nullptr};

  std::string current_uri_{};
  const audio::AudioFile *current_audio_file_{nullptr};

  audio::AudioFileType current_audio_file_type_;
  audio::AudioStreamInfo current_audio_stream_info_;

  size_t buffer_size_;           // Кільцевий буфер між зчитувачем і декодером
  size_t transfer_buffer_size_;  // Внутрішні буфери джерела/приймача для зчитувача звуку й декодера

  std::weak_ptr<ring_buffer::RingBuffer> raw_file_ring_buffer_;

  // Базове керування/стан трьох задач
  EventGroupHandle_t event_group_{nullptr};

  // Приймає від трьох задач докладні відомості (тип файлу, параметри потоку, передискретизація) або конкретні помилки
  QueueHandle_t info_error_queue_{nullptr};

  // Читає медіафайл із флеш-пам'яті або за URL
  static void read_task(void *params);
  PinnedStaticTask read_task_;   // Панель HA (16.11, Т158): ядро 0

  // Декодує медіафайл у звук PCM
  static void decode_task(void *params);
  PinnedStaticTask decode_task_;   // Панель HA (16.11, Т158): ядро 0
};

}  // namespace esphome::speaker

#endif
