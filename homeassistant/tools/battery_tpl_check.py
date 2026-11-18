#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка шаблону потужності батареї (tools/mk_battery_templates.py) на справжніх записах — у самому HA (його рушієм
шаблонів, /api/template), без викладки й без змін у HA.

  1) зібрати моменти, де є і BMS, і інвертор:   [HA_URL=…] tools/bms_vs_inverter.py 9.5 --dump ФАЙЛ
  2) перевірити:                                 [HA_URL=…] tools/battery_tpl_check.py ФАЙЛ

Для кожного моменту шаблону дається «BMS немає» + показ інвертора, режим, мережа, навантаження; результат звіряється з BMS.
Поруч — як було (сирий показ інвертора з мертвою зоною на мережі)."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest_text
import mk_battery_templates as M

rows = json.load(open(sys.argv[1]))          # [bms, inv, load, mode, inv_current, bms_current, voltage]
print("моментів:", len(rows))


def render(vectors):
    """vectors: [(b, v, mode, grid, l)] → рядки результатів макроса est()."""
    lit = json.dumps([[str(x) if not isinstance(x, bool) else x for x in v] for v in vectors], ensure_ascii=False).replace("true", "True").replace("false", "False")
    tpl = M.POWER_MACRO + "{%- for t in " + lit + " -%}{{ est(t[0], t[1], t[2], t[3], t[4]) | trim }};{%- endfor -%}"
    return rest_text("POST", "/api/template", {"template": tpl}, timeout=120).strip().split(";")[:-1]


def old(inv, mode):
    if mode != "Off-Grid" and -80 < inv < 0:
        return 0.0
    return inv


def stats(name, est, truth):
    e = [a - b for a, b in zip(est, truth)]
    n = len(e)
    mean = sum(e) / n
    sd = (sum((x - mean) ** 2 for x in e) / n) ** 0.5
    big = 100.0 * sum(1 for x in e if abs(x) > 25) / n
    print("   %-26s середня похибка %+6.1f Вт, σ %5.1f, |похибка| > 25 Вт у %5.1f %% моментів, найбільша %4.0f Вт" % (name, mean, sd, big, max(abs(x) for x in e)))


FAIL = []
groups = (("Від батареї (розряд)", [r for r in rows if r[3] == "Off-Grid" and r[0] < -20]),
          ("На мережі: заряд", [r for r in rows if r[3] != "Off-Grid" and r[0] > 60]),
          ("На мережі: спокій", [r for r in rows if r[3] != "Off-Grid" and abs(r[0]) <= 30]))
for title, g in groups:
    if not g:
        continue
    step = max(1, len(g) // 600)             # до ~600 моментів на групу — рівномірно по всьому часу
    g = g[::step]
    res = []
    for i in range(0, len(g), 200):
        res += render([("unknown", r[1], r[3], r[3] != "Off-Grid", r[2]) for r in g[i:i + 200]])
    assert len(res) == len(g), (len(res), len(g))
    new = [float(x) for x in res]
    truth = [r[0] for r in g]
    print("── %s: %d моментів, BMS від %.0f до %.0f Вт" % (title, len(g), min(truth), max(truth)))
    stats("було (показ інвертора)", [old(r[1], r[3]) for r in g], truth)
    stats("стало (шаблон)", new, truth)
    e_new = sum(abs(a - b) for a, b in zip(new, truth)) / len(g)
    e_old = sum(abs(old(r[1], r[3]) - r[0]) for r in g) / len(g)
    print("   середня |похибка|: було %.0f Вт → стало %.0f Вт" % (e_old, e_new))
    if e_new > e_old + 1:
        FAIL.append(title)
    if title.startswith("Від"):
        for lo, hi in ((0, 60), (60, 120), (120, 300), (300, 5000)):
            sub = [(n, o, r) for n, r, o in zip(new, g, [old(r[1], r[3]) for r in g]) if lo <= r[2] < hi]
            if len(sub) >= 5:
                k = len(sub)
                print("      навантаження %4d–%4d Вт (%3d): BMS %5.0f | було %5.0f | стало %5.0f | «інвертор сам» за BMS %3.0f, було %3.0f, стало %3.0f Вт" % (
                    lo, hi, k, -sum(r[0] for _, _, r in sub) / k, -sum(o for _, o, _ in sub) / k, -sum(n for n, _, _ in sub) / k,
                    sum(-r[0] - r[2] for _, _, r in sub) / k, sum(-o - r[2] for _, o, r in sub) / k, sum(-n - r[2] for n, _, r in sub) / k))

# окремі випадки (межі, страховка, пріоритет BMS)
cases = [(("-82.4", "-137", "Off-Grid", False, "45"), "-82", "BMS є — береться BMS"),
         (("unknown", "-137", "Off-Grid", False, "45"), "-80", "без BMS, 45 Вт навантаження: −80 (а не −137)"),
         (("unavailable", "-137", "Off-Grid", False, "unavailable"), "-88", "без навантаження — показ інвертора з поправкою +49"),
         (("unknown", "-137", "Off-Grid", False, "1500"), "-148", "датчик навантаження «застряг» на 1500 Вт — страховка: не далі 60 Вт від інвертора"),
         (("unknown", "-1500", "Off-Grid", False, "0"), "-1391", "навантаження «0», а інвертор показує 1,5 кВт — страховка в інший бік"),
         (("unknown", "0", "Off-Grid", False, "0"), "-36", "без навантаження від батареї — власне споживання інвертора 36 Вт"),
         (("unknown", "-35", "Mains", True, "0"), "0", "на мережі −35 Вт — спокій"),
         (("unknown", "-70", "Mains", True, "0"), "0", "на мережі −70 Вт — спокій"),
         (("unknown", "0", "Mains", True, "0"), "82", "на мережі 0 Вт — насправді заряд ~82 Вт"),
         (("unknown", "2013", "Mains", True, "0"), "2023", "заряд 2 кВт — майже без змін"),
         (("unknown", "3490", "Mains", True, "0"), "3447", "верхня межа не перевищується"),
         (("unknown", "-300", "Mains", True, "0"), "-300", "розряд на мережі (перехідний стан) — як є"),
         (("unknown", "-200", "Standby", False, "0"), "-200", "ні мережі, ні режиму «від батареї» — як є"),
         (("unknown", "unknown", "Off-Grid", False, "45"), "", "немає ні BMS, ні інвертора — немає значення"),
         (("9999", "-137", "Off-Grid", False, "45"), "-80", "BMS поза межами — не береться")]
res = render([c[0] for c in cases])
print("── Окремі випадки")
for (args, want, what), got in zip(cases, res):
    ok = got == want
    print(("   ✓ " if ok else "   ✗ ") + "%s → «%s»%s" % (what, got, "" if ok else " (очікував «%s»)" % want))
    if not ok:
        FAIL.append(what)
print("\nПІДСУМОК:", "усе гаразд" if not FAIL else "ЗБОЇ: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
