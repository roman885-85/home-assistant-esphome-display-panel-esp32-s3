#pragma once
// Сенсор FT6336 — код ПОТУЖНОГО РАДІО (див. __init__.py): YoFT6336::read() і TouchScreen::loop().
#include <functional>
#include "esphome/components/i2c/i2c.h"
#include "esphome/components/touch_latch/touch_latch.h"
#include "esphome/core/automation.h"
#include "esphome/core/component.h"
#include "esphome/core/helpers.h"

namespace esphome::radio_touch {

class RadioTouch : public Component, public i2c::I2CDevice {
 public:
  void setup() override;
  void loop() override;
  void dump_config() override;
  // після скидання сенсора в on_boot (700) — як ts.begin() радіо після імпульсу RST
  float get_setup_priority() const override { return setup_priority::DATA; }
  void set_latch(touch_latch::TouchLatch *tl) { this->tl_ = tl; }
  void set_calibration(int x_min, int x_max, int y_min, int y_max) {
    this->x_min_ = x_min; this->x_max_ = x_max; this->y_min_ = y_min; this->y_max_ = y_max;
  }
  // «екран пригашений або погас» (як extras.touchWake() радіо): такий дотик лише будить
  void set_dark(std::function<bool()> f) { this->dark_ = std::move(f); }
  Trigger<> *get_touch_trigger() { return &this->touch_trigger_; }
  uint32_t read_errors() const { return this->errors_; }
  uint32_t polls() const { return this->polls_; }

 protected:
  bool rd_(uint8_t reg, uint8_t *buf, uint8_t len);
  void read_();
  void point_(int16_t &x, int16_t &y);
  touch_latch::TouchLatch *tl_{nullptr};
  std::function<bool()> dark_;
  Trigger<> touch_trigger_;
  int x_min_{0}, x_max_{240}, y_min_{0}, y_max_{320};
  // стан, як у YoFT6336
  bool present_{false};
  bool is_touched_{false};
  uint8_t touches_{0};
  uint16_t px_[2]{}, py_[2]{};
  // стан, як у TouchScreen
  uint32_t touchdelay_{0};
  bool wastouched_{true};
  bool wake_only_{false};
  uint32_t errors_{0}, polls_{0};
  // поки палець на склі — цикл без сну: опитування справді раз на ~10 мс, як у радіо (там окрема задача)
  HighFrequencyLoopRequester hf_;
};

}  // namespace esphome::radio_touch
