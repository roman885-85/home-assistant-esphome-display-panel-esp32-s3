#!/bin/zsh
# Прошивка панелі по USB (лише ця плата!): звірка серійного номера USB = MAC, порт ніким не зайнятий,
# запис factory.bin з 0x0 БЕЗ стирання (налаштування в NVS лишаються), потім журнал завантаження.
#   tools/flash.sh            — записати зібрану прошивку
#   tools/flash.sh --erase    — зі стиранням усієї пам'яті (як перша прошивка)
set -u
set -o pipefail
cd "${0:A:h}/.."
WANT="AA:BB:CC:DD:EE:05"
IMG=esphome/.esphome/build/ha-panel/build/firmware.factory.bin
[ -f "$IMG" ] || { echo "немає $IMG — спершу зібрати"; exit 1; }
n=$(ioreg -p IOUSB -l -w0 | grep -c '"USB Vendor Name" = "Espressif"')
sn=$(ioreg -p IOUSB -l -w0 | grep -E '"USB Serial Number" = "[0-9A-F:]{17}"' | sed 's/.*= "//;s/"//' | head -1)
port=$(ls /dev/cu.usbmodem* 2>/dev/null | head -1)
busy=$(ps -axo pid,command | grep -E '[e]sptool|[d]ump_flash|[m]premote|[r]eset\.py|[s]elftest|[c]md\.py|[s]creenshot\.py|[b]oot_log')
[ "$n" = "1" ] || { echo "СТОП: плат Espressif $n (має бути одна)"; exit 3; }
[ "$sn" = "$WANT" ] || { echo "СТОП: серійний USB $sn, а треба $WANT"; exit 3; }
[ -n "$port" ] || { echo "СТОП: порту немає"; exit 2; }
[ -z "$busy" ] || { echo "СТОП: порт у роботі:\n$busy"; exit 4; }
[ -z "$(lsof $port 2>/dev/null)" ] || { echo "СТОП: $port відкрито іншим процесом"; exit 4; }
echo "плата $sn на $port — шию $(stat -f %z "$IMG") Б"
ERASE=()
[ "${1:-}" = "--erase" ] && ERASE=(--erase-all)
.venv/bin/python -m esptool --chip esp32s3 -p "$port" --before default-reset --after no-reset write-flash "${ERASE[@]}" 0x0 "$IMG" 2>&1 \
  | grep -v "^Writing at" | tail -8 || exit 5
.venv/bin/python tools/boot_log.py 45
