#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка радіо на панелі без людини (Т105): дії по черзі й спостереження за станами.

  [HA_URL=…] tools/radio_test.py КРОК [КРОК…]

Кроки (виконуються зліва направо):
  play[:Назва]     — script.radio_play (без назви — обрана станція); next / prev — наступна / попередня
  via:Назва        — та сама станція через перекодування HA
  fmt:Назва:Гц:к   — через перекодування HA в заданому форматі (наприклад fmt:Radio ROKS:24000:1) — заміри навантаження
  stop             — script.radio_stop
  sw:on / sw:off   — вимикач панелі switch.panel_ha_radio
  vol:N            — гучність радіо, %
  say:Текст        — сповіщення голосом на панель (як справжнє: tts → media_player.play_media announce) — радіо має замовкнути й повернутись
  media:АДРЕСА     — media_player.play_media БЕЗ позначки оголошення (як медіабраузер HA): має ввімкнутись режим радіо
  hush             — esphome.ha_panel_stop_speaking («тишина»)
  mstop            — media_player.media_stop (кнопка «стоп» на картці плеєра в HA)
  inject:N[:дБ]    — підмішати в мікрофон запис N (9 «Alexa.», 10 «Alexa!», 11 «Вимкни радіо.», 12 «Следующая станция.») рівнем дБ (типово −25)
  cap:N            — знімок луни на N секунд (потім забрати: nc панель 8099)
  wait:N           — дивитись N секунд (друкує зміни станів)
Стан, що друкується: радіо, плеєр, помічник, останній потік динаміка, останнє віднімання луни, пам'ять."""
import json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest, HA_URL, UA, token
from voices import EDGE

WATCH = [("радіо", "sensor.panel_ha_radio"), ("вимикач", "switch.panel_ha_radio"), ("плеєр", "media_player.panel_ha_speaker"),
         ("помічник", "assist_satellite.panel_ha_assist_satellite"), ("потік", "sensor.panel_ha_zvuk_ostannii_potik"),
         ("луна", "sensor.panel_ha_vidlunnia_ostannie_movlennia"), ("стоп-слово", "sensor.panel_ha_stop_pochuto_z_zapusku"),
         ("збій", "sensor.panel_ha_zbii_ogoloshennia"), ("станція HA", "input_select.radio_station")]
T0 = time.time()
last = {}


def stamp():
    return "%s +%5.1f" % (time.strftime("%H:%M:%S"), time.time() - T0)


def poll(first=False):
    try:
        st = {s["entity_id"]: s for s in rest("GET", "/api/states", timeout=20)}
    except Exception as err:  # noqa: BLE001
        print(stamp(), "HA не відповів:", str(err)[:60], flush=True)
        return
    for name, e in WATCH:
        v = st.get(e, {}).get("state")
        if last.get(e) != v:
            if not first or name in ("радіо", "плеєр", "станція HA"):
                print("%s  %-10s %s" % (stamp(), name, v), flush=True)
            last[e] = v
    m = st.get("sensor.panel_ha_vnutrishnia_pam_iat_vilno", {}).get("state")
    try:
        last["mem"] = float(m)
    except (TypeError, ValueError):
        pass


def svc(domain, service, data=None, ret=False):
    try:
        return rest("POST", "/api/services/%s/%s%s" % (domain, service, "?return_response" if ret else ""), data or {}, timeout=40)
    except Exception as err:  # noqa: BLE001
        print(stamp(), "  %s.%s ПОМИЛКА: %s" % (domain, service, str(err)[:120]), flush=True)
        return None


def say(text):
    body = {"engine_id": EDGE, "message": text, "language": "uk-UA", "options": {"voice": "uk-UA-PolinaNeural"}, "cache": False}
    req = urllib.request.Request(HA_URL + "/api/tts_get_url", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    r = json.loads(urllib.request.urlopen(req, timeout=60).read())
    # тривалість цієї самої озвучки (той самий файл HA віддасть і панелі) — щоб звірити, чи панель зіграла її всю
    try:
        import subprocess, tempfile
        data = urllib.request.urlopen(urllib.request.Request(r["url"], headers={"User-Agent": UA}), timeout=60).read()
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            f.write(data)
        d = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", f.name], capture_output=True, text=True).stdout.strip()
        os.unlink(f.name)
        print(stamp(), "  озвучка: %s с звуку (%d Б)" % (d, len(data)), flush=True)
    except Exception as err:  # noqa: BLE001
        print(stamp(), "  тривалість озвучки не виміряно:", str(err)[:80], flush=True)
    svc("media_player", "play_media", {"entity_id": "media_player.panel_ha_speaker", "media_content_id": r["url"],
                                       "media_content_type": "music", "announce": True})


def step(s):
    k, _, a = s.partition(":")
    print("%s  ── %s" % (stamp(), s), flush=True)
    if k == "play":
        r = svc("script", "radio_play", {"station": a} if a else {}, ret=True)
        print(stamp(), "  відповідь:", json.dumps((r or {}).get("service_response"), ensure_ascii=False), flush=True)
    elif k in ("next", "prev"):
        r = svc("script", "radio_play", {"step": 1 if k == "next" else -1}, ret=True)
        print(stamp(), "  відповідь:", json.dumps((r or {}).get("service_response"), ensure_ascii=False), flush=True)
    elif k == "via":
        r = svc("script", "radio_play", {"station": a, "via": "ha"}, ret=True)
        print(stamp(), "  відповідь:", json.dumps((r or {}).get("service_response"), ensure_ascii=False), flush=True)
    elif k == "fmt":   # fmt:Назва:частота:канали — станція через перекодування HA в заданому форматі (заміри навантаження панелі)
        name, rate, ch = a.rsplit(":", 2)
        import mk_radio
        url = next(x["url"] for x in mk_radio.load() if x["name"] == name)
        r = svc("online_assistant", "radio_url", {"url": url, "rate": int(rate), "channels": int(ch)}, ret=True)
        u = ((r or {}).get("service_response") or {}).get("url")
        print(stamp(), "  адреса перекодування:", "є" if u else "НЕМАЄ", flush=True)
        if u:
            svc("esphome", "ha_panel_radio_play", {"url": u, "name": "%s (%s Гц, %s к.)" % (name, rate, ch), "via_ha": True})
    elif k == "stop":
        svc("script", "radio_stop")
    elif k == "sw":
        svc("switch", "turn_on" if a == "on" else "turn_off", {"entity_id": "switch.panel_ha_radio"})
    elif k == "vol":
        svc("number", "set_value", {"entity_id": "number.panel_ha_guchnist_radio", "value": int(a)})
    elif k == "say":
        say(a)
    elif k == "media":   # media:АДРЕСА — «відтворити» без позначки оголошення (так робить медіабраузер HA)
        svc("media_player", "play_media", {"entity_id": "media_player.panel_ha_speaker", "media_content_id": a, "media_content_type": "music"})
    elif k == "hush":
        svc("esphome", "ha_panel_stop_speaking")
    elif k == "mstop":
        svc("media_player", "media_stop", {"entity_id": "media_player.panel_ha_speaker"})
    elif k == "inject":
        n, _, db = a.partition(":")
        svc("esphome", "ha_panel_mic_inject", {"clip": int(n), "level_db": float(db or -25)})
    elif k == "cap":
        svc("esphome", "ha_panel_aec_capture", {"seconds": int(a)})
    elif k == "wait":
        end = time.time() + float(a)
        while time.time() < end:
            poll()
            time.sleep(1.0)
        return
    else:
        sys.exit("невідомий крок: " + s)
    poll()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    poll(first=True)
    for s in sys.argv[1:]:
        step(s)
    print("%s  кінець; вільної внутрішньої пам'яті %.0f КБ" % (stamp(), last.get("mem", 0)), flush=True)
