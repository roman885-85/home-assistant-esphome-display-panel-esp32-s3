#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Історія голосу з HA (online_assistant.voice_history, з 09.11): що почуто (ким: S2P / Groq / Whisper) і що відповів
онлайн-помічник. Для Р3 — нові фрази власника, яких немає в каталозі (далі tools/intent_probe.py).
  tools/voice_history.py [скільки=50] [--since ГГГГ-ММ-ДД]"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws

n = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 50
since = sys.argv[sys.argv.index("--since") + 1] if "--since" in sys.argv else ""
ha = ha_ws.HA()
r = ha.call({"type": "execute_script", "sequence": [
    {"action": "online_assistant.voice_history", "data": {"count": n}, "response_variable": "h"},
    {"stop": "ok", "response_variable": "h"}]})
items = ((r.get("result") or {}).get("response") or {}).get("items", [])
for x in items:
    if since and x.get("t", "") < since:
        continue
    t = x.get("t", "")[5:16].replace("T", " ")
    if x.get("kind") == "почуто":
        print(f"{t}  🎤 {x.get('src',''):14s} {x.get('sec','')!s:>5} с  «{x.get('text','')}»" + (f"  (S2P: «{x['s2p']}»)" if x.get("s2p") else ""))
    else:
        print(f"{t}  💬 {x.get('path',''):28s} «{x.get('text','')}» → {'ПОМИЛКА: ' if x.get('error') else ''}{x.get('answer','')[:160]}")
print(f"записів: {len(items)}")
