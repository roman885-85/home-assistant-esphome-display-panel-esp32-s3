# -*- coding: utf-8 -*-
"""Перезапуск ES3C28P у звичайне завантаження (DTR=0, імпульс RTS) і читання журналу USB N секунд.
Запуск: ../.venv/bin/python boot_log.py [секунд] [--no-reset]
Порт відкривається з DTR=0/RTS=0 — інакше USB Serial/JTAG тримає плату в завантажувачі (див. ЖУРНАЛ.md)."""
import glob, sys, time, serial
secs = float(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else 30
port = sorted(glob.glob("/dev/cu.usbmodem*"))[0]
s = serial.Serial(); s.port = port; s.baudrate = 115200; s.timeout = 0.2; s.dtr = False; s.rts = False; s.open()
if "--no-reset" not in sys.argv:
    for d, r in [(False, False), (False, True), (False, False)]:
        s.dtr = d; s.rts = r; time.sleep(0.1)
t0 = time.time(); buf = b""
while time.time() - t0 < secs:
    try:
        chunk = s.read(4096)
    except serial.SerialException:
        # після перезапуску USB-пристрій зникає й з'являється знову
        s.close(); time.sleep(0.8)
        ports = sorted(glob.glob("/dev/cu.usbmodem*"))
        if not ports: continue
        s.port = ports[0]
        try:
            s.open()
        except serial.SerialException:
            pass
        continue
    if chunk:
        buf += chunk
        *lines, buf = buf.split(b"\n")
        for l in lines:
            print("%6.1f %s" % (time.time() - t0, l.decode(errors="replace").rstrip()), flush=True)
s.close()
