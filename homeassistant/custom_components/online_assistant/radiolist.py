# -*- coding: utf-8 -*-
"""Список радіостанцій панелі: додати, прибрати, переставити, змінити, імпорт і експорт (14.11, каталог станцій).

Чистий Python без Home Assistant (перевіряється на комп'ютері: tools/tests/radiolist_test.py). Список — звичайний list словників:
  name     — назва (єдина в списку; її бачить панель, нею ж станцію кличуть голосом)
  url      — адреса потоку
  via      — «direct» (панель грає сама: MP3) або «ha» (через перекодування Home Assistant); via_lock — задано рукою
  aliases  — як ще станцію називають голосом
  hidden   — не показувати на панелі (у списку лишається)
  ok, codec, rate, channels, kbps, checked, note — з останньої перевірки (radioprobe.probe)
  favicon, homepage, country, tags — з каталогу, для сторінки
  added    — коли додано
Формат обміну — як playlist.csv ПОТУЖНОГО РАДІО: рядок «назва<Tab>адреса<Tab>гучність»."""

from __future__ import annotations

import re

MAX = 150          # більше панель не тримає: список живе в її пам'яті (назва + вузол на станцію)
NAME_MAX = 48
KEEP = ("name", "url", "via", "via_lock", "aliases", "hidden", "ok", "codec", "rate", "channels", "kbps", "checked", "note",
        "favicon", "homepage", "country", "tags", "added")


class ListError(Exception):
    """Зрозуміла власникові причина відмови (текст показує сторінка)."""

    def __init__(self, code: str, text: str) -> None:
        super().__init__(text)
        self.code = code
        self.text = text


def clean_name(name) -> str:
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", str(name or ""))
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > NAME_MAX:
        s = s[:NAME_MAX].rstrip()
    return s


def clean_url(url) -> str:
    return re.sub(r"\s+", "", str(url or ""))


def host(url: str) -> str:
    """«http://online.hitfm.ua/HitFM_Top» → «online.hitfm.ua» — другий рядок у списку станцій на панелі."""
    h = url.split("://", 1)[-1]
    if h.startswith("www."):
        h = h[4:]
    for sep in "/:?":
        h = h.split(sep, 1)[0]
    return h


def _key(name: str) -> str:
    return clean_name(name).casefold()


def index(st: list, name: str) -> int:
    k = _key(name)
    for i, s in enumerate(st):
        if _key(s.get("name", "")) == k:
            return i
    return -1


def _need(st: list, name: str) -> int:
    i = index(st, name)
    if i < 0:
        raise ListError("no_station", "Станції «%s» у списку немає" % clean_name(name))
    return i


def _check_url(url: str) -> None:
    if not re.match(r"(?i)^https?://[^/\s]+", url):
        raise ListError("bad_url", "Адреса має починатись з http:// або https://")
    if len(url.encode("utf-8")) > 300:
        raise ListError("bad_url", "Адреса задовга (понад 300 байтів)")


def _aliases(v) -> list:
    if v is None:
        return []
    if isinstance(v, str):
        v = re.split(r"[,;\n]", v)
    out = []
    for a in v:
        a = clean_name(a).lower()
        if a and a not in out:
            out.append(a)
    return out[:12]


def normalize(item: dict) -> dict:
    """Запис станції з будь-якого джерела (каталог, файл радіо, старий radio/stations.json) → запис списку."""
    s = {k: item[k] for k in KEEP if k in item and item[k] not in (None, "")}
    s["name"] = clean_name(item.get("name"))
    s["url"] = clean_url(item.get("url"))
    if "aliases" in s:
        s["aliases"] = _aliases(s["aliases"])
        if not s["aliases"]:
            del s["aliases"]
    if item.get("skip"):          # старе поле tools/mk_radio.py
        s["hidden"] = True
    if s.get("via") not in ("direct", "ha"):
        s["via"] = "direct"
    for b in ("hidden", "via_lock"):
        if b in s:
            s[b] = bool(s[b])
            if not s[b]:
                del s[b]
    return s


def add(st: list, item: dict, position: int | None = None) -> dict:
    s = normalize(item)
    if not s["name"]:
        raise ListError("no_name", "У станції має бути назва")
    _check_url(s["url"])
    if index(st, s["name"]) >= 0:
        raise ListError("dup_name", "Станція з назвою «%s» у списку вже є" % s["name"])
    for x in st:
        if x.get("url") == s["url"]:
            raise ListError("dup_url", "Ця адреса вже є в списку — станція «%s»" % x.get("name"))
    if len(st) >= MAX:
        raise ListError("full", "У списку вже %d станцій — більше панель не тримає. Приберіть зайві." % MAX)
    if position is None or position < 0 or position > len(st):
        st.append(s)
    else:
        st.insert(position, s)
    return s


def remove(st: list, name: str) -> dict:
    return st.pop(_need(st, name))


def move(st: list, name: str, to: int | None = None, step: int | None = None) -> int:
    """Переставити: to — нове місце (0 — перша), або step — на скільки (−1 вище, +1 нижче). → нове місце."""
    i = _need(st, name)
    j = i + int(step) if to is None else int(to)
    j = max(0, min(len(st) - 1, j))
    if j != i:
        st.insert(j, st.pop(i))
    return j


def update(st: list, name: str, changes: dict) -> dict:
    i = _need(st, name)
    s = st[i]
    if "new_name" in changes and changes["new_name"] is not None:
        nn = clean_name(changes["new_name"])
        if not nn:
            raise ListError("no_name", "У станції має бути назва")
        j = index(st, nn)
        if j >= 0 and j != i:
            raise ListError("dup_name", "Станція з назвою «%s» у списку вже є" % nn)
        s["name"] = nn
    if "url" in changes and changes["url"] is not None:
        u = clean_url(changes["url"])
        _check_url(u)
        for k, x in enumerate(st):
            if k != i and x.get("url") == u:
                raise ListError("dup_url", "Ця адреса вже є в списку — станція «%s»" % x.get("name"))
        if u != s.get("url"):
            s["url"] = u
            for k in ("ok", "codec", "rate", "channels", "kbps", "checked", "note"):   # перевірка стосувалась старої адреси
                s.pop(k, None)
    if "aliases" in changes and changes["aliases"] is not None:
        a = _aliases(changes["aliases"])
        if a:
            s["aliases"] = a
        else:
            s.pop("aliases", None)
    if "via" in changes and changes["via"] is not None:
        v = str(changes["via"]).lower()
        if v in ("direct", "ha"):
            s["via"] = v
            s["via_lock"] = True
        elif v in ("auto", ""):
            s.pop("via_lock", None)
    if "hidden" in changes and changes["hidden"] is not None:
        if changes["hidden"]:
            s["hidden"] = True
        else:
            s.pop("hidden", None)
    return s


def apply_probe(s: dict, r: dict, when: str) -> dict:
    """Записати в станцію підсумок перевірки; via міняється, лише якщо його не задано рукою і станція відповіла."""
    for k in ("ok", "codec", "rate", "channels", "kbps", "note"):
        s.pop(k, None)
    for k in ("ok", "codec", "rate", "channels", "kbps", "note"):
        if r.get(k) not in (None, ""):
            s[k] = r[k]
    s["ok"] = bool(r.get("ok"))
    s["checked"] = when
    if r.get("ok") and r.get("via") in ("direct", "ha") and not s.get("via_lock"):
        s["via"] = r["via"]
    return s


def merge(st: list, incoming: list, replace: bool = False) -> dict:
    """Імпорт. replace — замінити весь список; інакше додати ті, яких ще немає (за адресою й назвою)."""
    if replace:
        new: list = []
        res = merge(new, incoming, False)
        if not new:
            raise ListError("empty", "У тому, що імпортується, немає жодної станції")
        st[:] = new
        return res
    added, skipped = [], []
    for item in incoming:
        try:
            added.append(add(st, item)["name"])
        except ListError as err:
            skipped.append({"name": clean_name((item or {}).get("name")), "why": err.text, "code": err.code})
            if err.code == "full":
                break
    return {"added": added, "skipped": skipped}


def parse_csv(text: str) -> list:
    """playlist.csv радіо: «назва<Tab>адреса[<Tab>гучність]»; також «назва;адреса» і «назва,адреса»; рядки з # — пропуск."""
    out = []
    for line in str(text or "").replace("\r", "").split("\n"):
        line = line.strip("﻿ ").strip()
        if not line or line.startswith("#"):
            continue
        p = line.split("\t")
        if len(p) < 2:
            m = re.match(r"^(.*?)[;,]\s*(https?://\S+)", line)
            if not m:
                continue
            p = [m.group(1), m.group(2)]
        name, url = clean_name(p[0]), clean_url(p[1])
        if name and re.match(r"(?i)^https?://", url):
            out.append({"name": name, "url": url})
    return out


def to_csv(st: list) -> str:
    return "".join("%s\t%s\t0\n" % (s["name"], s["url"]) for s in st)


def active(st: list) -> list:
    """Те, що бачить панель: без прихованих."""
    return [s for s in st if not s.get("hidden")]


def view(st: list) -> dict:
    act = active(st)
    return {
        "stations": st,
        "count": len(st),
        "names": [s["name"] for s in act],
        "table": {s["name"]: {"url": s["url"], "via": s.get("via", "direct"), "aliases": s.get("aliases", [])} for s in act},
        "lines": "\n".join(s["name"] + "\t" + host(s["url"]) for s in act),
        "max": MAX,
    }


def pick(st: list, station: str = "", step: int = 0, current: str = "", matcher=None) -> dict:
    """Яку станцію грати: station — назва чи слова («рокс», «хит фм»); step — +1/−1 від current; інакше current (або перша).
    matcher(query, table) — приблизний пошук назви (radio.match). → {"ok", "name", "url", "via"} або {"ok": False, "why"}."""
    act = active(st)
    if not act:
        return {"ok": False, "name": "", "why": "список станцій порожній"}
    names = [s["name"] for s in act]
    want = ""
    q = clean_name(station)
    if q:
        i = index(act, q)
        if i >= 0:
            want = names[i]
        elif matcher is not None:
            m = matcher(q, view(st)["table"]) or {}
            want = m.get("name") or ""
        if not want:
            low = q.casefold()
            want = next((n for n in names if low in n.casefold()), "")
        if not want:
            return {"ok": False, "name": "", "asked": q, "why": "немає такої станції"}
    elif step:
        i = index(act, current)
        if i < 0:
            i = -1 if step > 0 else 0
        want = names[(i + int(step)) % len(names)]
    else:
        i = index(act, current)
        want = names[i] if i >= 0 else names[0]
    s = act[index(act, want)]
    return {"ok": True, "name": s["name"], "url": s["url"], "via": s.get("via", "direct")}
