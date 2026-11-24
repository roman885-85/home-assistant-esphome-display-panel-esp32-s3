#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Прогноз погоди для екрана панелі (автомат automation.panel_forecast, кожні 30 хв):
  • input_text.panel_forecast_days  — сьогодні + 3 дні (день|стан|макс|мін|опади|вітер; …);
  • input_text.panel_forecast_hours — найближчі 18 год кроком 3 год (год|стан|t; …);
  • input_text.panel_forecast_d0/d1/d2 (07.11, власник: «по нажатии любого пункта погоды должно открыться окно с подробной
    погодой на день по часам») — по годинах для сьогодні/завтра/післязавтра: до 8 точок за день рівним кроком
    (год|стан|t|опади|вітер; …), для сьогодні — лише години, що ще попереду.
  mk_forecast.py — створити помічники, оновити автомат, запустити його й показати рядки."""
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
from ha_ws import token, UA

L = "http://homeassistant.local:8123"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def rest(method, path, body=None):
    req = urllib.request.Request(L + path, data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None, method=method,
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    raw = urllib.request.urlopen(req, timeout=60).read()
    return json.loads(raw) if raw else None


def day_tpl(k):
    # усі погодинні записи цієї дати → рівний крок, щоб вийшло ≤ 8 точок; довжина рядка ≤ 255 (обмеження input_text)
    return ("{%- set f = hr['weather.forecast_home_assistant'].forecast -%}"
            "{%- set day = (now() + timedelta(days=" + str(k) + ")).date() -%}"
            "{%- set ns = namespace(l=[]) -%}"
            "{%- for x in f -%}{%- set t = as_local(as_datetime(x.datetime)) -%}"
            "{%- if t.date() == day and t >= now() - timedelta(minutes=59) -%}"
            "{%- set ns.l = ns.l + [t.strftime('%H') ~ '|' ~ x.condition ~ '|' ~ (x.temperature | round(0) | int) ~ '|' ~ "
            "(x.precipitation | default(0) | round(1)) ~ '|' ~ (x.wind_speed | default(0) | round(0) | int)] -%}"
            "{%- endif -%}{%- endfor -%}"
            "{%- set step = [1, ((ns.l | length) + 7) // 8] | max -%}"
            "{%- set pick = ns.l[::step][:8] -%}"
            "{%- set s = pick | join(';') -%}{{ s if s | length <= 255 else pick[:7] | join(';') }}")


def main():
    ha = ha_ws.HA(L)
    have = {x["id"] for x in ha.call({"type": "input_text/list"})["result"]}
    for k in range(3):
        hid = "panel_forecast_d%d" % k
        if hid not in have:
            r = ha.call({"type": "input_text/create", "name": "panel forecast d%d" % k, "icon": "mdi:weather-partly-cloudy", "max": 255, "min": 0, "mode": "text"})
            print("помічник:", r.get("success"), (r.get("result") or {}).get("id"))
        ha.call({"type": "config/entity_registry/update", "entity_id": "input_text." + hid,
                 "name": "Панель: прогноз по годинах, " + ["сьогодні", "завтра", "післязавтра"][k]})
    cfg = rest("GET", "/api/config/automation/config/panel_forecast")
    acts = [a for a in cfg["actions"] if not (isinstance(a, dict) and str(a.get("target", {}).get("entity_id", "")).startswith("input_text.panel_forecast_d"))]
    for k in range(3):
        acts.append({"action": "input_text.set_value", "target": {"entity_id": "input_text.panel_forecast_d%d" % k}, "data": {"value": day_tpl(k)}})
    cfg["actions"] = acts
    print("автомат:", rest("POST", "/api/config/automation/config/panel_forecast", cfg))
    json.dump(cfg, open(os.path.join(ROOT, "dashboards", "automation_panel_forecast.json"), "w"), ensure_ascii=False, indent=1)
    time.sleep(2)
    rest("POST", "/api/services/automation/trigger", {"entity_id": "automation.panel_forecast", "skip_condition": True})
    time.sleep(4)
    st = {s["entity_id"]: s for s in ha.call({"type": "get_states"})["result"]}
    for k in range(3):
        v = st.get("input_text.panel_forecast_d%d" % k, {}).get("state")
        print("d%d (%d симв.): %s" % (k, len(v or ""), v))
    w = st.get("weather.forecast_home_assistant", {}).get("attributes", {})
    print("одиниця вітру в HA:", w.get("wind_speed_unit"), "| вітер зараз:", w.get("wind_speed"))


if __name__ == "__main__":
    main()
