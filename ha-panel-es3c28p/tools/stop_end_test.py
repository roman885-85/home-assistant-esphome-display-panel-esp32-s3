#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Т111 (12.11): розмову, зупинену на панелі, панель закінчує сама; сеанси з HA — по черзі. Потрібен журнал панелі у файлі.

  stop_end_test.py ЖУРНАЛ a [N=5]   — «Говорити» → 1,5 с → «Говорити» (стоп): «помічник: кінець» має прийти одразу (без
                                      очікування HA), без «не запустився» за наступні 4,5 с; «кінець» від HA — прийнято мовчки
  stop_end_test.py ЖУРНАЛ b [N=3]   — «стоп» і через 30 мс знову «Говорити» (мікрофон ще вимикається): нова розмова має
                                      початись сама й слухати; потім її стоп
  stop_end_test.py ЖУРНАЛ c         — «кінець» старого сеансу від HA «загубився» (va_event_test 3): нова розмова чекає його
                                      ~2,5 с і починається без нього; підкинутий потім «кінець» (102) її НЕ закриває

Розмови обриваються за 1,5 с — відповідей уголос немає, чужу мову в кімнаті панель розпізнати не встигає (12.11 20:50
перевірка з «відкритим» сеансом почула телевізор і вимкнула екран годинника — так більше не робити)."""
import sys, os, json, time, re, urllib.request
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
import ha_ws
LOG = sys.argv[1]; MODE = sys.argv[2]
N = int(sys.argv[3]) if len(sys.argv) > 3 else (5 if MODE == "a" else 3)
H = {"Authorization": "Bearer " + ha_ws.token(), "User-Agent": ha_ws.UA, "Content-Type": "application/json"}
SAT = "assist_satellite.panel_ha_assist_satellite"


def st(e):
    return json.load(urllib.request.urlopen(urllib.request.Request(f"{ha_ws.HA_URL}/api/states/{e}", headers=H), timeout=20))["state"]


def svc(name, data=None):
    urllib.request.urlopen(urllib.request.Request(ha_ws.HA_URL + "/api/services/esphome/" + name, data=json.dumps(data or {}).encode(),
                                                  method="POST", headers=H), timeout=30).read()


def talk():
    svc("ha_panel_talk")


def nlines():
    return sum(1 for _ in open(LOG, "rb"))


def lines_from(n0):
    out = []
    for i, l in enumerate(open(LOG, "rb")):
        if i >= n0:
            s = l.decode("utf-8", "replace").rstrip()
            if ("voice" in s or "Т101" in s or "Т99" in s or "Т111" in s) and "runtime_stats" not in s and "відлуння" not in s:
                out.append(s)
    return out


def tsec(s):
    m = re.match(r"\[(\d\d):(\d\d):(\d\d)\.(\d+)\]", s)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000 if m else None


def wait_idle(limit=20):
    t0 = time.time()
    while time.time() - t0 < limit:
        if st(SAT) == "idle":
            return True
        time.sleep(0.5)
    return False


def first(L, text, after=0.0):
    return next((tsec(s) for s in L if text in s and (tsec(s) or 0) >= after), None)


bad = 0
if MODE == "a":
    for k in range(1, N + 1):
        if not wait_idle():
            print("сателіт HA не вільний перед спробою"); bad += 1; break
        time.sleep(2)
        n0 = nlines()
        talk(); time.sleep(1.5); talk(); time.sleep(4.5)
        L = lines_from(n0)
        t_stop = first(L, "зупиняю розмову")
        t_end = first(L, "помічник: кінець", t_stop or 0)
        ha_end = next((s for s in L if "Т111: «кінець» зупиненого сеансу" in s), None)
        nostart = any("не запустився" in s for s in L)
        ok = t_stop is not None and t_end is not None and t_end - t_stop < 0.3 and not nostart and st(SAT) == "idle"
        bad += not ok
        m = re.search(r"через (\d+) мс", ha_end or "")
        print("%s спроба %d: %s — «кінець» на панелі через %s після «стоп»; «кінець» від HA %s; «не запустився»: %s; сателіт HA: %s" % (
            time.strftime("%H:%M:%S"), k, "ok" if ok else "ЗБІЙ", ("%.0f мс" % ((t_end - t_stop) * 1000)) if t_stop and t_end else "—",
            ("через %s мс, прийнято мовчки" % m.group(1)) if m else "не видно в журналі", "БУВ" if nostart else "немає", st(SAT)), flush=True)
        if not ok:
            for s in L[-14:]: print("     ", s[:170])
elif MODE == "b":
    for k in range(1, N + 1):
        if not wait_idle():
            print("сателіт HA не вільний перед спробою"); bad += 1; break
        time.sleep(2)
        n0 = nlines()
        talk(); time.sleep(1.5)
        talk(); time.sleep(0.03); talk()      # стоп і одразу знову
        time.sleep(1.8)
        L = lines_from(n0)
        mid = st(SAT)
        listens = [tsec(s) for s in L if s.endswith("помічник: слухаю")]
        t_stop = first(L, "зупиняю розмову")
        nostart = any("не запустився" in s for s in L)
        second = [t for t in listens if t_stop and t > t_stop]
        ok = len(second) >= 1 and not nostart and mid == "listening"
        talk(); time.sleep(0.5)               # стоп нової розмови
        idle = wait_idle(8)
        ok = ok and idle
        bad += not ok
        print("%s спроба %d: %s — нова розмова почала слухати через %s після «стоп»; сателіт під час неї: %s; «не запустився»: %s; після її стопу HA вільний: %s" % (
            time.strftime("%H:%M:%S"), k, "ok" if ok else "ЗБІЙ", ("%.0f мс" % ((second[0] - t_stop) * 1000)) if second else "— (не почала)", mid,
            "БУВ" if nostart else "немає", "так" if idle else "НІ"), flush=True)
        if not ok:
            for s in lines_from(n0)[-16:]: print("     ", s[:170])
elif MODE == "c":
    if not wait_idle():
        print("сателіт HA не вільний"); sys.exit(1)
    time.sleep(2)
    n0 = nlines()
    svc("ha_panel_va_event_test", {"kind": 3})     # «кінець» попереднього сеансу ніби ще не прийшов
    time.sleep(0.3)
    talk()                                          # нова розмова: має зачекати ~2,5 с і почати без нього
    time.sleep(3.6)
    mid1 = st(SAT)
    svc("ha_panel_va_event_test", {"kind": 102})   # запізнілий «кінець» старого — посеред нової, яка лише слухає
    time.sleep(1.0)
    mid2 = st(SAT)
    L = lines_from(n0)
    t_press = first(L, "кнопка «Говорити»: слухаю")
    t_listen = first(L, "помічник: слухаю", t_press or 0)
    waited = next((s for s in L if "не прийшов за" in s), None)
    swallowed = next((s for s in L if "Т111: «кінець» зупиненого сеансу" in s), None)
    ended_early = first(L, "помічник: кінець") is not None
    talk(); time.sleep(0.5)                         # стоп нової розмови
    idle = wait_idle(8)
    L2 = lines_from(n0)
    ok = waited is not None and t_listen is not None and t_press is not None and 1.8 < t_listen - t_press < 4.0 and swallowed is not None \
        and not ended_early and mid2 == "listening" and idle and not any("не запустився" in s for s in L2)
    bad += not ok
    print("%s: чекала «кінець» старого: %s; почала слухати через %s після натиску; запізнілий «кінець» прийнято мовчки: %s; "
          "нова розмова після нього жива: %s (сателіт %s → %s); після стопу HA вільний: %s" % (
              "ok" if ok else "ЗБІЙ", "так" if waited else "НІ", ("%.1f с" % (t_listen - t_press)) if t_listen and t_press else "—",
              "так" if swallowed else "НІ", "так" if not ended_early and mid2 == "listening" else "НІ", mid1, mid2, "так" if idle else "НІ"))
    for s in L2: print("     ", s[:175])
print("збоїв:", bad)
sys.exit(1 if bad else 0)
