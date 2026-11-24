#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Прошивка панелі по USB — однаково на macOS, Linux і Windows (на комп'ютері є ще tools/flash.sh — те саме).

  python3 tools/flash.py                  — записати зібрану прошивку (esphome/.esphome/build/…/firmware.factory.bin)
  python3 tools/flash.py --image ФАЙЛ     — записати інший образ (напр. готовий release/ha-panel.factory.bin)
  python3 tools/flash.py --erase          — зі стиранням усієї пам'яті (як перша прошивка; налаштування з меню зникнуть)
  python3 tools/flash.py --mac AA:BB:…    — яку саме плату шити (інакше — PANEL_MAC чи tools/panel_mac.txt)

Захист від помилки (у власника до USB бувають під'єднані інші плати ESP32 — радіо, годинник): шиє лише тоді, коли
під'єднано рівно одну плату Espressif, її серійний номер USB (у ESP32-S3 = MAC) збігається з очікуваним, і порт
ніким не зайнятий. Без стирання налаштування панелі (NVS) лишаються. Після запису — 45 с журналу завантаження.
Порт відкривається з DTR=0/RTS=0: інакше вбудований USB Serial/JTAG ESP32-S3 тримає плату в завантажувачі."""
import os
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WIN = os.name == "nt"
PY = os.path.join(ROOT, ".venv", "Scripts" if WIN else "bin", "python.exe" if WIN else "python")
IMG = os.path.join(ROOT, "esphome", ".esphome", "build", "ha-panel", "build", "firmware.factory.bin")
ESPRESSIF_VID = 0x303A


def arg(name, default=None):
    if name in sys.argv:
        i = sys.argv.index(name)
        return sys.argv[i + 1] if i + 1 < len(sys.argv) else default
    return default


def want_mac():
    m = arg("--mac") or os.environ.get("PANEL_MAC")
    f = os.path.join(ROOT, "tools", "panel_mac.txt")
    if not m and os.path.exists(f):
        m = open(f, encoding="utf-8").read().strip()
    return (m or "").upper()


def main():
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        if os.path.exists(PY) and os.path.abspath(sys.executable) != os.path.abspath(PY):
            os.execv(PY, [PY] + sys.argv)  # перезапуститись Python-ом з .venv (там є pyserial і esptool)
        sys.exit("немає pyserial — спершу: python3 tools/setup/setup_env.py")
    img = arg("--image", IMG)
    if not os.path.exists(img):
        sys.exit("немає %s — спершу зібрати (python3 tools/build.py) або вказати --image" % img)
    boards = [p for p in list_ports.comports() if p.vid == ESPRESSIF_VID]
    if len(boards) != 1:
        sys.exit("СТОП: плат Espressif %d (має бути одна): %s" % (len(boards), [b.device for b in boards]))
    b = boards[0]
    sn = (b.serial_number or "").upper()
    mac = want_mac()
    if not mac:
        sys.exit("Під'єднано плату з MAC %s на %s. Якщо це панель — повторіть з --mac %s "
                 "(або впишіть його в tools/panel_mac.txt)." % (sn, b.device, sn))
    if sn != mac:
        sys.exit("СТОП: серійний USB %s, а треба %s" % (sn, mac))
    try:
        s = serial.Serial(b.device)
        s.close()
    except serial.SerialException as e:
        sys.exit("СТОП: порт %s зайнятий (%s) — закрийте монітор порту, ESPHome logs тощо" % (b.device, e))
    print("плата %s на %s — шию %d Б" % (sn, b.device, os.path.getsize(img)))
    cmd = [PY, "-m", "esptool", "--chip", "esp32s3", "-p", b.device, "--before", "default-reset", "--after", "no-reset",
           "write-flash"] + (["--erase-all"] if "--erase" in sys.argv else []) + ["0x0", img]
    if subprocess.call(cmd) != 0:
        sys.exit("запис не вдався")
    boot_log(b.device, 45)


def boot_log(port, secs):
    """Перезапуск у звичайне завантаження (DTR=0, імпульс RTS) і журнал USB secs секунд."""
    import serial
    from serial.tools import list_ports
    s = serial.Serial()
    s.port, s.baudrate, s.timeout, s.dtr, s.rts = port, 115200, 0.2, False, False
    s.open()
    for d, r in [(False, False), (False, True), (False, False)]:
        s.dtr, s.rts = d, r
        time.sleep(0.1)
    t0, buf = time.time(), b""
    while time.time() - t0 < secs:
        try:
            chunk = s.read(4096)
        except serial.SerialException:
            # після перезапуску USB-пристрій зникає й з'являється знову (інколи з іншим іменем порту)
            s.close()
            time.sleep(0.8)
            ports = [p.device for p in list_ports.comports() if p.vid == ESPRESSIF_VID]
            if ports:
                s.port = ports[0]
                try:
                    s.open()
                except serial.SerialException:
                    pass
            continue
        if chunk:
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for line in lines:
                print("%6.1f %s" % (time.time() - t0, line.decode(errors="replace").rstrip()), flush=True)
    s.close()


if __name__ == "__main__":
    main()
