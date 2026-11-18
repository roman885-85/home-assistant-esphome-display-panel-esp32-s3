#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Т101 (12.11): перевірки захисту голосу без залежності від таймінгу HA (дія API панелі va_event_test). Потрібен журнал панелі у файлі.
  va_event_test.py ЖУРНАЛ 1 — почати розмову й одразу після запиту підкинути «кінець сеансу», ніби від старого: має бути
                               «Т101: подія … пропускаю», розмова слухає далі; через 1,3 с — стоп (без відповіді вголос).
  va_event_test.py ЖУРНАЛ 2 — панель вільна, підкинути «слухаю» від HA (висячий сеанс): панель має попросити HA закрити."""
import sys, os, json, time, urllib.request
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
import ha_ws
LOG = sys.argv[1]; KIND = int(sys.argv[2])
H = {"Authorization": "Bearer " + ha_ws.token(), "User-Agent": ha_ws.UA, "Content-Type": "application/json"}
def svc(name, data):
    urllib.request.urlopen(urllib.request.Request(ha_ws.HA_URL + "/api/services/esphome/" + name, data=json.dumps(data).encode(), method="POST", headers=H), timeout=30).read()
def st(e):
    return json.load(urllib.request.urlopen(urllib.request.Request(f"{ha_ws.HA_URL}/api/states/{e}", headers=H), timeout=20))["state"]
n0 = sum(1 for _ in open(LOG, "rb"))
svc("ha_panel_va_event_test", {"kind": KIND})
if KIND == 1:
    time.sleep(1.3)
    sat_mid = st("assist_satellite.panel_ha_assist_satellite")
    svc("ha_panel_talk", {})
    time.sleep(3.0)
else:
    sat_mid = None
    time.sleep(2.5)
L = []
for i, l in enumerate(open(LOG, "rb")):
    if i >= n0:
        s = l.decode("utf-8", "replace").rstrip()
        if ("voice" in s or "Т101" in s or "Т99" in s) and "runtime_stats" not in s and "відлуння" not in s: L.append(s)
for s in L: print("  ", s[:175])
sat = st("assist_satellite.panel_ha_assist_satellite")
if KIND == 1:
    # «кінець» старого сеансу відсіює або правило Т101 (до «початку» нового сеансу), або Т111 (панель іще чекала «кінець»
    # сеансу, який сама зупинила чи попросила HA закрити)
    skipped = any(("Т101: подія" in s and "пропускаю" in s) or "Т111: «кінець» зупиненого сеансу" in s for s in L)
    alive = sat_mid in ("listening", "processing") and any("зупиняю розмову" in s for s in L)
    bad = any("не запустився" in s for s in L)
    print(f"ПІДСУМОК 1: чужий «кінець» пропущено: {'так' if skipped else 'НІ'}; розмова жила далі (сателіт {sat_mid}, стоп застав її живою): {'так' if alive else 'НІ'}; «не запустився»: {'Є' if bad else 'немає'}; сателіт після стопу: {sat}")
else:
    healed = any("якого панель не запускала" in s for s in L)
    print(f"ПІДСУМОК 2: панель попросила HA закрити висячий сеанс: {'так' if healed else 'НІ'}; сателіт: {sat}")
