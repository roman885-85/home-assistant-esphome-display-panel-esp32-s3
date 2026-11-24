#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перезапуск HA, коли комп'ютер ПОЗА ДОМОМ і HA видно лише через зовнішню адресу (тунель Cloudflare).

  HA_URL=https://ha.example.com tools/ha_restart_remote.py [--any-alarm]

Удома — tools/ha_restart_safe.py (той лагодить тунель сам, через локальну адресу). Звідси так не вийде: після перезапуску
ядра доповнення cloudflared часто лишається «запущеним», але тунель мертвий (502) — і доступу, щоб його полагодити, вже
немає. Тому ДО перезапуску в HA кладеться тимчасова автоматизація: через 150 с після запуску HA зупинити й запустити
cloudflared (двічі «запустити» — перший раз буває рано). Щойно HA відповів ззовні — тунель живий, і автоматизація
прибирається ДО того, як спрацює: 13.11 у трьох перезапусках із трьох тунель пережив перезапуск сам, а безумовне
«смикання» лише зайвий раз на 30 с рвало зв'язок панелі, що працює через канал. Якщо ж тунель помер — прибрати її
нікому, вона спрацює й підніме його. Друга страховка — сторож panel_tunnel (перевіряє зовнішню адресу кожні 5 хв).

Не перезапускає, якщо триває тривога (або вона змінилась менш як 90 с тому), якщо панель розмовляє чи грає.
До 13.11 такий сценарій лежав у тимчасовій теці сеансу — її почистило; тепер тут."""
import os, sys, time, urllib.request, urllib.error
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest, HA_URL, UA
from datetime import datetime, timezone

ALARM = os.environ.get("HA_ALARM_ENTITY", "binary_sensor.m_dnipro_ta_dniprovska_teritorialna_gromada_air")
SAT = "assist_satellite.panel_ha_assist_satellite"
SPK = "media_player.panel_ha_speaker"
CLOUDFLARED = "9074a9fa_cloudflared"
AID = "tmp_cloudflared_after_restart"
AUTO = {
    "alias": "Тимчасово: cloudflared після перезапуску HA",
    "description": "tools/ha_restart_remote.py — страховка зовнішнього доступу; прибирається після перезапуску. Якщо лишилась — можна видалити.",
    "mode": "single",
    "triggers": [{"trigger": "homeassistant", "event": "start"}],
    "conditions": [],
    "actions": [{"delay": "00:02:30"},
                {"action": "hassio.addon_stop", "data": {"addon": CLOUDFLARED}, "continue_on_error": True},
                {"delay": "00:00:08"},
                {"action": "hassio.addon_start", "data": {"addon": CLOUDFLARED}, "continue_on_error": True},
                {"delay": "00:00:25"},
                {"action": "hassio.addon_start", "data": {"addon": CLOUDFLARED}, "continue_on_error": True}],
}


def state_now():
    """'RUNNING' / інший стан / None (зв'язку немає)."""
    try:
        return rest("GET", "/api/config", timeout=12).get("state")
    except Exception:  # noqa: BLE001
        return None


def main():
    if "://192.168." in HA_URL or "://localhost" in HA_URL:
        sys.exit("це для зовнішньої адреси (HA_URL=https://…); удома — tools/ha_restart_safe.py")
    now = datetime.now(timezone.utc)
    a, s, m = rest("GET", "/api/states/" + ALARM), rest("GET", "/api/states/" + SAT), rest("GET", "/api/states/" + SPK)
    age = lambda x: (now - datetime.fromisoformat(x["last_changed"])).total_seconds()
    print("тривога", a["state"], "%.0f с" % age(a), "| помічник", s["state"], "%.0f с" % age(s), "| динамік", m["state"], "%.0f с" % age(m))
    busy = lambda x: x["state"] not in ("idle", "unavailable") or (x["state"] == "idle" and age(x) < 60)
    if ("--any-alarm" not in sys.argv and (a["state"] != "off" or age(a) < 90)) or busy(s) or busy(m):
        sys.exit("не зараз")
    chk = rest("POST", "/api/config/core/check_config", {})
    print("перевірка конфігурації:", chk.get("result"), (chk.get("errors") or "")[:200])
    if chk.get("result") != "valid":
        sys.exit("конфігурація з помилками — не перезапускаю")
    print("страховка тунелю:", rest("POST", "/api/config/automation/config/" + AID, AUTO))
    time.sleep(2)
    t0 = time.time()
    try:
        rest("POST", "/api/services/homeassistant/restart", {}, timeout=30)
    except Exception as e:  # noqa: BLE001 — з'єднання рветься самим перезапуском
        print("restart:", str(e)[:80])
    print("перезапуск надіслано о", datetime.now().strftime("%H:%M:%S"))
    time.sleep(25)

    def drop_guard():
        try:
            req = urllib.request.Request(HA_URL + "/api/config/automation/config/" + AID, method="DELETE",
                                         headers={"Authorization": "Bearer " + __import__("ha_ws").token(), "User-Agent": UA})
            urllib.request.urlopen(req, timeout=30).read()
            return True
        except Exception as e:  # noqa: BLE001
            print("страховку прибрати не вдалося (%s)" % str(e)[:80])
            return False

    up = None
    removed = False
    stable = 0
    while time.time() - t0 < 900:
        st = state_now()
        el = time.time() - t0
        if st == "RUNNING":
            if up is None:
                up = el
                print("HA відповів ззовні через %.0f с — тунель пережив перезапуск" % el)
            if not removed:
                removed = drop_guard()        # тунель живий: смикати cloudflared не треба
                if removed:
                    print("страховку прибрано до спрацювання (cloudflared не чіпали)")
            stable += 1
            if removed and stable >= 4:
                break
        else:
            if up is not None and st is None:
                print("%.0f с: зв'язок зник (мабуть, спрацювала страховка — cloudflared перезапускається)" % el)
            stable = 0
        time.sleep(8)
    el = time.time() - t0
    if not (removed and stable >= 4):
        sys.exit("через %.0f с зовнішній доступ не став сталим (останній стан: %s). Сторож panel_tunnel перевіряє кожні 5 хв; "
                 "автоматизація «%s» %s" % (el, state_now(), AUTO["alias"], "прибрана" if removed else "лишилась у HA — прибрати, коли зв'язок повернеться"))
    print("готово: HA працює, зовнішній доступ сталий; усього %.0f с" % el)


if __name__ == "__main__":
    main()
