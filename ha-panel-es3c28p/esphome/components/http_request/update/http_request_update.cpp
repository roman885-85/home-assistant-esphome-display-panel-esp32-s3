#include "http_request_update.h"

#include <cstring>
#include <esp_heap_caps.h>

#include "esphome/core/application.h"
#include "esphome/core/version.h"

#include "esphome/components/json/json_util.h"
#include "esphome/components/network/util.h"

namespace esphome::http_request {

// Функція оновлення виконується в окремій задачі лише на ESP32.
#ifdef USE_ESP32
// vTaskDelete не повертає керування, але clang-tidy про це не знає
#define UPDATE_RETURN \
  do { \
    vTaskDelete(nullptr); \
    __builtin_unreachable(); \
  } while (0)
#else
#define UPDATE_RETURN return
#endif

static const char *const TAG = "http_request.update";

static const size_t MAX_READ_SIZE = 256;
static constexpr uint32_t INITIAL_CHECK_INTERVAL_ID = 0;
static constexpr uint32_t INITIAL_CHECK_INTERVAL_MS = 10000;
static constexpr uint8_t INITIAL_CHECK_MAX_ATTEMPTS = 6;

void HttpRequestUpdate::setup() {
  this->ota_parent_->add_state_listener(this);

  // Перевіряємо періодично, доки мережа не буде готова
  // Лише якщо інтервал оновлення > загального вікна повторів, щоб уникнути зайвих перевірок
  if (this->get_update_interval() != SCHEDULER_DONT_RUN &&
      this->get_update_interval() > INITIAL_CHECK_INTERVAL_MS * INITIAL_CHECK_MAX_ATTEMPTS) {
    this->initial_check_remaining_ = INITIAL_CHECK_MAX_ATTEMPTS;
    this->set_interval(INITIAL_CHECK_INTERVAL_ID, INITIAL_CHECK_INTERVAL_MS, [this]() {
      bool connected = network::is_connected();
      if (--this->initial_check_remaining_ == 0 || connected) {
        this->cancel_interval(INITIAL_CHECK_INTERVAL_ID);
        if (connected) {
          this->update();
        }
      }
    });
  }
}

void HttpRequestUpdate::on_ota_state(ota::OTAState state, float progress, uint8_t error) {
  if (state == ota::OTAState::OTA_IN_PROGRESS) {
    this->state_ = update::UPDATE_STATE_INSTALLING;
    this->update_info_.has_progress = true;
    this->update_info_.progress = progress;
    this->publish_state();
  } else if (state == ota::OTAState::OTA_ABORT || state == ota::OTAState::OTA_ERROR) {
    this->state_ = update::UPDATE_STATE_AVAILABLE;
    this->status_set_error(LOG_STR("Failed to install firmware"));
    this->publish_state();
  }
}

void HttpRequestUpdate::set_source_url(const char *source_url, size_t len) {
  // Спершу копіюємо, потім звільняємо: тоді виклик, що передає назад поточний URL, лишається коректним.
  char *copy = new char[len + 1];
  memcpy(copy, source_url, len);
  copy[len] = '\0';
  this->release_source_url_();
  this->source_url_ = copy;
  this->source_url_owned_ = true;
}

void HttpRequestUpdate::release_source_url_() {
  if (this->source_url_owned_)
    delete[] this->source_url_;
  this->source_url_owned_ = false;
}

void HttpRequestUpdate::begin_check_(TaskResult *result) {
  result->update = this;
  result->source_url = this->source_url_;
  result->owns_source_url = this->source_url_owned_;
  this->source_url_owned_ = false;
}

void HttpRequestUpdate::end_check_(TaskResult *result) {
  if (this->source_url_ == result->source_url) {
    this->source_url_owned_ = result->owns_source_url;
  } else if (result->owns_source_url) {
    delete[] result->source_url;  // замінено, поки тривала перевірка
  }
}

static uint32_t s_done_ms = 0;   // millis() завершення останньої перевірки (головний цикл)

void HttpRequestUpdate::update() {
  if (!network::is_connected()) {
    ESP_LOGW(TAG, "перевірка оновлення: мережі немає — пропускаю");
    return;
  }
  ESP_LOGI(TAG, "перевірка оновлення: читаю %s", this->source_url_ != nullptr ? this->source_url_ : "(немає адреси)");
  this->cancel_interval(INITIAL_CHECK_INTERVAL_ID);
#ifdef USE_ESP32
  if (this->task_result_ != nullptr) {
    ESP_LOGW(TAG, "Update check already in progress");
    return;
  }
  // задача попередньої перевірки щойно завершилась: її TCB (статичний, спільний) ще може чекати прибирання задачею
  // простою — повторити трохи згодом, а не створювати нову задачу на тому самому місці
  if (s_done_ms != 0 && millis() - s_done_ms < 1500) {
    this->set_timeout("ota_recheck", 1500, [this]() { this->update(); });
    return;
  }
#endif
  // Виділяється раз на перевірку; кожна гілка задачі завершується через її єдиний defer, який і звільняє пам'ять.
  auto *result = new TaskResult();
  this->begin_check_(result);
#ifdef USE_ESP32
  this->task_result_ = result;
  // Панель HA (07.11): стек перевірки — у PSRAM. Внутрішньої пам'яті мало, і 8 КБ стеку на час перевірки забирали її в
  // HTTP-клієнта оголошень («HTTP_CLIENT: Allocation failed» — тест звуку й проба голосу мовчали).
  static StaticTask_t s_tcb;
  static StackType_t *s_stack = nullptr;
  if (s_stack == nullptr) s_stack = (StackType_t *) heap_caps_malloc(8192, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (s_stack == nullptr ||
      xTaskCreateStaticPinnedToCore(HttpRequestUpdate::update_task, "update_task", 8192, result, 1, s_stack, &s_tcb,
                                    tskNO_AFFINITY) == nullptr) {
    ESP_LOGE(TAG, "перевірка оновлення: задача не створилась (стек %p)", s_stack);
    this->task_result_ = nullptr;
    this->end_check_(result);
    delete result;
  }
#else
  this->update_task(result);
  this->end_check_(result);
#endif
}

void HttpRequestUpdate::update_task(void *params) {
  auto *result = static_cast<TaskResult *>(params);
  HttpRequestUpdate *this_update = result->update;
  auto *info = &result->info;
  const char *source_url = result->source_url;

  ESP_LOGI(TAG, "перевірка оновлення: задача почалась");
  auto container = this_update->request_parent_->get(source_url);

  if (container == nullptr || container->status_code != HTTP_STATUS_OK) {
    ESP_LOGE(TAG, "Failed to fetch manifest from %s", source_url);
    if (container != nullptr)
      container->end();
    result->error_str = LOG_STR("Failed to fetch manifest");
    goto defer;  // NOLINT(cppcoreguidelines-avoid-goto)
  }

  {
    RAMAllocator<uint8_t> allocator;
    uint8_t *data = allocator.allocate(container->content_length);
    if (data == nullptr) {
      ESP_LOGE(TAG, "Failed to allocate %zu bytes for manifest", container->content_length);
      container->end();
      result->error_str = LOG_STR("Failed to allocate memory for manifest");
      goto defer;  // NOLINT(cppcoreguidelines-avoid-goto)
    }

    auto read_result = http_read_fully(container.get(), data, container->content_length, MAX_READ_SIZE,
                                       this_update->request_parent_->get_timeout());
    if (read_result.status != HttpReadStatus::OK) {
      if (read_result.status == HttpReadStatus::TIMEOUT) {
        ESP_LOGE(TAG, "Timeout reading manifest");
      } else {
        ESP_LOGE(TAG, "Error reading manifest: %d", read_result.error_code);
      }
      allocator.deallocate(data, container->content_length);
      container->end();
      result->error_str = LOG_STR("Failed to read manifest");
      goto defer;  // NOLINT(cppcoreguidelines-avoid-goto)
    }
    size_t read_index = container->get_bytes_read();
    size_t content_length = container->content_length;

    container->end();
    container.reset();  // Відмовляємося від володіння shared_ptr контейнера

    bool valid = false;
    {  // Окрема область видимості, щоб JsonDocument знищився до звільнення буфера
      valid = json::parse_json(data, read_index, [info, result](JsonObject root) -> bool {
        if (!root[ESPHOME_F("name")].is<const char *>() || !root[ESPHOME_F("version")].is<const char *>() ||
            !root[ESPHOME_F("builds")].is<JsonArray>()) {
          ESP_LOGE(TAG, "Manifest does not contain required fields");
          return false;
        }
        info->title = root[ESPHOME_F("name")].as<std::string>();
        info->latest_version = root[ESPHOME_F("version")].as<std::string>();
        result->choice = root[ESPHOME_F("choice")].is<bool>() && root[ESPHOME_F("choice")].as<bool>();

        auto builds_array = root[ESPHOME_F("builds")].as<JsonArray>();
        for (auto build : builds_array) {
          if (!build[ESPHOME_F("chipFamily")].is<const char *>()) {
            ESP_LOGE(TAG, "Manifest does not contain required fields");
            return false;
          }
          if (build[ESPHOME_F("chipFamily")] == ESPHOME_VARIANT) {
            if (!build[ESPHOME_F("ota")].is<JsonObject>()) {
              ESP_LOGE(TAG, "Manifest does not contain required fields");
              return false;
            }
            JsonObject ota = build[ESPHOME_F("ota")].as<JsonObject>();
            if (!ota[ESPHOME_F("path")].is<const char *>() || !ota[ESPHOME_F("md5")].is<const char *>()) {
              ESP_LOGE(TAG, "Manifest does not contain required fields");
              return false;
            }
            info->firmware_url = ota[ESPHOME_F("path")].as<std::string>();
            info->md5 = ota[ESPHOME_F("md5")].as<std::string>();

            if (ota[ESPHOME_F("summary")].is<const char *>())
              info->summary = ota[ESPHOME_F("summary")].as<std::string>();
            if (ota[ESPHOME_F("release_url")].is<const char *>())
              info->release_url = ota[ESPHOME_F("release_url")].as<std::string>();

            return true;
          }
        }
        return false;
      });
    }
    allocator.deallocate(data, content_length);

    if (!valid) {
      ESP_LOGE(TAG, "Failed to parse JSON from %s", source_url);
      result->error_str = LOG_STR("Failed to parse manifest JSON");
      goto defer;  // NOLINT(cppcoreguidelines-avoid-goto)
    }

    // Поєднуємо source_url_ і firmware_url
    if (!info->firmware_url.empty() && info->firmware_url.find("http") == std::string::npos) {
      const char *source = source_url;
      const size_t source_len = strlen(source);
      size_t prefix_len;
      if (info->firmware_url[0] == '/') {
        // схема й хост — до першої скісної риски після "https://"
        const char *host_end = source_len > 8 ? strchr(source + 8, '/') : nullptr;
        prefix_len = host_end != nullptr ? host_end - source : source_len;
      } else {
        // тека маніфесту — до останньої скісної риски включно
        const char *dir_end = strrchr(source, '/');
        prefix_len = dir_end != nullptr ? dir_end - source + 1 : 0;
      }
      info->firmware_url.insert(0, source, prefix_len);
    }

    // Панель HA (07.11, оновлення через HA): поточна версія — час збирання прошивки («2026-11-07 22:52:32 +0200»); той
    // самий рядок пише в manifest.json tools/publish_ota.py. Так кожна збірка — нова версія, без project.version (зміна
    // якого перебудовувала б усю прошивку, 40+ хв).
    {
      char bt[Application::BUILD_TIME_STR_SIZE];
      App.get_build_time_string(bt);
      info->current_version = bt;
    }
  }

defer:
  // Звільняємо контейнер до vTaskDelete (яка не викликає деструкторів)
  container.reset();

  // Відкладаємо в головний цикл, щоб усі записи update_info_ і state_ відбувалися в тому самому
  // потоці, що й читання (API, MQTT, вебсервер). Один defer і для успіху, і для помилки — щоб
  // не створювати кількох екземплярів std::function. Лямбда захоплює лише 2 вказівники (8 байтів) —
  // вміщується в SBO std::function на підтримуваних наборах інструментів (toolchain).
  this_update->defer([this_update, result]() {
#ifdef USE_ESP32
    this_update->task_result_ = nullptr;
    this_update->end_check_(result);
    s_done_ms = millis();
#endif
    if (result->error_str != nullptr) {
      this_update->status_set_error(result->error_str);
      delete result;
      return;
    }

    // Новий стан визначаємо в головному циклі (так лямбда не захоплює зайвого із задачі)
    bool trigger_update_available = false;
    update::UpdateState new_state;
    // Панель HA (08.11): пропонувати лише НОВІШУ збірку (версія = час збирання «РРРР-ММ-ДД ГГ:ХХ:СС +0200» —
    // рядки порівнюються як дати). 07.11 HA показував «є оновлення» на старішу збірку, бо manifest ще вказував на
    // попередню (прошито по USB). Старішу — лише якщо її вибрали в HA («Прошивка панелі: версія» → manifest з "choice").
    if (!result->info.latest_version.empty() && !result->choice &&
        result->info.latest_version.compare(0, 19, result->info.current_version, 0, 19) <= 0) {
      ESP_LOGI(TAG, "у manifest «%s» — не новіша за поточну «%s»", result->info.latest_version.c_str(),
               result->info.current_version.c_str());
      result->info.latest_version = result->info.current_version;
    }
    if (result->info.latest_version.empty() || result->info.latest_version == result->info.current_version) {
      new_state = update::UPDATE_STATE_NO_UPDATE;
    } else {
      new_state = update::UPDATE_STATE_AVAILABLE;
      if (this_update->state_ != update::UPDATE_STATE_AVAILABLE) {
        trigger_update_available = true;
      }
    }

    this_update->update_info_ = std::move(result->info);
    this_update->state_ = new_state;
    delete result;  // Безпечно: об'єкт після переміщення придатний для знищення

    this_update->status_clear_error();
    this_update->publish_state();

    if (trigger_update_available) {
      this_update->get_update_available_trigger()->trigger(this_update->update_info_);
    }
  });

  UPDATE_RETURN;
}

void HttpRequestUpdate::perform(bool force) {
  if (this->state_ != update::UPDATE_STATE_AVAILABLE && !force) {
    return;
  }

  this->state_ = update::UPDATE_STATE_INSTALLING;
  this->publish_state();

  this->ota_parent_->set_md5(this->update_info.md5);
  this->ota_parent_->set_url(this->update_info.firmware_url);
  // Прошиваємо на наступному проході циклу
  this->defer([this]() { this->ota_parent_->flash(); });
}

}  // namespace esphome::http_request
