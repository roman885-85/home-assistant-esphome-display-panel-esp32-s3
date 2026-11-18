#pragma once

#include "esphome/core/component.h"
#include "esphome/core/helpers.h"

#include "esphome/components/http_request/http_request.h"
#include "esphome/components/http_request/ota/ota_http_request.h"
#include "esphome/components/update/update_entity.h"

#ifdef USE_ESP32
#include <freertos/FreeRTOS.h>
#endif

namespace esphome::http_request {

namespace testing {
class HttpRequestUpdateTest;
}  // namespace testing

class HttpRequestUpdate;

// Одна перевірка маніфесту: передається з update() до задачі й назад до головного циклу.
struct TaskResult {
  HttpRequestUpdate *update{nullptr};
  const char *source_url{nullptr};  // URL, який читає ця перевірка; фіксується до її початку
  update::UpdateInfo info;
  const LogString *error_str{nullptr};  // задається в разі невдачі, nullptr у разі успіху
  bool owns_source_url{false};          // перевірка тримає буфер до свого завершення, див. begin_check_()
  bool choice{false};                   // Панель HA: «"choice": true» у manifest — версію вибрали в HA (можна й старішу)
};

class HttpRequestUpdate final : public update::UpdateEntity, public PollingComponent, public ota::OTAStateListener {
 public:
  void setup() override;
  void update() override;

  void perform(bool force) override;
  void check() override { this->update(); }

  ~HttpRequestUpdate() override { this->release_source_url_(); }

  /// Лише для згенерованого коду: літерал із конфігурації лежить у флеш-пам'яті весь час роботи
  /// програми, тож зберігається за вказівником.
  void set_source_url_static(const char *source_url) {
    this->release_source_url_();
    this->source_url_ = source_url;
  }
  /// Задає URL маніфесту під час роботи; рядок копіюється, тож його пам'ять може бути будь-якою.
  void set_source_url(const char *source_url) { this->set_source_url(source_url, strlen(source_url)); }
  void set_source_url(const std::string &source_url) { this->set_source_url(source_url.data(), source_url.size()); }
  void set_source_url(const char *source_url, size_t len);
  const char *get_source_url() const { return this->source_url_; }

  void set_request_parent(HttpRequestComponent *request_parent) { this->request_parent_ = request_parent; }
  void set_ota_parent(OtaHttpRequestComponent *ota_parent) { this->ota_parent_ = ota_parent; }

  float get_setup_priority() const override { return setup_priority::AFTER_WIFI; }

  void on_ota_state(ota::OTAState state, float progress, uint8_t error) override;

 protected:
  HttpRequestComponent *request_parent_;
  OtaHttpRequestComponent *ota_parent_;

  static void update_task(void *params);
#ifdef USE_ESP32
  TaskResult *task_result_{nullptr};  // задано, поки перевірка виконується в задачі оновлення
#endif
  uint8_t initial_check_remaining_{0};

 private:
  friend class testing::HttpRequestUpdateTest;
  void release_source_url_();
  // Перевірка до самого кінця читає той URL, з яким почалася, — у задачі оновлення або напряму через
  // автоматизацію, яку вона запускає. Володіння цим буфером переходить до перевірки, тож set_source_url
  // тим часом не може його звільнити; end_check_() повертає його назад або звільняє в головному циклі.
  void begin_check_(TaskResult *result);
  void end_check_(TaskResult *result);

  bool source_url_owned_{false};  // source_url_ скопіював сетер часу виконання; поле займає байти вирівнювання вище
  const char *source_url_{nullptr};
};

}  // namespace esphome::http_request
