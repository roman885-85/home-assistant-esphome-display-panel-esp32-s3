#pragma once

#ifdef USE_ESP32
#include "esphome/components/ring_buffer/ring_buffer.h"
#include "esphome/core/defines.h"

#ifdef USE_SPEAKER
#include "esphome/components/speaker/speaker.h"
#endif

#include "esp_err.h"

#include <freertos/FreeRTOS.h>

namespace esphome::audio {

/// @brief Абстрактний інтерфейс для запису декодованих аудіоданих у приймач.
class AudioSinkCallback {
 public:
  virtual size_t audio_sink_write(uint8_t *data, size_t length, TickType_t ticks_to_wait) = 0;
};

class AudioTransferBuffer {
  /*
   * @brief Клас, що забезпечує передавання даних між буфером і джерелом або приймачем звуку.
   * Буфер передачі — звичайний масив C, що тимчасово зберігає дані для обробки в інших аудіокомпонентах.
   * Буфери передачі і для приймача, і для джерела можуть мати кільцевий буфер як приймач/джерело.
   *   - Кільцевий буфер зберігається в shared_ptr, тож знищення об'єкта буфера передачі звільняє володіння ним.
   */
 public:
  /// @brief Деструктор, що звільняє буфер передачі
  ~AudioTransferBuffer();

  /// @brief Повертає вказівник на початок буфера передачі, звідки можна прочитати available() байтів наявних даних
  uint8_t *get_buffer_start() const { return this->data_start_; }

  /// @brief Повертає вказівник на кінець буфера передачі, куди можна записати free() байтів нових даних
  uint8_t *get_buffer_end() const { return this->data_start_ + this->buffer_length_; }

  /// @brief Оновлює внутрішній стан буфера передачі. Слід викликати після читання даних
  /// @param bytes Кількість спожитих/прочитаних байтів
  void decrease_buffer_length(size_t bytes);

  /// @brief Оновлює внутрішній стан буфера передачі. Слід викликати після запису даних
  /// @param bytes Кількість записаних байтів
  void increase_buffer_length(size_t bytes);

  /// @brief Повертає кількість байтів у буфері передачі, доступних зараз для читання
  size_t available() const { return this->buffer_length_; }

  /// @brief Повертає кількість байтів, виділених під буфер передачі
  size_t capacity() const { return this->buffer_size_; }

  /// @brief Повертає кількість вільних зараз байтів буфера передачі, доступних для запису
  size_t free() const;

  /// Панель HA (18.11, медіатека): скільки вже лежить у кільці-приймачі (файл із карти читається не наперед на 1 МБ, а
  /// з невеликим запасом — тоді й закладка «де зупинились» лише на кілька секунд раніше почутого)
  size_t sink_available() const { return this->ring_buffer_ != nullptr ? this->ring_buffer_->available() : 0; }

  /// @brief Очищає дані в буфері передачі та, якщо можливо, у джерелі/приймачі.
  virtual void clear_buffered_data();

  /// @brief Перевіряє, чи є якісь дані в буфері передачі або в джерелі/приймачі.
  /// @return True, якщо дані є, інакше false.
  virtual bool has_buffered_data() const;

  /// @brief Перевиділяє буфер передачі, зберігаючи наявні дані.
  /// @param new_buffer_size Новий розмір у байтах. Має бути не менший за available().
  /// @return True у разі успіху, інакше false. У разі невдачі початковий буфер лишається дійсним.
  bool reallocate(size_t new_buffer_size);

 protected:
  /// @brief Виділяє буфер передачі в зовнішній пам'яті, якщо вона є.
  /// @param buffer_size Кількість байтів для виділення
  /// @return True у разі успіху, інакше false.
  bool allocate_buffer_(size_t buffer_size);

  /// @brief Звільняє буфер і скидає змінні класу.
  void deallocate_buffer_();

  // Можливе джерело або приймач для буфера передачі
  std::shared_ptr<ring_buffer::RingBuffer> ring_buffer_;

  uint8_t *buffer_{nullptr};
  uint8_t *data_start_{nullptr};

  size_t buffer_size_{0};
  size_t buffer_length_{0};
};

class AudioSinkTransferBuffer : public AudioTransferBuffer {
  /*
   * @brief Клас, що реалізує буфер передачі для приймачів звуку.
   * Уміє записувати оброблені дані з буфера передачі в кільцевий буфер або компонент speaker.
   */
 public:
  /// @brief Створює новий буфер передачі для приймача.
  /// @param buffer_size Розмір буфера передачі в байтах.
  /// @return unique_ptr, якщо пам'ять успішно виділено, інакше nullptr
  static std::unique_ptr<AudioSinkTransferBuffer> create(size_t buffer_size);

  /// @brief Записує всі доступні дані з буфера передачі в приймач.
  /// @param ticks_to_wait Скільки тиків FreeRTOS блокуватися, чекаючи, доки в приймачі звільниться досить місця
  /// @param post_shift Якщо true, після передавання в приймач уся решта даних зсувається на початок буфера.
  ///                   Типово true.
  /// @return Кількість записаних байтів
  size_t transfer_data_to_sink(TickType_t ticks_to_wait, bool post_shift = true);

  /// @brief Додає кільцевий буфер як приймач буфера передачі.
  /// @param ring_buffer weak_ptr на виділений кільцевий буфер
  void set_sink(const std::weak_ptr<ring_buffer::RingBuffer> &ring_buffer) { this->ring_buffer_ = ring_buffer.lock(); }

#ifdef USE_SPEAKER
  /// @brief Додає динамік як приймач буфера передачі.
  /// @param speaker Вказівник на компонент speaker
  void set_sink(speaker::Speaker *speaker) { this->speaker_ = speaker; }
#endif

  /// @brief Додає зворотний виклик як приймач буфера передачі.
  /// @param callback Вказівник на реалізацію AudioSinkCallback
  void set_sink(AudioSinkCallback *callback) { this->sink_callback_ = callback; }

  void clear_buffered_data() override;

  bool has_buffered_data() const override;

 protected:
#ifdef USE_SPEAKER
  speaker::Speaker *speaker_{nullptr};
#endif
  AudioSinkCallback *sink_callback_{nullptr};
};

/// @brief Абстрактний інтерфейс для читання аудіоданих із буфера.
/// Дає спільний інтерфейс читання і для змінюваних буферів передачі, і для константних буферів лише для читання.
class AudioReadableBuffer {
 public:
  virtual ~AudioReadableBuffer() = default;

  /// @brief Повертає вказівник на початок даних для читання
  virtual const uint8_t *data() const = 0;

  /// @brief Повертає кількість байтів, доступних для читання
  virtual size_t available() const = 0;

  /// @brief Повертає кількість вільних байтів, доступних для запису. Для буферів лише для читання типово 0.
  virtual size_t free() const { return 0; }

  /// @brief Просуває позицію читання за спожиті дані
  /// @param bytes Кількість спожитих байтів
  virtual void consume(size_t bytes) = 0;

  /// @brief Перевіряє, чи є дані в буфері
  virtual bool has_buffered_data() const = 0;

  /// @brief Поповнює буфер з його джерела. Для буферів лише для читання типово нічого не робить.
  /// @param ticks_to_wait Скільки тиків FreeRTOS блокуватися в очікуванні даних
  /// @param pre_shift Якщо true, перед читанням зсуває наявні дані на початок буфера
  /// @return Кількість прочитаних байтів
  virtual size_t fill(TickType_t ticks_to_wait, bool pre_shift) { return 0; }
  size_t fill(TickType_t ticks_to_wait) { return this->fill(ticks_to_wait, true); }
};

class AudioSourceTransferBuffer : public AudioTransferBuffer, public AudioReadableBuffer {
  /*
   * @brief Клас, що реалізує буфер передачі для джерел звуку.
   * Уміє читати аудіодані з кільцевого буфера в буфер передачі для обробки.
   * Реалізує AudioReadableBuffer для споживачів, яким потрібне лише читання.
   */
 public:
  /// @brief Створює новий буфер передачі для джерела.
  /// @param buffer_size Розмір буфера передачі в байтах.
  /// @return unique_ptr, якщо пам'ять успішно виділено, інакше nullptr
  static std::unique_ptr<AudioSourceTransferBuffer> create(size_t buffer_size);

  /// @brief Читає всі доступні дані з джерела в буфер передачі.
  /// @param ticks_to_wait Скільки тиків FreeRTOS блокуватися, чекаючи, доки в джерелі набереться досить даних
  /// @param pre_shift Якщо true, перед передаванням із джерела вся решта даних зсувається на початок
  ///                  буфера. Типово true.
  /// @return Кількість прочитаних байтів
  size_t transfer_data_from_source(TickType_t ticks_to_wait, bool pre_shift = true);

  /// @brief Додає кільцевий буфер як джерело буфера передачі.
  /// @param ring_buffer weak_ptr на виділений кільцевий буфер
  void set_source(const std::weak_ptr<ring_buffer::RingBuffer> &ring_buffer) {
    this->ring_buffer_ = ring_buffer.lock();
  };

  // Інтерфейс AudioReadableBuffer
  const uint8_t *data() const override { return this->data_start_; }
  size_t available() const override { return this->buffer_length_; }
  size_t free() const override;
  void consume(size_t bytes) override { this->decrease_buffer_length(bytes); }
  bool has_buffered_data() const override;
  size_t fill(TickType_t ticks_to_wait, bool pre_shift) override {
    return this->transfer_data_from_source(ticks_to_wait, pre_shift);
  }
};

/// @brief Легкий аудіобуфер лише для читання для константних джерел даних (наприклад, флеш-пам'яті).
/// Не виділяє пам'ять і не передає дані із зовнішніх джерел.
class ConstAudioSourceBuffer : public AudioReadableBuffer {
 public:
  /// @brief Задає вказівник на дані й довжину буфера
  /// @param data Вказівник на константні аудіодані
  /// @param length Розмір даних у байтах
  void set_data(const uint8_t *data, size_t length);

  // Інтерфейс AudioReadableBuffer
  const uint8_t *data() const override { return this->data_start_; }
  size_t available() const override { return this->length_; }
  void consume(size_t bytes) override;
  bool has_buffered_data() const override { return this->length_ > 0; }

 protected:
  const uint8_t *data_start_{nullptr};
  size_t length_{0};
};

/// @brief Джерело звуку без копіювання, що читає просто з внутрішнього сховища кільцевого буфера.
///
/// За потреби забезпечує мінімальне вирівнювання читання (наприклад, на один аудіокадр). Коли alignment_bytes > 1,
/// джерело непомітно для викликача зшиває кадри, що перетинають межу завороту кільцевого буфера: хвіст неповного
/// кадру з одного фрагмента зберігається й поєднується з початком наступного фрагмента в невеликому внутрішньому
/// буфері зшивання, тож викликачі завжди бачать дані, вирівняні по кадрах.
///
/// Не потокобезпечне. Сам ring_buffer::RingBuffer підтримує одночасну роботу одного виробника й одного
/// споживача, але конкретний RingBufferAudioSource (його захоплений елемент, буфер зшивання й ділянку в черзі)
/// має використовувати лише один потік, і цей потік — споживач кільцевого буфера.
class RingBufferAudioSource : public AudioReadableBuffer {
 public:
  /// Найбільше підтримуване вирівнювання. Розраховане на 32-бітні відліки щонайбільше у 2 каналах (8 байтів).
  static constexpr size_t MAX_ALIGNMENT_BYTES = 8;

  /// @brief Створює нове джерело звуку на основі кільцевого буфера, попередньо перевіривши параметри.
  /// @param ring_buffer Кільцевий буфер, з якого читати. Не може бути null.
  /// @param max_fill_bytes М'яка межа байтів, що захоплюються за один виклик fill(). Має бути > 0.
  /// @param alignment_bytes Мінімальне вирівнювання видимої ділянки в байтах (типово 1, тобто по байту).
  ///        Передайте bytes_per_frame, щоб кожна видима ділянка містила ціле число кадрів. Має бути в
  ///        [1, MAX_ALIGNMENT_BYTES].
  /// @return unique_ptr, якщо параметри правильні, інакше nullptr
  static std::unique_ptr<RingBufferAudioSource> create(std::shared_ptr<ring_buffer::RingBuffer> ring_buffer,
                                                       size_t max_fill_bytes, uint8_t alignment_bytes = 1);

  ~RingBufferAudioSource() override;

  // Інтерфейс AudioReadableBuffer
  const uint8_t *data() const override { return this->current_data_; }
  size_t available() const override { return this->current_available_; }
  void consume(size_t bytes) override;
  bool has_buffered_data() const override;
  /// pre_shift ігнорується: проміжного буфера передачі, який треба ущільнювати, немає, тож неспожита
  /// видима ділянка лишається на місці, а fill() повертає 0, доки її не буде спожито повністю.
  size_t fill(TickType_t ticks_to_wait, bool pre_shift) override;

  /// @brief Відкидає весь буферизований звук: звільняє утримуваний елемент кільцевого буфера, очищає проміжний
  /// стан джерела й скидає сам кільцевий буфер. Викликати лише з потоку-споживача кільцевого буфера.
  void clear_buffered_data();

  /// @brief Повертає змінюваний вказівник на поточні видимі аудіодані.
  /// Вказівник може посилатися на внутрішнє сховище кільцевого буфера або, коли видимим є кадр, зшитий
  /// через межу завороту, на внутрішній буфер зшивання. В обох випадках змінювати дані безпечно, але після
  /// використання їх слід відкинути, бо під час наступного fill() це сховище буде використано повторно.
  /// Використовуйте лише тоді, коли викликач — єдиний споживач цього джерела.
  uint8_t *mutable_data() { return this->current_data_; }

 protected:
  /// @brief Створює нове джерело звуку на основі кільцевого буфера. Користуйтеся натомість create() — він
  /// перевіряє аргументи перед створенням.
  explicit RingBufferAudioSource(std::shared_ptr<ring_buffer::RingBuffer> ring_buffer, size_t max_fill_bytes,
                                 uint8_t alignment_bytes)
      : ring_buffer_(std::move(ring_buffer)), max_fill_bytes_(max_fill_bytes), alignment_bytes_(alignment_bytes) {}

  /// @brief Звільняє утримуваний зараз елемент кільцевого буфера, спершу скопіювавши хвостові байти неповного
  /// кадру в буфер зшивання, щоб їх можна було зшити з наступним фрагментом.
  void release_item_();

  std::shared_ptr<ring_buffer::RingBuffer> ring_buffer_;
  size_t max_fill_bytes_;

  void *acquired_item_{nullptr};
  uint8_t *current_data_{nullptr};

  // Хвостові байти неповного кадру в утримуваному елементі; під час звільнення копіюються в splice_buffer_.
  uint8_t *item_trailing_ptr_{nullptr};

  // Коли поточний видимий зшитий кадр буде спожито, fill() зробить видимою цю ділянку (вирівняний
  // залишок нового фрагмента). queued_length_ == 0, коли в черзі нічого немає.
  uint8_t *queued_data_{nullptr};

  // Буфер зшивання тримає початок неповного кадру, решта якого лежить на початку наступного
  // фрагмента. Поки splice_length_ > 0, буфер неповний і чекає байтів-доповнення.
  uint8_t splice_buffer_[MAX_ALIGNMENT_BYTES];

  size_t current_available_{0};
  size_t queued_length_{0};

  // item_trailing_length_ і splice_length_ не перевищують MAX_ALIGNMENT_BYTES.
  uint8_t alignment_bytes_;
  uint8_t item_trailing_length_{0};
  uint8_t splice_length_{0};
};

}  // namespace esphome::audio

#endif
