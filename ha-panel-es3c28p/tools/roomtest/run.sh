#!/bin/zsh
# Перевірка «Під кімнату» на комп'ютері: той самий код двигуна, процедури й обробки, що в прошивці, у моделі кімнати.
cd "$(dirname "$0")"
D=../../esphome/components/duplex_i2s
mkdir -p build
clang++ -std=c++17 -O2 -Wall -Wno-unused-function -I stub -I $D roomtest.cpp $D/room_sweep.cpp $D/room_tune.cpp $D/panel_dsp.cpp -o build/roomtest || exit 2
./build/roomtest
