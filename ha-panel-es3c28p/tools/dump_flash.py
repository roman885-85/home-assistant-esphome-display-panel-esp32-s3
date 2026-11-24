# -*- coding: utf-8 -*-
"""Повна копія флешу ESP32-S3 через USB-Serial/JTAG на комп'ютері: одне підключення esptool, читання шматками,
повтор шматка з перепідключенням при збої. dump_flash.py <MAC> <файл> [розмір шматка, байт] [скільки байт]"""
import glob, hashlib, sys, time
import esptool
WANT, OUT = sys.argv[1].lower(), sys.argv[2]
CHUNK = int(sys.argv[3], 0) if len(sys.argv) > 3 else 0x10000
TOTAL = int(sys.argv[4], 0) if len(sys.argv) > 4 else 0x1000000
def connect():
    port = sorted(glob.glob("/dev/cu.usbmodem*"))[0]
    esp = esptool.cmds.detect_chip(port, 115200, "default_reset", False, 7)
    mac = ":".join("%02x" % b for b in esp.read_mac())
    if mac != WANT:
        raise SystemExit("НЕ ТА ПЛАТА: %s (чекали %s) — зупинка" % (mac, WANT))
    esp = esp.run_stub()
    return esp
esp = connect()
buf = bytearray(); off = 0; t0 = time.time(); fails = 0
while off < TOTAL:
    n = min(CHUNK, TOTAL - off)
    for attempt in range(6):
        try:
            data = esp.read_flash(off, n, None)
            if len(data) != n: raise IOError("коротко: %d" % len(data))
            break
        except Exception as e:
            fails += 1
            print("  збій на 0x%06X (спроба %d): %s" % (off, attempt + 1, str(e)[:90]), flush=True)
            time.sleep(2)
            try:
                esp._port.close()
            except Exception:
                pass
            esp = connect()
    else:
        raise SystemExit("не вдалося прочитати 0x%06X" % off)
    buf += data; off += n
    if off % 0x100000 == 0:
        print("  %2d МБ, %.0f с" % (off // 0x100000, time.time() - t0), flush=True)
open(OUT, "wb").write(buf)
dev_md5 = esp.flash_md5sum(0, len(buf))
dev_md5 = dev_md5.hex() if isinstance(dev_md5, (bytes, bytearray)) else str(dev_md5)
file_md5 = hashlib.md5(buf).hexdigest()
print("MD5 плата %s | копія %s | %s" % (dev_md5, file_md5, "ЗБІГАЄТЬСЯ" if dev_md5 == file_md5 else "НЕ ЗБІГАЄТЬСЯ"))
print("записано %s: %d байт за %.0f с, збоїв %d, sha256 %s" % (OUT, len(buf), time.time() - t0, fails, hashlib.sha256(buf).hexdigest()[:16]))
try:
    esp._port.close()
except Exception:
    pass
