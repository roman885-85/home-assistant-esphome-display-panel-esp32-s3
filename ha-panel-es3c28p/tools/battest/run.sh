#!/bin/zsh
# Перевірка акумулятора панелі на комп'ютері: той самий panel_battery.h, що в прошивці.
cd "$(dirname "$0")"
mkdir -p build
clang++ -std=c++17 -O2 -Wall -I stub -I ../../esphome battest.cpp -o build/battest || exit 2
./build/battest
