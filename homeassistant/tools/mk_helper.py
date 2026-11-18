# -*- coding: utf-8 -*-
"""Створити помічник (integration / utility_meter / derivative) через майстер і дати сутності потрібні id та назву.
Запуск: /usr/bin/python3 mk_helper.py <handler> <object_id> "<Назва>" '<json даних майстра без name>'"""
import json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, HA_URL, token, UA
handler, oid, title, data = sys.argv[1], sys.argv[2], sys.argv[3], json.loads(sys.argv[4])
def post(path, body):
    req = urllib.request.Request(HA_URL + path, data=json.dumps(body).encode(), method="POST", headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())
ha = HA()
if any(e["entity_id"] == "sensor." + oid for e in ha.call({"type": "config/entity_registry/list"})["result"]):
    sys.exit("вже є: sensor." + oid)
f = post("/api/config/config_entries/flow", {"handler": handler, "show_advanced_options": True})
data["name"] = oid
r = post("/api/config/config_entries/flow/" + f["flow_id"], data)
if r.get("type") != "create_entry":
    sys.exit("помилка майстра: %s" % json.dumps(r, ensure_ascii=False)[:500])
entry_id = r["result"]["entry_id"]
time.sleep(1.5)
ents = [e for e in ha.call({"type": "config/entity_registry/list"})["result"] if e.get("config_entry_id") == entry_id]
for e in ents:
    upd = {"type": "config/entity_registry/update", "entity_id": e["entity_id"], "name": title}
    if e["entity_id"] != "sensor." + oid:
        upd["new_entity_id"] = "sensor." + oid
    print("створено", "sensor." + oid, "«%s»" % title, "(було %s)" % e["entity_id"] if e["entity_id"] != "sensor." + oid else "", ha.call(upd).get("success"))
