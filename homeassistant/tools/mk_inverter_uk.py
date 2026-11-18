#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Інвертор українською (Т140, 15.11.2026; власник на питання «Перевести и английские значения инвертора (Mains, Idle,
PV Priority)?»: «Да, переведи»).

Стани й варіанти дає інтеграція eybond_local англійською («Mains», «Idle», «Solar-Utility-Battery (SUB)», «PV Priority»…).
Саму інтеграцію не чіпаємо (з HACS — оновлення перезапише), а робимо шаблонні помічники HA поверх неї — так само, як уже
зроблений вибір «На батарею, В» (select.inv_set_back_to_battery):
  • датчики-переклади для показу (сторінка «Енергія», «Стан інвертора»): режим роботи, що живить дім, пріоритети, тип
    батареї, режим виходу;
  • вибори з українськими варіантами (сторінка «Інвертор»): обраний варіант іде в справжній вибір інвертора англійською.
Невідоме значення (якого нема в словнику) показується як є — краще англійське, ніж нічого; словник — тут, у MAPS.
Значення «Живить дім» — з коду інтеграції (drivers/smg.py, _load_supply_state), режими й типи батареї — з її каталогів
протоколів (protocol_catalogs), варіанти виборів — з атрибута options самих сутностей.

  /usr/bin/python3 tools/mk_inverter_uk.py [--check]      (--check — лише відрендерити шаблони, нічого не створювати)
Повторний запуск оновлює шаблони наявних помічників (за назвою), нових не плодить."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, rest, rest_text

P = "anenji_4200_protocol_1_"
MAPS = {
    "mode": {"Power On": "Увімкнення", "Standby": "Очікування", "Mains": "Від мережі", "Line": "Від мережі",
             "Off-Grid": "Від батареї", "Battery": "Від батареї", "Bypass": "Напряму від мережі (байпас)", "Fault": "Аварія",
             "Charging": "Заряджання", "Shutdown": "Вимкнено", "Power Saving": "Економія енергії", "Unknown": "Невідомо"},
    "load": {"Idle": "Без навантаження", "Utility": "Мережа", "Utility Bypass": "Мережа напряму (байпас)",
             "Utility + PV": "Мережа й сонце", "Utility + Battery": "Мережа й батарея",
             "Utility + PV + Battery": "Мережа, сонце й батарея", "PV": "Сонце", "PV + Battery": "Сонце й батарея",
             "Battery": "Батарея", "Inverter": "Інвертор", "Unknown": "Невідомо"},
    "out_prio": {"Utility First (UTI)": "Спершу мережа (UTI)", "Solar First (SOL)": "Спершу сонце (SOL)",
                 "Solar-Battery-Utility (SBU)": "Сонце, батарея, мережа (SBU)",
                 "Solar-Utility-Battery (SUB)": "Сонце, мережа, батарея (SUB)"},
    "chg_prio": {"Utility Priority": "Спершу мережа", "PV Priority": "Спершу сонце", "PV and Utility": "Сонце й мережа разом",
                 "PV Only": "Лише сонце"},
    "in_range": {"Appliances": "Побутові прилади (APL)", "UPS": "ДБЖ (UPS)", "Generator": "Генератор"},
    "turn_on": {"Local and Remote": "Кнопкою й дистанційно", "Local Only": "Лише кнопкою", "Remote Only": "Лише дистанційно"},
    "buzzer": {"Beeps Off": "Вимкнено", "Beeps On": "Увімкнено", "Mute When Input Source Changes": "Тихо при зміні джерела",
               "Beeps Only In Fault Mode": "Лише при аварії"},
    "out_mode": {"Single": "Один інвертор", "Parallel": "Паралельно", "3 Phase-P1": "3 фази: P1", "3 Phase-P2": "3 фази: P2",
                 "3 Phase-P3": "3 фази: P3", "Split-Phase-P1": "Розщеплена фаза: P1", "Split-Phase-P2": "Розщеплена фаза: P2"},
    "bat_type": {"AGM": "AGM (свинцева)", "FLD": "Кислотна (FLD)", "Flooded": "Кислотна (FLD)", "USER": "Своя (USER)",
                 "User": "Своя (USER)", "Li1": "Літієва Li1", "Li2": "Літієва Li2", "Li3": "Літієва Li3", "Li4": "Літієва Li4",
                 "LiB": "Літієва (LiB)", "Lithium": "Літієва"},
    # логер (колектор EyeBond) — приймач у HA; значення з коду інтеграції
    "logger": {"listening": "Чекає логер", "connected": "На зв'язку", "disconnected": "Не на зв'язку", "idle": "Простій",
               "starting": "Запуск", "error": "Помилка"},
}
# (сутність-переклад, назва, джерело, словник)
SENSORS = [
    ("sensor.inv_mode_uk", "Інвертор: режим роботи", "sensor." + P + "operating_mode", "mode"),
    ("sensor.inv_load_supply_uk", "Інвертор: живить дім", "sensor." + P + "load_supply", "load"),
    ("sensor.inv_output_priority_uk", "Інвертор: пріоритет виходу (стан)", "sensor." + P + "output_source_priority", "out_prio"),
    ("sensor.inv_charge_priority_uk", "Інвертор: пріоритет заряду (стан)", "sensor." + P + "charge_source_priority", "chg_prio"),
    ("sensor.inv_battery_type_uk", "Інвертор: тип батареї (стан)", "sensor." + P + "battery_type", "bat_type"),
    ("sensor.inv_output_mode_uk", "Інвертор: режим виходу (стан)", "sensor." + P + "output_mode", "out_mode"),
    ("sensor.inv_logger_status_uk", "Логер інвертора: стан", "sensor.collector_pn_e50000254566842481_collector_listener_status", "logger"),
]
SELECTS = [
    ("select.inv_set_output_priority", "Інвертор: пріоритет виходу", "select." + P + "output_source_priority", "out_prio"),
    ("select.inv_set_charge_priority", "Інвертор: пріоритет заряду", "select." + P + "charge_source_priority", "chg_prio"),
    ("select.inv_set_input_range", "Інвертор: вхідна напруга", "select." + P + "input_voltage_range", "in_range"),
    ("select.inv_set_turn_on_mode", "Інвертор: спосіб увімкнення", "select." + P + "turn_on_mode", "turn_on"),
    ("select.inv_set_buzzer", "Інвертор: звук", "select." + P + "buzzer_mode", "buzzer"),
    ("select.inv_set_output_mode", "Інвертор: режим виходу", "select." + P + "output_mode", "out_mode"),
    ("select.inv_set_battery_type", "Інвертор: тип батареї", "select." + P + "battery_type", "bat_type"),
]


def jmap(d):
    return json.dumps(d, ensure_ascii=False)


def state_tpl(src, key):
    """Переклад стану; невідоме — як є; немає даних — порожньо (помічник стане «невідомо»)."""
    return ("{%- set M = " + jmap(MAPS[key]) + " -%}{%- set v = states('" + src + "') -%}"
            "{%- if v in ['unknown', 'unavailable', 'none', ''] -%}{{ none }}{%- else -%}{{ M.get(v, v) }}{%- endif -%}")


def options_tpl(src, key):
    return ("{%- set M = " + jmap(MAPS[key]) + " -%}{%- set ns = namespace(o=[]) -%}"
            "{%- for x in (state_attr('" + src + "', 'options') or []) -%}{%- set ns.o = ns.o + [M.get(x, x)] -%}{%- endfor -%}"
            "{{ ns.o }}")


def select_action(src, key):
    # назад: український варіант → англійський варіант інтеграції (кілька англійських на один український — береться той,
    # що є серед варіантів самої сутності)
    back = ("{%- set M = " + jmap(MAPS[key]) + " -%}{%- set ns = namespace(o=option) -%}"
            "{%- for x in (state_attr('" + src + "', 'options') or []) -%}{%- if M.get(x, x) == option -%}{%- set ns.o = x -%}"
            "{%- endif -%}{%- endfor -%}{{ ns.o }}")
    return [{"action": "select.select_option", "target": {"entity_id": src}, "data": {"option": back}}]


def device_of(ha, entity_id):
    r = ha.call({"type": "config/entity_registry/get", "entity_id": entity_id})
    return (r.get("result") or {}).get("device_id")


def entries(ha):
    return {e["title"]: e for e in ha.call({"type": "config_entries/get", "domain": "template"})["result"]}


def upsert(ha, have, kind, eid, name, data):
    if name in have:
        entry = have[name]["entry_id"]
        f = rest("POST", "/api/config/config_entries/options/flow", {"handler": entry, "show_advanced_options": True})
        r = rest("POST", "/api/config/config_entries/options/flow/" + f["flow_id"], data)
        how = "оновлено" if r.get("type") == "create_entry" else "НЕ оновлено: " + str(r)[:200]
    else:
        f = rest("POST", "/api/config/config_entries/flow", {"handler": "template", "show_advanced_options": True})
        rest("POST", "/api/config/config_entries/flow/" + f["flow_id"], {"next_step_id": kind})
        r = rest("POST", "/api/config/config_entries/flow/" + f["flow_id"], dict(data, name=name))
        if r.get("type") != "create_entry":
            print("✗", name, "не створено:", str(r)[:300])
            return
        entry = r["result"]["entry_id"]
        how = "створено"
    ents = [e for e in ha.call({"type": "config/entity_registry/list"})["result"] if e.get("config_entry_id") == entry]
    if ents and ents[0]["entity_id"] != eid:
        u = ha.call({"type": "config/entity_registry/update", "entity_id": ents[0]["entity_id"], "new_entity_id": eid})
        how += ", ід " + (eid if u.get("success") else "НЕ змінено: " + str(u)[:120])
    print("%s — %s (%s)" % (name, how, eid))


def main():
    check = "--check" in sys.argv
    for eid, name, src, key in SENSORS:
        print("%-40s %-30s → %s" % (name, rest("GET", "/api/states/" + src)["state"], rest_text("POST", "/api/template", {"template": state_tpl(src, key)})))
    for eid, name, src, key in SELECTS:
        o = rest_text("POST", "/api/template", {"template": options_tpl(src, key)})
        print("%-40s %-30s → %s | %s" % (name, rest("GET", "/api/states/" + src)["state"], rest_text("POST", "/api/template", {"template": state_tpl(src, key)}), o))
    if check:
        return
    ha = HA()
    dev = device_of(ha, "select." + P + "output_source_priority")
    have = entries(ha)
    for eid, name, src, key in SENSORS:
        data = {"state": state_tpl(src, key)}
        if dev:
            data["device_id"] = dev
        upsert(ha, have, "sensor", eid, name, data)
    for eid, name, src, key in SELECTS:
        data = {"state": state_tpl(src, key), "options": options_tpl(src, key), "select_option": select_action(src, key)}
        if dev:
            data["device_id"] = dev
        upsert(ha, have, "select", eid, name, data)


if __name__ == "__main__":
    main()
