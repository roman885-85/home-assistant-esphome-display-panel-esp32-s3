#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Знімок екрана панелі по мережі (панель не на USB): дія HA esphome.ha_panel_ui_shot → порт 8098 панелі → PNG.

  /usr/bin/python3 tools/net_shot.py файл.png [«команда консолі» …]     (HA — ~/Documents/homeassistant/tools/ha_ws.py)

Команди перед знімком (кожна — рядок консолі панелі, як по USB): «tap X Y [мс]», «drag X1 Y1 X2 Y2 [мс]», «page N», «wait С».
Адреса панелі — з HA (sensor.panel_ha_ip_address)."""
import os, socket, struct, sys, time, zlib
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
from ha_ws import rest


def png(path, w, h, rgb565):
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        for x in range(w):
            v = rgb565[y * w + x]
            rows += bytes(((v >> 11) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31))
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
                           chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b""))


def main():
    out = sys.argv[1]
    ip = rest("GET", "/api/states/sensor.panel_ha_ip_address")["state"]
    for c in sys.argv[2:]:
        if c.startswith("wait "):
            time.sleep(float(c.split()[1]))
        else:
            rest("POST", "/api/services/esphome/ha_panel_ui_cmd", {"cmd": c})
            time.sleep(0.7)
    rest("POST", "/api/services/esphome/ha_panel_ui_shot", {})
    data = b""
    for attempt in range(12):
        time.sleep(0.4)
        try:
            s = socket.create_connection((ip, 8098), timeout=5)
        except OSError:
            continue
        s.settimeout(8)
        while len(data) < 320 * 240 * 2:
            c = s.recv(65536)
            if not c:
                break
            data += c
        s.close()
        break
    if len(data) != 320 * 240 * 2:
        sys.exit("знімок не отримано (%d Б із %d)" % (len(data), 320 * 240 * 2))
    png(out, 320, 240, struct.unpack("<%dH" % (320 * 240), data))
    print("збережено", out)


if __name__ == "__main__":
    main()
