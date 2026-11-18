#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Заряд батареї без BMS: оцінка за напругою (sensor.battery_soc_estimate) проти заряду за BMS — наскільки й коли різняться
(лише читання, 13.11: продовження Т117 — «без сигналу BMS показання мають бути правильні»).
  [HA_URL=…] tools/soc_vs_bms.py [діб=9.5]"""
import os, sys, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest
from datetime import datetime, timedelta, timezone
import numpy as np

DAYS = float(sys.argv[1]) if len(sys.argv) > 1 else 9.5
ENTS = ["sensor.jk_bms_state_of_charge", "sensor.battery_soc_estimate", "sensor.battery_soc", "sensor.inv_battery_voltage", "sensor.jk_bms_power",
        "sensor.anenji_4200_protocol_1_operating_mode", "sensor.jk_bms_total_voltage", "sensor.anenji_4200_protocol_1_battery_power"]
end = datetime.now(timezone.utc); start = end - timedelta(days=DAYS)
series = {e: [] for e in ENTS}
t = start
while t < end:
    t2 = min(t + timedelta(days=1), end)
    q = "/api/history/period/%s?end_time=%s&filter_entity_id=%s&minimal_response&no_attributes&significant_changes_only=0" % (
        urllib.parse.quote(t.isoformat()), urllib.parse.quote(t2.isoformat()), ",".join(ENTS))
    for rows in rest("GET", q, timeout=120):
        if rows:
            series[rows[0]["entity_id"]].extend((datetime.fromisoformat(r["last_changed"]).timestamp(), r["state"]) for r in rows)
    t = t2
for e in ENTS:
    series[e].sort(); print("%-52s записів %d" % (e, len(series[e])))
idx = {e: 0 for e in ENTS}


def at(e, ts):
    s = series[e]; i = idx[e]
    while i + 1 < len(s) and s[i + 1][0] <= ts:
        i += 1
    idx[e] = i
    return s[i][1] if s and s[i][0] <= ts else None


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


rows = []
ts = start.timestamp()
while ts <= end.timestamp():
    b, e_, v, p, mode, bv, ip = (num(at(ENTS[0], ts)), num(at(ENTS[1], ts)), num(at(ENTS[3], ts)), num(at(ENTS[4], ts)), at(ENTS[5], ts), num(at(ENTS[6], ts)), num(at(ENTS[7], ts)))
    if b is not None and e_ is not None and p is not None:
        rows.append((b, e_, v or 0, p, mode, bv or 0, ip if ip is not None else 0, ts))
    ts += 60
a = np.array([(r[0], r[1], r[2], r[3], r[5], r[6]) for r in rows])
print("хвилин, коли є і BMS, і оцінка: %d" % len(a))
d = a[:, 1] - a[:, 0]
print("оцінка − BMS загалом: середня %+.1f, медіана %+.1f, σ %.1f, 5…95 %%: %+.0f…%+.0f, найбільші %+.0f / %+.0f пунктів" % (d.mean(), np.median(d), d.std(), np.percentile(d, 5), np.percentile(d, 95), d.min(), d.max()))
modes = np.array([r[4] for r in rows])
for name, m in (("від батареї, розряд", (modes == "Off-Grid") & (a[:, 3] < -20)), ("на мережі, заряд", (modes != "Off-Grid") & (a[:, 3] > 60)), ("на мережі, спокій", (modes != "Off-Grid") & (np.abs(a[:, 3]) <= 60))):
    if m.sum() < 10:
        continue
    print("── %s: %d хв | оцінка − BMS: середня %+.1f, σ %.1f, 5…95 %%: %+.0f…%+.0f" % (name, m.sum(), d[m].mean(), d[m].std(), np.percentile(d[m], 5), np.percentile(d[m], 95)))
    for lo, hi in ((0, 20), (20, 40), (40, 60), (60, 80), (80, 95), (95, 101)):
        k = m & (a[:, 0] >= lo) & (a[:, 0] < hi)
        if k.sum() >= 10:
            print("     BMS %3d–%3d %%: %5d хв | оцінка в середньому %5.1f (BMS %5.1f) → %+5.1f, σ %4.1f | напруга інв. %.2f В, BMS %.2f В (різниця %+.0f мВ)" % (
                lo, hi, k.sum(), a[k, 1].mean(), a[k, 0].mean(), d[k].mean(), d[k].std(), a[k, 2].mean(), a[k, 4].mean(), 1000 * (a[k, 2] - a[k, 4]).mean()))
