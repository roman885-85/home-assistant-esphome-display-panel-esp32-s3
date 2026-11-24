#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Т158 (17.11.2026): на гучності 1,0 віднімання луни зривається (18:34: esp_aec 6 дБ, а ідеальний лінійний фільтр на тих
самих даних — 21,6 дБ; мікрофон доходить до межі шкали). Історія HA: 15.11 15:42 — 16.11 вечір панель грала на 1,0 (106
відтворень) — саме тоді власник пробував «стоп» щодня. Перевірка: менша «Чутливість мікрофона» на час гучного звуку —
чи віднімання знову працює і чи залишок луни падає більше, ніж слабшає голос людини (тоді «стоп» чути краще).

Для кожної чутливості (select.panel_ha_microphone_sensitivity) і повтору: та сама фраза (Edge, голос із HA) з цього комп'ютера
(порт 8767) як оголошення на заданій гучності, знімок звуку (порт 8099) → віднято esp_aec і ідеальним лінійним фільтром,
скільки відліків у межі шкали, залишок у дБ повної шкали і «зведений» до нинішньої чутливості (залишок − різниця
підсилення): саме з ним порівнюється голос людини. Наприкінці гучність і чутливість повертаються такими, як були.

  /usr/bin/python3 tools/micgain_echo_test.py [гучність, типово 1.0] [чутливості через кому, типово «36 дБ,30 дБ,24 дБ»] [повторів, 2]

Файли — у captures/. Не вмикати 22:00–07:00."""
import datetime, functools, http.server, json, os, socket, subprocess, sys, threading, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
from ha_ws import rest

PANEL = "192.168.1.32"
MP = "media_player.panel_ha_speaker"
SENS = "select.panel_ha_microphone_sensitivity"
PORT = 8767
EDGE = os.path.expanduser("~/Documents/homeassistant/.venv-tts/bin/edge-tts")
VENV_PY = os.path.expanduser("~/Documents/homeassistant/.venv-whisper/bin/python")
VOICE = "uk-UA-PolinaNeural"
SAY = ("Перевірка звуку панелі. Зараз я читаю звичайний текст, щоб заміряти, скільки мого голосу чує мікрофон. "
       "Відповідати не треба, це триває кілька секунд: один, два, три, чотири, п'ять, шість, сім, вісім.")
SPEAK = ("playing", "announcing", "buffering")
SECS = 10
# --ha-tts: та сама фраза синтезом HA (як справжні сповіщення; він на ~4,5 дБ гучніший за файл із цього комп'ютера)
TTS = ("{% set m = {\"Поліна (Edge)\": [\"tts.edge_robust\", \"uk-UA\", \"uk-UA-PolinaNeural\"], \"Остап (Edge)\": "
       "[\"tts.edge_robust\", \"uk-UA\", \"uk-UA-OstapNeural\"], \"Google (жіночий)\": [\"tts.google_en_com\", \"uk\", \"\"]} %}"
       "{% set e = m.get(states('input_select.notify_voice'), m['Поліна (Edge)']) %}"
       "{% if e[0] == 'tts.edge_robust' and (states.tts.edge_robust is none or states.tts.edge_robust.state == 'unavailable') %}"
       "{% set e = ['tts.edge_tts_service_edge_tts'] + e[1:] %}{% endif %}"
       "media-source://tts/{{ e[0] }}?message={{ say | urlencode }}&language={{ e[1] }}{{ ('&voice=' ~ e[2]) if e[2] else '' }}")


def tpl(t):
    import urllib.request
    from ha_ws import HA_URL, token
    req = urllib.request.Request(HA_URL + "/api/template", data=json.dumps({"template": t}).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json",
                                          "User-Agent": "Mozilla/5.0 (Macintosh) ha-tools/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode().strip()

ts = lambda: datetime.datetime.now().strftime("%H:%M:%S")
st = lambda e: rest("GET", "/api/states/" + e)
db_of = lambda opt: int(opt.split()[0])

ANALYZE = r"""
import sys, json, numpy as np, wave
def rd(fn):
    w = wave.open(fn); return np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(np.float64)
b = sys.argv[1]
m, r, o = rd(b + '_mic.wav'), rd(b + '_ref.wav'), rd(b + '_out.wav')
n = min(len(m), len(r), len(o)); m, r, o = m[:n], r[:n], o[:n]
c = np.correlate(m[4000:min(n, 36000)], r[4000-400:min(n, 36000)+400], mode='valid')
lag = int(np.argmax(np.abs(c))) - 400
L, pre = 512, 64
d0 = lag - pre
rs = np.zeros(n)
if d0 >= 0: rs[d0:] = r[:n - d0]
else: rs[:n + d0] = r[-d0:]
h = n // 2
def corr(a, bb):
    A = np.fft.rfft(a, 2 * len(a)); B = np.fft.rfft(bb, 2 * len(a))
    return np.fft.irfft(A * np.conj(B))[:L]
ac, cc = corr(rs[:h], rs[:h]), corr(m[:h], rs[:h])
R = ac[np.abs(np.arange(L)[:, None] - np.arange(L)[None, :])] + 1e-3 * ac[0] * np.eye(L)
w = np.linalg.solve(R, cc)
e = m - np.convolve(rs, w)[:n]
lvl = lambda x: 10 * np.log10(max(np.mean(x ** 2), 1e-6) / 32768 ** 2)
F = 1600
rl = [lvl(r[i*F:(i+1)*F]) for i in range(n // F)]
act = [i for i in range(n // F) if rl[i] > max(rl) - 30]
seg = lambda x: np.concatenate([x[i*F:(i+1)*F] for i in act])
q90 = lambda x: float(np.percentile([lvl(x[i*F:(i+1)*F]) for i in act], 90))
mt, ot = seg(m), seg(o)
et = seg(e)
print('RESULT ' + json.dumps({'secs': n / 16000.0, 'blocks': len(act), 'clip': int(np.sum(np.abs(m) >= 32700)),
      'mic': lvl(mt), 'aec': lvl(ot), 'lin': lvl(et), 'aec90': q90(o), 'lin90': q90(e),
      'erle_aec': lvl(mt) - lvl(ot), 'erle_lin_test': lvl(m[h:]) - lvl(e[h:])}))
"""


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


def main():
    ha_tts = "--ha-tts" in sys.argv
    argv = [a for a in sys.argv if a != "--ha-tts"]
    vol = float(argv[1]) if len(argv) > 1 else 1.0
    sens = [x.strip() for x in (argv[2] if len(argv) > 2 else "36 дБ,30 дБ,24 дБ").split(",")]
    reps = int(argv[3]) if len(argv) > 3 else 2
    h = datetime.datetime.now().hour
    if h >= 22 or h < 7:
        sys.exit("22:00–07:00 — звукових перевірок не роблю")
    if st(MP)["state"] in SPEAK:
        sys.exit("панель зараз говорить — не починаю")
    vol0 = st(MP)["attributes"].get("volume_level")
    sens0 = st(SENS)["state"]
    stamp = datetime.datetime.now().strftime("%m%d-%H%M%S")
    d = os.path.join(ROOT, "captures", "micgain-" + stamp)
    os.makedirs(d, exist_ok=True)
    mp3 = os.path.join(d, "say.mp3")
    subprocess.run([EDGE, "--voice", VOICE, "--text", SAY, "--write-media", mp3], check=True, capture_output=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3, "-ac", "1", "-ar", "24000", "-sample_fmt", "s16",
                    os.path.join(d, "say.flac")], check=True)
    me = subprocess.run(["ipconfig", "getifaddr", "en0"], capture_output=True, text=True).stdout.strip() or \
         subprocess.run(["ipconfig", "getifaddr", "en1"], capture_output=True, text=True).stdout.strip()

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), functools.partial(Quiet, directory=d))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    src = tpl("{% set say = " + json.dumps(SAY, ensure_ascii=False) + " %}" + TTS) if ha_tts else \
        "http://%s:%d/say.flac" % (me, PORT)
    print(ts(), "було: гучність %s, чутливість %s; перевіряю гучність %.2f; звук — %s" % (vol0, sens0, vol,
          "синтез HA" if ha_tts else "файл із Mac"))
    res = []
    try:
        rest("POST", "/api/services/media_player/volume_set", {"entity_id": MP, "volume_level": vol})
        for k in range(reps):
            for sv in sens:
                rest("POST", "/api/services/select/select_option", {"entity_id": SENS, "option": sv})
                time.sleep(1.2)
                base = os.path.join(d, "cap-%s-%d" % (sv.split()[0], k))
                rest("POST", "/api/services/media_player/play_media",
                     {"entity_id": MP, "media_content_type": "music", "announce": True, "media_content_id": src})
                t0 = time.time()
                while time.time() - t0 < 15 and st(MP)["state"] not in SPEAK:
                    time.sleep(0.15)
                time.sleep(2.0 if ha_tts else 1.0)   # синтез HA: перші дані ~1,8 с після запуску
                rest("POST", "/api/services/esphome/ha_panel_aec_capture", {"seconds": SECS})
                t1 = time.time()
                while time.time() - t1 < 40 and st(MP)["state"] in SPEAK:
                    time.sleep(0.3)
                if not fetch(base + ".raw"):
                    print(ts(), "%s: знімок НЕ отримано" % sv)
                    continue
                subprocess.run([VENV_PY, os.path.join(ROOT, "tools/aec_capture_analyze.py"), base + ".raw", "--wav"],
                               capture_output=True, text=True)
                r = subprocess.run([VENV_PY, "-I", "-c", ANALYZE, base], capture_output=True, text=True)
                line = [l for l in r.stdout.splitlines() if l.startswith("RESULT ")]
                if not line:
                    print(ts(), "%s: розбір не вдався: %s" % (sv, (r.stderr or r.stdout)[-200:]))
                    continue
                x = json.loads(line[0][7:])
                x["sens"] = sv
                x["rep"] = k
                drop = db_of(sens0) - db_of(sv)
                x["aec_ref"] = x["aec"] + drop        # залишок, зведений до нинішньої чутливості
                x["aec90_ref"] = x["aec90"] + drop
                res.append(x)
                print(ts(), "%s (повтор %d, %.1f с): у межі шкали %d | мікрофон %.1f | віднято esp_aec %.1f / ідеальний %.1f дБ | "
                      "залишок %.1f (гучні 10%% %.1f) | зведений до %s: %.1f (гучні 10%% %.1f)"
                      % (sv, k + 1, x["secs"], x["clip"], x["mic"], x["erle_aec"], x["erle_lin_test"], x["aec"], x["aec90"],
                         sens0, x["aec_ref"], x["aec90_ref"]))
                time.sleep(2)
    finally:
        srv.shutdown()
        rest("POST", "/api/services/select/select_option", {"entity_id": SENS, "option": sens0})
        if vol0 is not None:
            rest("POST", "/api/services/media_player/volume_set", {"entity_id": MP, "volume_level": vol0})
        time.sleep(1.5)
        print(ts(), "повернено: гучність %s, чутливість %s" % (st(MP)["attributes"].get("volume_level"), st(SENS)["state"]))
    json.dump(res, open(os.path.join(d, "result.json"), "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
