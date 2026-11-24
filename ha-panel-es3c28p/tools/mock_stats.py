#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Макет сторінки «Споживання» на комп'ютері (панель без USB — знімка матриці немає): ті самі шрифти (Roboto 500 14/16, Montserrat
700 20), кольори й координати, що в pui_draw.cpp; дані — з HA (input_text.panel_energy_days). Наближено (згладжування
шрифтів ESPHome інше), але розкладку й читабельність видно.
  mock_stats.py old|new вихід.png [вибраний_день 0..6]"""
import json, os, sys, urllib.request
from PIL import Image, ImageDraw, ImageFont
D = os.path.expanduser("~/Documents/ha-panel-es3c28p/esphome/.esphome/font/")
FS = ImageFont.truetype(D + "Roboto@500@False@v1.ttf", 14)
FM = ImageFont.truetype(D + "Roboto@500@False@v1.ttf", 16)
FT = ImageFont.truetype(D + "Montserrat@700@False@v1.ttf", 20)
FI = ImageFont.truetype(D + "4568d52a/font.ttf", 20)
C = dict(BG=(0x0E, 0x12, 0x16), BAR=(0x16, 0x1C, 0x22), CARD=(0x1C, 0x24, 0x2C), TEXT=(0xE8, 0xEE, 0xF2), DIM=(0xB4, 0xC0, 0xCA),
         BLUE=(0x34, 0x98, 0xDB), ORANGE=(0xF3, 0x9C, 0x12), TRACK=(0x2A, 0x33, 0x3C), ROW=(0x26, 0x31, 0x3B),
         TG=(0x7F, 0xB8, 0xE6), TB=(0xF7, 0xC4, 0x6C))
T = open(os.path.expanduser("~/.ha-token")).read().strip()
def st(e):
    return json.load(urllib.request.urlopen(urllib.request.Request("http://homeassistant.local:8123/api/states/" + e, headers={"Authorization": "Bearer " + T}), timeout=20))
raw = st("input_text.panel_energy_days")["state"]
days = []
for part in raw.split(";"):
    f = part.split(":")
    if len(f) >= 4:
        days.append((f[0], float(f[1] or 0), float(f[2] or 0), float(f[3] or 0)))
house = st("sensor.house_power")["state"]
grid_on = st("binary_sensor.grid_available")["state"] == "on"

def tw(f, s):
    return f.getlength(s)

def text(d, f, x, y, s, c, al="l", bw=0):
    w = tw(f, s)
    if al == "c":
        x = x + (bw - w) / 2
    elif al == "r":
        x = x + bw - w
    d.text((x, y), s, font=f, fill=c)

def frame(d, active):
    d.rectangle([0, 0, 319, 25], fill=C["BAR"]); text(d, FS, 8, 5, "10:12", C["TEXT"]); text(d, FS, 60, 5, "вт, 10 листопада", C["DIM"])
    d.rectangle([0, 196, 319, 239], fill=C["BAR"])
    # 14.11: шість вкладок («Радіо» п'ятою), як у прошивці — pui_int.h: NAV_N, nav_x0(), nav_w()
    icons = ["\U000F140B", "\U000F0079", "\U000F02DC", "\U000F0128", "\U000F0439", "\U000F0493"]
    n = len(icons)
    x0 = lambda i: i * 320 // n
    for i, ic in enumerate(icons):
        text(d, FI, x0(i), 206, ic, C["TEXT"] if i == active else C["DIM"], "c", x0(i + 1) - x0(i))
    bx = x0(active) + (x0(active + 1) - x0(active) - 40) // 2
    d.rectangle([bx, 196, bx + 40, 198], fill=C["BLUE"])

def f1(v):
    return ("%.1f" % v).replace(".", ",")

def old(path):
    im = Image.new("RGB", (320, 240), C["BG"]); d = ImageDraw.Draw(im); frame(d, 3)
    text(d, FS, 8, 28, "Споживання, кВт·год", C["DIM"])
    d.rectangle([178, 33, 185, 40], fill=C["BLUE"]); text(d, FS, 189, 28, "мережа", C["DIM"])
    d.rectangle([248, 33, 255, 40], fill=C["ORANGE"]); text(d, FS, 259, 28, "батарея", C["DIM"])
    text(d, FS, 8, 44, "Зараз %s Вт · %s · сьогодні %s" % (round(float(house)), "від мережі" if grid_on else "від батареї", f1(days[-1][1])), C["TEXT"])
    base, hmax = 160, 80
    mx = max(max(h, g + b) for _, h, g, b in days) or 1
    d.rectangle([8, base, 311, base], fill=C["TRACK"])
    for i, (nm, h, g, b) in enumerate(days):
        x0 = 10 + 43 * i; today = i == len(days) - 1
        gg, bb = g / mx * hmax, b / mx * hmax
        d.rectangle([x0 + 9, base - gg, x0 + 32, base - 1], fill=C["TG"] if today else C["BLUE"])
        if bb > 0.5: d.rectangle([x0 + 9, base - gg - bb, x0 + 32, base - gg - 1], fill=C["TB"] if today else C["ORANGE"])
        text(d, FS, x0, base - gg - bb - 15, f1(h), C["TEXT"], "c", 43)
        text(d, FS, x0, base + 3, nm, C["BLUE"] if today else C["DIM"], "c", 43)
    sh = sum(x[1] for x in days); sg = sum(x[2] for x in days); sb = sum(x[3] for x in days)
    text(d, FS, 8, 179, "За %d діб %s · мережа %s · батарея %s" % (len(days), f1(sh), f1(sg), f1(sb)), C["DIM"])
    im.save(path)

def new(path, sel=None):
    import datetime
    im = Image.new("RGB", (320, 240), C["BG"]); d = ImageDraw.Draw(im); frame(d, 3)
    n = len(days); sel = n - 1 if sel is None else int(sel)
    today = datetime.date(2026, 11, 10)
    dates = [today - datetime.timedelta(days=n - 1 - i) for i in range(n)]
    sh = sum(x[1] for x in days); sg = sum(x[2] for x in days); sb = sum(x[3] for x in days)
    # заголовок: тиждень + легенда
    text(d, FS, 8, 28, "За %d днів %s кВт·год · у середньому %s" % (n, f1(sh), f1(sh / n)), C["DIM"])
    # картка вибраного дня
    nm, h, g, b = days[sel]
    d.rounded_rectangle([4, 46, 315, 110], radius=8, fill=C["CARD"])
    cap = "Сьогодні" if sel == n - 1 else ("Вчора" if sel == n - 2 else nm)
    text(d, FS, 12, 50, "%s, %02d.%02d" % (cap, dates[sel].day, dates[sel].month), C["DIM"])
    tot = max(h, g + b)
    text(d, FT, 12, 66, "%s кВт·год" % f1(tot), C["TEXT"])
    if sel == n - 1:
        text(d, FS, 12, 90, "зараз %d Вт · %s" % (round(float(house)), "від мережі" if grid_on else "від батареї"), C["DIM"])
    else:
        avg = sh / n
        diff = (tot - avg) / avg * 100 if avg else 0
        text(d, FS, 12, 90, "на %d %% %s за середнє (%s)" % (round(abs(diff)), "більше" if diff >= 0 else "менше", f1(avg)), C["DIM"])
    pg = round(g / (g + b) * 100) if g + b else 0
    for k, (lbl, v, col, pc) in enumerate((("мережа", g, C["BLUE"], pg), ("батарея", b, C["ORANGE"], 100 - pg))):
        y = 52 + 20 * k
        d.rectangle([172, y + 4, 181, y + 13], fill=col)
        text(d, FS, 186, y, lbl, C["DIM"])
        text(d, FS, 240, y, "%s · %d%%" % (f1(v), pc), C["TEXT"], "r", 72)
    # стовпчики
    base, hmax = 174, 46
    mx = max(max(h2, g2 + b2) for _, h2, g2, b2 in days) or 1
    x_sel = 4 + 44 * sel
    d.rounded_rectangle([x_sel, 112, x_sel + 43, 195], radius=6, fill=C["ROW"])
    d.rectangle([8, base, 311, base], fill=C["TRACK"])
    for i, (nm2, h2, g2, b2) in enumerate(days):
        x0 = 4 + 44 * i; is_t = i == n - 1
        gg, bb = g2 / mx * hmax, b2 / mx * hmax
        d.rectangle([x0 + 10, base - gg, x0 + 33, base - 1], fill=C["TG"] if is_t else C["BLUE"])
        if bb >= 1: d.rectangle([x0 + 10, base - gg - bb, x0 + 33, base - gg - 1], fill=C["TB"] if is_t else C["ORANGE"])
        text(d, FS, x0, base - gg - bb - 16, f1(max(h2, g2 + b2)), C["TEXT"] if i == sel else C["DIM"], "c", 44)
        text(d, FS, x0, base + 3, "%s %d" % (nm2, dates[i].day), C["TEXT"] if i == sel else C["DIM"], "c", 44)
    im.save(path)

if __name__ == "__main__":
    globals()[sys.argv[1]](*sys.argv[2:])
