import math

import esphome.codegen as cg
from esphome.components import number
import esphome.config_validation as cv
from esphome.const import (
    CONF_MAX_VALUE,
    CONF_MIN_VALUE,
    CONF_MODE,
    CONF_STEP,
    CONF_UNIT_OF_MEASUREMENT,
    ENTITY_CATEGORY_CONFIG,
    ICON_EMPTY,
    UNIT_AMPERE,
    UNIT_CELSIUS,
    UNIT_EMPTY,
    UNIT_HOUR,
    UNIT_MINUTE,
    UNIT_PERCENT,
    UNIT_SECOND,
    UNIT_VOLT,
)

from .. import (
    CONF_JK_BMS_BLE_ID,
    JK_BMS_BLE_COMPONENT_SCHEMA,
    deprecated_renames,
    jk_bms_ble_ns,
)

DEPENDENCIES = ["jk_bms_ble"]

CODEOWNERS = ["@syssi", "@txubelaxu"]

DEFAULT_STEP = 1

# JK02_24S
#
# 01 04 03000000  Напруга розумного сну          0.003 V (3)
# 02 04 b0040000  UVP комірки                      1.2 V (1200)
# 03 04 b0040000  UVPR комірки                     1.2 V (1200)
# 04 04 420e0000  OVP комірки                     3.65 V (3650)
# 05 04 b0040000  OVPR комірки                     1.2 V (1200)
# 06 04 03000000  Напруга запуску балансування   0.003 V (3)
# 07 04 03000000  Напруга SOC 100%               0.003 V (3)
# 08 04 03000000  Напруга SOC 0%                 0.003 V (3)
# 09 04 03000000  Запитана напруга заряду        0.003 V (3)
# 0a 04 03000000  Запитана буферна напруга       0.003 V (3)
# 0b 04 b0040000  Напруга вимкнення                1.2 V (1200)
# 0c 04 e8030000  Макс. струм заряду               1.0 A (1000)
# 0d 04 02000000  Затримка OCP заряду                2 S (2)
# 0e 04 02000000  Час OCPR заряду                    2 S (2)
# 0f 04 e8030000  Тривалий струм розряду             1 A (100)
# 10 04 02000000  Затримка OCP розряду               2 S (2)
# 11 04 02000000  Час OCPR розряду                   2 S (2)
# 12 04 02000000  Час SCPR                           2 S (2)
# 13 04 2c010000  Макс. струм балансування         0.3 A (300)
# 14 04 2c010000  OTP заряду                       30 °C (300)
# 15 04 2c010000  OTPR заряду                      30 °C (300)
# 16 04 2c010000  OTP розряду                      30 °C (300)
# 17 04 2c010000  OTPR розряду                     30 °C (300)
# 18 04 00000000  UTP заряду                        0 °C (0)
# 19 04 00000000  UTPR заряду                       0 °C (0)
# 1a 04 de030000  OTP ключів (MOSFET)            99.0 °C (990)
# 1b 04 0c030000  OTPR ключів (MOSFET)           78.0 °C (780)
# 1c 04 10000000  Кількість комірок                   16 (16)
# 1d 04 01000000  Увімкнення ключа заряду         увімк. (1)
# 1e 04 01000000  Увімкнення ключа розряду        увімк. (1)
# 1f 04 01000000  Увімкнення балансира            увімк. (1)
# 20 04 f0ba0400  Ємність батареї                 310 Ah (310000)
# 21 04 42d10000  Калібрування напруги           53.57 V (53570)
# 22              Невідомо або не використовується
# 23              Невідомо або не використовується
# 24 04 64000000  Калібрування струму            0.100 A (100)
# 25 04 0a000000  Затримка SCP                      10 S (10)
# 26 04 b0040000  Напруга початку балансування     1.2 V (1200)
# 27 04 00000000  Опір з'єднувального проводу 01: 0.00
# ...
# 3e 04 00000000  Опір з'єднувального проводу 24: 0.00

# 9f 04 54657374  Записати приватні дані користувача (4 байти): TEST
# 9f 0d 30313233343536373839303132 c6  Записати приватні дані користувача (4 байти): 0123456789012
#
# https://github.com/jblance/mpp-solar/issues/170#issuecomment-1050503970

# JK02_32S
#
# 01 04 03000000  Напруга розумного сну          0.003 V (3)
# 02 04 ac0d0000  UVP                              3.5 V (3500)
# 03 04 100e0000  UVPR                             3.6 V (3600)
# 04 04 68100000  OVP                              4.2 V (4200)
# 05 04 a00f0000  OVPR                             4.0 V (4000)
# 06 04 64000000  Напруга запуску балансування   0.100 V (100)
# 07 04 03000000  Напруга SOC 100%               0.003 V (3)
# 08 04 03000000  Напруга SOC 0%                 0.003 V (3)
# 09 04 7f0d0000  Запитана напруга заряду        3.455 V (3455)
# 0a 04 490d0000  Запитана буферна напруга       3.401 V (3401)
# 0b 04 480d0000  Напруга вимкнення               3.40 V (3400)
# 0c 04 b80b0000  Тривалий струм заряду            3.0 A (3000)
# 0d 04 28000000  Затримка OCP заряду               40 S (40)
# 0e 04 46000000  Час OCPR заряду                   70 S (70)
# 0f 04 e8030000  Тривалий струм розряду            10 A (1000)
# 10 04 2c010000  Затримка OCP розряду             300 S (300)
# 11 04 46000000  Час OCPR розряду                  70 S (70)
# 12 04 46000000  Час відновлення після SCP         70 S (70)
# 13 04 2c010000  Макс. струм балансування         0.3 A (300)
# 14 04 94020000  OTP заряду                     66.0 °C (660)
# 15 04 62020000  OTPR заряду                    61.0 °C (610)
# 16 04 02030000  OTP розряду                    77.0 °C (770)
# 17 04 8a020000  OTPR розряду                   65.0 °C (650)
# 18 04 24ffffff  UTP заряду                    -22.0 °C (-220)
# 19 04 a6ffffff  UTPR заряду                    -9.0 °C (-90)
# 1a 04 de030000  OTP ключів (MOSFET)            99.0 °C (990)
# 1b 04 0c030000  OTPR ключів (MOSFET)           78.0 °C (780)
# 1c 04 06000000  Кількість комірок                    6 (6)
# 1d 04 01000000  Увімкнення ключа заряду         увімк. (1)
# 1e 04 01000000  Увімкнення ключа розряду        увімк. (1)
# 1f 04 01000000  Увімкнення балансира            увімк. (1)
# 20 04 b0360000  Ємність батареї                  14 Ah (14)
# 21 04 d0070000  Затримка SCP                   2000 uS (2000)
# 22 04 04100000  Напруга початку балансування     4.1 V (4100)
# ...
# 27 04 01000000  Увімкнення обігріву             увімк. (1)
# 28 04 01000000  Вимкнути датчики температури    увімк. (1)
# 2b 04 01000000  Дисплей завжди увімкнений       увімк. (1)
# 2d 04 01000000  Увімкнення розумного сну        увімк. (1)
# 2e 04 01000000  Вимкнути модуль PCL             увімк. (1)
# 2f 04 01000000  Періодичне збереження даних     увімк. (1)
# 30 04 01000000  Режим буферного заряду          увімк. (1)
# ...
# 39 01 17000000  Час розумного сну                 23 h (23)
# ...
# 64 04 983a0000  Калібрування напруги           15.00 V (15000)
# 67 04 c8000000  Калібрування струму              2.0 A (200)
# 6b 04 01000000  Аварійний режим                 увімк. (1)
# 6e 01 3a        Калібрування SOC                   58 % (58)
# 6f 01 5d        Калібрування SOH                   93 % (93)
# ...
# b3 01 14        Час запитаної напруги заряду     2.0 h (20)
# b4 01 5a        Час запитаної буферної напруги   9.0 h (90)
# b7 01 00        SOC для Re-Bulk                    0 % (0)

# https://github.com/syssi/esphome-jk-bms/issues/276#issuecomment-1468145528
# https://github.com/syssi/esphome-jk-bms/issues/1051

CONF_SMART_SLEEP_VOLTAGE = "smart_sleep_voltage"
CONF_CELL_VOLTAGE_UNDERVOLTAGE_PROTECTION = "cell_voltage_undervoltage_protection"
CONF_CELL_VOLTAGE_UNDERVOLTAGE_RECOVERY = "cell_voltage_undervoltage_recovery"
CONF_CELL_VOLTAGE_OVERVOLTAGE_PROTECTION = "cell_voltage_overvoltage_protection"
CONF_CELL_VOLTAGE_OVERVOLTAGE_RECOVERY = "cell_voltage_overvoltage_recovery"
CONF_BALANCE_TRIGGER_VOLTAGE = "balance_trigger_voltage"
CONF_CELL_SOC100_VOLTAGE = "cell_soc100_voltage"
CONF_CELL_SOC0_VOLTAGE = "cell_soc0_voltage"
CONF_CELL_REQUEST_CHARGE_VOLTAGE = "cell_request_charge_voltage"
CONF_CELL_REQUEST_FLOAT_VOLTAGE = "cell_request_float_voltage"
CONF_CELL_REQUEST_CHARGE_VOLTAGE_TIME = "cell_request_charge_voltage_time"
CONF_CELL_REQUEST_FLOAT_VOLTAGE_TIME = "cell_request_float_voltage_time"
CONF_RE_BULK_SOC = "re_bulk_soc"
CONF_SOC_CALIBRATION = "soc_calibration"
CONF_SOH_CALIBRATION = "soh_calibration"

CONF_CELL_COUNT = "cell_count"
CONF_TOTAL_BATTERY_CAPACITY = "total_battery_capacity"

CONF_BALANCING_START_VOLTAGE = "balancing_start_voltage"
CONF_VOLTAGE_CALIBRATION = "voltage_calibration"
CONF_CURRENT_CALIBRATION = "current_calibration"
CONF_POWER_OFF_VOLTAGE = "power_off_voltage"
CONF_MAX_BALANCE_CURRENT = "max_balance_current"
CONF_MAX_CHARGE_CURRENT = "max_charge_current"
CONF_MAX_DISCHARGE_CURRENT = "max_discharge_current"

CONF_CHARGE_OVERCURRENT_PROTECTION_DELAY = "charge_overcurrent_protection_delay"
CONF_CHARGE_OVERCURRENT_PROTECTION_RECOVERY_TIME = (
    "charge_overcurrent_protection_recovery_time"
)
CONF_DISCHARGE_OVERCURRENT_PROTECTION_DELAY = "discharge_overcurrent_protection_delay"
CONF_DISCHARGE_OVERCURRENT_PROTECTION_RECOVERY_TIME = (
    "discharge_overcurrent_protection_recovery_time"
)
CONF_SHORT_CIRCUIT_PROTECTION_DELAY = "short_circuit_protection_delay"
CONF_SHORT_CIRCUIT_PROTECTION_RECOVERY_TIME = "short_circuit_protection_recovery_time"
CONF_CHARGE_OVERTEMPERATURE_PROTECTION = "charge_overtemperature_protection"
CONF_CHARGE_OVERTMPERATURE_PROTECTION_RECOVERY = (
    "charge_overtemperature_protection_recovery"
)
CONF_DISCHARGE_OVERTEMPERATURE_PROTECTION = "discharge_overtemperature_protection"
CONF_DISCHARGE_OVERTEMPERATURE_PROTECTION_RECOVERY = (
    "discharge_overtemperature_protection_recovery"
)
CONF_CHARGE_UNDERTEMPERATURE_PROTECTION = "charge_undertemperature_protection"
CONF_CHARGE_UNDERTMPERATURE_PROTECTION_RECOVERY = (
    "charge_undertemperature_protection_recovery"
)
CONF_DISCHARGE_UNDERTEMPERATURE_PROTECTION = "discharge_undertemperature_protection"
CONF_DISCHARGE_UNDERTEMPERATURE_PROTECTION_RECOVERY = (
    "discharge_undertemperature_protection_recovery"
)
CONF_MOSFET_OVERTEMPERATURE_PROTECTION = "mosfet_overtemperature_protection"
CONF_MOSFET_OVERTEMPERATURE_PROTECTION_RECOVERY = (
    "mosfet_overtemperature_protection_recovery"
)
CONF_DISCHARGE_PRECHARGE_TIME = "discharge_precharge_time"
CONF_HEATING_START_TEMPERATURE = "heating_start_temperature"
CONF_HEATING_STOP_TEMPERATURE = "heating_stop_temperature"
CONF_SMART_SLEEP_DELAY = "smart_sleep_delay"
CONF_EMERGENCY_DURATION = "emergency_duration"

try:
    from esphome.components.const import UNIT_AMPERE_HOUR
except ImportError:  # ESPHome < 2026.2.0
    UNIT_AMPERE_HOUR = "Ah"
UNIT_MICROSECONDS = "μs"

NUMBERS = {
    # JK04, JK02_24S, JK02_32S, factor, length, jk04_length
    CONF_SMART_SLEEP_VOLTAGE: [0x00, 0x01, 0x01, 1000.0, 1, 0],
    CONF_CELL_VOLTAGE_UNDERVOLTAGE_PROTECTION: [0x00, 0x02, 0x02, 1000.0, 4, 0],
    CONF_CELL_VOLTAGE_UNDERVOLTAGE_RECOVERY: [0x00, 0x03, 0x03, 1000.0, 4, 0],
    CONF_CELL_VOLTAGE_OVERVOLTAGE_PROTECTION: [0x00, 0x04, 0x04, 1000.0, 4, 0],
    CONF_CELL_VOLTAGE_OVERVOLTAGE_RECOVERY: [0x00, 0x05, 0x05, 1000.0, 4, 0],
    CONF_BALANCE_TRIGGER_VOLTAGE: [
        0x64,
        0x06,
        0x06,
        1000.0,
        4,
        4,
    ],  # JK04: [0.002...1.0] V
    CONF_CELL_SOC100_VOLTAGE: [0x00, 0x07, 0x07, 1000.0, 4, 0],
    CONF_CELL_SOC0_VOLTAGE: [0x00, 0x08, 0x08, 1000.0, 4, 0],
    CONF_CELL_REQUEST_CHARGE_VOLTAGE: [0x00, 0x09, 0x09, 1000.0, 4, 0],
    CONF_CELL_REQUEST_FLOAT_VOLTAGE: [0x00, 0x0A, 0x0A, 1000.0, 4, 0],
    CONF_CELL_REQUEST_CHARGE_VOLTAGE_TIME: [0x00, 0x00, 0xB3, 10.0, 1, 0],
    CONF_CELL_REQUEST_FLOAT_VOLTAGE_TIME: [0x00, 0x00, 0xB4, 10.0, 1, 0],
    CONF_RE_BULK_SOC: [0x00, 0x00, 0xB7, 1.0, 1, 0],
    CONF_SOC_CALIBRATION: [0x00, 0x00, 0x6E, 1.0, 1, 0],
    CONF_SOH_CALIBRATION: [0x00, 0x00, 0x6F, 1.0, 1, 0],
    CONF_CELL_COUNT: [0x1C, 0x1C, 0x1C, 1.0, 4, 2],  # JK04: uint16 (len=2); [1...24]
    CONF_TOTAL_BATTERY_CAPACITY: [0x00, 0x20, 0x20, 1000.0, 4, 0],
    CONF_BALANCING_START_VOLTAGE: [
        0x58,
        0x26,
        0x22,
        1000.0,
        4,
        4,
    ],  # JK04: [1.0...4.20] V
    CONF_VOLTAGE_CALIBRATION: [
        0x44,
        0x21,
        0x64,
        1000.0,
        4,
        4,
    ],  # JK04: сире значення Vref [2.80...3.20] V (застосунок показує напругу батареї [48.868...55.849] V для 16S)
    CONF_CURRENT_CALIBRATION: [0x00, 0x24, 0x67, 1000.0, 4, 0],
    CONF_POWER_OFF_VOLTAGE: [0x20, 0x0B, 0x0B, 1000.0, 4, 4],  # JK04: [2.0...3.700] V
    CONF_MAX_BALANCE_CURRENT: [0x68, 0x13, 0x13, 1000.0, 4, 4],  # JK04: [0.1...10.0] A
    CONF_MAX_CHARGE_CURRENT: [0x00, 0x0C, 0x0C, 1000.0, 4, 0],
    CONF_MAX_DISCHARGE_CURRENT: [0x00, 0x0F, 0x0F, 1000.0, 4, 0],
    CONF_CHARGE_OVERCURRENT_PROTECTION_DELAY: [0x00, 0x0D, 0x0D, 1.0, 4, 0],
    CONF_CHARGE_OVERCURRENT_PROTECTION_RECOVERY_TIME: [0x00, 0x0E, 0x0E, 1.0, 4, 0],
    CONF_DISCHARGE_OVERCURRENT_PROTECTION_DELAY: [0x00, 0x10, 0x10, 1.0, 4, 0],
    CONF_DISCHARGE_OVERCURRENT_PROTECTION_RECOVERY_TIME: [0x00, 0x11, 0x11, 1.0, 4, 0],
    CONF_SHORT_CIRCUIT_PROTECTION_DELAY: [0x00, 0x25, 0x21, 1.0, 4, 0],
    CONF_SHORT_CIRCUIT_PROTECTION_RECOVERY_TIME: [0x00, 0x12, 0x12, 1.0, 4, 0],
    CONF_CHARGE_OVERTEMPERATURE_PROTECTION: [0x00, 0x14, 0x14, 10.0, 4, 0],
    CONF_CHARGE_OVERTMPERATURE_PROTECTION_RECOVERY: [0x00, 0x15, 0x15, 10.0, 4, 0],
    CONF_DISCHARGE_OVERTEMPERATURE_PROTECTION: [0x00, 0x16, 0x16, 10.0, 4, 0],
    CONF_DISCHARGE_OVERTEMPERATURE_PROTECTION_RECOVERY: [0x00, 0x17, 0x17, 10.0, 4, 0],
    CONF_CHARGE_UNDERTEMPERATURE_PROTECTION: [0x00, 0x18, 0x18, 10.0, 4, 0],
    CONF_CHARGE_UNDERTMPERATURE_PROTECTION_RECOVERY: [0x00, 0x19, 0x19, 10.0, 4, 0],
    CONF_DISCHARGE_UNDERTEMPERATURE_PROTECTION: [0x00, 0x00, 0x3A, 1.0, 1, 0],
    CONF_DISCHARGE_UNDERTEMPERATURE_PROTECTION_RECOVERY: [0x00, 0x00, 0x3B, 1.0, 1, 0],
    CONF_MOSFET_OVERTEMPERATURE_PROTECTION: [0x00, 0x1A, 0x1A, 10.0, 4, 0],
    CONF_MOSFET_OVERTEMPERATURE_PROTECTION_RECOVERY: [0x00, 0x1B, 0x1B, 10.0, 4, 0],
    CONF_DISCHARGE_PRECHARGE_TIME: [0x00, 0x00, 0x25, 1.0, 4, 0],
    CONF_HEATING_START_TEMPERATURE: [0x00, 0x00, 0x37, 1.0, 1, 0],
    CONF_HEATING_STOP_TEMPERATURE: [0x00, 0x00, 0x38, 1.0, 1, 0],
    CONF_SMART_SLEEP_DELAY: [0x00, 0x00, 0x39, 1.0, 1, 0],
    CONF_EMERGENCY_DURATION: [0x00, 0x00, 0xB5, 1.0, 1, 0],
}

JkNumber = jk_bms_ble_ns.class_("JkNumber", number.Number, cg.Component)

JK_NUMBER_SCHEMA = (
    number.number_schema(
        JkNumber,
        icon=ICON_EMPTY,
        entity_category=ENTITY_CATEGORY_CONFIG,
        unit_of_measurement=UNIT_VOLT,
    )
    .extend(
        {
            cv.Optional(CONF_STEP, default=0.01): cv.float_,
            cv.Optional(CONF_MODE, default="BOX"): cv.enum(
                number.NUMBER_MODES, upper=True
            ),
        }
    )
    .extend(cv.COMPONENT_SCHEMA)
)

_RENAMED_NUMBERS = {
    "power_tube_overtemperature_protection": "mosfet_overtemperature_protection",
    "power_tube_overtemperature_protection_recovery": "mosfet_overtemperature_protection_recovery",
    "balance_starting_voltage": "balancing_start_voltage",
}

_NUMBER_CONFIG_SCHEMA = JK_BMS_BLE_COMPONENT_SCHEMA.extend(
    {
        cv.Optional(CONF_SMART_SLEEP_VOLTAGE): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0.003): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=3.650): cv.float_,
                cv.Optional(CONF_STEP, default=0.001): cv.float_,
            }
        ),
        cv.Optional(CONF_CELL_VOLTAGE_OVERVOLTAGE_PROTECTION): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=1.2): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=4.350): cv.float_,
                cv.Optional(CONF_STEP, default=0.001): cv.float_,
            }
        ),
        cv.Optional(CONF_CELL_VOLTAGE_OVERVOLTAGE_RECOVERY): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=1.2): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=4.350): cv.float_,
                cv.Optional(CONF_STEP, default=0.001): cv.float_,
            }
        ),
        cv.Optional(CONF_CELL_VOLTAGE_UNDERVOLTAGE_RECOVERY): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=1.2): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=4.350): cv.float_,
                cv.Optional(CONF_STEP, default=0.001): cv.float_,
            }
        ),
        cv.Optional(CONF_CELL_VOLTAGE_UNDERVOLTAGE_PROTECTION): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=1.2): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=4.350): cv.float_,
                cv.Optional(CONF_STEP, default=0.001): cv.float_,
            }
        ),
        cv.Optional(CONF_BALANCE_TRIGGER_VOLTAGE): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0.003): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=1.0): cv.float_,
                cv.Optional(CONF_STEP, default=0.001): cv.float_,
            }
        ),
        cv.Optional(CONF_CELL_SOC100_VOLTAGE): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0.003): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=3.650): cv.float_,
                cv.Optional(CONF_STEP, default=0.001): cv.float_,
            }
        ),
        cv.Optional(CONF_CELL_SOC0_VOLTAGE): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0.003): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=3.650): cv.float_,
                cv.Optional(CONF_STEP, default=0.001): cv.float_,
            }
        ),
        cv.Optional(CONF_CELL_REQUEST_CHARGE_VOLTAGE): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0.003): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=3.650): cv.float_,
                cv.Optional(CONF_STEP, default=0.001): cv.float_,
            }
        ),
        cv.Optional(CONF_CELL_REQUEST_FLOAT_VOLTAGE): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0.003): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=3.650): cv.float_,
                cv.Optional(CONF_STEP, default=0.001): cv.float_,
            }
        ),
        cv.Optional(CONF_CELL_REQUEST_CHARGE_VOLTAGE_TIME): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=18.2): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_HOUR
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_CELL_REQUEST_FLOAT_VOLTAGE_TIME): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=18.2): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_HOUR
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_RE_BULK_SOC): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=50): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_PERCENT
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_SOC_CALIBRATION): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=100): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_PERCENT
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_SOH_CALIBRATION): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=100): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_PERCENT
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_CELL_COUNT): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=2): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=32): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_EMPTY
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_TOTAL_BATTERY_CAPACITY): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=2): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=20000): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_AMPERE_HOUR
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_BALANCING_START_VOLTAGE): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=1.20): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=4.25): cv.float_,
                cv.Optional(CONF_STEP, default=0.01): cv.float_,
            }
        ),
        cv.Optional(CONF_VOLTAGE_CALIBRATION): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=1.0): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=200.0): cv.float_,
                cv.Optional(CONF_STEP, default=0.01): cv.float_,
            }
        ),
        cv.Optional(CONF_CURRENT_CALIBRATION): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0.0): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=1000.0): cv.float_,
                cv.Optional(CONF_STEP, default=0.001): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_AMPERE
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_POWER_OFF_VOLTAGE): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=1.20): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=4.35): cv.float_,
                cv.Optional(CONF_STEP, default=0.01): cv.float_,
            }
        ),
        cv.Optional(CONF_MAX_BALANCE_CURRENT): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0.3): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=15.0): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_AMPERE
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_MAX_CHARGE_CURRENT): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=1.0): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=600.1): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_AMPERE
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_MAX_DISCHARGE_CURRENT): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=1.0): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=1200.1): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_AMPERE
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_CHARGE_OVERCURRENT_PROTECTION_DELAY): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=2): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=600): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_SECOND
                ): cv.string_strict,
            }
        ),
        cv.Optional(
            CONF_CHARGE_OVERCURRENT_PROTECTION_RECOVERY_TIME
        ): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=2): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=600): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_SECOND
                ): cv.string_strict,
            }
        ),
        cv.Optional(
            CONF_DISCHARGE_OVERCURRENT_PROTECTION_DELAY
        ): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=2): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=600): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_SECOND
                ): cv.string_strict,
            }
        ),
        cv.Optional(
            CONF_DISCHARGE_OVERCURRENT_PROTECTION_RECOVERY_TIME
        ): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=2): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=600): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_SECOND
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_SHORT_CIRCUIT_PROTECTION_DELAY): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=1000000): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_MICROSECONDS
                ): cv.string_strict,
            }
        ),
        cv.Optional(
            CONF_SHORT_CIRCUIT_PROTECTION_RECOVERY_TIME
        ): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=2): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=600): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_SECOND
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_CHARGE_OVERTEMPERATURE_PROTECTION): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=30): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=80): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_CELSIUS
                ): cv.string_strict,
            }
        ),
        cv.Optional(
            CONF_CHARGE_OVERTMPERATURE_PROTECTION_RECOVERY
        ): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=30): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=80): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_CELSIUS
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_DISCHARGE_OVERTEMPERATURE_PROTECTION): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=30): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=80): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_CELSIUS
                ): cv.string_strict,
            }
        ),
        cv.Optional(
            CONF_DISCHARGE_OVERTEMPERATURE_PROTECTION_RECOVERY
        ): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=30): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=80): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_CELSIUS
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_CHARGE_UNDERTEMPERATURE_PROTECTION): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=-45): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=20): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_CELSIUS
                ): cv.string_strict,
            }
        ),
        cv.Optional(
            CONF_CHARGE_UNDERTMPERATURE_PROTECTION_RECOVERY
        ): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=-45): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=20): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_CELSIUS
                ): cv.string_strict,
            }
        ),
        cv.Optional(
            CONF_DISCHARGE_UNDERTEMPERATURE_PROTECTION
        ): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=-40): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=100): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_CELSIUS
                ): cv.string_strict,
            }
        ),
        cv.Optional(
            CONF_DISCHARGE_UNDERTEMPERATURE_PROTECTION_RECOVERY
        ): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=-40): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=100): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_CELSIUS
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_MOSFET_OVERTEMPERATURE_PROTECTION): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=50): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=110): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_CELSIUS
                ): cv.string_strict,
            }
        ),
        cv.Optional(
            CONF_MOSFET_OVERTEMPERATURE_PROTECTION_RECOVERY
        ): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=50): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=110): cv.float_,
                cv.Optional(CONF_STEP, default=0.1): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_CELSIUS
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_DISCHARGE_PRECHARGE_TIME): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=0.0): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=255.0): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_SECOND
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_HEATING_START_TEMPERATURE): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=-40): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=100): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_CELSIUS
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_HEATING_STOP_TEMPERATURE): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=-40): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=100): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_CELSIUS
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_SMART_SLEEP_DELAY): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=1): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=100): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_HOUR
                ): cv.string_strict,
            }
        ),
        cv.Optional(CONF_EMERGENCY_DURATION): JK_NUMBER_SCHEMA.extend(
            {
                cv.Optional(CONF_MIN_VALUE, default=1): cv.float_,
                cv.Optional(CONF_MAX_VALUE, default=255): cv.float_,
                cv.Optional(CONF_STEP, default=1.0): cv.float_,
                cv.Optional(
                    CONF_UNIT_OF_MEASUREMENT, default=UNIT_MINUTE
                ): cv.string_strict,
            }
        ),
    }
)


def _validate_number_bounds(config):
    for key in NUMBERS:
        if key not in config:
            continue
        item = config[key]
        for option in (CONF_MIN_VALUE, CONF_MAX_VALUE, CONF_STEP):
            if not math.isfinite(item[option]):
                raise cv.Invalid(
                    "Number limits and step must be finite", path=[key, option]
                )
        if item[CONF_MIN_VALUE] > item[CONF_MAX_VALUE]:
            raise cv.Invalid(
                "min_value must not exceed max_value", path=[key, CONF_MIN_VALUE]
            )
        if item[CONF_STEP] <= 0:
            raise cv.Invalid("step must be greater than zero", path=[key, CONF_STEP])
    return config


CONFIG_SCHEMA = cv.All(
    deprecated_renames(_RENAMED_NUMBERS), _NUMBER_CONFIG_SCHEMA, _validate_number_bounds
)


async def to_code(config):
    hub = await cg.get_variable(config[CONF_JK_BMS_BLE_ID])
    for key, address in NUMBERS.items():
        if key in config:
            conf = config[key]
            var = await number.new_number(
                conf,
                min_value=conf[CONF_MIN_VALUE],
                max_value=conf[CONF_MAX_VALUE],
                step=conf[CONF_STEP],
            )
            await cg.register_component(var, conf)
            cg.add(getattr(hub, f"set_{key}_number")(var))
            cg.add(var.set_parent(hub))
            cg.add(var.set_jk04_holding_register(address[0]))
            cg.add(var.set_jk02_holding_register(address[1]))
            cg.add(var.set_jk02_32s_holding_register(address[2]))
            cg.add(var.set_factor(address[3]))
            cg.add(var.set_length(address[4]))
            cg.add(var.set_jk04_length(address[5]))
