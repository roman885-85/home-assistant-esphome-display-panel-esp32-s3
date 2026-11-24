#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Т158 (17.11.2026): чи зменшує зріз низу в оголошенні той залишок власного голосу панелі, що його віднімання луни не
бере (спотворення динаміка). Без людини, без зміни прошивки й налаштувань.

Замір 18:34 (tools/echo_level_test.py) + підбір ідеального лінійного фільтра: на 0,55 і 0,79 esp_aec віднімає все, що
лінійно взагалі можна (15,8 і ~12 дБ), решта — нелінійна; на 0,79 вона ~−41 дБ і глушить «стоп» власника здалеку (~−53).
Спотворення маленького динаміка — від ходу дифузора, а хід задає низ. Тут одна фраза (той самий голос Edge, що в HA) у
кількох варіантах: як є і зі зрізом низу (ffmpeg highpass, 4-й порядок). Панель грає кожен як оголошення (play_media з
announce, адреса — тимчасовий сервер на комп'ютері, порт 8767) на нинішній гучності; знімок звуку (порт 8099) → рівні:
мікрофон, після esp_aec, після ідеального лінійного фільтра (неусувне), по смугах.

  /usr/bin/python3 tools/hpf_echo_test.py [частоти зрізу через кому, типово 0,300,450; 0 — без зрізу]

Файли — у captures/. Не вмикати 22:00–07:00."""
import datetime, functools, http.server, json, os, socket, subprocess, sys, threading, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
from ha_ws import rest

PANEL = "192.168.1.32"
MP = "media_player.panel_ha_speaker"
PORT = 8767
EDGE = os.path.expanduser("~/Documents/homeassistant/.venv-tts/bin/edge-tts")
VENV_PY = os.path.expanduser("~/Documents/homeassistant/.venv-whisper/bin/python")
VOICE = "uk-UA-PolinaNeural"
SAY = ("Перевірка звуку панелі. Зараз я читаю звичайний текст, щоб заміряти, скільки мого голосу чує мікрофон. "
       "Відповідати не треба, це триває кілька секунд: один, два, три, чотири, п'ять, шість, сім, вісім.")
SPEAK = ("playing", "announcing", "buffering")
SECS = 10

ts = lambda: datetime.datetime.now().strftime("%H:%M:%S")
st = lambda e: rest("GET", "/api/states/" + e)

ANALYZE = r"""
import sys, numpy as np, wave
def rd(fn):
    w = wave.open(fn); return np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(np.float64)
b = sys.argv[1]
m, r, o = rd(b + '_mic.wav'), rd(b + '_ref.wav'), rd(b + '_out.wav')
n = min(len(m), len(r), len(o)); m, r, o = m[:n], r[:n], o[:n]
c = np.correlate(m[8000:min(n, 40000)], r[8000-400:min(n, 40000)+400], mode='valid')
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
def band(x, lo, hi):
    X = np.fft.rfft(x); f = np.fft.rfftfreq(len(x), 1 / 16000.0)
    X[(f < lo) | (f >= hi)] = 0
    return np.fft.irfft(X, len(x))
F = 1600
act = [i for i in range(n // F) if lvl(r[i*F:(i+1)*F]) > max(lvl(r[j*F:(j+1)*F]) for j in range(n // F)) - 30]
seg = lambda x: np.concatenate([x[i*F:(i+1)*F] for i in act]) if act else x
mt, ot, et = seg(m), seg(o), seg(e[:n])
q90 = lambda x: float(np.percentile([lvl(x[i*F:(i+1)*F]) for i in act], 90)) if act else float('nan')
out = {'lag': lag, 'blocks': len(act), 'mic': lvl(mt), 'aec': lvl(ot), 'lin': lvl(et), 'aec90': q90(o), 'lin90': q90(e)}
for lo, hi in ((60, 250), (250, 500), (500, 1000), (1000, 2000), (2000, 4000), (4000, 7000)):
    out['b%d' % lo] = (lvl(band(mt, lo, hi)), lvl(band(ot, lo, hi)), lvl(band(et, lo, hi)))
import json; print('RESULT ' + json.dumps(out))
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
    cuts = [int(x) for x in (sys.argv[1] if len(sys.argv) > 1 else "0,300,450").split(",")]
    h = datetime.datetime.now().hour
    if h >= 22 or h < 7:
        sys.exit("22:00–07:00 — звукових перевірок не роблю")
    if st(MP)["state"] in SPEAK:
        sys.exit("панель зараз говорить — не починаю")
    stamp = datetime.datetime.now().strftime("%m%d-%H%M%S")
    d = os.path.join(ROOT, "captures", "hpf-" + stamp)
    os.makedirs(d, exist_ok=True)
    mp3 = os.path.join(d, "say.mp3")
    subprocess.run([EDGE, "--voice", VOICE, "--text", SAY, "--write-media", mp3], check=True, capture_output=True)
    files = {}
    for fc in cuts:
        fn = "say-hp%d.flac" % fc
        af = ["-af", "highpass=f=%d:poles=2,highpass=f=%d:poles=2" % (fc, fc)] if fc > 0 else []
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3] + af + ["-ac", "1", "-ar", "24000", "-sample_fmt", "s16",
                        os.path.join(d, fn)], check=True)
        files[fc] = fn
    me = subprocess.run(["ipconfig", "getifaddr", "en0"], capture_output=True, text=True).stdout.strip() or \
         subprocess.run(["ipconfig", "getifaddr", "en1"], capture_output=True, text=True).stdout.strip()

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), functools.partial(Quiet, directory=d))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(ts(), "гучність:", st(MP)["attributes"].get("volume_level"), "| сервер http://%s:%d" % (me, PORT))
    res = {}
    try:
        for fc in cuts:
            base = os.path.join(d, "cap-hp%d" % fc)
            rest("POST", "/api/services/media_player/play_media",
                 {"entity_id": MP, "media_content_type": "music", "announce": True,
                  "media_content_id": "http://%s:%d/%s" % (me, PORT, files[fc])})
            t0 = time.time()
            while time.time() - t0 < 15 and st(MP)["state"] not in SPEAK:
                time.sleep(0.15)
            time.sleep(1.0)
            rest("POST", "/api/services/esphome/ha_panel_aec_capture", {"seconds": SECS})
            t1 = time.time()
            while time.time() - t1 < 40 and st(MP)["state"] in SPEAK:
                time.sleep(0.3)
            if not fetch(base + ".raw"):
                print(ts(), "зріз %d Гц: знімок НЕ отримано" % fc)
                continue
            subprocess.run([VENV_PY, os.path.join(ROOT, "tools/aec_capture_analyze.py"), base + ".raw", "--wav"],
                           capture_output=True, text=True)
            r = subprocess.run([VENV_PY, "-I", "-c", ANALYZE, base], capture_output=True, text=True)
            line = [l for l in r.stdout.splitlines() if l.startswith("RESULT ")]
            if not line:
                print(ts(), "зріз %d Гц: розбір не вдався: %s" % (fc, (r.stderr or r.stdout)[-300:]))
                continue
            x = json.loads(line[0][7:])
            res[fc] = x
            print(ts(), "зріз %3s: мікрофон %.1f дБ | після esp_aec %.1f (гучні 10%% %.1f) | неусувне (ідеальний лінійний) %.1f "
                  "(гучні 10%% %.1f) | смуга 1–2 кГц у мікрофоні %.1f" % (fc or "без", x["mic"], x["aec"], x["aec90"], x["lin"],
                                                                         x["lin90"], x["b1000"][0]))
            time.sleep(2)
    finally:
        srv.shutdown()
    json.dump(res, open(os.path.join(d, "result.json"), "w"), ensure_ascii=False, indent=1)
    print("\nсмуга, Гц     " + "".join("  зріз %-3s (мікр / esp_aec / неусувне)" % (fc or "—") for fc in res))
    for lo, hi in ((60, 250), (250, 500), (500, 1000), (1000, 2000), (2000, 4000), (4000, 7000)):
        print("%5d–%-5d " % (lo, hi) + "".join("     %6.1f / %6.1f / %6.1f        " % tuple(res[fc]["b%d" % lo]) for fc in res))


if __name__ == "__main__":
    main()
