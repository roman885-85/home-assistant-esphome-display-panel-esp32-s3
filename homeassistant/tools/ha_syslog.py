# -*- coding: utf-8 -*-
"""Попередження й помилки HA (system_log) від заданого часу: syslog.py [від ГГ:ХХ] [вираз]"""
import sys, os, re, json, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
FROM = sys.argv[1] if len(sys.argv) > 1 else "00:00"
rx = re.compile(sys.argv[2], re.I) if len(sys.argv) > 2 else None
BAD = re.compile(r"(token|secret|password|api[_-]?key|Bearer)\S*\s*[=:]\s*\S+", re.I)
ha = ha_ws.HA()
r = ha.call({"type": "system_log/list"})["result"]
rows = []
for e in r:
    last = datetime.datetime.fromtimestamp(e["timestamp"]).strftime("%H:%M:%S")
    first = datetime.datetime.fromtimestamp(e.get("first_occurred", e["timestamp"])).strftime("%H:%M:%S")
    day = datetime.datetime.fromtimestamp(e["timestamp"]).strftime("%m-%d")
    # 18.11: HA зберігає в групі до 5 різних текстів, найсвіжіший — останній; раніше першим друкувався найдавніший, і я
    # прочитав текст 16.11 («Акумулятор панелі розрядився до 4 %») як подію 21:14 сьогодні. Тепер найсвіжіший — першим.
    msg = " | ".join(reversed(e.get("message") or []))[:330]
    rows.append((e["timestamp"], "%s %s (перше %s, разів %d) %s [%s] %s" % (day, last, first, e.get("count", 1), e.get("level"), e.get("name"), BAD.sub("<приховано>", msg))))
today = datetime.datetime.now().strftime("%m-%d")
for ts, s in sorted(rows):
    if s[:5] == today and s[6:11] >= FROM and (rx is None or rx.search(s)): print(s)
