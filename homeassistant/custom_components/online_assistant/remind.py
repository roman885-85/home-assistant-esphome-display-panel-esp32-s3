"""Нагадування голосом (09.11, Р5): розбір «через 10 хвилин зняти чайник», «о 18:30 подзвонити», «завтра о 9 …» →
(коли, що). Текст — від Groq (правописом, числа частіше цифрами) обома мовами; без HA — перевіряється на комп'ютері
(tools/remind_test.py)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

_UNITS = {
    # українська
    "один": 1, "одну": 1, "одна": 1, "два": 2, "дві": 2, "три": 3, "чотири": 4, "п'ять": 5, "пʼять": 5, "п’ять": 5, "шість": 6,
    "сім": 7, "вісім": 8, "дев'ять": 9, "девʼять": 9, "дев’ять": 9, "десять": 10, "одинадцять": 11, "дванадцять": 12,
    "тринадцять": 13, "чотирнадцять": 14, "п'ятнадцять": 15, "пʼятнадцять": 15, "шістнадцять": 16, "сімнадцять": 17,
    "вісімнадцять": 18, "дев'ятнадцять": 19, "двадцять": 20, "тридцять": 30, "сорок": 40, "п'ятдесят": 50, "пʼятдесят": 50,
    # російська
    "одну": 1, "две": 2, "четыре": 4, "пять": 5, "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "одиннадцать": 11,
    "двенадцать": 12, "тринадцать": 13, "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17,
    "восемнадцать": 18, "девятнадцать": 19, "двадцать": 20, "тридцать": 30, "пятьдесят": 50,
}
# «о шостій», «о пів на…» не беремо; година порядковим у місцевому відмінку (укр.)
_ORD_UK = {"першій": 1, "другій": 2, "третій": 3, "четвертій": 4, "п'ятій": 5, "пʼятій": 5, "шостій": 6, "сьомій": 7,
           "восьмій": 8, "дев'ятій": 9, "девʼятій": 9, "десятій": 10, "одинадцятій": 11, "дванадцятій": 12,
           "тринадцятій": 13, "чотирнадцятій": 14, "п'ятнадцятій": 15, "шістнадцятій": 16, "сімнадцятій": 17,
           "вісімнадцятій": 18, "дев'ятнадцятій": 19, "двадцятій": 20}
# «через півтори години / пів години / півтори хвилини / пів хвилини» (09.11: «полторы минуты» не брало) → секунди
_FRACT = [(r"(?:півтори\s+години|полтора\s+часа)", 5400), (r"(?:півтори\s+хвилин[иу]?|полторы\s+минуты)", 90),
          (r"(?:пів\s*години|півгодини|пол\s*часа|полчаса|півгодинки)", 1800),
          (r"(?:пів\s*хвилини|півхвилини|пол\s*минуты|полминуты)", 30)]
_MIN = r"(?:хвилин\w*|хвилину|хв\.?|минут\w*|минуту|мин\.?)"
# 12.11 (Т107): «через 2 ч», «через 1 ч 30 мин» — російське «ч» не розумілось зовсім
_HOUR = r"(?:годин\w*|годину|год\.?|час\w*|ч\.?)"
_SEC = r"(?:секунд\w*|секунду|сек\.?|с\.?)"
_DAY = r"(?:день|дня|дні|днів|дней|добу|доби|діб|сутки|суток)"
_WEEK = r"(?:тиждень|тижні|тижня|тижнів|неделю|недели|недель|неделя)"
_UNIT_SEC = [(_WEEK, 604800), (_DAY, 86400), (_HOUR, 3600), (_MIN, 60), (_SEC, 1)]
_LEAD = re.compile(r"^(?:мені|мне|будь ласка|пожалуйста|що|что|о том,? что|про те,? що|щоб|чтобы|аби)[\s,]+", re.I)
# частина доби після години: «о 6 вечора», «в 6 вечера», «в 11 ночи», «в 3 часа дня», «о 7 ранку»
_PART = {"ранку": "am", "вранці": "am", "зранку": "am", "утра": "am", "утром": "am",
         "дня": "pm", "вдень": "pm", "удень": "pm", "днем": "pm", "днём": "pm",
         "вечора": "pm", "увечері": "pm", "ввечері": "pm", "вечера": "pm", "вечером": "pm",
         "ночі": "night", "вночі": "night", "уночі": "night", "ночи": "night", "ночью": "night"}
_NOON = {"полдень": 12, "полудень": 12, "опівдні": 12, "полночь": 0, "опівночі": 0, "північ": 0}
_HOUR_WORD = r"(?:годині|година|години|годин|часов|часа|час|ч\.?)"
_WD = {"понедельник": 0, "вторник": 1, "среду": 2, "среда": 2, "четверг": 3, "пятницу": 4, "пятница": 4, "субботу": 5, "суббота": 5,
       "воскресенье": 6, "понеділок": 0, "вівторок": 1, "середу": 2, "середа": 2, "четвер": 3, "п'ятницю": 4, "п'ятниця": 4,
       "суботу": 5, "субота": 5, "неділю": 6, "неділя": 6}
_MON = {"января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6, "июля": 7, "августа": 8, "сентября": 9, "октября": 10,
        "ноября": 11, "декабря": 12, "січня": 1, "лютого": 2, "березня": 3, "квітня": 4, "травня": 5, "червня": 6, "липня": 7,
        "серпня": 8, "вересня": 9, "жовтня": 10, "листопада": 11, "грудня": 12}


def _num(tok: str) -> float | None:
    tok = tok.lower().replace("’", "'").replace("ʼ", "'")
    if re.fullmatch(r"\d+(?:[.,]\d+)?", tok):
        return float(tok.replace(",", "."))
    return _UNITS.get(tok)


def _numphrase(words: list[str]) -> tuple[float | None, int]:
    """число з 1–2 слів («двадцять п'ять», «15», «1,5») → (значення, скільки слів)"""
    if not words:
        return None, 0
    a = _num(words[0])
    if a is None:
        return None, 0
    if a >= 20 and a % 10 == 0 and len(words) > 1:
        b = _num(words[1])
        if b is not None and 1 <= b <= 9:
            return a + b, 2
    return a, 1


def _unit(tok: str) -> int | None:
    for rx, sec in _UNIT_SEC:
        if re.fullmatch(rx, tok):
            return sec
    return None


def _duration(low: str) -> tuple[float | None, tuple[int, int] | None]:
    """«через 2 часа 15 минут», «через 1 ч 30 мин», «через годину», «через 2 дні», «через тиждень» → (секунд, місце в тексті)."""
    for rx, sec in _FRACT:   # через півтори години / пів години / полчаса / півтори хвилини / пів хвилини
        m = re.search(r"\sчерез\s+" + rx + r"(?=[\s,])", low)
        if m:
            return float(sec), m.span()
    m = re.search(r"\sчерез\s+", low)
    if not m:
        return None, None
    rest = low[m.end():]
    toks = [(t.group(0), t.start(), t.end()) for t in re.finditer(r"[^\s,]+", rest)]
    total, i, end, pairs = 0.0, 0, None, 0
    while i < len(toks) and pairs < 3:
        if pairs and toks[i][0] in ("и", "і", "й", "та"):
            i += 1
            continue
        val, used = _numphrase([t[0] for t in toks[i:i + 2]])
        j = i + used
        if j >= len(toks):
            break
        u = _unit(toks[j][0])
        if u is None:
            break
        if val is None:
            if pairs:        # «через годину» — так, а «2 години хвилину» — ні
                break
            val = 1
        total += val * u
        end = toks[j][2]
        pairs += 1
        i = j + 1
    if not pairs:
        return None, None
    return total, (m.start(), m.end() + end)


def _tail(toks: list[str], i: int) -> tuple[int, str | None, int]:
    """Після години: хвилини словами («тридцять», «двадцять п'ять») і частина доби → (хвилини, частина, скільки слів узято)."""
    mm, used = _numphrase(toks[i:i + 2])
    if mm is not None and float(mm).is_integer() and 0 <= mm <= 59 and not (i + used < len(toks) and _unit(toks[i + used]) not in (None, 60)):
        i += used
        if i < len(toks) and _unit(toks[i]) == 60:   # «шість тридцять хвилин»
            i += 1
    else:
        mm = 0
    part = toks[i] if i < len(toks) and toks[i] in _PART else None
    return int(mm), part, i + (1 if part else 0)


def _span_len(text: str, n: int) -> int:
    """Довжина перших n слів тексту (з пробілами перед ними, без пробілу після)."""
    m = re.match(r"(?:\s*[^\s]+){%d}" % n, text) if n else None
    return len(m.group(0)) if m else 0


def _clock(low: str) -> tuple[int | None, int, str | None, bool, tuple[int, int] | None]:
    """Година за годинником → (година, хвилина, частина доби, чи записано як 24-годинний час, місце в тексті)."""
    parts = "|".join(sorted(_PART, key=len, reverse=True))
    # опівдні / в полдень / опівночі / в полночь
    m = re.search(r"\s(?:(?:о|об|в|во|у)\s+)?(" + "|".join(_NOON) + r")(?=[\s,])", low)
    if m:
        return _NOON[m.group(1)], 0, None, True, m.span()
    # о 18:30 / о 18.30 / о 18 30 / в 7 / на 9:15 / в 6 часов вечера
    m = re.search(r"\s(?:о|об|в|во|на)\s+(\d{1,2})(?:(?:[:.]|\s)(\d{2}))?(?:\s+" + _HOUR_WORD + r")?(?:\s+(" + parts + r"))?(?=[\s,])", low)
    if m:
        return int(m.group(1)), int(m.group(2) or 0), m.group(3), len(m.group(1)) == 2 and m.group(1)[0] == "0" or int(m.group(1)) > 12, m.span()
    # о шостій [тридцять] [вечора]
    m = re.search(r"\s(?:о|об|в)\s+(" + "|".join(map(re.escape, _ORD_UK)) + r")(?=[\s,])", low)
    if m:
        mm, part, used = _tail(low[m.end():].split()[:4], 0)
        return _ORD_UK[m.group(1)], mm, part, False, (m.start(), m.end() + _span_len(low[m.end():], used))
    # в шесть [часов] [тридцать] вечера / о шість тридцять
    for m in re.finditer(r"\s(?:о|об|в|во)\s+((?:[\w']+\s+){1,5})", low + " "):
        toks = m.group(1).split()
        hh, used = _numphrase(toks[:2])
        if hh is None or not float(hh).is_integer() or not 0 <= hh <= 23:
            continue
        i = used
        if i < len(toks) and re.fullmatch(_HOUR_WORD, toks[i]):
            i += 1
        mm, part, i = _tail(toks, i)
        return int(hh), mm, part, False, (m.start(), m.start(1) + _span_len(low[m.start(1):], i))
    return None, 0, None, False, None


# частина доби без години — лише прислівники («вранці», «вечером»): «дня», «днём» лишаються в тексті («с днём рождения»)
_PART_ALONE = {"вранці": 8, "зранку": 8, "утром": 8, "вдень": 13, "удень": 13, "увечері": 19, "ввечері": 19, "вечером": 19,
               "вночі": 23, "уночі": 23, "ночью": 23}


def _day(low: str, now: datetime):
    """День: завтра / післязавтра / у п'ятницю / 15 листопада / сьогодні → (дата або None, вид, місця в тексті)."""
    m = re.search(r"\s(послезавтра|післязавтра)(?=[\s,])", low)
    if m:
        return now.date() + timedelta(days=2), "rel", [m.span()]
    m = re.search(r"\s(завтра)(?=[\s,])", low)
    if m:
        return now.date() + timedelta(days=1), "rel", [m.span()]
    m = re.search(r"\s(?:(?:в|во|у)\s+)?(" + "|".join(map(re.escape, _WD)) + r")(?=[\s,])", low)
    if m:
        return now.date() + timedelta(days=(_WD[m.group(1)] - now.weekday()) % 7), "wd", [m.span()]
    m = re.search(r"\s(\d{1,2})(?:-?го)?\s+(" + "|".join(_MON) + r")(?=[\s,])", low)
    if m and 1 <= int(m.group(1)) <= 31:
        try:
            d = now.date().replace(month=_MON[m.group(2)], day=int(m.group(1)))
            return (d.replace(year=d.year + 1) if d < now.date() else d), "date", [m.span()]
        except ValueError:
            pass
    m = re.search(r"\s(сьогодні|сегодня)(?=[\s,])", low)
    if m:
        return now.date(), "today", [m.span()]
    return None, None, []


def _later(due: datetime, kind: str | None) -> datetime:
    """Названий день уже минув (сьогодні п'ятниця, «у п'ятницю о 10», а зараз 12) — наступний такий."""
    if kind == "wd":
        return due + timedelta(days=7)
    if kind == "date":
        return due.replace(year=due.year + 1)
    return due + timedelta(days=1)


def parse(text: str, now: datetime) -> tuple[datetime | None, str]:
    """→ (коли, що нагадати). коли = None — часу не зрозумів."""
    t = " " + re.sub(r"\s+", " ", (text or "").strip().rstrip(".!?")) + " "
    low = t.lower().replace("’", "'").replace("ʼ", "'").replace("ё", "е")
    due = None
    spans: list[tuple[int, int]] = []
    sec, span = _duration(low)
    if sec is not None:
        due = now + timedelta(seconds=round(sec))
        spans.append(span)
    else:
        day, dkind, dspans = _day(low, now)
        # годину шукаємо в тексті без названого дня: «в пятницу в 10» — щоб «в» дня не заважало
        low_t = low
        for a, b in dspans:
            low_t = low_t[:a] + " " * (b - a) + low_t[b:]
        hh, mm, part, h24, cspan = _clock(low_t)
        if hh is not None and 0 <= hh <= 23 and 0 <= mm <= 59:
            kind = _PART.get(part) if part else None
            if kind == "pm" and hh < 12:
                hh += 12
            elif kind == "night":      # «11 ночі» — 23:00, «12 ночі» — 00:00, «2 ночі» — 02:00
                hh = 0 if hh == 12 else (hh + 12 if 9 <= hh <= 11 else hh)
            elif kind == "am" and hh == 12:
                hh = 0
            base = day or now.date()
            due = now.replace(year=base.year, month=base.month, day=base.day, hour=hh, minute=mm, second=0, microsecond=0)
            if due <= now:
                if dkind in (None, "today") and kind is None and not h24 and 1 <= hh <= 11 and due + timedelta(hours=12) > now:
                    due += timedelta(hours=12)      # «в 6», сказане вдень, — вісімнадцята сьогодні, а не шоста завтра
                else:
                    due = _later(due, dkind)
            spans.append(cspan)
            spans.extend(dspans)
        elif day is not None and dkind != "today":
            # день є, години немає: «завтра вранці», «у п'ятницю ввечері», просто «завтра» — типова година
            hour = 9
            for w, h in _PART_ALONE.items():
                m = re.search(r"\s" + re.escape(w) + r"(?=[\s,])", low)
                if m:
                    hour = h
                    dspans.append(m.span())
                    break
            due = now.replace(year=day.year, month=day.month, day=day.day, hour=hour, minute=0, second=0, microsecond=0)
            if due <= now:
                due = _later(due, dkind)
            spans.extend(dspans)
        else:
            # лише частина доби: «вечером позвонить», «сьогодні ввечері подзвонити»
            for w, h in _PART_ALONE.items():
                m = re.search(r"\s" + re.escape(w) + r"(?=[\s,])", low)
                if m:
                    due = now.replace(hour=h, minute=0, second=0, microsecond=0)
                    if due <= now:
                        due += timedelta(days=1)
                    spans.append(m.span())
                    spans.extend(dspans)
                    break
    what = t
    for a, b in sorted([sp for sp in spans if sp], reverse=True):
        what = what[:a] + " " + what[b:]
    what = re.sub(r"\s(?:завтра|сьогодні|сегодня)(?=\s)", " ", what, flags=re.I)
    what = re.sub(r"\s+", " ", what).strip(" ,.")
    for _ in range(3):
        what = _LEAD.sub("", what).strip(" ,.")
    return due, what
