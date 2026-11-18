# -*- coding: utf-8 -*-
"""Т109 (12.11): чи тече пам'ять доповнення Speech-to-Phrase на обірваних розмовах («стоп» посеред звуку).
  tools/s2p_leak_test.py [звичайних=0] [обірваних=5]

Обірваний сеанс: «Говорити» → 1,5 с → «Говорити» (стоп); відповіді вголос немає, чужу мову панель розпізнати не встигає.
До виправлення (online_assistant 1.9.7): +112…120 МБ за кожен обірваний сеанс, назад не вертається (20:28).
Після (1.9.8+): 5 обірваних — +0 МБ (20:49). Звичайний рівень: 112 МБ після запуску доповнення, ~235 МБ після перших сеансів.

УВАГА: «звичайний» сеанс слухає кімнату, доки не скінчиться сам, — і виконує почуте. 12.11 20:50 такий сеанс почув
телевізор і вимкнув екран годинника. Звичайні сеанси — лише в тиші й коли вдома нікого (тому типово їх 0)."""
import sys, os, json, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
NORM = int(sys.argv[1]) if len(sys.argv) > 1 else 0
ABRT = int(sys.argv[2]) if len(sys.argv) > 2 else 5
H = {"Authorization": "Bearer " + ha_ws.token(), "User-Agent": ha_ws.UA, "Content-Type": "application/json"}
SAT = "assist_satellite.panel_ha_assist_satellite"
def st(e):
    return json.load(urllib.request.urlopen(urllib.request.Request(f"{ha_ws.HA_URL}/api/states/{e}", headers=H), timeout=20))["state"]
def talk():
    urllib.request.urlopen(urllib.request.Request(ha_ws.HA_URL + "/api/services/esphome/ha_panel_talk", data=b"{}", method="POST", headers=H), timeout=30).read()
def mem():
    for _ in range(3):
        try:
            ha = ha_ws.HA(); ha.ws.sock.settimeout(30)
            s = ha.call({"type": "supervisor/api", "endpoint": "/addons/core_speech-to-phrase/stats", "method": "get"})
            if s.get("success"): return s["result"]["memory_usage"] / 1048576
        except Exception:
            pass
        time.sleep(2)
    return float("nan")
def wait_idle(limit=30):
    t0 = time.time()
    while time.time() - t0 < limit:
        if st(SAT) == "idle": return time.time() - t0
        time.sleep(0.5)
    return None
m0 = mem(); last = m0
print("%s початок: %.0f МБ" % (time.strftime("%H:%M:%S"), m0), flush=True)
def normal(k):
    global last
    wait_idle(); time.sleep(1.5)
    talk(); time.sleep(1.0)
    took = wait_idle(30)
    time.sleep(3); m = mem()
    print("%s звичайний %d (скінчився сам за %s с): %.0f МБ (%+.0f)" % (time.strftime("%H:%M:%S"), k, "%.0f" % (took + 1) if took is not None else "> 30 — зупиняю", m, m - last), flush=True)
    if took is None: talk(); time.sleep(3)
    last = m
def aborted(k):
    global last
    wait_idle(); time.sleep(1.5)
    talk(); time.sleep(1.5); talk(); time.sleep(4)
    m = mem()
    print("%s обірваний %d: %.0f МБ (%+.0f)" % (time.strftime("%H:%M:%S"), k, m, m - last), flush=True)
    last = m
for k in range(1, NORM + 1): normal(k)
for k in range(1, ABRT + 1): aborted(k)
for k in range(1, NORM + 1): normal(k)
time.sleep(30); m = mem()
print("%s через 30 с: %.0f МБ; разом від початку %+.0f МБ за %d звичайних і %d обірваних" % (time.strftime("%H:%M:%S"), m, m - m0, 2 * NORM, ABRT))
