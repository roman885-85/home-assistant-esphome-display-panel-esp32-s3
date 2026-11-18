# -*- coding: utf-8 -*-
"""Голосові команди (Assist: Speech-to-Phrase → розмова HA → голос панелі). Автоматизації з тригером «conversation»:
Speech-to-Phrase сам вчить ці речення. Команди — російською й українською без перемикання, відповіді — УКРАЇНСЬКОЮ
(голоси помічників українські: Поліна, Остап, Тетяна, Микита, Олекса), з правильними відмінками годин, хвилин, відсотків.
06.11 власник: «крайне малый набор голосовых команд и их вариативности», «команда прогноз погоды на завтра не
принимается», «часть слов произносится не правильно» — набір розширено (погода по днях і порах доби, час, дата, дім
одним словом, напруга, температура, мережа, спожито, прання, плита, інтернет, інвертор, екран, гучність, нічний режим,
телевізор), у кожної команди десятки варіантів через [необов'язкові] слова й (а|б) заміни; кожна відповідь перед
озвучкою проходить той самий «вимовний» прохід, що й сповіщення (одиниці, скорочення, латиниця — словами).
Запуск: /usr/bin/python3 tools/mk_voice.py   (HA_URL=https://ha.example.com поза домом)
Також пише ~/Documents/ha-panel-es3c28p/esphome/voice_heard.h — словник «почуте → правопис» для екрана панелі."""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest

LIGHT = "light.sonoff_1001889aeb"   # світло в коридорі (з регулюванням яскравості)
# 10.11: замовкнути панель з HA — і оголошення (штатний media_stop зупиняє лише звичайне відтворення). Дія прошивки
# esphome.ha_panel_stop_speaking є з версії 2026-11-10 10:5x; на старішій — лише media_stop.
PANEL_HUSH = [{"if": [{"condition": "template", "value_template":
                       "{{ (state_attr('update.panel_ha_proshivka', 'installed_version') or '') >= '2026-11-10 10:5' }}"}],
               "then": [{"action": "esphome.ha_panel_stop_speaking", "continue_on_error": True}]},
              {"action": "media_player.media_stop", "target": {"entity_id": "media_player.panel_ha_speaker"}, "continue_on_error": True}]
WEATHER = "weather.forecast_home_assistant"
TV = "media_player.ue40j6300"
# назви слів-пробудження для мовлення (у списку вибору вони латиницею)
WW_SAY = "{'Alexa': 'Алекса', 'Okay Nabu': 'Окей Набу', 'Hey Jarvis': 'Гей Джарвіс', 'Hey Mycroft': 'Гей Майкрофт', 'немає': 'не вибрано'}"
# 10.11 22:50: стан samsungtv відстає до ~70 с (ТВ вимкнули о 22:48:48 — «off» лише о 22:49:59; увімкнули ~22:50:04 — «on»
# о 22:50:19), а DLNA-плеєр того ж ТВ зникає/з'являється за секунди. «Увімкнений» — якщо так каже хоч один з них
TV_DLNA = "media_player.tv_ue40j6300"
TV_ON = "(is_state('" + TV + "', 'on') or states('" + TV_DLNA + "') not in ['unavailable', 'unknown', 'off'])"
TV_REMOTE = "remote.ue40j6300"
TV_OFF_MSG = "Телевізор вимкнений — увімкніть його пультом."
# Порядкові для каналів («включи пятый канал», «двадцать пятый» = 20 + 5): російські й українські (як чує Speech-to-Phrase)
ORD_RU = ["первый", "второй", "третий", "четвертый", "пятый", "шестой", "седьмой", "восьмой", "девятый", "десятый",
          "одиннадцатый", "двенадцатый", "тринадцатый", "четырнадцатый", "пятнадцатый", "шестнадцатый", "семнадцатый",
          "восемнадцатый", "девятнадцатый", "двадцатый"]
ORD_UK = ["перший", "другий", "третій", "четвертий", "п'ятий", "шостий", "сьомий", "восьмий", "дев'ятий", "десятий",
          "одинадцятий", "дванадцятий", "тринадцятий", "чотирнадцятий", "п'ятнадцятий", "шістнадцятий", "сімнадцятий",
          "вісімнадцятий", "дев'ятнадцятий", "двадцятий"]


def tv_send(keys):
    """Кнопки пульта ТВ (remote.send_command) — лише коли ТВ увімкнений. Коди — список «Full keycodes list» документації
    інтеграції samsungtv (home-assistant.io/integrations/samsungtv; з kdschlosser/samsungctl)."""
    # 11.11: через online_assistant.tv_keys — кнопка й одразу закриття з'єднання з ТВ, як у кнопки вимкнення в картці HA
    # (10.11 власник: «через панель телевизора в ha все работает»); remote.send_command без закриття ТВ виконував через раз
    return [{"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
             "then": [{"action": "online_assistant.tv_keys", "data": {"keys": keys if isinstance(keys, list) else [keys]},
                       "continue_on_error": True}]}]


def tv_cmd(aid, alias, commands, keys, response):
    """Команда-кнопка ТВ: відповідь — лише коли ТВ увімкнений, інакше «вимкнений — пультом»."""
    return auto(aid, alias, commands, "{% if " + TV_ON + " %}" + response + "{% else %}" + TV_OFF_MSG + "{% endif %}", tv_send(keys))
PANEL_BL = "number.panel_ha_screen_brightness"
PANEL_DIM = "number.panel_ha_screen_dim_level"   # яскравість пригашеного екрана (Т83)
PANEL_VOL = "media_player.panel_ha_speaker"
PANEL_NIGHT = "switch.panel_ha_night_mode"
# Т105 (13.11): радіо на панелі — tools/mk_radio.py (script.radio_play / radio_stop), гучність радіо — число панелі
RADIO_VOL = "number.panel_ha_guchnist_radio"
RADIO_STATE = "sensor.panel_ha_radio"
RADIO_SW = "switch.panel_ha_radio"

PL = ("{%- macro pl(n, a, b, c) -%}{%- set d = n % 10 -%}{%- set h = n % 100 -%}"
      "{{ a if (d == 1 and h != 11) else (b if (2 <= d <= 4 and not (12 <= h <= 14)) else c) }}{%- endmacro -%}")
# «1 день 6 годин», «47 хвилин» за кількістю годин (float)
# acc — знахідний відмінок (08.11, Б77): після «вже», «на», «тому» — «вже 1 годину 21 хвилину», «на 1 хвилину» (рід числа —
# у вимовному проході: «одну годину двадцять одну хвилину»)
DUR = (PL + "{%- macro dur(hours, acc=false) -%}{%- set m = (hours | float * 60) | round(0) | int -%}{%- set dd = m // 1440 -%}"
       "{%- set g1 = 'годину' if acc else 'година' -%}{%- set m1 = 'хвилину' if acc else 'хвилина' -%}"
       "{%- if m <= 0 -%}менше хвилини"
       "{%- elif dd > 0 -%}{%- set hh = ((m % 1440) + 30) // 60 -%}{%- if hh == 24 -%}{%- set dd = dd + 1 -%}{%- set hh = 0 -%}{%- endif -%}"
       "{{ dd ~ ' ' ~ pl(dd, 'день', 'дні', 'днів') }}{{ (' ' ~ hh ~ ' ' ~ pl(hh, g1, 'години', 'годин')) if hh > 0 else '' }}"
       "{%- else -%}{%- set hh = m // 60 -%}{%- set mm = m % 60 -%}"
       "{{ (hh ~ ' ' ~ pl(hh, g1, 'години', 'годин')) if hh > 0 else '' }}{{ ' ' if (hh > 0 and mm > 0) else '' }}{{ (mm ~ ' ' ~ pl(mm, m1, 'хвилини', 'хвилин')) if mm > 0 else '' }}"
       "{%- endif -%}{%- endmacro -%}")
# з котрої години (помічник input_datetime, переживає перезапуск HA; tools/mk_since.py) — скільки годин тому
SINCE = ("{%- macro since_h(helper, st) -%}{%- set ts = state_attr(helper, 'timestamp') -%}{%- set lc = as_timestamp(st.last_changed) -%}"
         "{{ (as_timestamp(now()) - (ts if (ts and ts > 946771200 and ts <= lc) else lc)) / 3600 }}{%- endmacro -%}")
# «у четвер о 15:27» / «сьогодні о 15:27» / «завтра о 03:40»
WHEN = ("{%- macro when(ts) -%}{%- set t = as_local(as_datetime(ts)) -%}{%- set d = (t.date() - now().date()).days -%}"
        "{{ ('сьогодні' if d == 0 else ('завтра' if d == 1 else ['у понеділок','у вівторок','у середу','у четвер','у пʼятницю','у суботу','у неділю'][t.weekday()])) }} о {{ t.strftime('%H:%M') }}"
        "{%- endmacro -%}")
PCT = "{{ pl(states('sensor.battery_soc') | int(0), 'відсоток', 'відсотки', 'відсотків') }}"
# градуси зі знаком словами («мінус 2 градуси»), вати
DEG = ("{%- macro deg(t) -%}{%- set n = (t | float(0)) | round(0) | int -%}{{ 'мінус ' if n < 0 else '' }}{{ n | abs }} "
       "{{ pl(n | abs, 'градус', 'градуси', 'градусів') }}{%- endmacro -%}")
# від 1000 Вт — кіловати з комою (08.11: «споживає одна тисяча сімсот… вати» — після «споживає» потрібен був би знахідний «тисячу»)
WATT = ("{%- macro watt(w) -%}{%- set n = (w | float(0)) | round(0) | int | abs -%}"
        "{%- if n >= 1000 -%}{%- set k = (n / 1000) | round(1) -%}{{ (k | int) if k == (k | int) else (k | string).replace('.', ',') }} кВт"
        "{%- else -%}{{ n }} {{ pl(n, 'ват', 'вати', 'ват') }}{%- endif -%}{%- endmacro -%}")
# десяткове число — з комою, щоб голос читав «двадцять чотири кома чотири» як число, а не адресу
NUM = ("{%- macro num(v, d=1) -%}{%- set x = v | float(0) | round(d) -%}"
       "{{ '0' if x == 0 else ((x | int) if x == (x | int) else (x | string).replace('.', ',')) }}{%- endmacro -%}")
MACROS = DUR + WHEN + DEG + WATT + NUM + SINCE
# стан погоди словами
WX = ("{%- set WX = {'clear-night': 'ясно', 'cloudy': 'хмарно', 'fog': 'туман', 'hail': 'град', 'lightning': 'гроза', "
      "'lightning-rainy': 'гроза з дощем', 'partlycloudy': 'мінлива хмарність', 'pouring': 'злива', 'rainy': 'дощ', 'snowy': 'сніг', "
      "'snowy-rainy': 'мокрий сніг', 'sunny': 'сонячно', 'windy': 'вітряно', 'windy-variant': 'вітряно й хмарно', "
      "'exceptional': 'небезпечна погода'} -%}")
# порядкові в називному середнього роду — день місяця («сьогодні восьме листопада»)
ORD_N = ["", "перше", "друге", "третє", "четверте", "пʼяте", "шосте", "сьоме", "восьме", "девʼяте", "десяте", "одинадцяте", "дванадцяте",
         "тринадцяте", "чотирнадцяте", "пʼятнадцяте", "шістнадцяте", "сімнадцяте", "вісімнадцяте", "девʼятнадцяте", "двадцяте"]
ORD_N += ["двадцять " + w for w in ORD_N[1:10]] + ["тридцяте", "тридцять перше"]
DAYS_GEN = ["понеділок", "вівторок", "середу", "четвер", "пʼятницю", "суботу", "неділю"]   # «у …»
MONTHS_GEN = ["січня", "лютого", "березня", "квітня", "травня", "червня", "липня", "серпня", "вересня", "жовтня", "листопада", "грудня"]


# Українська без перемикання (власник 05.11): Speech-to-Phrase української не має (21 мова, є російська) і розпізнає
# лише фрази, яких його навчили. Українські фрази записано російськими літерами так, як вони звучать (і → и, и → ы,
# е → э, є → е, ї → йи, щ → шч, ' → ъ): російська модель чує українську вимову й видає саме цей запис. Синтаксис
# речень ([необов'язкове], (а|б)) лишається. Перевірка — tools/voice_test.py.
HEARD = {}   # почуте слово (транслітом) → правопис, для екрана панелі
HEARD_PHRASES = {"я кэ": "яке"}
TOKEN = re.compile(r"[^\s\[\]()|]+")


def tr(word):
    r = []
    for ch in word.lower().replace("’", "'").replace("ʼ", "'"):
        r.append({"и": "ы", "і": "и", "е": "э", "є": "е", "ї": "йи", "щ": "шч", "ґ": "г", "'": "ъ"}.get(ch, ch))
    return "".join(r)


# Місце числа в українському реченні: «<N>» — ALT_UK, «<NF>» — ALT_UK_T (таймер). Числа підставляються ПІСЛЯ
# транслітерації: до 08.11 каталог клав уже транслітерований ALT_UK усередину uk() — і числа з «і» транслітерувались
# двічі («сім» → «сим» → «сым»): Speech-to-Phrase вчив «сым», а розбір числа його не знав (таймер «на сім хвилин» ставив 5).
NUM_PH = {"\ue000": "ALT_UK", "\ue001": "ALT_UK_T"}


def uk(*phrases):
    out = []
    for ph in phrases:
        if ph.startswith("="):   # уже «як звучить» (ручні варіанти: «я кэ», «тревога»)
            out.append(ph[1:])
            continue
        t = ph.replace("<NF>", "\ue001").replace("<N>", "\ue000").lower().replace("’", "'").replace("ʼ", "'")
        for w in TOKEN.findall(t):
            if w not in NUM_PH:
                HEARD.setdefault(tr(w), w.replace("'", "’"))
        t = TOKEN.sub(lambda m: m.group(0) if m.group(0) in NUM_PH else tr(m.group(0)), t)
        for ph_ch, name in NUM_PH.items():
            if ph_ch in t:
                t = t.replace(ph_ch, globals()[name])
        out.append(t)
    return out


# Числа словами (Speech-to-Phrase не вчить довільне число): 1–100 обома мовами (06.11 власник: «свет 3 принимает как 30» —
# були лише десятки); складені («тридцять п'ять») — сума слів; число — з розпізнаного тексту.
U_RU = ["один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
T_RU = ["десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать"]
D_RU = ["двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто"]
U_UK = ["один", "два", "три", "чотири", "п'ять", "шість", "сім", "вісім", "дев'ять"]
T_UK = ["десять", "одинадцять", "дванадцять", "тринадцять", "чотирнадцять", "п'ятнадцять", "шістнадцять", "сімнадцять", "вісімнадцять", "дев'ятнадцять"]
D_UK = ["двадцять", "тридцять", "сорок", "п'ятдесят", "шістдесят", "сімдесят", "вісімдесят", "дев'яносто"]


def num_words(U, T, D):
    m = {}
    for i, w in enumerate(U): m[w] = i + 1
    for i, w in enumerate(T): m[w] = 10 + i
    for i, w in enumerate(D): m[w] = 20 + i * 10
    m["сто"] = 100
    return m


NUM_RU = num_words(U_RU, T_RU, D_RU)
NUM_UK = {uk(k)[0]: v for k, v in num_words(U_UK, T_UK, D_UK).items()}
# «(один|два|…|сто)» і десятки з одиницями: «(двадцять|…|дев'яносто) [(один|…|дев'ять)]»
ALT_RU = "((" + "|".join(U_RU + T_RU) + "|сто)|(" + "|".join(D_RU) + ") [(" + "|".join(U_RU) + ")])"
ALT_UK = "((" + "|".join(uk(*(U_UK + T_UK))) + "|сто)|(" + "|".join(uk(*D_UK)) + ") [(" + "|".join(uk(*U_UK)) + ")])"
# Таймер (08.11): «на одну хвилину», «на дві хвилини», «двадцять одну хвилину» — жіночий рід. Лише для таймера: для світла,
# екрана й гучності так не кажуть, а зайві слова в переліку чисел — зайва плутанина для Speech-to-Phrase.
U_RU_F = U_RU + ["одну", "две"]
U_UK_F = U_UK + ["одну", "дві"]
ALT_RU_T = "((" + "|".join(U_RU_F + T_RU) + "|сто)|(" + "|".join(D_RU) + ") [(" + "|".join(U_RU_F) + ")])"
ALT_UK_T = "((" + "|".join(uk(*(U_UK_F + T_UK))) + "|сто)|(" + "|".join(uk(*D_UK)) + ") [(" + "|".join(uk(*U_UK_F)) + ")])"


def num_map():
    m = dict(NUM_RU)
    m.update(NUM_UK)
    m.update({"одну": 1, "две": 2, tr("дві"): 2})   # жіночий рід (таймер)
    return m


# число з речення: сума підряд названих числівників («тридцять п'ять» → 35); none — якщо чисел немає
NUM_FROM_SENTENCE = ("{% set m = " + json.dumps(num_map(), ensure_ascii=False) + " %}{% set ns = namespace(v=none, run=false) %}"
                     "{% for w in (trigger.sentence | lower).split() %}{% if w in m %}"
                     "{% set ns.v = (ns.v if (ns.run and ns.v is not none) else 0) + m[w] %}{% set ns.run = true %}{% else %}{% set ns.run = false %}{% endif %}{% endfor %}"
                     # 08.11: число цифрами — так його дає Groq («Hey Jarvis») і набір текстом («свет на 50 процентов»)
                     "{% if ns.v is none %}{% set dg = trigger.sentence | regex_findall('[0-9]+') %}{% if dg %}{% set ns.v = dg[0] | int %}{% endif %}{% endif %}")
# номер каналу: числівники й порядкові («пятый», «двадцать пятый» = 20 + 5; українські — і як чує Speech-to-Phrase, і правописом)
def ch_map():
    m = num_map()
    for i, w in enumerate(ORD_RU):
        m[w] = i + 1
    for i, w in enumerate(ORD_UK):
        m[uk(w)[0]] = i + 1
        m[w.replace("'", "’")] = i + 1
        m[w] = i + 1
    return m


CH_FROM_SENTENCE = NUM_FROM_SENTENCE.replace(json.dumps(num_map(), ensure_ascii=False), json.dumps(ch_map(), ensure_ascii=False), 1)
# Число цифрами (08.11): Speech-to-Phrase дає числа словами, а Groq («Розумний») і набір текстом — цифрами («свет на 50
# процентов» → «Отсутствует объект 50 процентов» від вбудованих намірів HA). Шаблони з {n} — для тексту з цифрами
# (українські — правописом, без транслітерації: їх дає Groq, а не Speech-to-Phrase).
RP, UP = "(процентов|процента|процент)", "(відсотків|відсотки|відсоток)"
DIG_RADIO = {"voice_radio_volume": ["громкость радио [на] {n} " + RP, "громкость радио [на] {n}%", "радио на {n} " + RP, "радио на {n}%",
                                    "гучність радіо [на] {n} " + UP, "гучність радіо [на] {n}%", "радіо на {n} " + UP, "радіо на {n}%"]}
DIG = {   # перевірено hassil: «{n}%» ловить і «50%», і «50 %»; «звук выключи», «громкость побольше» не ловляться
    "voice_light_level": ["свет на {n} " + RP, "свет на {n}%", "(установи|поставь|сделай) яркость [света] на {n} " + RP, "яркость света [на] {n} " + RP,
                          "яркость света [на] {n}%",
                          "світло на {n} " + UP, "світло на {n}%", "(встанови|постав|зроби) яскравість [світла] на {n} " + UP, "яскравість світла [на] {n} " + UP,
                          "яскравість світла [на] {n}%"],
    "voice_screen": ["экран на {n} " + RP, "экран на {n}%", "[установи|поставь|сделай] яркость экрана [на] {n} " + RP, "[установи|поставь|сделай] яркость экрана [на] {n}%",
                     "екран на {n} " + UP, "екран на {n}%", "[встанови|постав|зроби] яскравість екрана [на] {n} " + UP, "[встанови|постав|зроби] яскравість екрана [на] {n}%",
                     # 10.11: «панелі/дисплея» цифрами (текст від Groq)
                     "(панель|дисплей) на {n} " + RP, "(панель|дисплей) на {n}%", "[установи|поставь|сделай] яркость (панели|дисплея) [на] {n} " + RP,
                     "[установи|поставь|сделай] яркость (панели|дисплея) [на] {n}%",
                     "(панель|дисплей) на {n} " + UP, "(панель|дисплей) на {n}%", "[встанови|постав|зроби] яскравість (панелі|дисплея|екрану) [на] {n} " + UP,
                     "[встанови|постав|зроби] яскравість (панелі|дисплея|екрану) [на] {n}%"],
    "voice_screen_dim": ["яркость (ждущего|спящего|дежурного|экономного) режима [экрана|дисплея|панели] [на] {n} " + RP,
                         "яркость (ждущего|спящего|дежурного|экономного) режима [экрана|дисплея|панели] [на] {n}%",
                         "яркость (экрана|дисплея|панели) в (ждущем|спящем|дежурном|экономном) режиме [на] {n} " + RP,
                         "яркость (экрана|дисплея|панели) в (ждущем|спящем|дежурном|экономном) режиме [на] {n}%",
                         "(ждущий|спящий|дежурный) режим [экрана|дисплея|панели] на {n}%",
                         "яркость (пригашенного|приглушенного|затемненного) (экрана|дисплея) [на] {n}%",
                         "яскравість (режиму очікування|чергового режиму|пригашеного екрана|пригашення) [на] {n}%",
                         "яскравість (екрана|дисплея|панелі) (в|у) (режимі очікування|черговому режимі) [на] {n}%",
                         "яскравість (екрана|дисплея|панелі) (в|у) (режимі очікування|черговому режимі) [на] {n} " + UP,
                         "яскравість (режиму очікування|чергового режиму|пригашеного екрана|пригашення) [на] {n} " + UP,
                         "(затемнение|приглушение|пригашение) (экрана|дисплея|панели) [на] {n} " + RP,
                         "(затемнение|приглушение|пригашение) (экрана|дисплея|панели) [на] {n}%",
                         "(пригашення|затемнення) (екрана|дисплея|панелі) [на] {n} " + UP,
                         "(пригашення|затемнення) (екрана|дисплея|панелі) [на] {n}%"],
    "voice_volume": ["громкость [на] {n} " + RP, "громкость [на] {n}%", "звук на {n} " + RP, "звук на {n}%",
                     "гучність [на] {n} " + UP, "гучність [на] {n}%", "звук на {n} " + UP,
                     "громкость панели [на] {n} " + RP, "громкость панели [на] {n}%", "гучність панелі [на] {n} " + UP, "гучність панелі [на] {n}%"],
    # 10.11 23:3x: телевізор — числа цифрами (Groq: «Громкость телевизора на 30.» о 23:03 пішло в гучність панелі)
    "voice_tv_volume": ["(громкость|звук) (телевизора|на телевизоре) [на] {n} " + RP, "(громкость|звук) (телевизора|на телевизоре) [на] {n}[%]",
                        "[сделай] телевизор (громче|погромче|тише|потише) на {n}",
                        "(прибавь|добавь|увеличь|подними|убавь|уменьши|снизь|понизь) (громкость|звук) (телевизора|на телевизоре|у телевизора) на {n}",
                        "(гучність|звук) (телевізора|на телевізорі) [на] {n} " + UP, "(гучність|звук) (телевізора|на телевізорі) [на] {n}[%]",
                        "[зроби] телевізор (гучніше|тихіше) на {n}",
                        "(додай|збільш|збільши|підніми|зменш|зменши|убав|знизь) (гучність|звук) (телевізора|на телевізорі) на {n}"],
    "voice_tv_ch_num": ["[включи|переключи на|поставь|покажи] канал {n}", "[включи|переключи на|поставь|покажи] {n} канал",
                        "[увімкни|перемкни на|постав|покажи] канал {n}", "[увімкни|перемкни на|постав|покажи] {n} канал"],
    # «на 2 часа» — години (шаблон тривалості нижче відрізняє «час/годин» від «полчаса/півгодини»)
    "voice_timer_start": ["[поставь|заведи|включи|установи] таймер на {n} (минут|минуты|минуту|секунд|секунды|секунду|час|часа|часов)",
                          "[постав|заведи|увімкни|встанови] таймер на {n} (хвилин|хвилини|хвилину|секунд|секунди|секунду|годину|години|годин)"],
}

# Вимова (06.11: «часть слов произносится не правильно»): кожна відповідь перед озвучкою — тим самим проходом, що й
# сповіщення (tools/say_pass.py, 08.11): одиниці після чисел словами в потрібній формі, рід числівників перед годиною й
# хвилиною («одна хвилина», «на одну годину» — синтез сам читав «один хвилину»), скорочення, латиниця, знаки; коли
# помічник говорить голосом Лади (цифр не читає) — усі числа словами.
import say_pass
LADA_V = "('Лада' in states('select.panel_ha_assistant') or 'Лада' in states('select.panel_ha_assistant_2'))"


def say(expr_block):
    """Обгорнути відповідь (Jinja-текст) вимовним проходом: текст → змінна say_src_ → прохід → вивід.
    14.11: змінна звалась r — як і відповідь дії в командах («response_variable»: «r» — канали ТВ, станції радіо). Jinja вважає
    ім'я, якому в шаблоні щось присвоюють, місцевим для всього шаблону, тож усередині відповіді «r is defined» було хибним:
    команда виконувалась, а помічник казав «Телевізор не перемкнув канал» / «Не вдалося перемкнути станцію»."""
    return "{% set say_src_ %}" + expr_block + "{% endset %}" + say_pass.jinja("say_src_", LADA_V)


def auto(aid, alias, commands, response, actions=None, remember=True):
    """remember — відповідь зберігається в input_text.last_answer для «повтори» (07.11, власник: «нужна функция повтора
    оповещения, если пользователь не полностью его услышал»); сама команда «повтори» не зберігає."""
    tail = [{"variables": {"answer": say(MACROS + response)}}]
    if remember:
        tail.append({"action": "input_text.set_value", "target": {"entity_id": "input_text.last_answer"},
                     "data": {"value": "{{ answer[:255] }}"}, "continue_on_error": True})
    tail.append({"set_conversation_response": "{{ answer }}"})
    return aid, {"alias": alias, "description": "Голосова команда (Assist: українською й російською; відповідь українською).",
                 "mode": "single", "triggers": [{"trigger": "conversation", "command": commands}],
                 "conditions": [], "actions": (actions or []) + tail}


# 10.11 (власник: «нужны команды для управления самой панелью и ее настройками»): налаштування панелі голосом.
# Слова «більше/менше» — і правописом (текст від Groq), і «як звучить» (Speech-to-Phrase: «збильшы», «тэмнишэ»).
UP_W = ["ярч", "увелич", "прибав", "подн", "добав", "збільш", "збильш", "дода", "підн", "пидн", "яскравіш", "яскравиш",
        "громч", "гучніш", "гучниш", "больш", "більш", "бильш"]
DOWN_W = ["темн", "тэмн", "уменьш", "убав", "сниз", "пониз", "зменш", "змэнш", "зниз", "зныз", "менш", "мэнш", "тиш", "тих", "тыш", "тых"]
J_UP = "(" + " or ".join("'%s' in s" % w for w in UP_W) + ")"
J_DOWN = "(" + " or ".join("'%s' in s" % w for w in DOWN_W) + ")"


def panel_toggle(aid, name, entity, ru_objs, uk_objs, invert=False, off_note="", on_note=""):
    """Пара команд «увімкни/вимкни <що>» для перемикача панелі; invert — перемикач навпаки (Microphone mute)."""
    on_ru = ["(включи|включить|верни|вернуть) " + o for o in ru_objs]
    off_ru = ["(выключи|выключить|отключи|отключить|убери|убрать) " + o for o in ru_objs]
    on_uk = uk(*["(увімкни|увімкнути|ввімкни|поверни) " + o for o in uk_objs])
    off_uk = uk(*["(вимкни|вимкнути|відключи|прибери) " + o for o in uk_objs])
    act_on, act_off = ("switch.turn_off", "switch.turn_on") if invert else ("switch.turn_on", "switch.turn_off")
    return [auto(aid + "_on", "Голос: панель — " + name + " увімкнути", on_ru + on_uk, name + " увімкнено." + on_note,
                 [{"action": act_on, "target": {"entity_id": entity}, "continue_on_error": True}]),
            auto(aid + "_off", "Голос: панель — " + name + " вимкнути", off_ru + off_uk, name + " вимкнено." + off_note,
                 [{"action": act_off, "target": {"entity_id": entity}, "continue_on_error": True}])]


# 10.11 (Т84, власник: «команды включения и выключения оповещения добавить в голосовой ассистент»): озвучка й світлодіод
# сповіщень за видами — вимикачі input_boolean.notify_say_<вид> і notify_led_<вид> (Т81, Т86; сторінка «Панель»)
KINDS = [  # вид, назва в родовому («озвучку …»), російські й українські слова виду (родовий)
    ("grid", "світла й автомата", ["света", "электричества", "автомата"], ["світла", "електрики", "автомата"]),
    ("battery", "батареї", ["батареи", "аккумулятора"], ["батареї", "акумулятора"]),
    ("inverter", "інвертора", ["инвертора"], ["інвертора"]),
    ("washer", "прання", ["стирки", "стиральной машины", "стиралки"], ["прання", "пральної машини", "пралки"]),
    ("hob", "плити", ["плиты"], ["плити"]),
    ("alarm", "тривог", ["тревог", "тревоги", "воздушной тревоги"], ["тривог", "тривоги", "повітряної тривоги"]),
    ("system", "системних сповіщень", ["системы", "сервера"], ["системи", "сервера"]),
    ("reminder", "нагадувань", ["напоминаний"], ["нагадувань"]),
    ("timer", "таймера", ["таймера"], ["таймера"]),
]


def kind_toggles():
    """Для кожного виду: «вимкни/увімкни озвучку <виду>» і «вимкни/увімкни світлодіод для <виду>» (таймер — лише озвучка)."""
    out = []
    for kind, name, ru, ukw in KINDS:
        ro, uo = "(" + "|".join(ru) + ")", "(" + "|".join(ukw) + ")"
        for led in (False, True):
            if led and kind == "timer":
                continue
            ent = "input_boolean.notify_" + ("led_" if led else "say_") + kind
            if led:
                rn = "(мигание|индикатор|светодиод|световые оповещения|световые уведомления)"
                un = "(блимання|індикатор|світлодіод|світлові сповіщення)"
                what = "Світлодіод для " + name
            else:
                rn = "(озвучку|голос|голосовые оповещения|голосовые уведомления|оповещения|уведомления)"
                un = "(озвучку|озвучування|голос|голосові сповіщення|сповіщення|оповіщення)"
                what = "Озвучку " + name
            on_c = ["(включи|включить|верни) " + rn + " [для] " + ro] + uk("(увімкни|ввімкни|поверни) " + un + " [для] " + uo)
            off_c = ["(выключи|выключить|отключи|убери) " + rn + " [для] " + ro] + uk("(вимкни|відключи|прибери) " + un + " [для] " + uo)
            if led:
                off_note = " Голос і Telegram — як були."
                on_note = ""
            elif kind == "timer":
                off_note = " Лишиться дзвінок самої панелі."
                on_note = ""
            else:
                off_note = " Ці сповіщення приходитимуть у Telegram і на екран."
                on_note = ("{{ ' Але загальний звук сповіщень вимкнено — скажіть «увімкни звук».' "
                           "if is_state('input_boolean.notify_voice_panel', 'off') else '' }}")
            aid = "voice_" + ("led_" if led else "say_") + kind
            out.append(auto(aid + "_on", "Голос: " + what.lower() + " увімкнути", on_c, what + " увімкнено." + on_note,
                            [{"action": "input_boolean.turn_on", "target": {"entity_id": ent}}]))
            out.append(auto(aid + "_off", "Голос: " + what.lower() + " вимкнути", off_c, what + " вимкнено." + off_note,
                            [{"action": "input_boolean.turn_off", "target": {"entity_id": ent}}]))
    return out


# 09.11 (Р5): «коли дадуть світло» — графік YASNO (sensor.outage_schedule, outage_next_on/off). Номер черги голосом не
# читаємо («3.1» синтезатор читає як дріб) — «за графіком вашої черги».
OUTAGE_ANSWER = (
    "{% set g = is_state('binary_sensor.grid_available', 'on') %}{% set st = states('sensor.outage_schedule') %}"
    "{% set on_t = states('sensor.outage_next_on') %}{% set off_t = states('sensor.outage_next_off') %}"
    "{% set grp = state_attr('sensor.outage_schedule', 'group') %}"
    "{% if st in ['unknown', 'unavailable', 'немає даних'] %}{{ 'Світла немає' if not g else 'Світло є' }}. Графіка відключень зараз немає — YASNO не відповідає."
    "{% elif st == 'аварійні відключення' %}{{ 'Світла немає' if not g else 'Світло є' }}. У Дніпрі зараз аварійні відключення — графік не діє, тому коли "
    "{{ 'дадуть' if not g else 'вимкнуть' }} світло, невідомо."
    "{% elif not grp %}{{ 'Світла немає' if not g else 'Світло є' }}. Щоб я казав за графіком, виберіть свою чергу на сторінці «Енергія» — «Черга відключень»."
    "{% elif not g %}{% if as_datetime(on_t) %}За графіком вашої черги світло мають дати {{ when(on_t) }}"
    "{{ ', але графік далі ще не оприлюднено' if state_attr('sensor.outage_next_on', 'uncertain') else '' }}."
    "{% else %}Світла немає, хоча за графіком вашої черги зараз відключення не мало бути — схоже, аварійне.{% endif %}"
    # 10.11: і до котрої (кінець того самого проміжку з атрибутів графіка; 24:00 — «до півночі»)
    "{% elif as_datetime(off_t) %}{% set oa = states.sensor.outage_schedule.attributes if states.sensor.outage_schedule is not none else {} %}"
    "{% set hm = as_local(as_datetime(off_t)).strftime('%H:%M') %}{% set ne = namespace(e='') %}"
    "{% for iv in (oa.get('today') or []) + (oa.get('tomorrow') or []) %}{% if iv.startswith(hm ~ '–') and not ne.e %}{% set ne.e = iv.split('–')[1].split(' ')[0] %}{% endif %}{% endfor %}"
    "Світло є. За графіком вашої черги наступне відключення {{ when(off_t) }}"
    "{{ (' до півночі' if ne.e == '24:00' else (' до ' ~ ne.e)) if ne.e else '' }}."
    "{% elif st == 'графік ще не оприлюднено' %}Світло є. Графік відключень на сьогодні ще не оприлюднено."
    "{% else %}Світло є. За графіком вашої черги відключень більше не заплановано.{% endif %}")
# 09.11 (Р5): періоди для «скільки спожили …»
PERIOD_RU = "(вчера|за вчера|позавчера|за позавчера|за неделю|за эту неделю|за последнюю неделю|за прошлую неделю|за месяц|за этот месяц)"
PERIOD_UK = "(вчора|за вчора|позавчора|за позавчора|за тиждень|за цей тиждень|за останній тиждень|за минулий тиждень|за місяць|за цей місяць)"
ENERGY_PERIOD_ACTIONS = [
    {"variables": {
        "q": "{{ trigger.sentence | lower }}",
        # 09.11: українське приходить і транслітом («тыждэнь», «мисяць», «мынулый») — перевіряти обидва записи
        "p": "{% set q = trigger.sentence | lower %}{% if 'позавчер' in q or 'позавчор' in q %}d2{% elif 'вчер' in q or 'вчор' in q %}d1"
             "{% elif 'прошл' in q or 'минул' in q or 'мынул' in q %}pw{% elif 'недел' in q or 'тиж' in q or 'тыж' in q %}w"
             "{% elif 'месяц' in q or 'місяц' in q or 'мисяц' in q %}m{% else %}d1{% endif %}"}},
    {"variables": {
        "t0": "{% set d = now().replace(hour=0, minute=0, second=0, microsecond=0) %}"
              "{{ (d - timedelta(days=1) if p == 'd1' else (d - timedelta(days=2) if p == 'd2' else (d - timedelta(days=6) if p == 'w' else "
              "(d - timedelta(days=d.weekday() + 7) if p == 'pw' else d.replace(day=1))))).isoformat() }}",
        "t1": "{% set d = now().replace(hour=0, minute=0, second=0, microsecond=0) %}"
              "{{ (d if p == 'd1' else (d - timedelta(days=1) if p == 'd2' else (d - timedelta(days=d.weekday()) if p == 'pw' else now()))).isoformat() }}"}},
    {"action": "recorder.get_statistics", "continue_on_error": True, "response_variable": "es",
     "data": {"statistic_ids": ["sensor.house_energy", "sensor.grid_to_home_energy", "sensor.battery_to_home_energy"], "period": "day", "types": ["change"],
              "start_time": "{{ t0 }}", "end_time": "{{ t1 }}"}}]
ENERGY_PERIOD_ANSWER = (
    "{% set S = (es.statistics if es is defined and es and es.statistics is defined else {}) %}"
    "{% set H = S.get('sensor.house_energy', []) %}{% set G = S.get('sensor.grid_to_home_energy', []) %}{% set B = S.get('sensor.battery_to_home_energy', []) %}"
    # 09.11: статистика віддає й добу, що починається рівно на кінці проміжку (до «вчора» додавалось сьогодні) — лише start < t1
    "{% set e1 = as_datetime(t1) %}{% set ns = namespace(h=0, g=0, b=0, n=0) %}"
    "{% for x in H %}{% if x.change is number and as_datetime(x.start) < e1 %}{% set ns.h = ns.h + x.change %}{% set ns.n = ns.n + 1 %}{% endif %}{% endfor %}"
    "{% for x in G %}{% if x.change is number and as_datetime(x.start) < e1 %}{% set ns.g = ns.g + x.change %}{% endif %}{% endfor %}"
    "{% for x in B %}{% if x.change is number and as_datetime(x.start) < e1 %}{% set ns.b = ns.b + x.change %}{% endif %}{% endfor %}"
    "{% set h = ns.h %}{% set g = ns.g %}{% set bt = ns.b %}"
    "{% set lbl = {'d1': 'Вчора', 'd2': 'Позавчора', 'w': 'За останні сім днів', 'pw': 'Минулого тижня', 'm': 'Цього місяця'}[p] %}"
    "{% if H | count == 0 %}Даних про споживання за цей час немає.{% else %}"
    # 09.11: «отдельно от батареи» — з мережі (мережа → дім) і від батареї (батарея → дім), разом = усе
    "{{ lbl }} квартира спожила {{ num(h) }} кВт·год: з мережі {{ num(g) }}, від батареї {{ num(bt) }}."
    "{% if p in ['w', 'pw', 'm'] and ns.n > 1 %} У середньому {{ num(h / ns.n) }} кВт·год на добу.{% endif %}{% endif %}")
# яскравість світла зараз, % (0, якщо вимкнено)
BR = "{% set b = (state_attr('" + LIGHT + "', 'brightness') | int(0) * 100 / 255) | round(0) | int if is_state('" + LIGHT + "', 'on') else 0 %}"
# 08.11: світильник керується через свій концентратор (власник 22:55: «работает на другом концентраторе по другому
# протоколу — не по wifi»); HA бачить концентратор на 192.168.1.124. При відключенні світла 22:21 концентратор перестав
# відповідати разом зі світлом — кажемо саме це, а не «світильник без живлення»
OFFLINE = ("{% if is_state('binary_sensor.grid_available', 'off') %}Світильник у коридорі зараз не на зв'язку: без світла його концентратор не відповідає, тому керувати ним не можу."
           "{% else %}Світильник у коридорі зараз не на зв'язку: його концентратор не відповідає, тому керувати ним не можу.{% endif %}")


def light(aid, alias, commands, action, response):
    """Команда світла: якщо світильник поза мережею — не надсилати й так і сказати; інакше дія, пауза на відповідь
    світильника (Sonoff через хмару — до ~1 с) і відповідь за справжнім станом."""
    avail = "{{ states('" + LIGHT + "') not in ['unavailable', 'unknown'] }}"
    return auto(aid, alias, commands,
                "{% if states('" + LIGHT + "') in ['unavailable', 'unknown'] %}" + OFFLINE + "{% else %}" + response + "{% endif %}",
                [{"if": [{"condition": "template", "value_template": avail}],
                  "then": [dict(action, continue_on_error=True), {"delay": {"milliseconds": 1200}}]}])


# ---------------------------------------------------------------- прогноз по днях і порах доби
# День — зі слова в розпізнаному реченні: сьогодні / завтра / післязавтра / день тижня / вихідні (обома мовами, українські
# — як почуто). Пора доби — з погодинного прогнозу (вранці 8, вдень 14, увечері 20, вночі 2 години).
DAY_WORDS = {"сегодня": 0, "завтра": 1, "послезавтра": 2, "сьогодні": 0, "післязавтра": 2,
             "понедельник": "d0", "вторник": "d1", "среду": "d2", "четверг": "d3", "пятницу": "d4", "субботу": "d5", "воскресенье": "d6",
             "понеділок": "d0", "вівторок": "d1", "середу": "d2", "четвер": "d3", "п'ятницю": "d4", "суботу": "d5", "неділю": "d6",
             "выходные": "we", "вихідні": "we"}
DAY_MAP = {}
for k, v in DAY_WORDS.items():
    DAY_MAP[k] = v
    DAY_MAP[tr(k)] = v
PART_WORDS = {"утром": 8, "днем": 14, "днём": 14, "вечером": 20, "ночью": 2, "вранці": 8, "зранку": 8, "вдень": 14, "удень": 14,
              "увечері": 20, "ввечері": 20, "вночі": 2, "уночі": 2,
              # 08.11: «погода на вечер / на утро / на ночь», «к вечеру», «с утра»; «на ранок / на вечір / на ніч»
              "утро": 8, "утра": 8, "вечер": 20, "вечеру": 20, "ночь": 2, "ранок": 8, "вечір": 20, "ніч": 2}
PART_MAP = {}
for k, v in PART_WORDS.items():
    PART_MAP[k] = v
    PART_MAP[tr(k)] = v

FC_DAILY = [{"action": "weather.get_forecasts", "target": {"entity_id": WEATHER}, "data": {"type": "daily"}, "response_variable": "fc"}]
FC_HOURLY = [{"action": "weather.get_forecasts", "target": {"entity_id": WEATHER}, "data": {"type": "hourly"}, "response_variable": "fh"}]
# швидкість вітру — в одиницях самої погоди (Met.no тут дає м/с)
KMH = "{% set KMH = 3.6 if state_attr('" + WEATHER + "', 'wind_speed_unit') == 'km/h' else 1 %}"
FC_DAY = (WX + KMH + "{% set DM = " + json.dumps(DAY_MAP, ensure_ascii=False) + " %}{% set ns = namespace(days=[]) %}"
          "{% for w in (trigger.sentence | lower).split() %}{% set k = w | regex_replace('[^\\w\\'’]', '') %}"
          "{% if k in DM %}{% set v = DM[k] %}"
          "{% if v == 'we' %}{% set ns.days = ns.days + [(5 - now().weekday()) % 7, (6 - now().weekday()) % 7] %}"
          "{% elif v is string %}{% set ns.days = ns.days + [((v[1:] | int) - now().weekday()) % 7] %}"
          "{% else %}{% set ns.days = ns.days + [v] %}{% endif %}{% endif %}{% endfor %}"
          "{% if not ns.days %}{% set q = trigger.sentence | lower %}"
          # «будет ли дождь» без дня: до 17:00 — сьогодні й завтра, пізніше — завтра; «прогноз» без дня — як і було, завтра
          "{% set ns.days = [0, 1] if (now().hour < 17 and ('дожд' in q or 'дощ' in q or 'снег' in q or 'сніг' in q)) else [1] %}{% endif %}"
          "{% set fl = fc[" + json.dumps(WEATHER) + "].forecast %}{% set out = namespace(t=[]) %}"
          "{% for d in ns.days %}{% set target = (now() + timedelta(days=d)).date() %}{% set hit = namespace(f=none) %}"
          "{% for f in fl %}{% if as_local(as_datetime(f.datetime)).date() == target and hit.f is none %}{% set hit.f = f %}{% endif %}{% endfor %}"
          "{% set name = 'сьогодні' if d == 0 else ('завтра' if d == 1 else ('післязавтра' if d == 2 else '')) %}"
          "{% set wd = ['у понеділок','у вівторок','у середу','у четвер','у пʼятницю','у суботу','у неділю'][target.weekday()] %}"
          "{% if hit.f is none %}{% set out.t = out.t + [(name ~ ', ' if name else '') ~ wd ~ ': прогнозу ще немає.'] %}"
          "{% else %}{% set f = hit.f %}{% set p = f.precipitation | float(0) %}"
          "{% set out.t = out.t + [((name ~ ', ' ~ wd) if name else wd) | capitalize ~ ': ' ~ (WX.get(f.condition) or f.condition) ~ ', вдень ' ~ deg(f.temperature)"
          " ~ (', уночі ' ~ deg(f.templow) if f.templow is defined and f.templow is not none else '')"
          " ~ ((', опади ' ~ num(p) ~ ' мм') if p >= 0.05 else ', без опадів') ~ (', вітер ' ~ (f.wind_speed | float(0) / KMH) | round(0) | int ~ ' м/с' if f.wind_speed is defined else '') ~ '.'] %}"
          "{% endif %}{% endfor %}{{ out.t | join(' ') }}")
FC_PART = (WX + KMH + "{% set DM = " + json.dumps(DAY_MAP, ensure_ascii=False) + " %}{% set PM = " + json.dumps(PART_MAP, ensure_ascii=False) + " %}"
           "{% set ns = namespace(d=none, h=none) %}{% for w in (trigger.sentence | lower).split() %}{% set k = w | regex_replace('[^\\w\\'’]', '') %}"
           "{% if k in DM and DM[k] is number %}{% set ns.d = DM[k] %}{% endif %}{% if k in PM %}{% set ns.h = PM[k] %}{% endif %}{% endfor %}"
           "{% set h = ns.h if ns.h is not none else 14 %}{% set d = ns.d %}"
           "{% if d is none %}{% set d = 1 if now().hour >= h else 0 %}{% endif %}"
           "{% set base = (now() + timedelta(days=d)).replace(hour=h, minute=0, second=0, microsecond=0) %}"
           "{% if h == 2 and d == 0 %}{% set base = base + timedelta(days=1) %}{% endif %}"
           "{% set fl = fh[" + json.dumps(WEATHER) + "].forecast %}{% set hit = namespace(f=none, best=99999) %}"
           "{% for f in fl %}{% set dt = (as_local(as_datetime(f.datetime)) - base).total_seconds() | abs %}{% if dt < hit.best %}{% set hit.best = dt %}{% set hit.f = f %}{% endif %}{% endfor %}"
           "{% set part = {8: 'вранці', 14: 'вдень', 20: 'увечері', 2: 'вночі'}[h] %}"
           "{% set dn = 'сьогодні' if base.date() == now().date() else ('завтра' if (base.date() - now().date()).days == 1 else 'післязавтра') %}"
           "{% if hit.f is none or hit.best > 7200 %}{{ dn | capitalize }} {{ part }}: погодинного прогнозу немає.{% else %}{% set f = hit.f %}"
           "{{ dn | capitalize }} {{ part }}, о {{ as_local(as_datetime(f.datetime)).strftime('%H:%M') }}: {{ WX.get(f.condition) or f.condition }}, {{ deg(f.temperature) }}"
           "{% set p = f.precipitation | float(0) %}{{ (', опади ' ~ num(p) ~ ' мм') if p >= 0.05 else '' }}"
           "{{ (', вітер ' ~ (f.wind_speed | float(0) / KMH) | round(0) | int ~ ' м/с') if f.wind_speed is defined else '' }}.{% endif %}")

DAYS_RU = "(сегодня|завтра|послезавтра|понедельник|вторник|среду|четверг|пятницу|субботу|воскресенье|выходные)"
DAYS_UK = "(сьогодні|завтра|післязавтра|понеділок|вівторок|середу|четвер|п'ятницю|суботу|неділю|вихідні)"
PARTS_RU = "(утром|днем|вечером|ночью)"
PARTS_UK = "(вранці|зранку|вдень|увечері|ввечері|вночі)"

A = [
    # ---------------- погода
    auto("voice_outdoor", "Голос: погода зараз",
         ["какая [сейчас] температура [на улице]", "сколько [сейчас] градусов [на улице]", "холодно [ли] [сейчас] на улице",
          "какая [сейчас] погода [на улице]", "какая погода на дворе", "погода на дворе", "что [там] с погодой", "что на улице", "[скажи] погоду", "погода [сейчас]"] +
         uk("яка [зараз] температура [надворі]", "скільки [зараз] градусів [надворі]", "чи холодно [зараз] надворі",
            "яка [зараз] погода [надворі]", "яка погода на дворі", "що [там] з погодою", "що надворі", "[скажи] погоду", "погода [зараз]"),
         WX + KMH + "{% set t = state_attr('" + WEATHER + "', 'temperature') %}{% if t is number %}"
         "{% set w = WX.get(states('" + WEATHER + "')) %}"
         "Надворі {{ deg(t) }}{{ (', ' ~ w) if w else '' }}, вологість {{ state_attr('" + WEATHER + "', 'humidity') | int(0) }} %"
         "{% set ws = state_attr('" + WEATHER + "', 'wind_speed') %}{{ (', вітер ' ~ (ws | float(0) / KMH) | round(0) | int ~ ' м/с') if ws is number else '' }}."
         "{% else %}Немає даних про погоду.{% endif %}"),
    # кімната — датчик годинника Informer Clock (MQTT, 07.11)
    auto("voice_room", "Голос: температура в кімнаті",
         ["какая температура (в комнате|дома|в квартире)", "сколько градусов (в комнате|дома|в квартире)", "какая [дома] влажность", "температура (в комнате|дома)",
          "тепло [ли] дома", "холодно [ли] дома", "что с воздухом [в комнате]"] +
         uk("яка температура (в кімнаті|вдома|у квартирі)", "скільки градусів (в кімнаті|вдома|у квартирі)", "яка [вдома] вологість", "температура (в кімнаті|вдома)",
            "чи тепло вдома", "чи холодно вдома", "що з повітрям [у кімнаті]"),
         "{% set t = states('sensor.godinnik_aht10_temperature') %}{% set h = states('sensor.godinnik_aht10_humidity') %}"
         "{% if is_number(t) %}У кімнаті {{ deg(t) }}{{ (', вологість ' ~ (h | float | round(0) | int) ~ ' %') if is_number(h) else '' }} — за датчиком годинника."
         "{% else %}Годинник зараз не на зв'язку — температури в кімнаті не знаю.{% endif %}"),
    auto("voice_clock_text", "Голос: показати на годиннику",
         ["покажи на часах (привет|пока|доброе утро|спокойной ночи)", "часы [покажи] (привет|пока|доброе утро|спокойной ночи)"] +
         uk("покажи на годиннику (привіт|бувай|доброго ранку|на добраніч)", "годинник [покажи] (привіт|бувай|доброго ранку|на добраніч)"),
         "Показую на годиннику.",
         [{"action": "text.set_value", "target": {"entity_id": "text.godinnik_display_live_text"},
           "data": {"value": "{% set w = (trigger.sentence | lower | regex_replace('[^\\w\\s]', ' ')).split() %}{{ 'Доброго ранку!' if ('ранку' in w or 'утро' in w or 'утром' in w) else ('На добраніч!' if ('ночи' in w or 'добраніч' in w or 'добранич' in w) else ('Бувай!' if ('пока' in w or 'бувай' in w) else 'Привіт!')) }}"},
           "continue_on_error": True}]),
    # ---------------- таймер (HA timer.taimer_paneli; панель показує лишок у рядку стану й дзвонить на нулі) — 07.11, Т25
    auto("voice_timer_start", "Голос: таймер на N хвилин",
         ["[поставь|заведи|включи|установи] таймер [на] " + ALT_RU_T + " (минут|минуты|минуту)", "таймер " + ALT_RU_T + " (минут|минуты|минуту)",
          "[поставь|заведи|включи] таймер [на] " + ALT_RU_T + " (секунд|секунды|секунду)",
          "[поставь|заведи] таймер [на] (полчаса|час)"] +
         uk("[постав|заведи|увімкни|встанови] таймер [на] <NF> (хвилин|хвилини|хвилину)", "таймер <NF> (хвилин|хвилини|хвилину)",
            "[постав|заведи|увімкни] таймер [на] <NF> (секунд|секунди|секунду)",
            "[постав|заведи] таймер [на] (півгодини|годину)"),
         "{% set s = trigger.sentence | lower %}{% set d = state_attr('timer.taimer_paneli', 'duration') %}"
         "{% set sec = (d.split(':')[0] | int) * 3600 + (d.split(':')[1] | int) * 60 + (d.split(':')[2] | int) if d else 0 %}"
         "{% if sec >= 60 %}Таймер на {{ dur((sec // 60) / 60, true) }}{{ (' ' ~ (sec % 60) ~ ' ' ~ pl(sec % 60, 'секунду', 'секунди', 'секунд')) if sec % 60 else '' }} запущено."
         "{% else %}Таймер на {{ sec }} {{ pl(sec, 'секунду', 'секунди', 'секунд') }} запущено.{% endif %}",
         [{"action": "timer.start", "target": {"entity_id": "timer.taimer_paneli"},
           "data": {"duration": NUM_FROM_SENTENCE + "{% set s = trigger.sentence | lower %}"
                                "{% set half = 'полчас' in s or 'півгод' in s or 'пивгод' in s %}{% set hrs = not half and ('час' in (s | regex_replace('сейчас', '')) or 'годин' in s or 'годын' in s) %}"
                                "{% set n = 30 if half else (ns.v if ns.v is not none else (60 if hrs else 5)) %}"
                                # «на 2 часа» (08.11, число цифрами від Groq) — години; «час» без числа — 60 хвилин
                                "{% set sec = n if ('секунд' in s or 'сэкунд' in s) else (n * 3600 if (hrs and ns.v is not none and not ('минут' in s or 'хвилин' in s or 'хвылын' in s)) else n * 60) %}{{ '%02d:%02d:%02d' % (sec // 3600, sec // 60 % 60, sec % 60) }}"}},
          {"delay": {"milliseconds": 300}}]),
    auto("voice_timer_cancel", "Голос: скасувати таймер",
         ["(отмени|останови|выключи|сбрось|убери) таймер", "таймер (стоп|выключи)"] +
         uk("(скасуй|зупини|вимкни|скинь|прибери) таймер", "таймер (скасувати|стоп|вимкни)"),
         # стан — до скасування (дії йдуть перед відповіддю): інакше завжди «і так не йшов»
         "{% if was == 'idle' %}Таймер і так не йшов.{% else %}Таймер скасовано.{% endif %}",
         [{"variables": {"was": "{{ states('timer.taimer_paneli') }}"}},
          {"action": "timer.cancel", "target": {"entity_id": "timer.taimer_paneli"}, "continue_on_error": True}]),
    auto("voice_timer_left", "Голос: скільки лишилось на таймері",
         ["сколько [времени] осталось [на таймере]", "[что|как] [там] таймер", "таймер сколько осталось"] +
         uk("скільки [часу] лишилось [на таймері]", "скільки залишилось [на таймері]", "[що|як] [там] таймер", "таймер скільки лишилось"),
         "{% set st = states('timer.taimer_paneli') %}{% if st == 'active' %}{% set left = (as_timestamp(state_attr('timer.taimer_paneli', 'finishes_at')) - as_timestamp(now())) | int %}"
         "{% if left >= 600 %}До кінця таймера {{ dur(left / 3600) }}.{% elif left >= 60 %}До кінця таймера {{ left // 60 }} {{ pl(left // 60, 'хвилина', 'хвилини', 'хвилин') }}"
         "{{ (' ' ~ (left % 60) ~ ' ' ~ pl(left % 60, 'секунда', 'секунди', 'секунд')) if left % 60 else '' }}.{% else %}До кінця таймера {{ left }} {{ pl(left, 'секунда', 'секунди', 'секунд') }}.{% endif %}"
         "{% elif st == 'paused' %}Таймер на паузі.{% else %}Таймер не йде.{% endif %}"),
    auto("voice_clock_screen_off", "Голос: екран годинника вимкнути",
         ["(выключи|погаси|отключи) экран часов", "часы экран (выключи|погаси)", "погаси часы",
          # 08.11 власник: «погаси часы — выполнена; включи часы или засвети табло часов — не понимает»
          "(выключи|выключить|погаси|отключи|потуши|выруби) часы", "часы (выключи|погаси|отключи)",
          "(выключи|погаси|отключи|потуши|выруби) (экран|табло|дисплей|подсветку) часов", "(выключи|погаси|отключи) (экран|табло|дисплей|подсветку) на часах",
          "(экран|табло|дисплей) часов (выключи|погаси|отключи)"] +
         uk("(вимкни|погаси) екран годинника", "годинник екран (вимкни|погаси)", "погаси годинник",
            "(вимкни|виключи|погаси|відключи) годинник", "годинник (вимкни|погаси)",
            "(вимкни|виключи|погаси|відключи) (екран|табло|дисплей|підсвітку) годинника", "(екран|табло|дисплей) годинника (вимкни|погаси)"),
         "Екран годинника вимкнено.",
         [{"action": "light.turn_off", "target": {"entity_id": "light.godinnik_display_display"}, "continue_on_error": True}]),
    auto("voice_clock_screen_on", "Голос: екран годинника увімкнути",
         ["(включи|засвети) экран часов", "часы экран (включи|засвети)", "засвети часы",
          "(включи|включить|засвети|зажги|вруби|разбуди) часы", "часы (включи|засвети|зажги)",
          "(включи|засвети|зажги|вруби) (экран|табло|дисплей|подсветку) часов", "(включи|засвети|зажги) (экран|табло|дисплей|подсветку) на часах",
          "(экран|табло|дисплей) часов (включи|засвети|зажги)"] +
         uk("(увімкни|засвіти) екран годинника", "годинник екран (увімкни|засвіти)", "засвіти годинник",
            "(увімкни|ввімкни|включи|засвіти) годинник", "годинник (увімкни|засвіти)",
            "(увімкни|ввімкни|включи|засвіти) (екран|табло|дисплей|підсвітку) годинника", "(екран|табло|дисплей) годинника (увімкни|засвіти)"),
         "Екран годинника увімкнено.",
         [{"action": "light.turn_on", "target": {"entity_id": "light.godinnik_display_display"}, "continue_on_error": True}]),
    # ---------------- повтор (власник 07.11): останнє сповіщення або остання відповідь — що новіше
    auto("voice_repeat", "Голос: повторити",
         ["повтори", "повтори [последнее] (оповещение|сообщение|уведомление)", "[скажи] (ещё|еще) раз", "что ты (сказала|сказал)", "[я] не (расслышал|понял|услышал)", "повтори ответ"] +
         uk("повтори будь ласка", "повтори", "повтори [останнє] (сповіщення|повідомлення)", "[скажи] ще раз", "що ти (сказала|сказав)", "[я] не (розчув|почув|зрозумів)", "повтори відповідь"),
         "{% set a = states.input_text.last_answer %}{% set n = states.input_text.last_notification %}"
         "{% set an = a.state if a is not none and a.state not in ['', 'unknown', 'unavailable'] else '' %}"
         "{% set nn = n.state if n is not none and n.state not in ['', 'unknown', 'unavailable'] else '' %}"
         "{% if nn and (not an or n.last_changed > a.last_changed) %}Повторюю сповіщення. {{ nn }}"
         "{% elif an %}Повторюю. {{ an }}{% else %}Повторити нічого — ні сповіщень, ні відповідей ще не було.{% endif %}",
         remember=False),
    auto("voice_forecast_day", "Голос: прогноз на день",
         ["[какой] прогноз [погоды] [на] " + DAYS_RU, "какая [будет] погода [на] " + DAYS_RU, "что [будет] [по погоде] " + DAYS_RU,
          "погода [на] " + DAYS_RU, "что с погодой [на] " + DAYS_RU, "будет [ли] " + DAYS_RU + " дождь", "прогноз",
          # 09.11 (Р3): без дня — сьогодні й завтра (до 17:00) або завтра; температура на день
          "будет [ли] (дождь|снег) [" + DAYS_RU[1:-1] + "]", "какая [будет] " + DAYS_RU + " (погода|температура)", "какая температура [будет] [на] " + DAYS_RU] +
         uk("[який] прогноз [погоди] [на] " + DAYS_UK, "яка [буде] погода [на] " + DAYS_UK, "що [буде] [з погодою] [на] " + DAYS_UK,
            "погода [на] " + DAYS_UK, "чи буде " + DAYS_UK + " дощ", "прогноз",
            "[чи] буде (дощ|сніг) [" + DAYS_UK[1:-1] + "]", "яка [буде] " + DAYS_UK + " (погода|температура)", "яка температура [буде] [на] " + DAYS_UK),
         FC_DAY, FC_DAILY),
    auto("voice_forecast_part", "Голос: прогноз на пору доби",
         ["какая [будет] погода [сегодня|завтра] " + PARTS_RU, "что [будет] [сегодня|завтра] " + PARTS_RU + " [по погоде]",
          "[сколько] [будет] градусов [сегодня|завтра] " + PARTS_RU, "погода [сегодня|завтра] " + PARTS_RU,
          "[какая] [будет] погода [сегодня|завтра] на (утро|вечер|ночь)", "[какой] прогноз [погоды] [сегодня|завтра] на (утро|вечер|ночь)"] +
         uk("яка [буде] погода [сьогодні|завтра] " + PARTS_UK, "що [буде] [сьогодні|завтра] " + PARTS_UK + " [з погодою]",
            "[скільки] [буде] градусів [сьогодні|завтра] " + PARTS_UK, "погода [сьогодні|завтра] " + PARTS_UK,
            "[яка] [буде] погода [сьогодні|завтра] на (ранок|вечір|ніч)", "[який] прогноз [погоди] [сьогодні|завтра] на (ранок|вечір|ніч)"),
         FC_PART, FC_HOURLY),
    # ---------------- час і дата
    auto("voice_time", "Голос: котра година",
         ["который час", "сколько [сейчас] времени", "скажи время", "[сейчас] [уже] который час", "время"] +
         uk("котра [зараз] година", "скільки [зараз] часу", "скажи час", "яка [зараз] година", "час"),
         "{% set HO = " + json.dumps(say_pass.H_NOM, ensure_ascii=False) + " %}{% set h = now().hour %}{% set m = now().minute %}"
         "{% if h == 0 and m == 0 %}Зараз рівно північ.{% elif m == 0 %}Зараз рівно {{ HO[h] }} година."
         "{% else %}Зараз {{ 'нуль годин' if h == 0 else (HO[h] ~ ' година') }} {{ m }} {{ pl(m, 'хвилина', 'хвилини', 'хвилин') }}.{% endif %}"),
    auto("voice_date", "Голос: яке число",
         ["какое сегодня число", "какой сегодня день [недели]", "какое [сегодня] число [и день]", "сегодня какое число", "какая [сегодня] дата"] +
         uk("яке сьогодні число", "який сьогодні день [тижня]", "яке [сьогодні] число [і день]", "сьогодні яке число", "яка [сьогодні] дата"),
         # 08.11 23:15: «8 листопада» Edge читає «восьмого листопада», а на «яке число» — «восьме листопада»: день — словами
         "{% set d = now() %}{% set ON = " + json.dumps(ORD_N, ensure_ascii=False) + " %}"
         "Сьогодні {{ ['понеділок','вівторок','середа','четвер','пʼятниця','субота','неділя'][d.weekday()] }}, "
         "{{ ON[d.day] }} {{ " + json.dumps(MONTHS_GEN, ensure_ascii=False) + "[d.month - 1] }} {{ d.year }} року."),
    # ---------------- батарея, світло в мережі, споживання
    auto("voice_battery", "Голос: заряд батареї",
         ["сколько [сейчас] заряда", "какой [сейчас] заряд [батареи]", "заряд батареи", "сколько процентов [у] батареи",
          "сколько осталось заряда", "батарея заряжена", "как [там] батарея", "насколько заряжена батарея",
          # 09.11 (Р3, ваші фрази й tools/intent_probe.py): «сколько заряда батареи», «что с батареей», «батарея заряжается»
          "сколько [сейчас] (заряда|заряду) [в|у] (батареи|батарее|аккумулятора)", "что [там] с (батареей|аккумулятором)",
          "батарея заряжается", "заряжается [ли] батарея", "(идет|идёт) [ли] заряд [батареи]", "какой [сейчас] процент [батареи]"] +
         uk("скільки [зараз] заряду", "який [зараз] заряд [батареї]", "заряд батареї", "скільки відсотків [у] батареї",
            "скільки лишилось заряду", "скільки залишилось заряду", "батарея заряджена", "як [там] батарея", "наскільки заряджена батарея",
            "скільки [зараз] (заряду|заряда|зарядов) [в|у] (батареї|батареє|акумулятора)", "що [там] з (батареєю|акумулятором)",
            "батарея заряджається", "чи заряджається батарея", "чи йде заряд [батареї]", "який [зараз] відсоток [батареї]"),
         "Заряд батареї {{ states('sensor.battery_soc') }} " + PCT + ". "
         # 08.11 23:15: «батарея не розряджається», коли вона заряджалась на 944 Вт, — неточно
         "{% if is_state('binary_sensor.grid_available', 'on') %}{% set c = states('sensor.battery_charge_power') | float(0) %}"
         "Світло є{{ (', батарея заряджається — ' ~ watt(c)) if c > 30 else (', батарея заряджена' if states('sensor.battery_soc') | float(0) >= 99 else ', батарея не розряджається') }}."
         "{% else %}Світла немає.{% set r = states('sensor.battery_runtime') %}{% if is_number(r) %} До відключення інвертора приблизно {{ dur(r) }}.{% endif %}{% endif %}"),
    auto("voice_cutoff", "Голос: коли відключиться інвертор",
         ["когда отключится [инвертор|батарея]", "сколько осталось до отключения", "на сколько хватит батареи", "сколько продержится батарея",
          "сколько [еще] осталось работать [от батареи]", "сколько [еще] протянем", "когда сядет батарея", "хватит ли батареи"] +
         uk("коли відключиться [інвертор|батарея]", "коли вимкнеться [інвертор|батарея]", "скільки лишилось до відключення", "на скільки вистачить батареї",
            "скільки протримається батарея", "скільки [ще] пропрацює батарея", "скільки [ще] протягнемо", "коли сяде батарея", "чи вистачить батареї"),
         "{% if is_state('binary_sensor.grid_available', 'on') %}{% set c = states('sensor.battery_charge_power') | float(0) %}"
         "Світло є — інвертор працює від мережі, батарея {{ ('заряджається — ' ~ watt(c)) if c > 30 else ('заряджена' if states('sensor.battery_soc') | float(0) >= 99 else 'не розряджається') }}."
         "{% else %}{% set r = states('sensor.battery_runtime') %}{% set a = states('sensor.battery_cutoff_at') %}"
         "{% if is_number(r) and a not in ['unknown', 'unavailable'] %}До відключення інвертора від батареї приблизно {{ dur(r) }}. Відключиться {{ when(a) }}, "
         "якщо споживання не зміниться — зараз {{ watt(states('sensor.battery_discharge_power_10min')) }}."
         "{% else %}Світла немає, але витрату ще не пораховано — зачекайте кілька хвилин.{% endif %}{% endif %}"),
    auto("voice_grid", "Голос: чи є світло",
         ["есть [ли] [сейчас] свет", "свет есть", "есть [ли] электричество", "что со светом", "дали [ли] свет", "свет дали", "отключили [ли] свет",
          "есть [ли] напряжение [в сети]", "сеть есть",
          # 09.11 (Р3): коли зникло й скільки немає
          "когда (отключили|выключили|пропал|отрубили) свет", "свет (отключили|выключили|пропал)", "сколько [уже] нет света",
          "как давно нет света", "давно [ли] нет света", "[а] света нет", "нет света"] +
         uk("чи є [зараз] світло", "є світло", "світло є", "чи є електрика", "що зі світлом", "шо зі світлом", "чи дали світло", "світло дали",
            "чи вимкнули світло", "чи є напруга [в мережі]", "мережа є",
            "коли (вимкнули|відключили|зникло|пропало) світло", "світло (вимкнули|відключили|зникло|пропало)", "скільки [вже] немає світла",
            "як давно немає світла", "давно немає світла", "[а] світла немає", "немає світла"),
         "{% if is_state('binary_sensor.grid_available', 'on') %}Світло є{% set v = states('sensor.inv_grid_voltage') %}{{ (', напруга в мережі ' ~ (v | float | round(0) | int) ~ ' В') if is_number(v) else '' }}."
         "{% else %}{% set s = since_h('input_datetime.grid_off_since', states.binary_sensor.grid_available) | float(0) %}"
         "Світла немає вже {{ dur(s, true) }}, зникло о {{ (now() - timedelta(hours=s)).strftime('%H:%M') }}. Квартира працює від батареї, заряд {{ states('sensor.battery_soc') }} " + PCT + "."
         "{% set on_t = states('sensor.outage_next_on') %}{% if as_datetime(on_t) %} За графіком світло мають дати {{ when(on_t) }}."
         "{% elif is_state('sensor.outage_schedule', 'аварійні відключення') %} У Дніпрі зараз аварійні відключення.{% endif %}{% endif %}"),
    # 09.11 (Р5): графік відключень YASNO (custom_components/outage_schedule; черга й оператор — сторінка «Енергія»)
    auto("voice_outage", "Голос: коли дадуть світло (графік)",
         ["когда (дадут|включат|будет|появится) свет", "когда свет (дадут|включат|будет)", "[какой] график отключений [света]",
          "[а] по графику (когда свет|свет когда)", "свет по графику", "когда [следующее] отключение [света]", "когда (отключат|выключат) свет",
          "когда свет (отключат|выключат)", "что (по графику|с графиком) [отключений]"] +
         uk("коли (дадуть|увімкнуть|буде|з'явиться) світло", "коли світло (дадуть|увімкнуть|буде)", "[який] графік відключень [світла]",
            "[а] за графіком (коли світло|світло коли)", "світло за графіком", "коли [наступне] відключення [світла]", "коли (вимкнуть|відключать) світло",
            "коли світло (вимкнуть|відключать)", "що (за графіком|з графіком) [відключень]"),
         OUTAGE_ANSWER),
    auto("voice_house", "Голос: споживання квартири",
         ["сколько [сейчас] потребляет (квартира|дом)", "какое [сейчас] потребление", "сколько [сейчас] потребляем", "какая [сейчас] нагрузка",
          "сколько берём из сети", "сколько берем из сети", "какая [сейчас] мощность", "сколько [сейчас] ватт", "сколько жрёт квартира", "сколько жрет квартира"] +
         uk("скільки [зараз] споживає (квартира|будинок|дім|хата)", "скільки [зараз] споживаємо", "скільки беремо з мережі", "яка [зараз] потужність",
            "скільки [зараз] ват", "скільки тягне квартира",
            "=(якэ|я кэ|яка) [зараз] спожывання", "=(якэ|я кэ|яка) [зараз] навантажэння"),
         "{% set h = states('sensor.house_power') %}{% set g = states('sensor.grid_import_power') %}"
         "{% if is_number(h) %}Квартира зараз споживає {{ watt(h) }}"
         "{% if is_number(g) and is_state('binary_sensor.grid_available', 'on') %}, з мережі береться {{ watt(g) }}"
         "{{ ' — частина йде на заряд батареї' if (g | float(0)) > (h | float(0)) + 100 else '' }}{% endif %}."
         "{% set en = states('sensor.house_energy_today') %}{{ (' За сьогодні спожито ' ~ num(en) ~ ' кВт·год.') if is_number(en) else '' }}"
         "{% else %}Автомат на вводі зараз не передає дані — споживання невідоме.{% endif %}"),
    auto("voice_energy_today", "Голос: спожито за сьогодні",
         ["сколько [мы] [сегодня] потребили", "сколько [мы] [сегодня] израсходовали", "расход [электричества] за сегодня", "сколько [сегодня] нагорело",
          "сколько [сегодня] взяли из сети", "сколько [электричества] [мы] сегодня использовали",
          "сколько [мы] потратили (сегодня|за сегодня|за день)", "сколько [мы] (потребили|израсходовали) (сегодня|за сегодня|за день)",
          "сколько [сегодня] (взяли|потратили|потребили) (от|из) батареи [сегодня]", "сколько [сегодня] отдала батарея"] +
         uk("скільки [ми] [сьогодні] спожили", "скільки [ми] (спожили|витратили) (сьогодні|за сьогодні|за день)", "скільки [ми] витратили (сьогодні|за сьогодні|за день)", "скільки [ми] [сьогодні] витратили", "витрата [електрики] за сьогодні", "скільки [сьогодні] нагоріло",
            "скільки [сьогодні] взяли з мережі", "скільки [електрики] [ми] сьогодні використали",
            "скільки [сьогодні] (взяли|витратили|спожили) (з|від) батареї [сьогодні]", "скільки [сьогодні] віддала батарея"),
         # 09.11 (власник: «не только общее потребление но и отдельно от батареи»): з мережі (мережа → дім) і від батареї
         "{% set h = states('sensor.house_energy_today') %}{% set g = states('sensor.grid_to_home_energy_today') %}{% set bt = states('sensor.battery_to_home_energy_today') %}"
         "{% if is_number(h) %}За сьогодні квартира спожила {{ num(h) }} кВт·год"
         "{% if is_number(g) and is_number(bt) %}: з мережі {{ num(g) }}, від батареї {{ num(bt) }}{% endif %}."
         "{% else %}Лічильник за сьогодні ще не рахує.{% endif %}"),
    # 09.11 (Р5): споживання за вчора / позавчора / тиждень / минулий тиждень / місяць — з довгої статистики HA
    # (recorder.get_statistics, лише читання): sensor.house_energy (усе, що спожила квартира: з мережі й від батареї) і
    # sensor.grid_import_energy (лічильник автомата на вводі — узято з мережі, разом із зарядом батареї)
    auto("voice_energy_period", "Голос: спожито за вчора, тиждень, місяць",
         ["сколько [мы] (потребили|израсходовали|потратили|нажгли) " + PERIOD_RU, "сколько (взяли|потратили|потребили) (от|из) батареи " + PERIOD_RU,
          "сколько [энергии] отдала батарея " + PERIOD_RU, "сколько [электричества] [мы] " + PERIOD_RU + " (потребили|израсходовали|потратили)",
          "расход [электричества] " + PERIOD_RU, "сколько [электричества] (ушло|нагорело) " + PERIOD_RU, "какое [было] потребление " + PERIOD_RU] +
         uk("скільки [ми] (спожили|витратили) " + PERIOD_UK, "скільки (взяли|витратили|спожили) (з|від) батареї " + PERIOD_UK,
            "скільки [енергії] віддала батарея " + PERIOD_UK, "скільки [електрики] [ми] " + PERIOD_UK + " (спожили|витратили)",
            "витрата [електрики] " + PERIOD_UK, "скільки [електрики] (пішло|згоріло) " + PERIOD_UK, "яке [було] споживання " + PERIOD_UK),
         ENERGY_PERIOD_ANSWER, ENERGY_PERIOD_ACTIONS),
    auto("voice_battery_volt", "Голос: напруга батареї",
         ["какое напряжение [на] батареи", "напряжение батареи", "какой ток [батареи]", "сколько вольт [на] [батарее]", "ток батареи"] +
         uk("яка напруга [на] батареї", "напруга батареї", "який струм [батареї]", "скільки вольт [на] [батареї]", "струм батареї"),
         "{% set v = states('sensor.inv_battery_voltage') %}{% set i = states('sensor.inv_battery_current') %}{% set p = states('sensor.jk_bms_power') %}"
         "{% if is_number(v) %}Напруга батареї {{ num(v, 2) }} В{% set c = i | float(0) %}"
         "{{ ('' if (c | abs) < 0.05 else ((', струм розряду ' if c < 0 else ', струм заряду ') ~ num(c | abs) ~ ' А')) if is_number(i) else '' }}"
         "{{ (', потужність ' ~ watt(p)) if is_number(p) else '' }}.{% else %}Інвертор зараз не передає дані.{% endif %}"),
    auto("voice_battery_temp", "Голос: температура батареї",
         ["какая температура [у] батареи", "температура батареи", "батарея [не] греется", "не перегрелась [ли] батарея", "как температура батареи"] +
         uk("яка температура [у] батареї", "температура батареї", "батарея [не] гріється", "чи не перегрілась батарея", "як температура батареї"),
         "{% set t1 = states('sensor.jk_bms_temperature_sensor_1') %}{% set t2 = states('sensor.jk_bms_temperature_sensor_2') %}{% set tm = states('sensor.jk_bms_mosfet_temperature') %}"
         "{% if is_number(t1) %}{% set a = t1 | float | round(0) | int %}{% set b = (t2 | float | round(0) | int) if is_number(t2) else a %}"
         "Температура батареї {{ deg(a) if a == b else ('від ' ~ ([a, b] | min) ~ ' до ' ~ ([a, b] | max) ~ ' °C') }}{{ (', а ключів BMS — ' ~ deg(tm)) if is_number(tm) else '' }}."
         "{% else %}Плата BMS зараз не на зв'язку.{% endif %}"),
    auto("voice_bms", "Голос: стан батареї (BMS)",
         ["как [там] бмс", "что с бмс", "состояние батареи", "как [себя] чувствует батарея", "разброс [по] ячейкам", "ячейки батареи", "что с ячейками",
          "как [там] ячейки [батареи]"] +
         uk("як [там] бмс", "що з бмс", "стан батареї", "як [себе] почуває батарея", "розкид [по] комірках", "комірки батареї", "що з комірками",
            "як [там] комірки [батареї]"),
         "{% set v = states('sensor.jk_bms_total_voltage') %}{% if is_number(v) %}{% set d = states('sensor.jk_bms_delta_cell_voltage') | float(0) * 1000 %}"
         "Заряд батареї {{ states('sensor.battery_soc') }} %, напруга {{ num(v, 2) }} В{% set c = states('sensor.jk_bms_current') | float(0) %}"
         "{{ '' if (c | abs) < 0.05 else ((', струм розряду ' if c < 0 else ', струм заряду ') ~ num(c | abs) ~ ' А') }}, різниця напруги комірок {{ d | round(0) | int }} мВ"
         "{{ ', балансування йде' if is_state('binary_sensor.jk_bms_balancing', 'on') else '' }}"
         "{{ ', заряд заборонено' if is_state('switch.jk_bms_charging', 'off') else '' }}{{ ', розряд заборонено' if is_state('switch.jk_bms_discharging', 'off') else '' }}."
         "{% else %}Плата BMS зараз не на зв'язку — заряд оцінюється за напругою: {{ states('sensor.battery_soc') }} %.{% endif %}"),
    auto("voice_inverter", "Голос: інвертор",
         ["что с инвертором", "как [там] инвертор", "от чего [сейчас] работает инвертор", "режим инвертора", "инвертор работает",
          "в каком режиме [работает] инвертор", "от чего [сейчас] работает (квартира|дом)", "от чего [мы] [сейчас] работаем"] +
         uk("що з інвертором", "як [там] інвертор", "від чого [зараз] працює інвертор", "режим інвертора", "інвертор працює",
            "в якому режимі [працює] інвертор", "від чого [зараз] працює (квартира|будинок)", "від чого [ми] [зараз] працюємо"),
         "{% set m = states('sensor.inverter_mode') %}{% set g = states('sensor.inv_grid_voltage') %}{% set v = states('sensor.inv_battery_voltage') %}"
         "{% if states('sensor.inv_battery_voltage') in ['unknown', 'unavailable'] %}Інвертор зараз не передає дані (логер не на зв'язку)."
         "{% else %}Інвертор {{ 'працює від мережі' if is_state('binary_sensor.grid_available', 'on') else 'живить квартиру від батареї' }}"
         "{{ (', напруга мережі ' ~ (g | float | round(0) | int) ~ ' В') if is_number(g) and is_state('binary_sensor.grid_available', 'on') else '' }}"
         ", напруга батареї {{ num(v, 2) }} В"
         # 08.11 23:15: від мережі датчик навантаження інвертора — 0 Вт (квартира йде в обхід), «навантаження нуль ват» вводило в оману
         "{% set ld = states('sensor.inverter_load_power') | float(0) %}"
         "{{ (', навантаження ' ~ watt(ld)) if (ld > 0 or not is_state('binary_sensor.grid_available', 'on')) else '' }}"
         "{% set c = states('sensor.battery_charge_power') | float(0) %}{{ (', батарея заряджається — ' ~ watt(c)) if c > 30 else '' }}.{% endif %}"),
    auto("voice_grid_volt", "Голос: напруга мережі",
         ["какое напряжение в сети", "напряжение [в] сети", "сколько вольт в сети", "какое [сейчас] напряжение"] +
         uk("яка напруга в мережі", "напруга [в] мережі", "скільки вольт у мережі", "яка [зараз] напруга"),
         "{% set g = states('sensor.inv_grid_voltage') %}{% if is_state('binary_sensor.grid_available', 'on') and is_number(g) %}Напруга в мережі {{ g | float | round(0) | int }} В."
         "{% elif not is_state('binary_sensor.grid_available', 'on') %}Світла немає — напруги в мережі немає.{% else %}Інвертор зараз не передає дані.{% endif %}"),
    # ---------------- тривога
    auto("voice_alarm", "Голос: повітряна тривога",
         ["есть [ли] [сейчас] тревога", "какая [сейчас] тревога", "воздушная тревога", "что [сейчас] с тревогой [сейчас]", "тревога [есть]", "когда (закончится|кончится|будет отбой) [тревога|тревоги]",
          "тревога (закончилась|кончилась)", "отбой [ли] [тревоги]", "была [ли] тревога"] +
         uk("чи є [зараз] тривога", "яка [зараз] тривога", "повітряна тривога", "чи є повітряна тривога", "тривога [є]", "що [зараз] з тривогою [зараз]", "чи відбій [тривоги]",
            "коли (закінчиться|скінчиться|буде відбій) [тривога|тривоги]", "тривога (закінчилась|скінчилась)",
            "=(яка|чы е) [зараз] тревога", "=повитряна тревога", "=тревога"),
         "{% set e = 'binary_sensor.m_dnipro_ta_dniprovska_teritorialna_gromada_air' %}{% set s = (now() - states[e].last_changed).total_seconds() / 3600 %}"
         "{% if is_state(e, 'on') %}Увага! У Дніпрі повітряна тривога — триває вже {{ dur(since_h('input_datetime.alarm_air_since', states[e]) | float(0), true) }}."
         "{% elif is_state(e, 'off') %}Тривоги немає{{ (', відбій був ' ~ dur(s, true) ~ ' тому') if s < 12 else '' }}.{% else %}Немає даних про тривогу.{% endif %}"),
    # ---------------- дім одним словом
    auto("voice_summary", "Голос: що в домі",
         ["что [сейчас] дома", "как [там] дела дома", "обстановка [дома]", "доложи [обстановку]", "статус [дома]", "что [там] по дому", "как дела", "что нового"] +
         uk("що [зараз] вдома", "як [там] справи вдома", "обстановка [вдома]", "доповідай", "стан [дому]", "що [там] по дому", "як справи", "що нового"),
         "{% set grid = is_state('binary_sensor.grid_available', 'on') %}"
         "{{ 'Світло є' if grid else 'Світла немає' }}, заряд батареї {{ states('sensor.battery_soc') }} %"
         "{% set r = states('sensor.battery_runtime') %}{{ (', до відключення приблизно ' ~ dur(r)) if (not grid and is_number(r)) else '' }}."
         "{% set h = states('sensor.house_power') %}{{ (' Квартира споживає ' ~ watt(h) ~ '.') if is_number(h) else '' }}"
         " {{ 'Увага, повітряна тривога!' if is_state('binary_sensor.m_dnipro_ta_dniprovska_teritorialna_gromada_air', 'on') else 'Тривоги немає.' }}"
         # 08.11 23:15: недоступний світильник зведення називало «вимкнено»
         "{% set ls = states('" + LIGHT + "') %}{{ ' Світло в коридорі увімкнено.' if ls == 'on' else (' Світло в коридорі вимкнено.' if ls == 'off' else ' Світильник у коридорі не на звʼязку.') }}"
         "{{ ' Пральна машина працює.' if is_state('binary_sensor.washing_machine_status', 'on') else '' }}"
         "{{ ' Плита увімкнена.' if states('sensor.hob_state') not in ['Вимкнена', 'unknown', 'unavailable'] else '' }}"
         "{% set t = state_attr('" + WEATHER + "', 'temperature') %}{{ (' Надворі ' ~ deg(t) ~ '.') if t is number else '' }}"),
    # ---------------- прання, плита, інтернет, телевізор
    auto("voice_washer", "Голос: пральна машина",
         ["что [там] со стиркой", "как [там] стирка", "когда закончится стирка", "стиральная машина", "что [там] с стиральной машиной", "сколько осталось стирать",
          "стирка закончилась", "машинка [уже] постирала", "постирала ли машинка", "(закончила|достирала) ли машинка", "машинка (закончила|достирала)"] +
         uk("що [там] з пранням", "як [там] прання", "коли закінчиться прання", "пральна машина", "що [там] з пральною машиною", "скільки лишилось прати",
            "прання закінчилось", "машинка [вже] випрала", "чи випрала машинка", "чи закінчила машинка", "машинка закінчила"),
         "{% set st = states('sensor.wm_state') %}{% if is_state('binary_sensor.washing_machine_status', 'on') %}"
         "Пральна машина працює, програма «{{ states('sensor.wm_program') }}»{% set rm = states('sensor.washing_machine_remaining_time') %}"
         "{% set e = states('sensor.washing_machine_end_time') %}{{ (', до кінця ' ~ dur((rm | float(0)) / 60)) if is_number(rm) and (rm | float(0)) > 0 else '' }}"
         "{{ (', прання завершиться ' ~ when(e)) if as_datetime(e) else '' }}."
         "{% elif st in ['unknown', 'unavailable', 'Немає зв’язку'] %}Пральна машина не на зв'язку.{% elif st == 'Вимкнена' %}Пральна машина вимкнена."
         "{% elif st == 'Завершено' %}Прання завершено.{% elif st == 'Пауза' %}Пральна машина на паузі."
         "{% else %}Пральна машина зараз не працює, стан — «{{ st | lower }}».{% endif %}"),
    auto("voice_hob", "Голос: плита",
         ["что [там] с плитой", "плита включена", "плита работает", "выключена [ли] плита", "как [там] плита", "кто-то оставил плиту"] +
         uk("що [там] з плитою", "плита увімкнена", "плита працює", "чи вимкнена плита", "як [там] плита", "хтось лишив плиту"),
         "{% set st = states('sensor.hob_state') %}{% if st in ['unknown', 'unavailable'] %}Плита не на зв'язку."
         "{% elif st.startswith('Вимкнена') %}Плита вимкнена{{ ', але поверхня ще гаряча' if is_state('binary_sensor.hob_hot', 'on') else '' }}."
         "{% else %}Плита працює{% set p = states('sensor.hob_program') %}{{ (', програма «' ~ p ~ '»') if p not in ['unknown', 'unavailable', '', 'None'] else '' }}"
         "{% set t = states('sensor.hob_on_time') %}{{ (', уже ' ~ dur((t | float(0)) / 60, true)) if is_number(t) and (t | float(0)) > 0 else '' }}.{% endif %}"),
    auto("voice_internet", "Голос: інтернет",
         ["есть [ли] интернет", "интернет работает", "что с интернетом", "интернет есть", "пропал [ли] интернет"] +
         uk("чи є інтернет", "інтернет працює", "що з інтернетом", "інтернет є", "чи зник інтернет"),
         "{% if is_state('binary_sensor.internet_available', 'on') %}Інтернет є.{% else %}{% set s = (now() - states.binary_sensor.internet_available.last_changed).total_seconds() / 3600 %}"
         "Інтернету немає вже {{ dur(s, true) }} — голос працює без нього (Лада).{% endif %}"),
    auto("voice_tv_on", "Голос: увімкнути телевізор",
         ["включи телевизор", "включить телевизор", "телевизор включи", "врубай телевизор", "вруби телевизор", "включи телик"] +
         uk("увімкни телевізор", "увімкнути телевізор", "телевізор увімкни", "включи телевізор", "ввімкни телевізор"),
         # 10.11 22:48: samsungtv для UE40J6300 вмикання не має (supported_features без TURN_ON; у режимі очікування ТВ поза
         # мережею) — 22:45 «Вмикаю телевізор» було неправдою (ТВ увімкнули пультом). Чесна відповідь замість дії
         "{% if " + TV_ON + " %}Телевізор уже ввімкнено.{% else %}Увімкнути телевізор голосом не можу — "
         "він вмикається лише пультом.{% endif %}",
         []),
    auto("voice_tv_off", "Голос: вимкнути телевізор",
         # 10.11 21:51: Whisper почув «Отключи телевизор» — такої фрази не було, спрацювало штатне HassTurnOff (відповідь
         # російською «Телевизор выключен», власник почув «включен», і turn_off шле ще KEY_POWER) — додано «отключи/выруби»
         ["выключи телевизор", "выключить телевизор", "телевизор выключи", "вырубай телевизор", "отключи телевизор",
          "отключить телевизор", "телевизор отключи", "выруби телевизор", "выключи телик", "отключи телик",
          # 22:13 Groq почув «Виключить телевизор» (суміш) — пішло до мовної моделі: «Телевізор вимкнено» через HassTurnOff
          "виключить телевизор", "виключи телевизор"] +
         uk("вимкни телевізор", "вимкнути телевізор", "телевізор вимкни", "виключи телевізор", "відключи телевізор",
            "відключити телевізор", "вируби телевізор"),
         "{% if " + TV_ON + " %}Вимикаю телевізор.{% else %}Телевізор уже вимкнено.{% endif %}",
         # 10.11 23:5x (власник: «Сетевое выключение телевизора не работает - не верное утверждение - через панель телевизора в ha
         # все работает»): кнопка картки — media_player.turn_off інтеграції samsungtv: KEY_POWEROFF + KEY_POWER і ОДРАЗУ закриття
         # з'єднання з ТВ (bridge.async_power_off → async_close_remote). Голосом раніше йшли окремі кнопки remote.send_command
         # (KEY_POWEROFF чи KEY_POWER) без закриття — ТВ їх підтверджував і не виконував. Тепер голос — той самий turn_off.
         # (Мої «не вимкнувся» 23:34–23:50 — за DLNA-плеєром, а він після вимкнення екрана ще в мережі: ознака хибна)
         [{"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
           "then": [{"action": "media_player.turn_off", "target": {"entity_id": TV}, "continue_on_error": True}]}]),
    # ---------------- телевізор: решта команд (10.11 23:1x, власник: «изучи все действущие команды для управления
    # телевизором и реализуй их - сейчас ни одна команда не работает (проверь и изучи официальнуюю документацию)»).
    # За документацією інтеграції samsungtv (HA 2026.10) і її кодом: гучність числом — UPnP (SetVolume, точно), «гучніше/
    # тихіше» — теж числом через UPnP (кнопки KEY_VOLUP/DOWN дають лише ±1); «без звуку» — UPnP SetMute через DLNA-плеєр
    # того ж ТВ (KEY_MUTE — перемикач); канали — цифри + KEY_ENTER (play_media channel), KEY_CHUP/CHDOWN, KEY_PRECH;
    # джерела — KEY_TV / KEY_HDMI / KEY_SOURCE; меню — KEY_MENU, KEY_CONTENTS (Smart Hub), KEY_INFO, KEY_GUIDE, KEY_CH_LIST;
    # навігація — KEY_UP/DOWN/LEFT/RIGHT/ENTER/RETURN/EXIT; відтворення — KEY_PLAY/PAUSE/STOP. Кожна фраза — з «телевізор»,
    # щоб не плутати з гучністю й звуком самої панелі.
    auto("voice_tv_volume", "Голос: телевізор — гучність",
         ["[сделай] телевизор (громче|погромче|тише|потише) [на " + ALT_RU + "]", "(громче|погромче|тише|потише) телевизор",
          "(прибавь|добавь|увеличь|подними|убавь|уменьши|снизь|понизь) (громкость|звук) (телевизора|на телевизоре|у телевизора|в телевизоре) [на " + ALT_RU + "]",
          "(громкость|звук) (телевизора|на телевизоре) [на] " + ALT_RU + " [процентов]",
          "(громкость|звук) (телевизора|на телевизоре) (больше|меньше|выше|ниже|громче|тише)",
          "(громкость|звук) (телевизора|на телевизоре) на (максимум|минимум)"] +
         uk("[зроби] телевізор (гучніше|тихіше) [на <N>]", "(гучніше|тихіше) телевізор",
            "(додай|збільш|збільши|підніми|зменш|зменши|убав|знизь) (гучність|звук) (телевізора|на телевізорі|у телевізорі) [на <N>]",
            "(гучність|звук) (телевізора|на телевізорі) [на] <N> [відсотків]",
            "(гучність|звук) (телевізора|на телевізорі) (більше|менше|вище|нижче|гучніше|тихіше)",
            "(гучність|звук) (телевізора|на телевізорі) на (максимум|мінімум)"),
         "{% if " + TV_ON + " %}Гучність телевізора {{ target | int }}.{% else %}" + TV_OFF_MSG + "{% endif %}",
         [{"variables": {"target": NUM_FROM_SENTENCE + "{% set s = trigger.sentence | lower %}"
                                    "{% set cur = (state_attr('" + TV + "', 'volume_level') | float(0) * 100) | round(0) | int %}"
                                    "{% set up = " + J_UP + " %}{% set dn = " + J_DOWN + " %}{% set n = ns.v %}"
                                    "{% if 'макс' in s %}{% set t = 100 %}"
                                    "{% elif 'минимум' in s or 'мінімум' in s %}{% set t = 1 %}"
                                    "{% elif n is not none %}{% set t = (cur + n) if up else ((cur - n) if dn else n) %}"
                                    "{% else %}{% set t = (cur + 5) if up else ((cur - 5) if dn else cur) %}{% endif %}"
                                    "{{ [[t, 0] | max, 100] | min }}"}},
          {"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
           "then": [{"action": "media_player.volume_set", "target": {"entity_id": TV}, "data": {"volume_level": "{{ target | float / 100 }}"},
                     "continue_on_error": True}]}]),
    auto("voice_tv_mute", "Голос: телевізор — без звуку",
         ["(выключи|выключив|выключить|отключи|отключив|отключить|убери|выруби) звук (телевизора|на телевизоре|у телевизора|в телевизоре)", "телевизор без звука",
          "(заглуши|приглуши) телевизор", "звук (телевизора|на телевизоре) (выключи|отключи|убери)"] +
         uk("(вимкни|відключи|прибери|вируби) звук (телевізора|на телевізорі|у телевізорі)", "телевізор без звуку",
            "(заглуши|приглуши) телевізор", "звук (телевізора|на телевізорі) (вимкни|відключи|прибери)"),
         "{% if " + TV_ON + " %}Звук телевізора вимкнено.{% else %}" + TV_OFF_MSG + "{% endif %}",
         [{"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
           "then": [{"if": [{"condition": "template", "value_template": "{{ states('" + TV_DLNA + "') not in ['unavailable', 'unknown', 'off'] }}"}],
                     "then": [{"action": "media_player.volume_mute", "target": {"entity_id": TV_DLNA}, "data": {"is_volume_muted": True},
                               "continue_on_error": True}],
                     "else": [{"if": [{"condition": "template", "value_template": "{{ not state_attr('" + TV + "', 'is_volume_muted') }}"}],
                               "then": tv_send("KEY_MUTE")}]}]}]),
    auto("voice_tv_unmute", "Голос: телевізор — повернути звук",
         ["(включи|включив|включить|верни|вруби) звук (телевизора|на телевизоре|у телевизора|в телевизоре)", "звук (телевизора|на телевизоре) (включи|верни)"] +
         uk("(увімкни|ввімкни|поверни) звук (телевізора|на телевізорі|у телевізорі)", "звук (телевізора|на телевізорі) (увімкни|поверни)"),
         "{% if " + TV_ON + " %}Звук телевізора увімкнено.{% else %}" + TV_OFF_MSG + "{% endif %}",
         [{"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
           "then": [{"if": [{"condition": "template", "value_template": "{{ states('" + TV_DLNA + "') not in ['unavailable', 'unknown', 'off'] }}"}],
                     "then": [{"action": "media_player.volume_mute", "target": {"entity_id": TV_DLNA}, "data": {"is_volume_muted": False},
                               "continue_on_error": True}],
                     "else": [{"if": [{"condition": "template", "value_template": "{{ state_attr('" + TV + "', 'is_volume_muted') }}"}],
                               "then": tv_send("KEY_MUTE")}]}]}]),
    auto("voice_tv_ch_up", "Голос: телевізор — наступний канал",
         ["(следующий) канал [на телевизоре]", "(переключи|переключить|смени) канал [на телевизоре]", "канал (вперед|вверх|плюс)",
            "[переключи] на следующий канал"] +
           uk("наступний канал [на телевізорі]", "(перемкни|переключи|зміни) канал [на телевізорі]", "канал (вперед|вгору|плюс)",
              "[перемкни] на наступний канал"),
         "{% if not " + TV_ON + " %}" + TV_OFF_MSG + "{% elif r is defined and r.ok %}Наступний канал: {{ r.channel }}.{% else %}Телевізор не перемкнув канал — спробуйте ще раз.{% endif %}",
         [{"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
           "then": [{"action": "online_assistant.tv_keys", "data": {"keys": ["KEY_CHUP"], "check": "change"},
                     "response_variable": "r", "continue_on_error": True}]}]),
    auto("voice_tv_ch_down", "Голос: телевізор — попередній канал",
         ["предыдущий канал [на телевизоре]", "канал (назад|вниз|минус)", "[переключи] на предыдущий канал"] +
           uk("попередній канал [на телевізорі]", "канал (назад|вниз|мінус)", "[перемкни] на попередній канал"),
         "{% if not " + TV_ON + " %}" + TV_OFF_MSG + "{% elif r is defined and r.ok %}Попередній канал: {{ r.channel }}.{% else %}Телевізор не перемкнув канал — спробуйте ще раз.{% endif %}",
         [{"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
           "then": [{"action": "online_assistant.tv_keys", "data": {"keys": ["KEY_CHDOWN"], "check": "change"},
                     "response_variable": "r", "continue_on_error": True}]}]),
    auto("voice_tv_ch_last", "Голос: телевізор — минулий канал",
         ["(верни|вернись на|вернуться на) (прошлый|прежний) канал", "(прошлый|прежний) канал"] +
           uk("(поверни|повернись на) (минулий|колишній) канал", "(минулий|колишній) канал"),
         "{% if not " + TV_ON + " %}" + TV_OFF_MSG + "{% elif r is defined and r.ok %}Минулий канал: {{ r.channel }}.{% else %}Телевізор не перемкнув канал — спробуйте ще раз.{% endif %}",
         [{"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
           "then": [{"action": "online_assistant.tv_keys", "data": {"keys": ["KEY_PRECH"], "check": "change"},
                     "response_variable": "r", "continue_on_error": True}]}]),
    auto("voice_tv_ch_num", "Голос: телевізор — канал за номером",
         ["(включи|переключи на|поставь|покажи) канал " + ALT_RU, "канал " + ALT_RU,
          "(включи|переключи на|поставь|покажи) " + ALT_RU + " канал",
          "[(включи|переключи на|поставь|покажи)] [(" + "|".join(D_RU) + ")] (" + "|".join(ORD_RU) + ") канал"] +
         uk("(увімкни|перемкни на|постав|покажи) канал <N>", "канал <N>", "(увімкни|перемкни на|постав|покажи) <N> канал",
            "[(увімкни|перемкни на|постав|покажи)] [(" + "|".join(D_UK) + ")] (" + "|".join(ORD_UK) + ") канал"),
         "{% if not " + TV_ON + " %}" + TV_OFF_MSG + "{% elif mode == 'none' %}Не почула номер каналу — скажіть, наприклад, «канал п'ять»."
         "{% elif mode == 'ask' %}{% if r is defined and r.source == 'TV' and r.channel %}Зараз канал {{ r.channel }}."
         "{% elif r is defined and r.source %}Зараз не ефір, а вхід {{ r.source }}.{% else %}Телевізор не відповів.{% endif %}"
         "{% elif r is defined and r.ok %}Канал {{ r.channel }}.{% elif mode == 'num' %}Телевізор не перемкнув на канал {{ ch }}"
         "{% if r is defined and r.channel %} — зараз {{ r.channel }}{% endif %}.{% else %}Телевізор не перемкнув канал — спробуйте ще раз.{% endif %}",
         # 10.11 23:2x: шаблон з {n} (цифри від Groq) ловить і «следующий канал», «наступний канал», «канал вперед» — тож тут
         # і напрямок: без числа, але зі словом «наступний/попередній/минулий» — та сама кнопка, що й в окремих командах
         [{"variables": {"ch": CH_FROM_SENTENCE + "{{ ns.v if ns.v is not none else 0 }}",
                         "mode": "{% set s = trigger.sentence | lower %}{% if 'какой' in s or 'який' in s or 'якый' in s or 'что за' in s %}ask"
                                 "{% elif ch | int > 0 %}num"
                                 "{% elif 'следующ' in s or 'наступ' in s or 'вперед' in s or 'вверх' in s or 'вгор' in s or 'плюс' in s %}up"
                                 "{% elif 'предыдущ' in s or 'попередн' in s or 'попэрэдн' in s or 'назад' in s or 'вниз' in s or 'минус' in s or 'мінус' in s or 'минус' in s %}down"
                                 "{% elif 'прошл' in s or 'прежн' in s or 'минул' in s or 'колишн' in s or 'колышн' in s %}last{% else %}none{% endif %}"}},
          {"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
           "then": [{"choose": [
               {"conditions": [{"condition": "template", "value_template": "{{ mode == 'num' }}"}],
                "sequence": [{"action": "online_assistant.tv_channel", "data": {"number": "{{ ch | int }}"}, "response_variable": "r",
                              "continue_on_error": True}]},
               {"conditions": [{"condition": "template", "value_template": "{{ mode == 'ask' }}"}],
                "sequence": [{"action": "online_assistant.tv_state", "response_variable": "r", "continue_on_error": True}]},
               {"conditions": [{"condition": "template", "value_template": "{{ mode in ['up', 'down', 'last'] }}"}],
                "sequence": [{"action": "online_assistant.tv_keys",
                              "data": {"keys": ["{{ {'up': 'KEY_CHUP', 'down': 'KEY_CHDOWN', 'last': 'KEY_PRECH'}[mode] }}"], "check": "change"},
                              "response_variable": "r", "continue_on_error": True}]}]}]}]),
    # 11.11: джерело — через online_assistant.tv_source (Samsung MainTVAgent2, порт 7677, SetMainTVSource з перевіркою
    # GetCurrentExternalSource; 10.11 23:40 перевірено: HDMI1 → TV). Кнопки KEY_HDMI/KEY_TV ТВ виконує через раз
    auto("voice_tv_src_hdmi", "Голос: телевізор — вхід HDMI",
         ["(включи|переключи [телевизор] на|поставь) (эйч ди эм ай|аш ди эм и|hdmi) [(один|два|три|четыре|1|2|3|4)]",
          "(включи|переключи [телевизор] на|поставь) (приставку|компьютер)",
          "(эйч ди эм ай|аш ди эм и|hdmi) [(один|два|три|четыре|1|2|3|4)] [на телевизоре]",
          "телевизор на (эйч ди эм ай|аш ди эм и|hdmi|приставку|компьютер) [(один|два|три|четыре|1|2|3|4)]",
          "(переключи|поменяй) вход [телевизора] на (эйч ди эм ай|hdmi) [(один|два|три|четыре|1|2|3|4)]",
          # 10.11 23:2x: «Переключи на HDMI.» (Groq, латиницею) ішло у вбудоване «сцена» HA; 23:33 «Переключи на HDMI 2»
          "(увімкни|перемкни [телевізор] на|постав) hdmi [(один|два|три|чотири|1|2|3|4)]"] +
         uk("(увімкни|перемкни [телевізор] на|постав) (ейч ді ем ай|приставку|комп'ютер) [(один|два|три|чотири)]",
            "ейч ді ем ай [(один|два|три|чотири)] [на телевізорі]", "телевізор на (ейч ді ем ай|приставку|комп'ютер)"),
         "{% if not " + TV_ON + " %}" + TV_OFF_MSG + "{% elif r is defined and r.ok %}Перемкнула телевізор на ейч-ді-ем-ай {{ n }}."
         "{% elif r is defined and r.error == 'no_source' %}У телевізора немає входу ейч-ді-ем-ай {{ n }}."
         "{% else %}Не вдалося перемкнути телевізор на ейч-ді-ем-ай {{ n }} — він не відповів.{% endif %}",
         [{"variables": {"n": "{% set s = trigger.sentence | lower %}{% set m = {'один': 1, 'два': 2, 'три': 3, 'четыре': 4, 'чотири': 4, 'чотыры': 4} %}"
                              "{% set ns = namespace(v=1) %}{% for w in s.replace('hdmi', ' ').split() %}{% if w in m %}{% set ns.v = m[w] %}"
                              "{% elif w in ['1', '2', '3', '4'] %}{% set ns.v = w | int %}{% endif %}{% endfor %}{{ ns.v }}"}},
          {"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
           "then": [{"action": "online_assistant.tv_source", "data": {"source": "HDMI{{ n }}"}, "response_variable": "r", "continue_on_error": True}]}]),
    auto("voice_tv_src_tv", "Голос: телевізор — ефірне телебачення",
         ["(включи|переключи [телевизор] на|поставь) (эфир|антенну|телевидение|тюнер|телеканалы|тв|ти ви)",
          "телевизор на (эфир|антенну|телевидение|тюнер|тв)", "(переключи|верни|поменяй) вход [телевизора] на (тв|эфир|телевидение)",
          "вход телевизора (переключи|переключить) на (тв|эфир|телевидение)"] +
         uk("(увімкни|перемкни [телевізор] на|постав) (ефір|антену|телебачення|тюнер|телеканали|тб|те бе)",
            "телевізор на (ефір|антену|телебачення|тюнер|тб)", "(перемкни|поверни) вхід [телевізора] на (тб|ефір|телебачення)"),
         "{% if not " + TV_ON + " %}" + TV_OFF_MSG + "{% elif r is defined and r.ok %}Перемкнула телевізор на ефірне телебачення."
         "{% else %}Не вдалося перемкнути телевізор на ефір — він не відповів.{% endif %}",
         [{"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
           "then": [{"action": "online_assistant.tv_source", "data": {"source": "TV"}, "response_variable": "r", "continue_on_error": True}]}]),
    tv_cmd("voice_tv_src_menu", "Голос: телевізор — вибір джерела",
           ["(источники|источник|выбор источника|список источников) (телевизора|на телевизоре)", "(смени|выбери|поменяй) источник [на телевизоре]"] +
           uk("(джерела|джерело|вибір джерела|список джерел) (телевізора|на телевізорі)", "(зміни|вибери|поміняй) джерело [на телевізорі]"),
           "KEY_SOURCE", "Відкриваю джерела на телевізорі."),
    tv_cmd("voice_tv_menu", "Голос: телевізор — меню",
           ["(открой|покажи) меню (телевизора|на телевизоре)", "меню телевизора", "настройки телевизора"] +
           uk("(відкрий|покажи) меню (телевізора|на телевізорі)", "меню телевізора", "налаштування телевізора"),
           "KEY_MENU", "Відкриваю меню телевізора."),
    tv_cmd("voice_tv_smarthub", "Голос: телевізор — Smart Hub",
           ["(открой|покажи) (смарт хаб|приложения) (телевизора|на телевизоре)", "смарт хаб [на телевизоре]", "(главный|домашний) экран телевизора"] +
           uk("(відкрий|покажи) (смарт хаб|застосунки|додатки) (телевізора|на телевізорі)", "смарт хаб [на телевізорі]", "(головний|домашній) екран телевізора"),
           "KEY_CONTENTS", "Відкриваю смарт хаб."),
    tv_cmd("voice_tv_info", "Голос: телевізор — інформація",
           ["(информация|инфо) (телевизора|на телевизоре)", "что (сейчас) идет [по телевизору|на телевизоре]", "что идет по телевизору"] +
           uk("(інформація|інфо) (телевізора|на телевізорі)", "що зараз іде [по телевізору|на телевізорі]", "що йде по телевізору"),
           "KEY_INFO", "Показую інформацію на телевізорі."),
    tv_cmd("voice_tv_guide", "Голос: телевізор — програма передач",
           ["программа передач [на телевизоре]", "(покажи|открой) (программу передач|телепрограмму|гид) [на телевизоре]", "телепрограмма"] +
           uk("програма передач [на телевізорі]", "(покажи|відкрий) (програму передач|телепрограму) [на телевізорі]", "телепрограма"),
           "KEY_GUIDE", "Відкриваю програму передач."),
    tv_cmd("voice_tv_chlist", "Голос: телевізор — список каналів",
           ["список каналов [на телевизоре]", "(покажи|открой) список каналов"] +
           uk("список каналів [на телевізорі]", "(покажи|відкрий) список каналів"),
           "KEY_CH_LIST", "Відкриваю список каналів."),
    tv_cmd("voice_tv_pause", "Голос: телевізор — пауза",
           ["(поставь|поставить) телевизор на паузу", "пауза (на телевизоре|телевизор)", "телевизор (пауза|на паузу)"] +
           uk("(постав|поставити) телевізор на паузу", "пауза (на телевізорі|телевізор)", "телевізор (пауза|на паузу)"),
           "KEY_PAUSE", "Пауза на телевізорі."),
    tv_cmd("voice_tv_play", "Голос: телевізор — відтворення",
           ["(продолжи|продолжить|воспроизведи|включи воспроизведение) (на телевизоре|телевизор)", "телевизор (продолжи|играй|воспроизведение)"] +
           uk("(продовж|продовжити|відтвори|увімкни відтворення) (на телевізорі|телевізор)", "телевізор (продовж|грай|відтворення)"),
           "KEY_PLAY", "Продовжую на телевізорі."),
    tv_cmd("voice_tv_stop", "Голос: телевізор — зупинити відтворення",
           ["(останови|остановить) (воспроизведение на телевизоре|телевизор)", "телевизор (останови|остановить)"] +
           uk("(зупини|зупинити) (відтворення на телевізорі|телевізор)", "телевізор (зупини|зупинити)"),
           "KEY_STOP", "Зупиняю відтворення на телевізорі."),
    auto("voice_tv_nav", "Голос: телевізор — навігація пультом",
         ["(телевизор|на телевизоре) (вверх|вниз|влево|вправо|ок|окей|выбери|выбрать|назад|выйди|выйти|выход|закрой меню)",
          "(вверх|вниз|влево|вправо|назад) на телевизоре", "(закрой|закрыть) меню (телевизора|на телевизоре)"] +
         uk("(телевізор|на телевізорі) (вгору|вниз|вліво|вправо|ок|окей|вибери|вибрати|назад|вийди|вийти|вихід|закрий меню)",
            "(вгору|вниз|вліво|вправо|назад) на телевізорі", "(закрий|закрити) меню (телевізора|на телевізорі)"),
         "{% if " + TV_ON + " %}Добре.{% else %}" + TV_OFF_MSG + "{% endif %}",
         [{"variables": {"key": "{% set s = trigger.sentence | lower %}"
                                "{{ 'KEY_UP' if ('вверх' in s or 'вгор' in s) else ('KEY_DOWN' if 'вниз' in s else ('KEY_LEFT' if ('влев' in s or 'влів' in s or 'влив' in s) else "
                                "('KEY_RIGHT' if 'вправ' in s else ('KEY_RETURN' if 'назад' in s else ('KEY_EXIT' if ('выйд' in s or 'выйт' in s or 'вийд' in s or 'вийт' in s "
                                "or 'выйды' in s or 'выйты' in s or 'выход' in s or 'вихід' in s or 'выхид' in s or 'закр' in s) else 'KEY_ENTER'))))) }}"}},
          {"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
           "then": [{"action": "online_assistant.tv_keys", "data": {"keys": ["{{ key }}"]}, "continue_on_error": True}]}]),
    auto("voice_tv_status", "Голос: телевізор — стан",
         ["что с телевизором", "телевизор (включен|работает|выключен)", "[а] телевизор включен", "какая громкость (телевизора|на телевизоре)",
          "какой канал [на телевизоре]", "что (включено|показывает) на телевизоре"] +
         uk("що з телевізором", "телевізор (увімкнений|працює|вимкнений)", "[а] телевізор увімкнений", "яка гучність (телевізора|на телевізорі)",
            "який канал [на телевізорі]"),
         "{% if not " + TV_ON + " %}Телевізор вимкнений.{% else %}Телевізор увімкнений"
         "{% if r is defined and r.source %}: {{ 'ефірне телебачення' if r.source == 'TV' else ('вхід ейч-ді-ем-ай ' ~ r.source[4:5] if r.source.startswith('HDMI') else r.source) }}"
         "{% if r.source == 'TV' and r.channel %}, канал {{ r.channel }}{% endif %}{% endif %}"
         "{% if r is defined and r.volume is not none %}, гучність {{ r.volume }}{% endif %}{% if r is defined and r.muted %}, звук вимкнено{% endif %}.{% endif %}",
         [{"if": [{"condition": "template", "value_template": "{{ " + TV_ON + " }}"}],
           "then": [{"action": "online_assistant.tv_state", "response_variable": "r", "continue_on_error": True}]}]),
    auto("voice_tv_help", "Голос: телевізор — що вміє",
         ["(что умеет|команды) телевизор[а]", "как управлять телевизором", "какие команды (для|у) телевизора"] +
         uk("(що вміє|команди) телевізор[а]", "як керувати телевізором", "які команди (для|у) телевізора"),
         "Телевізором можна керувати так: вимкни телевізор; телевізор гучніше або тихіше; гучність телевізора двадцять; вимкни звук "
         "телевізора; наступний або попередній канал; канал п'ять; телевізор на ейч-ді-ем-ай або на ефір; меню, смарт хаб, "
         "програма передач, список каналів; телевізор вгору, вниз, окей, назад, вийди; пауза на телевізорі. Увімкнути — лише пультом."),
    # ---------------- світло в коридорі
    light("voice_light_on", "Голос: увімкнути світло",
          ["включи свет [в коридоре]", "включить свет [в коридоре]", "зажги свет", "свет включи", "дай свет", "врубай свет", "включи лампу", "свет"] +
          uk("увімкни світло [в коридорі]", "ввімкни світло [в коридорі]", "включи світло", "запали світло", "світло увімкни", "дай світло", "увімкни лампу", "світло"),
          {"action": "light.turn_on", "target": {"entity_id": LIGHT}},
          "{% if is_state('" + LIGHT + "', 'on') %}Світло в коридорі увімкнено.{% else %}Світильник не відповів — спробуйте ще раз.{% endif %}"),
    light("voice_light_off", "Голос: вимкнути світло",
          ["выключи свет [в коридоре]", "выключить свет [в коридоре]", "погаси свет", "свет выключи", "вырубай свет", "выключи лампу", "потуши свет",
           "отключи свет [в коридоре]", "отключить свет"] +
          uk("вимкни світло [в коридорі]", "вимкнути світло [в коридорі]", "виключи світло", "погаси світло", "світло вимкни", "вимкни лампу", "загаси світло",
             "відключи світло [в коридорі]"),
          {"action": "light.turn_off", "target": {"entity_id": LIGHT}},
          "{% if is_state('" + LIGHT + "', 'off') %}Світло в коридорі вимкнено.{% else %}Світильник не відповів — спробуйте ще раз.{% endif %}"),
    light("voice_light_up", "Голос: яскравіше",
          ["сделай [свет] [по]ярче", "[по]ярче", "добавь яркости", "прибавь свет", "светлее", "больше света", "свет (ярче|больше|сильнее)", "свет [по]сильнее",
           # 08.11 20:15 (власник: «ярче, темнее… не принимает и не понимает»): «в коридоре» і «яркость» — у всіх формах
           "сделай свет в коридоре [по]ярче", "свет в коридоре (ярче|поярче|сильнее)", "[сделай] [по]ярче свет [в коридоре]",
           "сделай свет (побольше|посильнее|больше|сильнее)", "свет побольше",
           "(добавь|прибавь|увеличь) яркость [света] [в коридоре]", "добавь яркости [в коридоре]", "прибавь свет в коридоре"] +
          uk("зроби світло яскравіше", "яскравіше", "додай яскравості", "додай світла", "світліше", "більше світла", "світло (яскравіше|більше|сильніше)",
             "зроби світло в коридорі яскравіше", "світло в коридорі (яскравіше|сильніше)", "(додай|збільш) яскравість [світла] [в коридорі]",
             "зроби світло (більше|сильніше|світліше)"),
          {"action": "light.turn_on", "target": {"entity_id": LIGHT}, "data": {"brightness_step_pct": 25}},
          BR + "Яскравіше: {{ b }} %."),
    light("voice_light_down", "Голос: тьмяніше",
          ["сделай [свет] [по]темнее", "[по]темнее", "убавь яркость", "приглуши свет", "убавь свет", "меньше света", "тусклее", "свет (меньше|темнее|тусклее|слабее|тише)", "свет [по]слабее",
           "сделай свет в коридоре [по]темнее", "свет в коридоре (темнее|потемнее|слабее|тусклее)", "[сделай] [по]темнее свет [в коридоре]",
           "сделай свет (поменьше|потише|послабее|слабее|тусклее|меньше)", "свет поменьше",
           "(убавь|уменьши|понизь) яркость [света] [в коридоре]", "приглуши свет в коридоре", "убавь свет в коридоре"] +
          uk("зроби світло темніше", "темніше", "зменш яскравість", "приглуши світло", "прибери світла", "менше світла", "тьмяніше", "світло (менше|темніше|тьмяніше|слабше)",
             "зроби світло в коридорі темніше", "світло в коридорі (темніше|тьмяніше|слабше)", "зменш яскравість [світла] [в коридорі]",
             "зроби світло (менше|слабше|тьмяніше)"),
          {"action": "light.turn_on", "target": {"entity_id": LIGHT}, "data": {"brightness_step_pct": -25}},
          BR + "{% if b > 0 %}Тьмяніше: {{ b }} %.{% else %}Світло в коридорі вимкнено.{% endif %}"),
    light("voice_light_level", "Голос: яскравість у відсотках",
          ["[установи|поставь|сделай] яркость [света] [на] " + ALT_RU + " [процентов|процента|процент]", "свет [на] " + ALT_RU + " [процентов|процента|процент]",
           "свет на (максимум|полную)", "[включи] свет на (всю|полную) яркость", "свет на всю", "на (всю|полную) яркость", "свет на минимум", "свет (наполовину|на половину)",
           # 08.11 20:15: «в коридоре», «яркость на максимум», «максимальная/полная яркость»
           "свет в коридоре на (максимум|минимум|полную|всю)", "[включи] свет в коридоре на (всю|полную) яркость", "свет в коридоре наполовину",
           "[поставь|сделай|установи] яркость [света] [в коридоре] на (максимум|минимум)", "яркость [света] [в коридоре] (на максимум|на минимум|максимальная|минимальная)",
           "[сделай|поставь|включи] (максимальную|полную|минимальную) яркость [света] [в коридоре]", "(максимальная|полная|минимальная) яркость [света] [в коридоре]",
           "свет в коридоре [на] " + ALT_RU + " [процентов|процента|процент]"] +
          uk("[встанови|постав|зроби] яскравість [світла] [на] <N> [відсотків|відсотки|відсоток]", "світло [на] <N> [відсотків|відсотки|відсоток]",
             "світло на (максимум|повну)", "[увімкни] світло на (всю|повну) яскравість", "світло на всю", "на (всю|повну) яскравість", "світло на мінімум", "світло (наполовину|на половину)",
             "світло в коридорі на (максимум|мінімум|повну|всю)", "[встанови|постав|зроби] яскравість [світла] [в коридорі] на (максимум|мінімум)",
             "(максимальна|повна|мінімальна) яскравість [світла] [в коридорі]", "[зроби|постав] (максимальну|повну|мінімальну) яскравість [світла] [в коридорі]"),
          {"action": "light.turn_on", "target": {"entity_id": LIGHT},
           "data": {"brightness_pct": NUM_FROM_SENTENCE + "{% set s = trigger.sentence | lower %}"
                                      "{{ 100 if ('макс' in s or 'полн' in s or 'повн' in s or 'всю' in s) else (10 if 'мин' in s or 'мін' in s else (50 if 'напол' in s else (ns.v if ns.v is not none else 50))) }}"}},
          BR + "Яскравість світла {{ b }} %."),
    # ---------------- панель: екран, гучність, нічний режим
    auto("voice_screen", "Голос: яскравість екрана",
         ["[сделай] экран [по]ярче", "[сделай] экран [по]темнее", "экран на " + ALT_RU + " [процентов]", "яркость экрана [на] " + ALT_RU + " [процентов]",
          "экран на (максимум|полную)", "экран на минимум", "яркость экрана [на] (максимум|минимум|полную)",
          # 10.11: «увеличить яркость панели» не бралось
          "[сделай] (панель|дисплей) [по]ярче", "[сделай] (панель|дисплей) [по]темнее",
          "(увеличь|увеличить|прибавь|прибавить|подними|поднять|добавь|добавить) яркость (экрана|панели|дисплея)",
          "(уменьши|уменьшить|убавь|убавить|снизь|снизить|понизь|понизить) яркость (экрана|панели|дисплея)",
          "яркость (панели|дисплея) [на] " + ALT_RU + " [процентов]", "(панель|дисплей) на " + ALT_RU + " [процентов]",
          "(панель|дисплей) на (максимум|минимум|полную)", "яркость (панели|дисплея) [на] (максимум|минимум|полную)",
          "(максимальная|минимальная|полная) яркость (экрана|панели|дисплея)", "[сделай] (максимальную|минимальную|полную) яркость (экрана|панели|дисплея)"] +
         uk("[зроби] екран яскравіше", "[зроби] екран темніше", "екран на <N> [відсотків]", "яскравість екрана [на] <N> [відсотків]",
            "екран на (максимум|повну)", "екран на мінімум", "яскравість екрана [на] (максимум|мінімум|повну)",
            "[зроби] (панель|дисплей) яскравіше", "[зроби] (панель|дисплей) темніше",
            "(збільш|збільши|збільшити|додай|додати|підніми|підняти) яскравість (екрана|екрану|панелі|дисплея)",
            "(зменш|зменши|зменшити|убав|знизь|знизити|понизь) яскравість (екрана|екрану|панелі|дисплея)",
            "яскравість (панелі|дисплея) [на] <N> [відсотків]", "(панель|дисплей) на <N> [відсотків]",
            "(панель|дисплей) на (максимум|мінімум|повну)", "яскравість (панелі|дисплея) [на] (максимум|мінімум|повну)",
            "(максимальна|мінімальна|повна) яскравість (екрана|панелі|дисплея)", "[зроби] (максимальну|мінімальну|повну) яскравість (екрана|панелі|дисплея)"),
         # 10.11: відповідь — з обчисленого значення (стан панелі через канал поза домом оновлюється із запізненням)
         "Яскравість екрана {{ target | int }} %.",
         [{"variables": {"target": NUM_FROM_SENTENCE + "{% set s = trigger.sentence | lower %}{% set cur = states('" + PANEL_BL + "') | int(80) %}"
                             "{{ 100 if ('макс' in s or 'полн' in s or 'повн' in s) else (10 if ('мин' in s or 'мін' in s) else (ns.v if ns.v is not none else "
                             "([cur + 25, 100] | min if " + J_UP + " else ([cur - 25, 10] | max if " + J_DOWN + " else cur)))) }}"}},
          {"action": "number.set_value", "target": {"entity_id": PANEL_BL}, "data": {"value": "{{ target }}"}, "continue_on_error": True}]),
    # 10.11 (Т83, власник: «команду яркость экрана ждущего режима принимает как яркость дисплея в основном режиме»): окремо
    # яскравість пригашеного екрана (number.panel_ha_screen_dim_level — після «Пригашати через» без дотиків)
    auto("voice_screen_dim", "Голос: яскравість пригашеного екрана",
         ["яркость (ждущего|спящего|дежурного|экономного) режима [экрана|дисплея|панели] [на] " + ALT_RU + " [процентов]",
          "яркость (экрана|дисплея|панели) в (ждущем|спящем|дежурном|экономном) режиме [на] " + ALT_RU + " [процентов]",
          "(ждущий|спящий|дежурный|экономный) режим [экрана|дисплея|панели] на " + ALT_RU + " [процентов]",
          "яркость (пригашенного|притушенного|приглушенного|затемненного) (экрана|дисплея) [на] " + ALT_RU + " [процентов]",
          "(затемнение|приглушение|пригашение) (экрана|дисплея|панели) [на] " + ALT_RU + " [процентов]",
          "яркость (ждущего|спящего|дежурного) режима [на] (максимум|минимум|полную)",
          "(какая|скажи) яркость (ждущего|спящего|дежурного) режима"] +
         uk("яскравість (режиму очікування|чергового режиму|пригашеного екрана|пригашеного дисплея|пригашення) [на] <N> [відсотків]",
            "яскравість (екрана|дисплея|панелі) (в|у) (режимі очікування|черговому режимі) [на] <N> [відсотків]",
            "(пригашення|затемнення) (екрана|дисплея|панелі) [на] <N> [відсотків]",
            "(режим очікування|черговий режим) на <N> [відсотків]",
            "(яка|скажи) яскравість (режиму очікування|пригашеного екрана)"),
         "Яскравість пригашеного екрана {{ target | int }} %.",
         [{"variables": {"target": NUM_FROM_SENTENCE + "{% set s = trigger.sentence | lower %}{% set cur = states('" + PANEL_DIM + "') | int(40) %}"
                             "{{ 100 if ('макс' in s or 'полн' in s or 'повн' in s) else (5 if ('мин' in s or 'мін' in s) else "
                             "(ns.v if ns.v is not none else cur)) }}"}},
          {"if": [{"condition": "template", "value_template": "{{ target | int != states('" + PANEL_DIM + "') | int(-1) }}"}],
           "then": [{"action": "number.set_value", "target": {"entity_id": PANEL_DIM}, "data": {"value": "{{ target }}"}, "continue_on_error": True}]}]),
    auto("voice_volume", "Голос: гучність панелі",
         ["[сделай] [по]тише", "[сделай] [по]громче", "громкость [на] " + ALT_RU + " [процентов]", "звук [на] " + ALT_RU + " [процентов]", "говори тише", "говори громче",
          "громкость на (максимум|полную)", "громкость на минимум",
          # 10.11: «увеличь громкость панели», «убавь звук»
          "(увеличь|увеличить|прибавь|прибавить|подними|поднять|добавь|добавить) (громкость|звук) [панели]",
          "(уменьши|уменьшить|убавь|убавить|снизь|снизить|понизь|понизить) (громкость|звук) [панели]",
          "громкость панели [на] " + ALT_RU + " [процентов]", "громкость панели на (максимум|минимум|полную)",
          "(максимальная|минимальная|полная) громкость [панели]", "[сделай] (максимальную|минимальную|полную) громкость [панели]"] +
         uk("[зроби] тихіше", "[зроби] гучніше", "гучність [на] <N> [відсотків]", "звук [на] <N> [відсотків]", "говори тихіше", "говори гучніше",
            "гучність на (максимум|повну)", "гучність на мінімум",
            "(збільш|збільши|збільшити|додай|додати|підніми|підняти) (гучність|звук) [панелі]",
            "(зменш|зменши|зменшити|убав|знизь|знизити|понизь) (гучність|звук) [панелі]",
            "гучність панелі [на] <N> [відсотків]", "гучність панелі на (максимум|мінімум|повну)",
            "(максимальна|мінімальна|повна) гучність [панелі]", "[зроби] (максимальну|мінімальну|повну) гучність [панелі]"),
         "Гучність {{ target | int }} %.",
         # 13.11 (Т105): шаблони з довільним {n} («громкость [на] {n}%») ловлять і «громкость радио 30%», а HA виконує ВСІ команди,
         # що збіглись, — гучність панелі мінялась би разом із гучністю радіо. Про радіо й музику — окрема команда (voice_radio_volume)
         [{"condition": "template", "value_template": "{{ not (trigger.sentence | lower) is search('рад[иі]о|музы|музи') }}"},
          {"variables": {"target": NUM_FROM_SENTENCE + "{% set s = trigger.sentence | lower %}{% set cur = (state_attr('" + PANEL_VOL + "', 'volume_level') | float(0.6) * 100) | round(0) | int %}"
                                    "{{ 100 if ('макс' in s or 'полн' in s or 'повн' in s) else (10 if ('мин' in s or 'мін' in s) else (ns.v if ns.v is not none else "
                                    "([cur + 20, 100] | min if " + J_UP + " else ([cur - 20, 5] | max if " + J_DOWN + " else cur)))) }}"}},
          {"action": "media_player.volume_set", "target": {"entity_id": PANEL_VOL}, "data": {"volume_level": "{{ target | float / 100 }}"},
           "continue_on_error": True}]),
    auto("voice_night_on", "Голос: нічний режим увімкнути",
         ["включи ночной режим", "ночной режим [включи]", "[включи] ночной режим экрана"] + uk("увімкни нічний режим", "нічний режим [увімкни]", "[увімкни] нічний режим екрана"),
         "Нічний режим увімкнено.", [{"action": "switch.turn_on", "target": {"entity_id": PANEL_NIGHT}, "continue_on_error": True}]),
    auto("voice_night_off", "Голос: нічний режим вимкнути",
         ["выключи ночной режим", "ночной режим выключи", "отключи ночной режим"] + uk("вимкни нічний режим", "нічний режим вимкни", "відключи нічний режим"),
         "Нічний режим вимкнено.", [{"action": "switch.turn_off", "target": {"entity_id": PANEL_NIGHT}, "continue_on_error": True}]),
    # ---------------- панель: налаштування голосом (10.11)
    auto("voice_p_screen_on", "Голос: панель — екран увімкнути",
         ["(включи|включить|зажги) экран [панели]", "(включи|включить) (панель|дисплей)"] +
         uk("(увімкни|увімкнути|ввімкни) екран [панелі]", "(увімкни|увімкнути) (панель|дисплей)"),
         "Екран панелі увімкнено.", [{"action": "light.turn_on", "target": {"entity_id": "light.panel_ha_backlight"}, "continue_on_error": True}]),
    auto("voice_p_screen_off", "Голос: панель — екран вимкнути",
         ["(выключи|выключить|погаси|погасить) экран [панели]", "(выключи|выключить|погаси) (панель|дисплей)"] +
         uk("(вимкни|вимкнути|погаси) екран [панелі]", "(вимкни|вимкнути|погаси) (панель|дисплей)"),
         "Екран панелі вимкнено — дотик увімкне його знову.",
         [{"action": "light.turn_off", "target": {"entity_id": "light.panel_ha_backlight"}, "continue_on_error": True}]),
    *panel_toggle("voice_p_touch", "Звук дотиків", "switch.panel_ha_touch_sound",
                  ["звук (касаний|нажатий|кнопок) [на панели]"], ["звук (дотиків|натискань|кнопок) [на панелі]"]),
    *panel_toggle("voice_p_menu_snd", "Звук меню", "switch.panel_ha_menu_sound", ["звук меню"], ["звук меню"]),
    *panel_toggle("voice_p_saver", "Заставку", "switch.panel_ha_screensaver", ["заставку [на панели]"], ["заставку [на панелі]"]),
    *panel_toggle("voice_p_anim", "Анімації", "switch.panel_ha_animations", ["(анимации|анимацию) [на панели]"], ["(анімації|анімацію) [на панелі]"]),
    *panel_toggle("voice_p_led", "Індикатор панелі", "switch.panel_ha_status_led_enabled",
                  ["(индикатор|светодиод) [панели]"], ["(індикатор|світлодіод) [панелі]"]),
    *panel_toggle("voice_p_errors", "Озвучування помилок", "switch.panel_ha_speak_errors",
                  ["(озвучку|озвучивание) ошибок"], ["(озвучку|озвучування) помилок"]),
    *panel_toggle("voice_p_aec", "Шумодав", "switch.panel_ha_chuti_mene_koli_panel_govorit",
                  ["(шумодав|шумоподавление|подавление эха)"], ["(шумодав|придушення луни)"]),
    *panel_toggle("voice_p_stopword", "Команду «стоп» без слова-пробудження", "switch.panel_ha_stop_bez_slova_probudzhennia",
                  ["команду стоп", "стоп без слова"], ["команду стоп", "стоп без слова"]),
    *panel_toggle("voice_p_repeat", "Повтор обірваних сповіщень", "switch.panel_ha_announcement_auto_repeat",
                  ["повтор (оповещений|объявлений)"], ["повтор (сповіщень|оголошень)"]),
    *panel_toggle("voice_p_mic", "Мікрофон панелі", "switch.panel_ha_microphone_mute",
                  ["микрофон [панели]", "прослушивание"], ["мікрофон [панелі]", "прослуховування"], invert=True,
                  off_note=" Увімкнути знову можна кнопкою мікрофона на панелі."),
    *kind_toggles(),
    auto("voice_p_ww_sens", "Голос: панель — чутливість слова-пробудження",
         ["чувствительность [слова] (обычная|средняя|высокая)", "(обычная|средняя|высокая) чувствительность [слова]",
          "[сделай] чувствительность [слова] (обычной|средней|высокой)"] +
         uk("чутливість [слова] (звичайна|середня|висока)", "(звичайна|середня|висока) чутливість [слова]",
            "[зроби] чутливість [слова] (звичайною|середньою|високою)"),
         "Чутливість слова-пробудження — {{ states('select.panel_ha_wake_word_sensitivity') }}.",
         [{"action": "select.select_option", "target": {"entity_id": "select.panel_ha_wake_word_sensitivity"},
           "data": {"option": "{% set s = trigger.sentence | lower %}{{ 'висока' if ('высок' in s or 'висок' in s or 'высок' in s) else "
                              "('середня' if ('средн' in s or 'серед' in s or 'сэрэд' in s) else 'звичайна') }}"},
           "continue_on_error": True}, {"delay": {"milliseconds": 400}}]),
    # 10.11: два слова — «для команд» і «для онлайн-помічника» (Okay Nabu / Hey Jarvis / Hey Mycroft / Alexa)
    auto("voice_p_ww", "Голос: панель — слово для команд",
         ["[отзывайся на] слово (окей набу|эй джарвис|хей джарвис|эй майкрофт|хей майкрофт|алекса)",
          "слово для команд (окей набу|эй джарвис|хей джарвис|эй майкрофт|хей майкрофт|алекса)"] +
         uk("[відгукуйся на] слово (окей набу|гей джарвіс|хей джарвіс|гей майкрофт|хей майкрофт|алекса)",
            "слово для команд (окей набу|гей джарвіс|хей джарвіс|гей майкрофт|хей майкрофт|алекса)"),
         # 13.11 (Т107): назви слів — як їх кажуть українською (латинське «Alexa» голос читав «елексе»)
         "Слово для команд — {{ " + WW_SAY + ".get(states('select.panel_ha_slovo_dlia_komand'), states('select.panel_ha_slovo_dlia_komand')) }}.",
         [{"action": "select.select_option", "target": {"entity_id": "select.panel_ha_slovo_dlia_komand"},
           "data": {"option": "{% set s = trigger.sentence | lower %}{{ 'Hey Jarvis' if ('джарв' in s or 'jarvis' in s) else "
                              "('Hey Mycroft' if ('майкр' in s or 'mycroft' in s) else ('Alexa' if ('алекс' in s or 'alexa' in s) else 'Okay Nabu')) }}"},
           "continue_on_error": True}, {"delay": {"milliseconds": 600}}]),
    auto("voice_p_ww2", "Голос: панель — слово для онлайн-помічника",
         ["(слово для [онлайн] помощника|второе слово|онлайн слово) (окей набу|эй джарвис|хей джарвис|эй майкрофт|хей майкрофт|алекса|нет|никакое)"] +
         uk("(слово для [онлайн] помічника|друге слово|онлайн слово) (окей набу|гей джарвіс|хей джарвіс|гей майкрофт|хей майкрофт|алекса|немає|жодне)"),
         "Слово для онлайн-помічника — {{ " + WW_SAY + ".get(states('select.panel_ha_slovo_dlia_onlain_pomichnika'), states('select.panel_ha_slovo_dlia_onlain_pomichnika')) }}.",
         [{"action": "select.select_option", "target": {"entity_id": "select.panel_ha_slovo_dlia_onlain_pomichnika"},
           "data": {"option": "{% set s = trigger.sentence | lower %}{{ 'Hey Jarvis' if ('джарв' in s or 'jarvis' in s) else "
                              "('Hey Mycroft' if ('майкр' in s or 'mycroft' in s) else ('Alexa' if ('алекс' in s or 'alexa' in s) else "
                              "('Okay Nabu' if ('набу' in s or 'nabu' in s) else 'немає'))) }}"},
           "continue_on_error": True}, {"delay": {"milliseconds": 600}}]),
    auto("voice_p_voice", "Голос: панель — голос помічника",
         ["голос [помощника] (полина|остап|гугл)", "[говори] голосом (полины|остапа|гугла)"] +
         uk("голос [помічника] (поліна|остап|гугл)", "[говори] голосом (поліни|остапа|гугла)"),
         # 13.11 (Т107): «голосом Поліна» → родовий відмінок («голосом Поліни», «голосом Остапа»)
         "Добре, тепер говоритиму голосом {% set v = states('select.panel_ha_assistant_voice') %}"
         "{{ {'Поліна': 'Поліни', 'Остап': 'Остапа', 'Google': 'Гугл'}.get(v, v) }}.",
         [{"action": "select.select_option", "target": {"entity_id": "select.panel_ha_assistant_voice"},
           "data": {"option": "{% set s = trigger.sentence | lower %}{{ 'Остап' if 'остап' in s else ('Google' if ('гугл' in s or 'google' in s) else 'Поліна') }}"},
           "continue_on_error": True}, {"delay": {"milliseconds": 600}}]),
    auto("voice_p_update", "Голос: панель — перевірити оновлення",
         ["проверь обновления [панели]", "есть [ли] обновления [для] панели"] + uk("перевір оновлення [панелі]", "чи є оновлення [для] панелі"),
         "Перевіряю оновлення панелі — якщо є нова прошивка, вона з'явиться в Home Assistant, у розділі «Прошивка».",
         [{"action": "button.press", "target": {"entity_id": "button.panel_ha_pereviriti_onovlennia"}, "continue_on_error": True}]),
    auto("voice_p_restart", "Голос: панель — перезапустити",
         ["(перезапусти|перезагрузи) панель"] + uk("(перезапусти|перезавантаж) панель"),
         "Перезапускаю панель — хвилину вона буде без зв'язку.",
         # відповідь має прозвучати до перезапуску — сам перезапуск через 8 с (скрипт panel_restart_soon)
         [{"action": "script.turn_on", "target": {"entity_id": "script.panel_restart_soon"}, "continue_on_error": True}]),
    # ---------------- розмова
    # 09.11 (Р5): нагадування. Довільний текст після «нагадай/напомни» Speech-to-Phrase не вивчить — ці речення з {rest} бере
    # Groq (stt.py: почув «нагадай» — текст Groq); час розбирає online_assistant.reminder_parse (remind.py), пункт — у список
    # «Нагадування» (tools/mk_reminders.py), у свій час — голос на панелі й Telegram. Часу немає («нагадай, яке сьогодні число»)
    # — відповідаю на решту фрази як на звичайне питання.
    ("voice_remind_add", {"alias": "Голос: нагадай", "description": "Голосова команда: нагадування з текстом у список «Нагадування».",
                          "mode": "single", "triggers": [{"trigger": "conversation", "command": [
                              "напомни [мне] {rest}", "напомнить [мне] {rest}", "(поставь|создай|сделай) напоминание {rest}",
                              "нагадай [мені] {rest}", "нагадати [мені] {rest}", "(постав|створи|зроби) нагадування {rest}"]}],
                          "conditions": [], "actions": [
        {"action": "online_assistant.reminder_parse", "data": {"text": "{{ trigger.slots.rest | default('') }}"},
         "response_variable": "rm", "continue_on_error": True},
        {"if": [{"condition": "template", "value_template": "{{ rm is defined and rm.ok }}"}],
         "then": [{"action": "todo.add_item", "target": {"entity_id": "todo.nagaduvannia"},
                   "data": {"item": "{{ rm.what if rm.what else 'Нагадування' }}", "due_datetime": "{{ rm.due }}"}}],
         # часу не зрозумів: якщо у фразі є ознаки часу («через», «хвилин», цифри) — підказка (09.11: «через полторы минуты»
         # пішло в модель, і та відповіла «система не підтримує таймери»); інакше — це питання («нагадай, яке сьогодні число»)
         "else": [{"if": [{"condition": "template", "value_template":
                           "{{ not ((trigger.slots.rest | default('') | lower) is search('через|хвилин|хвилину|минут|годин|час|секунд|завтра|[0-9]')) }}"}],
                   "then": [{"action": "conversation.process", "data": {"text": "{{ trigger.slots.rest | default('') }}", "language": "ru",
                                                                        "agent_id": "conversation.onlain_pomichnik"},
                             "response_variable": "cr", "continue_on_error": True}]}]},
        {"variables": {"answer": say(MACROS +
            "{% if rm is defined and rm.ok %}{% set d = as_datetime(rm.due) %}{% set h = (d - now()).total_seconds() / 3600 %}"
            # менше 2 хв — секундами, до 5 с («полторы минуты» → «дев'яносто секунд», а не «одну хвилину»)
            "{% set sc = (((d - now()).total_seconds() + 2.5) // 5 * 5) | int %}"
            "Добре, нагадаю {{ ('через ' ~ sc ~ ' ' ~ pl(sc, 'секунду', 'секунди', 'секунд')) if sc < 120 else (('через ' ~ dur(h, true)) if h < 1 else when(rm.due)) }}"
            "{{ (': ' ~ rm.what) if rm.what else '' }}."
            "{% elif cr is defined and cr.response is defined and cr.response.response_type != 'error' and cr.response.speech.plain.speech %}"
            "{{ cr.response.speech.plain.speech }}"
            "{% else %}Не зрозумів, коли нагадати. Скажіть, наприклад: «нагадай через десять хвилин зняти чайник» або «нагадай о шостій вечора подзвонити».{% endif %}")}},
        {"set_conversation_response": "{{ answer }}"}]}),
    auto("voice_remind_list", "Голос: які нагадування",
         ["какие [есть] напоминания", "что [ты] [должен] [мне] напомнить", "[мои] напоминания", "есть [ли] напоминания"] +
         uk("які [є] нагадування", "що [ти] [маєш] [мені] нагадати", "[мої] нагадування", "чи є нагадування"),
         "{% set its = (td['todo.nagaduvannia']['items'] if td is defined and td else []) | selectattr('due', 'defined') | list %}"
         "{% if its | count == 0 %}Нагадувань немає.{% else %}{{ 'Нагадування' if its | count > 1 else 'Одне нагадування' }}: "
         "{% for i in its | sort(attribute='due') %}{{ when(i.due) if 'T' in (i.due | string) else i.due }} — {{ i.summary }}{{ '; ' if not loop.last else '.' }}{% endfor %}{% endif %}",
         [{"action": "todo.get_items", "target": {"entity_id": "todo.nagaduvannia"}, "data": {"status": "needs_action"},
           "response_variable": "td", "continue_on_error": True}], remember=False),
    auto("voice_remind_cancel", "Голос: скасувати нагадування",
         ["(отмени|удали|убери|сбрось) [все] напоминания", "напоминания (отмени|удали)", "отмени напоминание"] +
         uk("(скасуй|видали|прибери) [усі|всі] нагадування", "нагадування (скасуй|видали)"),
         "{{ 'Нагадувань і так немає.' if n == 0 else ('Скасовано нагадувань: ' ~ n ~ '.') }}",
         [{"action": "todo.get_items", "target": {"entity_id": "todo.nagaduvannia"}, "data": {"status": "needs_action"},
           "response_variable": "td", "continue_on_error": True},
          {"variables": {"uids": "{{ (td['todo.nagaduvannia']['items'] if td is defined and td else []) | map(attribute='uid') | list }}",
                         "n": "{{ (td['todo.nagaduvannia']['items'] if td is defined and td else []) | count }}"}},
          {"if": [{"condition": "template", "value_template": "{{ n | int(0) > 0 }}"}],
           "then": [{"action": "todo.remove_item", "target": {"entity_id": "todo.nagaduvannia"}, "data": {"item": "{{ uids }}"},
                     "continue_on_error": True}]}]),
    # 09.11 (Р5): сторінка панелі голосом — дія прошивки show_page (esphome.ha_panel_show_page, з прошивки 09.11)
    auto("voice_panel_page", "Голос: показати сторінку на панелі",
         ["покажи (потребление|статистику|расход|прогноз|погоду|батарею|энергию|бмс) [на панели|на экране]",
          "открой (потребление|статистику|прогноз|батарею|энергию) [на панели|на экране]"] +
         uk("покажи (споживання|статистику|витрату|прогноз|погоду|батарею|енергію|бмс) [на панелі|на екрані]",
            "відкрий (споживання|статистику|прогноз|батарею|енергію) [на панелі|на екрані]"),
         # дія show_page — з прошивки панелі 09.11 09:33; на старішій — чесно сказати
         "{% if (state_attr('update.panel_ha_proshivka', 'installed_version') or '') < '2026-11-09 09:3' %}Це з'явиться після оновлення прошивки панелі."
         "{% elif pg is defined and pg | int(-1) >= 0 %}Показую на панелі.{% else %}Не знаю такої сторінки.{% endif %}",
         [{"variables": {"pg": "{% set q = trigger.sentence | lower %}"
                               "{{ 12 if ('потребл' in q or 'спожив' in q or 'статист' in q or 'расход' in q or 'витрат' in q or 'спожыв' in q or 'статыст' in q or 'вытрат' in q)"
                               " else (10 if ('прогноз' in q or 'погод' in q) else (1 if ('батаре' in q or 'бмс' in q) else (0 if ('энерг' in q or 'енерг' in q or 'энэрг' in q) else -1))) }}"}},
          {"if": [{"condition": "template", "value_template": "{{ pg | int(-1) >= 0 and (state_attr('update.panel_ha_proshivka', 'installed_version') or '') >= '2026-11-09 09:3' }}"}],
           "then": [{"action": "esphome.ha_panel_show_page", "data": {"page": "{{ pg | int }}"}, "continue_on_error": True}]}],
         remember=False),
    # 09.11 (Р3; ваш запис «Закройся!»): закрити розмову без відповіді — порожня відповідь, конвеєр не синтезує звуку й
    # панель одразу закриває вікно (перевірено: «отмена» → intent-end без мови → run-end). «Повтори» це не зберігає.
    # 10.11 (власник: «добавь команду для остановки голоса — стоп, остановись, замолчи, тишина»): зупинити те, що панель
    # зараз каже (оголошення, відповідь), і закрити розмову без відповіді. Слово-пробудження саме перериває мову панелі
    # (і панель це рахує своєю зупинкою — без повтору оголошення), а media_stop — про всяк випадок.
    ("voice_close", {"alias": "Голос: стоп (тиша)", "description": "Голосова команда: зупинити мову панелі й закрити розмову без відповіді.",
                     "mode": "single", "triggers": [{"trigger": "conversation", "command":
                         ["закройся", "замолчи", "помолчи", "хватит", "стоп", "не надо", "остановись", "тишина", "перестань",
                          "прекрати", "не говори", "стоп стоп",
                          # 10.11 (Т82, власник: «команды - тишина, замолкни, замолчи, принимает не всегда»)
                          "замолкни", "умолкни", "заткнись", "хватит говорить", "прекрати говорить", "перестань говорить", "достаточно",
                          "(замолчи|замолкни|помолчи) пожалуйста", "тишина пожалуйста", "хватит уже", "всё хватит",
                          # Т88 (власник: «добавь другие возможные и на украинском языке тоже»)
                          "тихо", "молчи", "замолчите", "замолкните", "помолчите", "довольно", "хватит болтать", "не болтай",
                          "отставить", "отбой", "отмена", "стоп хватит", "перестань пожалуйста", "прекрати пожалуйста",
                          "замолчи уже", "выключи голос", "не надо говорить"] +
                         # без коротких «всё», «тихо», «ничего»: Speech-to-Phrase зводить нечітку мову до найближчої фрази
                         uk("закрийся", "замовкни", "помовч", "досить", "відміна", "не треба", "стоп", "зупинись", "тиша",
                            "припини", "перестань", "не говори",
                            "замовчи", "годі", "годі вже", "досить говорити", "припини говорити", "заткнися", "(замовкни|помовч) будь ласка",
                            "тиша будь ласка",
                            "тихо", "мовчи", "замовчіть", "замовкніть", "помовчіть", "годі балакати", "не балакай", "досить уже",
                            "відбій", "скасуй", "зупинися", "припиніть", "перестаньте", "стоп досить", "вимкни голос", "не треба говорити",
                            "замовкни вже")}],
                     "conditions": [], "actions": PANEL_HUSH + [
                         {"set_conversation_response": ""}]}),
    # 10.11 (власник: «для выключения звука оповещений — выключи звук и для включения — включи звук»): озвучення сповіщень
    # на панелі (input_boolean.notify_voice_panel; Telegram і екран лишаються); нагадування теж мовчать (tools/mk_reminders.py)
    auto("voice_announce_off", "Голос: вимкнути звук сповіщень",
         ["(выключи|отключи|убери) звук [оповещений|уведомлений|сообщений]", "звук (выключи|отключи)", "(выключи|отключи) оповещения",
          "без звука"] +
         uk("(вимкни|відключи|прибери) звук [сповіщень|оповіщень|повідомлень]", "звук (вимкни|відключи)", "(вимкни|відключи) сповіщення",
            "без звуку"),
         "Звук сповіщень вимкнено: вони приходитимуть у Telegram і на екран. Увімкнути — «увімкни звук».",
         [{"action": "input_boolean.turn_off", "target": {"entity_id": "input_boolean.notify_voice_panel"}}] + PANEL_HUSH),
    auto("voice_announce_on", "Голос: увімкнути звук сповіщень",
         ["(включи|верни) звук [оповещений|уведомлений|сообщений]", "звук (включи|верни)", "включи оповещения"] +
         uk("(увімкни|ввімкни|поверни) звук [сповіщень|оповіщень|повідомлень]", "звук (увімкни|поверни)", "увімкни сповіщення"),
         "Звук сповіщень увімкнено.{% set f = states('input_datetime.notify_voice_from')[:5] %}{% set u = states('input_datetime.notify_voice_until')[:5] %}"
         "{% set hm = now().strftime('%H:%M') %}{{ (' Зараз нічні години — до ' ~ f ~ ' сповіщення лише в Telegram і на екран.') "
         "if (f < u and (hm < f or hm >= u)) else '' }}",
         [{"action": "input_boolean.turn_on", "target": {"entity_id": "input_boolean.notify_voice_panel"}}]),
    # ---------------- Т105 (13.11): радіо на панелі
    auto("voice_radio_on", "Голос: радіо — увімкнути",
         ["(включи|включить|вруби|запусти|поставь) (радио|музыку)", "(радио|музыку) (включи|включить|запусти)",
          "(хочу|давай) (послушать|слушать) (радио|музыку)", "(включи|поставь) что-нибудь послушать"] +
         uk("(увімкни|увімкнути|ввімкни|запусти|постав) (радіо|музику)", "(радіо|музику) (увімкни|увімкнути|запусти)",
            "(хочу|давай) (послухати|слухати) (радіо|музику)"),
         "{% if r is defined and r.ok %}Вмикаю радіо: {{ r.name }}.{% else %}Не вдалося ввімкнути радіо.{% endif %}",
         [{"action": "script.radio_play", "data": {}, "response_variable": "r", "continue_on_error": True}]),
    auto("voice_radio_off", "Голос: радіо — вимкнути",
         ["(выключи|выключить|отключи|отключить|останови|остановить|выруби|убери) (радио|музыку)", "(радио|музыку) (выключи|выключить|останови|стоп)",
          "(хватит|довольно) (радио|музыки)", "стоп (радио|музыка)"] +
         uk("(вимкни|вимкнути|відключи|зупини|зупинити|прибери) (радіо|музику)", "(радіо|музику) (вимкни|вимкнути|зупини|стоп)",
            "(досить|годі) (радіо|музики)", "стоп (радіо|музика)"),
         "Радіо вимкнено.",
         [{"action": "script.radio_stop", "continue_on_error": True}]),
    auto("voice_radio_next", "Голос: радіо — наступна станція",
         ["следующая (станция|радиостанция)", "(переключи|смени|поменяй) (станцию|радиостанцию|радио)", "(другая|другую) (станция|станцию)",
          "(включи|поставь) (следующую|другую) (станцию|радиостанцию)", "(радио|станция) (дальше|вперед)"] +
         uk("наступна (станція|радіостанція)", "(перемкни|зміни|поміняй) (станцію|радіостанцію|радіо)", "(інша|іншу) (станція|станцію)",
            "(увімкни|постав) (наступну|іншу) (станцію|радіостанцію)", "(радіо|станція) (далі|вперед)"),
         "{% if r is defined and r.ok %}{{ r.name }}.{% else %}Не вдалося перемкнути станцію.{% endif %}",
         [{"action": "script.radio_play", "data": {"step": 1}, "response_variable": "r", "continue_on_error": True}]),
    auto("voice_radio_prev", "Голос: радіо — попередня станція",
         ["предыдущая (станция|радиостанция)", "(верни|включи|поставь) (предыдущую|прошлую|прежнюю) (станцию|радиостанцию)", "(радио|станция) назад"] +
         uk("попередня (станція|радіостанція)", "(поверни|увімкни|постав) (попередню|минулу) (станцію|радіостанцію)", "(радіо|станція) назад"),
         "{% if r is defined and r.ok %}{{ r.name }}.{% else %}Не вдалося перемкнути станцію.{% endif %}",
         [{"action": "script.radio_play", "data": {"step": -1}, "response_variable": "r", "continue_on_error": True}]),
    # назва станції — довільний текст ({name}): такі речення бере лише текст від Groq (Speech-to-Phrase довільних слів не знає);
    # українські — правописом (їх пробує перший, «місцевий» розбір HA) і «як звучить» (розбір через транслітерацію)
    auto("voice_radio_station", "Голос: радіо — станція за назвою",
         ["(включи|включить|поставь|запусти|найди) (радио|станцию|радиостанцию) {name}", "(переключи|переключись) на (радио|станцию|радиостанцию) {name}",
          "(радио|станцию|радиостанцию) {name} (включи|поставь|запусти)",
          "(увімкни|ввімкни|постав|запусти|знайди) (радіо|станцію|радіостанцію) {name}", "(перемкни|перемкнись) на (радіо|станцію|радіостанцію) {name}",
          "(увимкны|ввимкны|постав|запусты|знайды) (радио|станцию|радиостанцию) {name}", "(пэрэмкны|пэрэмкнысь) на (радио|станцию|радиостанцию) {name}"],
         "{% if r is defined and r.ok %}Вмикаю {{ r.name }}.{% else %}Не знайшла станцію «{{ trigger.slots.name }}». Список станцій — на панелі, меню «Радіо».{% endif %}",
         [{"action": "script.radio_play", "data": {"station": "{{ trigger.slots.name }}"}, "response_variable": "r", "continue_on_error": True}]),
    auto("voice_radio_volume", "Голос: радіо — гучність",
         ["радио (громче|погромче|тише|потише)", "(сделай|сделать) радио (громче|погромче|тише|потише)", "(музыку|музыка) (громче|погромче|тише|потише)",
          "(прибавь|добавь|увеличь|подними|убавь|уменьши|снизь|понизь) (громкость|звук) радио",
          "громкость радио [на] " + ALT_RU + " [процентов]", "громкость радио на (максимум|минимум|полную)", "какая громкость радио"] +
         uk("радіо (гучніше|тихіше)", "(зроби|зробити) радіо (гучніше|тихіше)", "(музику|музика) (гучніше|тихіше)",
            "(додай|збільш|збільши|підніми|зменш|зменши|убав|знизь) (гучність|звук) радіо",
            "гучність радіо [на] <N> [відсотків]", "гучність радіо на (максимум|мінімум|повну)", "яка гучність радіо"),
         "Гучність радіо {{ target | int }} %.",
         [{"variables": {"target": NUM_FROM_SENTENCE + "{% set s = trigger.sentence | lower %}{% set cur = states('" + RADIO_VOL + "') | int(40) %}"
                                    "{{ 100 if ('макс' in s or 'полн' in s or 'повн' in s) else (10 if ('мин' in s or 'мін' in s) else (ns.v if ns.v is not none else "
                                    "([cur + 15, 100] | min if " + J_UP + " else ([cur - 15, 5] | max if " + J_DOWN + " else cur)))) }}"}},
          {"if": [{"condition": "template", "value_template": "{{ target | int != states('" + RADIO_VOL + "') | int(-1) }}"}],
           "then": [{"action": "number.set_value", "target": {"entity_id": RADIO_VOL}, "data": {"value": "{{ [[target | int, 5] | max, 100] | min }}"},
                     "continue_on_error": True}]}]),
    auto("voice_radio_what", "Голос: радіо — що грає",
         ["(какая|что за) (станция|радиостанция) [сейчас] [играет]", "что [сейчас] (играет|за радио)", "какое радио [сейчас] [играет]", "радио (включено|работает|играет)"] +
         uk("(яка|що за) (станція|радіостанція) [зараз] [грає]", "що [зараз] (грає|за радіо)", "яке радіо [зараз] [грає]", "радіо (увімкнене|працює|грає)"),
         "{% set st = states('" + RADIO_STATE + "') %}{% set n = states('input_select.radio_station') %}"
         "{% if is_state('" + RADIO_SW + "', 'on') %}{% if st.startswith('грає') %}Грає {{ n }}.{% elif st.startswith('чекає') %}Радіо {{ n }} — на паузі, поки я говорю."
         "{% else %}Радіо {{ n }} підключається.{% endif %}{% else %}Радіо вимкнене. Остання станція — {{ n }}.{% endif %}"),
    auto("voice_hello", "Голос: привітання",
         ["привет", "здравствуй", "добрый день", "доброе утро", "добрый вечер", "ты [тут] [здесь]", "ты меня слышишь",
          # 08.11: слова-зв'язки мають бути в словнику — тоді нечітке зіставлення Speech-to-Phrase пропускає їх у будь-якій
          # команді («ну сколько времени»), і їх не треба повторювати в кожному шаблоні (tools/select_variants.py)
          "(ну|а|эй) привет"] +
         uk("привіт", "вітаю", "добрий день", "доброго ранку", "добрий вечір", "ти [тут]", "ти мене чуєш", "(ну|а|ей) привіт"),
         "{% set h = now().hour %}{{ 'Доброго ранку' if 5 <= h < 12 else ('Добрий день' if 12 <= h < 18 else 'Добрий вечір') }}! Слухаю вас."),
    auto("voice_thanks", "Голос: дякую",
         ["спасибо", "благодарю", "молодец", "хорошо", "ладно", "понял", "ясно"] + uk("дякую", "дуже дякую", "молодець", "добре", "гаразд", "зрозумів", "ясно"),
         "Будь ласка!"),
    auto("voice_help", "Голос: що вмієш",
         ["что ты умеешь", "какие [есть] команды", "помощь", "что ты можешь", "как тобой пользоваться", "список команд"] +
         uk("що ти вмієш", "які [є] команди", "допомога", "що ти можеш", "як тобою користуватись", "список команд"),
         "Можу сказати про світло в мережі й коли його дадуть за графіком, заряд батареї і коли вона сяде, споживання, напругу, температуру батареї, інвертор, тривогу, "
         "погоду зараз і прогноз на будь-який день чи пору доби, час і дату, прання, плиту, інтернет, усе разом — «що вдома». "
         "Керую світлом у коридорі, екраном і гучністю панелі, нічним режимом, телевізором. Повний перелік — у довіднику «Голос»."),
]


def heard_table(path):
    """Словник «почуте слово → правопис» для панелі (voice_heard.h): розпізнане українське речення приходить транслітом
    («скилькы спожывае квартыра»), панель перекладає його пословно; російські речення (є слово поза словником) — як є.
    Повертає True, якщо файл змінився (тоді панель перезібрати)."""
    words = {k: v for k, v in HEARD.items() if k != v and re.search(r"[А-Яа-яІіЇїЄєҐґ'’]", v)}
    words.update({"тревога": "тривога"})
    esc = lambda x: x.replace("\\", "\\\\").replace('"', '\\"')
    body = ("#pragma once\n"
            "// ЗГЕНЕРОВАНО ~/Documents/homeassistant/tools/mk_voice.py — не правити вручну.\n"
            "// Speech-to-Phrase української не має: українські команди навчено російськими літерами «як звучать», і розпізнавання\n"
            "// повертає саме такий запис («скилькы спожывае квартыра»). На екрані — правописом: кожне слово — зі словника нижче;\n"
            "// речення, де є слово поза словником (російське), лишається як є.\n"
            "#include <string>\n#include <vector>\n\nnamespace voice_heard {\n\n"
            "static const char *const PHRASES[][2] = {\n" +
            "".join('    {"%s", "%s"},\n' % (esc(k), esc(v)) for k, v in sorted(HEARD_PHRASES.items())) +
            "};\nstatic const char *const WORDS[][2] = {\n" +
            "".join('    {"%s", "%s"},\n' % (esc(k), esc(v)) for k, v in sorted(words.items())) +
            "};\n\n"
            "inline std::string ua(const std::string &s) {\n"
            "  std::string t = s;\n"
            "  for (const auto &p : PHRASES) {\n"
            "    size_t i;\n"
            "    while ((i = t.find(p[0])) != std::string::npos) t.replace(i, strlen(p[0]), p[1]);\n"
            "  }\n"
            "  std::string out, w;\n"
            "  std::vector<std::string> parts;\n"
            "  for (size_t i = 0; i <= t.size(); i++) {\n"
            "    if (i == t.size() || t[i] == ' ') { if (!w.empty()) parts.push_back(w); w.clear(); } else w += t[i];\n"
            "  }\n"
            "  bool uk = !parts.empty();\n"
            "  for (auto &p : parts) {\n"
            "    bool found = false;\n"
            "    for (const auto &q : WORDS) if (p == q[0]) { p = q[1]; found = true; break; }\n"
            "    if (!found) {\n"
            "      bool digits = !p.empty();\n"
            "      for (char c : p) if (c < '0' || c > '9') digits = false;\n"
            "      // слова, однакові в обох мовах (на, в, з, сто, сорок…), і числа — не ознака російської\n"
            "      static const char *const SAME[] = {\"на\", \"в\", \"у\", \"з\", \"і\", \"й\", \"та\", \"не\", \"сто\", \"сорок\", \"десять\", \"завтра\", \"я\"};\n"
            "      bool same = digits;\n"
            "      for (const char *x : SAME) if (p == x) same = true;\n"
            "      if (!same) uk = false;\n"
            "    }\n"
            "  }\n"
            "  if (!uk) return s;\n"
            "  for (size_t i = 0; i < parts.size(); i++) { if (i) out += ' '; out += parts[i]; }\n"
            "  return out;\n}\n\n}  // namespace voice_heard\n")
    old = open(path, encoding="utf-8").read() if os.path.exists(path) else None
    if old != body:
        open(path, "w", encoding="utf-8").write(body)
    return old != body, len(words)


def commands_doc():
    """Рядки для довідника ГОЛОС.md: назва — приклади українською — приклади російською."""
    rows = []
    for aid, cfg in A:
        cmds = cfg["triggers"][0]["command"]
        rows.append((cfg["alias"].replace("Голос: ", ""), cmds))
    return rows


def add_digit_sentences():
    by_id = {aid: cfg for aid, cfg in A}
    for aid, extra in list(DIG.items()) + list(DIG_RADIO.items()):
        cmds = by_id[aid]["triggers"][0]["command"]
        for x in extra:
            if x not in cmds:
                cmds.append(x)


def merge_variants():
    """Б73 (власник 07.11: «стоит произнести команду с другими словами, в другой очередности слов… как команда не
    принимается»): додаткові речення ({id: {"ru": […], "uk": […]}}; «<N>» — число) дописуються до тригерів своїх
    автоматів; українські — через uk() (транслітерація для Speech-to-Phrase). Дублікати відкидаються.
    08.11: зливається лише voice_rec/selected.json — відбір tools/select_variants.py з пулу voice_rec/variants_*.json
    під бюджет графа Speech-to-Phrase (увесь пул — 24 млн дуг «нечіткого» графа: розпізнавання 11 с замість 4)."""
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "voice_rec")
    path = os.path.join(root, "selected.json")
    if not os.path.exists(path):
        return 0
    by_id = {aid: cfg for aid, cfg in A}
    added = 0
    data = json.load(open(path, encoding="utf-8"))
    for aid, langs in data.items():
        cfg = by_id.get(aid)
        if cfg is None:
            print("варіанти: невідомий автомат", aid)
            continue
        cmds = cfg["triggers"][0]["command"]
        have = set(cmds)
        timer = aid == "voice_timer_start"   # жіночий рід: «одну хвилину», «дві хвилини»
        if timer:   # 09.11: «напомни/нагадай …» — тепер нагадування з текстом (voice_remind_add), не таймер
            langs = {k: [x for x in v if not re.search("напомн|нагада", x)] for k, v in langs.items()}
        # «<N>» → місце числа (в українських його підставляє uk() після транслітерації слів)
        new = [x.replace("<N>", ALT_RU_T if timer else ALT_RU) for x in langs.get("ru", [])] + \
              uk(*[x.replace("<N>", "<NF>") if timer else x for x in langs.get("uk", [])])
        for x in new:
            if x not in have:
                cmds.append(x)
                have.add(x)
                added += 1
    return added


if __name__ == "__main__":
    # --no-variants: лише каталог (08.11: повний набір варіантів роздув «нечіткий» граф Speech-to-Phrase у 26 разів —
    # розпізнавання 11 с замість ~1 с; див. ГОЛОС.md, «Бюджет граматики»)
    n_var = 0 if "--no-variants" in sys.argv else merge_variants()
    add_digit_sentences()
    if n_var:
        print("варіантів речень додано:", n_var)
    if "--dry" in sys.argv:
        print(json.dumps([a for a, _ in A], ensure_ascii=False))
        sys.exit(0)
    out = {}
    # «перезапусти панель» (10.11): відповідь має прозвучати до перезапуску — сам перезапуск через 8 с окремим скриптом
    out["script.panel_restart_soon"] = rest("POST", "/api/config/script/config/panel_restart_soon", {
        "alias": "Панель: перезапуск за 8 с (голосом)", "mode": "single", "icon": "mdi:restart",
        "sequence": [{"delay": {"seconds": 8}}, {"action": "button.press", "target": {"entity_id": "button.panel_ha_restart"}}]})
    # 10.11 (власник: «интерактивное меню … для редактирования существующих команд и их действий и добавления новых»):
    # команди редагуються в HA (редактор автоматизацій; перелік — сторінка «Панель» → «Голосові команди»). Щоб каталог
    # не затирав правок власника: після запису запам'ятовуємо відбиток того, що HA повернув; наступного разу, якщо в HA
    # уже інше — це правка власника, команду не чіпаємо. Свої команди власника (voice_user_*) каталог не чіпає ніколи.
    import hashlib
    DEP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "voice_rec", "deployed.json")
    try:
        deployed = json.load(open(DEP, encoding="utf-8"))
    except Exception:  # noqa: BLE001 — перший запуск
        deployed = {}

    def fp(cfg):
        return hashlib.sha1(json.dumps(cfg, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    kept = []
    for aid, cfg in A:
        try:
            cur = rest("GET", "/api/config/automation/config/" + aid)
        except Exception:  # noqa: BLE001 — ще немає
            cur = None
        if cur and aid in deployed and fp(cur) != deployed[aid]:
            kept.append(aid)
            out[aid] = {"result": "змінено власником — не чіпаю"}
            continue
        out[aid] = rest("POST", "/api/config/automation/config/" + aid, cfg)
        try:
            deployed[aid] = fp(rest("GET", "/api/config/automation/config/" + aid))
        except Exception:  # noqa: BLE001
            pass
    json.dump(deployed, open(DEP, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    if kept:
        print("змінені власником у HA (лишаю як є):", ", ".join(kept))
    print(json.dumps(out, ensure_ascii=False))
    PANEL = os.path.expanduser("~/Documents/ha-panel-es3c28p/esphome/voice_heard.h")
    if os.path.isdir(os.path.dirname(PANEL)):
        changed, n = heard_table(PANEL)
        print("словник почутого для панелі: %d слів, %s" % (n, "ЗМІНИВСЯ — перезібрати панель" if changed else "без змін"))
