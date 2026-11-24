#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Повтор сповіщення (власник 07.11: «нужна функция повтора оповещения, если пользователь не полностью его услышал»):
  • input_text.last_notification — текст останнього озвученого сповіщення (пише script.notify_send, крок після «say»);
  • input_text.last_answer — остання відповідь помічника (пишуть усі голосові автомати, tools/mk_voice.py);
  • script.panel_repeat — сказати на панелі те, що новіше (сповіщення чи відповідь) голосом помічника — для кнопки
    «Повторити» у вікні сповіщення на панелі й картки в HA; голосом — «повтори» (automation.golos_povtoriti).
  mk_repeat.py — створити/оновити помічники, крок у notify_send, скрипт."""
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
from ha_ws import token, UA
from mk_voice_demo import VOICES, DEFAULT
from voices import speak

L = os.environ.get("HA_URL", "http://homeassistant.local:8123")   # поза домом — HA_URL=https://ha.example.com


def rest(method, path, body=None):
    req = urllib.request.Request(L + path, data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None, method=method,
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    return json.loads(urllib.request.urlopen(req, timeout=60).read() or b"null")


STEP = {"action": "input_text.set_value", "target": {"entity_id": "input_text.last_notification"},
        "data": {"value": "{{ say[:255] }}"}, "continue_on_error": True}
PICK = ("{% set m = " + json.dumps(VOICES, ensure_ascii=False) + " %}{% set s = states('select.panel_ha_assistant') %}"
        "{% set v = m[s] if s in m else m['" + DEFAULT + "'] %}")
TEXT = ("{% set a = states.input_text.last_answer %}{% set n = states.input_text.last_notification %}"
        "{% set an = a.state if a is not none and a.state not in ['', 'unknown', 'unavailable'] else '' %}"
        "{% set nn = n.state if n is not none and n.state not in ['', 'unknown', 'unavailable'] else '' %}"
        "{% if nn and (not an or n.last_changed > a.last_changed) %}Повторюю сповіщення. {{ nn }}"
        "{% elif an %}Повторюю. {{ an }}{% else %}Повторити нічого — ні сповіщень, ні відповідей ще не було.{% endif %}")
SCRIPT = {
    "alias": "Панель: повторити останнє",
    "description": "Кнопка «Повторити» на панелі та в HA: ще раз озвучити останнє сповіщення або відповідь помічника.",
    "mode": "restart", "icon": "mdi:replay",
    "sequence": [speak(TEXT)],   # 08.11: обраним голосом («Голос», tools/voices.py)
}


def main():
    ha = ha_ws.HA(L)
    have = {x["id"] for x in ha.call({"type": "input_text/list"})["result"]}
    for hid, name, icon in [("last_notification", "Останнє сповіщення (для повтору)", "mdi:message-text"),
                            ("last_answer", "Остання відповідь помічника (для повтору)", "mdi:account-voice")]:
        if hid not in have:
            # id помічника HA робить з назви — тому назва при створенні англійська, а українське ім'я — потім через реєстр
            r = ha.call({"type": "input_text/create", "name": hid.replace("_", " "), "icon": icon, "max": 255, "min": 0, "mode": "text"})
            print("помічник:", r.get("success"), (r.get("result") or {}).get("id"))
            ha.call({"type": "config/entity_registry/update", "entity_id": "input_text." + hid, "name": name})
        else:
            print("помічник є:", hid)
    cfg = rest("GET", "/api/config/script/config/notify_send")
    seq = cfg["sequence"]
    if not any(isinstance(x, dict) and x.get("target", {}).get("entity_id") == "input_text.last_notification" for x in seq):
        i = next(k for k, x in enumerate(seq) if isinstance(x, dict) and "say" in (x.get("variables") or {}))
        seq.insert(i + 1, STEP)
        print("notify_send: крок «запам'ятати» додано →", rest("POST", "/api/config/script/config/notify_send", cfg))
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        json.dump(cfg, open(os.path.join(root, "notify/script_notify_send.json"), "w"), ensure_ascii=False, indent=1)
        allc = json.load(open(os.path.join(root, "notify/scripts.json")))
        allc["notify_send"] = cfg
        json.dump(allc, open(os.path.join(root, "notify/scripts.json"), "w"), ensure_ascii=False, indent=1)
    else:
        print("notify_send: крок уже є")
    print("script.panel_repeat:", rest("POST", "/api/config/script/config/panel_repeat", SCRIPT))


if __name__ == "__main__":
    main()
