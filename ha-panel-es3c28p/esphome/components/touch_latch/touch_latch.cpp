#include "touch_latch.h"
#include "esphome/core/hal.h"
#include "esphome/core/log.h"
#include <algorithm>
#include <cmath>
#include <cstdlib>

namespace esphome::touch_latch {

static const char *const TAG = "touch_latch";

void TouchLatch::setup() {
  ESP_LOGI(TAG, "Дотики (код радіо, components/radio_touch) → екран панелі (pui) і меню з радіо; поворот 90°");
}

// координати матриці (як tp.x/tp.y штатного touchscreen, 240×320) → екран 320×240: той самий поворот, що робив міст
// LVGL (rotation: 90 — x' = y, y' = 240 − x − 1), і поправка
void TouchLatch::map_(int16_t nx, int16_t ny) {
  const int32_t x = ny, y = 240 - (int32_t) nx - 1;
  this->rx_ = (int16_t) x;
  this->ry_ = (int16_t) y;
  const float fx = (float) x * this->sx_ + this->ox_, fy = (float) y * this->sy_ + this->oy_;
  this->cx_ = (int16_t) std::max<int32_t>(0, std::min<int32_t>(319, (int32_t) lroundf(fx)));
  this->cy_ = (int16_t) std::max<int32_t>(0, std::min<int32_t>(239, (int32_t) lroundf(fy)));
}

// TouchScreen::loop радіо: перший дотик — onPress; відкрите меню забирає дотик собі цілком (до відпускання)
void TouchLatch::press(int16_t x, int16_t y) {
  this->map_(x, y);
  this->press_at_();
}
void TouchLatch::press_screen(int16_t x, int16_t y) {
  this->cx_ = this->rx_ = (int16_t) std::max<int32_t>(0, std::min<int32_t>(319, x));
  this->cy_ = this->ry_ = (int16_t) std::max<int32_t>(0, std::min<int32_t>(239, y));
  this->press_at_();
}
void TouchLatch::press_at_() {
  this->px_ = this->cx_;
  this->py_ = this->cy_;
  this->t_down_ = millis();
  if (this->log_)
    ESP_LOGI(TAG, "дотик %d,%d (до поправки %d,%d) [%u]", this->cx_, this->cy_, this->rx_, this->ry_, (unsigned) this->t_down_);
  this->down_ = true;
  if (this->act_) this->act_();
  if (this->cal_active_) return;
  this->ext_touch_ = this->ext_ != nullptr && this->ext_(1, this->cx_, this->cy_);
}

// кожна точка ведення (у радіо: «запам'ятовуємо КОЖНУ точку — при відпусканні меню отримує останню»)
void TouchLatch::drag(int16_t x, int16_t y) {
  if (!this->down_) return;
  this->map_(x, y);
  this->drag_at_();
}
void TouchLatch::drag_screen(int16_t x, int16_t y) {
  if (!this->down_) return;
  this->cx_ = this->rx_ = (int16_t) std::max<int32_t>(0, std::min<int32_t>(319, x));
  this->cy_ = this->ry_ = (int16_t) std::max<int32_t>(0, std::min<int32_t>(239, y));
  this->drag_at_();
}
void TouchLatch::drag_at_() {
  if (this->cal_active_) return;
  if (this->ext_touch_) this->ext_(2, this->cx_, this->cy_);
}

void TouchLatch::release() {
  if (!this->down_) return;
  this->down_ = false;
  if (this->log_)
    ESP_LOGI(TAG, "відпущено %d,%d за %u мс%s", this->cx_, this->cy_, (unsigned) (millis() - this->t_down_),
             (abs(this->cx_ - this->px_) > this->scroll_limit_ || abs(this->cy_ - this->py_) > this->scroll_limit_)
                 ? " (з рухом — прокрутка, не натиск)" : "");
  if (this->cal_active_) {
    this->calib_point_(this->rx_, this->ry_);
    return;
  }
  if (this->ext_touch_) {
    this->ext_touch_ = false;
    this->ext_(3, this->cx_, this->cy_);
  }
}

void TouchLatch::wake() {
  if (this->act_) this->act_();   // «пригасити через …» рахує від дотику — bl_apply поверне яскравість
  if (this->log_) ESP_LOGI(TAG, "дотик до пригашеного екрана — лише розбудити (як у радіо), до відпускання нічого не натискається");
}

void TouchLatch::calib_point_(int16_t x, int16_t y) {
  this->cal_x_[this->cal_step_] = x;
  this->cal_y_[this->cal_step_] = y;
  ESP_LOGI(TAG, "калібрування: позначка %d (%d,%d) — палець %d,%d", this->cal_step_ + 1,
           calib_target_x(this->cal_step_), calib_target_y(this->cal_step_), x, y);
  if (++this->cal_step_ < 4) return;
  this->cal_active_ = false;
  // ліві позначки — 0 і 3, праві — 1 і 2; верхні — 0 і 1, нижні — 2 і 3
  const float xl = (this->cal_x_[0] + this->cal_x_[3]) / 2.0f, xr = (this->cal_x_[1] + this->cal_x_[2]) / 2.0f;
  const float yt = (this->cal_y_[0] + this->cal_y_[1]) / 2.0f, yb = (this->cal_y_[2] + this->cal_y_[3]) / 2.0f;
  const float lo = CAL_INSET, xhi = 320 - 1 - CAL_INSET, yhi = 240 - 1 - CAL_INSET;
  const float dx = xr - xl, dy = yb - yt;
  // захист від промаху (торкнулись не там): розмах має бути близький до відстані між позначками
  if (dx < (xhi - lo) * 0.6f || dx > (xhi - lo) * 1.5f || dy < (yhi - lo) * 0.6f || dy > (yhi - lo) * 1.5f) {
    ESP_LOGW(TAG, "калібрування невдале: розмах %.0f×%.0f замість %.0f×%.0f — лишаю попереднє", dx, dy, xhi - lo, yhi - lo);
    this->cal_result_ = -1;
    return;
  }
  this->sx_ = (xhi - lo) / dx;
  this->ox_ = lo - xl * this->sx_;
  this->sy_ = (yhi - lo) / dy;
  this->oy_ = lo - yt * this->sy_;
  ESP_LOGI(TAG, "калібрування готове: x' = x·%.3f %+.1f, y' = y·%.3f %+.1f", this->sx_, this->ox_, this->sy_, this->oy_);
  this->cal_result_ = 1;
}

}  // namespace esphome::touch_latch
