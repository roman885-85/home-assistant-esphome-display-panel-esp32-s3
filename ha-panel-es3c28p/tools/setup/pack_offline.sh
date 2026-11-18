#!/usr/bin/env bash
# Офлайн-копія робочого середовища збирання (на випадок, коли ESPHome 2026.10.1, ESP-IDF 5.5.6 чи компілятор уже не
# скачати — або вони перестануть ставитись на цю систему, як ESPHome на Intel Mac з 2027.6).
#
#   bash tools/setup/pack_offline.sh pack <тека-призначення>     — архів .venv проєкту + кеш ESPHome (~2 ГБ стиснено ~0,8)
#   bash tools/setup/pack_offline.sh unpack <архів.tar.gz>        — розгорнути назад (ті самі шляхи, той самий користувач)
#
# Відновлюється лише на такій самій системі (ОС, процесор) і з тим самим шляхом до проєкту: у .venv шляхи абсолютні.
# Зберігати — на NAS чи зовнішньому диску, не в git (обсяг). Після розгортання: python3 tools/setup/setup_env.py --check.
set -e
cd "$(dirname "$0")/../.."
case "$(uname -s)" in
  Darwin) CACHE="$HOME/Library/Caches/esphome" ;;
  *)      CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/esphome" ;;
esac
cmd="${1:-}"; arg="${2:-}"
if [ "$cmd" = "pack" ] && [ -n "$arg" ]; then
  [ -d .venv ] || { echo "немає .venv — спершу tools/setup/setup_env.py"; exit 1; }
  [ -d "$CACHE" ] || { echo "немає кешу ESPHome ($CACHE) — спершу зібрати прошивку"; exit 1; }
  name="ha-panel-build-env-$(uname -s)-$(uname -m)-$(date +%Y%m%d).tar.gz"
  free=$(df -k "$arg" | awk 'NR==2 {print $4}')
  [ "${free:-0}" -gt 3000000 ] || { echo "на $arg вільно менше 3 ГБ — архів не вміститься"; exit 1; }
  echo "пакую .venv і $CACHE → $arg/$name"
  tar -czf "$arg/$name" -C "$PWD" .venv -C "$(dirname "$CACHE")" "$(basename "$CACHE")"
  ls -lh "$arg/$name"
  echo "проєкт: $PWD (розгортати в той самий шлях)" > "$arg/$name.txt"
elif [ "$cmd" = "unpack" ] && [ -f "$arg" ]; then
  echo "розгортаю $arg: .venv → $PWD, кеш → $(dirname "$CACHE")"
  mkdir -p "$(dirname "$CACHE")"
  tar -xzf "$arg" -C "$PWD" .venv
  tar -xzf "$arg" -C "$(dirname "$CACHE")" "$(basename "$CACHE")"
  echo "готово; перевірка: python3 tools/setup/setup_env.py --check"
else
  sed -n '2,10p' "$0"; exit 1
fi
