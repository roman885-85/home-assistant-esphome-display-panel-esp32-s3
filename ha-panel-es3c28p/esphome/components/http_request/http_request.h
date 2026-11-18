#pragma once

#include <list>
#include <memory>
#include <set>
#include <utility>
#include <vector>

#include "esphome/components/json/json_util.h"
#include "esphome/core/application.h"
#include "esphome/core/automation.h"
#include "esphome/core/component.h"
#include "esphome/core/defines.h"
#include "esphome/core/alloc_helpers.h"
#include "esphome/core/helpers.h"
#include "esphome/core/log.h"

namespace esphome::http_request {

struct Header {
  std::string name;
  std::string value;
};

// Деякі поширені коди стану HTTP
enum HttpStatus {
  HTTP_STATUS_OK = 200,
  HTTP_STATUS_NO_CONTENT = 204,
  HTTP_STATUS_RESET_CONTENT = 205,
  HTTP_STATUS_PARTIAL_CONTENT = 206,

  /* 3xx - Переспрямування */
  HTTP_STATUS_MULTIPLE_CHOICES = 300,
  HTTP_STATUS_MOVED_PERMANENTLY = 301,
  HTTP_STATUS_FOUND = 302,
  HTTP_STATUS_SEE_OTHER = 303,
  HTTP_STATUS_NOT_MODIFIED = 304,
  HTTP_STATUS_TEMPORARY_REDIRECT = 307,
  HTTP_STATUS_PERMANENT_REDIRECT = 308,

  /* 4XX - ПОМИЛКА КЛІЄНТА */
  HTTP_STATUS_BAD_REQUEST = 400,
  HTTP_STATUS_UNAUTHORIZED = 401,
  HTTP_STATUS_FORBIDDEN = 403,
  HTTP_STATUS_NOT_FOUND = 404,
  HTTP_STATUS_METHOD_NOT_ALLOWED = 405,
  HTTP_STATUS_NOT_ACCEPTABLE = 406,
  HTTP_STATUS_LENGTH_REQUIRED = 411,

  /* 5xx - Помилка сервера */
  HTTP_STATUS_INTERNAL_ERROR = 500
};

/**
 * @brief Повертає true, якщо код стану HTTP означає переспрямування.
 *
 * @param status код стану HTTP для перевірки
 * @return true, якщо код стану означає переспрямування, інакше false
 */
inline bool is_redirect(int const status) {
  switch (status) {
    case HTTP_STATUS_MOVED_PERMANENTLY:
    case HTTP_STATUS_FOUND:
    case HTTP_STATUS_SEE_OTHER:
    case HTTP_STATUS_TEMPORARY_REDIRECT:
    case HTTP_STATUS_PERMANENT_REDIRECT:
      return true;
    default:
      return false;
  }
}

/**
 * @brief Перевіряє, чи означає заданий код стану HTTP успішний запит.
 *
 * Успішний запит — той, у якого код стану лежить у діапазоні 200-299
 *
 * @param status код стану HTTP для перевірки
 * @return true, якщо код стану означає успішний запит, інакше false
 */
inline bool is_success(int const status) { return status >= HTTP_STATUS_OK && status < HTTP_STATUS_MULTIPLE_CHOICES; }

/// Перевіряє, чи треба збирати заголовок із такою назвою (лінійний пошук — годиться для коротких списків)
inline bool should_collect_header(const std::vector<std::string> &lower_case_collect_headers,
                                  const std::string &lower_header_name) {
  for (const auto &h : lower_case_collect_headers) {
    if (h == lower_header_name)
      return true;
  }
  return false;
}

/*
 * Семантика читання HttpContainer
 * ===============================
 *
 * ВАЖЛИВО: ця семантика відрізняється від стандартних сокетів BSD!
 *
 * read() сокета BSD повертає:
 *   > 0: кількість прочитаних байтів
 *   == 0: з'єднання закрито (EOF)
 *   < 0: помилка (див. errno)
 *
 * HttpContainer::read() повертає:
 *   > 0: кількість успішно прочитаних байтів
 *   == 0: даних ще немає АБО весь вміст уже прочитано
 *         (викликач має порівняти bytes_read із content_length)
 *   < 0: помилка або з'єднання закрито (викликач має ВИЙТИ)
 *        HTTP_ERROR_CONNECTION_CLOSED (-1) = з'єднання закрилося передчасно
 *        інші від'ємні значення = помилки, специфічні для платформи
 *
 * Поведінка на платформах:
 *   - ESP-IDF: блокувальне читання, 0 повертається лише тоді, коли весь вміст прочитано
 *   - Arduino: неблокувальне, 0 означає «даних ще немає» або «весь вміст прочитано»
 *
 * Фрагментовані відповіді, що завершуються за розумний час, працюють правильно на обох
 * платформах. Обмеження нижче стосується лише *потокових* фрагментованих відповідей,
 * дані яких надходять повільно впродовж тривалого часу.
 *
 * Потокові фрагментовані відповіді НЕ підтримуються (на жодній платформі):
 *   Допоміжні функції читання (http_read_loop_result, http_read_fully) блокують головний
 *   цикл подій, доки не буде отримано всі дані відповіді. Для потокових відповідей,
 *   дані яких надходять по краплі (наприклад, потоковий TTS через проксі ffmpeg),
 *   це позбавляє цикл подій процесорного часу і на ESP-IDF, і на Arduino. Якщо дані
 *   надходять якраз настільки часто, що тайм-аут викликача не спрацьовує, цикл триває
 *   нескінченно. Якщо дані зовсім перестають надходити, ESP-IDF завершується помилкою
 *   -ESP_ERR_HTTP_EAGAIN (тайм-аут транспорту), а Arduino крутиться з delay(1),
 *   доки не спрацює тайм-аут викликача. Щоб підтримати потокову передачу, потрібна
 *   схема неблокувального покрокового читання, яка між фрагментами повертає керування
 *   циклу подій. Компоненти, яким потрібна потокова передача, мають використовувати
 *   esp_http_client безпосередньо в окремій задачі FreeRTOS, а завершення визначати
 *   через esp_http_client_is_complete_data_received()
 *   (приклад — audio_reader.cpp).
 *
 * Фрагментне кодування передачі (chunked) — відмінності платформ:
 *   - HttpContainer для ESP-IDF:
 *       HttpContainerIDF перевизначає is_read_complete(), щоб викликати
 *       esp_http_client_is_complete_data_received() — достовірну перевірку
 *       завершення як для фрагментованих, так і для нефрагментованих
 *       передач. Коли esp_http_client_read() повертає 0 для завершеної
 *       фрагментованої відповіді, read() повертає 0, а is_read_complete() повертає
 *       true, тож викликачі отримують COMPLETE від http_read_loop_result().
 *
 *   - HttpContainer для Arduino:
 *       Фрагментовані відповіді декодуються всередині (див.
 *       HttpContainerArduino::read_chunked_()). Коли надходить останній фрагмент,
 *       is_chunked_ скидається, а content_length отримує значення bytes_read_.
 *       Після цього завершення визначає is_read_complete(), а наступний
 *       read() повертає 0 на знак «весь вміст прочитано» (а не
 *       HTTP_ERROR_CONNECTION_CLOSED).
 *
 * Замість прямої перевірки повернутих значень користуйтеся допоміжними функціями нижче:
 *   - http_read_loop_result(): для власних циклів з обробкою кожного фрагмента
 *   - http_read_fully(): для простих операцій «прочитати N байтів у буфер»
 */

/// Код помилки, який повертає HttpContainer::read(), коли з'єднання закрилося передчасно
/// NOTE: на відміну від сокетів BSD, де 0 означає EOF, тут 0 означає «даних ще немає, повторіть»
static constexpr int HTTP_ERROR_CONNECTION_CLOSED = -1;

/// Стан операції читання
enum class HttpReadStatus : uint8_t {
  OK,       ///< Читання успішно завершено
  ERROR,    ///< Сталася помилка читання
  TIMEOUT,  ///< Тайм-аут очікування даних
};

/// Результат операції читання HTTP
struct HttpReadResult {
  HttpReadStatus status;  ///< Стан операції читання
  int error_code;         ///< Код помилки від read() у разі невдачі, 0 у разі успіху
};

/// Результат обробки неблокувального читання з тайм-аутом (для власних циклів)
enum class HttpReadLoopResult : uint8_t {
  DATA,      ///< Дані прочитано, обробіть їх
  COMPLETE,  ///< Увесь вміст прочитано, викликач має вийти з циклу
  RETRY,     ///< Даних ще немає, затримку вже зроблено, викликач має продовжити цикл
  ERROR,     ///< Помилка читання, викликач має вийти з циклу
  TIMEOUT,   ///< Тайм-аут очікування даних, викликач має вийти з циклу
};

/// Обробляє результат читання: стежить за тайм-аутом і робить затримку
/// @param bytes_read_or_error Значення, повернуте read(): додатне — кількість прочитаних байтів, від'ємне — помилка
/// @param last_data_time Час останнього успішного читання; оновлюється, коли надходять дані
/// @param timeout_ms Найбільший час очікування даних
/// @param is_read_complete Чи прочитано весь очікуваний вміст (з HttpContainer::is_read_complete())
/// @return Як має діяти викликач — див. перелік HttpReadLoopResult
inline HttpReadLoopResult http_read_loop_result(int bytes_read_or_error, uint32_t &last_data_time, uint32_t timeout_ms,
                                                bool is_read_complete) {
  if (bytes_read_or_error > 0) {
    last_data_time = millis();
    return HttpReadLoopResult::DATA;
  }
  if (bytes_read_or_error < 0) {
    return HttpReadLoopResult::ERROR;
  }
  // bytes_read_or_error == 0: або «даних ще немає», або «весь вміст прочитано»
  if (is_read_complete) {
    return HttpReadLoopResult::COMPLETE;
  }
  if (millis() - last_data_time >= timeout_ms) {
    return HttpReadLoopResult::TIMEOUT;
  }
  delay(1);  // Коротка затримка, щоб цикл не крутився вхолосту
  return HttpReadLoopResult::RETRY;
}

class HttpRequestComponent;

class HttpContainer : public Parented<HttpRequestComponent> {
 public:
  virtual ~HttpContainer() = default;
  size_t content_length{0};
  int status_code{-1};  ///< -1 означає, що відповіді ще не отримано
  uint32_t duration_ms{0};

  /**
   * @brief Читає дані з тіла відповіді HTTP.
   *
   * УВАГА: ця семантика відрізняється від сокетів BSD!
   * Сокети BSD: 0 = EOF (з'єднання закрито)
   * Цей метод: 0 = даних ще немає АБО весь вміст прочитано, від'ємне = помилка/з'єднання закрито
   *
   * @param buf Буфер, у який читаються дані
   * @param max_len Найбільша кількість байтів для читання
   * @return
   *   - > 0: кількість успішно прочитаних байтів
   *   - 0: даних ще немає АБО весь вміст прочитано
   *        (щоб розрізнити, перевірте get_bytes_read() >= content_length)
   *   - HTTP_ERROR_CONNECTION_CLOSED (-1): з'єднання закрилося передчасно
   *   - < -1: інша помилка (код помилки, специфічний для платформи)
   *
   * Особливості платформ:
   *   - ESP-IDF: блокувальне читання, 0 — лише коли весь вміст прочитано
   *   - Arduino: неблокувальне, 0 може означати «даних ще немає» або «весь вміст прочитано»
   *
   * Стежте за ходом читання через get_bytes_read() і content_length.
   * Коли get_bytes_read() >= content_length, усі дані отримано.
   *
   * ВАЖЛИВО: не використовуйте повернуті значення напряму. Користуйтеся допоміжними функціями:
   *   - http_read_loop_result(): для циклів з обробкою кожного фрагмента
   *   - http_read_fully(): для простих операцій «прочитати N байтів»
   */
  virtual int read(uint8_t *buf, size_t max_len) = 0;
  virtual void end() = 0;

  void set_secure(bool secure) { this->secure_ = secure; }
  void set_chunked(bool chunked) { this->is_chunked_ = chunked; }

  size_t get_bytes_read() const { return this->bytes_read_; }

  /// Перевіряє, чи прочитано весь очікуваний вміст.
  /// Базова реалізація обробляє нефрагментовані відповіді та відповіді без тіла (за кодом стану).
  /// Реалізації платформ можуть її перевизначати, щоб визначати завершення фрагментованих відповідей:
  ///   - ESP-IDF: перевизначає, щоб для фрагментованих викликати esp_http_client_is_complete_data_received().
  ///   - Arduino: read_chunked_() на останньому фрагменті скидає is_chunked_ і задає content_length,
  ///     після чого завершення визначає базова реалізація.
  virtual bool is_read_complete() const {
    // Згідно з RFC 9112, ці відповіді не мають тіла:
    // - 1xx (інформаційні), 204 No Content, 205 Reset Content, 304 Not Modified
    if ((this->status_code >= 100 && this->status_code < 200) || this->status_code == HTTP_STATUS_NO_CONTENT ||
        this->status_code == HTTP_STATUS_RESET_CONTENT || this->status_code == HTTP_STATUS_NOT_MODIFIED) {
      return true;
    }
    // Нефрагментована відповідь завершена, коли bytes_read >= content_length
    // Це охоплює обидва випадки: Content-Length: 0 і Content-Length: N
    return !this->is_chunked_ && this->bytes_read_ >= this->content_length;
  }

  /**
   * @brief Повертає значення заголовка відповіді за його назвою.
   * @param header_name Назва потрібного заголовка.
   * @return Значення заголовка, якщо його знайдено, інакше порожній рядок.
   */
  std::string get_response_header(const std::string &header_name);

 protected:
  size_t bytes_read_{0};
  bool secure_{false};
  bool is_chunked_{false};  ///< True, якщо відповідь використовує фрагментне кодування передачі (chunked)
  std::vector<Header> response_headers_{};
};

/// Читає дані з HTTP-контейнера в буфер з урахуванням тайм-ауту
/// Сама виконує feed_wdt, yield і перевірку тайм-ауту
/// @param container HTTP-контейнер, з якого читати
/// @param buffer Буфер, у який читати
/// @param total_size Загальна кількість байтів для читання
/// @param chunk_size Найбільша кількість байтів за один виклик read
/// @param timeout_ms Тайм-аут читання в мілісекундах
/// @return HttpReadResult зі станом і error_code у разі невдачі; загальну кількість прочитаних байтів
///         дає container->get_bytes_read()
inline HttpReadResult http_read_fully(HttpContainer *container, uint8_t *buffer, size_t total_size, size_t chunk_size,
                                      uint32_t timeout_ms) {
  size_t read_index = 0;
  uint32_t last_data_time = millis();

  while (read_index < total_size) {
    int read_bytes_or_error = container->read(buffer + read_index, std::min(chunk_size, total_size - read_index));

    App.feed_wdt();
    yield();

    auto result = http_read_loop_result(read_bytes_or_error, last_data_time, timeout_ms, container->is_read_complete());
    if (result == HttpReadLoopResult::RETRY)
      continue;
    if (result == HttpReadLoopResult::COMPLETE)
      break;  // Сервер надіслав менше даних, ніж запитано, але передачу завершено
    if (result == HttpReadLoopResult::ERROR)
      return {HttpReadStatus::ERROR, read_bytes_or_error};
    if (result == HttpReadLoopResult::TIMEOUT)
      return {HttpReadStatus::TIMEOUT, 0};

    read_index += read_bytes_or_error;
  }
  return {HttpReadStatus::OK, 0};
}

class HttpRequestResponseTrigger final : public Trigger<std::shared_ptr<HttpContainer>, std::string &> {
 public:
  void process(const std::shared_ptr<HttpContainer> &container, std::string &response_body) {
    this->trigger(container, response_body);
  }
};

class HttpRequestComponent : public Component {
 public:
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::AFTER_WIFI; }

  void set_useragent(const char *useragent) { this->useragent_ = useragent; }
  void set_timeout(uint32_t timeout) { this->timeout_ = timeout; }
  uint32_t get_timeout() const { return this->timeout_; }
  void set_watchdog_timeout(uint32_t watchdog_timeout) { this->watchdog_timeout_ = watchdog_timeout; }
  uint32_t get_watchdog_timeout() const { return this->watchdog_timeout_; }
  void set_follow_redirects(bool follow_redirects) { this->follow_redirects_ = follow_redirects; }
  void set_redirect_limit(uint16_t limit) { this->redirect_limit_ = limit; }

  std::shared_ptr<HttpContainer> get(const char *url) { return this->start(url, "GET", "", std::vector<Header>{}); }
  std::shared_ptr<HttpContainer> get(const char *url, const std::vector<Header> &request_headers) {
    return this->start(url, "GET", "", request_headers);
  }
  std::shared_ptr<HttpContainer> get(const char *url, const std::vector<Header> &request_headers,
                                     const std::vector<std::string> &lower_case_collect_headers) {
    return this->start(url, "GET", "", request_headers, lower_case_collect_headers);
  }
  std::shared_ptr<HttpContainer> post(const char *url, const std::string &body) {
    return this->start(url, "POST", body, std::vector<Header>{});
  }
  std::shared_ptr<HttpContainer> post(const char *url, const std::string &body,
                                      const std::vector<Header> &request_headers) {
    return this->start(url, "POST", body, request_headers);
  }
  std::shared_ptr<HttpContainer> post(const char *url, const std::string &body,
                                      const std::vector<Header> &request_headers,
                                      const std::vector<std::string> &lower_case_collect_headers) {
    return this->start(url, "POST", body, request_headers, lower_case_collect_headers);
  }

  std::shared_ptr<HttpContainer> get(const std::string &url) { return this->get(url.c_str()); }
  std::shared_ptr<HttpContainer> get(const std::string &url, const std::vector<Header> &request_headers) {
    return this->get(url.c_str(), request_headers);
  }
  std::shared_ptr<HttpContainer> get(const std::string &url, const std::vector<Header> &request_headers,
                                     const std::vector<std::string> &lower_case_collect_headers) {
    return this->get(url.c_str(), request_headers, lower_case_collect_headers);
  }
  std::shared_ptr<HttpContainer> post(const std::string &url, const std::string &body) {
    return this->post(url.c_str(), body);
  }
  std::shared_ptr<HttpContainer> post(const std::string &url, const std::string &body,
                                      const std::vector<Header> &request_headers) {
    return this->post(url.c_str(), body, request_headers);
  }
  std::shared_ptr<HttpContainer> post(const std::string &url, const std::string &body,
                                      const std::vector<Header> &request_headers,
                                      const std::vector<std::string> &lower_case_collect_headers) {
    return this->post(url.c_str(), body, request_headers, lower_case_collect_headers);
  }

  // Прибрати до випуску 2027.1.0
  ESPDEPRECATED("Pass request_headers as std::vector<Header> instead of std::list. Removed in 2027.1.0.", "2026.7.0")
  std::shared_ptr<HttpContainer> get(const std::string &url, const std::list<Header> &request_headers) {
    return this->get(url, std::vector<Header>(request_headers.begin(), request_headers.end()));
  }
  // Прибрати до випуску 2027.1.0
  ESPDEPRECATED("Pass request_headers as std::vector<Header> instead of std::list. Removed in 2027.1.0.", "2026.7.0")
  std::shared_ptr<HttpContainer> get(const std::string &url, const std::list<Header> &request_headers,
                                     const std::vector<std::string> &collect_headers) {
    return this->get(url, std::vector<Header>(request_headers.begin(), request_headers.end()), collect_headers);
  }
  // Прибрати до випуску 2027.1.0
  ESPDEPRECATED("Pass request_headers as std::vector<Header> instead of std::list. Removed in 2027.1.0.", "2026.7.0")
  std::shared_ptr<HttpContainer> post(const std::string &url, const std::string &body,
                                      const std::list<Header> &request_headers) {
    return this->post(url, body, std::vector<Header>(request_headers.begin(), request_headers.end()));
  }
  // Прибрати до випуску 2027.1.0
  ESPDEPRECATED("Pass request_headers as std::vector<Header> instead of std::list. Removed in 2027.1.0.", "2026.7.0")
  std::shared_ptr<HttpContainer> post(const std::string &url, const std::string &body,
                                      const std::list<Header> &request_headers,
                                      const std::vector<std::string> &collect_headers) {
    return this->post(url, body, std::vector<Header>(request_headers.begin(), request_headers.end()), collect_headers);
  }

  std::shared_ptr<HttpContainer> start(const char *url, const char *method, const std::string &body,
                                       const std::vector<Header> &request_headers) {
    // Викликаємо perform() напряму, щоб уникнути неоднозначності із застарілими перевантаженнями
    return this->perform(url, method, body, request_headers, {});
  }
  std::shared_ptr<HttpContainer> start(const std::string &url, const std::string &method, const std::string &body,
                                       const std::vector<Header> &request_headers) {
    return this->start(url.c_str(), method.c_str(), body, request_headers);
  }

  // Прибрати до випуску 2027.1.0
  ESPDEPRECATED("Pass request_headers as std::vector<Header> instead of std::list. Removed in 2027.1.0.", "2026.7.0")
  std::shared_ptr<HttpContainer> start(const std::string &url, const std::string &method, const std::string &body,
                                       const std::list<Header> &request_headers) {
    return this->start(url, method, body, std::vector<Header>(request_headers.begin(), request_headers.end()));
  }

  // Прибрати до випуску 2027.1.0
  ESPDEPRECATED("Pass collect_headers as std::vector<std::string> instead of std::set. Removed in 2027.1.0.",
                "2026.7.0")
  std::shared_ptr<HttpContainer> start(const std::string &url, const std::string &method, const std::string &body,
                                       const std::vector<Header> &request_headers,
                                       const std::set<std::string> &collect_headers) {
    std::vector<std::string> lower;
    lower.reserve(collect_headers.size());
    for (const auto &h : collect_headers) {
      lower.push_back(str_lower_case(h));  // NOLINT
    }
    return this->perform(url.c_str(), method.c_str(), body, request_headers, lower);
  }

  // Прибрати до випуску 2027.1.0
  ESPDEPRECATED("Pass request_headers as std::vector<Header> instead of std::list, and collect_headers as "
                "std::vector<std::string> instead of std::set. Removed in 2027.1.0.",
                "2026.7.0")
  std::shared_ptr<HttpContainer> start(const std::string &url, const std::string &method, const std::string &body,
                                       const std::list<Header> &request_headers,
                                       const std::set<std::string> &collect_headers) {
    std::vector<std::string> lower;
    lower.reserve(collect_headers.size());
    for (const auto &h : collect_headers) {
      lower.push_back(str_lower_case(h));  // NOLINT
    }
    return this->perform(url.c_str(), method.c_str(), body,
                         std::vector<Header>(request_headers.begin(), request_headers.end()), lower);
  }

  // Прибрати до випуску 2027.1.0
  ESPDEPRECATED("Pass request_headers as std::vector<Header> instead of std::list. Removed in 2027.1.0.", "2026.7.0")
  std::shared_ptr<HttpContainer> start(const std::string &url, const std::string &method, const std::string &body,
                                       const std::list<Header> &request_headers,
                                       const std::vector<std::string> &lower_case_collect_headers) {
    return this->perform(url.c_str(), method.c_str(), body,
                         std::vector<Header>(request_headers.begin(), request_headers.end()),
                         lower_case_collect_headers);
  }

  std::shared_ptr<HttpContainer> start(const char *url, const char *method, const std::string &body,
                                       const std::vector<Header> &request_headers,
                                       const std::vector<std::string> &lower_case_collect_headers) {
    return this->perform(url, method, body, request_headers, lower_case_collect_headers);
  }
  std::shared_ptr<HttpContainer> start(const std::string &url, const std::string &method, const std::string &body,
                                       const std::vector<Header> &request_headers,
                                       const std::vector<std::string> &lower_case_collect_headers) {
    return this->start(url.c_str(), method.c_str(), body, request_headers, lower_case_collect_headers);
  }

 protected:
  virtual std::shared_ptr<HttpContainer> perform(const char *url, const char *method, const std::string &body,
                                                 const std::vector<Header> &request_headers,
                                                 const std::vector<std::string> &lower_case_collect_headers) = 0;
  const char *useragent_{nullptr};
  bool follow_redirects_{};
  uint16_t redirect_limit_{};
  uint32_t timeout_{4500};
  uint32_t watchdog_timeout_{0};
};

template<typename... Ts> class HttpRequestSendAction final : public Action<Ts...> {
 public:
  HttpRequestSendAction(HttpRequestComponent *parent) : parent_(parent) {}
  TEMPLATABLE_VALUE(std::string, url)
  TEMPLATABLE_VALUE(const char *, method)
  TEMPLATABLE_VALUE(std::string, body)
#ifdef USE_HTTP_REQUEST_RESPONSE
  TEMPLATABLE_VALUE(bool, capture_response)
#endif

  void init_request_headers(size_t count) { this->request_headers_.init(count); }
  void add_request_header(const char *key, TemplatableFn<const char *, Ts...> value) {
    this->request_headers_.push_back({key, value});
  }

  void add_collect_header(const char *value) { this->lower_case_collect_headers_.emplace_back(value); }

  void init_json(size_t count) { this->json_.init(count); }
  void add_json(const char *key, TemplatableValue<std::string, Ts...> value) { this->json_.push_back({key, value}); }

  void set_json(std::function<void(Ts..., JsonObject)> json_func) { this->json_func_ = json_func; }

#ifdef USE_HTTP_REQUEST_RESPONSE
  Trigger<std::shared_ptr<HttpContainer>, std::string &, Ts...> *get_success_trigger_with_response() {
    return &this->success_trigger_with_response_;
  }
#endif
  Trigger<std::shared_ptr<HttpContainer>, Ts...> *get_success_trigger() { return &this->success_trigger_; }

  Trigger<Ts...> *get_error_trigger() { return &this->error_trigger_; }

  void set_max_response_buffer_size(size_t max_response_buffer_size) {
    this->max_response_buffer_size_ = max_response_buffer_size;
  }

  void play(const Ts &...x) override {
    std::string body;
    if (this->body_.has_value()) {
      body = this->body_.value(x...);
    }
    if (!this->json_.empty()) {
      body = json::build_json([this, x...](JsonObject root) mutable { this->encode_json_(x..., root); });
    }
    if (this->json_func_ != nullptr) {
      body = json::build_json([this, x...](JsonObject root) mutable { this->json_func_(x..., root); });
    }
    std::vector<Header> request_headers;
    request_headers.reserve(this->request_headers_.size());
    for (const auto &[key, val] : this->request_headers_) {
      request_headers.push_back({key, val.value(x...)});
    }

    auto container = this->parent_->start(this->url_.value(x...).c_str(), this->method_.value(x...), body,
                                          request_headers, this->lower_case_collect_headers_);

    auto captured_args = std::make_tuple(x...);

    if (container == nullptr) {
      std::apply([this](Ts... captured_args_inner) { this->error_trigger_.trigger(captured_args_inner...); },
                 captured_args);
      return;
    }

#ifdef USE_HTTP_REQUEST_RESPONSE
    if (this->capture_response_.value(x...)) {
      size_t max_length = this->max_response_buffer_size_;
      std::string response_body;
      RAMAllocator<uint8_t> allocator;
      uint8_t *buf = allocator.allocate(max_length);
      if (buf != nullptr) {
        // NOTE: HttpContainer::read() має семантику, відмінну від сокетів BSD, — див. початок цього файлу
        // Замість прямої перевірки повернутих значень використовуйте допоміжну http_read_loop_result()
        size_t read_index = 0;
        uint32_t last_data_time = millis();
        const uint32_t read_timeout = this->parent_->get_timeout();
        while (container->get_bytes_read() < max_length) {
          int read_or_error = container->read(buf + read_index, std::min<size_t>(max_length - read_index, 512));
          App.feed_wdt();
          yield();
          auto result =
              http_read_loop_result(read_or_error, last_data_time, read_timeout, container->is_read_complete());
          if (result == HttpReadLoopResult::RETRY)
            continue;
          if (result != HttpReadLoopResult::DATA)
            break;  // COMPLETE, ERROR або TIMEOUT
          read_index += read_or_error;
        }
        response_body.reserve(read_index);
        response_body.assign((char *) buf, read_index);
        allocator.deallocate(buf, max_length);
      }
      std::apply(
          [this, &container, &response_body](Ts... captured_args_inner) {
            this->success_trigger_with_response_.trigger(container, response_body, captured_args_inner...);
          },
          captured_args);
    } else
#endif
    {
      std::apply([this, &container](
                     Ts... captured_args_inner) { this->success_trigger_.trigger(container, captured_args_inner...); },
                 captured_args);
    }
    container->end();
  }

 protected:
  void encode_json_(Ts... x, JsonObject root) {
    for (const auto &item : this->json_) {
      auto val = item.second;
      root[item.first] = val.value(x...);
    }
  }
  HttpRequestComponent *parent_;
  FixedVector<std::pair<const char *, TemplatableFn<const char *, Ts...>>> request_headers_{};
  std::vector<std::string> lower_case_collect_headers_{"content-type", "content-length"};
  FixedVector<std::pair<const char *, TemplatableValue<std::string, Ts...>>> json_{};
  std::function<void(Ts..., JsonObject)> json_func_{nullptr};
#ifdef USE_HTTP_REQUEST_RESPONSE
  Trigger<std::shared_ptr<HttpContainer>, std::string &, Ts...> success_trigger_with_response_;
#endif
  Trigger<std::shared_ptr<HttpContainer>, Ts...> success_trigger_;
  Trigger<Ts...> error_trigger_;

  size_t max_response_buffer_size_{SIZE_MAX};
};

}  // namespace esphome::http_request
