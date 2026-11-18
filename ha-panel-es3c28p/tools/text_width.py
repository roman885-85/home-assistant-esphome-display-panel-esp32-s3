#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Ширина напису шрифтами панелі (ті самі файли й розміри, що в ha-panel.yaml): чи влізе текст у місце.
  text_width.py f_s "заряджається" "віддає енергію"      — ширина в точках
  text_width.py f_s 142 "текст" …                         — ще й «влазить / НЕ влазить» у 142 точки"""
import os, sys
from PIL import ImageFont
D = os.path.expanduser("~/Documents/ha-panel-es3c28p/esphome/.esphome/font/")
FONTS = {"f_s": ("Roboto@400@False@v1.ttf", 14), "f_m": ("Roboto@400@False@v1.ttf", 16),
         "f_t": ("Montserrat@700@False@v1.ttf", 20), "f_xl": ("Montserrat@700@False@v1.ttf", 40)}


def width(fid, text):
    f, sz = FONTS[fid]
    return ImageFont.truetype(D + f, sz).getlength(text)


if __name__ == "__main__":
    fid = sys.argv[1]
    args = sys.argv[2:]
    room = None
    if args and args[0].isdigit():
        room = int(args[0]); args = args[1:]
    for t in args:
        w = width(fid, t)
        print("%5.0f  %s%s" % (w, t, "" if room is None else ("  ✓" if w <= room else "  ✗ НЕ влазить у %d" % room)))
