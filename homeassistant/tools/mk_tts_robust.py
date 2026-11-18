#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Надійний синтез голосу (Т115, 13.11): вимикач, перевірка сутності, конвеєри помічника.

  [HA_URL=…] tools/mk_tts_robust.py --status     # лише показати: сутність, вимикач, конвеєри, самоперевірка інтеграції
  [HA_URL=…] tools/mk_tts_robust.py              # вимикач input_boolean.tts_robust (новий — увімкнено); якщо сутність
                                                 # tts.edge_robust на місці — конвеєри зі штатною edge_tts перевести на неї
  [HA_URL=…] tools/mk_tts_robust.py --rollback   # конвеєри назад на штатну edge_tts

Сценарії сповіщень (адреса синтезу) — окремо: tools/voices.py (EDGE) → mk_voice_unify.py, mk_voice_demo.py, mk_repeat.py,
mk_timer.py, mk_reminders.py. Повторний запуск нічого не псує."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, rest
from voices import EDGE_ORIG, EDGE_ROBUST

SWITCH = "tts_robust"
ha = HA()


def states():
    return {s["entity_id"]: s for s in rest("GET", "/api/states")}


def pipelines():
    return ha.call({"type": "assist_pipeline/pipeline/list"})["result"]["pipelines"]


def show():
    st = states()
    e = st.get(EDGE_ROBUST)
    print("сутність %s: %s" % (EDGE_ROBUST, "НЕМАЄ" if e is None else e["state"]))
    if e is not None:
        for k, v in e["attributes"].items():
            if k not in ("friendly_name", "icon"):
                print("   %-40s %s" % (k, v))
    sw = st.get("input_boolean." + SWITCH)
    print("вимикач input_boolean.%s: %s" % (SWITCH, "НЕМАЄ" if sw is None else sw["state"]))
    print("штатна %s: %s" % (EDGE_ORIG, "НЕМАЄ" if EDGE_ORIG not in st else "є"))
    for p in pipelines():
        if p["tts_engine"] in (EDGE_ORIG, EDGE_ROBUST):
            print("   конвеєр %-42s → %s (%s)" % (p["name"], p["tts_engine"], p["tts_voice"]))
    try:
        r = ha.call({"type": "call_service", "domain": "online_assistant", "service": "tts_check", "service_data": {}, "return_response": True})
        if not r.get("success"):
            print("   самоперевірка: %s" % str((r.get("error") or {}).get("message", r))[:120])
        for k, v in ((r.get("result") or {}).get("response") or {}).items():
            print("   самоперевірка %-16s %s" % (k, json.dumps(v, ensure_ascii=False)[:230]))
    except Exception as err:  # noqa: BLE001 — стара версія інтеграції без служби
        print("   самоперевірка: служби online_assistant.tts_check немає (%s)" % str(err)[:80])
    return st


def move(src, dst):
    n = 0
    for p in pipelines():
        if p["tts_engine"] == src:
            body = {k: v for k, v in p.items() if k != "id"}
            body.update({"type": "assist_pipeline/pipeline/update", "pipeline_id": p["id"], "tts_engine": dst})
            r = ha.call(body)
            print("конвеєр %-42s %s → %s: %s" % (p["name"], src, dst, "так" if r.get("success") else r.get("error")))
            n += 1 if r.get("success") else 0
    return n


if "--status" in sys.argv:
    show()
    sys.exit(0)
if "--rollback" in sys.argv:
    print("повернуто конвеєрів на штатну: %d" % move(EDGE_ROBUST, EDGE_ORIG))
    sys.exit(0)

have = {x["id"]: x for x in ha.call({"type": "input_boolean/list"})["result"]}
if SWITCH not in have:
    # id береться з назви — створювати латиницею, потім назвати по-людськи; без «initial» — вибір власника переживає перезапуск
    r = ha.call({"type": "input_boolean/create", "name": SWITCH, "icon": "mdi:shield-check"})
    assert r.get("success") and r["result"]["id"] == SWITCH, r
    ha.call({"type": "call_service", "domain": "input_boolean", "service": "turn_on", "target": {"entity_id": "input_boolean." + SWITCH}})
    print("input_boolean.%s — створено, увімкнено" % SWITCH)
r = ha.call({"type": "input_boolean/update", "input_boolean_id": SWITCH, "name": "Надійний синтез голосу (Edge через свій шар)", "icon": "mdi:shield-check"})
assert r.get("success"), r

st = states()
e = st.get(EDGE_ROBUST)
if e is None or e["state"] == "unavailable":
    sys.exit("сутності %s немає (%s) — конвеєри НЕ чіпаю. Викласти інтеграцію online_assistant ≥ 1.10.0 і перезапустити HA." % (EDGE_ROBUST, "немає" if e is None else "недоступна"))
if EDGE_ORIG not in st:
    print("увага: штатної %s немає — запасного шляху не буде" % EDGE_ORIG)
print("переведено конвеєрів на надійну: %d" % move(EDGE_ORIG, EDGE_ROBUST))
show()
