#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка логіки автоматизації «BMS пропала / на зв'язку» (Т119) у самому HA на тимчасовій копії: ті самі тригери, умова
й дії, але замість BMS — тимчасовий перемикач, замість сповіщення — запис у тимчасове поле, відліки 3 с і 2 с замість
15 хв і 1 хв. Справжню автоматизацію, BMS і сповіщення не чіпає; усе тимчасове прибирає за собою.
  [HA_URL=…] /usr/bin/python3 tools/tests/bms_link_live_test.py"""
import copy, json, os, sys, time, urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ha_ws
from ha_ws import HA, rest
sys.argv = [sys.argv[0]]
import mk_automations as M

ha = HA()
SRC, MARK, LOG = "input_boolean.tmp_bms_online", "input_boolean.tmp_bms_mark", "input_text.tmp_bms_log"
AID = "tmp_bms_link_test"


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


helper("input_boolean", "tmp_bms_online"); helper("input_boolean", "tmp_bms_mark"); helper("input_text", "tmp_bms_log", max=255)
try:
    a = copy.deepcopy(next(x for x in M.A if x["id"] == "notify_bms_link"))
    txt = json.dumps(a, ensure_ascii=False).replace("binary_sensor.jk_bms_online_status", SRC).replace(M.BMS_MARK, MARK)
    a = json.loads(txt)
    a["id"] = AID; a["alias"] = "Тимчасово: перевірка логіки BMS (Т119)"
    a["conditions"] = [c for c in a["conditions"] if c.get("entity_id") != "input_boolean.notify_system"]
    for t in a["triggers"]:
        t["for"] = {"seconds": 2 if t["id"] == "up" else 3}
    send = a["actions"][1]
    assert send["action"] == "script.notify_send", send
    a["actions"][1] = {"action": "input_text.set_value", "target": {"entity_id": LOG},
                       "data": {"value": "{{ trigger.id }}|{{ now().strftime('%S') }}|" + send["data"]["message"]}}
    call("input_boolean", "turn_off", SRC); call("input_boolean", "turn_off", MARK); call("input_text", "set_value", LOG, value="-")
    print("тимчасова автоматизація:", rest("POST", "/api/config/automation/config/" + AID, a))
    time.sleep(2)
    print("1. «на зв'язку» без попередньої втрати (як після перезапуску HA) — мовчати")
    call("input_boolean", "turn_on", SRC); time.sleep(4)
    check(state(LOG) == "-" and state(MARK) == "off", "сповіщення немає")
    print("2. втрата 3 с (замість 15 хв) — одне сповіщення, пам'ять увімкнено")
    call("input_boolean", "turn_off", SRC); time.sleep(5)
    s = state(LOG)
    check(s.startswith("down|") and "Понад 15 хв немає даних від BMS" in s and state(MARK) == "on", "сказано: %s" % s[8:90])
    print("3. «перепідключення» (на мить є — знову немає) і ще 3 с — НЕ повторювати")
    call("input_text", "set_value", LOG, value="-")
    call("input_boolean", "turn_on", SRC); time.sleep(0.5); call("input_boolean", "turn_off", SRC); time.sleep(5)
    check(state(LOG) == "-" and state(MARK) == "on", "повтору немає")
    print("4. BMS повернулась на 2 с (замість 1 хв) — «на зв'язку», пам'ять вимкнено")
    call("input_boolean", "turn_on", SRC); time.sleep(4)
    s = state(LOG)
    check(s.startswith("up|") and "Заряд тепер рахує BMS" in s and state(MARK) == "off", "сказано: %s" % s[6:80])
    print("5. нова втрата — знову одне сповіщення")
    call("input_text", "set_value", LOG, value="-")
    call("input_boolean", "turn_off", SRC); time.sleep(5)
    check(state(LOG).startswith("down|") and state(MARK) == "on", "сказано")
finally:
    try:
        delete("/api/config/automation/config/" + AID)
    except Exception as e:  # noqa: BLE001
        print("прибрати автоматизацію не вдалося:", e)
    for kind, hid in (("input_boolean", "tmp_bms_online"), ("input_boolean", "tmp_bms_mark"), ("input_text", "tmp_bms_log")):
        r = ha.call({"type": kind + "/delete", kind + "_id": hid})
        if not r.get("success"):
            print("прибрати %s.%s не вдалося: %s" % (kind, hid, r.get("error")))
    time.sleep(1)
    left = [s["entity_id"] for s in rest("GET", "/api/states") if "tmp_bms" in s["entity_id"]]
    print("тимчасового лишилось:", left or "нічого")
print("\nПІДСУМОК:", "усе гаразд" if not FAIL else "ЗБОЇ: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
