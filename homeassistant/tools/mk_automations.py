# -*- coding: utf-8 -*-
"""Автоматизації сповіщень (українською). Кожна перевіряє свій перемикач input_boolean.notify_* і шле через script.notify_send."""
import json, os, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA_URL, token
import breaker_jinja as BJ
def post(path, body):
    req = urllib.request.Request(HA_URL + path, data=json.dumps(body, ensure_ascii=False).encode(), method="POST", headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (Macintosh) ha-tools/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())
def on(toggle):
    return {"condition": "state", "entity_id": "input_boolean." + toggle, "state": "on"}
def send(title, message, tag=None):
    """tag — тема: нове сповіщення в HA з тим самим тегом замінює попереднє («світло зникло» → «з'явилося»)."""
    d = {"title": title, "message": message}
    if tag:
        d["tag"] = tag
    return {"action": "script.notify_send", "data": d}
# тривалість «1 д 2 год» / «3 год 5 хв» / «7 хв» з секунд (змінна d)
DUR_D = "{% set mm = (d / 60) | round(0) | int %}{% set dd = mm // 1440 %}{% set hh = ((mm % 1440) + 30) // 60 %}{% if hh == 24 %}{% set dd = dd + 1 %}{% set hh = 0 %}{% endif %}{{ (dd ~ ' д' ~ ((' ' ~ hh ~ ' год') if hh else '')) if (mm >= 1440 or (mm + 30) // 60 >= 24) else ((((mm + 30) // 60) ~ ' год') if mm >= 600 else ((mm // 60 ~ ' год' ~ ((' ' ~ mm % 60 ~ ' хв') if mm % 60 else '')) if mm >= 60 else ((mm ~ ' хв') if mm > 0 else 'менше хвилини'))) }}"
# Тексти сповіщень (Б77, 08.11): числа з одиницями — скорочено (вимовний прохід tools/say_pass.py сам ставить рід і
# відмінок: «Світла не було одну годину двадцять одну хвилину»); без «лишилось 1 хвилина» (рід присудка не узгоджується),
# без голого часу з тире на початку («14:17 — …» → «О 14:17 …»); дробові — з комою.
def C(expr, d=1):
    """Число з комою, ціле — без «,0» (Jinja)."""
    return ("{% set x_ = (" + expr + ") | float(0) | round(" + str(d) + ") %}{{ (x_ | int) if x_ == (x_ | int) else (x_ | string | replace('.', ',')) }}")
# коли (сьогодні / завтра / у середу) о ГГ:ХХ — з мітки часу ts (Jinja-вираз)
def WHEN(ts):
    return ("{% set t_ = as_local(as_datetime(" + ts + ")) %}{% set d_ = (t_.date() - now().date()).days %}"
            "{{ '' if d_ == 0 else ('завтра ' if d_ == 1 else ['у понеділок ', 'у вівторок ', 'у середу ', 'у четвер ', 'у пʼятницю ', 'у суботу ', 'у неділю '][t_.weekday()]) }}о {{ t_.strftime('%H:%M') }}")
# початок відключення / тривоги: помічник (tools/mk_since.py) — переживає перезапуск HA; рік 2000 — «скинуто»
def START(helper, st):
    return ("{% set ts_ = state_attr('" + helper + "', 'timestamp') %}{% set f0_ = as_timestamp(" + st + ".last_changed) %}"
            "{% set st_ = ts_ if (ts_ and ts_ > 946771200 and ts_ <= f0_) else f0_ %}")
COOLDOWN = {"condition": "template", "value_template": "{{ this.attributes.last_triggered is none or (now() - this.attributes.last_triggered).total_seconds() > 1800 }}"}
SOC = "{{ states('sensor.battery_soc') }} %"
A = []
# 15.11 (власник: «добавить статус оповещения сколько времени небыло електроенергии с сети и скколько времени
# електроенергия была (минуты, часы, дни)»): скільки світло було — з input_datetime.grid_on_since (переживає перезапуск HA);
# не задано — з last_changed стану «є» і «щонайменше» (після перезапуску HA це лише час перезапуску)
ON_WAS = ("{% set ts_ = state_attr('input_datetime.grid_on_since', 'timestamp') %}{% set f0_ = as_timestamp(trigger.from_state.last_changed) %}"
          "{% set ok_ = (ts_ and ts_ > 946771200 and ts_ <= f0_ + 5) %}"
          "{% set d = (as_timestamp(trigger.to_state.last_changed) - (ts_ if ok_ else f0_)) | int %}")
ON_WAS_TXT = "{{ '' if ok_ else 'щонайменше ' }}" + DUR_D
A.append({"id": "notify_grid_off", "alias": "Сповіщення: світло зникло", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.grid_available", "from": "on", "to": "off", "for": {"minutes": 1}}],
  "conditions": [on("notify_grid")],
  "actions": [send("⚡ Світло зникло", ON_WAS + "О {{ as_local(trigger.to_state.last_changed).strftime('%H:%M') }} інвертор перейшов на батарею, світло було " + ON_WAS_TXT + ". Заряд " + SOC + ", запас " + C("states('sensor.battery_energy_remaining')") + " кВт·год.", "grid")]})
A.append({"id": "notify_grid_on", "alias": "Сповіщення: світло з'явилося", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.grid_available", "from": "off", "to": "on", "for": {"minutes": 1}}],
  "conditions": [on("notify_grid")],
  "actions": [send("✅ Світло з'явилося", START("input_datetime.grid_off_since", "trigger.from_state") + "{% set d = (as_timestamp(trigger.to_state.last_changed) - st_) | int %}Світла не було " + DUR_D +
               ". Зникло о {{ (st_ | as_datetime | as_local).strftime('%H:%M') }}, з'явилося о {{ as_local(trigger.to_state.last_changed).strftime('%H:%M') }}. Заряд батареї " + SOC + ".", "grid")]})
# 16.11 (Т164, власник: «работает при завышенном и заниженном напряжении и выдаёт ошибки … Все ошибки должны быть
# расшифрованы и показаны»): замість «код 2048» — словами (breaker_jinja.py), напруга, струм і потужність у мить вимкнення
# (сирі дані DP 6 у самому стані «вимкнено») і поріг, через який спрацював захист. 2 с паузи: код несправності приходить
# тим самим повідомленням автомата, але HA міг ще не оновити «Проблему», коли перемикач уже «вимкнено».
BRK_OFF = (BJ.fault("state_attr('binary_sensor.breaker_problem', 'fault_code')") + BJ.phase("trigger.to_state.attributes.get('phase_a')")
           + BJ.limits_all("trigger.to_state"))
BRK_V = ("{% if ok_ %}" + BJ.V1 + " В{% if lim_.lo is not none and v_ < lim_.lo %} (нижче порога {{ lim_.lo }} В)"
         "{% elif lim_.hi is not none and v_ > lim_.hi %} (вище порога {{ lim_.hi }} В){% endif %}{% endif %}")
A.append({"id": "notify_breaker_off", "alias": "Сповіщення: головний автомат вимкнувся", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "switch.breaker", "from": "on", "to": "off"}],
  "conditions": [on("notify_grid")],
  "actions": [{"delay": {"seconds": 2}},
              send("⚠️ Головний автомат вимкнувся", BRK_OFF + "О {{ as_local(trigger.to_state.last_changed).strftime('%H:%M') }} автомат на вводі "
                   "вимкнувся{% if f_ %}: {{ f_ }}{% if ok_ %}, " + BRK_V + "{% endif %}{% else %} без коду несправності (вручну чи "
                   "автомат причини не передав){% if ok_ %}, напруга " + BRK_V + "{% endif %}{% endif %}. Квартира без мережі; "
                   "інвертор живить резервні лінії від батареї, заряд " + SOC + ".", "breaker")]})
# 16.11 (Т164): і коли автомат знову ввімкнувся (сам — після нормалізації напруги — чи вручну): скільки був вимкнений
# 18.11 (Т173): о 20:33 прийшло хибне «знову ввімкнувся — був вимкнений 2 год 3 хв»: «вимкнено» було запам'ятованим станом
# завмерлого автомата (без сирих даних DP 6), а справжнім був знімок через Smart Life. Справжнє вимкнення (спрацював захист)
# автомат шле разом із phase_a (16.11 16:23, 16:25, 16:46, 16:53 — усі «off» з phase_a) — тож лише тоді.
A.append({"id": "notify_breaker_on", "alias": "Сповіщення: головний автомат знову ввімкнувся", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "switch.breaker", "from": "off", "to": "on"}],
  "conditions": [on("notify_grid"), {"condition": "template", "value_template": "{{ trigger.from_state.attributes.get('phase_a') is not none }}"}],
  "actions": [send("✅ Головний автомат знову ввімкнувся", BJ.phase("trigger.to_state.attributes.get('phase_a')")
                   + "{% set d = (trigger.to_state.last_changed - trigger.from_state.last_changed).total_seconds() | int %}"
                   "О {{ as_local(trigger.to_state.last_changed).strftime('%H:%M') }} автомат на вводі знову ввімкнувся — був вимкнений "
                   "{{ (d ~ ' с') if d < 60 else '' }}{% if d >= 60 %}" + DUR_D + "{% endif %}"
                   "{% if ok_ %}, напруга зараз " + BJ.V1 + " В{% endif %}.", "breaker")]})
# 16.11 (Т164): пороги захисту автомат шле не завжди — запам'ятати останні отримані «низ|верх|струм|витік»
A.append({"id": "breaker_limits_store", "alias": "Автомат: запам'ятати пороги захисту", "mode": "queued",
  "triggers": [{"trigger": "state", "entity_id": "switch.breaker", "attribute": "alarm_set_2"},
               {"trigger": "state", "entity_id": "switch.breaker", "attribute": "alarm_set_1"},
               {"trigger": "homeassistant", "event": "start"}],
  "conditions": [{"condition": "template", "value_template": BJ.limits("state_attr('switch.breaker', 'alarm_set_2')", "state_attr('switch.breaker', 'alarm_set_1')")
                  + "{{ [lim_.lo, lim_.hi, lim_.i, lim_.leak] | reject('none') | list | length > 0 }}"}],
  "actions": [{"action": "input_text.set_value", "target": {"entity_id": "input_text.breaker_limits"},
               "data": {"value": BJ.limits("state_attr('switch.breaker', 'alarm_set_2')", "state_attr('switch.breaker', 'alarm_set_1')")
                        + BJ.limits_fallback("states('input_text.breaker_limits')")
                        + "{{ [lim_.lo, lim_.hi, lim_.i, lim_.leak] | map('string') | join('|') }}"}}]})
# Автомат на вводі (Tuya Local) шле свіжі дані лише хвилину після запиту «оновити» (як застосунок Smart Life, поки
# відкритий), далі мовчить і на опитування віддає застарілі. Тому запит — щохвилини; без мережі автомат без живлення.
A.append({"id": "breaker_keep_live", "alias": "Автомат: тримати дані живими", "mode": "single", "max_exceeded": "silent",
  "triggers": [{"trigger": "time_pattern", "seconds": "7"}],
  # 08.11 22:25: без світла автомат знеструмлений, а switch.breaker ще кілька хвилин «on» — кнопка тиснулась щохвилини і
  # кожен раз писала в журнал «Referenced entities … not currently available»; тепер — лише коли автомат відповідає на ping
  "conditions": [{"condition": "template", "value_template": "{{ states('button.breaker_refresh_sensors') not in ['unavailable'] and states('switch.breaker') not in ['unavailable', 'unknown']"
                  " and not is_state('binary_sensor.breaker_ping', 'off') }}"}],
  "actions": [{"action": "button.press", "target": {"entity_id": "button.breaker_refresh_sensors"}, "continue_on_error": True}]})
# 18.11 (Т173): час останнього ЖИВОГО значення автомата — для binary_sensor.breaker_stale і сповіщень. Живе — коли сирий
# phase_a (DP 6: напруга, струм, потужність) змінився між двома доступними станами; перепідключення інтеграції з
# запам'ятованими значеннями (unavailable → те саме) не рахується. 18.11 о 20:52 саме таке перепідключення оновило час
# запису sensor.breaker_power і хибно зняло ознаку «завис». Пишемо не частіше, ніж раз на 4 хв (живий автомат шле
# phase_a кожні 1–2 с — щоразу писати в базу не треба).
A.append({"id": "breaker_live_mark", "alias": "Автомат: позначити час живих даних", "mode": "single", "max_exceeded": "silent",
  "triggers": [{"trigger": "state", "entity_id": "switch.breaker", "attribute": "phase_a"}],
  "conditions": [{"condition": "template", "value_template":
      "{% set f = trigger.from_state %}{% set t = trigger.to_state %}"
      "{{ f is not none and t is not none and f.state not in ['unavailable', 'unknown'] and t.state not in ['unavailable', 'unknown']"
      " and f.attributes.get('phase_a') is not none and t.attributes.get('phase_a') is not none"
      " and f.attributes.get('phase_a') != t.attributes.get('phase_a')"
      " and now().timestamp() - (state_attr('input_datetime.breaker_live_at', 'timestamp') or 0) > 240 }}"}],
  "actions": [{"action": "input_datetime.set_datetime", "target": {"entity_id": "input_datetime.breaker_live_at"},
               "data": {"timestamp": "{{ now().timestamp() | int }}"}}]})
# Telegram: щойно після підключення бота з'явиться його notify-сутність — вписати її в input_text.notify_target
A.append({"id": "notify_target_auto", "alias": "Сповіщення: підставити Telegram-бота", "mode": "single",
  # 08.11 22:30: input_text.notify_target мав «initial: ""» — після кожного перезапуску HA ставав порожнім, автомат «підключав»
  # бота заново й слав «✅ Telegram підключено» (21:54, 22:19), а ~40 с після запуску Telegram нічого не отримував. initial
  # прибрано (стан відновлюється); на запуску — лише тихо підставити, без повідомлення.
  "triggers": [{"trigger": "homeassistant", "event": "start", "id": "start"}, {"trigger": "time_pattern", "minutes": "/5", "id": "time"},
               {"trigger": "event", "event_type": "entity_registry_updated", "event_data": {"action": "create"}, "id": "new"}],
  # 08.11: сутність сповіщень HA називає за ботом і чатом (notify.my_bot_owner) — слова «telegram» у ній може не бути;
  # беремо сутності інтеграції telegram_bot
  "conditions": [{"condition": "template", "value_template": "{{ not states('input_text.notify_target').startswith('notify.') and (integration_entities('telegram_bot') | select('match', 'notify\\.') | list) | count > 0 }}"}],
  "actions": [{"action": "input_text.set_value", "target": {"entity_id": "input_text.notify_target"},
               "data": {"value": "{{ (integration_entities('telegram_bot') | select('match', 'notify\\.') | list)[0] }}"}},
              {"if": [{"condition": "template", "value_template": "{{ trigger.id != 'start' }}"}],
               "then": [send("✅ Telegram підключено", "Відтепер сповіщення Home Assistant приходитимуть сюди.")]}]})
# 13.11 (Т118, причина): після КОЖНОГО повернення світла дані автомата завмирають на перших значеннях — часто «вимкнено,
# 0 кВт», хоча мережа є й інвертор бере через нього кіловати; кнопка «оновити» (breaker_keep_live) тиснеться щохвилини й
# не допомагає; 05.11 так було всі 7 год до наступного відключення, 06.11 — 6 год, 13.11 — 80 хв (ожив після того, як його
# Wi-Fi сам перепідключився). Спроба лікування: у явно хибному стані (автомат «вимкнений» при наявній мережі, або показує
# менше, ніж бере сам інвертор, або нуль без живого значення) — перепідключити інтеграцію Tuya Local (нове з'єднання й
# новий запит стану). САМОМУ АВТОМАТУ НІЧОГО НЕ НАДСИЛАЄТЬСЯ (жодних вимкнень). Не більше двох спроб на одне повернення
# світла — через 3 і 9 хв; кожна — запис у журналі подій HA («Автомат на вводі»), щоб за наступним поверненням світла
# побачити, чи це лікує. Якщо ні — причина в самому автоматі, і сторожа треба прибрати.
BOGUS_SET = ("{% set p = states.sensor.breaker_power %}{% set a = p.attributes.get('phase_a') if p is not none else none %}"
             "{% set b = a if is_number(a) else (p.state if p is not none else none) %}")
BOGUS_EXPR = ("is_state('binary_sensor.grid_available', 'on') and (is_state('switch.breaker', 'off') "
              "or (is_number(b) and (b | float * 1000 + 150 < states('sensor.inv_grid_power') | float(0))) "
              "or (is_number(b) and a is none and b | float <= 0.003))")
BREAKER_BOGUS = BOGUS_SET + "{{ " + BOGUS_EXPR + " }}"
# 18.11 (Т173): t — час останнього живого значення автомата (breaker_live_mark → input_datetime.breaker_live_at);
# не сьогодні — з датою. Раніше брали last_updated sensor.breaker_power, а його оновлює й перепідключення інтеграції.
BRK_LIVE_T = ("{% set lt = state_attr('input_datetime.breaker_live_at', 'timestamp') %}"
              "{% set t = (lt | timestamp_custom('%H:%M' if (lt | timestamp_custom('%Y-%m-%d')) == now().strftime('%Y-%m-%d') else '%d.%m о %H:%M')) if lt else '?' %}")
A.append({"id": "breaker_unfreeze", "alias": "Автомат: перепідключити, якщо дані завмерли після повернення світла", "mode": "single", "max_exceeded": "silent",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.grid_available", "to": "on", "for": {"minutes": 3}}],
  "conditions": [{"condition": "template", "value_template": BREAKER_BOGUS}],
  "actions": [
      {"repeat": {"while": [{"condition": "template", "value_template": "{{ repeat.index <= 2 }}"}, {"condition": "template", "value_template": BREAKER_BOGUS}],
                  "sequence": [
                      {"action": "logbook.log", "data": {"name": "Автомат на вводі", "entity_id": "sensor.breaker_power",
                                                          "message": "дані завмерли після повернення світла (автомат «{{ states('switch.breaker') }}», {{ states('sensor.breaker_power') }} кВт, інвертор бере "
                                                                     "{{ states('sensor.inv_grid_power') }} Вт) — перепідключаю інтеграцію, спроба {{ repeat.index }} з 2"}},
                      {"action": "homeassistant.reload_config_entry", "target": {"entity_id": "sensor.breaker_power"}, "continue_on_error": True},
                      {"delay": {"minutes": 6}}]}},
      {"action": "logbook.log", "data": {"name": "Автомат на вводі", "entity_id": "sensor.breaker_power",
                                          "message": BOGUS_SET + "після перепідключення: автомат «{{ states('switch.breaker') }}», {{ states('sensor.breaker_power') }} кВт, "
                                                     "живе значення {{ a if a is not none else '—' }} — "
                                                     "{{ 'дані так і не пішли (причина в самому автоматі?)' if (" + BOGUS_EXPR + ") else 'дані пішли' }}"}}]})
# 18.11 вечір (Т173): Wi-Fi автомата слабкий (−85 дБм) — він губить хмару й мовчить по 10–15 хв (21:03–21:17, з 21:25).
# Як зі сторожем Tailscale резервного сервера: короткі провали — лише картка й «невідоме» споживання на сторінці, у Telegram —
# коли живих даних немає понад ~25 хв (ознака 10 хв + ще 15); «знову на зв'язку» — лише після такого сповіщення.
A.append({"id": "notify_breaker_stale", "alias": "Сповіщення: автомат не передає дані", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.breaker_stale", "from": "off", "to": "on", "for": {"minutes": 15}}],
  "conditions": [on("notify_grid")],
  # 15.11 (Т133): після повернення світла автомат буває в мережі (ping є) і відповідає, але віддає запам'ятоване модулем
  # Wi-Fi («off», 0 кВт) — «не відповідає… перевірте Wi-Fi» було неправдою. Тепер два випадки окремо.
  # 18.11 (Т173): власник заборонив автомату інтернет у роутері (16.11, після моєї хибної відповіді «хмара не потрібна») —
  # дві доби без живих даних, а сповіщення пояснювало «оживає, коли сам перепідключиться до Wi-Fi». Тепер — справжня причина.
  "actions": [send("{{ '📡 Автомат не дає живих даних' if is_state('binary_sensor.breaker_ping', 'on') else \"📡 Автомат не на зв'язку\" }}",
                   BRK_LIVE_T +
                   "{% if is_state('binary_sensor.breaker_ping', 'on') %}Світло є, автомат на вводі в мережі, але живих даних від нього немає з {{ t }} — "
                   "споживання квартири поки невідоме. Живі дані автомат дає лише тоді, коли має вихід в інтернет (хмара Tuya): перевірте, "
                   "чи не заборонено йому інтернет у роутері («сетевой пакетник»). Після повернення світла буває, що оживає сам, коли "
                   "перепідключиться до Wi-Fi."
                   "{% else %}Світло є, а автомат на вводі не відповідає з {{ t }} (Wi-Fi, 192.168.1.42) — споживання квартири невідоме. "
                   "Перевірте Wi-Fi автомата в застосунку Smart Life.{% endif %}", "breaker_link")]})
A.append({"id": "notify_breaker_resumed", "alias": "Сповіщення: автомат знову передає дані", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.breaker_stale", "from": "on", "to": "off", "for": {"minutes": 1}}],
  "conditions": [on("notify_grid"), {"condition": "state", "entity_id": "binary_sensor.grid_available", "state": "on"},
                 # 13.11: дані справді йдуть, а не «час запису свіжий після перепідключення»; 18.11 (Т173) — за часом останнього
                 # живого значення (breaker_live_mark пише не частіше, ніж раз на 4 хв, тож поріг 5 хв)
                 {"condition": "template", "value_template": "{{ now().timestamp() - (state_attr('input_datetime.breaker_live_at', 'timestamp') or 0) < 300 }}"},
                 # 18.11 (Т173): лише якщо в цьому провалі вже пішло сповіщення «не дає живих даних» (воно — через 15 хв ознаки)
                 {"condition": "template", "value_template": "{% set lt = state_attr('automation.spovishchennia_avtomat_ne_peredaie_dani', 'last_triggered') %}"
                                                              "{{ lt is not none and lt > trigger.from_state.last_changed }}"}],
  "actions": [send("✅ Автомат знову на зв'язку", "Споживання квартири знову видно{% set p = states('sensor.house_power') | float(0) %}{{ (': ' ~ ((p | round(0) | int) ~ ' Вт' if p < 1000 else ((p / 1000) | round(1) | string).replace('.', ',') ~ ' кВт')) if is_number(states('sensor.house_power')) else '' }}. Автомат не відповідав {% set d = (trigger.to_state.last_changed - trigger.from_state.last_changed).total_seconds() | int + 600 %}" + DUR_D + ".", "breaker_link")]})
A.append({"id": "notify_battery_cutoff_soon", "alias": "Сповіщення: скоро відключення від батареї", "mode": "queued",
  "triggers": [{"trigger": "numeric_state", "entity_id": "sensor.battery_runtime", "below": v, "for": {"minutes": 2}, "id": str(v)} for v in (3, 1)],
  "conditions": [on("notify_battery"), {"condition": "state", "entity_id": "binary_sensor.grid_available", "state": "off"}],
  "actions": [send("⏳ До відключення від батареї менше {{ 'години' if trigger.id == '1' else 'трьох годин' }}",
                   "Батареї вистачить ще приблизно на {% set mm = (states('sensor.battery_runtime') | float(0) * 60) | round(0) | int %}{% set dd = mm // 1440 %}{% set hh = ((mm % 1440) + 30) // 60 %}{% if hh == 24 %}{% set dd = dd + 1 %}{% set hh = 0 %}{% endif %}{{ (dd ~ ' д' ~ ((' ' ~ hh ~ ' год') if hh else '')) if (mm >= 1440 or (mm + 30) // 60 >= 24) else ((((mm + 30) // 60) ~ ' год') if mm >= 600 else ((mm // 60 ~ ' год' ~ ((' ' ~ mm % 60 ~ ' хв') if mm % 60 else '')) if mm >= 60 else (mm ~ ' хв'))) }}"
                   "{% set a = states('sensor.battery_cutoff_at') %}{% if as_datetime(a) %} — інвертор відключиться від батареї " + WHEN("a") + "{% endif %}. Заряд " + SOC +
                   ", розряд {{ states('sensor.battery_discharge_power_10min') | float(0) | round(0) | int }} Вт (середнє за 10 хв). Вимкніть зайве.", "battery_runtime")]})
A.append({"id": "notify_battery_low", "alias": "Сповіщення: заряд батареї знижується", "mode": "queued",
  "triggers": [{"trigger": "numeric_state", "entity_id": "sensor.battery_soc", "below": v, "id": str(v)} for v in (50, 30, 20, 10)],
  "conditions": [on("notify_battery"), {"condition": "state", "entity_id": "binary_sensor.grid_available", "state": "off"}],
  "actions": [send("🔋 Заряд батареї " + SOC, "Напруга " + C("states('sensor.inv_battery_voltage')") + " В. {% set r = states('sensor.battery_runtime') %}{% if is_number(r) %}До відключення інвертора від батареї ~{% set mm = (r | float * 60) | round(0) | int %}{% set dd = mm // 1440 %}{% set hh = ((mm % 1440) + 30) // 60 %}{% if hh == 24 %}{% set dd = dd + 1 %}{% set hh = 0 %}{% endif %}{{ (dd ~ ' д' ~ ((' ' ~ hh ~ ' год') if hh else '')) if (mm >= 1440 or (mm + 30) // 60 >= 24) else ((((mm + 30) // 60) ~ ' год') if mm >= 600 else ((mm // 60 ~ ' год' ~ ((' ' ~ mm % 60 ~ ' хв') if mm % 60 else '')) if mm >= 60 else (mm ~ ' хв'))) }}{% set a = states('sensor.battery_cutoff_at') %}{% if as_datetime(a) %} (" + WHEN("a") + "){% endif %}.{% endif %}{% if trigger.id | int <= 10 %} Інвертор скоро відключиться — вимкніть зайве.{% endif %}", "battery_low")]})
A.append({"id": "notify_inverter_fault", "alias": "Сповіщення: аварія інвертора", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "sensor.anenji_4200_protocol_1_fault_code", "for": {"minutes": 1}}],
  "conditions": [on("notify_inverter"), {"condition": "template", "value_template": "{{ trigger.to_state.state not in ['0', 'unknown', 'unavailable'] }}"}],
  "actions": [send("🛑 Аварія інвертора", "Код аварії {{ trigger.to_state.state }}, о {{ now().strftime('%H:%M') }}. {% set m = states('sensor.anenji_4200_protocol_1_operating_mode') %}"
               "{% set M = {'Mains': 'від мережі', 'Line': 'від мережі', 'Off-Grid': 'від батареї', 'Battery': 'від батареї', 'Standby': 'очікування', 'Fault': 'аварія', 'Power On': 'увімкнення', 'Bypass': 'напряму від мережі'} %}"
               "Режим роботи — {{ M.get(m, m | lower) }}.")]})
A.append({"id": "notify_inverter_offline", "alias": "Сповіщення: немає зв'язку з інвертором", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "sensor.inv_battery_voltage", "to": "unavailable", "for": {"minutes": 15}}],
  "conditions": [on("notify_inverter")],
  "actions": [send("📡 Немає зв'язку з інвертором", "Понад 15 хв немає даних від логера EyeBond (192.168.1.15).", "inverter_link")]})
# ---------------------------------------------------------------- пральна машина (14.11.2026)
# 1) Код помилки. Власник: «цифра ошибки отображается не правильно и соответственно голос ее озвучивает неверно» — у сповіщенні
#    було «Код помилки 8000000000000» (голос читав вісім трильйонів). Це не код, а число застосунку hOn: кожна помилка — один
#    біт; на екрані машини в цю мить звичайний код. Відомі біти — з таблиці самої інтеграції hOn (translations/en.json,
#    washingmachine_error) і звірені власником на машині («реальный код ошибки на стиральной машине e4 — не было подачи воды»):
#    44 — E2, 51 — E4, 58 — Unb. Невідомий біт — «код невідомий (біт N)»: тоді дописати сюди й у templates/wm_error.j2, wm_state.j2.
# 2) Програма. Під час помилки й наприкінці циклу машина сама міняє назву програми на «Віджим» (hqd_spin), тож сповіщення
#    казали «програма «Віджим»» про цикл «Бавовна» (14.11: і в помилці, і в «Прання завершено»). Справжню програму циклу
#    пам'ятає input_text.wm_cycle_program: записується, коли машина 3 хв поспіль пере/полоще/віджимає без помилки; стирається
#    після «Прання завершено» і коли машина 2 хв вимкнена.
# 3) Хибне «Прання завершено». Стан «Завершено» машина показує й на мить при ввімкненні (14.11 12:20 — «завершено», а за 2 хв
#    «почалося»), а «вимкнулась на хвилину» спрацьовувало й без прання (16:10). Тепер «завершено» — лише якщо цикл справді
#    йшов (є запис у wm_cycle_program).
WM_CYCLE = "input_text.wm_cycle_program"
WM_RUN = ["Прання", "Полоскання", "Віджим", "Сушіння", "Пара", "Зважування", "Обертання", "Освіження", "Нагрів"]
WM_PROG = ("{% set p_ = states('" + WM_CYCLE + "') %}{{ p_ if p_ not in ['', 'unknown', 'unavailable'] else states('sensor.wm_program') }}")
WM_ERR = ("{% set v_ = trigger.to_state.state | int(-1, 16) %}"
          "{% set K_ = {44: ['E2', 'дверцята не зачинені', 'Зачиніть дверцята до клацання й запустіть програму знову.'], "
          "51: ['E4', 'машина не набирає воду', 'Перевірте, чи відкритий кран і чи не перетиснутий шланг подачі води.'], "
          "58: ['Unb', 'білизна в барабані лежить нерівно', 'Розкладіть білизну рівномірно або вийміть частину.']} %}"
          "{% set ns_ = namespace(t=[]) %}"
          "{% for b_ in range(0, 80) %}{% if v_ > 0 and (v_ // (2 ** b_)) % 2 == 1 %}{% set e_ = K_.get(b_) %}"
          "{% set ns_.t = ns_.t + [('Код ' ~ e_[0] ~ ' — ' ~ e_[1] ~ '. ' ~ e_[2]) if e_ else ('Код невідомий (біт ' ~ b_ ~ ') — подивіться його на екрані машини.')] %}"
          "{% endif %}{% endfor %}"
          "{{ ns_.t | join(' ') if ns_.t else 'Код невідомий — подивіться його на екрані машини.' }}")
A.append({"id": "wm_cycle_keep", "alias": "Пральна машина: запам'ятати програму циклу", "mode": "restart",
  "description": "Справжня програма циклу → input_text.wm_cycle_program (наприкінці й під час помилки машина показує «Віджим»).",
  "triggers": [{"trigger": "state", "entity_id": "sensor.wm_state", "to": WM_RUN, "for": {"minutes": 3}},
               {"trigger": "state", "entity_id": "sensor.wm_program", "for": {"minutes": 3}}],
  "conditions": [{"condition": "state", "entity_id": "binary_sensor.washing_machine_status", "state": "on"},
                 {"condition": "state", "entity_id": "sensor.wm_state", "state": WM_RUN},
                 {"condition": "template", "value_template": "{{ states('sensor.washing_machine_error') in ['00', '0'] and states('sensor.wm_program') not in ['', 'unknown', 'unavailable', 'None'] }}"}],
  "actions": [{"action": "input_text.set_value", "target": {"entity_id": WM_CYCLE}, "data": {"value": "{{ states('sensor.wm_program')[:100] }}"}}]})
A.append({"id": "wm_cycle_clear", "alias": "Пральна машина: цикл скінчився — забути програму", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.washing_machine_status", "from": "on", "to": "off", "for": {"minutes": 2}}],
  "conditions": [],
  "actions": [{"action": "input_text.set_value", "target": {"entity_id": WM_CYCLE}, "data": {"value": ""}}]})
A.append({"id": "notify_washer_started", "alias": "Сповіщення: прання почалося", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.washing_machine_status", "from": "off", "to": "on", "for": {"minutes": 2}}],
  "conditions": [on("notify_washer")],
  "actions": [send("🧺 Прання почалося", "Програма «{{ states('sensor.wm_program') }}».{% set e = states('sensor.washing_machine_end_time') %}{% if as_datetime(e) %} Прання завершиться о {{ as_local(as_datetime(e)).strftime('%H:%M') }} (до кінця {{ states('sensor.washing_machine_remaining_time') }} хв).{% else %} До кінця {{ states('sensor.washing_machine_remaining_time') }} хв.{% endif %}", "washer")]})
A.append({"id": "notify_washer_done", "alias": "Сповіщення: прання завершено", "mode": "single",
  # not_from: після перезапуску HA стан «Завершено» з'являється знову (з «недоступно») — це не нове прання
  "triggers": [{"trigger": "state", "entity_id": "sensor.wm_state", "to": "Завершено", "not_from": ["unknown", "unavailable"]},
               {"trigger": "state", "entity_id": "binary_sensor.washing_machine_status", "from": "on", "to": "off", "for": {"minutes": 1}}],
  "conditions": [on("notify_washer"), COOLDOWN,
                 {"condition": "template", "value_template": "{{ states('" + WM_CYCLE + "') not in ['', 'unknown', 'unavailable'] }}"}],
  "actions": [send("🧺 Прання завершено", "Програму «" + WM_PROG + "» завершено о {{ now().strftime('%H:%M') }}. Витрачено " + C("states('sensor.washing_machine_current_electricity_used')", 2) + " кВт·год електрики та {{ states('sensor.washing_machine_current_water_used') | float(0) | round(0) | int }} л води. Можна виймати білизну.", "washer"),
              {"action": "input_text.set_value", "target": {"entity_id": WM_CYCLE}, "data": {"value": ""}, "continue_on_error": True}]})
# 17.11.2026: hOn при пропажі машини з хмари віддає помилку рядком 'None' (не 'unavailable') → int('None',16)=-1 ≠ 0 давало
# хибну тривогу «Код невідомий» (машина була відключена; 15:22 UTC error '00'→'None'→'00'). Фільтр: 'None' у списку +
# помилка лише коли код > 0 (будь-який нечисловий рядок дає -1 і не спрацьовує).
A.append({"id": "notify_washer_error", "alias": "Сповіщення: помилка пральної машини", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "sensor.washing_machine_error", "for": {"minutes": 1}}],
  "conditions": [on("notify_washer"), {"condition": "template", "value_template": "{{ trigger.to_state.state not in ['00', '0', '', 'unknown', 'unavailable', 'None'] and trigger.to_state.state | int(-1, 16) > 0 }}"}],
  "actions": [send("🧺 Помилка пральної машини", WM_ERR + " Програма «" + WM_PROG + "», о {{ now().strftime('%H:%M') }}.", "washer")]})
A.append({"id": "notify_hob_on", "alias": "Сповіщення: плита увімкнулась", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.device_id_3_status", "from": "off", "to": "on", "for": {"minutes": 1}}],
  "conditions": [on("notify_hob")],
  "actions": [send("🍳 Плита увімкнулась", "Це сталося о {{ now().strftime('%H:%M') }}{% set p = states('sensor.hob_program') %}{% if p not in ['unknown', 'unavailable', ''] %}, програма «{{ p }}»{% endif %}.", "hob")]})
A.append({"id": "notify_hob_long", "alias": "Сповіщення: плита працює довго", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.device_id_3_status", "to": "on", "for": {"hours": 2}}],
  "conditions": [on("notify_hob")],
  "actions": [send("⚠️ Плита працює вже 2 години", "Перевірте, чи ніхто не забув вимкнути плиту. Вимкнути можна в HA: «Кухня» → «Вимкнути плиту».", "hob")]})
A.append({"id": "notify_hob_off", "alias": "Сповіщення: плита вимкнулась", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.device_id_3_status", "from": "on", "to": "off"}],
  "conditions": [on("notify_hob")],
  "actions": [send("🍳 Плита вимкнулась", "Це сталося о {{ now().strftime('%H:%M') }}; плита працювала {% set d = (now() - trigger.from_state.last_changed).total_seconds() | int %}" + DUR_D + ".", "hob")]})
ALARMS = {"air": "Повітряна тривога", "artillery": "Загроза артобстрілу", "urban_fights": "Вуличні бої", "chemical": "Хімічна загроза", "nuclear": "Радіаційна загроза"}
# відбій ЧОГО — родовий (08.11, власник: «відбій повітряна тривога, а нужно — відбій повітряної тривоги»: двокрапку в
# заголовку «Відбій: повітряна тривога» синтез не вимовляє)
ALARMS_GEN = {"air": "повітряної тривоги", "artillery": "загрози артобстрілу", "urban_fights": "вуличних боїв", "chemical": "хімічної загрози", "nuclear": "радіаційної загрози"}
P = "binary_sensor.m_dnipro_ta_dniprovska_teritorialna_gromada_"
A.append({"id": "notify_alarm", "alias": "Сповіщення: тривога і відбій", "mode": "queued",
  "triggers": [{"trigger": "state", "entity_id": [P + k for k in ALARMS], "from": "off", "to": "on", "id": "start"},
               {"trigger": "state", "entity_id": [P + k for k in ALARMS], "from": "on", "to": "off", "id": "end"}],
  "conditions": [on("notify_alarm")],
  "actions": [{"variables": {"names": ALARMS, "names_gen": ALARMS_GEN, "kind": "{{ names.get(trigger.entity_id.split('gromada_')[1], 'Тривога') }}",
                              "kind_gen": "{{ names_gen.get(trigger.entity_id.split('gromada_')[1], 'тривоги') }}"}},
              send("{{ '🚨 ' ~ kind if trigger.id == 'start' else '✅ Відбій ' ~ kind_gen }}", "{{ 'Оголошено' if trigger.id == 'start' else 'Оголошено відбій' }} о {{ now().strftime('%H:%M') }} у місті Дніпро.{% if trigger.id == 'end' %}"
               "{% if trigger.entity_id.endswith('_air') %}" + START("input_datetime.alarm_air_since", "trigger.from_state") + "{% else %}{% set st_ = as_timestamp(trigger.from_state.last_changed) %}{% endif %}"
               "{% set d = (as_timestamp(trigger.to_state.last_changed) - st_) | int %} Тривога почалась о {{ (st_ | as_datetime | as_local).strftime('%H:%M') }} і тривала " + DUR_D + ".{% endif %}", "alarm_{{ trigger.entity_id.split('gromada_')[1] }}")]})
# BMS: «пропала» — понад 15 хв без даних (зв'язок BMS↔панель або сама панель поза мережею: online_status «off» /
# «unavailable»; до 04.11 тригер був на «unavailable» напруги, а без BMS при живій панелі вона «unknown» — не спрацьовувало).
# «На зв'язку» — лише після такої втрати: BMS біля межі чутливості Bluetooth і сама перепідключається за 5–16 с —
# раніше кожне таке перепідключення давало сповіщення (14 за ніч 03.11).
# 13.11 (Т119): про ОДНУ втрату — ОДНЕ сповіщення. Стан «немає» після кожного перепідключення панелі чи перезапуску HA
# починався заново («unavailable» → «off»), і через 15 хв сповіщення повторювалось: 13.11, коли власник забрав панель
# в іншу мережу, «Плата бе-ем-ес пропала» прозвучала о 09:19, 10:01, 10:22, 10:54, 11:35, 12:31. Тепер пам'ятає
# input_boolean.bms_lost_announced: вмикається разом зі сповіщенням про втрату, вимикається зі сповіщенням «на зв'язку»
# (воно — лише після сказаної втрати, тож і після перезапуску HA зайвого «на зв'язку» немає). Причина в тексті: панель
# поза мережею / панель не вдома (через інтернет-канал — до батареї їй не дістати) / панель удома, але BMS не чує.
BMS_MARK = "input_boolean.bms_lost_announced"
A.append({"id": "notify_bms_link", "alias": "Сповіщення: плата BMS на зв'язку / пропала", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.jk_bms_online_status", "to": "on", "id": "up", "for": {"minutes": 1}},
               {"trigger": "state", "entity_id": "binary_sensor.jk_bms_online_status", "to": ["off", "unavailable"], "id": "down", "for": {"minutes": 15}}],
  "conditions": [on("notify_system"),
                 {"condition": "template", "value_template": "{{ (trigger.id == 'down' and not is_state('" + BMS_MARK + "', 'on')) or (trigger.id == 'up' and is_state('" + BMS_MARK + "', 'on')) }}"}],
  "actions": [{"action": "input_boolean.turn_{{ 'on' if trigger.id == 'down' else 'off' }}", "target": {"entity_id": BMS_MARK}},
              send("{{ '🔋 Плата BMS на зв’язку' if trigger.id == 'up' else '🔋 Плата BMS пропала' }}",
                   "{% if trigger.id == 'up' %}Заряд тепер рахує BMS: {{ states('sensor.jk_bms_state_of_charge') | float(0) | round(0) | int }} %.{% else %}"
                   "Понад 15 хв немає даних від BMS ({% if trigger.to_state.state == 'unavailable' %}панель поза мережею"
                   "{% elif is_state('binary_sensor.panel_poza_domom', 'on') %}панель не вдома — до батареї їй не дістати"
                   "{% else %}панель її не чує: {{ states('sensor.jk_bms_link_state') }}{% endif %}) — заряд оцінюється за напругою.{% endif %}", "bms_link")]})
# Справжні помилки й захисти BMS (перенапруга, перегрів, надструм…) — sensor.bms_errors українською, без нагадування
# про пароль; 1 хв, щоб не реагувати на один кадр
A.append({"id": "notify_bms_error", "alias": "Сповіщення: помилка BMS", "mode": "single",
  "triggers": [{"trigger": "state", "entity_id": "sensor.bms_errors", "for": {"minutes": 1}}],
  "conditions": [on("notify_battery"), {"condition": "template", "value_template": "{{ trigger.to_state.state not in ['немає', 'unavailable', 'unknown'] and trigger.from_state.state != trigger.to_state.state }}"}],
  # 08.11 23:20: «напруга комірок 4,140–4,164 В» голосом — «від чотири цілі чотирнадцять сотих до чотири цілі сто шістдесят
  # чотири тисячні» (після «від» дробу Edge не відмінює, тисячні — громіздко): найнижча й найвища окремо, дві цифри після коми
  "actions": [send("{% set e = trigger.to_state.state %}🔋 BMS повідомляє: {{ (e[:1] | lower ~ e[1:]) if e[1:2] == (e[1:2] | lower) else e }}", "Зафіксовано о {{ as_local(trigger.to_state.last_changed).strftime('%H:%M') }}. Заряд " + SOC + ", напруга " + C("states('sensor.jk_bms_total_voltage')", 2) + " В, найнижча комірка " + C("states('sensor.jk_bms_min_cell_voltage')", 2) + " В, найвища " + C("states('sensor.jk_bms_max_cell_voltage')", 2) + " В, температура ключів {{ states('sensor.jk_bms_mosfet_temperature') | float(0) | round(0) | int }} °C.", "bms_error")]})
A.append({"id": "notify_disk_low", "alias": "Сповіщення: мало місця на диску HA", "mode": "single",
  "triggers": [{"trigger": "numeric_state", "entity_id": "sensor.home_assistant_host_disk_free", "below": 2}],
  "conditions": [on("notify_system")],
  "actions": [send("💾 Мало місця на диску HA", "Вільно " + C("states('sensor.home_assistant_host_disk_free')") + " ГБ. Видаліть старі резервні копії.")]})
A.append({"id": "notify_nas_volume", "alias": "Сповіщення: стан тому NAS змінився", "mode": "queued",
  # not_from: після перезапуску HA чи зникнення NAS стан приходить з «недоступно» — це не зміна тому (інакше щоразу «→ attention»)
  "triggers": [{"trigger": "state", "entity_id": ["sensor.dell_files_volume_1_status_2", "sensor.files_syno_volume_1_status", "sensor.files_syno_volume_2_status"], "not_from": ["unknown", "unavailable"], "for": {"minutes": 10}}],
  "conditions": [on("notify_system"), {"condition": "template", "value_template": "{{ trigger.from_state.state != trigger.to_state.state and trigger.to_state.state not in ['unknown', 'unavailable'] }}"}],
  "actions": [send("🗄 Змінився стан тому сховища", "{% set V = {'sensor.dell_files_volume_1_status_2': 'Том 1 на сервері Dell', 'sensor.files_syno_volume_1_status': 'Том 1 на сервері Synology', "
               "'sensor.files_syno_volume_2_status': 'Том 2 на сервері Synology'} %}{% set S = {'normal': 'норма', 'attention': 'потребує уваги', 'warning': 'попередження', "
               "'degraded': 'погіршений', 'crashed': 'зруйнований', 'repairing': 'відновлюється', 'not_initialized': 'не налаштований'} %}"
               "{{ V.get(trigger.entity_id, trigger.to_state.name) }}: було «{{ S.get(trigger.from_state.state, trigger.from_state.state) }}», "
               "стало «{{ S.get(trigger.to_state.state, trigger.to_state.state) }}».")]})
A.append({"id": "notify_backup_failed", "alias": "Сповіщення: автоматична копія не вдалася", "mode": "single",
  "triggers": [{"trigger": "time", "at": "09:00:00"}],
  "conditions": [on("notify_system"), {"condition": "template", "value_template": "{% set a = states('sensor.backup_last_attempted_automatic_backup') %}{% set s = states('sensor.backup_last_successful_automatic_backup') %}{{ as_datetime(a) and as_datetime(s) and as_timestamp(a) - as_timestamp(s) > 600 }}"}],
  "actions": [send("💾 Резервна копія не вдалася", "{% set M = ['січня', 'лютого', 'березня', 'квітня', 'травня', 'червня', 'липня', 'серпня', 'вересня', 'жовтня', 'листопада', 'грудня'] %}"
               "{% set a = as_local(as_datetime(states('sensor.backup_last_attempted_automatic_backup'))) %}{% set b = as_local(as_datetime(states('sensor.backup_last_successful_automatic_backup'))) %}"
               "Остання спроба — {{ a.day }} {{ M[a.month - 1] }} о {{ a.strftime('%H:%M') }}, остання вдала копія — {{ b.day }} {{ M[b.month - 1] }} о {{ b.strftime('%H:%M') }}.")]})
# 15.11 (власник: «при заряде ниже 2 процентов, производить автоматическое отключение панели в глубокий спящий режим и не
# включать, пока не начнется зарядка»): панель перед сном шле подію esphome.panel_lowbat_sleep (mv, pct) — сказати, чому
# вона зникла з мережі. Голосом не скаже (панель уже спить) — Telegram і дзвіночок.
# 16.11 (власник: «измени отключения при 5 процентах»; «при отключенном режиме … слушает только касания»): поріг 5 %,
# увімкнення — дотик, коли підключено зарядку (сама панель більше не прокидається).
A.append({"id": "notify_panel_lowbat", "alias": "Сповіщення: панель заснула — розряджений акумулятор", "mode": "single",
  "triggers": [{"trigger": "event", "event_type": "esphome.panel_lowbat_sleep"}],
  "conditions": [on("notify_system")],
  "actions": [send("🪫 Панель заснула: акумулятор розряджено",
                   "Акумулятор панелі розрядився до {{ trigger.event.data.pct }} %, і вона вимкнулась, щоб не перезапускатися по колу. "
                   "Увімкнеться сама, щойно підключите зарядку (анімація зарядки, потім запуск).")]})
# Автомат після відновлення світла не завжди сам повертається на зв'язок (tuya_local: «receive loop has terminated»;
# 03.11 допомогло лише перезавантаження інтеграції). Світло є понад 3 хв, а автомат недоступний понад 3 хв —
# перезавантажити його запис Tuya Local; повтор кожні 5 хв, поки не з'явиться (без мережі не чіпаємо: він без живлення).
# 08.11 (власник 17:55: «сеть не определяется — не видится вводный выключатель»; «в будущем такой ситуации быть не должно, все
# всегда должно работать или автоматически исправлять неполадку»): світло повернулось о 17:52:58, автомат за ~2 хв уже
# відповідав у мережі (ping, порт 6668), а перевірка йшла раз на 5 хв після 3 хв світла — HA підключився б лише о 18:00.
# Тепер головна ознака — сам автомат у мережі (binary_sensor.breaker_ping, інтеграція Ping): відповідає ≥ 30 с, а в HA
# недоступний ≥ 30 с — перезавантажити його запис Tuya Local. Запасна ознака (якщо ping недоступний) — світло є ≥ 90 с (перші
# 10 хв — щохвилини, далі раз на 10 хв). Не частіше раз на 2 хв.
A.append({"id": "breaker_reconnect", "alias": "Автомат: перепідключити, якщо пропав", "mode": "single", "max_exceeded": "silent",
  "description": "Автомат на вводі (Tuya Local) після появи живлення чи збою Wi-Fi сам не повертається в HA. Відповідає в мережі (ping) ≥ 30 с, а "
                 "в HA недоступний ≥ 30 с — перезавантажити його інтеграцію (не частіше раз на 2 хв); якщо ping немає — за ознакою «світло є ≥ 90 с».",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.breaker_ping", "to": "on", "for": {"seconds": 30}},
               {"trigger": "time_pattern", "minutes": "/1"}],
  "conditions": [{"condition": "template", "value_template":
                  "{% set b = states.switch.breaker %}{% set g = states.binary_sensor.grid_available %}{% set p = states('binary_sensor.breaker_ping') %}"
                  "{% set last = this.attributes.last_triggered %}{% set g_on = (now() - g.last_changed).total_seconds() if g is not none and g.state == 'on' else 0 %}"
                  "{{ b is not none and b.state == 'unavailable' and (now() - b.last_changed).total_seconds() > 30"
                  " and (p == 'on' or (p in ['unavailable', 'unknown'] and g_on > 90 and (g_on < 600 or now().minute % 10 == 0)))"
                  " and (last is none or (now() - last).total_seconds() > 110) }}"}],
  "actions": [{"action": "homeassistant.reload_config_entry", "target": {"entity_id": "switch.breaker"}, "continue_on_error": True},
              {"action": "logbook.log", "data": {"name": "Автомат на вводі", "message": "у мережі, а в HA недоступний — інтеграцію перезавантажено"},
               "continue_on_error": True}]})
# Світильник у коридорі (Sonoff D1, інтеграція sonoff, режим auto — хмара eWeLink і локально). 05–08.11 він 21 раз зникав з HA,
# у середньому на 2,8 год; з відключеннями світла не збігається. 08.11 22:05: світильник оголошує себе в мережі (mDNS
# eWeLink_1001889aeb) на 192.168.1.124:8081, і HA бачить його локально (діагностика: local true, host 192.168.1.124) — запис у
# журналі 18:30 про «192.168.1.57» був хибним (то інший пристрій). Тепер — ping його адреси (binary_sensor.corridor_light_ping):
# у мережі ≥ 60 с, а в HA недоступний ≥ 60 с — перезавантажити інтеграцію Sonoff (не частіше раз на 10 хв: перезавантаження заново
# входить у хмару eWeLink). Якщо ping теж мовчить — світильник без живлення (вимикач на стіні) або поза Wi-Fi: HA тут нічого не
# виправить, а історія ping покаже, котре з двох.
A.append({"id": "corridor_light_reconnect", "alias": "Світильник у коридорі: перепідключити, якщо пропав", "mode": "single", "max_exceeded": "silent",
  "description": "Світильник у коридорі (Sonoff) відповідає в мережі (ping 192.168.1.124) ≥ 60 с, а в HA недоступний ≥ 60 с — перезавантажити "
                 "інтеграцію Sonoff (не частіше раз на 10 хв). Ping мовчить — світильник без живлення або поза Wi-Fi, HA не чіпає.",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.corridor_light_ping", "to": "on", "for": {"seconds": 60}},
               {"trigger": "time_pattern", "minutes": "/1"}],
  "conditions": [{"condition": "template", "value_template":
                  "{% set l = states.light.sonoff_1001889aeb %}{% set last = this.attributes.last_triggered %}"
                  "{{ l is not none and l.state == 'unavailable' and (now() - l.last_changed).total_seconds() > 60"
                  " and is_state('binary_sensor.corridor_light_ping', 'on')"
                  " and (now() - states.binary_sensor.corridor_light_ping.last_changed).total_seconds() > 60"
                  " and (last is none or (now() - last).total_seconds() > 600) }}"}],
  "actions": [{"action": "homeassistant.reload_config_entry", "target": {"entity_id": "light.sonoff_1001889aeb"}, "continue_on_error": True},
              {"action": "logbook.log", "data": {"name": "Світильник у коридорі", "message": "у мережі, а в HA недоступний — інтеграцію Sonoff перезавантажено"},
               "continue_on_error": True}]})
# Логер інвертора (eybond_local): після перезапуску ВМ HA 06.11 даних не було 80 хв. До 08.11 — перевірка раз на 10 хв після
# 15 хв без даних і 30 хв очікування (у журналі «Already running»); тепер щохвилини: стан напруги батареї не надходив 3 хв
# (last_reported — оновлюється й тоді, коли значення те саме) — перезавантажити інтеграцію, не частіше раз на 10 хв. Звичайне
# перепідключення логера триває 6–60 с — його не чіпаємо.
A.append({"id": "eybond_self_heal", "alias": "Інвертор: оживити логер, якщо даних немає 3 хв", "mode": "single", "max_exceeded": "silent",
  "description": "Логер інвертора (EyeBond, eybond_local) не шле даних понад 3 хв — перезавантажити інтеграцію (не частіше раз на 10 хв). "
                 "06.11 після перезапуску HA даних не було 80 хв, поки інтеграцію не перезавантажили вручну.",
  "triggers": [{"trigger": "time_pattern", "minutes": "/1"}],
  "conditions": [{"condition": "template", "value_template":
                  "{% set s = states.sensor.anenji_4200_protocol_1_battery_voltage %}{% set last = this.attributes.last_triggered %}"
                  "{{ s is not none and (now() - (s.last_reported or s.last_updated)).total_seconds() > 180"
                  " and (last is none or (now() - last).total_seconds() > 600) }}"}],
  "actions": [{"action": "homeassistant.reload_config_entry", "data": {"entry_id": "01KWSGTPMNQ4BDAD5XT20DSA13"}, "continue_on_error": True},
              {"action": "logbook.log", "data": {"name": "Інвертор", "message": "логер не слав даних понад 3 хв — інтеграцію eybond_local перезавантажено"},
               "continue_on_error": True}]})
# Помічник на панелі без інтернету — Лада, з інтернетом — попередній голос (логіка й запам'ятовування — script.panel_assistant_apply,
# tools/mk_notify_settings.py). Раз на 10 хв — запас (панель могла бути поза мережею, HA перезапускався); виклики без змін нічого не роблять.
A.append({"id": "panel_assistant_offline", "alias": "Помічник: без інтернету — Лада", "mode": "queued", "max": 5, "max_exceeded": "silent",
  "description": "Без інтернету (датчик «Інтернет» «off» ≥ 1 хв) обидва вибори помічника панелі, яким потрібен інтернет (Edge, Google), переходять на "
                 "«Лада (Piper, швидка)»; коли інтернет є ≥ 2 хв — повертається попередній голос (якщо його тим часом не змінили вручну). Вимикається "
                 "перемикачем «Голос: без інтернету — Лада».",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.internet_available", "to": "off", "for": {"minutes": 1}},
               {"trigger": "state", "entity_id": "binary_sensor.internet_available", "to": "on", "for": {"minutes": 2}},
               {"trigger": "state", "entity_id": "input_boolean.notify_voice_offline"},
               {"trigger": "homeassistant", "event": "start"},
               {"trigger": "time_pattern", "minutes": "/10"}],
  "actions": [{"action": "script.panel_assistant_apply", "data": {"sel": "select.panel_ha_assistant", "saved": "input_text.panel_assistant_saved"}, "continue_on_error": True},
              {"action": "script.panel_assistant_apply", "data": {"sel": "select.panel_ha_assistant_2", "saved": "input_text.panel_assistant_2_saved"}, "continue_on_error": True}]})
# З котрої години немає світла й триває тривога (08.11): помічники input_datetime (tools/mk_since.py) переживають
# перезапуск HA, а last_changed датчика після перезапуску — час перезапуску. Через 2 хв після кінця — «скинути» (2000 рік):
# сповіщення «Світло з'явилося» / відбій до того вже взяли час.
A.append({"id": "since_grid", "alias": "Час: з котрої години немає світла", "mode": "queued",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.grid_available", "from": "on", "to": "off", "id": "off"},
               {"trigger": "state", "entity_id": "binary_sensor.grid_available", "from": "off", "to": "on", "for": {"minutes": 2}, "id": "on"}],
  "actions": [{"action": "input_datetime.set_datetime", "target": {"entity_id": "input_datetime.grid_off_since"},
               "data": {"timestamp": "{{ as_timestamp(trigger.to_state.last_changed) if trigger.id == 'off' else 946771200 }}"}}]})
A.append({"id": "since_grid_on", "alias": "Час: з котрої години є світло", "mode": "queued",
  "triggers": [{"trigger": "state", "entity_id": "binary_sensor.grid_available", "from": "off", "to": "on", "id": "on"},
               {"trigger": "state", "entity_id": "binary_sensor.grid_available", "from": "on", "to": "off", "for": {"minutes": 2}, "id": "off"}],
  "actions": [{"action": "input_datetime.set_datetime", "target": {"entity_id": "input_datetime.grid_on_since"},
               "data": {"timestamp": "{{ as_timestamp(trigger.to_state.last_changed) if trigger.id == 'on' else 946771200 }}"}}]})
A.append({"id": "since_alarm_air", "alias": "Час: з котрої години тривога", "mode": "queued",
  "triggers": [{"trigger": "state", "entity_id": P + "air", "from": "off", "to": "on", "id": "on"},
               {"trigger": "state", "entity_id": P + "air", "from": "on", "to": "off", "for": {"minutes": 2}, "id": "off"}],
  "actions": [{"action": "input_datetime.set_datetime", "target": {"entity_id": "input_datetime.alarm_air_since"},
               "data": {"timestamp": "{{ as_timestamp(trigger.to_state.last_changed) if trigger.id == 'on' else 946771200 }}"}}]})
# Пропущене під час перезапуску HA (08.11 20:21: тривога почалась, поки HA перезапускався, — датчик з'явився одразу
# «тривога», без переходу «немає → є», і ні сповіщення, ні помічник «з котрої години» не спрацювали; власнику — без
# голосу). Звіряння з помічниками: тривога є, а «з котрої» скинуто — оголосити й записати; тривоги немає, а «з котрої»
# стоїть і відбою ще не казали — оголосити відбій. Те саме для світла. Коли: через 90 с після запуску HA і щоразу, коли
# датчик з'являється чи повертається з «недоступно» (з будь-чого, крім звичайного «є/немає»).
AIR = P + "air"
_CU_ALARM_ON = "{{ is_state('" + AIR + "', 'on') and (state_attr('input_datetime.alarm_air_since', 'timestamp') or 0) <= 946771200 }}"
_CU_ALARM_OFF = ("{% set ts = state_attr('input_datetime.alarm_air_since', 'timestamp') or 0 %}{% set ev = states('input_text.panel_event') %}"
                 "{{ is_state('" + AIR + "', 'off') and ts > 946771200 and not (ev.startswith('clear|') and (ev.split('|')[1] | int(0)) > ts) }}")
_CU_GRID_OFF = "{{ is_state('binary_sensor.grid_available', 'off') and (state_attr('input_datetime.grid_off_since', 'timestamp') or 0) <= 946771200 }}"
_CU_GRID_ON = ("{% set ts = state_attr('input_datetime.grid_off_since', 'timestamp') or 0 %}{% set ev = states('input_text.panel_event') %}"
               "{{ is_state('binary_sensor.grid_available', 'on') and ts > 946771200 and not (ev.startswith('grid_on|') and (ev.split('|')[1] | int(0)) > ts) }}")
A.append({"id": "catch_up_restart", "alias": "Сповіщення: пропущене під час перезапуску HA", "mode": "queued", "max": 5,
  "description": "Тривога чи світло змінились, поки HA перезапускався: звірити з помічниками «з котрої години» (input_datetime.alarm_air_since, "
                 "grid_off_since) і оголосити пропущене. tools/mk_automations.py",
  "triggers": [{"trigger": "homeassistant", "event": "start"},
               {"trigger": "state", "entity_id": [AIR, "binary_sensor.grid_available"], "to": ["on", "off"], "not_from": ["on", "off"]}],
  "conditions": [],
  "actions": [
    {"delay": {"seconds": "{{ 90 if trigger.platform == 'homeassistant' else 5 }}"}},
    {"choose": [
      {"conditions": [{"condition": "template", "value_template": _CU_ALARM_ON}, on("notify_alarm")],
       "sequence": [
         {"action": "input_datetime.set_datetime", "target": {"entity_id": "input_datetime.alarm_air_since"},
          "data": {"timestamp": "{{ as_timestamp(states." + AIR + ".last_changed) }}"}},
         send("🚨 Повітряна тривога", "Оголошено о {{ as_local(states." + AIR + ".last_changed).strftime('%H:%M') }} у місті Дніпро.", "alarm_air")]},
      {"conditions": [{"condition": "template", "value_template": _CU_ALARM_OFF}, on("notify_alarm")],
       "sequence": [
         send("✅ Відбій повітряної тривоги",
              "{% set st_ = state_attr('input_datetime.alarm_air_since', 'timestamp') %}{% set en_ = as_timestamp(states." + AIR + ".last_changed) %}"
              "{% set d = (en_ - st_) | int %}Оголошено відбій о {{ as_local(states." + AIR + ".last_changed).strftime('%H:%M') }} у місті Дніпро. "
              "Тривога почалась о {{ (st_ | as_datetime | as_local).strftime('%H:%M') }} і тривала " + DUR_D + ".", "alarm_air"),
         {"action": "input_datetime.set_datetime", "target": {"entity_id": "input_datetime.alarm_air_since"}, "data": {"timestamp": 946771200}}]},
    ]},
    {"choose": [
      {"conditions": [{"condition": "template", "value_template": _CU_GRID_OFF}, on("notify_grid")],
       "sequence": [
         {"action": "input_datetime.set_datetime", "target": {"entity_id": "input_datetime.grid_off_since"},
          "data": {"timestamp": "{{ as_timestamp(states.binary_sensor.grid_available.last_changed) }}"}},
         send("⚡ Світло зникло", "{% set ts_ = state_attr('input_datetime.grid_on_since', 'timestamp') %}{% set en_ = as_timestamp(states.binary_sensor.grid_available.last_changed) %}"
              "{% set ok_ = (ts_ and ts_ > 946771200 and ts_ <= en_) %}{% set d = ((en_ - ts_) if ok_ else 0) | int %}" + "О {{ as_local(states.binary_sensor.grid_available.last_changed).strftime('%H:%M') }} інвертор працює від батареї. "
              "{% if ok_ %}Світло було " + DUR_D + ". {% endif %}Заряд " + SOC + ".", "grid")]},
      {"conditions": [{"condition": "template", "value_template": _CU_GRID_ON}, on("notify_grid")],
       "sequence": [
         send("✅ Світло з'явилося",
              "{% set st_ = state_attr('input_datetime.grid_off_since', 'timestamp') %}{% set en_ = as_timestamp(states.binary_sensor.grid_available.last_changed) %}"
              "{% set d = (en_ - st_) | int %}Світла не було " + DUR_D + ". Зникло о {{ (st_ | as_datetime | as_local).strftime('%H:%M') }}, "
              "з'явилося о {{ as_local(states.binary_sensor.grid_available.last_changed).strftime('%H:%M') }}. Заряд батареї " + SOC + ".", "grid"),
         {"action": "input_datetime.set_datetime", "target": {"entity_id": "input_datetime.grid_off_since"}, "data": {"timestamp": 946771200}},
         # 15.11: «світло є з» — з цього запуску (точнішого часу після перезапуску немає)
         {"action": "input_datetime.set_datetime", "target": {"entity_id": "input_datetime.grid_on_since"},
          "data": {"timestamp": "{{ as_timestamp(states.binary_sensor.grid_available.last_changed) }}"}}]},
    ]},
  ]})
# Довідник сповіщень — для сторінки «Сповіщення» (build_dashboard.py) і опису кожної автоматизації (його видно й у
# редакторі HA). Власник 04.11: «добавить настройки оповещений (что и когда оповещается и выключатели для типов
# оповещений)». Розділ — перемикач input_boolean.notify_* (умова в автоматизаціях); вид — сама автоматизація
# (увімкнена / вимкнена). Формат: (перемикач розділу, назва розділу, значок, [(id, назва, значок, коли, що)]).
NOTIFY_GROUPS = [
  ("notify_grid", "Світло й автомат", "mdi:transmission-tower", [
    ("notify_grid_off", "Світло зникло", "mdi:transmission-tower-off", "мережі немає понад 1 хв (інвертор перейшов на батарею)",
     "о котрій зникло, заряд і запас батареї в кВт·год"),
    ("notify_grid_on", "Світло з'явилося", "mdi:transmission-tower", "мережа повернулась і тримається 1 хв",
     "скільки не було світла й з котрої години, заряд батареї; замінює «Світло зникло»"),
    ("notify_breaker_off", "Головний автомат вимкнувся", "mdi:electric-switch", "автомат на вводі з «увімкнено» став «вимкнено» (спрацював захист або вимкнули вручну)",
     "причина словами (знижена чи підвищена напруга, перевантаження, витік…), напруга, струм і потужність у мить вимкнення, пороги захисту, заряд батареї"),
    ("notify_breaker_on", "Головний автомат знову ввімкнувся", "mdi:electric-switch-closed", "автомат на вводі з «вимкнено» знову став «увімкнено» (сам — після нормалізації напруги — чи вручну)",
     "скільки був вимкнений, напруга й струм зараз; замінює «Автомат вимкнувся»"),
    ("notify_breaker_stale", "Автомат не передає дані", "mdi:lan-disconnect", "світло є понад 10 хв, а автомат на вводі понад 10 хв не відповідає по Wi-Fi",
     "з котрої години немає даних (споживання квартири тоді невідоме)"),
    ("notify_breaker_resumed", "Автомат знову передає дані", "mdi:lan-connect", "після «не передає дані» автомат знову відповідає 1 хв",
     "споживання квартири зараз і скільки не відповідав")]),
  ("notify_battery", "Батарея", "mdi:battery-charging", [
    ("notify_battery_cutoff_soon", "Скоро відключення від батареї", "mdi:timer-sand",
     "світла немає, а до відключення інвертора від батареї лишилось менше 3 год, і ще раз — менше 1 год (оцінка тримається 2 хв)",
     "скільки лишилось, о котрій відключиться, заряд і середній розряд за 10 хв"),
    ("notify_battery_low", "Заряд батареї знижується", "mdi:battery-low", "світла немає, а заряд опустився нижче 50, 30, 20 і 10 % (кожен поріг — раз)",
     "заряд, напруга, час до відключення інвертора"),
    ("notify_bms_error", "Помилка BMS", "mdi:battery-alert-variant-outline",
     "BMS понад 1 хв повідомляє про захист чи несправність (перенапруга, перегрів, надструм…); нагадування про пароль і обрив зв'язку — не помилки",
     "текст помилки українською, напруга, комірки, температура ключів")]),
  ("notify_inverter", "Інвертор", "mdi:flash", [
    ("notify_inverter_fault", "Аварія інвертора", "mdi:alert-octagon", "інвертор понад 1 хв показує код аварії (не 0)", "код аварії й режим роботи"),
    ("notify_inverter_offline", "Немає зв'язку з інвертором", "mdi:wifi-off", "від логера інвертора (192.168.1.15) немає даних 15 хв", "що зв'язку немає")]),
  ("notify_alarm", "Тривоги", "mdi:alarm-light", [
    ("notify_alarm", "Тривога і відбій", "mdi:alarm-light",
     "у м. Дніпро оголошено або скасовано повітряну тривогу, загрозу артобстрілу, вуличні бої, хімічну чи радіаційну загрозу",
     "вид тривоги й час; на відбій — скільки тривала (відбій замінює тривогу)")]),
  ("notify_washer", "Пральна машина", "mdi:washing-machine", [
    ("notify_washer_started", "Прання почалося", "mdi:washing-machine", "машина працює 2 хв", "програма й о котрій завершить"),
    ("notify_washer_done", "Прання завершено", "mdi:tshirt-crew", "цикл завершено (не частіше, ніж раз на 30 хв)", "програма, електрика й вода за цикл"),
    ("notify_washer_error", "Помилка пральної машини", "mdi:washing-machine-alert", "машина понад 1 хв показує код помилки", "код помилки й програма")]),
  ("notify_hob", "Плита", "mdi:stove", [
    ("notify_hob_on", "Плита увімкнулась", "mdi:stove", "плита працює 1 хв", "час і програма"),
    ("notify_hob_long", "Плита працює довго", "mdi:fire-alert", "плита працює 2 години поспіль", "нагадування перевірити, чи не забули вимкнути"),
    ("notify_hob_off", "Плита вимкнулась", "mdi:stove", "плиту вимкнули", "скільки хвилин працювала")]),
  ("notify_system", "Система", "mdi:server", [
    ("notify_bms_link", "BMS пропала / знову на зв'язку", "mdi:bluetooth-off",
     "від BMS немає даних 15 хв (панель поза мережею, не вдома або не чує BMS) — про одну втрату один раз, без повторів після перепідключень; «на зв'язку» — лише після такої втрати",
     "причина; поки BMS немає, заряд оцінюється за напругою"),
    ("notify_disk_low", "Мало місця на диску HA", "mdi:harddisk", "на диску HA лишилось менше 2 ГБ", "скільки вільно"),
    ("notify_panel_lowbat", "Панель заснула (розряд)", "mdi:battery-alert-variant-outline",
     "заряд акумулятора панелі дійшов до 5 % без живлення — панель вимкнулась (увімкнеться, щойно підключите зарядку)",
     "заряд, напруга, як увімкнути"),
    ("notify_nas_volume", "Стан тому NAS", "mdi:nas", "стан тому на NAS (dell-files, files_syno) змінився й тримається 10 хв", "який том: було → стало"),
    ("notify_backup_failed", "Резервна копія не вдалася", "mdi:backup-restore", "щодня о 09:00, якщо остання автоматична копія не вдалася",
     "коли була остання спроба й остання вдала копія")]),
]
NOTIFY_META = {i: (g, gt, n, ic, w, t) for g, gt, _, items in NOTIFY_GROUPS for i, n, ic, w, t in items}
for a in A:
    if a["id"] in NOTIFY_META:
        g, gt, n, ic, w, t = NOTIFY_META[a["id"]]
        a["description"] = "Коли: %s. Що: %s. Розділ «%s» (перемикач input_boolean.%s); вимкнути лише цей вид — вимкнути автоматизацію." % (w, t, gt, g)
assert not [a["id"] for a in A if a["id"].startswith("notify_") and a["id"] != "notify_target_auto" and a["id"] not in NOTIFY_META], "вид без опису"
# ---------------------------------------------------------------- 15.11 (Т136; власник: «все всплывающие сообщения в виде таблиц
# сделай» → про сповіщення HA: «Да, и их»). Кожне сповіщення має ще й рядки таблиці `rows`: «Назва|значення» по рядку, рядок
# без «|» — примітка. script.notify_send (tools/mk_notify_rows.py): Telegram — «Назва: значення» по рядку, дзвіночок HA —
# таблиця, панель — вікно-таблиця (pui: «назва\tзначення»). Голос — як був, реченнями (message): таблицю вголос не читають.
# Без rows (нагадування, тестові виклики) — усе як раніше.
HM = "{{ now().strftime('%H:%M') }}"
DUR_MM = ("{% set dd = mm // 1440 %}{% set hh = ((mm % 1440) + 30) // 60 %}{% if hh == 24 %}{% set dd = dd + 1 %}{% set hh = 0 %}{% endif %}"
          "{{ (dd ~ ' д' ~ ((' ' ~ hh ~ ' год') if hh else '')) if (mm >= 1440 or (mm + 30) // 60 >= 24) else ((((mm + 30) // 60) ~ ' год') if mm >= 600 "
          "else ((mm // 60 ~ ' год' ~ ((' ' ~ mm % 60 ~ ' хв') if mm % 60 else '')) if mm >= 60 else (mm ~ ' хв'))) }}")
INV_MODE = ("{% set m = states('sensor.anenji_4200_protocol_1_operating_mode') %}{% set M = {'Mains': 'від мережі', 'Line': 'від мережі', "
            "'Off-Grid': 'від батареї', 'Battery': 'від батареї', 'Standby': 'очікування', 'Fault': 'аварія', 'Power On': 'увімкнення', "
            "'Bypass': 'напряму від мережі'} %}{{ M.get(m, m | lower) }}")
WM_ERR_ROWS = ("{% set v_ = trigger.to_state.state | int(-1, 16) %}"
               "{% set K_ = {44: ['E2', 'дверцята не зачинені', 'зачиніть дверцята до клацання й запустіть програму знову'], "
               "51: ['E4', 'машина не набирає воду', 'перевірте, чи відкритий кран і чи не перетиснутий шланг подачі води'], "
               "58: ['Unb', 'білизна лежить нерівно', 'розкладіть білизну рівномірно або вийміть частину']} %}"
               "{% set ns_ = namespace(t=[]) %}{% for b_ in range(0, 80) %}{% if v_ > 0 and (v_ // (2 ** b_)) % 2 == 1 %}{% set e_ = K_.get(b_) %}"
               "{% set ns_.t = ns_.t + [('Код|' ~ e_[0] ~ ' — ' ~ e_[1] ~ '\n' ~ e_[2]) if e_ else ('Код|невідомий (біт ' ~ b_ ~ ') — подивіться на екрані машини')] %}"
               "{% endif %}{% endfor %}{{ ns_.t | join('\n') if ns_.t else 'Код|невідомий — подивіться на екрані машини' }}")
ROWS = {
  "notify_grid_off": ON_WAS + "Світло було|" + ON_WAS_TXT + "\nЗникло|о {{ as_local(trigger.to_state.last_changed).strftime('%H:%M') }}\nЖивлення|від батареї\nЗаряд|" + SOC +
                     "\nЗапас|" + C("states('sensor.battery_energy_remaining')") + " кВт·год",
  "notify_grid_on": START("input_datetime.grid_off_since", "trigger.from_state") + "{% set d = (as_timestamp(trigger.to_state.last_changed) - st_) | int %}"
                    "Світла не було|" + DUR_D + "\nЗникло|о {{ (st_ | as_datetime | as_local).strftime('%H:%M') }}"
                    "\nЗ'явилося|о {{ as_local(trigger.to_state.last_changed).strftime('%H:%M') }}\nЗаряд батареї|" + SOC,
  "notify_breaker_off": BRK_OFF + "Вимкнувся|о {{ as_local(trigger.to_state.last_changed).strftime('%H:%M') }}"
                        "{% if f_ %}\nПричина|{{ f_ }}{% endif %}{% if ok_ %}\nНапруга|" + BRK_V + "\nСтрум|" + BJ.A2 + " А"
                        "\nПотужність|" + BJ.KW2 + " кВт{% endif %}\nЗахист|" + BJ.LIMITS_TXT + "\nКвартира|без мережі"
                        "\nРезервні лінії|від батареї\nЗаряд|" + SOC,
  "notify_breaker_on": BJ.phase("trigger.to_state.attributes.get('phase_a')")
                       + "{% set d = (trigger.to_state.last_changed - trigger.from_state.last_changed).total_seconds() | int %}"
                       "Увімкнувся|о {{ as_local(trigger.to_state.last_changed).strftime('%H:%M') }}"
                       "\nБув вимкнений|{{ (d ~ ' с') if d < 60 else '' }}{% if d >= 60 %}" + DUR_D + "{% endif %}"
                       "{% if ok_ %}\nНапруга|" + BJ.V1 + " В\nСтрум|" + BJ.A2 + " А{% endif %}",
  "notify_breaker_stale": BRK_LIVE_T +
                          "{% if is_state('binary_sensor.breaker_ping', 'on') %}Автомат|у мережі, живих даних немає\nОстанні живі|{{ t }}\nСпоживання|невідоме"
                          "\nбез інтернету (хмари Tuya) автомат живих даних не дає — перевірте, чи не заборонено йому інтернет у роутері"
                          "{% else %}Автомат|не відповідає\nВідколи|{{ t }}\nАдреса|192.168.1.42"
                          "\nСпоживання|невідоме\nперевірте Wi-Fi автомата в застосунку Smart Life{% endif %}",
  "notify_breaker_resumed": "{% set p = states('sensor.house_power') | float(0) %}Споживання|{{ (((p | round(0) | int) ~ ' Вт') if p < 1000 else "
                            "(((p / 1000) | round(1) | string).replace('.', ',') ~ ' кВт')) if is_number(states('sensor.house_power')) else 'невідоме' }}"
                            "\nНе відповідав|{% set d = (trigger.to_state.last_changed - trigger.from_state.last_changed).total_seconds() | int + 600 %}" + DUR_D,
  "notify_battery_cutoff_soon": "Вистачить на|~{% set mm = (states('sensor.battery_runtime') | float(0) * 60) | round(0) | int %}" + DUR_MM +
                                "{% set a = states('sensor.battery_cutoff_at') %}{% if as_datetime(a) %}\nВідключення|" + WHEN("a") + "{% endif %}"
                                "\nЗаряд|" + SOC + "\nРозряд|{{ states('sensor.battery_discharge_power_10min') | float(0) | round(0) | int }} Вт (за 10 хв)\nвимкніть зайве",
  "notify_battery_low": "Заряд|" + SOC + "\nНапруга|" + C("states('sensor.inv_battery_voltage')") + " В"
                        "{% set r = states('sensor.battery_runtime') %}{% if is_number(r) %}\nВистачить на|~{% set mm = (r | float * 60) | round(0) | int %}" + DUR_MM +
                        "{% set a = states('sensor.battery_cutoff_at') %}{% if as_datetime(a) %}\nВідключення|" + WHEN("a") + "{% endif %}{% endif %}"
                        "{% if trigger.id | int <= 10 %}\nінвертор скоро відключиться — вимкніть зайве{% endif %}",
  "notify_inverter_fault": "Код аварії|{{ trigger.to_state.state }}\nЧас|о " + HM + "\nРежим|" + INV_MODE,
  "notify_inverter_offline": "Логер EyeBond|немає даних понад 15 хв\nАдреса|192.168.1.15",
  "notify_washer_started": "Програма|«{{ states('sensor.wm_program') }}»{% set e = states('sensor.washing_machine_end_time') %}{% if as_datetime(e) %}"
                           "\nЗавершиться|о {{ as_local(as_datetime(e)).strftime('%H:%M') }}{% endif %}\nДо кінця|{{ states('sensor.washing_machine_remaining_time') }} хв",
  "notify_washer_done": "Програма|«" + WM_PROG + "»\nЗавершено|о " + HM + "\nЕлектрика|" + C("states('sensor.washing_machine_current_electricity_used')", 2) +
                        " кВт·год\nВода|{{ states('sensor.washing_machine_current_water_used') | float(0) | round(0) | int }} л\nможна виймати білизну",
  "notify_washer_error": WM_ERR_ROWS + "\nПрограма|«" + WM_PROG + "»\nЧас|о " + HM,
  "notify_hob_on": "Увімкнулась|о " + HM + "{% set p = states('sensor.hob_program') %}{% if p not in ['unknown', 'unavailable', ''] %}\nПрограма|«{{ p }}»{% endif %}",
  "notify_hob_long": "Працює|понад 2 год\nперевірте, чи ніхто не забув вимкнути плиту\nвимкнути можна в HA: «Кухня», кнопка «Вимкнути плиту»",
  "notify_hob_off": "Вимкнулась|о " + HM + "\nПрацювала|{% set d = (now() - trigger.from_state.last_changed).total_seconds() | int %}" + DUR_D,
  "notify_alarm": "{% if trigger.id == 'start' %}Оголошено|о " + HM + "\nДе|місто Дніпро{% else %}"
                  "{% if trigger.entity_id.endswith('_air') %}" + START("input_datetime.alarm_air_since", "trigger.from_state") +
                  "{% else %}{% set st_ = as_timestamp(trigger.from_state.last_changed) %}{% endif %}"
                  "{% set d = (as_timestamp(trigger.to_state.last_changed) - st_) | int %}Відбій|о " + HM +
                  "\nПочалась|о {{ (st_ | as_datetime | as_local).strftime('%H:%M') }}\nТривала|" + DUR_D + "\nДе|місто Дніпро{% endif %}",
  "notify_bms_link": "{% if trigger.id == 'up' %}Плата BMS|на зв’язку\nЗаряд за BMS|{{ states('sensor.jk_bms_state_of_charge') | float(0) | round(0) | int }} %"
                     "{% else %}Плата BMS|немає даних понад 15 хв\nЧому|{% if trigger.to_state.state == 'unavailable' %}панель поза мережею"
                     "{% elif is_state('binary_sensor.panel_poza_domom', 'on') %}панель не вдома — до батареї не дістати"
                     "{% else %}панель не чує: {{ states('sensor.jk_bms_link_state') }}{% endif %}\nЗаряд|оцінюється за напругою{% endif %}",
  "notify_bms_error": "Помилка|{{ trigger.to_state.state }}\nЧас|о {{ as_local(trigger.to_state.last_changed).strftime('%H:%M') }}\nЗаряд|" + SOC +
                      "\nНапруга|" + C("states('sensor.jk_bms_total_voltage')", 2) + " В\nКомірки|" + C("states('sensor.jk_bms_min_cell_voltage')", 2) +
                      " … " + C("states('sensor.jk_bms_max_cell_voltage')", 2) + " В\nТемпература ключів|{{ states('sensor.jk_bms_mosfet_temperature') | float(0) | round(0) | int }} °C",
  "notify_disk_low": "Вільно|" + C("states('sensor.home_assistant_host_disk_free')") + " ГБ\nвидаліть старі резервні копії",
  "notify_nas_volume": "{% set V = {'sensor.dell_files_volume_1_status_2': 'Том 1 на сервері Dell', 'sensor.files_syno_volume_1_status': 'Том 1 на сервері Synology', "
                       "'sensor.files_syno_volume_2_status': 'Том 2 на сервері Synology'} %}{% set S = {'normal': 'норма', 'attention': 'потребує уваги', "
                       "'warning': 'попередження', 'degraded': 'погіршений', 'crashed': 'зруйнований', 'repairing': 'відновлюється', 'not_initialized': 'не налаштований'} %}"
                       "Том|{{ V.get(trigger.entity_id, trigger.to_state.name) }}\nБуло|{{ S.get(trigger.from_state.state, trigger.from_state.state) }}"
                       "\nСтало|{{ S.get(trigger.to_state.state, trigger.to_state.state) }}",
  "notify_backup_failed": "{% set M = ['січня', 'лютого', 'березня', 'квітня', 'травня', 'червня', 'липня', 'серпня', 'вересня', 'жовтня', 'листопада', 'грудня'] %}"
                          "{% set a = as_local(as_datetime(states('sensor.backup_last_attempted_automatic_backup'))) %}"
                          "{% set b = as_local(as_datetime(states('sensor.backup_last_successful_automatic_backup'))) %}"
                          "Остання спроба|{{ a.day }} {{ M[a.month - 1] }} о {{ a.strftime('%H:%M') }}\nОстання вдала|{{ b.day }} {{ M[b.month - 1] }} о {{ b.strftime('%H:%M') }}",
  "notify_panel_lowbat": "Заряд|{{ trigger.event.data.pct }} %\nНапруга|{{ ('%.2f' % ((trigger.event.data.mv | int(0)) / 1000)) | replace('.', ',') }} В"
                         "\nУвімкнеться|щойно підключите зарядку\nдотик без зарядки — значок розряду на 5 с",
  ("catch_up_restart", "🚨 Повітряна тривога"): "Оголошено|о {{ as_local(states." + AIR + ".last_changed).strftime('%H:%M') }}\nДе|місто Дніпро",
  ("catch_up_restart", "✅ Відбій повітряної тривоги"):
      "{% set st_ = state_attr('input_datetime.alarm_air_since', 'timestamp') %}{% set en_ = as_timestamp(states." + AIR + ".last_changed) %}"
      "{% set d = (en_ - st_) | int %}Відбій|о {{ as_local(states." + AIR + ".last_changed).strftime('%H:%M') }}"
      "\nПочалась|о {{ (st_ | as_datetime | as_local).strftime('%H:%M') }}\nТривала|" + DUR_D + "\nДе|місто Дніпро",
  ("catch_up_restart", "⚡ Світло зникло"): "{% set ts_ = state_attr('input_datetime.grid_on_since', 'timestamp') %}{% set en_ = as_timestamp(states.binary_sensor.grid_available.last_changed) %}"
              "{% set ok_ = (ts_ and ts_ > 946771200 and ts_ <= en_) %}{% set d = ((en_ - ts_) if ok_ else 0) | int %}" + "{% if ok_ %}Світло було|" + DUR_D + "\n{% endif %}"
                                          "Зникло|о {{ as_local(states.binary_sensor.grid_available.last_changed).strftime('%H:%M') }}\nЖивлення|від батареї\nЗаряд|" + SOC,
  ("catch_up_restart", "✅ Світло з'явилося"):
      "{% set st_ = state_attr('input_datetime.grid_off_since', 'timestamp') %}{% set en_ = as_timestamp(states.binary_sensor.grid_available.last_changed) %}"
      "{% set d = (en_ - st_) | int %}Світла не було|" + DUR_D + "\nЗникло|о {{ (st_ | as_datetime | as_local).strftime('%H:%M') }}"
      "\nЗ'явилося|о {{ as_local(states.binary_sensor.grid_available.last_changed).strftime('%H:%M') }}\nЗаряд батареї|" + SOC,
}
def _rows(node, aid):
    if isinstance(node, dict):
        if node.get("action") == "script.notify_send":
            d = node.setdefault("data", {})
            r = ROWS.get((aid, d.get("title"))) or ROWS.get(aid)
            if r:
                d["rows"] = r
        for v in node.values():
            _rows(v, aid)
    elif isinstance(node, list):
        for x in node:
            _rows(x, aid)
for a in A:
    _rows(a, a["id"])
def _no_rows(node, out):
    if isinstance(node, dict):
        if node.get("action") == "script.notify_send" and "rows" not in node.get("data", {}):
            out.append(node.get("data", {}).get("title"))
        for v in node.values():
            _no_rows(v, out)
    elif isinstance(node, list):
        for x in node:
            _no_rows(x, out)
_miss = []
for a in A:
    if a["id"] != "notify_target_auto":
        _no_rows(a, _miss)
assert not _miss, "сповіщення без рядків таблиці: %s" % _miss
# Т81 (10.11): вид сповіщення для вимикачів озвучки «Озвучувати: …» (input_boolean.notify_say_<вид>) — з перемикача
# input_boolean.notify_<вид> в умовах автомата або гілки choose; script.notify_send озвучує лише якщо вид не вимкнено
KIND = {"notify_grid": "grid", "notify_battery": "battery", "notify_inverter": "inverter", "notify_washer": "washer",
        "notify_hob": "hob", "notify_alarm": "alarm", "notify_system": "system"}
def _toggles(conds):
    return [c["entity_id"].split(".", 1)[1] for c in (conds or []) if isinstance(c, dict) and c.get("condition") == "state"
            and str(c.get("entity_id", "")).startswith("input_boolean.notify_") and c.get("state") == "on"]
def _kind(node, kind=None):
    if isinstance(node, dict):
        ks = [KIND[t] for t in _toggles(node.get("conditions")) if t in KIND]
        k = ks[0] if ks else kind
        if node.get("action") == "script.notify_send" and k:
            node.setdefault("data", {})["kind"] = k
        for key, v in node.items():
            if key != "conditions":
                _kind(v, k)
    elif isinstance(node, list):
        for x in node:
            _kind(x, kind)
for a in A:
    _kind(a)
if __name__ == "__main__":
    # --only id1,id2 — викласти лише ці автоматизації (решту не чіпати: викладка перезавантажує автоматизацію й обнуляє її
    # відлік «for», тож усе підряд без потреби не перевикладати — 13.11)
    only = set(sys.argv[sys.argv.index("--only") + 1].split(",")) if "--only" in sys.argv else None
    if only and only - {a["id"] for a in A}:
        sys.exit("немає таких автоматизацій: %s" % sorted(only - {a["id"] for a in A}))
    # помічник-пам'ять «про втрату BMS уже сказано» (Т119) — переживає перезапуск HA
    from ha_ws import HA
    ha = HA()
    if "bms_lost_announced" not in {x["id"] for x in ha.call({"type": "input_boolean/list"})["result"]}:
        r = ha.call({"type": "input_boolean/create", "name": "bms_lost_announced", "icon": "mdi:bluetooth-off"})
        assert r.get("success") and r["result"]["id"] == "bms_lost_announced", r
        ha.call({"type": "input_boolean/update", "input_boolean_id": "bms_lost_announced", "name": "BMS: про втрату вже сповіщено", "icon": "mdi:bluetooth-off"})
        print("input_boolean.bms_lost_announced — створено")
    # помічник-пам'ять «програма циклу прання» (14.11) — переживає перезапуск HA
    if "wm_cycle_program" not in {x["id"] for x in ha.call({"type": "input_text/list"})["result"]}:
        r = ha.call({"type": "input_text/create", "name": "wm_cycle_program", "icon": "mdi:washing-machine", "min": 0, "max": 100, "mode": "text"})
        assert r.get("success") and r["result"]["id"] == "wm_cycle_program", r
        ha.call({"type": "input_text/update", "input_text_id": "wm_cycle_program", "name": "Пральна машина: програма циклу", "icon": "mdi:washing-machine",
                 "min": 0, "max": 100, "mode": "text"})
        print("input_text.wm_cycle_program — створено")
    # помічник-пам'ять «коли автомат востаннє дав живі дані» (18.11, Т173) — пише breaker_live_mark, читає breaker_stale
    if "breaker_live_at" not in {x["id"] for x in ha.call({"type": "input_datetime/list"})["result"]}:
        r = ha.call({"type": "input_datetime/create", "name": "breaker_live_at", "has_date": True, "has_time": True, "icon": "mdi:clock-check-outline"})
        assert r.get("success") and r["result"]["id"] == "breaker_live_at", r
        ha.call({"type": "input_datetime/update", "input_datetime_id": "breaker_live_at", "name": "Автомат: останні живі дані",
                 "has_date": True, "has_time": True, "icon": "mdi:clock-check-outline"})
        print("input_datetime.breaker_live_at — створено")
    res = {}
    for a in A:
        if only is None or a["id"] in only:
            res[a["id"]] = post("/api/config/automation/config/" + a["id"], a)
    print(json.dumps(res, ensure_ascii=False))
    os.makedirs(os.path.expanduser("~/Documents/homeassistant/notify"), exist_ok=True)
    json.dump(A, open(os.path.expanduser("~/Documents/homeassistant/notify/automations.json"), "w"), ensure_ascii=False, indent=1)
    print("автоматизацій:", len(A))
