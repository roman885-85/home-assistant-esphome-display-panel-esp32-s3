#include "pui_lcd.h"
#include <esp_timer.h>
#ifdef USE_ESP32
#pragma GCC optimize("O2")
#include <cstring>
#include <driver/gpio.h>
#include <driver/spi_master.h>
#include <esp_heap_caps.h>
#include "esphome/core/log.h"

namespace esphome::pui {

static const char *const TAG = "pui";

void swap16(uint16_t *p, uint32_t n) {
  while (n && ((uintptr_t) p & 15)) {
    uint16_t v = *p;
    *p++ = (uint16_t) ((v >> 8) | (v << 8));
    n--;
  }
  uint32_t blocks = n >> 4;
  if (blocks) {
    n &= 15;
    uint16_t *src = p, *dst = p;
    while (blocks--) {
      __asm__ volatile(
          "ee.vld.128.ip q0, %0, 16\n"
          "ee.vld.128.ip q1, %0, 16\n"
          "ee.vunzip.8   q0, q1\n"   // q0 — молодші байти, q1 — старші
          "ee.vzip.8     q1, q0\n"   // пари «старший, молодший»
          "ee.vst.128.ip q1, %1, 16\n"
          "ee.vst.128.ip q0, %1, 16\n"
          : "+r"(src), "+r"(dst)::"memory");
    }
    p = dst;
  }
  while (n--) {
    uint16_t v = *p;
    *p++ = (uint16_t) ((v >> 8) | (v << 8));
  }
}

bool Lcd::make_io_() {
  esp_lcd_panel_io_spi_config_t cfg = {};
  cfg.cs_gpio_num = this->cs_;
  cfg.dc_gpio_num = this->dc_;
  cfg.spi_mode = 0;
  cfg.pclk_hz = this->hz_;
  cfg.trans_queue_depth = 16;   // смуга ділиться на шматки по max_transfer_sz шини (з 14.11 — 16 КБ: смуга одним шматком)
  cfg.on_color_trans_done = &Lcd::on_done_;   // кінець кожної передачі кольору — лічильник потоку (stream_*)
  cfg.user_ctx = this;
  cfg.lcd_cmd_bits = 8;
  cfg.lcd_param_bits = 8;
  esp_err_t err = esp_lcd_new_panel_io_spi((esp_lcd_spi_bus_handle_t) SPI2_HOST, &cfg, &this->io_);
  if (err != ESP_OK) {
    ESP_LOGE(TAG, "esp_lcd_new_panel_io_spi: %s", esp_err_to_name(err));
    this->io_ = nullptr;
    return false;
  }
  return true;
}

bool Lcd::begin(int cs, int dc, uint32_t hz, int lines, int w, int h) {
  this->cs_ = cs;
  this->dc_ = dc;
  this->hz_ = hz;
  this->lines_ = lines;
  this->w_ = w;
  this->h_ = h;
  if (this->done_sem_ == nullptr) this->done_sem_ = xSemaphoreCreateBinary();
  if (!this->make_io_()) return false;
  const size_t fb_bytes = (size_t) w * h * 2, st_bytes = (size_t) w * lines * 2;
  this->fb_ = (uint16_t *) heap_caps_aligned_alloc(64, fb_bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  this->fb2_ = (uint16_t *) heap_caps_aligned_alloc(64, fb_bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  this->strip_[0] = (uint16_t *) heap_caps_aligned_alloc(16, st_bytes, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
  this->strip_[1] = (uint16_t *) heap_caps_aligned_alloc(16, st_bytes, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
  if (this->fb_ == nullptr || this->strip_[0] == nullptr || this->strip_[1] == nullptr) {
    ESP_LOGE(TAG, "немає пам'яті: кадр %u Б (PSRAM), 2 × %u Б (DMA)", (unsigned) fb_bytes, (unsigned) st_bytes);
    return false;
  }
  memset(this->fb_, 0, fb_bytes);
  if (this->fb2_) memset(this->fb2_, 0, fb_bytes);
  ESP_LOGI(TAG, "кадр %d×%d у PSRAM (%s), смуги 2 × %u Б (DMA), %u МГц; вільно внутрішньої пам'яті %u КБ", w, h,
           this->fb2_ ? "із знімком для переходів" : "без переходів", (unsigned) st_bytes, (unsigned) (hz / 1000000),
           (unsigned) (heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024));
  return true;
}

// 14.11 (власник: «притормаживание меню в эффекте сдвига… в проекте радио… все работает без тормозов»): у радіо кадр
// іде однією командою на смугу без участі драйвера (spidma: вікно — кілька записів у регістри, CS утримується весь
// кадр), а тут кожна смуга коштувала три команди esp_lcd (CASET, RASET, RAMWR) — кожна окремим опитувальним з'єднанням
// шини з очікуванням, і між смугами шина простоювала: кадр переходу меню 45 мс замість 31 (заміри 14.11, журнал).
// Тепер смуга, що продовжує попередню (той самий стовпчик x…x+w, наступні рядки), іде командою «писати далі» RAMWRC
// (0x3C) — одна команда замість трьох; для цього вікно ставиться відразу до низу екрана (зайві рядки не пишуться).
void Lcd::send(int x, int y, int w, int h, uint16_t *buf) {
  if (this->io_ == nullptr || w <= 0 || h <= 0) return;
  this->px_ += (uint64_t) w * h;
  if (x == this->win_x_ && w == this->win_w_ && y == this->next_y_ && y + h - 1 <= this->win_y2_) {
    esp_lcd_panel_io_tx_color(this->io_, 0x3C, buf, (size_t) w * h * 2);   // RAMWRC — далі з того місця, де скінчилась попередня
  } else {
    const int x2 = x + w - 1, y2 = this->h_ - 1;
    const uint8_t ca[4] = {(uint8_t) (x >> 8), (uint8_t) x, (uint8_t) (x2 >> 8), (uint8_t) x2};
    const uint8_t ra[4] = {(uint8_t) (y >> 8), (uint8_t) y, (uint8_t) (y2 >> 8), (uint8_t) y2};
    esp_lcd_panel_io_tx_param(this->io_, 0x2A, ca, 4);   // CASET (спершу дочікується попередніх передач кольору)
    esp_lcd_panel_io_tx_param(this->io_, 0x2B, ra, 4);   // RASET — до низу екрана: наступні смуги підуть «далі»
    esp_lcd_panel_io_tx_color(this->io_, 0x2C, buf, (size_t) w * h * 2);   // RAMWR — повертається одразу
    this->win_x_ = x;
    this->win_w_ = w;
    this->win_y2_ = y2;
  }
  this->next_y_ = y + h;
}

bool IRAM_ATTR Lcd::on_done_(esp_lcd_panel_io_handle_t io, esp_lcd_panel_io_event_data_t *ev, void *ctx) {
  auto *self = static_cast<Lcd *>(ctx);
  self->done_.fetch_add(1, std::memory_order_relaxed);
  BaseType_t hp = pdFALSE;
  if (self->done_sem_ != nullptr) xSemaphoreGiveFromISR(self->done_sem_, &hp);
  return hp == pdTRUE;
}

void Lcd::stream_begin(int x, int y, int w, int h) {
  if (this->io_ == nullptr) return;
  this->wait_all();                     // усе попереднє передано: лічильники можна обнулити (переривань більше не буде)
  this->sent_.store(0);
  this->done_.store(0);
  const int x2 = x + w - 1, y2 = y + h - 1;
  const uint8_t ca[4] = {(uint8_t) (x >> 8), (uint8_t) x, (uint8_t) (x2 >> 8), (uint8_t) x2};
  const uint8_t ra[4] = {(uint8_t) (y >> 8), (uint8_t) y, (uint8_t) (y2 >> 8), (uint8_t) y2};
  esp_lcd_panel_io_tx_param(this->io_, 0x2A, ca, 4);
  esp_lcd_panel_io_tx_param(this->io_, 0x2B, ra, 4);
  this->stream_first_ = true;
}

void Lcd::stream_put(uint16_t *buf, size_t bytes) {
  if (this->io_ == nullptr || bytes == 0) return;
  this->px_ += bytes / 2;
  this->sent_.fetch_add(1);
  // перша смуга — з командою RAMWR (esp_lcd дочекається попередніх передач), далі — самі дані (−1: без команди й без
  // очікування; запис у пам'ять екрана триває з того місця, де скінчилась попередня смуга)
  esp_lcd_panel_io_tx_color(this->io_, this->stream_first_ ? 0x2C : -1, buf, bytes);
  this->stream_first_ = false;
}

void Lcd::stream_free(uint32_t inflight) {
  const int64_t t0 = esp_timer_get_time();
  while ((int32_t) (this->sent_.load() - this->done_.load()) > (int32_t) inflight) {
    if (this->done_sem_ == nullptr || esp_timer_get_time() - t0 > 200000) break;   // запобіжник: 0,2 с
    xSemaphoreTake(this->done_sem_, pdMS_TO_TICKS(5));
  }
}

void Lcd::stream_end() {
  this->stream_free(0);
  this->wait_all();
}

void Lcd::wait_all() {
  if (this->io_ != nullptr) esp_lcd_panel_io_tx_param(this->io_, 0x00, nullptr, 0);
  this->next_y_ = -1;   // NOP перериває запис у пам'ять — наступна смуга з новим вікном
}

void Lcd::sleep_in() {
  if (this->io_ == nullptr) return;
  this->wait_all();
  esp_lcd_panel_io_tx_param(this->io_, 0x28, nullptr, 0);   // DISPOFF
  esp_lcd_panel_io_tx_param(this->io_, 0x10, nullptr, 0);   // SLPIN — далі 5 мс тиші на шині
  vTaskDelay(pdMS_TO_TICKS(10));
}

bool Lcd::read_lcd(int x, int y, int w, int h, uint16_t *out) {
  if (this->io_ == nullptr || w <= 0 || h <= 0) return false;
  this->wait_all();
  this->win_x_ = -1;
  this->next_y_ = -1;
  esp_lcd_panel_io_del(this->io_);
  this->io_ = nullptr;
  gpio_set_direction((gpio_num_t) this->dc_, GPIO_MODE_OUTPUT);
  spi_device_interface_config_t dc = {};
  dc.clock_speed_hz = 4 * 1000 * 1000;
  dc.mode = 0;
  dc.spics_io_num = this->cs_;
  dc.queue_size = 1;
  dc.flags = SPI_DEVICE_HALFDUPLEX;
  spi_device_handle_t dev = nullptr;
  bool ok = spi_bus_add_device(SPI2_HOST, &dc, &dev) == ESP_OK;
  uint8_t *row = ok ? (uint8_t *) heap_caps_malloc(4 + 3 * w, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL) : nullptr;
  ok = ok && row != nullptr;
  if (ok) {
    spi_device_acquire_bus(dev, portMAX_DELAY);
    auto cmd = [&](uint8_t c, const uint8_t *p, int n, bool keep) {
      spi_transaction_t t = {};
      gpio_set_level((gpio_num_t) this->dc_, 0);
      t.length = 8;
      t.tx_buffer = &c;
      t.flags = (n || keep) ? SPI_TRANS_CS_KEEP_ACTIVE : 0;
      spi_device_polling_transmit(dev, &t);
      if (n) {
        spi_transaction_t d = {};
        gpio_set_level((gpio_num_t) this->dc_, 1);
        d.length = 8 * n;
        d.tx_buffer = p;
        d.flags = keep ? SPI_TRANS_CS_KEEP_ACTIVE : 0;
        spi_device_polling_transmit(dev, &d);
      }
    };
    const int x2 = x + w - 1;
    const uint8_t ca[4] = {(uint8_t) (x >> 8), (uint8_t) x, (uint8_t) (x2 >> 8), (uint8_t) x2};
    for (int r = 0; r < h && ok; r++) {
      const int yy = y + r;
      const uint8_t ra[4] = {(uint8_t) (yy >> 8), (uint8_t) yy, (uint8_t) (yy >> 8), (uint8_t) yy};
      cmd(0x2A, ca, 4, false);
      cmd(0x2B, ra, 4, false);
      cmd(0x2E, nullptr, 0, true);   // RAMRD; далі читання при тому ж CS
      gpio_set_level((gpio_num_t) this->dc_, 1);
      spi_transaction_t rd = {};
      rd.length = 0;
      rd.rxlength = 8 * (1 + 3 * w);   // перший байт — порожній, далі R, G, B (старші 6 біт)
      rd.rx_buffer = row;
      ok = spi_device_polling_transmit(dev, &rd) == ESP_OK;
      for (int i = 0; i < w; i++) {
        const uint8_t R = row[1 + 3 * i], G = row[2 + 3 * i], B = row[3 + 3 * i];
        out[(size_t) r * w + i] = (uint16_t) (((R & 0xF8) << 8) | ((G & 0xFC) << 3) | (B >> 3));
      }
    }
    spi_device_release_bus(dev);
  }
  if (row) heap_caps_free(row);
  if (dev) spi_bus_remove_device(dev);
  if (!this->make_io_()) {
    ESP_LOGE(TAG, "після читання екрана вивід не відновився");
    return false;
  }
  return ok;
}

}  // namespace esphome::pui
#endif
