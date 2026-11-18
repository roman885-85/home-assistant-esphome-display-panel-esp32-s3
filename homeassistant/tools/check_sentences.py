#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка варіантів голосових фраз (hassil): синтаксис, розгортання, колізії між командами.
  .venv-whisper/bin/python tools/check_sentences.py voice_rec/variants_X.json [ще файли…]
Файл: {"voice_id": {"ru": ["…"], "uk": ["…"]}}; «<N>» — місце числа. Друкує помилки; код виходу 1, якщо є синтаксичні помилки."""
import json
import os
import re
import sys

try:
    from hassil.expression import Sequence, Alternative, Group, TextChunk, ListReference, RuleReference
    from hassil.parse_expression import parse_sentence
except Exception as e:  # noqa: BLE001
    print("hassil недоступний:", e); sys.exit(2)

MAX_EXPAND = 400


def expand(exp):
    """усі текстові розгортання (обмежено)"""
    if isinstance(exp, TextChunk):
        return [exp.text]
    if isinstance(exp, Alternative) or (isinstance(exp, Group) and getattr(exp, "is_alternative", False)):
        out = []
        for it in exp.items:
            out += expand(it)
            if len(out) > MAX_EXPAND: break
        return out
    if isinstance(exp, (Sequence, Group)):
        outs = [""]
        for it in exp.items:
            parts = expand(it)
            outs = [a + b for a in outs for b in parts][:MAX_EXPAND]
        return outs
    return ["<?>"]


def norm(s):
    return re.sub(r"\s+", " ", s).strip().lower()


def main():
    files = sys.argv[1:]
    seen = {}   # розгорнуте речення → (id, lang)
    bad = 0
    catalog = {}
    cat_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "voice_rec", "catalog_now.json")
    if os.path.exists(cat_path):
        catalog = json.load(open(cat_path, encoding="utf-8"))
        for aid, v in catalog.items():
            for c in v["commands"]:
                try:
                    for x in expand(parse_sentence(c.replace("<N>", "5")).expression): seen.setdefault(norm(x), (aid, "catalog"))
                except Exception:
                    pass
    total = 0
    for f in files:
        data = json.load(open(f, encoding="utf-8"))
        for aid, langs in data.items():
            for lang, sents in langs.items():
                for s in sents:
                    total += 1
                    if "{" in s or "}" in s:
                        print("ПОМИЛКА %s/%s: слоти {} не підтримуються: %s" % (aid, lang, s)); bad += 1; continue
                    try:
                        exp = parse_sentence(s.replace("<N>", "5")).expression
                    except Exception as e:  # noqa: BLE001
                        print("ПОМИЛКА %s/%s: %s — %s" % (aid, lang, s, str(e)[:80])); bad += 1; continue
                    for x in expand(exp):
                        k = norm(x)
                        if not k: print("ПОМИЛКА %s/%s: порожнє розгортання: %s" % (aid, lang, s)); bad += 1; break
                        if len(k.split()) > 10: print("УВАГА %s/%s: довге (>10 слів): %s" % (aid, lang, x))
                        prev = seen.get(k)
                        if prev and prev[0] != aid:
                            print("КОЛІЗІЯ: «%s» — %s і %s" % (x, prev[0], aid))
                        else:
                            seen.setdefault(k, (aid, lang))
    print("перевірено речень:", total, "| помилок:", bad)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
