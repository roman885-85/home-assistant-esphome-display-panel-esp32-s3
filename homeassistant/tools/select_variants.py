#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Відбір варіантів голосових команд під бюджет графа Speech-to-Phrase (Б73/Б92, 08.11).

Чому: Speech-to-Phrase 1.4.5 на КОЖНЕ розпізнавання читає з диска «нечіткий» граф G.fuzzy.fst, у якому до кожного стану
граматики додано пропуск кожного слова словника: розмір = стани × слова. Каталог (508 шаблонів) — 2 тис. станів × 0,6 тис.
слів ≈ 1,1 млн дуг; усі 1714 варіантів разом — 13 тис. × 1,9 тис. ≈ 24 млн дуг, і розпізнавання на ВМ HA стало 11 с
замість 4 (у живій мові — ~9 с після кінця фрази замість ~2). Тому — не всі варіанти, а найцінніші в межах бюджету.

Як:
  * «ну / а / эй» на початку і «пожалуйста / будь ласка» в кінці з варіантів прибираються: нечітке зіставлення
    Speech-to-Phrase саме пропускає до двох зайвих ВІДОМИХ слів (ціна 1,0 за слово, межа 2,0) — слова лишаються в словнику
    через каталог або один короткий шаблон;
  * цінність варіанта — скільки нових формулювань він додає своїй команді (розгортання, числа — одним словом),
    log2(1 + нових); нові для словника слова — з поправкою на їх частотність (wordfreq; дієслова каталогу безкоштовні);
  * ціна — приріст «нечіткого» графа: Δстанів × слова + Δслів × стани (рахується кодом самого Speech-to-Phrase,
    tools/s2p_fst);
  * спершу кожній команді й мові — до MIN_PER найвигідніших (щоб жодна не лишилась без варіантів), далі — жадібно за
    цінність/ціну, доки граф ≤ BUDGET.

  .venv-whisper/bin/python tools/select_variants.py [--budget 3.5]   → voice_rec/selected.json (+ звіт)
Пул — voice_rec/variants_*.json (їх не змінює). mk_voice.py зливає лише voice_rec/selected.json."""
import collections
import importlib.util
import json
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "s2p_fst"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from speech_to_phrase.hassil_fst import intents_to_fst  # noqa: E402
from hassil.intents import Intents  # noqa: E402
from hassil.parse_expression import parse_sentence  # noqa: E402
import check_sentences as cs  # noqa: E402

BUDGET = 3.5e6      # дуг «нечіткого» графа (≈ +0,3 с на мільйон на ВМ HA, 08.11)
MIN_PER = 2         # гарантовано на команду й мову (якщо є що додати)
FILLERS_RU = ["ну", "а", "эй", "пожалуйста"]
# Обов'язково (в межах бюджету): слова, якими цю команду природно називають (08.11: «Расскажи сводку по дому» —
# з тестового переліку voice_rec/natural_ru.txt — без цього не розпізнавалось)
# і з перевірок голосом 08.11 (власні природні фрази, voice_rec/natural_mix*.txt): у кожного слова — хоча б один найвигідніший
# шаблон пулу з ним (на кожну мову)
FORCE = {"voice_summary": ["сводк|зведенн"],
         "voice_internet": ["нет интернета|интернета нет|нема інтернету|немає інтернету", "пропал|пропав", "появился|з'явився",
                            "вернулся|повернувся", "проверь|перевір"],
         "voice_time": ["подскажешь|підкажеш"],
         "voice_alarm": ["объявили|оголосили", "днепр|дніпр", "закончилась|закінчилась"],
         "voice_date": ["дат"],
         "voice_outdoor": ["ветер|вітер"],
         "voice_clock_text": ["напиши", r"\(напиши\|(отобрази|відобрази)"],
         "voice_timer_start": ["засеки|засічи"],
         "voice_hob": ["выключена|вимкнена"],
         "voice_thanks": ["большое|велике"],
         "voice_energy_today": ["потратили|витратили"],
         "voice_bms": ["ячейк|комірк"],
         "voice_battery_volt": ["напряжение (батареи|аккумулятора)|напруга (батареї|акумулятора)"],
         "voice_grid_volt": ["розетк"],
         "voice_light_down": ["тусклее|тьмяніше|тьмянішим", "потусклее|тьмяніше"],
         "voice_light_up": ["поярче|яскравіше"],
         "voice_forecast_day": ["температур"]}
PRONE = float(os.environ.get("SV_PRONE", "3"))   # формулювання, яке без свого шаблону нечітке зіставлення віддасть ІНШІЙ
                    # команді (викинувши 1–2 слова: «какая завтра погода» → «какая погода»), — у стільки разів цінніше
MODE = os.environ.get("SV_MODE", "log")           # log: log2(1 + 4·маса нових); mass: частка маси команди
SHORT = 0.7         # вага формулювання: ×0,7 за кожне слово понад два — коротке й звичне кажуть частіше
FILLERS_UK = ["ну", "а", "ей", "будь ласка"]

spec = importlib.util.spec_from_file_location("mk", os.path.join(ROOT, "tools", "mk_voice.py"))
mk = importlib.util.module_from_spec(spec)
_argv = sys.argv
sys.argv = ["mk_voice.py", "--dry"]
spec.loader.exec_module(mk)
sys.argv = _argv
cs.MAX_EXPAND = 10 ** 7
ALTS = [mk.ALT_RU_T, mk.ALT_UK_T, mk.ALT_RU, mk.ALT_UK]

try:
    from wordfreq import zipf_frequency
except Exception:  # noqa: BLE001
    zipf_frequency = None


def fst_of(sentences):
    intents = Intents.from_dict({"language": "ru", "intents": {"HassSentenceTrigger": {"data": [{"sentences": sentences}]}}})
    fst = intents_to_fst(intents, number_language="ru").remove_spaces()
    fst.prune()
    return fst


def fst_stats(sentences):
    """(стани з вихідними дугами, множина слів) — так їх рахує _create_fuzzy_fst у Speech-to-Phrase"""
    fst = fst_of(sentences)
    src = sum(1 for _s, al in fst.arcs.items() if al)
    return src, {w for w in fst.words if w[0] not in ("<", "_")}


def collapse(t):
    for a in ALTS:
        t = t.replace(a, "§N§")
    return t


def expansions(t):
    return {cs.norm(x) for x in cs.expand(parse_sentence(collapse(t)).expression)}


FILL_RE = r"(?:ну|а|эй|ей|ну а)"
INTRO = re.compile(r"^(?:\[\(" + FILL_RE + r"(?:\|" + FILL_RE + r")*\)\]|\(" + FILL_RE + r"(?:\|" + FILL_RE + r")*\)) ")
POLITE = re.compile(r" \[\(?(?:пожалуйста|будь ласка)\)?\]$")


def clean(orig):
    """без вступу й ввічливого хвоста (їх пропускає нечітке зіставлення)"""
    x = INTRO.sub("", orig.strip())
    x = POLITE.sub("", x)
    return x.strip()


def trained(aid, lang, text):
    timer = aid == "voice_timer_start"
    if lang == "ru":
        return text.replace("<N>", mk.ALT_RU_T if timer else mk.ALT_RU)
    return mk.uk(text.replace("<N>", "<NF>") if timer else text)[0]


def rarity(words_orig, lang):
    """множник цінності за новими словами: частотні ≈ 1, рідкісні — до 0,35"""
    if zipf_frequency is None or not words_orig:
        return 1.0
    f = 1.0
    for w in words_orig:
        z = zipf_frequency(w, "ru" if lang == "ru" else "uk")
        f *= min(1.0, max(0.35, (z + 1.0) / 5.0))
    return f


def main():
    global BUDGET
    a = sys.argv[1:]
    if "--budget" in a:
        BUDGET = float(a[a.index("--budget") + 1]) * 1e6
    cat = {aid: list(cfg["triggers"][0]["command"]) for aid, cfg in mk.A}
    cat_all = [t for ts in cat.values() for t in ts]
    S, V = fst_stats(cat_all)
    print("каталог: шаблонів %d, станів %d, слів %d → %.2f млн дуг; бюджет %.2f млн" % (len(cat_all), S, len(V), S * (len(V) + 1) / 1e6, BUDGET / 1e6))
    cov = {aid: set().union(*[expansions(t) for t in ts]) if ts else set() for aid, ts in cat.items()}
    # пул
    pool = []
    seen = set()
    for f in sorted(os.listdir(os.path.join(ROOT, "voice_rec"))):
        if not (f.startswith("variants_") and f.endswith(".json")):
            continue
        data = json.load(open(os.path.join(ROOT, "voice_rec", f), encoding="utf-8"))
        for aid, langs in data.items():
            if aid not in cat:
                print("невідомий автомат у пулі:", aid, f)
                continue
            for lang in ("ru", "uk"):
                for orig in langs.get(lang, []):
                    c = clean(orig)
                    if not c:
                        continue
                    t = trained(aid, lang, c)
                    if (aid, t) in seen or t in cat[aid]:
                        continue
                    seen.add((aid, t))
                    s, w = fst_stats([t])
                    new_orig = set(re.findall(r"[^\s\[\]()|<>]+", c.lower()))
                    pool.append({"aid": aid, "lang": lang, "orig": c, "t": t, "s": s, "w": w, "E": expansions(t),
                                 "wo": {x for x in new_orig}})
    print("пул: %d шаблонів (після прибирання вступів і повторів)" % len(pool))
    # схильні до чужої команди: якщо викинути 1–2 слова — виходить речення ІНШОЇ команди каталогу
    import itertools
    cat_idx = collections.defaultdict(set)
    for aid, es in cov.items():
        for e in es:
            cat_idx[e].add(aid)
    for c in pool:
        pr = set()
        for e in c["E"]:
            w = e.split()
            hit = False
            for n in (1, 2):
                for dele in itertools.combinations(range(len(w)), n):
                    k = " ".join(x for i, x in enumerate(w) if i not in dele)
                    if k in cat_idx and cat_idx[k] - {c["aid"]}:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                pr.add(e)
        c["P"] = pr

    # «природна маса» команди: усі формулювання каталогу й пулу, коротші — вагоміші; кожна команда важить однаково
    def wt(e):
        return SHORT ** max(0, len(e.split()) - 2)
    mass = collections.defaultdict(float)
    allE = collections.defaultdict(set)
    for aid in cat:
        allE[aid] |= cov[aid]
    for c in pool:
        allE[c["aid"]] |= c["E"]
    for aid, es in allE.items():
        mass[aid] = sum(wt(e) for e in es) or 1.0

    def score(c):
        newE = c["E"] - cov[c["aid"]]
        if not newE:
            return None
        m = sum(wt(e) * (PRONE if e in c["P"] else 1.0) for e in newE)
        new = m / mass[c["aid"]] if MODE == "mass" else math.log2(1 + 4.0 * m)
        dw = c["w"] - V
        # оригінальні (до трансліту) нові слова — для частотності
        new_orig = [w for w in c["wo"] if (mk.tr(w) if c["lang"] == "uk" else w) in dw]
        value = new * rarity(new_orig, c["lang"])
        dv = len(dw)
        dcost = c["s"] * (len(V) + dv + 1) + dv * S
        return value / max(dcost, 1), dcost, new, dv

    chosen = []
    taken = set()

    def take(c, sc):
        nonlocal S
        chosen.append(c)
        taken.add(id(c))
        S += c["s"]
        V.update(c["w"])
        cov[c["aid"]] |= c["E"]

    def fits(c, sc):
        dv = sc[3]
        return (S + c["s"]) * (len(V) + dv + 1) <= BUDGET

    # 0) обов'язкові: на кожне слово з FORCE і мову — найвигідніший шаблон, що його містить
    for aid, rxs in FORCE.items():
        for rx in rxs:
            rx = re.compile(rx)
            for lang in ("ru", "uk"):
                best = None
                for c in pool:
                    if c["aid"] != aid or c["lang"] != lang or id(c) in taken or not rx.search(c["orig"]):
                        continue
                    sc = score(c)
                    if sc is None or not fits(c, sc):
                        continue
                    if best is None or sc[0] > best[1][0]:
                        best = (c, sc)
                if best:
                    take(*best)
    # 1) кожній команді й мові — до MIN_PER
    by = collections.defaultdict(list)
    for c in pool:
        by[(c["aid"], c["lang"])].append(c)
    for _round in range(MIN_PER):
        for key in sorted(by):
            best = None
            for c in by[key]:
                if id(c) in taken:
                    continue
                sc = score(c)
                if sc is None or not fits(c, sc):
                    continue
                if best is None or sc[0] > best[1][0]:
                    best = (c, sc)
            if best:
                take(*best)
    # 2) жадібно за цінністю/ціною (ліниво: купа з попередніми оцінками, оцінка перераховується лише для верхнього;
    #    цінність лише падає з охопленням, тож це майже точний жадібний вибір — у 30 разів швидше)
    import heapq
    heap = []
    for i, c in enumerate(pool):
        if id(c) in taken:
            continue
        sc = score(c)
        if sc is not None:
            heap.append((-sc[0], i))
    heapq.heapify(heap)
    while heap:
        _neg, i = heapq.heappop(heap)
        c = pool[i]
        if id(c) in taken:
            continue
        sc = score(c)
        if sc is None:
            continue
        if heap and sc[0] < -heap[0][0]:
            heapq.heappush(heap, (-sc[0], i))
            continue
        if fits(c, sc):
            take(c, sc)
    # слова-заповнювачі мають лишитись у словнику (інакше нечітке зіставлення не знає, що їх можна пропустити)
    missing = [w for w in FILLERS_RU + [mk.tr(x) for x in FILLERS_UK] for w in w.split() if w not in V]
    out = collections.OrderedDict()
    for aid, _cfg in mk.A:
        for lang in ("ru", "uk"):
            xs = [c["orig"] for c in chosen if c["aid"] == aid and c["lang"] == lang]
            if xs:
                out.setdefault(aid, {})[lang] = xs
    json.dump(out, open(os.path.join(ROOT, "voice_rec", "selected.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # звіт
    pool_cov = collections.defaultdict(set)
    for c in pool:
        pool_cov[c["aid"]] |= c["E"]
    tot_pool = sum(len(pool_cov[a] | set().union(*[expansions(t) for t in cat[a]])) for a in cat)
    tot_now = sum(len(cov[a]) for a in cat)
    tot_cat = sum(len(set().union(*[expansions(t) for t in cat[a]])) for a in cat)
    print("відібрано %d шаблонів: станів %d, слів %d → %.2f млн дуг" % (len(chosen), S, len(V), S * (len(V) + 1) / 1e6))
    print("формулювань (числа одним словом): каталог %d → з відібраними %d (пул дав би %d)" % (tot_cat, tot_now, tot_pool))
    print("слова-заповнювачі поза словником:", missing or "немає")
    cnt = collections.Counter((c["aid"], c["lang"]) for c in chosen)
    for aid, _cfg in mk.A:
        print("  %-26s ru %2d / %2d   uk %2d / %2d" % (aid, cnt[(aid, "ru")], len(by[(aid, "ru")]), cnt[(aid, "uk")], len(by[(aid, "uk")])))


if __name__ == "__main__":
    main()
