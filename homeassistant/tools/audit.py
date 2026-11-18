# -*- coding: utf-8 -*-
"""Повна перевірка Home Assistant одним запуском (лише читання): недоступні сутності за інтеграціями, «Ремонти»,
журнал помилок, інтеграції не в роботі, оновлення, доповнення, копії, розмір бази, автоматизації й сценарії, перевірка
«Енергії», посилання панелей на неіснуючі сутності, живі показання зі свіжістю.
Запуск: /usr/bin/python3 tools/audit.py"""
import datetime, json, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA

ha = HA()
def res(msg):
    r = ha.call(msg)
    return r.get("result") if r.get("success") else {"error": r.get("error")}
def sup(endpoint):
    return res({"type": "supervisor/api", "endpoint": endpoint, "method": "get"})
now = time.time()
def age(ts):
    t = datetime.datetime.fromisoformat(ts).timestamp()
    s = now - t
    return "%d с" % s if s < 120 else ("%d хв" % (s // 60) if s < 7200 else "%.1f год" % (s / 3600))
def head(t):
    print("\n== " + t + " ==")

states = res({"type": "get_states"})
S = {s["entity_id"]: s for s in states}
E = {e["entity_id"]: e for e in res({"type": "config/entity_registry/list"})}
entries = res({"type": "config_entries/get"})
EN = {c["entry_id"]: c for c in entries}

head("Система")
print("HA", ha.version, "| станів", len(S), "| у реєстрі", len(E), "| вимкнених у реєстрі",
      sum(1 for e in E.values() if e.get("disabled_by")))
si, ri, hi = sup("/supervisor/info"), sup("/resolution/info"), sup("/host/info")
print("Supervisor: healthy=%s supported=%s" % (si.get("healthy"), si.get("supported")),
      "| unhealthy", ri.get("unhealthy"), "| unsupported", ri.get("unsupported"))
print("Проблеми Supervisor:", [(i.get("type"), i.get("context"), i.get("reference")) for i in ri.get("issues", [])])
print("Порада Supervisor:", [(i.get("type"), i.get("context")) for i in ri.get("suggestions", [])])
print("Диск: вільно %.1f з %.1f ГБ" % (hi.get("disk_free", 0), hi.get("disk_total", 0)))
cs = sup("/core/stats")
print("Ядро: пам'ять %d МБ, процесор %.1f %%" % (cs.get("memory_usage", 0) / 1e6, cs.get("cpu_percent", 0)))
for m in ha.events({"type": "system_health/info"}, 6):
    d = (m.get("event") or {}).get("data")
    if isinstance(d, dict) and "recorder" in d:
        print("База:", d["recorder"].get("info", {}).get("estimated_db_size"))

head("Недоступні / невідомі сутності за інтеграціями")
bad = {}
for eid, s in S.items():
    if s["state"] in ("unavailable", "unknown"):
        e = E.get(eid, {})
        en = EN.get(e.get("config_entry_id"), {})
        key = "%s / %s" % (e.get("platform", "?"), en.get("title", "—"))
        bad.setdefault(key, []).append("%s=%s" % (eid, s["state"]))
print("усього:", sum(len(v) for v in bad.values()))
for k in sorted(bad, key=lambda k: -len(bad[k])):
    print(" ", k, len(bad[k]), ":", ", ".join(sorted(bad[k]))[:900])

head("Інтеграції не в роботі")
for c in entries:
    if c.get("state") != "loaded" and not c.get("disabled_by"):
        print(" ", c["domain"], "«%s»" % c["title"], c.get("state"), c.get("reason") or "")
print("вимкнені власником/мною:", [(c["domain"], c["title"]) for c in entries if c.get("disabled_by")])

head("«Ремонти»")
for i in res({"type": "repairs/list_issues"})["issues"]:
    if not i.get("dismissed_version"):
        print(" ", i["domain"], i["issue_id"], i.get("severity"), i.get("translation_key"))

head("Журнал помилок і попереджень (system_log)")
for x in sorted(res({"type": "system_log/list"}), key=lambda x: -x.get("timestamp", 0)):
    if x.get("level") in ("ERROR", "CRITICAL", "WARNING"):
        last = datetime.datetime.fromtimestamp(x["timestamp"]).strftime("%d.%m %H:%M")
        msg = (x.get("message") or [""])[0].replace("\n", " ")
        print("  %-7s x%-4s %s %s: %s" % (x["level"], x.get("count"), last, x.get("name"), msg[:230]))

head("Оновлення")
for eid, s in S.items():
    if eid.startswith("update.") and s["state"] == "on":
        a = s["attributes"]
        print(" ", a.get("title") or eid, a.get("installed_version"), "→", a.get("latest_version"))

head("Доповнення")
for a in sup("/addons").get("addons", []):
    print("  %-28s %-8s %s%s" % (a["name"], a["state"], a["version"], "  (є " + a["version_latest"] + ")" if a.get("update_available") else ""))

head("Резервні копії")
bk = sup("/backups").get("backups", [])
for b in sorted(bk, key=lambda b: b["date"]):
    print("  %s %-40s %7.1f МБ %s" % (b["date"][:16], b["name"][:40], b.get("size", 0), ",".join(b.get("location_attributes", {}).keys()) or b.get("location")))
print("  усього:", len(bk))

head("Автоматизації й сценарії")
for dom in ("automation", "script"):
    items = [s for e, s in S.items() if e.startswith(dom + ".")]
    st = {}
    for s in items:
        st[s["state"]] = st.get(s["state"], 0) + 1
    print(" ", dom, len(items), st)
    for s in items:
        if s["state"] not in ("on", "off") or (dom == "automation" and s["state"] == "off"):
            print("    ", s["entity_id"], s["state"], s["attributes"].get("friendly_name"))

head("«Енергія»: перевірка HA")
v = res({"type": "energy/validate"})
probs = []
for grp in v.get("energy_sources", []) + [v.get("device_consumption", [])]:
    for p in (grp if isinstance(grp, list) else [grp]):
        if p:
            probs.append(p)
print("  зауваження:", probs or "немає")
prefs = res({"type": "energy/get_prefs"})
print("  джерела:", json.dumps(prefs.get("energy_sources"), ensure_ascii=False)[:600])
print("  пристрої:", [d.get("stat_consumption") for d in prefs.get("device_consumption", [])])

head("Посилання панелей на неіснуючі сутності")
domains = {e.split(".")[0] for e in list(S) + list(E)}
rx = re.compile(r"\b(%s)\.[a-z0-9_]+\b" % "|".join(sorted(domains)))
dash = [None] + [d["url_path"] for d in res({"type": "lovelace/dashboards/list"})]
for u in dash:
    cfg = res({"type": "lovelace/config", "url_path": u})
    refs = set(m.group(0) for m in rx.finditer(json.dumps(cfg, ensure_ascii=False)))
    missing = sorted(r for r in refs if r not in S)
    dis = [r for r in missing if E.get(r, {}).get("disabled_by")]
    print("  %-24s посилань %3d | неіснуючих %s | вимкнених %s" % (u or "(головна)", len(refs),
          [r for r in missing if r not in dis], dis))

head("Живі показання")
KEY = [r"^switch\.breaker$", r"^sensor\.breaker_", r"^binary_sensor\.breaker_", r"^sensor\.(grid_import|house_|flow_)",
       r"^binary_sensor\.grid_available$", r"^sensor\.battery_(soc|runtime|cutoff_at|discharge)", r"^sensor\.inverter_load",
       r"^sensor\.inv_(battery_power|battery_voltage|output_voltage|grid_voltage)$", r"^sensor\.jk_bms_(link|total_voltage|state_of_charge|delta)",
       r"^weather\.", r"^input_select\.notify_voice$", r"^select\..*assistant", r"^light\.", r"^binary_sensor\..*(motion|occupancy)"]
for eid in sorted(S):
    if any(re.search(k, eid) for k in KEY):
        s = S[eid]
        a = s["attributes"]
        extra = (" phase_a=" + json.dumps(a["phase_a"])) if "phase_a" in a else ""
        print("  %-52s %-22s %-6s оновл. %s тому%s" % (eid, str(s["state"])[:22], a.get("unit_of_measurement", ""), age(s["last_updated"]), extra))

head("Частота оновлень за 10 хв")
st = datetime.datetime.fromtimestamp(now - 600, datetime.timezone.utc).isoformat()
ids = [e for e in ("sensor.grid_import_power", "sensor.house_power", "sensor.breaker_power", "sensor.inverter_load_power",
                   "sensor.battery_soc", "sensor.jk_bms_link_state") if e in S]
h = res({"type": "history/history_during_period", "start_time": st, "entity_ids": ids, "minimal_response": True,
         "no_attributes": False, "significant_changes_only": False})
for k, vv in h.items():
    print("  %-34s %4d записів" % (k, len(vv)))
