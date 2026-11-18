#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Т158 (16.11.2026, власник: «проверил - стоп не работает»): «Стоп» ЖИВИМ голосом поверх мовлення панелі.

Записи «Стоп» у мікрофон (esphome.ha_panel_mic_inject) додаються цифрою — без кімнати, без того, що динамік на повній
гучності заглушує людину. Тут: панель сама просить сказати «стоп» посеред фрази; тим часом — журнал по мережі («ww diag 1»:
чи встигає розпізнавач) і знімок звуку (мікрофон, опора, вихід esp_aec — esphome.ha_panel_aec_capture) для розбору:
рівні, скільки луни прибрано, і що «чує» Whisper у мікрофоні до й після віднімання луни (чи є там «стоп» узагалі).

  /usr/bin/python3 tools/stop_live_test.py [секунд знімка, типово 9]

Файли — у captures/ (raw, wav і журнал). Розбір — ~/Documents/homeassistant/.venv-whisper (numpy, faster-whisper)."""
import os, socket, subprocess, sys, threading, time, datetime

sys.path.insert(0, os.path.expanduser("~/Documents/homeassistant/tools"))
from ha_ws import rest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PANEL = "192.168.1.32"
SAT = "assist_satellite.panel_ha_assist_satellite"
MP = "media_player.panel_ha_speaker"
CNT = "sensor.panel_ha_stop_pochuto_z_zapusku"
PROMPT = ("Перевірка. Скажіть «стоп» звичайним голосом, з того місця, де ви зараз, — і повторюйте, поки я говорю. "
          "Я говоритиму далі, доки не почую: один, два, три, чотири, п'ять, шість, сім, вісім, дев'ять, десять, "
          "одинадцять, дванадцять. Якщо ви чуєте ці слова — я вас не почула.")
# 17.11 (Т158, після виправлення): --once — «стоп» один раз (чи ловить з першої спроби); якщо не замовкла — ще раз
PROMPT_ONCE = ("Перевірка. Скажіть «стоп» один раз, звичайним голосом, з того місця, де ви зазвичай. Якщо я не замовкну, "
               "скажіть ще раз. Читаю далі: один, два, три, чотири, п'ять, шість, сім, вісім, дев'ять, десять, одинадцять, "
               "дванадцять, тринадцять, чотирнадцять, п'ятнадцять. Якщо ви чуєте ці слова — я вас не почула.")
if "--once" in sys.argv:
    PROMPT = PROMPT_ONCE
    sys.argv.remove("--once")
VENV_PY = os.path.expanduser("~/Documents/homeassistant/.venv-whisper/bin/python")

ts = lambda: datetime.datetime.now().strftime("%H:%M:%S")
st = lambda e: rest("GET", "/api/states/" + e)["state"]
cmd = lambda c: rest("POST", "/api/services/esphome/ha_panel_ui_cmd", {"cmd": c})


def announce(msg, res):
    try:
        rest("POST", "/api/services/assist_satellite/announce", {"entity_id": SAT, "message": msg})
        res["ok"] = True
    except Exception as e:
        res["err"] = str(e)


def fetch(path, tries=40):
    for _ in range(tries):
        try:
            s = socket.create_connection((PANEL, 8099), timeout=5)
            with open(path, "wb") as f:
                while True:
                    b = s.recv(65536)
                    if not b:
                        break
                    f.write(b)
            s.close()
            if os.path.getsize(path) > 0:
                return True
        except OSError:
            pass
        time.sleep(1.5)
    return False


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    os.makedirs(os.path.join(ROOT, "captures"), exist_ok=True)
    stamp = datetime.datetime.now().strftime("%m%d-%H%M%S")
    base = os.path.join(ROOT, "captures", "stop-live-" + stamp)
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    from stop_level_test import start_log
    p = start_log(base + ".log", 90)
    print(ts(), "журнал:", "під'єднано" if p else "НЕ під'єднався")
    cmd("ww diag 1")
    c0 = st(CNT)
    res = {}
    threading.Thread(target=announce, args=(PROMPT, res), daemon=True).start()
    t0 = time.time()
    while time.time() - t0 < 15 and st(MP) not in ("playing", "announcing"):
        time.sleep(0.15)
    t_play = time.time()
    rest("POST", "/api/services/esphome/ha_panel_aec_capture", {"seconds": secs})
    print(ts(), "панель говорить; знімок звуку %d с; лічильник «стоп» був %s" % (secs, c0))
    quiet = None
    while time.time() - t_play < 25:
        if st(MP) not in ("playing", "announcing"):
            quiet = time.time() - t_play
            break
        time.sleep(0.25)
    c1 = st(CNT)
    print(ts(), "замовкла через %.1f с від початку" % quiet if quiet is not None else "говорила понад 25 с",
          "| «стоп» почуто: %s → %s" % (c0, c1), "| HA:", res)
    # 16.11: замовкла раніше — панель віддає неповний знімок сама (через ~1 с після кінця мовлення)
    ok = fetch(base + ".raw")
    cmd("ww diag 0")
    time.sleep(3)
    if p:
        p.terminate()
    print(ts(), "знімок:", base + ".raw" if ok else "НЕ отримано")
    if ok:
        subprocess.run([VENV_PY, os.path.join(ROOT, "tools/aec_capture_analyze.py"), base + ".raw", "--wav"])
        code = ("import sys\nfrom faster_whisper import WhisperModel\nm = WhisperModel('small', device='cpu', compute_type='int8')\n"
                "for fn in sys.argv[1:]:\n"
                "    segs, _ = m.transcribe(fn, language='uk', beam_size=5, temperature=0, condition_on_previous_text=False, vad_filter=False)\n"
                "    print(fn.rsplit('_', 1)[-1], ' | '.join('%.1f–%.1f «%s»' % (s.start, s.end, s.text.strip()) for s in segs))\n")
        tracks = [base + "_" + n + ".wav" for n in ("mic", "out")]
        subprocess.run([VENV_PY, "-c", code] + [t for t in tracks if os.path.exists(t)])
        # де в записі людина: блоки 100 мс, де віднімання луни майже нічого не прибрало (луну воно глушить на 20–30 дБ,
        # голос у кімнаті — ні) або вихід помітно гучніший за звичайний залишок (вихід − опора > −12 дБ), — і їхній рівень
        an = ("import sys, numpy as np, wave\n"
              "def rd(fn):\n    w = wave.open(fn); return np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(np.float64)\n"
              "b = sys.argv[1]; m, r, o = rd(b + '_mic.wav'), rd(b + '_ref.wav'), rd(b + '_out.wav')\n"
              "F = 1600; db = lambda x: 20*np.log10(max(np.sqrt(np.mean(x**2)), 1e-3)/32768)\n"
              "hits = []\n"
              "for i in range(len(o)//F):\n"
              "    lm, lr, lo = db(m[i*F:(i+1)*F]), db(r[i*F:(i+1)*F]), db(o[i*F:(i+1)*F])\n"
              "    if lo > -58 and (lm - lo < 10 or lo - lr > -12): hits.append((i/10, lm, lr, lo))\n"
              "print('схоже на людину (100 мс: час, мікрофон, опора, після віднімання):')\n"
              "for h in hits: print('  %4.1f с  %6.1f %6.1f %6.1f' % h)\n"
              "print('рівень людини після віднімання: %s' % ('%.1f дБ (середнє по блоках)' % np.mean([h[3] for h in hits]) if hits else 'не знайдено'))\n")
        subprocess.run([VENV_PY, "-c", an, base])
    os.system("grep -a -e 'почуто слово' -e 'замовкаю' -e 'почуто «' -e '«стоп» за 2 с' -e 'ring buffer' -e 'відлуння:' '%s.log' | "
              "grep -v 'середня до 0.00, миттєва до 0.00' | cut -c1-230 | head -30" % base)


if __name__ == "__main__":
    main()
