# -*- coding: utf-8 -*-
"""Створення шаблонного помічника (template sensor/binary_sensor) через майстер налаштування HA.
Запуск: /usr/bin/python3 mk_template.py <object_id> "<Назва>" <файл шаблону> [unit] [device_class] [state_class] [binary]"""
import json, os, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, HA_URL, token
oid, title, tfile = sys.argv[1], sys.argv[2], sys.argv[3]
unit = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] != "-" else None
dclass = sys.argv[5] if len(sys.argv) > 5 and sys.argv[5] != "-" else None
sclass = sys.argv[6] if len(sys.argv) > 6 and sys.argv[6] != "-" else None
kind = "binary_sensor" if len(sys.argv) > 7 and sys.argv[7] == "binary" else "sensor"
def post(path, body):
    req = urllib.request.Request(HA_URL + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (Macintosh) ha-tools/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())
ha = HA()
reg = {e["entity_id"] for e in ha.call({"type": "config/entity_registry/list"})["result"]}
if "%s.%s" % (kind, oid) in reg:
    sys.exit("вже є: %s.%s" % (kind, oid))
f = post("/api/config/config_entries/flow", {"handler": "template", "show_advanced_options": True})
f = post("/api/config/config_entries/flow/" + f["flow_id"], {"next_step_id": kind})
data = {"name": oid, "state": open(tfile).read()}
if kind == "sensor":
    if unit: data["unit_of_measurement"] = unit
    if dclass: data["device_class"] = dclass
    if sclass: data["state_class"] = sclass
elif dclass:
    data["device_class"] = dclass
f = post("/api/config/config_entries/flow/" + f["flow_id"], data)
if f.get("type") != "create_entry":
    sys.exit("майстер не завершився: %s" % json.dumps(f, ensure_ascii=False)[:600])
eid = "%s.%s" % (kind, oid)
r = ha.call({"type": "config/entity_registry/update", "entity_id": eid, "name": title})
print("створено", eid, "«%s»" % title, "→", r.get("success"), (r.get("result") or {}).get("entity_entry", {}).get("entity_id"))
