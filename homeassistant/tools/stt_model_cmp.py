# -*- coding: utf-8 -*-
"""Т104: whisper-large-v3-turbo проти whisper-large-v3 на записах: текст + вердикт робочих фільтрів stt.py («мова» / «тиша»).
  model_cmp.py ШЛЯХ_У_HA [ШЛЯХ…]"""
import os, sys, time, json, asyncio, importlib.util, logging
logging.disable(logging.CRITICAL)
T_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "stt_stream_test.py")
spec = importlib.util.spec_from_file_location("t", T_PATH); T = importlib.util.module_from_spec(spec); spec.loader.exec_module(T)
S = T.S
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
def verdict(res):
    """Те саме рішення, що в GroqSTT._groq (без повтору з мовою конвеєра)."""
    text = (res.get("text") or "").strip()
    segs = res.get("segments") or []   # [тиша, впевненість, стиснення, текст]
    lang = str(res.get("language") or "").lower()
    if not text: return "тиша (порожньо)"
    if segs and lang not in ("ukrainian", "russian", "uk", "ru") and all(s[1] < -1.0 for s in segs): return "тиша (чужа мова, невпевнено)"
    if segs and all(s[0] > 0.6 and (s[1] < -1.0 or s[2] > 2.4) for s in segs): return "тиша (оцінки моделі)"
    if S._hallucination(text) or S._repetitive(text): return "тиша (шум/примара)"
    return "МОВА"
ha = ha_ws.HA(); ha.ws.sock.settimeout(60)
MODELS = (("turbo", {}), ("large-v3", {"model": "whisper-large-v3"}))
for path in sys.argv[1:]:
    name = os.path.basename(path) if "/dbg/" in path else path.split("/")[-2]
    for mname, extra in MODELS:
        r = ha.call({"type": "execute_script", "sequence": [
            {"action": "online_assistant.stt_probe", "data": dict({"path": path}, **extra), "response_variable": "r"},
            {"stop": "ok", "response_variable": "r"}]})
        res = (r.get("result") or {}).get("response") or {}
        if res.get("error"):
            print("%-26s %-9s ПОМИЛКА %s" % (name[:26], mname, res["error"]), flush=True)
        else:
            print("%-26s %-9s %-28s «%s» [%s; тиша/впевн./стисн. %s; %s мс]" % (name[:26], mname, verdict(res), (res.get("text") or "")[:70], res.get("language"),
                  [tuple(s[:3]) for s in res.get("segments", [])][:3], res.get("ms")), flush=True)
        time.sleep(2.5)
