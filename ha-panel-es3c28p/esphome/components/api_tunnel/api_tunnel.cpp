#include "api_tunnel.h"
#include <cstring>
#include <vector>
#include <fcntl.h>
#include <lwip/sockets.h>
#include <lwip/netdb.h>
#include "esp_crt_bundle.h"
#include "esp_transport.h"
#include "esp_transport_ssl.h"
#include "esp_transport_tcp.h"
#include "esp_transport_ws.h"
#include "esp_tls.h"
#include "esp_heap_caps.h"
#include <lwip/netdb.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/idf_additions.h"
#include "esphome/components/wifi/wifi_component.h"
#include "esphome/components/audio/audio_reader.h"
#include "esphome/core/hal.h"
#include "esphome/core/log.h"

namespace esphome::api_tunnel {

static const char *const TAG = "api_tunnel";
ApiTunnel *global_tunnel = nullptr;

const char *ApiTunnel::state_text() const {
  switch (this->state_.load()) {
    case State::OFF: return "вимкнено";
    case State::WAIT_WIFI: return "чекаю Wi-Fi";
    case State::CONNECTING: return "підключаюсь…";
    case State::ONLINE_HOME: return this->home_wifi_.load() == 1 ? "удома — напряму" : "локальний HA є — напряму";
    case State::ONLINE_REMOTE: return "на зв’язку через інтернет";
    case State::FAILED: return "немає зв’язку — повторю";
  }
  return "";
}

std::string ApiTunnel::rewrite_url(const std::string &url) const {
  if (!this->remote()) return url;
  std::lock_guard<std::mutex> lk(this->cfg_mu_);
  if (this->ha_local_.empty() || url.compare(0, this->ha_local_.size(), this->ha_local_) != 0) return url;
  return this->ha_remote_ + url.substr(this->ha_local_.size());
}

// «http://homeassistant.local:8123/» → «homeassistant.local:8123»: без схеми, шляху, пробілів
static std::string host_part(std::string s) {
  while (!s.empty() && (s.back() == ' ' || s.back() == '/')) s.pop_back();
  while (!s.empty() && s.front() == ' ') s.erase(0, 1);
  const size_t p = s.find("://");
  if (p != std::string::npos) s = s.substr(p + 3);
  const size_t sl = s.find('/');
  if (sl != std::string::npos) s.resize(sl);
  return s;
}

void ApiTunnel::configure(const std::string &local, const std::string &remote, const std::string &secret) {
  std::string l = host_part(local), r = host_part(remote);
  if (!l.empty() && l.find(':') == std::string::npos) l += ":8123";
  {
    std::lock_guard<std::mutex> lk(this->cfg_mu_);
    if (!l.empty()) {
      this->url_home_ = "ws://" + l + "/api/panel_tunnel";
      this->ha_local_ = "http://" + l;
    }
    if (!r.empty()) {
      this->url_remote_ = "wss://" + r + "/api/panel_tunnel";
      this->ha_remote_ = "https://" + r;
    }
    this->secret_ = secret;
  }
  this->probe_ms_ = 0;          // перевірити «вдома» одразу з новою адресою
  this->probe_fail_ = 0;
  this->reconfig_.store(true);  // поточний сеанс — закрити
  ESP_LOGI(TAG, "налаштування каналу: удома %s, поза домом %s, секрет %s", l.c_str(), r.c_str(), secret.empty() ? "не задано" : "задано");
}

std::string ApiTunnel::local_hostport() const {
  std::lock_guard<std::mutex> lk(this->cfg_mu_);
  return host_part(this->ha_local_);
}

std::string ApiTunnel::remote_host() const {
  std::lock_guard<std::mutex> lk(this->cfg_mu_);
  return host_part(this->ha_remote_);
}

bool ApiTunnel::has_secret() const {
  std::lock_guard<std::mutex> lk(this->cfg_mu_);
  return !this->secret_.empty();
}

void ApiTunnel::setup() {
  global_tunnel = this;
  // звук із HA (відповіді, сповіщення): поза домом адреса homeassistant.local недосяжна — підмінюємо на зовнішню
  audio::audio_url_hook = [](const std::string &u) -> std::string { return global_tunnel ? global_tunnel->rewrite_url(u) : u; };
  // TLS (поза домом) — у задачі; її буфери mbedTLS ідуть у PSRAM (sdkconfig MBEDTLS_EXTERNAL_MEM_ALLOC)
  // 10.11: стек (7 КБ) — у PSRAM: поза домом внутрішньої пам'яті бракувало на нові з'єднання (звук із HA через TLS)
  if (xTaskCreatePinnedToCoreWithCaps(task_, "api_tunnel", 7168, this, 3, nullptr, 0, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT) != pdPASS)
    xTaskCreatePinnedToCore(task_, "api_tunnel", 7168, this, 3, nullptr, 0);
}

void ApiTunnel::dump_config() {
  std::lock_guard<std::mutex> lk(this->cfg_mu_);
  ESP_LOGCONFIG(TAG, "Віддалене підключення: удома — напряму, поза домом — %s", this->url_remote_.c_str());
}

void ApiTunnel::loop() {
  const State s = this->state_.load();
  if (s != this->logged_) {
    this->logged_ = s;
    ESP_LOGI(TAG, "віддалене підключення: %s%s%s", this->state_text(), this->last_err_.empty() ? "" : " — ",
             this->last_err_.c_str());
  }
}

void ApiTunnel::task_(void *arg) { static_cast<ApiTunnel *>(arg)->run_(); }

// Чи досяжний HA по локальній адресі (ha_local_: http://homeassistant.local:8123). Три невдачі поспіль (≈1 хв) — «локального
// немає» → канал через інтернет; перша вдача — знову напряму.
// 10.11 (власник з іншої мережі: «подключения не происходит»): там теж 192.168.1.x, а пристрою .35 немає — ARP без
// відповіді, і БЛОКУЮЧИЙ connect висів хвилинами (SO_SNDTIMEO у lwIP на connect не діє). Задача каналу стояла: рукопожаття
// HA не доходило до API панелі («handshake timeout»), пінги HA без відповіді — HA рвав канал за ~38 с. 06.11 в іншій мережі
// (інші адреси) connect відмовляв одразу — тому тоді працювало. Тепер з'єднання неблокуюче, з межею часу.
int ApiTunnel::probe_start_() {
  std::string h;
  {
    std::lock_guard<std::mutex> lk(this->cfg_mu_);
    h = this->ha_local_;
  }
  const size_t p0 = h.find("://");
  if (p0 != std::string::npos) h = h.substr(p0 + 3);
  const size_t ps = h.find('/');
  if (ps != std::string::npos) h.resize(ps);
  int port = 8123;
  const size_t pc = h.find(':');
  if (pc != std::string::npos) {
    port = atoi(h.c_str() + pc + 1);
    h.resize(pc);
  }
  sockaddr_in a{};
  a.sin_family = AF_INET;
  a.sin_port = htons(port);
  if (inet_aton(h.c_str(), &a.sin_addr) == 0) return -1;
  const int s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
  if (s < 0) return -1;
  const int fl = fcntl(s, F_GETFL, 0);
  fcntl(s, F_SETFL, fl | O_NONBLOCK);
  if (connect(s, (sockaddr *) &a, sizeof a) == 0) return s;   // уже (буває з локальною адресою)
  if (errno != EINPROGRESS) {
    close(s);
    return -1;
  }
  return s;
}

int ApiTunnel::probe_poll_(int fd) {
  fd_set ws, es;
  FD_ZERO(&ws);
  FD_ZERO(&es);
  FD_SET(fd, &ws);
  FD_SET(fd, &es);
  timeval tv{0, 0};
  const int r = select(fd + 1, nullptr, &ws, &es, &tv);
  if (r <= 0) return 0;
  int err = 0;
  socklen_t len = sizeof err;
  getsockopt(fd, SOL_SOCKET, SO_ERROR, &err, &len);
  return (err == 0 && FD_ISSET(fd, &ws)) ? 1 : -1;
}

bool ApiTunnel::probe_local_() {
  const int fd = this->probe_start_();
  if (fd < 0) return false;
  const uint32_t t0 = millis();
  int r = 0;
  while ((r = this->probe_poll_(fd)) == 0 && millis() - t0 < 2000) vTaskDelay(pdMS_TO_TICKS(50));
  close(fd);
  return r == 1;
}

void ApiTunnel::run_() {
  uint32_t backoff = 2000;
  for (;;) {
    if (!this->enabled_.load()) {
      this->state_.store(State::OFF);
      vTaskDelay(pdMS_TO_TICKS(1000));
      continue;
    }
    if (wifi::global_wifi_component == nullptr || !wifi::global_wifi_component->is_connected()) {
      this->state_.store(State::WAIT_WIFI);
      vTaskDelay(pdMS_TO_TICKS(1000));
      continue;
    }
    // яка це мережа, скаже головний цикл (on_connect) — до того не вирішувати
    const int hw = this->home_wifi_.load();
    if (hw < 0) {
      vTaskDelay(pdMS_TO_TICKS(300));
      continue;
    }
    // «вдома» = домашня мережа або локальний HA досяжний (перевірка раз на 20 с); тоді HA підключається до панелі
    // напряму — каналу не треба
    const int force = this->force_.load();
    if (millis() - this->probe_ms_ > 20000 || this->probe_ms_ == 0) {
      this->probe_ms_ = millis();
      if (this->probe_local_()) { this->probe_fail_ = 0; this->local_ok_.store(true); }
      else if (++this->probe_fail_ >= 3) this->local_ok_.store(false);
    }
    const bool home = force == 0 && (hw == 1 || this->local_ok_.load());
    this->home_now_.store(home);
    if (home) {
      this->state_.store(State::ONLINE_HOME);
      vTaskDelay(pdMS_TO_TICKS(2000));
      continue;
    }
    this->state_.store(State::CONNECTING);
    std::string url;
    {
      std::lock_guard<std::mutex> lk(this->cfg_mu_);
      url = force == 2 ? this->url_home_ : this->url_remote_;
    }
    this->reconfig_.store(false);
    const bool ok = this->session_(url);
    this->state_.store(State::FAILED);
    vTaskDelay(pdMS_TO_TICKS(ok ? 1000 : backoff));
    backoff = ok ? 2000 : std::min<uint32_t>(backoff * 2, 60000);
  }
}

// Один сеанс каналу: WebSocket до HA; «open» — підключитись до власного API (127.0.0.1:6053), далі байти в обидва боки.
// Протокол 2 (10.11, panel_tunnel ≥ 2.4.0; «v=2» у hello): «open N» → «opened N» (або «close N», якщо свій API не
// відкрився), «close N» в обидва боки; HA відкидає дані до «opened N», тож кадри попереднього з'єднання не потрапляють
// у нове (без номерів новий клієнт ESPHome бачив сміття — «Unknown protocol selected by client 64»). «open» без номера —
// стара інтеграція: як раніше. Дані HA без відкритого з'єднання — хвіст закритого, відкидаються (раніше копились у pend).
bool ApiTunnel::session_(const std::string &url) {
  // розібрати адресу: ws[s]://host[:port]/path
  const bool tls = url.rfind("wss://", 0) == 0;
  const size_t p0 = url.find("://") + 3;
  const size_t ps = url.find('/', p0);
  std::string hostport = url.substr(p0, ps == std::string::npos ? std::string::npos : ps - p0);
  const std::string path = ps == std::string::npos ? "/" : url.substr(ps);
  int port = tls ? 443 : 80;
  const size_t pc = hostport.find(':');
  if (pc != std::string::npos) {
    port = atoi(hostport.c_str() + pc + 1);
    hostport.resize(pc);
  }
  esp_transport_handle_t parent = tls ? esp_transport_ssl_init() : esp_transport_tcp_init();
  if (parent == nullptr) { this->last_err_ = "немає пам'яті"; return false; }
  if (tls) esp_transport_ssl_crt_bundle_attach(parent, esp_crt_bundle_attach);
  esp_transport_handle_t ws = esp_transport_ws_init(parent);
  esp_transport_ws_set_path(ws, path.c_str());
  // Cloudflare відкидає «небраузерні» підписи (403) — підпис браузера, як у tools/ha_ws.py
  std::string secret;
  {
    std::lock_guard<std::mutex> lk(this->cfg_mu_);
    secret = this->secret_;
  }
  const std::string hdr = "X-Panel-Secret: " + secret + "\r\nUser-Agent: Mozilla/5.0 (ESP32; panel) AppleWebKit/537.36\r\n";
  esp_transport_ws_set_headers(ws, hdr.c_str());
  bool ok = false;
  int local = -1;
  int probe_fd = -1;          // неблокуюча перевірка домашнього HA під час сеансу
  uint32_t probe_t0 = 0;
  int sess = -1;              // номер з'єднання від HA («open N»); −1 — без номера (стара інтеграція)
  auto send_text = [&](const char *t) {
    esp_transport_ws_send_raw(ws, (ws_transport_opcodes_t) (WS_TRANSPORT_OPCODES_TEXT | WS_TRANSPORT_OPCODES_FIN), t, strlen(t),
                              2000);
  };
  auto send_close = [&]() {
    char t[24];
    if (sess < 0) snprintf(t, sizeof t, "close");
    else snprintf(t, sizeof t, "close %d", sess);
    send_text(t);
  };
  uint8_t buf[2048];
  uint32_t last_ping = millis();
  {
    // адреса (DNS) — у журнал: «не підключився» буває і через DNS, і через TLS/пам'ять
    addrinfo hints{}, *res = nullptr;
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    char ip[32] = "?";
    if (getaddrinfo(hostport.c_str(), nullptr, &hints, &res) == 0 && res != nullptr) {
      inet_ntoa_r(((sockaddr_in *) res->ai_addr)->sin_addr, ip, sizeof ip);
      freeaddrinfo(res);
    }
    ESP_LOGI(TAG, "канал: %s → %s:%d%s, вільно внутр. %u КБ", hostport.c_str(), ip, port, tls ? " (TLS)" : "",
             (unsigned) (heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024));
  }
  if (esp_transport_connect(ws, hostport.c_str(), port, 15000) < 0) {
    int tls_code = 0, tls_flags = 0;
    esp_tls_error_handle_t eh = esp_transport_get_error_handle(ws);
    if (eh != nullptr) esp_tls_get_and_clear_last_error(eh, &tls_code, &tls_flags);
    this->last_err_ = "не підключився до " + hostport + str_sprintf(" (errno %d, tls -0x%x)", errno, -tls_code);
    goto done;
  }
  ok = true;
  this->last_err_.clear();
  this->state_.store(State::ONLINE_REMOTE);
  {
    char hello[96];
    snprintf(hello, sizeof hello, "hello remote=1 rssi=%d v=2", (int) wifi::global_wifi_component->wifi_rssi());
    esp_transport_ws_send_raw(ws, (ws_transport_opcodes_t) (WS_TRANSPORT_OPCODES_TEXT | WS_TRANSPORT_OPCODES_FIN), hello,
                              strlen(hello), 5000);
  }
  for (;;) {
    if (!this->enabled_.load() || !wifi::global_wifi_component->is_connected()) break;
    if (this->reconfig_.load()) {   // нові адреси чи секрет — наступний сеанс уже з ними
      this->last_err_ = "змінено налаштування";
      break;
    }
    // повернулись у домашню мережу — напряму
    if (this->force_.load() == 0 && this->home_wifi_.load() == 1) {
      this->last_err_ = "домашня мережа";
      break;
    }
    // локальний HA знову є — напряму. Перевірка в сеансі не зупиняє канал: почати з'єднання і дивитись на кожному колі
    if (this->force_.load() == 0) {
      if (probe_fd < 0 && millis() - this->probe_ms_ > 20000) {
        this->probe_ms_ = millis();
        probe_fd = this->probe_start_();
        probe_t0 = millis();
      }
      if (probe_fd >= 0) {
        const int pr = this->probe_poll_(probe_fd);
        if (pr != 0 || millis() - probe_t0 > 2000) {
          close(probe_fd);
          probe_fd = -1;
          if (pr == 1) {
            this->local_ok_.store(true);
            this->probe_fail_ = 0;
            break;
          }
        }
      }
    }
    // з каналу
    const int pr = esp_transport_poll_read(ws, 20);
    if (pr < 0) { this->last_err_ = "канал обірвався"; break; }
    if (pr > 0) {
      const int n = esp_transport_read(ws, (char *) buf, sizeof buf, 1000);
      if (n < 0) { this->last_err_ = "канал обірвався"; break; }
      const ws_transport_opcodes_t op = esp_transport_ws_get_read_opcode(ws);
      if (op == WS_TRANSPORT_OPCODES_CLOSE) { this->last_err_ = "HA закрив канал"; break; }
      if (op == WS_TRANSPORT_OPCODES_TEXT && n > 0) {
        // номер після слова: «open 12» → 12
        auto num_at = [&](int off) -> int {
          char t[16];
          const int len = std::min(n - off, (int) sizeof t - 1);
          memcpy(t, buf + off, len);
          t[len] = 0;
          return (int) strtol(t, nullptr, 10);
        };
        const bool open_old = n == 4 && memcmp(buf, "open", 4) == 0;
        const bool open_num = n > 5 && n < 20 && memcmp(buf, "open ", 5) == 0;
        const bool close_old = n == 5 && memcmp(buf, "close", 5) == 0;
        const bool close_num = n > 6 && n < 20 && memcmp(buf, "close ", 6) == 0;
        if (open_old || open_num) {
          if (local >= 0) close(local);
          local = -1;
          sess = open_num ? num_at(5) : -1;
          local = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
          sockaddr_in a{};
          a.sin_family = AF_INET;
          a.sin_port = htons(this->api_port_);
          a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
          if (local < 0 || connect(local, (sockaddr *) &a, sizeof a) != 0) {
            if (local >= 0) close(local);
            local = -1;
            send_close();
          } else {
            int fl = 1;
            setsockopt(local, IPPROTO_TCP, TCP_NODELAY, &fl, sizeof fl);
            if (sess >= 0) {   // межа: усе, що панель шле після цього, — вже нового з'єднання
              char t[24];
              snprintf(t, sizeof t, "opened %d", sess);
              send_text(t);
            }
            this->sessions_.fetch_add(1);
          }
        } else if (close_old || (close_num && num_at(6) == sess)) {
          if (local >= 0) close(local);
          local = -1;
        }
      } else if ((op == WS_TRANSPORT_OPCODES_BINARY || op == WS_TRANSPORT_OPCODES_CONT) && n > 0) {
        this->in_.fetch_add(n);
        if (local >= 0) {
          int off = 0;
          while (off < n) {
            const int w = send(local, buf + off, n - off, 0);
            if (w <= 0) break;
            off += w;
          }
        } else {
          this->stale_in_.fetch_add(n);   // з'єднання вже закрите — хвіст, у наступне не передавати
        }
      }
    }
    // з власного API панелі — у канал
    if (local >= 0) {
      fd_set rs;
      FD_ZERO(&rs);
      FD_SET(local, &rs);
      timeval tv{0, 0};
      if (select(local + 1, &rs, nullptr, nullptr, &tv) > 0) {
        const int n = recv(local, buf, sizeof buf, 0);
        if (n <= 0) {
          close(local);
          local = -1;
          send_close();
        } else {
          if (esp_transport_ws_send_raw(ws, (ws_transport_opcodes_t) (WS_TRANSPORT_OPCODES_BINARY | WS_TRANSPORT_OPCODES_FIN),
                                        (const char *) buf, n, 5000) < 0) {
            this->last_err_ = "канал обірвався";
            break;
          }
          this->out_.fetch_add(n);
        }
      }
    }
    // keep-alive (Cloudflare рве тихі з'єднання ~100 с)
    if (millis() - last_ping > 20000) {
      last_ping = millis();
      esp_transport_ws_send_raw(ws, (ws_transport_opcodes_t) (WS_TRANSPORT_OPCODES_PING | WS_TRANSPORT_OPCODES_FIN), nullptr, 0,
                                2000);
    }
  }
done:
  if (probe_fd >= 0) close(probe_fd);
  if (local >= 0) close(local);
  esp_transport_close(ws);
  esp_transport_destroy(ws);
  esp_transport_destroy(parent);   // ws не звільняє батьківський
  return ok;
}

}  // namespace esphome::api_tunnel
