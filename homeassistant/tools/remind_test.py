#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка розбору нагадувань (custom_components/online_assistant/remind.py) на комп'ютері, без HA."""
import importlib.util, os, sys
from datetime import datetime, timedelta
spec = importlib.util.spec_from_file_location("remind", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                              "custom_components", "online_assistant", "remind.py"))
R = importlib.util.module_from_spec(spec); spec.loader.exec_module(R)
now = datetime(2026, 11, 9, 9, 40, 0)
cases = [
    ("через 10 хвилин зняти чайник", now + timedelta(minutes=10), "зняти чайник"),
    ("мені через п'ять хвилин подзвонити мамі", now + timedelta(minutes=5), "подзвонити мамі"),
    ("через двадцять п'ять хвилин вимкнути духовку", now + timedelta(minutes=25), "вимкнути духовку"),
    ("через годину перевірити пральну машину", now + timedelta(hours=1), "перевірити пральну машину"),
    ("через 2 години забрати посилку", now + timedelta(hours=2), "забрати посилку"),
    ("через півгодини випити ліки", now + timedelta(minutes=30), "випити ліки"),
    ("через полчаса выключить плиту", now + timedelta(minutes=30), "выключить плиту"),
    ("через півтори години", now + timedelta(minutes=90), ""),
    ("через 30 секунд перевірка", now + timedelta(seconds=30), "перевірка"),
    ("через полторы минуты", now + timedelta(seconds=90), ""),
    ("через півтори хвилини зняти молоко", now + timedelta(seconds=90), "зняти молоко"),
    ("через пів хвилини тест", now + timedelta(seconds=30), "тест"),
    ("через полтора часа выключить бойлер", now + timedelta(minutes=90), "выключить бойлер"),
    ("о 18:30 подзвонити Сергію", now.replace(hour=18, minute=30), "подзвонити Сергію"),
    ("о 18.30 подзвонити", now.replace(hour=18, minute=30), "подзвонити"),
    ("о 7 ранку випити ліки", (now + timedelta(days=1)).replace(hour=7, minute=0), "випити ліки"),
    ("о 6 вечора зустріч", now.replace(hour=18, minute=0), "зустріч"),
    ("о шостій вечора зустріч", now.replace(hour=18, minute=0), "зустріч"),
    ("завтра о 9 записатися до лікаря", (now + timedelta(days=1)).replace(hour=9, minute=0), "записатися до лікаря"),
    ("в 21:00 выключить бойлер", now.replace(hour=21, minute=0), "выключить бойлер"),
    ("завтра оплатити світло", (now + timedelta(days=1)).replace(hour=9, minute=0), "оплатити світло"),
    ("что надо купить хлеб", None, "надо купить хлеб"),
    ("мне через 15 минут о том что пора выходить", now + timedelta(minutes=15), "пора выходить"),
    # 12.11 (Т107): скорочення, частини доби російською, складені проміжки, дні тижня й дати. Зараз — понеділок 09:40
    ("в 6 вечера позвонить", now.replace(hour=18, minute=0), "позвонить"),            # було: 06:00 завтра, «вечера позвонить»
    ("в 9 вечера посмотреть новости", now.replace(hour=21, minute=0), "посмотреть новости"),
    ("в 6 часов вечера позвонить", now.replace(hour=18, minute=0), "позвонить"),
    ("в шесть вечера позвонить", now.replace(hour=18, minute=0), "позвонить"),        # було: не зрозумів
    ("в шесть тридцать вечера позвонить", now.replace(hour=18, minute=30), "позвонить"),
    ("о шостій тридцять вечора подзвонити", now.replace(hour=18, minute=30), "подзвонити"),
    ("в 11 ночи выключить свет", now.replace(hour=23, minute=0), "выключить свет"),   # було: 11:00 завтра
    ("об 11 ночі вимкнути світло", now.replace(hour=23, minute=0), "вимкнути світло"),
    ("в 12 ночи проверить", (now + timedelta(days=1)).replace(hour=0, minute=0), "проверить"),
    ("в 2 ночи проверить", (now + timedelta(days=1)).replace(hour=2, minute=0), "проверить"),
    ("в 3 часа дня позвонить", now.replace(hour=15, minute=0), "позвонить"),
    ("о третій дня подзвонити", now.replace(hour=15, minute=0), "подзвонити"),
    ("в полдень обед", now.replace(hour=12, minute=0), "обед"),                        # було: не зрозумів
    ("опівдні обід", now.replace(hour=12, minute=0), "обід"),
    ("в полночь проверить", (now + timedelta(days=1)).replace(hour=0, minute=0), "проверить"),
    ("в 7 зарядку", now.replace(hour=19, minute=0), "зарядку"),                        # найближча сьома — вечірня
    ("в 10 позвонить", now.replace(hour=10, minute=0), "позвонить"),
    ("о 07:30 зарядка", (now + timedelta(days=1)).replace(hour=7, minute=30), "зарядка"),   # «07» — саме ранок
    ("в 8 утра разбудить", (now + timedelta(days=1)).replace(hour=8, minute=0), "разбудить"),
    ("через 2 ч позвонить", now + timedelta(hours=2), "позвонить"),                    # було: не зрозумів
    ("через 1 ч 30 мин позвонить", now + timedelta(minutes=90), "позвонить"),
    ("через 2 часа 15 минут позвонить", now + timedelta(minutes=135), "позвонить"),    # було: за 2 години, «15 минут позвонить»
    ("через 2 години 15 хвилин подзвонити", now + timedelta(minutes=135), "подзвонити"),
    ("через 2 часа и 15 минут позвонить", now + timedelta(minutes=135), "позвонить"),
    ("через минуту 30 секунд проверить", now + timedelta(seconds=90), "проверить"),
    ("через 2 мин. выключить", now + timedelta(minutes=2), "выключить"),
    ("через 2 дня оплатить интернет", now + timedelta(days=2), "оплатить интернет"),
    ("через день позвонить", now + timedelta(days=1), "позвонить"),
    ("через неделю полить цветы", now + timedelta(days=7), "полить цветы"),
    ("через 2 тижні перевірити лічильник", now + timedelta(days=14), "перевірити лічильник"),
    ("послезавтра в 10 врач", (now + timedelta(days=2)).replace(hour=10, minute=0), "врач"),          # було: завтра, «послезавтра врач»
    ("післязавтра о 10 лікар", (now + timedelta(days=2)).replace(hour=10, minute=0), "лікар"),
    ("в пятницу в 10 врач", (now + timedelta(days=4)).replace(hour=10, minute=0), "врач"),           # було: завтра, «в пятницу врач»
    ("у п'ятницю о 10 лікар", (now + timedelta(days=4)).replace(hour=10, minute=0), "лікар"),
    ("в понедельник в 8 планёрка", (now + timedelta(days=7)).replace(hour=8, minute=0), "планёрка"),   # сьогодні понеділок, 8-ма минула
    ("в понедельник в 15 планёрка", now.replace(hour=15, minute=0), "планёрка"),
    ("в среду поздравить брата", (now + timedelta(days=2)).replace(hour=9, minute=0), "поздравить брата"),
    ("15 ноября в 10 поздравить маму", now.replace(day=15, hour=10, minute=0), "поздравить маму"),
    ("15 листопада о 10 привітати маму", now.replace(day=15, hour=10, minute=0), "привітати маму"),
    ("5 ноября в 10 оплатить", now.replace(year=2027, day=5, hour=10, minute=0), "оплатить"),
    ("завтра утром позвонить врачу", (now + timedelta(days=1)).replace(hour=8, minute=0), "позвонить врачу"),
    ("завтра ввечері подзвонити", (now + timedelta(days=1)).replace(hour=19, minute=0), "подзвонити"),
    ("вечером позвонить маме", now.replace(hour=19, minute=0), "позвонить маме"),
    ("завтра поздравить с днём рождения", (now + timedelta(days=1)).replace(hour=9, minute=0), "поздравить с днём рождения"),
    ("сегодня в 20:00 кино", now.replace(hour=20, minute=0), "кино"),
    ("сьогодні о 6 прогулянка", now.replace(hour=18, minute=0), "прогулянка"),
    ("в 18.30 выключить плиту", now.replace(hour=18, minute=30), "выключить плиту"),
    ("о 18 30 вимкнути плиту", now.replace(hour=18, minute=30), "вимкнути плиту"),
    ("купить хлеб", None, "купить хлеб"),
    ("на три дня раньше заказать торт", None, "на три дня раньше заказать торт"),      # «на три дня» — не година
]
bad = 0
for text, want_due, want_what in cases:
    due, what = R.parse(text, now)
    ok = due == want_due and what == want_what
    bad += not ok
    print(("✅" if ok else "❌"), repr(text), "→", due.strftime("%d.%m %H:%M:%S") if due else None, repr(what),
          "" if ok else "(чекав %s %r)" % (want_due, want_what))
sys.exit(1 if bad else 0)
