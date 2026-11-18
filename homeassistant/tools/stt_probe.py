#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Порівняння розпізнавання на записах конвеєра (12.11, Т104) — служба online_assistant.stt_probe.
  tools/stt_probe.py ШЛЯХ_У_HA [ШЛЯХ…]   — кожен запис проганяється набором (модель, мова, підказка, підсилення)"""
import os, sys, time, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
VARIANTS = [
    ("turbo, як зараз", {}),
    ("turbo, мова ru", {"language": "ru"}),
    ("large-v3", {"model": "whisper-large-v3"}),
    ("large-v3, мова ru", {"model": "whisper-large-v3", "language": "ru"}),
    ("large-v3, ru, без підказки", {"model": "whisper-large-v3", "language": "ru", "prompt": ""}),
    ("turbo, +20 дБ", {"gain_db": 20}),
    ("large-v3, +20 дБ", {"model": "whisper-large-v3", "gain_db": 20}),
]
ha = ha_ws.HA()
for path in sys.argv[1:]:
    print("===", path.split("/")[-2])
    for name, extra in VARIANTS:
        r = ha.call({"type": "execute_script", "sequence": [
            {"action": "online_assistant.stt_probe", "data": dict({"path": path}, **extra), "response_variable": "r"},
            {"stop": "ok", "response_variable": "r"}]})
        res = (r.get("result") or {}).get("response") or {}
        if res.get("error"):
            print(f"  {name:28s} ПОМИЛКА {res['error']}")
        else:
            lp = [s[1] for s in res.get("segments", [])]
            print(f"  {name:28s} «{res.get('text')}»  мова {res.get('language')}, упевненість {lp}, {res.get('ms')} мс")
        time.sleep(3.2)
