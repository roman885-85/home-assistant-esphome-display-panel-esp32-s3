#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Т101 (12.11): запобіжник online_assistant — сеанс розпізнавання без жодного шматка звуку має закінчитись сам (~8 с), а не
«слухати» вічно (18:54–19:00 так висів сеанс панелі). assist_pipeline/run (stt → intent) конвеєром панелі, звуку не шлемо.
  tools/no_audio_test.py [скільки_чекати_с=40]"""
import os, sys, time, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
WAIT = float(sys.argv[1]) if len(sys.argv) > 1 else 40
ha = ha_ws.HA()
pl = ha.call({"type": "assist_pipeline/pipeline/list"})["result"]
pid = [p["id"] for p in pl["pipelines"] if "Поліна (Edge" in p["name"]][0]
mid = ha.next_id; ha.next_id += 1
ha.ws.send({"id": mid, "type": "assist_pipeline/run", "start_stage": "stt", "end_stage": "intent",
            "input": {"sample_rate": 16000}, "pipeline": pid, "timeout": WAIT + 30})
t0 = time.time(); seen = []
ha.ws.sock.settimeout(WAIT)
try:
    while time.time() - t0 < WAIT:
        m = ha.ws.recv()
        if m.get("id") != mid: continue
        if m.get("type") == "result" and not m.get("success"):
            print("помилка:", m.get("error")); break
        if m.get("type") != "event": continue
        ev = m["event"]; t = ev.get("type"); d = ev.get("data") or {}
        seen.append(f"{t}@{time.time() - t0:.1f}с")
        if t == "stt-end": print("stt-end, текст:", repr((d.get("stt_output") or {}).get("text")))
        if t == "run-end": break
except Exception as e:
    print("чекання обірвано:", type(e).__name__)
print("події:", ", ".join(seen))
print("ПІДСУМОК:", "сеанс закінчився сам" if any(x.startswith("run-end") for x in seen) else f"ВИСИТЬ понад {WAIT:.0f} с")
