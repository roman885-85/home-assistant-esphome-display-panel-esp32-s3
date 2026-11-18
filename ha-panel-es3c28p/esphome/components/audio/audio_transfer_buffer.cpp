#include "audio_transfer_buffer.h"

#ifdef USE_ESP32

#include <cstring>

#include "esphome/core/helpers.h"

namespace esphome::audio {

AudioTransferBuffer::~AudioTransferBuffer() { this->deallocate_buffer_(); };

std::unique_ptr<AudioSinkTransferBuffer> AudioSinkTransferBuffer::create(size_t buffer_size) {
  std::unique_ptr<AudioSinkTransferBuffer> sink_buffer = make_unique<AudioSinkTransferBuffer>();

  if (!sink_buffer->allocate_buffer_(buffer_size)) {
    return nullptr;
  }

  return sink_buffer;
}

std::unique_ptr<AudioSourceTransferBuffer> AudioSourceTransferBuffer::create(size_t buffer_size) {
  std::unique_ptr<AudioSourceTransferBuffer> source_buffer = make_unique<AudioSourceTransferBuffer>();

  if (!source_buffer->allocate_buffer_(buffer_size)) {
    return nullptr;
  }

  return source_buffer;
}

size_t AudioTransferBuffer::free() const {
  if (this->buffer_size_ == 0) {
    return 0;
  }
  return this->buffer_size_ - (this->buffer_length_ + (this->data_start_ - this->buffer_));
}

void AudioTransferBuffer::decrease_buffer_length(size_t bytes) {
  this->buffer_length_ -= bytes;
  if (this->buffer_length_ > 0) {
    this->data_start_ += bytes;
  } else {
    // Усі дані в буфері спожито — скидаємо вказівник початку
    this->data_start_ = this->buffer_;
  }
}

void AudioTransferBuffer::increase_buffer_length(size_t bytes) { this->buffer_length_ += bytes; }

void AudioTransferBuffer::clear_buffered_data() {
  this->buffer_length_ = 0;
  if (this->ring_buffer_ != nullptr) {
    this->ring_buffer_->reset();
  }
}

void AudioSinkTransferBuffer::clear_buffered_data() {
  this->buffer_length_ = 0;
  if (this->ring_buffer_ != nullptr) {
    this->ring_buffer_->reset();
  }
#ifdef USE_SPEAKER
  if (this->speaker_ != nullptr) {
    this->speaker_->stop();
  }
#endif
}

bool AudioTransferBuffer::has_buffered_data() const {
  if (this->ring_buffer_ != nullptr) {
    return ((this->ring_buffer_->available() > 0) || (this->available() > 0));
  }
  return (this->available() > 0);
}

bool AudioTransferBuffer::reallocate(size_t new_buffer_size) {
  if (this->buffer_ == nullptr) {
    return this->allocate_buffer_(new_buffer_size);
  }

  if (new_buffer_size < this->buffer_length_) {
    // Новий розмір замалий для наявних даних
    return false;
  }

  // Зсуваємо наявні дані на початок буфера, щоб realloc їх зберіг
  if ((this->buffer_length_ > 0) && (this->data_start_ != this->buffer_)) {
    std::memmove(this->buffer_, this->data_start_, this->buffer_length_);
    this->data_start_ = this->buffer_;
  }

  RAMAllocator<uint8_t> allocator;
  uint8_t *new_buffer = allocator.reallocate(this->buffer_, new_buffer_size);
  if (new_buffer == nullptr) {
    // Перевиділити не вдалося, але початковий буфер досі дійсний
    return false;
  }

  this->buffer_ = new_buffer;
  this->data_start_ = this->buffer_;
  this->buffer_size_ = new_buffer_size;
  return true;
}

bool AudioTransferBuffer::allocate_buffer_(size_t buffer_size) {
  this->buffer_size_ = buffer_size;

  RAMAllocator<uint8_t> allocator;

  this->buffer_ = allocator.allocate(this->buffer_size_);
  if (this->buffer_ == nullptr) {
    return false;
  }

  this->data_start_ = this->buffer_;
  this->buffer_length_ = 0;

  return true;
}

void AudioTransferBuffer::deallocate_buffer_() {
  if (this->buffer_ != nullptr) {
    RAMAllocator<uint8_t> allocator;
    allocator.deallocate(this->buffer_, this->buffer_size_);
    this->buffer_ = nullptr;
    this->data_start_ = nullptr;
  }

  this->buffer_size_ = 0;
  this->buffer_length_ = 0;
}

size_t AudioSourceTransferBuffer::transfer_data_from_source(TickType_t ticks_to_wait, bool pre_shift) {
  if (pre_shift) {
    // Зсуваємо дані на початок буфера
    if (this->buffer_length_ > 0) {
      std::memmove(this->buffer_, this->data_start_, this->buffer_length_);
    }
    this->data_start_ = this->buffer_;
  }

  size_t bytes_to_read = AudioTransferBuffer::free();
  size_t bytes_read = 0;
  if (bytes_to_read > 0) {
    if (this->ring_buffer_ != nullptr) {
      bytes_read = this->ring_buffer_->read((void *) this->get_buffer_end(), bytes_to_read, ticks_to_wait);
    }

    this->increase_buffer_length(bytes_read);
  }
  return bytes_read;
}

size_t AudioSinkTransferBuffer::transfer_data_to_sink(TickType_t ticks_to_wait, bool post_shift) {
  size_t bytes_written = 0;
  if (this->available()) {
#ifdef USE_SPEAKER
    if (this->speaker_ != nullptr) {
      bytes_written = this->speaker_->play(this->data_start_, this->available(), ticks_to_wait);
    } else
#endif
        if (this->ring_buffer_ != nullptr) {
      bytes_written =
          this->ring_buffer_->write_without_replacement((void *) this->data_start_, this->available(), ticks_to_wait);
    } else if (this->sink_callback_ != nullptr) {
      bytes_written = this->sink_callback_->audio_sink_write(this->data_start_, this->available(), ticks_to_wait);
    }

    this->decrease_buffer_length(bytes_written);
  }

  if (post_shift) {
    // Зсуваємо незаписані дані на початок буфера
    std::memmove(this->buffer_, this->data_start_, this->buffer_length_);
    this->data_start_ = this->buffer_;
  }

  return bytes_written;
}

bool AudioSinkTransferBuffer::has_buffered_data() const {
#ifdef USE_SPEAKER
  if (this->speaker_ != nullptr) {
    return (this->speaker_->has_buffered_data() || (this->available() > 0));
  }
#endif
  if (this->ring_buffer_ != nullptr) {
    return ((this->ring_buffer_->available() > 0) || (this->available() > 0));
  }
  return (this->available() > 0);
}

size_t AudioSourceTransferBuffer::free() const { return AudioTransferBuffer::free(); }

bool AudioSourceTransferBuffer::has_buffered_data() const { return AudioTransferBuffer::has_buffered_data(); }

void ConstAudioSourceBuffer::set_data(const uint8_t *data, size_t length) {
  this->data_start_ = data;
  this->length_ = length;
}

void ConstAudioSourceBuffer::consume(size_t bytes) {
  bytes = std::min(bytes, this->length_);
  this->length_ -= bytes;
  this->data_start_ += bytes;
}

std::unique_ptr<RingBufferAudioSource> RingBufferAudioSource::create(
    std::shared_ptr<ring_buffer::RingBuffer> ring_buffer, size_t max_fill_bytes, uint8_t alignment_bytes) {
  if (ring_buffer == nullptr || max_fill_bytes == 0 || alignment_bytes == 0 || alignment_bytes > MAX_ALIGNMENT_BYTES) {
    return nullptr;
  }
  return std::unique_ptr<RingBufferAudioSource>(
      new RingBufferAudioSource(std::move(ring_buffer), max_fill_bytes, alignment_bytes));
}

RingBufferAudioSource::~RingBufferAudioSource() {
  if (this->acquired_item_ != nullptr) {
    this->ring_buffer_->receive_release(this->acquired_item_);
    this->acquired_item_ = nullptr;
  }
}

void RingBufferAudioSource::release_item_() {
  if (this->acquired_item_ == nullptr) {
    return;
  }
  if (this->item_trailing_length_ > 0) {
    // Перш ніж повернути елемент, копіюємо хвостові байти неповного кадру в буфер зшивання; наступний
    // fill() доповнить кадр з початку наступного фрагмента.
    std::memcpy(this->splice_buffer_, this->item_trailing_ptr_, this->item_trailing_length_);
    this->splice_length_ = this->item_trailing_length_;
    this->item_trailing_ptr_ = nullptr;
    this->item_trailing_length_ = 0;
  }
  this->ring_buffer_->receive_release(this->acquired_item_);
  this->acquired_item_ = nullptr;
}

void RingBufferAudioSource::consume(size_t bytes) {
  bytes = std::min(bytes, this->current_available_);
  this->current_data_ += bytes;
  this->current_available_ -= bytes;
  // Дані з черги стають видимими лише у fill(): викликач дізнається про нові дані з її результату, а не
  // отримує їх непомітно після consume(). Коли від утримуваного елемента вже ніщо не залежить
  // (немає ні видимих байтів, ні ділянки в черзі), звільняємо його одразу, щоб записувачі могли знову
  // використати це місце кільцевого буфера, навіть якщо fill() більше не викличуть.
  if (this->current_available_ == 0 && this->queued_length_ == 0) {
    this->release_item_();
  }
}

void RingBufferAudioSource::clear_buffered_data() {
  // Звільняємо утримуваний елемент до reset(), щоб джерело вже не посилалося на пам'ять, яку reset() забере.
  if (this->acquired_item_ != nullptr) {
    this->ring_buffer_->receive_release(this->acquired_item_);
    this->acquired_item_ = nullptr;
  }
  this->current_data_ = nullptr;
  this->current_available_ = 0;
  this->queued_data_ = nullptr;
  this->queued_length_ = 0;
  this->item_trailing_ptr_ = nullptr;
  this->item_trailing_length_ = 0;
  this->splice_length_ = 0;
  this->ring_buffer_->reset();
}

bool RingBufferAudioSource::has_buffered_data() const {
  // splice_length_ тут навмисно не враховується. Він описує неповний кадр, решта байтів якого ще має
  // надійти через кільцевий буфер, а їх уже показує ring_buffer_->available(). Якби рахувати його окремо,
  // цикл дочитування застряг би, коли потік обривається посеред кадру й ці байти-доповнення так і не
  // надходять.
  return (this->current_available_ > 0) || (this->queued_length_ > 0) || (this->ring_buffer_->available() > 0);
}

size_t RingBufferAudioSource::fill(TickType_t ticks_to_wait, bool /*pre_shift*/) {
  if (this->current_available_ > 0) {
    // Викликач ще не дочитав поточну видиму ділянку
    return 0;
  }

  // Якщо в черзі чекає ділянка (вирівняний залишок нового фрагмента після зшитого кадру),
  // робимо її видимою й повідомляємо її розмір як нові дані.
  if (this->queued_length_ > 0) {
    this->current_data_ = this->queued_data_;
    this->current_available_ = this->queued_length_;
    this->queued_data_ = nullptr;
    this->queued_length_ = 0;
    return this->current_available_;
  }

  // Нічого не видно й нічого немає в черзі: звільняємо попередній утримуваний елемент (зберігши хвіст
  // неповного кадру в splice_buffer_) і беремо новий фрагмент.
  this->release_item_();

  size_t chunk_length = 0;
  void *item = this->ring_buffer_->receive_acquire(chunk_length, this->max_fill_bytes_, ticks_to_wait);
  if (item == nullptr) {
    return 0;
  }

  uint8_t *chunk_data = static_cast<uint8_t *>(item);
  bool exposing_splice_frame = false;

  // Доповнюємо незавершений зшиваний кадр з початку нового фрагмента.
  if (this->splice_length_ > 0) {
    const size_t needed = static_cast<size_t>(this->alignment_bytes_) - this->splice_length_;
    if (chunk_length < needed) {
      // Даних для доповнення зшиваного кадру ще замало; забираємо все й чекаємо на решту.
      std::memcpy(this->splice_buffer_ + this->splice_length_, chunk_data, chunk_length);
      this->splice_length_ += chunk_length;
      this->ring_buffer_->receive_release(item);
      return 0;
    }
    std::memcpy(this->splice_buffer_ + this->splice_length_, chunk_data, needed);
    chunk_data += needed;
    chunk_length -= needed;
    this->splice_length_ = 0;
    exposing_splice_frame = true;
  }

  this->acquired_item_ = item;

  // Ділимо решту фрагмента на вирівняну ділянку й хвіст неповного кадру (можливо, нульової довжини).
  const size_t trailing = (this->alignment_bytes_ > 1) ? (chunk_length % this->alignment_bytes_) : 0;
  const size_t aligned_bytes = chunk_length - trailing;
  if (trailing > 0) {
    this->item_trailing_ptr_ = chunk_data + aligned_bytes;
    this->item_trailing_length_ = trailing;
  }

  if (exposing_splice_frame) {
    // Робимо видимим зшитий кадр зі splice_buffer_, а вирівняну ділянку фрагмента ставимо в чергу до наступного
    // виклику fill().
    this->current_data_ = this->splice_buffer_;
    this->current_available_ = this->alignment_bytes_;
    this->queued_data_ = chunk_data;
    this->queued_length_ = aligned_bytes;
    return this->alignment_bytes_;
  }

  if (aligned_bytes == 0) {
    // Увесь фрагмент — хвіст неповного кадру (можливо лише тоді, коли вирівнювання більше за розмір фрагмента).
    // Зберігаємо його в буфер зшивання й звільняємо елемент, щоб наступний fill() зміг доповнити кадр.
    this->release_item_();
    return 0;
  }

  this->current_data_ = chunk_data;
  this->current_available_ = aligned_bytes;
  return aligned_bytes;
}

}  // namespace esphome::audio

#endif
