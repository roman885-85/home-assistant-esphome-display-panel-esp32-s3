#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""УВАГА (власник 16.11.2026: «все обновления прошивок должны идти из HA»): звичайний шлях — tools/publish_ota.py --install
(HA → сутність «Прошивка»). Цей інструмент — лише аварійно (HA недоступний чи OTA через HA зламана) і з дозволу власника.

Прошивка панелі по ЛОКАЛЬНІЙ мережі (OTA ESPHome, порт 3232), коли оновлення через HA недоступне — панель поза домом
(через канал оновлень не перевіряє: TLS забирає пам'ять) або треба прошити саме зібране на комп'ютері.

  /usr/bin/python3 tools/ota_lan.py 192.168.1.87        (адреса панелі — sensor.panel_ha_ip_address у HA)

Чому посередник: Python із venv ESPHome на цьому macOS локальної мережі не бачить («No route to host»), системний — бачить.
Тут системний Python слухає 127.0.0.1:3232 і пересилає в панель, а `esphome upload --device 127.0.0.1` шле йому.
Перед прошивкою: адреса має належати саме цій платі (MAC у таблиці ARP), порт 3232 відкритий. Прошивається те, що зібрано
останнім (tools/build.sh), без перезбирання. 11.11 цей прийом робився скриптом у тимчасовій теці — тепер тут."""
import os, re, socket, subprocess, sys, threading, time

MAC = "aa:bb:cc:dd:ee:05"
PORT = 3232
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def arp_mac(ip):
    out = subprocess.run(["arp", "-an"], capture_output=True, text=True).stdout
    m = re.search(r"\(%s\) at ([0-9a-f:]+)" % re.escape(ip), out)
    return ":".join("%02x" % int(x, 16) for x in m.group(1).split(":")) if m else None


def pump(a, b, stat, key):
    try:
        while True:
            d = a.recv(65536)
            if not d:
                break
            b.sendall(d)
            stat[key] += len(d)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def relay(target, stat, stop):
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", PORT))
    srv.listen(4)
    srv.settimeout(0.5)
    while not stop.is_set():
        try:
            c, _ = srv.accept()
        except socket.timeout:
            continue
        try:
            t = socket.create_connection((target, PORT), timeout=15)
        except OSError as e:
            print("посередник: панель не приймає з'єднання: %s" % e, flush=True)
            c.close()
            continue
        stat["conns"] += 1
        threading.Thread(target=pump, args=(c, t, stat, "up"), daemon=True).start()
        threading.Thread(target=pump, args=(t, c, stat, "down"), daemon=True).start()
    srv.close()


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    ip = sys.argv[1]
    subprocess.run(["ping", "-c", "2", "-t", "3", "-q", ip], capture_output=True)
    mac = arp_mac(ip)
    if mac != MAC:
        sys.exit("СТОП: %s — це %s, а панель має MAC %s" % (ip, mac, MAC))
    try:
        socket.create_connection((ip, PORT), timeout=6).close()
    except OSError as e:
        sys.exit("СТОП: порт %d панелі не відповідає: %s" % (PORT, e))
    binf = os.path.join(ROOT, "esphome/.esphome/build/ha-panel/build/firmware.ota.bin")
    info = ""
    for name in ("build_info_data.cpp", "build_info_data.h"):
        f = os.path.join(ROOT, "esphome/.esphome/build/ha-panel/src/esphome/core", name)
        if os.path.exists(f):
            info += open(f, errors="replace").read()
    m = re.search(r'BUILD_TIME_STR[^"\n]*"([^"]+)"', info)
    print("панель %s (%s), прошивка %d Б%s" % (ip, mac, os.path.getsize(binf), ", зібрана %s" % m.group(1) if m else ""), flush=True)
    stat = {"up": 0, "down": 0, "conns": 0}
    stop = threading.Event()
    th = threading.Thread(target=relay, args=(ip, stat, stop), daemon=True)
    th.start()
    time.sleep(0.5)
    t0 = time.time()
    p = subprocess.Popen([os.path.join(ROOT, ".venv/bin/esphome"), "upload", "ha-panel.yaml", "--device", "127.0.0.1"],
                         cwd=os.path.join(ROOT, "esphome"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    last = ""
    for line in p.stdout:
        line = line.rstrip()
        if re.search(r"Uploading|OTA successful|ERROR|Error|error|Connecting|Successfully|closed|refused|timed out|INFO", line):
            if line != last and not re.search(r"\d+%", line):
                print("  " + line[-200:], flush=True)
            last = line
    rc = p.wait()
    stop.set()
    print("esphome upload: код %d за %.0f с; передано панелі %d Б за %d з'єднань" % (rc, time.time() - t0, stat["up"], stat["conns"]), flush=True)
    sys.exit(rc)


if __name__ == "__main__":
    main()
