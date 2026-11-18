#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Скільки триває синтез фрази голосом HA (Edge) і чи не «застряг» він: tts_probe.py [--cache] [--timeout 30] "фраза" …"""
import sys, os, json, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
a = sys.argv[1:]
cache = "--cache" in a; a = [x for x in a if x != "--cache"]
TO = 30.0
if "--timeout" in a:
    i = a.index("--timeout"); TO = float(a[i + 1]); del a[i:i + 2]
H = {"Authorization": "Bearer " + ha_ws.token(), "Content-Type": "application/json", "User-Agent": ha_ws.UA}
for text in a:
    t0 = time.time()
    try:
        body = {"engine_id": "tts.edge_tts_service_edge_tts", "message": text, "language": "uk-UA", "options": {"voice": "uk-UA-PolinaNeural"}, "cache": cache}
        url = json.loads(urllib.request.urlopen(urllib.request.Request(ha_ws.HA_URL + "/api/tts_get_url", data=json.dumps(body).encode(), method="POST", headers=H), timeout=TO).read())["url"]
        data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ha_ws.UA}), timeout=TO).read()
        print("%s ok   %5.1f с %6d Б  %s" % (time.strftime("%H:%M:%S"), time.time() - t0, len(data), text), flush=True)
    except Exception as ex:
        print("%s ЗБІЙ %5.1f с %s  %s" % (time.strftime("%H:%M:%S"), time.time() - t0, ex.__class__.__name__, text), flush=True)
