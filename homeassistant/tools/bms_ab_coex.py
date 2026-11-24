#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""A/B: чи рветься зв'язок із BMS під час озвучки по Wi‑Fi (07.11). Для режиму (balance|bt) — три довгі оголошення на панель
поспіль (~40 с кожне, з кешу після першого) і підрахунок змін sensor.jk_bms_link_state за цей час з історії HA.
  bms_ab_coex.py balance|bt   (режим перемикає сам через консоль панелі: tools/panel.py cmd "coex …")"""
import datetime
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
from ha_ws import token, UA

L = "http://homeassistant.local:8123"
PANEL = os.path.expanduser("~/Documents/ha-panel-es3c28p")
mode = sys.argv[1] if len(sys.argv) > 1 else "balance"
print(subprocess.run(["/usr/bin/python3", PANEL + "/tools/panel.py", "cmd", "coex " + mode], capture_output=True, text=True).stdout.strip())
socket.setdefaulttimeout(60)
ha = ha_ws.HA(L)
st = {s["entity_id"]: s for s in ha.call({"type": "get_states"})["result"]}
print("до: BMS", st["sensor.jk_bms_link_state"]["state"])
t0 = datetime.datetime.now(datetime.timezone.utc)
msg = ("Перевірка зв'язку з батареєю під час озвучки. Світло зникло о тринадцятій годині сорок хвилин. Інвертор перейшов на батарею. "
       "Заряд батареї сто відсотків, споживання квартири триста двадцять ват, батареї вистачить приблизно на тридцять чотири години. "
       "Напруга двадцять п'ять вольт, усі шість комірок у нормі. Температура в кімнаті двадцять два градуси. Кінець перевірки.")
for i in range(3):
    req = urllib.request.Request(L + "/api/services/tts/speak", data=json.dumps({"entity_id": "tts.edge_tts_service_edge_tts", "media_player_entity_id": "media_player.panel_ha_speaker", "message": msg, "language": "uk-UA", "options": {"voice": "uk-UA-PolinaNeural"}}).encode(), headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    urllib.request.urlopen(req, timeout=60).read()
    print(time.strftime("%H:%M:%S"), "оголошення", i + 1)
    time.sleep(45)
t1 = datetime.datetime.now(datetime.timezone.utc)
r = ha.call({"type": "history/history_during_period", "start_time": t0.isoformat(), "end_time": t1.isoformat(), "entity_ids": ["sensor.jk_bms_link_state"], "minimal_response": True, "no_attributes": True})["result"]
rows = r.get("sensor.jk_bms_link_state", [])
states = [(datetime.datetime.fromtimestamp(float(x.get("lu") or x.get("last_updated"))).strftime("%H:%M:%S"), x.get("s") or x.get("state")) for x in rows]
drops = sum(1 for _, s in states if s == "не чути")
print("режим %s: змін стану %d, обривів %d, зараз %s" % (mode, len(states), drops, states[-1][1] if states else "—"))
for t, s in states[:12]: print("  ", t, s)
