# -*- coding: utf-8 -*-
"""Скільки разів за останні N хвилин змінювались сутності інвертора і скільки з них — «unknown»/«unavailable».
Запуск: /usr/bin/python3 flap.py [хвилин] [entity_id ...]"""
import os, sys, datetime, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA
mins = int(sys.argv[1]) if len(sys.argv) > 1 else 20
ids = sys.argv[2:] or ["sensor.anenji_4200_protocol_1_load_power", "sensor.anenji_4200_protocol_1_battery_voltage",
                       "sensor.anenji_4200_protocol_1_grid_voltage", "sensor.anenji_4200_protocol_1_battery_current"]
ha = HA()
end = datetime.datetime.utcnow(); start = end - datetime.timedelta(minutes=mins)
r = ha.call({"type": "history/history_during_period", "start_time": start.isoformat() + "Z", "end_time": end.isoformat() + "Z",
             "entity_ids": ids, "minimal_response": True, "no_attributes": True})["result"]
for eid in ids:
    rows = r.get(eid, [])
    vals = [x.get("s") for x in rows]
    bad = sum(1 for v in vals if v in ("unknown", "unavailable"))
    print("%-55s змін %4d за %d хв (%.1f/хв), з них unknown/unavailable %d; приклади %s" % (eid, len(vals), mins, len(vals) / mins, bad, vals[-8:]))
