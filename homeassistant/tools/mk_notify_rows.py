#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Сповіщення таблицями (Т136, 15.11.2026; власник: «все всплывающие сообщения в виде таблиц сделай» → про сповіщення HA:
«Да, и их»). Правка script.notify_send (повторний запуск нічого не міняє):
  • поле `rows` — рядки таблиці: «Назва|значення» по рядку, рядок без «|» — примітка (їх дає tools/mk_automations.py);
  • Telegram — заголовок і «Назва: значення» по рядку (замість речень); без rows — як було;
  • дзвіночок HA — таблиця Markdown і примітки абзацами; без rows — як було;
  • панель — вікно-таблиця (esphome.ha_panel_show_message; pui малює «назва\\tзначення» двома колонками) у години
    озвучки (input_datetime.notify_voice_from…until — уночі екран не спалахує), коли панель на зв'язку і ввімкнено
    input_boolean.notify_panel_window («Вікно на панелі»; створюється тут); кнопка «Повторити» у вікні каже сповіщення
    ще раз. Голос — як був, реченнями (message). До Т136 HA вікна панелі не викликав зовсім — лише голос і світлодіод.
  /usr/bin/python3 tools/mk_notify_rows.py [--check]     (--check — лише відрендерити шаблони на прикладі, нічого не писати)"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, rest, rest_text

TAB, NL = "\t", "\n"
ROWS_SET = "{%- set r = rows | default('') -%}"
# рядки → [(назва, значення)] / примітка: однаково для всіх трьох виходів
TG = (ROWS_SET + "{%- set h = (title ~ '" + NL + "') if (title is defined and title) else '' -%}"
      "{%- if r | trim -%}{%- set ns = namespace(o=[]) -%}"
      "{%- for l in r.split('" + NL + "') if l | trim -%}{%- set p = l.split('|', 1) -%}"
      "{%- set ns.o = ns.o + [(p[0] | trim ~ ': ' ~ p[1] | trim) if p | count > 1 else (l | trim)] -%}{%- endfor -%}"
      "{{ h ~ ns.o | join('" + NL + "') }}{%- else -%}{{ h ~ message }}{%- endif -%}")
BELL = (ROWS_SET + "{%- if r | trim -%}{%- set ns = namespace(t=[], n=[]) -%}"
        "{%- for l in r.split('" + NL + "') if l | trim -%}{%- set p = l.split('|', 1) -%}"
        "{%- if p | count > 1 -%}{%- set ns.t = ns.t + ['| ' ~ p[0] | trim ~ ' | ' ~ p[1] | trim ~ ' |'] -%}"
        "{%- else -%}{%- set ns.n = ns.n + [l | trim] -%}{%- endif -%}{%- endfor -%}"
        "{{ ('| Що | Значення |" + NL + "|:--|:--|" + NL + "' ~ ns.t | join('" + NL + "')) if ns.t else '' }}"
        "{{ (('" + NL + NL + "' if ns.t else '') ~ ns.n | join('" + NL + NL + "')) if ns.n else '' }}"
        "{%- else -%}{{ message }}{%- endif -%}")
PANEL_MSG = (ROWS_SET + "{%- if r | trim -%}{%- set ns = namespace(o=[]) -%}"
             "{%- for l in r.split('" + NL + "') if l | trim -%}{%- set p = l.split('|', 1) -%}"
             "{%- set ns.o = ns.o + [(p[0] | trim ~ '" + TAB + "' ~ p[1] | trim) if p | count > 1 else (l | trim)] -%}{%- endfor -%}"
             "{{ ns.o | join('" + NL + "') }}{%- else -%}{{ message }}{%- endif -%}")
# значки в заголовку: шрифт панелі їх не має (той самий вираз, що прибирає їх з озвучки)
EMOJI = "[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]"
PANEL_TITLE = "{{ (title | default('Home Assistant')) | regex_replace('" + EMOJI + "', '') | trim }}"
# вимикач вікна (власник давно: «выключатели» до кожного способу сповіщення; правило «кожному «само» — вимикач на екрані»):
# плитка «Вікно на панелі» на сторінках «Сповіщення» й «Панель» (build_dashboard.py) і пункт «Показувати вікном» у меню
# панелі «Голос» → «Сповіщення» (ha-panel.yaml: ha_notify_window / notify_window_set)
WINDOW = ("notify_panel_window", "Сповіщення: вікно на панелі", "mdi:message-text-outline")
PANEL_STEP = {
    "alias": "Т136: вікно-таблиця на панелі (вимикач, години озвучки, панель на зв'язку)",
    "if": [{"condition": "state", "entity_id": "input_boolean." + WINDOW[0], "state": "on"},
           {"condition": "time", "after": "input_datetime.notify_voice_from", "before": "input_datetime.notify_voice_until"},
           {"condition": "template", "value_template": "{{ has_value('sensor.panel_ha_uptime') }}"}],
    "then": [{"action": "esphome.ha_panel_show_message", "data": {"title": PANEL_TITLE, "message": PANEL_MSG}, "continue_on_error": True}],
}
OLD_TG = "{{ ((title ~ '\n') if (title is defined and title) else '') ~ message }}"

SAMPLE = {"title": "⚡ Світло зникло", "message": "О 12:34 інвертор перейшов на батарею. Заряд 96 %.",
          "rows": "Зникло|о 12:34\nЖивлення|від батареї\nЗаряд|96 %\nвимкніть зайве"}


def render(tpl, variables):
    return rest_text("POST", "/api/template", {"template": tpl, "variables": variables})


def main():
    for name, tpl in (("Telegram", TG), ("дзвіночок", BELL), ("панель", PANEL_MSG), ("заголовок панелі", PANEL_TITLE)):
        for v in (SAMPLE, {"title": SAMPLE["title"], "message": SAMPLE["message"]}):
            print("— %s, %s:\n%s\n" % (name, "з rows" if "rows" in v else "без rows", render(tpl, v).replace(TAB, "⇥")))
    if "--check" in sys.argv:
        return
    # вимикач вікна: новий — увімкнений (без «initial»: інакше HA після перезапуску ставив би «увімкнено» поверх вибору власника)
    ha = HA()
    hid, name, icon = WINDOW
    new = hid not in {x["id"] for x in ha.call({"type": "input_boolean/list"})["result"]}
    if new:
        r = ha.call({"type": "input_boolean/create", "name": hid, "icon": icon})
        assert r.get("success") and r["result"]["id"] == hid, r
    r = ha.call({"type": "input_boolean/update", "input_boolean_id": hid, "name": name, "icon": icon})
    assert r.get("success"), r
    if new:
        ha.call({"type": "call_service", "domain": "input_boolean", "service": "turn_on", "target": {"entity_id": "input_boolean." + hid}})
    print("input_boolean.%s — %s" % (hid, "створено, увімкнено" if new else "є"))
    cfg = rest("GET", "/api/config/script/config/notify_send")
    f = cfg.setdefault("fields", {})
    if "rows" not in f:
        nf = {}
        for k, v in f.items():
            nf[k] = v
            if k == "message":
                nf["rows"] = {"name": "Рядки таблиці", "description": "Необов'язково: «Назва|значення» по рядку (рядок без «|» — примітка). "
                              "Є — Telegram, дзвіночок HA і вікно панелі показують таблицю; голос однаково читає «Текст».",
                              "selector": {"text": {"multiline": True}}}
        cfg["fields"] = nf
    seq = cfg["sequence"]
    changed = []
    for st in seq:
        for t in st.get("then", []) if isinstance(st, dict) else []:
            if t.get("action") == "telegram_bot.send_message":
                if t["data"].get("message") != TG:
                    t["data"]["message"] = TG
                    changed.append("Telegram")
        if isinstance(st, dict) and st.get("action") == "persistent_notification.create":
            if st["data"].get("message") != BELL:
                st["data"]["message"] = BELL
                changed.append("дзвіночок")
    idx = next((i for i, st in enumerate(seq) if isinstance(st, dict) and str(st.get("alias", "")).startswith("Т136:")), None)
    if idx is not None:
        if seq[idx] != PANEL_STEP:
            seq[idx] = PANEL_STEP
            changed.append("панель (оновлено)")
    else:
        # перед озвучкою на панелі (крок з умовою input_boolean.notify_voice_panel) — вікно з'являється разом із голосом
        vi = next((i for i, st in enumerate(seq) if "notify_voice_panel" in json.dumps(st, ensure_ascii=False) and "if" in st), len(seq))
        seq.insert(vi, PANEL_STEP)
        changed.append("панель (крок %d)" % vi)
    desc = cfg.get("description", "")
    note = (" Т136 (15.11): rows — рядки таблиці «Назва|значення»: Telegram «Назва: значення», дзвіночок — таблиця, панель — "
            "вікно-таблиця в години озвучки (вимикач «Вікно на панелі»).")
    if note not in desc:
        cfg["description"] = (desc.split(" Т136 (15.11)")[0] if "Т136 (15.11)" in desc else desc) + note
        changed.append("опис")
    if not changed and "rows" in f:
        print("script.notify_send: уже так")
        return
    print("script.notify_send: змінено —", ", ".join(changed) or "поле rows")
    print(rest("POST", "/api/config/script/config/notify_send", cfg))
    os.makedirs(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "notify"), exist_ok=True)
    json.dump(cfg, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "notify", "script_notify_send.json"), "w"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
