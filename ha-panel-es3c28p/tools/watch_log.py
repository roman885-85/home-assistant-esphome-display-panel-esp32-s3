#!/usr/bin/python3
# Журнал панелі на N секунд без перезапуску (рядки з часом) — у файл; щосекунди «audio» (рівні ЦАП/мікрофона): watch_log.py N файл
import os, sys, time, re, json
sys.path.insert(0, os.path.expanduser("~/Documents/ha-panel-es3c28p/tools"))
import panel
secs = float(sys.argv[1]); out = sys.argv[2]
fd = panel.open_port()
f = open(out, "w", encoding="utf-8")
t0 = time.time(); last_aud = 0; pend = b""
try:
    while time.time() - t0 < secs:
        if time.time() - last_aud >= 1.0:
            panel.send(fd, "audio"); last_aud = time.time()
        pend += panel.read_for(fd, 0.05)
        while b"\n" in pend:
            line, pend = pend.split(b"\n", 1)
            s = re.sub(r"\x1b\[[0-9;]*m", "", line.decode("utf-8", "replace")).rstrip()
            if not s or "jk_bms_ble" in s or "ble_rssi" in s:
                continue
            f.write("%s %s\n" % (time.strftime("%H:%M:%S"), s)); f.flush()
finally:
    os.close(fd); f.close()
