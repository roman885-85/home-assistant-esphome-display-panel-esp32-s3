#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка ходу автоматизації «перепідключити автомат, якщо дані завмерли» (Т118) у самому HA на тимчасовій копії:
замість мережі й автомата — тимчасові перемикачі, замість перепідключення — запис у тимчасове поле, секунди замість хвилин.
Справжній автомат, інтеграцію Tuya й сповіщення не чіпає; тимчасове прибирає за собою.
  [HA_URL=…] /usr/bin/python3 tools/tests/breaker_unfreeze_live_test.py"""
import copy, json, os, sys, time, urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ha_ws
from ha_ws import HA, rest
sys.argv = [sys.argv[0]]
import mk_automations as M

ha = HA()
GRID, BOGUS, LOG = "input_boolean.tmp_grid", "input_boolean.tmp_bogus", "input_text.tmp_unfreeze_log"
AID = "tmp_breaker_unfreeze_test"


def helper(kind, hid, **kw):
    if hid not in {x["id"] for x in ha.call({"type": kind + "/list"})["result"]}:
        r = ha.call(dict({"type": kind + "/create", "name": hid}, **kw))
        assert r.get("success") and r["result"]["id"] == hid, r


def state(e):
    return rest("GET", "/api/states/" + e)["state"]


def call(domain, service, entity, **data):
    rest("POST", "/api/services/%s/%s" % (domain, service), dict({"entity_id": entity}, **data))


def delete(path):
    req = urllib.request.Request(ha_ws.HA_URL + path, method="DELETE", headers={"Authorization": "Bearer " + ha_ws.token(), "User-Agent": ha_ws.UA})
    urllib.request.urlopen(req, timeout=30).read()


FAIL = []


def check(cond, msg):
    print(("  ✓ " if cond else "  ✗ ") + msg, flush=True); (None if cond else FAIL.append(msg))


svc = {d["domain"]: d["services"] for d in rest("GET", "/api/services")}
check("reload_config_entry" in svc.get("homeassistant", {}) and "log" in svc.get("logbook", {}), "служби homeassistant.reload_config_entry і logbook.log є в цьому HA")
helper("input_boolean", "tmp_grid"); helper("input_boolean", "tmp_bogus"); helper("input_text", "tmp_unfreeze_log", max=255)
try:
    a = copy.deepcopy(next(x for x in M.A if x["id"] == "breaker_unfreeze"))
    txt = json.dumps(a, ensure_ascii=False)
    # справжні джерела → тимчасові: «мережа є» і «автомат каже вимкнено»
    txt = txt.replace("binary_sensor.grid_available", GRID).replace("is_state('switch.breaker', 'off')", "is_state('" + BOGUS + "', 'on')")
    a = json.loads(txt)
    a["id"] = AID; a["alias"] = "Тимчасово: перевірка ходу перепідключення автомата (Т118)"
    a["triggers"][0]["for"] = {"seconds": 2}
    seq = a["actions"][0]["repeat"]["sequence"]
    assert seq[1]["action"] == "homeassistant.reload_config_entry" and seq[2] == {"delay": {"minutes": 6}}, seq
    seq[0] = {"action": "input_text.set_value", "target": {"entity_id": LOG}, "data": {"value": "{{ states('" + LOG + "') }}|спроба {{ repeat.index }}"}}
    seq[1] = {"delay": {"milliseconds": 100}}             # замість перепідключення
    seq[2] = {"delay": {"seconds": 3}}
    fin = a["actions"][1]
    assert fin["action"] == "logbook.log", fin
    a["actions"][1] = {"action": "input_text.set_value", "target": {"entity_id": LOG},
                       "data": {"value": M.BOGUS_SET + "{{ states('" + LOG + "') }}|" + fin["data"]["message"].split("— ")[-1]}}
    for e in (GRID, BOGUS):
        call("input_boolean", "turn_off", e)
    print("тимчасова автоматизація:", rest("POST", "/api/config/automation/config/" + AID, a))
    time.sleep(2)
    print("1. світло повернулось, дані автомата НЕ завмерли — нічого не робити")
    call("input_text", "set_value", LOG, value="-"); call("input_boolean", "turn_on", GRID); time.sleep(5)
    check(state(LOG) == "-", "жодної спроби")
    print("2. світло повернулось, дані завмерли й не оживають — дві спроби (не більше) і чесний підсумок")
    call("input_boolean", "turn_off", GRID); time.sleep(1); call("input_boolean", "turn_on", BOGUS); call("input_text", "set_value", LOG, value="-")
    call("input_boolean", "turn_on", GRID); time.sleep(12)
    s = state(LOG)
    check(s.count("спроба") == 2 and "спроба 1" in s and "спроба 2" in s and "не пішли" in s, "хід: %s" % s[:120])
    print("3. дані ожили після першої спроби — друга не потрібна")
    call("input_boolean", "turn_off", GRID); time.sleep(1); call("input_text", "set_value", LOG, value="-")
    call("input_boolean", "turn_on", GRID); time.sleep(3.0); call("input_boolean", "turn_off", BOGUS); time.sleep(9)
    s = state(LOG)
    if "дані пішли" not in s:      # подивитись, на чому зупинився хід
        tr = ha.call({"type": "trace/list", "domain": "automation", "item_id": AID}).get("result") or []
        for t in tr[-2:]:
            print("     слід:", t.get("state"), t.get("script_execution"), t.get("last_step"), str(t.get("error"))[:120])
    check(s.count("спроба") == 1 and "дані пішли" in s, "хід: %s" % s[:120])
finally:
    try:
        delete("/api/config/automation/config/" + AID)
    except Exception as e:  # noqa: BLE001
        print("прибрати автоматизацію не вдалося:", e)
    for kind, hid in (("input_boolean", "tmp_grid"), ("input_boolean", "tmp_bogus"), ("input_text", "tmp_unfreeze_log")):
        r = ha.call({"type": kind + "/delete", kind + "_id": hid})
        if not r.get("success"):
            print("прибрати %s.%s не вдалося: %s" % (kind, hid, r.get("error")))
    time.sleep(1)
    left = [s["entity_id"] for s in rest("GET", "/api/states") if "tmp_grid" in s["entity_id"] or "tmp_bogus" in s["entity_id"] or "tmp_unfreeze" in s["entity_id"] or "tmp_breaker" in s["entity_id"]]
    print("тимчасового лишилось:", left or "нічого")
print("\nПІДСУМОК:", "усе гаразд" if not FAIL else "ЗБОЇ: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
