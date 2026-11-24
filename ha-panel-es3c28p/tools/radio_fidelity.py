#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Чи панель грає станцію без спотворень (14.11, власник: «часть станций работает как в зажеванной касете»).

  ~/Documents/homeassistant/.venv-whisper/bin/python tools/radio_fidelity.py знімок.raw еталон.wav

знімок.raw — з панелі (дія esphome.ha_panel_aec_capture під час радіо, потім `nc панель 8099 > файл`): трійки int16 по 16 кГц —
мікрофон, ОПОРА (те, що справді пішло на ЦАП), вихід esp_aec. еталон.wav — та сама станція, записана в цей самий час на комп'ютері
(ffmpeg -i адреса -ac 1 -ar 16000 еталон.wav): живий ефір один, тож звук збігається з точністю до зсуву на кілька секунд.

Опора ріжеться на вікна по 0,25 с; для кожного шукається місце в еталоні (взаємна кореляція). У справної панелі зсув сталий
(або повільно пливе на кілька мс за хвилину — різні годинники), схожість висока. «Зажована касета» — це стрибки зсуву (пропали
чи повторились шматки звуку), його коливання (плаває швидкість) або вікна без схожості (у звуці не те, що в ефірі)."""
import sys, wave
import numpy as np

FS = 16000
WIN = FS // 4


def load_wav(path):
    w = wave.open(path, "rb")
    assert w.getframerate() == FS and w.getnchannels() == 1 and w.getsampwidth() == 2, "еталон має бути 16 кГц моно 16 біт"
    x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64)
    w.close()
    return x


def main():
    d = np.fromfile(sys.argv[1], dtype="<i2")
    d = d[:len(d) // 3 * 3].reshape(-1, 3).astype(np.float64)
    ref = d[:, 1]
    gold = load_wav(sys.argv[2])
    ref = ref - np.mean(ref)
    gold = gold - np.mean(gold)
    print("знімок: %.1f с опори (рівень %.1f дБ); еталон: %.1f с" % (len(ref) / FS, 20 * np.log10(max(np.sqrt(np.mean(ref ** 2)), 1e-9) / 32768), len(gold) / FS))
    # грубий зсув: перші 4 с опори по всьому еталону
    n0 = min(len(ref), 4 * FS)
    seg = ref[:n0]
    N = 1
    while N < len(gold) + n0:
        N *= 2
    xc = np.fft.irfft(np.fft.rfft(gold, N) * np.conj(np.fft.rfft(seg, N)), N)[:len(gold) - n0]
    base = int(np.argmax(np.abs(xc)))
    peak = abs(xc[base]) / (np.sqrt(np.sum(seg ** 2) * np.sum(gold[base:base + n0] ** 2)) + 1e-9)
    print("грубий зсув: опора почалась на %.2f с еталона (схожість %.2f)" % (base / FS, peak))
    if peak < 0.2:
        print("ПОМИЛКА: опора не схожа на еталон — це інший звук (інша станція, не той час) або суцільне спотворення")
    # по вікнах: зсув відносно очікуваного (±60 мс)
    lags, sims = [], []
    R = FS * 60 // 1000
    for k in range(0, (len(ref) - WIN) // WIN):
        a = ref[k * WIN:(k + 1) * WIN]
        pos = base + k * WIN + (int(round(lags[-1])) if lags else 0)
        if pos - R < 0 or pos + WIN + R > len(gold):
            break
        if np.sqrt(np.mean(a ** 2)) < 30:   # тиша в ефірі — нема з чим звіряти
            lags.append(lags[-1] if lags else 0.0); sims.append(np.nan); continue
        best, bl = -1.0, 0
        ea = np.sqrt(np.sum(a ** 2))
        for lag in range(-R, R + 1):
            b = gold[pos + lag:pos + lag + WIN]
            c = float(np.dot(a, b)) / (ea * np.sqrt(np.sum(b ** 2)) + 1e-9)
            if c > best:
                best, bl = c, lag
        lags.append((int(round(lags[-1])) if lags else 0) + bl)
        sims.append(best)
    lags = np.array(lags, dtype=float)
    sims = np.array(sims, dtype=float)
    ok = ~np.isnan(sims)
    if ok.sum() < 8:
        print("замало вікон зі звуком"); return
    t = np.arange(len(lags)) * WIN / FS
    # плин годинників: пряма по зсувах; відхилення від неї — стрибки й коливання
    k, b = np.polyfit(t[ok], lags[ok], 1)
    res = lags - (k * t + b)
    jumps = np.abs(np.diff(lags))
    print("вікон: %d (зі звуком %d) по %.2f с" % (len(lags), int(ok.sum()), WIN / FS))
    print("схожість з ефіром: середня %.2f, найгірша %.2f; вікон зі схожістю нижче 0,5 — %d" % (
        float(np.nanmean(sims)), float(np.nanmin(sims)), int(np.sum(sims[ok] < 0.5))))
    print("плин: %.1f мс за хвилину (різні годинники панелі й комп'ютера — норма до кількох мс)" % (k * 60 * 1000 / FS))
    print("відхилення зсуву від прямої: сер. %.2f мс, найбільше %.2f мс; стрибків між сусідніми вікнами понад 2 мс — %d (найбільший %.1f мс)" % (
        float(np.mean(np.abs(res[ok]))) * 1000 / FS, float(np.max(np.abs(res[ok]))) * 1000 / FS, int(np.sum(jumps > 2 * FS / 1000)),
        float(np.max(jumps)) * 1000 / FS if len(jumps) else 0.0))
    bad = [(round(float(t[i]), 2), round(float(lags[i] - lags[i - 1]) * 1000 / FS, 1)) for i in range(1, len(lags)) if abs(lags[i] - lags[i - 1]) > 2 * FS / 1000]
    if bad:
        print("стрибки (час у знімку, с → на скільки мс): %s" % bad[:24])
    verdict = "ЧИСТО" if (np.nanmean(sims) > 0.8 and np.sum(sims[ok] < 0.5) == 0 and not bad) else "Є СПОТВОРЕННЯ"
    print("висновок:", verdict)


if __name__ == "__main__":
    main()
