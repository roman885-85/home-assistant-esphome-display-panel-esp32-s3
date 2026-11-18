#!/usr/bin/python3
# Т100: оголошення на панелі (assist_satellite.announce) — чи доходить звук; гучність тимчасово мала, потім як була
import sys, os, json, time, random, urllib.request
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
import ha_ws
H = {"Authorization": "Bearer " + ha_ws.token(), "User-Agent": ha_ws.UA, "Content-Type": "application/json"}
def st(e):
    return json.load(urllib.request.urlopen(urllib.request.Request(f"{ha_ws.HA_URL}/api/states/{e}", headers=H), timeout=20))
def svc(d, s, body):
    rq = urllib.request.Request(f"{ha_ws.HA_URL}/api/services/{d}/{s}", data=json.dumps(body).encode(), method="POST", headers=H)
    return urllib.request.urlopen(rq, timeout=90).read()
N = int(sys.argv[1]) if len(sys.argv) > 1 else 6
MP = "media_player.panel_ha_speaker"
vol0 = st(MP)["attributes"].get("volume_level")
print("гучність була:", vol0)
svc("media_player", "volume_set", {"entity_id": MP, "volume_level": 0.15})
time.sleep(2)
texts = ["Перевірка звуку панелі, спроба номер {k}. Усе гаразд.", "Тестове повідомлення {k}: зараз перевіряю, чи доходить голос.",
         "Це перевірка {k}. Відповідь має прозвучати повністю, без пауз."]
try:
    for k in range(1, N + 1):
        msg = random.choice(texts).format(k=k) + f" {random.randint(10, 99)}."
        t0 = time.time()
        try:
            svc("assist_satellite", "announce", {"entity_id": "assist_satellite.panel_ha_assist_satellite", "message": msg, "preannounce": False})
            res = "announce ok"
        except Exception as e:
            res = f"announce помилка {e}"
        print(f"{time.strftime('%H:%M:%S')} {k}: {res} за {time.time()-t0:.1f} с; «{msg}»", flush=True)
        time.sleep(3)
finally:
    svc("media_player", "volume_set", {"entity_id": MP, "volume_level": vol0})
    time.sleep(2)
    print("гучність повернуто:", st(MP)["attributes"].get("volume_level"))
