# -*- coding: utf-8 -*-
"""Стан доповнень HA і (якщо віддає) їхнє навантаження."""
import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
ha = ha_ws.HA(); ha.ws.sock.settimeout(30)
r = ha.call({"type": "supervisor/api", "endpoint": "/addons", "method": "get"})
print(time.strftime("%H:%M:%S"))
for a in r["result"]["addons"]:
    line = "  %-28s %-9s %s" % (a.get("slug"), a.get("state"), a.get("version"))
    if a.get("state") == "started" and "--stats" in sys.argv:
        try:
            s = ha.call({"type": "supervisor/api", "endpoint": "/addons/%s/stats" % a["slug"], "method": "get"})
            if s.get("success"): line += "  ЦП %5.1f %%  пам'ять %4.0f МБ" % (s["result"]["cpu_percent"], s["result"]["memory_usage"] / 1048576)
            else: line += "  (стат. немає)"
        except Exception as e:
            line += "  (стат.: %s)" % e.__class__.__name__
    print(line)
if "--stats" in sys.argv:
    for name, ep in (("ядро HA", "/core/stats"), ("supervisor", "/supervisor/stats")):
        try:
            s = ha.call({"type": "supervisor/api", "endpoint": ep, "method": "get"})
            print("  %-28s %s" % (name, ("ЦП %5.1f %%  пам'ять %4.0f МБ (%.0f %% від усієї)" % (s["result"]["cpu_percent"], s["result"]["memory_usage"] / 1048576, s["result"]["memory_percent"])) if s.get("success") else "(стат. немає)"))
        except Exception as e:
            print("  %-28s (стат.: %s)" % (name, e.__class__.__name__))
