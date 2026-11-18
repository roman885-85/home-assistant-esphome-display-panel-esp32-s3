#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Т158 (17.11.2026, власник: «почти никогда не срабатывает» — «стоп» зі звичної відстані): скільки власного голосу
панелі лишається в мікрофоні після віднімання луни — залежно від гучності. Без людини.

Гіпотеза: на великій гучності маленький динамік спотворює звук (і мікрофон перевантажується), а спотворення віднімання
луни не прибирає — залишок власного голосу панелі глушить голос людини здалеку. Якщо на меншій гучності віднімається
помітно глибше, тихіший звук дасть «стоп» більше, ніж забере гучності.

Для кожної гучності: HA media_player.volume_set → нейтральна фраза як сповіщення (play_media з announce, вибраний у HA
голос) → знімок звуку панелі (esphome.ha_panel_aec_capture, порт 8099: мікрофон, опора, вихід віднімання) → рівні.
Наприкінці гучність повертається такою, як була.

  /usr/bin/python3 tools/echo_level_test.py [гучності через кому, типово 0.79,0.55,1.0]

Файли — у captures/ (raw і wav). Розбір — ~/Documents/homeassistant/.venv-whisper (numpy). Не вмикати 22:00–07:00."""
import datetime, json, os, socket, subprocess, sys, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
from ha_ws import rest, HA_URL, token

PANEL = "192.168.1.32"
MP = "media_player.panel_ha_speaker"
VENV_PY = os.path.expanduser("~/Documents/homeassistant/.venv-whisper/bin/python")
SAY = ("Перевірка звуку панелі. Зараз я читаю звичайний текст, щоб заміряти, скільки мого голосу чує мікрофон. "
       "Відповідати не треба, це триває кілька секунд: один, два, три, чотири, п'ять, шість, сім, вісім.")
TTS = ("{% set m = {\"Поліна (Edge)\": [\"tts.edge_robust\", \"uk-UA\", \"uk-UA-PolinaNeural\"], \"Остап (Edge)\": "
       "[\"tts.edge_robust\", \"uk-UA\", \"uk-UA-OstapNeural\"], \"Google (жіночий)\": [\"tts.google_en_com\", \"uk\", \"\"]} %}"
       "{% set e = m.get(states('input_select.notify_voice'), m['Поліна (Edge)']) %}"
       "{% if e[0] == 'tts.edge_robust' and (states.tts.edge_robust is none or states.tts.edge_robust.state == 'unavailable') %}"
       "{% set e = ['tts.edge_tts_service_edge_tts'] + e[1:] %}{% endif %}"
       "media-source://tts/{{ e[0] }}?message={{ say | urlencode }}&language={{ e[1] }}{{ ('&voice=' ~ e[2]) if e[2] else '' }}")
SPEAK = ("playing", "announcing", "buffering")
SECS = 12

ts = lambda: datetime.datetime.now().strftime("%H:%M:%S")
st = lambda e: rest("GET", "/api/states/" + e)


def tpl(t):
    req = urllib.request.Request(HA_URL + "/api/template", data=json.dumps({"template": t}).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json",
                                          "User-Agent": "Mozilla/5.0 (Macintosh) ha-tools/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode().strip()


def fetch(path, tries=40):
    for _ in range(tries):
        try:
            s = socket.create_connection((PANEL, 8099), timeout=5)
            with open(path, "wb") as f:
                while True:
                    b = s.recv(65536)
                    if not b:
                        break
                    f.write(b)
            s.close()
            if os.path.getsize(path) > 0:
                return True
        except OSError:
            pass
        time.sleep(1.5)
    return False


# рівні по блоках 100 мс: де панель справді говорить (опора не тихіша за свій максимум − 30 дБ) — мікрофон, вихід
# віднімання й різниця; плюс скільки відліків мікрофона в межі шкали
ANALYZE = r"""
import sys, numpy as np, wave
def rd(fn):
    w = wave.open(fn); return np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(np.float64)
b = sys.argv[1]; m, r, o = rd(b + '_mic.wav'), rd(b + '_ref.wav'), rd(b + '_out.wav')
F = 1600; db = lambda x: 20*np.log10(max(np.sqrt(np.mean(x**2)), 1e-3)/32768)
rows = [(db(m[i*F:(i+1)*F]), db(r[i*F:(i+1)*F]), db(o[i*F:(i+1)*F])) for i in range(len(o)//F)]
rmax = max(x[1] for x in rows)
act = [x for x in rows if x[1] > rmax - 30]
q = lambda v, p: float(np.percentile(v, p))
print("RESULT %d %d %.1f %.1f %.1f %.1f %.1f %.1f %.1f" % (len(act), int(np.sum(np.abs(m) >= 32700)),
      q([x[0] for x in act], 50), q([x[0] for x in act], 95), q([x[2] for x in act], 50), q([x[2] for x in act], 90),
      q([x[0]-x[2] for x in act], 50), q([x[0]-x[2] for x in act], 10), rmax))
"""


def one(vol, url, stamp):
    base = os.path.join(ROOT, "captures", "echo-%s-v%02d" % (stamp, round(vol * 100)))
    rest("POST", "/api/services/media_player/volume_set", {"entity_id": MP, "volume_level": vol})
    time.sleep(1.0)
    rest("POST", "/api/services/media_player/play_media",
         {"entity_id": MP, "media_content_type": "music", "announce": True, "media_content_id": url})
    t0 = time.time()
    while time.time() - t0 < 20 and st(MP)["state"] not in SPEAK:
        time.sleep(0.15)
    time.sleep(1.8)   # синтез: перші дані приходять за ~1,8 с після запуску оголошення
    rest("POST", "/api/services/esphome/ha_panel_aec_capture", {"seconds": SECS})
    t1 = time.time()
    while time.time() - t1 < 40 and st(MP)["state"] in SPEAK:
        time.sleep(0.3)
    ok = fetch(base + ".raw")
    if not ok:
        print(ts(), "гучність %.2f: знімок НЕ отримано" % vol)
        return None
    subprocess.run([VENV_PY, os.path.join(ROOT, "tools/aec_capture_analyze.py"), base + ".raw", "--wav"],
                   capture_output=True, text=True)
    r = subprocess.run([VENV_PY, "-I", "-c", ANALYZE, base], capture_output=True, text=True)
    line = [l for l in r.stdout.splitlines() if l.startswith("RESULT")]
    if not line:
        print(ts(), "гучність %.2f: розбір не вдався: %s" % (vol, (r.stderr or r.stdout)[-300:]))
        return None
    v = line[0].split()[1:]
    res = dict(vol=vol, n=int(v[0]), clip=int(v[1]), mic50=float(v[2]), mic95=float(v[3]), out50=float(v[4]),
               out90=float(v[5]), erle50=float(v[6]), erle10=float(v[7]), refmax=float(v[8]))
    print(ts(), "гучність %.2f: блоків мовлення %d | мікрофон медіана %.1f / 95%% %.1f дБ | у межі шкали %d відл. | "
          "після віднімання медіана %.1f / 90%% %.1f дБ | віднято медіана %.1f дБ (гірші 10%% — %.1f) | опора макс %.1f"
          % (vol, res["n"], res["mic50"], res["mic95"], res["clip"], res["out50"], res["out90"], res["erle50"],
             res["erle10"], res["refmax"]))
    return res


def main():
    vols = [float(x) for x in (sys.argv[1] if len(sys.argv) > 1 else "0.79,0.55,1.0").split(",")]
    h = datetime.datetime.now().hour
    if h >= 22 or h < 7:
        sys.exit("22:00–07:00 — звукових перевірок не роблю")
    if st(MP)["state"] in SPEAK:
        sys.exit("панель зараз говорить — не починаю")
    vol0 = st(MP)["attributes"].get("volume_level")
    print(ts(), "гучність зараз:", vol0)
    os.makedirs(os.path.join(ROOT, "captures"), exist_ok=True)
    stamp = datetime.datetime.now().strftime("%m%d-%H%M%S")
    url = tpl("{% set say = " + json.dumps(SAY, ensure_ascii=False) + " %}" + TTS)
    out = []
    try:
        for v in vols:
            r = one(v, url, stamp)
            if r:
                out.append(r)
            time.sleep(2)
    finally:
        if vol0 is not None:
            rest("POST", "/api/services/media_player/volume_set", {"entity_id": MP, "volume_level": vol0})
            time.sleep(1.0)
            print(ts(), "гучність повернено:", st(MP)["attributes"].get("volume_level"))
    json.dump(out, open(os.path.join(ROOT, "captures", "echo-%s.json" % stamp), "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
