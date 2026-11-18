#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка сну при розряді на живій панелі (Т137, 15.11.2026): панель засинає «по-справжньому» (як при 2 %), але в
перевірочному режимі — 4 пробудження по 20 с, на 2-му малює значок розряду (ніби торкнулись), потім прокидається сама.
Події в HA (і в Telegram) немає. Панелі в мережі не буде ~1,5–2 хв — попередити власника.

Що міряє: щосекунди ping панелі (чи не вмикався Wi-Fi між пробудженнями — має бути тиша весь час), коли панель
повернулась до HA, і звіт самої панелі «Акумулятор панелі: сон» (скільки разів прокидалась, значок, виміри напруги).

  /usr/bin/python3 tools/lowbat_live_test.py [адреса панелі]      (HA — ~/Documents/homeassistant/tools/ha_ws.py)
"""
import os, subprocess, sys, time, datetime
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
from ha_ws import rest

# 15.11: «--poweroff» — перевірити «Вимкнути панель» (консоль «poweroff test»: сон до дотику, але ще й таймер 20 с)
CMD = "poweroff test" if "--poweroff" in sys.argv else "lowbat test"
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
IP = ARGS[0] if ARGS else rest("GET", "/api/states/sensor.panel_ha_ip_address")["state"]
REPORT = "sensor.panel_ha_akumuliator_paneli_son"


def state(e):
    try:
        return rest("GET", "/api/states/" + e)
    except Exception:
        return None


def ping(ip):
    return subprocess.run(["ping", "-c", "1", "-t", "1", ip], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def main():
    up0 = state("sensor.panel_ha_uptime")
    print("панель %s, працює %s с; звіт до перевірки: %s" % (IP, up0["state"] if up0 else "?", (state(REPORT) or {}).get("state")))
    t0 = time.time()
    print(datetime.datetime.now().strftime("%H:%M:%S"), "команда «%s»" % CMD)
    rest("POST", "/api/services/esphome/ha_panel_ui_cmd", {"cmd": CMD})
    log, last, gone_at, back_at = [], None, None, None
    while time.time() - t0 < 240:
        ok = ping(IP)
        t = time.time() - t0
        if ok != last:
            log.append((round(t, 1), "у мережі" if ok else "немає"))
            last = ok
            if not ok and gone_at is None:
                gone_at = t
            if ok and gone_at is not None:
                back_at = t
                break
        time.sleep(0.5 if ok else 0.2)
    print("ping:", "; ".join("%.1f с — %s" % x for x in log))
    if back_at is None:
        print("✗ за 4 хв панель не повернулась у мережу — фізично: кнопка скидання або USB")
        return 1
    print("тиша в мережі %.0f с (з %.0f до %.0f с від команди)" % (back_at - gone_at, gone_at, back_at))
    # чекати, поки панель знову на зв'язку з HA: свіжий запуск — час роботи менший за 150 с (перевірку запускати, коли
    # панель працює вже кілька хвилин)
    while time.time() - t0 < 360:
        u = state("sensor.panel_ha_uptime")
        try:
            if u and float(u["state"]) < 150:
                break
        except (ValueError, TypeError):
            pass
        time.sleep(3)
    # звіт приходить у HA, коли панель знову під'єдналась (18:45: прочитав за 10 с до того — ще старий): чекати свіжого
    t_cmd = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=time.time() - t0)
    r = None
    for _ in range(40):
        r = state(REPORT)
        if r and r["state"] not in ("unavailable", "unknown") and datetime.datetime.fromisoformat(r["last_changed"]) > t_cmd:
            break   # 21:31: без перевірки стану брав «unavailable» — панель щойно під'єдналась, звіт ще не прийшов
        time.sleep(3)
    print(datetime.datetime.now().strftime("%H:%M:%S"), "звіт панелі:", r["state"] if r else "немає")
    return 0


if __name__ == "__main__":
    sys.exit(main())
