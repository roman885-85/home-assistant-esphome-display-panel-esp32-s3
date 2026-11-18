# -*- coding: utf-8 -*-
"""Живі перевірки після оновлення чи перезапуску HA (лише читання, без звуку): версії, інтеграції не в роботі, нові
недоступні сутності проти знімка audit.py, журнал помилок від запуску, «Ремонти», автоматизації, «Енергія» й
статистика, голосові команди текстом (світло — лише коли світильник поза мережею, щоб нічого не ввімкнути), синтез
кожного помічника (довжина звуку), частота оновлення ключових датчиків за 60 с, зовнішня адреса, доповнення,
сповіщення й спрацювання автоматизацій після запуску.
Запуск: /usr/bin/python3 tools/check_live.py [знімок_audit_до.txt] [--no-voice]"""
import datetime, json, os, re, socket, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, HA_URL, token, UA

ha = HA()
def say(t):
    """Речення-шаблон Assist → звичайна фраза: [необов'язкове] прибрати, (а|б) → а, {число} → 50."""
    t = re.sub(r"\[[^\]]*\]", "", t)
    t = re.sub(r"\(([^|)]*)[^)]*\)", r"\1", t)
    t = re.sub(r"\{[^}]*\}", "50", t)
    return " ".join(t.split())
def res(msg):
    r = ha.call(msg)
    return r.get("result") if r.get("success") else {"error": r.get("error")}
def sup(ep):
    return res({"type": "supervisor/api", "endpoint": ep, "method": "get", "timeout": 60})
def head(t):
    print("\n== " + t + " ==", flush=True)
def http(url, body=None, method=None, timeout=60):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method or ("POST" if body is not None else "GET"),
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()

head("Версії")
cfg = res({"type": "get_config"})
osi, core = sup("/os/info"), sup("/core/info")
print("ядро", ha.version, "| стан", cfg.get("state"), "| ОС", osi.get("version"), "| Supervisor", sup("/supervisor/info").get("version"))
started = None
st = res({"type": "get_states"})
S = {s["entity_id"]: s for s in st}
up = S.get("sensor.uptime") or next((s for s in st if s["entity_id"].endswith("_last_restart") or s["entity_id"] == "sensor.home_assistant_uptime"), None)

head("Інтеграції не в роботі")
ce = res({"type": "config_entries/get"})
bad = [(c["domain"], c["title"], c["state"], c.get("reason")) for c in ce if c["state"] != "loaded" and not c.get("disabled_by")]
print("записів", len(ce), "| не в роботі:", bad or "немає")

head("Недоступні сутності: нові проти знімка до оновлення")
EN = {e["entity_id"]: e for e in res({"type": "config/entity_registry/list"})}
now_bad = {e for e, s in S.items() if s["state"] in ("unavailable", "unknown")}
print("недоступних/невідомих зараз:", len(now_bad))
if len(sys.argv) > 1 and os.path.exists(sys.argv[1]):
    before = set(re.findall(r"([a-z_]+\.[a-z0-9_]+)=(?:unavailable|unknown)", open(sys.argv[1], encoding="utf-8").read()))
    new = sorted(now_bad - before); gone = sorted(before - now_bad)
    print("нові:", new or "немає"); print("ожили:", gone or "немає")

head("Журнал помилок від запуску")
logs = res({"type": "system_log/list"})
t_start = None
try:
    t_start = datetime.datetime.fromisoformat(S["sensor.home_assistant_core_last_boot"]["state"]).timestamp() if "sensor.home_assistant_core_last_boot" in S else None
except Exception:
    pass
for l in sorted(logs, key=lambda x: -x["timestamp"]):
    if l["level"] in ("ERROR", "CRITICAL", "WARNING") and (t_start is None or l["timestamp"] > t_start - 5) and time.time() - l["timestamp"] < 3 * 3600:
        print("  %-7s x%-3d %s %s: %s" % (l["level"], l["count"], datetime.datetime.fromtimestamp(l["timestamp"]).strftime("%H:%M:%S"), l["name"], " ".join(l["message"])[:230]))

head("«Ремонти»")
iss = [i for i in res({"type": "repairs/list_issues"})["issues"] if not i.get("ignored")]
print([(i["domain"], i["issue_id"], i.get("severity")) for i in iss] or "немає")

head("Автоматизації й сценарії")
from collections import Counter
for dom in ("automation", "script"):
    c = Counter(s["state"] for e, s in S.items() if e.startswith(dom + "."))
    print(dom, sum(c.values()), dict(c))

head("«Енергія» і статистика")
v = res({"type": "energy/validate"})
iss = [x for grp in (v.get("energy_sources") or []) for x in grp] + [x for grp in (v.get("device_consumption") or []) for x in grp]
print("зауваження «Енергії»:", iss or "немає")
vs = res({"type": "recorder/validate_statistics"})
print("зауваження статистики:", {k: [x.get("type") for x in v2] for k, v2 in vs.items()} if vs else "немає")

head("Голосові команди (текстом)")
light = S.get("light.sonoff_1001889aeb", {}).get("state")
# --no-voice (09.11): перша команда кожного голосового автомата має дію — таймер, яскравість/гучність екрана, нічний режим,
# екран годинника, телевізор; уночі й без власника — пропускати
VOICE_SKIP = "--no-voice" in sys.argv
# голосові автоматизації — за ідентифікатором (voice_*), назви сутностей у них українські
VOICE = sorted(e for e, r in EN.items() if r.get("platform") == "automation" and str(r.get("unique_id", "")).startswith("voice_") and e in S)
for e in VOICE:
    c = res({"type": "automation/config", "entity_id": e})
    conf = c.get("config") if isinstance(c, dict) else None
    if not conf:
        continue
    cmds = [x for t in conf.get("triggers", []) if t.get("trigger") == "conversation" for x in (t.get("command") if isinstance(t.get("command"), list) else [t.get("command")])]
    if not cmds:
        continue
    if VOICE_SKIP:
        print("  голосові команди пропущено (--no-voice)"); break
    if "light" in e and light not in ("unavailable", "unknown", None):
        print("  %-24s пропущено (світильник на зв'язку — не вмикаю)" % e); continue
    r = res({"type": "conversation/process", "text": say(cmds[0]), "language": "ru"})
    sp = (((r.get("response") or {}).get("speech") or {}).get("plain") or {}).get("speech", "") if isinstance(r, dict) else r
    print("  %-24s «%s» → %s" % (e, say(cmds[0]), sp[:150]))

head("Синтез голосів помічників")
pl = res({"type": "assist_pipeline/pipeline/list"})
for p in pl.get("pipelines", []):
    try:
        code, body = http(HA_URL + "/api/tts_get_url", {"engine_id": p.get("tts_engine"), "message": "Перевірка після оновлення: заряд батареї сто відсотків.",
                                                         "language": p.get("tts_language"), "options": {"voice": p.get("tts_voice")} if p.get("tts_voice") else {}})
        j = json.loads(body)   # «url» — з внутрішньою адресою HA; поза домом беремо шлях і власну адресу
        url = HA_URL + j["path"] if j.get("path") else j["url"]
        t0 = time.time(); code2, audio = http(url, timeout=90)
        print("  %-10s %-28s %-24s звук %6d байт за %.1f с" % (p["name"], p.get("tts_engine"), p.get("tts_voice"), len(audio), time.time() - t0))
    except Exception as ex:
        print("  %-10s %-28s ПОМИЛКА %s" % (p["name"], p.get("tts_engine"), str(ex)[:150]))
print("STT:", sorted({str(p.get("stt_engine")) for p in pl.get("pipelines", [])}), "| стан:", {e: S[e]["state"] for e in S if e.startswith("stt.")})
print("супутники:", {e: S[e]["state"] for e in S if e.startswith("assist_satellite.")})

head("Частота оновлень за 60 с")
W = ["sensor.house_power", "sensor.grid_import_power", "sensor.breaker_power", "sensor.inv_output_voltage", "sensor.inv_grid_voltage",
     "sensor.jk_bms_total_voltage", "sensor.jk_bms_bluetooth_signal", "binary_sensor.jk_bms_online_status", "sensor.grid_import_energy"]
cnt = {e: 0 for e in W}
ha.ws.send({"id": 99001, "type": "subscribe_events", "event_type": "state_changed"}); ha.ws.sock.settimeout(1)
t0 = time.time()
while time.time() - t0 < 60:
    try:
        m = ha.ws.recv()
    except socket.timeout:
        continue
    e = ((m.get("event") or {}).get("data") or {}).get("entity_id")
    if e in cnt:
        cnt[e] += 1
for e in W:
    print("  %-40s %3d за 60 с%s" % (e, cnt[e], (" (кожні %.1f с)" % (60 / cnt[e])) if cnt[e] else ""))
ha.ws.sock.settimeout(60)
ha = HA()

head("Зовнішня адреса")
try:
    t0 = time.time(); code, body = http("https://ha.example.com/manifest.json", timeout=30)
    print("  https://ha.example.com/manifest.json (без входу — /api/ без ключа HA рахує спробою входу) →", code, body[:60].decode(errors="replace"), "за %.1f с" % (time.time() - t0))
except Exception as ex:
    print("  ПОМИЛКА:", ex)

head("Доповнення")
for a in sup("/addons").get("addons", []):
    print("  %-26s %-8s %s%s" % (a["name"], a["state"], a["version"], ("  (є " + a["version_latest"] + ")") if a.get("update_available") else ""))

head("Сповіщення й спрацювання автоматизацій за останні 30 хв")
for x in res({"type": "persistent_notification/get"}):
    print("  СПОВІЩЕННЯ", x.get("notification_id"), x.get("created_at", "")[:19], (x.get("title") or "")[:50], "|", (x.get("message") or "")[:110].replace("\n", " "))
lim = time.time() - 1800
for t in res({"type": "trace/list", "domain": "automation"}):
    ts = datetime.datetime.fromisoformat(t["timestamp"]["start"]).timestamp()
    if ts > lim and t.get("script_execution") not in ("failed_conditions", "failed_single") and "keep_live" not in t["item_id"] and "breaker_reconnect" not in t["item_id"] and "target_auto" not in t["item_id"]:
        print("  СПРАЦЮВАЛА", t["item_id"], datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S"), t.get("script_execution"), t.get("error") or "")
