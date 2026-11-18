# -*- coding: utf-8 -*-
"""Калібрування «напруга покою → заряд» за розрядом під час відключення 29.10–31.10.2026.
Енергія — інтеграл потужності батареї з інвертора; U_покою = U − R·I (I > 0 — заряд, I < 0 — розряд)."""
import sys, os, bisect, statistics
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA
R = 0.0054
ha = HA()
ids = ["sensor.anenji_4200_protocol_1_battery_voltage", "sensor.anenji_4200_protocol_1_battery_current", "sensor.anenji_4200_protocol_1_battery_power"]
r = ha.call({"type": "history/history_during_period", "start_time": "2026-10-29T11:30:00Z", "end_time": "2026-10-31T15:30:00Z",
             "entity_ids": ids, "minimal_response": True, "no_attributes": True})["result"]
def ser(rows):
    out = []
    for x in rows:
        try: out.append((x.get("lu") or x.get("lc"), float(x["s"])))
        except: pass
    return out
V, I, P = [ser(r.get(k, [])) for k in ids]
def hold(S):
    ts = [t for t, _ in S]
    return lambda t: S[max(0, bisect.bisect_right(ts, t) - 1)][1]
v, i, p = hold(V), hold(I), hold(P)
t0, t1 = max(V[0][0], I[0][0], P[0][0]), min(V[-1][0], I[-1][0], P[-1][0])
E, t, step, samples = 0.0, t0, 30.0, []
while t < t1:
    E += max(0.0, -p(t)) * step / 3600.0          # Вт·год розряду
    E -= max(0.0, p(t)) * step / 3600.0 * 0.95     # короткі підзаряди (07:00 31.10), ККД ~95 %
    samples.append((v(t) - R * i(t), E))
    t += step
Etot = samples[-1][1]
print("енергія розряду до кінця: %.0f Вт·год" % Etot)
bins = {}
for vr, e in samples:
    bins.setdefault(round(vr / 0.1) * 0.1, []).append(100.0 * (1 - e / Etot))
pts = sorted((k, statistics.median(b)) for k, b in bins.items() if len(b) >= 20)
# монотонність: заряд не зростає при спаданні напруги
mono, best = [], -1
for k, s in pts:
    best = max(best, s); mono.append((k, best))
print("U_покою, В  заряд, %")
for k, s in mono:
    print("  %5.1f    %5.1f" % (k, s))
