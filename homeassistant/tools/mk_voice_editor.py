#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Редагування голосових команд у HA (10.11, власник: «интерактивное меню настроек для редактирования существующих
команд и их действий и добавления новых»). Сторінка «Панель» → «Голосові команди» (build_dashboard.py): перелік команд із
переходом у редактор HA (фрази, дії, відповідь), «Нова команда», «Зразок» і «Застосувати фрази».
Тут: скрипт script.voice_retrain (перевчити Speech-to-Phrase після зміни фраз) і команда-зразок voice_user_zrazok.
Каталог (mk_voice.py) правок власника не затирає, а voice_user_* не чіпає ніколи.
  /usr/bin/python3 tools/mk_voice_editor.py"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest

RETRAIN = {
    "alias": "Голос: перевчити розпізнавання фраз", "icon": "mdi:school", "mode": "single",
    "description": "Після зміни або додавання фраз голосових команд: Speech-to-Phrase вчить їх заново (~1–4 хв; на цей час "
                   "розпізнає лише онлайн-розпізнавання). tools/mk_voice_editor.py",
    "sequence": [
        {"action": "persistent_notification.create",
         "data": {"notification_id": "voice_retrain", "title": "Голосові команди",
                  "message": "Розпізнавання фраз перевчається (~1–4 хв). Нові й змінені фрази запрацюють після цього."}},
        {"action": "hassio.addon_restart", "data": {"addon": "core_speech-to-phrase"}, "continue_on_error": True},
    ],
}

SAMPLE = {
    "alias": "Голос: зразок своєї команди",
    "description": "Зразок для своїх команд: ⋮ → «Дублювати», змінити фрази (тригер «Речення»), дії та відповідь, зберегти; "
                   "потім на сторінці «Панель» → «Голосові команди» — «Застосувати фрази».",
    "mode": "single",
    "triggers": [{"trigger": "conversation", "command": ["образец команды", "зразок команди"]}],
    "conditions": [],
    "actions": [
        {"action": "persistent_notification.create",
         "data": {"notification_id": "voice_user_zrazok", "title": "Зразок команди", "message": "Спрацювала команда-зразок."}},
        {"set_conversation_response": "Це зразок своєї команди. Продублюйте його в редакторі й змініть фрази, дії та відповідь."},
    ],
}

if __name__ == "__main__":
    print("script.voice_retrain:", rest("POST", "/api/config/script/config/voice_retrain", RETRAIN))
    print("voice_user_zrazok:", rest("POST", "/api/config/automation/config/voice_user_zrazok", SAMPLE))
