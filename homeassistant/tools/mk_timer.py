#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Таймер панелі (timer.taimer_paneli, 07.11, Т25): автомат «таймер закінчився» — голосом на панель (Поліна), повідомлення
в Telegram за налаштуванням сповіщень. Лишок на екрані панелі й дзвінок на нулі — у самій панелі (ha-panel.yaml, draw_timer).
  mk_timer.py        — створити/оновити автомат у HA"""
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import token, UA
from voices import speak

L = os.environ.get("HA_URL", "http://homeassistant.local:8123")   # поза домом — HA_URL=https://ha.example.com (13.11)
AUTO = {
    "alias": "Таймер панелі: час вийшов",
    "description": "Голосом на панель, коли таймер (голосова команда «таймер на N хвилин») закінчився; дзвінок і вікно — сама панель.",
    "mode": "single",
    "triggers": [{"trigger": "event", "event_type": "timer.finished", "event_data": {"entity_id": "timer.taimer_paneli"}}],
    # Т81 (10.11): «Озвучувати: таймер» — вимкнено: лише дзвінок і вікно самої панелі, без фрази (головний «Озвучувати»
    # таймер не вимикає — його ставите ви самі)
    "conditions": [{"condition": "template", "value_template": "{{ states('input_boolean.notify_say_timer') != 'off' }}"}],
    "actions": [
        {"delay": {"milliseconds": 900}},   # спершу дзвінок панелі
        speak("Час вийшов — таймер закінчився.", {"continue_on_error": True}),   # 08.11: обраним голосом (tools/voices.py)
    ],
}


def main():
    req = urllib.request.Request(L + "/api/config/automation/config/panel_timer_done", data=json.dumps(AUTO, ensure_ascii=False).encode(),
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    print("автомат:", urllib.request.urlopen(req, timeout=60).read().decode()[:80])


if __name__ == "__main__":
    main()
