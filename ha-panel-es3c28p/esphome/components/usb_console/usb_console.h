#pragma once
#include <functional>
// Консоль USB: знімок екрана, натиски/проведення, команди застосунку. Див. __init__.py.
#ifdef USE_ESP32
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <string>
#include "esphome/core/automation.h"
#include "esphome/core/component.h"
#include "esphome/core/helpers.h"

namespace esphome::usb_console {

class UsbConsole : public Component {
 public:
  void setup() override;
  void loop() override;
  // до мережі не прив'язано
  float get_setup_priority() const override { return setup_priority::PROCESSOR - 30.0f; }
  void add_on_command_callback(std::function<void(std::string)> &&cb) { this->cbs_.add(std::move(cb)); }
  void reply(const std::string &s);   // рядок «@@ s» у порт (журнал на цей час мовчить)
  // зображення RGB565 (звичайний порядок байтів) у порт тим самим кадром, що й «shot»
  void send_image(uint32_t w, uint32_t h, const uint16_t *px);
  // tap/drag із консолі — туди ж, куди й справжній дотик: зовнішній приймач (меню з радіо) забирає дотик, якщо
  // повертає true на натиск (kind 1 — натиск, 2 — рух, 3 — відпускання)
  void set_external(bool (*f)(uint8_t kind, int16_t x, int16_t y)) { ext_ = f; }
  // «tap», «drag» — через touch_latch (як палець: меню радіо, сторінки, жести); kind 1 — натиск, 2 — рух, 3 — відпускання
  void set_inject(std::function<void(uint8_t kind, int16_t x, int16_t y)> f) { inj_ = std::move(f); }
  // «shot»: що зараз на екрані — 320×240 RGB565 (pui::snapshot)
  void set_shot(std::function<bool(uint16_t *)> f) { shot_fn_ = std::move(f); }
  // Панель не на USB (14.11.2026): та сама команда консолі з Home Assistant (дія API ui_cmd: «tap X Y», «drag …», «page N»…)
  // і знімок екрана по мережі (дія ui_shot): кадр 320×240 RGB565 віддається один раз тому, хто під'єднається до порту 8098
  // протягом хвилини (tools/net_shot.py). Так сторінки можна перевірити очима без кабелю.
  void run(const std::string &line) { this->handle_(line); }
  bool net_shot();

 protected:
  static void net_task_(void *arg);
  uint16_t *net_px_{nullptr};
  volatile bool net_busy_{false};
  bool (*ext_)(uint8_t, int16_t, int16_t){nullptr};
  std::function<void(uint8_t, int16_t, int16_t)> inj_;
  bool gext_{false};
  int16_t ex_{0}, ey_{0};
  static void reader_task_(void *arg);
  void handle_(const std::string &line);
  void ext_press_();
  void shot_();
  void write_raw_(const uint8_t *p, size_t n);
  QueueHandle_t q_{nullptr};
  CallbackManager<void(std::string)> cbs_;
  std::function<bool(uint16_t *)> shot_fn_;
  // жест: від (x0,y0) до (x1,y1) за ms; натиск = жест без руху
  bool g_on_{false};
  int16_t gx0_{0}, gy0_{0}, gx1_{0}, gy1_{0};
  uint32_t gt0_{0}, gms_{0};
  volatile int16_t vx_{0}, vy_{0};
  volatile bool vp_{false};
};

class CommandTrigger : public Trigger<std::string> {
 public:
  explicit CommandTrigger(UsbConsole *parent) {
    parent->add_on_command_callback([this](std::string x) { this->trigger(x); });
  }
};

}  // namespace esphome::usb_console
#endif
