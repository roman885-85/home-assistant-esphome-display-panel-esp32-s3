#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Telegram-бот — двосторонній (власник 08.11 21:55: «выполни полную интеграцию и интерактивность для бота»).

Бот власника (інтеграція «Telegram bot», платформа Polling — приймає повідомлення; чат власника — input_text.notify_target).
  • кнопки під полем вводу (постійні): Стан, Батарея, Світло, Тривога, Погода, Прання, Повтори, Що вмієш;
  • команди: /start /menu /help /status /battery /light /alarm /weather /washer /repeat;
  • світло — кнопками під повідомленням: увімкнути, вимкнути, 10 / 50 / 100 %;
  • будь-яке інше повідомлення — запитання: спершу команди дому (як голосом), не зрозуміли — онлайн-помічник;
  • сповіщення приходять з кнопками під ними (плита — «Вимкнути плиту», світло/батарея — «Батарея», тривога — «Тривога»).
Відповіді — у той самий чат (input_text.notify_target). Чужі чати HA не пропускає (дозволені — лише додані).
Запуск: /usr/bin/python3 tools/mk_telegram.py   (повторний запуск нічого не псує)"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AIR = "binary_sensor.m_dnipro_ta_dniprovska_teritorialna_gromada_air"
P_AL = "binary_sensor.m_dnipro_ta_dniprovska_teritorialna_gromada_"
LIGHT = "light.sonoff_1001889aeb"
WEATHER = "weather.forecast_home_assistant"
TARGET = "{{ states('input_text.notify_target') }}"
# 11.11 (власник: «можно ли чтобы чат ботом мог пользоваться другой человек?» → «Всё, как у меня»): відповідь — у чат того, хто
# написав (номер чату з події telegram_text / telegram_command / telegram_callback), а не завжди власнику (notify.owner)
CHAT = "{{ trigger.event.data.chat_id }}"
# 11.11 (власник про другу людину: «только смотреть и иметь возможность посылать запросы для ответов»): повний доступ — лише
# чати з помічника input_text.telegram_full_access (номери через кому; там власник). Інші дозволені в HA чати — перегляд
# (стан, батарея, світло без кнопок, тривога, погода, прання, повтор) і питання онлайн-помічнику без керування домом.
FULL = ("{{ (trigger.event.data.chat_id | string) in "
        "(states('input_text.telegram_full_access') | replace(' ', '')).split(',') }}")
CONTROL = ["/light_on", "/light_off", "/light_10", "/light_50", "/light_100", "/hob_off"]
VIEW_ONLY_MSG = "🔒 Лише перегляд: керувати світлом, плитою й іншим у домі може тільки власник."

# кнопки під полем вводу (текст кнопки → команда)
KB = [["📊 Стан", "🔋 Батарея"], ["💡 Світло", "🚨 Тривога"], ["🌤 Погода", "🧺 Прання"], ["🔁 Повтори", "❓ Що вмієш"]]
KB_MAP = {"📊 Стан": "/status", "🔋 Батарея": "/battery", "💡 Світло": "/light", "🚨 Тривога": "/alarm", "🌤 Погода": "/weather",
          "🧺 Прання": "/washer", "🔁 Повтори": "/repeat", "❓ Що вмієш": "/help"}
KB_ROWS = [", ".join(r) for r in KB]

COND_UK = {"sunny": "сонячно", "clear-night": "ясно", "cloudy": "хмарно", "partlycloudy": "мінлива хмарність", "rainy": "дощ", "pouring": "злива",
           "snowy": "сніг", "snowy-rainy": "мокрий сніг", "fog": "туман", "hail": "град", "lightning": "гроза", "lightning-rainy": "гроза з дощем",
           "windy": "вітер", "windy-variant": "вітер, хмари", "exceptional": "негода"}
C = "{% set cond = " + json.dumps(COND_UK, ensure_ascii=False) + " %}"
# число з комою, ціле — без «,0»; кВт для ≥ 1000 Вт
NUM = ("{% macro n(x, d=1) %}{% set v = x | float(0) | round(d) %}{{ (v | int) if v == (v | int) else (v | string | replace('.', ',')) }}{% endmacro %}"
       "{% macro w(x) %}{% set v = x | float(0) %}{{ (n(v / 1000, 1) ~ ' кВт') if v | abs >= 1000 else ((v | round(0) | int) ~ ' Вт') }}{% endmacro %}"
       "{% macro since(ts) %}{% set m = ((as_timestamp(now()) - ts) / 60) | int %}{{ ((m // 1440) ~ ' д ' ~ ((m % 1440) // 60) ~ ' год') if m >= 1440 else ((m // 60 ~ ' год ' ~ m % 60 ~ ' хв') if m >= 60 else (m ~ ' хв')) }}{% endmacro %}"
       # 15.11: з котрої — сьогодні лише час, інакше й дата
       "{% macro at(ts) %}{% set t = ts | as_datetime | as_local %}{{ t.strftime('%H:%M') if t.date() == now().date() else t.strftime('%d.%m %H:%M') }}{% endmacro %}")

# Графік YASNO (Т80, власник 10.11: «В стан чат бота добавить информация из yasno») — з sensor.outage_schedule (своя
# інтеграція outage_schedule): що за графіком зараз, наступне відключення, інтервали сьогодні й завтра. Час — через
# as_timestamp (атрибут буває і рядком, і datetime).
Y_AT = ("{% macro y_at(t) %}{% set ts = as_timestamp(t, none) %}{% if ts is not none %}{% set dd = ts | timestamp_custom('%Y-%m-%d') %}"
        "{% set hm = ts | timestamp_custom('%H:%M') %}{{ ('о ' ~ hm) if dd == now().strftime('%Y-%m-%d') else (('завтра о ' ~ hm) "
        "if dd == (now() + timedelta(days=1)).strftime('%Y-%m-%d') else ((ts | timestamp_custom('%d.%m')) ~ ' о ' ~ hm)) }}{% endif %}{% endmacro %}"
        "{% macro y_until(t) %}{% set ts = as_timestamp(t, none) %}{% if ts is not none %}{% set dd = ts | timestamp_custom('%Y-%m-%d') %}"
        "{% set hm = ts | timestamp_custom('%H:%M') %}{{ ('до ' ~ hm) if dd == now().strftime('%Y-%m-%d') else (('до ' ~ hm ~ ' завтра') "
        "if dd == (now() + timedelta(days=1)).strftime('%Y-%m-%d') else ('до ' ~ hm ~ ' ' ~ (ts | timestamp_custom('%d.%m')))) }}{% endif %}{% endmacro %}")
YASNO_SRC = "{% set ys = states.sensor.outage_schedule %}"
YASNO = ("{% if ys is not none and ys.state not in ['unavailable', 'unknown'] %}{% set ya = ys.attributes %}"
         "🗓 YASNO{{ (', черга ' ~ ya.group) if ya.group else '' }}:"
         "{% if ys.state == 'аварійні відключення' %} аварійні відключення — графік не діє, коли дадуть світло, невідомо"
         "{% elif not ya.group %} {{ 'черга не вибрана' if ys.state in ['черга не вибрана', 'немає даних'] else (ys.state ~ ', черга не вибрана') }}"
         " — вибрати на сторінці «Енергія» в HA"
         "{% elif ya.in_outage and ya.next_on %} за графіком без світла {{ y_until(ya.next_on) }}"
         "{{ ' (орієнтовно — далі графік ще не оприлюднено)' if ya.next_on_uncertain else '' }}"
         "{% elif ya.next_off %} наступне відключення {{ y_at(ya.next_off) }}"
         "{% elif ys.state == 'діє графік' %} за графіком відключень більше немає"
         "{% else %} {{ ys.state }}{% endif %}"
         "{{ (' (дані від ' ~ (as_timestamp(ya.fetched) | timestamp_custom('%d.%m %H:%M')) ~ ' — YASNO не відповідає)') if (ya.stale and ya.fetched) "
         "else (' (YASNO не відповідає)' if ya.stale else '') }}"
         "{% if ya.group and ys.state != 'аварійні відключення' %}\n"
         "📅 {{ ('Сьогодні ' ~ (ya.today | join(', '))) if ya.today else ('Сьогодні без відключень' if ya.today_status == 'діє графік' "
         "else ('Сьогодні — ' ~ (ya.today_status or 'невідомо'))) }}; "
         "{{ ('завтра ' ~ (ya.tomorrow | join(', '))) if ya.tomorrow else ('завтра без відключень' if ya.tomorrow_status == 'діє графік' "
         "else ('завтра — ' ~ (ya.tomorrow_status or 'немає даних'))) }}{% endif %}\n{% endif %}")

STATUS = (C + NUM + Y_AT +
          "{% set grid = is_state('binary_sensor.grid_available', 'on') %}{% set gs = state_attr('input_datetime.grid_off_since', 'timestamp') or 0 %}"
          "📊 Стан дому — {{ now().strftime('%H:%M') }}\n"
          # 15.11 (власник: «…сколько времени небыло електроенергии … и скколько времени електроенергия была (минуты, часы, дни)»)
          "{% set gn = state_attr('input_datetime.grid_on_since', 'timestamp') or 0 %}"
          "{% if grid %}⚡ Світло є{{ (' з ' ~ at(gn) ~ ' (' ~ since(gn) ~ ')') if gn > 946771200 else '' }}"
          "{% set v = states('sensor.inv_grid_voltage') %}{{ (', ' ~ n(v, 0) ~ ' В') if is_number(v) else '' }}"
          "{% else %}⚡ Світла немає{{ (' з ' ~ at(gs) ~ ' (' ~ since(gs) ~ ')') if gs > 946771200 else '' }}"
          "{% set r = states('sensor.battery_runtime') %}{% set rt = states('sensor.battery_runtime_text') %}"
          "{{ ('\n⏳ Батареї вистачить ≈ ' ~ (rt if rt not in ['unknown', 'unavailable', ''] else (n(r) ~ ' год'))) if is_number(r) else '' }}{% endif %}\n"
          + YASNO_SRC + YASNO +
          "🔋 Батарея {{ states('sensor.battery_soc') }} %, запас {{ n(states('sensor.battery_energy_remaining')) }} кВт·год"
          "{% set c = states('sensor.battery_charge_power') | float(0) %}{% set d = states('sensor.battery_discharge_power') | float(0) %}"
          "{{ (', заряджається ' ~ w(c)) if c > 30 else ((', розряджається ' ~ w(d)) if d > 30 else '') }}\n"
          "{% set hp = states('sensor.house_power') %}"
          "🏠 Квартира {{ w(hp) if is_number(hp) else 'зараз — невідомо (автомат на вводі не передає дані)' }}; сьогодні {{ n(states('sensor.house_energy_today')) }} кВт·год"
          # з мережі більше, ніж спожила квартира, — решта пішла в батарею (власник бачив «11,3 … (з мережі 13,2)», 08.11 22:08)
          "{% set he_ = states('sensor.house_energy_today') | float(0) %}{% set gi_ = states('sensor.grid_import_energy_today') | float(0) %}"
          " (з мережі {{ n(states('sensor.grid_import_energy_today')) }}{{ ' — частина пішла на заряд батареї' if gi_ > he_ + 0.1 else '' }})\n"
          "{% set al = state_attr('input_datetime.alarm_air_since', 'timestamp') or 0 %}"
          "{% if is_state('" + AIR + "', 'on') %}🚨 Повітряна тривога{{ (' з ' ~ (al | as_datetime | as_local).strftime('%H:%M') ~ ' (' ~ since(al) ~ ')') if al > 946771200 else '' }}"
          "{% else %}✅ Тривоги немає{% endif %}\n"
          "{% set t = state_attr('" + WEATHER + "', 'temperature') %}🌡 Надворі {{ n(t) if t is number else '?' }} °C, {{ cond.get(states('" + WEATHER + "'), states('" + WEATHER + "')) }}"
          "{% set rt = states('sensor.godinnik_aht10_temperature') %}{{ ('; у кімнаті ' ~ n(rt) ~ ' °C, ' ~ states('sensor.godinnik_aht10_humidity') ~ ' %') if is_number(rt) else '' }}\n"
          "💡 Коридор: {% if is_state('" + LIGHT + "', 'on') %}увімкнено {{ ((state_attr('" + LIGHT + "', 'brightness') | int(0)) * 100 / 255) | round(0) | int }} %"
          "{% elif is_state('" + LIGHT + "', 'off') %}вимкнено{% elif is_state('binary_sensor.grid_available', 'off') %}не на зв'язку (без світла концентратор не відповідає){% else %}не на зв'язку (концентратор не відповідає){% endif %}"
          "{{ '\n🧺 Прання триває' if is_state('binary_sensor.washing_machine_status', 'on') else '' }}"
          "{{ '\n🍳 Плита працює' if states('sensor.hob_state') not in ['Вимкнена', 'unknown', 'unavailable'] else '' }}")
BATTERY = (NUM +
           "{% set grid = is_state('binary_sensor.grid_available', 'on') %}"
           "🔋 Батарея — {{ now().strftime('%H:%M') }}\n"
           "Заряд {{ states('sensor.battery_soc') }} %, запас {{ n(states('sensor.battery_energy_remaining')) }} кВт·год\n"
           "{% set v = states('sensor.jk_bms_total_voltage') %}{% set a = states('sensor.jk_bms_current') %}"
           "{% if is_number(v) %}Напруга {{ n(v, 2) }} В{{ (', струм ' ~ n(a) ~ ' А') if is_number(a) else '' }}\n{% endif %}"
           "{% set c = states('sensor.battery_charge_power') | float(0) %}{% set d = states('sensor.battery_discharge_power') | float(0) %}"
           "{{ ('Заряджається ' ~ w(c)) if c > 30 else (('Розряджається ' ~ w(d)) if d > 30 else 'Стоїть (ні заряду, ні розряду)') }}\n"
           "{% set r = states('sensor.battery_runtime') %}{% set rt = states('sensor.battery_runtime_text') %}"
           "{{ ('Без світла вистачить ≈ ' ~ (rt if rt not in ['unknown', 'unavailable', ''] else (n(r) ~ ' год')) ~ '\n') if (not grid and is_number(r)) else '' }}"
           "{% set t1 = states('sensor.jk_bms_temperature_sensor_1') %}{{ ('Температура ' ~ n(t1) ~ ' °C\n') if is_number(t1) else '' }}"
           "BMS: {{ states('sensor.jk_bms_link_state') }}")
ALARM = ("{% set names = {'air': 'Повітряна тривога', 'artillery': 'Загроза артобстрілу', 'urban_fights': 'Вуличні бої', 'chemical': 'Хімічна загроза', "
         "'nuclear': 'Радіаційна загроза'} %}{% set ns = namespace(on=[]) %}"
         "{% for k, v in names.items() %}{% if is_state('" + P_AL + "' ~ k, 'on') %}{% set ns.on = ns.on + [v] %}{% endif %}{% endfor %}"
         "{% set al = state_attr('input_datetime.alarm_air_since', 'timestamp') or 0 %}"
         "{% if ns.on %}🚨 Зараз у Дніпрі: {{ ns.on | join(', ') }}"
         "{{ ('\nПовітряна — з ' ~ (al | as_datetime | as_local).strftime('%H:%M')) if (is_state('" + AIR + "', 'on') and al > 946771200) else '' }}"
         "{% else %}✅ У Дніпрі тривоги немає{% endif %}")
WASHER = ("{% if is_state('binary_sensor.washing_machine_status', 'on') %}🧺 Прання триває: програма «{{ states('sensor.wm_program') }}»"
          "{% set r = states('sensor.washing_machine_remaining_time') %}{{ (', лишилось ' ~ (r | int) ~ ' хв') if is_number(r) else '' }}"
          "{% set e = states('sensor.washing_machine_end_time') %}{{ (', завершиться о ' ~ as_local(as_datetime(e)).strftime('%H:%M')) if e not in ['unknown', 'unavailable', ''] and as_datetime(e) else '' }}"
          "{% else %}🧺 Пральна машина не працює{{ (' (' ~ states('sensor.wm_state') ~ ')') if states('sensor.wm_state') not in ['unknown', 'unavailable', ''] else '' }}{% endif %}")
LIGHT_TXT = ("💡 Світло в коридорі: {% if is_state('" + LIGHT + "', 'on') %}увімкнено, {{ ((state_attr('" + LIGHT + "', 'brightness') | int(0)) * 100 / 255) | round(0) | int }} %"
             "{% elif is_state('" + LIGHT + "', 'off') %}вимкнено{% elif is_state('binary_sensor.grid_available', 'off') %}не на зв'язку — без світла його концентратор не відповідає{% else %}не на зв'язку — концентратор не відповідає{% endif %}")
LIGHT_KB = ["💡 Увімкнути:/light_on, ⚫ Вимкнути:/light_off", "10 %:/light_10, 50 %:/light_50, 100 %:/light_100"]
HELP = ("🏠 Я — бот вашого дому.\n\n"
        "Кнопки внизу: стан дому, батарея, світло, тривога, погода, прання, повтор останнього сповіщення.\n"
        "Або просто напишіть питання — як голосом: «скільки заряду», «увімкни світло в коридорі», «яка завтра погода у Львові», "
        "«курс долара».\n"
        "Сповіщення (тривоги, світло, батарея, плита, прання) приходять сюди з кнопками.\n\n"
        "Команди: /status /battery /light /alarm /weather /washer /repeat /menu")


# 11.11 (власник: «при работе бота, список не имеет разделений между пунктами и из-за этого текст сложно воспринимается»):
# на телефоні довгий пункт переноситься й зливається з наступним — між пунктами (рядками) порожній рядок. Порожні рядки, що
# лишаються від умов {% if %}, спершу стискаються, далі кожен перенос — подвійний.
SPACE = "{{ _m | trim | replace('\\n\\n\\n', '\\n') | replace('\\n\\n', '\\n') | replace('\\n', '\\n\\n') }}"


def send(msg_tpl, inline=None, kb=False):
    d = {"chat_id": CHAT, "message": "{% set _m %}" + msg_tpl + "{% endset %}" + SPACE, "parse_mode": "plain_text"}
    if inline:
        d["inline_keyboard"] = inline
    if kb:
        d["keyboard"] = KB_ROWS
    return {"action": "telegram_bot.send_message", "data": d, "continue_on_error": True}


WEATHER_STEPS = [
    {"action": "weather.get_forecasts", "target": {"entity_id": WEATHER}, "data": {"type": "daily"}, "response_variable": "fc", "continue_on_error": True},
    send(C + NUM + "{% set t = state_attr('" + WEATHER + "', 'temperature') %}🌤 Погода — {{ now().strftime('%H:%M') }}\n"
         "Зараз {{ n(t) if t is number else '?' }} °C, {{ cond.get(states('" + WEATHER + "'), states('" + WEATHER + "')) }}"
         "{% set ws = state_attr('" + WEATHER + "', 'wind_speed') %}{{ (', вітер ' ~ n(ws / 3.6, 0) ~ ' м/с') if ws is number else '' }}\n"
         "{% set days = ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'нд'] %}"
         "{% for d in (fc['" + WEATHER + "'].forecast if fc is defined and fc else [])[:4] %}"
         "{% set dt = as_local(as_datetime(d.datetime)) %}{{ days[dt.weekday()] }} {{ dt.strftime('%d.%m') }}: "
         "{{ n(d.templow) if d.templow is defined else '?' }}…{{ n(d.temperature) }} °C, {{ cond.get(d.condition, d.condition) }}"
         "{{ (', опади ' ~ n(d.precipitation) ~ ' мм') if (d.precipitation | float(0)) > 0 else '' }}\n{% endfor %}")]

# --- Автомат: команди, кнопки, текст
CMD = ("{% set m = " + json.dumps(KB_MAP, ensure_ascii=False) + " %}"
       "{% if trigger.event.event_type == 'telegram_command' %}{{ (trigger.event.data.command or '').split('@')[0] | lower }}"
       "{% elif trigger.event.event_type == 'telegram_callback' %}{{ trigger.event.data.data or '' }}"
       "{% else %}{{ m.get((trigger.event.data.text or '') | trim, '') }}{% endif %}")
ROUTER = {
    "id": "telegram_bot_router", "alias": "Telegram: команди, кнопки й питання",
    "description": "Відповіді Telegram-бота: кнопки й команди (стан, батарея, світло, тривога, погода, прання, повтор), кнопки під "
                   "сповіщеннями, будь-яке інше питання — команди дому, потім онлайн-помічник. tools/mk_telegram.py",
    "mode": "queued", "max": 10,
    "triggers": [{"trigger": "event", "event_type": "telegram_command"}, {"trigger": "event", "event_type": "telegram_text"},
                 {"trigger": "event", "event_type": "telegram_callback"}],
    "conditions": [{"condition": "template", "value_template": "{{ states('input_text.notify_target').startswith('notify.') }}"}],
    "actions": [
        {"variables": {"cmd": CMD, "cb_id": "{{ trigger.event.data.id if trigger.event.event_type == 'telegram_callback' else '' }}",
                       "full": FULL}},
        # кнопка під повідомленням — одразу «прийнято» (інакше в Telegram крутиться годинник)
        {"if": [{"condition": "template", "value_template": "{{ cb_id != '' }}"}],
         "then": [{"action": "telegram_bot.answer_callback_query",
                   "data": {"callback_query_id": "{{ cb_id }}",
                            "message": "{{ 'Виконую…' if (full or cmd not in " + json.dumps(CONTROL) + ") else 'Лише перегляд' }}"},
                   "continue_on_error": True}]},
        {"choose": [
            {"conditions": [{"condition": "template", "value_template": "{{ cmd in ['/start', '/menu', '/help'] }}"}],
             "sequence": [send(HELP + "{{ '' if full else '\n🔒 Ваш доступ — перегляд: усі кнопки внизу й питання помічнику; керує домом лише власник.' }}", kb=True)]},
            {"conditions": [{"condition": "template", "value_template": "{{ cmd == '/status' }}"}], "sequence": [send(STATUS, inline=["🔄 Оновити:/status, 🔋 Батарея:/battery"])]},
            {"conditions": [{"condition": "template", "value_template": "{{ cmd == '/battery' }}"}], "sequence": [send(BATTERY, inline=["🔄 Оновити:/battery, 📊 Стан:/status"])]},
            {"conditions": [{"condition": "template", "value_template": "{{ cmd == '/alarm' }}"}], "sequence": [send(ALARM, inline=["🔄 Оновити:/alarm"])]},
            {"conditions": [{"condition": "template", "value_template": "{{ cmd == '/washer' }}"}], "sequence": [send(WASHER, inline=["🔄 Оновити:/washer"])]},
            {"conditions": [{"condition": "template", "value_template": "{{ cmd == '/weather' }}"}], "sequence": WEATHER_STEPS},
            {"conditions": [{"condition": "template", "value_template": "{{ cmd == '/light' and full }}"}], "sequence": [send(LIGHT_TXT, inline=LIGHT_KB)]},
            # перегляд — з кнопками (власник: «с кнопками!»): кнопки внизу ті самі, під повідомленням про світло — «Оновити»
            {"conditions": [{"condition": "template", "value_template": "{{ cmd == '/light' }}"}], "sequence": [send(LIGHT_TXT, inline=["🔄 Оновити:/light"])]},
            # перегляд: кнопки керування (світло, плита) — відмова, нічого не виконується
            {"conditions": [{"condition": "template", "value_template": "{{ cmd in " + json.dumps(CONTROL) + " and not full }}"}],
             "sequence": [send(VIEW_ONLY_MSG)]},
            {"conditions": [{"condition": "template", "value_template": "{{ cmd in ['/light_on', '/light_off', '/light_10', '/light_50', '/light_100'] }}"}],
             "sequence": [
                 {"if": [{"condition": "template", "value_template": "{{ states('" + LIGHT + "') in ['unavailable', 'unknown'] }}"}],
                  "then": [send("💡 {% if is_state('binary_sensor.grid_available', 'off') %}Світильник у коридорі не на зв'язку: без світла його концентратор не відповідає, тому керувати ним не можу."
                                "{% else %}Світильник у коридорі не на зв'язку: його концентратор не відповідає, тому керувати ним не можу.{% endif %}")],
                  "else": [
                      # «Увімкнути» — без зміни яскравості (світильник пам'ятає свою); 10/50/100 % — задати
                      {"choose": [{"conditions": [{"condition": "template", "value_template": "{{ cmd == '/light_off' }}"}],
                                   "sequence": [{"action": "light.turn_off", "target": {"entity_id": LIGHT}, "continue_on_error": True}]},
                                  {"conditions": [{"condition": "template", "value_template": "{{ cmd == '/light_on' }}"}],
                                   "sequence": [{"action": "light.turn_on", "target": {"entity_id": LIGHT}, "continue_on_error": True}]}],
                       "default": [{"action": "light.turn_on", "target": {"entity_id": LIGHT}, "continue_on_error": True,
                                    "data": {"brightness_pct": "{{ {'/light_10': 10, '/light_50': 50, '/light_100': 100}.get(cmd, 100) }}"}}]},
                      {"delay": {"milliseconds": 1500}},
                      send(LIGHT_TXT, inline=LIGHT_KB)]}]},
            {"conditions": [{"condition": "template", "value_template": "{{ cmd == '/hob_off' }}"}],
             "sequence": [{"action": "script.turn_on", "target": {"entity_id": "script.hob_turn_off"}, "continue_on_error": True},
                          {"delay": {"seconds": 3}},
                          send("🍳 Плита: {{ states('sensor.hob_state') }}")]},
            {"conditions": [{"condition": "template", "value_template": "{{ cmd == '/repeat' }}"}],
             "sequence": [send("🔁 Останнє сповіщення:\n{{ states('input_text.last_notification') or '—' }}\n\nОстання відповідь помічника:\n{{ states('input_text.last_answer') or '—' }}")]},
            # перегляд: питання — одразу онлайн-помічнику в режимі «лише відповіді» (розмова telegram_view_…: без команд дому,
            # без керування пристроями), команди дому (conversation.home_assistant) не викликаються — вони могли б щось увімкнути
            {"conditions": [{"condition": "template", "value_template": "{{ trigger.event.event_type == 'telegram_text' and cmd == '' and not full }}"}],
             "sequence": [
                 {"action": "telegram_bot.send_chat_action", "data": {"chat_id": CHAT, "chat_action": "typing"}, "continue_on_error": True},
                 {"action": "conversation.process",
                  "data": {"text": "{{ trigger.event.data.text }}", "language": "uk", "agent_id": "conversation.onlain_pomichnik",
                           "conversation_id": "telegram_view_{{ trigger.event.data.chat_id }}"},
                  "response_variable": "r2", "continue_on_error": True},
                 send("{{ (r2.response.speech.plain.speech if (r2 is defined and r2) else '') or 'Не вийшло отримати відповідь — спробуйте ще раз.' }}")]},
            # інший текст — питання: команди дому (як голосом), а що не зрозуміли — онлайн-помічник
            {"conditions": [{"condition": "template", "value_template": "{{ trigger.event.event_type == 'telegram_text' and cmd == '' }}"}],
             "sequence": [
                 {"action": "telegram_bot.send_chat_action", "data": {"chat_id": CHAT, "chat_action": "typing"}, "continue_on_error": True},
                 # 08.11 22:35: українські команди дому записано російськими літерами «як звучать» (так їх видає Speech-to-Phrase:
                 # «увимкны свитло», tools/mk_voice.py tr()) — набране в Telegram «увімкни світло» з ними не збігалось і йшло до
                 # онлайн-помічника. Спершу текст як є (російською), не зрозуміли — той самий текст тим записом, далі — онлайн-помічник.
                 {"action": "conversation.process", "data": {"text": "{{ trigger.event.data.text }}", "language": "ru", "agent_id": "conversation.home_assistant"},
                  "response_variable": "r1", "continue_on_error": True},
                 {"if": [{"condition": "template", "value_template": "{{ r1 is not defined or not r1 or r1.response.response_type == 'error' }}"}],
                  "then": [{"variables": {"ht": "{% set m = {'и': 'ы', 'і': 'и', 'е': 'э', 'є': 'е', 'ї': 'йи', 'щ': 'шч', 'ґ': 'г', \"'\": 'ъ', '’': 'ъ', 'ʼ': 'ъ'} %}"
                                                 "{% set ns = namespace(o='') %}{% for ch in (trigger.event.data.text or '') | lower %}{% set ns.o = ns.o ~ m.get(ch, ch) %}{% endfor %}{{ ns.o }}"}},
                           {"action": "conversation.process", "data": {"text": "{{ ht }}", "language": "ru", "agent_id": "conversation.home_assistant"},
                            "response_variable": "r1", "continue_on_error": True}]},
                 {"if": [{"condition": "template", "value_template": "{{ r1 is not defined or not r1 or r1.response.response_type == 'error' }}"}],
                  "then": [{"action": "conversation.process",
                            "data": {"text": "{{ trigger.event.data.text }}", "language": "uk", "agent_id": "conversation.onlain_pomichnik",
                                     "conversation_id": "telegram_{{ trigger.event.data.chat_id }}"},
                            "response_variable": "r2", "continue_on_error": True},
                           send("{{ (r2.response.speech.plain.speech if (r2 is defined and r2) else '') or 'Не вийшло отримати відповідь — спробуйте ще раз.' }}")],
                  "else": [send("{{ r1.response.speech.plain.speech }}")]}]},
        ], "default": [send("Не знаю такої команди. " + HELP, kb=True)]},
    ],
}


def ensure_full_access():
    """input_text.telegram_full_access — номери чатів з повним доступом. Створюється один раз і заповнюється чатом власника
    (дозволений чат, чия назва = ім'я notify-сутності з input_text.notify_target); далі його не чіпаю — змінює власник."""
    from ha_ws import HA
    ha = HA()
    try:
        rest("GET", "/api/states/input_text.telegram_full_access")
        print("input_text.telegram_full_access — є")
        return
    except Exception:  # noqa: BLE001 — немає (404)
        pass
    # id помічника HA бере з назви — створюю латиницею, потім даю українську назву (сутність лишається telegram_full_access)
    r = ha.call({"type": "input_text/create", "name": "telegram_full_access", "icon": "mdi:account-key", "min": 0, "max": 255, "mode": "text"})
    assert r.get("success"), r
    ha.call({"type": "input_text/update", "input_text_id": r["result"]["id"], "name": "Telegram: повний доступ (номери чатів через кому)",
             "icon": "mdi:account-key", "min": 0, "max": 255, "mode": "text"})
    owner_name = (rest("GET", "/api/states/" + rest("GET", "/api/states/input_text.notify_target")["state"])
                  .get("attributes", {}).get("friendly_name", ""))
    ids = []
    for e in rest("GET", "/api/config/config_entries/entry"):
        if e["domain"] == "telegram_bot":
            for sub in ha.call({"type": "config_entries/subentries/list", "entry_id": e["entry_id"]}).get("result", []):
                if sub.get("title") == owner_name:
                    ids.append(str(sub.get("unique_id") or ""))
    ids = [i for i in ids if i.lstrip("-").isdigit()]
    rest("POST", "/api/services/input_text/set_value", {"entity_id": "input_text.telegram_full_access", "value": ",".join(ids)})
    print("input_text.telegram_full_access — створено, чатів власника:", len(ids))


def main():
    ensure_full_access()
    print("автомат telegram_bot_router:", rest("POST", "/api/config/automation/config/telegram_bot_router", ROUTER))
    json.dump(ROUTER, open(os.path.join(ROOT, "notify/telegram_router.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
