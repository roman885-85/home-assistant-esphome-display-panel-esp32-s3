#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Нагадування (09.11, Р5): список справ «Нагадування» (Local To-do) і автомат «настав час» — щохвилини (і після запуску HA)
бере пункти з часом, що настав: Telegram і світлодіод (script.notify_send), голос на панелі — і вночі (нагадування ставили
самі), якщо звук сповіщень увімкнено; пункт — «виконано». Голосові команди «нагадай…», «які нагадування», «скасуй нагадування» — tools/mk_voice.py.
  /usr/bin/python3 tools/mk_reminders.py"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
from voices import speak

TODO = "todo.nagaduvannia"
ha = ha_ws.HA()
entries = ha_ws.rest("GET", "/api/config/config_entries/entry")
if not any(e["domain"] == "local_todo" and e["title"] == "Нагадування" for e in entries):
    f = ha_ws.rest("POST", "/api/config/config_entries/flow", {"handler": "local_todo", "show_advanced_options": False})
    r = ha_ws.rest("POST", "/api/config/config_entries/flow/" + f["flow_id"], {"todo_list_name": "Нагадування"})
    print("список «Нагадування»:", r.get("type"))
reg = {e["entity_id"]: e for e in ha.call({"type": "config/entity_registry/list"})["result"]}
lt = [e for e in reg.values() if e["platform"] == "local_todo" and (e.get("original_name") or e.get("name") or "").startswith("Нагадування")]
if lt and lt[0]["entity_id"] != TODO:
    print("перейменування", lt[0]["entity_id"], "→", TODO,
          ha.call({"type": "config/entity_registry/update", "entity_id": lt[0]["entity_id"], "new_entity_id": TODO}).get("success"))
print("сутність:", TODO, "є" if (TODO in reg or lt) else "НЕМАЄ")

AUTO = {
    "alias": "Нагадування: настав час",
    "description": "Щохвилини: пункти списку «Нагадування», час яких настав, — Telegram, світлодіод і голос на панелі "
                   "(уночі теж — нагадування ставили самі), далі пункт позначається виконаним. Голосом: «нагадай через 10 хвилин…».",
    "mode": "single",
    "triggers": [{"trigger": "time_pattern", "seconds": "5"}, {"trigger": "homeassistant", "event": "start"}],
    "conditions": [{"condition": "template", "value_template": "{{ states('" + TODO + "') not in ['unavailable', 'unknown'] and states('" + TODO + "') | int(0) > 0 }}"}],
    "actions": [
        {"action": "todo.get_items", "target": {"entity_id": TODO}, "data": {"status": "needs_action"}, "response_variable": "td"},
        # з часом — коли настав; лише з датою (так можна додати в картці «Нагадування») — того дня о 9:00 (09.11)
        {"variables": {"due_items": "{% set ns = namespace(r=[]) %}{% set today = now().date() | string %}"
                                    "{% for i in td['" + TODO + "']['items'] %}{% set d = (i.due | default('')) | string %}"
                                    "{% if d and (('T' in d and as_datetime(d) <= now()) or ('T' not in d and (d < today or (d == today and now().hour >= 9)))) %}"
                                    "{% set ns.r = ns.r + [{'uid': i.uid, 'summary': i.summary}] %}{% endif %}{% endfor %}{{ ns.r }}"}},
        {"repeat": {"for_each": "{{ due_items }}", "sequence": [
            {"action": "todo.update_item", "target": {"entity_id": TODO}, "data": {"item": "{{ repeat.item.uid }}", "status": "completed"},
             "continue_on_error": True},
            {"action": "script.notify_send", "data": {"title": "⏰ Нагадування", "message": "{{ repeat.item.summary }}", "tag": "reminder",
                                                      "kind": "reminder"},
             "continue_on_error": True},
            # уночі notify_send не озвучує — тоді сам, але лише якщо звук сповіщень увімкнено (10.11: «выключи звук» —
            # вимикає й нагадування; Telegram і екран лишаються)
            {"if": [{"condition": "state", "entity_id": "input_boolean.notify_voice_panel", "state": "on"},
                    {"condition": "template", "value_template": "{{ states('input_boolean.notify_say_reminder') != 'off' }}"},   # Т81
                    {"condition": "not", "conditions": [{"condition": "time", "after": "input_datetime.notify_voice_from",
                                                         "before": "input_datetime.notify_voice_until"}]}],
             "then": [speak("Нагадування: {{ repeat.item.summary }}.", {"continue_on_error": True})]},
            {"delay": {"seconds": 4}}]}},
    ],
}
print("автомат:", ha_ws.rest("POST", "/api/config/automation/config/reminders_due", AUTO))
