#include "http_request_idf.h"

#ifdef USE_ESP32

#include <cstring>

#include "esphome/components/network/util.h"
#include "esphome/components/watchdog/watchdog.h"

#include "esphome/core/application.h"
#include "esphome/core/log.h"

#if CONFIG_MBEDTLS_CERTIFICATE_BUNDLE
#include "esp_crt_bundle.h"
#endif

#include "esp_task_wdt.h"

namespace esphome::http_request {

static const char *const TAG = "http_request";
static constexpr uint32_t ERROR_DURATION_MS = 1000;

void HttpRequestIDF::dump_config() {
  HttpRequestComponent::dump_config();
  ESP_LOGCONFIG(TAG,
                "  Buffer Size RX: %u\n"
                "  Buffer Size TX: %u\n"
                "  Custom CA Certificate: %s",
                this->buffer_size_rx_, this->buffer_size_tx_, YESNO(this->ca_certificate_ != nullptr));
}

esp_err_t HttpRequestIDF::http_event_handler(esp_http_client_event_t *evt) {
  auto *container = (HttpContainerIDF *) evt->user_data;

  switch (evt->event_id) {
    case HTTP_EVENT_ON_HEADER: {
      const std::string header_name = str_lower_case(evt->header_key);  // NOLINT
      if (should_collect_header(container->collect_headers_, header_name)) {
        const std::string header_value = evt->header_value;
        ESP_LOGD(TAG, "Received response header, name: %s, value: %s", header_name.c_str(), header_value.c_str());
        container->response_headers_.push_back({header_name, header_value});
      }
      break;
    }
    default: {
      break;
    }
  }
  return ESP_OK;
}

std::shared_ptr<HttpContainer> HttpRequestIDF::perform(const char *url, const char *method, const std::string &body,
                                                       const std::vector<Header> &request_headers,
                                                       const std::vector<std::string> &lower_case_collect_headers) {
  if (!network::is_connected()) {
    this->status_momentary_error("failed", ERROR_DURATION_MS);
    ESP_LOGE(TAG, "HTTP Request failed; Not connected to network");
    return nullptr;
  }

  esp_http_client_method_t method_idf;
  if (strcmp(method, "GET") == 0) {
    method_idf = HTTP_METHOD_GET;
  } else if (strcmp(method, "POST") == 0) {
    method_idf = HTTP_METHOD_POST;
  } else if (strcmp(method, "PUT") == 0) {
    method_idf = HTTP_METHOD_PUT;
  } else if (strcmp(method, "DELETE") == 0) {
    method_idf = HTTP_METHOD_DELETE;
  } else if (strcmp(method, "PATCH") == 0) {
    method_idf = HTTP_METHOD_PATCH;
  } else {
    this->status_momentary_error("failed", ERROR_DURATION_MS);
    ESP_LOGE(TAG, "HTTP Request failed; Unsupported method");
    return nullptr;
  }

  bool secure = strstr(url, "https:") != nullptr;

  esp_http_client_config_t config = {};

  config.url = url;
  config.method = method_idf;
  config.timeout_ms = this->timeout_;
  config.disable_auto_redirect = !this->follow_redirects_;
  config.max_redirection_count = this->redirect_limit_;
  config.auth_type = HTTP_AUTH_TYPE_BASIC;
  if (secure && this->verify_ssl_) {
    if (this->ca_certificate_ != nullptr) {
      config.cert_pem = this->ca_certificate_;
#if CONFIG_MBEDTLS_CERTIFICATE_BUNDLE
    } else {
      config.crt_bundle_attach = esp_crt_bundle_attach;
#endif
    }
  }

  if (this->useragent_ != nullptr) {
    config.user_agent = this->useragent_;
  }

  config.buffer_size = this->buffer_size_rx_;
  config.buffer_size_tx = this->buffer_size_tx_;

  const uint32_t start = millis();
  watchdog::WatchdogManager wdm(this->get_watchdog_timeout());

  config.event_handler = http_event_handler;

  esp_http_client_handle_t client = esp_http_client_init(&config);
  if (client == nullptr) {
    this->status_momentary_error("failed", ERROR_DURATION_MS);
    ESP_LOGE(TAG, "HTTP Request failed; client could not be initialized");
    return nullptr;
  }

  std::shared_ptr<HttpContainerIDF> container = std::make_shared<HttpContainerIDF>(client);
  container->set_parent(this);

  container->set_secure(secure);

  container->collect_headers_ = lower_case_collect_headers;
  esp_http_client_set_user_data(client, static_cast<void *>(container.get()));

  for (const auto &header : request_headers) {
    esp_http_client_set_header(client, header.name.c_str(), header.value.c_str());
  }

  const int body_len = body.length();

  esp_err_t err = esp_http_client_open(client, body_len);
  if (err != ESP_OK) {
    this->status_momentary_error("failed", ERROR_DURATION_MS);
    ESP_LOGE(TAG, "HTTP Request failed: %s", esp_err_to_name(err));
    esp_http_client_cleanup(client);
    return nullptr;
  }

  if (body_len > 0) {
    int write_left = body_len;
    int write_index = 0;
    const char *buf = body.c_str();
    while (write_left > 0) {
      int written = esp_http_client_write(client, buf + write_index, write_left);
      if (written <= 0) {
        err = ESP_FAIL;
        break;
      }
      write_left -= written;
      write_index += written;
      container->feed_wdt();
    }
  }

  if (err != ESP_OK) {
    this->status_momentary_error("failed", ERROR_DURATION_MS);
    ESP_LOGE(TAG, "HTTP Request failed: %s", esp_err_to_name(err));
    esp_http_client_cleanup(client);
    return nullptr;
  }

  container->feed_wdt();
  // esp_http_client_fetch_headers() повертає 0 для фрагментного кодування передачі (немає заголовка
  // Content-Length). Метод read() особливо обробляє content_length == 0, щоб підтримати фрагментовані
  // відповіді.
  container->content_length = esp_http_client_fetch_headers(client);
  container->set_chunked(esp_http_client_is_chunked_response(client));
  container->feed_wdt();
  container->status_code = esp_http_client_get_status_code(client);
  container->feed_wdt();
  container->duration_ms = millis() - start;
  if (is_success(container->status_code)) {
    return container;
  }

  if (this->follow_redirects_) {
    auto num_redirects = this->redirect_limit_;
    while (is_redirect(container->status_code) && num_redirects > 0) {
      err = esp_http_client_set_redirection(client);
      if (err != ESP_OK) {
        ESP_LOGE(TAG, "esp_http_client_set_redirection failed: %s", esp_err_to_name(err));
        this->status_momentary_error("failed", ERROR_DURATION_MS);
        esp_http_client_cleanup(client);
        return nullptr;
      }
#if ESPHOME_LOG_LEVEL >= ESPHOME_LOG_LEVEL_VERBOSE
      char redirect_url[256]{};
      if (esp_http_client_get_url(client, redirect_url, sizeof(redirect_url) - 1) == ESP_OK) {
        ESP_LOGV(TAG, "redirecting to url: %s", redirect_url);
      }
#endif
      err = esp_http_client_open(client, 0);
      if (err != ESP_OK) {
        ESP_LOGE(TAG, "esp_http_client_open failed: %s", esp_err_to_name(err));
        this->status_momentary_error("failed", ERROR_DURATION_MS);
        esp_http_client_cleanup(client);
        return nullptr;
      }

      container->feed_wdt();
      // Лише бекенд IDF використовує той самий контейнер на всіх кроках переспрямування;
      // відкидаємо заголовки попереднього кроку (Arduino/host збирають лише остаточну відповідь)
      container->response_headers_.clear();
      container->content_length = esp_http_client_fetch_headers(client);
      container->set_chunked(esp_http_client_is_chunked_response(client));
      container->feed_wdt();
      container->status_code = esp_http_client_get_status_code(client);
      container->feed_wdt();
      container->duration_ms = millis() - start;
      if (is_success(container->status_code)) {
        return container;
      }

      num_redirects--;
    }

    if (num_redirects == 0) {
      ESP_LOGW(TAG, "Reach redirect limit count=%d", this->redirect_limit_);
    }
  }

  ESP_LOGE(TAG, "HTTP Request failed; URL: %s; Code: %d", url, container->status_code);
  this->status_momentary_error("failed", ERROR_DURATION_MS);
  return container;
}

bool HttpContainerIDF::is_read_complete() const {
  // Базовий клас обробляє коди стану без тіла й завершення нефрагментованих відповідей за content_length
  if (HttpContainer::is_read_complete()) {
    return true;
  }
  // Для фрагментованих відповідей використовуємо достовірну перевірку завершення від ESP-IDF
  return this->is_chunked_ && esp_http_client_is_complete_data_received(this->client_);
}

// Реалізація читання HTTP для ESP-IDF (блокувальний режим)
//
// УВАГА: повернуті значення відрізняються від сокетів BSD! Повний опис — у http_request.h.
//
// esp_http_client_read() у блокувальному режимі повертає:
//   > 0: кількість прочитаних байтів
//   0: усі фрагментовані дані отримано (is_chunk_complete дорівнює true) або з'єднання закрито
//   -ESP_ERR_HTTP_EAGAIN: тайм-аут транспорту, даних ще немає
//   < 0: помилка
//
// Зводимо до контракту HttpContainer::read():
//   > 0: кількість прочитаних байтів
//   0: весь вміст прочитано (і для завершення за content_length, і для фрагментованого)
//   < 0: помилка/з'єднання закрито
//
// Примітка щодо фрагментного кодування передачі:
//   esp_http_client_fetch_headers() повертає 0 для фрагментованих відповідей (немає заголовка
//   Content-Length). Коли esp_http_client_read() повертає 0 для фрагментованої відповіді,
//   is_read_complete() викликає esp_http_client_is_complete_data_received(), щоб відрізнити
//   успішне завершення від помилок з'єднання. Викликачі використовують http_read_loop_result(),
//   яка перевіряє is_read_complete() і повертає COMPLETE для успішного EOF фрагментованої відповіді.
//
// Потокові фрагментовані відповіді не підтримуються (подробиці — у http_request.h).
// Коли дані перестають надходити, esp_http_client_read() повертає -ESP_ERR_HTTP_EAGAIN
// після того, як мине її внутрішній тайм-аут транспорту (задається через timeout_ms).
// Це значення передається далі як від'ємне, і викликачі вважають його помилкою.
int HttpContainerIDF::read(uint8_t *buf, size_t max_len) {
  const uint32_t start = millis();
  watchdog::WatchdogManager wdm(this->parent_->get_watchdog_timeout());

  // Перевіряємо, чи вже прочитано весь очікуваний вміст (лише без фрагментного кодування й без тіла).
  // Тут потрібна перевірка базового класу, а НЕ перевизначена: esp_http_client_is_complete_data_received()
  // повертає true, щойно всі дані надійшли з мережі, але вони ще можуть лежати
  // у внутрішньому буфері клієнта й чекати, поки їх забере esp_http_client_read().
  if (HttpContainer::is_read_complete()) {
    return 0;  // Увесь вміст успішно прочитано
  }

  this->feed_wdt();
  int read_len_or_error = esp_http_client_read(this->client_, (char *) buf, max_len);
  this->feed_wdt();

  this->duration_ms += (millis() - start);

  if (read_len_or_error > 0) {
    this->bytes_read_ += read_len_or_error;
    return read_len_or_error;
  }

  // esp_http_client_read() повертає 0, коли:
  // - content_length відомий: з'єднання закрилося до отримання всіх даних (помилка)
  // - фрагментне кодування: усі фрагменти отримано (is_chunk_complete дорівнює true, справжній EOF)
  //
  // В обох випадках повертаємо 0. Викликачі використовують http_read_loop_result(), яка викликає
  // is_read_complete(), щоб розрізнити ці випадки:
  // - фрагментовану відповідь завершено: is_read_complete() повертає true (через
  //   esp_http_client_is_complete_data_received()), викликач отримує COMPLETE
  // - нефрагментовану відповідь не дочитано: is_read_complete() повертає false, і викликач
  //   зрештою отримує TIMEOUT (бо нових даних більше не надходить)
  if (read_len_or_error == 0) {
    return 0;
  }

  // Від'ємне значення — помилка; повертаємо справжній код помилки для налагодження
  return read_len_or_error;
}

void HttpContainerIDF::end() {
  if (this->client_ == nullptr) {
    return;  // Ресурси вже звільнено
  }
  watchdog::WatchdogManager wdm(this->parent_->get_watchdog_timeout());

  esp_http_client_close(this->client_);
  esp_http_client_cleanup(this->client_);
  this->client_ = nullptr;
}

void HttpContainerIDF::feed_wdt() {
  // Перевіряємо, чи підключено до поточної задачі сторожовий таймер
  if (esp_task_wdt_status(nullptr) == ESP_OK) {
    App.feed_wdt();
  }
}

}  // namespace esphome::http_request

#endif  // USE_ESP32
