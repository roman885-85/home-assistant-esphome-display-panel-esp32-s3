#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Розташування секцій на сторінках HA (власник 08.11 ~20:10: «в ha поправь расположения панелей на всех страницах»).

Вид «секції» HA ставить секції рядами: секції одного ряду починаються на одній висоті, наступний ряд — після найвищої.
Тому поруч мали стояти секції схожої висоти, а широкі (графіки, кнопки запуску) — на всю ширину (column_span 2: плитки
всередині стають по 4 в ряд, графіки — поруч). Замір висот (1440 px, 08.11 20:30) — у ЖУРНАЛ.md. Порядок секцій
dash_safe лишає власника, тож розташування пишеться в живу панель цим інструментом (і в базу dash_safe), а генератор
build_dashboard.py лише додає/міняє вміст. Секції — за заголовком; не згадані лишаються в кінці в тому ж порядку.
  dash_layout.py [--dry]"""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# (панель, шлях виду) → [(заголовок, ширина у колонках)] — порядок на телефоні той самий (важливе вище)
LAYOUT = {
    (None, "energiia"): [("Енергія зараз", 2), ("Батарея", 1), ("Інвертор Anenji 4200", 1), ("Мережа та тривоги", 2),
                         ("Графіки батареї", 2), ("BMS", 1), ("Налаштування BMS", 1)],
    (None, "invertor"): [("Стан інвертора", 1), ("Вихід інвертора", 1), ("Режими роботи", 1), ("Заряд батареї", 1),
                         ("Захист батареї", 1), ("Небезпечні налаштування", 1), ("Екран і звук", 1), ("Сервіс", 1)],
    (None, "dim"): [("Коридор", 1), ("Телевізор", 1), ("Годинник і таймер", 2), ("Електрика", 2), ("Пральна машина", 1),
                    ("Запуск прання", 1), ("Витрати", 2), ("Варильна поверхня Haier", 2), ("Запуск на плиті", 2)],
    (None, "systema"): [("Сповіщення", 1), ("Роутер і плати", 1), ("NAS", 1), ("Оновлення", 1), ("Сервер Home Assistant", 1),
                        ("Резервні копії", 1), ("Telegram-бот", 2)],
    ("dashboard-unknown", "plyta"): [("Варильна поверхня Haier", 2), ("Запуск на плиті", 2)],
    # замір 08.11 21:10: Екран 841 | Голос 1006, Світлодіод 705 | Звук 636, Онлайн-помічник 814 | Прошивка 717
    (None, "panel"): [("Екран", 1), ("Голос", 1), ("Світлодіод", 1), ("Звук", 1), ("Онлайн-помічник", 1), ("Прошивка панелі", 1),
                      ("Зв'язок і стан", 2)],
    # ряди по три — схожої висоти (замір 08.11: 674/537/533, 472/371/371, 292/227), журнал — на всю ширину
    ("dashboard-notify", "spovishchennia"): [("Як і коли", 3), ("Світло й автомат", 1), ("Система", 1),
                                             ("Батарея", 1), ("Пральна машина", 1), ("Плита", 1), ("Інвертор", 1), ("Тривоги", 1),
                                             ("Telegram-бот", 3), ("Останні сповіщення (3 доби)", 3)],
}
BASE = {None: "ogliad", "dashboard-notify": "spovishchennia", "dashboard-washmashine": "pralna", "dashboard-unknown": "kukhnia"}


def heading(s):
    return next((c.get("heading") for c in s.get("cards", []) if c.get("type") == "heading"), None)


def widen_cards(s):
    """У секції на кілька колонок картки «на всю ширину» (графіки, кнопки, вибори) — на одну колонку (12 з 24/36): так
    вони стають поруч; у звичайній секції 12 — та сама повна ширина. Описи (markdown) і заголовки — на всю ширину."""
    for c in s.get("cards", []):
        g = c.get("grid_options")
        if isinstance(g, dict) and g.get("columns") == "full" and c.get("type") not in ("markdown", "heading"):
            g["columns"] = 12


def apply(cfg, path, order):
    v = next((v for v in cfg["views"] if v.get("path") == path), None)
    if v is None:
        return "немає виду " + path
    secs = v.get("sections", [])
    by = {}
    for s in secs:
        by.setdefault(heading(s), []).append(s)
    new, used = [], set()
    for h, span in order:
        if by.get(h):
            s = by[h].pop(0)
            if span > 1:
                s["column_span"] = span
                widen_cards(s)
            else:
                s.pop("column_span", None)
            new.append(s)
            used.add(id(s))
    rest = [s for s in secs if id(s) not in used]
    v["sections"] = new + rest
    return "%s: %d за списком, %d решта" % (path, len(new), len(rest))


def layout_page(cfg, url):
    """Для build_dashboard.py: те саме розташування в згенерованій панелі (щоб злиття dash_safe не бачило різниці)."""
    for (u, path), order in LAYOUT.items():
        if u == url:
            apply(cfg, path, order)
    return cfg


def main():
    ha = HA()
    dry = "--dry" in sys.argv
    for url in sorted({k[0] for k in LAYOUT}, key=lambda x: x or ""):
        msg = {"type": "lovelace/config"}
        if url:
            msg["url_path"] = url
        cfg = ha.call(msg)["result"]
        os.makedirs(os.path.join(ROOT, "dashboards/backup"), exist_ok=True)
        json.dump(cfg, open(os.path.join(ROOT, "dashboards/backup/%s-before-layout.json" % BASE[url]), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        new = copy.deepcopy(cfg)
        for (u, path), order in LAYOUT.items():
            if u == url:
                print(BASE[url], apply(new, path, order))
        if dry or new == cfg:
            continue
        save = {"type": "lovelace/config/save", "config": new}
        if url:
            save["url_path"] = url
        r = ha.call(save)
        print("  збережено:", r.get("success"), r.get("error") or "")



if __name__ == "__main__":
    main()
