#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Чорна скринька панелі (карта, panel/logs/РРРР-ММ-ДД.csv) — рядки в термінал без карти в руках (18.11.2026).

  /usr/bin/python3 tools/bb_read.py IP_панелі                      — стан і останні рядки сьогодні
  /usr/bin/python3 tools/bb_read.py IP_панелі "08:40"              — 25 рядків від 08:40
  /usr/bin/python3 tools/bb_read.py IP_панелі "події"              — лише події дня (до 80)
  /usr/bin/python3 tools/bb_read.py IP_панелі "2026-11-17 події"   — інший день

Журнал — tools/log_lan.py (панель і комп'ютер в одній мережі; звіряє MAC), команда «sd bb …» — через HA
(esphome.ha_panel_ui_cmd): спершу локальна адреса HA, не відповідає — зовнішня (як HA_URL у ha_ws.py). Друкує лише рядки
карти «[sd]» від команди до «кінець виводу». Прошивка панелі — від 18.11 14:09:37 (вивід по рядку з паузою, без втрат)."""
import json, os, socket, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
HA_TOOLS = os.path.expanduser("~/Documents/homeassistant/tools")
HA_LOCAL = "http://homeassistant.local:8123"
HA_REMOTE = "https://ha.example.com"


def ha_url():
    if os.environ.get("HA_URL"):
        return os.environ["HA_URL"]
    try:
        socket.create_connection(("homeassistant.local", 8123), timeout=2).close()
        return HA_LOCAL
    except OSError:
        return HA_REMOTE


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    ip, arg = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "")
    cmd = ("sd bb " + arg).strip()
    log = subprocess.Popen(["/usr/bin/python3", os.path.join(HERE, "log_lan.py"), ip, "120"], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, errors="replace")
    lines, ready, done = [], threading.Event(), threading.Event()

    def reader():
        for ln in log.stdout:
            ln = ln.rstrip()
            if ln.startswith("СТОП") or "не приймає з'єднання" in ln:
                print(ln, flush=True)
            if "Successful handshake" in ln:
                ready.set()
            if "compiled on" in ln:   # яка прошивка відповідає
                print(ln.split("]: ", 1)[-1], flush=True)
            if "[sd]" in ln or "[sd:" in ln:
                lines.append(ln)
                if "кінець виводу" in ln:
                    done.set()
        ready.set()
        done.set()

    threading.Thread(target=reader, daemon=True).start()
    if not ready.wait(30) or log.poll() is not None:
        log.terminate()
        sys.exit("журнал панелі не підключився (%s)" % ip)
    url = ha_url()
    req = json.dumps({"type": "call_service", "domain": "esphome", "service": "ha_panel_ui_cmd",
                      "service_data": {"cmd": cmd}}, ensure_ascii=False)
    r = subprocess.run(["/usr/bin/python3", os.path.join(HA_TOOLS, "ha_ws.py"), req], capture_output=True, text=True,
                       env=dict(os.environ, HA_URL=url))
    if '"success": true' not in r.stdout:
        log.terminate()
        sys.exit("HA (%s) не прийняв команду: %s" % (url, (r.stdout + r.stderr)[-300:]))
    print("«%s» через %s" % (cmd, url), flush=True)
    done.wait(90)
    log.terminate()
    started = False
    for ln in lines:
        if "чорна скринька:" in ln:
            started = True
        if started:
            print(ln.split("]: ", 1)[-1] if "]: " in ln else ln)
    if not any("кінець виводу" in ln for ln in lines):
        print("(кінця виводу не дочекався — показано, що дійшло)")


if __name__ == "__main__":
    main()
