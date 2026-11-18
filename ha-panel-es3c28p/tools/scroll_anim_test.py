#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Т169 (17.11.2026, власник: «пролистывание текста всплывающего окна во время оповещения голосом — тормозит»): замір
прокрутки довгої таблиці у вікні повідомлення — по-старому і по-новому (консоль «scr 0» / «scr 1»), з голосом і без.

Як сповіщення HA (script.notify_send), але без Telegram: вікно (esphome.ha_panel_show_message, таблиця на 10 рядків —
не влазить, прокручується) + голос (media_player.play_media з announce, вибраний у HA голос). Панель раз на 6 с пише в
журнал «Т169 прокр: N кадр/M мс, кадр сер/макс, розрив до … мс» — розрив між кадрами і є «гальмує». Закриття — дотик до
«OK» (голос замовкає, Т167). Наприкінці — «scr 1» (по-новому, як типово).

  /usr/bin/python3 tools/scroll_anim_test.py

Журнал — у captures/. Не вмикати 22:00–07:00 (звук)."""
import datetime, json, os, sys, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from ha_ws import rest, HA_URL, token
from stop_level_test import start_log

MP = "media_player.panel_ha_speaker"
ROWS = ["Тривога\tповітряна, Київ", "Початок\tо 20:41", "Мережа\tнемає з 13:17", "Заряд\t87 %, до вечора вистачить",
        "Інвертор\tвіддає 449 Вт", "Кімната\t26 °C, вологість 53 %", "Пральна\tвимкнена", "Автомат\tнедоступний",
        "Погода\t6 °C, дощ", "Примітка\tце перевірочне повідомлення, відповідати не треба"]
MSG = "\n".join(ROWS)
SAY = ("Перевірка прокрутки вікна. Зараз я читаю довге повідомлення, а таблиця у вікні тим часом повільно прокручується. "
       "Тривога повітряна, мережі немає, заряд вісімдесят сім відсотків, інвертор віддає чотириста сорок дев'ять ват, "
       "у кімнаті двадцять шість градусів. Це перевірочне повідомлення, відповідати не треба.")
TTS = ("{% set m = {\"Поліна (Edge)\": [\"tts.edge_robust\", \"uk-UA\", \"uk-UA-PolinaNeural\"], \"Остап (Edge)\": "
       "[\"tts.edge_robust\", \"uk-UA\", \"uk-UA-OstapNeural\"], \"Google (жіночий)\": [\"tts.google_en_com\", \"uk\", \"\"]} %}"
       "{% set e = m.get(states('input_select.notify_voice'), m['Поліна (Edge)']) %}"
       "{% if e[0] == 'tts.edge_robust' and (states.tts.edge_robust is none or states.tts.edge_robust.state == 'unavailable') %}"
       "{% set e = ['tts.edge_tts_service_edge_tts'] + e[1:] %}{% endif %}"
       "media-source://tts/{{ e[0] }}?message={{ say | urlencode }}&language={{ e[1] }}{{ ('&voice=' ~ e[2]) if e[2] else '' }}")
cmd = lambda c: rest("POST", "/api/services/esphome/ha_panel_ui_cmd", {"cmd": c})
ts = lambda: datetime.datetime.now().strftime("%H:%M:%S")


def tpl(t):
    req = urllib.request.Request(HA_URL + "/api/template", data=json.dumps({"template": t}).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json",
                                          "User-Agent": "Mozilla/5.0 (Macintosh) ha-tools/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode().strip()


def run(voice, url, secs):
    rest("POST", "/api/services/esphome/ha_panel_show_message", {"title": "Перевірка прокрутки (Т169)", "message": MSG})
    if voice:
        rest("POST", "/api/services/media_player/play_media",
             {"entity_id": MP, "media_content_type": "music", "announce": True, "media_content_id": url})
    time.sleep(secs)
    cmd("tap 259 163")   # «OK»: вікно геть, голос замовкає (Т167)
    time.sleep(2.0)


def main():
    h = datetime.datetime.now().hour
    if h >= 22 or h < 7:
        sys.exit("22:00–07:00 — звукових перевірок не роблю")
    os.makedirs(os.path.join(ROOT, "captures"), exist_ok=True)
    log = os.path.join(ROOT, "captures", "scroll-" + datetime.datetime.now().strftime("%m%d-%H%M%S") + ".log")
    url = tpl("{% set say = " + json.dumps(SAY, ensure_ascii=False) + " %}" + TTS)
    p = start_log(log, 120)
    print(ts(), "журнал панелі:", "під'єднано" if p else "НЕ під'єднався")
    try:
        for mode in ("scr 0", "scr 1"):
            cmd(mode)
            time.sleep(1.0)
            print(ts(), mode, "— з голосом", flush=True)
            run(True, url, 15)
            print(ts(), mode, "— без голосу", flush=True)
            run(False, url, 8)
    finally:
        cmd("scr 1")
        time.sleep(1.5)
        if p:
            p.terminate()
    os.system("grep -a -e 'Т169' '%s' | sed -E 's/^\\[[0-9:.]+\\]\\[I\\]\\[pui:[0-9]+\\](\\[pui\\])?: //' | cut -c1-200" % log)


if __name__ == "__main__":
    main()
