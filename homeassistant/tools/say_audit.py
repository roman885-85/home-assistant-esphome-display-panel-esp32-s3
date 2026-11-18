# -*- coding: utf-8 -*-
"""Наскрізна перевірка вимови: усі відповіді голосових команд (mk_voice.A) і всі сповіщення (mk_automations.A) —
рендер у HA з живими станами → вимовний прохід → синтез Edge → розпізнавання Whisper (tools/say_check.py).
Власник 08.11 19:10: «Перепроверь все диалоги на подобные ошибки дополнительно» — перевіряти треба звук, а не текст.
  .venv-whisper/bin/python tools/say_audit.py [--text] [voice|notify] [ідентифікатор…]
  --text — лише тексти (без синтезу). Голос — Поліна (AUDIT_VOICE=uk-UA-OstapNeural — Остап)."""
import json, os, re, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA_URL, token, UA

OLD = "states.sensor.home_assistant_host_disk_free"   # «давній» стан для from_state (інший last_changed)


def render(t, variables=None):
    body = {"template": t}
    if variables:
        body["variables"] = variables
    req = urllib.request.Request(HA_URL + "/api/template", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    try:
        return urllib.request.urlopen(req, timeout=60).read().decode().strip()
    except urllib.error.HTTPError as e:
        return "HTTP %d: %s" % (e.code, e.read().decode()[:300])


def svc_resp(domain, service, data):
    req = urllib.request.Request(HA_URL + "/api/services/%s/%s?return_response" % (domain, service), data=json.dumps(data).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())["service_response"]


def voice_texts(only):
    import mk_voice as M
    fc = svc_resp("weather", "get_forecasts", {"entity_id": M.WEATHER, "type": "daily"})
    fh = svc_resp("weather", "get_forecasts", {"entity_id": M.WEATHER, "type": "hourly"})
    sent_for = {"voice_forecast_day": "какая погода на завтра", "voice_forecast_part": "погода завтра утром", "voice_timer_start": "таймер на одну минуту",
                "voice_clock_text": "покажи на часах привет",
                # 13.11: команди з числом у фразі — відповідь залежить від змінних, порахованих із фрази (target, t0, t1…)
                "voice_volume": "громкость пятьдесят", "voice_tv_volume": "громкость телевизора двадцать", "voice_screen": "яркость экрана семьдесят",
                "voice_screen_dim": "яркость ждущего режима тридцать", "voice_energy_period": "сколько потребили вчера"}
    for aid, cfg in M.A:
        if only and aid not in only:
            continue
        # 12.11: відповідь буває не на верхньому рівні дій (гілки if/choose) і не одна — зібрати всі (раніше next() без
        # типового значення валив увесь прохід на першій такій команді)
        answers = list(_answers(cfg["actions"]))
        cmd = cfg["triggers"][0]["command"][0]
        sent = sent_for.get(aid) or re.sub(r"\[[^\]]*\]", "", re.sub(r"\(([^|)]*)[^)]*\)", r"\1", cmd)).strip()
        if not answers:
            yield aid, "(відповіді-шаблону немає: команда відповідає інакше — перевірити окремо)"
        # змінні, які команда рахує перед відповіддю (лише шаблони й служби, що нічого не змінюють)
        ctx = {"trigger": {"sentence": sent}, "was": "active", "fc": fc, "fh": fh}
        for act in cfg["actions"]:
            if isinstance(act, dict) and isinstance(act.get("variables"), dict):
                for k, v in act["variables"].items():
                    if k != "answer" and isinstance(v, str):
                        ctx[k] = _coerce(render(v, ctx))
            elif isinstance(act, dict) and act.get("response_variable") and act.get("action") in ("recorder.get_statistics",):
                try:
                    data = {k: (_coerce(render(v, ctx)) if isinstance(v, str) and "{" in v else v) for k, v in (act.get("data") or {}).items()}
                    ctx[act["response_variable"]] = svc_resp(*act["action"].split("."), data)
                except Exception as e:  # noqa: BLE001
                    ctx[act["response_variable"]] = {}
        for k, ans in enumerate(answers):
            yield (aid if len(answers) == 1 else "%s#%d" % (aid, k + 1)), render(ans, ctx)


def _coerce(v):
    """Результат шаблону → число / список / рядок (як це зробив би HA)."""
    try:
        return json.loads(v)
    except Exception:  # noqa: BLE001
        return v


def _answers(node):
    """Усі шаблони variables.answer у діях автомата, з гілками."""
    if isinstance(node, list):
        for x in node:
            yield from _answers(x)
    elif isinstance(node, dict):
        v = node.get("variables")
        if isinstance(v, dict) and "answer" in v:
            yield v["answer"]
        for k, x in node.items():
            if k != "variables":
                yield from _answers(x)


def notify_texts(only):
    import mk_automations as M
    import say_pass
    say = say_pass.jinja("(((title ~ '. ') if title is defined and title else '') ~ message)", "false", strip_extra=True)
    T = {"notify_grid_off": ("states.binary_sensor.grid_available", OLD, "", ""),
         "notify_grid_on": ("states.binary_sensor.grid_available", "states.input_datetime.grid_off_since", "", ""),
         "notify_breaker_resumed": ("states.binary_sensor.grid_available", OLD, "", ""),
         "notify_battery_cutoff_soon": ("states.sensor.battery_runtime", OLD, "1", ""),
         "notify_battery_low": ("states.sensor.battery_soc", OLD, "50", ""),
         "notify_alarm": ("states.binary_sensor.grid_available", "states.input_datetime.alarm_air_since", "end",
                          "binary_sensor.m_dnipro_ta_dniprovska_teritorialna_gromada_air"),
         "notify_bms_link": ("states.binary_sensor.grid_available", OLD, "up", "")}
    for a in M.A:
        if only and a["id"] not in only:
            continue
        for act in a["actions"]:
            if not (isinstance(act, dict) and act.get("action") == "script.notify_send"):
                continue
            tr = T.get(a["id"], ("states.binary_sensor.grid_available", OLD, "", ""))
            pre = ("{% set trigger = {'to_state': " + tr[0] + ", 'from_state': " + tr[1] + ", 'id': '" + tr[2] + "', 'entity_id': '" + tr[3] + "'} %}"
                   "{% set names = " + json.dumps(M.ALARMS, ensure_ascii=False) + " %}{% set names_gen = " + json.dumps(M.ALARMS_GEN, ensure_ascii=False) + " %}"
                   "{% set kind = 'Повітряна тривога' %}{% set kind_gen = 'повітряної тривоги' %}")
            if a["id"] == "notify_bms_error":
                pre = pre.replace("'to_state': states.binary_sensor.grid_available", "'to_state': {'state': 'Перегрів ключів', 'last_changed': states.binary_sensor.grid_available.last_changed}")
            if a["id"] == "notify_washer_error":
                pre = pre.replace("'to_state': states.binary_sensor.grid_available", "'to_state': {'state': 'E21'}")
            if a["id"] == "notify_inverter_fault":
                pre = pre.replace("'to_state': states.binary_sensor.grid_available", "'to_state': {'state': '05'}")
            t = render(pre + act["data"]["title"])
            m = render(pre + act["data"]["message"])
            yield a["id"], render(say, {"title": t, "message": m})


if __name__ == "__main__":
    args = sys.argv[1:]
    text_only = "--text" in args
    args = [a for a in args if a != "--text"]
    kinds = [a for a in args if a in ("voice", "notify")] or ["voice", "notify"]
    only = [a for a in args if a not in ("voice", "notify")]
    if not text_only:
        import say_check
    for kind in kinds:
        # 08.11: один голос на все (tools/voices.py) — перевіряти тим, що вибрано зараз (AUDIT_VOICE — інший голос Edge)
        voice = os.environ.get("AUDIT_VOICE", "uk-UA-PolinaNeural")
        for aid, txt in (voice_texts(only) if kind == "voice" else notify_texts(only)):
            print("== %s %s\nТЕКСТ: %s" % (kind, aid, txt), flush=True)
            if not text_only and txt and not txt.startswith("HTTP"):
                try:
                    print("ЧУТИ:  " + say_check.heard(say_check.synth(txt, voice), txt), flush=True)
                except Exception as e:
                    print("ЧУТИ:  (помилка синтезу: %s)" % e, flush=True)
