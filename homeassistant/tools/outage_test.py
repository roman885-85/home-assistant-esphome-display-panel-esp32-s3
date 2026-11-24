#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка розбору графіка YASNO на комп'ютері (без HA): custom_components/outage_schedule/schedule.py на справжніх даних
і на штучних випадках (відключення через північ, «можливо», графік не оприлюднено, аварійні).
  tools/outage_test.py [файл.json черга]"""
import importlib.util
import json
import os
import sys
import types
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "custom_components", "outage_schedule")
pkg = types.ModuleType("osch")
pkg.__path__ = [ROOT]
sys.modules["osch"] = pkg
for name in ("const", "schedule"):
    spec = importlib.util.spec_from_file_location("osch." + name, os.path.join(ROOT, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    sys.modules["osch." + name] = m
    spec.loader.exec_module(m)
compute = sys.modules["osch.schedule"].compute
TZ = timezone(timedelta(hours=2))
fails = 0


def check(title, got, want):
    global fails
    bad = {k: (got.get(k), v) for k, v in want.items() if got.get(k) != v}
    print(("✅ " if not bad else "❌ ") + title + ("" if not bad else "  " + str(bad)))
    fails += bool(bad)


day = lambda d, st, slots: {"date": d.isoformat(), "status": st, "slots": slots}
D0 = datetime(2026, 11, 9, tzinfo=TZ)
D1 = D0 + timedelta(days=1)
S = lambda a, b, t="Definite": {"start": a, "end": b, "type": t}
data = {"3.1": {"today": day(D0, "ScheduleApplies", [S(0, 330, "NotPlanned"), S(330, 690), S(690, 1260, "NotPlanned"), S(1260, 1440)]),
                "tomorrow": day(D1, "ScheduleApplies", [S(0, 120), S(120, 1440, "NotPlanned")]), "updatedOn": "x"},
        "3.2": {"today": day(D0, "ScheduleApplies", [S(600, 720, "Possible")]), "tomorrow": day(D1, "WaitingForSchedule", []), "updatedOn": "x"}}
r = compute(data, "3.1", D0.replace(hour=9))
check("у відключенні 05:30–11:30 → дадуть 11:30, наступне 21:00", r,
      {"in_outage": True, "next_on": D0.replace(hour=11, minute=30), "next_off": D0.replace(hour=21), "today": ["05:30–11:30", "21:00–24:00"]})
r = compute(data, "3.1", D0.replace(hour=22))
check("через північ 21:00–02:00 → дадуть завтра о 02:00", r, {"in_outage": True, "next_on": D1.replace(hour=2), "next_on_uncertain": False})
r = compute(data, "3.1", D0.replace(hour=13))
check("світло є → наступне 21:00", r, {"in_outage": False, "next_on": None, "next_off": D0.replace(hour=21)})
r = compute(data, "3.2", D0.replace(hour=11))
check("«можливо» 10:00–12:00, завтра не оприлюднено", r,
      {"in_outage": True, "next_on": D0.replace(hour=12), "today": ["10:00–12:00 (можливо)"], "tomorrow_status": "графік ще не оприлюднено"})
r = compute(data, "не знаю", D0.replace(hour=11))
check("черга не вибрана, статуси однакові → діє графік", r, {"state": "діє графік", "group": None})
em = {g: {"today": day(D0, "EmergencyShutdowns", []), "tomorrow": day(D1, "EmergencyShutdowns", []), "updatedOn": "x"} for g in ("1.1", "1.2")}
check("аварійні: черга не вибрана", compute(em, "не знаю", D0), {"state": "аварійні відключення"})
check("аварійні: черга 1.2", compute(em, "1.2", D0), {"state": "аварійні відключення", "next_on": None, "next_off": None})
end = {"6.1": {"today": day(D0, "ScheduleApplies", [S(1200, 1440)]), "tomorrow": day(D1, "WaitingForSchedule", []), "updatedOn": "x"}}
check("кінець відомого дня 24:00 → невизначено", compute(end, "6.1", D0.replace(hour=21)), {"next_on": D1, "next_on_uncertain": True})
# 15.11: новий стан YASNO «NoOutages» — доба без відключень (власник побачив «NoOutages» на «Енергії»)
no = {g: {"today": day(D0, "NoOutages", [S(0, 1440, "NotPlanned")]), "tomorrow": day(D1, "WaitingForSchedule", [S(0, 1440, "NotPlanned")]),
          "updatedOn": "x"} for g in ("1.1", "1.2")}
check("без відключень: черга 1.1", compute(no, "1.1", D0.replace(hour=19)),
      {"state": "відключень не заплановано", "today_status": "відключень не заплановано", "today_code": "NoOutages",
       "tomorrow_status": "графік ще не оприлюднено", "in_outage": False, "next_on": None, "next_off": None, "today": []})
check("без відключень: черга не вибрана", compute(no, "не знаю", D0), {"state": "відключень не заплановано", "group": None})
odd = {"1.1": {"today": day(D0, "SomethingNew", []), "tomorrow": day(D1, "WaitingForSchedule", []), "updatedOn": "x"}}
check("невідомий новий стан — українською, код в атрибуті", compute(odd, "1.1", D0),
      {"state": "невідомий стан графіка", "today_code": "SomethingNew"})
# справжні дані зараз
for dso in (301, 303):
    with urllib.request.urlopen(urllib.request.Request(
            "https://app.yasno.ua/api/blackout-service/public/shutdowns/regions/3/dsos/%d/planned-outages" % dso,
            headers={"User-Agent": "outage_test"}), timeout=20) as f:
        live = json.load(f)
    now = datetime.now(TZ)
    print("Дніпро, ОСР %d:" % dso, compute(live, "не знаю", now)["state"], "|", {g: compute(live, g, now)["state"] for g in list(live)[:2]})
sys.exit(1 if fails else 0)
