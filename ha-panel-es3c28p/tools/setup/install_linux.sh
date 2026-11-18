#!/usr/bin/env bash
# Середовище збирання прошивки панелі на Linux (Debian/Ubuntu, Fedora, Arch).
#   bash tools/setup/install_linux.sh
set -e
cd "$(dirname "$0")/../.."
PY=""
for c in python3.12 python3.13 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)'; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "Не знайдено Python 3.11–3.13. Поставте, напр.:"
  echo "  Debian/Ubuntu: sudo apt install python3 python3-venv python3-pip"
  echo "  Fedora:        sudo dnf install python3.12"
  echo "  Arch:          sudo pacman -S python"
  exit 1
fi
# venv у Debian/Ubuntu — окремим пакетом
if ! "$PY" -c 'import venv, ensurepip' 2>/dev/null; then
  echo "Немає модуля venv: sudo apt install python3-venv (або python3.12-venv)"; exit 1
fi
echo "Python: $PY ($($PY --version))"
"$PY" tools/setup/setup_env.py "$@"
# USB-порт (/dev/ttyACM0) без sudo: користувач має бути в групі dialout (Debian/Ubuntu) чи uucp (Arch)
if ! id -nG | grep -qwE 'dialout|uucp'; then
  echo
  echo "Для прошивки по USB додайте себе в групу порту й перезайдіть у систему:"
  echo "  sudo usermod -aG dialout \$USER     # Debian/Ubuntu/Fedora"
  echo "  sudo usermod -aG uucp \$USER        # Arch"
fi
