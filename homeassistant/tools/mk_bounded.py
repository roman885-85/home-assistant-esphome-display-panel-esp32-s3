# -*- coding: utf-8 -*-
"""Обмежені налаштування інвертора: шаблонні числа HA з безпечними межами, що пишуть у справжню сутність інтеграції.
Межі — перетин дозволеного інвертором (метадані SmartESS) і безпечного для 6S Li-ion (макс. 25,2 В).
Запуск: /usr/bin/python3 mk_bounded.py [--apply]"""
import json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, HA_URL, token
APPLY = "--apply" in sys.argv
N = "number.anenji_4200_protocol_1_"
INV_DEVICE = "0e41f14675018d89ad8c1e49e1a35596"
# object_id, назва, справжня сутність, min, max, step, одиниця (15.11, Т144: українською — В, А, хв, дн; mk_units_uk.py)
SPECS = [
    ("inv_set_bulk_voltage", "Напруга заряду (25,0–25,2 В)", N + "battery_bulk_voltage", 25.0, 25.2, 0.1, "В"),
    ("inv_set_float_voltage", "Напруга підтримки (24,0–25,1 В)", N + "battery_float_voltage", 24.0, 25.1, 0.1, "В"),
    ("inv_set_cutoff_voltage", "Відключення без мережі (20,0–23,0 В)", N + "battery_under_voltage_off_grid", 20.0, 23.0, 0.1, "В"),
    ("inv_set_back_to_grid_voltage", "Перехід на мережу нижче (21,0–25,1 В)", N + "battery_under_voltage", 21.0, 25.1, 0.1, "В"),
    ("inv_set_overvoltage", "Захист від перенапруги (27,1–30,0 В)", N + "battery_overvoltage_protection", 27.1, 30.0, 0.1, "В"),
    ("inv_set_max_charge_current", "Макс. струм заряду (10–80 А)", N + "max_charge_current", 10, 80, 1, "А"),
    ("inv_set_max_ac_charge_current", "Струм заряду від мережі (2–80 А)", N + "max_ac_charge_current", 2, 80, 1, "А"),
    ("inv_set_cv_to_float_time", "Час до підтримки (0–900 хв)", N + "time_from_c_v_to_floating_charge", 0, 900, 1, "хв"),
    ("inv_set_eq_voltage", "EQ: напруга (25,0–25,2 В)", N + "battery_equalization_voltage", 25.0, 25.2, 0.1, "В"),
    ("inv_set_eq_time", "EQ: тривалість (0–900 хв)", N + "battery_equalization_time", 0, 900, 5, "хв"),
    ("inv_set_eq_timeout", "EQ: тайм-аут (0–900 хв)", N + "battery_equalization_timeout", 0, 900, 5, "хв"),
    ("inv_set_eq_interval", "EQ: інтервал (1–90 діб)", N + "battery_equalization_interval", 1, 90, 1, "дн"),
    ("inv_set_soc_cutoff", "Відключення за зарядом (0–100 %)", N + "off_grid_mode_battery_discharge_soc_protection_value", 0, 100, 1, "%"),
    ("inv_set_soc_grid_protect", "Захист за зарядом при мережі (0–100 %)", N + "low_dc_protection_soc_in_grid_mode", 0, 100, 1, "%"),
    ("inv_set_soc_recovery", "Відновлення розряду за зарядом (0–100 %)", N + "soc_recovery_value_of_battery_discharge_in_mains_mode", 0, 100, 1, "%"),
]
def post(path, body):
    req = urllib.request.Request(HA_URL + path, data=json.dumps(body).encode(), method="POST", headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (Macintosh) ha-tools/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())
ha = HA()
reg = {e["entity_id"]: e for e in ha.call({"type": "config/entity_registry/list"})["result"]}
st = {s["entity_id"]: s for s in ha.call({"type": "get_states"})["result"]}
made = []
for oid, title, real, lo, hi, step, unit in SPECS:
    cur = st.get(real, {}).get("state")
    inside = cur not in (None, "unknown", "unavailable") and lo <= float(cur) <= hi
    print("%-30s %-48s зараз %-6s %s" % (oid, title, cur, "у межах" if inside else "ПОЗА МЕЖАМИ — показуватиметься як є, записати можна лише в межах"))
    if not APPLY or ("number." + oid) in reg:
        continue
    f = post("/api/config/config_entries/flow", {"handler": "template", "show_advanced_options": True})
    f = post("/api/config/config_entries/flow/" + f["flow_id"], {"next_step_id": "number"})
    data = {"name": oid, "state": "{{ states('%s') | float(0) }}" % real, "min": lo, "max": hi, "step": step,
            "unit_of_measurement": unit, "device_id": INV_DEVICE,
            "set_value": [{"action": "number.set_value", "target": {"entity_id": real},
                           "data": {"value": "{{ [[value | float, %s] | max, %s] | min }}" % (lo, hi)}}],
            "additional_options": {"availability": "{{ has_value('%s') }}" % real}}
    r = post("/api/config/config_entries/flow/" + f["flow_id"], data)
    if r.get("type") != "create_entry":
        print("   ПОМИЛКА:", json.dumps(r, ensure_ascii=False)[:400]); continue
    time.sleep(0.8)
    ents = [e for e in ha.call({"type": "config/entity_registry/list"})["result"] if e.get("config_entry_id") == r["result"]["entry_id"]]
    for e in ents:
        upd = {"type": "config/entity_registry/update", "entity_id": e["entity_id"], "name": title}
        if e["entity_id"] != "number." + oid:
            upd["new_entity_id"] = "number." + oid
        ha.call(upd)
    made.append(oid)
print("створено:", len(made))
if APPLY:
    json.dump({"time": time.strftime("%F %T"), "made": made}, open(os.path.expanduser("~/Documents/homeassistant/backups/bounded-%s.json" % time.strftime("%Y%m%d-%H%M%S")), "w"), ensure_ascii=False, indent=1)
