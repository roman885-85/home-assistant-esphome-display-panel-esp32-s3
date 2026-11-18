#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""«Стара панель» (/stara-panel): посилання на прибрані інтеграції → нинішні сутності (04.11.2026).

Власник 04.11: «в homeassistant наблюдаются ошибки конфигурации». Головні панелі чисті, а «Стара панель» (колишня
головна, збережена 02.11) показувала «Помилка конфігурації» і ~20 «Сутність не знайдено»: вона посилалась на pipsolar,
powerwall_inverter, bms_bt_monitor (старий міст BMS), e5000…094801_* (старі назви eybond), sunsynk_* (сонячних панелей
немає), старі назви хмарного автомата й прибрану картку Lumina (А7). Тут — заміна на нинішні сутності, а для яких
відповідника немає — рядок/ключ прибирається. Розташування й решта карток — як були.
  fix_old_panel.py          — показати, що зміниться
  fix_old_panel.py --save   — зберегти (копія «до» — dashboards/stara-panel.before-0411.json)
"""
import copy
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA

A = "anenji_4200_protocol_1_"
MAP = {
    "binary_sensor.pipsolar_ac_charging_status": "binary_sensor." + A + "charging_active",
    "binary_sensor.pipsolar_charging_status": "binary_sensor." + A + "battery_charging",
    "binary_sensor.pipsolar_load_status": "binary_sensor." + A + "load_active",
    "binary_sensor.pipsolar_switch_on": "binary_sensor." + A + "load_active",
    "select.powerwall_inverter_buzzer_alarm": "select." + A + "buzzer_mode",
    "select.powerwall_inverter_charger_source_priority": "select." + A + "charge_source_priority",
    "select.powerwall_inverter_output_source_priority": "select." + A + "output_source_priority",
    "select.powerwall_inverter_overload_bypass": "sensor." + A + "overload_bypass",
    "select.powerwall_inverter_utility_charge_current": "number." + A + "max_ac_charge_current",
    "sensor.bms_bt_monitor_max_voltage_cell": "sensor.jk_bms_max_voltage_cell",
    "sensor.bms_bt_monitor_min_voltage_cell": "sensor.jk_bms_min_voltage_cell",
    "sensor.breaker_phase_a_power": "sensor.grid_import_power",
    "sensor.breaker_phase_a_voltage": "sensor." + A + "grid_voltage",
    "sensor.breaker_total_energy": "sensor.grid_import_energy",
    "sensor.e50000254566842481094801_battery_capacity": "sensor.battery_soc",
    "sensor.e50000254566842481094801_battery_charge_current": "sensor." + A + "charge_average_current",
    "sensor.e50000254566842481094801_battery_charge_power": "sensor.battery_charge_power",
    "sensor.e50000254566842481094801_battery_discharge_current": "sensor." + A + "battery_current",
    "sensor.e50000254566842481094801_battery_out_energy": "sensor.battery_discharge_energy_today",
    "sensor.e50000254566842481094801_battery_power": "sensor." + A + "battery_power",
    "sensor.e50000254566842481094801_direct_float_charging_voltage": "sensor." + A + "battery_float_voltage",
    "sensor.e50000254566842481094801_raw_dc_module_termperature": "sensor." + A + "inverter_temperature",
    "sensor.e50000254566842481094801_raw_output_active_power": "sensor.inverter_load_power",
    "sensor.jk_bms_power_tube_temperature": "sensor.jk_bms_mosfet_temperature",
    "sensor.pipsolar_ac_output_active_power": "sensor.inverter_load_power",
    "sensor.pipsolar_ac_output_frequency": "sensor." + A + "output_frequency",
    "sensor.pipsolar_ac_output_voltage": "sensor." + A + "output_voltage",
    "sensor.pipsolar_grid_voltage": "sensor." + A + "grid_voltage",
    "sensor.pipsolar_inverter_heat_sink_temperature": "sensor." + A + "inverter_temperature",
    "sensor.pipsolar_output_load_percent": "sensor." + A + "load_percent",
    "sensor.pipsolar_pv_input_current_for_battery": "sensor." + A + "pv_charging_current",
    "sensor.powerwall_battery_composite_current": "sensor." + A + "battery_current",
    "sensor.powerwall_inverter_grid_daily_energy": "sensor.inverter_grid_energy_today",
    "sensor.powerwall_inverter_load_daily_energy": "sensor.inverter_load_energy_today",
    "switch.breaker_switch": "switch.breaker",
}
# картка Sunsynk: ключі, яким відповідника немає (сонячних панелей немає; експорту в мережу немає)
SUNSYNK_FIX = {"day_grid_export_77": None, "day_load_energy_84": "sensor.inverter_load_energy_today",
               "day_grid_import_76": "sensor.grid_import_energy_today"}
EID = re.compile(r"\b(?:sensor|binary_sensor|switch|select|number|button|light)\.[a-z0-9_]+")


def fix(cfg, exists, log):
    cfg = json.loads(json.dumps(cfg))

    def ok(e):
        return e in exists

    def walk(o, where):
        if isinstance(o, list):
            out = []
            for x in o:
                y = walk(x, where)
                if y is not None:
                    out.append(y)
            return out
        if not isinstance(o, dict):
            if isinstance(o, str):
                for old, new in MAP.items():
                    if old in o:
                        o = o.replace(old, new)
            return o
        t = o.get("type", "")
        if t == "custom:lumina-energy-card":
            log.append("прибрано картку Lumina (її прибрано з HACS на ваше прохання, А7)")
            return None
        if t == "custom:sunsynk-power-flow-card" and isinstance(o.get("entities"), dict):
            ents = {}
            for k, v in o["entities"].items():
                v2 = SUNSYNK_FIX.get(k, MAP.get(v, v)) if k in SUNSYNK_FIX else MAP.get(v, v)
                if v2 is None or not ok(v2):
                    log.append("Sunsynk: прибрано %s (%s — немає)" % (k, v))
                    continue
                if v2 != v:
                    log.append("Sunsynk: %s %s → %s" % (k, v, v2))
                ents[k] = v2
            o = dict(o)
            o["entities"] = ents
        out = {}
        for k, v in o.items():
            if k == "entities" and isinstance(v, dict):
                out[k] = v
                continue
            out[k] = walk(v, where + "/" + k)
        e = out.get("entity")
        if isinstance(e, str) and EID.fullmatch(e) and not ok(e):
            log.append("прибрано %s (сутності %s немає, відповідника теж)" % (t or "рядок", e))
            return None
        if t == "conditional":
            conds = [c for c in out.get("conditions", []) if not (isinstance(c.get("entity"), str) and not ok(c["entity"]))]
            if len(conds) != len(out.get("conditions", [])):
                log.append("умова з неіснуючою сутністю прибрана")
            if not conds:
                return out.get("card")
            out["conditions"] = conds
        if isinstance(out.get("cards"), list) and not out["cards"] and t in ("vertical-stack", "horizontal-stack", "grid",
                                                                            "custom:stack-in-card"):
            return None
        return out

    return walk(cfg, "")


def main():
    ha = HA()
    exists = {s["entity_id"] for s in ha.call({"type": "get_states"})["result"]}
    for k, v in MAP.items():
        assert v in exists, "немає відповідника %s → %s" % (k, v)
    cur = ha.call({"type": "lovelace/config", "url_path": "stara-panel"})["result"]
    log = []
    new = fix(cur, exists, log)
    before = set(EID.findall(json.dumps(cur)))
    after = set(EID.findall(json.dumps(new)))
    print("посилань до: %d (неіснуючих %d); після: %d (неіснуючих %d)" % (
        len(before), len([x for x in before if x not in exists]), len(after), len([x for x in after if x not in exists])))
    for x in sorted(x for x in after if x not in exists):
        print("   лишилось у тексті шаблону (покаже «невідомо», без помилки):", x)
    for x in log:
        print("  ", x)
    if "--save" in sys.argv:
        bk = os.path.expanduser("~/Documents/homeassistant/dashboards/stara-panel.before-0411.json")
        if not os.path.exists(bk):
            json.dump(cur, open(bk, "w"), ensure_ascii=False, indent=1)
        r = ha.call({"type": "lovelace/config/save", "url_path": "stara-panel", "config": new})
        print("збережено:", r.get("success"), r.get("error"))
        json.dump(new, open(os.path.expanduser("~/Documents/homeassistant/dashboards/stara-panel.json"), "w"),
                  ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
