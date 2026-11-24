#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірочні файли для медіатеки панелі (18.11.2026, Т170 крок 5): книга з трьох розділів (голос сповіщень HA — той самий
синтезатор, що tools/voice_pack.py; перший розділ довший — щоб перевірити «продовжити з середини») і мелодія для «Музика».
Лише свої вигадані тексти й тони — нічого чужого на карту власника.

  /usr/bin/python3 tools/media_test_files.py build          — файли в tools/media_test/build/
  /usr/bin/python3 tools/media_test_files.py push IP        — на карту панелі по мережі (тимчасовий HTTP на комп'ютері, «sd get» через HA):
                                                              /Аудіокниги/Перевірка/…, /Музика/Перевірка/…"""
import json, os, subprocess, sys, threading, time, http.server, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "media_test", "build")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))

BOOK = [
    ("01 Розділ перший.mp3", [
        "Розділ перший.",
        "Це перевірка медіатеки панелі. Панель грає файли з карти пам'яті без інтернету і без Хоум Асистанта.",
        "Аудіокниги лежать у теці Аудіокниги, кожна книга — своєю текою, а розділи — файлами по порядку.",
        "Коли ви зупиняєте книгу, панель запам'ятовує місце. Наступного разу в теці книги першим рядком буде «Продовжити».",
        "Якщо панель перебиває оголошення чи розмова з помічником, книга потім іде далі з того самого місця.",
        "Цей розділ трохи довший, щоб перевірити, як продовжується читання з середини файлу.",
        "Кінець першого розділу.",
    ]),
    ("02 Розділ другий.mp3", [
        "Розділ другий.",
        "Коли розділ закінчується, панель сама вмикає наступний. Кнопки ліворуч і праворуч на пульті гортають розділи.",
    ]),
    ("03 Розділ третій.mp3", [
        "Розділ третій.",
        "Це останній розділ перевірочної книги. Після нього панель замовкне, а закладка зникне — книгу дочитано.",
    ]),
]


def build():
    import voice_pack   # той самий синтез через HA, з кешем
    os.makedirs(os.path.join(OUT, "book"), exist_ok=True)
    os.makedirs(os.path.join(OUT, "music"), exist_ok=True)
    for name, parts in BOOK:
        mp3s = [voice_pack.synth(t) for t in parts]
        lst = os.path.join(OUT, "list.txt")
        with open(lst, "w") as f:
            for m in mp3s:
                f.write("file '%s'\n" % m)
        dst = os.path.join(OUT, "book", name)
        # як справжні аудіокниги: MP3 моно 64 кбіт/с, 44,1 кГц
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-ac", "1", "-ar", "44100",
                        "-b:a", "64k", dst], check=True)
        print(dst, "%.0f КБ" % (os.path.getsize(dst) / 1024))
    # мелодія: гама вгору й униз (синус із плавним краєм), MP3 стерео 128 кбіт/с
    notes = [262, 294, 330, 349, 392, 440, 494, 523, 494, 440, 392, 349, 330, 294, 262]
    expr = "+".join("0.25*sin(2*PI*%d*t)*between(t,%.2f,%.2f)*min(1,(t-%.2f)*20)*min(1,(%.2f-t)*20)" %
                    (f, i * 0.6, i * 0.6 + 0.55, i * 0.6, i * 0.6 + 0.55) for i, f in enumerate(notes))
    dst = os.path.join(OUT, "music", "01 Гама.mp3")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc='%s':s=44100:d=%.1f" % (expr, len(notes) * 0.6),
                    "-ac", "2", "-b:a", "128k", dst], check=True)
    print(dst, "%.0f КБ" % (os.path.getsize(dst) / 1024))


def push(ip):
    import ha_ws
    from voice_pack import mac_ip_for
    me = mac_ip_for(ip)
    files = [("book/" + n, "/Аудіокниги/Перевірка/" + n) for n, _ in BOOK] + [("music/01 Гама.mp3", "/Музика/Перевірка/01 Гама.mp3")]
    got = set()

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=OUT, **kw)

        def log_message(self, fmt, *args):
            print("  http:", fmt % args, flush=True)

        def do_GET(self):
            super().do_GET()
            got.add(urllib.parse.unquote(self.path))

    srv = http.server.ThreadingHTTPServer(("0.0.0.0", 8766), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    for src, dst in files:
        url = "http://%s:8766/%s" % (me, urllib.parse.quote(src))
        cmd = "sd get %s %s" % (url, dst)
        r = subprocess.run(["/usr/bin/python3", os.path.join(os.path.expanduser("~/Documents/homeassistant/tools"), "ha_ws.py"),
                            json.dumps({"type": "call_service", "domain": "esphome", "service": "ha_panel_ui_cmd",
                                        "service_data": {"cmd": cmd}}, ensure_ascii=False)], capture_output=True, text=True)
        if '"success": true' not in r.stdout:
            print("HA не прийняв:", dst, (r.stdout + r.stderr)[-200:])
            continue
        t0 = time.time()
        while "/" + src not in got and time.time() - t0 < 120:
            time.sleep(0.5)
        time.sleep(2)   # панель дописує й перейменовує
        print("→", dst, "за %.0f с" % (time.time() - t0), flush=True)
    srv.shutdown()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    if sys.argv[1] == "build":
        build()
    elif sys.argv[1] == "push":
        push(sys.argv[2])
    else:
        sys.exit(__doc__)
