#!/usr/bin/python3
# Т99: серія «тихих» сеансів через HA (без журналу панелі): «Okay Nabu» у мікрофон → чи почала панель слухати
# (assist_satellite → listening), чекати кінця (idle), наступна спроба. Зависання = слово двічі поспіль не почуто
# (друга спроба через 7 с — сторож слова за 5 с увімкнув би його, якби помічник був вільний). Друге слово на час перевірки —
# «Okay Nabu», потім вертається те, що було. HA_URL — як у ha_ws.
import sys, os, time, json, datetime, urllib.request
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
import ha_ws
N = int(sys.argv[1]) if len(sys.argv) > 1 else 20
SAT = "assist_satellite.panel_ha_assist_satellite"; WW2 = "select.panel_ha_slovo_dlia_onlain_pomichnika"
PID = "01j9ekxxgrajvnq3c1tjt96tcc"
H = {"Authorization": "Bearer " + ha_ws.token(), "User-Agent": ha_ws.UA}
def state(e):
    return json.load(urllib.request.urlopen(urllib.request.Request(f"{ha_ws.HA_URL}/api/states/{e}", headers=H), timeout=20))["state"]
def call(domain, svc, data):
    rq = urllib.request.Request(f"{ha_ws.HA_URL}/api/services/{domain}/{svc}", data=json.dumps(data).encode(), method="POST",
                                headers=dict(H, **{"Content-Type": "application/json"}))
    urllib.request.urlopen(rq, timeout=30).read()
def wait_state(want, limit):
    t0 = time.time()
    while time.time() - t0 < limit:
        s = state(SAT)
        if s in want: return s, time.time() - t0
        time.sleep(0.3)
    return None, limit
def attempt():
    call("esphome", "ha_panel_mic_inject", {"clip": 2, "level_db": -25})
    s, dt = wait_state(("listening", "processing", "responding"), 4.5)
    if s is None: return "не почуто"
    s2, dt2 = wait_state(("idle",), 45)
    time.sleep(2.0)
    return "ok" if s2 else "без кінця 45 с"
orig = state(WW2)
print("друге слово було:", orig)
call("select", "select_option", {"entity_id": WW2, "option": "Okay Nabu"}); time.sleep(6)
t_start = datetime.datetime.now(datetime.timezone.utc)
res = []; stuck = 0
try:
    for k in range(1, N + 1):
        r = attempt()
        if r == "не почуто":
            time.sleep(7); r2 = attempt()
            r = "не почуто, повтор: " + r2
            if r2 == "не почуто": stuck += 1
        res.append(r)
        print(f"{time.strftime('%H:%M:%S')} спроба {k}: {r}", flush=True)
        if stuck: print("ЗАВИСАННЯ"); break
finally:
    call("select", "select_option", {"entity_id": WW2, "option": orig}); time.sleep(3)
    print("друге слово повернуто:", state(WW2))
# проміжок «кінець мови → кінець сеансу» з налагодження конвеєра HA: < ~36 мс — вікно гонки
ha = ha_ws.HA()
runs = ha.call({"type": "assist_pipeline/pipeline_debug/list", "pipeline_id": PID})["result"]["pipeline_runs"]
gaps = []
for r in runs:
    d = ha.call({"type": "assist_pipeline/pipeline_debug/get", "pipeline_id": PID, "pipeline_run_id": r["pipeline_run_id"]})["result"]
    ev = d["events"]; t0 = datetime.datetime.fromisoformat(ev[0]["timestamp"])
    if t0 < t_start: continue
    T = {e["type"]: datetime.datetime.fromisoformat(e["timestamp"]) for e in ev}
    end_speech = T.get("stt-vad-end") or T.get("stt-end")
    if end_speech and "run-end" in T:
        gaps.append(round((T["run-end"] - end_speech).total_seconds() * 1000))
print("проміжки кінець мови → кінець сеансу, мс:", gaps, "| у вікні гонки (<36 мс):", sum(1 for g in gaps if g < 36))
print("зависань:", stuck, "| скинуто сторожем (датчик):", state("sensor.panel_ha_pomichnik_skinuto_zavisan_z_zapusku") if True else "")
