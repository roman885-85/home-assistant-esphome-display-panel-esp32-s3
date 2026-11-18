#pragma once
// Стик меню з панеллю (у радіо — m2menu.cpp і spidma): вивід смугами через pui, шапка (годинник, сигнал Wi-Fi),
// затемнення підсвітки на відкриття й закриття, «меню закрилось». Реалізація — m2menu.cpp.
#include "m2compat.h"

namespace m2 {
int8_t bridgeRssi();
bool bridgeClock(char *out, uint8_t cap, uint8_t &minute);
void bridgeClosed();             /* меню закрилось: екран — знову сторінки pui */
void bridgeFade(uint16_t level);  /* підсвітка під час затемнення: 0…bridgeBright(), 0xFFFF — як була */
uint16_t bridgeBright();
uint16_t *bridgeStrip(uint8_t i);
int32_t bridgeStripPx();
void bridgeSend(int16_t x, int16_t y, int16_t w, int16_t h, uint16_t *buf);
void bridgeWait();
// потік смуг одним записом (перехід меню): вікно → смуги без команд; перед записом у буфер — bridgeStreamFree(1)
void bridgeStreamBegin(int16_t x, int16_t y, int16_t w, int16_t h);
void bridgeStreamPut(uint16_t *buf, uint32_t bytes);
void bridgeStreamFree(uint32_t inflight);
void bridgeStreamEnd();
// 16.11 (Т153): відкриття й закриття меню — зсувом, як сторінки: копія екрана сторінок (звичайний порядок байтів) і
// «намалюй сторінки в копію, на екран не шли»
uint16_t *bridgeScreen();
void bridgeRenderPui();
}  // namespace m2
