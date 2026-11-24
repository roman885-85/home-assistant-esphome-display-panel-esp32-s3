# -*- coding: utf-8 -*-
"""Перевірка радіостанції: чи відповідає, який у неї звук і чи зіграє його панель сама (14.11, каталог станцій).

Чистий Python без Home Assistant — тим самим кодом користується tools/mk_radio.py на комп'ютері.

probe(url) → {"ok", "codec", "rate", "channels", "kbps", "via", "note", "status", "ctype", "first_ms", "bytes", "icy_name",
              "final" (справжня адреса потоку, якщо дали плейлист .pls/.m3u або була переадресація)}
  via: «direct» — панель грає сама (MP3); «ha» — через перекодування Home Assistant (AAC, HLS, OGG, FLAC…).
Плейлисти (.pls, простий .m3u зі списком адрес) розгортаються: береться перша адреса з нього й перевіряється вона —
ffmpeg у HA таких плейлистів не читає, а панель і поготів."""

from __future__ import annotations

import re
import ssl
import time
import urllib.request

UA = "Mozilla/5.0 (radio-check)"
MPEG_RATE = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}
MPEG_KBPS = {(3, 1): [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0],      # MPEG-1 Layer III
             (2, 1): [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0],          # MPEG-2 Layer III
             (0, 1): [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0]}


def mp3_frame(data: bytes):
    """Перший справжній кадр MPEG Layer III (два поспіль з однаковими параметрами) → (частота, канали, кбіт/с) або None."""
    i = 0
    if data[:3] == b"ID3" and len(data) > 10:
        i = 10 + ((data[6] & 0x7F) << 21 | (data[7] & 0x7F) << 14 | (data[8] & 0x7F) << 7 | (data[9] & 0x7F))
    n = len(data)
    while i + 4 <= n:
        if data[i] == 0xFF and (data[i + 1] & 0xE0) == 0xE0:
            ver, layer = (data[i + 1] >> 3) & 3, (data[i + 1] >> 1) & 3
            bi, ri, pad = (data[i + 2] >> 4) & 15, (data[i + 2] >> 2) & 3, (data[i + 2] >> 1) & 1
            if ver != 1 and layer == 1 and bi not in (0, 15) and ri != 3:
                rate, kbps = MPEG_RATE[ver][ri], MPEG_KBPS[(ver, 1)][bi]
                size = (144 if ver == 3 else 72) * kbps * 1000 // rate + pad
                j = i + size
                if size > 24 and j + 2 <= n and data[j] == 0xFF and (data[j + 1] & 0xE0) == 0xE0 and \
                        ((data[j + 1] >> 3) & 3) == ver and ((data[j + 1] >> 1) & 3) == layer:
                    return rate, 1 if (data[i + 3] >> 6) == 3 else 2, kbps
        i += 1
    return None


def adts(data: bytes):
    """Перший кадр AAC (ADTS), за яким іде ще один → (частота, канали) або None."""
    for i in range(0, max(0, len(data) - 7)):
        if data[i] == 0xFF and (data[i + 1] & 0xF6) == 0xF0:
            ri = (data[i + 2] >> 2) & 15
            rates = [96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350]
            if ri < len(rates):
                size = ((data[i + 3] & 3) << 11) | (data[i + 4] << 3) | (data[i + 5] >> 5)
                j = i + size
                if size > 7 and j + 2 <= len(data) and data[j] == 0xFF and (data[j + 1] & 0xF6) == 0xF0:
                    return rates[ri], ((data[i + 2] & 1) << 2) | (data[i + 3] >> 6)
    return None


def playlist_urls(data: bytes) -> list[str]:
    """Адреси з плейлиста .pls («File1=http…») чи простого .m3u (рядок — адреса). HLS (#EXT-X-…) — не плейлист станцій."""
    try:
        text = data.decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return []
    if "#EXT-X-" in text:
        return []
    out = []
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"(?i)^file\d*\s*=\s*(https?://\S+)$", line)
        if m:
            out.append(m.group(1))
        elif re.match(r"(?i)^https?://\S+$", line):
            out.append(line)
    return out


def _fetch(url: str, timeout: float = 12.0, limit: int = 48000) -> dict:
    t0 = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Icy-MetaData": "0", "Accept": "*/*"})
    resp = urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())  # noqa: S310 — адресу дає власник
    ct = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    data = b""
    t1 = time.time()   # дані рахуємо від заголовків: повільний сервер не має з'їсти час на сам звук
    while len(data) < limit and time.time() - t1 < 14:
        chunk = resp.read(4096)
        if not chunk:
            break
        data += chunk
        # плейлист короткий і сервер тримає з'єднання відкритим — не чекати на 48 КБ
        if len(data) < 4096 and (data[:16].lstrip().lower().startswith((b"[playlist]", b"#extm3u", b"http"))):
            break
    final = resp.geturl()
    icy = resp.headers.get("icy-name")
    out = {"status": resp.status, "ctype": ct, "data": data, "final": final if final != url else None, "icy_br": resp.headers.get("icy-br"),
           "icy_name": icy, "first_ms": int((time.time() - t0) * 1000)}
    resp.close()
    return out


def _icy_text(raw) -> str | None:
    """Назва станції із заголовка icy-name: сервери шлють її і в UTF-8, і в cp1251, а urllib читає як latin-1."""
    if not raw:
        return None
    try:
        b = raw.encode("latin-1")
    except Exception:  # noqa: BLE001
        return raw.strip() or None
    for enc in ("utf-8", "cp1251"):
        try:
            return b.decode(enc).strip() or None
        except Exception:  # noqa: BLE001
            continue
    return raw.strip() or None


def probe(url: str, depth: int = 0, timeout: float = 12.0) -> dict:
    """Перевірити адресу станції. Не кидає винятків: що не так — у полі note. timeout — на з'єднання й заголовки."""
    r: dict = {"ok": False, "codec": None, "note": "", "via": None}
    try:
        f = _fetch(url, timeout)
        data, ct = f["data"], f["ctype"]
        r.update(status=f["status"], ctype=ct, first_ms=f["first_ms"], bytes=len(data), icy_br=f["icy_br"], icy_name=_icy_text(f["icy_name"]))
        if f["final"]:
            r["final"] = f["final"]
        head = data[:16].lstrip()
        is_pls = head.lower().startswith(b"[playlist]") or ct in ("audio/x-scpls", "application/pls+xml")
        is_m3u = head.startswith(b"#EXTM3U") or "mpegurl" in ct or (head.lower().startswith(b"http") and len(data) < 4096)
        if is_pls or (is_m3u and b"#EXT-X-" not in data):
            inner = playlist_urls(data)
            if inner and depth < 2:
                r2 = probe(inner[0], depth + 1, timeout)
                r2["final"] = r2.get("final") or inner[0]
                r2["note"] = ("плейлист → %s" % inner[0]) + (("; " + r2["note"]) if r2.get("note") else "")
                return r2
            r["note"] = "плейлист без адрес потоку"
        elif is_m3u:
            r.update(ok=True, codec="hls")
        else:
            m, a = mp3_frame(data), adts(data)
            if ct in ("audio/mpeg", "audio/mp3", "audio/mpeg3", "audio/x-mpeg") and m:
                r.update(ok=True, codec="mp3", rate=m[0], channels=m[1], kbps=m[2])
            elif ct.startswith("audio/aac") or ct in ("audio/x-aac", "audio/mp4", "audio/aacp"):
                r.update(ok=bool(a) or len(data) > 4000, codec="aac", rate=a[0] if a else None, channels=a[1] if a else None)
            elif m:
                r.update(ok=True, codec="mp3", rate=m[0], channels=m[1], kbps=m[2], note="тип «%s», але це MP3" % ct)
            elif a:
                r.update(ok=True, codec="aac", rate=a[0], channels=a[1], note="тип «%s», але це AAC" % ct)
            elif ct.startswith("audio/ogg") or ct == "application/ogg":
                r.update(ok=len(data) > 4000, codec="ogg")
            elif ct in ("audio/flac", "audio/x-flac"):
                r.update(ok=len(data) > 4000, codec="flac")
            else:
                r["note"] = "не звук: тип «%s», %d Б" % (ct or "невідомий", len(data))
    except Exception as err:  # noqa: BLE001
        r["note"] = "%s: %s" % (err.__class__.__name__, str(err)[:90])
    if r["ok"]:
        # панель сама декодує MP3 (моно й стерео; 32–48 кГц — звичайна якість радіо); решту перекодовує Home Assistant
        r["via"] = "direct" if r["codec"] == "mp3" else "ha"
    return {k: v for k, v in r.items() if v not in (None, "")} | {"ok": r["ok"]}
