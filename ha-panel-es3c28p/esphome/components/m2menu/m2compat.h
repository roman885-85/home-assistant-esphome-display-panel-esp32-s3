#pragma once
// Сумісність коду меню ПОТУЖНОГО РАДІО (source/yoRadio/src/m2) з ESPHome: шрифти у форматі Adafruit GFX (структури ті
// самі, що в Adafruit_GFX — шрифти fonts/*.h згенеровано tools/make_aafonts.py радіо), millis(), PROGMEM, переклад.
// Код меню — як у радіо; міняються лише точки стику з панеллю (вивід — pui, дотики — touch_latch через pui, дані — HA).
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "esphome/core/hal.h"

#ifndef PROGMEM
#define PROGMEM
#endif

typedef struct {
  uint16_t bitmapOffset;
  uint8_t width;
  uint8_t height;
  uint8_t xAdvance;
  int8_t xOffset;
  int8_t yOffset;
} GFXglyph;

typedef struct {
  uint8_t *bitmap;
  GFXglyph *glyph;
  uint16_t first;
  uint16_t last;
  uint8_t yAdvance;
} GFXfont;

using esphome::millis;

namespace m2 {
// у радіо — таблиця перекладу (m2lang); панель українська
inline const char *tr(const char *uk) { return uk; }
}  // namespace m2
