#pragma once
// Вивід на ILI9341 без LVGL — транспорт із fast_lcd (07.11 вирізано все LVGL): esp_lcd SPI з DMA, дві смуги у
// внутрішній пам'яті (поки одна йде шиною, у другу копіюється наступний шматок), перестановка байтів векторними
// командами ESP32-S3 (як sSwap16 у m2simd.h радіо), читання пам'яті матриці для справжнього знімка.
#ifdef USE_ESP32
#include <atomic>
#include <cstdint>
#include <esp_lcd_panel_io.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>

namespace esphome::pui {

// Переставити байти в кожному пікселі (екран чекає старший байт першим): 16 пікселів за прохід PIE.
void swap16(uint16_t *p, uint32_t n);

class Lcd {
 public:
  bool begin(int cs, int dc, uint32_t hz, int lines, int w, int h);
  int width() const { return w_; }
  int height() const { return h_; }
  uint16_t *fb() { return fb_; }          // кадр (PSRAM): те, що на екрані
  uint16_t *fb2() { return fb2_; }        // знімок попереднього екрана для переходів (PSRAM; може бути nullptr)
  uint16_t *strip(int i) { return strip_[i & 1]; }
  int32_t strip_px() const { return (int32_t) w_ * lines_; }
  // смуга вже в порядку байтів екрана: адреса (esp_lcd спершу дочікується попередніх передач — смуга, що йшла дві
  // посилки тому, уже вільна) і DMA — повертається одразу
  void send(int x, int y, int w, int h, uint16_t *buf);
  void wait_all();                        // дочекатися кінця всіх передач (NOP після них)
  void sleep_in();                        // 15.11: DISPOFF + SLPIN (перед глибоким сном; пам'ять матриці лишається)
  // Потік смуг одним записом у пам'ять екрана (перехід меню, 14.11; як spidma ПОТУЖНОГО РАДІО): вікно й RAMWR один
  // раз, далі смуги — лише дані, без команд і без очікування попередньої: шина не простоює між смугами. Перед тим як
  // писати в буфер наступної смуги — stream_free(1) (у дорозі лишається хіба смуга з другого буфера).
  void stream_begin(int x, int y, int w, int h);
  void stream_put(uint16_t *buf, size_t bytes);
  void stream_free(uint32_t inflight);
  void stream_end();
  // Справжній знімок матриці: прямокутник з пам'яті ILI9341 (RAMRD 0x2E) у RGB565 (4 МГц, свій пристрій SPI на час
  // читання). Викликати лише тоді, коли задача дисплея стоїть (Pui::pause).
  bool read_lcd(int x, int y, int w, int h, uint16_t *out);
  uint64_t px_sent() const { return px_; }

 protected:
  bool make_io_();
  static bool on_done_(esp_lcd_panel_io_handle_t io, esp_lcd_panel_io_event_data_t *ev, void *ctx);
  std::atomic<uint32_t> sent_{0}, done_{0};   // потік: скільки смуг поставлено / передано (лічить переривання)
  SemaphoreHandle_t done_sem_{nullptr};
  bool stream_first_{false};
  int cs_{-1}, dc_{-1};
  uint32_t hz_{40000000};
  int lines_{34}, w_{320}, h_{240};
  esp_lcd_panel_io_handle_t io_{nullptr};
  uint16_t *fb_{nullptr}, *fb2_{nullptr};
  uint16_t *strip_[2]{};
  uint64_t px_{0};
  // продовження смуг (send): куди поставлено вікно й де мав би початись наступний рядок; −1 — продовжувати нічого
  int win_x_{-1}, win_w_{0}, win_y2_{-1}, next_y_{-1};
};

}  // namespace esphome::pui
#endif
