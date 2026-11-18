#pragma once
// Дотики → екран панелі (pui) і меню з радіо: поворот, поправка калібрування, калібрування на екрані. Див. __init__.py.
#include <cstdint>
#include "esphome/core/component.h"

namespace esphome::touch_latch {

class TouchLatch : public Component {
 public:
  void setup() override;
  float get_setup_priority() const override { return setup_priority::PROCESSOR - 25.0f; }
  void set_scroll_limit(int v) { scroll_limit_ = v; }
  // Дотик від components/radio_touch (код ПОТУЖНОГО РАДІО, TouchScreen::loop): координати матриці 240×320, як у
  // штатного touchscreen ESPHome; тут — поворот на 90° (екран 320×240), поправка, а далі — зовнішній приймач.
  void press(int16_t x, int16_t y);
  void drag(int16_t x, int16_t y);
  void release();
  void wake();   // дотик до пригашеного екрана: лише розбудити (до відпускання нічого не натискається)
  // Те саме з екранними координатами (консоль USB «tap», «drag» — тим самим шляхом, що й палець)
  void press_screen(int16_t x, int16_t y);
  void drag_screen(int16_t x, int16_t y);

  // Поправка калібрування: x' = x·sx + ox, y' = y·sy + oy (поверх калібрування radio_touch).
  void set_correction(float sx, float ox, float sy, float oy) { sx_ = sx; ox_ = ox; sy_ = sy; oy_ = oy; }
  float sx() const { return sx_; }
  float ox() const { return ox_; }
  float sy() const { return sy_; }
  float oy() const { return oy_; }
  // Калібрування як у ПОТУЖНОМУ РАДІО (m2ui: CalibState): чотири позначки за 24 точки від країв — лівий верх, правий
  // верх, правий низ, лівий низ. Поки воно йде, дотики нікуди не йдуть: кожне відпускання — точка позначки (координати
  // без поправки). Після четвертої — нова поправка, або «невдало» (тоді лишається попередня).
  static constexpr int CAL_INSET = 24;
  void calib_start() { cal_step_ = 0; cal_active_ = true; cal_result_ = 0; }
  void calib_cancel() { cal_active_ = false; cal_result_ = -2; }
  bool calib_active() const { return cal_active_; }
  int calib_step() const { return cal_step_; }        // 0…3 — яку позначку чекаємо
  int calib_result() const { return cal_result_; }    // 0 — іде, 1 — готово, -1 — невдало, -2 — скасовано
  static int calib_target_x(int i) { return (i == 1 || i == 2) ? 320 - 1 - CAL_INSET : CAL_INSET; }
  static int calib_target_y(int i) { return (i >= 2) ? 240 - 1 - CAL_INSET : CAL_INSET; }
  void set_log(bool on) { log_ = on; }
  // Зовнішній приймач (pui): kind 1 — натиск, 2 — рух, 3 — відпускання (координати з поправкою). true на натиск —
  // увесь цей дотик (до відпускання) — йому.
  using ExtFn = bool (*)(uint8_t kind, int16_t x, int16_t y);
  void set_external(ExtFn f) { ext_ = f; }
  // дотик до пригашеного екрана й кожен натиск — «є хтось» (простій для пригашення рахує pui)
  using ActFn = void (*)();
  void set_on_activity(ActFn f) { act_ = f; }

 protected:
  void press_at_();
  void drag_at_();
  void calib_point_(int16_t x, int16_t y);
  void map_(int16_t x, int16_t y);
  int scroll_limit_{20};
  bool down_{false};
  int16_t cx_{0}, cy_{0};       // з поправкою — для екрана
  int16_t rx_{0}, ry_{0};       // без поправки — для калібрування
  int16_t px_{0}, py_{0};       // де палець торкнувся (для журналу)
  uint32_t t_down_{0};
  float sx_{1.0f}, ox_{0.0f}, sy_{1.0f}, oy_{0.0f};
  bool cal_active_{false};
  int cal_step_{0}, cal_result_{0};
  int16_t cal_x_[4]{}, cal_y_[4]{};
  bool log_{true};
  ExtFn ext_{nullptr};
  ActFn act_{nullptr};
  bool ext_touch_{false};   // поточний дотик забрав зовнішній приймач
};

}  // namespace esphome::touch_latch
