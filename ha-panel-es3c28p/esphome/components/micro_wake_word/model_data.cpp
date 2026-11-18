#include "model_data.h"

#ifdef USE_ESP32

#include <cstring>
#include "esphome/core/log.h"

#include <tensorflow/lite/core/c/common.h>
#include <tensorflow/lite/micro/micro_interpreter.h>

namespace esphome::micro_wake_word {

static const char *const TAG = "micro_wake_word";

ModelData::~ModelData() { this->deallocate_(); }

bool ModelData::allocate(size_t size) {
  // Відкидаємо одразу: перевиділення до нуля звільняє буфер і повертає null, тож data_ вказував би на звільнену
  // пам'ять. Модель нульової довжини однаково непридатна.
  if (size == 0) {
    ESP_LOGE(TAG, "Refusing to allocate a zero-length model");
    return false;
  }

  // Пам'ять уже виділено, тож перевиділяємо під новий розмір
  if (this->data_) {
    uint8_t *new_allocation = this->allocator_.reallocate(this->data_, size);
    if (new_allocation == nullptr) {
      ESP_LOGE(TAG, "Failed to reallocate %zu bytes", size);
      return false;
    }
    this->data_ = new_allocation;
    this->size_ = size;
    this->valid_ = false;  // З новими даними треба перевірити знову
    return true;
  }

  // Спершу пробуємо виділити в PSRAM
  this->data_ = this->allocator_.allocate(size);
  if (this->data_ == nullptr) {
    ESP_LOGE(TAG, "Failed to allocate %zu bytes", size);
    return false;
  }

  this->size_ = size;
  this->valid_ = false;
  return true;
}

void ModelData::deallocate_() {
  if (this->data_ != nullptr) {
    this->allocator_.deallocate(this->data_, this->size_);
    this->data_ = nullptr;
    this->size_ = 0;
    this->valid_ = false;
  }
}

const uint8_t *ModelData::get_model_pointer() const { return this->valid_ ? this->data_ : nullptr; }

uint8_t *ModelData::get_write_pointer() {
  this->valid_ = false;  // Під час запису позначаємо недійсною
  return this->data_;
}

bool ModelData::validate_and_mark_ready() {
  // Магічне число лежить у байтах 4-7, тож для його читання потрібно щонайменше 8 байтів.
  if (!this->data_ || this->size_ < 8) {
    ESP_LOGE(TAG, "Model data is null or too small");
    return false;
  }

  // Перевіряємо магічне число TFLite "TFL3" у байтах 4-7
  if (memcmp(this->data_ + 4, "TFL3", 4) != 0) {
    ESP_LOGE(TAG, "Invalid TFLite model magic number");
    return false;
  }

  // Байти 0-3 містять зсув кореневої таблиці. tflite::GetModel лише додає цей зсув до початку буфера,
  // тож перед читанням за цим зсувом перевіряємо, що він потрапляє всередину буфера.
  uint32_t root_offset;
  memcpy(&root_offset, this->data_, sizeof(root_offset));
  if (root_offset >= this->size_) {
    ESP_LOGE(TAG, "TFLite model root offset is out of bounds");
    return false;
  }

  const tflite::Model *model = tflite::GetModel(this->data_);
  if (model->version() != TFLITE_SCHEMA_VERSION) {
    ESP_LOGE(TAG, "TFLite model version mismatch (expected %d, got %" PRIu32 ")", TFLITE_SCHEMA_VERSION,
             model->version());
    return false;
  }

  this->valid_ = true;
  return true;
}

}  // namespace esphome::micro_wake_word

#endif  // USE_ESP32
