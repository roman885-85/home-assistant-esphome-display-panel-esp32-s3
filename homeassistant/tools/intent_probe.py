#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Р3: чи візьме фразу локальний розбір HA — БЕЗ виконання (WS conversation/agent/homeassistant/debug) і без онлайн-моделі.
Повторює шлях конвеєра: спершу текст як є (мова ru), далі — транслітерація українського (як _try_local_translit у
custom_components/online_assistant/conversation.py). Що не взялося жодним шляхом — піде в онлайн-помічника (повільно, квота).
  tools/intent_probe.py [файл_з_фразами.txt]   (рядок — фраза; без файлу — вбудований перелік живих фраз власника й побутових)
Друкує: ✅ шлях (як є / транслітом) і намір, ❌ — не взялося."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws

UK_WORDS = re.compile(r"(?i)(?<!\w)(що|чи|яка|який|яке|які|скільки|увімкни|вимкни|зроби|постав|покажи|скажи|котра|надворі|зараз|будь|ласка)(?!\w)")
TR = {"и": "ы", "і": "и", "е": "э", "є": "е", "ї": "йи", "щ": "шч", "ґ": "г", "'": "ъ", "’": "ъ", "ʼ": "ъ"}

DEFAULT = """Закройся
Выключи свет
Включи свет в коридоре
Свет на всю яркость
Включи свет на полную яркость
Сделай свет поменьше
Сделай свет ярче
Сделай свет темнее
Свет на минимум
Свет на пятьдесят процентов
Увімкни світло в коридорі
Вимкни світло
Зроби світло яскравіше
Світло на повну яскравість
Температура в квартире
Какая температура в комнате
Яка температура в кімнаті
Яка температура вдома
Сколько заряда батареи
Скільки заряду батареї
Скільки зарядов батареї
На сколько хватит батареи
На скільки вистачить батареї
Батарея заряжается
Чи заряджається батарея
Есть ли свет
Чи є світло
Есть ли электричество
Чи є електрика
Когда отключили свет
Коли вимкнули світло
Сколько нет света
Скільки немає світла
Есть ли тревога
Чи є тривога
Що з тривогою зараз
Какая погода
Яка погода
Яка погода на дворі
Погода на дворе
Какая погода на завтра
Яка погода на завтра
Погода на завтра
Котра година
Который час
Сколько времени
Яке сьогодні число
Какое сегодня число
Який сьогодні день
Постав таймер на дві хвилини
Поставь таймер на пять минут
Таймер на три хвилини
Скільки лишилось на таймері
Сколько осталось на таймере
Скасуй таймер
Отмени таймер
Годинник привіт
Покажи на годиннику привіт
Покажи на годиннику доброго ранку
Вимкни екран годинника
Увімкни екран годинника
Що вдома
Як справи вдома
Стан дому
Что дома
Что с инвертором
Що з інвертором
Скільки споживає будинок
Сколько потребляет дом
Сколько потребляет квартира
Яка вологість
Какая влажность
Що з батареєю
Что с батареей""".split("\n")


def main():
    phrases = DEFAULT
    if len(sys.argv) > 1:
        phrases = [l.strip() for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
    ha = ha_ws.HA()
    dev = None
    for d in ha.call({"type": "config/device_registry/list"})["result"]:
        if (d.get("name") or "").lower().startswith("panel") or "panel_ha" in (d.get("name_by_user") or "").lower():
            if any(i[0] == "esphome" for i in d.get("identifiers", [])) or d.get("manufacturer") == "Espressif":
                dev = d["id"]
    def probe(texts):
        return ha.call({"type": "conversation/agent/homeassistant/debug", "sentences": texts, "language": "ru",
                        "device_id": dev})["result"]["results"]
    first = probe(phrases)
    miss = []
    out = []
    for p, r in zip(phrases, first):
        if r and r.get("match"):
            out.append(("✅", "як є", p, r))
        else:
            miss.append((p, r))
    # з 09.11 (online_assistant 1.5.2) транслітерація пробується завжди, якщо текст від неї змінюється
    tr_need = [(p, r) for p, r in miss if "".join(TR.get(ch, ch) for ch in p.lower()) != p.lower()]
    tr_res = probe(["".join(TR.get(ch, ch) for ch in p.lower()) for p, _ in tr_need]) if tr_need else []
    tr_map = {p: r for (p, _), r in zip(tr_need, tr_res)}
    for p, r in miss:
        r2 = tr_map.get(p)
        if r2 and r2.get("match"):
            out.append(("✅", "транслітом", p, r2))
        else:
            out.append(("❌", "", p, r2 or r))
    order = {p: i for i, p in enumerate(phrases)}
    out.sort(key=lambda x: order[x[2]])
    bad = 0
    for mark, how, p, r in out:
        what = ""
        if r:
            if r.get("source") == "trigger":
                what = "сценарій: " + (r.get("sentence_template") or "")[:60]
            elif r.get("intent"):
                what = r["intent"]["name"] + (" (" + r.get("source", "") + ")")
        if mark == "❌":
            bad += 1
        print(f"{mark} {how:10s} {p:45s} {what}")
    print(f"\nне взялося локально: {bad} з {len(phrases)}")


if __name__ == "__main__":
    main()
