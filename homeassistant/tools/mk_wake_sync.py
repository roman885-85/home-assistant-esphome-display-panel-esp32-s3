#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Слово-пробудження → конвеєр: вибори HA тримаються за вибором «Слово» на самій панелі (08.11 22:15).

HA вирішує, який конвеєр запустити, порівнюючи сказане панеллю слово зі станом двох своїх виборів:
  select.panel_ha_wake_word   (слот 1 → конвеєр select.panel_ha_assistant   — «Okay Nabu», команди дому);
  select.panel_ha_wake_word_2 (слот 2 → конвеєр select.panel_ha_assistant_2 — «Hey Jarvis», «Розумний»).
Після перезапуску HA о 20:52 обидва стали «no_wake_word» і такими лишались (HA відновлює їх зі збереженого стану; якщо
на зупинці там було «недоступно», відновлювати нічого — esphome/select.py): «Hey Jarvis» ішов у конвеєр команд, а не до
«Розумного». Цей автомат ставить їх за вибором панелі select.panel_ha_wake_word_3 («Okay Nabu» / «Hey Jarvis» / «Обидва»):
коли вибір панелі змінився, коли вибори HA розійшлися з ним (≥ 10 с), після запуску HA (+60 с) і раз на 10 хв.
Зміна вибору HA вмикає на панелі саме ці моделі слова (set_configuration) — тож «обидва порожні» тут не ставиться ніколи.
Запуск: /usr/bin/python3 tools/mk_wake_sync.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest

W0, W1 = "select.panel_ha_wake_word", "select.panel_ha_wake_word_2"
# 10.11 (власник: «изменение стартовых слов для запуска ассистента»): на панелі два вибори — «Слово для команд» (слот 1,
# конвеєр команд) і «Слово для онлайн-помічника» (слот 2, «Розумний»); кожне — Okay Nabu / Hey Jarvis / Hey Mycroft / Alexa
# / немає. Колишній один вибір («Okay Nabu / Hey Jarvis / Обидва», select.panel_ha_wake_word_3) прибрано з прошивки.
WC, WO = "select.panel_ha_slovo_dlia_komand", "select.panel_ha_slovo_dlia_onlain_pomichnika"
W3 = WC   # для журналу нижче
WANT = ("{% set c = states('" + WC + "') %}{% set o = states('" + WO + "') %}"
        "{{ {'s0': (c if c not in ['немає', 'unavailable', 'unknown'] else 'no_wake_word'),"
        " 's1': (o if o not in ['немає', 'unavailable', 'unknown', c] else 'no_wake_word'),"
        " 'ok': c not in ['unavailable', 'unknown'] and o not in ['unavailable', 'unknown']} }}")


def fix(entity, key):
    return {"if": [{"condition": "template", "value_template":
                    "{{ want.ok and states('" + entity + "') not in ['unavailable', 'unknown'] and states('" + entity + "') != want." + key +
                    " and want." + key + " in (state_attr('" + entity + "', 'options') or []) }}"}],
            "then": [{"action": "select.select_option", "target": {"entity_id": entity}, "data": {"option": "{{ want." + key + " }}"},
                      "continue_on_error": True},
                     {"action": "logbook.log", "data": {"name": "Слово-пробудження", "entity_id": entity,
                      "message": "вибір HA «{{ states('" + entity + "') }}» → «{{ want." + key + " }}» (на панелі «{{ states('" + WC + "') }}» / «{{ states('" + WO + "') }}»)"},
                      "continue_on_error": True}]}


AUTO = {
    "id": "wake_word_sync",
    "alias": "Голос: слово-пробудження → помічник",
    "description": "Тримає вибори слова HA (select.panel_ha_wake_word і _2) за виборами панелі «Слово для команд» (слот 1 — конвеєр "
                   "команд) і «Слово для онлайн-помічника» (слот 2 — «Розумний»). tools/mk_wake_sync.py",
    "mode": "queued", "max": 4,
    "triggers": [{"trigger": "state", "entity_id": [WC, WO], "not_to": ["unavailable", "unknown"]},
                 {"trigger": "state", "entity_id": [W0, W1], "not_to": ["unavailable", "unknown"], "for": {"seconds": 10}},
                 {"trigger": "homeassistant", "event": "start"},
                 {"trigger": "time_pattern", "minutes": "/10"},
                 # 10.11 23:3x (власник: «многие значения в настроках дисплея в HA не сохраняются и не меняются (меняю настройку,
                 # через несколько секунд она возвращается в прежнее состояние)»): 22:59:33 і 23:00:34 власник вибрав у HA
                 # «Wake word» = Alexa — за 10 с цей автомат повернув «Okay Nabu» (головним був лише вибір на панелі). Тепер
                 # вибір людини в HA (є user_id у контексті) переноситься на панель і стає головним
                 {"trigger": "state", "entity_id": [W0, W1], "not_to": ["unavailable", "unknown"]}],
    "conditions": [],
    "actions": [
        {"if": [{"condition": "trigger", "id": "2"}], "then": [{"delay": {"seconds": 60}}]},
        {"if": [{"condition": "trigger", "id": "4"},
                {"condition": "template", "value_template": "{{ trigger.to_state.context.user_id is not none }}"}],
         "then": [
             {"variables": {"dst": "{{ '" + WC + "' if trigger.entity_id == '" + W0 + "' else '" + WO + "' }}",
                            "val": "{{ 'немає' if trigger.to_state.state == 'no_wake_word' else trigger.to_state.state }}"}},
             {"if": [{"condition": "template", "value_template": "{{ val in (state_attr(dst, 'options') or []) and states(dst) != val }}"}],
              "then": [{"action": "select.select_option", "target": {"entity_id": "{{ dst }}"}, "data": {"option": "{{ val }}"},
                        "continue_on_error": True},
                       {"action": "logbook.log", "data": {"name": "Слово-пробудження", "entity_id": "{{ dst }}",
                        "message": "вибір у HA «{{ trigger.to_state.state }}» → на панелі «{{ val }}»"}, "continue_on_error": True}]},
             {"stop": "вибір людини в HA перенесено на панель"}]},
        {"if": [{"condition": "trigger", "id": "4"}], "then": [{"stop": "зміна не від людини — звірка за 10 с"}]},
        {"variables": {"want": WANT}},
        fix(W0, "s0"),
        fix(W1, "s1"),
    ],
}
# тригер «homeassistant start» — третій (id "2"): після запуску панель підключається не одразу
for i, t in enumerate(AUTO["triggers"]):
    t["id"] = str(i)

if __name__ == "__main__":
    print("автомат wake_word_sync:", rest("POST", "/api/config/automation/config/wake_word_sync", AUTO))
