#!/bin/zsh
# Середовище збирання прошивки панелі на macOS (Intel і Apple Silicon).
#   zsh tools/setup/install_macos.sh
# Потрібен Python 3.12 (перевірено): з python.org (рекомендовано — https://www.python.org/downloads/macos/) або Homebrew
# (brew install python@3.12). Системний /usr/bin/python3 (3.9) для ESPHome застарий.
# Увага, Intel Mac: ESPHome попереджає, що з версії 2027.6 (чи раніше) на Intel macOS нові версії не ставитимуться —
# закріплена тут 2026.10.1 ставиться й працює; для нових версій ESPHome — Apple Silicon, Linux, Windows або Docker.
set -e
cd "${0:A:h}/../.."
PY=""
for c in python3.12 python3.13 python3.11 /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "Не знайдено Python 3.11–3.13. Поставте Python 3.12 з https://www.python.org/downloads/macos/ або: brew install python@3.12"
  exit 1
fi
echo "Python: $PY ($($PY --version))"
"$PY" tools/setup/setup_env.py "$@"
# USB: драйвер не потрібен (вбудований USB Serial/JTAG ESP32-S3 — порт /dev/cu.usbmodem…)
