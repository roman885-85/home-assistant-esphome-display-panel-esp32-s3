#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Записи для перевірки віднімання луни без людини (10.11): короткі фрази голосами Edge через HA (tts_get_url),
16 кГц моно 16 біт, тишу по краях обрізано → esphome/test_clips.h (масиви + RMS мовлення).
Панель підмішує їх у мікрофон (дія API mic_inject) — як людину в кімнаті, поки сама говорить.
  tools/mk_test_clips.py          (токен HA — ~/.ha-token; лише системний /usr/bin/python3 бачить локальну мережу)"""
import json, math, os, struct, subprocess, sys, tempfile, urllib.request

HA_URL = os.environ.get("HA_URL", "http://homeassistant.local:8123")
UA = "panel-test-clips"
OUT = os.path.expanduser("~/Documents/ha-panel-es3c28p/esphome/test_clips.h")
CLIPS = [  # (ім'я, текст, мова, голос)
    ("stop_uk", "Стоп.", "uk-UA", "uk-UA-OstapNeural"),
    ("stop_ru", "Стоп!", "ru-RU", "ru-RU-DmitryNeural"),
    ("okay_nabu", "Okay Nabu.", "en-US", "en-US-GuyNeural"),
    # 10.11 (Т88): фрази тиші без слова-пробудження під час оголошення (перехоплення)
    ("tishina_ru", "Тишина!", "ru-RU", "ru-RU-DmitryNeural"),
    ("zamolchi_ru", "Замолчи!", "ru-RU", "ru-RU-DmitryNeural"),
    ("zamolkni_ru", "Замолкни!", "ru-RU", "ru-RU-SvetlanaNeural"),
    ("tysha_uk", "Тиша!", "uk-UA", "uk-UA-OstapNeural"),
    ("zamovkny_uk", "Замовкни!", "uk-UA", "uk-UA-PolinaNeural"),
    ("news_q_uk", "Які новини сьогодні?", "uk-UA", "uk-UA-OstapNeural"),   # довга відповідь помічника — тиша під час неї
    # 13.11 (Т105, радіо): слово-пробудження власника поверх музики й команди радіо (9…12)
    ("alexa_m", "Alexa.", "en-US", "en-US-GuyNeural"),
    ("alexa_f", "Alexa!", "en-US", "en-US-JennyNeural"),
    ("radio_off_uk", "Вимкни радіо.", "uk-UA", "uk-UA-OstapNeural"),
    ("radio_next_ru", "Следующая станция.", "ru-RU", "ru-RU-DmitryNeural"),
]


def token():
    with open(os.path.expanduser("~/.ha-token")) as f:
        return f.read().strip()


def fetch(text, lang, voice):
    body = {"engine_id": "tts.edge_tts_service_edge_tts", "message": text, "language": lang, "options": {"voice": voice},
            "cache": False}
    req = urllib.request.Request(HA_URL + "/api/tts_get_url", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json",
                                          "User-Agent": UA})
    r = json.loads(urllib.request.urlopen(req, timeout=90).read())
    url = HA_URL + r["path"] if r.get("path") else r["url"]   # поза домом «url» — внутрішня адреса HA, недосяжна
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=120).read()


def pcm16k(mp3):
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
        f.write(mp3)
        src = f.name
    try:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                             check=True, capture_output=True).stdout
    finally:
        os.unlink(src)
    x = list(struct.unpack("<%dh" % (len(raw) // 2), raw))
    # обрізати тишу: перший/останній відлік понад −40 дБ, з запасом 40 мс
    thr = 32768 * 10 ** (-40 / 20)
    idx = [i for i, v in enumerate(x) if abs(v) > thr]
    a, b = max(0, idx[0] - 640), min(len(x), idx[-1] + 640)
    x = x[a:b]
    # RMS мовлення: лише вікна по 20 мс, де є звук (вище −40 дБ)
    e, n = 0.0, 0
    for k in range(0, len(x) - 320, 320):
        w = x[k:k + 320]
        r = math.sqrt(sum(v * v for v in w) / 320)
        if r > thr / 4:
            e += r * r
            n += 1
    rms_db = 20 * math.log10(math.sqrt(e / max(n, 1)) / 32768)
    return x, rms_db


def main():
    lines = ["#pragma once", "// Згенеровано tools/mk_test_clips.py — записи для перевірки віднімання луни (дія API mic_inject).",
             "// 16 кГц моно 16 біт; rms_db — рівень мовлення (дБ повної шкали) для підсилення до потрібного рівня.",
             "#include <cstdint>", "namespace test_clips {"]
    table = []
    # 13.11: наявні записи не чіпати (ними зроблено попередні заміри) — дописати лише нові
    import re
    have = {}
    if os.path.exists(OUT) and "--all" not in sys.argv:
        old = open(OUT, encoding="utf-8").read().split("\n")
        cut = next((i for i, l in enumerate(old) if l.startswith("struct Clip")), None)
        if cut is not None:
            for l in old[cut:]:
                m = re.match(r'\s*\{(\w+), (\d+), (-?[\d.]+)f, "(.*)"\},$', l)
                if m:
                    have[m.group(1)] = (m.group(4), int(m.group(2)), float(m.group(3)))
            lines = old[:cut]
    for name, text, lang, voice in CLIPS:
        if name in have:
            table.append((name,) + have[name])
            continue
        x, rms_db = pcm16k(fetch(text, lang, voice))
        print("%-10s %-12s %5.2f с, мовлення %.1f дБ" % (name, text, len(x) / 16000, rms_db))
        lines.append("static const int16_t %s[%d] = {" % (name, len(x)))
        for k in range(0, len(x), 16):
            lines.append("  " + ", ".join(str(v) for v in x[k:k + 16]) + ",")
        lines.append("};")
        table.append((name, text, len(x), rms_db))
    lines.append("struct Clip { const int16_t *pcm; uint32_t n; float rms_db; const char *text; };")
    lines.append("static const Clip CLIPS[] = {")
    for name, text, n, rms_db in table:
        lines.append('  {%s, %d, %.2ff, "%s"},' % (name, n, rms_db, text))
    lines.append("};")
    lines.append("static constexpr int COUNT = %d;" % len(table))
    lines.append("}  // namespace test_clips")
    open(OUT, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("→", OUT)


if __name__ == "__main__":
    main()
