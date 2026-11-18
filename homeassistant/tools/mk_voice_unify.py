#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Один голос для всього — див. tools/voices.py. Запуск: /usr/bin/python3 tools/mk_voice_unify.py [--set "Поліна (Edge)"]
  • input_select.notify_voice — назва «Голос (сповіщення й помічник)», варіанти — VOICES;
  • конвеєри «Google (укр.)», «Розумний (Поліна)», «Розумний (Google)» (копії «Поліна» і «Розумний» з іншим голосом);
  • сповіщення й тест звуку — адреса синтезу з обраного голосу (для Google без voice);
  • проба голосу, «повтори», «час вийшов» — tts.speak обраним голосом;
  • автомат voice_unify: змінили «Голос» — ставить конвеєри «Okay Nabu» і «Hey Jarvis»; змінили голос помічника на панелі
    (select.panel_ha_assistant) — ставить «Голос» і «Hey Jarvis». Повторний запуск нічого не псує."""
import json, re
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, rest
from voices import VOICES, NAMES, MAP, PICK, DEFAULT, speak, google_if, fallback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ha = HA()

# ---- конвеєри
pl = ha.call({"type": "assist_pipeline/pipeline/list"})["result"]["pipelines"]
by_name = {p["name"]: p for p in pl}
for name, eng, lang, voice, local, smart, _ in VOICES:
    for pname, base_name in ((local, "Поліна (Edge, укр., найкраща якість)"), (smart, "Розумний (онлайн-помічник)")):
        if pname in by_name:
            continue
        base = by_name[base_name]
        newp = {k: v for k, v in base.items() if k != "id"}
        newp.update({"name": pname, "tts_engine": eng, "tts_language": lang, "tts_voice": voice or None})
        r = ha.call(dict(newp, type="assist_pipeline/pipeline/create"))
        assert r.get("success"), r
        print("конвеєр:", pname)

# ---- головний вибір
sel = next(x for x in ha.call({"type": "input_select/list"})["result"] if x["id"] == "notify_voice")
if sel["options"] != NAMES or sel["name"] != "Голос (сповіщення й помічник)":
    r = ha.call({"type": "input_select/update", "input_select_id": "notify_voice", "name": "Голос (сповіщення й помічник)",
                 "icon": "mdi:account-voice", "options": NAMES})
    assert r.get("success"), r
    print("input_select.notify_voice:", NAMES)
if "--set" in sys.argv:
    want = sys.argv[sys.argv.index("--set") + 1]
    rest("POST", "/api/services/input_select/select_option", {"entity_id": "input_select.notify_voice", "option": want})
    print("Голос →", want)

# ---- адреса синтезу в сповіщеннях і тесті звуку (обраний голос; без інтернету — Лада, якщо так увімкнено)
FAST = ["tts.piper", "uk_UA", "uk_UA-ukrainian_tts-medium", "lada"]
URL_PICK = ("{% set m = " + json.dumps({k: v[:3] for k, v in MAP.items()}, ensure_ascii=False) + " %}"
            "{% set e = m.get(states('input_select.notify_voice'), m['" + DEFAULT + "']) %}"
            "{% if e[0] != 'tts.piper' and is_state('input_boolean.notify_voice_offline', 'on') and not is_state('binary_sensor.internet_available', 'on') %}"
            "{% set e = " + json.dumps(FAST) + " %}{% endif %}"
            + fallback("e"))   # 13.11 (Т115): надійної сутності немає — штатна edge_tts
URL_TAIL = "&language={{ e[1] }}{{ ('&voice=' ~ e[2]) if e[2] else '' }}{{ ('&speaker=' ~ e[3]) if e | count > 3 else '' }}"


def fix_url(node):
    n = 0
    if isinstance(node, dict):
        for k, v in list(node.items()):
            if k == "media_content_id" and isinstance(v, str) and "media-source://tts/{{ e[0] }}?message=" in v:
                a = v.index("media-source://tts/{{ e[0] }}?message=") + len("media-source://tts/{{ e[0] }}?message=")
                b = v.index("&language={{ e[1] }}", a)
                # Т90: текст із «повітрян…» — голосом Google (voices.google_if); вираз тексту — з «{{ … | urlencode }}»
                mx = re.fullmatch(r"\{\{ (.+) \| urlencode \}\}", v[a:b])
                new = URL_PICK + (google_if("e", mx.group(1), name=False) if mx else "") + "media-source://tts/{{ e[0] }}?message=" + v[a:b] + URL_TAIL
                if new != v:
                    node[k] = new
                    n += 1
            else:
                n += fix_url(v)
    elif isinstance(node, list):
        for x in node:
            n += fix_url(x)
    return n


allc = json.load(open(os.path.join(ROOT, "notify/scripts.json"), encoding="utf-8"))
for sid in ("notify_send", "panel_sound_test"):
    cfg = rest("GET", "/api/config/script/config/" + sid)
    if fix_url(cfg):
        print("script.%s (голос):" % sid, rest("POST", "/api/config/script/config/" + sid, cfg))
    allc[sid] = cfg
    if sid == "notify_send":
        json.dump(cfg, open(os.path.join(ROOT, "notify/script_notify_send.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
json.dump(allc, open(os.path.join(ROOT, "notify/scripts.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

# ---- автомат: один вибір
LOCAL = {n: l for n, _, _, _, l, _, _ in VOICES}
SMART = {n: s for n, _, _, _, _, s, _ in VOICES}
BACK = {l: n for n, l in LOCAL.items()}
AUTO = {
    "id": "voice_unify",
    "alias": "Голос: один вибір для всього",
    "description": "Змінили «Голос (сповіщення й помічник)» — той самий голос ставиться помічнику панелі («Okay Nabu») і онлайн-помічнику "
                   "(«Hey Jarvis»); змінили голос помічника на панелі — ставиться «Голос». tools/mk_voice_unify.py",
    "mode": "queued", "max": 5,
    "triggers": [{"trigger": "state", "entity_id": "input_select.notify_voice", "id": "voice"},
                 {"trigger": "state", "entity_id": "select.panel_ha_assistant", "id": "panel"},
                 {"trigger": "homeassistant", "event": "start", "id": "start"}],
    "conditions": [],
    "actions": [
        {"variables": {"local": LOCAL, "smart": SMART, "back": BACK}},
        {"choose": [
            {"conditions": [{"condition": "trigger", "id": "panel"},
                            {"condition": "template", "value_template": "{{ trigger.to_state is not none and trigger.to_state.state in back "
                                                                         "and back[trigger.to_state.state] != states('input_select.notify_voice') }}"}],
             "sequence": [{"action": "input_select.select_option", "target": {"entity_id": "input_select.notify_voice"},
                           "data": {"option": "{{ back[trigger.to_state.state] }}"}}]},
            # 10.11 23:4x (власник: «многие значения в настроках дисплея в HA не сохраняются … возвращается в прежнее
            # состояние»): помічник панелі, вибраний людиною не з переліку голосів (Лада, Тетяна, «Розумний…», «текст»), раніше
            # повертався до «Голосу» за секунду — тепер лишається; «Голос» тоді не змінюється
            {"conditions": [{"condition": "trigger", "id": "panel"}],
             "sequence": [{"stop": "вибір помічника панелі лишається як є"}]},
        ], "default": [
            {"variables": {"v": "{{ states('input_select.notify_voice') }}",
                           # після запуску HA — лише лагодити зіпсоване (preferred / невідоме), не перебивати вибір власника
                           "only_broken": "{{ trigger.id == 'start' }}"}},
            {"if": [{"condition": "template", "value_template": "{{ v in local and states('select.panel_ha_assistant') not in ['unavailable', 'unknown'] "
                                                                   "and states('select.panel_ha_assistant') != local[v] "
                                                                   "and (not only_broken or states('select.panel_ha_assistant') == 'preferred') }}"}],
             "then": [{"action": "select.select_option", "target": {"entity_id": "select.panel_ha_assistant"}, "data": {"option": "{{ local[v] }}"},
                       "continue_on_error": True}]},
            {"if": [{"condition": "template", "value_template": "{{ v in smart and states('select.panel_ha_assistant_2') not in ['unavailable', 'unknown'] "
                                                                   "and states('select.panel_ha_assistant_2') != smart[v] "
                                                                   "and (not only_broken or states('select.panel_ha_assistant_2') == 'preferred') }}"}],
             "then": [{"action": "select.select_option", "target": {"entity_id": "select.panel_ha_assistant_2"}, "data": {"option": "{{ smart[v] }}"},
                       "continue_on_error": True}]},
        ]},
    ],
}
print("автомат voice_unify:", rest("POST", "/api/config/automation/config/voice_unify", AUTO))
