#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""З котрої години немає світла й триває тривога — так, щоб переживало перезапуск HA (08.11).

Після перезапуску HA (і перезавантаження інтеграцій) last_changed датчиків стає часом перезапуску: 08.11 о 13:46 голос
сказав «Світла немає вже 6 годин» (з перезапуску о 07:45), хоча світла не було з 00:00 — 13 годин; так само «Не було …
(з …)» у сповіщенні «Світло з'явилося» і «Тривала …» у відбої. Тепер час початку пишуть помічники:
  input_datetime.grid_off_since  — коли зникло світло (автоматизація «Час: світло зникло», tools/mk_automations.py);
  input_datetime.alarm_air_since — коли почалась повітряна тривога (там само).
Пишуть лише справжні переходи on→off / off→on (не «недоступно»), тож перезапуск їх не чіпає.
mk_since.py — створити помічники й заповнити з історії (поточне відключення / тривога). Повторний запуск нічого не псує."""
import os
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, rest

# 15.11 (власник: «добавить статус оповещения сколько времени небыло електроенергии с сети и скколько времени
# електроенергия была (минуты, часы, дни)»): grid_on_since — з котрої години є світло (для «Світло було …» у «Світло зникло»)
HELPERS = [("grid_off_since", "Світла немає з", "mdi:transmission-tower-off", "binary_sensor.grid_available", "on", "off"),
           ("grid_on_since", "Світло є з", "mdi:transmission-tower", "binary_sensor.grid_available", "off", "on"),
           ("alarm_air_since", "Тривога з", "mdi:alarm-light", "binary_sensor.m_dnipro_ta_dniprovska_teritorialna_gromada_air", "off", "on")]


def last_transition(eid, frm, to, days=10):
    """Час останнього справжнього переходу frm→to з історії (стани «недоступно/невідомо» між ними пропускаються)."""
    start = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    end = datetime.now(timezone.utc).isoformat()   # без end_time HA віддає лише одну добу від start
    h = rest("GET", "/api/history/period/" + urllib.parse.quote(start) + "?end_time=" + urllib.parse.quote(end) +
             "&filter_entity_id=" + eid + "&minimal_response&no_attributes")
    prev, when = None, None
    for s in (h[0] if h else []):
        st = s["state"]
        if st not in (frm, to):
            continue
        if prev == frm and st == to:
            when = s["last_changed"]
        prev = st
    return when


def main():
    ha = HA()
    have = {x["id"] for x in ha.call({"type": "input_datetime/list"})["result"]}
    for hid, name, icon, eid, frm, to in HELPERS:
        if hid not in have:
            r = ha.call({"type": "input_datetime/create", "name": hid, "has_date": True, "has_time": True, "icon": icon})
            assert r.get("success") and r["result"]["id"] == hid, r
            print("input_datetime.%s — створено" % hid)
        r = ha.call({"type": "input_datetime/update", "input_datetime_id": hid, "name": name, "has_date": True, "has_time": True, "icon": icon})
        assert r.get("success"), r
        cur = rest("GET", "/api/states/" + eid)["state"]
        val = rest("GET", "/api/states/input_datetime." + hid)["state"]
        # новий помічник HA заповнює опівночі сьогодні — тому зараз (світла немає / тривога) беремо час з історії
        if cur == to:
            t = last_transition(eid, frm, to)
            if t and datetime.fromisoformat(t).astimezone().strftime("%Y-%m-%d %H:%M:%S") != val:
                loc = datetime.fromisoformat(t).astimezone()
                rest("POST", "/api/services/input_datetime/set_datetime",
                     {"entity_id": "input_datetime." + hid, "datetime": loc.strftime("%Y-%m-%d %H:%M:%S")})
                print("input_datetime.%s ← %s (з історії)" % (hid, loc.strftime("%d.%m %H:%M:%S")))
            else:
                print("input_datetime.%s = %s (з історії: %s)" % (hid, val, t))
        elif hid == "grid_on_since":
            # світла зараз немає — «з котрої години є світло» не задано (2000 рік, як скидає автоматизація); новий помічник
            # HA заповнив би опівночі сьогодні, і «Світло було» вийшло б неправдою
            rest("POST", "/api/services/input_datetime/set_datetime", {"entity_id": "input_datetime." + hid, "timestamp": 946771200})
            print("input_datetime.%s ← не задано (%s зараз %s)" % (hid, eid, cur))
        else:
            print("input_datetime.%s = %s (%s зараз %s)" % (hid, val, eid, cur))


if __name__ == "__main__":
    main()
