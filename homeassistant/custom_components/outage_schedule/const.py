"""Графік відключень YASNO (ДТЕК) для Дніпра — сталі."""
import logging

DOMAIN = "outage_schedule"
LOGGER = logging.getLogger(__package__)

# Відкритий API YASNO (той самий, що в застосунку й на сайті): регіон 3 — Дніпро; оператори мереж (ОСР): 301 — ДнЕМ
# (ДТЕК Дніпровські електромережі), 303 — ЦЕК. Відповідь: {черга: {today|tomorrow: {date, status, slots[]}, updatedOn}},
# слот — {start, end} у хвилинах від початку доби, type: Definite — відключення, NotPlanned — світло є.
# status: ScheduleApplies — діє графік; WaitingForSchedule — графік ще не оприлюднено; EmergencyShutdowns — аварійні
# відключення (графік не діє).
API = "https://app.yasno.ua/api/blackout-service/public/shutdowns/regions/{region}/dsos/{dso}/planned-outages"
REGION = 3
DSOS = {"ДнЕМ": 301, "ЦЕК": 303}
GROUPS = ["1.1", "1.2", "2.1", "2.2", "3.1", "3.2", "4.1", "4.2", "5.1", "5.2", "6.1", "6.2"]
UNKNOWN_GROUP = "не знаю"

# вибір власника — помічники HA (сторінка «Енергія»), щоб міняти без налаштувань інтеграції
DSO_SELECT = "input_select.outage_dso"
GROUP_SELECT = "input_select.outage_group"

UPDATE_MINUTES = 10
STALE_HOURS = 3

STATUS_UK = {
    "ScheduleApplies": "діє графік",
    "WaitingForSchedule": "графік ще не оприлюднено",
    "EmergencyShutdowns": "аварійні відключення",
    # 15.11.2026: новий стан YASNO — доба без відключень (один слот NotPlanned 0–1440). Власник побачив на «Енергії»
    # «Графік відключень (YASNO, ДнЕМ, черга 1.1): NoOutages» — неперекладене показувалось як є
    "NoOutages": "відключень не заплановано",
}
# стан, якого ще немає в STATUS_UK: на екрані — так, у атрибутах today_code / tomorrow_code — сам код, у журналі HA —
# попередження (щоб додати переклад), а не англійське слово власнику
STATUS_UNKNOWN_UK = "невідомий стан графіка"
