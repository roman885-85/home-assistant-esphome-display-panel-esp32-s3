#pragma once

#ifdef USE_ESP32

#include "preprocessor_settings.h"
#include "streaming_model.h"

#include "esphome/components/microphone/microphone_source.h"
#include "esphome/components/ring_buffer/ring_buffer.h"

#include "esphome/core/automation.h"
#include "esphome/core/component.h"
#include "esphome/components/duplex_i2s/pinned_task.h"

#include <atomic>
#include "esphome/core/defines.h"
#include "esphome/core/static_task.h"

#ifdef USE_OTA_STATE_LISTENER
#include "esphome/components/ota/ota_backend.h"
#endif

#include <freertos/event_groups.h>

#include <frontend.h>
#include <frontend_util.h>

namespace esphome::micro_wake_word {

enum State {
  STARTING,
  DETECTING_WAKE_WORD,
  STOPPING,
  STOPPED,
};

void set_diag(bool on);   // Панель HA (16.11, Т158): замір задачі слова в журнал раз на 2 с (консоль «ww diag 1|0»)

// Панель HA (16.11, Т158): задача слова закріплена за ядром — PinnedStaticTask (duplex_i2s/pinned_task.h)

class MicroWakeWord final : public Component
#ifdef USE_OTA_STATE_LISTENER
    ,
                            public ota::OTAGlobalStateListener
#endif
{
 public:
  // Панель HA (16.11, Т158): поки панель сама говорить — VAD не рахувати (вважати «голос є»). Поверх власного голосу панелі
  // він однаково бачить мову (у замірах «стоп» VAD не відкинув жодного разу), а процесор потрібен розпізнавачу.
  void set_vad_bypass(bool b) { this->vad_bypass_.store(b, std::memory_order_relaxed); }
  void setup() override;
  void loop() override;
  float get_setup_priority() const override;
  void dump_config() override;

#ifdef USE_OTA_STATE_LISTENER
  void on_ota_global_state(ota::OTAState state, float progress, uint8_t error, ota::OTAComponent *comp) override;
#endif

  void start();
  void stop();

  bool is_running() const { return this->state_ != State::STOPPED; }

  void set_features_step_size(uint8_t step_size) { this->features_step_size_ = step_size; }

  void set_microphone_source(microphone::MicrophoneSource *microphone_source) {
    this->microphone_source_ = microphone_source;
  }

  void set_stop_after_detection(bool stop_after_detection) { this->stop_after_detection_ = stop_after_detection; }

  void set_task_stack_in_psram(bool task_stack_in_psram) { this->task_stack_in_psram_ = task_stack_in_psram; }

  Trigger<std::string> *get_wake_word_detected_trigger() { return &this->wake_word_detected_trigger_; }

  void add_wake_word_model(WakeWordModel *model);

  /// @brief Додає модель слова-пробудження, завантажену під час роботи. Викликати лише з головного циклу.
  /// Якщо задача обчислення моделі працює, її призупиняють у безпечній точці до зміни списків моделей,
  /// тож задача ніколи не бачить напівоновленого вектора.
  /// Перед створенням моделі слід перевірити get_model_by_id(): WakeWordModel назавжди займає сховище
  /// налаштувань (preference backend), яке не звільняється під час знищення моделі, тож створити модель лише
  /// для того, щоб тут її відкинути, означає назавжди втратити частину внутрішньої пам'яті.
  /// @return True, якщо модель додано; false, якщо в неї немає дійсних даних, id дублюється або задачу
  /// не вдалося призупинити
  bool add_runtime_model(std::unique_ptr<WakeWordModel> model);

  /// @brief Видаляє завантажену під час роботи модель слова-пробудження й звільняє її інтерпретатор, арени та буфер.
  /// Викликати лише з головного циклу. Якщо задача обчислення моделі працює, її спершу призупиняють у безпечній
  /// точці, а події виявлення в черзі відкидають (вони тримають вказівники на модель, яку знищують).
  /// @return True, якщо модель видалено; false, якщо id не є завантаженою моделлю або задачу не вдалося призупинити
  bool remove_runtime_model(const std::string &model_id);

  /// @brief Повертає модель слова-пробудження з цим id (вкомпільовану чи завантажену) або nullptr, якщо такої немає.
  /// Викликати лише з головного циклу, бо remove_runtime_model() робить повернений вказівник недійсним.
  WakeWordModel *get_model_by_id(const std::string &model_id);

  /// @brief Повертає id усіх моделей, завантажених під час роботи. Викликати лише з головного циклу.
  std::vector<std::string> get_runtime_model_ids();

  /// @brief Повертає крок ознак (ms), на який налаштовано фронтенд. Завантажені моделі мають йому відповідати.
  uint8_t get_features_step_size() const { return this->features_step_size_; }

#ifdef USE_MICRO_WAKE_WORD_VAD
  void add_vad_model(const uint8_t *model_start, uint8_t probability_cutoff, size_t sliding_window_size,
                     size_t tensor_arena_size);

  // Для компонента голосового помічника: отримати стан VAD
  bool get_vad_state() { return this->vad_state_; }
#endif

  // Для компонента голосового помічника: дізнатися, які слова-пробудження доступні
  // Це вказівники на об'єкти WakeWordModel, тож компонент голосового помічника може вмикати й вимикати їх
  std::vector<WakeWordModel *> get_wake_words();

 protected:
  microphone::MicrophoneSource *microphone_source_{nullptr};
  Trigger<std::string> wake_word_detected_trigger_;
  State state_{State::STOPPED};

  std::weak_ptr<ring_buffer::RingBuffer> ring_buffer_;
  std::vector<WakeWordModel *> wake_word_models_;
  std::vector<std::unique_ptr<WakeWordModel>> runtime_models_;

#ifdef USE_MICRO_WAKE_WORD_VAD
  std::unique_ptr<VADModel> vad_model_;
  bool vad_state_{false};
#endif

  bool pending_start_{false};
  bool pending_stop_{false};

  bool stop_after_detection_;

  bool task_stack_in_psram_{false};

  uint8_t features_step_size_;

  // Аудіофронтенд генерує ознаки спектрограми
  struct FrontendConfig frontend_config_;
  struct FrontendState frontend_state_;

  // Керує зупинкою/станом задачі обчислення моделі
  EventGroupHandle_t event_group_;

  // Для надсилання повідомлень про стан моделей у головний цикл
  QueueHandle_t detection_queue_;

  PinnedStaticTask inference_task_;   // Панель HA (16.11, Т158): закріплена за ядром 1
  std::atomic<bool> vad_bypass_{false};   // Панель HA (16.11, Т158): поки панель говорить — VAD не рахувати

  static void inference_task(void *params);

  /// @brief Призупиняє задачу обчислення моделі
  void suspend_task_();
  /// @brief Відновлює роботу задачі обчислення моделі
  void resume_task_();

  /// @brief Ставить задачу обчислення моделі на паузу в безпечній точці (або перевіряє, що вона не працює), щоб
  /// списки моделей можна було змінювати з головного циклу. Після кожного успішного виклику — unlock_models_().
  /// @return True, якщо списки можна змінювати; false, якщо запущена задача так і не підтвердила запит паузи
  bool try_lock_models_();
  /// @brief Відпускає задачу обчислення моделі, поставлену на паузу успішним викликом try_lock_models_()
  void unlock_models_();

  void set_state_(State state);

  /// @brief Генерує ознаку спектрограми з вхідного буфера відліків звуку. Фронтенд буферизує відліки всередині,
  /// тож викликачі можуть подавати фрагменти довільного розміру; ознака з'являється лише тоді, коли накопичиться
  /// достатньо відліків, щоб заповнити повне вікно аналізу.
  /// @param audio_buffer (const int16_t *) Буфер із вхідними відліками звуку
  /// @param samples_available (size_t) Кількість відліків, доступних у вхідному буфері
  /// @param features_buffer (int8_t *) Буфер для згенерованої ознаки; дійсний, лише коли повертається true
  /// @param processed_samples (size_t *) Сюди записується кількість відліків, спожитих із вхідного буфера
  /// @return True, якщо згенеровано нову ознаку; false, якщо потрібно більше відліків
  bool generate_features_(const int16_t *audio_buffer, size_t samples_available,
                          int8_t features_buffer[PREPROCESSOR_FEATURE_SIZE], size_t *processed_samples);

  /// @brief Обробляє нові імовірності кожної моделі. Якщо виявлено якесь слово-пробудження, надсилає DetectionEvent
  /// до detection_queue_.
  void process_probabilities_();

  /// @brief Видаляє інтерпретатори TFLite кожної моделі й звільняє пам'ять арен тензорів.
  void unload_models_();

  /// @brief Виконує обчислення кожної моделі на нових ознаках спектрограми
  /// @param audio_features (int8_t *) Буфер із новими ознаками спектрограми
  /// @return True у разі успіху, false, якщо траплялися помилки
  bool update_model_probabilities_(const int8_t audio_features[PREPROCESSOR_FEATURE_SIZE]);
};

}  // namespace esphome::micro_wake_word

#endif  // USE_ESP32
