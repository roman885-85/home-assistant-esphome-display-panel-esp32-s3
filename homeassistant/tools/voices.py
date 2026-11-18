# -*- coding: utf-8 -*-
"""Один голос для всього (власник 08.11 ~19:55: «был выбран голос Полина, а звучал Остап, при попытке изменить ничего не
менялось; после изменения голоса на офлайновые тест перестал работать вообще, а при вызове помощника всё равно Остап»).

Було два різні вибори: «Сповіщення» (input_select.notify_voice) і «Голос» помічника панелі (select.panel_ha_assistant →
конвеєр «Okay Nabu»), а «Розумний» («Hey Jarvis») завжди говорив Остапом; «Проба голосу» брала голос помічника, «Тест звуку»
— голос сповіщень. Тепер головний вибір — input_select.notify_voice («Голос»), і за ним ідуть: сповіщення, тест звуку,
проба голосу, «повтори», «час вийшов», конвеєр «Okay Nabu» і конвеєр «Hey Jarvis» (автомат voice_unify, tools/mk_voice_unify.py).
Голоси Piper (Тетяна, Микита, Олекса, Лада) з вибору прибрано: власник їх відкинув, а синтез на NAS 25–55 с — тест «мовчав».
Google — безкоштовний голос Google Перекладача (жіночий), синтез ~1 с; багатомовні голоси Edge (Ava, Andrew, Emma…)
перевірено 08.11: українську читають як російську («ВДБ і кратко» замість «Відбій повітряної тривоги») — не годяться."""
import json

# 13.11 (Т115): голоси Edge озвучує сутність online_assistant «Голос Edge (надійний)» (tts.edge_robust) — ті самі голоси,
# але завислий запит обходиться другим з'єднанням, звук іде порціями одразу, а довга відповідь не ріжеться на кожній комі.
# Штатна edge_tts лишається встановленою як запасна:
#   • вимикач input_boolean.tts_robust («Надійний синтез») вимкнено — надійна сутність сама передає запит штатній (як було);
#   • надійної сутності немає чи вона недоступна (не завантажилась після оновлення HA) — умова fallback() у сценаріях
#     бере штатну, а конвеєрам її повертає сама інтеграція (__init__._tts_guard): сповіщення й помічник не мають мовчати.
# Повернути все на штатну назовсім: EDGE = EDGE_ORIG, перегенерувати сценарії, tools/mk_tts_robust.py --rollback (конвеєри).
EDGE_ORIG = "tts.edge_tts_service_edge_tts"
EDGE_ROBUST = "tts.edge_robust"
EDGE = EDGE_ROBUST


def fallback(var):
    """Jinja: у змінній var = [рушій, …] замінити надійну сутність штатною, якщо надійної немає чи вона недоступна."""
    if EDGE == EDGE_ORIG:
        return ""
    return ("{% if " + var + "[0] == '" + EDGE + "' and (states." + EDGE + " is none or states." + EDGE + ".state == 'unavailable') %}"
            "{% set " + var + " = ['" + EDGE_ORIG + "'] + " + var + "[1:] %}{% endif %}")


# назва у виборі → рушій, мова, голос ('' — без вибору), конвеєр «Okay Nabu», конвеєр «Hey Jarvis», ім'я для проби
VOICES = [
    ("Поліна (Edge)", EDGE, "uk-UA", "uk-UA-PolinaNeural", "Поліна (Edge, укр., найкраща якість)", "Розумний (Поліна)", "Поліна"),
    ("Остап (Edge)", EDGE, "uk-UA", "uk-UA-OstapNeural", "Остап (Edge, укр.)", "Розумний (онлайн-помічник)", "Остап"),
    ("Google (жіночий)", "tts.google_en_com", "uk", "", "Google (укр.)", "Розумний (Google)", "Google"),
]
DEFAULT = "Поліна (Edge)"
NAMES = [v[0] for v in VOICES]
MAP = {v[0]: [v[1], v[2], v[3], v[6]] for v in VOICES}
# Jinja: v = [рушій, мова, голос, ім'я] обраного голосу
PICK = ("{% set m = " + json.dumps(MAP, ensure_ascii=False) + " %}"
        "{% set v = m.get(states('input_select.notify_voice'), m['" + DEFAULT + "']) %}"
        + fallback("v"))


# Т90 (10.11, власник: «говорит - відбій повітрЯної тривоги, а нужно відбій повІтряної тривоги»): Поліна й Остап (Edge)
# наголошують «повітрЯної», знак наголосу U+0301 не допомагає; Google читає правильно (зразок 6). Текст зі словом
# «повітряна/повітряної…» замість голосу Edge озвучує Google. Умова — Jinja; t — вираз із текстом.
GOOGLE = ["tts.google_en_com", "uk", ""]


def google_if(var, t, name=True):
    """11.11 (Т96, власник: «голос оповещений гугл вместо выбранной полина») — вимкнено: сповіщення завжди обраним голосом.
    «Повітряна» з неправильним наголосом Edge більше не звучить — вимовний прохід (say_pass.py STRESS) каже «Тривога» /
    «Відбій тривоги». Попередній варіант (Т90, 10.11) — нижче, google_if_t90; повернути — `google_if = google_if_t90`."""
    return ""


def google_if_t90(var, t, name=True):
    """Jinja: якщо обраний голос (змінна var = [рушій, мова, голос(, ім'я)]) — Edge, а в тексті t є «повітрян», — Google.
    name=False — для адреси синтезу сповіщень (там 4-й елемент означав би мовця Piper)."""
    return ("{% if " + var + "[0] == '" + EDGE + "' and 'повітрян' in ((" + t + ") | string | lower | replace('\u0301', '')) %}"
            "{% set " + var + " = " + json.dumps(GOOGLE + (["Google"] if name else []), ensure_ascii=False) + " %}{% endif %}")


def speak(message_tpl, extra=None):
    """Крок tts.speak на динамік панелі обраним голосом (для Google — без параметра voice)."""
    pick = PICK + "{% set _t %}" + message_tpl + "{% endset %}" + google_if("v", "_t")
    st = {"action": "tts.speak", "target": {"entity_id": pick + "{{ v[0] }}"},
          "data": {"media_player_entity_id": "media_player.panel_ha_speaker", "language": pick + "{{ v[1] }}",
                   "options": pick + "{{ {'voice': v[2]} if v[2] else {} }}", "message": message_tpl}}
    if extra:
        st.update(extra)
    return st
