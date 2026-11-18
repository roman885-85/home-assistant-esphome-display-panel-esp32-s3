#pragma once

#ifdef USE_ESP32

#include "preprocessor_settings.h"
#include "model_data.h"

#include "esphome/core/preferences.h"

#include <memory>
#include <tensorflow/lite/core/c/common.h>
#include <tensorflow/lite/micro/micro_interpreter.h>
#include <tensorflow/lite/micro/micro_mutable_op_resolver.h>

namespace esphome::micro_wake_word {

static const uint8_t MIN_SLICES_BEFORE_DETECTION = 100;
static const uint32_t STREAMING_MODEL_VARIABLE_ARENA_SIZE = 1024;

struct DetectionEvent {
  std::string *wake_word;
  bool detected;
  bool partially_detection;  // Задається, якщо остання імовірність перевищила поріг, а середнє за ковзним вікном
                             // ще ні
  uint8_t max_probability;
  uint8_t average_probability;
  bool blocked_by_vad = false;
};

class StreamingModel {
 public:
  // Завантажені моделі живуть у купі й знищуються під час роботи пристрою, тож звільнення арен не може залежати
  // від того, чи власник спершу викликав unload_model(). unload_model() не віртуальний, повторний виклик безпечний.
  virtual ~StreamingModel() { this->unload_model(); }

  virtual void log_model_config() = 0;
  virtual DetectionEvent determine_detected() = 0;

  // Обчислює модель на заданих ознаках.
  //  - Якщо модель увімкнено, але не завантажено, завантажує її
  //  - Якщо модель вимкнено, але завантажено, — лише пропускає її (Панель HA, 16.11.2026, Т158: не вивантажує, щоб
  //    повторне ввімкнення не коштувало до 0,9 с завантаження посеред звуку; див. streaming_model.cpp)
  // Повертає true у разі успіху або false, якщо сталася помилка
  bool perform_streaming_inference(const int8_t features[PREPROCESSOR_FEATURE_SIZE]);

  /// @brief Встановлює всі recent_streaming_probabilities у 0 і скидає лічильник вікон ігнорування
  void reset_probabilities();

  /// @brief Знищує інтерпретатор TFLite і звільняє пам'ять арен тензорів і змінних
  void unload_model();

  /// @brief Вмикає модель. Наступний виклик performing_streaming_inference її завантажить.
  virtual void enable() { this->enabled_ = true; }

  /// @brief Вимикає модель. Наступний виклик perform_streaming_inference лише пропускатиме її (модель лишається в пам'яті).
  virtual void disable() { this->enabled_ = false; }

  /// @brief Повертає true, якщо модель увімкнено.
  bool is_enabled() const { return this->enabled_; }

  /// @brief Повертає true, якщо модель має придатні дані. Модель без них ніколи не можна завантажити чи запустити.
  bool has_model_data() const { return this->model_start_ != nullptr; }

  bool get_unprocessed_probability_status() const { return this->unprocessed_probability_status_; }

  // Квантовані пороги імовірності: 0.0 - 1.0 відображаються на 0 - 255
  uint8_t get_default_probability_cutoff() const { return this->default_probability_cutoff_; }
  uint8_t get_probability_cutoff() const { return this->probability_cutoff_; }
  void set_probability_cutoff(uint8_t probability_cutoff) { this->probability_cutoff_ = probability_cutoff; }

 protected:
  /// @brief Виділяє арени тензорів і змінних та налаштовує інтерпретатор моделі
  /// @return True у разі успіху, інакше false
  bool load_model_();
  /// @brief Визначає справжній потрібний розмір арени тензорів пробними виділеннями.
  /// Спершу пробує розмір із маніфесту, у разі невдачі — 2x.
  /// @return Потрібний розмір арени, округлений угору до вирівнювання 16 байтів, або 0 у разі невдачі.
  size_t probe_arena_size_();
  /// @brief Повертає true, якщо операції TensorFlow потокової моделі успішно зареєстровано
  bool register_streaming_ops_(tflite::MicroMutableOpResolver<20> &op_resolver);

  tflite::MicroMutableOpResolver<20> streaming_op_resolver_;

  bool loaded_{false};
  bool idle_loaded_{false};   // Панель HA (16.11, Т158): вимкнена, але лишилась у пам'яті (вмикається миттєво)
  bool enabled_{true};
  bool tensor_arena_size_probed_{false};
  bool unprocessed_probability_status_{false};
  uint8_t current_stride_step_{0};
  int16_t ignore_windows_{-MIN_SLICES_BEFORE_DETECTION};

  uint8_t default_probability_cutoff_;
  uint8_t probability_cutoff_;
  size_t sliding_window_size_;

  size_t last_n_index_{0};
  size_t tensor_arena_size_;
  std::vector<uint8_t> recent_streaming_probabilities_;

  const uint8_t *model_start_{nullptr};
  uint8_t *tensor_arena_{nullptr};
  uint8_t *var_arena_{nullptr};
  std::unique_ptr<tflite::MicroInterpreter> interpreter_;
  tflite::MicroResourceVariables *mrv_{nullptr};
  tflite::MicroAllocator *ma_{nullptr};
};

class WakeWordModel final : public StreamingModel {
 public:
  /// @brief Створює об'єкт моделі слова-пробудження з даними моделі, заданими під час компіляції
  /// @param id (std::string) ідентифікатор цієї моделі
  /// @param model_start (const uint8_t *) вказівник на початок FlatBuffer TFLite моделі
  /// @param default_probability_cutoff (uint8_t) поріг імовірності, з якого вважаємо, що слово-пробудження сказано
  /// @param sliding_window_average_size (size_t) довжина ковзного вікна, за яким рахується ковзне середнє
  ///                                    імовірності
  /// @param wake_word (std::string) Зрозуміла назва слова-пробудження
  /// @param tensor_arena_size (size_t) Розмір арени тензорів у байтах для виділення
  /// @param default_enabled (bool) Якщо true, модель буде типово ввімкнена під час першого запуску
  /// @param internal_only (bool) Якщо true, модель не показується в HomeAssistant як доступна модель
  WakeWordModel(const std::string &id, const uint8_t *model_start, uint8_t default_probability_cutoff,
                size_t sliding_window_average_size, const std::string &wake_word, size_t tensor_arena_size,
                bool default_enabled, bool internal_only);

  /// @brief Створює об'єкт моделі слова-пробудження із завантаженою під час роботи моделлю
  /// @param id (std::string) ідентифікатор цієї моделі
  /// @param model_data (std::shared_ptr<ModelData>) дескриптор-власник буфера завантаженої моделі; має бути дійсним
  /// @param default_probability_cutoff (uint8_t) поріг імовірності, з якого вважаємо, що слово-пробудження сказано
  /// @param sliding_window_average_size (size_t) довжина ковзного вікна, за яким рахується ковзне середнє
  ///                                    імовірності
  /// @param wake_word (std::string) Зрозуміла назва слова-пробудження
  /// @param trained_languages (std::vector<std::string>) Мови, на яких навчено модель
  /// @param tensor_arena_size (size_t) Розмір арени тензорів у байтах для виділення
  WakeWordModel(const std::string &id, std::shared_ptr<ModelData> model_data, uint8_t default_probability_cutoff,
                size_t sliding_window_average_size, const std::string &wake_word,
                std::vector<std::string> trained_languages, size_t tensor_arena_size);

  // model_data_ — член цього класу, тож його знищують раніше, ніж виконається ~StreamingModel(). Вивантажуємо тут,
  // поки буфер ще живий, щоб інтерпретатор ніколи не руйнувався поверх звільнених даних моделі.
  ~WakeWordModel() override { this->unload_model(); }

  void log_model_config() override;

  /// @brief Перевіряє наявність слова-пробудження, порівнюючи середню імовірність у ковзному вікні з порогом
  /// імовірності
  /// @return True, якщо слово-пробудження виявлено, інакше false
  DetectionEvent determine_detected() override;

  const std::string &get_id() const { return this->id_; }
  const std::string &get_wake_word() const { return this->wake_word_; }

  void add_trained_language(const std::string &language) { this->trained_languages_.push_back(language); }
  const std::vector<std::string> &get_trained_languages() const { return this->trained_languages_; }

  /// @brief Вмикає модель і зберігає стан у флеш. Наступний виклик performing_streaming_inference її завантажить.
  void enable() override;

  /// @brief Вимикає модель і зберігає стан у флеш. Далі perform_streaming_inference лише пропускатиме її (лишається в пам'яті).
  void disable() override;

  bool get_internal_only() { return this->internal_only_; }

 protected:
  // Зберігається для моделей, завантажених під час роботи, щоб буфер моделі жив стільки, скільки сама модель.
  // Для вкомпільованих моделей — null (їхні дані лежать у флеш-пам'яті).
  std::shared_ptr<ModelData> model_data_;

  std::string id_;
  std::string wake_word_;
  std::vector<std::string> trained_languages_;

  bool internal_only_;

  ESPPreferenceObject pref_;
};

class VADModel final : public StreamingModel {
 public:
  VADModel(const uint8_t *model_start, uint8_t default_probability_cutoff, size_t sliding_window_size,
           size_t tensor_arena_size);

  void log_model_config() override;

  /// @brief Перевіряє наявність голосу, порівнюючи максимальну імовірність у ковзному вікні з порогом
  /// імовірності
  /// @return True, якщо голос виявлено, інакше false
  DetectionEvent determine_detected() override;
};

}  // namespace esphome::micro_wake_word

#endif
