#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Збереження панелей HA без втрати змін власника (04.11.2026).

Раніше build_dashboard.py --save записував у HA панель, згенеровану заново, — і все, що власник пересунув чи
змінив у HA, зникало при кожному оновленні («зміни в розташуванні панелей не запам'ятовуються»).

Тепер три версії кожної панелі:
  base   — що генератор видав минулого разу, коли панель зберігалась (dashboards/base/<назва>.json);
  ours   — що генератор видав зараз;
  theirs — що зараз у HA (з усіма змінами власника).
Результат = theirs (розташування, розміри, видалене й додане власником) + лише ті зміни, які генератор зробив
між base і ours (вміст карток, нові картки, прибрані картки). Ключ картки, змінений власником, лишається його.

Картка впізнається за «відбитком» (тип, сутність, назва / заголовок / текст), секція — за першим заголовком,
вид — за path. Неоднозначне не чіпається, а пишеться в звіт.
Запуск самоперевірки: python3 dash_safe.py --test
"""
import copy
import json
import os
import sys

BASE_DIR = os.path.expanduser("~/Documents/homeassistant/dashboards/base")


def _s(o):
    return json.dumps(o, sort_keys=True, ensure_ascii=False)


def card_fp(c):
    """Відбиток картки: що це за картка, без розмірів і дрібних параметрів."""
    if not isinstance(c, dict):
        return _s(c)
    t = c.get("type", "")
    parts = [t]
    # картка сутності — за сутністю (назву, значок, розмір генератор і власник можуть міняти — це та сама картка)
    if isinstance(c.get("entity"), str):
        return t + "|entity=" + c["entity"]
    for k in ("heading", "title", "url_path", "name"):
        v = c.get(k)
        if isinstance(v, str):
            parts.append(k + "=" + v[:60])
            break
    if t == "markdown":
        parts.append("md=" + str(c.get("content", ""))[:50])
    if t == "conditional":
        parts.append("if=" + _s(c.get("conditions", []))[:120])
        parts.append("card=" + card_fp(c.get("card")))
    if t in ("horizontal-stack", "vertical-stack", "grid") and isinstance(c.get("cards"), list) and c["cards"]:
        parts.append("first=" + card_fp(c["cards"][0]))
    if isinstance(c.get("entities"), list) and c["entities"]:
        e0 = c["entities"][0]
        parts.append("e0=" + (e0 if isinstance(e0, str) else _s(e0)[:60]))
    return "|".join(parts)


def section_fp(sec):
    for c in sec.get("cards", []) or []:
        if isinstance(c, dict) and c.get("type") == "heading":
            return "heading=" + str(c.get("heading", ""))
    cards = sec.get("cards", []) or []
    return "first=" + (card_fp(cards[0]) if cards else _s(sec)[:80])


def _index(items, fp):
    """відбиток → список позицій (однакові картки — за порядком появи)"""
    idx = {}
    for i, x in enumerate(items):
        idx.setdefault(fp(x), []).append(i)
    return idx


def _pair(base_items, other_items, fp):
    """Зіставити елементи base з елементами other: {позиція в base: позиція в other}"""
    bi, oi = _index(base_items, fp), _index(other_items, fp)
    m = {}
    for k, bl in bi.items():
        ol = oi.get(k, [])
        for j, b in enumerate(bl):
            if j < len(ol):
                m[b] = ol[j]
    return m


def merge_dict(base, ours, theirs, report, where, skip=()):
    """Ключ за ключем: змінив власник (theirs ≠ base) — його; інакше — наш."""
    out = copy.deepcopy(theirs)
    keys = set(base) | set(ours) | set(theirs)
    for k in keys:
        if k in skip:
            continue
        b, o, t = base.get(k, None), ours.get(k, None), theirs.get(k, None)
        if _s(o) == _s(b):
            continue  # генератор не змінював — лишається, як у власника
        if _s(t) != _s(b):
            if _s(t) != _s(o):
                report.append("конфлікт %s · %s: власник і генератор змінили по-різному — лишаю власника" % (where, k))
            continue
        if o is None:
            out.pop(k, None)
        else:
            out[k] = copy.deepcopy(o)
    return out


def merge_list(base, ours, theirs, fp, merge_item, report, where):
    """Список (картки секції / секції виду / види): порядок і склад — власника; наші зміни — поверх."""
    b2t = _pair(base, theirs, fp)
    b2o = _pair(base, ours, fp)
    o2b = {v: k for k, v in b2o.items()}
    out = []
    t_used = set()
    # 1) елементи власника в його порядку
    t2b = {v: k for k, v in b2t.items()}
    for ti, t in enumerate(theirs):
        bi = t2b.get(ti)
        if bi is None:
            out.append(copy.deepcopy(t))  # додав власник
            continue
        oi = b2o.get(bi)
        if oi is None:
            # генератор прибрав; власник не змінював — прибрати, змінював — лишити
            if _s(t) == _s(base[bi]):
                report.append("прибрано %s: %s" % (where, fp(t)[:80]))
                continue
            report.append("лишаю %s (генератор прибрав, але власник змінював): %s" % (where, fp(t)[:80]))
            out.append(copy.deepcopy(t))
            continue
        out.append(merge_item(base[bi], ours[oi], t, report, where + " · " + fp(t)[:50]))
        t_used.add(ti)
    # 2) нові елементи генератора: після свого попередника, якщо він є у власника; інакше — наприкінці
    for oi, o in enumerate(ours):
        if oi in o2b:
            continue
        if fp(o) in {fp(x) for x in base}:
            continue  # був у base під іншою позицією (дубль) — не додаємо вдруге
        pos = len(out)
        for pj in range(oi - 1, -1, -1):
            pf = fp(ours[pj])
            hit = [i for i, x in enumerate(out) if fp(x) == pf]
            if hit:
                pos = hit[0] + 1
                break
        out.insert(pos, copy.deepcopy(o))
        report.append("додано %s: %s" % (where, fp(o)[:80]))
    return out


def merge_card(b, o, t, report, where):
    return merge_dict(b, o, t, report, where)


def merge_section(b, o, t, report, where):
    out = merge_dict(b, o, t, report, where, skip=("cards",))
    out["cards"] = merge_list(b.get("cards", []), o.get("cards", []), t.get("cards", []), card_fp, merge_card, report,
                              where)
    return out


def merge_view(b, o, t, report, where):
    skip = ("sections", "cards", "badges")
    out = merge_dict(b, o, t, report, where, skip=skip)
    if "sections" in o or "sections" in t:
        out["sections"] = merge_list(b.get("sections", []), o.get("sections", []), t.get("sections", []), section_fp,
                                     merge_section, report, where)
    for k in ("cards", "badges"):
        if k in o or k in t:
            out[k] = merge_list(b.get(k, []), o.get(k, []), t.get(k, []), card_fp, merge_card, report, where + " · " + k)
    return out


def view_fp(v):
    return "path=" + str(v.get("path", v.get("title", "")))


def merge3(base, ours, theirs):
    """Повертає (результат, звіт)."""
    report = []
    out = merge_dict(base, ours, theirs, report, "панель", skip=("views",))
    out["views"] = merge_list(base.get("views", []), ours.get("views", []), theirs.get("views", []), view_fp,
                              merge_view, report, "вид")
    return out, report


def safe_save(ha, url_path, name, ours, dry=False):
    """Зберегти згенеровану панель name (url_path; None — головна), не стираючи змін власника.
    Повертає (результат, звіт, owner_changed)."""
    os.makedirs(BASE_DIR, exist_ok=True)
    bpath = os.path.join(BASE_DIR, name + ".json")
    r = ha.call({"type": "lovelace/config", "url_path": url_path})
    theirs = r.get("result") if r.get("success") else None
    if theirs is None:
        result, report, owner_changed = ours, ["у HA панелі ще немає — записую згенеровану"], False
    elif not os.path.exists(bpath):
        raise SystemExit("немає %s — спершу dash_safe.py --init (поточна панель у HA стає базою)" % bpath)
    else:
        base = json.load(open(bpath))
        owner_changed = _s(theirs) != _s(base)
        result, report = merge3(base, ours, theirs)
    if dry:
        return result, report, owner_changed
    if theirs is not None and _s(result) == _s(theirs):
        report.append("у HA вже так — не записую")
    else:
        w = ha.call({"type": "lovelace/config/save", "url_path": url_path, "config": result})
        if not w.get("success"):
            raise SystemExit("не збережено %s: %s" % (name, w.get("error")))
    json.dump(ours, open(bpath, "w"), ensure_ascii=False, indent=1)
    return result, report, owner_changed


# ---------- самоперевірка ----------
def _test():
    h = lambda t: {"type": "heading", "heading": t}
    tl = lambda e, **k: dict({"type": "tile", "entity": e}, **k)
    sec = lambda t, *cs: {"type": "grid", "cards": [h(t)] + list(cs)}
    view = lambda p, *ss: {"type": "sections", "path": p, "title": p, "sections": list(ss)}
    base = {"title": "Огляд", "views": [view("a", sec("Мережа", tl("s.a"), tl("s.b"), tl("s.c")), sec("Дім", tl("s.d"))),
                                        view("b", sec("Інше", tl("s.e")))]}
    ok = True

    def check(name, cond):
        nonlocal ok
        print(("✓ " if cond else "✗ ") + name)
        ok = ok and cond

    # власник: переставив картки, змінив розмір s.a, переставив види, видалив s.c, додав свою картку
    theirs = copy.deepcopy(base)
    s0 = theirs["views"][0]["sections"][0]["cards"]          # [заголовок, s.a, s.b, s.c]
    s0[2], s0[3] = s0[3], s0[2]                               # s.c перед s.b
    s0[3]["grid_options"] = {"columns": 12}                   # розмір s.b
    del s0[2]                                                 # видалив s.c → [заголовок, s.a, s.b]
    theirs["views"][0]["sections"][1]["cards"].append(tl("s.own", name="моя"))
    theirs["views"].reverse()                                 # вид b першим
    # генератор: змінив назву s.b, додав s.new після s.a, прибрав s.d, новий вид c
    ours = copy.deepcopy(base)
    o0 = ours["views"][0]["sections"][0]["cards"]
    o0[2]["name"] = "Нова назва"
    o0.insert(2, tl("s.new"))
    del ours["views"][0]["sections"][1]["cards"][1]
    ours["views"].append(view("c", sec("Нове", tl("s.x"))))
    res, rep = merge3(base, ours, theirs)
    print("\n".join("   " + x for x in rep))
    paths = [v["path"] for v in res["views"]]
    check("порядок видів — власника, новий вид — після свого попередника: %s" % paths, paths == ["b", "c", "a"])
    a = [v for v in res["views"] if v["path"] == "a"][0]
    ents = [c.get("entity") for c in a["sections"][0]["cards"]]
    check("картки власника в його порядку, нова — після s.a, видалена власником не повернулась: %s" % ents,
          ents == [None, "s.a", "s.new", "s.b"])
    sb = a["sections"][0]["cards"][3]
    check("розмір від власника збережено", sb.get("grid_options") == {"columns": 12})
    check("назва від генератора застосована", sb.get("name") == "Нова назва")
    ents2 = [c.get("entity") for c in a["sections"][1]["cards"]]
    check("прибрана генератором s.d прибрана, картка власника лишилась: %s" % ents2, ents2 == [None, "s.own"])
    # обидва змінили одне — лишається власника
    t2 = copy.deepcopy(base); t2["views"][0]["sections"][0]["cards"][1]["name"] = "Власник"
    o2 = copy.deepcopy(base); o2["views"][0]["sections"][0]["cards"][1]["name"] = "Генератор"
    r2, rep2 = merge3(base, o2, t2)
    check("конфлікт: лишається власника", r2["views"][0]["sections"][0]["cards"][1]["name"] == "Власник" and any("конфлікт" in x for x in rep2))
    # нічого не змінював ніхто — без змін
    r3, _ = merge3(base, copy.deepcopy(base), copy.deepcopy(base))
    check("без змін — те саме", _s(r3) == _s(base))
    # власник не змінював — результат = генератор
    r4, _ = merge3(base, ours, copy.deepcopy(base))
    check("власник не змінював — як згенеровано", _s(r4) == _s(ours))
    print("УСЕ ГАРАЗД" if ok else "Є ПОМИЛКИ")
    return ok


if __name__ == "__main__":
    if "--test" in sys.argv:
        sys.exit(0 if _test() else 1)
    if "--init" in sys.argv:
        # поточні панелі в HA стають базою (лише якщо вони такі самі, як остання генерація)
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from ha_ws import HA
        ha = HA()
        os.makedirs(BASE_DIR, exist_ok=True)
        for name, up in (("ogliad", None), ("pralna", "dashboard-washmashine"), ("kukhnia", "dashboard-unknown"),
                         ("spovishchennia", "dashboard-notify")):
            live = ha.call({"type": "lovelace/config", "url_path": up})["result"]
            gen = json.load(open(os.path.expanduser("~/Documents/homeassistant/dashboards/%s.json" % name)))
            same = _s(live) == _s(gen)
            json.dump(gen if same else live, open(os.path.join(BASE_DIR, name + ".json"), "w"), ensure_ascii=False, indent=1)
            print(name, "база = остання генерація" if same else "УВАГА: у HA інше, ніж остання генерація — база = панель у HA")
