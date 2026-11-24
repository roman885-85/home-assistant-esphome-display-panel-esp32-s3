#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Шлях голосового сповіщення БЕЗ звуку на панелі (13.11): адреса синтезу зі script.notify_send → HA готує звук так
само, як для панелі (media_source/resolve_media) → звук качається на комп'ютері і перевіряється. Нічого не звучить і не змінюється.
  [HA_URL=…] tools/notify_path_check.py ["текст сповіщення"]"""
import json, os, re, subprocess, sys, tempfile, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
from ha_ws import rest, rest_text, HA

TEXT = sys.argv[1] if len(sys.argv) > 1 else "Це беззвучна перевірка шляху сповіщень, число сорок два."


def find(node, key, out):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key and isinstance(v, str):
                out.append(v)
            else:
                find(v, key, out)
    elif isinstance(node, list):
        for x in node:
            find(x, key, out)
    return out


def fetch(ha, media_id):
    t0 = time.time()
    r = ha.call({"type": "media_source/resolve_media", "media_content_id": media_id})
    if not r.get("success"):
        return "resolve_media: %s" % (r.get("error"),)
    path = r["result"]["url"]
    full = (ha_ws.HA_URL + path) if path.startswith("/") else ha_ws.HA_URL + "/" + path.split("/", 3)[3]
    try:
        resp = urllib.request.urlopen(urllib.request.Request(full, headers={"User-Agent": ha_ws.UA}), timeout=120)
    except Exception as err:  # noqa: BLE001
        return "звук не віддано: %s (за %.2f с)" % (str(err)[:80], time.time() - t0)
    first = None; data = bytearray()
    while True:
        c = resp.read(2048)
        if not c:
            break
        first = first if first is not None else time.time() - t0
        data += c
    fn = os.path.join(tempfile.gettempdir(), "notify_path.mp3"); open(fn, "wb").write(data)
    out = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", fn, "-f", "null", "-"], capture_output=True, text=True).stderr
    os.remove(fn)
    d = re.findall(r"time=(\d+):(\d+):([\d.]+)", out)
    return "%s, перший звук за %.2f с, усе за %.2f с, %d Б, %.1f с звуку, помилок розбору %d" % (
        r["result"].get("mime_type"), first or -1, time.time() - t0, len(data), float(d[-1][2]) if d else 0, len(re.findall(r"Error|invalid", out)))


ha = HA()
cfg = rest("GET", "/api/config/script/config/notify_send")
ids = [x for x in find(cfg, "media_content_id", []) if "media-source://tts" in x]
print("script.notify_send: адрес синтезу %d" % len(ids))
for x in ids:
    url = rest_text("POST", "/api/template", {"template": "{% set say = " + json.dumps(TEXT, ensure_ascii=False) + " %}" + x}, timeout=60).strip()
    print("  адреса:", url[:110] + ("…" if len(url) > 110 else ""))
    print("  звук:  ", fetch(ha, url))
