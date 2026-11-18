#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Документація в PDF зі знімками: Markdown → HTML (картинки вкладено всередину) → Chrome без вікна → PDF.

  mk_docs_pdf.py --each ФАЙЛ.md …                      — PDF поруч із кожним .md
  mk_docs_pdf.py --out ЗАГАЛЬНИЙ.pdf --title "Назва" ФАЙЛ.md …   — один PDF: титул, зміст, усі документи підряд

Потрібні: Python з пакетом markdown-it-py (є в .venv панелі; інакше pip install markdown-it-py) і Google Chrome
(macOS — /Applications/…, Linux — google-chrome / chromium, Windows — chrome.exe; шлях можна дати змінною CHROME).
Власник 13.10.2026: «доки в pdf» — документацію здавати і в PDF: один загальний файл зі змістом і частини окремо.
Посилання між документами в загальному PDF ведуть на розділи всередині нього; закладки PDF — із заголовків."""
import base64
import html
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile

from markdown_it import MarkdownIt

CSS = """
@page { size: A4; margin: 14mm 13mm; }
body { font-family: -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; font-size: 10pt; color: #111; line-height: 1.38; }
h1 { font-size: 17pt; margin: 0 0 8pt; } h2 { font-size: 13.5pt; margin: 16pt 0 6pt; border-bottom: 1px solid #ddd; }
h3 { font-size: 11.5pt; margin: 12pt 0 4pt; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0; page-break-inside: auto; }
tr { page-break-inside: avoid; } th, td { border: 1px solid #bbb; padding: 3pt 5pt; vertical-align: top; text-align: left; }
th { background: #eee; } code { font-family: Menlo, Consolas, monospace; font-size: 8.6pt; background: #f2f2f2; padding: 0 2pt; }
pre { background: #f4f4f4; border: 1px solid #ddd; padding: 6pt; font-size: 8.4pt; white-space: pre-wrap; word-break: break-word; }
pre code { background: none; padding: 0; } blockquote { border-left: 3px solid #e0a000; margin: 6pt 0; padding: 2pt 8pt; background: #fff8e6; }
img { max-width: 100%; height: auto; } td img { max-width: 100%; } a { color: #0b5cad; text-decoration: none; }
.doc { page-break-before: always; } .title { text-align: center; margin-top: 70mm; } .title h1 { font-size: 26pt; }
.toc li { margin: 2pt 0; } .src { color: #888; font-size: 8pt; }
"""


def chrome():
    if os.environ.get("CHROME"):
        return os.environ["CHROME"]
    for c in ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "google-chrome", "chromium",
              "chromium-browser", r"C:\Program Files\Google\Chrome\Application\chrome.exe"]:
        if os.path.exists(c) or shutil.which(c):
            return c
    sys.exit("не знайдено Google Chrome — задайте шлях змінною CHROME")


def slug(text):
    s = re.sub(r"[^\w\s-]", "", text.lower(), flags=re.U).strip()
    return re.sub(r"[\s]+", "-", s)


def render(md_path, doc_id=None, docs=None):
    """HTML одного документа: картинки — data:, якорі заголовків як на GitHub; doc_id — префікс якорів у загальному PDF."""
    base = os.path.dirname(os.path.abspath(md_path))
    src = open(md_path, encoding="utf-8").read()
    md = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table").enable("strikethrough")
    out = md.render(src)

    def img(m):
        path = html.unescape(m.group(1))
        full = os.path.normpath(os.path.join(base, path))
        if not os.path.exists(full):
            return m.group(0)
        mime = mimetypes.guess_type(full)[0] or "image/png"
        data = base64.b64encode(open(full, "rb").read()).decode()
        return 'src="data:%s;base64,%s"' % (mime, data)
    out = re.sub(r'src="([^"]+)"', img, out)

    def head(m):
        level, inner = m.group(1), m.group(2)
        text = re.sub(r"<[^>]+>", "", html.unescape(inner))
        a = slug(text)
        return '<h%s id="%s">%s</h%s>' % (level, (doc_id + "--" + a) if doc_id else a, inner, level)
    out = re.sub(r"<h([1-6])>(.*?)</h\1>", head, out)
    if docs is not None:
        # посилання на інші документи комплекту → на їхні розділи в цьому ж PDF
        def link(m):
            href = html.unescape(m.group(1))
            path, _, frag = href.partition("#")
            target = os.path.normpath(os.path.join(base, path)) if path else os.path.abspath(md_path)
            if target in docs:
                did = docs[target]
                return 'href="#%s"' % (did + "--" + frag if frag else did)
            return m.group(0)
        out = re.sub(r'href="([^"]+)"', link, out)
    return out


def print_pdf(html_text, pdf_path):
    tmp = tempfile.mkdtemp()
    h = os.path.join(tmp, "doc.html")
    open(h, "w", encoding="utf-8").write(html_text)
    subprocess.run([chrome(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    "--generate-pdf-document-outline", "--print-to-pdf=" + os.path.abspath(pdf_path),
                    "file://" + h], capture_output=True, timeout=300)
    shutil.rmtree(tmp, ignore_errors=True)
    print("%s: %d КБ" % (pdf_path, os.path.getsize(pdf_path) // 1024))


def page(title, body):
    return ('<!doctype html><html lang="uk"><head><meta charset="utf-8"><title>%s</title><style>%s</style></head>'
            '<body>%s</body></html>' % (html.escape(title), CSS, body))


def main():
    args = sys.argv[1:]
    out = args[args.index("--out") + 1] if "--out" in args else None
    title = args[args.index("--title") + 1] if "--title" in args else "Документація"
    files = [a for i, a in enumerate(args) if a.endswith(".md") and (i == 0 or args[i - 1] not in ("--out", "--title"))]
    if "--each" in args:
        for f in files:
            first = next((l[2:].strip() for l in open(f, encoding="utf-8") if l.startswith("# ")), os.path.basename(f))
            print_pdf(page(first, render(f)), os.path.splitext(f)[0] + ".pdf")
    if out:
        docs = {os.path.abspath(f): "d%d" % i for i, f in enumerate(files)}
        toc, parts = [], []
        for i, f in enumerate(files):
            did = "d%d" % i
            first = next((l[2:].strip() for l in open(f, encoding="utf-8") if l.startswith("# ")), os.path.basename(f))
            toc.append('<li><a href="#%s">%s</a> <span class="src">%s</span></li>' % (did, html.escape(first), html.escape(os.path.basename(f))))
            parts.append('<section class="doc" id="%s">%s</section>' % (did, render(f, did, docs)))
        import datetime
        cover = ('<div class="title"><h1>%s</h1><p>%s</p></div><div class="doc"><h2>Зміст</h2><ol class="toc">%s</ol></div>'
                 % (html.escape(title), datetime.date.today().strftime("%d.%m.%Y"), "".join(toc)))
        print_pdf(page(title, cover + "".join(parts)), out)


if __name__ == "__main__":
    main()
