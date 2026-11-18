#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка сповіщень пральної машини (14.11) у самому HA на тимчасових копіях: замість машини — тимчасові поля, замість
сповіщення — запис тексту в тимчасове поле, хвилини замінено секундами. Справжню машину, її датчики й сповіщення не чіпає;
тимчасове прибирає за собою.
  [HA_URL=…] /usr/bin/python3 tools/tests/washer_cycle_live_test.py
Що має бути: програма циклу запам'ятовується; у помилці — код як на екрані машини (E4) і справжня програма, а не «Віджим»;
«Прання завершено» — зі справжньою програмою й лише після справжнього циклу (не при ввімкненні й не після «ввімкнули-вимкнули»)."""
import copy, json, os, sys, time, urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ha_ws
from ha_ws import HA, rest
sys.argv = [sys.argv[0]]
import mk_automations as M

ha = HA()
ON, ST, PR, ER, CY, OUT = ("input_boolean.tmp_wm_on", "input_text.tmp_wm_state", "input_text.tmp_wm_program", "input_text.tmp_wm_error",
                           "input_text.tmp_wm_cycle", "input_text.tmp_wm_out")
IDS = ["wm_cycle_keep", "wm_cycle_clear", "notify_washer_done", "notify_washer_error"]
FAIL = []


def helper(kind, hid, **kw):
    if hid not in {x["id"] for x in ha.call({"type": kind + "/list"})["result"]}:
        r = ha.call(dict({"type": kind + "/create", "name": hid}, **kw))
        assert r.get("success") and r["result"]["id"] == hid, r


def state(e):
    return rest("GET", "/api/states/" + e)["state"]


def put(e, v):
    if e.startswith("input_boolean."):
        rest("POST", "/api/services/input_boolean/turn_%s" % ("on" if v else "off"), {"entity_id": e})
    else:
        rest("POST", "/api/services/input_text/set_value", {"entity_id": e, "value": v})


def delete(path):
    req = urllib.request.Request(ha_ws.HA_URL + path, method="DELETE", headers={"Authorization": "Bearer " + ha_ws.token(), "User-Agent": ha_ws.UA})
    urllib.request.urlopen(req, timeout=30).read()


def check(cond, msg):
    print(("  ✓ " if cond else "  ✗ ") + msg, flush=True); (None if cond else FAIL.append(msg))


def shorten(node):
    """хвилини «for» → секунди"""
    if isinstance(node, dict):
        if isinstance(node.get("for"), dict) and "minutes" in node["for"]:
            node["for"] = {"seconds": node["for"]["minutes"]}
        for v in node.values():
            shorten(v)
    elif isinstance(node, list):
        for x in node:
            shorten(x)


def sends(node):
    """script.notify_send → запис тексту в тимчасове поле"""
    if isinstance(node, dict):
        if node.get("action") == "script.notify_send":
            d = node["data"]
            node.clear()
            node.update({"action": "input_text.set_value", "target": {"entity_id": OUT},
                         "data": {"value": "{{ (" + json.dumps(d["title"], ensure_ascii=False) + " ~ '|' ~ (" + json.dumps("", ensure_ascii=False) + ")) }}"}})
            node["data"]["value"] = "{% set m_ %}" + d["message"] + "{% endset %}{{ (" + json.dumps(d["title"], ensure_ascii=False) + " ~ '|' ~ m_)[:250] }}"
            return
        for v in node.values():
            sends(v)
    elif isinstance(node, list):
        for x in node:
            sends(x)


helper("input_boolean", "tmp_wm_on")
for h in ("tmp_wm_state", "tmp_wm_program", "tmp_wm_error", "tmp_wm_cycle", "tmp_wm_out"):
    helper("input_text", h, max=255)
made = []
try:
    for aid in IDS:
        a = copy.deepcopy(next(x for x in M.A if x["id"] == aid))
        txt = json.dumps(a, ensure_ascii=False)
        for old, new in (("binary_sensor.washing_machine_status", ON), ("sensor.wm_state", ST), ("sensor.wm_program", PR),
                         ("sensor.washing_machine_error", ER), (M.WM_CYCLE, CY)):
            txt = txt.replace(old, new)
        a = json.loads(txt)
        a["id"] = "tmp_" + aid
        a["alias"] = "Тимчасово: перевірка — " + a["alias"]
        # без вимикача сповіщень прання й без «не частіше раз на 30 хв» — перевіряємо саму логіку циклу
        a["conditions"] = [c for c in a["conditions"] if c != M.on("notify_washer") and c != M.COOLDOWN]
        shorten(a)
        sends(a)
        r = rest("POST", "/api/config/automation/config/" + a["id"], a)
        made.append(a["id"])
        assert r.get("result") == "ok", r
    time.sleep(2)
    put(ON, False); put(ST, "Вимкнена"); put(PR, "Віджим"); put(ER, "00"); put(CY, ""); put(OUT, "-")
    time.sleep(1)

    print("1. машину ввімкнули: на мить «Завершено», потім «Готова» — «Прання завершено» бути не має")
    put(ON, True); put(ST, "Завершено"); time.sleep(0.5); put(ST, "Готова"); time.sleep(2)
    check(state(OUT) == "-", "сповіщення немає (було: хибне «Прання завершено» при ввімкненні)")

    print("2. цикл «Бавовна»: 3 «хвилини» прання — програма запам'ятовується")
    put(PR, "Бавовна"); put(ST, "Прання"); time.sleep(5)
    check(state(CY) == "Бавовна", "програма циклу: «%s»" % state(CY))
    put(ST, "Полоскання"); time.sleep(4)
    check(state(CY) == "Бавовна", "після зміни етапу — та сама: «%s»" % state(CY))

    print("3. помилка E4: машина сама ставить програму «Віджим» — у сповіщенні мають бути E4 і «Бавовна»")
    put(ER, "8000000000000"); put(PR, "Віджим"); put(ST, "Помилка E4 — машина не набирає воду"); time.sleep(3)
    out = state(OUT)
    print("     " + out)
    check("Код E4 — машина не набирає воду" in out and "кран" in out, "код як на екрані машини й порада")
    check("8000000000000" not in out, "числа застосунку hOn у тексті немає")
    check("Програма «Бавовна»" in out, "програма — справжня, не «Віджим»")
    time.sleep(3)
    check(state(CY) == "Бавовна", "під час помилки програму циклу не затерто: «%s»" % state(CY))

    print("4. помилку прибрали, цикл дійшов до кінця: «Готова» (програма знову «Віджим») → «Завершено»")
    put(ER, "00"); put(PR, "Бавовна"); put(ST, "Полоскання"); time.sleep(1); put(ST, "Віджим"); time.sleep(4)
    put(OUT, "-"); put(PR, "Віджим"); put(ST, "Готова"); time.sleep(0.5); put(ST, "Завершено"); time.sleep(2)
    out = state(OUT)
    print("     " + out)
    check("Прання завершено" in out and "Програму «Бавовна» завершено" in out, "«Прання завершено» зі справжньою програмою")
    check(state(CY) == "", "програму циклу забуто («%s»)" % state(CY))

    print("5. машина вимкнулась — другого «завершено» бути не має")
    put(OUT, "-"); put(ON, False); put(ST, "Вимкнена"); time.sleep(3)
    check(state(OUT) == "-", "сповіщення немає")

    print("6. ввімкнули й вимкнули без прання — «Прання завершено» бути не має")
    put(ON, True); put(ST, "Готова"); time.sleep(2); put(ON, False); put(ST, "Вимкнена"); time.sleep(3)
    check(state(OUT) == "-", "сповіщення немає (було: «завершено… нуль кіловат-годин»)")

    print("7. цикл без сповіщення «завершено» (машину просто вимкнули посеред прання): програма забувається після вимкнення")
    put(ON, True); put(PR, "Сорочки"); put(ST, "Прання"); time.sleep(5)
    check(state(CY) == "Сорочки", "програма циклу: «%s»" % state(CY))
    put(OUT, "-"); put(ON, False); put(ST, "Вимкнена"); time.sleep(1.6)
    out = state(OUT)
    check("Програму «Сорочки» завершено" in out, "вимкнулась після справжнього циклу — «завершено» з програмою «Сорочки»: %s" % out[:60])
    time.sleep(2.5)
    check(state(CY) == "", "програму циклу забуто («%s»)" % state(CY))
finally:
    for aid in made:
        try:
            delete("/api/config/automation/config/" + aid)
        except Exception as err:  # noqa: BLE001
            print("не прибрано", aid, err)
    for kind, hid in (("input_boolean", "tmp_wm_on"), ("input_text", "tmp_wm_state"), ("input_text", "tmp_wm_program"), ("input_text", "tmp_wm_error"),
                      ("input_text", "tmp_wm_cycle"), ("input_text", "tmp_wm_out")):
        r = ha.call({"type": kind + "/delete", kind + "_id": hid})
        if not r.get("success"):
            print("не прибрано", hid, r.get("error"))
print("\nпідсумок: %s" % ("усе як має бути" if not FAIL else "НЕ ТАК: " + "; ".join(FAIL)))
sys.exit(1 if FAIL else 0)
