// «Wi-Fi» у меню панелі (07.11, разом із вирізанням LVGL): сторінки меню ПОТУЖНОГО РАДІО (src/m2/m2pages_net.cpp —
// WifiPage, ConnectPage, KbdPage) замість сторінок LVGL зі списком і клавіатурою. Пошук, підключення й «Домашня» — ті
// самі скрипти YAML (settings.yaml: wifi_scan_start, wifi_connect, wifi_home_go), стик — m2menu::B.wifi_*.
// Список мереж копіюється в головному циклі (Page::loop) у прості масиви — задача дисплея малює лише копію.
#include <cstring>
#include "esphome/components/network/util.h"
#include "esphome/components/wifi/wifi_component.h"
#include "m2menu.h"
#include "m2ui.h"

namespace esphome::m2menu {
using namespace m2;

// ---------------------------------------------------------------- копія стану (головний цикл → задача дисплея)
struct NetRow {
  char ssid[33];
  int8_t rssi;
  bool lock;
};
static NetRow s_rows[16];
static volatile uint8_t s_nrows = 0;
static volatile bool s_scanning = false, s_up = false;
static char s_cur[33], s_ip[48];
static char s_ssid[33], s_pass[65], s_kbd_title[64];

static void copy_str(char *dst, size_t cap, const std::string &s) {
  size_t n = s.size() < cap - 1 ? s.size() : cap - 1;
  while (n > 0 && n < s.size() && ((uint8_t) s[n] & 0xC0) == 0x80) n--;
  memcpy(dst, s.data(), n);
  dst[n] = 0;
}
static void refresh() {
  const int n0 = B.wifi_count ? B.wifi_count() : 0;
  const int n = n0 > 16 ? 16 : n0;
  for (int i = 0; i < n; i++) {
    std::string ss;
    int rs = -100;
    bool lock = true;
    if (B.wifi_net && B.wifi_net(i, ss, rs, lock)) {
      copy_str(s_rows[i].ssid, sizeof s_rows[i].ssid, ss);
      s_rows[i].rssi = (int8_t) (rs < -127 ? -127 : (rs > 0 ? 0 : rs));
      s_rows[i].lock = lock;
    }
  }
  s_nrows = (uint8_t) n;
  s_scanning = B.wifi_scanning && B.wifi_scanning();
  s_up = wifi::global_wifi_component != nullptr && wifi::global_wifi_component->is_connected();
  copy_str(s_cur, sizeof s_cur, s_up && B.wifi_ssid ? B.wifi_ssid->state : std::string());
  s_ip[0] = 0;
  for (auto &ip : network::get_ip_addresses())
    if (ip.is_ip4()) {
      ip.str_to(s_ip);
      break;
    }
}

void kbd_open(char *target, size_t max, bool password, const char *title, void (*done)(bool ok));
static Page *connect_page();

static void connect_now() {
  if (B.wifi_connect) B.wifi_connect(s_ssid, s_pass);
  if (M.ltop() == connect_page()) connect_page()->enter();
  else M.push(connect_page());
}
static void after_pass(bool ok) {
  if (ok) connect_now();
}

// ================================================================ «Wi-Fi»
class WifiPage : public Page {
 public:
  const char *title() override { return "Wi-Fi"; }
  void enter() override {
    if (B.wifi_page_open) B.wifi_page_open(true);
    if (B.wifi_scanning && !B.wifi_scanning() && B.wifi_scan) B.wifi_scan();
    refresh();
    sig_ = 0;
  }
  void leave() override {
    if (B.wifi_page_open) B.wifi_page_open(false);
  }
  bool keepOpen() override { return true; }
  int16_t height() override {
    const uint8_t n = s_nrows;
    const int16_t h = ROWS0 + (n ? n : 1) * RH + 12 + 3 * 44 + 12;
    return h < CH ? CH : h;
  }
  void draw(Gfx &g) override;
  void tick(uint32_t now) override;
  void loop(uint32_t now) override {
    if (now - last_ < 250) return;
    last_ = now;
    refresh();
  }
  int16_t hit(int16_t x, int16_t y, Rect &r, uint8_t &radius) override;
  void tap(int16_t id, int16_t x, int16_t y) override;

 private:
  static const int16_t ROWS0 = 4 + 54 + 30, RH = 42;
  uint32_t sig_ = 0, sig_t_ = 0, last_ = 0;
  int16_t act_y() {
    const uint8_t n = s_nrows;
    return ROWS0 + (n ? n : 1) * RH + 12;
  }
};

void WifiPage::draw(Gfx &g) {
  char b[64];
  if (g.visible(MX, 4, CWID, 54)) {
    const bool up = s_up;
    g.box(MX, 4, CWID, 54, R_CARD, C_SURF);
    drawBadge(g, MX + 12, 17, IC_WIFI, up ? C_TEAL : C_GREY);
    g.text(MX + 50, 27, up ? s_cur : "не підключено", F_ROWB, C_TXT, AL_L, CWID - 64);
    if (up) snprintf(b, sizeof b, "підключено · %s", s_ip);
    else snprintf(b, sizeof b, "панель зараз не в мережі");
    g.text(MX + 50, 45, b, F_SM, up ? C_TEAL : C_TXT2, AL_L, CWID - 64);
  }
  g.text(MX + 12, ROWS0 - 9, "ПОРУЧ", F_SMB, C_TXT2);
  if (s_scanning) g.text(MX + CWID - 12, ROWS0 - 9, "шукаю…", F_SM, C_ACC, AL_R);
  const uint8_t n = s_nrows;
  if (!n) {
    const int16_t y = ROWS0;
    if (g.visible(MX, y, CWID, RH)) {
      g.box(MX, y, CWID, RH, R_CARD, C_SURF);
      g.text(MX + 14, y + 26, s_scanning ? "шукаю мережі…" : "мереж не знайдено", F_ROW, C_TXT2);
    }
  }
  for (uint8_t i = 0; i < n; i++) {
    const int16_t y = ROWS0 + i * RH;
    if (!g.visible(MX, y, CWID, RH)) continue;
    drawCard(g, MX, y, CWID, RH, i == 0, i == n - 1);
    if (i) g.fill(MX + 14, y, CWID - 14, 1, C_LINE);
    const char *s = s_rows[i].ssid;
    const bool cur = s_up && !strcmp(s, s_cur);
    const bool home = !strcmp(s, B.home_ssid.c_str());
    const int8_t rs = s_rows[i].rssi;
    const uint8_t lv = rs > -55 ? 4 : rs > -65 ? 3 : rs > -75 ? 2 : rs > -85 ? 1 : 0;
    signalBars(g, MX + CWID - 32, y + 27, lv, C_TXT, C_SURF2);
    int16_t right = MX + CWID - 40;
    if (s_rows[i].lock) {
      icon(g, IC_LOCK, right - 6, y + 21, C_TXT2, C_SURF);
      right -= 18;
    }
    if (cur) {
      icon(g, IC_CHECK, right - 8, y + 21, C_TEAL, C_SURF);
      right -= 20;
    } else if (home) {
      g.circle(right - 5, y + 21, 3, C_ACC);
      right -= 14;
    }
    g.text(MX + 14, y + 26, s, F_ROW, cur ? C_TEAL : C_TXT, AL_L, right - MX - 20);
  }
  static const char *A[3] = {"Шукати ще раз", "Додати вручну", "Домашня мережа"};
  static const uint8_t AI[3] = {IC_REFRESH, IC_KEYS, IC_GLOBE};
  const int16_t ay = act_y();
  for (uint8_t i = 0; i < 3; i++) {
    const int16_t y = ay + i * 44;
    if (!g.visible(MX, y, CWID, 44)) continue;
    drawCard(g, MX, y, CWID, 44, i == 0, i == 2);
    if (i) g.fill(MX + 50, y, CWID - 50, 1, C_LINE);
    drawBadge(g, MX + 12, y + 8, AI[i], i == 0 ? C_BLUE : i == 1 ? C_GREY : C_TEAL);
    g.text(MX + 50, y + 26, A[i], F_ROW, (i == 0 && s_scanning) ? C_TXT3 : C_TXT, AL_L, i == 2 ? 130 : 0);
    if (i == 2) g.text(MX + CWID - 28, y + 26, B.home_ssid.c_str(), F_SM, C_TXT2, AL_R, 110);
    icon(g, IC_CHEV, MX + CWID - 16, y + 22, C_TXT2, C_SURF);
  }
}

void WifiPage::tick(uint32_t now) {
  if (now - sig_t_ < 200) return;
  sig_t_ = now;
  uint32_t s = s_nrows * 7 + (s_scanning ? 1 : 0) + (s_up ? 1000 : 0);
  for (uint8_t i = 0; i < s_nrows; i++) {
    for (const char *p = s_rows[i].ssid; *p; p++) s = s * 31 + (uint8_t) *p;
    s += (s_rows[i].rssi + 100) / 10 + (s_rows[i].lock ? 3 : 0);
  }
  for (const char *c = s_cur; *c; c++) s = s * 31 + (uint8_t) *c;
  for (const char *c = s_ip; *c; c++) s = s * 31 + (uint8_t) *c;
  if (s != sig_) {
    sig_ = s;
    M.invalAll();
  }
}

int16_t WifiPage::hit(int16_t x, int16_t y, Rect &r, uint8_t &radius) {
  (void) x;
  const uint8_t n = s_nrows;
  if (y >= ROWS0 && y < ROWS0 + n * RH) {
    const int16_t i = (y - ROWS0) / RH;
    r = Rect(MX, ROWS0 + i * RH, CWID, RH);
    radius = (i == 0 || i == n - 1) ? R_CARD : 0;
    return i;
  }
  const int16_t ay = act_y();
  if (y >= ay && y < ay + 3 * 44) {
    const int16_t i = (y - ay) / 44;
    r = Rect(MX, ay + i * 44, CWID, 44);
    radius = (i == 0 || i == 2) ? R_CARD : 0;
    return 100 + i;
  }
  return -1;
}

void WifiPage::tap(int16_t id, int16_t x, int16_t y) {
  (void) x;
  (void) y;
  if (id >= 0 && id < s_nrows) {
    strncpy(s_ssid, s_rows[id].ssid, sizeof s_ssid - 1);
    s_ssid[sizeof s_ssid - 1] = 0;
    s_pass[0] = 0;
    if (!strcmp(s_ssid, B.home_ssid.c_str())) {   // домашня: пароль відомий
      if (B.wifi_go_home) B.wifi_go_home();
      M.push(connect_page());
      return;
    }
    if (!s_rows[id].lock) {   // відкрита
      connect_now();
      return;
    }
    snprintf(s_kbd_title, sizeof s_kbd_title, "Пароль: %s", s_ssid);
    kbd_open(s_pass, sizeof s_pass, true, s_kbd_title, after_pass);
    return;
  }
  if (id == 100) {
    if (B.wifi_scan && !s_scanning) B.wifi_scan();
    return;
  }
  if (id == 101) {
    s_ssid[0] = 0;
    s_pass[0] = 0;
    kbd_open(s_ssid, sizeof s_ssid, false, "Назва мережі", [](bool ok) {
      if (!ok || !s_ssid[0]) return;
      snprintf(s_kbd_title, sizeof s_kbd_title, "Пароль: %s", s_ssid);
      kbd_open(s_pass, sizeof s_pass, true, s_kbd_title, after_pass);
    });
    return;
  }
  if (id == 102) {
    strncpy(s_ssid, B.home_ssid.c_str(), sizeof s_ssid - 1);
    s_ssid[sizeof s_ssid - 1] = 0;
    if (B.wifi_go_home) B.wifi_go_home();
    M.push(connect_page());
  }
}

static WifiPage s_wifi;
m2::Page *wifi_page() { return &s_wifi; }

// ================================================================ підключення
class ConnectPage : public Page {
 public:
  const char *title() override { return s_ssid; }
  void enter() override {
    ok_at_ = 0;
    shown_ = -1;
  }
  bool keepOpen() override { return true; }
  bool scrollable() override { return false; }
  void draw(Gfx &g) override;
  void tick(uint32_t now) override;
  void loop(uint32_t now) override {
    const int st = state();
    if (st == 2 && !ok_at_) ok_at_ = now;
    // вийшло — трохи показуємо адресу й вертаємось до списку
    if (ok_at_ && now - ok_at_ > 1800) {
      ok_at_ = 0;
      M.popTo(&s_wifi);
    }
  }
  int16_t hit(int16_t x, int16_t y, Rect &r, uint8_t &radius) override;
  void tap(int16_t id, int16_t x, int16_t y) override;

 private:
  uint32_t ok_at_ = 0;
  int shown_ = -1;
  static int state() { return B.wifi_try ? B.wifi_try() : 0; }
  static bool failed() { return state() == 3; }
};

void ConnectPage::draw(Gfx &g) {
  const int st = state();
  const float cx = SW / 2, cy = 58;
  if (st == 2) {
    g.circle(cx, cy, 32, C_TEAL);
    g.line(cx - 13, cy + 1, cx - 4, cy + 10, 5, C_PAGEBG);
    g.line(cx - 4, cy + 10, cx + 14, cy - 9, 5, C_PAGEBG);
  } else if (st == 3) {
    g.circle(cx, cy, 32, Gfx::blend(C_BG, C_RED, 200));
    g.line(cx - 11, cy - 11, cx + 11, cy + 11, 5, C_PAGEBG);
    g.line(cx - 11, cy + 11, cx + 11, cy - 11, 5, C_PAGEBG);
  } else {
    const float a = fmodf(millis() * 0.36f, 360.0f);
    g.arc(cx, cy, 28, 5, C_SURF2);
    g.arc(cx, cy, 28, 5, C_ACC, a, a + 100);
    icon(g, IC_WIFI, cx, cy - 2, C_TXT2, C_PAGEBG);
  }
  const char *big = st == 2 ? "Готово" : st == 3 ? "Не вдалося" : "Підключаюсь…";
  const char *sub = st == 2 ? s_ip : st == 3 ? "перевірте пароль; лишилась попередня мережа" : "це займає кілька секунд";
  g.text(SW / 2, 122, big, F_MID, st == 2 ? C_TEAL : C_TXT, AL_C, CWID);
  g.text(SW / 2, 142, sub, F_ROW, C_TXT2, AL_C, CWID);
  if (st == 3) {
    const int16_t w = (CWID - 10) / 2;
    g.box(MX, 156, w, 38, R_BTN + 2, C_ACC);
    g.text(MX + w / 2, 180, "Ще раз", F_ROWB, C_ACCTXT, AL_C);
    g.box(MX + w + 10, 156, w, 38, R_BTN + 2, C_SURF2);
    g.text(MX + w + 10 + w / 2, 180, "До списку", F_ROWB, C_TXT, AL_C);
  }
}

void ConnectPage::tick(uint32_t now) {
  (void) now;
  const int st = state();
  if (st != shown_) {
    shown_ = st;
    M.invalAll();
  }
  if (st != 2 && st != 3) M.inval(Rect(SW / 2 - 40, 20, 80, 80));
}

int16_t ConnectPage::hit(int16_t x, int16_t y, Rect &r, uint8_t &radius) {
  if (!failed() || y < 156 || y >= 194) return -1;
  const int16_t w = (CWID - 10) / 2;
  if (x < MX + w) {
    r = Rect(MX, 156, w, 38);
    radius = 12;
    return 0;
  }
  r = Rect(MX + w + 10, 156, w, 38);
  radius = 12;
  return 1;
}

void ConnectPage::tap(int16_t id, int16_t x, int16_t y) {
  (void) x;
  (void) y;
  if (!failed()) return;
  if (id == 0) {
    snprintf(s_kbd_title, sizeof s_kbd_title, "Пароль: %s", s_ssid);
    kbd_open(s_pass, sizeof s_pass, true, s_kbd_title, after_pass);
  } else {
    M.popTo(&s_wifi);
  }
}

static ConnectPage s_connect;
static Page *connect_page() { return &s_connect; }

// ================================================================ клавіатура (як у радіо)
static const char *KB[3][4] = {
    {"1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"},
    {"1234567890", "QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"},
    {"1234567890", "!@#$%^&*()", "-_=+[]{}|?", "'\",.;:/"},
};
enum : int16_t { K_SHIFT = 64, K_BACK, K_PAGE, K_SPACE, K_OK, K_EYE };

class KbdPage : public Page {
 public:
  const char *title() override { return title_ ? title_ : ""; }
  bool scrollable() override { return false; }
  bool keepOpen() override { return true; }
  void draw(Gfx &g) override;
  void tick(uint32_t now) override;
  int16_t hit(int16_t x, int16_t y, Rect &r, uint8_t &radius) override;
  uint8_t grab(int16_t id) override { return id >= 0 ? 2 : 0; }
  void drag(int16_t id, int16_t x, int16_t y, bool end) override;
  void value(int16_t id, int32_t v) override;
  void back() override { finish_(false); }
  char *target = nullptr;
  size_t max = 0;
  bool pass = false, show = true;
  const char *title_ = nullptr;
  void (*done)(bool) = nullptr;
  char undo[66] = {0};
  uint8_t page = 0;
  volatile int16_t down = -1;   // клавіша під пальцем
  uint32_t rep_t = 0, down_t = 0;
  bool rep = false;

 private:
  static const int16_t KY = 42, KH = 32;
  bool rect_(int16_t k, Rect &r) const;
  int16_t key_at_(int16_t x, int16_t y) const;
  void finish_(bool ok);
  uint32_t sig_ = 0;
};

bool KbdPage::rect_(int16_t k, Rect &r) const {
  const int16_t by = KY + 4 * KH;
  switch (k) {
    case K_SHIFT: r = Rect(2, KY + 3 * KH, 44, KH); return true;
    case K_BACK: r = Rect(SW - 46, KY + 3 * KH, 44, KH); return true;
    case K_PAGE: r = Rect(2, by, 60, KH); return true;
    case K_SPACE: r = Rect(64, by, 150, KH); return true;
    case K_OK: r = Rect(216, by, SW - 218, KH); return true;
    case K_EYE: r = Rect(SW - 52, 2, 44, 34); return true;
  }
  if (k < 0 || k >= 64) return false;
  const uint8_t row = k >> 4, c = k & 15;
  const char *s = KB[page][row];
  const uint8_t len = strlen(s);
  if (c >= len) return false;
  int16_t kw = 32, x0;
  if (row == 3) {
    kw = (SW - 96) / len;
    if (kw > 32) kw = 32;
    x0 = 48 + (SW - 96 - kw * len) / 2;
  } else {
    x0 = (SW - len * 32) / 2;
  }
  r = Rect(x0 + c * kw, KY + row * KH, kw, KH);
  return true;
}

int16_t KbdPage::key_at_(int16_t x, int16_t y) const {
  if (y < KY) return (pass && x >= SW - 56) ? K_EYE : -1;
  int row = (y - KY) / KH;
  if (row > 4) row = 4;
  if (row == 4) return x < 63 ? K_PAGE : x < 215 ? K_SPACE : K_OK;
  if (row == 3 && x < 47) return K_SHIFT;
  if (row == 3 && x >= SW - 47) return K_BACK;
  const char *s = KB[page][row];
  const uint8_t len = strlen(s);
  Rect r0;
  rect_(row * 16, r0);
  int c = (x - r0.x) / r0.w;
  if (c < 0) c = 0;
  if (c >= len) c = len - 1;
  return row * 16 + c;
}

void KbdPage::draw(Gfx &g) {
  if (g.visible(0, 0, SW, KY)) {
    const int16_t fw = pass ? SW - 64 : SW - 12;
    g.box(6, 2, fw, 34, R_BTN, C_SURF);
    char shown[72];
    size_t n = target ? strlen(target) : 0;
    if (pass && !show) {
      if (n > 40) n = 40;
      memset(shown, '*', n);
      shown[n] = 0;
    } else {
      snprintf(shown, sizeof shown, "%s", target ? target : "");
    }
    const char *v = shown;
    while (*v && Gfx::textW(v, F_KEY) > fw - 28) {
      v++;
      while ((*v & 0xC0) == 0x80) v++;
    }
    const int16_t tw = g.text(16, 25, v, F_KEY, C_TXT);
    if ((millis() / 500) % 2 == 0) g.fill(17 + tw, 10, 2, 18, C_ACC);
    if (pass) {
      g.box(SW - 52, 2, 46, 34, R_BTN, show ? C_ACC : C_SURF);
      icon(g, IC_EYE, SW - 29, 19, show ? C_ACCTXT : C_TXT2, show ? C_ACC : C_SURF);
      if (!show) g.line(SW - 38, 28, SW - 20, 10, 1.8f, C_TXT2);
    }
  }
  for (int16_t k = 0; k <= K_OK; k++) {
    Rect r;
    if (!rect_(k, r) || !g.visible(r.x, r.y, r.w, r.h)) continue;
    const bool dn = down == k, ok = k == K_OK;
    const uint16_t bg = dn ? C_ACC : (ok ? C_ACC : (k >= 64 ? C_SURF2 : C_SURF));
    const uint16_t fg = (dn || ok) ? C_ACCTXT : C_TXT;
    g.box(r.x + 2, r.y + 2, r.w - 4, r.h - 4, 7, bg);
    char t[12];
    if (k < 64) {
      t[0] = KB[page][k >> 4][k & 15];
      t[1] = 0;
      g.text(r.x + r.w / 2, r.y + r.h / 2 + 6, t, F_KEY, fg, AL_C);
    } else if (k == K_SHIFT) {
      icon(g, IC_SHIFT, r.x + r.w / 2, r.y + r.h / 2, page == 1 ? C_ACC : fg, bg);
    } else if (k == K_BACK) {
      icon(g, IC_BACKSPACE, r.x + r.w / 2, r.y + r.h / 2, fg, bg);
    } else {
      const char *l = k == K_PAGE ? (page == 2 ? "abc" : "?123") : k == K_SPACE ? "пробіл" : "Готово";
      g.text(r.x + r.w / 2, r.y + r.h / 2 + 4, l, F_SMB, fg, AL_C);
    }
  }
  Rect r;
  const int16_t d = down;
  if (d >= 0 && d < 64 && rect_(d, r)) {
    int16_t px = r.x + r.w / 2 - 22;
    const int16_t py = r.y - 46;
    if (px < 2) px = 2;
    if (px > SW - 46) px = SW - 46;
    g.box(px, py, 44, 48, 10, C_ACC);
    g.box(px + 2, py + 2, 40, 44, 8, C_SURF);
    char t[2] = {KB[page][d >> 4][d & 15], 0};
    g.text(px + 22, py + 36, t, F_POP, C_ACC, AL_C);
  }
}

void KbdPage::tick(uint32_t now) {
  uint32_t s = (target ? strlen(target) : 0) * 131 + page * 7 + show * 3 + (now / 500) % 2 + (uint32_t) (down + 5) * 1009;
  if (target)
    for (const char *p = target; *p; p++) s = s * 31 + (uint8_t) *p;
  if (s != sig_) {
    sig_ = s;
    M.invalAll();
  }
  // «стерти», якщо тримати, стирає далі
  if (down == K_BACK && now - down_t > 500 && now - rep_t > 110) {
    rep_t = now;
    rep = true;
    M.postValue(K_BACK, 2, true);
  }
}

int16_t KbdPage::hit(int16_t x, int16_t y, Rect &r, uint8_t &radius) {
  const int16_t k = key_at_(x, y);
  if (k < 0 || !rect_(k, r)) return -1;
  radius = 7;
  return k;
}

void KbdPage::drag(int16_t id, int16_t x, int16_t y, bool end) {
  (void) id;
  if (end) {
    const int16_t k = down;
    down = -1;
    if (k >= 0 && !(k == K_BACK && rep)) M.postValue(k, 1, true);
    rep = false;
    M.invalAll();
    return;
  }
  const int16_t k = key_at_(x, y);
  Rect r;
  // палець переходить на сусідню клавішу, лише вийшовши за межі поточної на 5 точок
  if (down >= 0 && rect_(down, r) && x >= r.x - 5 && x < r.x + r.w + 5 && y >= r.y - 5 && y < r.y + r.h + 5) return;
  if (k != down) {
    down = k;
    down_t = millis();
    rep = false;
    M.invalAll();
  }
}

void KbdPage::finish_(bool ok) {
  if (!ok && target) {
    strncpy(target, undo, max - 1);
    target[max - 1] = 0;
  }
  void (*d)(bool) = done;
  done = nullptr;
  M.pop();
  if (d) d(ok);
}

void KbdPage::value(int16_t k, int32_t v) {
  (void) v;
  if (!target) return;
  size_t l = strlen(target);
  if (k >= 0 && k < 64) {
    const char ch = KB[page][k >> 4][k & 15];
    if (ch && l + 1 < max) {
      target[l] = ch;
      target[l + 1] = 0;
    }
    return;
  }
  switch (k) {
    case K_BACK:
      if (l > 0) {
        l--;
        while (l > 0 && (target[l] & 0xC0) == 0x80) l--;
        target[l] = 0;
      }
      break;
    case K_SPACE:
      if (l + 1 < max) {
        target[l] = ' ';
        target[l + 1] = 0;
      }
      break;
    case K_SHIFT: page = page == 1 ? 0 : 1; break;
    case K_PAGE: page = page == 2 ? 0 : 2; break;
    case K_EYE: show = !show; break;
    case K_OK: finish_(true); break;
  }
}

static KbdPage s_kbd;

void kbd_open(char *target, size_t max, bool password, const char *title, void (*done)(bool ok)) {
  s_kbd.target = target;
  s_kbd.max = max;
  s_kbd.pass = password;
  s_kbd.title_ = title;
  s_kbd.done = done;
  s_kbd.show = !password;   // пароль — спершу зірочками
  s_kbd.page = 0;
  s_kbd.down = -1;
  strncpy(s_kbd.undo, target ? target : "", sizeof s_kbd.undo - 1);
  s_kbd.undo[sizeof s_kbd.undo - 1] = 0;
  if (M.ltop() == &s_kbd) M.replace(&s_kbd);
  else M.push(&s_kbd);
}

}  // namespace esphome::m2menu
