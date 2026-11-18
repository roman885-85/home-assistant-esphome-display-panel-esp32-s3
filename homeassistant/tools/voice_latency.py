#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Затримки голосу по етапах (08.11 23:40, власник: «без тормозов и затыков»): справжні записи з панелі (voice_rec/*.wav)
ідуть у конвеєр Assist у темпі мови (як говорить людина), до кінця — синтезу відповіді. Для кожного етапу — час:
  кінець звуку → «кінець фрази» (VAD HA) → розпізнано (STT) → відповідь готова (intent) → посилання на звук (TTS) →
  перший байт звуку → увесь звук. Лише питання (дій не виконує), звук ніде не грає.
  voice_latency.py [--pipeline Поліна] [файл.wav …]"""
import json, os, sys, time, urllib.request, wave
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA, HA_URL, token, UA

ROOT = os.path.expanduser("~/Documents/homeassistant/voice_rec")
# питання з ваших записів 06–07.11 (жодних дій: світло, таймер, екран — не чіпаємо)
QUESTIONS = ["41376241149459", "42462209382162", "4799906912247", "42836415337068", "46948113863039", "42499443454848"]


def run(ha, pid, pcm):
    mid = ha.next_id; ha.next_id += 1
    ha.ws.send({"id": mid, "type": "assist_pipeline/run", "start_stage": "stt", "end_stage": "tts",
                "input": {"sample_rate": 16000}, "pipeline": pid})
    T = {}
    out = {}
    while True:
        m = ha.ws.recv()
        if m.get("id") != mid:
            continue
        if m.get("type") == "result" and not m.get("success"):
            out["error"] = m.get("error"); return T, out
        if m.get("type") != "event":
            continue
        ev = m["event"]; t = ev.get("type"); d = ev.get("data") or {}
        T[t] = time.time()
        if t == "run-start":
            hid = d["runner_data"]["stt_binary_handler_id"]
            t0 = time.time()
            for i in range(0, len(pcm), 2048):          # у темпі мови: 2048 Б = 64 мс
                ha.ws.send(bytes([hid]) + pcm[i:i + 2048], opcode=2)
                lag = t0 + (i + 2048) / 32000.0 - time.time()
                if lag > 0:
                    time.sleep(lag)
                # HA сам вирішив, що фраза скінчилась, — далі звук не потрібен
                ha.ws.sock.settimeout(0.001)
                try:
                    while True:
                        m2 = ha.ws.recv()
                        if m2.get("id") == mid and m2.get("type") == "event":
                            T[m2["event"]["type"]] = time.time()
                            if m2["event"]["type"] == "stt-end":
                                out["text"] = ((m2["event"].get("data") or {}).get("stt_output") or {}).get("text")
                except Exception:
                    pass
                finally:
                    ha.ws.sock.settimeout(60)
                if "stt-vad-end" in T or "stt-end" in T:
                    break
            T["audio-sent"] = time.time()
            ha.ws.send(bytes([hid]), opcode=2)
        elif t == "stt-end":
            out["text"] = (d.get("stt_output") or {}).get("text")
        elif t == "intent-end":
            r = ((d.get("intent_output") or {}).get("response") or {})
            out["speech"] = ((r.get("speech") or {}).get("plain") or {}).get("speech")
        elif t == "tts-end":
            out["url"] = (d.get("tts_output") or {}).get("url")
        elif t == "error":
            out["error"] = d.get("code"), d.get("message")
        elif t == "run-end":
            return T, out


def fetch(url):
    if url.startswith("/"):
        url = HA_URL + url
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token(), "User-Agent": UA})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=90) as r:
        first = r.read(1)
        t1 = time.time()
        rest = r.read()
    return t1 - t0, time.time() - t0, len(first) + len(rest)


def main():
    a = sys.argv[1:]
    pname = "Поліна"
    if a[:1] == ["--pipeline"]:
        pname, a = a[1], a[2:]
    files = a or QUESTIONS
    ha = HA()
    pl = ha.call({"type": "assist_pipeline/pipeline/list"})["result"]["pipelines"]
    pid = next(p["id"] for p in pl if p["name"].startswith(pname))
    print("конвеєр:", next(p["name"] for p in pl if p["id"] == pid))
    rows = []
    for f in files:
        w = wave.open(os.path.join(ROOT, f + ".wav")); pcm = w.readframes(w.getnframes()); dur = w.getnframes() / 16000.0; w.close()
        pcm += b"\0" * 32000 * 2                       # 2 с тиші після фрази
        T, o = run(ha, pid, pcm)
        if "error" in o and not o.get("speech"):
            print("%s: помилка %s" % (f, o["error"])); continue
        fb, full, n = fetch(o["url"]) if o.get("url") else (0, 0, 0)
        vad = T.get("stt-vad-end", T.get("audio-sent")) - T["run-start"]
        stt = T["stt-end"] - T.get("stt-vad-end", T["stt-end"])
        intent = T["intent-end"] - T["intent-start"]
        tts = T["tts-end"] - T["tts-start"]
        total = (T["tts-end"] - T.get("stt-vad-end", T["stt-end"])) + fb
        rows.append((stt, intent, tts, fb, total))
        print("%s (звук %.1f с, кінець фрази на %.1f с): розпізнано %.2f с, відповідь %.2f с, TTS-посилання %.2f с, перший звук %.2f с "
              "(увесь %.2f с, %d КБ) → від кінця фрази до звуку %.2f с\n   «%s» → %s" %
              (f, dur, vad, stt, intent, tts, fb, full, n // 1024, total, o.get("text"), (o.get("speech") or "")[:110]))
    if rows:
        k = len(rows)
        print("СЕРЕДНЄ: розпізнано %.2f с, відповідь %.2f с, TTS-посилання %.2f с, перший звук %.2f с, від кінця фрази до звуку %.2f с" %
              tuple(sum(r[i] for r in rows) / k for i in range(5)))


if __name__ == "__main__":
    main()
