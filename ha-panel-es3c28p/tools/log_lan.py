#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Журнал панелі по ЛОКАЛЬНІЙ мережі (API ESPHome, порт 6053), коли панель не на USB і не вдома (у HA її журналу немає).

  /usr/bin/python3 tools/log_lan.py 192.168.1.87 [секунд] [> файл]

Як і tools/ota_lan.py: Python із venv ESPHome на цьому macOS локальної мережі не бачить, системний — бачить. Тут системний
Python слухає 127.0.0.1:6053 і пересилає в панель, а `esphome logs --device 127.0.0.1` читає через нього. Друге підключення
до API роботі HA не заважає. Спершу звіряє, що адреса належить саме цій платі (MAC у таблиці ARP)."""
import os, re, signal, socket, subprocess, sys, threading, time

MAC = "aa:bb:cc:dd:ee:05"
PORT = 6053
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def arp_mac(ip):
    out = subprocess.run(["arp", "-an"], capture_output=True, text=True).stdout
    m = re.search(r"\(%s\) at ([0-9a-f:]+)" % re.escape(ip), out)
    return ":".join("%02x" % int(x, 16) for x in m.group(1).split(":")) if m else None


def pump(a, b):
    try:
        while True:
            d = a.recv(65536)
            if not d:
                break
            b.sendall(d)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def relay(target, stop):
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
        threading.Thread(target=pump, args=(c, t), daemon=True).start()
        threading.Thread(target=pump, args=(t, c), daemon=True).start()
    srv.close()


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    ip = sys.argv[1]
    secs = float(sys.argv[2]) if len(sys.argv) > 2 else 0
    subprocess.run(["ping", "-c", "2", "-t", "3", "-q", ip], capture_output=True)
    mac = arp_mac(ip)
    if mac != MAC:
        sys.exit("СТОП: %s — це %s, а панель має MAC %s" % (ip, mac, MAC))
    stop = threading.Event()
    threading.Thread(target=relay, args=(ip, stop), daemon=True).start()
    time.sleep(0.4)
    p = subprocess.Popen([os.path.join(ROOT, ".venv/bin/esphome"), "logs", "ha-panel.yaml", "--device", "127.0.0.1"],
                         cwd=os.path.join(ROOT, "esphome"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    t0 = time.time()

    def bye(*_):
        p.terminate()

    signal.signal(signal.SIGTERM, bye)
    if secs:
        threading.Timer(secs, bye).start()
    try:
        for line in p.stdout:
            print(ANSI.sub("", line.rstrip()), flush=True)
    except KeyboardInterrupt:
        p.terminate()
    p.wait()
    stop.set()
    print("журнал: %.0f с" % (time.time() - t0), flush=True)


if __name__ == "__main__":
    main()
