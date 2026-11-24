#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Пакет голосу для «голосу без HA» (18.11.2026, Т170 крок 4; власник: «затем сразу голос офлайн»).

Шматки фраз голосом оповіщень (той самий синтезатор HA, що й сповіщення — Edge, Поліна) → PCM 16 кГц моно, тиша по краях
зрізана → один файл-пакет voice.pvp на карту панелі (/panel/voice/voice.pvp). Панель сама складає з шматків речення
(«Зараз чотирнадцята година тридцять п'ять хвилин. Заряд батареї вісімдесят сім відсотків.») і грає їх своїм плеєром —
без HA й інтернету.

  /usr/bin/python3 tools/voice_pack.py build                 — синтез (з кешем) і пакет tools/voice_pack/build/voice.pvp
  /usr/bin/python3 tools/voice_pack.py demo "now h14 m35 . bat p87"   — зразок так, як складе панель (WAV + MP3 поруч)
  /usr/bin/python3 tools/voice_pack.py push IP_панелі         — віддати пакет панелі: тимчасовий HTTP на комп'ютері (порт
                                                                8766) + команда «voice get …» через HA; чекає кінця в журналі

Числа — словами, у потрібному роді (Edge цифру перед «хвилиною/годиною» читає в чоловічому роді — див. say_pass.py);
час — «чотирнадцята година тридцять п'ять хвилин» (правило власника 08.11). «Home Assistant» — як у no_ha.flac:
«Хоум Асистант». Формат пакета: «PVP1», кількість, частота; записи (ключ 12 Б, зсув, довжина); далі PCM s16le."""
import hashlib, http.server, json, os, socket, struct, subprocess, sys, threading, time, urllib.request, wave

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "voice_pack")
CACHE = os.path.join(ROOT, "build", "cache")
PACK = os.path.join(ROOT, "build", "voice.pvp")
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
RATE = 16000
GAP_MS, SENT_MS = 40, 380           # як у панелі (panel_sd.cpp, VOICE_GAP_MS / VOICE_SENT_MS); 110 мс — шматки звучали
                                    # окремими реченнями (Whisper ставив крапки), з 40 — злитніше

UNITS_F = ["нуль", "одна", "дві", "три", "чотири", "п'ять", "шість", "сім", "вісім", "дев'ять", "десять", "одинадцять",
           "дванадцять", "тринадцять", "чотирнадцять", "п'ятнадцять", "шістнадцять", "сімнадцять", "вісімнадцять",
           "дев'ятнадцять"]
UNITS_M = ["нуль", "один", "два"] + UNITS_F[3:]
TENS = {2: "двадцять", 3: "тридцять", 4: "сорок", 5: "п'ятдесят", 6: "шістдесят", 7: "сімдесят", 8: "вісімдесят",
        9: "дев'яносто"}
ORD_H = ["нульова", "перша", "друга", "третя", "четверта", "п'ята", "шоста", "сьома", "восьма", "дев'ята", "десята",
         "одинадцята", "дванадцята", "тринадцята", "чотирнадцята", "п'ятнадцята", "шістнадцята", "сімнадцята",
         "вісімнадцята", "дев'ятнадцята", "двадцята", "двадцять перша", "двадцять друга", "двадцять третя"]


def words(n, fem):
    u = UNITS_F if fem else UNITS_M
    if n < 20:
        return u[n]
    if n == 100:
        return "сто"
    t, r = divmod(n, 10)
    return TENS[t] + ("" if r == 0 else " " + u[r])


def form(n, one, few, many):   # 1 хвилина, 2 хвилини, 5 хвилин
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def pieces():
    p = [
        ("grid_off", "Світло зникло."),
        ("grid_on", "Світло з'явилось."),
        ("grid_yes", "Світло є."),
        ("no_grid", "Світла немає"),
        ("ha_off", "Немає зв'язку з Хоум Асистантом."),
        ("ha_on", "Зв'язок з Хоум Асистантом відновлено."),
        ("now", "Зараз"),
        ("bat", "Заряд батареї"),
        ("bat_low", "Увага! Заряд батареї"),
        ("bms_off", "Батарея не на зв'язку."),
        ("lt_min", "менше хвилини"),
        ("over_week", "понад тиждень"),
    ]
    for h in range(24):   # час: «чотирнадцята година», 0 — «нуль годин»
        p.append(("h%d" % h, "нуль годин" if h == 0 else ORD_H[h] + " година"))
    for m in range(1, 60):   # хвилини (і в часі, і в тривалості)
        p.append(("m%d" % m, words(m, True) + " " + form(m, "хвилина", "хвилини", "хвилин")))
    for h in range(1, 24):   # тривалість: «дві години»
        p.append(("dh%d" % h, words(h, True) + " " + form(h, "година", "години", "годин")))
    for d in range(1, 8):    # доби
        p.append(("dd%d" % d, words(d, True) + " " + form(d, "доба", "доби", "діб")))
    for v in range(0, 101):  # відсотки
        p.append(("p%d" % v, words(v, False) + " " + form(v, "відсоток", "відсотки", "відсотків")))
    return p


def synth(text):
    """MP3 від синтезатора HA (Edge, Поліна — як сповіщення); кеш за текстом."""
    os.makedirs(CACHE, exist_ok=True)
    fn = os.path.join(CACHE, hashlib.sha1(text.encode()).hexdigest()[:16] + ".mp3")
    if os.path.exists(fn) and os.path.getsize(fn) > 500:
        return fn
    import ha_ws
    body = {"engine_id": "tts.edge_tts_service_edge_tts", "message": text, "language": "uk-UA",
            "options": {"voice": "uk-UA-PolinaNeural"}, "cache": False}
    req = urllib.request.Request(ha_ws.HA_URL + "/api/tts_get_url", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + ha_ws.token(), "Content-Type": "application/json",
                                          "User-Agent": ha_ws.UA})
    url = json.loads(urllib.request.urlopen(req, timeout=90).read())["url"]
    # HA дає адресу звуку своєю (домашньою) адресою — поза домом її не видно: шлях той самий, адреса — наша (HA_URL)
    from urllib.parse import urlparse
    u = urlparse(url)
    url = ha_ws.HA_URL.rstrip("/") + u.path + ("?" + u.query if u.query else "")
    data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ha_ws.UA}), timeout=120).read()
    if len(data) < 500:
        raise IOError("замалий звук (%d Б)" % len(data))
    open(fn, "wb").write(data)
    return fn


def pcm_of(mp3):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", mp3, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    s = struct.unpack("<%dh" % (len(raw) // 2), raw)
    # тиша по краях: вікна 10 мс, поріг — 4 % від найгучнішого вікна; лишити 30 мс до й 60 мс після
    win = RATE // 100
    rms = []
    for i in range(0, len(s), win):
        c = s[i:i + win]
        rms.append((sum(x * x for x in c) / max(1, len(c))) ** 0.5)
    if not rms:
        return raw
    thr = max(rms) * 0.04
    a = next((i for i, r in enumerate(rms) if r > thr), 0)
    b = len(rms) - 1 - next((i for i, r in enumerate(reversed(rms)) if r > thr), 0)
    a = max(0, a * win - RATE * 30 // 1000)
    b = min(len(s), (b + 1) * win + RATE * 60 // 1000)
    return struct.pack("<%dh" % (b - a), *s[a:b])


def build():
    items = pieces()
    out = []
    t0 = time.time()
    for i, (k, t) in enumerate(items):
        for attempt in range(3):
            try:
                out.append((k, pcm_of(synth(t))))
                break
            except Exception as e:   # мережа чи HA на мить — ще раз
                if attempt == 2:
                    raise
                print("  повтор %s: %s" % (k, e), flush=True)
                time.sleep(2)
        if (i + 1) % 25 == 0:
            print("  %d / %d (%.0f с)" % (i + 1, len(items), time.time() - t0), flush=True)
    n = len(out)
    head = 12 + n * 20
    blob = bytearray(b"PVP1" + struct.pack("<II", n, RATE))
    off = head
    for k, pcm in out:
        assert len(k.encode()) < 12, k
        blob += k.encode().ljust(12, b"\0") + struct.pack("<II", off, len(pcm))
        off += len(pcm)
    for _, pcm in out:
        blob += pcm
    os.makedirs(os.path.dirname(PACK), exist_ok=True)
    open(PACK, "wb").write(blob)
    secs = sum(len(p) for _, p in out) / 2 / RATE
    print("пакет: %s — %d шматків, %.0f с звуку, %.1f МБ" % (PACK, n, secs, len(blob) / 1048576))


def load_pack():
    b = open(PACK, "rb").read()
    assert b[:4] == b"PVP1"
    n, rate = struct.unpack("<II", b[4:12])
    idx = {}
    for i in range(n):
        e = b[12 + i * 20:32 + i * 20]
        k = e[:12].rstrip(b"\0").decode()
        o, ln = struct.unpack("<II", e[12:20])
        idx[k] = b[o:o + ln]
    return idx


def assemble(idx, keys):
    """Як панель: шматки підряд, між ними 110 мс тиші, «.» — 380 мс."""
    out = bytearray()
    for k in keys.split():
        if k == ".":
            out += b"\0" * (RATE * SENT_MS // 1000 * 2)
            continue
        if k not in idx:
            raise SystemExit("немає шматка %s" % k)
        if out and not out.endswith(b"\0\0" * 50):
            out += b"\0" * (RATE * GAP_MS // 1000 * 2)
        out += idx[k]
    return bytes(out)


def demo(keys, name=None):
    idx = load_pack()
    pcm = assemble(idx, keys)
    name = name or hashlib.sha1(keys.encode()).hexdigest()[:8]
    d = os.path.join(ROOT, "demo")
    os.makedirs(d, exist_ok=True)
    wav = os.path.join(d, name + ".wav")
    with wave.open(wav, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    mp3 = wav[:-4] + ".mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wav, "-b:a", "64k", mp3], check=True)
    print("%s (%.1f с)" % (mp3, len(pcm) / 2 / RATE))
    return mp3


def mac_ip_for(ip):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.connect((ip, 9))
    me = s.getsockname()[0]
    s.close()
    return me


def push(ip):
    import ha_ws
    me = mac_ip_for(ip)
    d = os.path.dirname(PACK)

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=d, **kw)

        def log_message(self, fmt, *args):
            print("  http:", fmt % args, flush=True)

        def do_GET(self):   # віддав файл до кінця — можна закривати
            super().do_GET()
            H.done = True

    srv = http.server.ThreadingHTTPServer(("0.0.0.0", 8766), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = "http://%s:8766/voice.pvp" % me
    print("віддаю %s (%.1f МБ)" % (url, os.path.getsize(PACK) / 1048576), flush=True)
    r = subprocess.run(["/usr/bin/python3", os.path.join(os.path.expanduser("~/Documents/homeassistant/tools"), "ha_ws.py"),
                        json.dumps({"type": "call_service", "domain": "esphome", "service": "ha_panel_ui_cmd",
                                    "service_data": {"cmd": "voice get " + url}})], capture_output=True, text=True)
    if '"success": true' not in r.stdout:
        srv.shutdown()
        sys.exit("HA не прийняв команду: " + (r.stdout + r.stderr)[-300:])
    # панель забирає сама; сервер живе, поки не забрала (до 6 хв)
    t0 = time.time()
    while time.time() - t0 < 360:
        time.sleep(2)
        if getattr(H, "done", False):
            break
    time.sleep(3)
    srv.shutdown()
    print("сервер зупинено (%.0f с)" % (time.time() - t0))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == "build":
        build()
    elif cmd == "demo":
        for i, k in enumerate(sys.argv[2:]):
            demo(k, "demo%d" % (i + 1))
    elif cmd == "push":
        push(sys.argv[2])
    elif cmd == "list":
        for k, t in pieces():
            print(k, "—", t)
    else:
        sys.exit(__doc__)
