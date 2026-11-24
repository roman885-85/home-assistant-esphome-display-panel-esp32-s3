#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Розбір записів живих команд (Р1, Б51): wav із /share/assist_pipeline (записує HA, debug_recording_dir) → Whisper на комп'ютері
(«правда»: що сказано) і Speech-to-Phrase у HA (що почув конвеєр зараз). Запуск: .venv-whisper/bin/python tools/voice_rec_analyze.py
  [--model small|medium] [--no-ha]   → voice_rec/РОЗБІР.md (таблиця: файл, тривалість, Whisper, S2P, відповідь)"""
import glob
import json
import os
import socket
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.expanduser("~/Documents/homeassistant/voice_rec")
model_name = "small"
if "--model" in sys.argv:
    model_name = sys.argv[sys.argv.index("--model") + 1]
use_ha = "--no-ha" not in sys.argv

# Whisper — довго (≈15 с на файл на комп'ютері): результати кешуються у voice_rec/whisper.json
CACHE = os.path.join(ROOT, "whisper.json")
cache = json.load(open(CACHE, encoding="utf-8")) if os.path.exists(CACHE) else {}
model = None
rows = []
pid = None
if use_ha:
    socket.setdefaulttimeout(120)
    import ha_ws
    pid = ha_ws.HA("http://homeassistant.local:8123").call({"type": "assist_pipeline/pipeline/list"})["result"]["preferred_pipeline"]
    from voice_test import run
for wav in sorted(glob.glob(os.path.join(ROOT, "*.wav")), key=os.path.getmtime):
    name = os.path.basename(wav)[:-4]
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", wav], capture_output=True, text=True).stdout.strip() or 0)
    key = name + "|" + model_name
    if key in cache:
        text, lang = cache[key]
    else:
        if model is None:
            from faster_whisper import WhisperModel
            model = WhisperModel(model_name, device="cpu", compute_type="int8")
        segs, info = model.transcribe(wav, beam_size=5, vad_filter=False)
        text = " ".join(s.text.strip() for s in segs).strip()
        lang = "%s %.0f%%" % (info.language, info.language_probability * 100)
        cache[key] = [text, lang]
        json.dump(cache, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    s2p = {"text": None, "speech": None, "error": None}
    if use_ha:
        pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", wav, "-ar", "16000", "-ac", "1", "-f", "s16le", "-"], capture_output=True, check=True).stdout
        try:   # нове з'єднання на кожен файл: після помилки конвеєра HA закриває сокет («Broken pipe» на решті)
            s2p = run(ha_ws.HA("http://homeassistant.local:8123"), pid, pcm)
        except Exception as e:  # noqa: BLE001
            s2p["error"] = str(e)[:60]
    rows.append((name, dur, lang, text, s2p["text"], s2p["speech"], s2p["error"]))
    print("%-16s %4.1f с | %-8s | Whisper: %-45s | S2P: %s" % (name[:16], dur, lang, text[:45], s2p["text"] or s2p["error"]))
with open(os.path.join(ROOT, "РОЗБІР.md"), "w", encoding="utf-8") as f:
    f.write("# Розбір записів живих голосових команд (Whisper %s на комп'ютері проти Speech-to-Phrase у HA)\n\n" % model_name)
    f.write("Записи HA (`/share/assist_pipeline`), %d файлів. Whisper — що сказано; S2P — що чує конвеєр зараз (зі словником на момент розбору).\n\n" % len(rows))
    f.write("| Запис | с | Мова | Whisper (сказано) | Speech-to-Phrase (почуто) | Відповідь / помилка |\n|---|---|---|---|---|---|\n")
    for name, dur, lang, text, st, sp, err in rows:
        f.write("| %s | %.1f | %s | %s | %s | %s |\n" % (name, dur, lang, text.replace("|", "/"), st or "—", (sp or err or "—").replace("|", "/")[:80]))
print("записано voice_rec/РОЗБІР.md")
