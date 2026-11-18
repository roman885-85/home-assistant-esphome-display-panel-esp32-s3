#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка рядків таблиць сповіщень (Т136, 15.11): кожен шаблон `rows` з mk_automations.py рендериться в самому HA
(/api/template) з підставним тригером; дивимось, що рядків > 0, кожен «Назва|значення» з непорожнім значенням, без «None».
  /usr/bin/python3 tools/tests/notify_rows_test.py"""
import os, re, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ha_ws import rest_text
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mk_automations.py"), encoding="utf-8").read()
ns = {"__name__": "x", "__file__": os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mk_automations.py")}
exec(compile(src, "mk_automations.py", "exec"), ns)
AIR = "binary_sensor.m_dnipro_ta_dniprovska_teritorialna_gromada_air"
TRIG = {  # id автоматизації → набори підставних тригерів (стан — словником; час — підстановкою нижче)
  "notify_battery_low": [{"id": "20"}, {"id": "10"}],
  "notify_battery_cutoff_soon": [{"id": "1"}],
  "notify_inverter_fault": [{"to_state": {"state": "05"}}],
  "notify_washer_error": [{"to_state": {"state": "8000000000000"}}, {"to_state": {"state": "4"}}],
  "notify_alarm": [{"id": "start", "entity_id": AIR}, {"id": "end", "entity_id": AIR}],
  "notify_bms_link": [{"id": "up", "to_state": {"state": "on"}}, {"id": "down", "to_state": {"state": "unavailable"}}, {"id": "down", "to_state": {"state": "off"}}],
  "notify_bms_error": [{"to_state": {"state": "Перегрів ключів"}}],
  "notify_nas_volume": [{"entity_id": "sensor.files_syno_volume_1_status", "from_state": {"state": "normal"}, "to_state": {"state": "attention", "name": "Том"}}],
  "notify_panel_lowbat": [{"event": {"data": {"mv": "3388", "pct": "1"}}}],
}
def sends(node, out):
    if isinstance(node, dict):
        if node.get("action") == "script.notify_send":
            out.append(node.get("data", {}))
        for v in node.values():
            sends(v, out)
    elif isinstance(node, list):
        for x in node:
            sends(x, out)
fails = 0
for a in ns["A"]:
    out = []
    sends(a, out)
    for d in out:
        r = d.get("rows")
        if not r:
            continue
        t = (r.replace("as_local(trigger.to_state.last_changed)", "now()")
              .replace("trigger.to_state.last_changed", "now()")
              .replace("trigger.from_state.last_changed", "(now() - timedelta(minutes=95))"))
        for trig in TRIG.get(a["id"], [{}]):
            tr = {"id": "x", "entity_id": "x", "to_state": {"state": "on", "name": "x"}, "from_state": {"state": "off"}}
            for k, v in trig.items():
                tr[k] = v
            try:
                res = rest_text("POST", "/api/template", {"template": t, "variables": {"trigger": tr}})
            except Exception as e:
                print("✗", a["id"], d.get("title", "")[:30], "ПОМИЛКА:", str(e)[:300])
                fails += 1
                continue
            lines = [l for l in res.split("\n") if l.strip()]
            bad = [l for l in lines if "|" in l and not l.split("|", 1)[1].strip()] + [l for l in lines if "None" in l]
            ok = bool(lines) and not bad
            if not ok:
                fails += 1
            print(("✓ " if ok else "✗ ") + a["id"], trig.get("id", ""), "→", " ⏎ ".join(lines))
print("\n%s: %d помилок" % ("ПРОЙДЕНО" if not fails else "НЕ ПРОЙДЕНО", fails))
sys.exit(1 if fails else 0)
