#pragma once

#include "http_request.h"

#if defined(USE_ARDUINO) && !defined(USE_ESP32) && !defined(USE_LIBRETINY)

#if defined(USE_RP2)
#include <HTTPClient.h>
#include <WiFiClient.h>
#endif
#ifdef USE_ESP8266
#include <ESP8266HTTPClient.h>
#ifdef USE_HTTP_REQUEST_ESP8266_HTTPS
#include <WiFiClientSecure.h>
#endif
#endif

namespace esphome::http_request {

class HttpRequestArduino;

/// Скінченний автомат для декодування фрагментного кодування передачі в Arduino
enum class ChunkedState : uint8_t {
  CHUNK_HEADER,      ///< Читання шістнадцяткових цифр розміру фрагмента
  CHUNK_HEADER_EXT,  ///< Пропуск розширень фрагмента до \n
  CHUNK_DATA,        ///< Читання байтів даних фрагмента
  CHUNK_DATA_TRAIL,  ///< Пропуск \r\n після даних фрагмента
  CHUNK_TRAILER,     ///< Поглинання заголовків трейлера після останнього фрагмента розміру 0
  COMPLETE,          ///< Завершено: останній фрагмент і трейлер поглинуто
};

class HttpContainerArduino : public HttpContainer {
 public:
  int read(uint8_t *buf, size_t max_len) override;
  void end() override;

 protected:
  friend class HttpRequestArduino;
  HTTPClient client_{};

  /// Декодує фрагментне кодування передачі із сирого потоку
  int read_chunked_(uint8_t *buf, size_t max_len, WiFiClient *stream);
  /// Перехід від заголовка фрагмента до даних або трейлера залежно від розібраного розміру
  void chunk_header_complete_();
  ChunkedState chunk_state_{ChunkedState::CHUNK_HEADER};
  size_t chunk_remaining_{0};  ///< Скільки байтів лишилося в поточному фрагменті
};

class HttpRequestArduino final : public HttpRequestComponent {
 public:
#ifdef USE_ESP8266
  void set_tls_buffer_size_rx(uint16_t size) { this->tls_buffer_size_rx_ = size; }
  void set_tls_buffer_size_tx(uint16_t size) { this->tls_buffer_size_tx_ = size; }
#endif

 protected:
  std::shared_ptr<HttpContainer> perform(const char *url, const char *method, const std::string &body,
                                         const std::vector<Header> &request_headers,
                                         const std::vector<std::string> &lower_case_collect_headers) override;
#ifdef USE_ESP8266
  uint16_t tls_buffer_size_rx_{512};
  uint16_t tls_buffer_size_tx_{512};
#endif
};

}  // namespace esphome::http_request

#endif  // USE_ARDUINO && !USE_ESP32
