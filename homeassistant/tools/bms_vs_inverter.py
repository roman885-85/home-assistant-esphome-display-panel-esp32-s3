#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Порівняння потужності батареї за BMS (точна) з показом інвертора й з оцінкою за навантаженням (лише читання).
Навіщо (13.11, власник: «при работе без сигнала бмс отображение потребления отображается не правильно»): без BMS
потужність батареї береться з інвертора — наскільки він бреше і чим його краще замінити.
  [HA_URL=…] tools/bms_vs_inverter.py [діб=5]"""
import os, sys, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest
from datetime import datetime, timedelta, timezone
import numpy as np

DAYS = float(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else 5
DUMP = sys.argv[sys.argv.index("--dump") + 1] if "--dump" in sys.argv else None   # зберегти моменти у файл (для battery_tpl_check.py)
ENTS = ["sensor.jk_bms_power", "sensor.anenji_4200_protocol_1_battery_power", "sensor.inverter_load_power",
        "sensor.anenji_4200_protocol_1_operating_mode", "sensor.anenji_4200_protocol_1_battery_current", "sensor.jk_bms_current",
        "sensor.inv_battery_voltage"]
end = datetime.now(timezone.utc); start = end - timedelta(days=DAYS)
series = {}
t = start
while t < end:                      # по добі за запит — тунель обриває довгі відповіді
    t2 = min(t + timedelta(days=1), end)
    q = "/api/history/period/%s?end_time=%s&filter_entity_id=%s&minimal_response&no_attributes&significant_changes_only=0" % (
        urllib.parse.quote(t.isoformat()), urllib.parse.quote(t2.isoformat()), ",".join(ENTS))
    for rows in rest("GET", q, timeout=120):
        if rows:
            series.setdefault(rows[0]["entity_id"], []).extend((datetime.fromisoformat(r["last_changed"]).timestamp(), r["state"]) for r in rows)
    t = t2
for e in ENTS:
    series.setdefault(e, []).sort()
    print("%-50s записів %d" % (e, len(series[e])))


def at(e, ts, idx):
    s = series[e]; i = idx.get(e, 0)
    while i + 1 < len(s) and s[i + 1][0] <= ts:
        i += 1
    idx[e] = i
    return s[i] if s and s[i][0] <= ts else (0, None)


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


rows = []   # (bms, inv, load, mode)
idx = {}
ts = start.timestamp(); step = 30.0
prev_load = []
while ts <= end.timestamp():
    b = num(at(ENTS[0], ts, idx)[1]); iv = num(at(ENTS[1], ts, idx)[1]); ld = num(at(ENTS[2], ts, idx)[1]); mode = at(ENTS[3], ts, idx)[1]
    ic = num(at(ENTS[4], ts, idx)[1]); bc = num(at(ENTS[5], ts, idx)[1]); v = num(at(ENTS[6], ts, idx)[1])
    prev_load.append(ld); prev_load = prev_load[-5:]
    stable = all(p is not None for p in prev_load) and len(prev_load) == 5 and max(prev_load) - min(prev_load) <= 12
    if b is not None and iv is not None and ld is not None and stable:
        rows.append((b, iv, ld, mode, ic, bc, v))
    ts += step
print("моментів зі сталим навантаженням і BMS на зв'язку:", len(rows))
if DUMP:
    import json
    json.dump(rows, open(DUMP, "w"))
    print("збережено:", DUMP)
off = np.array([(r[0], r[1], r[2], r[4] or 0, r[5] or 0, r[6] or 0) for r in rows if r[3] == "Off-Grid" and r[0] < -20])
print("\n── Від батареї (Off-Grid), розряд: %d моментів, навантаження %d…%d Вт" % (len(off), off[:, 2].min(), off[:, 2].max()))
bms, inv, load = -off[:, 0], -off[:, 1], off[:, 2]
d = inv - bms
print("інвертор проти BMS: інвертор завищує в середньому на %.0f Вт (медіана %.0f, від %.0f до %.0f; розкид σ=%.0f)" % (d.mean(), np.median(d), np.percentile(d, 5), np.percentile(d, 95), d.std()))
A = np.vstack([np.ones_like(load), load]).T
(a, k), *_ = np.linalg.lstsq(A, bms, rcond=None)
res = bms - (a + k * load)
print("оцінка за навантаженням: розряд ≈ %.1f + %.3f × навантаження; похибка: середня %.1f, σ=%.1f Вт, 5…95 %%: %.0f…%.0f Вт" % (a, k, res.mean(), res.std(), np.percentile(res, 5), np.percentile(res, 95)))
for lo, hi in ((0, 60), (60, 120), (120, 200), (200, 300), (300, 500), (500, 1000), (1000, 2000), (2000, 5000)):
    m = (load >= lo) & (load < hi)
    if m.sum() >= 5:
        print("   навантаження %4d–%4d Вт: %4d моментів | BMS %5.0f | інвертор %5.0f (%+4.0f) | за навантаженням %5.0f (%+4.0f) | власне споживання за BMS %3.0f Вт" % (
            lo, hi, m.sum(), bms[m].mean(), inv[m].mean(), (inv[m] - bms[m]).mean(), (a + k * load[m]).mean(), (a + k * load[m] - bms[m]).mean(), (bms[m] - load[m]).mean()))
# струм: інвертор проти BMS
ic, bc = -off[:, 3], -off[:, 4]
m = (bc > 0.5)
print("струм: інвертор − BMS = %.2f А у середньому (σ=%.2f); напруга інвертора %.2f В" % ((ic[m] - bc[m]).mean(), (ic[m] - bc[m]).std(), off[:, 5].mean()))
chg = np.array([(r[0], r[1]) for r in rows if r[3] != "Off-Grid" and r[0] > 100])
if len(chg):
    d = chg[:, 1] - chg[:, 0]
    print("\n── Заряд від мережі: %d моментів; інвертор − BMS = %+.0f Вт у середньому (σ=%.0f), відносно %+.1f %%" % (len(chg), d.mean(), d.std(), 100 * d.mean() / chg[:, 0].mean()))
    for lo, hi in ((100, 400), (400, 1000), (1000, 1700), (1700, 2600)):
        m = (chg[:, 0] >= lo) & (chg[:, 0] < hi)
        if m.sum() >= 5:
            print("   заряд %4d–%4d Вт: %4d моментів | BMS %5.0f | інвертор %5.0f (%+4.0f)" % (lo, hi, m.sum(), chg[m, 0].mean(), chg[m, 1].mean(), (chg[m, 1] - chg[m, 0]).mean()))
idle = np.array([(r[0], r[1]) for r in rows if r[3] != "Off-Grid" and abs(r[0]) <= 100])
if len(idle):
    print("\n── На мережі без заряду: %d моментів; BMS %.0f Вт у середньому, інвертор %.0f Вт (від %.0f до %.0f)" % (len(idle), idle[:, 0].mean(), idle[:, 1].mean(), idle[:, 1].min(), idle[:, 1].max()))

# ── докладніше: квадратична оцінка за навантаженням; таблиця «показ інвертора → BMS» за рівнями його датчика
A2 = np.vstack([np.ones_like(load), load, load ** 2]).T
(a2, k2, q2), *_ = np.linalg.lstsq(A2, bms, rcond=None)
res2 = bms - (a2 + k2 * load + q2 * load ** 2)
print("\nквадратична оцінка: розряд ≈ %.1f + %.4f × L + %.3e × L²; σ=%.1f Вт" % (a2, k2, q2, res2.std()))
for lo, hi in ((0, 60), (60, 120), (120, 200), (200, 300), (300, 500), (500, 1000), (1000, 2000)):
    m = (load >= lo) & (load < hi)
    if m.sum() >= 5:
        print("   %4d–%4d Вт: лінійна %+5.0f | квадратична %+5.0f | інвертор−49: %+5.0f | поєднання (лінійна в межах інвертор−49 ±45): %+5.0f" % (
            lo, hi, (a + k * load[m] - bms[m]).mean(), (a2 + k2 * load[m] + q2 * load[m] ** 2 - bms[m]).mean(), (inv[m] - 49 - bms[m]).mean(),
            (np.clip(a + k * load[m], inv[m] - 49 - 45, inv[m] - 49 + 45) - bms[m]).mean()))
comb = np.clip(a + k * load, inv - 49 - 45, inv - 49 + 45)
comb2 = np.clip(a2 + k2 * load + q2 * load ** 2, inv - 49 - 45, inv - 49 + 45)
for name, est in (("інвертор як є (зараз)", inv), ("інвертор − 49 Вт", inv - 49), ("лінійна за навантаженням", a + k * load), ("квадратична", a2 + k2 * load + q2 * load ** 2),
                  ("лінійна в межах інвертора", comb), ("квадратична в межах інвертора", comb2)):
    e = est - bms
    print("   %-32s середня похибка %+6.1f Вт, σ %5.1f, |похибка| > 25 Вт у %4.1f %% моментів, найбільша %4.0f Вт" % (name, e.mean(), e.std(), 100.0 * (np.abs(e) > 25).mean(), np.abs(e).max()))
print("\n── Заряд від мережі: таблиця за рівнями датчика інвертора (Вт інвертора → медіана BMS)")
lv = {}
for b_, i_ in chg:
    lv.setdefault(int(round(i_ / 35.0)) * 35, []).append(b_)
for key in sorted(lv):
    if len(lv[key]) >= 8 and (key < 500 or key % 350 == 0):
        print("   інвертор %5d Вт: BMS медіана %5.0f (%4d моментів), різниця %+4.0f" % (key, np.median(lv[key]), len(lv[key]), key - np.median(lv[key])))
ci = chg[:, 1]; cb = chg[:, 0]
m = ci >= 70
(c0, c1), *_ = np.linalg.lstsq(np.vstack([np.ones(m.sum()), ci[m]]).T, cb[m], rcond=None)
e = c0 + c1 * ci[m] - cb[m]
print("лінійна поправка заряду (інвертор ≥ 70 Вт): BMS ≈ %.1f + %.4f × інвертор; σ=%.0f Вт; без поправки σ=%.0f, середня %+.0f" % (c0, c1, e.std(), (ci[m] - cb[m]).std(), (ci[m] - cb[m]).mean()))
small = np.array([(r[0], r[1]) for r in rows if r[3] != "Off-Grid" and 0 <= r[1] < 70])
if len(small):
    print("на мережі, інвертор показує 0…69 Вт: %d моментів, BMS медіана %.0f Вт (5…95 %%: %.0f…%.0f)" % (len(small), np.median(small[:, 0]), np.percentile(small[:, 0], 5), np.percentile(small[:, 0], 95)))

# ── на мережі: що насправді (BMS) за кожного показу інвертора біля нуля
print("\n── На мережі (Mains), розподіл BMS за показом інвертора біля нуля")
mains = np.array([(r[0], r[1]) for r in rows if r[3] != "Off-Grid"])
for key in (-105, -70, -35, 0, 35, 70):
    m = np.abs(mains[:, 1] - key) < 17
    if m.sum() >= 5:
        b_ = mains[m, 0]
        print("   інвертор %4d Вт: %5d моментів | BMS медіана %4.0f | BMS < 30 Вт у %5.1f %% | BMS > 60 Вт у %5.1f %%" % (key, m.sum(), np.median(b_), 100.0 * (b_ < 30).mean(), 100.0 * (b_ > 60).mean()))
