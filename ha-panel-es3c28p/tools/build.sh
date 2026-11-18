#!/bin/zsh
# Збирання прошивки панелі: tools/build.sh [ключі esphome compile]. Щоразу НОВА версія (= час збирання): ESPHome оновлює
# build_info лише коли змінились джерела компонентів або конфігурація, а зміна самого заголовка з includes
# (voice_heard.h, 08.11) лишала старий час — HA вважав прошивку тією самою й не пропонував оновлення.
cd "${0:A:h}/../esphome" || exit 1
# лише .cpp: без нього ESPHome вважає build_info застарілим і пише обидва файли заново; .h за змістом той самий — його
# дата не змінюється, і решта джерел не перезбирається (видалення .h коштувало повного перезбирання, ~15 хв)
rm -f .esphome/build/ha-panel/src/esphome/core/build_info_data.cpp
ESPHOME_PCH_ENABLE=0 IDF_PY_BUILD_JOBS=4 ../.venv/bin/esphome compile ha-panel.yaml "$@"
