#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Збирання прошивки панелі — однаково на macOS, Linux і Windows (те саме, що tools/build.sh на комп'ютері).

  python3 tools/build.py              — зібрати esphome/ha-panel.yaml
  python3 tools/build.py --clean      — зібрати з нуля (після оновлення ESPHome чи дивних помилок збирання)

Результат: esphome/.esphome/build/ha-panel/build/firmware.factory.bin (повний образ для USB, з адреси 0x0)
і firmware.ota.bin (для оновлення по мережі через HA — tools/publish_ota.py).
Щоразу нова версія (= час збирання): файл build_info_data.cpp видаляється перед збиранням — інакше ESPHome лишає
старий час, коли змінились лише заголовки з includes, і HA не пропонує оновлення (08.11.2026).
ESPHOME_PCH_ENABLE=0 — передкомпільовані заголовки вимкнено: з ними на цій збірці змінений .h іноді не перезбирався."""
import os
import shutil
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WIN = os.name == "nt"
ESPHOME = os.path.join(ROOT, ".venv", "Scripts" if WIN else "bin", "esphome.exe" if WIN else "esphome")
BUILD = os.path.join(ROOT, "esphome", ".esphome", "build", "ha-panel")


def main():
    if not os.path.exists(ESPHOME):
        sys.exit("немає .venv з ESPHome — спершу: python3 tools/setup/setup_env.py")
    if not os.path.exists(os.path.join(ROOT, "esphome", "secrets.yaml")):
        sys.exit("немає esphome/secrets.yaml — скопіюйте secrets.example.yaml і впишіть свої значення (docs/ЗБІРКА.md)")
    args = [a for a in sys.argv[1:] if a != "--clean"]
    if "--clean" in sys.argv and os.path.isdir(BUILD):
        print("видаляю", BUILD)
        shutil.rmtree(BUILD)
    info = os.path.join(BUILD, "src", "esphome", "core", "build_info_data.cpp")
    if os.path.exists(info):
        os.remove(info)
    env = dict(os.environ, ESPHOME_PCH_ENABLE="0", IDF_PY_BUILD_JOBS=os.environ.get("IDF_PY_BUILD_JOBS", "4"))
    r = subprocess.call([ESPHOME, "compile", "ha-panel.yaml"] + args, cwd=os.path.join(ROOT, "esphome"), env=env)
    if r == 0:
        print("\nГотово:", os.path.join(BUILD, "build", "firmware.factory.bin"))
    sys.exit(r)


if __name__ == "__main__":
    main()
