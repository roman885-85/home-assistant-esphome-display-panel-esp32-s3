#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Незалежна перевірка перекладу коментарів C/C++ лексером clang (доповнює comments.py verify).

  clang_check.py ПЕРЕКЛАД.json [--worktree]   — без --worktree переклад підставляється в пам'яті до HEAD

Лексеми коду (без коментарів і пробілів) у HEAD і в новому тексті мають збігатися, а кожне місце перекладу в HEAD має
складатися лише з лексем-коментарів clang (і пробілів між ними). Потрібен clang (на macOS — з Command Line Tools).
Додано 18.11.2026: власний розбір у comments.py збивався на сирих рядках великого httplib.h — clang їх розуміє точно."""
import json, os, re, subprocess, sys

import atexit, shutil, tempfile
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
# вивід лексера — у тимчасову теку, яку прибираємо після перевірки (диск у власника майже повний)
OUT = tempfile.mkdtemp(prefix='clang_check_')
atexit.register(shutil.rmtree, OUT, True)
REC = re.compile(r"^(\w+) '(.*?)'\t(.*?)\tLoc=<([^<>]*?):(\d+):(\d+)>$", re.S | re.M)


def raw_tokens(text, tag):
    # той самий шлях для HEAD і нового тексту — щоб нічого, залежного від шляху, не відрізнялось
    p = os.path.join(OUT, 'lex_input.h')
    with open(p, 'w', encoding='utf-8') as fh:
        fh.write(text)
    r = subprocess.run(['clang', '-cc1', '-x', 'c++', '-dump-raw-tokens', p], capture_output=True)
    out = r.stdout.decode('utf-8') + r.stderr.decode('utf-8')
    with open(os.path.join(OUT, tag + '.tokens'), 'w', encoding='utf-8') as fh:
        fh.write(out)
    toks = [(m.group(1), m.group(2), int(m.group(5)), int(m.group(6))) for m in REC.finditer(out)]
    if len(toks) != out.count('\tLoc=<' + p + ':'):
        raise SystemExit('%s: розібрано %d записів, а у виводі %d' % (tag, len(toks), out.count('\tLoc=<' + p + ':')))
    return toks


def main():
    items = json.load(open(sys.argv[1], encoding='utf-8'))
    worktree = '--worktree' in sys.argv
    files = sorted({x['f'] for x in items if x['f'].endswith(('.h', '.cpp', '.c', '.hpp', '.cc'))})
    bad = 0
    for f in files:
        head = subprocess.run(['git', 'show', 'HEAD:' + f], cwd=REPO, capture_output=True).stdout.decode('utf-8')
        if worktree:
            new = open(os.path.join(REPO, f), encoding='utf-8').read()
        else:
            new = head
            for x in sorted([x for x in items if x['f'] == f and x['new'] and x['new'] != x['orig']], key=lambda x: -x['s']):
                assert new[x['s']:x['e']] == x['orig'], (f, x['id'])
                new = new[:x['s']] + x['new'] + new[x['e']:]
        name = f.replace('/', '__')
        th = raw_tokens(head, 'head__' + name)
        tn = raw_tokens(new, 'new__' + name)

        def code(ts):
            return [(k, t) for k, t, _, _ in ts if k != 'comment' and not (k == 'unknown' and t.strip() == '')]

        ch, cn = code(th), code(tn)
        same = ch == cn
        # місця перекладу в HEAD мають бути лише коментарями
        hb = head.encode('utf-8')
        line_start = [0]
        for i, b in enumerate(hb):
            if b == 10:
                line_start.append(i + 1)
        tok_spans = []  # (початковий байт, кінцевий байт, вид, текст)
        for k, t, ln, col in th:
            sb = line_start[ln - 1] + col - 1
            tok_spans.append((sb, sb + len(t.encode('utf-8')), k, t))
        span_bad = 0
        for x in items:
            if x['f'] != f:
                continue
            sb = len(head[:x['s']].encode('utf-8'))
            eb = len(head[:x['e']].encode('utf-8'))
            inside = [ts for ts in tok_spans if ts[1] > sb and ts[0] < eb]
            ok = inside and inside[0][0] == sb and inside[-1][1] == eb and all(
                k == 'comment' or (k == 'unknown' and t.strip() == '') for _, _, k, t in inside)
            if not ok:
                span_bad += 1
                print('  запис %d (%s) за clang — не лише коментар: %r' % (
                    x['id'], f.split('/')[-1], [(k, t[:30]) for _, _, k, t in inside][:4]))
        print('%s: лексем %d/%d, код однаковий: %s, місць не-коментарів: %d' % (
            f.split('/')[-1], len(th), len(tn), same, span_bad))
        if not same:
            k = next((j for j, (a, b) in enumerate(zip(ch, cn)) if a != b), min(len(ch), len(cn)))
            print('  перша відмінність на лексемі коду %d: %r проти %r' % (k, ch[k:k + 3], cn[k:k + 3]))
        bad += (not same) + span_bad
    print('clang_check: проблем %d' % bad)
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
