#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Сповіщення дому — усім, кому відкрито доступ до Telegram-бота (14.11.2026).

Власник: «второму клиенту чат бота не приходят оповещения». script.notify_send слав у Telegram лише в один чат —
сутність із input_text.notify_target. Другий дозволений чат (кнопки, питання боту — працювали) сповіщень не отримував.

  [HA_URL=…] tools/mk_notify_recipients.py            # помічник «кому не надсилати» + крок Telegram у script.notify_send
  [HA_URL=…] tools/mk_notify_recipients.py --status   # кому зараз ідуть сповіщення
  [HA_URL=…] tools/mk_notify_recipients.py --rollback # як було: лише основному отримувачу

Після змін отримувачі — основний (notify_target) + сутності notify.* усіх дозволених чатів, крім тих, кому власник вимкнув
сповіщення (сторінка «Панель» → «Telegram-бот: доступ» → «Без сповіщень»; служба online_assistant.telegram_set_notify,
список — input_text.telegram_notify_off). Перелік сутностей дає датчик sensor.telegram_bot_users (атрибут notify_entities,
custom_components/online_assistant/tgaccess.py); доки інтеграцію не перезапущено з новим tgaccess.py — усі сутності notify.*
інтеграції Telegram. Кнопки під сповіщенням для всіх однакові: керувати домом («Вимкнути плиту») бот дозволяє лише чатам
з повним доступом (tools/mk_telegram.py)."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, rest, rest_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OFF = "telegram_notify_off"
OLD = "{{ target }}"
NEW = ("{% set ne = state_attr('sensor.telegram_bot_users', 'notify_entities') %}"
       "{% set extra = ne if (ne is iterable and ne is not string and ne is not mapping) else "
       "(integration_entities('telegram_bot') | select('match', '^notify\\\\.') | list) %}"
       "{{ ([target] + (extra | list)) | unique | list }}")


def tg_step(cfg):
    for st in cfg["sequence"]:
        for x in (st.get("then") or []) if isinstance(st, dict) else []:
            if isinstance(x, dict) and x.get("action") == "telegram_bot.send_message":
                return x
    return None


def status():
    cfg = rest("GET", "/api/config/script/config/notify_send")
    step = tg_step(cfg)
    cur = step["data"]["entity_id"] if step else None
    print("крок Telegram у script.notify_send:", "немає" if step is None else ("усім дозволеним" if cur == NEW else ("лише основному" if cur == OLD else "інший вираз")))
    tpl = "{% set target = states('input_text.notify_target') %}" + (cur if isinstance(cur, str) else OLD)
    print("отримувачі зараз:", rest_text("POST", "/api/template", {"template": tpl}).strip())
    u = rest("GET", "/api/states/sensor.telegram_bot_users")
    for x in u["attributes"].get("users", []):
        print("   %-24s доступ: %-9s сповіщення: %s" % (x.get("name"), x.get("access"), x.get("notify", "(інтеграцію ще не перезапущено — усім)")))
    try:
        print("помічник input_text.%s: «%s»" % (OFF, rest("GET", "/api/states/input_text." + OFF)["state"]))
    except Exception:  # noqa: BLE001
        print("помічника input_text.%s немає" % OFF)
    return cfg, step


if "--status" in sys.argv:
    status()
    sys.exit(0)

ha = HA()
if "--rollback" not in sys.argv and OFF not in {x["id"] for x in ha.call({"type": "input_text/list"})["result"]}:
    r = ha.call({"type": "input_text/create", "name": OFF, "icon": "mdi:bell-off-outline", "min": 0, "max": 255, "mode": "text"})
    assert r.get("success") and r["result"]["id"] == OFF, r
    ha.call({"type": "input_text/update", "input_text_id": OFF, "name": "Telegram: кому не надсилати сповіщення", "icon": "mdi:bell-off-outline",
             "min": 0, "max": 255, "mode": "text"})
    rest("POST", "/api/services/input_text/set_value", {"entity_id": "input_text." + OFF, "value": ""})
    print("input_text.%s — створено" % OFF)
cfg = rest("GET", "/api/config/script/config/notify_send")
step = tg_step(cfg)
assert step is not None, "у script.notify_send немає кроку telegram_bot.send_message"
want = OLD if "--rollback" in sys.argv else NEW
if step["data"]["entity_id"] == want:
    print("script.notify_send: уже так")
else:
    assert step["data"]["entity_id"] in (OLD, NEW), "крок Telegram змінено вручну: %r" % step["data"]["entity_id"]
    step["data"]["entity_id"] = want
    desc = cfg.get("description", "")
    if "усім, кому відкрито доступ" not in desc and want == NEW:
        cfg["description"] = desc.replace("Надсилає повідомлення в Telegram (сутність notify з input_text.notify_target)",
                                          "Надсилає повідомлення в Telegram — основному отримувачу (input_text.notify_target) і всім, кому відкрито доступ "
                                          "до бота, крім тих, кому вимкнено («Панель» → «Telegram-бот: доступ»)")
    print("script.notify_send:", rest("POST", "/api/config/script/config/notify_send", cfg))
    os.makedirs(os.path.join(ROOT, "notify"), exist_ok=True)
    json.dump(cfg, open(os.path.join(ROOT, "notify/script_notify_send.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
status()
