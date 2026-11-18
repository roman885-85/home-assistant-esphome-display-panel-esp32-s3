#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Т101 (12.11): «голос слухає й недоступний». Сценарій власника: розмова довго слухає (телевізор), її зупиняють і одразу
починають нову. HA шле «кінець» старого сеансу із запізненням (закриває запис звуку сеансу на диску) — уже ПІСЛЯ запиту нового;
стара прошивка закривала цим «кінцем» НОВИЙ сеанс: панель вільна, а HA «слухає» вічно; далі кожна спроба — «Помічник не запустився».

Крок: «Говорити» (сеанс А) → A_SEC с слухання → «Говорити» (стоп) → GAP мс → «Говорити» (сеанс Б) → 4,5 с спостереження за
журналом панелі → якщо Б живий — «Говорити» (стоп), сателіт HA має стати вільним. Відповідей уголос немає (сеанси обриваються).
Потрібен журнал панелі у файлі (esphome logs … > файл).
  stop_restart_test.py ЖУРНАЛ [спроб=3] [A_SEC=20] [GAP_мс=300]"""
import sys, os, json, time, re, urllib.request
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
import ha_ws
LOG = sys.argv[1]
N = int(sys.argv[2]) if len(sys.argv) > 2 else 3
A_SEC = float(sys.argv[3]) if len(sys.argv) > 3 else 20
GAP = (float(sys.argv[4]) if len(sys.argv) > 4 else 300) / 1000.0
H = {"Authorization": "Bearer " + ha_ws.token(), "User-Agent": ha_ws.UA, "Content-Type": "application/json"}
SAT = "assist_satellite.panel_ha_assist_satellite"
def st(e):
    return json.load(urllib.request.urlopen(urllib.request.Request(f"{ha_ws.HA_URL}/api/states/{e}", headers=H), timeout=20))["state"]
def talk():
    urllib.request.urlopen(urllib.request.Request(ha_ws.HA_URL + "/api/services/esphome/ha_panel_talk", data=b"{}", method="POST", headers=H), timeout=30).read()
def nlines():
    return sum(1 for _ in open(LOG, "rb"))
def lines_from(n0):
    out = []
    for i, l in enumerate(open(LOG, "rb")):
        if i >= n0:
            s = l.decode("utf-8", "replace").rstrip()
            if ("voice" in s or "Т101" in s or "Т99" in s) and "runtime_stats" not in s and "відлуння" not in s:
                out.append(s)
    return out
def tsec(s):
    m = re.match(r"\[(\d\d):(\d\d):(\d\d)\.(\d+)\]", s)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000 if m else None
def wait_idle(limit):
    t0 = time.time()
    while time.time() - t0 < limit:
        if st(SAT) == "idle": return True
        time.sleep(0.5)
    return False
bad = 0
for k in range(1, N + 1):
    if not wait_idle(40):
        print(f"спроба {k}: сателіт HA не вільний перед спробою — висить сеанс"); bad += 1; break
    time.sleep(2)
    n0 = nlines()
    talk(); time.sleep(A_SEC)
    talk(); time.sleep(GAP)
    talk(); time.sleep(4.5)
    L = lines_from(n0)
    stop_t = next((tsec(s) for s in L if "зупиняю розмову" in s), None)
    ends = [tsec(s) for s in L if s.endswith("помічник: кінець")]
    end_delay = (min(e for e in ends if stop_t and e >= stop_t) - stop_t) if stop_t and any(e >= stop_t for e in ends) else None
    stale = [s for s in L if "Т101: подія" in s]
    nostart = any("не запустився" in s for s in L)
    listen2 = sum(1 for s in L if s.endswith("помічник: слухаю"))
    sat = st(SAT)
    verdict = "ЗБІЙ: «не запустився» — новий сеанс закрито чужим «кінцем»" if nostart else ("ok: новий сеанс живий" if listen2 >= 2 else "? новий сеанс не почав слухати")
    print(f"{time.strftime('%H:%M:%S')} спроба {k}: {verdict}; «кінець» старого через {('%.0f мс' % (end_delay * 1000)) if end_delay is not None else '—'} після стопу; "
          f"пропущено подій старого: {len(stale)}; сателіт HA: {sat}", flush=True)
    if nostart:
        bad += 1
        for s in L[-12:]: print("    ", s[:150])
        break
    talk()   # стоп живого сеансу Б (без відповіді вголос)
    if not wait_idle(8):
        print("    після стопу сателіт HA не став вільним за 8 с — висячий сеанс"); bad += 1; break
print("збоїв:", bad)
