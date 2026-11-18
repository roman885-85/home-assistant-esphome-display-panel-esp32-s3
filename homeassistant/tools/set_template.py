# -*- coding: utf-8 -*-
"""Замінити шаблон наявного шаблонного помічника через майстер параметрів.
Запуск: /usr/bin/python3 set_template.py <entity_id> <файл шаблону> [файл шаблону доступності | -]
HA 2026.9 не приймає від числового шаблону «none»/«unknown» (пише помилку й лишає старе число) — «немає значення»
задається шаблоном доступності (additional_options.availability): хибний → датчик «недоступний».
Без третього аргументу наявний шаблон доступності лишається (майстер віддає його всередині розділу
additional_options — до 04.11 скрипт його не бачив і без третього аргументу стирав); «-» — прибрати."""
import json, os, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, HA_URL, token
eid, tfile = sys.argv[1], sys.argv[2]
def post(path, body):
    req = urllib.request.Request(HA_URL + path, data=json.dumps(body).encode(), method="POST", headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (Macintosh) ha-tools/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())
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
ha = HA()
ent = [e for e in ha.call({"type": "config/entity_registry/list"})["result"] if e["entity_id"] == eid][0]
f = post("/api/config/config_entries/options/flow", {"handler": ent["config_entry_id"], "show_advanced_options": True})
data = suggested(f.get("data_schema", []))
data["state"] = open(tfile).read()
if len(sys.argv) > 3:
    if sys.argv[3] == "-":
        data.pop("additional_options", None)
    else:
        data["additional_options"] = {"availability": open(sys.argv[3]).read()}
r = post("/api/config/config_entries/options/flow/" + f["flow_id"], data)
print(eid, "→", r.get("type"), r.get("errors") or "", "| доступність:", "є" if data.get("additional_options", {}).get("availability") else "немає")
