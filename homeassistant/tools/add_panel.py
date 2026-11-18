# -*- coding: utf-8 -*-
"""Додати панель ES3C28P (ESPHome) у HA через майстер і дозволити їй дії в HA.
Запуск: /usr/bin/python3 add_panel.py <IP панелі>
Ключ шифрування API береться з ~/Documents/ha-panel-es3c28p/esphome/secrets.yaml (panel_api_key) і ніде не друкується."""
import json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, HA_URL, token, UA

SECRETS = os.path.expanduser("~/Documents/ha-panel-es3c28p/esphome/secrets.yaml")

def secret(name):
    for line in open(SECRETS, encoding="utf-8"):
        if line.startswith(name + ":"):
            return line.split(":", 1)[1].strip().strip('"').strip("'")
    sys.exit("у secrets.yaml немає " + name)

def post(path, body):
    req = urllib.request.Request(HA_URL + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read())

def schema_defaults(step):
    out = {}
    for f in step.get("data_schema") or []:
        d = f.get("default", (f.get("description") or {}).get("suggested_value"))
        if d is not None:
            out[f["name"]] = d
    return out

host = sys.argv[1]
r = post("/api/config/config_entries/flow", {"handler": "esphome", "show_advanced_options": False})
for _ in range(6):
    if r.get("type") == "create_entry":
        break
    if r.get("type") == "abort":
        sys.exit("майстер перервано: %s" % r.get("reason"))
    step = r.get("step_id")
    fields = [f["name"] for f in r.get("data_schema") or []]
    print("крок:", step, fields, r.get("errors") or "")
    if step == "user":
        body = {"host": host, "port": 6053}
    elif "noise_psk" in fields:
        body = {"noise_psk": secret("panel_api_key")}
    elif not fields:
        body = {}
    else:
        sys.exit("незнайомий крок %s %s" % (step, fields))
    r = post("/api/config/config_entries/flow/" + r["flow_id"], body)
else:
    sys.exit("майстер не завершився")
entry = r["result"]
print("додано:", entry["title"], entry["entry_id"])

# Дозволити панелі виконувати дії HA (кнопки світла, тестове сповіщення).
o = post("/api/config/config_entries/options/flow", {"handler": entry["entry_id"]})
body = schema_defaults(o)
body["allow_service_calls"] = True
o2 = post("/api/config/config_entries/options/flow/" + o["flow_id"], body)
print("параметри:", o2.get("type"), {k: v for k, v in body.items()})
