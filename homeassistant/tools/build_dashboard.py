# -*- coding: utf-8 -*-
"""Нова головна панель «Огляд» (секції, українською). Пише dashboards/ogliad.json; з --save зберігає в HA."""
import json, os, sys
import breaker_jinja as BJ
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
INV = "sensor.anenji_4200_protocol_1_"
ALARM = "binary_sensor.m_dnipro_ta_dniprovska_teritorialna_gromada_"
def tile(entity, name=None, icon=None, **kw):
    c = {"type": "tile", "entity": entity}
    if name: c["name"] = name
    if icon: c["icon"] = icon
    c.update(kw)
    return c
def heading(text, icon=None):
    c = {"type": "heading", "heading": text}
    if icon: c["icon"] = icon
    return c
def full(card):
    card["grid_options"] = {"columns": "full"}
    return card
def section(*cards, span=None):
    """Секція; span=2 — на дві колонки (у секції тоді 24 стовпчики: картки з cols(…, 12) стають поруч).
    06.11 власник: «из-за размера некоторых панелей появляются огромные разрывы» — високі секції поруч із низькими
    лишали порожнечу; тепер найвищі — на всю ширину, решта — парами схожої висоти."""
    sec = {"type": "grid", "cards": list(cards)}
    if span: sec["column_span"] = span
    return sec
def cols(card, n):
    card["grid_options"] = {"columns": n}
    return card
# Плитки з одиницею за величиною (власник 03.11: «вместо 1000 вт — 1 кВт, вместо 24 часа — 1 день»): штатна плитка HA
# завжди пише «2134 W» і «54г і 46х». Mushroom-template (HACS piitaya/lovelace-mushroom) виглядає як плитка, текст —
# із шаблону; дотик — звичайне вікно датчика з графіком. Самі датчики лишаються у Вт / с / хв (на них тримаються
# шаблони, голос і панель).
FMT_W = ("{% set v = states(entity) %}{% if is_number(v) %}{% set v = v | float %}"
         "{{ (('%.2f' % (v / 1000)).replace('.', ',') ~ ' кВт') if v | abs >= 1000 else ((v | round(0) | int) ~ ' Вт') }}"
         "{% else %}—{% endif %}")
# Тривалість — як на панелі (panel_anim.h fmt_dur): «2 д 7 год» (години округлені), «11 год», «5 год 12 хв», «47 хв»
JDUR = "{% set mm = MINS %}{% set dd = mm // 1440 %}{% set hh = ((mm % 1440) + 30) // 60 %}{% if hh == 24 %}{% set dd = dd + 1 %}{% set hh = 0 %}{% endif %}{{ (dd ~ ' д' ~ ((' ' ~ hh ~ ' год') if hh else '')) if (mm >= 1440 or (mm + 30) // 60 >= 24) else ((((mm + 30) // 60) ~ ' год') if mm >= 600 else ((mm // 60 ~ ' год' ~ ((' ' ~ mm % 60 ~ ' хв') if mm % 60 else '')) if mm >= 60 else (mm ~ ' хв'))) }}"
def jdur(minutes_expr):
    return JDUR.replace("MINS", minutes_expr)
def fmt_dur(sec_per_unit):
    return ("{% set v = states(entity) %}{% if is_number(v) %}" + jdur("(v | float * " + str(sec_per_unit) + " / 60) | round(0) | int")
            + "{% else %}—{% endif %}")
def mtile(entity, name, icon, secondary):
    return {"type": "custom:mushroom-template-card", "entity": entity, "primary": name, "secondary": secondary,
            "icon": icon, "color": "blue", "tap_action": {"action": "more-info"}}
def utile(entity, name, icon, unit, dec=1):
    """15.11 (Т144, власник: «переведи и единицы измерения инвертора»): значення з українською одиницею — «25,1 В»,
    «50 Гц». Одиницю самої сутності не міняємо: датчики з класом напруги/струму ведуть статистику."""
    fmt = ("{% set v = states(entity) %}{% if is_number(v) %}{{ ('%." + str(dec) + "f' % (v | float)) | replace('.', ',') }} " + unit +
           "{% else %}—{% endif %}")
    return mtile(entity, name, icon, fmt)
def ptile(entity, name, icon="mdi:flash"):
    """Потужність: «116 Вт», «2,13 кВт»."""
    return mtile(entity, name, icon, FMT_W)
def dtile(entity, name, icon, sec_per_unit):
    """Тривалість: «47 хв», «5 год 12 хв», «2 д 7 год»."""
    return mtile(entity, name, icon, fmt_dur(sec_per_unit))

flow = full({
    "type": "custom:sunsynk-power-flow-card", "cardstyle": "lite", "show_solar": False, "show_battery": True, "show_grid": True,
    "decimal_places": 1, "dynamic_line_width": True,
    "inverter": {"model": "powmr", "modern": False, "colour": "grey", "autarky": "no", "auto_scale": True},
    "battery": {"energy": 0, "show_remaining_energy": False, "shutdown_soc": 1, "hide_soc": True, "invert_power": True, "show_absolute": True,
                "colour": "pink", "show_daily": False, "max_power": 2500},   # «| 1 %» (поріг) сховано; заряд без мінуса
    # energy 0: картка сама рахує «час до 1 %» за миттєвою потужністю й показувала інше, ніж «До відключення» над нею
    # (2 д 12 год проти 2 д 6 год) — тепер час і запас лише з нашої оцінки (уставка відключення, середнє за 10 хв)
    # дім — уся квартира з автомата на вводі (Tuya Local, наживо), а не лише вихід інвертора (його показує плитка
    # «Навантаження інвертора»): власник 03.11 «потребления дома - 0?». Окремий блок «негарантованого» навантаження
    # стиль lite не малює, тож квартира — це «дім» картки.
    "load": {"show_daily": False, "show_aux": False, "essential_name": "Квартира"},
    "grid": {"show_daily_buy": False, "show_nonessential": False, "invert_grid": False},
    "entities": {
        "battery_soc_184": "sensor.battery_soc", "battery_power_190": "sensor.inv_battery_power",
        "battery_voltage_183": "sensor.inv_battery_voltage", "battery_current_191": "sensor.inv_battery_current",
        "essential_power": "sensor.house_power", "grid_ct_power_172": "sensor.grid_import_power",
        "grid_connected_status_194": "binary_sensor.grid_available", "inverter_voltage_154": "sensor.inv_output_voltage",
        "load_frequency_192": INV + "output_frequency", "dc_transformer_temp_90": INV + "dcdc_temperature",
        "radiator_temp_91": INV + "inverter_temperature"}})

author_card = full({
    "type": "custom:eybond-local-card", "device": "0e41f14675018d89ad8c1e49e1a35596", "name": "Інвертор Anenji 4200",
    # графіки картки вимкнено (06.11): з ними картка вдвічі вища за сусідню схему потоків — порожнеча праворуч; графіки є в
    # «Графіках батареї» і в «Домі» («Квартира, 24 год»)
    "show_power_flow": True, "show_charts": False, "show_pv": False, "show_grid": True, "show_battery": True,
    "weather_entity": "weather.forecast_home_assistant",
    "entity_overrides": {
        "output_power": "sensor.house_power", "battery_percent": "sensor.battery_soc",
        "battery_power": "sensor.inv_battery_power", "battery_voltage": "sensor.inv_battery_voltage",
        "grid_power": "sensor.grid_import_power", "grid_voltage": "sensor.inv_grid_voltage",
        "grid_to_home_power": "sensor.flow_grid_to_home", "battery_to_home_power": "sensor.flow_battery_to_home",
        "grid_to_battery_power": "sensor.flow_grid_to_battery",
        "load_energy_today": "sensor.house_energy_today",
        "battery_charge_energy_today": "sensor.battery_charge_energy_today",
        "battery_discharge_energy_today": "sensor.battery_discharge_energy_today",
        "grid_import_energy_today": "sensor.grid_import_energy_today",
        "grid_to_home_today": "sensor.grid_to_home_energy_today",
        "battery_to_home_today": "sensor.battery_to_home_energy_today"}})

soc_note = {"type": "markdown", "content":
    "**Як рахується заряд**\n\n"
    "| Джерело | Як рахує |\n|:--|:--|\n"
    "| BMS на зв’язку | заряд із самої BMS |\n"
    "| BMS немає | за напругою (калібровано розрядом 29–31.10, з поправкою на струм) |\n"
    "| Інвертор: {{ states('sensor.anenji_4200_protocol_1_battery_percent') }} % | лінійно за напругою — завищує на 20–35 пунктів |"}

# Час до відключення інвертора від батареї (без мережі): уставка відключення + просідання під струмом, середній розряд за 10 хв
cutoff_md = {"type": "markdown", "content":
    "{% set r = states('sensor.battery_runtime') %}{% if is_number(r) %}{% set m = (r | float * 60) | round(0) | int %}"
    "### ⏳ До відключення інвертора від батареї: " + jdur("m") + "\n\n"
    "| Що | Зараз |\n|:--|:--|\n"
    "| Відключиться | **{{ states('sensor.battery_cutoff_text') }}** |\n"
    "| Середній розряд за 10 хв | {{ states('sensor.battery_discharge_power_10min') }} Вт |\n"
    "| Запас до уставки {{ states('sensor.anenji_4200_protocol_1_battery_under_voltage_off_grid') | replace('.', ',') }} В | "
    "{{ states('sensor.battery_energy_remaining') | replace('.', ',') }} кВт·год (з поправкою на просідання) |"
    "{% else %}Батарея зараз не розряджається — час до відключення рахується, коли немає мережі.{% endif %}"}
cutoff_card = {"type": "conditional", "conditions": [{"condition": "state", "entity": "binary_sensor.grid_available", "state": "off"}],
               "card": cutoff_md}

def bms_cards(n):
    pre = "jk_bms" if n == 1 else "jk_bms_2"
    S = "sensor." + pre + "_"
    N_ = "number." + pre + "_"
    # Власник 05.11: «длинный текст и общий вид в bms привести в красивый вид в виде таблицы» — стан, комірки й пороги
    # захисту таблицями (2–3 вузькі колонки); змінювати налаштування — у картці нижче, як і було.
    F = ("{%- macro v(e, d=2) -%}{%- set x = states(e) -%}{{ ('%.' ~ d ~ 'f') | format(x | float) | replace('.', ',') if is_number(x) else '—' }}"
         "{%- endmacro -%}")
    state_md = {"type": "markdown", "content": F +
        "{% set i = states('" + S + "current') | float(0) %}{% set pw = states('" + S + "power') | float(0) | abs | round(0) | int %}"
        "**🔋 BMS зараз** · {{ states('sensor.jk_bms_link_state') }}\n\n"
        "| Що | Зараз |\n|:--|--:|\n"
        "| Заряд | **{{ v('" + S + "state_of_charge', 0) }} %** · {{ v('" + S + "capacity_remaining', 0) }} з {{ v('" + S + "total_battery_capacity_setting', 0) }} А·год |\n"
        "| Напруга | {{ v('" + S + "total_voltage') }} В |\n"
        "| Струм | {{ v('" + S + "current', 1) }} А · {{ ('віддає ' ~ pw ~ ' Вт') if i < -0.3 else (('заряджається ' ~ pw ~ ' Вт') if i > 0.3 else 'спокій') }} |\n"
        "| Температура | {{ v('" + S + "temperature_sensor_1', 1) }}° · {{ v('" + S + "temperature_sensor_2', 1) }}° · ключі {{ v('" + S + "mosfet_temperature', 0) }}° |\n"
        "| Циклів | {{ v('" + S + "charging_cycles', 0) }} · працює {{ states('" + S + "total_runtime_formatted') | replace('d', ' д') | replace('h', ' год') }} |\n"
        "| Помилки | {{ states('" + ("sensor.bms_errors" if n == 1 else S + "errors") + "') }} |"}
    cells_md = {"type": "markdown", "content": F +
        "{% set ns = namespace(lo=99, hi=0, sum=0, k=0) %}{% for c in range(1, 7) %}{% set x = states('" + S + "cell_voltage_' ~ c) %}"
        "{% if is_number(x) %}{% set x = x | float %}{% set ns.sum = ns.sum + x %}{% set ns.k = ns.k + 1 %}"
        "{% if x < ns.lo %}{% set ns.lo = x %}{% endif %}{% if x > ns.hi %}{% set ns.hi = x %}{% endif %}{% endif %}{% endfor %}"
        "{% set avg = ns.sum / ns.k if ns.k else 0 %}"
        "| Комірка | Напруга | Від середньої |\n|:--:|--:|--:|\n"
        "{% for c in range(1, 7) %}{% set x = states('" + S + "cell_voltage_' ~ c) %}{% if is_number(x) %}{% set x = x | float %}"
        "{% set d = ((x - avg) * 1000) | round(0) | int %}"
        "| {{ c }} | {{ '%.3f' | format(x) | replace('.', ',') }} В{{ ' ▲' if x == ns.hi and ns.hi != ns.lo else (' ▼' if x == ns.lo and ns.hi != ns.lo else '') }} | "
        "{{ ('+' if d > 0 else '') ~ d }} мВ |\n{% endif %}{% endfor %}\n"
        "**Різниця** {{ ((ns.hi - ns.lo) * 1000) | round(0) | int }} мВ · балансування "
        "{{ 'йде, ' ~ v('" + S + "balancing_current', 2) ~ ' А' if is_state('binary_sensor." + pre + "_balancing', 'on') else 'не потрібне' }}"}
    prot_md = {"type": "markdown", "content": F +
        "**Пороги захисту BMS**\n\n"
        "| Захист | Спрацьовує | Відновлення |\n|:--|--:|--:|\n"
        "| Перенапруга комірки | {{ v('" + N_ + "cell_voltage_overvoltage_protection', 3) }} В | {{ v('" + N_ + "cell_voltage_overvoltage_recovery', 3) }} В |\n"
        "| Недонапруга комірки | {{ v('" + N_ + "cell_voltage_undervoltage_protection', 2) }} В | {{ v('" + N_ + "cell_voltage_undervoltage_recovery', 2) }} В |\n"
        "| Вимкнення BMS | {{ v('" + N_ + "power_off_voltage', 2) }} В | |\n"
        "| Струм заряду | {{ v('" + N_ + "max_charge_current', 0) }} А | |\n"
        "| Струм розряду | {{ v('" + N_ + "max_discharge_current', 0) }} А | |\n"
        "| Заряд: перегрів | {{ v('" + N_ + "charge_overtemperature_protection', 0) }}° | {{ v('" + N_ + "charge_overtemperature_protection_recovery', 0) }}° |\n"
        "| Розряд: перегрів | {{ v('" + N_ + "discharge_overtemperature_protection', 0) }}° | {{ v('" + N_ + "discharge_overtemperature_protection_recovery', 0) }}° |\n"
        "| Заряд: мороз | {{ v('" + N_ + "charge_undertemperature_protection', 0) }}° | {{ v('" + N_ + "charge_undertemperature_protection_recovery', 0) }}° |\n"
        "| Ключі: перегрів | {{ v('" + N_ + "power_tube_overtemperature_protection', 0) }}° | {{ v('" + N_ + "power_tube_overtemperature_protection_recovery', 0) }}° |\n"
        "| Балансування | різниця {{ v('" + N_ + "balance_trigger_voltage', 2) }} В | від {{ v('" + N_ + "balance_starting_voltage', 1) }} В, {{ v('" + N_ + "max_balance_current', 1) }} А |\n"
        "| Комірка 100 % / 0 % | {{ v('" + N_ + "cell_soc100_voltage', 3) }} В | {{ v('" + N_ + "cell_soc0_voltage', 2) }} В |\n"
        "| Ємність | {{ v('" + N_ + "total_battery_capacity', 0) }} А·год | |"}
    on = [{"condition": "state", "entity": S + "total_voltage", "state_not": "unavailable"}]
    online = {"type": "conditional", "conditions": on, "card": {"type": "vertical-stack", "cards": [state_md, cells_md]}}
    sw = {"type": "conditional", "conditions": [{"condition": "state", "entity": S + "total_voltage", "state_not": "unavailable"}],
        "card": {"type": "grid", "columns": 3, "square": False, "cards": [
            tile("switch." + pre + "_charging", "Заряд", icon_tap_action={"action": "more-info"}, vertical=True),
            tile("switch." + pre + "_discharging", "Розряд", icon_tap_action={"action": "more-info"}, vertical=True),
            tile("switch." + pre + "_balancer", "Балансир", icon_tap_action={"action": "more-info"}, vertical=True)]}}
    # що панель робить зі зв'язком (bms_link.yaml прошивки): підключаюсь / поруч, чекаю / не чути — і кнопка
    offline = {"type": "conditional", "conditions": [{"condition": "state", "entity": S + "total_voltage", "state": "unavailable"}],
        "card": {"type": "vertical-stack", "cards": [
            {"type": "markdown", "content": "**BMS не на зв’язку** — панель: **{{ states('sensor.jk_bms_link_state') }}**.\n\n"
             "| Що | Пояснення |\n|:--|:--|\n"
             "| Найчастіша причина «не чути» | до BMS під’єднано інший пристрій (телефон із JK BMS, старий міст jk-bms): вона тримає лише одне підключення |\n"
             "| Поки BMS немає | заряд оцінюється за напругою |"},
            {"type": "entities", "entities": [{"entity": "sensor.jk_bms_link_state", "name": "Зв'язок панелі з BMS"},
                                              {"entity": "button.jk_bms_reconnect", "name": "Перепідключити"}]}]}}
    # уставки захисту й решта налаштувань BMS (як у старого моста) — лише коли BMS на зв'язку
    N = "number." + pre + "_"
    sets = [("cell_voltage_overvoltage_protection", "Захист: перенапруга комірки"),
            ("cell_voltage_overvoltage_recovery", "Відновлення після перенапруги"),
            ("cell_voltage_undervoltage_protection", "Захист: недонапруга комірки"),
            ("cell_voltage_undervoltage_recovery", "Відновлення після недонапруги"),
            ("power_off_voltage", "Напруга вимкнення"), ("cell_soc100_voltage", "Комірка: напруга 100 %"),
            ("cell_soc0_voltage", "Комірка: напруга 0 %"), ("total_battery_capacity", "Ємність батареї"),
            ("max_charge_current", "Струм заряду"), ("max_discharge_current", "Макс. струм розряду"),
            ("balance_trigger_voltage", "Поріг різниці для балансування"),
            ("balance_starting_voltage", "Напруга початку балансування"), ("max_balance_current", "Макс. струм балансування"),
            ("charge_overtemperature_protection", "Заряд: макс. температура"),
            ("discharge_overtemperature_protection", "Розряд: макс. температура"),
            ("charge_undertemperature_protection", "Заряд: мін. температура"),
            ("power_tube_overtemperature_protection", "Ключі: макс. температура")]
    prot = {"type": "conditional", "conditions": on, "card": prot_md}
    settings = {"type": "conditional", "conditions": [{"condition": "state", "entity": S + "total_voltage", "state_not": "unavailable"}],
        "card": {"type": "entities", "title": "Змінити налаштування BMS (діють одразу)", "state_color": False, "entities":
                 [{"entity": N + k, "name": t} for k, t in sets] +
                 [{"entity": "button." + pre + "_retrieve_settings", "name": "Прочитати налаштування з BMS"}]}}
    return [full(online), full(sw), full(offline), full(prot), full(settings)]
# 16.11 (Т164, власник: «все ошибки должны быть расшифрованы и показаны в работе, также если данные пакетником отдаются они
# также должны быть отображены»): усе, що передає автомат на вводі, — словами й числами (сирі DP розбирає breaker_jinja.py)
BREAKER_NOW = ("{% set sw = states.switch.breaker %}{% if sw is none or sw.state in ['unavailable', 'unknown'] %}"
               "**Автомат на вводі зараз не на зв'язку**{% if is_state('binary_sensor.grid_available', 'off') %} — світла немає, "
               "він знеструмлений{% endif %}." + BJ.limits_all("sw") + "\n\nЗахист (останнє, що він передав): " + BJ.LIMITS_TXT +
               "{% else %}" + BJ.phase("sw.attributes.get('phase_a')") + BJ.limits_all("sw") +
               BJ.fault("state_attr('binary_sensor.breaker_problem', 'fault_code')") +
               "**{{ 'Увімкнений' if sw.state == 'on' else 'Вимкнений' }}**{% if f_ %} · ⚠️ **{{ f_ }}**{% endif %}\n\n"
               "| | |\n|---|---|\n"
               "{% if ok_ %}| Напруга | " + BJ.V1 + " В{% if lim_.lo is not none and v_ < lim_.lo %} — нижче порога{% elif lim_.hi is not none and v_ > lim_.hi %} — вище порога{% endif %} |\n"
               "| Струм | " + BJ.A2 + " А |\n| Потужність | " + BJ.KW2 + " кВт |\n{% endif %}"
               "{% set pf = states('sensor.breaker_power_factor') %}{% if is_number(pf) %}| Коефіцієнт потужності | {{ pf }} % |\n{% endif %}"
               "{% set hz = states('sensor.breaker_frequency') %}{% if is_number(hz) %}| Частота | {{ hz | replace('.', ',') }} Гц |\n{% endif %}"
               "{% set lk = states('sensor.breaker_leakage_current') %}{% if is_number(lk) %}| Струм витоку | {{ lk }} мА |\n{% endif %}"
               "{% set en = states('sensor.breaker_energy') %}{% if is_number(en) %}| Лічильник | {{ en | replace('.', ',') }} кВт·год |\n{% endif %}"
               "| Захист | " + BJ.LIMITS_TXT + " |\n"
               "| Дані | {{ as_local(sw.last_updated).strftime('%H:%M:%S') }} |{% endif %}")
breaker_now = full({"type": "markdown", "title": "Автомат на вводі зараз", "content": BREAKER_NOW})
# 18.11 (Т173): час — останнього ЖИВОГО значення (input_datetime.breaker_live_at, автоматизація breaker_live_mark), а не
# останнього запису (його оновлює й перепідключення); у порадах — інтернет: без хмари Tuya автомат живих даних не дає
# (з 16.11 до 18.11 20:55 він був заборонений у роутері — дві доби без даних).
breaker_note = full({"type": "markdown", "visibility": [{"condition": "state", "entity": "binary_sensor.breaker_stale", "state": "on"}],
    "content": "{% set lt = state_attr('input_datetime.breaker_live_at', 'timestamp') %}"
    "⚠️ **Автомат на вводі не дає живих даних з {{ (lt | timestamp_custom('%H:%M' if (lt | timestamp_custom('%Y-%m-%d')) == now().strftime('%Y-%m-%d') else '%d.%m %H:%M')) if lt else '?' }}**\n\n"
    "| Що | Зараз |\n|:--|:--|\n"
    "| Споживання квартири | невідоме |\n"
    "| Підключення | Tuya Local, 192.168.1.42 · {{ 'у мережі' if is_state('binary_sensor.breaker_ping', 'on') else 'не відповідає' }} |\n"
    "| Що перевірити | доступ автомата в інтернет у роутері (без хмари Tuya живих даних немає) · Wi-Fi автомата в Smart Life |"})
# 15.11 (власник: «…сколько времени небыло електроенергии с сети и скколько времени електроенергия была (минуты, часы, дни)»):
# світло є — з котрої й скільки (input_datetime.grid_on_since, tools/mk_since.py); не задано — картки немає
grid_on_note = full({"type": "markdown", "visibility": [{"condition": "state", "entity": "binary_sensor.grid_available", "state": "on"},
                                                        {"condition": "numeric_state", "entity": "input_datetime.grid_on_since", "attribute": "timestamp", "above": 946771200}],
    "content": "{% set t = state_attr('input_datetime.grid_on_since', 'timestamp') or 0 %}{% if t > 946771200 %}{% set d = as_local(as_datetime(t)) %}"
               "{% set m = ((now() - d).total_seconds() // 60) | int %}"
               "💡 **Світло є з {{ d.strftime('%H:%M') if d.date() == now().date() else d.strftime('%d.%m %H:%M') }}** "
               "({% if m >= 1440 %}{{ m // 1440 }} д {{ (m % 1440) // 60 }} год{% elif m >= 60 %}{{ m // 60 }} год {{ m % 60 }} хв{% else %}{{ m }} хв{% endif %})"
               "{% endif %}"})
# без мережі автомат на вводі знеструмлений — його плитки «Недоступно»; пояснення, щоб це не виглядало збоєм
grid_off_note = full({"type": "markdown", "visibility": [{"condition": "state", "entity": "binary_sensor.grid_available", "state": "off"}],
    # 08.11: час — з input_datetime.grid_off_since (переживає перезапуск HA; last_changed після перезапуску — час перезапуску,
    # а на старті HA датчика ще немає — шаблон падав з помилкою в журналі); 946771200 (2000-01-02) — «не задано» (ставить автомат,
    # коли світло повертається) → тоді last_changed; відключення з учора — з датою; тривалість
    "content": "{% set t = state_attr('input_datetime.grid_off_since', 'timestamp') or 0 %}{% set g = states.binary_sensor.grid_available %}"
               "{% if t <= 946771200 and g is not none %}{% set t = as_timestamp(g.last_changed) %}{% endif %}"
               "{% if t > 946771200 %}{% set d = as_local(as_datetime(t)) %}"
               "{% set m = ((now() - d).total_seconds() // 60) | int %}"
               "🔌 **Світла немає з {{ d.strftime('%H:%M') if d.date() == now().date() else d.strftime('%d.%m %H:%M') }}** "
               "({% if m >= 1440 %}{{ m // 1440 }} д {{ (m % 1440) // 60 }} год{% elif m >= 60 %}{{ m // 60 }} год {{ m % 60 }} хв{% else %}{{ m }} хв{% endif %})"
               "{% else %}🔌 **Світла немає**{% endif %}\n\n"
    "| Що | Зараз |\n|:--|:--|\n"
    "| Квартира живиться | від батареї через інвертор: {{ states('sensor.inverter_load_power') | int(0) }} Вт |\n"
    "| Заряд батареї | {{ states('sensor.battery_soc') }} % |\n"
    "| Автомат на вводі | без живлення — плитки «Недоступно»; дані з’являться самі, щойно повернеться світло |"})
# 09.11 (Р5): графік відключень YASNO (custom_components/outage_schedule) — біля стану мережі; черга й оператор — тут же
outage_card = full({"type": "markdown", "content":
    "{% set e = states.sensor.outage_schedule %}{% set a = e.attributes if e is not none else {} %}{% set st = e.state if e is not none else 'немає даних' %}"
    "📅 **Графік відключень** (YASNO, {{ a.dso or 'ДнЕМ' }}{{ (', черга ' ~ a.group) if a.group else '' }}): **{{ st }}**\n\n"
    "{% set on_t = states('sensor.outage_next_on') %}{% set off_t = states('sensor.outage_next_off') %}"
    "{% if as_datetime(on_t) %}🔌 За графіком світло дадуть **{{ as_local(as_datetime(on_t)).strftime('%H:%M') }}**"
    "{{ ' (далі графік ще не оприлюднено)' if state_attr('sensor.outage_next_on', 'uncertain') else '' }}\n\n{% endif %}"
    "{% if as_datetime(off_t) %}⏻ Наступне відключення за графіком — **{{ as_local(as_datetime(off_t)).strftime('%H:%M') }}**"
    "{{ '' if as_local(as_datetime(off_t)).date() == now().date() else ' (завтра)' }}\n\n{% endif %}"
    "{% if a.group and (a.today_status == 'діє графік' or a.tomorrow_status == 'діє графік') %}"
    "| День | Без світла за графіком |\n|:--|:--|\n"
    "| Сьогодні | {{ (a.today | join(', ')) if a.today_status == 'діє графік' and a.today else (a.today_status if a.today_status != 'діє графік' else 'відключень немає') }} |\n"
    "| Завтра | {{ (a.tomorrow | join(', ')) if a.tomorrow_status == 'діє графік' and a.tomorrow else (a.tomorrow_status if a.tomorrow_status != 'діє графік' else 'відключень немає') }} |\n\n{% endif %}"
    "{% if st == 'аварійні відключення' %}Під час аварійних відключень графік не діє — коли дадуть світло, невідомо.\n\n{% endif %}"
    "{% if not a.group %}Виберіть свою чергу нижче — тоді ця картка й голос («Коли дадуть світло?») казатимуть час за графіком.\n\n{% endif %}"
    "{% if a.fetched %}<small>Оновлено о {{ as_local(as_datetime(a.fetched)).strftime('%H:%M') }}"
    "{{ ' — дані застарілі: YASNO не відповідає' if a.stale else '' }}</small>{% endif %}"})
bms_warn = {"type": "markdown", "content": "**⚠️ Вимикачі заряду й розряду діють у самій BMS одразу.**\n\n"
            "| Що | Наслідок |\n|:--|:--|\n"
            "| Розряд вимкнено | батарея відключена від інвертора — без мережі зникне живлення |\n"
            "| «Modify password in time» | нагадування BMS змінити пароль Bluetooth — не аварія, у «Помилках» не показано |\n"
            "| Панель не бачить BMS | BMS тримає одне підключення: телефон із JK BMS чи старий міст jk-bms його забирає |"}
bms_online = None
bms_offline = None

energy = {
    "type": "sections", "title": "Енергія", "path": "energiia", "icon": "mdi:lightning-bolt", "max_columns": 2,
    "sections": [
        section(heading("Енергія зараз", "mdi:transmission-tower"), full(cutoff_card), cols(author_card, 12), cols(flow, 12),
                tile("binary_sensor.grid_available", "Мережа", "mdi:transmission-tower"),
                utile("sensor.inv_grid_voltage", "Напруга мережі", "mdi:sine-wave", "В", 0),
                ptile("sensor.house_power", "Квартира зараз", "mdi:home-lightning-bolt"),
                ptile("sensor.grid_import_power", "З мережі (автомат)", "mdi:transmission-tower-import"),
                breaker_note, grid_off_note, grid_on_note, outage_card,
                cols(tile("input_select.outage_group", "Черга відключень", "mdi:numeric", features=[{"type": "select-options"}]), 12),
                cols(tile("input_select.outage_dso", "Оператор мережі", "mdi:transmission-tower", features=[{"type": "select-options"}]), 12),
                ptile("sensor.inverter_load_power", "Навантаження інвертора", "mdi:power-plug"),
                # 15.11 (Т140, власник: «Да, переведи»): стани інвертора — українськими помічниками (tools/mk_inverter_uk.py)
                tile("sensor.inv_mode_uk", "Режим", "mdi:sine-wave"),
                tile("sensor.inv_load_supply_uk", "Живить дім", "mdi:source-branch"), span=2),
        section(heading("Батарея", "mdi:battery-high"),
                {"type": "gauge", "entity": "sensor.battery_soc", "name": "Заряд", "min": 0, "max": 100, "needle": True,
                 "severity": {"green": 50, "yellow": 20, "red": 0}},
                tile("sensor.battery_state", "Стан"),
                utile("sensor.battery_energy_remaining", "Запас енергії", "mdi:battery-high", "кВт·год", 2),
                utile("sensor.inv_battery_voltage", "Напруга", "mdi:sine-wave", "В", 1),
                utile("sensor.inv_battery_current", "Струм", "mdi:current-dc", "А", 1),
                {"type": "conditional", "conditions": [{"condition": "state", "entity": "binary_sensor.grid_available", "state": "off"}],
                 "card": tile("sensor.battery_runtime_text", "До відключення інвертора", "mdi:timer-sand")},   # «2 д 7 год», а не «55г і 56х»
                {"type": "conditional", "conditions": [{"condition": "state", "entity": "binary_sensor.grid_available", "state": "off"}],
                 "card": tile("sensor.battery_cutoff_text", "Відключиться", "mdi:battery-clock")},   # «о 11:16, пт», а не «Післязавтра»
                {"type": "conditional", "conditions": [{"condition": "state", "entity": "binary_sensor.grid_available", "state": "off"}],
                 "card": ptile("sensor.inverter_self_consumption", "Інвертор сам споживає", "mdi:fire")},
                full(soc_note)),
        section(heading("Інвертор Anenji 4200", "mdi:solar-power-variant"),
                tile("sensor.inv_output_priority_uk", "Пріор. виходу", "mdi:home-import-outline"),
                tile("sensor.inv_charge_priority_uk", "Пріор. заряду", "mdi:battery-charging"),
                tile(INV + "inverter_temperature", "Температура"),
                tile(INV + "dcdc_temperature", "DC-DC, °C"),
                tile("sensor.inverter_warnings", "Попередження", "mdi:alert-outline"),
                tile(INV + "fault_code", "Код помилки", "mdi:alert-octagon-outline"),
                # 15.11 (Т144): таблицею — одиниці українською (самі датчики інтеграції лишаються з V/A)
                full({"type": "markdown", "content":
                      "{% macro v(e, u, d=1) %}{% set x = states(e) %}{{ (('%.' ~ d ~ 'f') % (x | float)) | replace('.', ',') ~ ' ' ~ u if is_number(x) else '—' }}{% endmacro %}"
                      "**Налаштування батареї** (лише перегляд)\n\n| Що | Зараз |\n|:--|--:|\n"
                      "| Тип батареї | {{ states('sensor.inv_battery_type_uk') }} |\n"
                      "| Напруга заряду | {{ v('" + INV + "battery_bulk_voltage', 'В') }} |\n"
                      "| Підтримка | {{ v('" + INV + "battery_float_voltage', 'В') }} |\n"
                      "| Повернення на мережу | {{ v('" + INV + "battery_under_voltage', 'В') }} |\n"
                      "| Відключення без мережі | {{ v('" + INV + "battery_under_voltage_off_grid', 'В') }} |\n"
                      "| Струм заряду | {{ v('" + INV + "max_charge_current', 'А', 0) }} |\n"
                      "| Макс. струм заряду від мережі | {{ v('" + INV + "max_ac_charge_current', 'А', 0) }} |"})),
        section(heading("Графіки батареї", "mdi:chart-line"),
                full({"type": "history-graph", "title": "Заряд, 48 год", "hours_to_show": 48, "min_y_axis": 0, "max_y_axis": 100,
                      "entities": [{"entity": "sensor.battery_soc", "name": "Заряд"}, {"entity": INV + "battery_percent", "name": "Як показує інвертор"}]}),
                full({"type": "history-graph", "title": "Напруга батареї, 48 год", "hours_to_show": 48, "min_y_axis": 19, "max_y_axis": 26,
                      "entities": [{"entity": "sensor.inv_battery_voltage", "name": "Напруга"}]}),
                full({"type": "statistics-graph", "title": "Енергія батареї за добу, кВт·год", "chart_type": "bar", "period": "day",
                      "days_to_show": 14, "stat_types": ["change"],
                      "entities": [{"entity": "sensor.battery_charge_energy", "name": "Заряд"}, {"entity": "sensor.battery_discharge_energy", "name": "Розряд"}]})),
        section(heading("Мережа та тривоги", "mdi:alarm-light-outline"),
                tile(ALARM + "air", "Тривога", "mdi:airplane-alert"),
                tile(ALARM + "artillery", "Артобстріл", "mdi:bomb"),
                tile(ALARM + "urban_fights", "Вуличні бої", "mdi:pistol"),
                tile(ALARM + "chemical", "Хімічна загроза", "mdi:chemical-weapon"),
                full({"type": "history-graph", "title": "Чи була мережа, 7 діб", "hours_to_show": 168,
                      "entities": [{"entity": "binary_sensor.grid_available", "name": "Мережа"}]}),
                full({"type": "weather-forecast", "entity": "weather.forecast_home_assistant", "forecast_type": "daily", "show_forecast": True})),
        # BMS: таблиці стану ліворуч, довга картка налаштувань — окремою секцією праворуч (висоти схожі, без порожнечі)
        section(heading("BMS", "mdi:battery-heart-variant"), full(bms_warn), *[full(c) for c in bms_cards(1)[:4]]),
        section(heading("Налаштування BMS", "mdi:battery-sync"), full(bms_cards(1)[4]))]}

def sel(entity, name):
    return tile(entity, name, features=[{"type": "select-options"}])
def row(*cards):
    return full({"type": "horizontal-stack", "cards": list(cards)})
def run_script(entity, name, icon, question):
    return {"type": "button", "name": name, "icon": icon, "show_state": False, "icon_height": "36px",
            "tap_action": {"action": "perform-action", "perform_action": "script.turn_on", "target": {"entity_id": entity},
                           "confirmation": {"text": question}}, "hold_action": {"action": "more-info"}, "entity": entity}
hob_note = {"type": "markdown", "content":
    "| Що | Як |\n|:--|:--|\n"
    "| Дистанційне керування | має бути увімкнено на плиті — зараз: **{{ 'увімкнено' if is_state('binary_sensor.device_id_3_remote_control', 'on') else 'вимкнено' }}** |\n"
    "| Програми в хмарі Haier | 5 звичайних, 30 спеціальних, 105 рецептів |\n"
    "| Конфорка | вибрана передається в програму |\n"
    "| Налаштування плити | хмара не надає |"}

WMS = "sensor.washing_machine_"
WMB = "binary_sensor.washing_machine_"
running = [{"condition": "or", "conditions": [{"condition": "state", "entity": "binary_sensor.washing_machine_status", "state": "on"},
                                              {"condition": "numeric_state", "entity": "sensor.washing_machine_remaining_time", "above": 0}]}]
wm_now = {"type": "markdown", "content": open(os.path.expanduser("~/Documents/homeassistant/templates/wm_now.md.j2")).read()}
hob_now = {"type": "markdown", "content": open(os.path.expanduser("~/Documents/homeassistant/templates/hob_now.md.j2")).read()}
def when(conds, card):
    return {"type": "conditional", "conditions": conds, "card": card}
wm_note = {"type": "markdown", "content":
    "| Що | Як |\n|:--|:--|\n"
    "| Дистанційне керування | має бути увімкнено на машині — зараз: **{{ 'увімкнено' if is_state('binary_sensor.washing_machine_remote_control', 'on') else 'вимкнено' }}** |\n"
    "| Температура, віджим, полоскання, відкладений старт | самі підганяються під дозволене програмою (напр., «Вовна» — віджим не більше 800) |"}
def wm_sections():
    return [
        section(heading("Пральна машина", "mdi:washing-machine"),
                full(wm_now),
                when(running, full({"type": "gauge", "entity": "sensor.wm_progress", "name": "Виконано", "min": 0, "max": 100, "needle": False})),
                when(running, dtile(WMS + "remaining_time", "Залишилось", "mdi:timer-sand", 60)),
                when(running, tile(WMS + "end_time", "Завершить")),
                tile("sensor.wm_program", "Програма"),
                tile(WMS + "temperature", "Температура"),
                tile(WMS + "spin_speed", "Віджим"),
                tile(WMS + "remaining_rinse_iterations", "Полоскань"),
                tile(WMB + "door_lock", "Замок дверцят"),
                tile(WMB + "child_lock", "Від дітей"),
                tile(WMB + "remote_control", "Дистанційно"),
                # 14.11: код як на екрані машини («E4 — машина не набирає воду»), а не число застосунку hOn («8000000000000»)
                when([{"condition": "state", "entity": "sensor.wm_error", "state_not": "немає"},
                      {"condition": "state", "entity": "sensor.wm_error", "state_not": "невідомо"},
                      {"condition": "state", "entity": "sensor.wm_error", "state_not": "unavailable"}],
                     full(tile("sensor.wm_error", "Помилка", "mdi:alert"))),
                tile(WMB + "steam", "Пара"),
                tile(WMB + "night_wash", "Нічне прання")),
        section(heading("Запуск прання", "mdi:play-circle-outline"), full(wm_note),
                full(sel("input_select.wm_program_choice", "Програма")),
                sel("input_select.wm_temp_choice", "Температура"),
                sel("input_select.wm_spin_choice", "Віджим, об/хв"),
                tile("input_number.wm_rinse_choice", "Полоскань", features=[{"type": "numeric-input", "style": "buttons"}]),
                tile("input_number.wm_delay_choice", "Відкласти, год", features=[{"type": "numeric-input", "style": "buttons"}]),
                row(run_script("script.wm_start", "Запустити", "mdi:play", "Запустити прання з вибраними параметрами? Перевірте, що білизна завантажена, а дверцята зачинені."),
                    run_script("script.wm_stop", "Зупинити", "mdi:stop", "Зупинити й вимкнути пральну машину?"))),
        section(heading("Витрати", "mdi:chart-bar"),
                tile(WMS + "current_electricity_used", "Електрика"),
                tile(WMS + "current_water_used", "Вода за цикл"),
                tile(WMS + "mean_water_consumption", "Вода (сер.)"),
                tile(WMS + "total_programs", "Програм усього"),
                full({"type": "statistics-graph", "title": "Електрика пральної машини за добу, кВт·год", "chart_type": "bar", "period": "day",
                      "days_to_show": 30, "stat_types": ["change"], "entities": [{"entity": WMS + "total_electricity_used", "name": "Пральна машина"}]}),
                full({"type": "statistics-graph", "title": "Вода за добу, л", "chart_type": "bar", "period": "day",
                      "days_to_show": 30, "stat_types": ["change"], "entities": [{"entity": WMS + "total_water_used", "name": "Вода"}]}),
                tile(WMS + "detergent_level", "Засіб у дозаторі"),
                tile(WMS + "water_hardness", "Жорсткість"))]

HOS = "sensor.device_id_3_"
HOB_ON = [{"condition": "state", "entity": "binary_sensor.device_id_3_status", "state": "on"}]
hob_note2 = {"type": "markdown", "content":
    "| Що | Як |\n|:--|:--|\n"
    "| Дистанційне керування | має бути увімкнено на плиті — зараз: **{{ 'увімкнено' if is_state('binary_sensor.device_id_3_remote_control', 'on') else 'вимкнено' }}** |\n"
    "| Температура | 0 — як у програмі; діє лише для 5 звичайних програм |\n"
    "| Рівень потужності 0–5 | як Power Management плити — корисно обмежити при роботі від інвертора |\n"
    "| Межі | обидва значення самі підганяються під дозволене програмою |"}
def hob_sections():
    return [
        section(heading("Варильна поверхня Haier", "mdi:stove"),
                full(hob_now),
                tile("sensor.hob_program", "Програма"),
                when(HOB_ON, dtile("sensor.hob_on_time", "Працює вже", "mdi:timer-outline", 60)),
                tile("binary_sensor.hob_hot", "Гаряча"),
                tile("binary_sensor.device_id_3_child_lock", "Від дітей"),
                tile("binary_sensor.device_id_3_remote_control", "Дистанційно"),
                tile(HOS + "temperature_zone_1", "Зона 1", features=[{"type": "trend-graph"}]),
                tile(HOS + "temperature_zone_2", "Зона 2", features=[{"type": "trend-graph"}]),
                tile(HOS + "temperature_zone_3", "Зона 3", features=[{"type": "trend-graph"}])),
        section(heading("Запуск на плиті", "mdi:play-circle-outline"), full(hob_note2),
                full(sel("input_select.hob_zone", "Конфорка")),
                tile("input_number.hob_temp_choice", "Температура", features=[{"type": "numeric-input", "style": "buttons"}]),
                tile("input_number.hob_power_choice", "Потужність", features=[{"type": "numeric-input", "style": "buttons"}]),
                full(sel("input_select.hob_program", "Програма")),
                full(run_script("script.hob_start_program", "Запустити програму", "mdi:play-circle",
                     "Увімкнути нагрів: вибрана програма на вибраній конфорці? Запускайте, лише коли ви біля плити і на конфорці стоїть посуд.")),
                full(sel("input_select.hob_recipe", "Рецепт")),
                full(run_script("script.hob_start_recipe", "Запустити рецепт", "mdi:book-play",
                     "Увімкнути нагрів: вибраний рецепт на вибраній конфорці? Запускайте, лише коли ви біля плити і на конфорці стоїть посуд.")),
                full(run_script("script.hob_turn_off", "Вимкнути плиту", "mdi:stove-off", "Вимкнути плиту?")))]

home = {
    "type": "sections", "title": "Дім", "path": "dim", "icon": "mdi:home", "max_columns": 2,
    "sections": [
        section(heading("Коридор", "mdi:door"),
                tile("light.sonoff_1001889aeb", "Світло", features=[{"type": "light-brightness"}]),
                tile("binary_sensor.unknown_dvizhenie", "Рух", "mdi:motion-sensor"),
                tile("sensor.unknown_batareia", "Датчик руху"),
                tile("automation.nochnoi_svet", "Нічне світло"),
                tile("automation.novaia_avtomatizatsiia", "Світло за рухом")),
        section(heading("Телевізор", "mdi:television"),
                full({"type": "media-control", "entity": "media_player.ue40j6300"})),
        # Годинник Informer Clock (192.168.1.41) — через MQTT з автовиявленням (07.11, Б64): кімнатна температура й вологість
        # з його датчика, екран, бігучий рядок, синхронізація часу
        section(heading("Годинник і таймер", "mdi:clock-digital"),
                # таймер панелі (07.11): голосом «таймер на 5 хвилин» / «скасуй таймер» / «скільки лишилось»; лишок — у рядку стану панелі
                full({"type": "entities", "title": "Таймер панелі", "entities": [{"entity": "timer.taimer_paneli", "name": "Таймер (голосом «таймер на 5 хвилин»)"}]}),
                # 09.11 (Р5): нагадування — голосом «нагадай через 10 хвилин зняти чайник», «які нагадування», «скасуй нагадування»;
                # тут — переглянути, додати з часом, видалити (у свій час — голос на панелі й Telegram, tools/mk_reminders.py)
                full({"type": "todo-list", "entity": "todo.nagaduvannia", "title": "Нагадування (голосом: «нагадай через 10 хвилин…»)",
                      "hide_completed": True, "display_order": "duedate_asc"}),
                tile("sensor.godinnik_aht10_temperature", "У кімнаті", "mdi:home-thermometer"),
                tile("sensor.godinnik_aht10_humidity", "Вологість", "mdi:water-percent"),
                tile("light.godinnik_display_display", "Екран", "mdi:clock-digital", features=[{"type": "light-brightness"}]),
                tile("select.godinnik_display_brightness_mode", "Яскравість", "mdi:brightness-auto", features=[{"type": "select-options"}]),
                full({"type": "entities", "title": "Рядок на годиннику", "entities": [
                    {"entity": "text.godinnik_display_live_text", "name": "Показати зараз (біжучий рядок)"},
                    {"entity": "text.godinnik_display_loop_text_1", "name": "Текст у циклі 1"},
                    {"entity": "text.godinnik_display_loop_text_2", "name": "Текст у циклі 2"},
                    {"entity": "switch.godinnik_display_live_text_sound", "name": "Звук при показі рядка"}]}),
                tile("switch.godinnik_sound_alarm_alarm", "Будильник", "mdi:alarm"),
                tile("text.godinnik_sound_alarm_alarm_time", "Час будильника", "mdi:alarm-check"),
                tile("switch.godinnik_sound_alarm_night_mode", "Нічний режим", "mdi:weather-night"),
                tile("binary_sensor.godinnik_internet", "Інтернет", "mdi:web"),
                tile("sensor.godinnik_wi_fi_signal", "Сигнал Wi-Fi"),
                tile("button.godinnik_sync_time_ntp", "Синхр. часу", "mdi:clock-sync"),
                tile("light.godinnik_led_led_strip", "Підсвітка", "mdi:led-strip-variant", features=[{"type": "light-brightness"}]),
                tile("select.godinnik_led_led_effect", "Ефект підсвітки", "mdi:auto-fix", features=[{"type": "select-options"}]), span=2),
        section(heading("Електрика", "mdi:fuse"),
                # головний автомат: натиск на плитку — картка з перемикачем (не вимикає одразу)
                tile("switch.breaker", "Автомат", "mdi:fuse", icon_tap_action={"action": "more-info"}),
                ptile("sensor.house_power", "Квартира зараз", "mdi:home-lightning-bolt"),
                ptile("sensor.grid_import_power", "З мережі (автомат)", "mdi:transmission-tower-import"),
                ptile("sensor.house_other_power", "Лінії поза інвертором", "mdi:power-socket-eu"),
                tile("sensor.grid_import_energy", "Лічильник"),
                utile("sensor.inv_grid_voltage", "Напруга мережі", "mdi:sine-wave", "В", 0),
                tile("sensor.breaker_leakage_current", "Струм витоку", "mdi:current-ac"),
                # 16.11 (Т164): несправність словами (знижена/підвищена напруга, перевантаження, витік…) замість «так/ні»
                tile("sensor.breaker_fault", "Несправність", "mdi:alert-circle-outline"),
                breaker_note, grid_off_note, breaker_now,
                cols({"type": "logbook", "title": "Автомат: вимкнення й увімкнення за добу", "hours_to_show": 24,
                      "target": {"entity_id": ["switch.breaker", "sensor.breaker_fault"]}}, 12),
                cols({"type": "history-graph", "title": "Квартира, 24 год", "hours_to_show": 24,
                      "entities": [{"entity": "sensor.house_power", "name": "Споживання"}, {"entity": "sensor.grid_import_power", "name": "З мережі"}]}, 12),
                # 09.11 (Р5): усе спожите, з мережі (мережа → дім) і від батареї (батарея → дім; власник: «отдельно от батареи»); плюс тижні
                cols({"type": "statistics-graph", "title": "Споживання квартири за добу, кВт·год", "chart_type": "bar", "period": "day",
                      "days_to_show": 14, "stat_types": ["change"], "entities": [{"entity": "sensor.house_energy", "name": "Спожито всього"},
                                                                                 {"entity": "sensor.grid_to_home_energy", "name": "З мережі"},
                                                                                 {"entity": "sensor.battery_to_home_energy", "name": "Від батареї"}]}, 12),
                full({"type": "statistics-graph", "title": "Споживання квартири за тиждень, кВт·год", "chart_type": "bar", "period": "week",
                      "days_to_show": 56, "stat_types": ["change"], "entities": [{"entity": "sensor.house_energy", "name": "Спожито всього"},
                                                                                 {"entity": "sensor.grid_to_home_energy", "name": "З мережі"},
                                                                                 {"entity": "sensor.battery_to_home_energy", "name": "Від батареї"}]}), span=2),
        *wm_sections(),
        *hob_sections()]}

updates_md = ("{% set ups = states.update | selectattr('state', 'eq', 'on') | list %}"
              "{% if ups %}{% for s in ups %}- **{{ s.name }}**: {{ s.attributes.installed_version }} → {{ s.attributes.latest_version }}\n{% endfor %}"
              "{% else %}Усе оновлено.{% endif %}")
# Плати: BMS тепер через панель ES3C28P (старий міст ESP32-C3 не потрібен); логер інвертора — за свіжістю даних
# (його «listening» — стан приймача в HA, а не зв'язок)
boards_md = ("| Плата | Стан |\n|---|---|\n"
             "| Панель ES3C28P | {{ 'на зв’язку' if states('sensor.panel_ha_uptime') not in ['unavailable', 'unknown'] else 'поза мережею' }} |\n"
             "| BMS (через панель) | {{ states('sensor.jk_bms_link_state') | replace('unavailable', 'панель поза мережею') }} |\n"
             "| Логер інвертора (192.168.1.15) | {% set t = states.sensor.inverter_load_power %}{% set a = (now() - t.last_updated).total_seconds() | int if t is not none else 99999 %}"
             "{{ 'на зв’язку' if (t is not none and t.state not in ['unavailable', 'unknown'] and a < 300) else 'немає даних ' ~ (a // 60) ~ ' хв' }} |\n"
             "| Екран smartscreen (192.168.1.209) | {{ 'на зв’язку' if states('switch.smartscreen_relay_1') != 'unavailable' else 'поза мережею' }} |")
# Сторінка «Сповіщення» (власник 04.11: «добавить настройки оповещений (что и когда оповещается и выключатели для типов
# оповещений)»): що й коли надходить — з довідника NOTIFY_GROUPS у mk_automations.py (він же — опис автоматизацій),
# вимикач кожного виду — сама автоматизація (дотик по рядку), розділу — input_boolean.notify_*; години озвучки —
# input_datetime.notify_voice_from / until (tools/mk_notify_settings.py). Окрема панель у бічному меню — власник шукає
# функції там, а не всередині «Системи».
from mk_automations import NOTIFY_GROUPS
NOTIFY_PAIRS = [[i, g] for g, _, _, items in NOTIFY_GROUPS for i, *_ in items]
NOTIFY_SUMMARY = (
    "{% set t = states('input_text.notify_target') %}{% set tg = t.startswith('notify.') and t in (states.notify | map(attribute='entity_id') | list) %}"
    "| Що | Зараз |\n|:--|:--|\n"
    "| **Куди** | дзвіночок HA — завжди{{ (', Telegram (' ~ t ~ ')') if tg else '; Telegram ще не підключено' }} |\n"
    "| **Голосом на панелі** | {% if is_state('input_boolean.notify_voice_panel', 'on') %}так, з {{ states('input_datetime.notify_voice_from')[:5] }} "
    "до {{ states('input_datetime.notify_voice_until')[:5] }}, голос «{{ states('input_select.notify_voice') }}»{% else %}вимкнено{% endif %} |\n"
    # Т136 (15.11): вікно-таблиця на панелі — у ті самі години, свій вимикач (tools/mk_notify_rows.py)
    "| **Вікном на панелі** | {% if is_state('input_boolean.notify_panel_window', 'on') %}так, таблицею, з {{ states('input_datetime.notify_voice_from')[:5] }} "
    "до {{ states('input_datetime.notify_voice_until')[:5] }}{% else %}вимкнено{% endif %} |\n"
    "| **Без інтернету** (зараз інтернет {{ 'є' if is_state('binary_sensor.internet_available', 'on') else '**немає**' }}) | "
    "{{ 'Edge (Поліна, Остап) замінює Лада — у сповіщеннях і в помічнику панелі' if is_state('input_boolean.notify_voice_offline', 'on') else 'голоси Edge мовчать — заміну вимкнено' }} |\n"
    "{% set ns = namespace(on=0, n=0) %}{% for i, g in " + json.dumps(NOTIFY_PAIRS) + " %}{% set a = states.automation | selectattr('attributes.id', 'defined') "
    "| selectattr('attributes.id', 'eq', i) | first %}{% set ns.n = ns.n + 1 %}{% if a and a.state == 'on' and is_state('input_boolean.' ~ g, 'on') %}"
    "{% set ns.on = ns.on + 1 %}{% endif %}{% endfor %}| **Увімкнено видів** | {{ ns.on }} із {{ ns.n }} |")

# Telegram-бот: покрокова інструкція (власник 08.11 21:10: «добавь и выведи инструкцию по подключению бота и добавь её в
# панель HA») — на сторінці «Сповіщення» і в «Огляд → Система». Токен і chat id вводить лише власник.
TG_STEPS = ("**А. У Telegram (телефон або комп'ютер)**\n\n"
            "| Крок | Що зробити | Що побачите |\n|--:|:--|:--|\n"
            "| 1 | У пошуку Telegram знайдіть **@BotFather** (із синьою галочкою) → **«Запустити» / Start** | список команд |\n"
            "| 2 | Надішліть `/newbot` | «Alright, a new bot. How are we going to call it?» |\n"
            "| 3 | Напишіть назву бота — будь-яку, напр. `Мій дім` | «…choose a username for your bot. It must end in bot» |\n"
            "| 4 | Напишіть ім'я — латиницею, закінчується на **bot**, напр. `my_home_bot` (зайняте — додайте цифри чи слово: `my_home_2026_bot`) | «Done! Congratulations…» |\n"
            "| 5 | У цій відповіді після «Use this token to access the HTTP API:» — **токен** `123456789:AAH…` → торкніться, щоб скопіювати. Це як пароль — нікому не пересилайте | токен скопійовано |\n"
            "| 6 | Там же посилання `t.me/<ім'я вашого бота>` → відкрийте свого бота → **«Запустити» / Start**. Без цього бот не зможе вам писати | порожній чат з ботом |\n"
            "| 7 | Дізнайтесь свій числовий Id у Telegram: у пошуку Telegram наберіть «userinfo» або «get my id», відкрийте будь-якого бота, що показує Id, → **Start**. Або без сторонніх ботів: напишіть своєму боту будь-що й відкрийте в браузері `https://api.telegram.org/bot<токен>/getUpdates` — число після `\"chat\":{\"id\":` | число на кшталт `123456789` — скопіюйте його |\n\n"
            "**Б. У Home Assistant**\n\n"
            "| Крок | Що зробити | Що побачите |\n|--:|:--|:--|\n"
            "| 8 | Кнопка нижче **«Підключити Telegram-бота»** (або: «Налаштування» внизу ліворуч → «Пристрої та служби» → «+ Додати інтеграцію» → пошук «Telegram bot») | «Ви хочете налаштувати Telegram bot?» → **OK** |\n"
            "| 9 | У вікні «Telegram bot», «Platform» — **Broadcast** (лише надсилати — для сповіщень досить) або **Polling** (ще й приймати) | Webhooks — не треба |\n"
            "| 10 | Поле **«API token»** — вставте токен (кроки 5) → **«Надіслати»**. «Additional settings» не чіпайте | «Успіх» → **«Готово»** |\n"
            "| 11 | «Налаштування» → «Пристрої та служби» → **«Telegram bot»** → угорі праворуч **«+ Add allowed chat ID»** → вікно «Add chat», поле **«Chat ID»** — ваш Id (крок 7) → «Надіслати» | «Успішно. Створено конфігурацію для …» → «Закінчити»; з'явиться `notify.…` (у вас — `notify.owner`) |\n"
            "| 12 | Чекайте до 5 хв: прийде **«✅ Telegram підключено»**. Тут угорі рядок «Куди» покаже Telegram. Перевірка будь-коли — кнопка **«Перевірити Telegram»** | повідомлення в Telegram |\n\n"
            "Не прийшло: (1) у своєму боті натиснули «Start» (крок 6)? (2) Id — саме ваш (крок 7)? (3) «Перевірити Telegram» → якщо в HA "
            "з'явилось «Telegram ще не підключено» — крок 11 не завершено. Токен бачите лише ви; загубили — @BotFather → `/revoke` → новий токен → "
            "«Telegram bot» → ⋮ → «Налаштувати повторно».")


def tg_section():
    return section(heading("Telegram-бот", "mdi:send-circle"),
                   full({"type": "markdown", "content":
                         "{% set t = states('input_text.notify_target') %}"
                         "{% if t.startswith('notify.') and t in (states.notify | map(attribute='entity_id') | list) %}**Telegram підключено:** `{{ t }}` — "
                         "сповіщення йдуть і в Telegram (з кнопками), і в HA (дзвіночок).\n\n"
                         "| Що вміє бот | Як |\n|:--|:--|\n"
                         "| Кнопки внизу чату | 📊 Стан · 🔋 Батарея · 💡 Світло · 🚨 Тривога · 🌤 Погода · 🧺 Прання · 🔁 Повтори · ❓ Що вмієш (немає кнопок — надішліть /start) |\n"
                         "| Світло в коридорі | «💡 Світло» → кнопки «Увімкнути», «Вимкнути», 10 / 50 / 100 % |\n"
                         "| Будь-яке питання | текстом, як голосом: «скільки заряду», «увімкни світло в коридорі», «курс долара», «погода у Львові» — команди дому, інакше онлайн-помічник |\n"
                         "| Сповіщення | з кнопками: плита — «Вимкнути плиту», світло й батарея — «Батарея», тривога — «Тривога», прання — «Прання» |\n"
                         "| Уночі | поза годинами озвучки — без звуку, крім початку тривоги, «скоро відключення», низького заряду, увімкненої плити, аварії BMS, автомата (відбій і «плита вимкнулась» — тихо) |\n"
                         "| Команди | /status /battery /light /alarm /weather /washer /repeat /menu |\n\n"
                         "Підключити ще раз чи інший чат — так само:\n\n"
                         "{% else %}**Telegram ще не підключено** — поки сповіщення приходять у HA (дзвіночок) і голосом на панелі.\n\n{% endif %}" + TG_STEPS}),
                   {"type": "button", "name": "Підключити Telegram-бота", "icon": "mdi:send-circle", "show_state": False, "icon_height": "36px",
                    "tap_action": {"action": "navigate", "navigation_path": "/config/integrations/dashboard/add?domain=telegram_bot"}},
                   {"type": "button", "name": "Перевірити Telegram", "icon": "mdi:message-check-outline", "show_state": False, "icon_height": "36px",
                    "tap_action": {"action": "perform-action", "perform_action": "script.turn_on", "target": {"entity_id": "script.notify_test_telegram"}}})


def notify_page(auto_eid):
    """auto_eid: id автоматизації → entity_id (з реєстру HA)."""
    def gcard(group, title, icon, ids):
        n = "{% set ns = namespace(k=0) %}{% for e in " + json.dumps([auto_eid[i] for i in ids]) + " %}{% if is_state(e, 'on') %}{% set ns.k = ns.k + 1 %}{% endif %}{% endfor %}"
        return full({"type": "custom:mushroom-template-card", "entity": "input_boolean." + group, "primary": "Увесь розділ «%s»" % title,
                     "secondary": n + "{% if is_state(entity, 'on') %}✅ розділ увімкнено · видів увімкнено: {{ ns.k }} з " + str(len(ids)) + "{% else %}⛔ розділ вимкнено — звідси нічого не надходить{% endif %}",
                     "multiline_secondary": True, "icon": icon, "color": "{{ 'blue' if is_state(entity, 'on') else 'disabled' }}",
                     "badge_icon": "{{ '' if is_state(entity, 'on') else 'mdi:bell-off' }}", "badge_color": "red",
                     "tap_action": {"action": "toggle"}, "hold_action": {"action": "more-info"}})
    def ncard(group, aid, name, icon, when_, what):
        on = "is_state(entity, 'on') and is_state('input_boolean." + group + "', 'on')"
        return full({"type": "custom:mushroom-template-card", "entity": auto_eid[aid], "primary": name,
                     "secondary": "{% set t = state_attr(entity, 'last_triggered') %}{{ '✅ надходить' if " + on + " else ('⛔ вимкнено' if not is_state(entity, 'on') else '⛔ вимкнено весь розділ') }}"
                                  " · востаннє: {{ as_local(as_datetime(t)).strftime('%d.%m о %H:%M') if t else 'ще не було' }}\nКоли: " + when_ + ".\nЩо: " + what + ".",
                     "multiline_secondary": True, "icon": icon, "color": "{{ 'green' if " + on + " else 'disabled' }}",
                     "badge_icon": "{{ '' if " + on + " else 'mdi:bell-off' }}", "badge_color": "red",
                     "tap_action": {"action": "toggle"}, "hold_action": {"action": "more-info"}})
    secs = [section(heading("Як і коли", "mdi:bell-cog"),
                    full({"type": "markdown", "content": NOTIFY_SUMMARY + "\n\n| Дія | Що робить |\n|:--|:--|\n"
                          "| Дотик по рядку виду | вмикає чи вимикає цей вид |\n"
                          "| Утримання рядка | подробиці й журнал |\n"
                          "| Рядок розділу | вмикає чи вимикає всі його види |\n"
                          "| Та сама тема | нове сповіщення замінює попереднє (світло зникло → з’явилося, тривога → відбій) |\n"
                          "| Години озвучки | можна й через північ (з 22:00 до 07:00) |"}),
                    tile("input_boolean.notify_voice_panel", "Озвучувати", "mdi:account-voice"),
                    tile("input_boolean.notify_panel_window", "Вікно на панелі", "mdi:message-text-outline"),
                    sel("select.panel_ha_vikno_spovishchennia_pislia_golosu_s", "Вікно після голосу"),
                    sel("input_select.notify_voice", "Голос"),
                    tile("input_datetime.notify_voice_from", "Озвучувати з", "mdi:clock-start"),
                    tile("input_datetime.notify_voice_until", "Озвучувати до", "mdi:clock-end"),
                    tile("binary_sensor.internet_available", "Інтернет", "mdi:web"),
                    tile("input_boolean.notify_voice_offline", "Офлайн — Лада", "mdi:web-off"),
                    # 08.11: голоси — один вибір для всього (tools/voices.py); Piper з вибору прибрано
                    full({"type": "markdown", "content": "| Голос | Який |\n|:--|:--|\n"
                          "| **Поліна**, **Остап** | Microsoft Edge — найприродніші, потрібен інтернет |\n"
                          "| **Google** | Google Перекладач — жіночий, швидкий, потрібен інтернет |\n\n"
                          "Вибір «Голос» — один на все: сповіщення, відповіді «Okay Nabu» і «Hey Jarvis», тест і проба.\n\n"
                          "| Без інтернету | Що відбувається |\n|:--|:--|\n"
                          "| «Офлайн — Лада» вимкнено (як зараз) | голосом мовчить; сповіщення — у HA (дзвіночок), на панелі текстом |\n"
                          "| «Офлайн — Лада» увімкнено | сповіщення каже Лада (Piper, швидка, якість гірша); інтернет є 2 хв — назад обраний голос |"}),
                    full(run_script("script.notify_test", "Надіслати тестове сповіщення", "mdi:send-check", "Надіслати тестове сповіщення?")))]
    for g, title, icon, items in NOTIFY_GROUPS:
        secs.append(section(heading(title, icon), gcard(g, title, icon, [i for i, *_ in items]),
                            *[ncard(g, i, n, ic, w, t) for i, n, ic, w, t in items]))
    secs.append(tg_section())
    secs.append(section(heading("Останні сповіщення (3 доби)", "mdi:history"),
                        full({"type": "logbook", "hours_to_show": 72, "entities": [auto_eid[i] for i, _ in NOTIFY_PAIRS]})))
    return {"title": "Сповіщення", "views": [{"type": "sections", "title": "Сповіщення", "path": "spovishchennia", "icon": "mdi:bell-cog",
                                             "max_columns": 3, "sections": secs}]}

system = {
    "type": "sections", "title": "Система", "path": "systema", "icon": "mdi:cog", "max_columns": 2,
    "sections": [
        section(heading("Сповіщення", "mdi:bell-ring-outline"),
                full({"type": "markdown", "content": NOTIFY_SUMMARY}),
                full({"type": "button", "name": "Сповіщення: що, коли, вимикачі", "icon": "mdi:bell-cog", "show_state": False, "icon_height": "36px",
                      "tap_action": {"action": "navigate", "navigation_path": "/dashboard-notify/spovishchennia"}})),
        tg_section(),   # 08.11: інструкція підключення Telegram-бота — і тут (власник: «добавь её в панель HA»)
        section(heading("NAS", "mdi:nas"),
                tile("sensor.dell_files_volume_1_status_2", "dell: стан"),
                tile("sensor.dell_files_volume_1_volume_used_2", "dell: зайнято"),
                tile("sensor.dell_files_temperature_2", "dell, °C"),
                tile("sensor.files_syno_volume_1_status", "syno: стан"),
                tile("sensor.files_syno_volume_1_volume_used", "syno: том 1"),
                tile("sensor.files_syno_volume_2_volume_used", "syno: том 2"),
                tile("sensor.files_syno_temperature", "syno, °C")),
        section(heading("Сервер Home Assistant", "mdi:home-assistant"),
                tile("sensor.home_assistant_host_disk_free", "Вільно на диску"),
                tile("sensor.home_assistant_host_disk_used", "Зайнято"),
                tile("sensor.home_assistant_core_cpu_percent", "Процесор"),
                tile("sensor.home_assistant_core_memory_percent", "Пам’ять")),
        section(heading("Роутер і плати", "mdi:router-wireless"),
                tile("binary_sensor.keenetic_gateway_wan_status", "Інтернет"),
                tile("sensor.keenetic_gateway_download_speed", "Отримання"),
                tile("sensor.keenetic_gateway_upload_speed", "Передавання"),
                full({"type": "markdown", "content": boards_md})),
        section(heading("Резервні копії", "mdi:backup-restore"),
                tile("sensor.backup_last_successful_automatic_backup", "Остання копія"),
                tile("sensor.backup_next_scheduled_automatic_backup", "Наступна копія"),
                tile("binary_sensor.files_connected", "Тека на роутері", "mdi:folder-network"),
                tile("sensor.backup_backup_manager_state", "Стан")),
        section(heading("Оновлення", "mdi:update"), full({"type": "markdown", "content": updates_md}))]}

N = "number.anenji_4200_protocol_1_"
B_ = "number.inv_set_"
SEL = "select.anenji_4200_protocol_1_"
SW = "switch.anenji_4200_protocol_1_"
def num(entity, name):
    return tile(entity, name, features=[{"type": "numeric-input", "style": "buttons"}])
def sw(entity, name):
    return tile(entity, name, icon_tap_action={"action": "more-info"})
def sel(entity, name):
    return tile(entity, name, features=[{"type": "select-options"}])
def tg_btn(name, icon, service, data, confirm):
    """Кнопка служби online_assistant.<service> (Telegram-доступ); confirm — питання перед дією."""
    ta = {"action": "perform-action", "perform_action": "online_assistant." + service, "data": data}
    if confirm:
        ta["confirmation"] = {"text": confirm}
    return {"type": "button", "name": name, "icon": icon, "show_state": False, "icon_height": "32px", "tap_action": ta}
warn = {"type": "markdown", "content":
    "**⚠️ Зміни діють у самому інверторі одразу.** Вийти за межі тут неможливо.\n\n"
    "| Налаштування | Зараз | Межі |\n|:--|--:|--:|\n"
    "| Заряд | {{ states('number.inv_set_bulk_voltage') | replace('.', ',') }} В | 25,0⁠–⁠25,2 |\n"
    "| Підтримка | {{ states('number.inv_set_float_voltage') | replace('.', ',') }} В | 24,0⁠–⁠25,1 |\n"
    "| Відключення без мережі | {{ states('number.inv_set_cutoff_voltage') | replace('.', ',') }} В | 20,0⁠–⁠23,0 |\n"
    "| На мережу нижче | {{ states('number.inv_set_back_to_grid_voltage') | replace('.', ',') }} В | 21,0⁠–⁠25,1 |\n"
    "| Струм заряду | {{ states('number.inv_set_max_charge_current') | float(0) | int }} А | 10⁠–⁠80 |\n"
    "| Струм від мережі | {{ states('number.inv_set_max_ac_charge_current') | float(0) | int }} А | 2⁠–⁠80 |\n\n"
    "| Що | Чому |\n|:--|:--|\n"
    "| Підтримка 24,8 В | з 03.11 — «підзаряд з 95 %» |\n"
    "| Відключення 21,0 В | рекомендація: запас ~12 % на старіння |\n"
    "| Батарея | 6 Li-ion (Tesla), максимум 25,2 В |"}
soc_warn = {"type": "markdown", "content":
    "**Пороги у % інвертор рахує за своїм зарядом — а він завищений:**\n\n"
    "| Інвертор показує | Насправді |\n|--:|--:|\n| 10 % | ≈ 0 % |\n| 20 % | ≈ 3 % |\n| 30 % | ≈ 10 % |\n\n"
    "Надійніше керувати порогами за напругою."}
BTN = "button.anenji_4200_protocol_1_"
def action(entity, name, icon, question):
    return {"type": "button", "name": name, "icon": icon, "show_state": False,
            "tap_action": {"action": "perform-action", "perform_action": "button.press", "target": {"entity_id": entity},
                           "confirmation": {"text": question}},
            "hold_action": {"action": "more-info"}, "entity": entity, "icon_height": "36px"}
def row(*cards):
    return full({"type": "horizontal-stack", "cards": list(cards)})
def press_set(entity, value, name, question):
    return {"type": "button", "name": name, "show_icon": False, "show_state": False,
            "tap_action": {"action": "perform-action", "perform_action": "number.set_value", "target": {"entity_id": entity},
                           "data": {"value": value}, "confirmation": {"text": question}}}
danger = {"type": "markdown", "content":
    "**⚠️ Ці налаштування можуть пошкодити батарею або вимкнути живлення.**\n\n"
    "| Не змінювати | Чому |\n|:--|:--|\n"
    "| Тип батареї | AGM/FLD заряджають до 28,2 В (модулям — 25,2 В); Li1–Li4 без BMS — помилка |\n"
    "| Режим виходу: «Один інвертор» | інвертор один |\n"
    "| Вирівнювальний заряд: вимкнений | шкідливий для Li-ion |\n"
    "| Кнопки «EQ» і «Скинути» | вимкнені навмисно: скидання = напруги для свинцевих |\n\n"
    "Тип зараз «Невідомо» — інвертор працює з ручними напругами. Увімкнути кнопки: Налаштування → Пристрої → Інвертор Anenji 4200."}
inverter = {
    "type": "sections", "title": "Інвертор", "path": "invertor", "icon": "mdi:sine-wave", "max_columns": 2,
    "sections": [
        section(heading("Режими роботи", "mdi:tune"),
                sel("select.inv_set_output_priority", "Пріор. виходу"),
                sel("select.inv_set_charge_priority", "Пріор. заряду"),
                sel("select.inv_set_input_range", "Вхідна напруга"),
                sw(SW + "power_saving", "Економія"),
                sw(SW + "overload_bypass", "Байпас"),
                sw(SW + "overload_restart", "Рестарт: перевантаження"),
                sw(SW + "over_temperature_restart", "Рестарт: перегрів"),
                sw(SW + "auto_ac_output", "Авто вихід AC")),
        section(heading("Заряд батареї", "mdi:battery-charging-high"), full(warn),
                num(B_ + "bulk_voltage", "Напруга заряду"),
                num(B_ + "float_voltage", "Підтримка, В"),
                num(B_ + "max_charge_current", "Струм заряду"),
                num(B_ + "max_ac_charge_current", "Струм мережі"),
                num(B_ + "cv_to_float_time", "До підтримки")),
        section(heading("Захист батареї", "mdi:battery-alert-variant-outline"),
                num(B_ + "cutoff_voltage", "Відключення, В"),
                num(B_ + "back_to_grid_voltage", "На мережу, В"),
                sel("select.inv_set_back_to_battery", "На батарею, В"),
                num(B_ + "overvoltage", "Перенапруга"),
                full(soc_warn),
                num(B_ + "soc_cutoff", "Відключення, %"),
                num(B_ + "soc_grid_protect", "Захист, %"),
                num(B_ + "soc_recovery", "Відновлення, %")),
        section(heading("Вихід інвертора", "mdi:power-socket-eu"),
                full(utile(INV + "output_rating_voltage", "Вихідна напруга", "mdi:sine-wave", "В", 0)),
                row(*[press_set(N + "output_rating_voltage", v, "%d В" % v, "Встановити вихідну напругу %d В?" % v) for v in (220, 230, 240)]),
                full(utile(INV + "output_rating_frequency", "Частота", "mdi:sine-wave", "Гц", 0)),
                row(*[press_set(N + "output_rating_frequency", v, "%d Гц" % v, "Встановити частоту %d Гц? Зміна частоти може пошкодити техніку, розраховану на 50 Гц." % v) for v in (50, 60)]),
                full(sel("select.inv_set_turn_on_mode", "Спосіб увімкнення"))),
        section(heading("Екран і звук", "mdi:monitor-dashboard"),
                sel("select.inv_set_buzzer", "Звук"),
                sw(SW + "beeps_while_primary_source_is_interrupted", "Звук: мережа"),
                sw(SW + "lcd_backlight", "Підсвітка"),
                sw(SW + "lcd_auto_return", "На головну")),
        section(heading("Сервіс", "mdi:wrench-outline"),
                row(action(BTN + "exit_fault_mode", "Вийти з аварії", "mdi:restart-alert", "Скинути аварійний стан інвертора?"),
                    action(BTN + "clear_record", "Очистити журнал", "mdi:notebook-remove-outline", "Очистити журнал аварій інвертора?")),
                row(action(BTN + "remote_turn_on", "Увімкнути", "mdi:power", "Увімкнути інвертор дистанційно?"),
                    action(BTN + "remote_shutdown", "Вимкнути", "mdi:power-off", "ВИМКНУТИ інвертор? Пропаде живлення всього, що підключено до інвертора, зокрема цього сервера, якщо він живиться від нього."))),
        section(heading("Небезпечні налаштування", "mdi:alert"), full(danger),
                sel("select.inv_set_battery_type", "Тип батареї"),
                tile("sensor.inv_battery_type_uk", "Тип батареї (як читає інвертор)", "mdi:battery"),
                sel("select.inv_set_output_mode", "Режим виходу (паралель)"),
                sw(SW + "battery_equalization", "Вирівнювання"),
                num(B_ + "eq_voltage", "EQ: напруга"),
                num(B_ + "eq_time", "EQ: тривалість"),
                num(B_ + "eq_timeout", "EQ: тайм-аут"),
                num(B_ + "eq_interval", "EQ: інтервал")),
        section(heading("Стан інвертора", "mdi:information-outline"),
                tile("sensor.inv_output_mode_uk", "Режим виходу", "mdi:power-socket-eu"),
                tile("sensor.inv_mode_uk", "Режим роботи", "mdi:sine-wave"),
                tile(INV + "power_flow_status", "Потік енергії"),
                tile("sensor.inverter_warnings", "Попередження", "mdi:alert-outline"),
                tile(INV + "fault_code", "Код помилки", "mdi:alert-octagon-outline"),
                tile(INV + "inverter_temperature", "Температура"),
                tile(INV + "dcdc_temperature", "DC-DC, °C"),
                tile("sensor.inv_logger_status_uk", "Логер", "mdi:lan-connect"))]}

# Панель ES3C28P: усі її налаштування в одному місці (власник 03.11: «настройка отображения и все настройки панели …
# интеграция в homeassistant»). Те саме можна змінити й на самій панелі — значення спільні.
P = "panel_ha_"
def pnum(entity, name):
    return tile(entity, name, features=[{"type": "numeric-input", "style": "slider"}])
def radio_btn(name, icon, service, data):
    """Кнопка радіо панелі: script.radio_play / script.radio_stop з полями (Т105)."""
    return {"type": "button", "name": name, "icon": icon, "show_state": False, "icon_height": "32px",
            "tap_action": {"action": "perform-action", "perform_action": service, "data": data}}
panel_view = {
    "type": "sections", "title": "Панель", "path": "panel", "icon": "mdi:tablet-dashboard", "max_columns": 2,
    "sections": [
        section(heading("Екран", "mdi:monitor"),
                pnum("number." + P + "screen_brightness", "Яскравість"),
                sel("select." + P + "screen_dim_after", "Пригашення"),
                pnum("number." + P + "screen_dim_level", "Пригашено"),
                tile("switch." + P + "night_mode", "Нічний режим", "mdi:weather-night"),
                # Б74 (07.11): кожна функція — зі своїм вимикачем і тут, і в меню панелі
                tile("switch." + P + "screensaver", "Заставка", "mdi:clock-digital"),
                tile("switch." + P + "animations", "Анімації", "mdi:animation-play"),
                tile("switch." + P + "room_temperature_in_status_bar", "Кімната вгорі", "mdi:home-thermometer"),
                sel("select." + P + "forecast_view", "Прогноз з «Дім»"),
                sel("select." + P + "night_mode_from", "Ніч з"),
                sel("select." + P + "night_mode_until", "Ніч до"),
                sel("select." + P + "night_brightness", "Уночі"),
                full({"type": "markdown", "content": "| Екран | Коли |\n|:--|:--|\n"
                      "| Яскравий («Яскравість») | дотик, сповіщення, голос |\n"
                      "| Пригашений («Яскравість пригашеного») | після «Пригашати через» без дотиків |\n"
                      "| Нічний (не яскравіше «Яскравість уночі») | у години нічного режиму, якщо його ввімкнено |\n"
                      "| Повністю гасне | ніколи — сну немає |"})),
        # 08.11 (власник: «добавь световое оповещение событий и действий светодиодом») — окрема секція з усіма вимикачами
        section(heading("Світлодіод", "mdi:led-on"),
                tile("switch." + P + "status_led_enabled", "Світлодіод", "mdi:led-on"),
                pnum("number." + P + "status_led_brightness", "Яскравість"),
                tile("switch." + P + "status_led_events", "Події", "mdi:alarm-light-outline"),
                tile("switch." + P + "status_led_actions", "Дії", "mdi:gesture-tap"),
                tile("switch." + P + "status_led_new_notification", "Нове сповіщення", "mdi:bell-badge-outline"),
                sel("select." + P + "status_led_at_night", "Уночі"),
                # 10.11 (Т86, власник: «световые оповещения - тоже с переключателями»): сповіщення HA на світлодіоді — за видами
                tile("input_boolean.notify_led_grid", "Світло, автомат", "mdi:transmission-tower"),
                tile("input_boolean.notify_led_battery", "Батарея", "mdi:battery-alert-variant-outline"),
                tile("input_boolean.notify_led_inverter", "Інвертор", "mdi:sine-wave"),
                tile("input_boolean.notify_led_washer", "Пральна машина", "mdi:washing-machine"),
                tile("input_boolean.notify_led_hob", "Плита", "mdi:stove"),
                tile("input_boolean.notify_led_alarm", "Тривоги", "mdi:alarm-light-outline"),
                tile("input_boolean.notify_led_system", "Система", "mdi:server-network"),
                tile("input_boolean.notify_led_reminder", "Нагадування", "mdi:bell-ring-outline"),
                full({"type": "markdown", "content": "| Вимикач | Що робить |\n|:--|:--|\n"
                      "| Світлодіод | усе світіння (вимкнено — темний завжди) |\n"
                      "| Події / Дії / Нове сповіщення | спалахи подій (і таймера), підтвердження команд, нагадування «є непрочитане» |\n"
                      "| Світло, автомат … Нагадування | спалах і «нове сповіщення» лише цього виду; голос, Telegram і екран лишаються |"}),
                full({"type": "markdown", "content": "| Колір | Що |\n|:--|:--|\n"
                      "| червоний | тривога (часто блимає на початку, далі «дихає»), аварія, помилка |\n"
                      "| помаранчевий | світло зникло, немає світла, попередження |\n"
                      "| зелений | відбій, світло з'явилося, команду виконано |\n"
                      "| жовтий | сповіщення, таймер; раз на 3 с — нове сповіщення, доки не торкнетесь екрана |\n"
                      "| блакитний | помічник слухає / думає / відповідає |\n"
                      "| бузковий | немає зв'язку з Home Assistant |\n\n"
                      "«Уночі» — у години нічного режиму (секція «Екран»): як удень, тьмяно, лише тривога або вимкнено."})),
        # 08.11: «Звук і голос» (1681 px поруч з 814) — двома секціями схожої висоти (власник: «поправь расположения панелей»)
        section(heading("Звук", "mdi:volume-high"),
                full(tile("media_player." + P + "speaker", "Динамік", features=[{"type": "media-player-volume-slider"}])),
                tile("switch." + P + "touch_sound", "Звук дотиків", "mdi:gesture-tap"),
                tile("switch." + P + "menu_sound", "Звук меню", "mdi:menu-open"),
                {"type": "button", "name": "Тест звуку", "icon": "mdi:bell-ring", "show_state": False, "icon_height": "36px",
                 "tap_action": {"action": "perform-action", "perform_action": "script.turn_on", "target": {"entity_id": "script.panel_sound_test"}}},
                # 07.11: повтор останнього сповіщення/відповіді на панелі (голосом — «повтори»)
                {"type": "button", "name": "Повторити", "icon": "mdi:replay", "show_state": False, "icon_height": "36px",
                 "tap_action": {"action": "perform-action", "perform_action": "script.turn_on", "target": {"entity_id": "script.panel_repeat"}}},
                full({"type": "entities", "title": "Що повториться", "entities": [{"entity": "input_text.last_notification", "name": "Останнє сповіщення"},
                                                                                {"entity": "input_text.last_answer", "name": "Остання відповідь"}]})),
        # 10.11 (Т81, власник: «Добавить выключатели голосовых оповещений в ha»; «все выключатели в панели настройки дисплея
        # в ha»): усі вимикачі озвучки — тут; за видами — input_boolean.notify_say_* (tools/mk_notify_settings.py)
        section(heading("Голосові сповіщення", "mdi:bullhorn-outline"),
                tile("input_boolean.notify_voice_panel", "Озвучувати", "mdi:account-voice"),
                tile("input_boolean.notify_panel_window", "Вікно на панелі", "mdi:message-text-outline"),   # ≤15 знаків — у пару
                # 15.11 (власник: «окно … показывается после завершения голоса 4 секунды и закрывается»): скільки тримати вікно
                sel("select." + P + "vikno_spovishchennia_pislia_golosu_s", "Вікно після голосу"),
                tile("switch." + P + "announcement_auto_repeat", "Автоповтор", "mdi:replay"),
                tile("input_datetime.notify_voice_from", "Озвучувати з", "mdi:clock-start"),
                tile("input_datetime.notify_voice_until", "Озвучувати до", "mdi:clock-end"),
                tile("input_boolean.notify_say_grid", "Світло, автомат", "mdi:transmission-tower"),
                tile("input_boolean.notify_say_battery", "Батарея", "mdi:battery-alert-variant-outline"),
                tile("input_boolean.notify_say_inverter", "Інвертор", "mdi:sine-wave"),
                tile("input_boolean.notify_say_washer", "Пральна машина", "mdi:washing-machine"),
                tile("input_boolean.notify_say_hob", "Плита", "mdi:stove"),
                tile("input_boolean.notify_say_alarm", "Тривоги", "mdi:alarm-light-outline"),
                tile("input_boolean.notify_say_system", "Система", "mdi:server-network"),
                tile("input_boolean.notify_say_reminder", "Нагадування", "mdi:bell-ring-outline"),
                tile("input_boolean.notify_say_timer", "Таймер", "mdi:timer-outline"),
                full({"type": "markdown", "content": "| Вимикач | Що робить |\n|:--|:--|\n"
                      "| Озвучувати | головний: вимкнено — панель не озвучує сповіщень і нагадувань (голосом: «выключи звук» / «включи звук») |\n"
                      "| Озвучувати з … до | години озвучки; поза ними — лише Telegram і екран (нагадування — і вночі) |\n"
                      "| Вікно на панелі | сповіщення ще й вікном-таблицею на екрані панелі — у ті самі години; у вікні «Повторити» — сказати ще раз |\n"
                      "| Світло, автомат … Нагадування | озвучка лише цього виду; Telegram, екран і світлодіод лишаються |\n"
                      "| Таймер | фраза «Час вийшов»; дзвінок самої панелі — завжди |\n"
                      "| Автоповтор | сповіщення, що не прозвучало, панель просить HA сказати ще раз |\n\n"
                      "Вимкнути вид повністю (і в Telegram) — сторінка «Сповіщення»."})),
        section(heading("Голос", "mdi:account-voice"),
                # 08.11: один голос для всього (tools/voices.py) — сповіщення, «Okay Nabu», «Hey Jarvis», тест і проба
                full(tile("input_select.notify_voice", "Голос", "mdi:account-voice", features=[{"type": "select-options"}])),
                # 07.11 (Б66): почути саме обраний голос
                {"type": "button", "name": "Проба голосу", "icon": "mdi:account-voice", "show_state": False, "icon_height": "36px",
                 "tap_action": {"action": "perform-action", "perform_action": "script.turn_on", "target": {"entity_id": "script.panel_voice_demo"}}},
                tile("switch." + P + "microphone_mute", "Без мікрофона", "mdi:microphone-off"),
                sel("select." + P + "microphone_sensitivity", "Чутливість"),
                # 10.11: два слова — для команд і для онлайн-помічника (Okay Nabu / Hey Jarvis / Hey Mycroft / Alexa / немає)
                sel("select." + P + "slovo_dlia_komand", "Слово для команд"),
                sel("select." + P + "slovo_dlia_onlain_pomichnika", "Слово для онлайн-помічника"),
                sel("select." + P + "wake_word_sensitivity", "Чутливість слова"),
                # 10.11: «стоп» без слова й вирізання свого голосу (шумодав) — поки панель говорить
                tile("switch." + P + "stop_bez_slova_probudzhennia", "«Стоп» без слова", "mdi:hand-back-left"),
                tile("switch." + P + "chuti_mene_koli_panel_govorit", "Шумодав", "mdi:account-voice"),
                # Б74 (08.11): решта налаштувань голосу — і тут, і в меню панелі
                sel("select." + P + "finished_speaking_detection", "Кінець фрази"),
                tile("switch." + P + "speak_errors", "Озвучувати помилки", "mdi:alert-circle-outline"),
                # 10.11 (Т87): двічі поспіль «помічник не запустився» за 3 хв — панель перезапускається сама
                tile("switch." + P + "samovidnovlennia_golosu", "Самовідновлення", "mdi:restart-alert"),
                tile("input_boolean.notify_voice_offline", "Офлайн — Лада", "mdi:web-off"),
                tile("binary_sensor.internet_available", "Інтернет", "mdi:web"),
                # 13.11 (Т115): голоси Edge через свій шар синтезу (online_assistant tts.py); вимкнено — штатний Edge TTS, як було
                tile("input_boolean.tts_robust", "Надійний синтез", "mdi:shield-check"),
                full({"type": "markdown", "content":
                      "{% set s = states.tts.edge_robust %}{% if s is none or s.state == 'unavailable' %}"
                      "**Надійний синтез:** сутності немає — голос іде через штатний Edge TTS."
                      "{% else %}{% set a = s.attributes %}{% set f = a.get('остання фраза: до першого звуку, мс') %}{% set t = a.get('остання фраза: усього, мс') %}"
                      "**Надійний синтез{{ ' вимкнено — працює штатний Edge TTS' if is_state('input_boolean.tts_robust', 'off') else '' }}:** "
                      "з {{ a.get('лічба з', '—') }} озвучено фраз — {{ a.get('фраз озвучено', 0) }}, "
                      "підстраховок — {{ a.get(\"підстраховок (додаткових з'єднань)\", 0) }}, продовжень після обриву — {{ a.get('продовжень після обриву', 0) }}, "
                      "не озвучено — {{ a.get('збоїв (фраза не озвучена)', 0) }}"
                      "{% if a.get('озвучено штатним після помилки', 0) %}, штатним після помилки — {{ a.get('озвучено штатним після помилки') }}{% endif %}."
                      "{% if f is number %} Остання фраза: звук почався за {{ '%.1f' | format(f / 1000) | replace('.', ',') }} с"
                      "{% if t is number %}, уся — за {{ '%.1f' | format(t / 1000) | replace('.', ',') }} с{% endif %}.{% endif %}"
                      "{% if a.get('останній збій') %}\n\nОстанній збій: {{ a.get('останній збій') }}{% endif %}"
                      "{% if a.get('остання підстраховка') %}\n\nОстання підстраховка: {{ a.get('остання підстраховка') }}{% endif %}{% endif %}"}),
                full({"type": "markdown", "content": "| Голос | Як |\n|:--|:--|\n"
                      "| Почати | «Okay Nabu» (команди дому) або кнопка «Говорити» на панелі; «Hey Jarvis» — онлайн-помічник (див. нижче) |\n"
                      "| Мова команд | російська — Speech-to-Phrase української не знає |\n"
                      "| Голос | один на все: сповіщення, відповіді «Okay Nabu» і «Hey Jarvis», тест і проба (Поліна, Остап, Google) |\n"
                      "| Чутливість слова | «середня» — «Hey Jarvis» відгукується легше; «висока» — ще легше, але частіше випадково |\n"
                      "| Надійний синтез | голоси Поліни й Остапа через свій шар: якщо сервіс не відповів за 2,5 с — друге з'єднання, звук іде одразу (початок за ~1 с), довга відповідь — без пауз на кожній комі. Вимкнено — штатний Edge TTS, як було до 13.11 (для порівняння; уже озвучені фрази ще кілька хвилин звучать із пам'яті) |\n"
                      "| Самовідновлення | двічі поспіль за 3 хв «помічник не запустився» — панель сама перезапускається (~20 с; причина — у «Причина перезапуску») |\n"
                      "| Приклади | «какой заряд батареи», «когда отключится инвертор», «есть ли свет», «сколько потребляет квартира», «включи свет», «яркость 50 процентов», «какая погода» |"})),
        # 13–14.11 (Т105, власник: «радио на панели»): радіо панелі — вимикач, станція (список — tools/mk_radio.py), гучність
        section(heading("Радіо на панелі", "mdi:radio"),
                tile("switch." + P + "radio", "Радіо", "mdi:radio"),
                tile("sensor." + P + "radio", "Стан", "mdi:radio-tower"),
                full(sel("input_select.radio_station", "Станція")),
                row(radio_btn("Попередня", "mdi:skip-previous", "script.radio_play", {"step": -1}),
                    radio_btn("Увімкнути", "mdi:play", "script.radio_play", {}),
                    radio_btn("Наступна", "mdi:skip-next", "script.radio_play", {"step": 1}),
                    radio_btn("Вимкнути", "mdi:stop", "script.radio_stop", {})),
                full(pnum("number." + P + "guchnist_radio", "Гучність радіо")),
                # 14.11 (власник: «сделай каталог станций и добавь новые: как в проекте радио»): список станцій редагується на
                # сторінці «Радіо» (бічне меню HA; custom_components/online_assistant/www/radio-panel.js) — кнопка біля даних
                full({"type": "button", "name": "Каталог станцій: знайти, додати, прибрати, переставити", "icon": "mdi:playlist-edit",
                      "show_state": False, "icon_height": "32px", "tap_action": {"action": "navigate", "navigation_path": "/radio"}}),
                full({"type": "markdown", "content": "| Радіо | Як |\n|:--|:--|\n"
                      "| Увімкнути | тут, голосом («увімкни радіо», «включи радио Рокс») або на панелі: значок радіо внизу екрана (п'ятий) — екран відтворення зі списком станцій |\n"
                      "| Станція | вибір у списку вище одразу перемикає, якщо радіо ввімкнене; голосом — «наступна станція», «попередня станція», «увімкни радіо <назва>» |\n"
                      "| Гучність | частка гучності панелі: оголошення й відповіді звучать на повній, радіо — тихіше («радіо гучніше», «радіо тихіше», «гучність радіо 30 відсотків») |\n"
                      "| Оголошення й помічник | перебивають радіо; воно повертається само, щойно панель договорила |\n"
                      "| Вимкнути | «вимкни радіо», «тишина», кнопка тут або на екрані радіо панелі |\n"
                      "| Станції | {{ state_attr('input_select.radio_station', 'options') | count }} — список на сторінці «Радіо» в бічному меню (кнопка вище): пошук у вільних каталогах, додати за адресою, прибрати, переставити, імпорт і експорт файла playlist.csv радіо. MP3 панель грає сама (і без HA), решту перекодовує HA |\n"
                      "| З медіабраузера HA | «відтворити» на «Панель HA Speaker» — теж у режимі радіо (назва — «з Home Assistant») |"})),
        # 14.11 (власник: «добавь все настройки звука с радио»): звук радіо як у ПОТУЖНОМУ РАДІО — ті самі налаштування, що
        # на панелі «Налаштування» → «Звук» (ha-panel-es3c28p/esphome/sound_dsp.yaml). Діє на радіо; голос і оголошення — як були.
        section(heading("Звук радіо: еквалайзер і обробка", "mdi:equalizer"),
                tile("switch." + P + "ekvalaizer", "Еквалайзер", "mdi:equalizer"),
                sel("select." + P + "ekvalaizer_preset", "Пресет"),
                pnum("number." + P + "ekvalaizer_31_gts", "31 Гц"),
                pnum("number." + P + "ekvalaizer_62_gts", "62 Гц"),
                pnum("number." + P + "ekvalaizer_125_gts", "125 Гц"),
                pnum("number." + P + "ekvalaizer_250_gts", "250 Гц"),
                pnum("number." + P + "ekvalaizer_500_gts", "500 Гц"),
                pnum("number." + P + "ekvalaizer_1_kgts", "1 кГц"),
                pnum("number." + P + "ekvalaizer_2_kgts", "2 кГц"),
                pnum("number." + P + "ekvalaizer_4_kgts", "4 кГц"),
                pnum("number." + P + "ekvalaizer_8_kgts", "8 кГц"),
                pnum("number." + P + "ekvalaizer_16_kgts", "16 кГц"),
                full(sel("select." + P + "zakhist_dinamika_vid_khripu", "Захист динаміка")),
                full(sel("select." + P + "virtualnii_bas", "Віртуальний бас")),
                full(sel("select." + P + "tonkompensatsiia_na_tikhii_guchnosti", "Тонкомпенсація, коли тихо")),
                # 15.11 (Т132, власник: «делай «Під кімнату»»): поправка під кімнату — панель ~1 хв грає тони й слухає себе
                tile("switch." + P + "popravka_pid_kimnatu", "Поправка під кімнату", "mdi:home-sound-in"),
                action("button." + P + "pid_kimnatu_zmiriati", "Зміряти кімнату", "mdi:waveform",
                       "Зміряти кімнату? Панель ~1 хв гратиме тони й слухатиме себе — у кімнаті має бути тихо. Друге натискання — зупинити."),
                full(tile("sensor." + P + "pid_kimnatu_stan", "Під кімнату", "mdi:home-sound-in")),
                full({"type": "markdown", "content": "| Що | Як |\n|:--|:--|\n"
                      "| Еквалайзер | 10 смуг ±12 дБ; пресет вмикає й ставить смуги, зміна смуги — пресет «свій» |\n"
                      "| Захист динаміка | зрізає низ, який маленький динамік не грає, а хрипить (м'який — від 100 Гц, сильний — від 160 Гц) |\n"
                      "| Віртуальний бас | зрізаний низ — його гармоніками: вухо саме «добудовує» бас |\n"
                      "| Тонкомпенсація | на тихій гучності підіймає низ і верх (вухо там гірше чує) |\n"
                      "| Під кімнату | панель ~1 хв грає тони й слухає себе мікрофоном, вирівнює звук динаміка в цій кімнаті (як у радіо); у кімнаті має бути тихо; радіо на цей час — пауза |\n"
                      "| На що діє | лише на радіо; голос помічника й оголошення звучать як були |\n"
                      "| Те саме на панелі | «Налаштування» → «Звук» → «Еквалайзер» / «Під кімнату» / «Обробка» |"})),
        # 10.11 (власник: «интерактивное меню настроек для редактирования существующих команд и их действий и добавления
        # новых»): команди — автоматизації HA з тригером «Речення»; редагуються в редакторі HA (фрази, дії, відповідь).
        # Каталог (tools/mk_voice.py) правок власника не затирає; свої команди — tools/mk_voice_editor.py (зразок).
        section(heading("Голосові команди", "mdi:text-box-edit-outline"),
                {"type": "button", "name": "Нова команда", "icon": "mdi:plus-circle-outline", "show_state": False, "icon_height": "36px",
                 "tap_action": {"action": "navigate", "navigation_path": "/config/automation/edit/new"}},
                {"type": "button", "name": "Зразок", "icon": "mdi:content-copy", "show_state": False, "icon_height": "36px",
                 "tap_action": {"action": "navigate", "navigation_path": "/config/automation/edit/voice_user_zrazok"}},
                {"type": "button", "name": "Застосувати фрази", "icon": "mdi:school-outline", "show_state": False, "icon_height": "36px",
                 "tap_action": {"action": "perform-action", "perform_action": "script.turn_on", "target": {"entity_id": "script.voice_retrain"},
                                "confirmation": {"text": "Перевчити розпізнавання фраз? 1–4 хв голос розпізнаватиме лише онлайн."}}},
                full({"type": "markdown", "content":
                      "| Голосові команди | Як |\n|:--|:--|\n"
                      "| Змінити команду | натиснути назву нижче → **«Коли»**: тригер «Речення» — фрази (кожна окремо; `[необов'язкове]`, "
                      "`(а\|б)` — варіанти); **«Тоді»**: дії (пристрій, служба, сценарій) і «Встановити відповідь розмови» — що скаже панель |\n"
                      "| Нова команда | «Нова команда» (порожня) або «Зразок» → ⋮ → «Дублювати»; назву почати з «Голос:» — тоді вона в переліку «Свої» |\n"
                      "| Після змін фраз | «Застосувати фрази» — розпізнавання вчить їх заново (1–4 хв) |\n"
                      "| Оновлення каталогу | змінені вами команди не затираються; ваші власні — не чіпаються |\n\n"
                      "{% set ns = namespace(own=[], cat=[]) %}"
                      "{% for s in states.automation | sort(attribute='name') %}{% set i = s.attributes.id | default('') | string %}"
                      "{% if i.startswith('voice_user_') or (s.name.startswith('Голос') and i.isdigit()) %}"
                      "{% set ns.own = ns.own + [[s.name, i]] %}{% elif i.startswith('voice_') %}{% set ns.cat = ns.cat + [[s.name, i]] %}{% endif %}"
                      "{% endfor %}"
                      "**Свої команди ({{ ns.own | count }}):** {% for n, i in ns.own %}[{{ n | replace('Голос: ', '') }}](/config/automation/edit/{{ i }})"
                      "{{ ' · ' if not loop.last }}{% endfor %}\n\n"
                      "**Каталог ({{ ns.cat | count }}):** {% for n, i in ns.cat %}[{{ n | replace('Голос: ', '') }}](/config/automation/edit/{{ i }})"
                      "{{ ' · ' if not loop.last }}{% endfor %}"})),
        # Прошивка панелі (власник 07.11: «не вижу настройки для обновления дисплея и меню для выбора и загрузки
        # прошивки»): оновлення через HA без USB; збірки кладе ~/Documents/ha-panel-es3c28p/tools/publish_ota.py
        section(heading("Прошивка панелі", "mdi:chip"),
                full(tile("update." + P + "proshivka", "Прошивка", "mdi:chip", features=[{"type": "update-actions", "backup": "no"}])),
                {"type": "button", "name": "Перевірити", "icon": "mdi:update", "show_state": False, "icon_height": "36px",
                 "tap_action": {"action": "perform-action", "perform_action": "button.press",
                                "target": {"entity_id": "button." + P + "pereviriti_onovlennia"}}},
                {"type": "button", "name": "Встановити вибрану", "icon": "mdi:download", "show_state": False, "icon_height": "36px",
                 "tap_action": {"action": "perform-action", "perform_action": "script.turn_on", "target": {"entity_id": "script.panel_fw_install"},
                                "confirmation": {"text": "Встановити вибрану прошивку на панель? Панель ~1 хв буде без екрана й голосу."}}},
                full(tile("input_select.proshivka_paneli_versiia", "Версія для встановлення", "mdi:chip", features=[{"type": "select-options"}])),
                full({"type": "markdown", "content": "| Прошивка | Як |\n|:--|:--|\n"
                      "| Нова збірка | з'являється тут сама (панель перевіряє раз на 30 хв або кнопкою «Перевірити») — «Встановити» в плитці «Прошивка» |\n"
                      "| Інша версія (і старіша) | виберіть у «Версія для встановлення» → «Встановити вибрану» |\n"
                      "| Під час оновлення | на екрані панелі — вікно з відсотками; ~1 хв без екрана й голосу, потім перезапуск |\n"
                      "| Якщо не вдалося | панель лишається на попередній прошивці й показує код помилки |"})),
        # Онлайн-помічник (власник 08.11: «добавь полноценного онлайн помощника типа gpt или deepseek»)
        section(heading("Онлайн-помічник", "mdi:creation"),
                full(sel("select." + P + "assistant", "Помічник для слова команд")),
                full(sel("select." + P + "assistant_2", "Помічник для слова онлайн-помічника")),
                # слоти HA ставить сам автомат wake_word_sync за двома виборами панелі (секція «Голос»)
                full(sel("select." + P + "wake_word", "Слот 1 (ставиться сам)")),
                full(sel("select." + P + "wake_word_2", "Слот 2 (ставиться сам)")),
                full({"type": "markdown", "content": "| Онлайн-помічник | |\n|:--|:--|\n"
                      "| Як звернутися | «**Hey Jarvis**» — будь-яке питання вільними словами; «**Okay Nabu**» — команди дому, а незнайома фраза теж іде онлайн-помічнику |\n"
                      "| Що вміє | відповідає на загальні питання; свіже з інтернету (курси НБУ, новини, погода в будь-якому місті, пошук); про дім — з живих даних HA; команди дому виконує сам HA |\n"
                      "| Модель | Groq (ваш ключ) — швидко; на ліміт безкоштовного Groq (≈8 тис. токенів за хвилину) чекає до 12 с; запасний — безкоштовний, одна відповідь на 45 с |\n"
                      "| Розпізнавання | «Hey Jarvis» — Groq Whisper (~1 с, без нього — Whisper на сервері); «Okay Nabu» — перелік команд на сервері, незнайоме — Groq |\n"
                      "| Голос відповіді | той, що вибрано в «Голос» (секція «Голос») |"})),
        # 11.11 (Т98, власник: «сделай это через настройки дисплея в HA, чтобы я сам мог это сделать (напиши там полную инструкцию)»):
        # доступ до Telegram-бота для інших людей — online_assistant tgaccess.py (запит ловиться з журналу HA, кнопки — служби)
        section(heading("Telegram-бот: доступ", "mdi:account-key"),
                full({"type": "markdown", "content": "{% set r = states('sensor.telegram_bot_request') %}{% set a = states.sensor.telegram_bot_request %}{% if r not in ['немає', 'unknown', 'unavailable', ''] and a %}### 🔔 Новий запит\n**{{ r }}** {{ a.attributes.username or '' }} — чат {{ a.attributes.chat_id }}, {{ a.attributes.time }}\n\nНатисніть нижче: «Дозволити: перегляд», «Дозволити: повний» або «Відхилити».{% else %}Нових запитів немає. Щоб дати доступ іншій людині, попросіть її відкрити вашого бота в Telegram і написати «Старт» — запит з'явиться тут.{% endif %}"}),
                # 12.11 (власник: «имя указано не правильно… без упоминания конкретного названия бота — на будущую публикацию проекта,
                # и бот может быть изменен»): імені бота в тексті немає; хто підключений — питає в Telegram сам HA (getMe, tgaccess.py)
                full({"type": "markdown", "content": "{% set b = state_attr('sensor.telegram_bot_users', 'bot') %}{% set n = state_attr('sensor.telegram_bot_users', 'bot_name') %}{% set l = state_attr('sensor.telegram_bot_users', 'bot_link') %}{% if b %}**Підключений бот:** {{ b }}{% if n %} — «{{ n }}»{% endif %}\n\nПосилання для людини: {{ l }}\n\n_Ім'я й посилання HA бере із самого Telegram: заміните бота — рядок зміниться сам._{% else %}**Підключений бот:** не визначено — перевірте інтеграцію «Telegram bot» (Налаштування → Пристрої та служби) й інтернет.{% endif %}"}),
                # кнопки запиту — лише коли запит є
                dict(row(tg_btn("Дозволити: перегляд", "mdi:eye-check", "telegram_allow", {"full": False}, None),
                         tg_btn("Дозволити: повний", "mdi:key-plus", "telegram_allow", {"full": True},
                                "Дати цій людині повний доступ — керування домом, як у вас?"),
                         tg_btn("Відхилити", "mdi:account-cancel", "telegram_reject", {}, None)),
                     visibility=[{"condition": "state", "entity": "sensor.telegram_bot_request", "state_not": "немає"}]),
                full({"type": "markdown", "content": "**Хто має доступ до бота** ({{ states('sensor.telegram_bot_users') }})\n\n| Людина | Доступ | Сповіщення дому |\n|:--|:--|:--|\n{% for u in state_attr('sensor.telegram_bot_users', 'users') or [] %}| {{ u.name }} | {{ '🔑 повний' if u.access == 'повний' else '👁 перегляд і питання' }} | {{ ('🔔 ' ~ u.notify) if (u.notify is defined and u.notify.startswith('так')) else (('🔕 ' ~ u.notify) if u.notify is defined else '🔔 так') }} |\n{% endfor %}"}),
                full(sel("input_select.telegram_user_pick", "Людина")),
                row(tg_btn("Перегляд", "mdi:eye", "telegram_set_access", {"full": False}, None),
                    tg_btn("Повний доступ", "mdi:key", "telegram_set_access", {"full": True}, "Дати обраній людині повний доступ — керування домом?"),
                    tg_btn("Прибрати доступ", "mdi:account-remove", "telegram_remove", {}, "Прибрати обраній людині доступ до бота?")),
                # 14.11 (власник: «второму клиенту чат бота не приходят оповещения»): сповіщення дому — усім, кому відкрито доступ;
                # кому не треба — «Без сповіщень» (служба online_assistant.telegram_set_notify)
                row(tg_btn("Надсилати сповіщення", "mdi:bell-ring", "telegram_set_notify", {"on": True}, None),
                    tg_btn("Без сповіщень", "mdi:bell-off", "telegram_set_notify", {"on": False}, "Не надсилати обраній людині сповіщення дому?")),
                full({"type": "markdown", "content": "Сповіщення дому (світло, батарея, тривога, прання, плита…) надходять у Telegram **усім, кому відкрито доступ**. "
                      "Щоб комусь не надходили: оберіть людину вище → «Без сповіщень»; повернути — «Надсилати сповіщення». "
                      "Основному отримувачу («Куди надсилати» на сторінці «Сповіщення») вони надходять завжди."}),
                full({"type": "markdown", "content": "### Як дати доступ до бота іншій людині\n1. Надішліть людині посилання на вашого бота (рядок **«Підключений бот»** вище) або попросіть знайти його в Telegram за іменем з того ж рядка. Хай відкриє бота й натисне **«Старт»** (або напише будь-що).\n2. Бот відповість їй: «Запит на доступ надіслано власнику». Вам прийде повідомлення в Telegram і сповіщення в HA, а тут угорі з'явиться **«Новий запит»** — ім'я та номер чату.\n3. Натисніть одну з кнопок під запитом:\n   - **«Дозволити: перегляд»** — людина бачить стан дому кнопками (Стан, Батарея, Світло, Тривога, Погода, Прання, Повтори, Що вмієш, «Оновити») і може питати помічника; керувати нічим не може;\n   - **«Дозволити: повний»** — усе, як у вас: світло, плита, команди дому;\n   - **«Відхилити»** — бот повідомить людині, що доступу немає.\n4. Бот напише людині «Доступ надано» — їй лишається натиснути **/start**, і з'являться кнопки.\n\n**Змінити чи прибрати доступ:** оберіть людину в списку **«Людина»** і натисніть **«Перегляд»**, **«Повний доступ»** або **«Прибрати доступ»**. Бот повідомить людині про зміну.\n\n**Сповіщення** (тривоги, світло, батарея, плита…) надходять лише вам; іншим — тільки відповіді на їхні кнопки й питання.\n\n**Якщо запит не з'явився:** людина мала написати саме тому боту, що підключений до цього Home Assistant (рядок «Підключений бот»); запит тримається до перезапуску HA — після нього хай натисне «Старт» ще раз. Результат кожної дії — у сповіщеннях HA (дзвіночок унизу бічного меню).\n\nВаш власний доступ — останній повний — прибрати чи понизити не можна."})),
        section(heading("Зв'язок і стан", "mdi:information-outline"),
                tile("sensor.jk_bms_link_state", "BMS: зв'язок", "mdi:bluetooth-settings"),
                tile("button.jk_bms_reconnect", "BMS: з'єднати", "mdi:bluetooth-connect"),
                tile("sensor." + P + "wi_fi_network", "Wi-Fi"),
                tile("sensor." + P + "wi_fi_signal", "Сигнал Wi-Fi"),
                tile("sensor." + P + "ip_address", "IP-адреса"),
                # «Сама вертатись додому» (04.11): плитка — лише коли сутність уже є (з'явиться, щойно панель буде вдома),
                # інакше до того висіло б «Сутність не знайдено»
                {"type": "conditional", "conditions": [{"condition": "state", "entity": "switch." + P + "wi_fi_back_to_home_network", "state": ["on", "off"]}],
                 "card": tile("switch." + P + "wi_fi_back_to_home_network", "Сама вертатись додому", "mdi:home-import-outline")},
                # Б74 (08.11): як у меню панелі «Мережа»
                tile("switch." + P + "remote_connection", "Віддалене підключення", "mdi:web-sync"),
                dtile("sensor." + P + "uptime", "Працює", "mdi:timer-outline", 1),
                # 08.11: чи перезапускалась панель сама (збій, сторож, живлення) — чи це було оновлення
                full(tile("sensor." + P + "prichina_perezapusku", "Причина перезапуску", "mdi:restart-alert")),
                # 08.11: внутрішня пам'ять панелі — мінімум з запуску падав до 4,6 КБ (норма 11–17); біля нуля — «Allocation
                # failed» (07.11: кнопки звуку й голосу). Графік покаже, після чого падає.
                tile("sensor." + P + "vnutrishnia_pam_iat_vilno", "Вільна пам'ять", "mdi:memory"),
                tile("sensor." + P + "vnutrishnia_pam_iat_minimum", "Мінімум пам'яті", "mdi:memory"),
                full({"type": "history-graph", "title": "Внутрішня пам'ять панелі, кБ, 24 год", "hours_to_show": 24, "min_y_axis": 0,
                      "entities": [{"entity": "sensor." + P + "vnutrishnia_pam_iat_vilno", "name": "вільно"},
                                   {"entity": "sensor." + P + "vnutrishnia_pam_iat_minimum", "name": "мінімум з запуску"},
                                   {"entity": "sensor." + P + "vnutrishnia_pam_iat_naibilshii_blok", "name": "найбільший блок"}]}),
                # 15.11 (Т134): акумулятор самої панелі — заряд (як у ПОТУЖНОМУ РАДІО), напруга, значок у рядку стану панелі
                tile("sensor." + P + "panel_battery_level", "Акумулятор панелі", "mdi:battery"),
                tile("sensor." + P + "panel_battery_voltage", "Акумулятор, напруга"),
                tile("switch." + P + "akumuliator_paneli_znachok", "Значок акумулятора", "mdi:battery-outline"),
                # 15.11 (власник: «при заряде ниже 2 процентов … глубокий спящий режим и не включать, пока не начнется
                # зарядка»): вимикач, що було уві сні, і перевірка (сон 4×20 с — торкніться екрана: значок розряду на 5 с)
                tile("switch." + P + "akumuliator_paneli_son_pri_rozriadi", "Сон при розряді", "mdi:sleep"),
                full(tile("sensor." + P + "akumuliator_paneli_son", "Сон: що було", "mdi:sleep")),
                {"type": "button", "name": "Перевірити сон (1,5 хв)", "icon": "mdi:sleep", "show_state": False, "icon_height": "36px",
                 "tap_action": {"action": "perform-action", "perform_action": "esphome.ha_panel_ui_cmd", "data": {"cmd": "lowbat test"},
                                "confirmation": {"text": "Панель засне на ~1,5 хв (без мережі, екран темний) і прокинеться сама. "
                                                         "Торкніться екрана, поки спить, — має з'явитися значок розряду на 5 с; "
                                                         "наприкінці — анімація зарядки."}}},
                # 16.11 (власник: «при отключенном режиме … слушает только касания»; «миниатюрный бутлоадер … кроме
                # отображения»): вимкнення за справжніми правилами, до 10 хв
                {"type": "button", "name": "Перевірити вимкнення (до 10 хв)", "icon": "mdi:battery-charging", "show_state": False,
                 "icon_height": "36px",
                 "tap_action": {"action": "perform-action", "perform_action": "esphome.ha_panel_ui_cmd", "data": {"cmd": "lowbat charge test"},
                                "confirmation": {"text": "Від'єднайте зарядку й натисніть: панель вимкнеться, як при розряді (до 10 хв). "
                                                         "Торкніться екрана — значок розряду на 5 с. Підключіть зарядку — одразу, без "
                                                         "дотику, анімація зарядки 10 с, потім панель увімкнеться."}}},
                {"type": "button", "name": "Перезапустити", "icon": "mdi:restart", "show_state": False, "icon_height": "36px",
                 "entity": "button." + P + "restart",
                 "tap_action": {"action": "perform-action", "perform_action": "button.press", "target": {"entity_id": "button." + P + "restart"},
                                "confirmation": {"text": "Перезапустити панель?"}}},
                # 15.11 (Т145, власник: «кнопку отключения … глубокий сон и отзывается только на касание дисплея»)
                {"type": "button", "name": "Вимкнути (до дотику)", "icon": "mdi:power", "show_state": False, "icon_height": "36px",
                 "entity": "button." + P + "panel_vimknuti_do_dotiku",
                 "tap_action": {"action": "perform-action", "perform_action": "button.press",
                                "target": {"entity_id": "button." + P + "panel_vimknuti_do_dotiku"},
                                "confirmation": {"text": "Вимкнути панель? Увімкнути її можна лише дотиком до екрана."}}}),
    ]}
# 08.11 (власник: «чтобы всё выглядело красиво»): на телефоні плитка в пів ширини вміщує ~15 знаків назви — довші назви
# й вибори з довгими значеннями (режими інвертора) — на всю ширину, щоб нічого не обрізалось «…»
LONG_VALUE = {"select." + INV[len("sensor."):] + "output_source_priority", "select." + INV[len("sensor."):] + "charge_source_priority",
              "select.inv_set_output_priority", "select.inv_set_charge_priority", "select.inv_set_input_range", "select.inv_set_turn_on_mode",
              "select.inv_set_buzzer", "select.inv_set_output_mode", "sensor.inv_output_priority_uk", "sensor.inv_load_supply_uk",
              "select.inv_set_back_to_battery"}
def widen(o):
    if isinstance(o, dict):
        if o.get("type") == "tile" and "grid_options" not in o and (len(o.get("name") or "") > 15 or o.get("entity") in LONG_VALUE):
            o["grid_options"] = {"columns": "full"}
        for v in o.values():
            widen(v)
    elif isinstance(o, list):
        for v in o:
            widen(v)
for _v in (energy, inverter, home, system, panel_view):
    widen(_v)
config = {"title": "Огляд", "views": [energy, inverter, home, system, panel_view]}
DASH = os.path.expanduser("~/Documents/homeassistant/dashboards")
out = os.path.join(DASH, "ogliad.gen.json")
json.dump(config, open(out, "w"), ensure_ascii=False, indent=1)
print("записано", out)
if "--save" in sys.argv:
    from ha_ws import HA
    from dash_safe import safe_save
    ha = HA()

    def save(url_path, name, cfg, title):
        # не перезаписувати панель цілком: зміни власника в HA (розташування, розміри, свої картки) лишаються,
        # поверх них — лише те, що змінив генератор (tools/dash_safe.py; 04.11 власник: «зміни не запам'ятовуються»)
        # 08.11: розташування секцій і ширина — tools/dash_layout.py (власник: «поправь расположения панелей на всех страницах»)
        import dash_layout
        dash_layout.layout_page(cfg, url_path)
        json.dump(cfg, open(os.path.join(DASH, name + ".gen.json"), "w"), ensure_ascii=False, indent=1)
        res, rep, owner = safe_save(ha, url_path, name, cfg)
        json.dump(res, open(os.path.join(DASH, name + ".json"), "w"), ensure_ascii=False, indent=1)
        print("панель «%s» збережено%s" % (title, " — зі змінами власника" if owner else ""))
        for x in rep:
            print("   ", x)
    st = {s["entity_id"] for s in ha.call({"type": "get_states"})["result"]}
    import re
    refs = set()
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("entity", "weather_entity") and isinstance(v, str): refs.add(v)
                # 08.11: кнопка натискала неіснуючу сутність (ціль дії) — перевірка її не бачила
                elif k == "target" and isinstance(v, dict) and isinstance(v.get("entity_id"), (str, list)):
                    refs.update([v["entity_id"]] if isinstance(v["entity_id"], str) else v["entity_id"])
                elif k in ("entities", "entity_overrides") and isinstance(v, dict): refs.update(x for x in v.values() if isinstance(x, str) and "." in x)
                else: walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
    walk(config)
    refs = sorted(refs)
    missing = [r for r in refs if r not in st]
    print("посилань:", len(refs), "| неіснуючих:", missing)
    save(None, "ogliad", config, "Огляд")
    wm_page = {"title": "Пральна машина", "views": [{"type": "sections", "title": "Пральна машина", "path": "pralna", "icon": "mdi:washing-machine", "max_columns": 3, "sections": wm_sections()}]}
    save("dashboard-washmashine", "pralna", wm_page, "Пральна машина")
    hob_page = {"title": "Кухня", "views": [{"type": "sections", "title": "Варильна поверхня", "path": "plyta", "icon": "mdi:stove", "max_columns": 3, "sections": hob_sections()}]}
    save("dashboard-unknown", "kukhnia", hob_page, "Кухня")
    reg = ha.call({"type": "config/entity_registry/list"})["result"]
    auto_eid = {e["unique_id"]: e["entity_id"] for e in reg if e["platform"] == "automation"}
    notify_cfg = notify_page(auto_eid)
    if "dashboard-notify" not in [d["url_path"] for d in ha.call({"type": "lovelace/dashboards/list"})["result"]]:
        r4 = ha.call({"type": "lovelace/dashboards/create", "url_path": "dashboard-notify", "title": "Сповіщення", "icon": "mdi:bell-cog",
                      "show_in_sidebar": True, "require_admin": False, "mode": "storage"})
        print("панель «Сповіщення» створено:", r4.get("success"), r4.get("error"))
    refs = set(); walk(notify_cfg)
    print("«Сповіщення»: посилань", len(refs), "| неіснуючих:", sorted(r for r in refs if r not in st))
    save("dashboard-notify", "spovishchennia", notify_cfg, "Сповіщення")
