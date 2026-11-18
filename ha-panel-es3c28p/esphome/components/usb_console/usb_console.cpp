#include "usb_console.h"
#ifdef USE_ESP32
#include <driver/usb_serial_jtag.h>
#include <esp_heap_caps.h>
#include <cstdio>
#include <cstring>
#include "esphome/components/logger/logger.h"
#include "esphome/core/hal.h"
#include "esphome/core/log.h"
#include <lwip/sockets.h>

namespace esphome::usb_console {

static const char *const TAG = "usb_console";
static UsbConsole *g_self = nullptr;
struct Line { char s[120]; };

void UsbConsole::setup() {
  g_self = this;
  this->q_ = xQueueCreate(8, sizeof(Line));
  // читання порту: драйвер USB Serial/JTAG ставить журнал ESPHome (буфер прийому 512 Б), читаємо лише ми
  xTaskCreate(UsbConsole::reader_task_, "usb_console", 3072, this, 3, nullptr);
  ESP_LOGI(TAG, "Консоль USB: shot, tap, drag, page, demo, perf");
}

void UsbConsole::reader_task_(void *arg) {
  auto *self = static_cast<UsbConsole *>(arg);
  Line cur{};
  size_t n = 0;
  uint8_t buf[64];
  for (;;) {
    int got = usb_serial_jtag_read_bytes(buf, sizeof(buf), portMAX_DELAY);
    for (int i = 0; i < got; i++) {
      char c = (char) buf[i];
      if (c == '\r' || c == '\n') {
        if (n) {
          cur.s[n] = 0;
          xQueueSend(self->q_, &cur, 0);
          n = 0;
        }
      } else if (n < sizeof(cur.s) - 1) {
        cur.s[n++] = c;
      }
    }
  }
}

void UsbConsole::loop() {
  Line l;
  while (this->q_ != nullptr && xQueueReceive(this->q_, &l, 0) == pdTRUE) this->handle_(std::string(l.s));
  if (this->g_on_) {
    uint32_t t = millis() - this->gt0_;
    if (t >= this->gms_) {
      this->vx_ = this->gx1_;
      this->vy_ = this->gy1_;
      // ще один цикл опитування з натиском у кінцевій точці, потім відпустити
      if (t >= this->gms_ + 60) {
        this->vp_ = false;
        this->g_on_ = false;
        if (this->inj_) this->inj_(3, this->vx_, this->vy_);
        else if (this->gext_) {
          this->gext_ = false;
          this->ext_(3, this->vx_, this->vy_);
        }
        this->reply("done");
      }
    } else {
      float k = this->gms_ ? (float) t / this->gms_ : 1.0f;
      this->vx_ = (int16_t) (this->gx0_ + (this->gx1_ - this->gx0_) * k);
      this->vy_ = (int16_t) (this->gy0_ + (this->gy1_ - this->gy0_) * k);
      this->vp_ = false;
    }
    if (this->g_on_ && (this->vx_ != this->ex_ || this->vy_ != this->ey_)) {
      this->ex_ = this->vx_;
      this->ey_ = this->vy_;
      if (this->inj_) this->inj_(2, this->vx_, this->vy_);
      else if (this->gext_) this->ext_(2, this->vx_, this->vy_);
    }
  }
}

void UsbConsole::write_raw_(const uint8_t *p, size_t n) {
  while (n) {
    int w = usb_serial_jtag_write_bytes(p, n > 256 ? 256 : n, pdMS_TO_TICKS(200));
    if (w <= 0) break;
    p += w;
    n -= (size_t) w;
  }
}

void UsbConsole::reply(const std::string &s) {
  std::string out = "\n@@ " + s + "\n";
  this->write_raw_((const uint8_t *) out.data(), out.size());
}

void UsbConsole::ext_press_() {
  this->ex_ = this->vx_;
  this->ey_ = this->vy_;
  if (this->inj_) {   // тим самим шляхом, що палець (touch_latch)
    this->vp_ = false;
    this->inj_(1, this->vx_, this->vy_);
    return;
  }
  this->gext_ = this->ext_ != nullptr && this->ext_(1, this->vx_, this->vy_);
  this->vp_ = false;
}

void UsbConsole::handle_(const std::string &line) {
  int a = 0, b = 0, c = 0, d = 0, ms = 0;
  if (line == "shot") {
    this->shot_();
  } else if (sscanf(line.c_str(), "tap %d %d %d", &a, &b, &ms) >= 2) {
    this->gx0_ = this->gx1_ = (int16_t) a;
    this->gy0_ = this->gy1_ = (int16_t) b;
    this->gms_ = ms > 0 ? ms : 90;
    this->gt0_ = millis();
    this->vx_ = (int16_t) a;
    this->vy_ = (int16_t) b;
    this->vp_ = true;
    this->g_on_ = true;
    this->ext_press_();
  } else if (sscanf(line.c_str(), "drag %d %d %d %d %d", &a, &b, &c, &d, &ms) >= 4) {
    this->gx0_ = (int16_t) a; this->gy0_ = (int16_t) b; this->gx1_ = (int16_t) c; this->gy1_ = (int16_t) d;
    this->gms_ = ms > 0 ? ms : 300;
    this->gt0_ = millis();
    this->vx_ = (int16_t) a;
    this->vy_ = (int16_t) b;
    this->vp_ = true;
    this->g_on_ = true;
    this->ext_press_();
  } else {
    this->cbs_.call(line);
  }
}

bool UsbConsole::net_shot() {
  if (this->net_busy_ || !this->shot_fn_) return false;
  auto *px = (uint16_t *) heap_caps_malloc(320 * 240 * 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (px == nullptr) return false;
  if (!this->shot_fn_(px)) {
    heap_caps_free(px);
    return false;
  }
  this->net_px_ = px;
  this->net_busy_ = true;
  if (xTaskCreatePinnedToCore(net_task_, "netshot", 4096, this, 1, nullptr, 0) != pdPASS) {
    heap_caps_free(px);
    this->net_px_ = nullptr;
    this->net_busy_ = false;
    return false;
  }
  return true;
}

void UsbConsole::net_task_(void *arg) {
  auto *self = static_cast<UsbConsole *>(arg);
  const int ls = lwip_socket(AF_INET, SOCK_STREAM, 0);
  if (ls >= 0) {
    int one = 1;
    lwip_setsockopt(ls, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    struct sockaddr_in a = {};
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_ANY);
    a.sin_port = htons(8098);
    if (lwip_bind(ls, (struct sockaddr *) &a, sizeof(a)) == 0 && lwip_listen(ls, 1) == 0) {
      fd_set rs;
      FD_ZERO(&rs);
      FD_SET(ls, &rs);
      struct timeval tv = {60, 0};
      if (lwip_select(ls + 1, &rs, nullptr, nullptr, &tv) > 0) {
        const int cs = lwip_accept(ls, nullptr, nullptr);
        if (cs >= 0) {
          const auto *p = (const uint8_t *) self->net_px_;
          size_t left = 320 * 240 * 2;
          while (left > 0) {
            const int k = lwip_send(cs, p, left > 2048 ? 2048 : left, 0);
            if (k <= 0) break;
            p += k;
            left -= (size_t) k;
          }
          lwip_shutdown(cs, SHUT_RDWR);
          lwip_close(cs);
        }
      }
    }
    lwip_close(ls);
  }
  heap_caps_free(self->net_px_);
  self->net_px_ = nullptr;
  self->net_busy_ = false;
  vTaskDelete(nullptr);
}

void UsbConsole::shot_() {
  auto *px = (uint16_t *) heap_caps_malloc(320 * 240 * 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (px == nullptr) {
    this->reply("shot no memory");
    return;
  }
  if (!this->shot_fn_ || !this->shot_fn_(px)) {
    heap_caps_free(px);
    this->reply("shot failed");
    return;
  }
  this->send_image(320, 240, px);
  heap_caps_free(px);
}

void UsbConsole::send_image(uint32_t w, uint32_t h, const uint16_t *px) {
  const size_t bytes = (size_t) w * h * 2;
  // на час передачі журнал мовчить — інакше рядки журналу врізались би в пікселі
  uint8_t lvl = logger::global_logger->get_log_level();
  logger::global_logger->set_log_level(ESPHOME_LOG_LEVEL_NONE);
  char hdr[64];
  int n = snprintf(hdr, sizeof hdr, "\n@@SHOT %u %u 565 %u\n", (unsigned) w, (unsigned) h, (unsigned) bytes);
  this->write_raw_((const uint8_t *) hdr, n);
  this->write_raw_((const uint8_t *) px, bytes);
  const char *end = "\n@@END\n";
  this->write_raw_((const uint8_t *) end, strlen(end));
  logger::global_logger->set_log_level(lvl);
}

}  // namespace esphome::usb_console
#endif
