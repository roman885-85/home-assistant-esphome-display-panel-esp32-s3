#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Шаблони потужності й струму батареї (sensor.inv_battery_power, sensor.inv_battery_current) — з одного джерела.

13.11, власник: «при работе без сигнала бмс отображение потребления отображается не правильно … написано что инвертор
отдает 137 ват а дом потребляет 43 — это абсурд». Коли BMS не на зв'язку (панель-міст далеко від батареї або не вдома),
потужність батареї бралась із датчика самого інвертора, а він бреше (заміри за 9,5 доби, 9632 моменти, де є й BMS, і
інвертор — tools/bms_vs_inverter.py):
  • від батареї (Off-Grid) завищує розряд у середньому на 47–49 Вт (при 45 Вт навантаження — 138 Вт замість 82);
    похибка понад 25 Вт — у 94 % моментів;
  • на мережі занижує заряд на ~80 Вт (показує 0 Вт при справжніх 90, 35 → 123, 70 → 151 …), а в спокої показує −35/−70 Вт.
Заміна без BMS:
  • від батареї: розряд = 36,2 + 0,9598·L + 0,0000944·L² (L — навантаження на виході інвертора; 36 Вт — власне споживання
    інвертора; σ = 10 Вт, понад 25 Вт — у 1,9 % моментів), але не далі ніж на 60 Вт від показу інвертора з поправкою +49 Вт
    (страховка, якщо щось піде не за моделлю — напр., датчик навантаження застряг);
  • на мережі: від'ємний показ (−80…0) — спокій, 0 Вт; нуль і додатний — заряд = 82,3 + 0,964 × показ (σ = 18 Вт).
Струм без BMS — та сама потужність ÷ напруга батареї (одне джерело правди; раніше — сирий струм інвертора, зсунутий на ~2 А).

  /usr/bin/python3 tools/mk_battery_templates.py            # записати файли в templates/
  перевірка на записах:  tools/battery_tpl_check.py           викладка:  tools/set_template.py (рядки нижче друкуються)"""
import io, os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "templates")

POWER_MACRO = """{%- macro est(b, v, mode, grid, l) -%}
{%- if is_number(b) and -6000 <= b | float <= 3500 -%}{{ (b | float) | round(0) | int }}
{%- elif is_number(v) and -6000 <= v | float <= 3500 -%}
{%- set p = v | float -%}
{%- if mode == 'Off-Grid' -%}
{%- set c = [p + 49, 0] | min -%}
{%- if is_number(l) -%}
{%- set w = l | float -%}
{%- set m = -(36.2 + 0.9598 * w + 0.0000944 * w * w) -%}
{{ ([[[m, c - 60] | max, c + 60] | min, 0] | min) | round(0) | int }}
{%- else -%}{{ c | round(0) | int }}{%- endif -%}
{%- elif grid -%}
{%- if -80 < p < 0 -%}0{%- elif p >= 0 -%}{{ ([82.3 + 0.964 * p, 3500] | min) | round(0) | int }}{%- else -%}{{ p | round(0) | int }}{%- endif -%}
{%- else -%}{{ p | round(0) | int }}{%- endif -%}
{%- endif -%}
{%- endmacro -%}
"""
POWER_CALL = ("est(states('sensor.jk_bms_power'), states('sensor.anenji_4200_protocol_1_battery_power'), "
              "states('sensor.anenji_4200_protocol_1_operating_mode'), is_state('binary_sensor.grid_available', 'on'), "
              "states('sensor.inverter_load_power')) | trim")
POWER_DOC = """{#- Перевірена потужність батареї, Вт (+ заряд, − розряд). Насамперед — BMS (струм × напруга, точно).
    Без BMS (панель-міст далеко від батареї чи не вдома) — НЕ сирий показ інвертора: його датчик струму бреше (9,5 доби
    записів, tools/bms_vs_inverter.py, 13.11): від батареї завищує розряд на ~49 Вт (138 Вт замість 82 при 45 Вт
    навантаження — «инвертор отдает 137 ват а дом потребляет 43 — это абсурд»), на мережі занижує заряд на ~80 Вт.
    Від батареї: розряд = 36,2 + 0,9598·L + 0,0000944·L² (L — навантаження на виході інвертора), у межах ±60 Вт від показу
    інвертора з поправкою +49 Вт. На мережі: −80…0 — спокій (0 Вт), від нуля — заряд = 82,3 + 0,964 × показ.
    Межі −6000…3500. Файл створює tools/mk_battery_templates.py — правити там. -#}
"""
CURRENT_MACRO = """{%- macro cur(b, p, u, raw, mode, grid) -%}
{%- if is_number(b) and -250 <= b | float <= 150 -%}{{ (b | float) | round(1) }}
{%- elif is_number(p) and is_number(u) and u | float > 15 -%}{{ (p | float / u | float) | round(1) }}
{%- elif is_number(raw) and -250 <= raw | float <= 150 -%}
{%- set i = raw | float -%}
{%- if grid and mode != 'Off-Grid' and -3.0 < i < 0 -%}0.0{%- else -%}{{ i }}{%- endif -%}
{%- endif -%}
{%- endmacro -%}
"""
CURRENT_CALL = ("cur(states('sensor.jk_bms_current'), states('sensor.inv_battery_power'), states('sensor.inv_battery_voltage'), "
                "states('sensor.anenji_4200_protocol_1_battery_current'), states('sensor.anenji_4200_protocol_1_operating_mode'), "
                "is_state('binary_sensor.grid_available', 'on')) | trim")
CURRENT_DOC = """{#- Перевірений струм батареї, А (+ заряд, − розряд). Насамперед — BMS (шунт, точний). Без BMS — перевірена
    потужність батареї (sensor.inv_battery_power: оцінка за навантаженням, див. valid_battery_power.j2) ÷ напруга батареї:
    сирий струм інвертора зсунутий на ~2 А (13.11). Сирий струм — лише якщо немає ні BMS, ні потужності чи напруги; тоді на
    мережі −3,0…0 А — похибка датчика, 0. Межі −250…150. Файл створює tools/mk_battery_templates.py — правити там. -#}
"""


def state(doc, macro, call):
    return doc + macro + "{%- set r = " + call + " -%}\n{{ r if r != '' else 0 }}\n"


def avail(name, macro, call):
    return ("{#- Доступність для sensor.%s: той самий розрахунок дав значення (є BMS або показ інвертора). "
            "Файл створює tools/mk_battery_templates.py. -#}\n" % name) + macro + "{{ (" + call + ") != '' }}\n"


FILES = {
    "valid_battery_power.j2": state(POWER_DOC, POWER_MACRO, POWER_CALL),
    "avail/valid_battery_power.j2": avail("inv_battery_power", POWER_MACRO, POWER_CALL),
    "valid_battery_current.j2": state(CURRENT_DOC, CURRENT_MACRO, CURRENT_CALL),
    "avail/valid_battery_current.j2": avail("inv_battery_current", CURRENT_MACRO, CURRENT_CALL),
}

if __name__ == "__main__":
    for name, text in FILES.items():
        io.open(os.path.join(ROOT, name), "w", encoding="utf-8").write(text)
        print("templates/%s — %d знаків" % (name, len(text)))
    print("\nвикласти:\n  tools/set_template.py sensor.inv_battery_power templates/valid_battery_power.j2 templates/avail/valid_battery_power.j2\n"
          "  tools/set_template.py sensor.inv_battery_current templates/valid_battery_current.j2 templates/avail/valid_battery_current.j2")
