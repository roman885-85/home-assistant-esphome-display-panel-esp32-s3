"""Розбір відповіді YASNO для однієї черги — без HA (перевіряється на комп'ютері: tools/outage_test.py)."""
from __future__ import annotations

from datetime import datetime, timedelta

from .const import LOGGER, STATUS_UK, STATUS_UNKNOWN_UK, UNKNOWN_GROUP

_WARNED: set[str] = set()


def _uk(code: str | None) -> str | None:
    """Стан YASNO українською; невідомий код — «невідомий стан графіка» і одне попередження в журнал на код."""
    if not code:
        return None
    t = STATUS_UK.get(code)
    if t is None:
        if code not in _WARNED:
            _WARNED.add(code)
            LOGGER.warning("YASNO: невідомий стан графіка «%s» — додати переклад у const.STATUS_UK", code)
        t = STATUS_UNKNOWN_UK
    return t


def _day_intervals(day: dict) -> list[tuple[datetime, datetime, bool]]:
    """(початок, кінець, точно) відключень доби; лише коли діє графік."""
    if not day or day.get("status") != "ScheduleApplies":
        return []
    base = datetime.fromisoformat(day["date"])
    out = []
    for s in day.get("slots") or []:
        t = s.get("type")
        if t == "NotPlanned":
            continue
        out.append((base + timedelta(minutes=int(s["start"])), base + timedelta(minutes=int(s["end"])), t == "Definite"))
    return out


def _merge(iv: list[tuple[datetime, datetime, bool]]) -> list[tuple[datetime, datetime, bool]]:
    iv = sorted(iv)
    out: list[list] = []
    for a, b, d in iv:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
            out[-1][2] = out[-1][2] and d
        else:
            out.append([a, b, d])
    return [tuple(x) for x in out]


def _fmt(iv: list[tuple[datetime, datetime, bool]]) -> list[str]:
    r = []
    for a, b, d in iv:
        end = "24:00" if (b - a).total_seconds() > 0 and b.hour == 0 and b.minute == 0 and b.date() != a.date() else b.strftime("%H:%M")
        r.append(a.strftime("%H:%M") + "–" + end + ("" if d else " (можливо)"))
    return r


def compute(data: dict | None, group: str, now: datetime) -> dict:
    """data — відповідь YASNO для оператора; group — «1.1»…«6.2» або «не знаю». now — з часовим поясом."""
    if not data:
        return {"state": "немає даних"}
    statuses = {g: (v.get("today") or {}).get("status") for g, v in data.items()}
    same = len(set(statuses.values())) == 1
    if group == UNKNOWN_GROUP or group not in data:
        st = next(iter(statuses.values())) if same else None
        return {"state": _uk(st) if st else "черга не вибрана", "group": None,
                "today_status": _uk(st), "today_code": st, "all_same": same}
    g = data[group]
    today, tomorrow = g.get("today") or {}, g.get("tomorrow") or {}
    t_iv, m_iv = _day_intervals(today), _day_intervals(tomorrow)
    merged = _merge(t_iv + m_iv)
    known_until = None
    for day in (tomorrow, today):
        if day.get("status") == "ScheduleApplies" and day.get("date"):
            known_until = datetime.fromisoformat(day["date"]) + timedelta(days=1)
            break
    next_on = next_off = None
    on_uncertain = False
    in_outage = False
    for a, b, d in merged:
        if a <= now < b:
            in_outage = True
            next_on = b
            on_uncertain = known_until is not None and b >= known_until
        elif a > now and next_off is None:
            next_off = a
    return {
        "state": _uk(today.get("status")) or "невідомо",
        "group": group,
        "today_status": _uk(today.get("status")),
        "tomorrow_status": _uk(tomorrow.get("status")),
        "today_code": today.get("status"),
        "tomorrow_code": tomorrow.get("status"),
        "today": _fmt(_merge(t_iv)),
        "tomorrow": _fmt(_merge(m_iv)),
        "in_outage": in_outage,
        "next_off": next_off,
        "next_on": next_on,
        "next_on_uncertain": on_uncertain,
        "updated_on": g.get("updatedOn"),
        "all_same": same,
    }
