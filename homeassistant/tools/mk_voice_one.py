# -*- coding: utf-8 -*-
"""Викласти лише вибрані голосові команди (автомати) з tools/mk_voice.py — з варіантами й реченнями з цифрами, як повний
запуск, але за секунди (повний mk_voice — ~9 хв). Запуск: /usr/bin/python3 tools/mk_voice_one.py [--force] voice_tv_ch_num [ще_id …]
Після зміни речень — перезапустити Speech-to-Phrase (навчання ~70 с).

13.11 (Т107): після викладки оновлює відбиток у voice_rec/deployed.json. Раніше не оновлював — і повний mk_voice.py потім
вважав такі команди «зміненими власником» і більше їх не чіпав: 23 команди (усі «телевізорні», «тривога», «зведення») з
11.11 не отримували оновлень. Якщо команда в HA справді відрізняється від останнього викладеного (правка власника в
редакторі HA) — не чіпає її; --force — викласти однаково (коли певен, що це не правка власника)."""
import contextlib, hashlib, io, json, os, sys, urllib.error, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws
with contextlib.redirect_stdout(io.StringIO()):
    import mk_voice as mv
    mv.merge_variants()
    mv.add_digit_sentences()
cfgs = dict(mv.A)
DEP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "voice_rec", "deployed.json")
try:
    deployed = json.load(open(DEP, encoding="utf-8"))
except Exception:  # noqa: BLE001
    deployed = {}
H = {"Authorization": "Bearer " + ha_ws.token(), "Content-Type": "application/json", "User-Agent": ha_ws.UA}


def fp(cfg):
    return hashlib.sha1(json.dumps(cfg, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def get(aid):
    try:
        return json.loads(urllib.request.urlopen(urllib.request.Request(ha_ws.HA_URL + "/api/config/automation/config/" + aid, headers=H), timeout=60).read())
    except Exception:  # noqa: BLE001 — ще немає
        return None


args = sys.argv[1:]
force = "--force" in args
for aid in [a for a in args if a != "--force"]:
    if aid not in cfgs:
        print(aid, "немає в каталозі"); continue
    cur = get(aid)
    if cur and aid in deployed and fp(cur) != deployed[aid] and not force:
        print(aid, "у HA відрізняється від останнього викладеного (правка власника?) — не чіпаю; --force, щоб викласти")
        continue
    rq = urllib.request.Request(ha_ws.HA_URL + "/api/config/automation/config/" + aid, data=json.dumps(cfgs[aid]).encode(), headers=H, method="POST")
    try:
        print(aid, urllib.request.urlopen(rq, timeout=60).read().decode()[:80])
    except urllib.error.HTTPError as e:
        print(aid, "ПОМИЛКА", e.code, e.read().decode()[:300]); continue
    new = get(aid)
    if new:
        deployed[aid] = fp(new)
json.dump(deployed, open(DEP, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
