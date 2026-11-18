#include "m2menu.h"
#include <atomic>
#include "esphome/core/log.h"
#include "esphome/components/wifi/wifi_component.h"
#include "m2ui.h"
#include "m2bridge_panel.h"

namespace esphome::m2menu {

static const char *const TAG = "m2menu";
Bind B;
static std::atomic<bool> g_closed{false};   // меню закрилось у задачі дисплея — дія «після закриття» в головному циклі
static std::function<void()> g_after;
static uint32_t g_prev_until = 0;   // кінець показу яскравості пригашення під пальцем
m2::Page *root_page();              // panel_pages.cpp

// дотик (через pui, координати з поправкою): поки меню відкрите — увесь дотик меню, сторінки його не бачать
bool touch(uint8_t kind, int16_t x, int16_t y) {
  if (kind == 1 && !m2::M.active()) return false;
  pui::activity();   // «пригасити через …» рахує від останнього дотику
  if (kind == 1) m2::M.onPress((uint16_t) x, (uint16_t) y);
  else if (kind == 2) m2::M.onDrag((uint16_t) x, (uint16_t) y);
  else m2::M.onRelease((uint16_t) x, (uint16_t) y);
  return true;
}

void M2Menu::setup() {
  pui::MenuHooks h;
  h.active = []() { return m2::M.active(); };
  h.fading = []() { return m2::M.fading(); };
  h.animating = []() { return m2::M.animating(); };
  h.render = []() { m2::M.render(); };   // задача дисплея pui (як задача дисплея радіо)
  h.touch = touch;
  pui::set_menu_hooks(h);
  ESP_LOGI(TAG, "Меню з ПОТУЖНОГО РАДІО: вивід — задача дисплея pui, смуги %d точок", (int) pui::lcd()->strip_px());
}

void M2Menu::loop() {
  // звук закриття — на будь-який шлях закриття (кнопка «назад», команда)
  static bool was_active = false;
  const bool act = m2::M.active();
  if (was_active && !act && B.menu_snd) B.menu_snd(false);
  was_active = act;
  m2::M.loop();      // дії: перемкнути, зберегти, відкрити сторінку (у радіо — головний цикл); кадри — задача дисплея pui
  if (g_closed.exchange(false) && g_after) {
    auto f = std::move(g_after);
    g_after = nullptr;
    f();
  }
  if (g_prev_until != 0 && (int32_t) (millis() - g_prev_until) >= 0) {
    g_prev_until = 0;
    if (B.dim_preview) B.dim_preview(0);
  }
  // журнал: що меню показує (щоб розібрати «меню само перескочило»): відкрито / сторінка / закрито
  {
    const bool op = m2::M.active();
    m2::Page *tp = op ? m2::M.top() : nullptr;
    if (op != this->log_open_ || tp != this->log_top_) {
      if (!op) ESP_LOGI(TAG, "меню: закрито");
      else if (tp != nullptr) ESP_LOGI(TAG, "меню: сторінка «%s»", tp->title());
      this->log_open_ = op;
      this->log_top_ = tp;
    }
  }
  // поки щось рухається — без сну між обертами (як задача дисплея радіо), інакше звичайний цикл
  const bool hf = m2::M.active() && m2::M.animating();
  if (hf != this->hf_on_) {
    this->hf_on_ = hf;
    if (hf) this->hf_.start(); else this->hf_.stop();
  }
}

void open() {
  if (m2::M.active()) return;
  g_after = nullptr;
  m2::M.open(root_page());
  if (B.menu_snd) B.menu_snd(true);
}
void open_wifi() {
  if (!m2::M.active()) open();
  if (m2::M.ltop() != wifi_page()) m2::M.push(wifi_page());
}
// 14.11 (власник: «выход на радио должен быть не через настройки»): «Радіо» — окремий вхід. Меню відкривається одразу
// екраном відтворення, і «назад» з нього повертає на сторінки панелі, а не в «Налаштування».
void open_radio() {
  if (m2::M.active()) {   // меню вже відкрите (наприклад, налаштування) — екран радіо поверх
    if (m2::M.ltop() != radio_page()) m2::M.push(radio_page());
    return;
  }
  g_after = nullptr;
  m2::M.open(radio_page());
  if (B.menu_snd) B.menu_snd(true);
}
void close_now() {
  if (!m2::M.active()) return;
  ESP_LOGI(TAG, "меню: закриваю за командою");
  m2::M.closeNow();
}
// Як повідомлення в радіо: рядок унизу (2,6 с), меню не закривається (власник 05.11: «меню не закрывается само»).
// Обрізання — по межі символу UTF-8 (кирилиця — 2 байти), щоб в кінці не з'являлось «сміття».
void toast(const char *msg) {
  if (!m2::M.active() || msg == nullptr) return;
  char buf[64];
  size_t n = strlen(msg);
  if (n < sizeof(buf)) {
    memcpy(buf, msg, n + 1);
  } else {
    size_t k = sizeof(buf) - 4;                       // місце для «…» (3 байти) і нуля
    while (k > 0 && ((uint8_t) msg[k] & 0xC0) == 0x80) k--;
    memcpy(buf, msg, k);
    memcpy(buf + k, "\xE2\x80\xA6", 4);
  }
  ESP_LOGI(TAG, "меню: рядок «%s»", buf);
  m2::M.toast(buf);
}
bool is_open() { return m2::M.active(); }
void after_close(std::function<void()> f) { g_after = std::move(f); }
void dim_preview(int v) {
  if (B.dim_preview) B.dim_preview(v);
  g_prev_until = millis() + 1500;
}

}  // namespace esphome::m2menu

// ---------------------------------------------------------------- стик (у радіо — m2menu.cpp)
namespace m2 {
using namespace esphome;

int8_t bridgeRssi() {
  if (wifi::global_wifi_component == nullptr || !wifi::global_wifi_component->is_connected()) return 0;
  return wifi::global_wifi_component->wifi_rssi();
}

bool bridgeClock(char *out, uint8_t cap, uint8_t &minute) {
  if (m2menu::B.clock == nullptr) return false;
  auto t = m2menu::B.clock->now();
  if (!t.is_valid()) return false;
  snprintf(out, cap, "%02d:%02d", t.hour, t.minute);
  minute = t.minute;
  return true;
}

void bridgeClosed() {
  pui::menu_closed();          // екран — знову сторінки (pui малює все наново, ще в темряві)
  m2menu::g_closed = true;     // дія «після закриття» — у головному циклі
}

uint16_t bridgeBright() { return 1000; }

// Затемнення на відкриття й закриття — як у радіо, рівнем самого виходу підсвітки (світло ESPHome про це не знає;
// наприкінці — назад до його поточного значення).
void bridgeFade(uint16_t level) {
  if (m2menu::B.backlight == nullptr || m2menu::B.bl_out == nullptr) return;
  float b = 0;
  if (m2menu::B.backlight->current_values.is_on()) m2menu::B.backlight->current_values_as_brightness(&b);
  if (level == 0xFFFF) {
    m2menu::B.bl_out->set_level(b);
    return;
  }
  m2menu::B.bl_out->set_level(b * (float) level / 1000.0f);
}

uint16_t *bridgeStrip(uint8_t i) { return pui::lcd()->strip(i); }
int32_t bridgeStripPx() { return pui::lcd()->strip_px(); }
void bridgeSend(int16_t x, int16_t y, int16_t w, int16_t h, uint16_t *buf) { pui::lcd()->send(x, y, w, h, buf); }
void bridgeWait() { pui::lcd()->wait_all(); }
void bridgeStreamBegin(int16_t x, int16_t y, int16_t w, int16_t h) { pui::lcd()->stream_begin(x, y, w, h); }
void bridgeStreamPut(uint16_t *buf, uint32_t bytes) { pui::lcd()->stream_put(buf, bytes); }
void bridgeStreamFree(uint32_t inflight) { pui::lcd()->stream_free(inflight); }
void bridgeStreamEnd() { pui::lcd()->stream_end(); }
uint16_t *bridgeScreen() { return pui::lcd()->fb(); }
void bridgeRenderPui() { pui::render_mirror(); }

}  // namespace m2
