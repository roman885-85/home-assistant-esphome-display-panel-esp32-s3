# -*- coding: utf-8 -*-
"""Голосова команда наскрізь без панелі: фраза → синтез (Edge, українські або російські голоси) → розпізнавання
(конвеєр Assist, Speech-to-Phrase) → відповідь. Так перевіряю, чи розуміє помічник українську й російську.
  voice_test.py [--voice uk-UA-OstapNeural] [--pipeline Поліна] "фраза" ["фраза" …]
  voice_test.py --file фрази.txt          (рядок «очікуваний_ідентифікатор<TAB>фраза» або просто фраза)
Звук — 16 кГц моно: 0,3 с тиші, фраза, 1,2 с тиші (щоб розпізнавання саме побачило кінець мовлення)."""
import json, os, subprocess, sys, tempfile, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, HA_URL, token, UA

def http(url, body=None, timeout=90):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 method="POST" if body is not None else "GET",
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

CACHE = os.path.expanduser("~/Documents/homeassistant/voice_test_cache")

def speech(text, voice):
    """Синтез (Edge через HA) — з кешем на диску й повторами: Edge інколи не відповідає хвилину й більше.
    voice «mac:Milena» — голос самого Mac (російські голоси Edge з HA зараз не відповідають)."""
    import hashlib, time
    os.makedirs(CACHE, exist_ok=True)
    if voice.startswith("mac:"):
        key = os.path.join(CACHE, hashlib.sha1((voice + "|" + text).encode()).hexdigest() + ".aiff")
        if not os.path.exists(key):
            subprocess.run(["say", "-v", voice[4:], "-o", key, text], check=True)
        return subprocess.run(["ffmpeg", "-loglevel", "error", "-i", key, "-af", "adelay=300|300,apad=pad_dur=1.2",
                               "-ar", "16000", "-ac", "1", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    key = os.path.join(CACHE, hashlib.sha1((voice + "|" + text).encode()).hexdigest() + ".mp3")
    mp3 = open(key, "rb").read() if os.path.exists(key) else None
    for attempt in range(4):
        if mp3: break
        try:
            j = json.loads(http(HA_URL + "/api/tts_get_url", {"engine_id": "tts.edge_tts_service_edge_tts", "message": text,
                                                               "language": voice[:5], "options": {"voice": voice}}, timeout=30))
            mp3 = http(HA_URL + j["path"] if j.get("path") else j["url"], timeout=30)
            open(key, "wb").write(mp3)
        except Exception as e:
            print("   синтез «%s»: %s — ще раз" % (text, str(e)[:60])); time.sleep(3)
    if not mp3: raise SystemExit("синтез не вдався: " + text)
    pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", key, "-af", "adelay=300|300,apad=pad_dur=1.2",
                          "-ar", "16000", "-ac", "1", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return pcm

REALTIME = False
END_STAGE = "intent"   # --stt-only: лише розпізнавання — команди з діями (світло, гучність, таймер) НЕ виконуються   # --realtime: звук у темпі мовлення (як панель) — тоді час після кінця фрази = те, що чує власник


def run(ha, pid, pcm):
    mid = ha.next_id; ha.next_id += 1
    ha.ws.send({"id": mid, "type": "assist_pipeline/run", "start_stage": "stt", "end_stage": END_STAGE,
                "input": {"sample_rate": 16000}, "pipeline": pid})
    out = {"text": None, "speech": None, "error": None}
    hid = None
    while True:
        m = ha.ws.recv()
        if m.get("id") != mid:
            continue
        if m.get("type") == "result" and not m.get("success"):
            out["error"] = m.get("error"); return out
        if m.get("type") != "event":
            continue
        ev = m["event"]; t = ev.get("type"); d = ev.get("data") or {}
        if t == "run-start":
            hid = d["runner_data"]["stt_binary_handler_id"]
            t_start = time.time()
            for i in range(0, len(pcm), 2048):
                ha.ws.send(bytes([hid]) + pcm[i:i + 2048], opcode=2)
                if REALTIME:   # 2048 Б = 1024 відліки = 64 мс
                    lag = t_start + (i + 2048) / 32000.0 - time.time()
                    if lag > 0: time.sleep(lag)
            ha.ws.send(bytes([hid]), opcode=2)
            out["t0"] = time.time()   # звук переданий — далі час розпізнавання (08.11: граф став більшим)
        elif t == "stt-end":
            out["text"] = (d.get("stt_output") or {}).get("text")
            out["stt_s"] = time.time() - out.get("t0", time.time())
        elif t == "intent-end":
            r = ((d.get("intent_output") or {}).get("response") or {})
            out["speech"] = ((r.get("speech") or {}).get("plain") or {}).get("speech")
            out["local"] = d.get("processed_locally")
        elif t == "error":
            out["error"] = d.get("code")
        elif t == "run-end":
            return out

def main():
    a = sys.argv[1:]
    voice, pname, phrases = "uk-UA-PolinaNeural", "Поліна", []
    while a:
        x = a.pop(0)
        if x == "--voice": voice = a.pop(0)
        elif x == "--realtime":
            global REALTIME
            REALTIME = True
        elif x == "--stt-only":
            global END_STAGE
            END_STAGE = "stt"
        elif x == "--pipeline": pname = a.pop(0)
        elif x == "--file":
            for line in open(a.pop(0), encoding="utf-8"):
                line = line.strip()
                if line and not line.startswith("#"): phrases.append(line.split("\t")[-1])
        else: phrases.append(x)
    ha = HA()
    pl = ha.call({"type": "assist_pipeline/pipeline/list"})["result"]["pipelines"]
    pid = next(p["id"] for p in pl if pname in p["name"])
    ok = 0
    tt = []
    for ph in phrases:
        r = run(ha, pid, speech(ph, voice))
        good = bool(r["text"]) and not r["error"]
        ok += good
        if r.get("stt_s") is not None: tt.append(r["stt_s"])
        print("%s %-34s → %-36s %4.1f с | %s%s" % ("✓" if good else "✗", ph, repr(r["text"]), r.get("stt_s") or 0,
                                            {True: "[HA] ", False: "[онлайн] "}.get(r.get("local"), ""), (r["speech"] or r["error"] or "")[:90]))
    print("розпізнано %d з %d (%s)%s" % (ok, len(phrases), voice,
                                       ", розпізнавання %.1f с у середньому, найдовше %.1f с" % (sum(tt) / len(tt), max(tt)) if tt else ""))

if __name__ == "__main__":
    main()
