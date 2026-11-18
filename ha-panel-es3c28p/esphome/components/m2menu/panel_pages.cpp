// Сторінки меню панелі на рядках меню ПОТУЖНОГО РАДІО (iSwitch, iSlider, iSeg, iNav, iButton, iInfo — m2ui.h): ті самі
// налаштування, що були на сторінці LVGL «Налаштування» (LVGL на панелі більше немає, 07.11), дані — сутності панелі (m2menu::B, прив'язка в on_boot).
// Списки з багатьма варіантами («Пригашати через», «Чутливість мікрофона») — окремою сторінкою вибору (ChoicePage).
#include <algorithm>
#include <cmath>
#include <cstring>
#include <mutex>
#include <string>
#include "esphome/core/application.h"
#include "esphome/core/log.h"
#include "esphome/components/wifi/wifi_component.h"
#include "esphome/components/network/util.h"
#include "esp_heap_caps.h"
#include "m2menu.h"
#include "m2ui.h"

namespace esphome::m2menu {
using namespace m2;

// ---------------------------------------------------------------- доступ до сутностей
static int32_t sel_idx(select::Select *s) {
  if (s == nullptr) return -1;
  auto i = s->active_index();
  return i.has_value() ? (int32_t) i.value() : -1;
}
static void sel_set(select::Select *s, int32_t i) {
  if (s == nullptr || i < 0 || (size_t) i >= s->size()) return;
  s->make_call().set_index((size_t) i).perform();
}
static const char *sel_text(select::Select *s) {
  int32_t i = sel_idx(s);
  return i >= 0 ? s->option_at((size_t) i) : "";
}
static int32_t sw_get(switch_::Switch *s) { return s != nullptr && s->state ? 1 : 0; }
static void sw_set(switch_::Switch *s, int32_t v) {
  if (s == nullptr) return;
  if (v) s->turn_on(); else s->turn_off();
}
static int32_t num_get(number::Number *n) { return n != nullptr && !std::isnan(n->state) ? (int32_t) lroundf(n->state) : 0; }
static void num_set(number::Number *n, int32_t v) {
  if (n != nullptr) n->make_call().set_value((float) v).perform();
}

// ---------------------------------------------------------------- сторінка вибору одного з варіантів
// Як рядки списку радіо: картка, роздільники, хвиля від дотику; вибраний — галочка. Дотик — вибрати й назад.
class ChoicePage : public Page {
 public:
  void setup(const char *title, select::Select *s) { title_ = title; sel_ = s; }
  const char *title() override { return title_; }
  int16_t height() override {
    int16_t h = 4 + n_() * 44 + 12;
    return h < CH ? CH : h;
  }
  void tick(uint32_t now) override {
    int32_t i = sel_idx(sel_);
    if (i != shown_) {
      shown_ = i;
      M.inval(Rect(0, 0, SW, height()));
    }
  }
  void draw(Gfx &g) override {
    const int16_t n = n_();
    for (int16_t i = 0; i < n; i++) {
      const int16_t y = 4 + i * 44;
      if (!g.visible(0, y, SW, 44)) continue;
      drawCard(g, MX, y, CWID, 44, i == 0, i == n - 1);
      if (i > 0) g.fill(MX + 14, y, CWID - 14, 1, C_LINE);
      const bool on = i == sel_idx(sel_);
      g.text(MX + 14, y + 26, sel_->option_at((size_t) i), on ? F_ROWB : F_ROW, on ? C_ACC : C_TXT, AL_L, CWID - 60);
      if (on) icon(g, IC_CHECK, MX + CWID - 20, y + 22, C_ACC, C_SURF);
    }
  }
  int16_t hit(int16_t x, int16_t y, Rect &r, uint8_t &radius) override {
    const int16_t n = n_();
    const int16_t i = (y - 4) / 44;
    if (y < 4 || i < 0 || i >= n) return -1;
    r = Rect(MX, 4 + i * 44, CWID, 44);
    radius = (i == 0 || i == n - 1) ? R_CARD : 0;
    return i;
  }
  void tap(int16_t id, int16_t x, int16_t y) override {
    sel_set(sel_, id);
    M.pop();
  }

 protected:
  int16_t n_() const { return sel_ ? (int16_t) sel_->size() : 0; }
  const char *title_{""};
  select::Select *sel_{nullptr};
  int32_t shown_{-2};
};

static ChoicePage s_choice;
static void choose(const char *title, select::Select *s) {
  s_choice.setup(title, s);
  M.push(&s_choice);
}

// ---------------------------------------------------------------- «Про пристрій»
static char s_buf[8][48];
static const char *t_version() {
  char b[Application::BUILD_TIME_STR_SIZE];
  App.get_build_time_string(b);
  snprintf(s_buf[0], sizeof s_buf[0], "%s", b);
  return s_buf[0];
}
static const char *t_wifi() {
  if (wifi::global_wifi_component == nullptr || !wifi::global_wifi_component->is_connected()) return "не підключено";
  const std::string ss = B.wifi_ssid ? B.wifi_ssid->state : std::string();
  snprintf(s_buf[1], sizeof s_buf[1], "%s · %d дБм", ss.c_str(), (int) wifi::global_wifi_component->wifi_rssi());
  return s_buf[1];
}
static const char *t_ip() {
  auto ips = network::get_ip_addresses();
  for (auto &ip : ips) {
    if (ip.is_ip4()) {
      ip.str_to(s_buf[2]);
      return s_buf[2];
    }
  }
  return "—";
}
static const char *t_mac() {
  char b[MAC_ADDRESS_PRETTY_BUFFER_SIZE];
  snprintf(s_buf[3], sizeof s_buf[3], "%s", get_mac_address_pretty_into_buffer(b));
  return s_buf[3];
}
static const char *t_uptime() {
  const uint32_t s = millis() / 1000;
  if (s >= 86400) snprintf(s_buf[4], sizeof s_buf[4], "%u д %u год", (unsigned) (s / 86400), (unsigned) (s % 86400 / 3600));
  else snprintf(s_buf[4], sizeof s_buf[4], "%u год %u хв", (unsigned) (s / 3600), (unsigned) (s % 3600 / 60));
  return s_buf[4];
}
static const char *t_mem() {
  snprintf(s_buf[5], sizeof s_buf[5], "%u КБ · PSRAM %u КБ", (unsigned) (heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024),
           (unsigned) (heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024));
  return s_buf[5];
}
static Item s_about_items[] = {
    iInfo("Прошивка", t_version), iInfo("Wi-Fi", t_wifi),      iInfo("IP-адреса", t_ip),
    iInfo("MAC", t_mac),          iInfo("Працює", t_uptime),   iInfo("Пам'ять", t_mem),
    iInfo("Віддалено", []() -> const char * { return B.remote_state ? B.remote_state() : "—"; }),
    iInfo("Акумулятор", []() -> const char * { return B.bat_info ? B.bat_info() : "—"; }),   // 15.11 (радіо: «Батарея»)
};
static ListPage s_about("Про пристрій", s_about_items, sizeof s_about_items / sizeof s_about_items[0]);

// ---------------------------------------------------------------- перезапуск з підтвердженням
static Item s_reboot_items[] = {
    iNote([]() -> const char * { return "Панель перезапуститься: екран, голос і зв'язок\nз BMS зникнуть приблизно на 15 с."; }, 40),
    iGap(6),
    iButton("Перезавантажити", IC_RESTART, []() { if (B.reboot) B.reboot(); }, C_RED),
    iGap(10),
    iButton("Скасувати", IC_NONE, []() { M.pop(); }),
};
static ListPage s_reboot("Перезапуск", s_reboot_items, sizeof s_reboot_items / sizeof s_reboot_items[0]);

// ---------------------------------------------------------------- вимкнення з підтвердженням (15.11, власник: «в
// настройки добавь кнопку отключения, которая переводит устройство в глубокий сон и отзывается только на касание дисплея
// для включения»; як «Вимкнути» в ПОТУЖНОМУ РАДІО)
static Item s_off_items[] = {
    iNote([]() -> const char * { return "Панель засне: екран, звук, Wi-Fi і зв'язок із BMS\nвимкнуться. Увімкнути — торкніться екрана."; }, 40),
    iGap(6),
    iButton("Вимкнути", IC_POWER, []() { if (B.power_off) B.power_off(); }, C_RED),
    iGap(10),
    iButton("Скасувати", IC_NONE, []() { M.pop(); }),
};
static ListPage s_off("Вимкнення", s_off_items, sizeof s_off_items / sizeof s_off_items[0]);

// ---------------------------------------------------------------- «Налаштування» — розділами (власник 07.11 22:2x:
// «меню настроек должно иметь разделы для более быстрой навигации и удобства»): у корені — розділи з поточним
// значенням праворуч, кожен відкриває свою сторінку (як «Меню» → «Параметри» → … у радіо).
static const char *s_night_from_opts[8], *s_night_to_opts[8], *s_night_lvl_opts[8], *s_wake_opts[8], *s_fc_opts[8], *s_led_night_opts[8],
    *s_ww_sens_opts[8];
static uint8_t s_n_from = 0, s_n_to = 0, s_n_lvl = 0, s_n_wake = 0, s_n_fc = 0, s_n_led_night = 0, s_n_ww_sens = 0;
static uint8_t fill_opts(select::Select *s, const char **out) {
  if (s == nullptr) return 0;
  uint8_t n = 0;
  for (size_t i = 0; i < s->size() && n < 8; i++) out[n++] = s->option_at(i);
  return n;
}
static char s_home_note[64];
static const char *t_wifi_short() {
  if (wifi::global_wifi_component == nullptr || !wifi::global_wifi_component->is_connected()) return "не підключено";
  static std::string ss;
  ss = B.wifi_ssid ? B.wifi_ssid->state : std::string();
  return ss.c_str();
}

// --- Віддалене підключення: адреси HA й секрет каналу (10.11: «чтобы данный проект можно было сделать и для другого ha»)
static char s_rc_buf[68];
static text::Text *s_rc_target = nullptr;
static void rc_edit(text::Text *t, bool secret, const char *title) {
  if (t == nullptr) return;
  s_rc_target = t;
  // секрет не показуємо й не підставляємо — лише ввести новий
  strncpy(s_rc_buf, secret ? "" : t->state.c_str(), sizeof s_rc_buf - 1);
  s_rc_buf[sizeof s_rc_buf - 1] = 0;
  kbd_open(s_rc_buf, sizeof s_rc_buf, secret, title, [](bool ok) {
    if (!ok || s_rc_target == nullptr) return;
    auto call = s_rc_target->make_call();
    call.set_value(std::string(s_rc_buf));
    call.perform();
    M.toast("Збережено — канал перепідключиться");
  });
}
static const char *t_rc_local() {
  static std::string v;
  v = B.rc_local != nullptr ? B.rc_local->state : std::string();
  return v.empty() ? "—" : v.c_str();
}
static const char *t_rc_remote() {
  static std::string v;
  v = B.rc_remote != nullptr ? B.rc_remote->state : std::string();
  return v.empty() ? "—" : v.c_str();
}
static const char *t_rc_secret() { return B.rc_secret != nullptr && !B.rc_secret->state.empty() ? "задано" : "не задано"; }

// --- Мережа
static Item s_net_items[] = {
    iNav("Wi-Fi", IC_WIFI, C_BLUE, t_wifi_short, []() { M.push(wifi_page()); }),
    iSwitch("Сама вертатись додому", IC_GLOBE, C_TEAL, []() { return sw_get(B.wifi_home); },
            [](int32_t v) { sw_set(B.wifi_home, v); }),
    iNote([]() -> const char * { return s_home_note; }, 20),
    iSwitch("Віддалене підключення", IC_GLOBE, C_BLUE, []() { return sw_get(B.remote); }, [](int32_t v) { sw_set(B.remote, v); }),
    iNote([]() -> const char * { return "поза домом панель сама зв'язується з HA через інтернет"; }, 20),
    iNav("Адреса HA вдома", IC_WIFI, C_TEAL, t_rc_local, []() { rc_edit(B.rc_local, false, "Адреса HA вдома (IP:порт)"); }),
    iNav("Зовнішня адреса HA", IC_GLOBE, C_TEAL, t_rc_remote, []() { rc_edit(B.rc_remote, false, "Зовнішня адреса HA (домен)"); }),
    iNav("Секрет каналу", IC_LOCK, C_ORANGE, t_rc_secret, []() { rc_edit(B.rc_secret, true, "Секрет каналу (як у HA)"); }),
    iNote([]() -> const char * { return B.remote_state ? B.remote_state() : "—"; }, 20),
};
static ListPage s_net("Мережа", s_net_items, sizeof s_net_items / sizeof s_net_items[0]);

// --- Екран
static Item s_screen_items[] = {
    iSection("Яскравість"),
    iSlider("Яскравість екрана", 10, 100, []() { return B.bl_get ? B.bl_get() : 0; },
            [](int32_t v) { if (B.bl_set) B.bl_set(v); }, " %"),
    iNav("Пригашати через", IC_SUN, C_ORANGE, []() { return sel_text(B.dim_after); },
         []() { choose("Пригашати через", B.dim_after); }),
    iSlider("Пригашений екран", 1, 100, []() { return num_get(B.dim_pct); },
            [](int32_t v) { num_set(B.dim_pct, v); dim_preview(v); }, " %"),
    iSection("Вигляд"),
    iSwitch("Заставка при простої", IC_CLOCK, C_TEAL, []() { return sw_get(B.saver); }, [](int32_t v) { sw_set(B.saver, v); }),
    iSwitch("Анімації", IC_WAVE, C_VIOLET, []() { return sw_get(B.anim); }, [](int32_t v) { sw_set(B.anim, v); }),
    iSwitch("Кімната в рядку стану", IC_SUN, C_ORANGE, []() { return sw_get(B.room_sb); }, [](int32_t v) { sw_set(B.room_sb, v); }),
    iSeg("Прогноз з «Дім»", s_fc_opts, 0, []() { return sel_idx(B.fc_mode); }, [](int32_t v) { sel_set(B.fc_mode, v); }),
    iSection("Ніч"),
    iSwitch("Нічний режим", IC_MOON, C_VIOLET, []() { return sw_get(B.night); }, [](int32_t v) { sw_set(B.night, v); }),
    iSeg("Ніч починається", s_night_from_opts, 0, []() { return sel_idx(B.night_from); },
         [](int32_t v) { sel_set(B.night_from, v); }),
    iSeg("Ніч закінчується", s_night_to_opts, 0, []() { return sel_idx(B.night_to); }, [](int32_t v) { sel_set(B.night_to, v); }),
    iSeg("Яскравість уночі", s_night_lvl_opts, 0, []() { return sel_idx(B.night_level); },
         [](int32_t v) { sel_set(B.night_level, v); }),
    // 15.11 (власник: «добавь поддержку аккумулятора … и отключение отображения, если он не используется»): як у радіо —
    // «Батарея на екрані» і «Стан батареї». Без акумулятора зарядник тримає ~4,1 В — тоді значок ховають тут
    iSection("Акумулятор панелі"),
    iSwitch("Показувати в рядку стану", IC_BATTERY, C_GREEN, []() { return sw_get(B.bat_sb); }, [](int32_t v) { sw_set(B.bat_sb, v); }),
    iInfo("Стан акумулятора", []() -> const char * { return B.bat_state ? B.bat_state() : "—"; }),
    iNote([]() -> const char * { return "не користуєтесь акумулятором — вимкніть значок"; }, 20),
    // 15.11 (власник: «при заряде ниже 2 процентов … глубокий спящий режим и не включать, пока не начнется зарядка»;
    // components/lowbat_guard): вимикач тут, як і в HA — автомат, що гасить панель, мусить мати видимий вимикач
    iSwitch("Сон при розряді", IC_MOON, C_ORANGE, []() { return (int32_t) (B.lowbat_get && B.lowbat_get() ? 1 : 0); },
            [](int32_t v) { if (B.lowbat_set) B.lowbat_set(v != 0); }),
    // 16.11 (власник: «измени отключения при 5 процентах»; «анимация должна появиться сразу без касания на 10 сек, как
    // только подключится зарядка»): поріг 5 %, підключили зарядку — анімація й увімкнення
    iNote([]() -> const char * { return "заряд 5 % без живлення — вимикається;\nзарядка — анімація й увімкнення"; }, 34),
};
static ListPage s_screen("Екран", s_screen_items, sizeof s_screen_items / sizeof s_screen_items[0]);

// --- Світлодіод
static const char *led_night_note() { return "«тривога» — лише тривога, відбій і голос"; }
static Item s_led_items[] = {
    iSwitch("Світлодіод", IC_LED, C_GREEN, []() { return sw_get(B.led); }, [](int32_t v) { sw_set(B.led, v); }),
    iSlider("Яскравість світлодіода", 5, 100, []() { return num_get(B.led_level); },
            [](int32_t v) { num_set(B.led_level, (v + 2) / 5 * 5); }, " %"),
    iSection("Що показувати"),
    iSwitch("Події", IC_ALARM, C_RED, []() { return sw_get(B.led_ev); }, [](int32_t v) { sw_set(B.led_ev, v); }),
    iNote([]() -> const char * { return "тривога, світло, сповіщення HA, таймер"; }, 20),
    iSwitch("Дії", IC_MIC, C_BLUE, []() { return sw_get(B.led_act); }, [](int32_t v) { sw_set(B.led_act, v); }),
    iNote([]() -> const char * { return "голос, «виконано», помилка, кнопки"; }, 20),
    iSwitch("Нове сповіщення", IC_BELL, C_YELLOW, []() { return sw_get(B.led_unread); }, [](int32_t v) { sw_set(B.led_unread, v); }),
    iNote([]() -> const char * { return "блимає раз на 3 с,\nдоки не торкнетесь екрана"; }, 34),
    iSeg("Уночі", s_led_night_opts, 0, []() { return sel_idx(B.led_night); }, [](int32_t v) { sel_set(B.led_night, v); }),
    iNote(led_night_note, 20),
    iNote([]() -> const char * { return "червоний — тривога, аварія\nпомаранчевий — немає світла\nзелений — відбій, виконано\n"
                                        "жовтий — сповіщення, блакитний — голос"; }, 64),
};
static ListPage s_led("Світлодіод", s_led_items, sizeof s_led_items / sizeof s_led_items[0]);

// --- Звук: еквалайзер і обробка — як у ПОТУЖНОМУ РАДІО (m2pages_sound.cpp радіо). Власник 14.11: «добавь все настройки
// звука с радио». Діє на радіо; голос помічника й оголошення — без змін (duplex_i2s/panel_dsp, sound_dsp.yaml).
static const char *const EQ_FRQ[10] = {"31", "62", "125", "250", "500", "1к", "2к", "4к", "8к", "16к"};
static const char *const EQ_PRE[8] = {"свій", "рівно", "голос", "музика", "бас", "ніч", "яскраво", "тепло"};
static Page *proc_page();
static Page *room_page();
static int room_band(uint8_t b) { return B.room_get ? B.room_get(b) : 0; }

class EqPage : public Page {
 public:
  const char *title() override { return "Еквалайзер"; }
  void enter() override {
    sig_ = 0;
    for (uint8_t b = 0; b < 10; b++) anim_[b] = (float) band(b);
    drag_ = -1;
  }
  bool scrollable() override { return false; }
  void draw(Gfx &g) override {
    const bool on = sw_get(B.eq_on) != 0;
    const int pre = sel_idx(B.eq_preset);
    for (uint8_t i = 0; i < 8; i++) {
      Rect r = chip(i);
      if (!g.visible(r.x, r.y, r.w, r.h)) continue;
      const bool sel = on && pre == i;
      g.box(r.x, r.y, r.w, r.h, 12, sel ? C_ACC : C_SURF);
      g.text(r.x + r.w / 2, r.y + 16, EQ_PRE[i], F_SMB, sel ? C_ACCTXT : (on ? C_TXT : C_TXT2), AL_C, r.w - 6);
    }
    if (g.visible(MX, CY0, CWID, CHH)) {
      g.box(MX, CY0, CWID, CHH, R_CARD, C_SURF);
      const int16_t zy = zero_y();
      g.fill(MX + 10, zy, CWID - 20, 1, C_LINE);
      for (uint8_t b = 0; b < 10; b++) {
        const int16_t cx = col_x(b);
        g.box(cx - 2, T0, 4, T1 - T0, 2, C_SURF2);
        const float v = anim_[b], yv = y_of(v);
        const uint16_t ac = on ? C_ACC : C_TXT3;
        if (fabsf(v) > 0.2f) {
          const float a = yv < zy ? yv : zy, bb = yv < zy ? zy : yv;
          g.box(cx - 2, (int16_t) a, 4, (int16_t) (bb - a) + 1, 2, ac);
        }
        // 15.11: поправка під кімнату — бірюзова крапка поруч (як у радіо): де звучить смуга разом із поправкою
        if (sw_get(B.room_on) && room_band(b)) g.circle(cx + 7, y_of((on ? v : 0) + room_band(b)), 2.3f, C_TEAL);
        g.circle(cx, yv, drag_ == b ? 8.5f : 7, on ? C_KNOB : C_TXT2);
        g.text(cx, CY0 + CHH - 6, EQ_FRQ[b], F_TINY, C_TXT2, AL_C);
        if (drag_ == b) {
          char t[6];
          snprintf(t, sizeof t, "%+d", (int) lroundf(v));
          g.text(cx, (int16_t) yv - 12, t, F_SMB, C_ACC, AL_C);
        }
      }
    }
    static const char *const BT[3] = {nullptr, "Під кімнату", "Обробка"};   // як у радіо
    for (uint8_t i = 0; i < 3; i++) {
      Rect r = btn(i);
      if (!g.visible(r.x, r.y, r.w, r.h)) continue;
      const bool hl = i == 0 && on;
      g.box(r.x, r.y, r.w, r.h, 12, hl ? C_ACC : C_SURF2);
      const char *t = i == 0 ? (on ? "Увімкнено" : "Вимкнено") : BT[i];
      g.text(r.x + r.w / 2, r.y + 16, t, F_SMB, hl ? C_ACCTXT : C_TXT, AL_C, r.w - 8);
    }
  }
  void tick(uint32_t now) override {
    if (now - sig_t_ >= 120) {   // змінили з HA чи пресетом — перемалювати
      sig_t_ = now;
      uint32_t s = (uint32_t) sw_get(B.eq_on) * 3u + (uint32_t) (sel_idx(B.eq_preset) + 1) * 7u + (uint32_t) sw_get(B.room_on) * 11u;
      for (uint8_t b = 0; b < 10; b++) s = s * 31u + (uint8_t) band(b);
      for (uint8_t b = 0; b < 10; b++) s = s * 31u + (uint8_t) room_band(b);
      if (s != sig_) {
        sig_ = s;
        M.invalAll();
      }
    }
    for (uint8_t b = 0; b < 10; b++) {
      const float t = drag_ == b ? (float) drag_v_ : (float) band(b);
      const float d = t - anim_[b];
      if (fabsf(d) > 0.01f) {
        anim_[b] = fabsf(d) < 0.05f ? t : anim_[b] + d * 0.35f;
        M.inval(Rect(col_x(b) - 16, CY0, 32, CHH));
      }
    }
  }
  int16_t hit(int16_t x, int16_t y, Rect &r, uint8_t &radius) override {
    for (uint8_t i = 0; i < 8; i++) {
      Rect c = chip(i);
      if (c.has(x, y)) { r = c; radius = 12; return i; }
    }
    for (uint8_t i = 0; i < 3; i++) {
      Rect c = btn(i);
      if (c.has(x, y)) { r = c; radius = 12; return 20 + i; }
    }
    if (y >= CY0 && y < CY0 + CHH) {
      int b = (x - MX - 6) * 10 / (CWID - 12);
      if (b < 0) b = 0;
      if (b > 9) b = 9;
      r = Rect(col_x(b) - 14, CY0, 28, CHH);
      radius = 0;
      return 100 + b;
    }
    return -1;
  }
  uint8_t grab(int16_t id) override { return (id >= 100 && id < 110) ? 2 : 0; }
  void drag(int16_t id, int16_t x, int16_t y, bool end) override {
    (void) x;
    if (id < 100 || id >= 110) return;
    const uint8_t b = id - 100;
    int db = (int) lroundf((zero_y() - y) * 24.0f / (T1 - T0));
    if (db > 12) db = 12;
    if (db < -12) db = -12;
    if (end) {
      drag_ = -1;
      M.inval(Rect(col_x(b) - 16, CY0, 32, CHH));
      M.postValue(id, db, true);
      return;
    }
    if (drag_ != b || drag_v_ != db) {
      drag_ = b;
      drag_v_ = db;
      M.inval(Rect(col_x(b) - 16, CY0, 32, CHH));
      M.postValue(id, db, false);
    }
  }
  void value(int16_t id, int32_t v) override {
    if (id >= 100 && id < 110 && B.eq_set) B.eq_set(id - 100, (int) v);
  }
  void tap(int16_t id, int16_t x, int16_t y) override {
    (void) x;
    (void) y;
    if (id >= 0 && id < 8) {
      if (B.eq_preset_set) B.eq_preset_set(id);
      return;
    }
    if (id == 20) {
      sw_set(B.eq_on, sw_get(B.eq_on) ? 0 : 1);
      return;
    }
    if (id == 21) M.push(room_page());
    if (id == 22) M.push(proc_page());
  }

 protected:
  static const int16_t CY0 = 62, CHH = 110, T0 = 76, T1 = 150;   // як у радіо: той самий екран 320×240
  float anim_[10]{};
  int8_t drag_{-1}, drag_v_{0};
  uint32_t sig_{0}, sig_t_{0};
  static int band(uint8_t b) { return B.eq_get ? B.eq_get(b) : 0; }
  static Rect chip(uint8_t i) {
    const int16_t w = (CWID - 24) / 4;
    return Rect(MX + (i % 4) * (w + 8), 4 + (i / 4) * 28, w, 24);
  }
  static Rect btn(uint8_t i) {
    const int16_t w = (CWID - 16) / 3;   // три кнопки, як у радіо: «Увімкнено», «Під кімнату», «Обробка»
    return Rect(MX + i * (w + 8), 176, w, 24);
  }
  static int16_t col_x(uint8_t b) { return MX + 6 + (CWID - 12) * b / 10 + (CWID - 12) / 20; }
  static int16_t zero_y() { return (T0 + T1) / 2; }
  static float y_of(float db) { return zero_y() - db * (T1 - T0) / 24.0f; }
};
static EqPage s_eq;

static const char *const GUARD_LBL[3] = {"вимк", "м'який", "сильний"};
static const char *const VB_LBL[4] = {"вимк", "1", "2", "3"};
static const char *const LOUD_LBL[3] = {"вимк", "м'яка", "сильна"};
static Item s_proc_items[] = {
    iSection("ДИНАМІК"),
    iSeg("Захист динаміка", GUARD_LBL, 3, []() { return sel_idx(B.snd_guard); }, [](int32_t v) { sel_set(B.snd_guard, v); }),
    iNote([]() -> const char * { return "зрізає низ, який маленький динамік не грає, а хрипить"; }, 22),
    iSeg("Віртуальний бас", VB_LBL, 4, []() { return sel_idx(B.snd_vbass); }, [](int32_t v) { sel_set(B.snd_vbass, v); }),
    iNote([]() -> const char * { return "зрізаний низ — його гармоніками: вухо саме чує бас"; }, 22),
    iSeg("Тонкомпенсація, коли тихо", LOUD_LBL, 3, []() { return sel_idx(B.snd_loud); },
         [](int32_t v) { sel_set(B.snd_loud, v); }),
    iNote([]() -> const char * { return "тихо вухо гірше чує низ і верх — їх підіймаємо"; }, 22),
    iNote([]() -> const char * { return "усе це — для радіо; голос помічника й оголошення\nзвучать як були"; }, 36),
};
static ListPage s_proc("Обробка", s_proc_items, sizeof s_proc_items / sizeof s_proc_items[0]);
static Page *proc_page() { return &s_proc; }

// --- «Під кімнату» (15.11, власник: «делай «Під кімнату»»): сторінка радіо (m2pages_sound.cpp) — графік поправки, хід
// заміру, «Зміряти» / «Зупинити», «Поправка увімкнена». Замір і поправка — duplex_i2s/room_sweep, room_tune; запуск і
// збереження — sound_dsp.yaml (room_measure, room_b, room_on).
static char s_rm_err[48] = {0};
static bool room_has() {
  for (uint8_t b = 0; b < 10; b++)
    if (room_band(b)) return true;
  return false;
}
static int room_st() { return B.room_state ? B.room_state() : 0; }
static int room_pr() { return B.room_progress ? B.room_progress() : 0; }
static bool room_busy() {
  const int st = room_st();
  return st == 1 || st == 2;
}
static void room_chart(Gfx &g, int16_t x, int16_t y, int16_t w, int16_t h) {
  g.box(x, y, w, h, R_CARD, C_SURF);
  const int16_t zy = y + 56;
  g.fill(x + 10, zy, w - 20, 1, C_LINE);
  const bool on = sw_get(B.room_on) != 0;
  for (uint8_t b = 0; b < 10; b++) {
    const int16_t cx = x + 6 + (w - 12) * b / 10 + (w - 12) / 20;
    const int v = room_band(b);
    if (v) {
      const int16_t yv = zy - v * 4;
      const int16_t a = yv < zy ? yv : zy, bb = yv < zy ? zy : yv;
      g.box(cx - 5, a, 10, bb - a + 1, 3, on ? C_TEAL : C_TXT3);
    }
    g.text(cx, y + h - 8, EQ_FRQ[b], F_TINY, C_TXT2, AL_C);
  }
  if (!room_has()) g.text(x + w / 2, zy - 12, "ще не міряли", F_SM, C_TXT2, AL_C);
  if (room_busy()) {
    const int pr = room_pr();
    g.box(x + 12, y + 8, w - 24, 4, 2, C_SURF2);
    if (pr > 0) {
      int16_t pw = (int16_t) ((w - 24) * pr / 100);
      if (pw < 4) pw = 4;
      g.box(x + 12, y + 8, pw, 4, 2, C_ACC);
    }
  }
}
static const char *room_note() {
  static char b[200];   // кирилиця — 2 байти на літеру: 112 обрізали другий рядок на «ма» (знімок 13:21)
  const int st = room_st();
  const char *m = B.room_msg ? B.room_msg() : "";
  if (s_rm_err[0]) snprintf(b, sizeof b, "%s", s_rm_err);
  else if (st == 1 || st == 2) snprintf(b, sizeof b, "%s… %d %%", m, room_pr());
  else if (st == 3) snprintf(b, sizeof b, "%s", m);
  else if (st == 4) snprintf(b, sizeof b, "не вийшло: %s", m);
  else snprintf(b, sizeof b, "панель грає тони й слухає себе мікрофоном\n(~1 хв); у кімнаті має бути тихо");
  return b;
}
static const char *room_btn_text() { return room_busy() ? "Зупинити" : (room_has() ? "Зміряти ще раз" : "Зміряти"); }
static Item s_room_items[] = {
    iGap(4),
    iCustom(130, room_chart),
    iNote(room_note, 42),
    iButton("Зміряти", IC_WAVE, []() {
      s_rm_err[0] = 0;
      if (B.room_run) B.room_run();
    }),
    iSwitch("Поправка увімкнена", IC_ROOM, C_TEAL, []() { return sw_get(B.room_on); },
            [](int32_t v) {
              if (v && !room_has()) {
                snprintf(s_rm_err, sizeof s_rm_err, "спершу зміряйте");
                return;
              }
              sw_set(B.room_on, v);
            }),
};
class RoomPage : public ListPage {
 public:
  RoomPage() : ListPage("Під кімнату", s_room_items, sizeof s_room_items / sizeof s_room_items[0]) {}
  void enter() override {
    s_rm_err[0] = 0;
    s_room_items[3].text = room_btn_text;
    ListPage::enter();
  }
  void tick(uint32_t now) override {
    ListPage::tick(now);
    if (now - t_ >= 200) {   // хід заміру: перемалювати графік і підпис (тихо — без «щось рухається»)
      t_ = now;
      const int s = room_st(), p = room_pr();
      if (s != st_ || p != pr_) {
        st_ = s;
        pr_ = p;
        M.invalQuiet(Rect(0, 0, SW, 230));
      }
    }
  }
  bool keepOpen() override { return room_busy(); }   // не закривати меню посеред заміру

 protected:
  uint32_t t_{0};
  int st_{-1}, pr_{-1};
};
static RoomPage s_room;
static Page *room_page() { return &s_room; }
static const char *room_value() {
  if (room_busy()) return "міряю…";
  if (!room_has()) return "не міряли";
  return sw_get(B.room_on) ? "увімкнено" : "вимкнено";
}

static const char *eq_value() {
  if (!sw_get(B.eq_on)) return "вимкнено";
  const int i = sel_idx(B.eq_preset);
  return (i >= 0 && i < 8) ? EQ_PRE[i] : "";
}
static const char *proc_value() {
  const bool any = sel_idx(B.snd_guard) > 0 || sel_idx(B.snd_vbass) > 0 || sel_idx(B.snd_loud) > 0;
  return any ? "увімкнено" : "вимкнено";
}

// --- Звук
static Item s_sound_items[] = {
    iSlider("Гучність", 0, 100, []() { return B.vol_get ? B.vol_get() : 0; }, [](int32_t v) { if (B.vol_set) B.vol_set(v); },
            " %"),
    iButton("Перевірити звук", IC_SPEAKER, []() { if (B.sound_test) B.sound_test(); }),
    iSwitch("Звук дотиків", IC_HAND, C_ORANGE, []() { return sw_get(B.touch_snd); }, [](int32_t v) { sw_set(B.touch_snd, v); }),
    iSwitch("Звук меню", IC_LIST, C_ORANGE, []() { return sw_get(B.menu_snd_sw); }, [](int32_t v) { sw_set(B.menu_snd_sw, v); }),
    iSection("РАДІО — ЯК У ПОТУЖНОМУ РАДІО"),
    iNav("Еквалайзер", IC_EQ, C_PINK, eq_value, []() { M.push(&s_eq); }),
    iNav("Під кімнату", IC_ROOM, C_TEAL, room_value, []() { M.push(&s_room); }),
    iNav("Обробка", IC_WAVE, C_PINK, proc_value, []() { M.push(&s_proc); }),
};
static ListPage s_sound("Звук", s_sound_items, sizeof s_sound_items / sizeof s_sound_items[0]);

// --- Голос
static Item s_voice_items[] = {
    iSection("Помічник"),
    // голос відповідей помічника (07.11): список — конвеєри HA; «Послухати» — пробна фраза цим голосом
    iNav("Голос помічника", IC_PERSON, C_BLUE, []() { return sel_text(B.assistant); },
         []() { choose("Голос помічника", B.assistant); }),
    iButton("Послухати голос", IC_PLAY, []() { if (B.voice_demo) B.voice_demo(); }),
    // Т99 (12.11): помічник завис «зайнятим» до перезапуску — вимикач самовідновлення тепер і на екрані
    iSwitch("Самовідновлення голосу", IC_REFRESH, C_GREEN, []() { return sw_get(B.voice_selfheal); },
            [](int32_t v) { sw_set(B.voice_selfheal, v); }),
    iNote([]() -> const char * { return "розмова зависла — скинути за 10–60 с;\nдвічі не запустився — перезапуск панелі"; }, 34),
    iSection("Слово-пробудження"),
    iSwitch("Слухати слово", IC_MIC, C_BLUE, []() { return (int32_t) (B.mic_mute && B.mic_mute->state ? 0 : 1); },
            [](int32_t v) { sw_set(B.mic_mute, v ? 0 : 1); }),
    iNav("Слово для команд", IC_MIC, C_BLUE, []() { return sel_text(B.ww1); }, []() { choose("Слово для команд", B.ww1); }),
    iNav("Слово для онлайн-помічника", IC_STAR, C_VIOLET, []() { return sel_text(B.ww2); },
         []() { choose("Слово для онлайн-помічника", B.ww2); }),
    iSeg("Чутливість слова", s_ww_sens_opts, 0, []() { return sel_idx(B.ww_sens); }, [](int32_t v) { sel_set(B.ww_sens, v); }),
    iNote([]() -> const char * { return "вища — відгукується легше, але й частіше випадково"; }, 20),
    iNav("Чутливість мікрофона", IC_SPEAKER, C_PINK, []() { return sel_text(B.mic_gain); },
         []() { choose("Чутливість мікрофона", B.mic_gain); }),
    iSwitch("Чути мене, коли говорить", IC_MIC, C_PINK, []() { return sw_get(B.aec); }, [](int32_t v) { sw_set(B.aec, v); }),
    iSwitch("«Стоп» без слова", IC_HAND, C_ORANGE, []() { return sw_get(B.stop_word); }, [](int32_t v) { sw_set(B.stop_word, v); }),
    // 16.11 (Т159): сигнали помічника — почав слухати (висхідний), перестав (низхідний)
    iSwitch("Сигнали помічника", IC_BELL, C_BLUE, []() { return sw_get(B.va_chime); }, [](int32_t v) { sw_set(B.va_chime, v); }),
    iNote([]() -> const char * { return "панель вирізає свій голос із мікрофона: посеред\nоголошення чути «Окей Набу» і просто «стоп»"; }, 34),
    iSection("Сповіщення"),
    iSwitch("Озвучувати сповіщення", IC_SPEAKER, C_TEAL,
            []() { return (int32_t) (B.notify_voice != nullptr && B.notify_voice->state ? 1 : 0); },
            [](int32_t v) { if (B.notify_voice_set) B.notify_voice_set(v != 0); }),
    // Т136 (15.11): сповіщення HA ще й вікном-таблицею («Назва — значення»), вимикач — у HA (notify_panel_window)
    iSwitch("Показувати вікном", IC_LIST, C_TEAL,
            []() { return (int32_t) (B.notify_window != nullptr && B.notify_window->state ? 1 : 0); },
            [](int32_t v) { if (B.notify_window_set) B.notify_window_set(v != 0); }),
    // 15.11: скільки тримати вікно, коли голос замовк (власник: «после завершения голоса 4 секунды и закрывается»)
    iNav("Вікно після голосу", IC_CLOCK, C_TEAL, []() { return sel_text(B.msg_after); },
         []() { choose("Вікно після голосу", B.msg_after); }),
    iNote([]() -> const char * { return "голосом і вікном-таблицею — у години озвучки\nз HA (сторінка «Сповіщення»)"; }, 34),
    iSwitch("Повтор обірваного сповіщення", IC_REFRESH, C_TEAL, []() { return sw_get(B.ann_retry); }, [](int32_t v) { sw_set(B.ann_retry, v); }),
    iSwitch("Озвучувати помилки", IC_BELL, C_ORANGE, []() { return sw_get(B.say_errors); }, [](int32_t v) { sw_set(B.say_errors, v); }),
    // 18.11 (Т170, крок 4, власник: «голос офлайн»): панель говорить сама фразами з карти, коли HA чи мережа лежать
    iSection("Без Home Assistant"),
    iSwitch("Голос без HA", IC_SPEAKER, C_GREEN, []() { return sw_get(B.voice_off); }, [](int32_t v) { sw_set(B.voice_off, v); }),
    iInfo("Фрази", []() -> const char * { return B.voice_off_info ? B.voice_off_info() : "—"; }),
    iButton("Сказати стан", IC_PLAY, []() { if (B.voice_off_say) B.voice_off_say(); }),
    iNote([]() -> const char * { return "немає HA 2 хв, світло зникло / з'явилось (за BMS),\nзаряд нижче 30, 20, 10 % — у години озвучки"; }, 34),
};
static ListPage s_voice("Голос", s_voice_items, sizeof s_voice_items / sizeof s_voice_items[0]);

// --- Радіо (Т105). 14.11, власник: «меню радио сделать как в проекте радио — со списком станций и меню воспроизведения».
// Дві сторінки за зразком ПОТУЖНОГО РАДІО (src/m2/m2player.cpp — картка «зараз грає», пульт, гучність; src/m2/m2stations.cpp —
// список: квадрат із двома літерами назви, назва, «номер · адреса», вибрана підсвічена, поки грає — живі риски). Розміри й
// порядок малювання — звідти; дані — з панелі (m2menu::B): стан і назва станції, список із HA, рівні звуку за смугами.
static const uint16_t R_PAL[8] = {0x3A8D, 0x5A4B, 0x2C6A, 0x6A28, 0x2B0F, 0x7A6C, 0x4B09, 0x31CC};
static uint32_t r_hash(const char *s) {
  uint32_t h = 2166136261u;
  for (; s != nullptr && *s; s++) h = (h ^ (uint8_t) *s) * 16777619u;
  return h;
}
/* дві перші літери назви (UTF-8), без пробілів і лапок */
static void r_initials(const char *name, char *ini) {
  uint8_t k = 0, chars = 0;
  const char *s = name != nullptr ? name : "";
  while (*s && chars < 2 && k < 6) {
    const uint8_t b = (uint8_t) *s;
    const uint8_t len = b < 0x80 ? 1 : (b & 0xE0) == 0xC0 ? 2 : (b & 0xF0) == 0xE0 ? 3 : 1;
    if (b == ' ' || b == '"' || b == '\'' || b == '*') {
      s++;
      continue;
    }
    for (uint8_t j = 0; j < len && s[j]; j++) ini[k++] = s[j];
    s += len;
    chars++;
  }
  ini[k] = 0;
}
static int r_count() { return B.radio_count ? B.radio_count() : 0; }
static int r_cur() { return B.radio_index ? B.radio_index() : -1; }
static int r_st() { return B.radio_st ? B.radio_st() : 0; }
static bool r_on() { return B.radio_get && B.radio_get(); }
static void radio_step(int d) {
  const int n = r_count();
  if (n <= 0) {
    M.toast("Список станцій ще не прийшов із HA");
    return;
  }
  int i = r_cur();
  i = i < 0 ? 0 : (i + d + n) % n;
  if (B.radio_pick) B.radio_pick(i);
}

class StationsPage : public Page {
 public:
  const char *title() override { return "Радіостанції"; }
  void enter() override {
    /* одразу до вибраної: другим рядком, рівно по сітці рядків (як у радіо) */
    const int cur = r_cur();
    int16_t s = cur > 0 ? (int16_t) ((cur - 1) * RH) : 0;
    const int16_t mx = height() - CH;
    if (s > mx) s = mx;
    if (s < 0) s = 0;
    scroll = s;
    sig_ = 0;
  }
  int16_t snapStep() override { return RH; }
  int16_t height() override {
    const int n = r_count();
    const int16_t h = (int16_t) (TOP + n * RH + 10);
    return n > 0 && h > CH ? h : CH;
  }
  void tick(uint32_t now) override {
    if (now - sig_t_ >= 300) {
      sig_t_ = now;
      const uint32_t s = (uint32_t) (r_cur() + 2) * 131u + (uint32_t) r_st() * 7u + (uint32_t) r_count() * 1009u;
      if (s != sig_) {
        sig_ = s;
        M.inval(Rect(0, scroll, SW, CH));
      }
    }
    /* риски навпроти тієї, що грає, — рівень звуку за смугами (низькі, середні, високі) */
    const int cur = r_cur();
    if (cur >= 0 && r_st() == 2 && now - bar_t_ >= 60) {
      bar_t_ = now;
      float sp[5] = {0, 0, 0, 0, 0};
      if (B.radio_bars) B.radio_bars(sp);
      const float m[3] = {std::max(sp[0], sp[1]), sp[2], std::max(sp[3], sp[4])};
      bool ch = false;
      for (uint8_t k = 0; k < 3; k++) {
        if (fabsf(m[k] - bars_[k]) > 0.03f) {
          bars_[k] = m[k];
          ch = true;
        }
      }
      if (ch) M.invalQuiet(Rect(MX + CWID - 34, TOP + cur * RH, 30, RH));
    }
  }
  void draw(Gfx &g) override {
    const int n = r_count();
    if (n <= 0) {
      g.box(MX, 24, CWID, 130, R_CARD, C_SURF);
      icon(g, IC_RADIO, SW / 2, 60, C_ACC, C_SURF);
      g.text(SW / 2, 100, "список станцій порожній", F_ROW, C_TXT, AL_C, CWID - 20);
      g.text(SW / 2, 124, "його надсилає Home Assistant (сторінка «Радіо»)", F_SM, C_TXT2, AL_C, CWID - 20);
      return;
    }
    const int16_t sc = scroll;
    const int cur = r_cur();
    const bool playing = r_st() == 2;
    int first = (sc - TOP) / RH - 1;
    if (first < 0) first = 0;
    for (int i = first; i < n && i < first + CH / RH + 3; i++) {
      const int16_t y = (int16_t) (TOP + i * RH);
      if (!g.visible(MX, y, CWID, RH)) continue;
      const bool on = i == cur;
      drawCard(g, MX, y, CWID, RH, i == 0, i == n - 1, on ? Gfx::blend(C_SURF, C_ACC, 30) : C_SURF);
      if (on) g.box(MX + 8, y + (RH - BS) / 2 - 2, BS + 4, BS + 4, 10, C_ACC);
      if (i && !on && i - 1 != cur) g.fill(MX + 56, y, CWID - 56, 1, C_LINE);
      const int16_t bx = MX + 10, by = (int16_t) (y + (RH - BS) / 2);
      const char *name = B.radio_item ? B.radio_item(i) : "";
      g.box(bx, by, BS, BS, 8, R_PAL[r_hash(name) & 7]);
      char ini[8];
      r_initials(name, ini);
      g.text(bx + BS / 2, by + 22, ini, F_ROWB, 0xFFFF, AL_C);
      int16_t right = MX + CWID - 10;
      if (on && playing) right -= 28;
      const int16_t tx = MX + 56, tw = right - tx - 4;
      g.text(tx, y + 21, name, on ? F_ROWB : F_ROW, on ? C_ACC : C_TXT, AL_L, tw);
      char sub[64];
      const char *host = B.radio_sub ? B.radio_sub(i) : "";
      if (host != nullptr && host[0]) snprintf(sub, sizeof sub, "%d · %s", i + 1, host);
      else snprintf(sub, sizeof sub, "%d", i + 1);
      g.text(tx, y + 38, sub, F_SM, C_TXT2, AL_L, tw);
      if (on && playing) {
        const int16_t rr = MX + CWID - 10;
        for (uint8_t k = 0; k < 3; k++) {
          const float h = 4 + bars_[k] * 18;
          const float xx = rr - 18 + k * 7;
          g.line(xx, y + 33, xx, y + 33 - h, 3.2f, C_ACC);
        }
      }
    }
    /* повзунок прокрутки */
    const int16_t H = height();
    if (H > CH) {
      const int16_t s = sc < 0 ? 0 : (sc > H - CH ? H - CH : sc);
      int16_t th = (int16_t) ((int32_t) CH * CH / H);
      if (th < 28) th = 28;
      const int16_t ty = s + (int16_t) ((int32_t) (CH - th) * s / (H - CH));
      g.box(SW - 6, ty + 3, 3, th - 6, 2, C_TXT3);
    }
  }
  int16_t hit(int16_t x, int16_t y, Rect &r, uint8_t &radius) override {
    const int n = r_count();
    const int16_t i = (y - TOP) / RH;
    if (n <= 0 || y < TOP || i < 0 || i >= n) return -1;
    r = Rect(MX, TOP + i * RH, CWID, RH);
    radius = (i == 0 || i == n - 1) ? R_CARD : 0;
    return i;
  }
  void tap(int16_t id, int16_t x, int16_t y) override {
    if (id < 0 || id >= r_count()) return;
    /* та, що вже грає, — просто назад на «зараз грає» */
    if (!(id == r_cur() && r_st() == 2) && B.radio_pick) B.radio_pick(id);
    M.pop();
  }
  bool hold(int16_t id) override {
    /* довгий дотик — повна назва (у рядку вона могла не вміститися) */
    if (id < 0 || id >= r_count() || !B.radio_item) return false;
    M.toast(B.radio_item(id));
    return true;
  }

 protected:
  static const int16_t RH = 48, TOP = 4, BS = 34;
  uint32_t sig_{0}, sig_t_{0}, bar_t_{0};
  float bars_[3]{0, 0, 0};
};
static StationsPage s_stations;

/* 18.11 (Т170, крок 5, власник: «дальше медиатека»): «Медіатека» — теки й файли карти. Корінь — теки для слухання
   (Музика, Аудіокниги, свої; службових panel і Фото не видно), у теці — теки й файли MP3/FLAC/WAV/Opus за назвою (числа —
   числами). Дотик по теці — у неї, «назад» угорі — на рівень вище (з кореня — на «Радіо»); по файлу — грати цю теку з нього
   тим самим плеєром, що й радіо, і назад на «Радіо». У теці з закладкою (аудіокнига) першим рядком — «Продовжити …».
   Довгий дотик — повна назва. Перелік читає задача карти — тут лише готовий (номер media_seq). */
class FilesPage : public Page {
 public:
  const char *title() override {
    std::lock_guard<std::mutex> lk(mx_);
    const size_t p = dir_.rfind('/');
    snprintf(title_, sizeof title_, "%s", dir_.empty() ? "Медіатека" : (p == std::string::npos ? dir_.c_str() : dir_.c_str() + p + 1));
    return title_;
  }
  void enter() override {
    scroll = 0;
    request_();
  }
  void back() override {   // «назад» угорі — на рівень вище; з кореня — як звичайно (на «Радіо»)
    bool up = false;
    {
      std::lock_guard<std::mutex> lk(mx_);
      if (!dir_.empty()) {
        const size_t p = dir_.rfind('/');
        dir_ = (p == 0 || p == std::string::npos) ? std::string() : dir_.substr(0, p);
        scroll = 0;
        up = true;
      }
    }
    if (!up) {
      Page::back();
      return;
    }
    request_();
    M.invalAll();
  }
  int16_t snapStep() override { return RH; }
  int16_t height() override {
    const int16_t h = (int16_t) (TOP + rows_ * RH + 10);
    return rows_ > 0 && h > CH ? h : CH;
  }
  void tick(uint32_t now) override {
    if (now - t_ < 200) return;
    t_ = now;
    const uint32_t s = B.media_seq ? B.media_seq() : 0;
    const int st = B.media_state ? B.media_state() : 0;
    if (s == seen_ && st == st_) return;
    seen_ = s;
    st_ = st;
    // теки вже немає (стерли з комп'ютера) — на рівень вище, аж до кореня (а не «теки немає» назавжди)
    if (st == 3) {
      bool up = false;
      {
        std::lock_guard<std::mutex> lk(mx_);
        if (!dir_.empty()) {
          const size_t p = dir_.rfind('/');
          dir_ = (p == 0 || p == std::string::npos) ? std::string() : dir_.substr(0, p);
          up = true;
        }
      }
      if (up) {
        seen_ = 0xFFFFFFFFu;
        st_ = 1;
        if (B.media_ls) {
          std::string d;
          {
            std::lock_guard<std::mutex> lk(mx_);
            d = dir_;
          }
          B.media_ls(d.c_str());
        }
        M.invalAll();
        return;
      }
    }
    // закладка цієї теки — «Продовжити …» першим рядком
    std::string d;
    {
      std::lock_guard<std::mutex> lk(mx_);
      d = dir_;
    }
    has_mark_ = st == 2 && B.media_mark && B.media_mark(d.c_str(), mark_, sizeof mark_);
    n_ = (st == 2 && B.media_count) ? B.media_count() : 0;
    rows_ = n_ + (has_mark_ ? 1 : 0);
    M.inval(Rect(0, scroll, SW, CH));
  }
  void draw(Gfx &g) override {
    if (rows_ <= 0) {
      g.box(MX, 24, CWID, 130, R_CARD, C_SURF);
      icon(g, IC_FOLDER, SW / 2, 60, C_ACC, C_SURF);
      bool root;
      {
        std::lock_guard<std::mutex> lk(mx_);
        root = dir_.empty();
      }
      const char *a = st_ == 1 || st_ == 0 ? "читаю карту…" : (st_ == 3 ? "карти чи теки немає" : (root ? "на карті ще нічого слухати" : "тут порожньо"));
      const char *b = st_ == 2 && root ? "закиньте MP3 з комп'ютера в теки Музика чи Аудіокниги" : "";
      g.text(SW / 2, 100, a, F_ROW, C_TXT, AL_C, CWID - 20);
      if (b[0]) g.text(SW / 2, 124, b, F_SM, C_TXT2, AL_C, CWID - 20);
      return;
    }
    const int16_t sc = scroll;
    int first = (sc - TOP) / RH - 1;
    if (first < 0) first = 0;
    for (int i = first; i < rows_ && i < first + CH / RH + 3; i++) {
      const int16_t y = (int16_t) (TOP + i * RH);
      if (!g.visible(MX, y, CWID, RH)) continue;
      const bool mark = has_mark_ && i == 0;
      drawCard(g, MX, y, CWID, RH, i == 0, i == rows_ - 1, mark ? Gfx::blend(C_SURF, C_ACC, 30) : C_SURF);
      if (i && !(has_mark_ && i == 1)) g.fill(MX + 56, y, CWID - 56, 1, C_LINE);
      const int16_t bx = MX + 10, by = (int16_t) (y + (RH - 34) / 2), tx = MX + 56, tw = MX + CWID - 10 - tx;
      if (mark) {
        g.box(bx, by, 34, 34, 8, C_ACC);
        icon(g, IC_PLAY, bx + 17, by + 17, C_ACCTXT, C_ACC);
        g.text(tx, y + 21, "Продовжити", F_ROWB, C_ACC, AL_L, tw);
        g.text(tx, y + 38, mark_, F_SM, C_TXT2, AL_L, tw);
        continue;
      }
      char name[200];
      bool dir = false;
      uint32_t size = 0;
      if (!B.media_item || !B.media_item(i - (has_mark_ ? 1 : 0), name, sizeof name, &dir, &size)) continue;
      g.box(bx, by, 34, 34, 8, dir ? Gfx::blend(C_SURF, C_ACC, 70) : C_SURF2);
      icon(g, dir ? IC_FOLDER : IC_NOTE, bx + 17, by + 17, dir ? C_ACCTXT : C_TXT, dir ? Gfx::blend(C_SURF, C_ACC, 70) : C_SURF2);
      if (!dir) {   // без розширення
        char *dot = strrchr(name, '.');
        if (dot != nullptr && dot != name) *dot = 0;
      }
      g.text(tx, y + 21, name, F_ROW, C_TXT, AL_L, tw);
      char sub[32];
      if (dir) snprintf(sub, sizeof sub, "тека");
      else snprintf(sub, sizeof sub, "%.1f МБ", size / 1048576.0f);
      for (char *q = sub; *q; q++)
        if (*q == '.') *q = ',';
      g.text(tx, y + 38, sub, F_SM, C_TXT2, AL_L, tw);
    }
    /* повзунок прокрутки */
    const int16_t H = height();
    if (H > CH) {
      const int16_t s = sc < 0 ? 0 : (sc > H - CH ? H - CH : sc);
      int16_t th = (int16_t) ((int32_t) CH * CH / H);
      if (th < 28) th = 28;
      const int16_t ty = s + (int16_t) ((int32_t) (CH - th) * s / (H - CH));
      g.box(SW - 6, ty + 3, 3, th - 6, 2, C_TXT3);
    }
  }
  int16_t hit(int16_t x, int16_t y, Rect &r, uint8_t &radius) override {
    const int16_t i = (y - TOP) / RH;
    if (rows_ <= 0 || y < TOP || i < 0 || i >= rows_) return -1;
    r = Rect(MX, TOP + i * RH, CWID, RH);
    radius = (i == 0 || i == rows_ - 1) ? R_CARD : 0;
    return i;
  }
  void tap(int16_t id, int16_t x, int16_t y) override {
    if (id < 0 || id >= rows_) return;
    std::string d;
    {
      std::lock_guard<std::mutex> lk(mx_);
      d = dir_;
    }
    if (has_mark_ && id == 0) {
      if (B.media_resume) B.media_resume(d.c_str());
      M.pop();
      return;
    }
    char name[200];
    bool dir = false;
    uint32_t size = 0;
    if (!B.media_item || !B.media_item(id - (has_mark_ ? 1 : 0), name, sizeof name, &dir, &size)) return;
    if (dir) {
      {
        std::lock_guard<std::mutex> lk(mx_);
        dir_ = d + "/" + name;
        scroll = 0;
      }
      request_();
      M.invalAll();
      return;
    }
    if (B.media_play) B.media_play(d.c_str(), name);
    M.pop();
  }
  bool hold(int16_t id) override {
    if (has_mark_ && id == 0) {
      M.toast(mark_);
      return true;
    }
    static char name[200];
    bool dir = false;
    uint32_t size = 0;
    if (!B.media_item || !B.media_item(id - (has_mark_ ? 1 : 0), name, sizeof name, &dir, &size)) return false;
    M.toast(name);
    return true;
  }

 protected:
  void request_() {
    std::string d;
    {
      std::lock_guard<std::mutex> lk(mx_);
      d = dir_;
    }
    rows_ = 0;
    n_ = 0;
    has_mark_ = false;
    seen_ = 0xFFFFFFFFu;
    st_ = 1;
    if (B.media_ls) B.media_ls(d.c_str());
  }
  static const int16_t RH = 48, TOP = 4;
  std::mutex mx_;
  std::string dir_;          // від кореня карти: "" — корінь медіатеки, «/Аудіокниги/Книга»
  char title_[64]{};
  char mark_[96]{};
  volatile int rows_{0}, n_{0}, st_{0};
  volatile bool has_mark_{false};
  uint32_t seen_{0xFFFFFFFFu}, t_{0};
};
static FilesPage s_files;

/* «Зараз грає»: картка станції, пульт (попередня — грати/стоп — наступна), гучність радіо, перехід до списку */
class RadioPage : public Page {
 public:
  const char *title() override { return "Радіо"; }
  bool scrollable() override { return false; }
  void enter() override { sig_ = 0; }
  void tick(uint32_t now) override {
    if (now - sig_t_ >= 250) {
      sig_t_ = now;
      uint32_t s = (uint32_t) r_st() * 3u + (r_on() ? 1u : 0u) + (uint32_t) num_get(B.radio_vol) * 16u;
      s = s * 31u + r_hash(B.radio_name ? B.radio_name() : "");
      s = s * 31u + r_hash(B.radio_fmt ? B.radio_fmt() : "");
      s = s * 31u + (uint32_t) r_count();
      if (B.media_now && B.media_now()) s = s * 31u + r_hash(B.media_info ? B.media_info() : "");   // хід файлу (%)
      if (s != sig_) {
        sig_ = s;
        M.inval(Rect(0, 0, SW, CH));
      }
    }
    if (r_st() == 2 && now - bar_t_ >= 60) {
      bar_t_ = now;
      float sp[5] = {0, 0, 0, 0, 0};
      if (B.radio_bars) B.radio_bars(sp);
      bool ch = false;
      for (uint8_t k = 0; k < 5; k++) {
        if (fabsf(sp[k] - bars_[k]) > 0.03f) {
          bars_[k] = sp[k];
          ch = true;
        }
      }
      if (ch) M.invalQuiet(Rect(MX + CWID - 44, CARD_Y, 44, CARD_H));
    }
    if (drag_ && now > drag_hold_) {
      drag_ = false;
      M.inval(Rect(0, VOL_Y, SW, VOL_H));
    }
  }
  void draw(Gfx &g) override {
    const int st = r_st();
    const bool on = r_on(), playing = st == 2;
    const char *name = B.radio_name ? B.radio_name() : "";
    /* --- картка */
    if (g.visible(MX, CARD_Y, CWID, CARD_H)) {
      g.box(MX, CARD_Y, CWID, CARD_H, 16, C_SURF);
      const bool has = name != nullptr && name[0];
      g.box(MX + 8, CARD_Y + 8, LOGO, LOGO, 12, has ? R_PAL[r_hash(name) & 7] : C_SURF2);
      if (has) {
        char ini[8];
        r_initials(name, ini);
        g.text(MX + 8 + LOGO / 2, CARD_Y + 8 + LOGO / 2 + 8, ini, F_MID, 0xFFFF, AL_C);
      } else {
        icon(g, IC_RADIO, MX + 8 + LOGO / 2, CARD_Y + 8 + LOGO / 2, C_TXT2, C_SURF2);
      }
      const int16_t tx = MX + 76, w = MX + CWID - 44 - tx;
      g.text(tx, CARD_Y + 26, has ? name : "станцію не вибрано", F_ROWB, C_TXT, AL_L, w);
      static const char *const ST[] = {"вимкнено", "підключаюсь…", "грає", "чекає — панель говорить", "повторюю спробу…", "станція не відповідає"};
      g.text(tx, CARD_Y + 44, ST[st < 0 || st > 5 ? 0 : st], F_ROW, st == 5 || st == 4 ? C_ORANGE : C_TXT2, AL_L, w);
      // 18.11 (медіатека): файл із карти — замість формату «3 з 12 · 42 %» (і коли на паузі)
      const bool media = B.media_now && B.media_now();
      const char *fmt = media ? (B.media_info ? B.media_info() : "") : (B.radio_fmt ? B.radio_fmt() : "");
      if ((playing || media) && fmt != nullptr && fmt[0]) {
        int16_t bw = Gfx::textW(fmt, F_SM) + 16;
        if (bw > w) bw = w;
        g.box(tx, CARD_Y + 51, bw, 16, 8, C_SURF2);
        g.text(tx + 8, CARD_Y + 63, fmt, F_SM, C_TXT2, AL_L, bw - 12);
      }
      /* праворуч: грає — живі риски; стоїть — кнопка «грати» */
      const float cx = MX + CWID - 24, cy = CARD_Y + CARD_H / 2;
      if (playing) {
        for (uint8_t k = 0; k < 5; k++) {
          const float h = 4 + bars_[k] * 18;
          g.line(cx - 10 + k * 5, cy + 10, cx - 10 + k * 5, cy + 10 - h, 3, C_ACC);
        }
      } else if (!on) {
        g.circle(cx, cy, 16, C_ACC);
        icon(g, IC_PLAY, (int16_t) cx + 1, (int16_t) cy, C_ACCTXT, C_ACC);
      }
    }
    /* --- пульт: попередня, грати/стоп, наступна */
    if (g.visible(0, REM_Y, SW, REM_H)) {
      const float cy = REM_Y + REM_H / 2;
      g.circle(PX, cy, 16, C_SURF);
      g.line(PX - 7, cy - 7, PX - 7, cy + 7, 2.4f, C_TXT);
      {
        const float xy[6] = {PX + 7.0f, cy - 7, PX + 7.0f, cy + 7, PX - 4.0f, cy};
        g.poly(xy, 3, C_TXT);
      }
      g.circle(NX, cy, 16, C_SURF);
      g.line(NX + 7, cy - 7, NX + 7, cy + 7, 2.4f, C_TXT);
      {
        const float xy[6] = {NX - 7.0f, cy - 7, NX - 7.0f, cy + 7, NX + 4.0f, cy};
        g.poly(xy, 3, C_TXT);
      }
      g.circle(SW / 2, cy, 20, C_ACC);
      if (on) {
        g.box(SW / 2 - 7, (int16_t) cy - 7, 14, 14, 3, C_ACCTXT);
      } else {
        const float xy[6] = {SW / 2 - 5.0f, cy - 9, SW / 2 - 5.0f, cy + 9, SW / 2 + 9.0f, cy};
        g.poly(xy, 3, C_ACCTXT);
      }
    }
    /* --- гучність радіо */
    if (g.visible(0, VOL_Y, SW, VOL_H)) {
      const int v = drag_ ? drag_v_ : (int) num_get(B.radio_vol);
      const int16_t cy = VOL_Y + VOL_H / 2;
      icon(g, IC_SPEAKER, 22, cy, C_TXT2, C_PAGEBG);
      drawSlider(g, VX, cy, VW, (v - 5) / 95.0f);
      char b[8];
      snprintf(b, sizeof b, "%d%%", v);
      g.text(SW - 14, cy + 4, b, F_SMB, C_TXT, AL_R);
    }
    /* --- до списку станцій і (18.11) до медіатеки на карті — дві половини */
    if (g.visible(MX, LST_Y, CWID, LST_H)) {
      const int16_t hw = (CWID - 6) / 2;
      drawCard(g, MX, LST_Y, hw, LST_H, true, true);
      icon(g, IC_LIST, MX + 20, LST_Y + LST_H / 2, C_ACC, C_SURF);
      g.text(MX + 38, LST_Y + 23, "Станції", F_ROW, C_TXT, AL_L, hw - 60);
      char b[16];
      snprintf(b, sizeof b, "%d", r_count());
      g.text(MX + hw - 22, LST_Y + 23, b, F_ROW, C_TXT2, AL_R);
      icon(g, IC_CHEV, MX + hw - 11, LST_Y + LST_H / 2, C_TXT3, C_SURF);
      const int16_t x2 = MX + hw + 6;
      drawCard(g, x2, LST_Y, hw, LST_H, true, true);
      icon(g, IC_FOLDER, x2 + 20, LST_Y + LST_H / 2, C_ACC, C_SURF);
      g.text(x2 + 38, LST_Y + 23, "Медіатека", F_ROW, C_TXT, AL_L, hw - 52);
      icon(g, IC_CHEV, x2 + hw - 11, LST_Y + LST_H / 2, C_TXT3, C_SURF);
    }
  }
  int16_t hit(int16_t x, int16_t y, Rect &r, uint8_t &radius) override {
    if (y >= CARD_Y && y < CARD_Y + CARD_H && x >= MX && x < MX + CWID) {
      r = Rect(MX, CARD_Y, CWID, CARD_H);
      radius = 16;
      return 1;
    }
    if (y >= REM_Y - 2 && y < REM_Y + REM_H + 2) {
      const int16_t cy = REM_Y + REM_H / 2;
      if (abs(x - PX) <= 30) { r = Rect(PX - 18, cy - 18, 36, 36); radius = 18; return 2; }
      if (abs(x - SW / 2) <= 34) { r = Rect(SW / 2 - 22, cy - 22, 44, 44); radius = 22; return 3; }
      if (abs(x - NX) <= 30) { r = Rect(NX - 18, cy - 18, 36, 36); radius = 18; return 4; }
      return -1;
    }
    if (y >= VOL_Y && y < VOL_Y + VOL_H && x >= VX - 14) {
      r = Rect(VX - 10, VOL_Y, VW + 20, VOL_H);
      radius = 8;
      return 5;
    }
    if (y >= LST_Y && y < LST_Y + LST_H && x >= MX && x < MX + CWID) {   // ліва половина — станції, права — медіатека
      const int16_t hw = (CWID - 6) / 2;
      const bool right = x >= MX + hw + 3;
      r = Rect(right ? MX + hw + 6 : MX, LST_Y, hw, LST_H);
      radius = R_CARD;
      return right ? 7 : 6;
    }
    return -1;
  }
  uint8_t grab(int16_t id) override { return id == 5 ? 1 : 0; }
  void drag(int16_t id, int16_t x, int16_t y, bool end) override {
    if (id != 5) return;
    float f = (x - VX - 9 - 6) / (float) (VW - 18 - 12);
    if (f < 0) f = 0;
    if (f > 1) f = 1;
    const int v = 5 + (int) lroundf(f * 95);
    drag_ = true;
    drag_v_ = v;
    drag_hold_ = millis() + (end ? 600 : 100000);
    M.inval(Rect(0, VOL_Y, SW, VOL_H));
    M.postValue(5, v, end);
  }
  void value(int16_t id, int32_t v) override {
    if (id == 5) num_set(B.radio_vol, v);
  }
  void tap(int16_t id, int16_t x, int16_t y) override {
    switch (id) {
      case 1:   /* картка: вимкнене — грати; увімкнене — до списку станцій (файл із карти — до медіатеки) */
        if (!r_on()) { if (B.radio_set) B.radio_set(true); }
        else M.push((B.media_now && B.media_now()) ? (Page *) &s_files : (Page *) &s_stations);
        break;
      // 18.11 (медіатека): грає файл із карти — «‹ ›» гортають файли теки, не станції
      case 2: if (B.media_now && B.media_now() && B.media_step) B.media_step(-1); else radio_step(-1); break;
      case 3: if (B.radio_set) B.radio_set(!r_on()); break;
      case 4: if (B.media_now && B.media_now() && B.media_step) B.media_step(1); else radio_step(1); break;
      case 5: {   /* дотик по доріжці — гучність у цю точку */
        float f = (x - VX - 9 - 6) / (float) (VW - 18 - 12);
        if (f < 0) f = 0;
        if (f > 1) f = 1;
        num_set(B.radio_vol, 5 + (int) lroundf(f * 95));
        break;
      }
      case 6: M.push(&s_stations); break;
      case 7: M.push(&s_files); break;   // 18.11: медіатека на карті
      default: break;
    }
  }

 protected:
  static const int16_t CARD_Y = 4, CARD_H = 74, LOGO = 58;
  static const int16_t REM_Y = 84, REM_H = 44, PX = 64, NX = SW - 64;
  static const int16_t VOL_Y = 132, VOL_H = 30, VX = 40, VW = SW - 40 - 56;
  static const int16_t LST_Y = 164, LST_H = 34;
  uint32_t sig_{0}, sig_t_{0}, bar_t_{0}, drag_hold_{0};
  float bars_[5]{0, 0, 0, 0, 0};
  bool drag_{false};
  int drag_v_{0};
};
static RadioPage s_radio;
m2::Page *radio_page() { return &s_radio; }

// --- Сенсор
static Item s_sensor_items[] = {
    iButton("Калібрування сенсора", IC_HAND,
            []() {
              after_close([]() { if (B.calibrate) B.calibrate(); });
              M.closeNow();
            }),
    iButton("Скинути калібрування", IC_REFRESH,
            []() {
              if (B.calib_reset) B.calib_reset();
              M.toast("Калібрування скинуто");
            }),
    iNote([]() -> const char * { return "чотири хрестики біля країв — торкнутися центру кожного"; }, 20),
};
static ListPage s_sensor("Сенсор", s_sensor_items, sizeof s_sensor_items / sizeof s_sensor_items[0]);

// --- Пристрій
static Item s_dev_items[] = {
    iNav("Про пристрій", IC_INFO, C_GREY, nullptr, []() { M.push(&s_about); }),
    iButton("Перезавантажити панель", IC_RESTART, []() { M.push(&s_reboot); }, C_RED),
};
static ListPage s_dev("Пристрій", s_dev_items, sizeof s_dev_items / sizeof s_dev_items[0]);

// --- Карта пам'яті (17.11, Т171, власник: «для подготовки карты памяти для своего формата и создания нужных системных
// папок, в меню настроек должен быть пункт с картой памяти: который будет выполнять форматирование и настройку»).
// Підготовка — лише за підтвердженням: меню закривається, хід — на весь екран (pui::job_screen, sd.yaml)
static const char *sd_t(int k) { return B.sd_info ? B.sd_info(k) : "—"; }
static bool sd_can() { return B.sd_present && B.sd_present(); }
static Item s_sd_fmt_items[] = {
    iNote([]() -> const char * { return sd_t(5); }, 40),
    iGap(6),
    iButton("Стерти й підготувати", IC_TRASH,
            []() {
              after_close([]() { if (B.sd_format) B.sd_format(); });
              M.closeNow();
            },
            C_RED),
    iGap(10),
    iButton("Скасувати", IC_NONE, []() { M.pop(); }),
};
static ListPage s_sd_fmt("Підготовка карти", s_sd_fmt_items, sizeof s_sd_fmt_items / sizeof s_sd_fmt_items[0]);
static Item s_sd_items[] = {
    iInfo("Стан", []() { return sd_t(1); }),
    iInfo("Обсяг", []() { return sd_t(2); }),
    iInfo("Вільно", []() { return sd_t(3); }),
    iInfo("Запис / читання", []() { return sd_t(4); }),
    // «само» — з вимикачем: вікно-питання, коли вставили карту не FAT чи без тек панелі
    iSwitch("Пропонувати підготовку", IC_BELL, C_TEAL, []() { return sw_get(B.sd_ask); }, [](int32_t v) { sw_set(B.sd_ask, v); }),
    // 18.11 (Т170, крок 2): чорна скринька — світло, мережа, BMS, події по днях у panel/logs (CSV)
    iSwitch("Чорна скринька", IC_LIST, C_VIOLET, []() { return sw_get(B.sd_bb); }, [](int32_t v) { sw_set(B.sd_bb, v); }),
    iInfo("Записи", []() { return sd_t(6); }),
    // 18.11 (Т170, крок 3): графіки з цих записів — тиждень і місяць (та сама сторінка, що «Графіки ›» на «Споживанні»)
    iButton("Графіки", IC_CHART, []() {
              after_close([]() { if (B.sd_graphs) B.sd_graphs(); });
              M.closeNow();
            }, C_TEAL),
    // 18.11 (Т170, крок 5): медіатека — аудіокниги й музика з карти (плеєр радіо: файл обрано — «Радіо» з пультом)
    iButton("Медіатека", IC_FOLDER, []() {
              M.push(radio_page());
              M.push(&s_files);
            }, C_TEAL),
    iGap(6),
    iButton("Підготувати карту", IC_CARD, []() { M.push(&s_sd_fmt); }, C_RED),
    iNote([]() -> const char * { return "FAT32, мітка PANEL HA і теки: Музика, Аудіокниги,\nФото та системна panel"; }, 40),
};
static ListPage s_sd("Карта пам'яті", s_sd_items, sizeof s_sd_items / sizeof s_sd_items[0]);

// --- корінь: розділи з поточним значенням
static char s_val[6][40];
static Item s_root_items[] = {
    iNav("Мережа", IC_WIFI, C_BLUE, t_wifi_short, []() { M.push(&s_net); }),
    iNav("Екран", IC_SUN, C_ORANGE,
         []() -> const char * {
           snprintf(s_val[0], sizeof s_val[0], "%d %%", (int) (B.bl_get ? B.bl_get() : 0));
           return s_val[0];
         },
         []() { M.push(&s_screen); }),
    iNav("Світлодіод", IC_LED, C_GREEN, []() -> const char * { return sw_get(B.led) ? "увімкнено" : "вимкнено"; },
         []() { M.push(&s_led); }),
    iNav("Звук", IC_SPEAKER, C_PINK,
         []() -> const char * {
           snprintf(s_val[1], sizeof s_val[1], "%d %%", (int) (B.vol_get ? B.vol_get() : 0));
           return s_val[1];
         },
         []() { M.push(&s_sound); }),
    iNav("Голос", IC_MIC, C_BLUE, []() { return sel_text(B.assistant); }, []() { M.push(&s_voice); }),
    iNav("Карта пам'яті", IC_CARD, C_TEAL, []() { return sd_t(0); }, []() { M.push(&s_sd); }),   // Т171
    // «Радіо» тут було 13–14.11; власник 14.11: «выход на радио должен быть не через настройки (это вообще не логично)» —
    // вхід тепер окремим значком у нижньому рядку сторінок (pui: вкладка NAV_RADIO → m2menu::open_radio())
    iNav("Сенсор", IC_HAND, C_GREY, nullptr, []() { M.push(&s_sensor); }),
    iNav("Пристрій", IC_INFO, C_GREY, nullptr, []() { M.push(&s_dev); }),
    // 15.11: «Вимкнути панель» — глибокий сон до дотику (з підтвердженням)
    iButton("Вимкнути панель", IC_POWER, []() { M.push(&s_off); }, C_RED),
};
static ListPage s_root("Налаштування", s_root_items, sizeof s_root_items / sizeof s_root_items[0]);

static void fix_items(Item *items, size_t n) {
  for (size_t k = 0; k < n; k++) {
    Item &it = items[k];
    if (it.type == IT_SEG) {
      if (it.opts == s_night_from_opts) it.nopts = s_n_from;
      else if (it.opts == s_night_to_opts) it.nopts = s_n_to;
      else if (it.opts == s_night_lvl_opts) it.nopts = s_n_lvl;
      else if (it.opts == s_fc_opts) it.nopts = s_n_fc;
      else if (it.opts == s_led_night_opts) it.nopts = s_n_led_night;
      else if (it.opts == s_ww_sens_opts) it.nopts = s_n_ww_sens;
    }
    // ніч: години й яскравість — лише коли нічний режим увімкнено; яскравість світлодіода — коли він світить
    if (it.opts == s_night_from_opts || it.opts == s_night_to_opts || it.opts == s_night_lvl_opts)
      it.show = []() { return B.night != nullptr && B.night->state; };
    if (it.type == IT_SLIDER && it.lo == 5) it.show = []() { return B.led != nullptr && B.led->state; };
    // «Уночі» — лише коли є нічний режим (його години — «Екран» → «Ніч») і світлодіод увімкнено
    if (it.opts == s_led_night_opts || (it.type == IT_NOTE && it.text == led_night_note))
      it.show = []() { return B.night != nullptr && B.night->state && B.led != nullptr && B.led->state; };
  }
}

m2::Page *root_page() {
  // варіанти рядків-смуг — з самих сутностей (той самий підпис, що в HA)
  s_n_from = fill_opts(B.night_from, s_night_from_opts);
  s_n_to = fill_opts(B.night_to, s_night_to_opts);
  s_n_lvl = fill_opts(B.night_level, s_night_lvl_opts);
  s_n_fc = fill_opts(B.fc_mode, s_fc_opts);
  s_n_led_night = fill_opts(B.led_night, s_led_night_opts);
  s_n_ww_sens = fill_opts(B.ww_sens, s_ww_sens_opts);
  snprintf(s_home_note, sizeof s_home_note, "коли видно «%s»", B.home_ssid.c_str());
  fix_items(s_screen_items, sizeof s_screen_items / sizeof s_screen_items[0]);
  fix_items(s_led_items, sizeof s_led_items / sizeof s_led_items[0]);
  fix_items(s_voice_items, sizeof s_voice_items / sizeof s_voice_items[0]);
  // Т171: кнопки підготовки — лише коли карта вставлена (інакше в примітці: «Карти немає — вставте карту»)
  for (auto &it : s_sd_items)
    if (it.type == IT_BUTTON) it.show = sd_can;
  for (auto &it : s_sd_fmt_items)
    if (it.type == IT_BUTTON && it.color == C_RED) it.show = sd_can;
  return &s_root;
}

}  // namespace esphome::m2menu
