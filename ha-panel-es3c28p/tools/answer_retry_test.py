#!/usr/bin/python3
# Т100: перевірка повтору відповіді без людини. Гучність тимчасово мала, потім як була.
#   retry_test.py ok    — спершу «поганий» звук (порт 1 — з'єднання відкинуто), повтор доброю адресою → має прозвучати, без фрази
#   retry_test.py fail  — обидві адреси погані → після повтору фраза «Не вдалося отримати голос відповіді…»
import sys, os, json, time, random, urllib.request
from urllib.parse import urlparse
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
import ha_ws
H = {"Authorization": "Bearer " + ha_ws.token(), "User-Agent": ha_ws.UA, "Content-Type": "application/json"}
mode = sys.argv[1] if len(sys.argv) > 1 else "ok"
def st(e): return json.load(urllib.request.urlopen(urllib.request.Request(f"{ha_ws.HA_URL}/api/states/{e}", headers=H), timeout=20))
def svc(d, s, body):
    rq = urllib.request.Request(f"{ha_ws.HA_URL}/api/services/{d}/{s}", data=json.dumps(body).encode(), method="POST", headers=H)
    return urllib.request.urlopen(rq, timeout=90).read()
MP = "media_player.panel_ha_speaker"
msg = f"Перевірка повтору відповіді номер {random.randint(10, 99)}. Голос дійшов з другої спроби."
body = {"engine_id": "tts.edge_tts_service_edge_tts", "message": msg, "language": "uk-UA", "options": {"voice": "uk-UA-PolinaNeural"}, "cache": True}
r = json.loads(urllib.request.urlopen(urllib.request.Request(ha_ws.HA_URL + "/api/tts_get_url", data=json.dumps(body).encode(), method="POST", headers=H), timeout=60).read())
good = "http://homeassistant.local:8123" + urlparse(r["url"]).path
bad = "http://homeassistant.local:1/nothing.mp3"
vol0 = st(MP)["attributes"].get("volume_level")
svc("media_player", "volume_set", {"entity_id": MP, "volume_level": 0.15}); time.sleep(1.5)
try:
    t0 = time.time()
    svc("esphome", "ha_panel_answer_retry_test", {"bad_url": bad, "good_url": good if mode == "ok" else bad})
    print(time.strftime("%H:%M:%S"), "надіслано:", mode, "| добра адреса:", good[:60] + "…")
    time.sleep(40)
finally:
    svc("media_player", "volume_set", {"entity_id": MP, "volume_level": vol0}); time.sleep(1.5)
    print("гучність повернуто:", st(MP)["attributes"].get("volume_level"))
for e in ("sensor.panel_ha_zbii_ogoloshennia", "sensor.panel_ha_zbii_ogoloshennia_zhurnal", "sensor.panel_ha_zvuk_ostannii_potik"):
    s = st(e); print(e, "|", s["last_changed"][11:19], "|", s["state"])
