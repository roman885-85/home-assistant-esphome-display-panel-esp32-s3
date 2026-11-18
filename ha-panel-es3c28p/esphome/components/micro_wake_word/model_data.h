#pragma once

#ifdef USE_ESP32

#include <cstddef>
#include <cstdint>
#include "esphome/core/helpers.h"

namespace esphome::micro_wake_word {

// Володіє буфером із завантаженою під час роботи моделлю TFLite. Буфер розміщується переважно в PSRAM, а
// за її браком — у внутрішній пам'яті, тож пристрій без PSRAM усе одно може тримати одну модель. Буфер
// заповнюється через HTTP, цілісність перевіряє викликач (SHA256), а придатність заголовка TFLite — цей клас;
// далі буфер живе стільки, скільки WakeWordModel, що його використовує. Доступ до нього — лише через
// std::shared_ptr, тож копіювання й переміщення заборонено.
class ModelData {
 public:
  ModelData() = default;
  ~ModelData();

  // Без копіювання й переміщення
  ModelData(const ModelData &) = delete;
  ModelData &operator=(const ModelData &) = delete;
  ModelData(ModelData &&) = delete;
  ModelData &operator=(ModelData &&) = delete;

  // Виділити пам'ять для моделі
  bool allocate(size_t size);

  // Стабільний вказівник для TFLite (дійсний лише після validate_and_mark_ready())
  const uint8_t *get_model_pointer() const;

  // Вказівник для запису під час завантаження (робить модель недійсною)
  uint8_t *get_write_pointer();

  // Перевірити модель TFLite і позначити готовою до використання
  bool validate_and_mark_ready();

  // Чи модель дійсна й готова до використання
  bool is_valid() const { return this->valid_; }

  // Розмір даних моделі
  size_t size() const { return this->size_; }

  // Чи виділено пам'ять
  bool is_allocated() const { return this->data_ != nullptr; }

 protected:
  // Звільнити пам'ять
  void deallocate_();

  uint8_t *data_{nullptr};
  size_t size_{0};
  bool valid_{false};
  RAMAllocator<uint8_t> allocator_{RAMAllocator<uint8_t>::NONE};
};

}  // namespace esphome::micro_wake_word

#endif  // USE_ESP32
