# -*- coding: utf-8 -*-
"""Генерує esphome/bms.yaml — міст JK BMS (Bluetooth, JK02_32S) з тим самим набором, що мав старий
міст на ESP32-C3 (бекап HA: config/esphome/bms.yaml), мінус датчики, які за 2024–2025 рр. жодного разу не
дали справжніх значень (температури 3–5, підігрів: у JK_B1A8S10P їх немає).
Запуск: /usr/bin/python3 tools/gen_bms.py   (перезаписує esphome/bms.yaml)"""
import os

# Фільтри публікації: BMS шле кадр кожні 5 с, і кожна сутність давала рядок у базі HA (04.11: ~6000 рядків/год лише
# від BMS — третина всієї бази). Тепер — одразу при помітній зміні (delta), а дрібні дрейфи — не частіше за throttle.
# NaN (BMS не на зв'язку) delta пропускає одразу. Панель малює ті самі значення (оновлення — при зміні або раз на хв).
def OR(throttle, delta):
    return ["filters:", "  - or:", "      - throttle: %s" % throttle, "      - delta: %s" % delta]
# Ключ компонента jk_bms_ble → англійська назва в прошивці (HA-назви українською дає panel_bms_ids.py)
SENSORS = [  # (ключ, назва, id-суфікс або None, додаткові рядки)
    ("state_of_charge", "State of charge", "soc", []),
    ("total_voltage", "Total voltage", "v", OR("60s", 0.02)),
    ("current", "Current", "i", OR("60s", 0.2)),
    ("power", "Power", "p", OR("60s", 5.0)),
    ("charging_power", "Charging power", None, OR("60s", 5.0)),
    ("discharging_power", "Discharging power", None, OR("60s", 5.0)),
    ("capacity_remaining", "Capacity remaining", "cap", OR("300s", 1.0)),
    ("full_charge_capacity", "Full charge capacity", None, ["entity_category: diagnostic"]),  # було total_battery_capacity_setting
    ("min_cell_voltage", "Min cell voltage", "min", OR("60s", 0.003)),
    ("max_cell_voltage", "Max cell voltage", "max", OR("60s", 0.003)),
    ("min_voltage_cell", "Min voltage cell", None, ["entity_category: diagnostic"]),
    ("max_voltage_cell", "Max voltage cell", None, ["entity_category: diagnostic"]),
    ("delta_cell_voltage", "Delta cell voltage", "delta", OR("60s", 0.002)),
    ("average_cell_voltage", "Average cell voltage", None, OR("60s", 0.003)),
] + [("cell_voltage_%d" % k, "Cell voltage %d" % k, "c%d" % k, OR("60s", 0.003)) for k in range(1, 7)] + [
    ("cell_resistance_%d" % k, "Cell resistance %d" % k, None, ["entity_category: diagnostic"] + OR("600s", 0.002)) for k in range(1, 7)] + [
    ("temperature_sensor_1", "Temperature 1", "t1", OR("300s", 0.5)),
    ("temperature_sensor_2", "Temperature 2", "t2", OR("300s", 0.5)),
    ("mosfet_temperature", "MOSFET temperature", "tm", OR("300s", 0.5)),
    ("balancer_status_bitmask", "Balancer status", None, ["entity_category: diagnostic"]),  # було balancing
    ("balancing_current", "Balancing current", "balc", OR("60s", 0.05)),
    ("charging_cycles", "Charging cycles", "cyc", []),
    ("total_charging_cycle_capacity", "Total charging cycle capacity", None, ["entity_category: diagnostic"] + OR("600s", 1.0)),
    ("total_runtime", "Total runtime", None, ["entity_category: diagnostic", "filters:", "  - throttle: 600s"]),
    ("emergency_time_countdown", "Emergency time countdown", None, ["entity_category: diagnostic"] + OR("600s", 1.0)),
]
BINARY = [("online_status", "Online", "online"), ("charging", "Charging state", "chg"),
          ("discharging", "Discharging state", "dis"), ("balancing", "Balancing", "bal")]
SWITCHES = [  # (ключ, назва, категорія)
    ("charging", "Charging", None, "sw_chg"), ("discharging", "Discharging", None, "sw_dis"), ("balancer", "Balancer", None, "sw_bal"),
    ("emergency", "Emergency", "config", None), ("disable_temperature_sensors", "Disable temperature sensors", "config", None),
    ("display_always_on", "Display always on", "config", None), ("smart_sleep", "Smart sleep", "config", None),
    ("disable_pcl_module", "Disable PCL module", "config", None), ("timed_stored_data", "Timed stored data", "config", None),
    ("charging_float_mode", "Charging float mode", "config", None),
]
NUMBERS = [  # усі уставки, що були в старому мості (balance_starting_voltage → balancing_start_voltage,
             # power_tube_* → mosfet_* — нові назви ключів у компоненті)
    ("balance_trigger_voltage", "Balance trigger voltage"), ("cell_count", "Cell count"),
    ("total_battery_capacity", "Total battery capacity"),
    ("cell_voltage_overvoltage_protection", "Cell voltage overvoltage protection"),
    ("cell_voltage_overvoltage_recovery", "Cell voltage overvoltage recovery"),
    ("cell_voltage_undervoltage_protection", "Cell voltage undervoltage protection"),
    ("cell_voltage_undervoltage_recovery", "Cell voltage undervoltage recovery"),
    ("balancing_start_voltage", "Balancing start voltage"), ("voltage_calibration", "Voltage calibration"),
    ("current_calibration", "Current calibration"), ("power_off_voltage", "Power off voltage"),
    ("max_balance_current", "Max balance current"), ("max_charge_current", "Max charge current"),
    ("max_discharge_current", "Max discharge current"), ("smart_sleep_voltage", "Smart sleep voltage"),
    ("cell_soc100_voltage", "Cell SOC100 voltage"), ("cell_soc0_voltage", "Cell SOC0 voltage"),
    ("cell_request_charge_voltage", "Cell request charge voltage"),
    ("cell_request_float_voltage", "Cell request float voltage"),
    ("cell_request_charge_voltage_time", "Cell request charge voltage time"),
    ("cell_request_float_voltage_time", "Cell request float voltage time"),
    ("charge_overcurrent_protection_delay", "Charge overcurrent protection delay"),
    ("charge_overcurrent_protection_recovery_time", "Charge overcurrent protection recovery time"),
    ("discharge_overcurrent_protection_delay", "Discharge overcurrent protection delay"),
    ("discharge_overcurrent_protection_recovery_time", "Discharge overcurrent protection recovery time"),
    ("short_circuit_protection_delay", "Short circuit protection delay"),
    ("short_circuit_protection_recovery_time", "Short circuit protection recovery time"),
    ("charge_overtemperature_protection", "Charge overtemperature protection"),
    ("charge_overtemperature_protection_recovery", "Charge overtemperature protection recovery"),
    ("discharge_overtemperature_protection", "Discharge overtemperature protection"),
    ("discharge_overtemperature_protection_recovery", "Discharge overtemperature protection recovery"),
    ("charge_undertemperature_protection", "Charge undertemperature protection"),
    ("charge_undertemperature_protection_recovery", "Charge undertemperature protection recovery"),
    ("mosfet_overtemperature_protection", "MOSFET overtemperature protection"),
    ("mosfet_overtemperature_protection_recovery", "MOSFET overtemperature protection recovery"),
]
BMS = (1,)  # власник 03.11.2026: BMS одна (AA:BB:CC:DD:EE:01 — хибний запис 08.2024)
BUTTONS = [("retrieve_settings", "Retrieve settings"), ("retrieve_device_info", "Retrieve device info")]
TEXTS = [("errors", "Errors"), ("errors_bitmask_hex", "Errors bitmask"),  # sensor.errors_bitmask прибрано з компонента
         ("total_runtime_formatted", "Total runtime formatted")]

L = ["# ЗГЕНЕРОВАНО tools/gen_bms.py — не правити руками.",
     "# Міст JK BMS (JK_B1A8S10P, батарея з модулів Tesla 6S) по Bluetooth, протокол JK02_32S.",
     "# Набір — як у старого мосту ESP32-C3; дані йдуть у HA через API ESPHome (адреси jk_bms_* і jk_bms_2_*).",
     "", "esp32_ble_tracker:", "  scan_parameters:", "    active: false", "    interval: 1100ms", "    window: 30ms", "",
     "ble_client:"]
for n in BMS:
    L += ["  - mac_address: ${bms%d_mac}" % n, "    id: bms%d_client" % n]
L += ["", "jk_bms_ble:"]
for n in BMS:
    L += ["  - id: bms%d" % n, "    ble_client_id: bms%d_client" % n, "    protocol_version: JK02_32S", "    throttle: 5s"]

def block(domain, items, render):
    out = ["", domain + ":"]
    for n in BMS:
        out += ["  - platform: jk_bms_ble", "    jk_bms_ble_id: bms%d" % n]
        for it in items:
            out += render(n, *it)
    return out

L += block("sensor", SENSORS, lambda n, k, name, sid, extra:
           ["    %s:" % k, "      name: BMS%d %s" % (n, name)] + (["      id: b%d_%s" % (n, sid)] if sid else []) +
           ["      " + e for e in extra])
# рівень сигналу BMS. Поки з'єднано, BMS не оголошує себе — ble_rssi (з реклами) тоді «невідомо» (так було до 04.11).
# Тепер — RSSI самого з'єднання (HCI Read RSSI у контролері панелі, без обміну з BMS — з'єднання не чіпає; зміна
# параметрів з'єднання BMS обриває, див. bms_link.yaml). Без з'єднання — «невідомо», а «чути / не чути» — у bms_link.
for n in BMS:
    L += ["  - platform: ble_client", "    type: rssi", "    ble_client_id: bms%d_client" % n, "    name: BMS%d Bluetooth signal" % n,
          "    id: b%d_rssi" % n, "    entity_category: diagnostic", "    update_interval: 30s"]

def rbin(n, k, name, sid):
    r = ["    %s:" % k, "      name: BMS%d %s" % (n, name)]
    if sid:
        r += ["      id: b%d_%s" % (n, sid)]
    if sid == "online":
        r += ["      trigger_on_initial_state: true", "      on_state:", "        - script.execute: draw_bms"]
    return r
L += block("binary_sensor", BINARY, rbin)
L += block("switch", SWITCHES, lambda n, k, name, cat, sid:
           ["    %s:" % k, "      name: BMS%d %s" % (n, name)] + (["      id: b%d_%s" % (n, sid)] if sid else []) +
           (["      entity_category: %s" % cat] if cat else []))
for n in BMS:
    L += ["  - platform: ble_client", "    ble_client_id: bms%d_client" % n, "    name: BMS%d Bluetooth connection" % n,
          "    entity_category: config"]
# Межі уставок під комірки NMC (модулі Tesla 6S: 100 % ≈ 4,18 В, 0 % ≈ 2,75 В). Типові межі компонента — для LiFePO4
# (до 3,65 В), і HA не давав виставити, наприклад, «напругу 100 %» 4,18 В (власник 03.11: «не работает настройка bms»).
LIMITS = {"smart_sleep_voltage": (2.0, 4.35), "cell_soc100_voltage": (2.0, 4.35), "cell_soc0_voltage": (2.0, 4.35),
          "cell_request_charge_voltage": (0.003, 4.35), "cell_request_float_voltage": (0.003, 4.35)}
def rnum(n, k, name):
    r = ["    %s:" % k, "      name: BMS%d %s" % (n, name)]
    if k in LIMITS:
        r += ["      min_value: %g" % LIMITS[k][0], "      max_value: %g" % LIMITS[k][1]]
    return r
L += block("number", NUMBERS, rnum)
L += block("button", BUTTONS, lambda n, k, name: ["    %s:" % k, "      name: BMS%d %s" % (n, name)])
L += block("text_sensor", TEXTS, lambda n, k, name: ["    %s:" % k, "      name: BMS%d %s" % (n, name)])

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "esphome", "bms.yaml")
open(out, "w", encoding="utf-8").write("\n".join(L) + "\n")
print("записано", os.path.normpath(out), len(L), "рядків;", "BMS:", len(BMS), "датчиків", len(BMS) * (len(SENSORS) + 1), "уставок", len(BMS) * len(NUMBERS))
