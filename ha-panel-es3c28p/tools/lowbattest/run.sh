#!/bin/zsh
# Перевірка рішень сну при розряді (components/lowbat_guard/lowbat_logic.h) на комп'ютері — той самий заголовок, що в прошивці.
cd "$(dirname "$0")"
mkdir -p build
clang++ -std=c++17 -O2 -Wall -I ../../esphome/components/lowbat_guard -I ../../esphome -I ../battest/stub lowbattest.cpp -o build/lowbattest || exit 2
./build/lowbattest
