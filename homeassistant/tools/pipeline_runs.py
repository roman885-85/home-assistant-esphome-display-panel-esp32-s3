# -*- coding: utf-8 -*-
"""Останні сеанси конвеєра HA з часом подій (місцевий час). pdbg.py [скільки=8] [від_ГГ:ХХ:СС]"""
import sys, os, json, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
N = int(sys.argv[1]) if len(sys.argv) > 1 else 8
FROM = sys.argv[2] if len(sys.argv) > 2 else ""
ha = ha_ws.HA()
pls = ha.call({"type": "assist_pipeline/pipeline/list"})["result"]["pipelines"]
runs = []
for p in pls:
    r = ha.call({"type": "assist_pipeline/pipeline_debug/list", "pipeline_id": p["id"]})["result"]["pipeline_runs"]
    for x in r: runs.append((x["timestamp"], p["id"], p["name"], x["pipeline_run_id"]))
runs.sort()
def loc(ts):
    return datetime.datetime.fromisoformat(ts).astimezone().strftime("%H:%M:%S.%f")[:-3]
for ts, pid, pname, rid in runs[-N:]:
    if FROM and loc(ts) < FROM: continue
    ev = ha.call({"type": "assist_pipeline/pipeline_debug/get", "pipeline_id": pid, "pipeline_run_id": rid})["result"]["events"]
    print("сеанс %s  «%s»  %s" % (loc(ts), pname[:28], rid[-8:]))
    for e in ev:
        d = e.get("data") or {}
        extra = ""
        if e["type"] == "stt-end": extra = "«%s»" % ((d.get("stt_output") or {}).get("text") or "")[:60]
        elif e["type"] == "error": extra = "%s: %s" % (d.get("code"), str(d.get("message"))[:80])
        elif e["type"] == "intent-end": extra = str(((d.get("intent_output") or {}).get("response") or {}).get("speech", {}).get("plain", {}).get("speech", ""))[:60]
        elif e["type"] == "run-start": extra = "conv=%s" % str(d.get("conversation_id"))[-6:]
        print("    %s  %-14s %s" % (loc(e["timestamp"]), e["type"], extra))
