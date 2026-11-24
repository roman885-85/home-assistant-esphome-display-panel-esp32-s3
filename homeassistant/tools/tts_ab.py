#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Порівняння двох рушіїв голосу В САМОМУ HA: штатний Edge TTS проти надійного (tts.edge_robust) — без звуку на панелі.

  [HA_URL=…] tools/tts_ab.py [--rounds 2] [--voice uk-UA-PolinaNeural] [--save тека]

Для кожного тексту (короткий … довгий) HA просять адресу синтезу (/api/tts_get_url, cache=false) і качають звук:
час до першого байта (коли панель почула б початок), час до кінця, довжина звуку, скільки в ньому тиші (ffmpeg).
Щоб сервіс Microsoft не віддавав готове з пам'яті одному з рушіїв, кожен запит — зі своїм числом у тексті, а порядок
рушіїв чергується. Нічого не змінює; звук лише качається на комп'ютері."""
import json, os, re, subprocess, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
from voices import EDGE_ORIG, EDGE_ROBUST

ROUNDS = int(sys.argv[sys.argv.index("--rounds") + 1]) if "--rounds" in sys.argv else 2
VOICE = sys.argv[sys.argv.index("--voice") + 1] if "--voice" in sys.argv else "uk-UA-PolinaNeural"
SAVE = sys.argv[sys.argv.index("--save") + 1] if "--save" in sys.argv else None
ONLY = [int(x) for x in sys.argv[sys.argv.index("--texts") + 1].split(",")] if "--texts" in sys.argv else None   # номери текстів (0…3)
H = {"Authorization": "Bearer " + ha_ws.token(), "Content-Type": "application/json", "User-Agent": ha_ws.UA}
NUM = ["двадцять один", "двадцять два", "двадцять три", "двадцять чотири", "двадцять пʼять", "двадцять шість", "двадцять сім", "двадцять вісім",
       "тридцять один", "тридцять два", "тридцять три", "тридцять чотири", "тридцять пʼять", "тридцять шість", "тридцять сім", "тридцять вісім",
       "сорок один", "сорок два", "сорок три", "сорок чотири", "сорок пʼять", "сорок шість", "сорок сім", "сорок вісім"]
TEXTS = [
    "Екран годинника вимкнено, зараз %s.",
    "Заряд батареї девʼяносто чотири відсотки, світла немає, до відключення приблизно два дні і %s хвилин.",
    "Сьогодні пʼятниця, тринадцяте листопада. Надворі пʼять градусів, дощ, вологість девʼяносто три відсотки, вітер чотири метри за секунду. "
    "Завтра вдень до восьми градусів, уночі шість, а запас — %s годин.",
    "Сьогодні пʼятниця, тринадцяте листопада. Надворі пʼять градусів, дощ, вологість девʼяносто три відсотки, вітер чотири метри за секунду. "
    "Завтра вдень до восьми градусів, уночі шість, опади одна ціла сім десятих міліметра. Тривоги немає, світло є. Заряд батареї девʼяносто "
    "чотири відсотки, до відключення приблизно два дні. Пральна машина вимкнена, плита вимкнена, інтернет є, телевізор вимкнений, таймер не йде, "
    "нагадувань немає, а до кінця доби лишилось %s хвилин.",
]


def one(engine, text):
    body = {"engine_id": engine, "message": text, "language": "uk-UA", "options": {"voice": VOICE}, "cache": False}
    t0 = time.time()
    r = json.loads(urllib.request.urlopen(urllib.request.Request(ha_ws.HA_URL + "/api/tts_get_url", data=json.dumps(body).encode(), method="POST", headers=H), timeout=60).read())
    url = ha_ws.HA_URL + r["path"]
    resp = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ha_ws.UA}), timeout=120)
    first = None; data = bytearray(); stamps = []
    while True:
        chunk = resp.read(2048)
        if not chunk:
            break
        if first is None:
            first = time.time() - t0
        data += chunk; stamps.append((time.time() - t0, len(data)))
    return first, time.time() - t0, bytes(data)


def audio_info(data, tag):
    fn = os.path.join(SAVE or "/tmp", "tts_ab_%s.mp3" % tag)
    if not SAVE:
        fn = os.path.join(os.environ.get("TMPDIR", "/tmp"), "tts_ab_%s.mp3" % tag)
    open(fn, "wb").write(data)
    out = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", fn, "-af", "silencedetect=noise=-38dB:d=0.35", "-f", "null", "-"], capture_output=True, text=True).stderr
    dur = re.search(r"Duration: (\d+):(\d+):([\d.]+)", out)
    dur = int(dur.group(1)) * 3600 + int(dur.group(2)) * 60 + float(dur.group(3)) if dur else 0.0
    sil = [float(x) for x in re.findall(r"silence_duration: ([\d.]+)", out)]
    errs = len(re.findall(r"Error|Header missing|invalid", out))
    if not SAVE:
        os.remove(fn)
    return dur, sum(sil), len(sil), errs


def main():
    if SAVE:
        os.makedirs(SAVE, exist_ok=True)
    k = 0
    rows = {}
    print("голос %s; кіл %d; на кожен текст — по черзі штатний і надійний, щоразу зі своїм числом у тексті" % (VOICE, ROUNDS))
    for ti, tpl in enumerate(TEXTS):
        if ONLY is not None and ti not in ONLY:
            continue
        for rnd in range(ROUNDS):
            order = [("штатний", EDGE_ORIG), ("надійний", EDGE_ROBUST)]
            if rnd % 2:
                order.reverse()
            for name, eng in order:
                text = tpl % NUM[k % len(NUM)]; k += 1
                try:
                    first, total, data = one(eng, text)
                    dur, sil, nsil, errs = audio_info(data, "%d_%d_%s" % (ti, rnd, "stock" if eng == EDGE_ORIG else "robust"))
                    rows.setdefault((ti, name), []).append((first, total, dur, sil, nsil, errs, len(text)))
                    print("  %-9s %3d зн.: перший звук %5.2f с, усе %5.2f с | звук %5.1f с, тиші %4.1f с у %2d паузах%s" % (
                        name, len(text), first, total, dur, sil, nsil, "" if not errs else " | ПОМИЛОК РОЗБОРУ %d" % errs), flush=True)
                except Exception as err:  # noqa: BLE001
                    print("  %-9s %3d зн.: ПОМИЛКА %s" % (name, len(text), str(err)[:120]), flush=True)
                time.sleep(1.0)
    print("\nпідсумок (середнє по колах):")
    print("знаків | перший звук, с: штатний → надійний | усе, с | тиші у звуці, с | пауз")
    for ti in range(len(TEXTS)):
        a, b = rows.get((ti, "штатний"), []), rows.get((ti, "надійний"), [])
        if not a or not b:
            continue
        av = lambda rs, i: sum(r[i] for r in rs) / len(rs)
        print("%6d | %5.2f → %5.2f | %5.2f → %5.2f | %4.1f → %4.1f | %4.1f → %4.1f" % (av(a, 6), av(a, 0), av(b, 0), av(a, 1), av(b, 1), av(a, 3), av(b, 3), av(a, 4), av(b, 4)))
        md = lambda rs: sorted(r[0] for r in rs)[len(rs) // 2]
        print("         перший звук: штатний %s (медіана %.2f) | надійний %s (медіана %.2f)" % (
            " ".join("%.2f" % r[0] for r in a), md(a), " ".join("%.2f" % r[0] for r in b), md(b)))


main()
