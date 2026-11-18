# -*- coding: utf-8 -*-
"""Вивантаження всіх налаштувань HA у теку (JSON + журнали). Лише читання.
Запуск: /usr/bin/python3 dump_all.py <тека>
Секрети в параметрах доповнень маскуються (ключі з pass/key/token/secret/psk)."""
import json, os, re, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, HA_URL, token

out = sys.argv[1]; os.makedirs(out, exist_ok=True)
ha = HA()
def save(name, data):
    with open(os.path.join(out, name), "w") as f:
        if isinstance(data, str): f.write(data)
        else: json.dump(data, f, ensure_ascii=False, indent=1)
def ws(name, msg):
    r = ha.call(msg)
    save(name + ".json", r.get("result") if r.get("success") else {"ERROR": r.get("error")})
    return r.get("result") if r.get("success") else None
def rest(path, accept="application/json"):
    req = urllib.request.Request(HA_URL + path, headers={"Authorization": "Bearer " + token(), "Accept": accept, "User-Agent": "Mozilla/5.0 (Macintosh) ha-tools/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read().decode("utf-8", "replace")
    except Exception as e:
        return "ERROR %s" % e
SECRET = re.compile(r"pass|key|token|secret|psk|pwd", re.I)
def mask(o):
    if isinstance(o, dict): return {k: ("***" if SECRET.search(k) and isinstance(v, (str, int)) and v not in ("", None) else mask(v)) for k, v in o.items()}
    if isinstance(o, list): return [mask(x) for x in o]
    return o

ws("config", {"type": "get_config"})
states = ws("states", {"type": "get_states"})
ws("config_entries", {"type": "config_entries/get"})
ws("entity_registry", {"type": "config/entity_registry/list"})
ws("device_registry", {"type": "config/device_registry/list"})
ws("area_registry", {"type": "config/area_registry/list"})
ws("floor_registry", {"type": "config/floor_registry/list"})
ws("label_registry", {"type": "config/label_registry/list"})
ws("repairs", {"type": "repairs/list_issues"})
ws("system_log", {"type": "system_log/list"})
ws("energy_prefs", {"type": "energy/get_prefs"})
ws("recorder_info", {"type": "recorder/info"})
ws("person", {"type": "person/list"})
ws("zones", {"type": "zone/list"})
for h in ["input_number", "input_boolean", "input_select", "input_text", "input_datetime", "input_button", "counter", "timer", "schedule"]:
    ws("helpers_" + h, {"type": h + "/list"})
dash = ws("lovelace_dashboards", {"type": "lovelace/dashboards/list"}) or []
ws("lovelace_resources", {"type": "lovelace/resources"})
ws("lovelace_default", {"type": "lovelace/config", "url_path": None})
for d in dash:
    ws("lovelace_" + d["url_path"], {"type": "lovelace/config", "url_path": d["url_path"]})
ws("hacs_repositories", {"type": "hacs/repositories/list"})
ws("statistics_issues", {"type": "recorder/validate_statistics"})
# автоматизації та скрипти — повні конфігурації через REST
autos = {}
for s in states or []:
    dom = s["entity_id"].split(".")[0]
    if dom in ("automation", "script"):
        key = s["attributes"].get("id") if dom == "automation" else s["entity_id"].split(".", 1)[1]
        if key:
            autos[s["entity_id"]] = json.loads(rest("/api/config/%s/config/%s" % (dom, key)) or "null") if not rest("/api/config/%s/config/%s" % (dom, key)).startswith("ERROR") else rest("/api/config/%s/config/%s" % (dom, key))
save("automations_scripts.json", autos)
# Supervisor
sup = ha.call({"type": "supervisor/api", "endpoint": "/supervisor/info", "method": "get"}).get("result", {})
save("supervisor_info.json", sup)
for slug in [a["slug"] for a in sup.get("addons", [])]:
    info = ha.call({"type": "supervisor/api", "endpoint": "/addons/%s/info" % slug, "method": "get"}).get("result", {})
    save("addon_%s.json" % slug, mask(info))
    save("addon_%s.log" % slug, rest("/api/hassio/addons/%s/logs" % slug, "text/plain"))
for p in ["core", "supervisor", "host", "os", "network", "resolution", "mounts", "backups"]:
    ep = {"core": "/core/info", "supervisor": "/supervisor/info", "host": "/host/info", "os": "/os/info", "network": "/network/info", "resolution": "/resolution/info", "mounts": "/mounts", "backups": "/backups"}[p]
    save("sup_%s.json" % p, mask(ha.call({"type": "supervisor/api", "endpoint": ep, "method": "get"}).get("result")))
save("core.log", rest("/api/hassio/core/logs", "text/plain"))
save("supervisor.log", rest("/api/hassio/supervisor/logs", "text/plain"))
save("host.log", rest("/api/hassio/host/logs", "text/plain"))
save("error_log.txt", rest("/api/error_log", "text/plain"))
print("готово:", out, len(os.listdir(out)), "файлів")
