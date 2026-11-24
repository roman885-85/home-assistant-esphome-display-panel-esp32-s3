#!/bin/bash
# Повна копія флешу ESP32-S3 шматками по 1 МБ (одне довге читання на комп'ютері обривається), з повторами.
# read_flash_chunks.sh <очікуваний MAC> <файл-результат>
set -u
WANT="$1"; OUT="$2"
. "$HOME/Documents/esp-sdr/env.sh" >/dev/null 2>&1
PORT=$(ls /dev/cu.usbmodem* 2>/dev/null | head -1)
python "$(dirname "$0")/check_board.py" "$WANT" || { echo "НЕ ТА ПЛАТА або немає порту — зупинка"; exit 3; }
TMP=$(mktemp -d)
for i in $(seq 0 15); do
  off=$(printf "0x%X" $((i * 0x100000)))
  for try in 1 2 3 4; do
    if python -m esptool --chip esp32s3 -p "$PORT" --before default_reset --after no_reset read_flash "$off" 0x100000 "$TMP/part$i.bin" >"$TMP/log$i.txt" 2>&1 && [ "$(stat -f %z "$TMP/part$i.bin" 2>/dev/null)" = "1048576" ]; then
      echo "шматок $i ($off): OK (спроба $try)"; break
    fi
    echo "шматок $i ($off): збій, спроба $try — $(grep -iE 'error|exception' "$TMP/log$i.txt" | tail -1)"; sleep 3
    PORT=$(ls /dev/cu.usbmodem* 2>/dev/null | head -1)
  done
  [ -f "$TMP/part$i.bin" ] && [ "$(stat -f %z "$TMP/part$i.bin")" = "1048576" ] || { echo "шматок $i не прочитано — зупинка"; exit 4; }
done
cat $(for i in $(seq 0 15); do echo "$TMP/part$i.bin"; done) > "$OUT"
echo "записано $OUT: $(stat -f %z "$OUT") байт"
rm -rf "$TMP"
