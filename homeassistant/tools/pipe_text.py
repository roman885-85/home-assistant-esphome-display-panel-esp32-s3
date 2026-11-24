#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Фраза текстом через конвеєр HA (як після розпізнавання): спершу локальні команди (prefer_local_intents), далі
онлайн-помічник — лише стадія розуміння, без синтезу й без звуку. Команди ВИКОНУЮТЬСЯ — давати лише ті, що читають стан.
  tools/pipe_text.py [--tts] [--pipeline "Розумний (Поліна)"] "фраза" ["фраза"…]   (типово — бажаний, «Поліна»)
--tts (13.11) — ще й стадія синтезу: конвеєр готує голос відповіді своїм рушієм, звук качається на комп'ютері (на панелі НЕ
звучить — запуск не прив'язаний до пристрою); друкує рушій, час до першого звуку й до кінця, довжину звуку."""
import json, socket, sys, time, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws

ha = ha_ws.HA()
pl = ha.call({"type": "assist_pipeline/pipeline/list"})["result"]
pid = pl["preferred_pipeline"]
args = sys.argv[1:]
TTS = "--tts" in args
args = [x for x in args if x != "--tts"]
if args[:1] == ["--pipeline"]:   # 09.11: конвеєр за початком назви, напр. --pipeline "Розумний (Поліна)"
    pid = next(p["id"] for p in pl["pipelines"] if p["name"].startswith(args[1]))
    args = args[2:]
for text in args:
    mid = ha.next_id
    ha.next_id += 1
    t0 = time.time()
    ha.ws.send({"id": mid, "type": "assist_pipeline/run", "start_stage": "intent", "end_stage": "tts" if TTS else "intent",
                "input": {"text": text}, "pipeline": pid})
    tts = None
    ha.ws.sock.settimeout(2)
    speech, local = None, None
    end = time.time() + 30
    while time.time() < end:
        try:
            m = ha.ws.recv()
        except socket.timeout:
            continue
        if m.get("id") != mid or m.get("type") != "event":
            continue
        e = m["event"]
        if e["type"] == "intent-end":
            io = (e.get("data") or {}).get("intent_output") or {}
            speech = (((io.get("response") or {}).get("speech") or {}).get("plain") or {}).get("speech")
            local = (e.get("data") or {}).get("processed_locally")
        if e["type"] == "tts-start":
            tts = {"engine": (e.get("data") or {}).get("engine"), "voice": (e.get("data") or {}).get("voice"), "t_start": time.time() - t0}
        if e["type"] == "tts-end" and tts is not None:
            tts["url"] = ((e.get("data") or {}).get("tts_output") or {}).get("url")
            tts["t_url"] = time.time() - t0
        if e["type"] == "error":
            print("  ПОМИЛКА конвеєра:", json.dumps(e.get("data"), ensure_ascii=False)[:200])
        if e["type"] in ("run-end", "error"):
            break
    print("• %s (%.2f с, %s) → %s" % (text, time.time() - t0, "локально" if local else "модель/транслітом", speech))
    if TTS and tts and tts.get("url"):
        import urllib.request, subprocess, re, tempfile
        url = tts["url"] if tts["url"].startswith("http") else ha_ws.HA_URL + tts["url"]
        url = ha_ws.HA_URL + "/" + url.split("/", 3)[3] if not url.startswith(ha_ws.HA_URL) else url      # адресу HA дає внутрішню — беремо шлях
        r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ha_ws.UA}), timeout=120)
        first = None; data = bytearray()
        while True:
            c = r.read(2048)
            if not c:
                break
            first = first if first is not None else time.time() - t0
            data += c
        fn = os.path.join(tempfile.gettempdir(), "pipe_text_tts" + os.path.splitext(url.split("?")[0])[1])
        open(fn, "wb").write(data)
        out = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", fn, "-f", "null", "-"], capture_output=True, text=True).stderr
        d = re.findall(r"time=(\d+):(\d+):([\d.]+)", out)
        dur = (int(d[-1][0]) * 3600 + int(d[-1][1]) * 60 + float(d[-1][2])) if d else 0
        print("  голос: рушій %s, голос %s | адреса готова за %.2f с, перший звук за %.2f с, усе за %.2f с | %d Б, %.1f с звуку (%s), помилок розбору %d" % (
            tts["engine"], tts["voice"], tts["t_url"], first or -1, time.time() - t0, len(data), dur, os.path.splitext(fn)[1][1:], len(re.findall(r"Error|invalid", out))))
        os.remove(fn)
    elif TTS:
        print("  голос: стадії синтезу не було (відповідь без мови?)")
