#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Вибір і встановлення прошивки панелі з HA (власник 07.11: «не вижу настройки для обновления дисплея и меню для выбора
и загрузки прошивки»).

Що є в HA після цього:
  • update.panel_ha_proshivka — «Прошивка»: стоїть / доступна, кнопка «Встановити» (сама панель пропонує лише новішу);
  • button.panel_ha_pereviriti_onovlennia — «Перевірити оновлення» (інакше панель читає manifest раз на 30 хв);
  • input_select «Прошивка панелі: версія» — останні 10 збірок (заповнює ~/Documents/ha-panel-es3c28p/tools/publish_ota.py);
  • script.panel_fw_install — «Встановити вибрану прошивку»: кладе manifest вибраної збірки (з "choice" — тож можна
    й повернутись на старішу), просить панель перевірити, чекає, доки вона побачить цю версію, і встановлює.
Запуск: /usr/bin/python3 tools/mk_panel_fw.py"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import rest

UPD = "update.panel_ha_proshivka"
BTN = "button.panel_ha_pereviriti_onovlennia"


def find_select():
    for s in rest("GET", "/api/states"):
        if s["entity_id"].startswith("input_select.") and s["attributes"].get("friendly_name") == "Прошивка панелі: версія":
            return s["entity_id"]
    sys.exit("немає input_select «Прошивка панелі: версія» — спершу tools/publish_ota.py у проєкті панелі")


def main():
    sel = find_select()
    script = {
        "alias": "Панель: встановити вибрану прошивку",
        "description": "Ставить на панель збірку, вибрану в «Прошивка панелі: версія» (і новішу, і старішу): manifest "
                       "цієї збірки → «Перевірити оновлення» → чекати, доки панель її побачить → «Встановити». Панель ~1 хв "
                       "без екрана й голосу. Файли кладе Downloader (каталог /config).",
        "icon": "mdi:chip",
        "mode": "single",
        "sequence": [
            {"variables": {
                "ver": "{{ states('%s')[:19] }}" % sel,
                "bid": "{% set v = states('" + sel + "')[:19] %}{{ v[0:4] ~ v[5:7] ~ v[8:10] ~ '-' ~ v[11:13] ~ v[14:16] ~ v[17:19] }}"}},
            {"condition": "template", "value_template": "{{ ver | length == 19 }}"},
            {"if": [{"condition": "template",
                     "value_template": "{{ (state_attr('%s', 'installed_version') or '')[:19] == ver }}" % UPD}],
             "then": [{"action": "persistent_notification.create",
                       "data": {"title": "Прошивка панелі", "message": "Версія {{ ver }} вже стоїть на панелі.",
                                "notification_id": "panel_fw"}},
                      {"stop": "уже стоїть"}]},
            {"action": "downloader.download_file",
             "data": {"url": "http://127.0.0.1:8123/local/panel_ota/archive/{{ bid }}/manifest.json",
                      "subdir": "www/panel_ota", "filename": "manifest.json", "overwrite": True}},
            # служба завантаження в HA 2026.10 чекає кінця завантаження сама (подія приходить ще до наступного кроку,
            # 08.11 wait_for_trigger через це стояв 30 с і зупиняв скрипт) — далі звірка версії на самій панелі
            {"delay": {"seconds": 2}},
            {"action": "button.press", "target": {"entity_id": BTN}},
            {"wait_template": "{{ (state_attr('%s', 'latest_version') or '')[:19] == ver }}" % UPD,
             "timeout": "00:01:30", "continue_on_timeout": False},
            {"action": "persistent_notification.create",
             "data": {"title": "Прошивка панелі", "message": "Встановлюю {{ ver }} — панель ~1 хв без екрана й голосу.",
                      "notification_id": "panel_fw"}},
            {"action": "update.install", "target": {"entity_id": UPD}},
            # після встановлення — головний manifest назад на найновішу збірку (без "choice"): інакше HA й далі показував би
            # «є оновлення» на вибрану версію
            {"wait_template": "{{ (state_attr('%s', 'installed_version') or '')[:19] == ver }}" % UPD,
             "timeout": "00:05:00", "continue_on_timeout": True},
            # 08.11: «Встановлюю…» висіло в дзвіночку й після успіху — тепер успіх прибирає його, невдача — пояснює
            {"if": [{"condition": "template",
                     "value_template": "{{ (state_attr('%s', 'installed_version') or '')[:19] == ver }}" % UPD}],
             "then": [{"action": "persistent_notification.dismiss", "data": {"notification_id": "panel_fw"}}],
             "else": [{"action": "persistent_notification.create",
                       "data": {"title": "Прошивка панелі",
                                "message": "Не вдалося встановити {{ ver }}: за 5 хв панель не повідомила нової версії "
                                           "(стоїть {{ (state_attr('%s', 'installed_version') or 'невідомо')[:19] }})." % UPD,
                                "notification_id": "panel_fw"}}]},
            {"action": "downloader.download_file",
             "data": {"url": "http://127.0.0.1:8123/local/panel_ota/archive/latest.json",
                      "subdir": "www/panel_ota", "filename": "manifest.json", "overwrite": True}},
            {"delay": {"seconds": 2}},
            {"action": "button.press", "target": {"entity_id": BTN}},
        ],
    }
    print("скрипт:", rest("POST", "/api/config/script/config/panel_fw_install", script))
    print("вибір версій:", sel)


if __name__ == "__main__":
    main()
