#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Одиниці інвертора українською (Т144, 15.11.2026; власник: «переведи и единицы измерения инвертора»).

Числові налаштування інвертора на сторінці «Інвертор» — це наші шаблонні числа HA (tools/mk_bounded.py:
number.inv_set_*), без класу пристрою й без довгої статистики — їм одиницю міняємо прямо (V → В, A → А, min → хв,
d → дн); решту налаштувань помічника беремо з нього самого (форма параметрів показує поточні значення) і не чіпаємо.
Датчики інтеграції й наші шаблонні датчики з класом «напруга/струм» ведуть статистику — їхню одиницю не міняємо (HA
вважав би це зміною величини й лагодив би статистику); на сторінках вони показуються українською через картки
(build_dashboard.py, utile).

  /usr/bin/python3 tools/mk_units_uk.py [--check]     (--check — лише показати, що змінилось би)"""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, rest

UNITS = {"V": "В", "A": "А", "min": "хв", "d": "дн", "Hz": "Гц", "W": "Вт", "kWh": "кВт·год"}
PREFIX = "number.inv_set_"


def main():
    check = "--check" in sys.argv
    ha = HA()
    reg = {e["entity_id"]: e for e in ha.call({"type": "config/entity_registry/list"})["result"]}
    st = {s["entity_id"]: s for s in rest("GET", "/api/states")}
    done = 0
    for eid in sorted(e for e in reg if e.startswith(PREFIX)):
        r = reg[eid]
        u = (st.get(eid) or {}).get("attributes", {}).get("unit_of_measurement")
        if r.get("platform") != "template" or not r.get("config_entry_id") or u not in UNITS:
            continue
        print("%-34s %s → %s" % (eid, u, UNITS[u]), "(перевірка)" if check else "")
        if check:
            continue
        f = rest("POST", "/api/config/config_entries/options/flow", {"handler": r["config_entry_id"], "show_advanced_options": True})
        data = {}
        for x in f.get("data_schema", []):   # поточні значення помічника — як є
            v = (x.get("description") or {}).get("suggested_value")
            if v is None:
                v = x.get("default")
            if v is not None:
                data[x["name"]] = v
        data["unit_of_measurement"] = UNITS[u]
        # «доступність» (additional_options) форма не показує — без неї помічник став би «доступним» і без інвертора;
        # як у mk_bounded.py: доступний, коли є значення справжньої сутності (її ід — у шаблоні стану)
        m = re.search(r"states\('([^']+)'\)", str(data.get("state", "")))
        if m and not data.get("additional_options"):
            data["additional_options"] = {"availability": "{{ has_value('%s') }}" % m.group(1)}
        res = rest("POST", "/api/config/config_entries/options/flow/" + f["flow_id"], data)
        if res.get("type") == "create_entry":
            done += 1
        else:
            print("   ✗ не змінено:", str(res)[:300])
    print("змінено:", done)


if __name__ == "__main__":
    main()
