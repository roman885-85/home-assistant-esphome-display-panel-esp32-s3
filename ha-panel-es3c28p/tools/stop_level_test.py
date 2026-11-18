#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Т158 (16.11.2026): «стоп» на РЕАЛЬНИХ рівнях голосу. Записи «Стоп.»/«Стоп!» підмішуються в мікрофон до віднімання
луни (esphome.ha_panel_mic_inject, level_db — рівень мовлення в дБ повної шкали) посеред оголошення. −20 дБ — це крик
упритул (так я перевіряв спершу — і «працювало»); звичайний голос з 1–2 м — приблизно −35…−45 дБ.

  /usr/bin/python3 tools/stop_level_test.py [рівні, типово -25,-30,-35,-40] [запис: 0 «Стоп.», 1 «Стоп!»]

Для кожного рівня: оголошення → через 4 с запис → чи замовкла, лічильник «стоп почуто», і з журналу (ww diag 1) — наскільки
модель «стоп» була певна (середня/миттєва ймовірність, поріг) і скільки разів її «так» відкинув VAD."""
import os, subprocess, sys, threading, time, datetime

sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
from ha_ws import rest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PANEL = "192.168.1.32"
SAT = "assist_satellite.panel_ha_assist_satellite"
MP = "media_player.panel_ha_speaker"
CNT = "sensor.panel_ha_stop_pochuto_z_zapusku"
MSG = "Перевірка команди стоп на різній гучності. Зараз пролунає команда, і панель має зупинитись, не договоривши це довге речення до кінця."
ts = lambda: datetime.datetime.now().strftime("%H:%M:%S")
st = lambda e: rest("GET", "/api/states/" + e)["state"]
cmd = lambda c: rest("POST", "/api/services/esphome/ha_panel_ui_cmd", {"cmd": c})


def start_log(path, secs):
    """Журнал по мережі: посередник часом не під'єднується з першого разу — пробувати, доки не піде."""
    for _ in range(4):
        f = open(path, "w")
        p = subprocess.Popen(["/usr/bin/python3", os.path.join(ROOT, "tools/log_lan.py"), PANEL, str(secs)], stdout=f,
                             stderr=subprocess.STDOUT)
        t0 = time.time()
        while time.time() - t0 < 12:
            if "[I]" in open(path, encoding="utf-8", errors="replace").read():
                return p
            time.sleep(0.5)
        p.terminate()
        p.wait()
        time.sleep(2)
    return None


def main():
    levels = [float(x) for x in (sys.argv[1] if len(sys.argv) > 1 else "-25,-30,-35,-40").split(",")]
    clip = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    os.makedirs(os.path.join(ROOT, "captures"), exist_ok=True)
    log = os.path.join(ROOT, "captures", "stop-levels-%s.log" % datetime.datetime.now().strftime("%m%d-%H%M%S"))
    p = start_log(log, 40 * len(levels) + 30)
    print(ts(), "журнал:", "під'єднано" if p else "НЕ під'єднався (лише стан HA)")
    cmd("ww diag 1")
    marks = []
    for lv in levels:
        res = {}
        th = threading.Thread(target=lambda: res.update(ok=rest("POST", "/api/services/assist_satellite/announce",
                                                                  {"entity_id": SAT, "message": MSG}) or True), daemon=True)
        th.start()
        t0 = time.time()
        while time.time() - t0 < 15 and st(MP) not in ("playing", "announcing"):
            time.sleep(0.15)
        time.sleep(4.0)
        c0 = st(CNT)
        t_inj = datetime.datetime.now()
        rest("POST", "/api/services/esphome/ha_panel_mic_inject", {"clip": clip, "level_db": lv})
        q = None
        t1 = time.time()
        while time.time() - t1 < 9:
            if st(MP) not in ("playing", "announcing"):
                q = time.time() - t1
                break
            time.sleep(0.2)
        th.join(20)
        c1 = st(CNT)
        marks.append((lv, t_inj))
        print(ts(), "%5.0f дБ: %s | «стоп» почуто %s → %s" % (lv, ("замовкла через %.1f с" % q) if q is not None else "НЕ замовкла",
                                                          c0, c1))
        time.sleep(7)
    cmd("ww diag 0")
    time.sleep(3)
    if p:
        p.terminate()
        lines = [l for l in open(log, encoding="utf-8", errors="replace") if "«стоп» за 2 с" in l or "почуто слово" in l
                 or "почуто «" in l or "ring buffer" in l]
        for l in lines:
            print(l.rstrip()[:200])


if __name__ == "__main__":
    main()
