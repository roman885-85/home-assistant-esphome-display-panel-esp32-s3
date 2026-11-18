#include "micro_wake_word.h"

#ifdef USE_ESP32

#include "esphome/core/application.h"
#include "esphome/core/hal.h"
#include "esphome/core/helpers.h"
#include "esphome/core/log.h"

#include "esphome/components/audio/audio_transfer_buffer.h"

#include <algorithm>
#include <atomic>
#include <esp_timer.h>

#ifdef USE_OTA
#include "esphome/components/ota/ota_backend.h"
#endif

namespace esphome::micro_wake_word {

static const char *const TAG = "micro_wake_word";

// Панель HA ES3C28P (16.11.2026, Т158 — «Стоп» під час оголошення не чути): замір задачі слова — чи встигає вона за
// мікрофоном. За вікно 2 с: скільки кроків-ознак (треба ~200: крок 10 мс), час на ознаки й на моделі, найдовший крок
// (якщо задачу витіснили посеред кроку — він довгий), найвище наповнення буфера, найдовша пауза на зміну моделей,
// скидання буфера. У журнал — коли були скидання або увімкнено консоллю «ww diag 1».
struct Diag {
  std::atomic<uint32_t> n_feat{0}, us_front{0}, us_model{0}, us_max{0}, rb_max{0}, pause_max{0}, n_reset{0};
  // 16.11 (власник: «стоп сработал только когда я начал кричать команду вплотную к модулю»): наскільки модель «стоп»
  // була певна за вікно (середня за ковзним вікном і миттєва, ×255), її поріг і скільки разів її «так» відкинув VAD
  std::atomic<uint32_t> stop_avg{0}, stop_max{0}, stop_cut{0}, stop_vad{0}, stop_on{0};
};
static Diag g_diag;
static bool g_diag_on = false;
static uint32_t g_diag_t = 0;
static void diag_max(std::atomic<uint32_t> &a, uint32_t v) {
  uint32_t o = a.load(std::memory_order_relaxed);
  while (v > o && !a.compare_exchange_weak(o, v, std::memory_order_relaxed)) {
  }
}
void set_diag(bool on) { g_diag_on = on; }

static const ssize_t DETECTION_QUEUE_LENGTH = 5;

static const size_t DATA_TIMEOUT_MS = 50;

// Панель HA ES3C28P (13.11.2026, Т105 — єдина зміна в цій копії штатного компонента ESPHome 2026.10.1): 640 мс замість 120.
// Поки грає радіо (MP3 44,1 кГц стерео + віднімання луни), задача слова отримує процесор ривками: варто їй не встигнути
// 120 мс — буфер скидався («Not enough free bytes in ring buffer», ~30 разів на хвилину) і слово-пробудження в цю мить
// не чулось. Більший буфер ці ривки переживає: звук не губиться, слово розпізнається з затримкою до пів секунди.
static const uint32_t RING_BUFFER_DURATION_MS = 640;

#ifdef CONFIG_IDF_TARGET_ESP32P4
// Ядра (kernels) esp-nn для ESP32-P4, оптимізовані під PIE (наприклад, depthwise_conv_s8_ch1_pie), потребують
// значно більшого стека, ніж інші варіанти, і з 3072 спричиняють збої захисту стека.
static const uint32_t INFERENCE_TASK_STACK_SIZE = 8192;
#else
// Панель HA (16.11, Т158): 4096 замість 3072 — «tasks» показав запас лише 460 Б (стек у PSRAM, пам'яті не шкода)
static const uint32_t INFERENCE_TASK_STACK_SIZE = 4096;
#endif
// Панель HA (16.11, Т158): ядро 1 (вільне на ~79 %: там лише звук duplex_i2s/duplex_aec з вищими пріоритетами й головний
// цикл), пріоритет 1 — нарівні з головним циклом: ділять ядро по черзі, сторож задач не спрацює, навіть якщо слово не
// встигає (10.11 з пріоритетом 3 на ядрі 1 — спрацьовував). Екран (pui) — на ядрі 0, слову більше не заважає.
static const UBaseType_t INFERENCE_TASK_PRIORITY = 1;
static const BaseType_t INFERENCE_TASK_CORE = 1;

// PinnedStaticTask::create_pinned — у duplex_i2s/pinned_task.h (спільна з аудіоконвеєром)

enum EventGroupBits : uint32_t {
  COMMAND_STOP = (1 << 0),               // Сигнал задачі обчислення моделі: зупинитися
  COMMAND_RESET_RING_BUFFER = (1 << 1),  // Сигнал задачі обчислення моделі: відкинути буферизований звук
  COMMAND_PAUSE_MODELS = (1 << 2),       // Просить задачу обчислення моделі стати на паузу в безпечній точці, щоб
                                         // списки моделей можна було змінювати з головного циклу

  TASK_STARTING = (1 << 3),
  TASK_RUNNING = (1 << 4),
  TASK_STOPPING = (1 << 5),
  TASK_STOPPED = (1 << 6),

  MODELS_PAUSED = (1 << 7),          // Задача обчислення моделі підтверджує паузу й не тримає ітераторів
  COMMAND_RESUME_MODELS = (1 << 8),  // Головний цикл дозволяє задачі обчислення моделі продовжити перебір

  ERROR_MEMORY = (1 << 9),
  ERROR_INFERENCE = (1 << 10),

  WARNING_FULL_RING_BUFFER = (1 << 13),
  WARNING_MODELS_RESUME_TIMEOUT = (1 << 14),  // Призупинена задача обчислення моделі не дочекалася продовження

  ERROR_BITS = ERROR_MEMORY | ERROR_INFERENCE,
  ALL_BITS = 0xfffff,  // У групі подій доступно всього 24 біти
};

// Скільки головний цикл чекає, доки задача обчислення моделі підтвердить запит паузи, перш ніж відступитися.
// Задача перевіряє команду на початку свого циклу, який виконується щонайменше раз на DATA_TIMEOUT_MS.
static const uint32_t MODELS_PAUSE_TIMEOUT_MS = 500;
// Скільки призупинена задача обчислення моделі чекає продовження, перш ніж сама перевірити знову. Спливає лише
// тоді, коли головний цикл покинув узгодження (напр. першим вичерпав тайм-аут), тож відновлення досить обмежити в часі.
static const uint32_t MODELS_RESUME_TIMEOUT_MS = 1000;

float MicroWakeWord::get_setup_priority() const { return setup_priority::AFTER_CONNECTION; }

static const LogString *micro_wake_word_state_to_string(State state) {
  switch (state) {
    case State::STARTING:
      return LOG_STR("STARTING");
    case State::DETECTING_WAKE_WORD:
      return LOG_STR("DETECTING_WAKE_WORD");
    case State::STOPPING:
      return LOG_STR("STOPPING");
    case State::STOPPED:
      return LOG_STR("STOPPED");
    default:
      return LOG_STR("UNKNOWN");
  }
}

void MicroWakeWord::dump_config() {
  ESP_LOGCONFIG(TAG, "microWakeWord:");
  ESP_LOGCONFIG(TAG, "  models:");
  for (auto &model : this->wake_word_models_) {
    model->log_model_config();
  }
#ifdef USE_MICRO_WAKE_WORD_VAD
  this->vad_model_->log_model_config();
#endif
}

void MicroWakeWord::setup() {
  this->frontend_config_.window.size_ms = FEATURE_DURATION_MS;
  this->frontend_config_.window.step_size_ms = this->features_step_size_;
  this->frontend_config_.filterbank.num_channels = PREPROCESSOR_FEATURE_SIZE;
  this->frontend_config_.filterbank.lower_band_limit = FILTERBANK_LOWER_BAND_LIMIT;
  this->frontend_config_.filterbank.upper_band_limit = FILTERBANK_UPPER_BAND_LIMIT;
  this->frontend_config_.noise_reduction.smoothing_bits = NOISE_REDUCTION_SMOOTHING_BITS;
  this->frontend_config_.noise_reduction.even_smoothing = NOISE_REDUCTION_EVEN_SMOOTHING;
  this->frontend_config_.noise_reduction.odd_smoothing = NOISE_REDUCTION_ODD_SMOOTHING;
  this->frontend_config_.noise_reduction.min_signal_remaining = NOISE_REDUCTION_MIN_SIGNAL_REMAINING;
  this->frontend_config_.pcan_gain_control.enable_pcan = PCAN_GAIN_CONTROL_ENABLE_PCAN;
  this->frontend_config_.pcan_gain_control.strength = PCAN_GAIN_CONTROL_STRENGTH;
  this->frontend_config_.pcan_gain_control.offset = PCAN_GAIN_CONTROL_OFFSET;
  this->frontend_config_.pcan_gain_control.gain_bits = PCAN_GAIN_CONTROL_GAIN_BITS;
  this->frontend_config_.log_scale.enable_log = LOG_SCALE_ENABLE_LOG;
  this->frontend_config_.log_scale.scale_shift = LOG_SCALE_SCALE_SHIFT;

  this->event_group_ = xEventGroupCreate();
  if (this->event_group_ == nullptr) {
    ESP_LOGE(TAG, "Failed to create event group");
    this->mark_failed();
    return;
  }

  this->detection_queue_ = xQueueCreate(DETECTION_QUEUE_LENGTH, sizeof(DetectionEvent));
  if (this->detection_queue_ == nullptr) {
    ESP_LOGE(TAG, "Failed to create detection event queue");
    this->mark_failed();
    return;
  }

  this->microphone_source_->add_data_callback([this](const std::vector<uint8_t> &data) {
    if (this->state_ == State::STOPPED) {
      return;
    }
    std::shared_ptr<ring_buffer::RingBuffer> temp_ring_buffer = this->ring_buffer_.lock();
    if (temp_ring_buffer != nullptr) {
      // Запис лише з боку виробника: стан споживача не чіпаємо. Якщо буфер повний, просимо задачу обчислення
      // моделі спорожнити його — reset() є операцією споживача й має виконуватися в потоці цієї задачі.
      // Без часткового запису: фрагмент звуку або приймається цілком, або відкидається й обробляється нижче.
      if (temp_ring_buffer->write_without_replacement(data.data(), data.size(), 0, false) == 0) {
        g_diag.n_reset.fetch_add(1, std::memory_order_relaxed);
        xEventGroupSetBits(this->event_group_,
                           EventGroupBits::WARNING_FULL_RING_BUFFER | EventGroupBits::COMMAND_RESET_RING_BUFFER);
      }
    }
  });

#ifdef USE_OTA_STATE_LISTENER
  ota::get_global_ota_callback()->add_global_state_listener(this);
#endif
}

#ifdef USE_OTA_STATE_LISTENER
void MicroWakeWord::on_ota_global_state(ota::OTAState state, float progress, uint8_t error, ota::OTAComponent *comp) {
  if (state == ota::OTA_STARTED) {
    this->suspend_task_();
  } else if (state == ota::OTA_ERROR) {
    this->resume_task_();
  }
}
#endif

void MicroWakeWord::inference_task(void *params) {
  MicroWakeWord *this_mww = (MicroWakeWord *) params;

  xEventGroupSetBits(this_mww->event_group_, EventGroupBits::TASK_STARTING);

  {  // Гарантує, що всі об'єкти C++ вийдуть з області видимості й звільнять пам'ять до видалення задачі

    const auto &stream_info = this_mww->microphone_source_->get_audio_stream_info();
    const size_t bytes_per_frame = stream_info.frames_to_bytes(1);
    const size_t max_fill_bytes = stream_info.ms_to_bytes(this_mww->features_step_size_);
    std::unique_ptr<audio::RingBufferAudioSource> audio_source;
    int8_t features_buffer[PREPROCESSOR_FEATURE_SIZE];

    if (!(xEventGroupGetBits(this_mww->event_group_) & ERROR_BITS)) {
      // Округлюємо розмір кільцевого буфера вниз до цілих кадрів, щоб на межі кільця відлік int16 не розрізався.
      const size_t ring_buffer_size =
          (stream_info.ms_to_bytes(RING_BUFFER_DURATION_MS) / bytes_per_frame) * bytes_per_frame;
      std::shared_ptr<ring_buffer::RingBuffer> temp_ring_buffer = ring_buffer::RingBuffer::create(ring_buffer_size);
      if (temp_ring_buffer == nullptr) {
        xEventGroupSetBits(this_mww->event_group_, EventGroupBits::ERROR_MEMORY);
      } else {
        audio_source = audio::RingBufferAudioSource::create(temp_ring_buffer, max_fill_bytes,
                                                            static_cast<uint8_t>(bytes_per_frame));
        if (audio_source == nullptr) {
          xEventGroupSetBits(this_mww->event_group_, EventGroupBits::ERROR_MEMORY);
        } else {
          this_mww->ring_buffer_ = temp_ring_buffer;
        }
      }
    }

    if (!(xEventGroupGetBits(this_mww->event_group_) & ERROR_BITS)) {
      this_mww->microphone_source_->start();
      xEventGroupSetBits(this_mww->event_group_, EventGroupBits::TASK_RUNNING);

      while (!(xEventGroupGetBits(this_mww->event_group_) & (COMMAND_STOP | ERROR_BITS))) {
        if (xEventGroupGetBits(this_mww->event_group_) & EventGroupBits::COMMAND_PAUSE_MODELS) {
          // Безпечна точка: тут немає ітераторів по wake_word_models_. Підтверджуємо паузу й чекаємо, доки
          // головний цикл закінчить змінювати списки моделей, і лише тоді продовжуємо.
          xEventGroupSetBits(this_mww->event_group_, EventGroupBits::MODELS_PAUSED);
          const int64_t p0 = esp_timer_get_time();
          EventBits_t resume_bits = xEventGroupWaitBits(this_mww->event_group_, EventGroupBits::COMMAND_RESUME_MODELS,
                                                        pdTRUE, pdTRUE, pdMS_TO_TICKS(MODELS_RESUME_TIMEOUT_MS));
          diag_max(g_diag.pause_max, (uint32_t) (esp_timer_get_time() - p0));
          if (!(resume_bits & EventGroupBits::COMMAND_RESUME_MODELS)) {
            // Нас ніхто не відпустив: головний цикл покинув узгодження й списків не змінював. Повторна перевірка
            // команди паузи нижче безпечна, але чекання забрало секунду виявлення, тож повідомляємо про це.
            xEventGroupSetBits(this_mww->event_group_, EventGroupBits::WARNING_MODELS_RESUME_TIMEOUT);
          }
          continue;
        }

        if (xEventGroupGetBits(this_mww->event_group_) & EventGroupBits::COMMAND_RESET_RING_BUFFER) {
          // Виробник попросив спорожнити буфер; виконуємо скидання з боку споживача в цьому потоці.
          audio_source->clear_buffered_data();
          xEventGroupClearBits(this_mww->event_group_, EventGroupBits::COMMAND_RESET_RING_BUFFER);
        }

        audio_source->fill(pdMS_TO_TICKS(DATA_TIMEOUT_MS), false);
        {   // Т158: скільки ще чекає обробки
          auto rb = this_mww->ring_buffer_.lock();
          if (rb != nullptr) diag_max(g_diag.rb_max, (uint32_t) rb->available());
        }

        // Фронтенд буферизує відліки всередині й видає ознаку лише тоді, коли набереться повне вікно, тож йому
        // можна віддавати все, що надає джерело. За кожен виклик фронтенд споживає щонайменше один відлік, тож
        // available() строго зменшується й цей цикл завжди завершується.
        while (audio_source->available() >= sizeof(int16_t)) {
          const size_t samples_available = audio_source->available() / sizeof(int16_t);
          const int16_t *audio_data = reinterpret_cast<const int16_t *>(audio_source->data());

          size_t processed_samples = 0;
          const int64_t t0 = esp_timer_get_time();
          const bool feature_generated =
              this_mww->generate_features_(audio_data, samples_available, features_buffer, &processed_samples);
          audio_source->consume(processed_samples * sizeof(int16_t));
          const int64_t t1 = esp_timer_get_time();

          if (feature_generated) {
            if (!this_mww->update_model_probabilities_(features_buffer)) {
              xEventGroupSetBits(this_mww->event_group_, EventGroupBits::ERROR_INFERENCE);
              break;
            }

            // Обробляємо імовірності кожної моделі й за потреби надсилаємо в чергу подію виявлення
            this_mww->process_probabilities_();
          }
          {   // Т158: замір кроку
            const int64_t t2 = esp_timer_get_time();
            g_diag.us_front.fetch_add((uint32_t) (t1 - t0), std::memory_order_relaxed);
            if (feature_generated) {
              g_diag.n_feat.fetch_add(1, std::memory_order_relaxed);
              g_diag.us_model.fetch_add((uint32_t) (t2 - t1), std::memory_order_relaxed);
            }
            diag_max(g_diag.us_max, (uint32_t) (t2 - t0));
          }
        }
      }
    }
  }

  xEventGroupSetBits(this_mww->event_group_, EventGroupBits::TASK_STOPPING);

  this_mww->unload_models_();
  this_mww->microphone_source_->stop();
  FrontendFreeStateContents(&this_mww->frontend_state_);

  xEventGroupSetBits(this_mww->event_group_, EventGroupBits::TASK_STOPPED);
  vTaskSuspend(nullptr);  // Призупиняємо цю задачу безстроково, доки метод loop її не видалить
}

std::vector<WakeWordModel *> MicroWakeWord::get_wake_words() {
  std::vector<WakeWordModel *> external_wake_word_models;
  for (auto *model : this->wake_word_models_) {
    if (!model->get_internal_only()) {
      external_wake_word_models.push_back(model);
    }
  }
  return external_wake_word_models;
}

void MicroWakeWord::add_wake_word_model(WakeWordModel *model) { this->wake_word_models_.push_back(model); }

bool MicroWakeWord::try_lock_models_() {
  // Коли задача обчислення моделі не працює, вона не тримає ітераторів по wake_word_models_, тож списки можна
  // змінювати без узгодження. Головний цикл — єдиний, хто це викликає, тож цей стан не зміниться між цим місцем
  // і відповідним викликом unlock_models_().
  if (!this->inference_task_.is_created() || this->state_ == State::STOPPED) {
    return true;
  }

  // Задача працює й перебирає wake_word_models_. Просимо її стати на паузу в безпечній точці, перш ніж змінювати.
  // Спершу скидаємо застаріле підтвердження від покинутого узгодження.
  xEventGroupClearBits(this->event_group_, EventGroupBits::MODELS_PAUSED);
  xEventGroupSetBits(this->event_group_, EventGroupBits::COMMAND_PAUSE_MODELS);

  EventBits_t bits = xEventGroupWaitBits(this->event_group_, EventGroupBits::MODELS_PAUSED, pdFALSE, pdTRUE,
                                         pdMS_TO_TICKS(MODELS_PAUSE_TIMEOUT_MS));

  if (!(bits & EventGroupBits::MODELS_PAUSED)) {
    // Задача так і не підтвердила (наприклад, вона саме зупиняється). Відкликаємо запит і не змінюємо список,
    // який вона, можливо, перебирає.
    xEventGroupClearBits(this->event_group_, EventGroupBits::COMMAND_PAUSE_MODELS);
    return false;
  }
  return true;
}

void MicroWakeWord::unlock_models_() {
  if (!this->inference_task_.is_created() || this->state_ == State::STOPPED) {
    return;  // Нічого не було призупинено
  }
  xEventGroupClearBits(this->event_group_, EventGroupBits::MODELS_PAUSED | EventGroupBits::COMMAND_PAUSE_MODELS);
  xEventGroupSetBits(this->event_group_, EventGroupBits::COMMAND_RESUME_MODELS);
}

bool MicroWakeWord::add_runtime_model(std::unique_ptr<WakeWordModel> model) {
  if (!model) {
    ESP_LOGE(TAG, "Cannot add null runtime model");
    return false;
  }

  const std::string model_id = model->get_id();

  // Модель без придатних даних ніколи не завантажиться, тож узагалі не додаємо її до списків. Інакше вона
  // з'являлася б у Home Assistant як доступна для вибору, а задача обчислення моделі мовчки вимикала б її
  // знову щоразу, коли її вмикають.
  if (!model->has_model_data()) {
    ESP_LOGE(TAG, "Runtime model '%s' has no valid data", model_id.c_str());
    return false;
  }

  // Відкидаємо id, що дублює id будь-якої моделі (вкомпільованої чи завантаженої). Задача обчислення моделі
  // лише читає wake_word_models_, тож перегляд тут (у головному циклі) не потребує синхронізації.
  for (auto *existing : this->wake_word_models_) {
    if (existing->get_id() == model_id) {
      ESP_LOGW(TAG, "Wake word model '%s' already exists", model_id.c_str());
      return false;
    }
  }

  if (!this->try_lock_models_()) {
    ESP_LOGE(TAG, "Timed out pausing inference task; not adding runtime model '%s'", model_id.c_str());
    return false;
  }

  this->wake_word_models_.push_back(model.get());
  this->runtime_models_.push_back(std::move(model));

  this->unlock_models_();
  ESP_LOGD(TAG, "Added runtime model '%s'", model_id.c_str());
  return true;
}

bool MicroWakeWord::remove_runtime_model(const std::string &model_id) {
  // Видаляти можна лише моделі, завантажені під час роботи; вкомпільованих у runtime_models_ ніколи немає.
  auto runtime_it =
      std::find_if(this->runtime_models_.begin(), this->runtime_models_.end(),
                   [&model_id](const std::unique_ptr<WakeWordModel> &m) { return m->get_id() == model_id; });
  if (runtime_it == this->runtime_models_.end()) {
    return false;
  }

  if (!this->try_lock_models_()) {
    ESP_LOGE(TAG, "Timed out pausing inference task; not removing runtime model '%s'", model_id.c_str());
    return false;
  }

  WakeWordModel *raw = runtime_it->get();
  auto models_it = std::find(this->wake_word_models_.begin(), this->wake_word_models_.end(), raw);
  if (models_it != this->wake_word_models_.end()) {
    this->wake_word_models_.erase(models_it);
  }

  // Події виявлення в черзі тримають вказівник на модель, яку знищуємо, тож відкидаємо їх. Задача обчислення
  // моделі призупинена, тож нові події паралельно в чергу не потраплять. Втратити недоставлене виявлення іншої
  // моделі для цієї рідкісної операції прийнятно.
  xQueueReset(this->detection_queue_);

  // Звільняємо інтерпретатор і арени (безпечно: задача призупинена, а не посеред обчислення), потім знищуємо
  // модель. Її ModelData звільнить буфер моделі в PSRAM, щойно зникне останнє посилання shared_ptr.
  raw->unload_model();
  this->runtime_models_.erase(runtime_it);

  this->unlock_models_();
  ESP_LOGI(TAG, "Removed runtime model '%s'", model_id.c_str());
  return true;
}

std::vector<std::string> MicroWakeWord::get_runtime_model_ids() {
  std::vector<std::string> ids;
  ids.reserve(this->runtime_models_.size());
  for (const auto &model : this->runtime_models_) {
    ids.push_back(model->get_id());
  }
  return ids;
}

WakeWordModel *MicroWakeWord::get_model_by_id(const std::string &model_id) {
  for (auto *model : this->wake_word_models_) {
    if (model->get_id() == model_id) {
      return model;
    }
  }
  return nullptr;
}

#ifdef USE_MICRO_WAKE_WORD_VAD
void MicroWakeWord::add_vad_model(const uint8_t *model_start, uint8_t probability_cutoff, size_t sliding_window_size,
                                  size_t tensor_arena_size) {
  this->vad_model_ = make_unique<VADModel>(model_start, probability_cutoff, sliding_window_size, tensor_arena_size);
}
#endif

void MicroWakeWord::suspend_task_() {
  if (this->inference_task_.is_created()) {
    vTaskSuspend(this->inference_task_.get_handle());
  }
}

void MicroWakeWord::resume_task_() {
  if (this->inference_task_.is_created()) {
    vTaskResume(this->inference_task_.get_handle());
  }
}

void MicroWakeWord::loop() {
  uint32_t event_group_bits = xEventGroupGetBits(this->event_group_);

  {   // Т158: звіт заміру раз на 2 с (коли були скидання або «ww diag 1»)
    const uint32_t now = millis();
    if (now - g_diag_t >= 2000) {
      g_diag_t = now;
      const uint32_t nr = g_diag.n_reset.exchange(0), nf = g_diag.n_feat.exchange(0), uf = g_diag.us_front.exchange(0),
                     um = g_diag.us_model.exchange(0), mx = g_diag.us_max.exchange(0), rb = g_diag.rb_max.exchange(0),
                     pm = g_diag.pause_max.exchange(0);
      if (g_diag_on || nr > 0) {
        size_t cap = 0;
        auto rbp = this->ring_buffer_.lock();
        if (rbp != nullptr) cap = rbp->available() + rbp->free();
        int en = 0;
        for (auto *m : this->wake_word_models_)
          if (m->is_enabled()) en++;
        ESP_LOGI(TAG, "слово за 2 с: кроків %u (треба ~200), ознаки %u мс, моделі %u мс (увімкнено %d%s), найдовший крок %u мс, "
                      "буфер до %u%%, пауза на зміну моделей %u мс, скидань %u",
                 (unsigned) nf, (unsigned) (uf / 1000), (unsigned) (um / 1000), en, this->vad_model_ ? " + VAD" : "",
                 (unsigned) (mx / 1000), cap ? (unsigned) (100u * rb / cap) : 0u, (unsigned) (pm / 1000), (unsigned) nr);
      }
      const uint32_t son = g_diag.stop_on.exchange(0), sa = g_diag.stop_avg.exchange(0), sm = g_diag.stop_max.exchange(0),
                     sv = g_diag.stop_vad.exchange(0), sc = g_diag.stop_cut.load();
      if (son && (g_diag_on || sv > 0)) {
        ESP_LOGI(TAG, "«стоп» за 2 с: середня до %.2f, миттєва до %.2f (поріг %.2f), відкинув VAD %u", sa / 255.0f, sm / 255.0f,
                 sc / 255.0f, (unsigned) sv);
      }
    }
  }

  if (event_group_bits & EventGroupBits::ERROR_MEMORY) {
    xEventGroupClearBits(this->event_group_, EventGroupBits::ERROR_MEMORY);
    ESP_LOGE(TAG, "Encountered an error allocating buffers");
  }

  if (event_group_bits & EventGroupBits::ERROR_INFERENCE) {
    xEventGroupClearBits(this->event_group_, EventGroupBits::ERROR_INFERENCE);
    ESP_LOGE(TAG, "Encountered an error while performing an inference");
  }

  if (event_group_bits & EventGroupBits::WARNING_FULL_RING_BUFFER) {
    xEventGroupClearBits(this->event_group_, EventGroupBits::WARNING_FULL_RING_BUFFER);
    ESP_LOGW(TAG, "Not enough free bytes in ring buffer to store incoming audio data. Resetting the ring buffer. Wake "
                  "word detection accuracy will temporarily be reduced.");
  }

  if (event_group_bits & EventGroupBits::WARNING_MODELS_RESUME_TIMEOUT) {
    xEventGroupClearBits(this->event_group_, EventGroupBits::WARNING_MODELS_RESUME_TIMEOUT);
    ESP_LOGW(TAG, "Inference task paused for %" PRIu32 " ms without being released, so it resumed on its own",
             MODELS_RESUME_TIMEOUT_MS);
  }

  if (event_group_bits & EventGroupBits::TASK_STARTING) {
    ESP_LOGD(TAG, "Inference task has started, attempting to allocate memory for buffers");
    xEventGroupClearBits(this->event_group_, EventGroupBits::TASK_STARTING);
  }

  if (event_group_bits & EventGroupBits::TASK_RUNNING) {
    ESP_LOGD(TAG, "Inference task is running");

    xEventGroupClearBits(this->event_group_, EventGroupBits::TASK_RUNNING);
    this->set_state_(State::DETECTING_WAKE_WORD);
  }

  if (event_group_bits & EventGroupBits::TASK_STOPPING) {
    ESP_LOGD(TAG, "Inference task is stopping, deallocating buffers");
    xEventGroupClearBits(this->event_group_, EventGroupBits::TASK_STOPPING);
  }

  // Якщо задача ще виконується на іншому ядрі, повторимо спробу в наступному циклі
  if ((event_group_bits & EventGroupBits::TASK_STOPPED) && this->inference_task_.deallocate()) {
    ESP_LOGD(TAG, "Inference task is finished, freeing task resources");
    xEventGroupClearBits(this->event_group_, ALL_BITS);
    xQueueReset(this->detection_queue_);
    this->set_state_(State::STOPPED);
  }

  if ((this->pending_start_) && (this->state_ == State::STOPPED)) {
    this->set_state_(State::STARTING);
    this->pending_start_ = false;
  }

  if ((this->pending_stop_) && (this->state_ == State::DETECTING_WAKE_WORD)) {
    this->set_state_(State::STOPPING);
    this->pending_stop_ = false;
  }

  switch (this->state_) {
    case State::STARTING:
      if (!this->inference_task_.is_created() && !this->status_has_error()) {
        // Налаштовуємо генератор ознак попередньої обробки. Якщо робити це в задачі, вона прив'язалася б до свого
        // початкового ядра, бо тут використовуються операції з рухомою комою.
        if (!FrontendPopulateState(&this->frontend_config_, &this->frontend_state_,
                                   this->microphone_source_->get_audio_stream_info().get_sample_rate())) {
          this->status_momentary_error("frontend_alloc", 1000);
          return;
        }

        if (!this->inference_task_.create_pinned(MicroWakeWord::inference_task, "mww", INFERENCE_TASK_STACK_SIZE,
                                                 (void *) this, INFERENCE_TASK_PRIORITY, this->task_stack_in_psram_,
                                                 INFERENCE_TASK_CORE)) {
          FrontendFreeStateContents(&this->frontend_state_);  // Звільняємо стан фронтенду
          this->status_momentary_error("task_start", 1000);
        }
      }
      break;
    case State::DETECTING_WAKE_WORD: {
      DetectionEvent detection_event;
      while (xQueueReceive(this->detection_queue_, &detection_event, 0)) {
        if (detection_event.blocked_by_vad) {
          ESP_LOGD(TAG, "Wake word model predicts '%s', but VAD model doesn't.", detection_event.wake_word->c_str());
        } else {
          constexpr float uint8_to_float_divisor =
              255.0f;  // Перетворення квантованої імовірності uint8 на число з рухомою комою
          ESP_LOGD(TAG, "Detected '%s' with sliding average probability is %.2f and max probability is %.2f",
                   detection_event.wake_word->c_str(), (detection_event.average_probability / uint8_to_float_divisor),
                   (detection_event.max_probability / uint8_to_float_divisor));
          this->wake_word_detected_trigger_.trigger(*detection_event.wake_word);
          if (this->stop_after_detection_) {
            this->stop();
          }
        }
      }
      break;
    }
    case State::STOPPING:
      xEventGroupSetBits(this->event_group_, EventGroupBits::COMMAND_STOP);
      break;
    case State::STOPPED:
      break;
  }
}

void MicroWakeWord::start() {
  if (!this->is_ready()) {
    ESP_LOGW(TAG, "Wake word detection can't start as the component hasn't been setup yet");
    return;
  }

  if (this->is_failed()) {
    ESP_LOGW(TAG, "Wake word component is marked as failed. Please check setup logs");
    return;
  }

  if (this->is_running()) {
    ESP_LOGW(TAG, "Wake word detection is already running");
    return;
  }

  ESP_LOGD(TAG, "Starting wake word detection");

  this->pending_start_ = true;
  this->pending_stop_ = false;
}

void MicroWakeWord::stop() {
  if (this->state_ == STOPPED)
    return;

  ESP_LOGD(TAG, "Stopping wake word detection");

  this->pending_start_ = false;
  this->pending_stop_ = true;
}

void MicroWakeWord::set_state_(State state) {
  if (this->state_ != state) {
    ESP_LOGD(TAG, "State changed from %s to %s", LOG_STR_ARG(micro_wake_word_state_to_string(this->state_)),
             LOG_STR_ARG(micro_wake_word_state_to_string(state)));
    this->state_ = state;
  }
}

bool MicroWakeWord::generate_features_(const int16_t *audio_buffer, size_t samples_available,
                                       int8_t features_buffer[PREPROCESSOR_FEATURE_SIZE], size_t *processed_samples) {
  *processed_samples = 0;
  struct FrontendOutput frontend_output =
      FrontendProcessSamples(&this->frontend_state_, audio_buffer, samples_available, processed_samples);

  if (frontend_output.size == 0) {
    return false;
  }

  for (size_t i = 0; i < frontend_output.size; ++i) {
    // Ці коефіцієнти масштабування підібрано під вихід int8 аудіофронтенду TFLite.
    // Конвеєр ознак видає 16-бітні цілі числа зі знаком приблизно в діапазоні від 0
    // до 670. Під час навчання їх довільно ділять на 25.6, щоб отримати
    // значення float приблизно в діапазоні від 0.0 до 26.0. Так масштабують
    // з історичних причин — щоб збігатися з виходом інших генераторів
    // ознак.
    // Квантування моделі ще більше ускладнює процес. Через нього
    // доводиться масштабувати дійсні значення від 0.0 до 26.0 до цілих чисел зі знаком
    // від -128 (INT8_MIN) до 127 (INT8_MAX).
    // Отже, щоб отримати з нашого цілочисельного виходу ознак відповідні
    // значення на вході тензора, треба обчислити:
    // input = (((feature / 25.6) / 26.0) * 256) - 128
    // Щоб спростити це й рахувати в 32-бітній цілочисельній арифметиці, переставляємо так:
    // input = (feature * 256) / (25.6 * 26.0) - 128
    constexpr int32_t value_scale = 256;
    constexpr int32_t value_div = 666;  // 666 = 25.6 * 26.0 після округлення
    int32_t value = ((frontend_output.values[i] * value_scale) + (value_div / 2)) / value_div;

    value += INT8_MIN;  // Додає -128, тобто віднімає 128
    features_buffer[i] = static_cast<int8_t>(clamp<int32_t>(value, INT8_MIN, INT8_MAX));
  }

  return true;
}

void MicroWakeWord::process_probabilities_() {
#ifdef USE_MICRO_WAKE_WORD_VAD
  DetectionEvent vad_state = this->vad_model_->determine_detected();
  if (this->vad_bypass_.load(std::memory_order_relaxed)) vad_state.detected = true;   // Панель HA (16.11): панель говорить

  this->vad_state_ = vad_state.detected;  // атомарний запис, тож потокобезпечно
#endif

  for (auto &model : this->wake_word_models_) {
    if (model->get_unprocessed_probability_status()) {
      // Виявляємо слова-пробудження, лише якщо з останньої перевірки з'явилася нова імовірність
      DetectionEvent wake_word_state = model->determine_detected();
      if (*wake_word_state.wake_word == "Stop") {   // Панель HA (16.11, Т158): замір «стоп»
        g_diag.stop_on.store(1, std::memory_order_relaxed);
        g_diag.stop_cut.store(model->get_probability_cutoff(), std::memory_order_relaxed);
        diag_max(g_diag.stop_avg, wake_word_state.average_probability);
        diag_max(g_diag.stop_max, wake_word_state.max_probability);
      }
      if (wake_word_state.detected) {
#ifdef USE_MICRO_WAKE_WORD_VAD
        if (vad_state.detected) {
#endif
          xQueueSend(this->detection_queue_, &wake_word_state, portMAX_DELAY);

          // Негайно будимо головний цикл, щоб обробити виявлення слова-пробудження
          App.wake_loop_threadsafe();

          model->reset_probabilities();
#ifdef USE_MICRO_WAKE_WORD_VAD
        } else {
          if (*wake_word_state.wake_word == "Stop") g_diag.stop_vad.fetch_add(1, std::memory_order_relaxed);
          wake_word_state.blocked_by_vad = true;
          xQueueSend(this->detection_queue_, &wake_word_state, portMAX_DELAY);
        }
#endif
      }
    }
  }
}

void MicroWakeWord::unload_models_() {
  for (auto &model : this->wake_word_models_) {
    model->unload_model();
  }
#ifdef USE_MICRO_WAKE_WORD_VAD
  this->vad_model_->unload_model();
#endif
}

bool MicroWakeWord::update_model_probabilities_(const int8_t audio_features[PREPROCESSOR_FEATURE_SIZE]) {
  bool success = true;

  for (auto &model : this->wake_word_models_) {
    // Обчислюємо модель (інференс)
    success = success & model->perform_streaming_inference(audio_features);
  }
#ifdef USE_MICRO_WAKE_WORD_VAD
  if (!this->vad_bypass_.load(std::memory_order_relaxed))   // Панель HA (16.11, Т158): поки панель говорить — без VAD
    success = success & this->vad_model_->perform_streaming_inference(audio_features);
#endif

  return success;
}

}  // namespace esphome::micro_wake_word

#endif  // USE_ESP32
