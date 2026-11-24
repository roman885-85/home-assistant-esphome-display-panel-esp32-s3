# -*- coding: utf-8 -*-
"""Як синтезатор HA насправді вимовляє текст: синтез (Edge через HA, без кешу) → розпізнавання Whisper small на комп'ютері.
Власник 08.11 19:10: «Тривога тривала вісімнадцята година десять хвилин, а треба — вісімнадцять годин десять хвилин» —
текст був правильний, читав синтезатор. Тому перевіряти не текст, а звук.
  .venv-whisper/bin/python tools/say_check.py [--voice uk-UA-PolinaNeural] "текст" ["текст" …]
  .venv-whisper/bin/python tools/say_check.py --file тексти.txt     (рядок — текст)
Звук кладеться у voice_rec/say_check/ (mp3), розпізнане друкується поруч із текстом."""
import hashlib, json, os, subprocess, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA_URL, token, UA

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "voice_rec", "say_check")


def synth(text, voice):
    os.makedirs(OUT, exist_ok=True)
    fn = os.path.join(OUT, hashlib.sha1((voice + "|" + text).encode()).hexdigest()[:16] + ".mp3")
    if not os.path.exists(fn):
        body = {"engine_id": "tts.edge_tts_service_edge_tts", "message": text, "language": "uk-UA", "options": {"voice": voice}, "cache": False}
        req = urllib.request.Request(HA_URL + "/api/tts_get_url", data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
        url = json.loads(urllib.request.urlopen(req, timeout=90).read())["url"]
        data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=120).read()
        open(fn, "wb").write(data)
    return fn


_model = None


_sup = None


def heard(fn, text=None):
    """Що почуто — числа СЛОВАМИ (08.11 23:10: токени з цифрами заборонено). Інакше Whisper пише «8 листопада», «від 20» —
    і не видно, що синтез сказав «восьмого» замість «восьме» чи «від двадцять» замість «від двадцяти»."""
    global _model, _sup
    if _model is None:
        import re as _re
        from faster_whisper import WhisperModel
        _model = WhisperModel("small", device="cpu", compute_type="int8")
        tok = _model.hf_tokenizer
        _sup = [-1] + [i for i in range(tok.get_vocab_size()) if _re.search(r"[0-9]", tok.decode([i]) or "")]
    segs, _ = _model.transcribe(fn, language="uk", beam_size=5, temperature=0, condition_on_previous_text=False, suppress_tokens=_sup,
                                  no_repeat_ngram_size=4)   # без цифр Whisper інколи зациклюється на паузі
    out = " ".join(s.text.strip() for s in segs)
    # без цифр Whisper інколи «здається» на числі («напруга в мережі 194 вольти» → «напрухав мережі»): тоді ще раз звичайно
    if text and len(out.split()) < 0.6 * len(text.split()):
        segs, _ = _model.transcribe(fn, language="uk", beam_size=5, temperature=0, condition_on_previous_text=False)
        out += "  [звичайно: " + " ".join(s.text.strip() for s in segs) + "]"
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    voice = "uk-UA-PolinaNeural"
    if args[:1] == ["--voice"]:
        voice, args = args[1], args[2:]
    if args[:1] == ["--file"]:
        args = [l.strip() for l in open(args[1], encoding="utf-8") if l.strip()]
    for t in args:
        fn = synth(t, voice)
        print("ТЕКСТ: " + t + "\nЧУТИ:  " + heard(fn, t) + "\n")
