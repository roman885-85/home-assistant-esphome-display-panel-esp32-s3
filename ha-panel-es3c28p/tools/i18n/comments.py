#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Переклад коментарів у коді без зміни самого коду (C/C++, Python).

  comments.py extract ФАЙЛ… > коментарі.json   — коментарі лише латиницею (без кирилиці), що потребують перекладу
  comments.py apply переклад.json             — підставити переклади (кожен запис: f, s, e, orig, new)
  comments.py verify ФАЙЛ…                    — код без коментарів (і без docstring у Python) збігається з git HEAD

Навіщо: 18.11.2026 власник попросив «комментарии на украинском в коде программ», зокрема в доопрацьованих копіях
компонентів ESPHome (≈2 200 рядків англійською). Перекладається лише текст коментаря; позначки //, /* */, #, лапки
docstring і відступи лишаються. Рядки ліцензій (Copyright, License, SPDX…) не чіпаються — їх треба зберігати дослівно.
Перевірка verify порівнює потоки лексем коду до й після — будь-яка випадкова зміна коду її провалить.
"""
import ast, io, json, os, re, subprocess, sys, tokenize

CYR = re.compile(r"[А-Яа-яІіЇїЄєҐґ]")
LAT = re.compile(r"[A-Za-z]{3,}")
LICENSE = re.compile(r"Copyright|License|LICENSE|SPDX|All rights reserved|Permission is hereby granted|"
                     r"THE SOFTWARE IS PROVIDED|WITHOUT WARRANTY|Licensed under", re.I)


# ---------- C / C++ ----------

def c_scan(src):
    """Повертає (коментарі, код без коментарів). Коментар — (початок, кінець, текст разом із позначками).
    Враховує рядки "…", символи '…', сирі рядки R"роздільник(…)роздільник" і роздільники розрядів 1'000."""
    out, code = [], []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            j = src.find("\n", i)
            j = n if j < 0 else j
            # продовження рядка зворотною скісною рискою подовжує й коментар
            while j > 0 and src[j - 1] == "\\" and j < n:
                k = src.find("\n", j + 1)
                j = n if k < 0 else k
            out.append((i, j, src[i:j]))
            code.append(" ")
            i = j
        elif c == "/" and i + 1 < n and src[i + 1] == "*":
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append((i, j, src[i:j]))
            code.append(" ")
            i = j
        elif c == "R" and i + 1 < n and src[i + 1] == '"' and (i == 0 or not (src[i - 1].isalnum() or src[i - 1] == "_")):
            m = re.match(r'R"([^ ()\\\t\n]{0,16})\(', src[i:])
            if m:
                end = src.find(")" + m.group(1) + '"', i + m.end())
                end = n if end < 0 else end + len(m.group(1)) + 2
                code.append(src[i:end])
                i = end
            else:
                code.append(c)
                i += 1
        elif c == '"' or (c == "'" and not (i > 0 and src[i - 1].isalnum() and i + 1 < n and src[i + 1].isalnum())):
            q, j = c, i + 1
            while j < n and src[j] != q:
                j += 2 if src[j] == "\\" else 1
                if j < n and src[j] == "\n" and q == "'":  # не символ — апостроф у тексті поза кодом
                    break
            j = min(j + 1, n)
            code.append(src[i:j])
            i = j
        else:
            code.append(c)
            i += 1
    return out, "".join(code)


def c_code_tokens(src):
    _, code = c_scan(src)
    return re.findall(r'R"[^ ()\\\t\n]{0,16}\(.*?\)[^ ()\\\t\n]{0,16}"|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|\w+|[^\s\w]', code, re.S)


# ---------- Python ----------

def py_docstrings(src):
    """Docstring модулів, класів і функцій: (початок, кінець) у символах."""
    tree = ast.parse(src)
    lines = src.splitlines(keepends=True)
    starts = [0]
    for ln in lines:
        starts.append(starts[-1] + len(ln))

    def off(lineno, col_bytes):
        line = lines[lineno - 1]
        return starts[lineno - 1] + len(line.encode("utf-8")[:col_bytes].decode("utf-8", "ignore"))
    res = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                v = first.value
                res.append((off(v.lineno, v.col_offset), off(v.end_lineno, v.end_col_offset)))
    return res


def py_scan(src):
    out = []
    lines = src.splitlines(keepends=True)
    starts = [0]
    for ln in lines:
        starts.append(starts[-1] + len(ln))
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            s = starts[tok.start[0] - 1] + tok.start[1]
            e = starts[tok.end[0] - 1] + tok.end[1]
            out.append((s, e, src[s:e]))
    for s, e in py_docstrings(src):
        out.append((s, e, src[s:e]))
    return sorted(out)


def py_code_dump(src):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                first.value.value = ""
    return ast.dump(tree, include_attributes=False)


# ---------- спільне ----------

def kind(path):
    if path.endswith((".c", ".cpp", ".h", ".hpp", ".cc", ".ino")):
        return "c"
    if path.endswith(".py"):
        return "py"
    return None


def needs(text):
    return bool(LAT.search(text)) and not CYR.search(text) and not LICENSE.search(text)


def extract(paths):
    items = []
    for p in paths:
        k = kind(p)
        if not k:
            continue
        src = open(p, encoding="utf-8").read()
        found = c_scan(src)[0] if k == "c" else py_scan(src)
        # сусідні повнорядкові коментарі // або # — однією групою (для перекладу потрібен зв'язний текст)
        groups = []
        for s, e, t in found:
            line_start = src.rfind("\n", 0, s) + 1
            full_line = src[line_start:s].strip() == ""
            single = t.startswith(("//", "#"))
            if groups and full_line and single and groups[-1]["full"] and groups[-1]["single"] \
                    and src[groups[-1]["e"]:s].count("\n") == 1 and src[groups[-1]["e"]:s].strip() == "" \
                    and src[line_start:s] == groups[-1]["indent"]:
                groups[-1]["e"] = e
                continue
            groups.append({"s": s, "e": e, "full": full_line, "single": single, "indent": src[line_start:s]})
        for g in groups:
            orig = src[g["s"]:g["e"]]
            if needs(orig):
                items.append({"f": p, "s": g["s"], "e": g["e"], "orig": orig, "new": ""})
    return items


def apply(items):
    by = {}
    for it in items:
        if it.get("new") and it["new"] != it["orig"]:
            by.setdefault(it["f"], []).append(it)
    for p, lst in by.items():
        src = open(p, encoding="utf-8").read()
        for it in sorted(lst, key=lambda x: -x["s"]):
            if src[it["s"]:it["e"]] != it["orig"]:
                sys.exit("%s: текст на місці %d змінився — витягніть коментарі заново" % (p, it["s"]))
            src = src[:it["s"]] + it["new"] + src[it["e"]:]
        open(p, "w", encoding="utf-8").write(src)
        print("%s: %d коментарів" % (p, len(lst)))


def head_text(p):
    """Вміст файлу в останньому коміті (шлях — відносно кореня репозиторію, де лежить файл)."""
    d = os.path.dirname(os.path.abspath(p))
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, cwd=d).stdout.strip()
    rel = os.path.relpath(os.path.abspath(p), top)
    r = subprocess.run(["git", "show", "HEAD:" + rel], capture_output=True, cwd=top)
    return r.stdout.decode("utf-8") if r.returncode == 0 else None


def verify(paths):
    bad = 0
    for p in paths:
        k = kind(p)
        old = head_text(p)
        if not k or old is None:
            continue
        new = open(p, encoding="utf-8").read()
        if k == "c":
            same = c_code_tokens(old) == c_code_tokens(new)
        else:
            same = py_code_dump(old) == py_code_dump(new)
        if not same:
            bad += 1
            print("КОД ЗМІНИВСЯ: " + p)
    print("перевірено %d файлів, зі зміненим кодом: %d" % (len(paths), bad))
    return bad == 0


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "extract":
        json.dump(extract(args), sys.stdout, ensure_ascii=False, indent=1)
    elif cmd == "apply":
        apply(json.load(open(args[0], encoding="utf-8")))
    elif cmd == "verify":
        sys.exit(0 if verify(args) else 1)
