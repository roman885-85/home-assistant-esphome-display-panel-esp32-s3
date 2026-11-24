#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Покласти файли в /config HA без браузера: інтеграція Downloader (каталог /config) забирає їх з тимчасового
HTTP-сервера на комп'ютері (порт 8767, лише на час викладки) і пише в підкаталог.

  ha_put.py КАТАЛОГ_У_HA файл [файл…]          — напр. ha_put.py custom_components/online_assistant api.py
  ha_put.py --tree ЛОКАЛЬНИЙ_КАТАЛОГ КАТАЛОГ_У_HA  — увесь каталог (без __pycache__), підкаталоги зберігаються

08.11: замість терміналу Studio Code Server — відкритий редактор із «довіреною» текою /config (розширення індексують
конфігурацію) збігся в часі із зависанням ВМ HA на 3 ГБ пам'яті. Перевірка: подія downloader_download_completed на
кожен файл (Downloader — у /config, створює підкаталоги сам).

13.11: записи голосу й інше особисте — НЕ в www/… (усе з /config/www HA віддає як /local/… без входу, і назовні теж);
для перевірок — dbg/… (служба online_assistant.stt_probe читає /config/dbg)."""
import http.server, json, os, shutil, socket, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws

PORT = 8767


def my_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("homeassistant.local", 8123))
        return s.getsockname()[0]
    finally:
        s.close()


def ensure_downloader():
    for e in ha_ws.rest("GET", "/api/config/config_entries/entry"):
        if e["domain"] == "downloader":
            return
    f = ha_ws.rest("POST", "/api/config/config_entries/flow", {"handler": "downloader", "show_advanced_options": False})
    r = ha_ws.rest("POST", "/api/config/config_entries/flow/" + f["flow_id"], {"download_dir": "/config"})
    if r.get("type") != "create_entry":
        sys.exit("Downloader не створився: %s" % json.dumps(r, ensure_ascii=False)[:300])
    print("HA: Downloader створено (каталог /config)")
    time.sleep(3)


def put(pairs):
    """pairs: [(локальний файл, підкаталог у /config, ім'я)]"""
    tmp = tempfile.mkdtemp(prefix="ha_put_")
    urls = []
    for i, (src, sub, name) in enumerate(pairs):
        d = os.path.join(tmp, str(i))
        os.makedirs(d)
        shutil.copy(src, os.path.join(d, name))
        urls.append((str(i) + "/" + name, sub, name))

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=tmp, **k)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Quiet)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://%s:%d/" % (my_ip(), PORT)
    ha = ha_ws.HA()
    try:
        ensure_downloader()
        sub_id = ha.next_id
        ha.call({"type": "subscribe_events", "event_type": "downloader_download_completed"})
        ha.call({"type": "subscribe_events", "event_type": "downloader_download_failed"})
        ok = 0
        for path, sub, name in urls:
            # подія може прийти ще до відповіді на виклик (служба чекає завантаження) — читаємо все в одному циклі
            mid = ha.next_id
            ha.next_id += 1
            ha.ws.send({"id": mid, "type": "call_service", "domain": "downloader", "service": "download_file",
                        "service_data": {"url": base + path, "subdir": sub, "filename": name, "overwrite": True}})
            end = time.time() + 60
            ha.ws.sock.settimeout(2)
            done = None
            while time.time() < end and done is None:
                try:
                    m = ha.ws.recv()
                except socket.timeout:
                    continue
                if m.get("type") == "result" and m.get("id") == mid and not m.get("success"):
                    done = "помилка служби: %s" % m.get("error")
                elif m.get("type") == "event":
                    ev = m["event"]
                    if ev["data"].get("filename", "").endswith(name) or ev["data"].get("url", "").endswith(path):
                        done = ev["event_type"]
            ha.ws.sock.settimeout(60)
            if done != "downloader_download_completed":
                sys.exit("НЕ ВИКЛАДЕНО %s/%s (%s)" % (sub, name, done or "немає відповіді"))
            ok += 1
            print("  /config/%s/%s" % (sub, name))
        print("викладено файлів: %d" % ok)
    finally:
        srv.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == "--tree":
        local, dest = a[1], a[2].strip("/")
        pairs = []
        for root, dirs, files in os.walk(local):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            rel = os.path.relpath(root, local)
            for f in sorted(files):
                if f.endswith(".pyc") or f.startswith("."):
                    continue
                pairs.append((os.path.join(root, f), dest if rel == "." else dest + "/" + rel, f))
        put(pairs)
    else:
        dest = a[0].strip("/")
        put([(f, dest, os.path.basename(f)) for f in a[1:]])
