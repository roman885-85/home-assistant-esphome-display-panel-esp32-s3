#pragma once
#include "esphome/core/application.h"
#include "esphome/core/component.h"
#include "esphome/core/hal.h"
#include "esphome/core/log.h"
#include <map>
#include <utility>
#include <vector>

#ifdef USE_ESP32

#include "driver/spi_master.h"

using SPIInterface = spi_host_device_t;

#elif defined(USE_ARDUINO) && !defined(USE_LIBRETINY)

#include <SPI.h>

#ifdef USE_RP2
using SPIInterface = SPIClassRP2040 *;
#else
using SPIInterface = SPIClass *;
#endif

#elif defined(USE_HOST) || defined(CLANG_TIDY)

using SPIInterface = void *;  // Заглушка для платформ без SPI (наприклад, host, Zephyr)

#endif  // USE_ESP32 / USE_ARDUINO

/**
 * Реалізація SPI у режимі контролера (ведучого).
 */
namespace esphome::spi {

#define LOG_SPI_DEVICE(this) ESP_LOGCONFIG(TAG, "  CS Pin: %d", esphome::spi::Utility::get_pin_no(this->cs_));

/// Порядок бітів для пристроїв SPI. Визначає, як тлумачаться дані, що читаються з пристрою й записуються в нього.
enum SPIBitOrder {
  /// Молодший біт передається/приймається першим.
  BIT_ORDER_LSB_FIRST,
  /// Старший біт передається/приймається першим.
  BIT_ORDER_MSB_FIRST,
};
/** Полярність тактового сигналу SPI,
 *
 * Визначає, як використовується тактовий сигнал. Зміна цього параметра фактично інвертує тактовий сигнал.
 */
enum SPIClockPolarity {
  /** У стані спокою тактовий сигнал має рівень LOW. (CPOL=0)
   *
   * Наростаючий фронт означає передній фронт такту.
   */
  CLOCK_POLARITY_LOW = false,
  /** У стані спокою тактовий сигнал має рівень HIGH. (CPOL=1)
   *
   * Спадний фронт означає задній фронт такту.
   */
  CLOCK_POLARITY_HIGH = true,
};
/** Фаза тактового сигналу SPI.
 *
 * Визначає, коли зчитуються сигнали даних. Більшість пристроїв SPI використовує фазу LEADING.
 */
enum SPIClockPhase {
  /// Дані зчитуються на передньому фронті такту. (CPHA=0)
  CLOCK_PHASE_LEADING,
  /// Дані зчитуються на задньому фронті такту. (CPHA=1)
  CLOCK_PHASE_TRAILING,
};

/**
 * Режими — поєднання фази й полярності такту.
 *
 */

enum SPIMode {
  MODE0 = 0,
  MODE1 = 1,
  MODE2 = 2,
  MODE3 = 3,
};
/** Частота тактового сигналу SPI, що визначає швидкість передачі в бітах за секунду.
 *
 * Реалізації можуть використовувати наперед визначені тут константи або ціле число у визначенні шаблону,
 * щоб вручну задати конкретну швидкість передачі.
 */
enum SPIDataRate : uint32_t {
  DATA_RATE_1KHZ = 1000,
  DATA_RATE_75KHZ = 75000,
  DATA_RATE_200KHZ = 200000,
  DATA_RATE_1MHZ = 1000000,
  DATA_RATE_2MHZ = 2000000,
  DATA_RATE_4MHZ = 4000000,
  DATA_RATE_5MHZ = 5000000,
  DATA_RATE_8MHZ = 8000000,
  DATA_RATE_10MHZ = 10000000,
  DATA_RATE_20MHZ = 20000000,
  DATA_RATE_40MHZ = 40000000,
  DATA_RATE_80MHZ = 80000000,
};

/**
 * Вивід-заглушка замість відсутніх виводів.
 */
class NullPin : public GPIOPin {
  friend class SPIComponent;

  friend class SPIDelegate;

  friend class Utility;

 public:
  void setup() override {}

  void pin_mode(gpio::Flags flags) override {}

  gpio::Flags get_flags() const override { return gpio::Flags::FLAG_NONE; }

  bool digital_read() override { return false; }

  void digital_write(bool value) override {}

  size_t dump_summary(char *buffer, size_t len) const override {
    if (len > 0)
      buffer[0] = '\0';
    return 0;
  }

 protected:
  static GPIOPin *const NULL_PIN;  // NOLINT(cppcoreguidelines-avoid-non-const-global-variables)
  // https://bugs.llvm.org/show_bug.cgi?id=48040
};

class Utility {
 public:
  static int get_pin_no(GPIOPin *pin) {
    if (pin == nullptr || !pin->is_internal())
      return -1;
    if (((InternalGPIOPin *) pin)->is_inverted())
      return -1;
    return ((InternalGPIOPin *) pin)->get_pin();
  }

  static SPIMode get_mode(SPIClockPolarity polarity, SPIClockPhase phase) {
    if (polarity == CLOCK_POLARITY_HIGH) {
      return phase == CLOCK_PHASE_LEADING ? MODE2 : MODE3;
    }
    return phase == CLOCK_PHASE_LEADING ? MODE0 : MODE1;
  }

  static SPIClockPhase get_phase(SPIMode mode) {
    switch (mode) {
      case MODE0:
      case MODE2:
        return CLOCK_PHASE_LEADING;
      default:
        return CLOCK_PHASE_TRAILING;
    }
  }

  static SPIClockPolarity get_polarity(SPIMode mode) {
    switch (mode) {
      case MODE0:
      case MODE1:
        return CLOCK_POLARITY_LOW;
      default:
        return CLOCK_POLARITY_HIGH;
    }
  }
};

class SPIDelegateDummy;

// представляє пристрій на шині SPI із заданими тактовою частотою, режимом і порядком бітів. В Arduino це
// тонка обгортка над SPIClass.
class SPIDelegate {
  friend class SPIClient;

 public:
  SPIDelegate() = default;

  SPIDelegate(uint32_t data_rate, SPIBitOrder bit_order, SPIMode mode, GPIOPin *cs_pin)
      : bit_order_(bit_order), data_rate_(data_rate), mode_(mode), cs_pin_(cs_pin) {
    if (this->cs_pin_ == nullptr)
      this->cs_pin_ = NullPin::NULL_PIN;
    this->cs_pin_->setup();
    this->cs_pin_->digital_write(true);
  }

  virtual ~SPIDelegate(){};

  // вмикає вибір пристрою (CS), якщо його налаштовано.
  virtual void begin_transaction() { this->cs_pin_->digital_write(false); }

  // завершує транзакцію
  virtual void end_transaction() { this->cs_pin_->digital_write(true); }

  // передає один байт, повертає прочитаний байт.
  virtual uint8_t transfer(uint8_t data) = 0;

  // передає буфер, замінюючи його вміст прочитаними даними
  virtual void transfer(uint8_t *ptr, size_t length) { this->transfer(ptr, ptr, length); }

  virtual void transfer(const uint8_t *txbuf, uint8_t *rxbuf, size_t length) {
    for (size_t i = 0; i != length; i++)
      rxbuf[i] = this->transfer(txbuf[i]);
  }

  /**
   * записує елемент даних змінної довжини, до 16 бітів.
   * @param data Дані для надсилання. Мають бути вирівняні за LSB (тобто старші біти буде відкинуто.)
   * @param num_bits Кількість бітів для надсилання
   */
  virtual void write(uint16_t data, size_t num_bits) {
    esph_log_e("spi_device", "variable length write not implemented");
  }

  virtual void write_cmd_addr_data(size_t cmd_bits, uint32_t cmd, size_t addr_bits, uint32_t address,
                                   const uint8_t *data, size_t length, uint8_t bus_width) {
    esph_log_e("spi_device", "write_cmd_addr_data not implemented");
  }
  // записує 16 бітів
  virtual void write16(uint16_t data) {
    if (this->bit_order_ == BIT_ORDER_MSB_FIRST) {
      uint16_t buffer;
      buffer = (data >> 8) | (data << 8);
      this->write_array(reinterpret_cast<const uint8_t *>(&buffer), 2);
    } else {
      this->write_array(reinterpret_cast<const uint8_t *>(&data), 2);
    }
  }

  virtual void write_array16(const uint16_t *data, size_t length) {
    for (size_t i = 0; i != length; i++) {
      this->write16(data[i]);
    }
  }

  // записує вміст буфера, прочитані дані ігнорує (буфер не змінюється.)
  virtual void write_array(const uint8_t *ptr, size_t length) {
    for (size_t i = 0; i != length; i++)
      this->transfer(ptr[i]);
  }

  // читає в буфер, записуючи нулі
  virtual void read_array(uint8_t *ptr, size_t length) {
    for (size_t i = 0; i != length; i++)
      ptr[i] = this->transfer(0);
  }

  // перевіряє, чи готовий пристрій
  virtual bool is_ready();

#ifdef USE_SPI_PSRAM_DMA
  void set_psram_dma(bool enable) { this->psram_dma_ = enable; }
#endif

 protected:
  SPIBitOrder bit_order_{BIT_ORDER_MSB_FIRST};
  uint32_t data_rate_{1000000};
  SPIMode mode_{MODE0};
  GPIOPin *cs_pin_{NullPin::NULL_PIN};
#ifdef USE_SPI_PSRAM_DMA
  bool psram_dma_{false};
#endif
  static SPIDelegate *const NULL_DELEGATE;  // NOLINT(cppcoreguidelines-avoid-non-const-global-variables)
};

/**
 * Фіктивний SPIDelegate, що повідомляє про помилку, якщо його використати.
 */

class SPIDelegateDummy : public SPIDelegate {
 public:
  SPIDelegateDummy() = default;

  uint8_t transfer(uint8_t data) override { return 0; }
  void end_transaction() override{};

  void begin_transaction() override;
};

/**
 * Реалізація SPI лише на програмному перемиканні виводів.
 *
 */
class SPIDelegateBitBash : public SPIDelegate {
 public:
  SPIDelegateBitBash(uint32_t clock, SPIBitOrder bit_order, SPIMode mode, GPIOPin *cs_pin, GPIOPin *clk_pin,
                     GPIOPin *sdo_pin, GPIOPin *sdi_pin)
      : SPIDelegate(clock, bit_order, mode, cs_pin), clk_pin_(clk_pin), sdo_pin_(sdo_pin), sdi_pin_(sdi_pin) {
    // цей розрахунок має сенс хіба що за дуже низьких швидкостей передачі.
    this->wait_cycle_ = uint32_t(arch_get_cpu_freq_hz()) / this->data_rate_ / 2ULL;
    this->clock_polarity_ = Utility::get_polarity(this->mode_);
    this->clock_phase_ = Utility::get_phase(this->mode_);
  }

  uint8_t transfer(uint8_t data) override;

  void write(uint16_t data, size_t num_bits) override;

  void write16(uint16_t data) override { this->write(data, 16); };

 protected:
  GPIOPin *clk_pin_;
  GPIOPin *sdo_pin_;
  GPIOPin *sdi_pin_;
  uint32_t last_transition_{0};
  uint32_t wait_cycle_;
  SPIClockPolarity clock_polarity_;
  SPIClockPhase clock_phase_;

  void HOT cycle_clock_() {
    while (this->last_transition_ - arch_get_cpu_cycle_count() < this->wait_cycle_)
      continue;
    this->last_transition_ += this->wait_cycle_;
  }
  uint16_t transfer_(uint16_t data, size_t num_bits);
};

class SPIBus {
 public:
  SPIBus() = default;

  SPIBus(GPIOPin *clk, GPIOPin *sdo, GPIOPin *sdi) : clk_pin_(clk), sdo_pin_(sdo), sdi_pin_(sdi) {}

  virtual SPIDelegate *get_delegate(uint32_t data_rate, SPIBitOrder bit_order, SPIMode mode, GPIOPin *cs_pin,
                                    bool release_device, bool write_only) {
    return new SPIDelegateBitBash(data_rate, bit_order, mode, cs_pin, this->clk_pin_, this->sdo_pin_, this->sdi_pin_);
  }

  virtual bool is_hw() { return false; }

 protected:
  GPIOPin *clk_pin_{};
  GPIOPin *sdo_pin_{};
  GPIOPin *sdi_pin_{};
};

class SPIClient;

class SPIComponent final : public Component {
 public:
  SPIDelegate *register_device(SPIClient *device, SPIMode mode, SPIBitOrder bit_order, uint32_t data_rate,
                               GPIOPin *cs_pin, bool release_device, bool write_only);
  void unregister_device(SPIClient *device);

  void set_clk(GPIOPin *clk) { this->clk_pin_ = clk; }

  void set_miso(GPIOPin *sdi) { this->sdi_pin_ = sdi; }

  void set_mosi(GPIOPin *sdo) { this->sdo_pin_ = sdo; }
  void set_data_pins(std::vector<uint8_t> pins) { this->data_pins_ = std::move(pins); }

  void set_interface(SPIInterface interface) {
    this->interface_ = interface;
    this->using_hw_ = true;
  }

  SPIInterface get_interface() const { return this->interface_; }

  void set_interface_name(const char *name) { this->interface_name_ = name; }

  float get_setup_priority() const override { return setup_priority::BUS; }

  void setup() override;
  void dump_config() override;
  size_t get_bus_width() const {
    if (this->data_pins_.empty()) {
      return 1;
    }
    return this->data_pins_.size();
  }

 protected:
  GPIOPin *clk_pin_{nullptr};
  GPIOPin *sdi_pin_{nullptr};
  GPIOPin *sdo_pin_{nullptr};
  std::vector<uint8_t> data_pins_{};

  SPIInterface interface_{};
  bool using_hw_{false};
  const char *interface_name_{nullptr};
  SPIBus *spi_bus_{};
  std::map<SPIClient *, SPIDelegate *> devices_;

  static SPIBus *get_bus(SPIInterface interface, GPIOPin *clk, GPIOPin *sdo, GPIOPin *sdi,
                         const std::vector<uint8_t> &data_pins);
};

using QuadSPIComponent = SPIComponent;
using OctalSPIComponent = SPIComponent;
/**
 * Нешаблонний базовий клас для SPIDevice.
 */
class SPIClient {
 public:
  SPIClient(SPIBitOrder bit_order, SPIMode mode, uint32_t data_rate)
      : bit_order_(bit_order), mode_(mode), data_rate_(data_rate) {}

  virtual void spi_setup() {
    esph_log_d("spi_device", "mode %u, data_rate %ukHz", (unsigned) this->mode_, (unsigned) (this->data_rate_ / 1000));
    this->delegate_ = this->parent_->register_device(this, this->mode_, this->bit_order_, this->data_rate_, this->cs_,
                                                     this->release_device_, this->write_only_);
#ifdef USE_SPI_PSRAM_DMA
    this->delegate_->set_psram_dma(this->psram_dma_);
    if (this->psram_dma_) {
      esph_log_config("spi_device", "PSRAM DMA: enabled");
    }
#endif
  }

  virtual void spi_teardown() {
    this->parent_->unregister_device(this);
    this->delegate_ = SPIDelegate::NULL_DELEGATE;
  }

  bool spi_is_ready() { return this->delegate_->is_ready(); }
  void set_release_device(bool release) { this->release_device_ = release; }
  void set_write_only(bool write_only) { this->write_only_ = write_only; }
#ifdef USE_SPI_PSRAM_DMA
  void set_psram_dma(bool enable) { this->psram_dma_ = enable; }
#endif

 protected:
  SPIBitOrder bit_order_{BIT_ORDER_MSB_FIRST};
  SPIMode mode_{MODE0};
  uint32_t data_rate_{1000000};
  SPIComponent *parent_{nullptr};
  GPIOPin *cs_{nullptr};
  bool release_device_{false};
  bool write_only_{false};
#ifdef USE_SPI_PSRAM_DMA
  bool psram_dma_{false};
#endif
  SPIDelegate *delegate_{SPIDelegate::NULL_DELEGATE};
};

/**
 * SPIDevice — це те, що створюють компоненти, які використовують SPI.
 *
 * @tparam BIT_ORDER
 * @tparam CLOCK_POLARITY
 * @tparam CLOCK_PHASE
 * @tparam DATA_RATE
 */
template<SPIBitOrder BIT_ORDER, SPIClockPolarity CLOCK_POLARITY, SPIClockPhase CLOCK_PHASE, SPIDataRate DATA_RATE>
class SPIDevice : public SPIClient {
 public:
  SPIDevice() : SPIClient(BIT_ORDER, Utility::get_mode(CLOCK_POLARITY, CLOCK_PHASE), DATA_RATE) {}

  SPIDevice(SPIComponent *parent, GPIOPin *cs_pin) {
    this->set_spi_parent(parent);
    this->set_cs_pin(cs_pin);
  }

  void spi_setup() override { SPIClient::spi_setup(); }

  void spi_teardown() override { SPIClient::spi_teardown(); }

  void set_spi_parent(SPIComponent *parent) { this->parent_ = parent; }

  void set_cs_pin(GPIOPin *cs) { this->cs_ = cs; }

  void set_data_rate(uint32_t data_rate) { this->data_rate_ = data_rate; }

  void set_bit_order(SPIBitOrder order) { this->bit_order_ = order; }

  void set_mode(SPIMode mode) { this->mode_ = mode; }

  uint8_t read_byte() { return this->delegate_->transfer(0); }

  void read_array(uint8_t *data, size_t length) { this->delegate_->read_array(data, length); }

  /**
   * Записує один елемент даних, до 32 бітів.
   * @param data    Дані
   * @param num_bits Кількість бітів для запису. Буде надіслано молодші num_bits бітів із data.
   */
  void write(uint16_t data, size_t num_bits) { this->delegate_->write(data, num_bits); };

  /* Записує команду, адресу й дані. Команда й адреса записуються як однобітний SPI,
   * фаза даних може бути багатобітною (поки що лише 1 або 4)
   * @param cmd_bits Кількість бітів для запису у фазі команди
   * @param cmd Значення команди для запису
   * @param addr_bits Кількість бітів для запису у фазі адреси
   * @param address Дані адреси
   * @param data Звичайні байти даних
   * @param length Кількість байтів даних
   * @param bus_width Кількість ліній даних для фази даних.
   */
  void write_cmd_addr_data(size_t cmd_bits, uint32_t cmd, size_t addr_bits, uint32_t address, const uint8_t *data,
                           size_t length, uint8_t bus_width = 1) {
    this->delegate_->write_cmd_addr_data(cmd_bits, cmd, addr_bits, address, data, length, bus_width);
  }

  void write_byte(uint8_t data) { this->delegate_->write_array(&data, 1); }

  /**
   * Записує дані масиву й замінює їх отриманими даними.
   * @param data
   * @param length
   */
  void transfer_array(uint8_t *data, size_t length) { this->delegate_->transfer(data, length); }

  uint8_t transfer_byte(uint8_t data) { return this->delegate_->transfer(data); }

  /** Записує 16-бітні дані. Драйвер за потреби переставить байти.
   */
  void write_byte16(uint16_t data) { this->delegate_->write16(data); }

  /**
   * Записує масив даних як 16-бітні значення, за потреби переставляючи байти. Цього слід уникати,
   * бо це жахливо повільно.
   * @param data
   * @param length
   */
  void write_array16(const uint16_t *data, size_t length) { this->delegate_->write_array16(data, length); }

  void enable() { this->delegate_->begin_transaction(); }

  void disable() { this->delegate_->end_transaction(); }

  void write_array(const uint8_t *data, size_t length) { this->delegate_->write_array(data, length); }

  template<size_t N> void write_array(const std::array<uint8_t, N> &data) { this->write_array(data.data(), N); }

  void write_array(const std::vector<uint8_t> &data) { this->write_array(data.data(), data.size()); }

  template<size_t N> void transfer_array(std::array<uint8_t, N> &data) { this->transfer_array(data.data(), N); }
};

}  // namespace esphome::spi
