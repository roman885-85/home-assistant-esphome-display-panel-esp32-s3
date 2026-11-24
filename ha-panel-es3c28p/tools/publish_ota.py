#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Оновлення прошивки панелі через HA, без USB (власник 07.11: «реализуй прошивку и обновление по сети без юсб через ha»).

Кладе зібрану прошивку в HA: /config/www/panel_ota/firmware.ota.bin і manifest.json. Файли HA забирає сам інтеграцією
Downloader з тимчасового сервера на комп'ютері (порт 8766, лише на час викладки). Панель раз на 30 хв читає
http://homeassistant.local:8123/local/panel_ota/manifest.json; у HA сутність «Прошивка» (Панель HA) показує нову версію —
«Встановити» (або --install звідси). Версія — час збирання (той самий рядок повертає прошивка, components/http_request).

  publish_ota.py ["що нового"]            — викласти (панель побачить за ≤30 хв або одразу після --check)
  publish_ota.py --install ["що нового"]  — викласти, попросити панель перевірити й встановити
  publish_ota.py --check                  — лише попросити панель перевірити manifest
Ключ HA — як в інших інструментах (~/Documents/homeassistant/tools/ha_ws.py). Нічого не пише у флеш панелі сам по собі:
встановлення — лише --install або кнопкою в HA."""
import hashlib
import http.server
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.request

sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
from ha_ws import token, UA  # noqa: E402

HA = "http://homeassistant.local:8123"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "esphome/.esphome/build/ha-panel")
OTA_BIN = os.path.join(BUILD, "build/firmware.ota.bin")
BUILD_INFO = os.path.join(BUILD, "src/esphome/core/build_info_data.cpp")
SUBDIR = "panel_ota"            # у /config/www (адреса /local/panel_ota/…)
DL_SUB = "www/" + SUBDIR         # Downloader з 08.11 пише в /config (tools/ha_put.py у ~/Documents/homeassistant)
PORT = 8766


def api(path, data=None, method=None, timeout=30):
    req = urllib.request.Request(HA + path, data=None if data is None else json.dumps(data).encode(),
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json",
                                          "User-Agent": UA}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
        return json.loads(body) if body else None


def build_time():
    s = open(BUILD_INFO, encoding="utf-8").read()
    m = re.findall(r'ESPHOME_BUILD_TIME_STR\[\][^"]*"([^"]+)"', s)
    if not m:
        sys.exit("немає часу збирання у " + BUILD_INFO)
    return m[-1]


def my_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("homeassistant.local", 8123))
        return s.getsockname()[0]
    finally:
        s.close()


def ensure_downloader():
    """Інтеграція Downloader у HA (каталог /config): створити, якщо її ще немає."""
    for e in api("/api/config/config_entries/entry"):
        if e["domain"] == "downloader":
            return
    flow = api("/api/config/config_entries/flow", {"handler": "downloader", "show_advanced_options": False})
    res = api("/api/config/config_entries/flow/" + flow["flow_id"], {"download_dir": "/config"})
    if res.get("type") != "create_entry":
        sys.exit("Downloader не створився: %s" % json.dumps(res, ensure_ascii=False)[:300])
    print("HA: інтеграцію Downloader створено (каталог /config)")
    time.sleep(3)


def update_entity():
    for st in api("/api/states"):
        eid = st["entity_id"]
        if eid.startswith("update.") and "panel" in eid and "proshivka" in eid.replace("_", ""):
            return eid
    for st in api("/api/states"):
        if st["entity_id"].startswith("update.") and st["attributes"].get("friendly_name", "").endswith("Прошивка"):
            return st["entity_id"]
    return None


def fetch(url, timeout=60):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Cache-Control": "no-cache"}),
                                  timeout=timeout).read()


def build_id(version):
    """«2026-11-08 00:47:12 +0200» → «20261108-004712» (каталог архіву)."""
    v = version[:19]
    return v[0:4] + v[5:7] + v[8:10] + "-" + v[11:13] + v[14:16] + v[17:19]


def label(entry):
    """Пункт вибору в HA: «2026-11-08 00:47:12 · що нового» (перші 19 знаків — версія, з них скрипт HA бере каталог)."""
    s = (entry.get("summary") or "").strip()
    return entry["version"][:19] + (" · " + (s[:70] + ("…" if len(s) > 70 else "")) if s else "")


def publish(summary):
    """Викласти збірку в HA: архів www/panel_ota/archive/<id>/ (прошивка + manifest із "choice" для вибору старішої),
    перелік archive/index.json (останні 10) і головний manifest.json (вказує на прошивку в архіві)."""
    if not os.path.exists(OTA_BIN):
        sys.exit("немає " + OTA_BIN + " — спершу зібрати")
    data = open(OTA_BIN, "rb").read()
    md5 = hashlib.md5(data).hexdigest()
    version = build_time()
    bid = build_id(version)
    summary = summary or "Нова прошивка панелі"
    path = "archive/%s/firmware.ota.bin" % bid

    def manifest(choice):
        m = {"name": "Панель HA", "version": version, "home_assistant_domain": "esphome",
             "builds": [{"chipFamily": "ESP32-S3",
                         "ota": {"path": path, "md5": md5, "summary": summary, "release_url": ""}}]}
        if choice:
            m["choice"] = True
        return json.dumps(m, ensure_ascii=False, indent=1).encode()

    try:
        index = json.loads(fetch("%s/local/%s/archive/index.json?t=%d" % (HA, SUBDIR, time.time())))
    except Exception:
        index = []
    # 08.11: ESPHome не оновлює час збирання, якщо змінився лише заголовок з includes (voice_heard.h) — версія лишається
    # тією самою, і HA не запропонує оновлення. Та сама версія з іншим файлом = збирали не через tools/build.sh.
    same = [e for e in index if e.get("id") == bid]
    if same and same[0].get("md5") != md5:
        sys.exit("версія «%s» уже викладена з іншим файлом — ESPHome не оновив час збирання; зберіть zsh tools/build.sh"
                 % version)
    index = [e for e in index if e.get("id") != bid]
    index.insert(0, {"id": bid, "version": version, "summary": summary, "md5": md5, "size": len(data)})
    index = index[:10]
    # (ім'я на тимчасовому сервері, підкаталог у /config, ім'я файлу, вміст)
    files = [("fw.bin", "%s/archive/%s" % (DL_SUB, bid), "firmware.ota.bin", data),
             ("am.json", "%s/archive/%s" % (DL_SUB, bid), "manifest.json", manifest(True)),
             ("ix.json", "%s/archive" % DL_SUB, "index.json", json.dumps(index, ensure_ascii=False, indent=1).encode()),
             # копія головного manifest (без "choice"): скрипт HA «Встановити вибрану» повертає його після встановлення,
             # інакше HA й далі пропонував би вибрану (можливо, старішу) збірку
             ("lt.json", "%s/archive" % DL_SUB, "latest.json", manifest(False)),
             # головний manifest — останнім: ніколи не вказує на ще не викладений файл
             ("mm.json", DL_SUB, "manifest.json", manifest(False))]
    tmp = tempfile.mkdtemp(prefix="panel_ota_")
    for tn, _, _, body in files:
        with open(os.path.join(tmp, tn), "wb") as f:
            f.write(body)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=tmp, **k)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Quiet)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://%s:%d/" % (my_ip(), PORT)
    try:
        ensure_downloader()
        for tn, sub, name, body in files:
            api("/api/services/downloader/download_file",
                {"url": base + tn, "subdir": sub, "filename": name, "overwrite": True}, timeout=60)
            local = sub[len("www/"):] + "/" + name
            for _ in range(90):
                time.sleep(2)
                try:
                    got = fetch("%s/local/%s?t=%d" % (HA, local, time.time()))
                except Exception:
                    continue
                if got == body:
                    break
            else:
                sys.exit("HA не забрав %s за 3 хв" % local)
            print("у HA: /local/%s (%d Б)" % (local, len(body)))
    finally:
        srv.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)
    update_choice(index)
    print("версія «%s», md5 %s" % (version, md5))
    return version


def update_choice(index):
    """Перелік збірок у HA: input_select «Прошивка панелі: версія» (створити, якщо немає; пункти — з archive/index.json)."""
    sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
    import ha_ws as W
    ha = W.HA()
    opts = [label(e) for e in index]
    lst = ha.call({"type": "input_select/list"}).get("result", [])
    cur = [x for x in lst if x.get("name") == "Прошивка панелі: версія"]
    if cur:
        r = ha.call({"type": "input_select/update", "input_select_id": cur[0]["id"], "name": cur[0]["name"],
                     "options": opts, "icon": "mdi:chip"})
    else:
        r = ha.call({"type": "input_select/create", "name": "Прошивка панелі: версія", "options": opts,
                     "icon": "mdi:chip"})
    if not r.get("success"):
        print("УВАГА: перелік версій у HA не оновлено: %s" % r.get("error"))
        return
    st = [x for x in W.rest("GET", "/api/states") if x["entity_id"].startswith("input_select.") and
          x["attributes"].get("friendly_name") == "Прошивка панелі: версія"]
    if st:
        W.rest("POST", "/api/services/input_select/select_option", {"entity_id": st[0]["entity_id"], "option": opts[0]})
        print("HA: %s — %d версій, вибрано найновішу" % (st[0]["entity_id"], len(opts)))


def check(version=None, install=False):
    eid = update_entity()
    if eid is None:
        sys.exit("у HA немає сутності «Прошивка» панелі (прошивка з update ще не стоїть?)")
    # панель перечитує manifest раз на 30 хв; кнопка «Перевірити оновлення» — одразу
    btn = None
    for st0 in api("/api/states"):
        if st0["entity_id"].startswith("button.") and "panel" in st0["entity_id"] and \
                st0["attributes"].get("friendly_name", "").endswith("Перевірити оновлення"):
            btn = st0["entity_id"]
    if btn:
        api("/api/services/button/press", {"entity_id": btn})
    else:
        api("/api/services/homeassistant/update_entity", {"entity_id": eid})
    for _ in range(30):
        time.sleep(2)
        st = api("/api/states/" + eid)
        latest = st["attributes"].get("latest_version")
        if (version is None and st["attributes"].get("in_progress") is not True and _ > 3) or latest == version:
            break
    print("%s: стоїть «%s», доступна «%s», стан %s" % (eid, st["attributes"].get("installed_version"),
                                                       st["attributes"].get("latest_version"), st["state"]))
    if install:
        if st["state"] != "on":
            sys.exit("оновлення немає — нічого встановлювати")
        api("/api/services/update/install", {"entity_id": eid}, timeout=60)
        print("встановлюю: панель завантажує прошивку з HA і перезапуститься (~1 хв без екрана й голосу)")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--check"]:
        check()
    elif args[:1] == ["--install"]:
        v = publish(" ".join(args[1:]))
        check(v, install=True)
    else:
        publish(" ".join(args))
