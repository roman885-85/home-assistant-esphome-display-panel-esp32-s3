#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Т168 (17.11.2026, власник: «всплывающие окна в панели дисплея появляются с пропусками кадров»): замір появи й
зникнення вікна повідомлення на самій панелі — по-старому і по-новому (консоль «pop 0» / «pop 1»).

Вікно — як від HA (esphome.ha_panel_show_message, таблиця «назва\\tзначення»), без голосу; через 2 с — дотик до «OK»
(«tap 259 163»). Панель після кожного руху пише в журнал (pui, «Т168: вікно … кадрів N за M мс, кадр сер/макс …»).
Наприкінці — «pop 1» (по-новому, як типово).

  /usr/bin/python3 tools/popup_anim_test.py [повторів, 2]

Журнал — у captures/."""
import datetime, os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from ha_ws import rest
from stop_level_test import start_log

MSG = "Програма\tБавовна 40 °C\nЗалишилось\t1 год 12 хв\nЕлектрика\t0,84 кВт·год\nВода\t43 л\nЧас\tо 20:15"
cmd = lambda c: rest("POST", "/api/services/esphome/ha_panel_ui_cmd", {"cmd": c})
ts = lambda: datetime.datetime.now().strftime("%H:%M:%S")


def main():
    reps = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    os.makedirs(os.path.join(ROOT, "captures"), exist_ok=True)
    log = os.path.join(ROOT, "captures", "popup-" + datetime.datetime.now().strftime("%m%d-%H%M%S") + ".log")
    p = start_log(log, 40 + reps * 2 * 9)
    print(ts(), "журнал панелі:", "під'єднано" if p else "НЕ під'єднався")
    try:
        for mode in ("pop 0", "pop 1"):
            cmd(mode)
            time.sleep(1.0)
            for k in range(reps):
                rest("POST", "/api/services/esphome/ha_panel_show_message",
                     {"title": "Перевірка вікна (Т168)", "message": MSG})
                time.sleep(2.5)
                cmd("tap 259 163")
                time.sleep(2.0)
    finally:
        cmd("pop 1")
        time.sleep(1.5)
        if p:
            p.terminate()
    os.system("grep -a -e 'Т168' '%s' | sed -E 's/^\\[[0-9:.]+\\]\\[I\\]\\[pui:[0-9]+\\](\\[pui\\])?: //' | cut -c1-230" % log)


if __name__ == "__main__":
    main()
