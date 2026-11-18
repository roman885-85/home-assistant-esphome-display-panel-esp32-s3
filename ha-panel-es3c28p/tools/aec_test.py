#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка віднімання луни й «стоп» без людини (10.11) — через HA, без USB.
  aec_test.py erle                    — оголошення ~9 с: на скільки дБ панель притишила в мікрофоні власний голос
  aec_test.py stop РІВЕНЬ [ЗАПИС]     — оголошення, через 2,5 с у мікрофон «Стоп» (запис 0 Остап, 1 Дмитро) рівнем
                                        РІВЕНЬ дБ повної шкали; чи замовкла панель і за скільки
  … noaec                             — для порівняння на час перевірки вимкнути віднімання луни (потім увімкнути назад)
Що дивимось: стан media_player.panel_ha_speaker (кожні 0,2 с), датчики «Відлуння: …» і «Стоп почуто з запуску».
Гучність і вимикачі панелі не змінює (вимкнути віднімання для порівняння — вимикачем «Чути мене, коли панель говорить»)."""
import json, os, sys, time, urllib.request

sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
import ha_ws  # noqa: E402

MP = "media_player.panel_ha_speaker"
MSG = ("Перевірка: панель говорить, а мікрофон слухає кімнату. Сьогодні вівторок, десяте листопада. "
       "Заряд батареї дев'яносто відсотків, світло є. Кінець перевірки.")


def svc(domain, service, data):
    req = urllib.request.Request(ha_ws.HA_URL + "/api/services/%s/%s" % (domain, service), data=json.dumps(data).encode(),
                                 method="POST", headers={"Authorization": "Bearer " + ha_ws.token(),
                                                         "Content-Type": "application/json", "User-Agent": ha_ws.UA})
    return urllib.request.urlopen(req, timeout=60).read()


def states():
    req = urllib.request.Request(ha_ws.HA_URL + "/api/states", headers={"Authorization": "Bearer " + ha_ws.token(),
                                                                       "User-Agent": ha_ws.UA})
    return {s["entity_id"]: s for s in json.loads(urllib.request.urlopen(req, timeout=30).read())}


def by_name(st, name):
    for e, s in st.items():
        if e.startswith(("sensor.panel_ha", "switch.panel_ha")) and s["attributes"].get("friendly_name", "").endswith(name):
            return e, s["state"]
    return None, None


def main():
    noaec = "noaec" in sys.argv
    args = [a for a in sys.argv[1:] if a != "noaec"]
    mode = args[0] if len(args) > 0 else "erle"
    level = float(args[1]) if len(args) > 1 else -30.0
    clip = int(args[2]) if len(args) > 2 else 0
    st = states()
    sw, _ = by_name(st, "Чути мене, коли панель говорить")
    if noaec:
        svc("switch", "turn_off", {"entity_id": sw})
        time.sleep(1)
        st = states()
    try:
        run(mode, level, clip, st)
    finally:
        if noaec:
            svc("switch", "turn_on", {"entity_id": sw})
            print("віднімання луни знову увімкнено:", states()[sw]["state"])


def run(mode, level, clip, st):
    _, cnt0 = by_name(st, "почуто з запуску")
    _, aec_sw = by_name(st, "Чути мене, коли панель говорить")
    print("до: стоп почуто %s, віднімання луни %s, плеєр %s" % (cnt0, aec_sw, st[MP]["state"]))
    svc("tts", "speak", {"entity_id": "tts.edge_tts_service_edge_tts", "media_player_entity_id": MP, "message": MSG,
                         "language": "uk-UA", "options": {"voice": "uk-UA-PolinaNeural"}})
    t0 = time.time()
    t_play = t_idle = t_inj = None
    while time.time() - t0 < 40:
        s = states()[MP]["state"]
        now = time.time()
        speaking = s not in ("idle", "off", "unavailable", "unknown", "paused", "standby", "on")
        if t_play is None and speaking:
            t_play = now
            print("%.1f с: панель говорить" % (now - t0))
        if t_play and mode == "stop" and t_inj is None and now - t_play >= float(os.environ.get("INJ_DELAY", "2.5")):
            svc("esphome", "ha_panel_mic_inject", {"clip": clip, "level_db": level})
            t_inj = time.time()
            print("%.1f с: у мікрофон «стоп» (запис %d) рівнем %.0f дБ" % (t_inj - t0, clip, level))
        if t_play and not speaking:
            t_idle = now
            print("%.1f с: панель замовкла (%s)" % (now - t0, s))
            break
        time.sleep(0.2)
    time.sleep(3)   # підсумок відлуння — за 1 с «хвоста» і до 1 с опитування
    st = states()
    _, cnt1 = by_name(st, "почуто з запуску")
    _, cut = by_name(st, "Відлуння: придушено")
    _, last = by_name(st, "Відлуння: останнє мовлення")
    spoke = (t_idle - t_play) if (t_play and t_idle) else None
    print("говорила %s с; стоп почуто %s → %s; придушено %s дБ; %s" % ("%.1f" % spoke if spoke else "?", cnt0, cnt1, cut, last))
    if mode == "stop" and t_inj and t_idle:
        print("замовкла через %.1f с після «стоп»" % (t_idle - t_inj) if cnt1 != cnt0 else "«стоп» НЕ почуто — договорила")


if __name__ == "__main__":
    main()
