# -*- coding: utf-8 -*-
"""Українські назви сутностей, що мали англійські слова (видно в журналі, історії, вікнах сутностей; на панелях
плитки й так підписані). Лише назви — entity_id не змінюються. Запуск: /usr/bin/python3 tools/rename_ua.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA
A = "binary_sensor.m_dnipro_ta_dniprovska_teritorialna_gromada_"
W = "sensor.washing_machine_"
WB = "binary_sensor.washing_machine_"
NAMES = {
    "binary_sensor.files_connected": "Тека копій на роутері: підключено",
    "binary_sensor.keenetic_gateway_wan_status": "Роутер: інтернет (WAN)",
    A + "air": "Повітряна тривога (Дніпро)", A + "artillery": "Загроза артобстрілу (Дніпро)",
    A + "chemical": "Хімічна загроза (Дніпро)", A + "urban_fights": "Вуличні бої (Дніпро)", A + "nuclear": "Радіаційна загроза (Дніпро)",
    WB + "child_lock": "Пральна машина: блокування від дітей", WB + "door_lock": "Пральна машина: замок дверцят",
    WB + "night_wash": "Пральна машина: нічне прання", WB + "remote_control": "Пральна машина: дистанційне керування",
    WB + "status": "Пральна машина: працює", WB + "steam": "Пральна машина: пара",
    W + "current_electricity_used": "Пральна машина: електрика за цикл", W + "current_water_used": "Пральна машина: вода за цикл",
    W + "detergent_level": "Пральна машина: засіб у дозаторі", W + "end_time": "Пральна машина: завершить о",
    W + "start_time": "Пральна машина: почала о", W + "error": "Пральна машина: помилка",
    W + "mean_water_consumption": "Пральна машина: вода в середньому", W + "remaining_rinse_iterations": "Пральна машина: залишилось полоскань",
    W + "remaining_time": "Пральна машина: залишилось", W + "spin_speed": "Пральна машина: віджим", W + "temperature": "Пральна машина: температура",
    W + "total_programs": "Пральна машина: програм усього", W + "total_water_used": "Пральна машина: вода (усього)",
    "sensor.backup_backup_manager_state": "Резервні копії: стан", "sensor.backup_last_successful_automatic_backup": "Резервні копії: остання вдала",
    "sensor.backup_next_scheduled_automatic_backup": "Резервні копії: наступна", "sensor.backup_last_attempted_automatic_backup": "Резервні копії: остання спроба",
    "sensor.collector_pn_e50000254566842481_collector_listener_status": "Логер інвертора: приймач у HA",
    "sensor.dell_files_volume_1_status_2": "dell-files: том 1, стан", "sensor.dell_files_volume_1_volume_used_2": "dell-files: том 1 зайнято",
    "sensor.files_syno_volume_1_status": "files_syno: том 1, стан", "sensor.files_syno_volume_1_volume_used": "files_syno: том 1 зайнято",
    "sensor.files_syno_volume_2_volume_used": "files_syno: том 2 зайнято",
    "sensor.home_assistant_core_cpu_percent": "Сервер HA: процесор", "sensor.home_assistant_core_memory_percent": "Сервер HA: пам'ять",
    "sensor.home_assistant_host_disk_free": "Сервер HA: вільно на диску", "sensor.home_assistant_host_disk_used": "Сервер HA: зайнято на диску",
    "sensor.keenetic_gateway_download_speed": "Роутер: отримання", "sensor.keenetic_gateway_upload_speed": "Роутер: передавання",
    "weather.forecast_home_assistant": "Погода",   # картка погоди писала «Forecast Квартира»
}
ha = HA()
E = {e["entity_id"]: e for e in ha.call({"type": "config/entity_registry/list"})["result"]}
ok = 0
for eid, name in NAMES.items():
    if eid not in E:
        print("немає:", eid); continue
    r = ha.call({"type": "config/entity_registry/update", "entity_id": eid, "name": name})
    ok += bool(r.get("success"))
print("перейменовано:", ok, "з", len(NAMES))
