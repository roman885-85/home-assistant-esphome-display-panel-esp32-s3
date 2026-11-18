#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Радіо на панелі (Т105, 13.11; каталог станцій — 14.11): сценарії в HA й список станцій.

  [HA_URL=…] tools/mk_radio.py          # сценарії script.radio_play / radio_stop / radio_list, input_select.radio_station;
                                        # список станцій: у HA порожньо — надіслати radio/stations.json, інакше — забрати з HA у файл
  [HA_URL=…] tools/mk_radio.py --pull   # лише забрати список з HA у radio/stations.json (копія того, що власник змінив на сторінці)
  [HA_URL=…] tools/mk_radio.py --push   # ЗАМІНИТИ список у HA файлом radio/stations.json (правки зі сторінки «Радіо» пропадуть)
  tools/mk_radio.py --probe             # перевірити кожну станцію з файла (чи відповідає, який формат) → radio/stations.json
  [HA_URL=…] tools/mk_radio.py --status

З 14.11 список станцій живе в Home Assistant (сховище інтеграції online_assistant, сторінка «Радіо» в бічному меню: каталог,
додати, прибрати, переставити, імпорт і експорт — custom_components/online_assistant/radiocat.py, www/radio-panel.js). Файл
radio/stations.json — початковий список (зі списку ПОТУЖНОГО РАДІО: ~/Documents/powered radio/backup/playlist_new.csv) і копія
списку з HA. Поля станції: name, url, via («direct» — панель грає сама: MP3; «ha» — через перекодування HA: AAC, HLS,
плейлист; «via_lock»: true — задано рукою, перевірка не змінить), aliases — як ще станцію називають голосом, hidden — не
показувати на панелі, і з перевірки: ok, codec, rate, channels, kbps, checked.

Як це працює: script.radio_play (поля: station — назва чи її частина; step — +1/−1 наступна/попередня; via — «ha» примусово
через перекодування; url — адреса не зі списку) питає станцію в служби online_assistant.radio_pick, пише її в
input_select.radio_station і шле панелі дію esphome.ha_panel_radio_play (адреса, назва, чи через HA). Панель відкриває потік,
коли вільна (не говорить і не слухає), повертає його після оголошень, сама перезапускає обірваний; якщо пряма адреса двічі
не відкрилась — просить цей самий сценарій з via «ha»."""
import concurrent.futures, json, os, ssl, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = os.path.join(ROOT, "radio", "stations.json")
SRC = os.path.expanduser("~/Documents/powered radio/backup/playlist_new.csv")
SELECT = "radio_station"
PANEL_PLAY = "esphome.ha_panel_radio_play"
PANEL_STOP = "esphome.ha_panel_radio_stop"
PANEL_LIST = "esphome.ha_panel_radio_list"
UA = "Mozilla/5.0 (radio-check)"

CC = os.path.join(ROOT, "custom_components", "online_assistant")


def _cc(name):
    """модуль інтеграції без Home Assistant (radioprobe, radiolist — чистий Python)"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("oa_" + name, os.path.join(CC, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


rp, rl = _cc("radioprobe"), _cc("radiolist")
mp3_frame, adts, host = rp.mp3_frame, rp.adts, rl.host


def load():
    if os.path.exists(FILE):
        return json.load(open(FILE, encoding="utf-8"))
    out = []
    for line in open(SRC, encoding="utf-8"):
        p = line.rstrip("\n").split("\t")
        if len(p) >= 2 and p[0].strip() and p[1].strip().startswith("http"):
            out.append({"name": p[0].strip(), "url": p[1].strip()})
    return out


def save(st):
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    json.dump(st, open(FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(FILE, "a", encoding="utf-8").write("\n")


def probe(s):
    r = rp.probe(s["url"])
    r.setdefault("note", "")
    r.setdefault("codec", None)
    return r


def do_probe():
    st = load()
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        res = list(ex.map(probe, st))
    again = [i for i, r in enumerate(res) if not r["ok"]]
    if again:   # ще раз, по одній: частина серверів відмовляє на паралельні запити
        time.sleep(2)
        for i in again:
            r2 = probe(st[i])
            if r2["ok"]:
                res[i] = r2
    now = time.strftime("%Y-%m-%d %H:%M")
    for s, r in zip(st, res):
        for k in ("status", "ctype", "final", "icy_br", "first_ms", "bytes", "rate", "channels", "kbps"):
            s.pop(k, None)
        s.update({k: v for k, v in r.items() if v not in (None, "") and k not in ("via", "icy_name", "final")})
        s["checked"] = now
        # що панель зіграє сама: MP3 (декодер панелі — моно й стерео, 32–48 кГц; нижчі частоти теж, але якість радіо там рідкісна)
        direct = r["ok"] and r["codec"] == "mp3"
        if not s.get("via_lock"):
            s["via"] = "direct" if direct else ("ha" if r["ok"] else s.get("via", "direct"))
        print("%-2s %-34s %-6s %-7s %5s Гц %s к. %4s кбіт/с %5s мс  %s" % (
            "ok" if r["ok"] else "НІ", s["name"][:34], s["via"] if r["ok"] else "—", r.get("codec") or "—", r.get("rate") or "—",
            r.get("channels") or "—", r.get("kbps") or r.get("icy_br") or "—", r.get("first_ms") or "—", r.get("note", "")))
    save(st)
    ok = [s for s in st if s.get("ok")]
    print("\nусього %d: відповідають %d (панель сама — %d, через HA — %d), не відповідають %d → %s" % (
        len(st), len(ok), sum(1 for s in ok if s["via"] == "direct"), sum(1 for s in ok if s["via"] == "ha"), len(st) - len(ok), FILE))


def active(st):
    return [s for s in st if s.get("ok", True) and not s.get("skip")]


def play_script():
    by_url = [   # «чужа» адреса (панель отримала її командою «відтворити» з HA — медіабраузер, або сторінка «Радіо» → «На панель»)
        {"variables": {"nm": "{{ (station | default('', true) | string | trim) or 'з Home Assistant' }}", "src": "{{ url | string | trim }}"}},
        {"if": [{"condition": "template", "value_template": "{{ (via | default('', true) | string | lower) == 'ha' }}"}],
         "then": [{"action": "online_assistant.radio_url", "data": {"url": "{{ src }}"}, "response_variable": "r", "continue_on_error": True},
                  {"action": PANEL_PLAY, "continue_on_error": True,
                   "data": {"url": "{{ r.url if (r is defined and r.url is defined) else src }}", "name": "{{ nm }}",
                            "via_ha": "{{ r is defined and r.url is defined }}"}}],
         "else": [{"action": PANEL_PLAY, "continue_on_error": True, "data": {"url": "{{ src }}", "name": "{{ nm }}", "via_ha": False}}]},
        {"variables": {"result": {"ok": True, "name": "{{ nm }}"}}},
        {"stop": "ok", "response_variable": "result"}]
    return {
        "alias": "Радіо: увімкнути станцію на панелі",
        "description": "tools/mk_radio.py. Поля: station — назва чи її частина (порожньо — обрана); step — 1 наступна, −1 попередня; "
                       "via — «ha»: через перекодування HA; url — адреса не зі списку. Станцію дає служба online_assistant.radio_pick "
                       "(список — сторінка «Радіо»). Відповідь: {ok, name}.",
        "icon": "mdi:radio", "mode": "queued", "max": 4,
        "fields": {"station": {"name": "Станція", "description": "Назва чи її частина; порожньо — обрана в списку.", "selector": {"text": {}}},
                   "step": {"name": "Крок", "description": "1 — наступна, −1 — попередня.", "selector": {"number": {"min": -1, "max": 1, "mode": "box"}}},
                   "via": {"name": "Через", "description": "«ha» — через перекодування Home Assistant.", "selector": {"text": {}}},
                   "url": {"name": "Адреса", "description": "Не зі списку: саме ця адреса потоку.", "selector": {"text": {}}}},
        "sequence": [
            {"if": [{"condition": "template", "value_template": "{{ (url | default('', true) | string | trim).startswith('http') }}"}], "then": by_url},
            # яку станцію грати — вирішує інтеграція: точна назва, назва зі слів («рокс», «хит фм» — транслітерація й приблизний
            # збіг), наступна/попередня від обраної; список — її сховище (14.11; раніше таблиця станцій була зашита сюди)
            {"action": "online_assistant.radio_pick", "response_variable": "p", "continue_on_error": True,
             "data": {"station": "{{ station | default('', true) | string | trim }}", "step": "{{ step | default(0, true) | int(0) }}",
                      "current": "{{ states('input_select." + SELECT + "') }}"}},
            {"if": [{"condition": "template", "value_template": "{{ p is not defined or not (p.ok | default(false)) }}"}],
             "then": [{"variables": {"result": {"ok": False, "name": "", "asked": "{{ station | default('', true) | string }}",
                                                "why": "{{ p.why if (p is defined and p.why is defined) else 'служба радіо недоступна' }}"}}},
                      {"stop": "немає такої станції", "response_variable": "result"}]},
            {"action": "input_select.select_option", "target": {"entity_id": "input_select." + SELECT}, "data": {"option": "{{ p.name }}"},
             "continue_on_error": True},
            {"variables": {"use_ha": "{{ (via | default('', true) | string | lower) == 'ha' or p.via == 'ha' }}"}},
            {"if": [{"condition": "template", "value_template": "{{ use_ha }}"}],
             "then": [{"action": "online_assistant.radio_url", "data": {"url": "{{ p.url }}"}, "response_variable": "r", "continue_on_error": True},
                      {"action": PANEL_PLAY, "continue_on_error": True,
                       "data": {"url": "{{ r.url if (r is defined and r.url is defined) else p.url }}", "name": "{{ p.name }}",
                                "via_ha": "{{ r is defined and r.url is defined }}"}}],
             "else": [{"action": PANEL_PLAY, "continue_on_error": True, "data": {"url": "{{ p.url }}", "name": "{{ p.name }}", "via_ha": False}}]},
            {"variables": {"result": {"ok": True, "name": "{{ p.name }}"}}},
            {"stop": "ok", "response_variable": "result"},
        ]}


def ha_stations():
    """список станцій з HA (служба інтеграції) або None, якщо інтеграція ще без каталогу"""
    from ha_ws import rest
    try:
        return rest("POST", "/api/services/online_assistant/radio_stations?return_response", {}, timeout=40)["service_response"]
    except Exception as err:  # noqa: BLE001
        print("служба online_assistant.radio_stations не відповіла: %s" % str(err)[:120])
        return None


def pull(cur=None):
    cur = cur or ha_stations()
    if not cur or not cur.get("stations"):
        sys.exit("у HA списку станцій немає — забирати нічого")
    save(cur["stations"])
    print("список з HA → %s: %d станцій (на панелі %d)" % (FILE, cur["count"], len(cur["names"])))
    return cur


def push():
    from ha_ws import rest
    st = [x for x in load() if x.get("ok", True) or x.get("skip") or x.get("hidden")]
    if not st:
        sys.exit("немає станцій у файлі (спершу --probe)")
    r = rest("POST", "/api/services/online_assistant/radio_stations_set?return_response", {"stations": st, "replace": True}, timeout=60)["service_response"]
    assert r.get("ok"), r
    print("файл → HA: у списку %d, пропущено %d %s" % (r["count"], len(r["skipped"]), [x["name"] + ": " + x["why"] for x in r["skipped"]][:5]))
    return ha_stations()


def deploy():
    from ha_ws import HA, rest
    cur = ha_stations()
    if cur is None:
        sys.exit("в HA немає каталогу станцій — спершу оновіть інтеграцію online_assistant (1.13.0 і новіша) й перезапустіть HA")
    if not cur.get("stations") or "--push" in sys.argv:
        cur = push()
    else:
        pull(cur)
    names = cur["names"]
    assert names and len(set(names)) == len(names), "назви станцій мають бути різні й список не порожній"
    ha = HA()
    have = {x["id"]: x for x in ha.call({"type": "input_select/list"})["result"]}
    if SELECT not in have:
        r = ha.call({"type": "input_select/create", "name": SELECT, "options": names, "icon": "mdi:radio"})
        assert r.get("success") and r["result"]["id"] == SELECT, r
        print("input_select.%s — створено" % SELECT)
    r = ha.call({"type": "input_select/update", "input_select_id": SELECT, "name": "Радіо: станція", "options": names, "icon": "mdi:radio"})
    assert r.get("success"), r
    out = {}
    out["script.radio_play"] = rest("POST", "/api/config/script/config/radio_play", play_script())
    out["script.radio_stop"] = rest("POST", "/api/config/script/config/radio_stop", {
        "alias": "Радіо: вимкнути на панелі", "icon": "mdi:radio-off", "mode": "single",
        "sequence": [{"action": PANEL_STOP, "continue_on_error": True}]})
    out["script.radio_list"] = rest("POST", "/api/config/script/config/radio_list", {
        "alias": "Радіо: список станцій → панель", "icon": "mdi:format-list-bulleted", "mode": "queued", "max": 3,
        "description": "tools/mk_radio.py. Панель просить список щоразу, як підключається до HA (меню «Радіо» → «Станції»). Список — "
                       "служба online_assistant.radio_stations: рядок на станцію «назва<Tab>вузол».",
        "sequence": [{"action": "online_assistant.radio_stations", "response_variable": "rs"},
                     {"action": PANEL_LIST, "continue_on_error": True, "data": {"names": "{{ rs.lines }}"}}]})
    # вибір станції в списку (сторінка «Панель») одразу перемикає — якщо радіо ввімкнене й на панелі ще інша станція. 3 с паузи:
    # коли список змінив сам script.radio_play, панель за цей час уже повідомила нову станцію, і вдруге нічого не робиться
    out["automation.radio_select_apply"] = rest("POST", "/api/config/automation/config/radio_select_apply", {
        "alias": "Радіо: вибір станції в списку — перемкнути панель", "mode": "restart",
        "description": "tools/mk_radio.py. Обрали станцію в input_select.radio_station — панель перемикається (лише коли радіо ввімкнене).",
        "triggers": [{"trigger": "state", "entity_id": "input_select." + SELECT}],
        "conditions": [{"condition": "state", "entity_id": "switch.panel_ha_radio", "state": "on"},
                       {"condition": "template", "value_template": "{{ trigger.from_state is not none and trigger.from_state.state not in ['unknown', 'unavailable'] }}"}],
        "actions": [{"delay": {"seconds": 3}},
                    {"condition": "template", "value_template": "{{ is_state('switch.panel_ha_radio', 'on') and states('sensor.panel_ha_radio_stantsiia') != states('input_select." + SELECT + "') }}"},
                    {"action": "script.radio_play", "data": {}}]})
    print(json.dumps(out, ensure_ascii=False))
    try:
        rest("POST", "/api/services/script/radio_list", {})
        print("список (%d станцій) надіслано панелі" % len(names))
    except Exception as err:  # noqa: BLE001 — панель не на зв'язку або прошивка без радіо
        print("список панелі не надіслано (%s) — панель сама попросить, коли підключиться" % str(err)[:80])


def status():
    from ha_ws import rest
    st = {s["entity_id"]: s for s in rest("GET", "/api/states")}
    for e in ("input_select." + SELECT, "switch.panel_ha_radio", "sensor.panel_ha_radio", "sensor.panel_ha_radio_stantsiia",
              "number.panel_ha_guchnist_radio", "script.radio_play", "script.radio_stop", "script.radio_list", "media_player.panel_ha_speaker",
              "sensor.panel_ha_zvuk_ostannii_potik", "sensor.panel_ha_vidlunnia_ostannie_movlennia"):
        s = st.get(e)
        print("%-52s %s" % (e, "НЕМАЄ" if s is None else str(s["state"])[:150]))
    cur = ha_stations()
    if cur:
        hid = [x["name"] for x in cur["stations"] if x.get("hidden")]
        bad = [x["name"] for x in cur["stations"] if x.get("ok") is False]
        print("список у HA: %d станцій, на панелі %d; через HA — %d; приховані: %s; не відповіли на останній перевірці: %s" % (
            cur["count"], len(cur["names"]), sum(1 for x in cur["stations"] if x.get("via") == "ha"), hid or "немає", bad or "немає"))
    sv = [x for x in rest("GET", "/api/services") if x["domain"] in ("esphome", "online_assistant")]
    for d in sv:
        print(d["domain"] + ":", ", ".join(sorted(k for k in d["services"] if "radio" in k)) or "(служб радіо немає)")


if __name__ == "__main__":
    if "--probe" in sys.argv:
        do_probe()
    elif "--status" in sys.argv:
        status()
    elif "--pull" in sys.argv:
        pull()
    else:
        deploy()
