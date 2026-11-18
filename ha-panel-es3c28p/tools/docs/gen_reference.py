#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Довідник панелі з джерел: docs/ДОВІДНИК.md — щоб опис функцій ніколи не розходився з прошивкою.

  python3 tools/docs/gen_reference.py          — зібрати довідник (сутності — з HA, якщо доступний, інакше з YAML)
  python3 tools/docs/gen_reference.py --no-ha  — лише з джерел, без звернення до HA

Розділи: сторінки екрана (esphome/components/pui/pui.h), дії для HA (api: actions у ha-panel.yaml), команди консолі
(usb_console on_command у ha-panel.yaml — те саме приймає дія ui_cmd і журнал по мережі), сутності в HA (з реєстру
HA: назва, id, вид, категорія; без HA — назви з YAML). Запускати після кожної зміни, що додає чи прибирає функцію."""
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ESP = os.path.join(ROOT, "esphome")
OUT = os.path.join(ROOT, "docs", "ДОВІДНИК.md")
HA_TOOLS = os.path.abspath(os.path.join(ROOT, "..", "homeassistant", "tools"))


def read(p):
    return open(p, encoding="utf-8").read()


def pages():
    """Сторінки з enum у pui.h і коментар біля кожної."""
    t = read(os.path.join(ESP, "components", "pui", "pui.h"))
    m = re.search(r"enum\s*:\s*int\s*\{(.*?)\};", t, re.S)
    rows = []
    for line in m.group(1).splitlines():
        for name, num in re.findall(r"(PG_[A-Z_]+)\s*=\s*(\d+)", line):
            c = line.split("//", 1)[1].strip() if "//" in line else ""
            rows.append((int(num), name, c))
    return rows


def actions():
    """Дії ESPHome API (у HA — служби esphome.<пристрій>_<дія>): назва, змінні, коментар перед нею."""
    lines = read(os.path.join(ESP, "ha-panel.yaml")).splitlines()
    out, start = [], None
    for i, l in enumerate(lines):
        if l.startswith("  actions:"):
            start = i
            continue
        if start is not None and re.match(r"^\S", l):
            break
        if start is not None:
            m = re.match(r"^    - action: (\w+)", l)
            if m:
                # коментарі над дією
                c, j = [], i - 1
                while j > start and lines[j].strip().startswith("#"):
                    c.insert(0, lines[j].strip().lstrip("#").strip())
                    j -= 1
                var, k = [], i + 1
                if k < len(lines) and lines[k].strip() == "variables:":
                    k += 1
                    while k < len(lines) and re.match(r"^        \w+: \w+", lines[k]):
                        var.append(lines[k].strip())
                        k += 1
                out.append((m.group(1), ", ".join(var), " ".join(c)))
    return out


def console():
    """Команди консолі: рядки умов у лямбді on_command (x == "…", sscanf(x.c_str(), "…"), x.rfind("…", 0) == 0)."""
    lines = read(os.path.join(ESP, "ha-panel.yaml")).splitlines()
    i0 = next(i for i, l in enumerate(lines) if l.startswith("usb_console:"))
    out, pending = [], []
    for l in lines[i0 + 1:]:
        if re.match(r"^\S", l):
            break
        s = l.strip()
        if s.startswith("//"):
            pending.append(s.lstrip("/").strip())
            continue
        pats = re.findall(r'x == "([^"]+)"', s) + re.findall(r'sscanf\(x\.c_str\(\), "([^"]+)"', s) + \
            [p + "…" for p in re.findall(r'x\.rfind\("([^"]+)", 0\) == 0', s)] + \
            [p + "…" for p in re.findall(r'starts_with\(x, "([^"]+)"\)', s)]
        if pats:
            c = s.split("//", 1)[1].strip() if "//" in s else ""
            note = " ".join(pending + ([c] if c else []))
            pats = [p.replace("%d", "N").replace("%f", "X").replace("%s", "…").replace("%u", "N") for p in pats]
            out.append((" · ".join(dict.fromkeys(pats)), note))
            pending = []
        elif s and not s.startswith(("else", "}", "{")):
            pending = []
    return out


def entities_from_ha():
    sys.path.insert(0, HA_TOOLS)
    import ha_ws  # noqa: E402
    ha = ha_ws.HA()
    devs = ha.call({"type": "config/device_registry/list"})["result"]
    dev = [d for d in devs if (d.get("name") or "").startswith("Панель HA")]
    if not dev:
        return None
    ents = [e for e in ha.call({"type": "config/entity_registry/list"})["result"] if e.get("device_id") == dev[0]["id"]]
    return dev[0], ents


def entities_from_yaml():
    """Без HA: назви сутностей із YAML (name: "…" у розділах switch/number/…), не internal."""
    out = []
    for f in sorted(os.listdir(ESP)):
        if not f.endswith(".yaml") or f.startswith("secrets"):
            continue
        dom = None
        for l in read(os.path.join(ESP, f)).splitlines():
            m = re.match(r"^([a-z_]+):\s*$", l)
            if m:
                dom = m.group(1)
            n = re.match(r'^\s+name:\s*"([^"]+)"', l)
            if n and dom in ("switch", "number", "select", "button", "sensor", "binary_sensor", "text_sensor", "text",
                             "light", "media_player", "update", "event"):
                out.append((dom, n.group(1), f))
    return out


CAT = {None: "", "config": "налаштування", "diagnostic": "діагностика"}
DOM = {"switch": "вимикач", "number": "число", "select": "вибір", "button": "кнопка", "sensor": "датчик",
       "binary_sensor": "так/ні", "text_sensor": "текст", "text": "текст (поле)", "light": "світло",
       "media_player": "плеєр", "update": "оновлення", "assist_satellite": "голосовий супутник", "event": "подія"}


def main():
    md = ["# Довідник панелі ES3C28P", "",
          "Згенеровано з джерел (`tools/docs/gen_reference.py`) — не правити вручну: усе, що тут, узято з прошивки",
          "й реєстру Home Assistant. Розповідь про функції — `docs/ФУНКЦІЇ.md`.", ""]
    md += ["## Сторінки екрана", "", "| № | Ім'я в коді | Що це |", "|---|---|---|"]
    for num, name, c in pages():
        md.append("| %d | `%s` | %s |" % (num, name, c))
    md += ["", "Сторінки 3, 5–7 — вікна меню «Налаштування» (Wi-Fi, пароль, «Про пристрій»), їх малює компонент m2menu.", ""]
    md += ["## Дії для Home Assistant", "",
           "У HA це служби `esphome.ha_panel_<дія>` (пристрій «Панель HA»). Викликати — Інструменти розробника → Дії,",
           "автоматизації, скрипти; із комп'ютера — `homeassistant/tools/ha_ws.py`.", "",
           "| Дія | Змінні | Що робить |", "|---|---|---|"]
    for name, var, c in actions():
        md.append("| `%s` | %s | %s |" % (name, var.replace("|", "/") or "—", c.replace("|", "/")))
    md += ["", "## Команди консолі", "",
           "Приймаються з USB (115200, будь-який термінал порту), дією HA `ui_cmd` (`cmd: \"…\"`) і з журналу по мережі.",
           "`N` — ціле число, `X` — дробове.", "", "| Команда | Що робить |", "|---|---|"]
    for pat, note in console():
        md.append("| `%s` | %s |" % (pat.replace("|", "/"), note.replace("|", "/")))
    ents = None if "--no-ha" in sys.argv else entities_from_ha_safe()
    md += ["", "## Сутності в Home Assistant", ""]
    if ents:
        dev, lst = ents
        md += ["Пристрій «%s», прошивка %s. Назва — як у HA (зі змінами власника), у дужках — назва з прошивки." % (dev["name"], dev.get("sw_version")),
               "Категорія «налаштування» — на картці пристрою в розділі «Конфігурація», «діагностика» — у «Діагностиці».", "",
               "| Вид | Назва | Сутність | Категорія |", "|---|---|---|---|"]
        for e in sorted(lst, key=lambda e: (e["entity_id"].split(".")[0], e["entity_id"])):
            d = e["entity_id"].split(".")[0]
            name = e.get("name") or e.get("original_name") or ""
            if e.get("name") and e.get("original_name") and e["name"] != e["original_name"]:
                name = "%s (%s)" % (e["name"], e["original_name"])
            dis = " · вимкнено" if e.get("disabled_by") else ""
            md.append("| %s | %s | `%s` | %s%s |" % (DOM.get(d, d), name.replace("|", "/"), e["entity_id"], CAT.get(e.get("entity_category"), ""), dis))
        md.append("")
        md.append("Усього: %d сутностей." % len(lst))
    else:
        md += ["(HA недоступний — назви з YAML)", "", "| Вид | Назва | Файл |", "|---|---|---|"]
        for d, n, f in entities_from_yaml():
            md.append("| %s | %s | `%s` |" % (DOM.get(d, d), n, f))
    open(OUT, "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("записано", OUT, "—", len(md), "рядків")


def entities_from_ha_safe():
    try:
        return entities_from_ha()
    except Exception as e:  # HA недоступний чи немає токена — довідник однаково збирається
        print("HA недоступний (%s) — сутності з YAML" % e)
        return None


if __name__ == "__main__":
    main()
