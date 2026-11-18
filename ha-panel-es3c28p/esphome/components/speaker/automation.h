#pragma once

#include "esphome/core/automation.h"
#include "speaker.h"

#include <vector>

namespace esphome::speaker {

template<typename... Ts> class PlayAction final : public Action<Ts...>, public Parented<Speaker> {
 public:
  void set_data_template(std::vector<uint8_t> (*func)(Ts...)) {
    this->data_.func = func;
    this->len_ = -1;  // Значення-маркер означає режим шаблону
  }

  void set_data_static(const uint8_t *data, size_t len) {
    this->data_.data = data;
    this->len_ = len;  // Довжина >= 0 означає статичний режим
  }

  void play(const Ts &...x) override {
    if (this->len_ >= 0) {
      // Статичний режим: передаємо вказівник напряму в play(const uint8_t *, size_t)
      this->parent_->play(this->data_.data, static_cast<size_t>(this->len_));
    } else {
      // Режим шаблону: викликаємо функцію й передаємо вектор у play(const std::vector<uint8_t> &)
      auto val = this->data_.func(x...);
      this->parent_->play(val);
    }
  }

 protected:
  ssize_t len_{-1};  // -1 = режим шаблону, >=0 = статичний режим із довжиною
  union Data {
    std::vector<uint8_t> (*func)(Ts...);  // Вказівник на функцію (лямбди без стану)
    const uint8_t *data;                  // Вказівник на статичні дані у флеш-пам'яті
  } data_;
};

}  // namespace esphome::speaker
