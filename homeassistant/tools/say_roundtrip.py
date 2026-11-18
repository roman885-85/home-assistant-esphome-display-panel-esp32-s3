# -*- coding: utf-8 -*-
"""Як відповідь помічника ЗВУЧИТЬ (13.11, Т107): речення → вимовний прохід speak.py (або без нього, --raw) → синтез HA
(Edge, Поліна) → розпізнавання Groq українською (служба online_assistant.stt_probe) → що почуто.
  /usr/bin/python3 tools/say_roundtrip.py [--raw] файл_з_реченнями | "речення" …
Так знайдено: «ЗСУ звільнили село» звучало «Сузвільнили село», «від МВФ» — «від Міжнародний валютний фонд», «з ПДВ» —
«з проблеми Дальнего Востока». Записи кладуться в HA у /config/dbg/roundtrip (Downloader; не в /config/www — та тека відкрита без входу), пауза між запитами 3,3 с
(Groq: 20 запитів на хвилину). Місцевий Whisper (tools/say_check.py) для абревіатур не годиться — гірше чує короткі слова."""
import os, sys, time, hashlib, subprocess, shutil
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools")); sys.path.insert(0, os.path.join(ROOT, "custom_components", "online_assistant"))
import ha_ws, say_check, importlib
import speak
args = sys.argv[1:]
raw = "--raw" in args; args = [a for a in args if a != "--raw"]
sents = [l.strip() for l in open(args[0], encoding="utf-8") if l.strip()] if len(args) == 1 and os.path.exists(args[0]) else args
VOICE = "uk-UA-PolinaNeural"
tmp = os.path.join(ROOT, "voice_rec", "say_check", "wav"); os.makedirs(tmp, exist_ok=True)
names = []
for k, s in enumerate(sents):
    said = s if raw else speak.to_speech(s)
    mp3 = say_check.synth(said, VOICE)
    name = "s" + hashlib.sha1(said.encode()).hexdigest()[:10] + ".wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", mp3, "-af", "adelay=250|250,apad=pad_dur=0.6", "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", os.path.join(tmp, name)], check=True)
    names.append((s, said, name))
import tempfile
up = os.path.join(tempfile.mkdtemp(prefix="say_roundtrip_"), "wav"); os.makedirs(up)
for _, _, name in names: shutil.copy(os.path.join(tmp, name), up)
subprocess.run([sys.executable, os.path.join(ROOT, "tools", "ha_put.py"), "--tree", up, "dbg/roundtrip"], check=True, stdout=subprocess.DEVNULL)
ha = ha_ws.HA(); ha.ws.sock.settimeout(60)
for s, said, name in names:
    res = {}
    for attempt in range(3):
        r = ha.call({"type": "execute_script", "sequence": [{"action": "online_assistant.stt_probe", "data": {"path": "/config/dbg/roundtrip/" + name, "prompt": "", "language": "uk"}, "response_variable": "r"}, {"stop": "ok", "response_variable": "r"}]})
        res = (r.get("result") or {}).get("response") or {}
        if "429" not in str(res.get("error", "")): break
        time.sleep(20)
    print("ТЕКСТ: %s%s\nЧУТИ:  %s\n" % (s, ("\nКАЖЕ:  " + said) if said != s else "", res.get("text") if not res.get("error") else "ПОМИЛКА " + str(res["error"])[:60]), flush=True)
    time.sleep(3.3)
