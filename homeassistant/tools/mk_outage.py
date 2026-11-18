#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Графік відключень YASNO: помічники вибору (оператор ДнЕМ/ЦЕК, черга 1.1–6.2) і запис інтеграції outage_schedule.
Файли інтеграції — tools/ha_put.py --tree custom_components/outage_schedule custom_components/outage_schedule (потім
перезапуск HA, бо нову інтеграцію HA бачить лише після запуску). Повторний запуск нічого не дублює.
  /usr/bin/python3 tools/mk_outage.py"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws

ha = ha_ws.HA()
GROUPS = ["не знаю", "1.1", "1.2", "2.1", "2.2", "3.1", "3.2", "4.1", "4.2", "5.1", "5.2", "6.1", "6.2"]
WANT = [("outage_dso", "Оператор мережі (графік відключень)", ["ДнЕМ", "ЦЕК"], "mdi:transmission-tower"),
        ("outage_group", "Черга відключень", GROUPS, "mdi:numeric")]
items = {i["id"]: i for i in ha.call({"type": "input_select/list"})["result"]}
reg = {e["entity_id"]: e for e in ha.call({"type": "config/entity_registry/list"})["result"]}
for oid, name, options, icon in WANT:
    eid = "input_select." + oid
    if eid in reg:
        print("вже є:", eid)
        continue
    # без «initial»: інакше вибір скидається при кожному перезапуску HA
    r = ha.call({"type": "input_select/create", "name": oid, "options": options, "icon": icon})
    if not r.get("success"):
        sys.exit("не створився %s: %s" % (eid, r))
    item_id = r["result"]["id"]
    got = [e for e in ha.call({"type": "config/entity_registry/list"})["result"]
           if e.get("platform") == "input_select" and e.get("unique_id") == item_id]
    cur = got[0]["entity_id"] if got else eid
    upd = {"type": "config/entity_registry/update", "entity_id": cur, "name": name}
    if cur != eid:
        upd["new_entity_id"] = eid
    print("створено", eid, "«%s»" % name, ha.call(upd).get("success"))

entries = ha_ws.rest("GET", "/api/config/config_entries/entry")
if any(e["domain"] == "outage_schedule" for e in entries):
    print("інтеграція вже є")
else:
    f = ha_ws.rest("POST", "/api/config/config_entries/flow", {"handler": "outage_schedule", "show_advanced_options": False})
    if f.get("type") == "form":
        f = ha_ws.rest("POST", "/api/config/config_entries/flow/" + f["flow_id"], {})
    print("інтеграція:", f.get("type"), (f.get("result") or {}).get("title") if isinstance(f.get("result"), dict) else f.get("reason"))

# назви сутностей (HA 2026 додає назву пристрою до назви сенсора — задаємо в реєстрі)
NAMES = {"sensor.outage_schedule": "Графік відключень", "sensor.outage_next_off": "За графіком: наступне відключення",
         "sensor.outage_next_on": "За графіком: світло дадуть"}
reg = {e["entity_id"]: e for e in ha.call({"type": "config/entity_registry/list"})["result"]}
for eid, name in NAMES.items():
    if eid in reg and reg[eid].get("name") != name:
        print(eid, "→", name, ha.call({"type": "config/entity_registry/update", "entity_id": eid, "name": name}).get("success"))
