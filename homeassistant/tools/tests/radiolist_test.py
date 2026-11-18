#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка списку радіостанцій (custom_components/online_assistant/radiolist.py, radioprobe.py) без Home Assistant.

  /usr/bin/python3 tools/tests/radiolist_test.py [--net]

--net — ще й справжні перевірки адрес (потрібен інтернет): MP3-станція, AAC-станція, плейлист, не-звук."""
import copy, importlib.util, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CC = os.path.join(ROOT, "custom_components", "online_assistant")


def load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(CC, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


rl = load("radiolist")
rp = load("radioprobe")
radio_src = open(os.path.join(CC, "radio.py"), encoding="utf-8").read()
FAIL = []


def check(cond, msg):
    print(("  ✓ " if cond else "  ✗ ") + msg)
    if not cond:
        FAIL.append(msg)


def refused(fn, code):
    try:
        fn()
    except rl.ListError as err:
        return err.code == code
    return False


def matcher():
    """radio.match без Home Assistant: лише частина файла до функцій, що потребують HA"""
    ns = {"DOMAIN": "online_assistant", "LOGGER": None}
    src = radio_src.split("def _device_id", 1)[0]
    src = "\n".join(l for l in src.splitlines() if not l.startswith(("from homeassistant", "from .const", "import voluptuous")))
    exec(compile(src, "radio_match", "exec"), ns)  # noqa: S102
    return ns["match"]


print("1. додати")
st = []
a = rl.add(st, {"name": "  Radio   ROKS \n", "url": " http://online.radioroks.ua/RadioROKS ", "codec": "mp3"})
check(a["name"] == "Radio ROKS" and a["url"] == "http://online.radioroks.ua/RadioROKS" and a["via"] == "direct", "назва й адреса почищені: %r" % a)
rl.add(st, {"name": "Kiss FM", "url": "http://online.kissfm.ua/KissFM", "aliases": "кіс, Кисс ФМ;  kiss"})
check(st[1].get("aliases") == ["кіс", "кисс фм", "kiss"], "слова для голосу з рядка: %r" % st[1].get("aliases"))
check(refused(lambda: rl.add(st, {"name": "radio roks", "url": "http://x.example/a"}), "dup_name"), "та сама назва (іншими літерами) — відмова")
check(refused(lambda: rl.add(st, {"name": "Інша", "url": "http://online.kissfm.ua/KissFM"}), "dup_url"), "та сама адреса — відмова")
check(refused(lambda: rl.add(st, {"name": "Без адреси", "url": "online.kissfm.ua"}), "bad_url"), "адреса без http:// — відмова")
check(refused(lambda: rl.add(st, {"name": "   ", "url": "http://x.example/a"}), "no_name"), "порожня назва — відмова")
rl.add(st, {"name": "Перша", "url": "http://x.example/1"}, 0)
check([s["name"] for s in st] == ["Перша", "Radio ROKS", "Kiss FM"], "додати на місце 0: %s" % [s["name"] for s in st])
long = rl.add(st, {"name": "Д" * 80, "url": "http://x.example/long"})
check(len(long["name"]) == rl.NAME_MAX, "довга назва обрізана до %d" % rl.NAME_MAX)
rl.remove(st, long["name"])

print("2. переставити")
check(rl.move(st, "Kiss FM", step=-1) == 1 and [s["name"] for s in st] == ["Перша", "Kiss FM", "Radio ROKS"], "на одну вище")
check(rl.move(st, "Перша", to=99) == 2 and st[-1]["name"] == "Перша", "далі за кінець — остання")
check(rl.move(st, "Перша", step=5) == 2, "остання нижче не йде")
check(rl.move(st, "Перша", to=0) == 0, "на початок")
check(refused(lambda: rl.move(st, "Нема такої", step=1), "no_station"), "немає такої станції — відмова")

print("3. змінити")
s = rl.update(st, "kiss fm", {"new_name": "Kiss FM Україна", "aliases": ["Кіс"], "via": "ha"})
check(s["name"] == "Kiss FM Україна" and s["aliases"] == ["кіс"] and s["via"] == "ha" and s.get("via_lock") is True, "назва, слова, «через HA» рукою: %r" % s)
check(refused(lambda: rl.update(st, "Перша", {"new_name": "Radio ROKS"}), "dup_name"), "перейменувати в наявну — відмова")
check(rl.update(st, "Перша", {"new_name": "ПЕРША"})["name"] == "ПЕРША", "змінити лише регістр своєї назви — можна")
s["ok"], s["codec"] = True, "aac"
s = rl.update(st, "Kiss FM Україна", {"url": "http://online.kissfm.ua/KissFM_HD"})
check("ok" not in s and "codec" not in s, "нова адреса — стара перевірка забута")
check(refused(lambda: rl.update(st, "ПЕРША", {"url": "http://online.kissfm.ua/KissFM_HD"}), "dup_url"), "чужа адреса — відмова")
s = rl.update(st, "Kiss FM Україна", {"via": "auto", "hidden": True, "aliases": ""})
check("via_lock" not in s and s.get("hidden") is True and "aliases" not in s, "«авто», приховати, слова прибрати")

print("4. підсумок перевірки адреси")
s = rl.apply_probe(st[1], {"ok": True, "codec": "mp3", "rate": 44100, "channels": 2, "kbps": 128, "via": "direct"}, "2026-11-14 19:30")
check(s["via"] == "direct" and s["ok"] is True and s["rate"] == 44100 and s["checked"] == "2026-11-14 19:30", "MP3 → панель грає сама")
st[2]["via"], st[2]["via_lock"] = "ha", True
s = rl.apply_probe(st[2], {"ok": True, "codec": "mp3", "via": "direct"}, "x")
check(s["via"] == "ha", "задане рукою «через HA» перевірка не міняє")
s = rl.apply_probe(st[2], {"ok": False, "note": "URLError: timed out"}, "x")
check(s["ok"] is False and s["note"].startswith("URLError") and "codec" not in s and s["via"] == "ha", "не відповіла: позначка й причина, шлях той самий")

print("5. що бачить панель")
v = rl.view(st)
check(v["names"] == ["ПЕРША", "Radio ROKS"] and v["count"] == 3, "прихована не йде на панель: %s (усього %d)" % (v["names"], v["count"]))
check(v["lines"] == "ПЕРША\tx.example\nRadio ROKS\tonline.radioroks.ua", "рядки для панелі: %r" % v["lines"])
check(v["table"]["Radio ROKS"] == {"url": "http://online.radioroks.ua/RadioROKS", "via": "ha", "aliases": []}, "таблиця для голосу")

print("6. яку станцію грати")
rl.update(st, "Kiss FM Україна", {"hidden": False})
m = matcher()
check(rl.pick(st, "", 0, "Radio ROKS") == {"ok": True, "name": "Radio ROKS", "url": "http://online.radioroks.ua/RadioROKS", "via": "ha"}, "без слів — обрана")
check([x["name"] for x in rl.active(st)] == ["ПЕРША", "Kiss FM Україна", "Radio ROKS"], "порядок: %s" % [x["name"] for x in rl.active(st)])
check(rl.pick(st, "", 1, "ПЕРША")["name"] == "Kiss FM Україна", "наступна")
check(rl.pick(st, "", 1, "Radio ROKS")["name"] == "ПЕРША", "наступна після останньої — перша")
check(rl.pick(st, "", -1, "ПЕРША")["name"] == "Radio ROKS", "попередня від першої — остання")
check(rl.pick(st, "", 1, "")["name"] == "ПЕРША" and rl.pick(st, "", -1, "")["name"] == "Radio ROKS", "без обраної: наступна — перша, попередня — остання")
check(rl.pick(st, "", 0, "Нема такої")["name"] == "ПЕРША", "обраної вже немає — перша")
check(rl.pick(st, "radio roks", 0, "")["name"] == "Radio ROKS", "точна назва іншими літерами")
check(rl.pick(st, "рокс", 0, "", matcher=m)["name"] == "Radio ROKS", "зі слів: «рокс»")
check(rl.pick(st, "кисс фм", 0, "", matcher=m)["name"] == "Kiss FM Україна", "зі слів: «кисс фм»")
r = rl.pick(st, "джаз", 0, "", matcher=m)
check(r["ok"] is False and r["why"] == "немає такої станції", "немає такої — %r" % r)
check(rl.pick([], "", 1, "")["ok"] is False, "порожній список — відмова")

print("7. імпорт і експорт (формат playlist.csv радіо)")
csv = "﻿Українське радіо\thttp://radio.nrcu.gov.ua:8000/ur1-mp3\t0\r\n# коментар\n\nRadio ROKS\thttp://online.radioroks.ua/RadioROKS\t2\nБез адреси\t\nDWG Radio;https://server32349.streamplus.de/;stream.mp3\nПогана\tftp://x\n"
got = rl.parse_csv(csv)
check([g["name"] for g in got] == ["Українське радіо", "Radio ROKS", "DWG Radio"], "розбір: %s" % [g["name"] for g in got])
check(got[2]["url"] == "https://server32349.streamplus.de/;stream.mp3", "адреса з «;» усередині ціла: %s" % got[2]["url"])
res = rl.merge(st, got)
check(res["added"] == ["Українське радіо", "DWG Radio"] and [x["code"] for x in res["skipped"]] == ["dup_name"], "додано нові, наявна пропущена: %r" % res)
back = rl.parse_csv(rl.to_csv(st))
check([(b["name"], b["url"]) for b in back] == [(s["name"], s["url"]) for s in st], "експорт → імпорт: той самий список (%d)" % len(back))
st2 = copy.deepcopy(st)
res = rl.merge(st2, [{"name": "Одна", "url": "http://x.example/one"}], replace=True)
check([s["name"] for s in st2] == ["Одна"], "заміна всього списку")
check(refused(lambda: rl.merge(st2, [{"name": "", "url": ""}], replace=True), "empty") and [s["name"] for s in st2] == ["Одна"], "заміна порожнім — відмова, список цілий")
big = []
res = rl.merge(big, [{"name": "С %d" % i, "url": "http://x.example/%d" % i} for i in range(rl.MAX + 5)])
check(len(big) == rl.MAX and res["skipped"][-1]["code"] == "full", "не більше %d станцій (зайве пропущено з поясненням)" % rl.MAX)

print("8. старий файл radio/stations.json → список")
old = {"name": "Трансмировое радио (TWR)", "url": "http://x.example/twr", "skip": True, "via": "ha", "via_lock": True, "ok": False, "bytes": 5, "ctype": "x"}
n = rl.normalize(old)
check(n.get("hidden") is True and n["via"] == "ha" and n.get("via_lock") is True and "bytes" not in n and "skip" not in n, "skip → прихована, зайві поля геть: %r" % n)

print("9. розбір звуку й плейлистів")
frame = bytes([0xFF, 0xFB, 0x90, 0x00]) + b"\x00" * 413          # MPEG-1 Layer III, 128 кбіт/с, 44,1 кГц, стерео: 417 Б
check(rp.mp3_frame(frame * 3) == (44100, 2, 128), "MP3: %r" % (rp.mp3_frame(frame * 3),))
check(rp.mp3_frame(b"\x00" * 2000) is None, "не MP3")
check(rp.playlist_urls(b"[playlist]\nNumberOfEntries=1\nFile1=http://a.example/s.mp3\nTitle1=x\n") == ["http://a.example/s.mp3"], ".pls")
check(rp.playlist_urls(b"#EXTM3U\n#EXTINF:-1,Name\nhttps://a.example/live\n") == ["https://a.example/live"], "простий .m3u")
check(rp.playlist_urls(b"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-STREAM-INF:BANDWIDTH=64000\nlow.m3u8\n") == [], "HLS — не плейлист станцій")
check(rp._icy_text("Ð\xa0Ð°Ð´Ñ\x96Ð¾") == "Радіо", "назва з icy-name (UTF-8, прочитаний як latin-1): %r" % rp._icy_text("Ð\xa0Ð°Ð´Ñ\x96Ð¾"))

if "--net" in sys.argv:
    print("10. справжні адреси (інтернет)")
    r = rp.probe("http://online.radioroks.ua/RadioROKS")
    check(r.get("ok") and r.get("codec") == "mp3" and r.get("via") == "direct" and r.get("rate") in (44100, 48000), "MP3-станція: %r" % {k: r.get(k) for k in ("ok", "codec", "rate", "channels", "kbps", "via", "first_ms")})
    r = rp.probe("http://lux.radio.tvstitch.com/kyiv/lux_adv_sd")
    check(r.get("ok") and r.get("codec") == "aac" and r.get("via") == "ha", "AAC-станція — через HA: %r" % {k: r.get(k) for k in ("ok", "codec", "rate", "via", "note")})
    r = rp.probe("https://www.kissfm.ua/")
    check(not r.get("ok") and "не звук" in (r.get("note") or ""), "сайт замість потоку — відмова з причиною: %r" % r.get("note"))
    r = rp.probe("http://nosuchhost.invalid/stream")
    check(not r.get("ok") and r.get("note"), "немає такого вузла — відмова з причиною: %r" % r.get("note"))

print("\nпідсумок: %s" % ("усе як має бути" if not FAIL else "НЕ ТАК (%d): %s" % (len(FAIL), "; ".join(FAIL))))
sys.exit(1 if FAIL else 0)
