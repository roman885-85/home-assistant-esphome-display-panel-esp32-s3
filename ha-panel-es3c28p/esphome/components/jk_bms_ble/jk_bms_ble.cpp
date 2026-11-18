#include "jk_bms_ble.h"
#include "esphome/core/log.h"
#include "esphome/core/helpers.h"
#include <cinttypes>

// Запасний варіант для ESPHome < 2026.10.0
#ifndef ESPHOME_LOG_TAG
#define ESPHOME_LOG_TAG(name, tag) static const char *const name = tag
#endif

namespace esphome::jk_bms_ble {

ESPHOME_LOG_TAG(TAG, "jk_bms_ble");

static constexpr size_t MAX_HEX_DUMP_BYTES = 100;

static void log_hex_chunked(const char *tag, const uint8_t *data, size_t size) {
  char buf[format_hex_pretty_size(100)];
  for (size_t i = 0; i < size; i += 100) {
    size_t len = std::min<size_t>(100, size - i);
    ESP_LOGVV(tag, "  %s", format_hex_pretty_to(buf, sizeof(buf), data + i, len, '.'));
  }
}

static const uint8_t MAX_NO_RESPONSE_COUNT = 10;

static const uint8_t FRAME_VERSION_JK04 = 0x01;
static const uint8_t FRAME_VERSION_JK02_24S = 0x02;
static const uint8_t FRAME_VERSION_JK02_32S = 0x03;

static const uint16_t JK_BMS_SERVICE_UUID = 0xFFE0;
static const uint16_t JK_BMS_CHARACTERISTIC_UUID = 0xFFE1;

static const uint8_t COMMAND_CELL_INFO = 0x96;
static const uint8_t COMMAND_DEVICE_INFO = 0x97;
static const uint8_t COMMAND_LOGBOOK = 0xA1;

static const uint16_t MIN_RESPONSE_SIZE = 300;
static const uint16_t MAX_RESPONSE_SIZE = 384 + 16;

static constexpr const char *const LOGBOOK_CODES[] = {
    "",                                                    // 0x00
    "Boot",                                                // 0x01
    "Shutdown",                                            // 0x02
    "APP close charge",                                    // 0x03
    "APP open charge",                                     // 0x04
    "APP close discharge",                                 // 0x05
    "APP open discharge",                                  // 0x06
    "Remote close charge",                                 // 0x07
    "Remote open charge",                                  // 0x08
    "Remote close discharge",                              // 0x09
    "Remote open discharge",                               // 0x0A
    "MOS over temperature protection",                     // 0x0B
    "MOS over-temperature protection is released",         // 0x0C
    "Abnormal current sensor",                             // 0x0D
    "Abnormal release of current sensor",                  // 0x0E
    "Abnormal coprocessor communication",                  // 0x0F
    "Abnormal cancellation of coprocessor communication",  // 0x10
    "Cell overcharge protection",                          // 0x11
    "Cell overcharge protection is released",              // 0x12
    "Battery overcharge protection",                       // 0x13
    "Battery overcharge protection is released",           // 0x14
    "Charge overcurrent protection",                       // 0x15
    "Charge overcurrent protection is released",           // 0x16
    "Charge short circuit protection",                     // 0x17
    "Charge short circuit protection is released",         // 0x18
    "Charge over temperature protection",                  // 0x19
    "Charge over temperature protection is released",      // 0x1A
    "Charge low temperature protection",                   // 0x1B
    "Charge low temperature protection is released",       // 0x1C
    "Cell undervoltage protection",                        // 0x1D
    "Cell undervoltage protection is released",            // 0x1E
    "Battery undervoltage protection",                     // 0x1F
    "Battery undervoltage protection is released",         // 0x20
    "Discharge overcurrent protection",                    // 0x21
    "Discharge overcurrent protection is released",        // 0x22
    "Discharge short circuit protection",                  // 0x23
    "Discharge short circuit protection released",         // 0x24
    "Discharge over temperature protection",               // 0x25
    "Discharge over-temperature protection is released",   // 0x26
    "Reset Watch-Dog",                                     // 0x27
    "Discharge level 2 short circuit protection",          // 0x28
    "Manually enable the emergency mode",                  // 0x29
    "Manually turn off the emergency mode",                // 0x2A
    "Turn off the emergency mode automatically",           // 0x2B
    "APP to turn it off",                                  // 0x2C
    "Button to turn it off",                               // 0x2D
    "Discharge On Failed",                                 // 0x2E
    "RS485 power off",                                     // 0x2F
    "CAN charge off",                                      // 0x30
    "CAN charge on",                                       // 0x31
    "CAN discharge off",                                   // 0x32
    "CAN discharge on",                                    // 0x33
    "RS485 charge off",                                    // 0x34
    "RS485 charge on",                                     // 0x35
    "RS485 discharge off",                                 // 0x36
    "RS485 discharge on",                                  // 0x37
    "Enter sleep",                                         // 0x38
    "Charge MOS abnormal",                                 // 0x39
    "Discharge MOS abnormal",                              // 0x3A
    "Time calibration",                                    // 0x3B
    "Cells Count Incorrect",                               // 0x3C
    "Button Emergency On",                                 // 0x3D
    "Button Emergency Off",                                // 0x3E
    "Button Forced Heating",                               // 0x3F
    "Discharge OCP II",                                    // 0x40
    "Discharge OCP III",                                   // 0x41
    "SCP Release Failed",                                  // 0x42
    "Factory setting LION",                                // 0x43
    "Factory setting LFP",                                 // 0x44
    "Factory setting LTO",                                 // 0x45
    "Remote Emergency On",                                 // 0x46
    "Remote Emergency Off",                                // 0x47
    "Discharge under temperature protection",              // 0x48
    "Discharge under temperature protection Release",      // 0x49
    "",                                                    // 0x4A
    "",                                                    // 0x4B
    "",                                                    // 0x4C
    "",                                                    // 0x4D
    "",                                                    // 0x4E
    "",                                                    // 0x4F
    "",                                                    // 0x50
    "",                                                    // 0x51
    "",                                                    // 0x52
    "",                                                    // 0x53
    "",                                                    // 0x54
    "",                                                    // 0x55
    "",                                                    // 0x56
    "",                                                    // 0x57
    "",                                                    // 0x58
    "",                                                    // 0x59
    "",                                                    // 0x5A
    "",                                                    // 0x5B
    "",                                                    // 0x5C
    "",                                                    // 0x5D
    "",                                                    // 0x5E
    "",                                                    // 0x5F
    "",                                                    // 0x60
    "",                                                    // 0x61
    "",                                                    // 0x62
    "",                                                    // 0x63
    "Cell 01 over charge protection",                      // 0x64
    "Cell 02 over charge protection",                      // 0x65
    "Cell 03 over charge protection",                      // 0x66
    "Cell 04 over charge protection",                      // 0x67
    "Cell 05 over charge protection",                      // 0x68
    "Cell 06 over charge protection",                      // 0x69
    "Cell 07 over charge protection",                      // 0x6A
    "Cell 08 over charge protection",                      // 0x6B
    "Cell 09 over charge protection",                      // 0x6C
    "Cell 10 over charge protection",                      // 0x6D
    "Cell 11 over charge protection",                      // 0x6E
    "Cell 12 over charge protection",                      // 0x6F
    "Cell 13 over charge protection",                      // 0x70
    "Cell 14 over charge protection",                      // 0x71
    "Cell 15 over charge protection",                      // 0x72
    "Cell 16 over charge protection",                      // 0x73
    "Cell 17 over charge protection",                      // 0x74
    "Cell 18 over charge protection",                      // 0x75
    "Cell 19 over charge protection",                      // 0x76
    "Cell 20 over charge protection",                      // 0x77
    "Cell 21 over charge protection",                      // 0x78
    "Cell 22 over charge protection",                      // 0x79
    "Cell 23 over charge protection",                      // 0x7A
    "Cell 24 over charge protection",                      // 0x7B
    "Cell 25 over charge protection",                      // 0x7C
    "Cell 26 over charge protection",                      // 0x7D
    "Cell 27 over charge protection",                      // 0x7E
    "Cell 28 over charge protection",                      // 0x7F
    "Cell 29 over charge protection",                      // 0x80
    "Cell 30 over charge protection",                      // 0x81
    "Cell 31 over charge protection",                      // 0x82
    "Cell 32 over charge protection",                      // 0x83
    "",                                                    // 0x84
    "",                                                    // 0x85
    "",                                                    // 0x86
    "",                                                    // 0x87
    "",                                                    // 0x88
    "",                                                    // 0x89
    "",                                                    // 0x8A
    "",                                                    // 0x8B
    "",                                                    // 0x8C
    "",                                                    // 0x8D
    "",                                                    // 0x8E
    "",                                                    // 0x8F
    "",                                                    // 0x90
    "",                                                    // 0x91
    "",                                                    // 0x92
    "",                                                    // 0x93
    "",                                                    // 0x94
    "",                                                    // 0x95
    "",                                                    // 0x96
    "",                                                    // 0x97
    "",                                                    // 0x98
    "",                                                    // 0x99
    "",                                                    // 0x9A
    "",                                                    // 0x9B
    "",                                                    // 0x9C
    "",                                                    // 0x9D
    "",                                                    // 0x9E
    "",                                                    // 0x9F
    "",                                                    // 0xA0
    "",                                                    // 0xA1
    "",                                                    // 0xA2
    "",                                                    // 0xA3
    "",                                                    // 0xA4
    "",                                                    // 0xA5
    "",                                                    // 0xA6
    "",                                                    // 0xA7
    "",                                                    // 0xA8
    "",                                                    // 0xA9
    "",                                                    // 0xAA
    "",                                                    // 0xAB
    "",                                                    // 0xAC
    "",                                                    // 0xAD
    "",                                                    // 0xAE
    "",                                                    // 0xAF
    "",                                                    // 0xB0
    "",                                                    // 0xB1
    "",                                                    // 0xB2
    "",                                                    // 0xB3
    "",                                                    // 0xB4
    "",                                                    // 0xB5
    "",                                                    // 0xB6
    "",                                                    // 0xB7
    "",                                                    // 0xB8
    "",                                                    // 0xB9
    "",                                                    // 0xBA
    "",                                                    // 0xBB
    "",                                                    // 0xBC
    "",                                                    // 0xBD
    "",                                                    // 0xBE
    "",                                                    // 0xBF
    "",                                                    // 0xC0
    "",                                                    // 0xC1
    "",                                                    // 0xC2
    "",                                                    // 0xC3
    "",                                                    // 0xC4
    "",                                                    // 0xC5
    "",                                                    // 0xC6
    "",                                                    // 0xC7
    "Cell 01 over discharge protection",                   // 0xC8
    "Cell 02 over discharge protection",                   // 0xC9
    "Cell 03 over discharge protection",                   // 0xCA
    "Cell 04 over discharge protection",                   // 0xCB
    "Cell 05 over discharge protection",                   // 0xCC
    "Cell 06 over discharge protection",                   // 0xCD
    "Cell 07 over discharge protection",                   // 0xCE
    "Cell 08 over discharge protection",                   // 0xCF
    "Cell 09 over discharge protection",                   // 0xD0
    "Cell 10 over discharge protection",                   // 0xD1
    "Cell 11 over discharge protection",                   // 0xD2
    "Cell 12 over discharge protection",                   // 0xD3
    "Cell 13 over discharge protection",                   // 0xD4
    "Cell 14 over discharge protection",                   // 0xD5
    "Cell 15 over discharge protection",                   // 0xD6
    "Cell 16 over discharge protection",                   // 0xD7
    "Cell 17 over discharge protection",                   // 0xD8
    "Cell 18 over discharge protection",                   // 0xD9
    "Cell 19 over discharge protection",                   // 0xDA
    "Cell 20 over discharge protection",                   // 0xDB
    "Cell 21 over discharge protection",                   // 0xDC
    "Cell 22 over discharge protection",                   // 0xDD
    "Cell 23 over discharge protection",                   // 0xDE
    "Cell 24 over discharge protection",                   // 0xDF
    "Cell 25 over discharge protection",                   // 0xE0
    "Cell 26 over discharge protection",                   // 0xE1
    "Cell 27 over discharge protection",                   // 0xE2
    "Cell 28 over discharge protection",                   // 0xE3
    "Cell 29 over discharge protection",                   // 0xE4
    "Cell 30 over discharge protection",                   // 0xE5
    "Cell 31 over discharge protection",                   // 0xE6
    "Cell 32 over discharge protection",                   // 0xE7
    "",                                                    // 0xE8
    "",                                                    // 0xE9
    "",                                                    // 0xEA
    "",                                                    // 0xEB
    "",                                                    // 0xEC
    "",                                                    // 0xED
    "",                                                    // 0xEE
    "",                                                    // 0xEF
    "",                                                    // 0xF0
    "",                                                    // 0xF1
    "",                                                    // 0xF2
    "",                                                    // 0xF3
    "",                                                    // 0xF4
    "",                                                    // 0xF5
    "",                                                    // 0xF6
    "",                                                    // 0xF7
    "",                                                    // 0xF8
    "",                                                    // 0xF9
    "",                                                    // 0xFA
    "",                                                    // 0xFB
    "",                                                    // 0xFC
    "",                                                    // 0xFD
    "",                                                    // 0xFE
    "",                                                    // 0xFF
};

uint8_t crc(const uint8_t data[], const uint16_t len) {
  uint8_t crc = 0;
  for (uint16_t i = 0; i < len; i++) {
    crc = crc + data[i];
  }
  return crc;
}

void JkBmsBle::dump_config() {  // NOLINT(google-readability-function-size,readability-function-size)
  ESP_LOGCONFIG(TAG, "JkBmsBle");

  LOG_BINARY_SENSOR("", "Balancing", this->balancing_binary_sensor_);
  LOG_BINARY_SENSOR("", "Precharging", this->precharging_binary_sensor_);
  LOG_BINARY_SENSOR("", "Charging", this->charging_binary_sensor_);
  LOG_BINARY_SENSOR("", "Discharging", this->discharging_binary_sensor_);
  LOG_BINARY_SENSOR("", "Heating", this->heating_binary_sensor_);
  LOG_BINARY_SENSOR("", "Online Status", this->online_status_binary_sensor_);
  LOG_BINARY_SENSOR("", "Dry Contact 1", this->dry_contact_1_binary_sensor_);
  LOG_BINARY_SENSOR("", "Dry Contact 2", this->dry_contact_2_binary_sensor_);

  LOG_SENSOR("", "Minimum Cell Voltage", this->min_cell_voltage_sensor_);
  LOG_SENSOR("", "Maximum Cell Voltage", this->max_cell_voltage_sensor_);
  LOG_SENSOR("", "Minimum Voltage Cell", this->min_voltage_cell_sensor_);
  LOG_SENSOR("", "Maximum Voltage Cell", this->max_voltage_cell_sensor_);
  LOG_SENSOR("", "Delta Cell Voltage", this->delta_cell_voltage_sensor_);
  LOG_SENSOR("", "Average Cell Voltage", this->average_cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 1", this->cells_[0].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 2", this->cells_[1].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 3", this->cells_[2].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 4", this->cells_[3].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 5", this->cells_[4].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 6", this->cells_[5].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 7", this->cells_[6].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 8", this->cells_[7].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 9", this->cells_[8].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 10", this->cells_[9].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 11", this->cells_[10].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 12", this->cells_[11].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 13", this->cells_[12].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 14", this->cells_[13].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 15", this->cells_[14].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 16", this->cells_[15].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 17", this->cells_[16].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 18", this->cells_[17].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 19", this->cells_[18].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 20", this->cells_[19].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 21", this->cells_[20].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 22", this->cells_[21].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 23", this->cells_[22].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 24", this->cells_[23].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 25", this->cells_[24].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 26", this->cells_[25].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 27", this->cells_[26].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 28", this->cells_[27].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 29", this->cells_[28].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 30", this->cells_[29].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 31", this->cells_[30].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Voltage 32", this->cells_[31].cell_voltage_sensor_);
  LOG_SENSOR("", "Cell Resistance 1", this->cells_[0].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 2", this->cells_[1].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 3", this->cells_[2].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 4", this->cells_[3].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 5", this->cells_[4].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 6", this->cells_[5].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 7", this->cells_[6].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 8", this->cells_[7].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 9", this->cells_[8].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 10", this->cells_[9].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 11", this->cells_[10].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 12", this->cells_[11].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 13", this->cells_[12].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 14", this->cells_[13].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 15", this->cells_[14].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 16", this->cells_[15].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 17", this->cells_[16].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 18", this->cells_[17].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 19", this->cells_[18].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 20", this->cells_[19].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 21", this->cells_[20].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 22", this->cells_[21].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 23", this->cells_[22].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 24", this->cells_[23].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 25", this->cells_[24].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 26", this->cells_[25].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 27", this->cells_[26].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 28", this->cells_[27].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 29", this->cells_[28].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 30", this->cells_[29].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 31", this->cells_[30].cell_resistance_sensor_);
  LOG_SENSOR("", "Cell Resistance 32", this->cells_[31].cell_resistance_sensor_);
  LOG_SENSOR("", "Total Voltage", this->total_voltage_sensor_);
  LOG_SENSOR("", "Current", this->current_sensor_);
  LOG_SENSOR("", "Power", this->power_sensor_);
  LOG_SENSOR("", "Charging Power", this->charging_power_sensor_);
  LOG_SENSOR("", "Discharging Power", this->discharging_power_sensor_);
  LOG_SENSOR("", "Mosfet Temperature", this->mosfet_temperature_sensor_);
  LOG_SENSOR("", "Temperature Sensor 1", this->temperatures_[0].temperature_sensor_);
  LOG_SENSOR("", "Temperature Sensor 2", this->temperatures_[1].temperature_sensor_);
  LOG_SENSOR("", "Temperature Sensor 3", this->temperatures_[2].temperature_sensor_);
  LOG_SENSOR("", "Temperature Sensor 4", this->temperatures_[3].temperature_sensor_);
  LOG_SENSOR("", "Temperature Sensor 5", this->temperatures_[4].temperature_sensor_);
  LOG_SENSOR("", "Balancer Status Bitmask", this->balancer_status_bitmask_sensor_);
  LOG_SENSOR("", "State Of Charge", this->state_of_charge_sensor_);
  LOG_SENSOR("", "State Of Health", this->state_of_health_sensor_);
  LOG_SENSOR("", "Capacity Remaining", this->capacity_remaining_sensor_);
  LOG_SENSOR("", "Full Charge Capacity", this->full_charge_capacity_sensor_);
  LOG_SENSOR("", "Charging Cycles", this->charging_cycles_sensor_);
  LOG_SENSOR("", "Total Charging Cycle Capacity", this->total_charging_cycle_capacity_sensor_);
  LOG_SENSOR("", "Total Runtime", this->total_runtime_sensor_);
  LOG_SENSOR("", "Power On Count", this->power_on_count_sensor_);
  LOG_SENSOR("", "Heating Current", this->heating_current_sensor_);
  LOG_SENSOR("", "Balancing Current", this->balancing_current_sensor_);
  LOG_SENSOR("", "Emergency Time Countdown", this->emergency_time_countdown_sensor_);
  LOG_SENSOR("", "Charge Status ID", this->charge_status_id_sensor_);
  LOG_SENSOR("", "Charge Status Time Elapsed", this->charge_status_time_elapsed_sensor_);
  LOG_SENSOR("", "Battery Type ID", this->battery_type_id_sensor_);
  LOG_SENSOR("", "Device Address", this->device_address_sensor_);

  LOG_TEXT_SENSOR("", "Balancer Status", this->balancer_status_text_sensor_);
  LOG_TEXT_SENSOR("", "Total Runtime Formatted", this->total_runtime_formatted_text_sensor_);
  LOG_TEXT_SENSOR("", "Errors", this->errors_text_sensor_);
  LOG_TEXT_SENSOR("", "Errors Bitmask Hex", this->errors_bitmask_hex_text_sensor_);
  LOG_TEXT_SENSOR("", "Charge Status", this->charge_status_text_sensor_);
  LOG_TEXT_SENSOR("", "Software Version", this->software_version_text_sensor_);
  LOG_TEXT_SENSOR("", "Hardware Version", this->hardware_version_text_sensor_);
  LOG_TEXT_SENSOR("", "Battery Type", this->battery_type_text_sensor_);
  LOG_TEXT_SENSOR("", "Device Model", this->device_model_text_sensor_);
  LOG_TEXT_SENSOR("", "Device Name", this->device_name_text_sensor_);
  LOG_TEXT_SENSOR("", "Manufacturing Date", this->manufacturing_date_text_sensor_);
  LOG_TEXT_SENSOR("", "Serial Number", this->serial_number_text_sensor_);
}

#ifdef USE_ESP32
void JkBmsBle::gattc_event_handler(esp_gattc_cb_event_t event, esp_gatt_if_t gattc_if,
                                   esp_ble_gattc_cb_param_t *param) {
  switch (event) {
    case ESP_GATTC_OPEN_EVT: {
      break;
    }
    case ESP_GATTC_DISCONNECT_EVT: {
      this->node_state = espbt::ClientState::IDLE;
      this->status_notification_received_ = false;

      if (this->notify_handle_ != 0) {
        auto status = esp_ble_gattc_unregister_for_notify(this->parent()->get_gattc_if(),
                                                          this->parent()->get_remote_bda(), this->notify_handle_);
        if (status) {
          ESP_LOGW(TAG, "esp_ble_gattc_unregister_for_notify failed, status=%d", status);
        }
      }
      this->notify_handle_ = 0;
      this->char_handle_ = 0;

      this->frame_buffer_.clear();

      break;
    }
    case ESP_GATTC_SEARCH_CMPL_EVT: {
      auto *chr = this->parent_->get_characteristic(JK_BMS_SERVICE_UUID, JK_BMS_CHARACTERISTIC_UUID);
      if (chr == nullptr) {
        ESP_LOGE(TAG, "[%s] No control service found at device, not an JK BMS..?", this->parent_->address_str());
        break;
      }

      // Сервіси й характеристики старого модуля BLE (C8:47:8C:XX:XX:XX)
      //
      // Found device at MAC address [AA:BB:CC:DD:EE:03]
      // Attempting BLE connection to aa:bb:cc:dd:ee:03
      // Service UUID: 0x1800
      //   start_handle: 0x1  end_handle: 0x9
      //  characteristic 0x2A00, handle 0x3, properties 0xa
      //  characteristic 0x2A01, handle 0x5, properties 0xa
      //  characteristic 0x2A02, handle 0x7, properties 0x2
      //  characteristic 0x2A04, handle 0x9, properties 0x2
      // Service UUID: 0x1801
      //   start_handle: 0xa  end_handle: 0xd
      //  characteristic 0x2A05, handle 0xc, properties 0x22
      // Service UUID: 0xFFE0
      //   start_handle: 0xe  end_handle: 0x13
      //  characteristic 0xFFE2, handle 0x10, properties 0x4
      //  characteristic 0xFFE1, handle 0x12, properties 0x1c
      // Service UUID: 0x180A
      //   start_handle: 0x14  end_handle: 0x26
      //  characteristic 0x2A29, handle 0x16, properties 0x2
      //  characteristic 0x2A24, handle 0x18, properties 0x2
      //  characteristic 0x2A25, handle 0x1a, properties 0x2
      //  characteristic 0x2A27, handle 0x1c, properties 0x2
      //  characteristic 0x2A26, handle 0x1e, properties 0x2
      //  characteristic 0x2A28, handle 0x20, properties 0x2
      //  characteristic 0x2A23, handle 0x22, properties 0x2
      //  characteristic 0x2A2A, handle 0x24, properties 0x2
      //  characteristic 0x2A50, handle 0x26, properties 0x2
      // Service UUID: 0x180F
      //   start_handle: 0x27  end_handle: 0x2a
      //  characteristic 0x2A19, handle 0x29, properties 0x12
      // Service UUID: F000FFC0-0451-4000-B000-000000000000
      //   start_handle: 0x2b  end_handle: 0x33
      //  characteristic F000FFC1-0451-4000-B000-000000000000, handle 0x2d, properties 0x1c
      //  characteristic F000FFC2-0451-4000-B000-000000000000, handle 0x31, properties 0x1c

      // Сервіси й характеристики нового модуля BLE (20:21:11:XX:XX:XX)
      //
      // Found device at MAC address [AA:BB:CC:DD:EE:04]
      // Attempting BLE connection to aa:bb:cc:dd:ee:04
      // Service UUID: 0xFFE0
      //   start_handle: 0x1  end_handle: 0xffff
      //  characteristic 0xFFE1, handle 0x3, properties 0xc
      //  characteristic 0xFFE1, handle 0x5, properties 0x12
      //    descriptor 0x2902, handle 0x6
      this->char_handle_ = chr->handle;
      this->notify_handle_ = (chr->handle == 0x03) ? 0x05 : chr->handle;

      auto status = esp_ble_gattc_register_for_notify(this->parent()->get_gattc_if(), this->parent()->get_remote_bda(),
                                                      this->notify_handle_);
      if (status) {
        ESP_LOGW(TAG, "esp_ble_gattc_register_for_notify failed, status=%d", status);
      }
      break;
    }
    case ESP_GATTC_REG_FOR_NOTIFY_EVT: {
      this->node_state = espbt::ClientState::ESTABLISHED;
      this->status_notification_received_ = false;

      ESP_LOGI(TAG, "Request device info");
      this->write_register(COMMAND_DEVICE_INFO, 0x00000000, 0x00);

      break;
    }
    case ESP_GATTC_NOTIFY_EVT: {
      if (param->notify.handle != this->notify_handle_)
        break;

      char hex_buf[format_hex_pretty_size(MAX_HEX_DUMP_BYTES)];
      ESP_LOGVV(TAG, "Notification received: %s",
                format_hex_pretty_to(hex_buf, param->notify.value, param->notify.value_len, '.'));

      this->assemble(param->notify.value, param->notify.value_len);

      break;
    }
    default:
      break;
  }
}

void JkBmsBle::update() {
  this->track_online_status_();
  if (this->node_state != espbt::ClientState::ESTABLISHED) {
    ESP_LOGW(TAG, "[%s] Not connected", this->parent_->address_str());
    return;
  }

  if (!this->status_notification_received_) {
    ESP_LOGI(TAG, "Request status notification");
    this->write_register(COMMAND_CELL_INFO, 0x00000000, 0x00);
  }
}

bool JkBmsBle::write_register(uint8_t address, uint32_t value, uint8_t length) {
  auto frame = build_frame(address, value, length);

  char hex_buf[format_hex_pretty_size(MAX_HEX_DUMP_BYTES)];
  ESP_LOGD(TAG, "Write register: %s", format_hex_pretty_to(hex_buf, frame, '.'));
  auto status =
      esp_ble_gattc_write_char(this->parent_->get_gattc_if(), this->parent_->get_conn_id(), this->char_handle_,
                               frame.size(), frame.data(), ESP_GATT_WRITE_TYPE_NO_RSP, ESP_GATT_AUTH_REQ_NONE);

  if (status) {
    ESP_LOGW(TAG, "[%s] esp_ble_gattc_write_char failed, status=%d", this->parent_->address_str(), status);
  }

  return (status == 0);
}

#else

void JkBmsBle::update() {}

#endif  // USE_ESP32

std::array<uint8_t, 20> JkBmsBle::build_frame(uint8_t address, uint32_t value, uint8_t length) {
  std::array<uint8_t, 20> frame{};
  frame[0] = 0xAA;     // стартова послідовність
  frame[1] = 0x55;     // стартова послідовність
  frame[2] = 0x90;     // стартова послідовність
  frame[3] = 0xEB;     // стартова послідовність
  frame[4] = address;  // регістр зберігання (holding register)
  frame[5] = length;   // розмір значення в байтах
  frame[6] = value >> 0;
  frame[7] = value >> 8;
  frame[8] = value >> 16;
  frame[9] = value >> 24;
  frame[19] = crc(frame.data(), frame.size() - 1);
  return frame;
}

uint32_t JkBmsBle::encode_jk04_payload(float value, uint8_t len, float factor) {
  if (len == 4) {
    uint32_t bits;
    memcpy(&bits, &value, sizeof(bits));
    return bits;
  }
  return (uint32_t) (int32_t) (value * factor);
}

// TODO: збирати кадри не потрібно, якщо MTU можна збільшити до > 320 байтів
void JkBmsBle::assemble(const uint8_t *data, uint16_t length) {
  if (this->frame_buffer_.size() > MAX_RESPONSE_SIZE) {
    ESP_LOGW(TAG, "Frame dropped because of invalid length");
    this->frame_buffer_.clear();
  }

  // Очищаємо буфер на кожній преамбулі
  if (length >= 4 && data[0] == 0x55 && data[1] == 0xAA && data[2] == 0xEB && data[3] == 0x90) {
    this->frame_buffer_.clear();
  }

  this->frame_buffer_.insert(this->frame_buffer_.end(), data, data + length);

  if (this->frame_buffer_.size() >= MIN_RESPONSE_SIZE) {
    const uint8_t *raw = &this->frame_buffer_[0];
    // Навіть якщо кадр має 320 байтів, контрольна сума (CRC) стоїть на позиції 300, перед 0xAA 0x55 0x90 0xEB
    const uint16_t frame_size = 300;  // this->frame_buffer_.size();

    uint8_t computed_crc = crc(raw, frame_size - 1);
    uint8_t remote_crc = raw[frame_size - 1];
    if (computed_crc != remote_crc) {
      ESP_LOGW(TAG, "CRC check failed! 0x%02X != 0x%02X", computed_crc, remote_crc);
      this->frame_buffer_.clear();
      return;
    }

    std::vector<uint8_t> data(this->frame_buffer_.begin(), this->frame_buffer_.end());

    this->decode_(data);
    this->frame_buffer_.clear();
  }
}

void JkBmsBle::decode_(const std::vector<uint8_t> &data) {
  this->reset_online_status_tracker_();

  uint8_t frame_type = data[4];
  switch (frame_type) {
    case 0x01:
      if (this->protocol_version_ == PROTOCOL_VERSION_JK04) {
        this->decode_jk04_settings_(data);
      } else {
        this->decode_jk02_settings_(data);
      }
      break;
    case 0x02:
      if (this->protocol_version_ == PROTOCOL_VERSION_JK04) {
        this->decode_jk04_cell_info_(data);
      } else {
        this->decode_jk02_cell_info_(data);
      }
      break;
    case 0x03:
      this->decode_device_info_(data);
      break;
    case 0x05:
      this->decode_logbook_(data);
      break;
    default:
      ESP_LOGW(TAG, "Unsupported message type (0x%02X)", data[4]);
  }
}

void JkBmsBle::decode_jk02_cell_info_(const std::vector<uint8_t> &data) {
  auto jk_get_16bit = [&](size_t i) -> uint16_t { return (uint16_t(data[i + 1]) << 8) | (uint16_t(data[i + 0]) << 0); };
  auto jk_get_32bit = [&](size_t i) -> uint32_t {
    return (uint32_t(jk_get_16bit(i + 2)) << 16) | (uint32_t(jk_get_16bit(i + 0)) << 0);
  };

  const uint32_t now = millis();
  if (this->last_cell_info_ != 0 && now - this->last_cell_info_ < this->throttle_) {
    return;
  }
  this->last_cell_info_ = now;

  uint8_t frame_version = FRAME_VERSION_JK02_24S;
  uint8_t offset = 0;
  if (this->protocol_version_ == PROTOCOL_VERSION_JK02_32S) {
    frame_version = FRAME_VERSION_JK02_32S;
    offset = 16;
  }

  ESP_LOGI(TAG, "Cell info frame (version %d, %zu bytes) received", frame_version, data.size());
  log_hex_chunked(TAG, data.data(), data.size());

  // 6 прикладів відповідей (128+128+44 = 300 байтів на кадр)
  //
  //
  // 55.AA.EB.90.02.8C.FF.0C.01.0D.01.0D.FF.0C.01.0D.01.0D.FF.0C.01.0D.01.0D.01.0D.01.0D.FF.0C.01.0D.01.0D.01.0D.01.0D.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.FF.FF.00.00.00.0D.00.00.00.00.9D.01.96.01.8C.01.87.01.84.01.84.01.83.01.84.01.85.01.81.01.83.01.86.01.82.01.82.01.83.01.85.01.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.03.D0.00.00.00.00.00.00.00.00
  // 00.00.BE.00.BF.00.D2.00.00.00.00.00.00.54.8E.0B.01.00.68.3C.01.00.00.00.00.00.3D.04.00.00.64.00.79.04.CA.03.10.00.01.01.AA.06.00.00.00.00.00.00.00.00.00.00.00.00.07.00.01.00.00.00.D5.02.00.00.00.00.AE.D6.3B.40.00.00.00.00.58.AA.FD.FF.00.00.00.01.00.02.00.00.EC.E6.4F.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00
  // 00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.CD
  //
  // 55.AA.EB.90.02.8D.FF.0C.01.0D.01.0D.01.0D.01.0D.01.0D.FF.0C.01.0D.01.0D.01.0D.FF.0C.FF.0C.01.0D.01.0D.01.0D.01.0D.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.FF.FF.00.00.00.0D.00.00.00.00.9D.01.96.01.8C.01.87.01.84.01.84.01.83.01.84.01.85.01.81.01.83.01.86.01.82.01.82.01.83.01.85.01.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.04.D0.00.00.00.00.00.00.00.00
  // 00.00.BE.00.BF.00.D2.00.00.00.00.00.00.54.8E.0B.01.00.68.3C.01.00.00.00.00.00.3D.04.00.00.64.00.79.04.CA.03.10.00.01.01.AA.06.00.00.00.00.00.00.00.00.00.00.00.00.07.00.01.00.00.00.D5.02.00.00.00.00.AE.D6.3B.40.00.00.00.00.58.AA.FD.FF.00.00.00.01.00.02.00.00.F0.E6.4F.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00
  // 00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.D3
  //
  // 55.AA.EB.90.02.8E.FF.0C.01.0D.01.0D.FF.0C.01.0D.01.0D.FF.0C.01.0D.01.0D.01.0D.FF.0C.FF.0C.01.0D.01.0D.01.0D.01.0D.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.FF.FF.00.00.00.0D.00.00.00.00.9D.01.96.01.8C.01.87.01.84.01.84.01.83.01.84.01.85.01.81.01.83.01.86.01.82.01.82.01.83.01.85.01.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.04.D0.00.00.00.00.00.00.00.00
  // 00.00.BE.00.BF.00.D2.00.00.00.00.00.00.54.8E.0B.01.00.68.3C.01.00.00.00.00.00.3D.04.00.00.64.00.79.04.CA.03.10.00.01.01.AA.06.00.00.00.00.00.00.00.00.00.00.00.00.07.00.01.00.00.00.D5.02.00.00.00.00.AE.D6.3B.40.00.00.00.00.58.AA.FD.FF.00.00.00.01.00.02.00.00.F5.E6.4F.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00
  // 00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.D6
  //
  // 55.AA.EB.90.02.91.FF.0C.FF.0C.01.0D.FF.0C.01.0D.01.0D.FF.0C.01.0D.01.0D.01.0D.01.0D.FF.0C.01.0D.01.0D.01.0D.01.0D.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.FF.FF.00.00.00.0D.00.00.00.00.9D.01.96.01.8C.01.87.01.84.01.84.01.83.01.84.01.85.01.81.01.83.01.86.01.82.01.82.01.83.01.85.01.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.01.D0.00.00.00.00.00.00.00.00
  // 00.00.BF.00.C0.00.D2.00.00.00.00.00.00.54.8E.0B.01.00.68.3C.01.00.00.00.00.00.3D.04.00.00.64.00.79.04.CC.03.10.00.01.01.AA.06.00.00.00.00.00.00.00.00.00.00.00.00.07.00.01.00.00.00.D5.02.00.00.00.00.AE.D6.3B.40.00.00.00.00.58.AA.FD.FF.00.00.00.01.00.02.00.00.01.E7.4F.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00
  // 00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.E7
  //
  // 55.AA.EB.90.02.92.01.0D.01.0D.01.0D.01.0D.01.0D.01.0D.FF.0C.01.0D.01.0D.01.0D.01.0D.FF.0C.01.0D.01.0D.01.0D.01.0D.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.FF.FF.00.00.00.0D.00.00.00.00.9D.01.96.01.8C.01.87.01.84.01.84.01.83.01.84.01.85.01.81.01.83.01.86.01.82.01.82.01.83.01.85.01.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.03.D0.00.00.00.00.00.00.00.00
  // 00.00.BF.00.C0.00.D2.00.00.00.00.00.00.54.8E.0B.01.00.68.3C.01.00.00.00.00.00.3D.04.00.00.64.00.79.04.CC.03.10.00.01.01.AA.06.00.00.00.00.00.00.00.00.00.00.00.00.07.00.01.00.00.00.D5.02.00.00.00.00.AE.D6.3B.40.00.00.00.00.58.AA.FD.FF.00.00.00.01.00.02.00.00.06.E7.4F.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00
  // 00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.F8
  //
  // 55.AA.EB.90.02.93.FF.0C.01.0D.01.0D.01.0D.01.0D.01.0D.FF.0C.01.0D.01.0D.01.0D.FF.0C.FF.0C.01.0D.01.0D.01.0D.01.0D.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.FF.FF.00.00.00.0D.00.00.00.00.9D.01.96.01.8C.01.87.01.84.01.84.01.83.01.84.01.85.01.81.01.83.01.86.01.82.01.82.01.83.01.85.01.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.04.D0.00.00.00.00.00.00.00.00
  // 00.00.BE.00.C0.00.D2.00.00.00.00.00.00.54.8E.0B.01.00.68.3C.01.00.00.00.00.00.3D.04.00.00.64.00.79.04.CD.03.10.00.01.01.AA.06.00.00.00.00.00.00.00.00.00.00.00.00.07.00.01.00.00.00.D5.02.00.00.00.00.AE.D6.3B.40.00.00.00.00.58.AA.FD.FF.00.00.00.01.00.02.00.00.0A.E7.4F.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00
  // 00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.00.F8
  //
  // Байт Довж Корисне навантаження   Вміст                Коеф.       Одиниця     Приклад значення
  // 0     2   0x55 0xAA 0xEB 0x90    Заголовок
  // 4     1   0x02                   Тип запису
  // 5     1   0x8C                   Лічильник кадрів
  // 6     2   0xFF 0x0C              Напруга комірки 01    0.001        V
  // 8     2   0x01 0x0D              Напруга комірки 02    0.001        V
  // 10    2   0x01 0x0D              Напруга комірки 03    0.001        V
  // ...
  uint8_t cells = 24 + (offset / 2);
  uint8_t cells_enabled = 0;
  float min_cell_voltage = 100.0f;
  float max_cell_voltage = -100.0f;
  float average_cell_voltage = 0.0f;
  uint8_t min_voltage_cell = 0;
  uint8_t max_voltage_cell = 0;
  for (uint8_t i = 0; i < cells; i++) {
    float cell_voltage = (float) jk_get_16bit(i * 2 + 6) * 0.001f;
    float cell_resistance = (float) jk_get_16bit(i * 2 + 64 + offset) * 0.001f;
    if (cell_voltage > 0) {
      average_cell_voltage = average_cell_voltage + cell_voltage;
      cells_enabled++;
    }
    if (cell_voltage > 0 && cell_voltage < min_cell_voltage) {
      min_cell_voltage = cell_voltage;
      min_voltage_cell = i + 1;
    }
    if (cell_voltage > max_cell_voltage) {
      max_cell_voltage = cell_voltage;
      max_voltage_cell = i + 1;
    }
    this->publish_state_(this->cells_[i].cell_voltage_sensor_, cell_voltage);
    this->publish_state_(this->cells_[i].cell_resistance_sensor_, cell_resistance);
  }
  average_cell_voltage = average_cell_voltage / cells_enabled;

  this->publish_state_(this->min_cell_voltage_sensor_, min_cell_voltage);
  this->publish_state_(this->max_cell_voltage_sensor_, max_cell_voltage);
  this->publish_state_(this->max_voltage_cell_sensor_, (float) max_voltage_cell);
  this->publish_state_(this->min_voltage_cell_sensor_, (float) min_voltage_cell);
  this->publish_state_(this->delta_cell_voltage_sensor_, max_cell_voltage - min_cell_voltage);
  this->publish_state_(this->average_cell_voltage_sensor_, average_cell_voltage);

  // 54    4   0xFF 0xFF 0x00 0x00    Бітова маска увімкнених комірок
  //           0x0F 0x00 0x00 0x00    4 увімкнені комірки
  //           0xFF 0x00 0x00 0x00    8 увімкнених комірок
  //           0xFF 0x0F 0x00 0x00    12 увімкнених комірок
  //           0xFF 0x1F 0x00 0x00    13 увімкнених комірок
  //           0xFF 0xFF 0x00 0x00    16 увімкнених комірок
  //           0xFF 0xFF 0xFF 0x00    24 увімкнені комірки
  //           0xFF 0xFF 0xFF 0xFF    32 увімкнені комірки
  ESP_LOGV(TAG, "Enabled cells bitmask: 0x%02X 0x%02X 0x%02X 0x%02X", data[54 + offset], data[55 + offset],
           data[56 + offset], data[57 + offset]);

  // 58    2   0x00 0x0D              Сер. напруга комірок  0.001        V
  // this->publish_state_(this->average_cell_voltage_sensor_, (float) jk_get_16bit(58 + offset) * 0.001f);

  // 60    2   0x00 0x00              Різн. напруг комірок  0.001        V
  // this->publish_state_(this->delta_cell_voltage_sensor_, (float) jk_get_16bit(60 + offset) * 0.001f);

  // 62    1   0x00                   Комірка з макс. U     1
  // this->publish_state_(this->max_voltage_cell_sensor_, (float) data[62 + offset] + 1);

  // 63    1   0x00                   Комірка з мін. U      1
  // this->publish_state_(this->min_voltage_cell_sensor_, (float) data[63 + offset] + 1);

  // 64    2   0x9D 0x01              Опір комірки 01       0.001        Ohm
  // 66    2   0x96 0x01              Опір комірки 02       0.001        Ohm
  // 68    2   0x8C 0x01              Опір комірки 03       0.001        Ohm
  // ...
  // 110   2   0x00 0x00              Опір комірки 24       0.001        Ohm

  offset = offset * 2;

  // 112   2   0x00 0x00              Unknown112
  if (frame_version == FRAME_VERSION_JK02_32S) {
    this->publish_state_(this->mosfet_temperature_sensor_, (float) ((int16_t) jk_get_16bit(112 + offset)) * 0.1f);
  } else {
    ESP_LOGD(TAG, "Unknown112: 0x%02X 0x%02X", data[112 + offset], data[113 + offset]);
  }

  // 114   4   0x00 0x00 0x00 0x00    Бітова маска попереджень про опір проводів (по біту на кожну комірку / провід)
  ESP_LOGD(TAG, "Wire resistance warning bitmask: 0x%02X 0x%02X 0x%02X 0x%02X", data[114 + offset], data[115 + offset],
           data[116 + offset], data[117 + offset]);

  // 118   4   0x03 0xD0 0x00 0x00    Напруга батареї       0.001        V
  float total_voltage = (float) jk_get_32bit(118 + offset) * 0.001f;
  this->publish_state_(this->total_voltage_sensor_, total_voltage);

  // 122   4   0x00 0x00 0x00 0x00    Потужність батареї    0.001        W
  // 126   4   0x00 0x00 0x00 0x00    Струм заряду          0.001        A
  float current = (float) ((int32_t) jk_get_32bit(126 + offset)) * 0.001f;
  this->publish_state_(this->current_sensor_, current);

  // Байт 122 не використовуємо, бо значення в ньому беззнакове
  // float power = (float) ((int32_t) jk_get_32bit(122 + offset)) * 0.001f;
  float power = total_voltage * current;
  this->publish_state_(this->power_sensor_, power);
  this->publish_state_(this->charging_power_sensor_, std::max(0.0f, power));               // 500W vs 0W -> 500W
  this->publish_state_(this->discharging_power_sensor_, std::abs(std::min(0.0f, power)));  // -500W vs 0W -> 500W

  // 130   2   0xBE 0x00              Датчик температури 1  0.1          °C
  this->publish_state_(this->temperatures_[0].temperature_sensor_,
                       (float) ((int16_t) jk_get_16bit(130 + offset)) * 0.1f);

  // 132   2   0xBF 0x00              Датчик температури 2  0.1          °C
  this->publish_state_(this->temperatures_[1].temperature_sensor_,
                       (float) ((int16_t) jk_get_16bit(132 + offset)) * 0.1f);

  // 134   2   0xD2 0x00              Температура MOSFET    0.1          °C
  if (frame_version == FRAME_VERSION_JK02_32S) {
    // 166-169: бітова маска помилок, 32-бітна, little-endian
    uint32_t raw_errors_bitmask = jk_get_32bit(134 + offset);
    this->publish_state_(this->errors_bitmask_hex_text_sensor_, this->to_hex_string_(raw_errors_bitmask));
    this->publish_state_(this->errors_text_sensor_,
                         this->error_bits_to_string_(raw_errors_bitmask, this->errors_jk02_table_, 32));
  } else {
    this->publish_state_(this->mosfet_temperature_sensor_, (float) ((int16_t) jk_get_16bit(134 + offset)) * 0.1f);
  }

  // 136-137: бітова маска помилок (лише JK02_24S), 16-бітна, little-endian
  // JK02_32S розширює її до 32 бітів за зсувом 134; старші 16 бітів тут недоступні.
  if (frame_version != FRAME_VERSION_JK02_32S) {
    uint32_t raw_errors_bitmask = jk_get_16bit(136 + offset);
    this->publish_state_(this->errors_bitmask_hex_text_sensor_, this->to_hex_string_(raw_errors_bitmask));
    this->publish_state_(this->errors_text_sensor_,
                         this->error_bits_to_string_(raw_errors_bitmask, this->errors_jk02_table_, 16));
  }

  // 138   2   0x00 0x00              Струм балансування   0.001         A
  this->publish_state_(this->balancing_current_sensor_, (float) ((int16_t) jk_get_16bit(138 + offset)) * 0.001f);

  // 140   1   0x00                   Дія балансира                      0x00: вимкнено
  //                                                                     0x01: балансир заряджає
  //                                                                     0x02: балансир розряджає
  this->publish_state_(this->balancer_status_bitmask_sensor_, (data[140 + offset]));
  this->publish_state_(this->balancing_binary_sensor_, (data[140 + offset] != 0x00));
  this->publish_state_(this->balancer_status_text_sensor_, (data[140 + offset] != 0x00) ? "Balancing" : "Idle");
  ESP_LOGD(TAG, "Balancing indicator (legacy): %s", YESNO(data[140 + offset] != 0x00));

  // 141   1   0x54                   Заряд (SoC)          1.0           %
  this->publish_state_(this->state_of_charge_sensor_, (float) data[141 + offset]);

  // 142   4   0x8E 0x0B 0x01 0x00    Capacity_Remain      0.001         Ah
  this->publish_state_(this->capacity_remaining_sensor_, (float) jk_get_32bit(142 + offset) * 0.001f);

  // 146   4   0x68 0x3C 0x01 0x00    Nominal_Capacity     0.001         Ah
  this->publish_state_(this->full_charge_capacity_sensor_, (float) jk_get_32bit(146 + offset) * 0.001f);

  // 150   4   0x00 0x00 0x00 0x00    Cycle_Count          1.0
  this->publish_state_(this->charging_cycles_sensor_, (float) jk_get_32bit(150 + offset));

  // 154   4   0x3D 0x04 0x00 0x00    Cycle_Capacity       0.001         Ah
  this->publish_state_(this->total_charging_cycle_capacity_sensor_, (float) jk_get_32bit(154 + offset) * 0.001f);

  // 158   1   0x64                   SOH                  1.0           %
  this->publish_state_(this->state_of_health_sensor_, (float) data[158 + offset]);

  // 159   1   0x00                   Попередній заряд
  ESP_LOGD(TAG, "Precharge: %s", ONOFF(data[159 + offset]));

  // 160   2   0x79 0x04              Тривога користувача
  ESP_LOGD(TAG, "User alarm: 0x%02X 0x%02X (always 0xC5 0x09?)", data[160 + offset], data[161 + offset]);

  // 162   4   0xCA 0x03 0x10 0x00    Загальний час роботи в секундах    s
  this->publish_state_(this->total_runtime_sensor_, (float) jk_get_32bit(162 + offset));
  this->publish_state_(this->total_runtime_formatted_text_sensor_, format_total_runtime_(jk_get_32bit(162 + offset)));

  // 166   1   0x01                   Ключ (MOSFET) заряду увімкнено               0x00: вимкнено, 0x01: увімкнено
  this->publish_state_(this->charging_binary_sensor_, (bool) data[166 + offset]);

  // 167   1   0x01                   Ключ (MOSFET) розряду увімкнено              0x00: вимкнено, 0x01: увімкнено
  this->publish_state_(this->discharging_binary_sensor_, (bool) data[167 + offset]);

  // 168   1   0x01                   Триває попередній заряд                      0x00: вимкнено, 0x01: увімкнено
  this->publish_state_(this->precharging_binary_sensor_, (bool) data[168 + offset]);

  // 169   1   0x01                   Балансир працює                              0x00: вимкнено, 0x01: увімкнено
  // this->publish_state_(this->balancing_binary_sensor_, (bool) data[169 + offset]);
  ESP_LOGD(TAG, "Balancing indicator (new): %s", YESNO((bool) data[169 + offset]));

  ESP_LOGD(TAG, "Discharge overcurrent protection release timer: %d", jk_get_16bit(170 + offset));
  ESP_LOGD(TAG, "Discharge short circuit protection release timer: %d", jk_get_16bit(172 + offset));
  ESP_LOGD(TAG, "Charge overcurrent protection release timer: %d", jk_get_16bit(174 + offset));
  ESP_LOGD(TAG, "Charge short circuit protection release timer: %d", jk_get_16bit(176 + offset));
  ESP_LOGD(TAG, "Undervoltage protection release timer: %d", jk_get_16bit(178 + offset));
  ESP_LOGD(TAG, "Overvoltage protection release timer: %d", jk_get_16bit(180 + offset));
  ESP_LOGD(TAG, "Temperature sensor presence bitmask: 0x%02X", data[182 + offset]);
  // Біт встановлено = датчик є (офіційна документація каже "absent", але реальні пристрої показують протилежне)
  // Невикористані входи теж повертають 1, тож bit3-5 не свідчать про встановлений датчик
  // bit0: Датчик температури ключів (MOSFET)
  // bit1: Датчик температури 1
  // bit2: Датчик температури 2
  // bit3: Датчик температури 3
  // bit4: Датчик температури 4
  // bit5: Датчик температури 5

  ESP_LOGD(TAG, "Heating: %s", ONOFF((bool) data[183 + offset]));
  this->publish_state_(this->heating_binary_sensor_, (bool) data[183 + offset]);

  ESP_LOGD(TAG, "Time emergency: %d s", jk_get_16bit(186 + offset));
  ESP_LOGD(TAG, "Discharge current correction factor: %d", jk_get_16bit(188 + offset));
  ESP_LOGD(TAG, "Charging current sensor voltage: %.3f", jk_get_16bit(190 + offset) * 0.001f);
  ESP_LOGD(TAG, "Discharging current sensor voltage: %.3f", jk_get_16bit(192 + offset) * 0.001f);
  ESP_LOGD(TAG, "Battery voltage correction factor: %f", (float) jk_get_32bit(194 + offset) * 1.0f);

  // 202+32   2   0x30 0x14              Напруга батареї       0.01         V
  ESP_LOGD(TAG, "Battery voltage: %.2f V", (float) jk_get_16bit(202 + offset) * 0.01f);
  ESP_LOGD(TAG, "Heating current: %.3f A", (float) ((int16_t) jk_get_16bit(204 + offset)) * 0.001f);
  this->publish_state_(this->heating_current_sensor_, (float) ((int16_t) jk_get_16bit(204 + offset)) * 0.001f);

  ESP_LOGD(TAG, "Charger Plugged: %s", ONOFF((bool) data[213 + offset]));
  this->publish_state_(this->smart_sleep_countdown_sensor_, (float) jk_get_32bit(238 + offset));
  ESP_LOGD(TAG, "PCL Module State: %s", ONOFF((bool) data[242 + offset]));

  if (frame_version == FRAME_VERSION_JK02_32S) {
    // 249+32   1   0x02                   Бітова маска сухих контактів                 0x00: DRY і DRY2 вимкнено
    //                                                                                  0x02: DRY1 увімкнено
    //                                                                                  0x04: DRY2 увімкнено
    //                                                                                  0x06: DRY1 і DRY2 увімкнено
    this->publish_state_(this->dry_contact_1_binary_sensor_, check_bit_(data[249 + offset], 2));
    this->publish_state_(this->dry_contact_2_binary_sensor_, check_bit_(data[249 + offset], 4));

    uint16_t raw_emergency_time_countdown = jk_get_16bit(186 + offset);
    ESP_LOGI(TAG, "Emergency switch: %s", ONOFF(raw_emergency_time_countdown > 0));
    this->publish_state_(this->emergency_switch_, raw_emergency_time_countdown > 0);
    this->publish_state_(this->emergency_time_countdown_sensor_, (float) raw_emergency_time_countdown * 1.0f);

    this->publish_state_(this->temperatures_[4].temperature_sensor_,
                         (float) ((int16_t) jk_get_16bit(222 + offset)) * 0.1f);
    this->publish_state_(this->temperatures_[3].temperature_sensor_,
                         (float) ((int16_t) jk_get_16bit(224 + offset)) * 0.1f);
    this->publish_state_(this->temperatures_[2].temperature_sensor_,
                         (float) ((int16_t) jk_get_16bit(226 + offset)) * 0.1f);

    // 234+32  4   0x3E 0x00 0x00 0x00    Записів у журналі    1
    this->publish_state_(this->detail_log_entry_count_sensor_, (float) jk_get_32bit(234 + offset));

    // 243+32  1   0x00                   Код типу батареї     0=LFP, 1=Li-ion, 2=LTO
    this->publish_state_(this->battery_type_id_sensor_, (float) data[243 + offset]);
    this->publish_state_(this->battery_type_text_sensor_, this->battery_type_id_to_string_(data[243 + offset]));

    // 246+32  2   0x00 0x00              Час у поточному стані заряду
    this->publish_state_(this->charge_status_time_elapsed_sensor_, (float) jk_get_16bit(246 + offset));

    // 248+32  1   0x00                   Стан заряду                                  0x00: основний заряд (Bulk)
    //                                                                                 0x01: абсорбція (Absorption)
    //                                                                                 0x02: буферний заряд (Float)
    this->publish_state_(this->charge_status_id_sensor_, (float) data[248 + offset]);
    this->publish_state_(this->charge_status_text_sensor_, this->charge_status_id_to_string_(data[248 + offset]));
  }

  // 299   1   0xCD                   Контрольна сума (CRC)

  this->status_notification_received_ = true;
}

void JkBmsBle::decode_jk04_cell_info_(const std::vector<uint8_t> &data) {
  auto jk_get_16bit = [&](size_t i) -> uint16_t { return (uint16_t(data[i + 1]) << 8) | (uint16_t(data[i + 0]) << 0); };
  auto jk_get_32bit = [&](size_t i) -> uint32_t {
    return (uint32_t(jk_get_16bit(i + 2)) << 16) | (uint32_t(jk_get_16bit(i + 0)) << 0);
  };

  const uint32_t now = millis();
  if (this->last_cell_info_ != 0 && now - this->last_cell_info_ < this->throttle_) {
    return;
  }
  this->last_cell_info_ = now;

  ESP_LOGI(TAG, "Cell info frame (JK04, %zu bytes) received", data.size());
  log_hex_chunked(TAG, data.data(), data.size());

  // 0x55 0xAA 0xEB 0x90 0x02 0x4B 0xC0 0x61 0x56 0x40 0x1F 0xAA 0x56 0x40 0xFF 0x91 0x56 0x40 0xFF 0x91 0x56 0x40 0x1F
  // 0xAA 0x56 0x40 0xFF 0x91 0x56 0x40 0xFF 0x91 0x56 0x40 0xFF 0x91 0x56 0x40 0x1F 0xAA 0x56 0x40 0xFF 0x91 0x56 0x40
  // 0xFF 0x91 0x56 0x40 0xFF 0x91 0x56 0x40 0xFF 0x91 0x56 0x40 0x1F 0xAA 0x56 0x40 0xE0 0x79 0x56 0x40 0xE0 0x79 0x56
  // 0x40 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x7C 0x1D 0x23 0x3E 0x1B 0xEB 0x08 0x3E 0x56 0xCE 0x14 0x3E 0x4D
  // 0x9B 0x15 0x3E 0xE0 0xDB 0xCD 0x3D 0x72 0x33 0xCD 0x3D 0x94 0x88 0x01 0x3E 0x5E 0x1E 0xEA 0x3D 0xE5 0x17 0xCD 0x3D
  // 0xE3 0xBB 0xD7 0x3D 0xF5 0x44 0xD2 0x3D 0xBE 0x7C 0x01 0x3E 0x27 0xB6 0x00 0x3E 0xDA 0xB5 0xFC 0x3D 0x6B 0x51 0xF8
  // 0x3D 0xA2 0x93 0xF3 0x3D 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x03 0x95 0x56 0x40 0x00
  // 0xBE 0x90 0x3B 0x00 0x00 0x00 0x00 0xFF 0xFF 0x00 0x00 0x01 0x00 0x00 0x01 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x66 0xA0 0xD2 0x4A 0x40 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x01 0x01 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x53 0x96 0x1C 0x00 0x00 0x00 0x00 0x00 0x00 0x48 0x22 0x40 0x00
  // 0x13
  //
  // Байт Довж Корисне навантаження   Вміст                Коеф.       Одиниця     Приклад значення
  // 0     4   0x55 0xAA 0xEB 0x90    Заголовок
  // 4     1   0x02                   Тип кадру
  // 5     1   0x4B                   Лічильник кадрів
  // 6     4   0xC0 0x61 0x56 0x40    Напруга комірки 1                  V
  // 10    4   0x1F 0xAA 0x56 0x40    Напруга комірки 2                  V
  // 14    4   0xFF 0x91 0x56 0x40    Напруга комірки 3                  V
  // 18    4   0xFF 0x91 0x56 0x40    Напруга комірки 4                  V
  // 22    4   0x1F 0xAA 0x56 0x40    Напруга комірки 5                  V
  // 26    4   0xFF 0x91 0x56 0x40    Напруга комірки 6                  V
  // 30    4   0xFF 0x91 0x56 0x40    Напруга комірки 7                  V
  // 34    4   0xFF 0x91 0x56 0x40    Напруга комірки 8                  V
  // 38    4   0x1F 0xAA 0x56 0x40    Напруга комірки 9                  V
  // 42    4   0xFF 0x91 0x56 0x40    Напруга комірки 10                 V
  // 46    4   0xFF 0x91 0x56 0x40    Напруга комірки 11                 V
  // 50    4   0xFF 0x91 0x56 0x40    Напруга комірки 12                 V
  // 54    4   0xFF 0x91 0x56 0x40    Напруга комірки 13                 V
  // 58    4   0x1F 0xAA 0x56 0x40    Напруга комірки 14                 V
  // 62    4   0xE0 0x79 0x56 0x40    Напруга комірки 15                 V
  // 66    4   0xE0 0x79 0x56 0x40    Напруга комірки 16                 V
  // 70    4   0x00 0x00 0x00 0x00    Напруга комірки 17                 V
  // 74    4   0x00 0x00 0x00 0x00    Напруга комірки 18                 V
  // 78    4   0x00 0x00 0x00 0x00    Напруга комірки 19                 V
  // 82    4   0x00 0x00 0x00 0x00    Напруга комірки 20                 V
  // 86    4   0x00 0x00 0x00 0x00    Напруга комірки 21                 V
  // 90    4   0x00 0x00 0x00 0x00    Напруга комірки 22                 V
  // 94    4   0x00 0x00 0x00 0x00    Напруга комірки 23                 V
  // 98    4   0x00 0x00 0x00 0x00    Напруга комірки 24                 V
  // 102   4   0x7C 0x1D 0x23 0x3E    Опір комірки 1                     Ohm
  // 106   4   0x1B 0xEB 0x08 0x3E    Опір комірки 2                     Ohm
  // 110   4   0x56 0xCE 0x14 0x3E    Опір комірки 3                     Ohm
  // 114   4   0x4D 0x9B 0x15 0x3E    Опір комірки 4                     Ohm
  // 118   4   0xE0 0xDB 0xCD 0x3D    Опір комірки 5                     Ohm
  // 122   4   0x72 0x33 0xCD 0x3D    Опір комірки 6                     Ohm
  // 126   4   0x94 0x88 0x01 0x3E    Опір комірки 7                     Ohm
  // 130   4   0x5E 0x1E 0xEA 0x3D    Опір комірки 8                     Ohm
  // 134   4   0xE5 0x17 0xCD 0x3D    Опір комірки 9                     Ohm
  // 138   4   0xE3 0xBB 0xD7 0x3D    Опір комірки 10                    Ohm
  // 142   4   0xF5 0x44 0xD2 0x3D    Опір комірки 11                    Ohm
  // 146   4   0xBE 0x7C 0x01 0x3E    Опір комірки 12                    Ohm
  // 150   4   0x27 0xB6 0x00 0x3E    Опір комірки 13                    Ohm
  // 154   4   0xDA 0xB5 0xFC 0x3D    Опір комірки 14                    Ohm
  // 158   4   0x6B 0x51 0xF8 0x3D    Опір комірки 15                    Ohm
  // 162   4   0xA2 0x93 0xF3 0x3D    Опір комірки 16                    Ohm
  // 166   4   0x00 0x00 0x00 0x00    Опір комірки 17                    Ohm
  // 170   4   0x00 0x00 0x00 0x00    Опір комірки 18                    Ohm
  // 174   4   0x00 0x00 0x00 0x00    Опір комірки 19                    Ohm
  // 178   4   0x00 0x00 0x00 0x00    Опір комірки 20                    Ohm
  // 182   4   0x00 0x00 0x00 0x00    Опір комірки 21                    Ohm
  // 186   4   0x00 0x00 0x00 0x00    Опір комірки 22                    Ohm
  // 190   4   0x00 0x00 0x00 0x00    Опір комірки 23                    Ohm
  // 194   4   0x00 0x00 0x00 0x00    Опір комірки 24                    Ohm
  // 198   4   0x00 0x00 0x00 0x00    Опір комірки 25                    Ohm
  //                                  https://github.com/jblance/mpp-solar/issues/98#issuecomment-823701486
  uint8_t cells = 24;
  uint8_t cells_enabled = 0;
  float min_cell_voltage = 100.0f;
  float max_cell_voltage = -100.0f;
  float average_cell_voltage = 0.0f;
  float total_voltage = 0.0f;
  uint8_t min_voltage_cell = 0;
  uint8_t max_voltage_cell = 0;
  for (uint8_t i = 0; i < cells; i++) {
    float cell_voltage = (float) ieee_float_(jk_get_32bit(i * 4 + 6));
    float cell_resistance = (float) ieee_float_(jk_get_32bit(i * 4 + 102));
    total_voltage = total_voltage + cell_voltage;
    if (cell_voltage > 0) {
      average_cell_voltage = average_cell_voltage + cell_voltage;
      cells_enabled++;
    }
    if (cell_voltage > 0 && cell_voltage < min_cell_voltage) {
      min_cell_voltage = cell_voltage;
      min_voltage_cell = i + 1;
    }
    if (cell_voltage > max_cell_voltage) {
      max_cell_voltage = cell_voltage;
      max_voltage_cell = i + 1;
    }
    this->publish_state_(this->cells_[i].cell_voltage_sensor_, cell_voltage);
    this->publish_state_(this->cells_[i].cell_resistance_sensor_, cell_resistance);
  }
  average_cell_voltage = average_cell_voltage / cells_enabled;

  this->publish_state_(this->min_cell_voltage_sensor_, min_cell_voltage);
  this->publish_state_(this->max_cell_voltage_sensor_, max_cell_voltage);
  this->publish_state_(this->min_voltage_cell_sensor_, (float) min_voltage_cell);
  this->publish_state_(this->max_voltage_cell_sensor_, (float) max_voltage_cell);
  this->publish_state_(this->delta_cell_voltage_sensor_, max_cell_voltage - min_cell_voltage);
  this->publish_state_(this->average_cell_voltage_sensor_, average_cell_voltage);
  this->publish_state_(this->total_voltage_sensor_, total_voltage);

  // 202   4   0x03 0x95 0x56 0x40    Середня напруга комірок            V
  // this->publish_state_(this->average_cell_voltage_sensor_, (float) ieee_float_(jk_get_32bit(202)));

  // 206   4   0x00 0xBE 0x90 0x3B    Різниця напруг комірок             V
  // this->publish_state_(this->delta_cell_voltage_sensor_, (float) ieee_float_(jk_get_32bit(206)));

  // 210   4   0x00 0x00 0x00 0x00    Unknown210
  ESP_LOGD(TAG, "Unknown210: 0x%02X 0x%02X 0x%02X 0x%02X (always 0x00 0x00 0x00 0x00)", data[210], data[211], data[212],
           data[213]);

  // 214   4   0xFF 0xFF 0x00 0x00    Unknown214
  ESP_LOGD(TAG, "Unknown214: 0x%02X 0x%02X 0x%02X 0x%02X (0xFF 0xFF: 24 cells?)", data[214], data[215], data[216],
           data[217]);

  // 218   1   0x01                   Unknown218
  ESP_LOGD(TAG, "Unknown218: 0x%02X", data[218]);

  // 219   1   0x00                   Unknown219
  ESP_LOGD(TAG, "Unknown219: 0x%02X", data[219]);

  // 220   1   0x00                  Блимання комірок (0x00: вимк., 0x01: балансир заряджає, 0x02: балансир розряджає)
  bool balancing = (data[220] != 0x00);
  this->publish_state_(this->balancing_binary_sensor_, balancing);
  this->publish_state_(this->balancer_status_bitmask_sensor_, (float) data[220]);
  this->publish_state_(this->balancer_status_text_sensor_, balancing ? "Balancing" : "Idle");

  // 221   1   0x01                  Unknown221
  ESP_LOGD(TAG, "Unknown221: 0x%02X", data[221]);

  // 222   4   0x00 0x00 0x00 0x00    Струм балансування
  this->publish_state_(this->balancing_current_sensor_, (float) ieee_float_(jk_get_32bit(222)));

  // 226   7   0x00 0x00 0x00 0x00 0x00 0x00 0x00    Unknown226
  ESP_LOGD(TAG, "Unknown226: 0x%02X 0x%02X 0x%02X 0x%02X 0x%02X 0x%02X 0x%02X (always 0x00...0x00?)", data[226],
           data[227], data[228], data[229], data[230], data[231], data[232]);

  // 233   4   0x66 0xA0 0xD2 0x4A    Unknown233
  ESP_LOGD(TAG, "Unknown233: 0x%02X 0x%02X 0x%02X 0x%02X (%f)", data[233], data[234], data[235], data[236],
           ieee_float_(jk_get_32bit(233)));

  // 237   4   0x40 0x00 0x00 0x00    Unknown237
  ESP_LOGD(TAG, "Unknown237: 0x%02X 0x%02X 0x%02X 0x%02X (always 0x40 0x00 0x00 0x00?)", data[237], data[238],
           data[239], data[240]);

  // 241   45  0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  //           0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  //           0x00 0x00 0x00 0x01 0x01 0x00 0x00 0x00
  //           0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  //           0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  //           0x00 0x00 0x00 0x00 0x00

  // 286   3   0x53 0x96 0x1C 0x00    Час роботи
  this->publish_state_(this->total_runtime_sensor_, (float) jk_get_32bit(286));
  this->publish_state_(this->total_runtime_formatted_text_sensor_, format_total_runtime_(jk_get_32bit(286)));

  // 290   4   0x00 0x00 0x00 0x00    Unknown290
  ESP_LOGD(TAG, "Unknown290: 0x%02X 0x%02X 0x%02X 0x%02X (always 0x00 0x00 0x00 0x00?)", data[290], data[291],
           data[292], data[293]);

  // 294   4   0x00 0x48 0x22 0x40    Unknown294
  ESP_LOGD(TAG, "Unknown294: 0x%02X 0x%02X 0x%02X 0x%02X", data[294], data[295], data[296], data[297]);

  // 298   1   0x00                   Unknown298
  ESP_LOGD(TAG, "Unknown298: 0x%02X", data[298]);

  // 299   1   0x13                   Контрольна сума

  status_notification_received_ = true;
}

void JkBmsBle::decode_jk02_settings_(const std::vector<uint8_t> &data) {
  auto jk_get_16bit = [&](size_t i) -> uint16_t { return (uint16_t(data[i + 1]) << 8) | (uint16_t(data[i + 0]) << 0); };
  auto jk_get_32bit = [&](size_t i) -> uint32_t {
    return (uint32_t(jk_get_16bit(i + 2)) << 16) | (uint32_t(jk_get_16bit(i + 0)) << 0);
  };

  ESP_LOGI(TAG, "Settings frame (%zu bytes) received", data.size());
  log_hex_chunked(TAG, data.data(), data.size());

  // Приклад відповіді JK02_24S:
  //
  // 0x55 0xAA 0xEB 0x90 0x01 0x4F 0x58 0x02 0x00 0x00 0x54 0x0B 0x00 0x00 0x80 0x0C 0x00 0x00 0xCC 0x10 0x00 0x00 0x68
  // 0x10 0x00 0x00 0x0A 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0xF0 0x0A 0x00 0x00 0xA8 0x61 0x00 0x00 0x1E 0x00 0x00 0x00 0x3C 0x00 0x00 0x00 0xF0 0x49 0x02 0x00 0x2C 0x01 0x00
  // 0x00 0x3C 0x00 0x00 0x00 0x3C 0x00 0x00 0x00 0xD0 0x07 0x00 0x00 0xBC 0x02 0x00 0x00 0x58 0x02 0x00 0x00 0xBC 0x02
  // 0x00 0x00 0x58 0x02 0x00 0x00 0x38 0xFF 0xFF 0xFF 0x9C 0xFF 0xFF 0xFF 0x84 0x03 0x00 0x00 0xBC 0x02 0x00 0x00 0x0D
  // 0x00 0x00 0x00 0x01 0x00 0x00 0x00 0x01 0x00 0x00 0x00 0x01 0x00 0x00 0x00 0x88 0x13 0x00 0x00 0xDC 0x05 0x00 0x00
  // 0xE4 0x0C 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x40

  // Байт Довж Корисне навантаження   Вміст                Коеф.       Одиниця     Приклад значення
  // 0     4   0x55 0xAA 0xEB 0x90    Заголовок
  // 4     1   0x01                   Тип кадру
  // 5     1   0x4F                   Лічильник кадрів

  // 6     4   0x58 0x02 0x00 0x00    ** [JK-PB2A16S-20P v14] Напруга розумного сну
  ESP_LOGV(TAG, "  Smart sleep voltage: %f", (float) jk_get_32bit(6) * 0.001f);
  this->publish_state_(this->smart_sleep_voltage_number_, (float) jk_get_32bit(6) * 0.001f);

  // 10    4   0x54 0x0B 0x00 0x00    UVP комірки
  ESP_LOGV(TAG, "  Cell UVP: %f V", (float) jk_get_32bit(10) * 0.001f);
  this->publish_state_(this->cell_voltage_undervoltage_protection_number_, (float) jk_get_32bit(10) * 0.001f);

  // 14    4   0x80 0x0C 0x00 0x00    Відновлення після UVP комірки
  ESP_LOGV(TAG, "  Cell UVPR: %f V", (float) jk_get_32bit(14) * 0.001f);
  this->publish_state_(this->cell_voltage_undervoltage_recovery_number_, (float) jk_get_32bit(14) * 0.001f);

  // 18    4   0xCC 0x10 0x00 0x00    OVP комірки
  ESP_LOGV(TAG, "  Cell OVP: %f V", (float) jk_get_32bit(18) * 0.001f);
  this->publish_state_(this->cell_voltage_overvoltage_protection_number_, (float) jk_get_32bit(18) * 0.001f);

  // 22    4   0x68 0x10 0x00 0x00    Відновлення після OVP комірки
  ESP_LOGV(TAG, "  Cell OVPR: %f V", (float) jk_get_32bit(22) * 0.001f);
  this->publish_state_(this->cell_voltage_overvoltage_recovery_number_, (float) jk_get_32bit(22) * 0.001f);

  // 26    4   0x0A 0x00 0x00 0x00    Напруга запуску балансування
  ESP_LOGV(TAG, "  Balance trigger voltage: %f V", (float) jk_get_32bit(26) * 0.001f);
  this->publish_state_(this->balance_trigger_voltage_number_, (float) jk_get_32bit(26) * 0.001f);

  // 30    4   0x00 0x00 0x00 0x00    ** [JK-PB2A16S-20P v14] Напруга SOC 100%
  ESP_LOGV(TAG, "  SOC 100%% voltage: %f V", (float) jk_get_32bit(30) * 0.001f);
  this->publish_state_(this->cell_soc100_voltage_number_, (float) jk_get_32bit(30) * 0.001f);

  // 34    4   0x00 0x00 0x00 0x00    ** [JK-PB2A16S-20P v14] Напруга SOC 0%
  ESP_LOGV(TAG, "  SOC 0%% voltage: %f V", (float) jk_get_32bit(34) * 0.001f);
  this->publish_state_(this->cell_soc0_voltage_number_, (float) jk_get_32bit(34) * 0.001f);

  // 38    4   0x00 0x00 0x00 0x00    ** [JK-PB2A16S-20P v14] Запитана напруга заряду комірки
  ESP_LOGV(TAG, "  Voltage cell request charge voltage [RCV]: %f V", (float) jk_get_32bit(38) * 0.001f);
  this->publish_state_(this->cell_request_charge_voltage_number_, (float) jk_get_32bit(38) * 0.001f);

  // 42    4   0x00 0x00 0x00 0x00    ** [JK-PB2A16S-20P v14] Запитана буферна напруга комірки
  ESP_LOGV(TAG, "  Voltage cell request float voltage [RFV]: %f V", (float) jk_get_32bit(42) * 0.001f);
  this->publish_state_(this->cell_request_float_voltage_number_, (float) jk_get_32bit(42) * 0.001f);

  // 46    4   0xF0 0x0A 0x00 0x00    Напруга вимкнення
  ESP_LOGV(TAG, "  Power off voltage: %f V", (float) jk_get_32bit(46) * 0.001f);
  this->publish_state_(this->power_off_voltage_number_, (float) jk_get_32bit(46) * 0.001f);

  // 50    4   0xA8 0x61 0x00 0x00    Макс. струм заряду
  ESP_LOGV(TAG, "  Max. charge current: %f A", (float) jk_get_32bit(50) * 0.001f);
  this->publish_state_(this->max_charge_current_number_, (float) jk_get_32bit(50) * 0.001f);

  // 54    4   0x1E 0x00 0x00 0x00    Затримка OCP заряду
  ESP_LOGV(TAG, "  Charge OCP delay: %f s", (float) jk_get_32bit(54));
  this->publish_state_(this->charge_overcurrent_protection_delay_number_, (float) jk_get_32bit(54));

  // 58    4   0x3C 0x00 0x00 0x00    Час відновлення після OCP заряду
  ESP_LOGV(TAG, "  Charge OCP recovery time: %f s", (float) jk_get_32bit(58));
  this->publish_state_(this->charge_overcurrent_protection_recovery_time_number_, (float) jk_get_32bit(58));

  // 62    4   0xF0 0x49 0x02 0x00    Макс. струм розряду
  ESP_LOGV(TAG, "  Max. discharge current: %f A", (float) jk_get_32bit(62) * 0.001f);
  this->publish_state_(this->max_discharge_current_number_, (float) jk_get_32bit(62) * 0.001f);

  // 66    4   0x2C 0x01 0x00 0x00    Затримка OCP розряду
  ESP_LOGV(TAG, "  Discharge OCP delay: %f s", (float) jk_get_32bit(66));
  this->publish_state_(this->discharge_overcurrent_protection_delay_number_, (float) jk_get_32bit(66));

  // 70    4   0x3C 0x00 0x00 0x00    Час відновлення після OCP розряду
  ESP_LOGV(TAG, "  Discharge OCP recovery time: %f s", (float) jk_get_32bit(70));
  this->publish_state_(this->discharge_overcurrent_protection_recovery_time_number_, (float) jk_get_32bit(70));

  // 74    4   0x3C 0x00 0x00 0x00    Час SCPR
  ESP_LOGV(TAG, "  Short circuit protection recovery time: %f s", (float) jk_get_32bit(74));
  this->publish_state_(this->short_circuit_protection_recovery_time_number_, (float) jk_get_32bit(74));

  // 78    4   0xD0 0x07 0x00 0x00    Макс. струм балансування
  ESP_LOGV(TAG, "  Max. balance current: %f A", (float) jk_get_32bit(78) * 0.001f);
  this->publish_state_(this->max_balance_current_number_, (float) jk_get_32bit(78) * 0.001f);

  // 82    4   0xBC 0x02 0x00 0x00    OTP заряду
  ESP_LOGV(TAG, "  Charge OTP: %f °C", (float) jk_get_32bit(82) * 0.1f);
  this->publish_state_(this->charge_overtemperature_protection_number_, (float) jk_get_32bit(82) * 0.1f);

  // 86    4   0x58 0x02 0x00 0x00    Відновлення після OTP заряду
  ESP_LOGV(TAG, "  Charge OTP recovery: %f °C", (float) jk_get_32bit(86) * 0.1f);
  this->publish_state_(this->charge_overtemperature_protection_recovery_number_, (float) jk_get_32bit(86) * 0.1f);

  // 90    4   0xBC 0x02 0x00 0x00    OTP розряду
  ESP_LOGV(TAG, "  Discharge OTP: %f °C", (float) jk_get_32bit(90) * 0.1f);
  this->publish_state_(this->discharge_overtemperature_protection_number_, (float) jk_get_32bit(90) * 0.1f);

  // 94    4   0x58 0x02 0x00 0x00    Відновлення після OTP розряду
  ESP_LOGV(TAG, "  Discharge OTP recovery: %f °C", (float) jk_get_32bit(94) * 0.1f);
  this->publish_state_(this->discharge_overtemperature_protection_recovery_number_, (float) jk_get_32bit(94) * 0.1f);

  // 98    4   0x38 0xFF 0xFF 0xFF    UTP заряду
  ESP_LOGV(TAG, "  Charge UTP: %f °C", (float) ((int32_t) jk_get_32bit(98)) * 0.1f);
  this->publish_state_(this->charge_undertemperature_protection_number_, (float) ((int32_t) jk_get_32bit(98)) * 0.1f);

  // 102   4   0x9C 0xFF 0xFF 0xFF    Відновлення після UTP заряду
  ESP_LOGV(TAG, "  Charge UTP recovery: %f °C", (float) ((int32_t) jk_get_32bit(102)) * 0.1f);
  this->publish_state_(this->charge_undertemperature_protection_recovery_number_,
                       (float) ((int32_t) jk_get_32bit(102)) * 0.1f);

  // 106   4   0x84 0x03 0x00 0x00    OTP ключів (MOSFET)
  ESP_LOGV(TAG, "  Mosfet OTP: %f °C", (float) ((int32_t) jk_get_32bit(106)) * 0.1f);
  this->publish_state_(this->mosfet_overtemperature_protection_number_, (float) ((int32_t) jk_get_32bit(106)) * 0.1f);

  // 110   4   0xBC 0x02 0x00 0x00    Відновлення після OTP ключів (MOSFET)
  ESP_LOGV(TAG, "  Mosfet OTP recovery: %f °C", (float) ((int32_t) jk_get_32bit(110)) * 0.1f);
  this->publish_state_(this->mosfet_overtemperature_protection_recovery_number_,
                       (float) ((int32_t) jk_get_32bit(110)) * 0.1f);

  // 114   4   0x0D 0x00 0x00 0x00    Кількість комірок
  ESP_LOGV(TAG, "  Cell count: %f", (float) jk_get_32bit(114));
  this->publish_state_(this->cell_count_number_, (float) data[114]);

  // 118   4   0x01 0x00 0x00 0x00    Вимикач заряду
  ESP_LOGV(TAG, "  Charge switch: %s", ONOFF((bool) data[118]));
  this->publish_state_(this->charging_switch_, (bool) data[118]);

  // 122   4   0x01 0x00 0x00 0x00    Вимикач розряду
  ESP_LOGV(TAG, "  Discharge switch: %s", ONOFF((bool) data[122]));
  this->publish_state_(this->discharging_switch_, (bool) data[122]);

  // 126   4   0x01 0x00 0x00 0x00    Вимикач балансира
  ESP_LOGV(TAG, "  Balancer switch: %s", ONOFF((bool) data[126]));
  this->publish_state_(this->balancer_switch_, (bool) data[126]);

  // 130   4   0x88 0x13 0x00 0x00    Номінальна ємність батареї
  ESP_LOGV(TAG, "  Nominal battery capacity: %f Ah", (float) jk_get_32bit(130) * 0.001f);
  this->publish_state_(this->total_battery_capacity_number_, (float) jk_get_32bit(130) * 0.001f);

  // 134   4   0xDC 0x05 0x00 0x00    Затримка SCP
  ESP_LOGV(TAG, "  Short circuit protection delay: %f us", (float) jk_get_32bit(134) * 1.0f);
  this->publish_state_(this->short_circuit_protection_delay_number_, (float) jk_get_32bit(134) * 1.0f);

  // 138   4   0xE4 0x0C 0x00 0x00    Напруга початку балансування
  ESP_LOGV(TAG, "  Start balance voltage: %f V", (float) jk_get_32bit(138) * 0.001f);
  this->publish_state_(this->balancing_start_voltage_number_, (float) jk_get_32bit(138) * 0.001f);

  if (this->protocol_version_ == PROTOCOL_VERSION_JK02_24S) {
    ESP_LOGD(TAG, "  Unknown142: %f", (float) jk_get_32bit(142) * 0.001f);
    ESP_LOGD(TAG, "  Unknown146: %f", (float) jk_get_32bit(146) * 0.001f);
    ESP_LOGD(TAG, "  Unknown150: %f", (float) jk_get_32bit(150) * 0.001f);
    ESP_LOGD(TAG, "  Unknown154: %f", (float) jk_get_32bit(154) * 0.001f);
    // 142   4   0x00 0x00 0x00 0x00
    // 146   4   0x00 0x00 0x00 0x00
    // 150   4   0x00 0x00 0x00 0x00
    // 154   4   0x00 0x00 0x00 0x00
    // 158   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 1
    // 162   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 2
    // 166   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 3
    // 170   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 4
    // 174   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 5
    // 178   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 6
    // 182   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 7
    // 186   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 8
    // 190   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 9
    // 194   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 10
    // 198   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 11
    // 202   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 12
    // 206   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 13
    // 210   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 14
    // 214   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 15
    // 218   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 16
    // 222   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 17
    // 226   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 18
    // 230   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 19
    // 234   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 20
    // 238   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 21
    // 242   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 22
    // 246   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 23
    // 250   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 24
    for (uint8_t i = 0; i < 24; i++) {
      ESP_LOGI(TAG, "  Con. wire resistance %d: %f Ohm", i + 1, (float) jk_get_32bit(i * 4 + 158) * 0.001f);
    }

  } else {
    // 142   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 1
    // 146   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 2
    // 150   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 3
    // 154   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 4
    // ...   4   0x00 0x00 0x00 0x00    ...
    // 252   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 29
    // 256   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 30
    // 260   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 31
    // 266   4   0x00 0x00 0x00 0x00    Опір з'єднувального проводу 32
    for (uint8_t i = 0; i < 32; i++) {
      ESP_LOGI(TAG, "  Con. wire resistance %d: %f Ohm", i + 1, (float) jk_get_32bit(i * 4 + 142) * 0.001f);
    }

    // 254   4   0x00 0x00 0x00 0x00
    // 258   4   0x00 0x00 0x00 0x00
    // 262   4   0x00 0x00 0x00 0x00
    // 266   4   0x00 0x00 0x00 0x00
    // 270   4   0x00 0x00 0x00 0x00
    this->publish_state_(this->device_address_sensor_, (uint8_t) data[270]);

    // 274   4   0x00 0x00 0x00 0x00
    ESP_LOGI(TAG, "  Precharge time: %d s", data[274]);
    this->publish_state_(this->discharge_precharge_time_number_, (float) data[274]);

    // 278   4   0x00 0x00 0x00 0x00
    // 282   2   0x00 0x00                 Бітова маска нових елементів керування
    // ** [JK-PB2A16S-20P v14]
    //    bit0: Обігрів увімкнено                     1
    //    bit1: Вимкнути датчики температури          2
    //    bit2: Пульс GPS (heartbeat)                 4
    //    bit3: Вибір порту (1: RS485, 0: CAN)        8
    //    bit4: Дисплей завжди увімкнений            16
    //    bit5: Спеціальний зарядний пристрій        32
    //    bit6: Розумний сон                         64
    //    bit7: Вимкнути модуль PCL                 128
    //    bit8: Періодичне збереження даних         256
    //    bit9: Режим буферного заряду              512
    //    bit10: Аварійний режим від кнопки         1024
    //    bit11: Переривчастий режим DRY ARM       2048
    //    bit12: OCP II розряду                    4096
    //    bit13: OCP III розряду                   8192
    //    bit14: Блокування заряду через GPS      16384
    //    bit15: Блокування розряду через GPS     32768
    ESP_LOGI(TAG, "  Heating switch: %s", ONOFF(check_bit_(data[282], 1)));
    this->publish_state_(this->heating_switch_, check_bit_(data[282], 1));
    this->publish_state_(this->disable_temperature_sensors_switch_, check_bit_(data[282], 2));
    ESP_LOGI(TAG, "  GPS Heartbeat: %s", ONOFF(check_bit_(data[282], 4)));
    ESP_LOGV(TAG, "  Port switch: %s", check_bit_(data[282], 8) ? LOG_STR_LITERAL("RS485") : LOG_STR_LITERAL("CAN"));
    // Значення біта водночас є індексом варіанта у списку вибору multiplexed_port_mode (0: CAN, 1: RS485)
    if (const char *name = multiplexed_port_mode_table_.get(check_bit_(data[282], 8) ? 1 : 0))
      this->publish_state_(this->multiplexed_port_mode_select_, name);
    this->publish_state_(this->display_always_on_switch_, check_bit_(data[282], 16));
    ESP_LOGI(TAG, "  Special charger: %s", ONOFF(check_bit_(data[282], 32)));
    this->publish_state_(this->smart_sleep_switch_, check_bit_(data[282], 64));
    this->publish_state_(this->disable_pcl_module_switch_, check_bit_(data[282], 128));
    this->publish_state_(this->timed_stored_data_switch_, check_bit_(data[283], 1));
    this->publish_state_(this->charging_float_mode_switch_, check_bit_(data[283], 2));
    this->publish_state_(this->emergency_button_trigger_switch_, check_bit_(data[283], 4));
    this->publish_state_(this->dry_contact_alarm_intermittent_switch_, check_bit_(data[283], 8));
    this->publish_state_(this->discharge_overcurrent_protection_2_switch_, check_bit_(data[283], 16));
    this->publish_state_(this->discharge_overcurrent_protection_3_switch_, check_bit_(data[283], 32));
    this->publish_state_(this->gps_locked_charging_switch_, check_bit_(data[283], 64));
    this->publish_state_(this->gps_locked_discharging_switch_, check_bit_(data[283], 128));

    // 284   1   0x00                   Температура початку обігріву
    this->publish_state_(this->heating_start_temperature_number_, (float) ((int8_t) data[284]));

    // 285   1   0x00                   Температура завершення обігріву
    this->publish_state_(this->heating_stop_temperature_number_, (float) ((int8_t) data[285]));

    // 286   1   0x00                   Затримка розумного сну
    this->publish_state_(this->smart_sleep_delay_number_, (float) data[286]);
    // 287   1   0x00
    ESP_LOGI(TAG, "  Data field enable control 0: %d", data[287]);
    // 288   2   0x00 0x00
    ESP_LOGVV(TAG, "  Unknown288: 0x%02X 0x%02X", data[288], data[289]);
    // 290   4   0x00 0x00 0x00 0x00
    ESP_LOGVV(TAG, "  Unknown290: 0x%02X 0x%02X 0x%02X 0x%02X", data[290], data[291], data[292], data[293]);
    // 294   2   0x00 0x00
    ESP_LOGVV(TAG, "  Unknown294: 0x%02X 0x%02X", data[294], data[295]);

    // 296   1   0x00                   UTP розряду
    ESP_LOGV(TAG, "  Discharge UTP: %d °C", (int8_t) data[296]);
    this->publish_state_(this->discharge_undertemperature_protection_number_, (float) ((int8_t) data[296]));

    // 297   1   0x00                   Відновлення після UTP розряду
    ESP_LOGV(TAG, "  Discharge UTP recovery: %d °C", (int8_t) data[297]);
    this->publish_state_(this->discharge_undertemperature_protection_recovery_number_, (float) ((int8_t) data[297]));

    // 298   1   0x00
    // 299   1   0x40                   Контрольна сума (CRC)
  }
}

void JkBmsBle::decode_jk04_settings_(const std::vector<uint8_t> &data) {
  auto jk_get_16bit = [&](size_t i) -> uint16_t { return (uint16_t(data[i + 1]) << 8) | (uint16_t(data[i + 0]) << 0); };
  auto jk_get_32bit = [&](size_t i) -> uint32_t {
    return (uint32_t(jk_get_16bit(i + 2)) << 16) | (uint32_t(jk_get_16bit(i + 0)) << 0);
  };

  ESP_LOGI(TAG, "Settings frame (JK04, %zu bytes) received", data.size());
  log_hex_chunked(TAG, data.data(), data.size());

  // Приклад відповіді JK04 (JK-B2A16S v3):
  //
  // 0x55 0xAA 0xEB 0x90 0x01 0x50 0x00 0x00 0x80 0x3F 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x10 0x00 0x00 0x00 0x00 0x00 0x40 0x40 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0xA3 0xFD 0x40 0x40 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x88 0x40 0x9A 0x99 0x59 0x40 0x0A 0xD7 0xA3 0x3B 0x00 0x00 0x00 0x40 0x01
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0xCE

  // Байт Довж Корисне навантаження   Вміст                Коеф.       Одиниця     Приклад значення
  // 0     4   0x55 0xAA 0xEB 0x90    Заголовок
  // 4     1   0x01                   Тип кадру
  // 5     1   0x50                   Лічильник кадрів
  // 6     4   0x00 0x00 0x80 0x3F
  ESP_LOGD(TAG, "  Unknown6: 0x%02X 0x%02X 0x%02X 0x%02X (%f)", data[6], data[7], data[8], data[9],
           (float) ieee_float_(jk_get_32bit(6)));

  // 10    4   0x00 0x00 0x00 0x00
  // 14    4   0x00 0x00 0x00 0x00
  // 18    4   0x00 0x00 0x00 0x00
  // 22    4   0x00 0x00 0x00 0x00
  // 26    4   0x00 0x00 0x00 0x00
  // 30    4   0x00 0x00 0x00 0x00
  // 34    4   0x10 0x00 0x00 0x00    Кількість комірок
  ESP_LOGV(TAG, "  Cell count: %d", data[34]);
  this->publish_state_(this->cell_count_number_, (float) data[34]);

  // 38    4   0x00 0x00 0x40 0x40    Напруга вимкнення
  ESP_LOGV(TAG, "  Power off voltage: %f V", (float) ieee_float_(jk_get_32bit(38)));
  this->publish_state_(this->power_off_voltage_number_, (float) ieee_float_(jk_get_32bit(38)));

  // 42    4   0x00 0x00 0x00 0x00
  // 46    4   0x00 0x00 0x00 0x00
  // 50    4   0x00 0x00 0x00 0x00
  // 54    4   0x00 0x00 0x00 0x00
  // 58    4   0x00 0x00 0x00 0x00
  // 62    4   0x00 0x00 0x00 0x00
  // 66    4   0x00 0x00 0x00 0x00
  // 70    4   0x00 0x00 0x00 0x00
  // 74    4   0xA3 0xFD 0x40 0x40    Калібрування напруги (ADC Vref, регістр 0x44)
  ESP_LOGV(TAG, "  Voltage calibration (ADC Vref): %f", (float) ieee_float_(jk_get_32bit(74)));
  this->publish_state_(this->voltage_calibration_number_, (float) ieee_float_(jk_get_32bit(74)));

  // 78    4   0x00 0x00 0x00 0x00
  // 82    4   0x00 0x00 0x00 0x00
  // 86    4   0x00 0x00 0x00 0x00
  // 90    4   0x00 0x00 0x00 0x00
  // 94    4   0x00 0x00 0x00 0x00
  // 98    4   0x00 0x00 0x88 0x40    Напруга початку балансування
  ESP_LOGV(TAG, "  Start balance voltage: %f V", (float) ieee_float_(jk_get_32bit(98)));
  this->publish_state_(this->balancing_start_voltage_number_, (float) ieee_float_(jk_get_32bit(98)));

  // 102   4   0x9A 0x99 0x59 0x40
  ESP_LOGD(TAG, "  Unknown102: %f", (float) ieee_float_(jk_get_32bit(102)));

  // 106   4   0x0A 0xD7 0xA3 0x3B    Різниця напруг для запуску балансування
  ESP_LOGV(TAG, "  Trigger Delta Voltage: %f V", (float) ieee_float_(jk_get_32bit(106)));
  this->publish_state_(this->balance_trigger_voltage_number_, (float) ieee_float_(jk_get_32bit(106)));

  // 110   4   0x00 0x00 0x00 0x40    Макс. струм балансування
  ESP_LOGV(TAG, "  Max. balance current: %f A", (float) ieee_float_(jk_get_32bit(110)));
  this->publish_state_(this->max_balance_current_number_, (float) ieee_float_(jk_get_32bit(110)));
  // 114   4   0x01 0x00 0x00 0x00    Вимикач балансира
  this->publish_state_(this->balancer_switch_, (bool) (data[114]));

  // 118  20   0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 138  20   0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 158  20   0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 178  20   0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 198  20   0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 218  20   0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 238  20   0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 258  20   0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 278  20   0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 298   2   0x00 0xCE
}

void JkBmsBle::decode_logbook_(const std::vector<uint8_t> &data) {
  auto jk_get_32bit = [&](size_t i) -> uint32_t {
    return (uint32_t(data[i + 3]) << 24) | (uint32_t(data[i + 2]) << 16) | (uint32_t(data[i + 1]) << 8) |
           uint32_t(data[i]);
  };

  uint32_t log_count = jk_get_32bit(6);
  ESP_LOGI(TAG, "Logbook frame (%zu bytes) received", data.size());
  log_hex_chunked(TAG, data.data(), data.size());
  ESP_LOGI(TAG, "  Log count: %lu", (unsigned long) log_count);

  for (uint32_t i = 0; i < log_count && i < 50; i++) {
    uint32_t ts = jk_get_32bit(11 + i * 5);
    uint8_t code = data[11 + i * 5 + 4];

    uint32_t d = ts / 86400;
    uint32_t rem = ts % 86400;
    uint8_t h = rem / 3600;
    uint8_t m = (rem % 3600) / 60;
    uint8_t s = rem % 60;

    const char *name = LOGBOOK_CODES[code];
    if (name[0] != '\0') {
      ESP_LOGI(TAG, "  [%lu] [%luD%02uH%02uM%02uS]: %s (0x%02X)", (unsigned long) (i + 1), (unsigned long) d, h, m, s,
               name, code);
    } else {
      ESP_LOGI(TAG, "  [%lu] [%luD%02uH%02uM%02uS]: Unknown (0x%02X)", (unsigned long) (i + 1), (unsigned long) d, h, m,
               s, code);
    }
  }
}

void JkBmsBle::decode_device_info_(const std::vector<uint8_t> &data) {
  auto jk_get_16bit = [&](size_t i) -> uint16_t { return (uint16_t(data[i + 1]) << 8) | (uint16_t(data[i + 0]) << 0); };
  auto jk_get_32bit = [&](size_t i) -> uint32_t {
    return (uint32_t(jk_get_16bit(i + 2)) << 16) | (uint32_t(jk_get_16bit(i + 0)) << 0);
  };

  ESP_LOGI(TAG, "Device info frame (%zu bytes) received", data.size());
  log_hex_chunked(TAG, data.data(), data.size());

  // Приклад відповіді JK04 (JK-B2A16S v3):
  //
  // 0x55 0xAA 0xEB 0x90 0x03 0xE7 0x4A 0x4B 0x2D 0x42 0x32 0x41 0x31 0x36 0x53 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x33
  // 0x2E 0x30 0x00 0x00 0x00 0x00 0x00 0x33 0x2E 0x33 0x2E 0x30 0x00 0x00 0x00 0x10 0x8E 0x32 0x02 0x13 0x00 0x00 0x00
  // 0x42 0x4D 0x53 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x31 0x32 0x33 0x34 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0xA9
  //
  // Кадр інформації про пристрій (300 байтів):
  //   ID виробника: JK-B2A16S
  //   Версія плати: 3.0
  //   Версія прошивки: 3.3.0
  //   Час роботи: 36867600 s
  //   Кількість увімкнень: 19
  //   Назва пристрою: BMS
  //   Пароль пристрою: 1234
  //   Дата виготовлення:
  //   Серійний номер:
  //   Пароль:
  //   Дані користувача:
  //   Пароль налаштувань:

  // Приклад відповіді JK02_24S:
  //
  // 0x55 0xAA 0xEB 0x90 0x03 0x9F 0x4A 0x4B 0x2D 0x42 0x32 0x41 0x32 0x34 0x53 0x31 0x35 0x50 0x00 0x00 0x00 0x00 0x31
  // 0x30 0x2E 0x58 0x57 0x00 0x00 0x00 0x31 0x30 0x2E 0x30 0x37 0x00 0x00 0x00 0x40 0xAF 0x01 0x00 0x06 0x00 0x00 0x00
  // 0x4A 0x4B 0x2D 0x42 0x32 0x41 0x32 0x34 0x53 0x31 0x35 0x50 0x00 0x00 0x00 0x00 0x31 0x32 0x33 0x34 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x32 0x32 0x30 0x34 0x30 0x37 0x00 0x00 0x32 0x30 0x32 0x31 0x36 0x30
  // 0x32 0x30 0x39 0x36 0x00 0x30 0x30 0x30 0x30 0x00 0x49 0x6E 0x70 0x75 0x74 0x20 0x55 0x73 0x65 0x72 0x64 0x61 0x74
  // 0x61 0x00 0x00 0x31 0x32 0x33 0x34 0x35 0x36 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x65

  // Приклад відповіді JK02_32S:
  //
  // 0x55 0xAA 0xEB 0x90 0x03 0xC9 0x4A 0x4B 0x5F 0x50 0x42 0x32 0x41 0x31 0x36 0x53 0x31 0x35 0x50 0x00 0x00 0x00 0x31
  // 0x34 0x2E 0x58 0x41 0x00 0x00 0x00 0x31 0x34 0x2E 0x32 0x30 0x00 0x00 0x00 0x54 0xE6 0x01 0x00 0x9C 0x00 0x00 0x00
  // 0x4A 0x4B 0x5F 0x50 0x42 0x32 0x41 0x31 0x36 0x53 0x31 0x35 0x50 0x00 0x00 0x00 0x31 0x32 0x33 0x34 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x32 0x33 0x31 0x31 0x31 0x38 0x00 0x00 0x33 0x30 0x39 0x32 0x35 0x37
  // 0x32 0x31 0x33 0x34 0x00 0x30 0x30 0x30 0x30 0x00 0x49 0x6E 0x70 0x75 0x74 0x20 0x55 0x73 0x65 0x72 0x64 0x61 0x74
  // 0x61 0x00 0x00 0x31 0x32 0x33 0x34 0x35 0x37 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x49 0x6E 0x70 0x75
  // 0x74 0x20 0x55 0x73 0x65 0x72 0x64 0x61 0x74 0x61 0x00 0x00 0xFE 0xFF 0xFF 0xFF 0xAF 0xE9 0x01 0x02 0x00 0x00 0x00
  // 0x00 0x90 0x1F 0x00 0x00 0x00 0x00 0xC0 0xD8 0xE7 0xFE 0x1F 0x00 0x00 0x01 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x01 0x04 0xCF 0x03 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0xDF 0x07 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x01 0xCF 0x03 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x0B 0x00 0x01 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x09 0x00 0x00 0x00 0x0B 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x80 0x51 0x00 0x00 0x0A 0x50 0x01 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0xFE 0x9F 0xE9 0xFE 0x03 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  // 0x1B

  // Байт Довж Корисне навантаження   Вміст                Коеф.       Одиниця     Приклад значення
  // 0     4   0x55 0xAA 0xEB 0x90    Заголовок
  // 4     1   0x03                   Тип кадру
  // 5     1   0xC9                   Лічильник кадрів
  // 6    16   0x4A 0x4B 0x5F 0x50 0x42 0x32 0x41 0x31 0x36 0x53 0x31 0x35 0x50 0x00 0x00 0x00    ID виробника / модель
  auto device_model_begin = data.begin() + 6;
  this->publish_state_(this->device_model_text_sensor_,
                       std::string(device_model_begin, std::find(device_model_begin, device_model_begin + 16, '\0')));

  // 22    8   0x31 0x34 0x2E 0x58 0x41 0x00 0x00 0x00    Версія плати
  auto hardware_version_begin = data.begin() + 22;
  this->publish_state_(
      this->hardware_version_text_sensor_,
      std::string(hardware_version_begin, std::find(hardware_version_begin, hardware_version_begin + 8, '\0')));

  // 30    8   0x31 0x34 0x2E 0x32 0x30 0x00 0x00 0x00    Версія прошивки
  auto software_version_begin = data.begin() + 30;
  this->publish_state_(
      this->software_version_text_sensor_,
      std::string(software_version_begin, std::find(software_version_begin, software_version_begin + 8, '\0')));

  // 38    4   0x54 0xE6 0x01 0x00
  ESP_LOGI(TAG, "  Uptime: %lu s", (unsigned long) jk_get_32bit(38));

  // 42    4   0x9C 0x00 0x00 0x00    Кількість увімкнень
  this->publish_state_(this->power_on_count_sensor_, (float) jk_get_32bit(42));

  // 46   16   0x4A 0x4B 0x5F 0x50 0x42 0x32 0x41 0x31 0x36 0x53 0x31 0x35 0x50 0x00 0x00 0x00
  auto device_name_begin = data.begin() + 46;
  this->publish_state_(this->device_name_text_sensor_,
                       std::string(device_name_begin, std::find(device_name_begin, device_name_begin + 16, '\0')));

  // 62   16   0x31 0x32 0x33 0x34 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  ESP_LOGI(TAG, "  Device passcode: %s", std::string(data.begin() + 62, data.begin() + 62 + 16).c_str());

  // 78    6   0x32 0x33 0x31 0x31 0x31 0x38    Дата виготовлення (YYMMDD), на JK04 порожня
  auto manufacturing_date_begin = data.begin() + 78;
  this->publish_state_(
      this->manufacturing_date_text_sensor_,
      data[78] == '\0' ? "" : "20" + std::string(manufacturing_date_begin, manufacturing_date_begin + 6));

  // 86    8   0x33 0x30 0x39 0x32 0x35 0x37 0x32 0x31 0x33 0x34 0x00    Серійний номер
  auto serial_number_begin = data.begin() + 86;
  this->publish_state_(
      this->serial_number_text_sensor_,
      std::string(serial_number_begin, std::find(serial_number_begin, serial_number_begin + 11, '\0')));

  // 97    5   0x30 0x30 0x30 0x30 0x00
  ESP_LOGI(TAG, "  Passcode: %s", std::string(data.begin() + 97, data.begin() + 97 + 5).c_str());

  // 102  16   0x49 0x6E 0x70 0x75 0x74 0x20 0x55 0x73 0x65 0x72 0x64 0x61 0x74 0x61 0x00 0x00
  ESP_LOGI(TAG, "  User data: %s", std::string(data.begin() + 102, data.begin() + 102 + 16).c_str());

  // 118  16   0x31 0x32 0x33 0x34 0x35 0x37 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  ESP_LOGI(TAG, "  Setup passcode: %s", std::string(data.begin() + 118, data.begin() + 118 + 16).c_str());

  if (this->protocol_version_ != PROTOCOL_VERSION_JK02_32S)
    return;

  // 134  0x49
  // 135  0x6E
  // 136  0x70
  // 137  0x75
  // 138  0x74
  // 139  0x20
  // 140  0x55
  // 141  0x73
  // 142  0x65
  // 143  0x72
  // 144  0x64
  // 145  0x61
  // 146  0x74
  // 147  0x61
  // 148  0x00
  // 149  0x00
  // 150  0xFE
  // 151  0xFF
  // 152  0xFF
  // 153  0xFF
  // 154  0xAF
  // 155  0xE9
  // 156  0x01
  // 157  0x02
  // 158  0x00
  // 159  0x00
  // 160  0x00
  // 161  0x00
  // 162  0x90
  // 163  0x1F
  // 164  0x00
  // 165  0x00
  // 166  0x00
  // 167  0x00
  // 168  0xC0
  // 169  0xD8
  // 170  0xE7
  // 171  0xFE
  // 172  0x1F
  // 173  0x00
  // 174  0x00
  // 175  0x01
  // 176  0x00
  // 177  0x00
  // 178  0x00
  // 179  0x00
  // 180  0x00
  // 181  0x00
  // 182  0x00
  // 183  0x00
  // 184  0x01                  Номер протоколу UART1M
  if (const char *name = uart_protocol_table_.get(data[184]))
    this->publish_state_(this->uart1_protocol_select_, name);
  // 185  0x04                  Номер протоколу CAN
  if (const char *name = can_protocol_table_.get(data[185]))
    this->publish_state_(this->can_protocol_select_, name);
  // 186  4    0xCF 0x03 0x00 0x00   Увімкнені протоколи UART1M
  this->publish_state_(this->uart1_protocols_enabled_bitmask_sensor_, (float) jk_get_32bit(186));
  // 190  12   0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00 0x00
  ESP_LOGI(TAG, "  Hardware option: %s", std::string(data.begin() + 190, data.begin() + 190 + 12).c_str());
  // 202  4    0xDF 0x07 0x00 0x00   Увімкнені протоколи CANM
  this->publish_state_(this->can_protocols_enabled_bitmask_sensor_, (float) jk_get_32bit(202));
  // 206  0x00
  // 207  0x00
  // 208  0x00
  // 209  0x00
  // 210  0x00
  // 211  0x00
  // 212  0x00
  // 213  0x00
  // 214  0x00
  // 215  0x00
  // 216  0x00
  // 217  0x00
  // 218  0x01                  Номер протоколу UART2M
  if (const char *name = uart_protocol_table_.get(data[218]))
    this->publish_state_(this->uart2_protocol_select_, name);
  // 219  4    0xCF 0x03 0x00 0x00   Увімкнені протоколи UART2M
  this->publish_state_(this->uart2_protocols_enabled_bitmask_sensor_, (float) jk_get_32bit(219));
  // 223  0x00
  // 224  0x00
  // 225  0x00
  // 226  0x00
  // 227  0x00
  // 228  0x00
  // 229  0x00
  // 230  0x00
  // 231  0x00
  // 232  0x00
  // 233  0x00
  // 234  0x00                  Умова спрацювання зумера LCD
  if (const char *name = lcd_buzzer_trigger_table_.get(data[234]))
    this->publish_state_(this->lcd_buzzer_trigger_select_, name);
  // 235  0x0B                  Умова спрацювання DRY1
  if (const char *name = lcd_buzzer_trigger_table_.get(data[235]))
    this->publish_state_(this->dry1_trigger_select_, name);
  // 236  0x00                  Умова спрацювання DRY2
  if (const char *name = lcd_buzzer_trigger_table_.get(data[236]))
    this->publish_state_(this->dry2_trigger_select_, name);
  // 237  0x01                  Версія бібліотеки протоколів UART
  // 238  0x00 0x00 0x00 0x00   Значення спрацювання зумера LCD
  // 242  0x00 0x00 0x00 0x00   Значення відпускання зумера LCD
  // 246  0x09 0x00 0x00 0x00   Значення спрацювання DRY1
  // 250  0x0B 0x00 0x00 0x00   Значення відпускання DRY1
  // 254  0x00 0x00 0x00 0x00   Значення спрацювання DRY2
  // 258  0x00 0x00 0x00 0x00   Значення відпускання DRY2
  // 262  0x80 0x51 0x00 0x00   Період збереження даних

  // 266  0x0A                  Час RCV     0.1h
  ESP_LOGI(TAG, "  RCV Time: %.1f h", (float) data[266] * 0.1f);
  this->publish_state_(this->cell_request_charge_voltage_time_number_, (float) data[266] * 0.1f);

  // 267  0x50                  Час RFV     0.1h
  ESP_LOGI(TAG, "  RFV Time: %.1f h", (float) data[267] * 0.1f);
  this->publish_state_(this->cell_request_float_voltage_time_number_, (float) data[267] * 0.1f);

  // 268  0x01  Версія бібліотеки протоколів CAN
  // 269  0x00  Зарезервовано
  // 270  0x00                  Номер протоколу UART3
  if (const char *name = uart_protocol_table_.get(data[270]))
    this->publish_state_(this->uart3_protocol_select_, name);
  // 271  4    0x00 0x00 0x00 0x00   Увімкнені протоколи UART3 (молодші 32 з 56 бітів)
  this->publish_state_(this->uart3_protocols_enabled_bitmask_sensor_, (float) jk_get_32bit(271));
  // 275  3    0x00 0x00 0x00       Увімкнені протоколи UART3 (старші 24 біти, зарезервовано)
  // 269  0x00                  Тривалість аварійного режиму  min
  this->publish_state_(this->emergency_duration_number_, (float) data[269]);

  // 278  0x00  SOC для Re-Bulk  %
  ESP_LOGI(TAG, "  Re-Bulk SOC: %d %%", data[278]);
  this->publish_state_(this->re_bulk_soc_number_, (float) data[278]);
  // 279  0x00
  // 280  0x00
  // 281  0x00
  // 282  0x00
  // 283  0x00
  // 284  0x00
  // 285  0x00
  // 286  0x00
  // 287  0xFE
  // 288  0x9F
  // 289  0xE9
  // 290  0xFE
  // 291  0x03
  // 292  0x00
  // 293  0x00
  // 294  0x00
  // 295  0x00
  // 296  0x00
  // 297  0x00
  // 298  0x00
  // 299  0x1B  Контрольна сума (CRC)
}

void JkBmsBle::track_online_status_() {
  if (this->no_response_count_ < MAX_NO_RESPONSE_COUNT) {
    this->no_response_count_++;
  }
  if (this->no_response_count_ == MAX_NO_RESPONSE_COUNT) {
    this->publish_device_unavailable_();
    this->no_response_count_++;
  }
}

void JkBmsBle::reset_online_status_tracker_() {
  this->no_response_count_ = 0;
  this->publish_state_(this->online_status_binary_sensor_, true);
}

void JkBmsBle::publish_device_unavailable_() {
  this->publish_state_(this->online_status_binary_sensor_, false);
  this->publish_state_(this->errors_text_sensor_, "Offline");
  this->publish_state_(this->errors_bitmask_hex_text_sensor_, "Offline");
  this->publish_state_(this->charge_status_text_sensor_, "Offline");
  this->publish_state_(this->balancer_status_text_sensor_, "Offline");
  this->publish_state_(this->total_runtime_formatted_text_sensor_, "Offline");
  this->publish_state_(this->emergency_time_countdown_sensor_, NAN);
  this->publish_state_(this->smart_sleep_countdown_sensor_, NAN);
  this->publish_state_(this->charge_status_id_sensor_, NAN);
  this->publish_state_(this->charge_status_time_elapsed_sensor_, NAN);
  this->publish_state_(this->detail_log_entry_count_sensor_, NAN);

  this->invalidate_binary_sensor_(this->balancing_binary_sensor_);
  this->invalidate_binary_sensor_(this->precharging_binary_sensor_);
  this->invalidate_binary_sensor_(this->charging_binary_sensor_);
  this->invalidate_binary_sensor_(this->discharging_binary_sensor_);
  this->invalidate_binary_sensor_(this->heating_binary_sensor_);
  this->invalidate_binary_sensor_(this->dry_contact_1_binary_sensor_);
  this->invalidate_binary_sensor_(this->dry_contact_2_binary_sensor_);

  this->publish_state_(min_cell_voltage_sensor_, NAN);
  this->publish_state_(max_cell_voltage_sensor_, NAN);
  this->publish_state_(min_voltage_cell_sensor_, NAN);
  this->publish_state_(max_voltage_cell_sensor_, NAN);
  this->publish_state_(delta_cell_voltage_sensor_, NAN);
  this->publish_state_(average_cell_voltage_sensor_, NAN);
  this->publish_state_(total_voltage_sensor_, NAN);
  this->publish_state_(current_sensor_, NAN);
  this->publish_state_(power_sensor_, NAN);
  this->publish_state_(charging_power_sensor_, NAN);
  this->publish_state_(discharging_power_sensor_, NAN);
  this->publish_state_(mosfet_temperature_sensor_, NAN);
  this->publish_state_(balancer_status_bitmask_sensor_, NAN);
  this->publish_state_(state_of_charge_sensor_, NAN);
  this->publish_state_(state_of_health_sensor_, NAN);
  this->publish_state_(capacity_remaining_sensor_, NAN);
  this->publish_state_(full_charge_capacity_sensor_, NAN);
  this->publish_state_(charging_cycles_sensor_, NAN);
  this->publish_state_(total_charging_cycle_capacity_sensor_, NAN);
  this->publish_state_(total_runtime_sensor_, NAN);
  this->publish_state_(balancing_current_sensor_, NAN);
  this->publish_state_(heating_current_sensor_, NAN);

  for (auto &cell : this->cells_) {
    this->publish_state_(cell.cell_voltage_sensor_, NAN);
    this->publish_state_(cell.cell_resistance_sensor_, NAN);
  }
  for (auto &temperature : this->temperatures_) {
    this->publish_state_(temperature.temperature_sensor_, NAN);
  }
}

void JkBmsBle::publish_state_(binary_sensor::BinarySensor *binary_sensor, const bool &state) {
  if (binary_sensor == nullptr)
    return;

  binary_sensor->publish_state(state);
}

void JkBmsBle::invalidate_binary_sensor_(binary_sensor::BinarySensor *binary_sensor) {
  if (binary_sensor == nullptr)
    return;

  binary_sensor->invalidate_state();
}

void JkBmsBle::publish_state_(number::Number *number, float value) {
  if (number == nullptr)
    return;

  number->publish_state(value);
}

void JkBmsBle::publish_state_(sensor::Sensor *sensor, float value) {
  if (sensor == nullptr)
    return;

  sensor->publish_state(value);
}

void JkBmsBle::publish_state_(switch_::Switch *obj, const bool &state) {
  if (obj == nullptr)
    return;

  obj->publish_state(state);
}

void JkBmsBle::publish_state_(select::Select *obj, const std::string &state) {
  if (obj == nullptr)
    return;

  obj->publish_state(state);
}

void JkBmsBle::publish_state_(text_sensor::TextSensor *text_sensor, const std::string &state) {
  if (text_sensor == nullptr)
    return;

  text_sensor->publish_state(state);
}

std::string JkBmsBle::to_hex_string_(const uint32_t mask) {
  char buf[11];
  snprintf(buf, sizeof(buf), "0x%08" PRIX32, mask);
  return std::string(buf);
}

std::string JkBmsBle::error_bits_to_string_(const uint32_t mask, const LookupTable &errors, const uint8_t bits) {
  std::string errors_list;

  for (uint8_t i = 0; i < bits; i++) {
    if ((mask & (1UL << i)) == 0)
      continue;

    // Біти без підпису (невикористані або приглушені через `error_overrides`) і біти за межами
    // налаштованої таблиці показує лише датчик сирої бітової маски.
    const char *label = errors.get(i);
    if (label == nullptr || label[0] == '\0')
      continue;

    if (!errors_list.empty())
      errors_list.append(";");
    errors_list.append(label);
  }

  return errors_list;
}

static std::string unknown_to_string(const uint8_t value) {
  char buf[15];
  snprintf(buf, sizeof(buf), "Unknown (0x%02X)", value);
  return buf;
}

std::string JkBmsBle::battery_type_id_to_string_(const uint8_t code) {
  switch (code) {
    case 0x00:
      return "LFP";
    case 0x01:
      return "Li-ion";
    case 0x02:
      return "LTO";
    default:
      return unknown_to_string(code);
  }
}

std::string JkBmsBle::charge_status_id_to_string_(const uint8_t status) {
  switch (status) {
    case 0x00:
      return "Bulk";
    case 0x01:
      return "Absorption";
    case 0x02:
      return "Float";
    default:
      return unknown_to_string(status);
  }
}

}  // namespace esphome::jk_bms_ble
