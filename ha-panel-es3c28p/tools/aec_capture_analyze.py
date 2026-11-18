#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Розбір знімка луни з панелі (дія esphome.ha_panel_aec_capture, потім `nc панель 8099 > файл`): трійки int16 по 16 кГц —
мікрофон, опора (те, що грає ЦАП), вихід esp_aec.

  ~/Documents/homeassistant/.venv-whisper/bin/python tools/aec_capture_analyze.py файл.raw [--wav]

Друкує рівні, затримку опора→мікрофон, скільки луни прибрало esp_aec і скільки МОЖНА прибрати лінійним фільтром (найкращий
за найменшими квадратами на цьому ж записі, 64 і 128 мс) — тобто чи луна взагалі «лінійна». --wav — зберегти три доріжки."""
import sys, wave
import numpy as np

FS = 16000


def db(x):
    r = np.sqrt(np.mean(x.astype(np.float64) ** 2))
    return 20 * np.log10(max(r, 1e-9) / 32768.0)


def best_fir(ref, mic, taps, lead=32):
    """Найкращий лінійний фільтр (найменші квадрати через нормальні рівняння на кореляціях). lead — дозволене випередження."""
    n = len(ref)
    r = np.concatenate([np.zeros(lead), ref])[:n]           # опора, затримана на lead: фільтр може «дивитись уперед»
    R = np.correlate(r, r, "full")[n - 1:n - 1 + taps]
    A = np.empty((taps, taps))
    for i in range(taps):
        A[i, i:] = R[:taps - i]
        A[i:, i] = R[:taps - i]
    p = np.correlate(mic, r, "full")[n - 1:n - 1 + taps]
    A += np.eye(taps) * R[0] * 1e-6
    h = np.linalg.solve(A, p)
    est = np.convolve(r, h)[:n]
    return mic - est, h


def main():
    path = sys.argv[1]
    d = np.fromfile(path, dtype="<i2")
    d = d[:len(d) // 3 * 3].reshape(-1, 3).astype(np.float64)
    mic, ref, out = d[:, 0], d[:, 1], d[:, 2]
    n = len(mic)
    print("%s: %.1f с" % (path.split("/")[-1], n / FS))
    print("рівні: мікрофон %.1f дБ, опора %.1f дБ, після esp_aec %.1f дБ → esp_aec прибрав %.1f дБ" % (db(mic), db(ref), db(out), db(mic) - db(out)))
    print("піки: мікрофон %d, опора %d (на межі шкали: мікрофон %d, опора %d відліків)" % (
        np.max(np.abs(mic)), np.max(np.abs(ref)), int(np.sum(np.abs(mic) >= 32000)), int(np.sum(np.abs(ref) >= 32000))))
    # затримка: пік взаємної кореляції в межах ±40 мс
    k = min(n, FS * 8)
    a, b = mic[:k] - np.mean(mic[:k]), ref[:k] - np.mean(ref[:k])
    F = np.fft.rfft(a, 2 * k) * np.conj(np.fft.rfft(b, 2 * k))
    xc = np.fft.irfft(F)
    lags = np.concatenate([np.arange(0, 640), np.arange(-640, 0)])
    vals = np.concatenate([xc[:640], xc[-640:]])
    i = int(np.argmax(np.abs(vals)))
    norm = np.sqrt(np.sum(a * a) * np.sum(b * b))
    print("затримка опора→мікрофон: %d відліків (%.1f мс), кореляція в піку %.3f" % (lags[i], lags[i] * 1000.0 / FS, abs(vals[i]) / norm))
    # найкращий лінійний фільтр на першій половині й перевірка на другій (чесно: не на тих самих даних)
    half = n // 2
    for taps in (1024, 2048):
        res, h = best_fir(ref[:half], mic[:half], taps)
        r2 = mic[half:] - np.convolve(np.concatenate([np.zeros(32), ref[half:]])[:n - half], h)[:n - half]
        print("найкращий лінійний фільтр %4d відводів (%3d мс): на навчальній половині прибирає %.1f дБ, на другій половині %.1f дБ" % (
            taps, taps * 1000 // FS, db(mic[:half]) - db(res), db(mic[half:]) - db(r2)))
    # по смугах: мікрофон, опора, залишок esp_aec, залишок найкращого фільтра (2048, друга половина)
    res, h = best_fir(ref[:half], mic[:half], 2048)
    r2 = mic[half:] - np.convolve(np.concatenate([np.zeros(32), ref[half:]])[:n - half], h)[:n - half]
    bands = [(60, 250), (250, 500), (500, 1000), (1000, 2000), (2000, 4000), (4000, 7000)]

    def band_db(x, lo, hi):
        X = np.fft.rfft(x * np.hanning(len(x)))
        f = np.fft.rfftfreq(len(x), 1.0 / FS)
        m = (f >= lo) & (f < hi)
        return 10 * np.log10(max(np.sum(np.abs(X[m]) ** 2), 1e-9) / len(x) ** 2) - 90.3 + 10 * np.log10(2) + 6.0

    print("смуга, Гц      мікрофон  опора   після esp_aec (прибрав)   найкращий лінійний (прибрав)")
    for lo, hi in bands:
        m, r, o, bres = band_db(mic[half:], lo, hi), band_db(ref[half:], lo, hi), band_db(out[half:], lo, hi), band_db(r2, lo, hi)
        print("%5d–%-5d   %7.1f  %6.1f   %7.1f (%5.1f)           %7.1f (%5.1f)" % (lo, hi, m, r, o, m - o, bres, m - bres))
    if "--wav" in sys.argv:
        for name, x in (("mic", mic), ("ref", ref), ("out", out)):
            w = wave.open(path.rsplit(".", 1)[0] + "_" + name + ".wav", "wb")
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(FS)
            w.writeframes(x.astype("<i2").tobytes()); w.close()


if __name__ == "__main__":
    main()
