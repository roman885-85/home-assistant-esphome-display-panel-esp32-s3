# -*- coding: utf-8 -*-
"""Затримка відповіді HA: lat.py [разів=6]"""
import sys, os, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
H = {"Authorization": "Bearer " + ha_ws.token(), "User-Agent": ha_ws.UA}
out = []
for i in range(int(sys.argv[1]) if len(sys.argv) > 1 else 6):
    t = time.time()
    try:
        urllib.request.urlopen(urllib.request.Request(ha_ws.HA_URL + "/api/", headers=H), timeout=15).read()
        out.append("%.0f" % ((time.time() - t) * 1000))
    except Exception as e:
        out.append("збій(%s)" % e.__class__.__name__)
    time.sleep(0.4)
print(time.strftime("%H:%M:%S"), "HA /api/, мс:", " ".join(out))
