#include "http_request_arduino.h"

#if defined(USE_ARDUINO) && !defined(USE_ESP32) && !defined(USE_LIBRETINY)

#include <cstring>

#include "esphome/components/network/util.h"
#include "esphome/components/watchdog/watchdog.h"

#include "esphome/core/application.h"
#include "esphome/core/defines.h"
#include "esphome/core/log.h"

// Константи помилок BearSSL — для діагностики збоїв TLS
#ifdef USE_ESP8266
#include <bearssl/bearssl_ssl.h>
#endif

namespace esphome::http_request {

static const char *const TAG = "http_request";
#ifdef USE_ESP8266
// Ядро Arduino для ESP8266 (WiFiClientSecureBearSSL.cpp) повертає -1000, коли бракує пам'яті (OOM)
static constexpr int ESP8266_SSL_ERR_OOM = -1000;
#endif

std::shared_ptr<HttpContainer> HttpRequestArduino::perform(const char *url, const char *method, const std::string &body,
                                                           const std::vector<Header> &request_headers,
                                                           const std::vector<std::string> &lower_case_collect_headers) {
  if (!network::is_connected()) {
    this->status_momentary_error("failed", 1000);
    ESP_LOGW(TAG, "HTTP Request failed; Not connected to network");
    return nullptr;
  }

  std::shared_ptr<HttpContainerArduino> container = std::make_shared<HttpContainerArduino>();
  container->set_parent(this);

  const uint32_t start = millis();

  bool secure = strstr(url, "https:") != nullptr;
  container->set_secure(secure);

  watchdog::WatchdogManager wdm(this->get_watchdog_timeout());

  if (this->follow_redirects_) {
    container->client_.setFollowRedirects(HTTPC_FORCE_FOLLOW_REDIRECTS);
    container->client_.setRedirectLimit(this->redirect_limit_);
  } else {
    container->client_.setFollowRedirects(HTTPC_DISABLE_FOLLOW_REDIRECTS);
  }

#if defined(USE_ESP8266)
  std::unique_ptr<WiFiClient> stream_ptr;
#ifdef USE_HTTP_REQUEST_ESP8266_HTTPS
  if (secure) {
    ESP_LOGV(TAG, "ESP8266 HTTPS connection with WiFiClientSecure");
    stream_ptr = std::make_unique<WiFiClientSecure>();
    WiFiClientSecure *secure_client = static_cast<WiFiClientSecure *>(stream_ptr.get());
    secure_client->setBufferSizes(this->tls_buffer_size_rx_, this->tls_buffer_size_tx_);
    secure_client->setInsecure();
  } else {
    stream_ptr = std::make_unique<WiFiClient>();
  }
#else
  ESP_LOGV(TAG, "ESP8266 HTTP connection with WiFiClient");
  if (secure) {
    ESP_LOGE(TAG, "Can't use HTTPS connection with esp8266_disable_ssl_support");
    return nullptr;
  }
  stream_ptr = std::make_unique<WiFiClient>();
#endif  // USE_HTTP_REQUEST_ESP8266_HTTPS

  bool status = container->client_.begin(*stream_ptr, url);

#elif defined(USE_RP2)
  if (secure) {
    container->client_.setInsecure();
  }
  bool status = container->client_.begin(url);
#endif

  App.feed_wdt();

  if (!status) {
    ESP_LOGW(TAG, "HTTP Request failed; URL: %s", url);
    container->end();
    this->status_momentary_error("failed", 1000);
    return nullptr;
  }

  container->client_.setReuse(true);
  container->client_.setTimeout(this->timeout_);

  if (this->useragent_ != nullptr) {
    container->client_.setUserAgent(this->useragent_);
  }
  for (const auto &header : request_headers) {
    container->client_.addHeader(header.name.c_str(), header.value.c_str(), false, true);
  }

  // потрібні заголовки відповіді слід задати для збирання ще до запиту
  const char *header_keys[lower_case_collect_headers.size()];
  int index = 0;
  for (auto const &header_name : lower_case_collect_headers) {
    header_keys[index++] = header_name.c_str();
  }
  container->client_.collectHeaders(header_keys, index);

  App.feed_wdt();
  container->status_code = container->client_.sendRequest(method, body.c_str());
  App.feed_wdt();
  if (container->status_code < 0) {
#if defined(USE_ESP8266) && defined(USE_HTTP_REQUEST_ESP8266_HTTPS)
    if (secure) {
      WiFiClientSecure *secure_client = static_cast<WiFiClientSecure *>(stream_ptr.get());
      int last_error = secure_client->getLastSSLError();

      if (last_error != 0) {
        const LogString *error_msg;
        switch (last_error) {
          case ESP8266_SSL_ERR_OOM:
            error_msg = LOG_STR("Unable to allocate buffer memory");
            break;
          case BR_ERR_TOO_LARGE:
            error_msg = LOG_STR("Incoming TLS record does not fit in receive buffer (BR_ERR_TOO_LARGE)");
            break;
          default:
            error_msg = LOG_STR("Unknown SSL error");
            break;
        }
        ESP_LOGW(TAG, "SSL failure: %s (Code: %d)", LOG_STR_ARG(error_msg), last_error);
        if (last_error == ESP8266_SSL_ERR_OOM) {
          ESP_LOGW(TAG, "Configured TLS buffer sizes: %u/%u bytes, check max free heap block using the debug component",
                   (unsigned int) this->tls_buffer_size_rx_, (unsigned int) this->tls_buffer_size_tx_);
        }
      } else {
        ESP_LOGW(TAG, "Connection failure with no error code");
      }
    }
#endif

    ESP_LOGW(TAG, "HTTP Request failed; URL: %s; Error: %s", url,
             HTTPClient::errorToString(container->status_code).c_str());

    this->status_momentary_error("failed", 1000);
    container->end();
    return nullptr;
  }
  if (!is_success(container->status_code)) {
    ESP_LOGE(TAG, "HTTP Request failed; URL: %s; Code: %d", url, container->status_code);
    this->status_momentary_error("failed", 1000);
    // Контейнер усе одно повертаємо, щоб із нього можна було взяти код стану й повідомлення про помилку
  }

  container->response_headers_.clear();
  auto header_count = container->client_.headers();
  for (int i = 0; i < header_count; i++) {
    const std::string header_name = str_lower_case(container->client_.headerName(i).c_str());  // NOLINT
    if (should_collect_header(lower_case_collect_headers, header_name)) {
      std::string header_value = container->client_.header(i).c_str();
      ESP_LOGD(TAG, "Received response header, name: %s, value: %s", header_name.c_str(), header_value.c_str());
      container->response_headers_.push_back({header_name, header_value});
    }
  }

  // HTTPClient::getSize() повертає -1 для фрагментного кодування передачі (немає Content-Length).
  // Після приведення до size_t -1 стає SIZE_MAX (4294967295 на 32-бітних системах).
  // Метод read() використовує декодер фрагментного кодування (read_chunked_), який прибирає
  // обрамлення фрагментів і віддає лише декодований вміст. Коли надходить останній фрагмент розміру 0,
  // is_chunked_ скидається, а content_length отримує фактичний декодований розмір, тож
  // is_read_complete() повертає true, і викликачі правильно виходять зі своїх циклів читання.
  int content_length = container->client_.getSize();
  ESP_LOGD(TAG, "Content-Length: %d", content_length);
  container->content_length = (size_t) content_length;
  // -1 (SIZE_MAX після приведення до size_t) означає фрагментне кодування передачі
  container->set_chunked(content_length == -1);
  container->duration_ms = millis() - start;

  return container;
}

// Реалізація читання HTTP для Arduino
//
// УВАГА: повернуті значення відрізняються від сокетів BSD! Повний опис — у http_request.h.
//
// WiFiClient в Arduino за своєю природою неблокувальний: available() повертає 0, коли
// даних ще немає. Щоб відрізнити «даних ще немає» від «з'єднання закрито»,
// використовуємо connected().
//
// Поведінка WiFiClient:
//   available() > 0: дані готові до читання
//   available() == 0 && connected(): даних ще немає, з'єднання триває
//   available() == 0 && !connected(): з'єднання закрито
//
// Зводимо до контракту HttpContainer::read() (НЕ семантика сокетів BSD!):
//   > 0: кількість прочитаних байтів
//   0: даних ще немає, повторіть     <-- NOTE: 0 означає «повторіть», а НЕ EOF!
//   < 0: помилка/з'єднання закрито   <-- для закритого з'єднання повертається -1, а не 0
//
// Для фрагментного кодування передачі read_chunked_() розбирає обрамлення фрагментів і віддає
// лише корисні дані. Коли надходить останній фрагмент розміру 0, вона скидає is_chunked_
// і задає content_length = bytes_read_, тож is_read_complete() повертає true.
int HttpContainerArduino::read(uint8_t *buf, size_t max_len) {
  const uint32_t start = millis();
  watchdog::WatchdogManager wdm(this->parent_->get_watchdog_timeout());

  WiFiClient *stream_ptr = this->client_.getStreamPtr();
  if (stream_ptr == nullptr) {
    ESP_LOGE(TAG, "Stream pointer vanished!");
    return HTTP_ERROR_CONNECTION_CLOSED;
  }

  if (this->is_chunked_) {
    int result = this->read_chunked_(buf, max_len, stream_ptr);
    this->duration_ms += (millis() - start);
    if (result > 0) {
      return result;
    }
    // result <= 0: перевіряємо, чи передачу завершено, чи сталася помилка
    if (this->is_read_complete()) {
      return 0;  // Фрагментовану передачу завершено (отримано останній фрагмент розміру 0)
    }
    if (result < 0) {
      return result;  // Помилка потоку під час декодування фрагментів
    }
    // read_chunked_ повернула 0: даних не було (available() дорівнювало 0).
    // Так буває, коли буфер TCP порожній: або решта даних ще в дорозі,
    // або з'єднання обірвалося. connected() в Arduino повертає false лише тоді, коли
    // віддалена сторона закрила з'єднання І буфер приймання порожній, тож усі дані з буфера
    // буде повністю вичерпано, перш ніж ми повідомимо про обрив.
    if (!stream_ptr->connected()) {
      return HTTP_ERROR_CONNECTION_CLOSED;
    }
    return 0;  // Даних ще немає, викликач має повторити спробу
  }

  // Гілка без фрагментного кодування
  int available_data = stream_ptr->available();
  size_t remaining = (this->content_length > 0) ? (this->content_length - this->bytes_read_) : max_len;
  int bufsize = std::min({max_len, remaining, (size_t) available_data});

  if (bufsize == 0) {
    this->duration_ms += (millis() - start);
    if (this->is_read_complete()) {
      return 0;  // Увесь вміст успішно прочитано
    }
    if (!stream_ptr->connected()) {
      return HTTP_ERROR_CONNECTION_CLOSED;
    }
    return 0;  // Даних ще немає, викликач має повторити спробу
  }

  App.feed_wdt();
  int read_len = stream_ptr->readBytes(buf, bufsize);
  this->bytes_read_ += read_len;

  this->duration_ms += (millis() - start);

  return read_len;
}

void HttpContainerArduino::chunk_header_complete_() {
  if (this->chunk_remaining_ == 0) {
    this->chunk_state_ = ChunkedState::CHUNK_TRAILER;
    this->chunk_remaining_ = 1;  // використовуємо як ознаку «на початку рядка»
  } else {
    this->chunk_state_ = ChunkedState::CHUNK_DATA;
  }
}

// Декодер фрагментного кодування передачі
//
// В Arduino getStreamPtr() повертає сирі дані TCP. Для фрагментованих відповідей це
// обрамлення фрагментів (заголовки розміру, роздільники CRLF), перемішане з корисними даними.
// Цей декодер прибирає обрамлення й віддає викликачеві лише декодований вміст.
//
// Формат фрагмента (RFC 9112, розділ 7.1):
//   <hex-size>[;extension]\r\n
//   <data bytes>\r\n
//   ...
//   0\r\n
//   [trailer-field\r\n]*
//   \r\n
//
// Неблокувальний: обробляє лише байти, які вже є в буфері приймання TCP.
// Стан (chunk_state_, chunk_remaining_) зберігається між викликами, тож неповні
// заголовки фрагментів або розірвані послідовності \r\n коректно дочитуються під час
// наступного виклику. Байти обрамлення (шістнадцяткові розміри, \r\n) можуть поглинатися,
// нічого не даючи на виході; викликач бачить 0 і повторює спробу за звичайною логікою
// тайм-ауту читання.
//
// WiFiClient::read() повертає -1 у разі помилки, хоча available() > 0 (з'єднання скинуто
// між перевіркою й читанням). За будь-якої помилки потоку (c < 0 або readBytes <= 0)
// повертаємо вже декодовані дані, якщо вони є; інакше HTTP_ERROR_CONNECTION_CLOSED.
// Помилка проявиться знову під час наступного виклику, бо потік лишається зламаним.
//
// Повертає: > 0 — кількість декодованих байтів, 0 — даних немає, < 0 — помилка
int HttpContainerArduino::read_chunked_(uint8_t *buf, size_t max_len, WiFiClient *stream) {
  int total_decoded = 0;

  while (total_decoded < (int) max_len && this->chunk_state_ != ChunkedState::COMPLETE) {
    // Неблокувально: обробляємо лише те, що вже є в буфері
    if (stream->available() == 0)
      break;

    // CHUNK_DATA читає кілька байтів одразу; обробляємо його до switch, що читає по одному байту
    if (this->chunk_state_ == ChunkedState::CHUNK_DATA) {
      // Читаємо лише те, що доступно, що вміщується в buf і що лишилося в цьому фрагменті
      size_t to_read =
          std::min({max_len - (size_t) total_decoded, this->chunk_remaining_, (size_t) stream->available()});
      if (to_read == 0)
        break;
      App.feed_wdt();
      int read_len = stream->readBytes(buf + total_decoded, to_read);
      if (read_len <= 0)
        return total_decoded > 0 ? total_decoded : HTTP_ERROR_CONNECTION_CLOSED;
      total_decoded += read_len;
      this->chunk_remaining_ -= read_len;
      this->bytes_read_ += read_len;
      if (this->chunk_remaining_ == 0)
        this->chunk_state_ = ChunkedState::CHUNK_DATA_TRAIL;
      continue;
    }

    // Усі інші стани поглинають по одному байту
    int c = stream->read();
    if (c < 0)
      return total_decoded > 0 ? total_decoded : HTTP_ERROR_CONNECTION_CLOSED;

    switch (this->chunk_state_) {
      // Розбираємо шістнадцятковий розмір фрагмента по одному байту: "<hex>[;ext]\r\n"
      // Примітка: якщо не розібрано жодної шістнадцяткової цифри (наприклад, голий \r\n),
      // chunk_remaining_ лишається 0 і вважається останнім фрагментом. Ця поблажливість навмисна:
      // на вбудованих пристроях відкидати хибне обрамлення менш корисно, ніж чисто завершити читання.
      // Переповнення chunk_remaining_ через надто довгі шістнадцяткові рядки (>8 цифр на 32-бітних
      // системах) не перевіряється: фрагменти >4GB на вбудованих пристроях нереальні, і такий
      // фрагмент просто прочитався б не повністю.
      case ChunkedState::CHUNK_HEADER:
        if (c == '\n') {
          // \n завершує рядок розміру; chunk_remaining_ == 0 означає останній фрагмент
          this->chunk_header_complete_();
        } else {
          uint8_t hex = parse_hex_char(c);
          if (hex != INVALID_HEX_CHAR) {
            this->chunk_remaining_ = (this->chunk_remaining_ << 4) | hex;
          } else if (c != '\r') {
            this->chunk_state_ = ChunkedState::CHUNK_HEADER_EXT;  // ';' починає розширення, пропускаємо до \n
          }
        }
        break;

      // Пропускаємо байти розширення фрагмента до \n (наприклад, ";name=value\r\n")
      case ChunkedState::CHUNK_HEADER_EXT:
        if (c == '\n') {
          this->chunk_header_complete_();
        }
        break;

      // Поглинаємо \r\n після даних кожного фрагмента
      case ChunkedState::CHUNK_DATA_TRAIL:
        if (c == '\n') {
          this->chunk_state_ = ChunkedState::CHUNK_HEADER;
          this->chunk_remaining_ = 0;  // скидаємо для накопичення шістнадцяткового розміру наступного фрагмента
        }
        // інакше: \r поглинається мовчки, наступна ітерація отримає \n
        break;

      // Поглинаємо необов'язкові заголовки трейлера й завершальний порожній рядок після останнього фрагмента.
      // Згідно з RFC 9112, розділ 7.1: після "0\r\n" ідуть необов'язкові рядки "field\r\n"
      // і завершальний "\r\n". chunk_remaining_ використовується як ознака: 1 = на початку
      // рядка (це може бути порожній завершальний рядок), 0 = посеред рядка (читаємо поле трейлера).
      case ChunkedState::CHUNK_TRAILER:
        if (c == '\n') {
          if (this->chunk_remaining_ != 0) {
            this->chunk_state_ = ChunkedState::COMPLETE;  // Порожній рядок завершує трейлер
          } else {
            this->chunk_remaining_ = 1;  // Кінець поля трейлера, ми на початку наступного рядка
          }
        } else if (c != '\r') {
          this->chunk_remaining_ = 0;  // Символ, відмінний від CR і LF: читаємо поле трейлера
        }
        // \r не змінює ознаку — це частина закінчення рядка \r\n
        break;

      default:
        break;
    }

    if (this->chunk_state_ == ChunkedState::COMPLETE) {
      // Скидаємо ознаку chunked і задаємо content_length рівним фактичному декодованому розміру,
      // щоб is_read_complete() повертала true і викликачі виходили зі своїх циклів читання
      this->is_chunked_ = false;
      this->content_length = this->bytes_read_;
    }
  }

  return total_decoded;
}

void HttpContainerArduino::end() {
  watchdog::WatchdogManager wdm(this->parent_->get_watchdog_timeout());
  this->client_.end();
}

}  // namespace esphome::http_request

#endif  // USE_ARDUINO && !USE_ESP32
