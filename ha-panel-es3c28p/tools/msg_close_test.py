#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Т167 (17.11.2026, власник: «при голосовом оповещении открывается окно с текстои оповещения. Нужно, чтобы при закрытии
этого окна во время оповещения, голос замолкал»): перевірка на самій панелі.

Як сповіщення HA (script.notify_send), але без Telegram і без запису в HA: вікно (esphome.ha_panel_show_message) + голос
(media_player.play_media з announce; голос — вибраний у HA, той самий шаблон, що в notify_send). Посеред мовлення —
дотик до «OK» (консоль панелі «tap 259 163»: кнопка Rect(224, 146, 70, 34), pui_draw.cpp hit()).
Має бути: плеєр замовкає за ~1 с, у журналі панелі «вікно повідомлення закрито під час оголошення — замовкаю»,
лічильник збоїв оголошень не росте (HA не просять повторити), вікна на екрані немає (знімки до й після).

  /usr/bin/python3 tools/msg_close_test.py [--no-tap]   (--no-tap — контроль: без дотику оголошення звучить до кінця)

Файли — у captures/ (журнал панелі, знімки екрана). Не вмикати 22:00–07:00 (звук у квартирі)."""
import datetime, json, os, subprocess, sys, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from ha_ws import rest, HA_URL, token
from stop_level_test import start_log

MP = "media_player.panel_ha_speaker"
FAILS = "sensor.panel_ha_zboi_ogoloshen_z_zapusku"
OK_TAP = "tap 259 163"
SAY = ("Перевірка закриття вікна. Зараз я говоритиму довго, а вікно закриють посеред фрази, і тоді я маю одразу "
       "замовкнути. Якщо ви чуєте це речення до кінця, перевірка не пройшла: один, два, три, чотири, п'ять, шість, сім.")
# той самий вибір голосу, що в script.notify_send (input_select.notify_voice, запасні рушії)
TTS = ("{% set m = {\"Поліна (Edge)\": [\"tts.edge_robust\", \"uk-UA\", \"uk-UA-PolinaNeural\"], \"Остап (Edge)\": "
       "[\"tts.edge_robust\", \"uk-UA\", \"uk-UA-OstapNeural\"], \"Google (жіночий)\": [\"tts.google_en_com\", \"uk\", \"\"]} %}"
       "{% set e = m.get(states('input_select.notify_voice'), m['Поліна (Edge)']) %}"
       "{% if e[0] != 'tts.piper' and is_state('input_boolean.notify_voice_offline', 'on') and not is_state('binary_sensor.internet_available', 'on') %}"
       "{% set e = [\"tts.piper\", \"uk_UA\", \"uk_UA-ukrainian_tts-medium\", \"lada\"] %}{% endif %}"
       "{% if e[0] == 'tts.edge_robust' and (states.tts.edge_robust is none or states.tts.edge_robust.state == 'unavailable') %}"
       "{% set e = ['tts.edge_tts_service_edge_tts'] + e[1:] %}{% endif %}"
       "media-source://tts/{{ e[0] }}?message={{ say | urlencode }}&language={{ e[1] }}{{ ('&voice=' ~ e[2]) if e[2] else '' }}"
       "{{ ('&speaker=' ~ e[3]) if e | count > 3 else '' }}")
SPEAK = ("playing", "announcing", "buffering")

ts = lambda: datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
st = lambda e: rest("GET", "/api/states/" + e)["state"]


def tpl(t):
    req = urllib.request.Request(HA_URL + "/api/template", data=json.dumps({"template": t}).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json",
                                          "User-Agent": "Mozilla/5.0 (Macintosh) ha-tools/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode().strip()


def shot(base, name):
    path = "%s-%s.png" % (base, name)
    subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "tools/net_shot.py"), path], capture_output=True, timeout=60)
    print(ts(), "знімок", name + ":", path if os.path.exists(path) else "НЕ отримано")


def main():
    tap = "--no-tap" not in sys.argv
    h = datetime.datetime.now().hour
    if h >= 22 or h < 7:
        sys.exit("22:00–07:00 — звукових перевірок не роблю")
    os.makedirs(os.path.join(ROOT, "captures"), exist_ok=True)
    base = os.path.join(ROOT, "captures", "msgclose-" + datetime.datetime.now().strftime("%m%d-%H%M%S"))
    p = start_log(base + ".log", 80)
    print(ts(), "журнал панелі:", "під'єднано" if p else "НЕ під'єднався")
    if st(MP) in SPEAK:
        sys.exit("панель зараз говорить — перевірку не починаю")
    f0 = st(FAILS)
    url = tpl("{% set say = " + json.dumps(SAY, ensure_ascii=False) + " %}" + TTS)
    print(ts(), "голос:", url.split("?")[0].rsplit("/", 1)[-1], "|", url.split("&voice=")[-1] if "&voice=" in url else "")
    rest("POST", "/api/services/esphome/ha_panel_show_message",
         {"title": "Перевірка Т167", "message": "Закрийте це вікно кнопкою OK — голос має одразу замовкнути."})
    rest("POST", "/api/services/media_player/play_media",
         {"entity_id": MP, "media_content_type": "music", "announce": True, "media_content_id": url})
    t_req = time.time()
    while time.time() - t_req < 20 and st(MP) not in SPEAK:
        time.sleep(0.15)
    t_play = time.time()
    if st(MP) not in SPEAK:
        print(ts(), "голос так і не почався за 20 с — перевірку не зроблено")
    else:
        print(ts(), "голос почався через %.1f с після запиту" % (t_play - t_req))
        time.sleep(2.5)
        shot(base, "1-govoryt")
        if tap:
            t_tap = time.time()
            print(ts(), "дотик до OK (%s), плеєр: %s" % (OK_TAP, st(MP)))
            rest("POST", "/api/services/esphome/ha_panel_ui_cmd", {"cmd": OK_TAP})
            while time.time() - t_tap < 25 and st(MP) in SPEAK:
                time.sleep(0.1)
            print(ts(), "після дотику плеєр — «%s» через %.2f с (за станом у HA; говорив до того %.1f с)"
                  % (st(MP), time.time() - t_tap, t_tap - t_play))
        else:
            while time.time() - t_play < 45 and st(MP) in SPEAK:
                time.sleep(0.2)
            print(ts(), "без дотику голос звучав %.1f с" % (time.time() - t_play))
        time.sleep(1.5)
        shot(base, "2-pislia")
    time.sleep(5)   # ann_idle_check вирішує «чи це збій» через 1,5 с після тиші — із запасом
    print(ts(), "збоїв оголошень з запуску: %s → %s" % (f0, st(FAILS)))
    if p:
        p.terminate()
    os.system("grep -a -e 'вікно повідомлення' -e 'плеєр:' -e 'повтор' -e 'Збій' -e 'збій' -e 'без звуку' -e 'радіо:' "
              "'%s.log' | cut -c1-200 | tail -20" % base)


if __name__ == "__main__":
    main()
