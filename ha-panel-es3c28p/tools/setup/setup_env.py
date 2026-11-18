#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Підготовка середовища збирання прошивки панелі — однаково на macOS, Linux і Windows.

  python3 tools/setup/setup_env.py           — створити .venv у корені проєкту й поставити ESPHome точної версії
  python3 tools/setup/setup_env.py --tools   — ще й пакети для інструментів перевірки (numpy, pillow)
  python3 tools/setup/setup_env.py --check   — лише перевірити, що все на місці

Потрібен Python 3.11–3.13 (перевірено на 3.12). Компілятор (xtensa-esp32s3-elf), ESP-IDF 5.5.6 і CMake/Ninja
ESPHome завантажить сам під час першого збирання (~1,5 ГБ, 10–20 хв) — інтернет на перше збирання потрібен.
Далі збирання — tools/build.py, прошивка по USB — tools/flash.py (докладно — docs/ЗБІРКА.md)."""
import os
import subprocess
import sys
import venv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
VENV = os.path.join(ROOT, ".venv")
WIN = os.name == "nt"
PY = os.path.join(VENV, "Scripts" if WIN else "bin", "python.exe" if WIN else "python")


def run(*cmd):
    print("→", " ".join(cmd))
    subprocess.check_call(list(cmd))


def check():
    """Чи є .venv і чи ставиться в ньому ESPHome потрібної версії; повертає True/False."""
    want = open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8").read()
    ver = [l.split("==")[1].strip() for l in want.splitlines() if l.startswith("esphome==")][0]
    if not os.path.exists(PY):
        print("немає .venv — запустіть без --check")
        return False
    out = subprocess.run([PY, "-m", "esphome", "version"], capture_output=True, text=True)
    got = (out.stdout + out.stderr)
    have = [l.split("Version:")[1].strip() for l in got.splitlines() if l.startswith("Version:")]
    ok = bool(have) and have[0] == ver
    print("ESPHome у .venv:", have[0] if have else "не відповідає", "| потрібна", ver, "— гаразд" if ok else "— НЕ ТА")
    if "Intel Mac" in got:
        print("  (ESPHome попереджає: нові версії на Intel Mac не ставитимуться — ця, закріплена, працює)")
    secrets = os.path.join(ROOT, "esphome", "secrets.yaml")
    if not os.path.exists(secrets):
        print("немає esphome/secrets.yaml — скопіюйте esphome/secrets.example.yaml і впишіть свої значення")
        ok = False
    return ok


def main():
    if sys.version_info < (3, 11) or sys.version_info >= (3, 14):
        sys.exit("Потрібен Python 3.11–3.13, а це %s. Як поставити — docs/ЗБІРКА.md." % sys.version.split()[0])
    if "--check" in sys.argv:
        sys.exit(0 if check() else 1)
    if not os.path.exists(PY):
        print("створюю", VENV)
        venv.EnvBuilder(with_pip=True).create(VENV)
    run(PY, "-m", "pip", "install", "--upgrade", "pip")
    run(PY, "-m", "pip", "install", "-r", os.path.join(ROOT, "requirements.txt"))
    if "--tools" in sys.argv:
        run(PY, "-m", "pip", "install", "-r", os.path.join(ROOT, "requirements-tools.txt"))
    check()
    print("\nГотово. Далі: python3 tools/build.py (перше збирання довге — ESPHome качає компілятор і ESP-IDF).")


if __name__ == "__main__":
    main()
