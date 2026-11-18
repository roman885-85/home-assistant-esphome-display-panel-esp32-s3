#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Споживання за 7 діб для сторінки панелі (09.11, Р5: «статистика споживання за день/тиждень графіком — на екрані»):
input_text.panel_energy_days = «Пн:12.7:9.6:3.1:09.11;Вт:…» (день тижня; спожито всього, з них з мережі й від батареї,
кВт·год; дата — 10.11 для картки дня на панелі; останній — сьогодні досі). 09.11 власник: «нужен график потребления который покажет не только общее потребление но и
отдельно от батареи» — «з мережі» тепер мережа → дім (без заряду батареї), «від батареї» — батарея → дім; разом = усе. Автомат panel_energy_days — щочверті години й після запуску HA, довга статистика (recorder.get_statistics, лише читання).
  /usr/bin/python3 tools/mk_energy_days.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws

ha = ha_ws.HA()
if not any(i["id"] == "panel_energy_days" for i in ha.call({"type": "input_text/list"})["result"]):
    r = ha.call({"type": "input_text/create", "name": "panel_energy_days", "max": 255, "icon": "mdi:chart-bar"})
    print("input_text.panel_energy_days:", r.get("success"))
    reg = {e["entity_id"]: e for e in ha.call({"type": "config/entity_registry/list"})["result"]}
    if "input_text.panel_energy_days" in reg:
        ha.call({"type": "config/entity_registry/update", "entity_id": "input_text.panel_energy_days", "name": "Панель: споживання за 7 діб"})

DAYS = "['Пн','Вт','Ср','Чт','Пт','Сб','Нд']"
AUTO = {
    "alias": "Панель: споживання за 7 діб",
    "description": "Для сторінки «Споживання» на панелі: щочверті години — підсумки за 7 діб (усе спожите, з мережі, від батареї) у input_text.panel_energy_days.",
    "mode": "single",
    "triggers": [{"trigger": "time_pattern", "minutes": "/15"}, {"trigger": "homeassistant", "event": "start"}],
    "conditions": [],
    "actions": [
        {"variables": {"t0": "{{ (now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=6)).isoformat() }}"}},
        {"action": "recorder.get_statistics", "response_variable": "es", "continue_on_error": True,
         "data": {"statistic_ids": ["sensor.house_energy", "sensor.grid_to_home_energy", "sensor.battery_to_home_energy"], "period": "day", "types": ["change"],
                  "start_time": "{{ t0 }}"}},
        {"action": "input_text.set_value", "target": {"entity_id": "input_text.panel_energy_days"},
         "data": {"value": "{% set S = es.statistics if es is defined and es and es.statistics is defined else {} %}"
                           "{% set H = S.get('sensor.house_energy', []) %}{% set G = S.get('sensor.grid_to_home_energy', []) %}{% set B = S.get('sensor.battery_to_home_energy', []) %}"
                           "{% set D = " + DAYS + " %}{% set ns = namespace(o=[]) %}"
                           "{% for k in range(6, -1, -1) %}{% set d = (now() - timedelta(days=k)).date() %}"
                           "{% set hv = namespace(v=none, g=none, b=none) %}"
                           "{% for x in H %}{% if as_local(as_datetime(x.start)).date() == d and x.change is number %}{% set hv.v = x.change %}{% endif %}{% endfor %}"
                           "{% for x in G %}{% if as_local(as_datetime(x.start)).date() == d and x.change is number %}{% set hv.g = x.change %}{% endif %}{% endfor %}"
                           "{% for x in B %}{% if as_local(as_datetime(x.start)).date() == d and x.change is number %}{% set hv.b = x.change %}{% endif %}{% endfor %}"
                           "{% set ns.o = ns.o + [D[d.weekday()] ~ ':' ~ (('%.1f' % hv.v) if hv.v is not none else '') ~ ':' ~ (('%.1f' % hv.g) if hv.g is not none else '') ~ ':' ~ (('%.1f' % hv.b) if hv.b is not none else '') ~ ':' ~ d.strftime('%d.%m')] %}"
                           "{% endfor %}{{ ns.o | join(';') }}"},
         "continue_on_error": True},
    ],
}
print("автомат:", ha_ws.rest("POST", "/api/config/automation/config/panel_energy_days", AUTO))
