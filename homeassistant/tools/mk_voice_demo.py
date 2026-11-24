#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""«Послухати голос» (07.11, власник: «нет функции проверки звука и выбранного голоса»): скрипт HA script.panel_voice_demo
каже на динамік панелі пробну фразу ТИМ голосом, який обрано для помічника панелі (select.panel_ha_assistant → конвеєр →
голос). Викликають: кнопка «Послухати голос» у меню панелі (homeassistant.action) і картка на панелі «Панель» у HA.
  mk_voice_demo.py   — створити/оновити скрипт у HA"""
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import token, UA
from voices import EDGE   # 13.11 (Т115): рушій голосів Edge — один на все (tools/voices.py)

L = os.environ.get("HA_URL", "http://homeassistant.local:8123")   # поза домом — HA_URL=https://ha.example.com (13.11)
# назва конвеєра (як у select.panel_ha_assistant) → [рушій, мова, голос, ім'я для фрази]
VOICES = {
    "Поліна (Edge, укр., найкраща якість)": [EDGE, "uk-UA", "uk-UA-PolinaNeural", "Поліна"],
    "Остап (Edge, укр.)": [EDGE, "uk-UA", "uk-UA-OstapNeural", "Остап"],
    "Тетяна (Piper, укр., без інтернету)": ["tts.piper", "uk_UA", "uk_UA-tetiana-high", "Тетяна"],
    "Микита (Piper, укр., без інтернету)": ["tts.piper", "uk_UA", "uk_UA-mykyta-high", "Микита"],
    "Олекса (Piper, укр., без інтернету)": ["tts.piper", "uk_UA", "uk_UA-oleksa-high", "Олекса"],
    "Лада (Piper, укр., швидка, без інтернету)": ["tts.piper", "uk_UA", "uk_UA-ukrainian_tts-medium", "Лада"],
}
DEFAULT = "Поліна (Edge, укр., найкраща якість)"   # «preferred» = обраний у HA конвеєр (зараз Поліна)
PICK = ("{% set m = " + json.dumps(VOICES, ensure_ascii=False) + " %}{% set s = states('select.panel_ha_assistant') %}"
        "{% set v = m[s] if s in m else m['" + DEFAULT + "'] %}")
from voices import PICK as VPICK, speak   # 08.11: один голос для всього — input_select.notify_voice
SCRIPT = {
    "alias": "Панель: послухати голос помічника",
    "description": "Пробна фраза на динамік панелі обраним голосом («Голос (сповіщення й помічник)», tools/voices.py).",
    "mode": "single",
    "icon": "mdi:account-voice",
    # фраза незмінна для кожного голосу: HA бере її з кешу
    "sequence": [speak(VPICK + "Це голос — {{ v[3] }}. Так я відповідатиму на ваші команди й казатиму сповіщення.")],
}


def main():
    req = urllib.request.Request(L + "/api/config/script/config/panel_voice_demo", data=json.dumps(SCRIPT, ensure_ascii=False).encode(),
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    print("скрипт:", urllib.request.urlopen(req, timeout=60).read().decode()[:80])


if __name__ == "__main__":
    main()
