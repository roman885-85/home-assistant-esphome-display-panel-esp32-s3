#pragma once
// Зв'язок із BMS при слабкому сигналі (03.11.2026: −90…−99 дБм на 4 м, у середньому −94,5 — межа чутливості).
// 1) Потужність передавача Bluetooth — найбільша для ESP32-S3 (+20 дБм; типово +9): BMS краще чує панель.
// 2) Після підключення — довший час до розриву (20 с замість 8): короткий провал сигналу вже не обриває з'єднання.
#include <cstring>
#include <esp_bt.h>
#include <esp_gap_ble_api.h>
#include "esphome/core/log.h"

namespace panel_ble {

inline void max_tx_power() {
  // лише коли контролер уже працює: під час запуску (on_boot) його ще немає — 03.11 це давало падіння й безпечний режим
  if (esp_bt_controller_get_status() != ESP_BT_CONTROLLER_STATUS_ENABLED) return;
  esp_ble_tx_power_set(ESP_BLE_PWR_TYPE_DEFAULT, ESP_PWR_LVL_P20);
  esp_ble_tx_power_set(ESP_BLE_PWR_TYPE_SCAN, ESP_PWR_LVL_P20);
  esp_ble_tx_power_set(ESP_BLE_PWR_TYPE_CONN_HDL0, ESP_PWR_LVL_P20);
  esp_ble_tx_power_set(ESP_BLE_PWR_TYPE_CONN_HDL1, ESP_PWR_LVL_P20);
}

// mac — «AA:BB:CC:DD:EE:02»; timeout — у 10 мс
inline esp_err_t conn_timeout(const char *mac, uint16_t timeout) {
  esp_ble_conn_update_params_t p{};
  unsigned b[6];
  if (sscanf(mac, "%x:%x:%x:%x:%x:%x", &b[0], &b[1], &b[2], &b[3], &b[4], &b[5]) != 6) return ESP_ERR_INVALID_ARG;
  for (int i = 0; i < 6; i++) p.bda[i] = (uint8_t) b[i];
  p.min_int = 7;
  p.max_int = 9;
  p.latency = 0;
  p.timeout = timeout;
  return esp_ble_gap_update_conn_params(&p);
}

inline void relax_conn(const char *mac) {
  esp_ble_conn_update_params_t p{};
  unsigned b[6];
  if (sscanf(mac, "%x:%x:%x:%x:%x:%x", &b[0], &b[1], &b[2], &b[3], &b[4], &b[5]) != 6) return;
  for (int i = 0; i < 6; i++) p.bda[i] = (uint8_t) b[i];
  // інтервали — ті самі, що ставить ESPHome (8,75–11,25 мс): з 50–100 мс JK BMS перестала слати кадри й за пів
  // хвилини відпала (перевірено 03.11) — тож довшим робимо лише час до розриву
  p.min_int = 7;
  p.max_int = 9;
  p.latency = 0;
  p.timeout = 2000;   // 2000 × 10 мс = 20 с (було 8 с)
  esp_err_t e = esp_ble_gap_update_conn_params(&p);
  max_tx_power();
  ESP_LOGI("bms_link", "з'єднання з BMS: розрив після 20 с тиші (було 8), передавач +20 дБм (%s)",
           e == ESP_OK ? "запитано" : esp_err_to_name(e));
}

}  // namespace panel_ble
