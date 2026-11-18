#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Довідник Home Assistant цього дому з джерел: docs/ДОВІДНИК.md — щоб опис ніколи не розходився з налаштуваннями.

  python3 tools/docs/gen_reference.py

Розділи: сповіщення (довідник NOTIFY_GROUPS з tools/mk_automations.py — коли спрацьовує і що каже), інші
автоматизації, голосові команди (tools/mk_voice.py — українські фрази), свої інтеграції (custom_components: версія,
служби з services.yaml), панелі (dashboards/*.json — вкладки), шаблонні датчики (templates/*.j2 — перший рядок
коментаря) та інструменти (tools/*.py — перший рядок опису). HA для цього не потрібен — лише файли репозиторію."""
import ast
import importlib.util
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TOOLS = os.path.join(ROOT, "tools")
OUT = os.path.join(ROOT, "docs", "ДОВІДНИК.md")
sys.path.insert(0, TOOLS)


def esc(s):
    return (s or "").replace("|", "/").replace("\n", " ").strip()


def load_automations():
    spec = importlib.util.spec_from_file_location("mk_automations", os.path.join(TOOLS, "mk_automations.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)   # лише будує список A; викладає в HA тільки при запуску як скрипта
    return m


def voice_commands():
    """auto(id, назва, фрази_рос + uk(фрази_укр…), відповідь…) — назва й українські фрази (числа — «N»)."""
    src = open(os.path.join(TOOLS, "mk_voice.py"), encoding="utf-8").read()
    tree = ast.parse(src)

    def val(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            return n.value
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            a, b = val(n.left), val(n.right)
            return None if a is None or b is None else a + b
        if isinstance(n, ast.Name):
            return "N"
        return None
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "auto" and len(node.args) >= 3:
            cid, title = val(node.args[0]), val(node.args[1])
            phrases = []
            for sub in ast.walk(node.args[2]):
                if isinstance(sub, ast.Call) and getattr(sub.func, "id", None) == "uk":
                    phrases += [p.replace("<NF>", "N").replace("<N>", "N") for p in (val(a) for a in sub.args) if p]
            if cid and title and cid != "N" and title != "N":   # виклики з іменами змінних (у допоміжних функціях) — пропустити
                out.append((cid, title, phrases))
    return out


def integrations():
    base = os.path.join(ROOT, "custom_components")
    out = []
    for d in sorted(os.listdir(base)):
        man = os.path.join(base, d, "manifest.json")
        if not os.path.exists(man):
            continue
        mf = json.load(open(man, encoding="utf-8"))
        services = []
        sv = os.path.join(base, d, "services.yaml")
        if os.path.exists(sv):
            cur = None
            for line in open(sv, encoding="utf-8"):
                m = re.match(r"^([a-z0-9_]+):\s*$", line)
                if m:
                    cur = m.group(1)
                    services.append([cur, ""])
                    continue
                m = re.match(r"^  (name|description):\s*(.+)$", line)
                if m and cur and not services[-1][1]:
                    services[-1][1] = m.group(2).strip().strip('"')
        out.append((d, mf.get("name", d), mf.get("version", ""), services))
    return out


def dashboards():
    out = []
    for f in sorted(os.listdir(os.path.join(ROOT, "dashboards"))):
        if not f.endswith(".json") or f.endswith(".gen.json"):
            continue
        try:
            cfg = json.load(open(os.path.join(ROOT, "dashboards", f), encoding="utf-8"))
        except Exception:
            continue
        cfg = cfg.get("config", cfg)
        views = [(v.get("title") or "", v.get("path") or "") for v in cfg.get("views", []) if isinstance(v, dict)]
        if views:
            out.append((f, views))
    return out


def first_comment(path):
    t = open(path, encoding="utf-8").read()
    m = re.search(r"\{#-?\s*(.*?)(?:-?#\})", t, re.S)
    if not m:
        return ""
    s = " ".join(m.group(1).split())
    return (s[:220] + "…") if len(s) > 220 else s


def tool_doc(path):
    try:
        tree = ast.parse(open(path, encoding="utf-8").read())
        d = ast.get_docstring(tree) or ""
    except Exception:
        d = ""
    if not d:
        for line in open(path, encoding="utf-8"):
            if line.startswith("#") and not line.startswith(("#!", "# -*-")):
                d = line.lstrip("# ").strip()
                break
    d = " ".join(d.split())
    return (d[:200] + "…") if len(d) > 200 else d


def main():
    M = load_automations()
    md = ["# Довідник Home Assistant дому", "",
          "Згенеровано з файлів репозиторію (`tools/docs/gen_reference.py`) — не правити вручну. Розповідь про систему —",
          "`docs/АРХІТЕКТУРА.md`, як відновити — `docs/ВІДНОВЛЕННЯ.md`.", ""]
    # ---- сповіщення
    md += ["## Сповіщення", "",
           "Кожне — окрема автоматизація (вимикач виду), розділ — `input_boolean.<id розділу>`. Голосом — на панелі в години",
           "озвучки, текстом — у Telegram (`script.notify_send`). Налаштування — сторінка HA «Сповіщення».", ""]
    notif_ids = set()
    for gid, gname, _icon, items in M.NOTIFY_GROUPS:
        md += ["### %s (`input_boolean.%s`)" % (gname, gid), "", "| Сповіщення | Коли | Що каже | id |", "|---|---|---|---|"]
        for it in items:
            aid, title, _ic, when, what = it[:5]
            notif_ids.add(aid)
            md.append("| %s | %s | %s | `%s` |" % (esc(title), esc(when), esc(what), aid))
        md.append("")
    # ---- інші автоматизації
    md += ["## Інші автоматизації", "", "| id | Назва |", "|---|---|"]
    for a in M.A:
        if a["id"] not in notif_ids:
            md.append("| `%s` | %s |" % (a["id"], esc(a.get("alias"))))
    md.append("")
    # ---- голосові команди
    vc = voice_commands()
    md += ["## Голосові команди", "",
           "Українські фрази (є й російські — розпізнавання Speech-to-Phrase навчене на обох). У квадратних дужках —",
           "необов'язкові слова, `(а/б)` — один із варіантів, `N` — число словами. Усього команд: %d." % len(vc), "",
           "| Команда | Як сказати (приклади) |", "|---|---|"]
    for cid, title, phrases in vc:
        md.append("| %s | %s |" % (esc(title.replace("Голос: ", "")), esc("; ".join("«%s»" % p for p in phrases[:4]))))
    md.append("")
    # ---- свої інтеграції
    md += ["## Свої інтеграції (custom_components)", ""]
    for d, name, ver, services in integrations():
        md += ["### %s — `%s` %s" % (name, d, ver), ""]
        if services:
            md += ["| Служба | Що робить |", "|---|---|"] + ["| `%s.%s` | %s |" % (d, s, esc(n)) for s, n in services]
        else:
            md.append("Служб немає.")
        md.append("")
    # ---- панелі
    md += ["## Панелі (dashboards)", ""]
    for f, views in dashboards():
        md.append("- `%s`: " % f + ", ".join("«%s»" % t if not p else "«%s» (`%s`)" % (t, p) for t, p in views))
    md.append("")
    # ---- шаблони
    md += ["## Шаблонні датчики (templates/*.j2)", "", "| Файл | Що рахує |", "|---|---|"]
    for f in sorted(os.listdir(os.path.join(ROOT, "templates"))):
        p = os.path.join(ROOT, "templates", f)
        if f.endswith(".j2") and os.path.isfile(p):
            md.append("| `%s` | %s |" % (f, esc(first_comment(p))))
    md.append("")
    # ---- інструменти
    md += ["## Інструменти (tools/*.py)", "",
           "Запуск з кореня репозиторію; на macOS — `/usr/bin/python3` (доступ до локальної мережі), деінде — `python3`.", "",
           "| Інструмент | Що робить |", "|---|---|"]
    for f in sorted(os.listdir(TOOLS)):
        if f.endswith(".py"):
            md.append("| `%s` | %s |" % (f, esc(tool_doc(os.path.join(TOOLS, f)))))
    open(OUT, "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("записано", OUT, "—", len(md), "рядків")


if __name__ == "__main__":
    main()
