#include "radio_touch.h"
#include "esphome/core/hal.h"
#include "esphome/core/log.h"

namespace esphome::radio_touch {

static const char *const TAG = "radio_touch";

#define FT6336_TD_STATUS 0x02
#define FT6336_TOUCH_1 0x03
#define FT6336_CHIP_ID 0xA8   // FocalTech ID, має бути 0x11

// Wire.beginTransmission / write(reg) / endTransmission(false) / requestFrom(len) — те саме повторним стартом
bool RadioTouch::rd_(uint8_t reg, uint8_t *buf, uint8_t len) {
  if (this->read_register(reg, buf, len) != i2c::ERROR_OK) {
    this->errors_++;
    return false;
  }
  return true;
}

// YoFT6336::begin(): скидання вже зроблено (on_boot), лишається перевірка ідентифікатора
void RadioTouch::setup() {
  uint8_t id = 0;
  this->present_ = this->rd_(FT6336_CHIP_ID, &id, 1) && id == 0x11;
  if (!this->present_) ESP_LOGE(TAG, "FT6336 не відповідає по I2C (ідентифікатор 0x%02X)", id);
  else ESP_LOGI(TAG, "FT6336: ідентифікатор 0x11; читання й розбір дотику — як у ПОТУЖНОМУ РАДІО");
}

void RadioTouch::dump_config() {
  ESP_LOGCONFIG(TAG, "Сенсор FT6336 (код ПОТУЖНОГО РАДІО): опитування раз на >10 мс");
  LOG_I2C_DEVICE(this);
}

// YoFT6336::read(): стан, потім кожна точка окремим читанням; помилка I2C — «не торкаються»
void RadioTouch::read_() {
  if (!this->present_) { this->is_touched_ = false; this->touches_ = 0; return; }
  uint8_t st = 0;
  if (!this->rd_(FT6336_TD_STATUS, &st, 1)) { this->is_touched_ = false; this->touches_ = 0; return; }
  this->touches_ = st & 0x0F;
  this->is_touched_ = (this->touches_ > 0 && this->touches_ < 3);
  if (!this->is_touched_) return;
  for (uint8_t i = 0; i < this->touches_ && i < 2; i++) {
    uint8_t d[4];
    if (!this->rd_(FT6336_TOUCH_1 + i * 6, d, 4)) { this->is_touched_ = false; return; }
    this->px_[i] = (uint16_t) ((d[0] & 0x0F) << 8) | d[1];
    this->py_[i] = (uint16_t) ((d[2] & 0x0F) << 8) | d[3];
  }
}

// TouchScreen::_point(): перша точка. Перерахунок у координати екрана — як у штатного touchscreen ESPHome цієї панелі
// (normalize_ між calibration min/max → 0…0xfff → розмір матриці 240×320); поворот і поправку робить touch_latch.
void RadioTouch::point_(int16_t &x, int16_t &y) {
  auto norm = [](int v, int lo, int hi) -> int { return v <= lo ? 0 : (v >= hi ? 0xfff : 0xfff * (v - lo) / (hi - lo)); };
  x = (int16_t) (norm(this->px_[0], this->x_min_, this->x_max_) * 240 / 0x1000);
  y = (int16_t) (norm(this->py_[0], this->y_min_, this->y_max_) * 320 / 0x1000);
}

// TouchScreen::loop()
void RadioTouch::loop() {
  if (millis() - this->touchdelay_ <= 10) return;   // 100 разів на секунду: швидкий тик інакше губиться
  this->touchdelay_ = millis();
  this->read_();
  this->polls_++;
  const bool istouched = this->is_touched_;

  // Дотик до погаслого (пригашеного) екрана лише будить його і далі, до відпускання, нічого не натискає: людина не
  // бачить, куди влучила.
  if (istouched && !this->wastouched_) {
    if (this->dark_ && this->dark_()) this->wake_only_ = true;
    this->touch_trigger_.trigger();
  }
  if (this->wake_only_) {
    if (istouched && !this->wastouched_) this->tl_->wake();
    if (!istouched && this->wastouched_) this->hf_.stop();
    if (!istouched) this->wake_only_ = false;
    this->wastouched_ = istouched;
    return;
  }

  if (istouched && !this->wastouched_) this->hf_.start();
  else if (!istouched && this->wastouched_) this->hf_.stop();
  if (istouched) {
    int16_t x, y;
    this->point_(x, y);
    if (!this->wastouched_) this->tl_->press(x, y);
    else this->tl_->drag(x, y);   // кожна точка ведення: відпускання отримає останню, а не ту, де палець почав
  } else if (this->wastouched_) {
    this->tl_->release();
  }
  this->wastouched_ = istouched;
}

}  // namespace esphome::radio_touch
