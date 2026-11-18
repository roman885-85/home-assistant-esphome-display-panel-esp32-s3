#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Коротка історія кількох сутностей поруч (лише читання): значення на кожну позначку часу.
  [HA_URL=…] tools/hist_brief.py ГОДИН КРОК_ХВ сутність [сутність…]
Друкує таблицю: час | значення кожної сутності на цей момент (останнє відоме)."""
import os, sys, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest
from datetime import datetime, timedelta, timezone

hours, step = float(sys.argv[1]), float(sys.argv[2])
ents = sys.argv[3:]
if any(k in e for e in ents for k in ("secret", "sekret", "parol", "password", "token", "key")):
    sys.exit("такі сутності не друкую")
end = datetime.now(timezone.utc); start = end - timedelta(hours=hours)
q = "/api/history/period/%s?end_time=%s&filter_entity_id=%s&minimal_response&no_attributes&significant_changes_only=0" % (
    urllib.parse.quote(start.isoformat()), urllib.parse.quote(end.isoformat()), ",".join(ents))
data = rest("GET", q, timeout=90)
series = {}
for rows in data:
    if rows:
        eid = rows[0]["entity_id"]
        series[eid] = [(datetime.fromisoformat(r["last_changed"]), r["state"]) for r in rows]
short = [e.split(".", 1)[1].replace("anenji_4200_protocol_1_", "anj_")[:14] for e in ents]
print("час   | " + " | ".join("%-14s" % s for s in short))
t = start
idx = {e: 0 for e in ents}
while t <= end:
    row = []
    for e in ents:
        s = series.get(e, [])
        i = idx[e]
        while i + 1 < len(s) and s[i + 1][0] <= t:
            i += 1
        idx[e] = i
        row.append(s[i][1][:14] if s and s[i][0] <= t else "·")
    print(t.astimezone().strftime("%H:%M") + " | " + " | ".join("%-14s" % v for v in row))
    t += timedelta(minutes=step)
