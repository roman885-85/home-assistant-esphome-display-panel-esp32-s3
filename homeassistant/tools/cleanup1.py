# -*- coding: utf-8 -*-
"""Етап 1 прибирання: інтеграції з помилкою, мертві пристрої, сутності-сироти.
Запуск: /usr/bin/python3 cleanup1.py            — пробний прогін (нічого не змінює)
        /usr/bin/python3 cleanup1.py --apply    — виконати
Список видаленого пишеться в backups/cleanup1-<час>.json."""
import json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, HA_URL, token
APPLY = "--apply" in sys.argv
ha = HA()
def res(msg):
    r = ha.call(msg)
    if not r.get("success"):
        raise SystemExit("помилка %s: %s" % (msg.get("type"), r.get("error")))
    return r["result"]
def rest_delete(path):
    req = urllib.request.Request(HA_URL + path, method="DELETE", headers={"Authorization": "Bearer " + token(), "User-Agent": "Mozilla/5.0 (Macintosh) ha-tools/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"{}")
entries = res({"type": "config_entries/get"})
states = {s["entity_id"]: s for s in res({"type": "get_states"})}
reg = res({"type": "config/entity_registry/list"})
devs = res({"type": "config/device_registry/list"})
log = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "apply": APPLY, "entries": [], "devices": [], "entities": []}

# 1. Записи інтеграцій, яких фізично немає
kill = []
for e in entries:
    if e["domain"] == "rpi_power":
        kill.append((e, "HA більше не на Raspberry Pi"))
    elif e["domain"] == "wyoming" and e["title"] in ("Piper", "Whisper"):
        kill.append((e, "доповнення Piper/Whisper не встановлені"))
    elif e["domain"] == "esphome" and e["title"] == "pipsolar":
        kill.append((e, "плата поза мережею; інвертор тепер читається логером EyeBond; YAML лишився в ESPHome"))
for e, why in kill:
    print("ЗАПИС  %-10s %-35s — %s" % (e["domain"], e["title"], why))
    log["entries"].append({"entry_id": e["entry_id"], "domain": e["domain"], "title": e["title"], "why": why})
    if APPLY:
        print("        →", rest_delete("/api/config/config_entries/entry/" + e["entry_id"]))

# 2. Пристрої MQTT від Batmon (обидві BMS) — видалення чистить і retained-повідомлення виявлення
mqtt_ids = [e["entry_id"] for e in entries if e["domain"] == "mqtt"]
for d in devs:
    if set(d.get("config_entries", [])) & set(mqtt_ids) and d.get("manufacturer") == "JK":
        n = sum(1 for x in reg if x.get("device_id") == d["id"])
        print("ПРИСТРІЙ mqtt %-30s %s %s, сутностей %d — Batmon зупинений, без Bluetooth не працює" % (d.get("name"), d.get("model"), d.get("sw_version"), n))
        log["devices"].append({"device_id": d["id"], "name": d.get("name"), "model": d.get("model"), "entities": n})
        if APPLY:
            res({"type": "config/device_registry/remove_config_entry", "config_entry_id": mqtt_ids[0], "device_id": d["id"]})

# 3. Сироти synology_dsm: інтеграція їх більше не надає (стан «restored»)
for x in reg:
    if x["platform"] == "synology_dsm" and states.get(x["entity_id"], {}).get("attributes", {}).get("restored"):
        log["entities"].append({"entity_id": x["entity_id"], "unique_id": x.get("unique_id"), "platform": x["platform"]})
        if APPLY:
            res({"type": "config/entity_registry/remove", "entity_id": x["entity_id"]})
print("СИРОТИ synology_dsm:", len(log["entities"]))
out = os.path.expanduser("~/Documents/homeassistant/backups/cleanup1-%s%s.json" % (time.strftime("%Y%m%d-%H%M%S"), "" if APPLY else "-dry"))
json.dump(log, open(out, "w"), ensure_ascii=False, indent=1)
print("журнал:", out)
