# -*- coding: utf-8 -*-
"""Налаштування сповіщень (власник 04.11: «что и когда оповещается и выключатели для типов оповещений»):
години озвучки на панелі — помічники input_datetime.notify_voice_from / notify_voice_until (типово 07:00 і 22:00;
«з 22:00 до 07:00» теж можна — тоді озвучка лише вночі) і умова часу в script.notify_send за ними замість зашитих
07:00–22:00; **швидкий голос без інтернету** (власник 04.11: «добавь быстрый голос Piper без интернета (средняя модель) и
сделай, чтобы уведомления сами переходили на него, когда нет интернета»): помічник «Лада (Piper, швидка…)» —
`uk_UA-ukrainian_tts-medium` (мовці lada 0, mykyta 1, tetiana 2; конвеєр Assist мовця не задає — звучить 0, Лада), той самий
голос у списку input_select.notify_voice, і перемикач input_boolean.notify_voice_offline: коли binary_sensor.internet_available
не «on», а вибрано голос Edge (без інтернету він мовчить) — сповіщення й тест звуку озвучує Лада. «Висока» якість Piper
(Тетяна, Микита, Олекса) працює й без інтернету, але на цьому NAS ~6× повільніше за реальний час — її не підміняємо.
Повторний запуск нічого не змінює. Копії скриптів — notify/script_notify_send.json, notify/scripts.json.
Запуск: /usr/bin/python3 tools/mk_notify_settings.py   (поза домом — HA_URL=https://ha.example.com)"""
import json, os, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, HA_URL, token, UA

ROOT = os.path.expanduser("~/Documents/homeassistant")
HOURS = [("notify_voice_from", "Сповіщення: озвучувати з", "mdi:clock-start", "07:00:00"),
         ("notify_voice_until", "Сповіщення: озвучувати до", "mdi:clock-end", "22:00:00")]

def rest(method, path, body=None):
    req = urllib.request.Request(HA_URL + path, data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None, method=method,
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())

ha = HA()
have = {x["id"]: x for x in ha.call({"type": "input_datetime/list"})["result"]}
for hid, name, icon, default in HOURS:
    new = hid not in have
    if new:
        r = ha.call({"type": "input_datetime/create", "name": hid, "has_date": False, "has_time": True, "icon": icon})
        assert r.get("success") and r["result"]["id"] == hid, r
    r = ha.call({"type": "input_datetime/update", "input_datetime_id": hid, "name": name, "has_date": False, "has_time": True, "icon": icon})
    assert r.get("success"), r
    if new:
        ha.call({"type": "call_service", "domain": "input_datetime", "service": "set_datetime",
                 "target": {"entity_id": "input_datetime." + hid}, "service_data": {"time": default}})
    print("input_datetime.%s — %s" % (hid, "створено, " + default[:5] if new else "є"))

FAST = "Лада (Piper, швидка, без інтернету)"
# Голоси сповіщень: назва в input_select.notify_voice → [рушій, мова, голос, мовець?]
from voices import EDGE   # 13.11 (Т115): рушій голосів Edge — один на все (tools/voices.py)
VOICES = [("Поліна (Edge)", [EDGE, "uk-UA", "uk-UA-PolinaNeural"]),
          ("Остап (Edge)", [EDGE, "uk-UA", "uk-UA-OstapNeural"]),
          ("Тетяна (Piper, без інтернету)", ["tts.piper", "uk_UA", "uk_UA-tetiana-high"]),
          ("Микита (Piper, без інтернету)", ["tts.piper", "uk_UA", "uk_UA-mykyta-high"]),
          ("Олекса (Piper, без інтернету)", ["tts.piper", "uk_UA", "uk_UA-oleksa-high"]),
          (FAST, ["tts.piper", "uk_UA", "uk_UA-ukrainian_tts-medium", "lada"])]
VOICE_PICK = ("{% set v = states('input_select.notify_voice') %}{% set m = " + json.dumps(dict(VOICES), ensure_ascii=False) + " %}"
              "{% set e = m.get(v, m['Поліна (Edge)']) %}"
              "{% if e[0] != 'tts.piper' and is_state('input_boolean.notify_voice_offline', 'on') and not is_state('binary_sensor.internet_available', 'on') %}"
              "{% set e = m['" + FAST + "'] %}{% endif %}")
VOICE_TAIL = "&language={{ e[1] }}&voice={{ e[2] }}{{ ('&speaker=' ~ e[3]) if e | count > 3 else '' }}"

# перемикач «без інтернету — Лада»
have_b = {x["id"]: x for x in ha.call({"type": "input_boolean/list"})["result"]}
if "notify_voice_offline" not in have_b:
    # без «initial»: з ним HA після кожного перезапуску ставив би «увімкнено» поверх вибору власника (08.11 22:30)
    r = ha.call({"type": "input_boolean/create", "name": "notify_voice_offline", "icon": "mdi:web-off"})
    assert r.get("success") and r["result"]["id"] == "notify_voice_offline", r
    ha.call({"type": "call_service", "domain": "input_boolean", "service": "turn_on", "target": {"entity_id": "input_boolean.notify_voice_offline"}})
    print("input_boolean.notify_voice_offline — створено, увімкнено")
r = ha.call({"type": "input_boolean/update", "input_boolean_id": "notify_voice_offline", "name": "Сповіщення: без інтернету — голос Лада (Piper)", "icon": "mdi:web-off"})
assert r.get("success"), r

# список голосів — один вибір для всього (08.11, tools/voices.py; Piper з вибору прибрано, додано Google)
from voices import NAMES as names
sel = next(x for x in ha.call({"type": "input_select/list"})["result"] if x["id"] == "notify_voice")
if sel["options"] != names:
    r = ha.call({"type": "input_select/update", "input_select_id": "notify_voice", "name": sel["name"], "icon": sel.get("icon") or "mdi:account-voice", "options": names})
    assert r.get("success"), r
    print("input_select.notify_voice:", names)

# помічник Assist «Лада» (копія налаштувань «Тетяни»: розпізнавання, розмова, лише інший голос)
pl = ha.call({"type": "assist_pipeline/pipeline/list"})["result"]["pipelines"]
if not [p for p in pl if p["name"].startswith("Лада")]:
    t = next(p for p in pl if p["name"].startswith("Тетяна"))
    newp = {k: v for k, v in t.items() if k != "id"}
    newp.update({"name": "Лада (Piper, укр., швидка, без інтернету)", "tts_voice": "uk_UA-ukrainian_tts-medium"})
    r = ha.call(dict(newp, type="assist_pipeline/pipeline/create"))
    assert r.get("success"), r
    print("помічник:", r["result"]["name"], r["result"]["id"])

def patch_voice(node):
    """Замінити вибір голосу в media_content_id (обидва скрипти: сповіщення й тест звуку)."""
    n = 0
    if isinstance(node, dict):
        for k, v in list(node.items()):
            if k == "media_content_id" and isinstance(v, str) and "('&voice=' ~ e[2]) if e[2]" in v:
                continue   # уже за єдиним вибором голосу (tools/mk_voice_unify.py)
            if k == "media_content_id" and isinstance(v, str) and "input_select.notify_voice" in v and VOICE_PICK not in v:
                a = v.index("{% set v = states('input_select.notify_voice') %}")
                b = v.index("{% set e = m.get(v, m['Поліна (Edge)']) %}") + len("{% set e = m.get(v, m['Поліна (Edge)']) %}")
                if "{% if e[0] != 'tts.piper'" in v[b:b + 40]:           # стара версія вибору з підміною — до кінця {% endif %}
                    b = v.index("{% endif %}", b) + len("{% endif %}")
                v = v[:a] + VOICE_PICK + v[b:]
                tail = v.index("&language={{ e[1] }}")
                v = v[:tail] + VOICE_TAIL + v[v.index("}}", v.index("&voice={{ e[2] }}") + 5) + 2:] if "&speaker=" not in v else v
                node[k] = v; n += 1
            else:
                n += patch_voice(v)
    elif isinstance(node, list):
        for x in node:
            n += patch_voice(x)
    return n

cfg = rest("GET", "/api/config/script/config/notify_send")
txt = json.dumps(cfg, ensure_ascii=False)
old = '{"condition": "time", "after": "07:00:00", "before": "22:00:00"}'
new = '{"condition": "time", "after": "input_datetime.notify_voice_from", "before": "input_datetime.notify_voice_until"}'
txt = txt.replace(old, new).replace("Удень (07:00–22:00) ще й озвучує", "У години озвучки (input_datetime.notify_voice_from…until, типово 07:00–22:00) ще й озвучує")
if txt != json.dumps(cfg, ensure_ascii=False):
    cfg = json.loads(txt)
    print("script.notify_send:", rest("POST", "/api/config/script/config/notify_send", cfg))
else:
    print("script.notify_send: уже за помічниками" if new in txt else "script.notify_send: умову часу НЕ знайдено")
if patch_voice(cfg):
    print("script.notify_send (голос):", rest("POST", "/api/config/script/config/notify_send", cfg))

# Вимова (власник 05.11: «м. Дніпро произносится не как місто Дніпро, а как написано М — пауза — Дніпро … в других
# моментах также исправить»): перед озвучкою текст сповіщення — словами: скорочення («м.», «обл.», «р-н»), а одиниці
# після чисел — повними словами в потрібній формі («24,49 В» → «вольта», «10 А» → «ампер», «2,7 кВт·год» → «кіловат-
# години», «5 хв» → «хвилин»); інакше Edge читав «В» і «А» як прийменник і сполучник. Значки — геть, як і було.
# 08.11: прохід — tools/say_pass.py (спільний з відповідями голосових команд): рід числівників перед годиною/хвилиною
# («одна хвилина», «на одну годину»), знахідний після «на/за/вже/було/тривала…», десяткова кома, «від … до …» для дробів,
# велика літера на початку речення; для Лади (цифр не читає) — усі числа й час словами.
from say_pass import jinja as say_jinja
# Лада озвучить: вибрано її, або вибрано Edge, а інтернету немає й увімкнено «без інтернету — Лада» (як VOICE_PICK)
LADA = ("(('Лада' in states('input_select.notify_voice')) or ('Piper' not in states('input_select.notify_voice') "
        "and is_state('input_boolean.notify_voice_offline', 'on') and not is_state('binary_sensor.internet_available', 'on')))")
SAY = say_jinja("(((title ~ '. ') if title is defined and title else '') ~ message)", LADA, strip_extra=True)
OLD_MSG = ("{{ (((title ~ '. ') if title is defined and title else '') ~ message) | regex_replace('[\\U0001F000-\\U0001FAFF\\u2300-\\u23FF"
           "\\u2600-\\u27BF\\u2B00-\\u2BFF\\uFE0F\\u200D]', '') | regex_replace('\\\\s+', ' ') | trim | urlencode }}")
def patch_say(cfg):
    """крок «say» перед озвучкою і message={{ say | urlencode }} в адресі"""
    seq = cfg["sequence"]
    changed = False
    # крок уже є — лише оновити сам вираз, якщо змінився
    for st in seq:
        if isinstance(st, dict) and "say" in (st.get("variables") or {}):
            if st["variables"]["say"] == SAY:
                return False
            st["variables"]["say"] = SAY
            return True
    for i, st in enumerate(seq):
        t = json.dumps(st, ensure_ascii=False)
        if "play_media" not in t or "media_content_id" not in t:
            continue
        if "say | urlencode" in t:
            return False
        new_t = t.replace(json.dumps(OLD_MSG, ensure_ascii=False)[1:-1], "{{ say | urlencode }}")
        if new_t == t:
            print("УВАГА: вираз озвучки не знайдено — вимову не підключено"); return False
        seq[i] = json.loads(new_t)
        seq.insert(i, {"variables": {"say": SAY}})
        changed = True
        break
    return changed
cfg = rest("GET", "/api/config/script/config/notify_send")
if patch_say(cfg):
    print("script.notify_send (вимова):", rest("POST", "/api/config/script/config/notify_send", cfg))
    json.dump(cfg, open(os.path.join(ROOT, "notify/script_notify_send.json"), "w"), ensure_ascii=False, indent=1)
json.dump(cfg, open(os.path.join(ROOT, "notify/script_notify_send.json"), "w"), ensure_ascii=False, indent=1)
allc = json.load(open(os.path.join(ROOT, "notify/scripts.json")))
allc["notify_send"] = cfg
st_cfg = rest("GET", "/api/config/script/config/panel_sound_test")
# Тест звуку — незмінна фраза (власник 04.11: «тест звука тормозит, работает через раз»): з часом у фразі вона щохвилини
# нова, і HA щоразу синтезував її заново — Поліна (Edge) звучала через 4–5 с після натиску, і натиск повторювали. Незмінну
# фразу HA бере з кешу (у пам'яті й /config/tts) — звук за частку секунди; синтез — лише вперше для кожного голосу.
OLD_PHRASE = "('Перевірка звуку. Голос панелі працює. Зараз ' ~ now().strftime('%H:%M') ~ '.')"
NEW_PHRASE = "'Перевірка звуку. Голос панелі працює.'"
phrase_fix = OLD_PHRASE in json.dumps(st_cfg, ensure_ascii=False)
if phrase_fix:
    st_cfg = json.loads(json.dumps(st_cfg, ensure_ascii=False).replace(OLD_PHRASE, NEW_PHRASE))
if patch_voice(st_cfg) or phrase_fix:
    print("script.panel_sound_test (голос, фраза):", rest("POST", "/api/config/script/config/panel_sound_test", st_cfg))
allc["panel_sound_test"] = st_cfg
json.dump(allc, open(os.path.join(ROOT, "notify/scripts.json"), "w"), ensure_ascii=False, indent=1)

# ---- Світлодіод панелі (власник 08.11 19:45: «добавь световое оповещение событий и действий светодиодом»): при кожному
# сповіщенні — і вночі, коли голосом не каже, — вид події «вид|мітка часу» в input_text.panel_event; панель (update_led,
# прошивка з 08.11 20:xx) блимає кольором виду і лишає «нове сповіщення», доки не торкнуться екрана. Вид — за значком і
# словами заголовка (tools/mk_automations.py): alarm, clear, grid_off, grid_on, fault, ok, warn, done, info.
EVENT_TPL = ("{%- set t = (title | default('')) -%}"
             "{%- set k = 'alarm' if t.startswith('🚨') else ('clear' if t.startswith('✅ Відбій') else ('grid_off' if t.startswith('⚡') else "
             "('grid_on' if t.startswith('✅ Світло') else ('fault' if (t.startswith('🛑') or t.startswith('📡') or 'Помилка' in t or "
             "'не вдалася' in t or 'BMS повідомляє' in t or 'пропала' in t) else ('ok' if (t.startswith('✅') or 'на зв’язку' in t or "
             "\"на зв'язку\" in t) else ('warn' if (t[:1] in ['⏳', '⚠'] or t.startswith('🔋') or t.startswith('💾') or t.startswith('🗄')) "
             "else ('done' if 'завершено' in t else 'info'))))))) -%}{{ k }}|{{ now().timestamp() | int }}")
_have_ev = {x["id"] for x in ha.call({"type": "input_text/list"})["result"]}
if "panel_event" not in _have_ev:
    r = ha.call({"type": "input_text/create", "name": "panel_event", "min": 0, "max": 40, "mode": "text", "icon": "mdi:led-on"})
    assert r.get("success") and r["result"]["id"] == "panel_event", r
    print("input_text.panel_event — створено")
r = ha.call({"type": "input_text/update", "input_text_id": "panel_event", "name": "Панель: подія для світлодіода", "min": 0, "max": 40,
             "mode": "text", "icon": "mdi:led-on"})
assert r.get("success"), r
cfg = rest("GET", "/api/config/script/config/notify_send")
seq = cfg["sequence"]
ev_set = {"action": "input_text.set_value", "target": {"entity_id": "input_text.panel_event"}, "data": {"value": EVENT_TPL}, "continue_on_error": True}
# Т86 (10.11, власник: «световые оповещения - тоже с переключателями»): світлодіод за видами — input_boolean.notify_led_<вид>
# (подію panel_event прошивка бере лише для світлодіода: спалах кольором і «нове сповіщення»); без виду — як раніше
ev_step = {"if": [{"condition": "template",
                   "value_template": "{{ kind is not defined or not kind or states('input_boolean.notify_led_' ~ kind) != 'off' }}"}],
           "then": [ev_set]}
cur = [i for i, st in enumerate(seq) if isinstance(st, dict) and '"input_text.panel_event"' in json.dumps(st, ensure_ascii=False)]
if cur:
    if seq[cur[0]] != ev_step:
        seq[cur[0]] = ev_step
        print("script.notify_send (подія світлодіода, оновлено):", rest("POST", "/api/config/script/config/notify_send", cfg))
else:
    pos = [i for i, st in enumerate(seq) if isinstance(st, dict) and (st.get("target") or {}).get("entity_id") == "input_text.last_notification"]
    assert pos, "у script.notify_send немає кроку last_notification"
    seq.insert(pos[0] + 1, ev_step)
    print("script.notify_send (подія світлодіода):", rest("POST", "/api/config/script/config/notify_send", cfg))
json.dump(cfg, open(os.path.join(ROOT, "notify/script_notify_send.json"), "w"), ensure_ascii=False, indent=1)
allc = json.load(open(os.path.join(ROOT, "notify/scripts.json")))
allc["notify_send"] = cfg
json.dump(allc, open(os.path.join(ROOT, "notify/scripts.json"), "w"), ensure_ascii=False, indent=1)

# ---- Куди: дзвіночок HA — завжди, Telegram — додатково (08.11 21:50: з підключеним Telegram сповіщення йшли лише туди —
# дзвіночок HA їх більше не отримував, а збій Telegram загубив би сповіщення зовсім; довідка ж обіцяє «і туди, і туди»)
cfg = rest("GET", "/api/config/script/config/notify_send")
seq = cfg["sequence"]
TG_COND = "{{ target.startswith('notify.') and target in (states.notify | map(attribute='entity_id') | list) }}"
BELL = {"action": "persistent_notification.create",
        "data": {"title": "{{ title | default('Home Assistant') }}", "message": "{{ message }}",
                 "notification_id": "{{ ('n_' ~ tag) if (tag is defined and tag) else ('n' ~ (now().timestamp() * 1000000) | int) }}"}}
# 08.11 22:00 (власник: «полную интеграцию и интерактивность для бота»): у Telegram — з кнопками під повідомленням
# за видом (тег): плита — «Вимкнути плиту», прання — «Прання», тривога — «Тривога», світло/батарея — «Батарея»
TG_KB = ("{% set tg = tag | default('') %}{% set t = title | default('') %}"
         "{{ (['🔥 Вимкнути плиту:/hob_off, 📊 Стан:/status'] if 'вимкнул' not in t else ['📊 Стан:/status']) if tg.startswith('hob') "
         "else (['🧺 Прання:/washer, 📊 Стан:/status'] if tg.startswith('washer') "
         "else (['🚨 Тривога:/alarm, 📊 Стан:/status'] if tg.startswith('alarm') "
         "else (['🔋 Батарея:/battery, 📊 Стан:/status'] if tg in ['grid', 'battery_low', 'battery_runtime', 'bms_error', 'bms_link', 'breaker', 'breaker_link', 'inverter_link'] "
         "else ['📊 Стан:/status']))) }}")
TG_STEP = {"if": [{"condition": "template", "value_template": TG_COND}],
           "then": [{"action": "telegram_bot.send_message",
                     # 08.11 22:00: уночі (поза годинами озвучки) — без звуку, крім важливого: тривоги, «скоро відключення»,
                     # низький заряд, плита, помилка BMS, вибило автомат. 22:40: відбій тривоги (той самий тег alarm_*, заголовок
                     # «✅ Відбій …») і «🍳 Плита вимкнулась» уночі — теж без звуку: дії не потребують, будити заради них не варто
                     "data": {"entity_id": "{{ target }}", "parse_mode": "plain_text", "inline_keyboard": TG_KB,
                              "disable_notification": "{% set tg = tag | default('') %}{% set f = states('input_datetime.notify_voice_from') %}"
                                                      "{% set u = states('input_datetime.notify_voice_until') %}{% set n = now().strftime('%H:%M:%S') %}"
                                                      "{% set day = (f <= n < u) if f <= u else (n >= f or n < u) %}"
                                                      "{% set tt = title | default('') %}"
                                                      "{{ (not day) and not ((tg.startswith('alarm') and not tt.startswith('✅'))"
                                                      " or (tg in ['battery_runtime', 'battery_low', 'hob', 'bms_error', 'breaker'] and not (tg == 'hob' and 'вимкнул' in tt))) }}",
                              "message": "{{ ((title ~ '\n') if (title is defined and title) else '') ~ message }}"},
                     "continue_on_error": True}]}
for i, st in enumerate(seq):
    _then = json.dumps(st.get("then"), ensure_ascii=False) if isinstance(st, dict) else ""
    if isinstance(st, dict) and "if" in st and ("notify.send_message" in _then or "telegram_bot.send_message" in _then) and "{{ target }}" in _then:
        if st == TG_STEP:
            break
        seq[i:i + 1] = [TG_STEP] if "persistent_notification.create" not in json.dumps(st.get("else"), ensure_ascii=False) else [TG_STEP, BELL]
        print("script.notify_send (дзвіночок завжди + Telegram):", rest("POST", "/api/config/script/config/notify_send", cfg))
        json.dump(cfg, open(os.path.join(ROOT, "notify/script_notify_send.json"), "w"), ensure_ascii=False, indent=1)
        _allc = json.load(open(os.path.join(ROOT, "notify/scripts.json")))
        _allc["notify_send"] = cfg
        json.dump(_allc, open(os.path.join(ROOT, "notify/scripts.json"), "w"), ensure_ascii=False, indent=1)
        break

# ---- «Перевірити Telegram» (08.11): перевірне повідомлення в підключений чат; не підключено — пояснення в HA
TG_TEST = {"alias": "Сповіщення: перевірити Telegram", "mode": "single", "icon": "mdi:message-check-outline",
           "description": "Кнопка «Перевірити Telegram» на сторінках «Сповіщення» і «Система».",
           "sequence": [{"if": [{"condition": "template", "value_template": "{{ states('input_text.notify_target').startswith('notify.') }}"}],
                         "then": [{"action": "notify.send_message", "target": {"entity_id": "{{ states('input_text.notify_target') }}"},
                                   "data": {"message": "🔔 Перевірка: Home Assistant надсилає сповіщення в Telegram ({{ now().strftime('%H:%M') }})."},
                                   "continue_on_error": True},
                                  {"action": "persistent_notification.create",
                                   "data": {"title": "Telegram", "message": "Перевірне повідомлення надіслано ({{ states('input_text.notify_target') }}) — подивіться в Telegram."}}],
                         "else": [{"action": "persistent_notification.create",
                                   "data": {"title": "Telegram ще не підключено",
                                            "message": "Кроки — на сторінці «Сповіщення» → «Telegram-бот» (і в «Огляд» → «Система»)."}}]}]}
print("script.notify_test_telegram:", rest("POST", "/api/config/script/config/notify_test_telegram", TG_TEST))

# ---- Помічник на панелі без інтернету — Лада, з інтернетом — назад (власник 04.11: «сделай, чтобы помощник на панели без
# интернета сам переходил на Ладу, а с интернетом возвращался на прежний голос»). Вибори помічника — select.panel_ha_assistant
# і _2 (по одному на слово-пробудження; це сутності самого HA, доступні й коли панель поза мережею). Попередній вибір —
# у input_text.panel_assistant_saved / _2_saved. Логіка — script.panel_assistant_apply (поле force — для перевірки на
# замінниках), запускає automation.panel_assistant_offline (mk_automations.py). Перемикач — той самий
# input_boolean.notify_voice_offline («без інтернету — Лада»: і сповіщення, і помічник).
LADA_PIPE = "Лада (Piper, укр., швидка, без інтернету)"
have_t = {x["id"]: x for x in ha.call({"type": "input_text/list"})["result"]}
for tid, name in (("panel_assistant_saved", "Помічник: голос до переходу на Ладу (1)"), ("panel_assistant_2_saved", "Помічник: голос до переходу на Ладу (2)")):
    if tid not in have_t:
        r = ha.call({"type": "input_text/create", "name": tid, "min": 0, "max": 255, "mode": "text", "icon": "mdi:account-voice"})
        assert r.get("success") and r["result"]["id"] == tid, r
        ha.call({"type": "call_service", "domain": "input_text", "service": "set_value", "target": {"entity_id": "input_text." + tid}, "service_data": {"value": ""}})
        print("input_text.%s — створено" % tid)
    r = ha.call({"type": "input_text/update", "input_text_id": tid, "name": name, "min": 0, "max": 255, "mode": "text", "icon": "mdi:account-voice"})
    assert r.get("success"), r
r = ha.call({"type": "input_boolean/update", "input_boolean_id": "notify_voice_offline", "name": "Голос: без інтернету — Лада (сповіщення й помічник)", "icon": "mdi:web-off"})
assert r.get("success"), r
APPLY = {
  "alias": "Помічник: без інтернету — Лада, з інтернетом — попередній голос",
  "description": "Для одного вибору помічника панелі (sel) і його сховища попереднього голосу (saved). Без інтернету (датчик «Інтернет» «off» ≥ 1 хв) і з "
                 "увімкненим «без інтернету — Лада»: якщо вибрано голос, якому потрібен інтернет (не Piper), — запам'ятати його й поставити Ладу. З "
                 "інтернетом (≥ 2 хв) або коли перемикач вимкнено: якщо досі Лада — повернути запам'ятований; якщо за цей час вибрали інше вручну — не чіпати. "
                 "force: offline / online — для перевірки.",
  "mode": "queued", "max": 10,
  "fields": {"sel": {"description": "select помічника", "example": "select.panel_ha_assistant"},
             "saved": {"description": "input_text для попереднього вибору", "example": "input_text.panel_assistant_saved"},
             "force": {"description": "auto (типово) / offline / online — для перевірки", "example": "auto"}},
  "sequence": [
    {"variables": {
       "lada": LADA_PIPE,
       "cur": "{{ states(sel) }}",
       "prev": "{{ states(saved) }}",
       "opts": "{{ state_attr(sel, 'options') or [] }}",
       "net": "{% set s = states.binary_sensor.internet_available %}{{ 'online' if s is not none and s.state == 'on' and (now() - s.last_changed).total_seconds() >= 120 "
              "else ('offline' if s is not none and s.state == 'off' and (now() - s.last_changed).total_seconds() >= 60 else 'wait') }}",
       "want": "{% set f = force | default('auto') %}{{ f if f in ['offline', 'online'] else ('online' if is_state('input_boolean.notify_voice_offline', 'off') else net) }}"}},
    {"condition": "template", "value_template": "{{ cur not in ['unavailable', 'unknown', 'none', ''] }}"},
    {"choose": [
      {"conditions": [{"condition": "template", "value_template": "{{ want == 'offline' and 'Piper' not in cur and lada in opts }}"}],
       "sequence": [{"action": "input_text.set_value", "target": {"entity_id": "{{ saved }}"}, "data": {"value": "{{ cur }}"}},
                    {"action": "{{ sel.split('.')[0] }}.select_option", "target": {"entity_id": "{{ sel }}"}, "data": {"option": "{{ lada }}"}}]},
      {"conditions": [{"condition": "template", "value_template": "{{ want == 'online' and prev not in ['', 'unknown', 'unavailable'] }}"}],
       "sequence": [{"if": [{"condition": "template", "value_template": "{{ cur == lada }}"}],
                     "then": [{"action": "{{ sel.split('.')[0] }}.select_option", "target": {"entity_id": "{{ sel }}"},
                               "data": {"option": "{{ prev if prev in opts else 'preferred' }}"}}]},
                    {"action": "input_text.set_value", "target": {"entity_id": "{{ saved }}"}, "data": {"value": ""}}]}]}]}
print("script.panel_assistant_apply:", rest("POST", "/api/config/script/config/panel_assistant_apply", APPLY))
allc["panel_assistant_apply"] = APPLY
json.dump(allc, open(os.path.join(ROOT, "notify/scripts.json"), "w"), ensure_ascii=False, indent=1)


# Т81 (10.11, власник: «Добавить выключатели голосовых оповещений в ha»; «все выключатели в панели настройки дисплея в ha»):
# озвучка за видами — input_boolean.notify_say_<вид>. Вимкнено — цей вид панель не озвучує; Telegram, сповіщення в HA,
# екран і світлодіод — як були (їх вимикають перемикачі «Сповіщення: …»). Вид приходить у script.notify_send полем kind
# (tools/mk_automations.py ставить його кожному виклику за перемикачем автомата); без kind — лише головний «Озвучувати».
SAY = [("grid", "Озвучувати: світло й автомат", "mdi:transmission-tower"),
       ("battery", "Озвучувати: батарея", "mdi:battery-alert-variant-outline"),
       ("inverter", "Озвучувати: інвертор", "mdi:sine-wave"),
       ("washer", "Озвучувати: пральна машина", "mdi:washing-machine"),
       ("hob", "Озвучувати: плита", "mdi:stove"),
       ("alarm", "Озвучувати: тривоги", "mdi:alarm-light-outline"),
       ("system", "Озвучувати: система", "mdi:server-network"),
       ("reminder", "Озвучувати: нагадування", "mdi:bell-ring-outline"),
       ("timer", "Озвучувати: таймер", "mdi:timer-outline")]
have_b = {x["id"]: x for x in ha.call({"type": "input_boolean/list"})["result"]}
LED = [("grid", "Світлодіод: світло й автомат", "mdi:transmission-tower"),
       ("battery", "Світлодіод: батарея", "mdi:battery-alert-variant-outline"),
       ("inverter", "Світлодіод: інвертор", "mdi:sine-wave"),
       ("washer", "Світлодіод: пральна машина", "mdi:washing-machine"),
       ("hob", "Світлодіод: плита", "mdi:stove"),
       ("alarm", "Світлодіод: тривоги", "mdi:alarm-light-outline"),
       ("system", "Світлодіод: система", "mdi:server-network"),
       ("reminder", "Світлодіод: нагадування", "mdi:bell-ring-outline")]
for k, name, icon in SAY + [("led_" + k, n, i) for k, n, i in LED]:
    hid = ("notify_" + k) if k.startswith("led_") else ("notify_say_" + k)
    new = hid not in have_b
    if new:
        r = ha.call({"type": "input_boolean/create", "name": hid, "icon": icon})
        assert r.get("success") and r["result"]["id"] == hid, r
    r = ha.call({"type": "input_boolean/update", "input_boolean_id": hid, "name": name, "icon": icon})
    assert r.get("success"), r
    if new:   # нові — увімкнені: поведінка як до вимикачів
        ha.call({"type": "call_service", "domain": "input_boolean", "service": "turn_on", "target": {"entity_id": "input_boolean." + hid}})
    print("input_boolean.%s — %s" % (hid, "створено, увімкнено" if new else "є"))

KIND_COND = {"condition": "template",
             "value_template": "{{ kind is not defined or not kind or states('input_boolean.notify_say_' ~ kind) != 'off' }}"}
cfg = rest("GET", "/api/config/script/config/notify_send")
ch = False
if "kind" not in cfg.get("fields", {}):
    cfg.setdefault("fields", {})["kind"] = {"name": "Вид", "description": "Необов'язково: вид сповіщення (grid, battery, inverter, washer, hob, alarm, "
                                            "system, reminder) — озвучка лише якщо ввімкнено «Озвучувати: …» цього виду.", "selector": {"text": {}}}
    ch = True
for step in cfg["sequence"]:
    conds = step.get("if") if isinstance(step, dict) else None
    if conds and any(c.get("entity_id") == "input_boolean.notify_voice_panel" for c in conds if isinstance(c, dict)):
        if not any("notify_say_" in json.dumps(c, ensure_ascii=False) for c in conds):
            conds.append(KIND_COND)
            ch = True
if ch:
    print("script.notify_send (озвучка за видами):", rest("POST", "/api/config/script/config/notify_send", cfg))
    json.dump(cfg, open(os.path.join(ROOT, "notify/script_notify_send.json"), "w"), ensure_ascii=False, indent=1)
else:
    print("script.notify_send: озвучка за видами вже є")
