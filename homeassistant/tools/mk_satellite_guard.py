#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Сторож завислого сеансу голосу панелі — остання лінія (12.11, Т101).

Власник 12.11: «голос продолжал слушать и из-за этого недоступен — исправь это чтобы больше такой ошибки не было».
18:54:29–19:00:40 сеанс панелі в HA «слухав» 6 хв без звуку: панель вважала себе вільною, а кожна нова спроба ламалась об
висячий сеанс («Помічник не запустився»). Причину прибрано в прошивці панелі (події старого сеансу не закривають новий;
панель сама просить HA закрити сеанс, якого не запускала) і в online_assistant (8 с без звуку — кінець). Цей автомат — на
випадок будь-якої ІНШОЇ причини, зокрема іншого розпізнавача в конвеєрі: сателіт панелі «слухає» понад 90 с або «думає» понад
120 с (панель сама обриває розмову без подій за 30 с, розпізнавач — за 45 с, тож це вже точно зависання) → перезавантажити
запис ESPHome панелі (обрив зв'язку скидає і сеанс HA, і помічника на панелі; ~5 с), запис у журнал і сповіщення в HA.
Запуск: /usr/bin/python3 tools/mk_satellite_guard.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest

SAT = "assist_satellite.panel_ha_assist_satellite"
WHAT = "{{ 'слухає' if trigger.id == 'listen' else 'думає' }}"
MSG = ("Сеанс голосу панелі завис: сателіт " + WHAT + " довше {{ '90' if trigger.id == 'listen' else '120' }} с "
       "({{ now().strftime('%d.%m %H:%M:%S') }}). Перепідключаю панель — за кілька секунд голос знову працює.")

AUTO = {
    "id": "panel_satellite_guard",
    "alias": "Голос: сторож завислого сеансу панелі",
    "description": "Сателіт панелі «слухає» понад 90 с або «думає» понад 120 с — перезавантажити запис ESPHome панелі "
                   "(скидає завислий сеанс), записати в журнал і сповістити. tools/mk_satellite_guard.py",
    "mode": "single",
    "triggers": [{"trigger": "state", "entity_id": SAT, "to": "listening", "for": {"seconds": 90}, "id": "listen"},
                 {"trigger": "state", "entity_id": SAT, "to": "processing", "for": {"seconds": 120}, "id": "proc"}],
    "conditions": [],
    "actions": [
        {"action": "system_log.write", "data": {"level": "warning", "logger": "panel.voice_guard", "message": MSG}, "continue_on_error": True},
        {"action": "logbook.log", "data": {"name": "Голос панелі", "entity_id": SAT, "message": "завислий сеанс (" + WHAT + ") — перепідключаю панель"},
         "continue_on_error": True},
        {"action": "homeassistant.reload_config_entry", "target": {"entity_id": SAT}, "continue_on_error": True},
        {"action": "persistent_notification.create", "data": {"notification_id": "panel_satellite_guard", "title": "Панель: сеанс голосу завис",
                                                             "message": MSG + " Якщо це повторюється — напишіть помічникові, він подивиться журнал."},
         "continue_on_error": True},
        {"delay": {"seconds": 30}},
    ],
}


def main():
    print("автомат panel_satellite_guard:", rest("POST", "/api/config/automation/config/panel_satellite_guard", AUTO))


if __name__ == "__main__":
    main()
