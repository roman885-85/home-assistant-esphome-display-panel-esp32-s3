#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Прочитати ЖИВИЙ шаблон шаблонного помічника з HA (лише читання: майстер параметрів відкривається й закривається).
  [HA_URL=…] tools/get_template.py sensor.inv_battery_power [ще сутності…] [--save тека]
Друкує шаблон стану й доступності; --save кладе їх у файли <тека>/<object_id>.j2 та <object_id>.avail.j2."""
import json, os, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, HA_URL, token

args = [a for a in sys.argv[1:] if not a.startswith("--")]
save = sys.argv[sys.argv.index("--save") + 1] if "--save" in sys.argv else None
if save:
    args = [a for a in args if a != save]


def call(method, path, body=None):
    req = urllib.request.Request(HA_URL + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def suggested(schema):
    out = {}
    for x in schema:
        if x.get("type") == "expandable":
            sub = suggested(x.get("schema", []))
            if sub:
                out[x["name"]] = sub
        else:
            v = x.get("description", {}).get("suggested_value")
            if v not in (None, ""):
                out[x["name"]] = v
    return out


reg = {e["entity_id"]: e for e in HA().call({"type": "config/entity_registry/list"})["result"]}
for eid in args:
    ent = reg.get(eid)
    if not ent or ent.get("platform") != "template":
        print("══", eid, "— не шаблонний помічник (%s)" % (ent or {}).get("platform")); continue
    f = call("POST", "/api/config/config_entries/options/flow", {"handler": ent["config_entry_id"], "show_advanced_options": True})
    data = suggested(f.get("data_schema", []))
    call("DELETE", "/api/config/config_entries/options/flow/" + f["flow_id"])
    st, av = data.get("state", ""), (data.get("additional_options") or {}).get("availability", "")
    print("══", eid, "| одиниця", data.get("unit_of_measurement"), "| клас", data.get("device_class"), "| стан", data.get("state_class"))
    print(st); print("── доступність:"); print(av or "(немає)")
    if save:
        os.makedirs(save, exist_ok=True)
        open(os.path.join(save, eid.split(".", 1)[1] + ".j2"), "w").write(st)
        open(os.path.join(save, eid.split(".", 1)[1] + ".avail.j2"), "w").write(av)
