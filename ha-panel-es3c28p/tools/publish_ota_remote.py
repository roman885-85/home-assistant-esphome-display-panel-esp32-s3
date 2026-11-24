#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Оновлення панелі через HA, коли цей комп'ютер НЕ в домашній мережі (11.11; publish_ota.py віддає файли з комп'ютера у локальній мережі —
HA їх тоді не дістане). Прошивка — завантаженням у теку медіа HA (/api/media_source/local_source/upload, як «Завантажити»
в медіа-браузері), далі терміналом HA (tools/ha_term.py ~/Documents/homeassistant) — у /config/www/panel_ota (архів, index,
latest, manifest — та сама будова, що в publish_ota.py), звірка md5, «Перевірити оновлення» й, з --install, встановлення.
  HA_URL=https://ha.example.com publish_ota_remote.py [--install] ["що нового"]"""
import hashlib, json, os, re, subprocess, sys, tempfile, time, urllib.request, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
import ha_ws  # noqa: E402
import publish_ota as P  # noqa: E402  (шляхи, build_time, build_id, label, update_entity — спільні)

HA = ha_ws.HA_URL
TERM = os.path.expanduser("~/Documents/homeassistant/tools/ha_term.py")


def upload_media(data, name, subdir="panel_ota_upload"):
    boundary = uuid.uuid4().hex
    parts = []
    def field(n, v):
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, n, v)).encode())
    field("media_content_id", "media-source://media_source/local/" + subdir)
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\nContent-Type: video/mp4\r\n\r\n"
                  % (boundary, name)).encode() + data + b"\r\n")
    parts.append(("--%s--\r\n" % boundary).encode())
    rq = urllib.request.Request(HA + "/api/media_source/local_source/upload", data=b"".join(parts), method="POST",
                                headers={"Authorization": "Bearer " + ha_ws.token(), "User-Agent": ha_ws.UA,
                                         "Content-Type": "multipart/form-data; boundary=" + boundary})
    return json.loads(urllib.request.urlopen(rq, timeout=300).read() or b"{}")


def term(cmd, until, wait=120):
    r = subprocess.run(["/usr/bin/python3", TERM, "--cmd", cmd, "--until", until, "--wait", str(wait)],
                       capture_output=True, text=True, env=dict(os.environ, HA_URL=HA))
    return r.stdout + r.stderr


def put(local, remote):
    r = subprocess.run(["/usr/bin/python3", TERM, "--put", local, remote], capture_output=True, text=True, env=dict(os.environ, HA_URL=HA))
    return r.stdout + r.stderr


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    install = "--install" in sys.argv
    summary = args[0] if args else "Нова прошивка панелі"
    data = open(P.OTA_BIN, "rb").read()
    md5 = hashlib.md5(data).hexdigest()
    version = P.build_time()
    bid = P.build_id(version)
    path = "archive/%s/firmware.ota.bin" % bid
    print("версія «%s», %d Б, md5 %s" % (version, len(data), md5))
    print("медіа HA:", upload_media(data, "fw_%s.bin" % bid))

    def manifest(choice):
        m = {"name": "Панель HA", "version": version, "home_assistant_domain": "esphome",
             "builds": [{"chipFamily": "ESP32-S3", "ota": {"path": path, "md5": md5, "summary": summary, "release_url": ""}}]}
        if choice:
            m["choice"] = True
        return json.dumps(m, ensure_ascii=False, indent=1)
    try:
        index = json.loads(urllib.request.urlopen(urllib.request.Request("%s/local/panel_ota/archive/index.json?t=%d" % (HA, time.time()),
                                                                         headers={"User-Agent": ha_ws.UA}), timeout=30).read())
    except Exception:
        index = []
    index = [e for e in index if e.get("id") != bid]
    index.insert(0, {"id": bid, "version": version, "summary": summary, "md5": md5, "size": len(data)})
    index = index[:10]
    tmp = tempfile.mkdtemp(prefix="ota_remote_")
    files = {"am.json": manifest(True), "ix.json": json.dumps(index, ensure_ascii=False, indent=1), "lt.json": manifest(False), "mm.json": manifest(False)}
    for n, body in files.items():
        open(os.path.join(tmp, n), "w", encoding="utf-8").write(body)
        print(n, put(os.path.join(tmp, n), "/tmp/ota_" + n).strip().splitlines()[-1:])
    W = "/homeassistant/www/panel_ota"
    cmd = ("mkdir -p %s/archive/%s && cp /media/panel_ota_upload/fw_%s.bin %s/%s && cp /tmp/ota_am.json %s/archive/%s/manifest.json && "
           "cp /tmp/ota_ix.json %s/archive/index.json && cp /tmp/ota_lt.json %s/archive/latest.json && cp /tmp/ota_mm.json %s/manifest.json && "
           "md5sum %s/%s | cut -c1-32 | sed 's/^/MD5=/' && echo DONE$((1+1))"
           % (W, bid, bid, W, path, W, bid, W, W, W, W, path))
    out = term(cmd, "DONE2", 120)
    m = re.search(r"MD5=([0-9a-f]{32})", out)
    print("у HA md5:", m.group(1) if m else out[-300:])
    if not m or m.group(1) != md5:
        sys.exit("md5 у HA не збігся — не встановлюю")
    term("rm -f /media/panel_ota_upload/fw_%s.bin /tmp/ota_*.json && echo RM$((1+1))" % bid, "RM2", 60)
    P.HA = HA
    P.update_choice(index)
    P.check(version, install)


if __name__ == "__main__":
    main()
