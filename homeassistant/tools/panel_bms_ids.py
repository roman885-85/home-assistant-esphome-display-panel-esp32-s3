# -*- coding: utf-8 -*-
"""Дати сутностям BMS панелі ES3C28P адреси старого моста (ESP32-C3), щоб історія BMS1 тривала:
  «BMS1 …» → *.jk_bms_…,  «BMS2 …» → *.jk_bms_2_…
Запуск: /usr/bin/python3 panel_bms_ids.py            — лише показати план
        /usr/bin/python3 panel_bms_ids.py --apply    — перейменувати
        /usr/bin/python3 panel_bms_ids.py --apply --remove-old  — спершу зберегти й прибрати старий запис «jk-bms»
Записи старого моста перед видаленням зберігаються в backups/ (історія в базі HA лишається за адресами)."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA

# назва в прошивці (без «BMSn ») → суфікс адреси
MAP = {
    "State of charge": "state_of_charge", "Total voltage": "total_voltage", "Current": "current", "Power": "power",
    "Capacity remaining": "capacity_remaining", "Min cell voltage": "min_cell_voltage", "Max cell voltage": "max_cell_voltage",
    "Delta cell voltage": "delta_cell_voltage", "Temperature 1": "temperature_sensor_1", "Temperature 2": "temperature_sensor_2",
    "MOSFET temperature": "mosfet_temperature", "Charging cycles": "charging_cycles", "Balancing current": "balancing_current",
    "Errors": "errors", "Online": "online_status", "Charging state": "charging", "Discharging state": "discharging",
    "Balancing": "balancing", "Charging": "charging", "Discharging": "discharging", "Balancer": "balancer",
    "Bluetooth connection": "enable_bluetooth_connection",
    **{"Cell voltage %d" % k: "cell_voltage_%d" % k for k in range(1, 7)},
    # повний набір, як у старого мосту (адреси старого мосту там, де ключі перейменовано в компоненті)
    "Full charge capacity": "total_battery_capacity_setting", "Balancer status": "balancer_status",
    "Errors bitmask": "errors_bitmask_hex", "Balancing start voltage": "balance_starting_voltage",
    "MOSFET overtemperature protection": "power_tube_overtemperature_protection",
    "MOSFET overtemperature protection recovery": "power_tube_overtemperature_protection_recovery",
    "Bluetooth signal": "bluetooth_signal",
}
def suffix_for(rest):
    """Відповідник адреси: явний із MAP або назва малими літерами через «_» (як робив старий міст)."""
    return MAP.get(rest) or rest.lower().replace(" ", "_")
# українські назви для HA (те, що бачить власник)
UK = {
    "state_of_charge": "заряд", "total_voltage": "напруга", "current": "струм", "power": "потужність",
    "capacity_remaining": "залишок ємності", "min_cell_voltage": "мін. комірка", "max_cell_voltage": "макс. комірка",
    "delta_cell_voltage": "різниця комірок", "temperature_sensor_1": "температура 1", "temperature_sensor_2": "температура 2",
    "mosfet_temperature": "температура ключів", "charging_cycles": "цикли", "balancing_current": "струм балансування",
    "errors": "помилки", "online_status": "на зв’язку", "balancing": "балансування", "balancer": "балансир",
    "enable_bluetooth_connection": "з’єднання Bluetooth",
    **{"cell_voltage_%d" % k: "комірка %d" % k for k in range(1, 7)},
    **{"cell_resistance_%d" % k: "опір комірки %d" % k for k in range(1, 7)},
    "charging_power": "потужність заряду", "discharging_power": "потужність розряду",
    "total_battery_capacity_setting": "ємність (налаштування)", "min_voltage_cell": "№ найнижчої комірки",
    "max_voltage_cell": "№ найвищої комірки", "average_cell_voltage": "середня комірка", "balancer_status": "стан балансира",
    "total_charging_cycle_capacity": "ємність усіх циклів", "total_runtime": "час роботи",
    "emergency_time_countdown": "аварійний режим: лишилось", "bluetooth_signal": "сигнал Bluetooth",
    "errors_bitmask_hex": "код помилок", "total_runtime_formatted": "час роботи (текст)",
    "retrieve_settings": "прочитати налаштування", "retrieve_device_info": "прочитати відомості",
    "emergency": "аварійний режим", "disable_temperature_sensors": "вимкнути датчики температури",
    "display_always_on": "дисплей завжди", "smart_sleep": "розумний сон", "disable_pcl_module": "вимкнути модуль PCL",
    "timed_stored_data": "запис даних за часом", "charging_float_mode": "режим підтримки заряду",
    "balance_trigger_voltage": "поріг різниці для балансування", "cell_count": "кількість комірок",
    "total_battery_capacity": "ємність батареї", "cell_voltage_overvoltage_protection": "захист: перенапруга комірки",
    "cell_voltage_overvoltage_recovery": "відновлення після перенапруги",
    "cell_voltage_undervoltage_protection": "захист: недонапруга комірки",
    "cell_voltage_undervoltage_recovery": "відновлення після недонапруги",
    "balance_starting_voltage": "напруга початку балансування", "voltage_calibration": "калібрування напруги",
    "current_calibration": "калібрування струму", "power_off_voltage": "напруга вимкнення",
    "max_balance_current": "макс. струм балансування", "max_charge_current": "макс. струм заряду",
    "max_discharge_current": "макс. струм розряду", "smart_sleep_voltage": "напруга розумного сну",
    "cell_soc100_voltage": "комірка: напруга 100 %", "cell_soc0_voltage": "комірка: напруга 0 %",
    "cell_request_charge_voltage": "запит заряду: напруга", "cell_request_float_voltage": "запит підтримки: напруга",
    "cell_request_charge_voltage_time": "запит заряду: час", "cell_request_float_voltage_time": "запит підтримки: час",
    "charge_overcurrent_protection_delay": "струм заряду: затримка захисту",
    "charge_overcurrent_protection_recovery_time": "струм заряду: відновлення",
    "discharge_overcurrent_protection_delay": "струм розряду: затримка захисту",
    "discharge_overcurrent_protection_recovery_time": "струм розряду: відновлення",
    "short_circuit_protection_delay": "КЗ: затримка захисту", "short_circuit_protection_recovery_time": "КЗ: відновлення",
    "charge_overtemperature_protection": "заряд: макс. температура",
    "charge_overtemperature_protection_recovery": "заряд: відновлення після перегріву",
    "discharge_overtemperature_protection": "розряд: макс. температура",
    "discharge_overtemperature_protection_recovery": "розряд: відновлення після перегріву",
    "charge_undertemperature_protection": "заряд: мін. температура",
    "charge_undertemperature_protection_recovery": "заряд: відновлення після холоду",
    "power_tube_overtemperature_protection": "ключі: макс. температура",
    "power_tube_overtemperature_protection_recovery": "ключі: відновлення після перегріву",
}
UK_BY_DOMAIN = {("switch", "charging"): "заряд дозволено", ("switch", "discharging"): "розряд дозволено",
                ("binary_sensor", "charging"): "заряджається", ("binary_sensor", "discharging"): "розряджається"}

apply, remove_old = "--apply" in sys.argv, "--remove-old" in sys.argv
ha = HA()
entries = ha.call({"type": "config_entries/get", "domain": "esphome"})["result"]
old = [e for e in entries if e["title"] == "jk-bms"]
panel = [e for e in entries if e["title"] in ("ha-panel", "Панель HA")]
if not panel:
    sys.exit("панелі ще немає в HA")
reg = ha.call({"type": "config/entity_registry/list"})["result"]
taken = {e["entity_id"]: e for e in reg}
old_ids = {e["entity_id"] for e in reg if old and e.get("config_entry_id") == old[0]["entry_id"]}

if apply and remove_old and old:
    ts = time.strftime("%Y%m%d-%H%M%S")
    path = os.path.join(os.path.dirname(__file__), "..", "backups", "old-jk-bms-entry-%s.json" % ts)
    json.dump({"entry": old[0], "entities": [e for e in reg if e["entity_id"] in old_ids]},
              open(path, "w"), ensure_ascii=False, indent=1)
    print("збережено", os.path.normpath(path))
    from ha_ws import rest
    print("старий запис «jk-bms» прибрано:", rest("DELETE", "/api/config/config_entries/entry/" + old[0]["entry_id"]))
    time.sleep(2)
    reg = ha.call({"type": "config/entity_registry/list"})["result"]
    taken = {e["entity_id"]: e for e in reg}

plan = []
for e in reg:
    if e.get("config_entry_id") != panel[0]["entry_id"]:
        continue
    nm = e.get("original_name") or ""
    if not (nm.startswith("BMS1 ") or nm.startswith("BMS2 ")):
        continue
    n, rest = nm[3], nm[5:]
    suf = suffix_for(rest)
    dom = e["entity_id"].split(".")[0]
    new = "%s.%s_%s" % (dom, "jk_bms" if n == "1" else "jk_bms_2", suf)
    label = "BMS %s" % UK_BY_DOMAIN.get((dom, suf), UK.get(suf, rest))   # BMS одна (власник 03.11)
    plan.append((e["entity_id"], new, label))

busy = 0
for cur, new, label in sorted(plan, key=lambda p: p[1]):
    state = "готово" if cur == new else ("ЗАЙНЯТО старим мостом" if new in old_ids else ("зайнято" if new in taken else ""))
    busy += state.startswith("ЗАЙНЯТО")
    print("%-55s → %-50s «%s» %s" % (cur, new, label, state))
    if apply and cur != new and new not in taken:
        r = ha.call({"type": "config/entity_registry/update", "entity_id": cur, "new_entity_id": new, "name": label})
        print("   ", "ok" if r.get("success") else r.get("error"))
    elif apply and cur == new:
        ha.call({"type": "config/entity_registry/update", "entity_id": cur, "name": label})
if busy and not remove_old:
    print("\n%d адрес зайнято старим мостом: запустіть з --apply --remove-old" % busy)
