#pragma once
// Віддалене підключення панелі — канал до HA (див. __init__.py).
#include <algorithm>
#include <atomic>
#include <functional>
#include <mutex>
#include <string>
#include "esphome/core/component.h"

namespace esphome::api_tunnel {

enum class State : uint8_t { OFF, WAIT_WIFI, CONNECTING, ONLINE_HOME, ONLINE_REMOTE, FAILED };

class ApiTunnel : public Component {
 public:
  void setup() override;
  void loop() override;
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::AFTER_WIFI; }
  void set_urls(const std::string &home, const std::string &remote) { url_home_ = home; url_remote_ = remote; }
  void set_secret(const std::string &s) { secret_ = s; }
  void set_ha(const std::string &local, const std::string &remote) { ha_local_ = local; ha_remote_ = remote; }
  // 10.11 (власник: «для удаленного подключения дисплейной панели должны быть настройки, чтобы данный проект можно было
  // сделать и для другого ha»): адреси й секрет — з налаштувань (меню панелі й HA), не з прошивки. local — «homeassistant.local:8123»
  // (порт типово 8123), remote — «ha.example.com» (https); схема й шлях, якщо вписані, відкидаються. Змінити можна
  // будь-коли: поточний сеанс закривається, і канал піднімається вже з новими.
  void configure(const std::string &local, const std::string &remote, const std::string &secret);
  std::string local_hostport() const;    // «homeassistant.local:8123»
  std::string remote_host() const;       // «ha.example.com»
  bool has_secret() const;
  void set_api_port(uint16_t p) { api_port_ = p; }
  // «удома» — у домашній мережі (тоді канал напряму до HA, інакше через інтернет)
  // Домашня мережа (SSID = home_ssid) — удома, навіть коли HA перезапускається й порт мовчить (10.11 18:22: панель удома
  // на час перезапуску HA відкривала канал через інтернет). Пише головний цикл (on_connect/on_disconnect, раз на 5 с).
  void set_home_wifi(bool v) { home_wifi_.store(v ? 1 : 0); }
  void set_home_wifi_unknown() { home_wifi_.store(-1); }
  int home_wifi() const { return home_wifi_.load(); }
  void set_enabled(bool on) { enabled_.store(on); }
  void set_force_remote(int mode) { force_.store(mode); }   // перевірка з дому: 1 — вдавати «не вдома», 2 — канал до HA по локальній мережі (без TLS)
  int force_remote() const { return force_.load(); }
  bool enabled() const { return enabled_.load(); }
  State state() const { return state_.load(); }
  const char *state_text() const;
  bool remote() const { return state_.load() == State::ONLINE_REMOTE; }
  bool local_ok() const { return local_ok_.load(); }
  // адреса звуку з HA: поза домом — через зовнішню адресу HA
  std::string rewrite_url(const std::string &url) const;
  uint32_t bytes_in() const { return in_.load(); }
  uint32_t bytes_out() const { return out_.load(); }
  uint32_t sessions() const { return sessions_.load(); }      // з'єднань ESPHome, відкритих каналом
  uint32_t stale_in() const { return stale_in_.load(); }      // байтів від HA для вже закритого з'єднання — відкинуто

 protected:
  static void task_(void *arg);
  void run_();
  bool session_(const std::string &url);
  std::string url_home_, url_remote_, secret_, ha_local_, ha_remote_;
  uint16_t api_port_{6053};
  std::atomic<int> home_wifi_{-1};   // 1 — домашня мережа, 0 — інша, −1 — ще не відомо (щойно підключились)
  std::atomic<bool> enabled_{false};
  std::atomic<int> force_{0};
  std::atomic<State> state_{State::OFF};
  std::atomic<bool> home_now_{true};
  // локальний HA відповідає по TCP (перевірка раз на 20 с). Спершу «ні»: удома вирішує домашня мережа, а в чужій
  // канал піднімається одразу, без хвилини очікування трьох невдалих перевірок (було «так» до 10.11)
  std::atomic<bool> local_ok_{false};
  uint32_t probe_ms_{0};
  int probe_fail_{0};
  // Перевірка «чи досяжний домашній HA» — НЕБЛОКУЮЧА (10.11): probe_start_() починає з'єднання, probe_poll_() дивиться
  // результат без очікування (1 — є, 0 — ще ні, −1 — ні). probe_local_() — те саме з очікуванням до 2 с (поза каналом).
  int probe_start_();
  int probe_poll_(int fd);
  bool probe_local_();
  std::atomic<uint32_t> in_{0}, out_{0}, sessions_{0}, stale_in_{0};
  std::string last_err_;
  mutable std::mutex cfg_mu_;            // адреси й секрет: пише головний цикл (configure), читають задача каналу й звук
  std::atomic<bool> reconfig_{false};    // налаштування змінились — закрити поточний сеанс
  State logged_{State::OFF};
};

extern ApiTunnel *global_tunnel;

}  // namespace esphome::api_tunnel
