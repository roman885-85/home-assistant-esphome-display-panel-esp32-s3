#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перезапуск HA для нового коду custom_components — безпечно (комп'ютер удома; поза домом — scratch-варіант ha_restart_remote).

  tools/ha_restart_safe.py [--any-alarm]

Не перезапускає, якщо триває тривога (або вона змінилась менш як 90 с тому — щойно оголошено/відбій: панель іще говорить),
якщо панель розмовляє чи грає (помічник або динамік не «idle» щонайменше 60 с). Після запуску перевіряє зовнішній доступ
і, якщо тунель не піднявся (пам'ять: cloudflared гине при перезапуску ядра), зупиняє й запускає доповнення cloudflared.
До 13.11 лежав у тимчасовій теці сеансу — система її почистила посеред роботи; тепер тут."""
import os, sys, time, urllib.request, urllib.error
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest, HA
from datetime import datetime, timezone

EXT = os.environ.get("HA_EXTERNAL_URL", "").rstrip("/")   # зовнішня адреса HA; порожньо — взяти з налаштувань panel_tunnel нижче
ALARM = os.environ.get("HA_ALARM_ENTITY", "binary_sensor.m_dnipro_ta_dniprovska_teritorialna_gromada_air")
SAT = "assist_satellite.panel_ha_assist_satellite"
SPK = "media_player.panel_ha_speaker"
CLOUDFLARED = "9074a9fa_cloudflared"


def external_url():
    if EXT:
        return EXT
    try:   # адресу показує сама панель (текстова сутність зовнішньої адреси HA)
        v = rest("GET", "/api/states/text.panel_ha_viddalene_zovnishnia_adresa_ha")["state"].strip().strip("/")
        if v in ("unavailable", "unknown"):   # панель не на зв'язку — адреси не знаємо (задати HA_EXTERNAL_URL); 14.11
            return ""
        return ("https://" + v) if v and "://" not in v else v
    except Exception:  # noqa: BLE001
        return ""


def ext_code(url):
    if not url:
        return "адреси немає"
    try:
        return urllib.request.urlopen(urllib.request.Request(url + "/manifest.json", headers={"User-Agent": "curl/8"}), timeout=15).status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:  # noqa: BLE001
        return str(e)[:60]


def main():
    now = datetime.now(timezone.utc)
    a, s, m = rest("GET", "/api/states/" + ALARM), rest("GET", "/api/states/" + SAT), rest("GET", "/api/states/" + SPK)
    age = lambda x: (now - datetime.fromisoformat(x["last_changed"])).total_seconds()
    print("тривога", a["state"], "%.0f с" % age(a), "| помічник", s["state"], "%.0f с" % age(s), "| динамік", m["state"], "%.0f с" % age(m))
    # 14.11: панель не на зв'язку («unavailable») — перебивати нема кого; раніше це читалось як «панель зайнята» й перезапуск
    # не робився зовсім
    busy = lambda x: x["state"] not in ("idle", "unavailable", "unknown") or age(x) < 60
    if ("--any-alarm" not in sys.argv and (a["state"] != "off" or age(a) < 90)) or busy(s) or busy(m):
        sys.exit("не зараз")
    url = external_url()
    t0 = time.time()
    try:
        rest("POST", "/api/services/homeassistant/restart", {})
    except Exception as e:  # noqa: BLE001 — з'єднання рветься самим перезапуском
        print("restart:", e)
    time.sleep(20)
    while time.time() - t0 < 400:
        try:
            if rest("GET", "/api/config", timeout=10).get("state") == "RUNNING":
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(5)
    print("HA працює через %.0f с" % (time.time() - t0))
    time.sleep(15)
    code = ext_code(url)
    print("ззовні:", code)
    if url and code != 200:
        ha = HA()
        for step in ("stop", "start"):
            for i in range(6):
                r = ha.call({"type": "supervisor/api", "endpoint": "/addons/%s/%s" % (CLOUDFLARED, step), "method": "post", "timeout": None})
                print(step, r.get("success"), (r.get("error") or {}).get("message", "")[:60])
                if r.get("success") or step == "stop":
                    break
                time.sleep(8)
            time.sleep(8)
        time.sleep(12)
        print("ззовні після перезапуску cloudflared:", ext_code(url))


if __name__ == "__main__":
    main()
