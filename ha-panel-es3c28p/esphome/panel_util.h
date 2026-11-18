#pragma once
#include "esp_netif.h"
// Допоміжне панелі без LVGL (07.11: LVGL з панелі вирізано, екран — components/pui): числа й тривалості словами,
// текст із HA, пошук і підключення Wi-Fi (список мереж для меню «Wi-Fi», повернення додому, звіт консолі).
// Підключається через `esphome: includes:`; усе викликається з головного циклу ESPHome.
#include <esp_wifi.h>      // пошук мереж (esp_wifi_scan_start)
#include <esp_coexist.h>   // перевага Bluetooth/Wi-Fi на спільному радіо (консоль «coex», 07.11)
#include <esp_attr.h>      // RTC_NOINIT_ATTR (позначка самовідновлення, Т87)
#include <esp_event.h>
#include <esp_timer.h>
#include "esphome/core/hal.h"
#include "esphome/core/helpers.h"
#include "esphome/components/wifi/wifi_component.h"
#include <esp_heap_caps.h>
#include <algorithm>
#include <cstring>
#include <string>
#include <span>
#include <vector>
#include <cmath>
#include <cstdio>
#include <cstdlib>

namespace panel {

inline std::string fmt_w(float w, bool sign = false) {
  if (std::isnan(w)) return "—";
  float a = fabsf(w);
  char b[24];
  if (a >= 999.5f) {
    snprintf(b, sizeof b, sign ? "%+.1f кВт" : "%.1f кВт", w / 1000.0f);
    for (char *q = b; *q; q++) if (*q == '.') *q = ',';
  } else {
    snprintf(b, sizeof b, sign ? "%+d Вт" : "%d Вт", (int) lroundf(w));
  }
  return b;
}
inline std::string fmt_dur(float hours) {
  if (std::isnan(hours) || hours < 0) return "—";
  int m = (int) lroundf(hours * 60.0f);
  char b[32];
  // від 23 год 30 хв — уже «1 день» (власник: «вместо 24 часа — 1 день»; 05.11 — без скорочення «д», словом у
  // потрібній формі: день / дні / днів); рівна година — без «0 хв». Так само в HA (build_dashboard.py JDUR,
  // runtime_text.j2, сповіщення). Найдовше «11 днів 23 год» — 90 точок з 144 (tools/text_width.py).
  if (m >= 1440 || (m + 30) / 60 >= 24) {
    int d = m / 1440, h = (m % 1440 + 30) / 60;
    if (h == 24) { d++; h = 0; }
    const int d10 = d % 10, d100 = d % 100;
    const char *dw = (d10 == 1 && d100 != 11) ? "день" : ((d10 >= 2 && d10 <= 4 && !(d100 >= 12 && d100 <= 14)) ? "дні" : "днів");
    if (h) snprintf(b, sizeof b, "%d %s %d год", d, dw, h); else snprintf(b, sizeof b, "%d %s", d, dw);
  } else if (m >= 600) {
    snprintf(b, sizeof b, "%d год", (m + 30) / 60);
  } else if (m >= 60) {
    if (m % 60) snprintf(b, sizeof b, "%d год %d хв", m / 60, m % 60); else snprintf(b, sizeof b, "%d год", m / 60);
  } else {
    snprintf(b, sizeof b, "%d хв", m);
  }
  return b;
}
inline std::string num1(float v) {  // 25,1
  char b[16];
  snprintf(b, sizeof b, "%.1f", v);
  for (char *q = b; *q; q++) if (*q == '.') *q = ',';
  return b;
}
inline std::string num2(float v) {  // 4,05
  char b[16];
  snprintf(b, sizeof b, "%.2f", v);
  for (char *q = b; *q; q++) if (*q == '.') *q = ',';
  return b;
}
// текст із HA: «unavailable»/«unknown» — порожньо
// Стан текстового датчика для HA — лише правильний UTF-8. 10.11: «Збій оголошення: журнал» з обрізаною посередині
// літерою — HA (protobuf) відкидає повідомлення «Invalid protobuf message» і рве з'єднання з панеллю, а при кожному
// новому підключенні панель шле той самий стан — коло (248 обривів за ранок). Неправильні байти → «?».
inline std::string utf8_fix(const std::string &s) {
  std::string o;
  o.reserve(s.size());
  const size_t n = s.size();
  size_t i = 0;
  while (i < n) {
    const uint8_t c = (uint8_t) s[i];
    const size_t len = c < 0x80 ? 1 : (c >= 0xC2 && c <= 0xDF) ? 2 : (c >= 0xE0 && c <= 0xEF) ? 3 : (c >= 0xF0 && c <= 0xF4) ? 4 : 0;
    bool ok = len > 0 && i + len <= n;
    for (size_t k = 1; ok && k < len; k++) ok = (((uint8_t) s[i + k]) & 0xC0) == 0x80;
    if (ok && len >= 3) {   // надкороткі записи, сурогати, понад U+10FFFF
      const uint8_t c1 = (uint8_t) s[i + 1];
      if ((c == 0xE0 && c1 < 0xA0) || (c == 0xED && c1 >= 0xA0) || (c == 0xF0 && c1 < 0x90) || (c == 0xF4 && c1 >= 0x90)) ok = false;
    }
    if (ok) {
      o.append(s, i, len);
      i += len;
    } else {
      o += '?';
      i++;
    }
  }
  return o;
}

// Укоротити до n байтів, не розрізаючи літеру (кирилиця — 2 байти, «‖ − …» — 3).
inline void utf8_cut(std::string &s, size_t n) {
  if (s.size() <= n) return;
  while (n > 0 && (((uint8_t) s[n]) & 0xC0) == 0x80) n--;   // s[n] — перший відкинутий байт: різати перед початком його літери
  s.resize(n);
}

// Т87: позначка «перезапуск — самовідновлення голосу» (RTC переживає програмний перезапуск, після живлення — сміття, тому
// порівнюємо з магічним числом і одразу стираємо)
inline uint32_t &selfheal_mark() {
  static RTC_NOINIT_ATTR uint32_t m;
  return m;
}
// 14.11: позначка «перезапуск — 30 хв без мережі» (сторож мережі, ha-panel.yaml) — так само через RTC
inline uint32_t &netguard_mark() {
  static RTC_NOINIT_ATTR uint32_t m;
  return m;
}
// перевірка сторожа без вимикання Wi-Fi (консоль «netguard N»): удавати, що мережі немає, і перезапускатись через N с; 0 — вимк
inline uint32_t &netguard_test_s() {
  static uint32_t s = 0;
  return s;
}

inline std::string txt(const std::string &v) { return (v == "unavailable" || v == "unknown" || v == "None") ? "" : v; }

// ---------- список мереж Wi-Fi (меню «Налаштування → Wi-Fi», components/m2menu/panel_wifi.cpp) ----------
// Мережі збираються з кожного завершеного пошуку — і нашого, і власного пошуку ESPHome. Без мережі ESPHome сам шукає
// кожні ~10 с і між спробами перезапускає Wi-Fi: наш пошук тоді обривається, а ESPHome очищає свій список — звідси
// «мереж не знайдено» (04.11). Тому список не стирається обірваним пошуком, а мережа зникає, лише якщо її 2 хв не чути.
// Порядок рядків — за сигналом на момент «Шукати»; між пошуками рядки лише оновлюються, нові — в кінець (без стрибків).
struct WifiNet {
  std::string ssid;
  int8_t rssi;
  uint8_t ch;
  bool lock;
  uint32_t seen;   // millis() останньої появи
};
struct WifiScan {
  std::vector<WifiNet> nets;   // у порядку рядків
  volatile uint32_t done = 0;  // скільки пошуків завершилось (лічить обробник подій IDF)
  volatile uint32_t last_status = 0, last_number = 0;
  uint32_t used = 0;           // скільки завершених пошуків уже взято
  uint32_t pend_ms = 0;        // коли помічено новий завершений пошук: записи спершу забирає ESPHome у своєму циклі
  uint32_t last_ok = 0;        // millis() останнього пошуку з мережами
  uint32_t kicks = 0, kick_fail = 0;
  esp_err_t last_kick = ESP_OK;
  uint32_t sig = 0;            // відбиток останнього взятого списку ESPHome
  // журнал подій пошуку для консолі (`wifi`): K — наш запит (b = код помилки), S — пошук завершився (a = стан, b = мереж)
  struct Ev { uint32_t t; char k; int16_t a, b; };
  Ev ev[16]{};
  volatile uint8_t evn = 0;
  bool hooked = false;
};
inline WifiScan &wscan() { static WifiScan s; return s; }
inline void wifi_ev(char k, int a, int b) {
  WifiScan &s = wscan();
  uint8_t i = s.evn;
  s.ev[i % 16] = {(uint32_t) (esp_timer_get_time() / 1000), k, (int16_t) a, (int16_t) b};
  s.evn = i + 1;
}

// Обробник подій IDF (задача подій): лише лічить; самі записи читає ESPHome — двічі їх прочитати не можна
inline void wifi_scan_done_cb(void *, esp_event_base_t, int32_t, void *data) {
  auto *d = (wifi_event_sta_scan_done_t *) data;
  WifiScan &s = wscan();
  s.last_status = d->status;
  s.last_number = d->number;
  s.done = s.done + 1;
  wifi_ev('S', (int) d->status, (int) d->number);
}
inline void wifi_hook() {
  WifiScan &s = wscan();
  if (s.hooked) return;
  esp_event_handler_instance_t inst;
  if (esp_event_handler_instance_register(WIFI_EVENT, WIFI_EVENT_SCAN_DONE, &wifi_scan_done_cb, nullptr, &inst) == ESP_OK)
    s.hooked = true;
}

// Почати пошук: усі канали, активний, 100–300 мс на канал (як у ESPHome). З мережею — фоновий: між каналами радіо
// повертається на свій канал, зв'язок не рветься. Помилка — коли ESPHome саме підключається, шукає сам чи перезапускає Wi-Fi.
inline esp_err_t wifi_scan_kick(bool connected) {
  wifi_hook();
  wifi_scan_config_t c{};
  c.show_hidden = false;
  c.scan_type = WIFI_SCAN_TYPE_ACTIVE;
  c.scan_time.active.min = 100;
  c.scan_time.active.max = 300;
#ifdef CONFIG_SOC_WIFI_SUPPORTED
  c.coex_background_scan = connected;
#endif
  WifiScan &s = wscan();
  s.last_kick = esp_wifi_scan_start(&c, false);
  s.kicks++;
  if (s.last_kick != ESP_OK) s.kick_fail++;
  wifi_ev('K', 0, (int) s.last_kick);
  return s.last_kick;
}

// Узяти мережі з останнього завершеного пошуку (їх уже прочитав ESPHome). sort — переставити рядки за сигналом.
inline void wifi_take(bool sort) {
  WifiScan &s = wscan();
  const uint32_t now = esphome::millis();
  for (auto &r : esphome::wifi::global_wifi_component->get_scan_result()) {
    auto ss = r.get_ssid();
    if (ss.size() == 0) continue;
    std::string name(ss.c_str(), ss.size());
    WifiNet *n = nullptr;
    for (auto &x : s.nets)
      if (x.ssid == name) { n = &x; break; }
    if (n == nullptr) {
      s.nets.push_back({name, r.get_rssi(), r.get_channel(), r.get_with_auth(), now});
      continue;
    }
    // кілька точок однієї мережі — найсильніша з цього пошуку
    if (n->seen == now && r.get_rssi() <= n->rssi) continue;
    n->rssi = r.get_rssi();
    n->ch = r.get_channel();
    n->lock = r.get_with_auth();
    n->seen = now;
  }
  s.nets.erase(std::remove_if(s.nets.begin(), s.nets.end(), [now](const WifiNet &x) { return now - x.seen > 120000; }),
               s.nets.end());
  if (sort) std::stable_sort(s.nets.begin(), s.nets.end(), [](const WifiNet &a, const WifiNet &b) { return a.rssi > b.rssi; });
  while (s.nets.size() > 20) {
    auto w = std::min_element(s.nets.begin(), s.nets.end(), [](const WifiNet &a, const WifiNet &b) { return a.rssi < b.rssi; });
    s.nets.erase(w);
  }
  s.last_ok = now;
}

// Новий список від ESPHome? ESPHome тримає мережі останнього вдалого пошуку до наступного завершеного; обірваний пошук
// (ESPHome перезапускає Wi-Fi між спробами) список стирає — тому беремо його щоразу, як він з'явився й змінився.
// 0 — нічого; 1 — список оновлено; 2 — пошук завершився без мереж або обірвався (список на екрані не чіпаємо)
inline int wifi_poll(bool sort) {
  WifiScan &s = wscan();
  const auto &res = esphome::wifi::global_wifi_component->get_scan_result();
  uint32_t sig = (uint32_t) res.size() * 2654435761u;
  for (auto &r : res) {
    const auto &b = r.get_bssid();
    sig = sig * 31u + (uint32_t) (uint8_t) r.get_rssi() + ((uint32_t) b[4] << 8) + ((uint32_t) b[5] << 16) + r.get_channel();
  }
  if (!res.empty() && sig != s.sig) {
    s.sig = sig;
    s.used = s.done;
    wifi_take(sort);
    return 1;
  }
  if (s.done != s.used) {
    s.used = s.done;
    if (s.last_status != 0 || s.last_number == 0) return 2;
  }
  return 0;
}

// Значок сили сигналу (із замком — мережа з паролем): 4 риски від −55 дБм, 3 — від −67, 2 — від −78
inline const char *wifi_bars(int8_t rssi, bool lock) {
  static const char *const open[] = {"\U000F091F", "\U000F0922", "\U000F0925", "\U000F0928"};
  static const char *const locked[] = {"\U000F0921", "\U000F0924", "\U000F0927", "\U000F092A"};
  int b = rssi >= -55 ? 3 : (rssi >= -67 ? 2 : (rssi >= -78 ? 1 : 0));
  return lock ? locked[b] : open[b];
}

// Підключення до мережі без штатного wifi.configure (04.11): той запам'ятовує «попередню» мережу через get_sta(), а поки ESPHome
// перебирає спроби, вибраного номера немає — get_sta() порожній; при невдачі configure «повертав» ПОРОЖНЮ мережу, і ESPHome
// пробував підключатись до будь-якої (у журналі — чужа «Tenda_7F8D40»). Тут: одразу підключатись; відкат — наш.
// save — записати у флеш. Власник 04.11: «во флеш записи постоянные делать нельзя» — автоматика тримає вибір у пам'яті,
// у флеш пишуть лише явні команди («Домашня»; «Підключити» — коли вже підключилось).
inline void wifi_join(const std::string &ssid, const std::string &pass, bool save) {
  esphome::wifi::WiFiAP ap;
  ap.set_ssid(ssid);
  ap.set_password(pass);
  if (save) esphome::wifi::global_wifi_component->save_wifi_sta(ssid, pass);   // збереження + set_sta
  else esphome::wifi::global_wifi_component->set_sta(ap);                      // лише в пам'яті
  esphome::wifi::global_wifi_component->start_connecting(ap);
}
// Запасні DNS (10.11): основний — з DHCP; якщо він мовчить, lwIP питає наступний. esp_netif: BACKUP і FALLBACK.
inline void dns_backup() {
  esp_netif_t *n = esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
  if (n == nullptr) return;
  esp_netif_dns_info_t d{};
  d.ip.type = ESP_IPADDR_TYPE_V4;
  d.ip.u_addr.ip4.addr = ESP_IP4TOADDR(1, 1, 1, 1);
  esp_netif_set_dns_info(n, ESP_NETIF_DNS_BACKUP, &d);
  d.ip.u_addr.ip4.addr = ESP_IP4TOADDR(8, 8, 8, 8);
  esp_netif_set_dns_info(n, ESP_NETIF_DNS_FALLBACK, &d);
  esp_netif_dns_info_t m{};
  esp_netif_get_dns_info(n, ESP_NETIF_DNS_MAIN, &m);
  ESP_LOGI("wifi_join", "DNS: основний " IPSTR " (DHCP), запасні 1.1.1.1 і 8.8.8.8", IP2STR(&m.ip.u_addr.ip4));
}

// Поточна мережа, до якої є зв'язок («» — немає)
inline std::string wifi_now() {
  if (!esphome::wifi::global_wifi_component->is_connected()) return "";
  char b[esphome::wifi::SSID_BUFFER_SIZE] = {0};
  esphome::wifi::global_wifi_component->wifi_ssid_to(std::span<char, esphome::wifi::SSID_BUFFER_SIZE>(b));
  return std::string(b);
}

// Повернення додому (власник 04.11: «чтобы панель дома сама возвращалась на домашнюю сеть, когда её видно, с выключателем
// на экране»). Обрана на екрані мережа замінює домашню (ESPHome при запуску лишає лише збережену) — тож удома панель сама
// не підключиться. Тепер: вимикач увімкнено, зв'язку немає ≥ 20 с, налаштовано не домашню, а домашню видно в пошуку
// ESPHome → підключитись до домашньої лише в пам'яті (флеш не чіпаємо; не частіше разу на 2 хв).
inline bool wifi_seen(const std::string &ssid, int8_t *rssi = nullptr) {
  for (auto &r : esphome::wifi::global_wifi_component->get_scan_result()) {
    auto s = r.get_ssid();
    if (s.size() == ssid.size() && memcmp(s.c_str(), ssid.data(), s.size()) == 0) {
      if (rssi != nullptr) *rssi = r.get_rssi();
      return true;
    }
  }
  return false;
}
inline bool wifi_home_decide(bool on, bool connected, uint32_t off_ms, uint32_t since_try_ms, const std::string &cfg,
                             const std::string &home, std::string &why) {
  int8_t rs = 0;
  const bool seen = wifi_seen(home, &rs);
  char b[200];
  snprintf(b, sizeof b, "вимикач %s, зв'язок %s, без зв'язку %u с, налаштовано «%s», «%s» %s%s, спроба %s",
           on ? "увімк." : "вимк.", connected ? "є" : "немає", (unsigned) (off_ms / 1000), cfg.c_str(), home.c_str(),
           seen ? "видно " : "не видно", seen ? str_sprintf("%d дБм", (int) rs).c_str() : "",
           since_try_ms == 0xFFFFFFFFu ? "не було" : str_sprintf("%u с тому", (unsigned) (since_try_ms / 1000)).c_str());
  why = b;
  // порожня назва — або ESPHome між спробами, або справді порожня збережена мережа: в обох випадках домашню записати можна
  return on && !connected && off_ms >= 20000 && since_try_ms >= 120000 && cfg != home && seen;
}

// Звіт для консолі USB: мережі (назва, канал, сигнал, пароль, давність) і лічильники пошуку
inline std::string wifi_report() {
  WifiScan &s = wscan();
  const uint32_t now = esphome::millis();
  std::string o = "wifi nets=" + std::to_string(s.nets.size()) + " scans_done=" + std::to_string(s.done) +
                  " last_status=" + std::to_string(s.last_status) + " last_number=" + std::to_string(s.last_number) +
                  " kicks=" + std::to_string(s.kicks) + " kick_fail=" + std::to_string(s.kick_fail) + " last_kick=" +
                  esp_err_to_name(s.last_kick) + " esphome_results=" +
                  std::to_string(esphome::wifi::global_wifi_component->get_scan_result().size()) + " | події:";
  const uint32_t nowe = (uint32_t) (esp_timer_get_time() / 1000);
  for (int j = 16; j >= 1; j--) {
    if (s.evn < j) continue;
    const auto &e = s.ev[(uint8_t) (s.evn - j) % 16];
    char t[48];
    if (e.k == 'K') snprintf(t, sizeof t, " -%.1fс K%s", (nowe - e.t) / 1000.0f, e.b == 0 ? "ok" : esp_err_to_name(e.b));
    else snprintf(t, sizeof t, " -%.1fс S%d/%d", (nowe - e.t) / 1000.0f, e.a, e.b);
    o += t;
  }
  o += " |";
  for (auto &n : s.nets) {
    char t[96];
    snprintf(t, sizeof t, " %s ch%u %d%s %us;", n.ssid.c_str(), (unsigned) n.ch, (int) n.rssi, n.lock ? " lock" : " open",
             (unsigned) ((now - n.seen) / 1000));
    o += t;
  }
  return o;
}

}  // namespace panel
