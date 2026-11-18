# -*- coding: utf-8 -*-
"""Порівняння кривих «напруга → заряд»: BMS (лічильник кулонів) і інвертор (за напругою).
Беремо погодинну статистику HA, групуємо за напругою батареї з кроком 0,2 В."""
import json, os, sys, datetime, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA
ha = HA()
def stats(ids, start, end, period="hour"):
    r = ha.call({"type": "recorder/statistics_during_period", "start_time": start, "end_time": end,
                 "period": period, "statistic_ids": ids, "types": ["mean", "min", "max"]})
    return r.get("result", {})
def curve(v_id, s_id, i_id, start, end, label):
    r = stats([v_id, s_id, i_id], start, end)
    v = {x["start"]: x for x in r.get(v_id, [])}
    s = {x["start"]: x for x in r.get(s_id, [])}
    i = {x["start"]: x for x in r.get(i_id, [])}
    bins = collections.defaultdict(list)
    for t in v:
        if t in s and v[t].get("mean") and s[t].get("mean") is not None:
            cur = i.get(t, {}).get("mean")
            # беремо години зі спокійним струмом (|I| < 10 А), щоб просідання не спотворювало
            if cur is not None and abs(cur) > 10:
                continue
            bins[round(v[t]["mean"] / 0.2) * 0.2].append(s[t]["mean"])
    print("==", label, "годин:", len(v), "| придатних:", sum(len(b) for b in bins.values()))
    for k in sorted(bins):
        b = bins[k]
        print("   %5.1f В (%.3f В/ком.) → заряд %5.1f %%  (n=%d, мін %.0f, макс %.0f)" % (k, k / 6, sum(b) / len(b), len(b), min(b), max(b)))
curve("sensor.jk_bms_total_voltage", "sensor.jk_bms_state_of_charge", "sensor.jk_bms_current",
      "2024-08-01T00:00:00Z", "2025-12-01T00:00:00Z", "BMS (ESPHome jk-bms), 2024–2025")
curve("sensor.anenji_4200_protocol_1_battery_voltage", "sensor.anenji_4200_protocol_1_battery_percent", "sensor.anenji_4200_protocol_1_battery_current",
      "2026-06-01T00:00:00Z", "2026-11-03T00:00:00Z", "Інвертор (eybond_local), 2026")
