#pragma once
// Текст і значки шрифтами ESPHome (ті самі Roboto/Montserrat/MDI, що були на панелі) через m2::Gfx::mask —
// згладжені 4-бітові гліфи, UTF-8, вирівнювання, «…» при обрізанні; для руху — дробові координати (maskf).
#include <cstdint>
#include "esphome/components/font/font.h"
#include "esphome/components/m2menu/m2gfx.h"

namespace esphome::pui {

using Font = esphome::font::Font;

enum : uint8_t { AL_L = 0, AL_C = 1, AL_R = 2 };

// наступний символ UTF-8 (0 — кінець рядка)
uint32_t utf8_next(const char *&s);
int text_w(Font *f, const char *s);
int line_h(Font *f);
// y — верх рядка (як у написів LVGL); box_w — ширина поля для вирівнювання й обрізання (0 — без обрізання)
int text(m2::Gfx &g, Font *f, int x, int y, const char *s, uint16_t col, uint8_t align = AL_L, int box_w = 0,
         uint8_t opa = 255);
// один гліф (значок MDI) з дробовим положенням; cx, cy — центр видимої частини гліфа
void icon_c(m2::Gfx &g, Font *f, uint32_t cp, float cx, float cy, uint16_t col, uint8_t opa = 255);
// значок за верхнім лівим кутом рядка (як label у LVGL)
void icon(m2::Gfx &g, Font *f, uint32_t cp, int x, int y, uint16_t col, uint8_t opa = 255);
// розмір видимої частини гліфа
bool glyph_box(Font *f, uint32_t cp, int &w, int &h);
// 16.11 (Т154): на скільки зсунути двокрапку часу, щоб вона стала посередині цифр (з контурів «0» і «:» шрифту);
// text()/textf() роблять це самі для «:» між цифрами — окрему двокрапку (мигаючу) зсувати вручну
int colon_dy(Font *f);
// ширина перших n байтів рядка
int text_wn(Font *f, const char *s, int n);
// текст із дробовим положенням (підстрибування, рух): x — лівий край, y — верх рядка
void textf(m2::Gfx &g, Font *f, float x, float y, const char *s, uint16_t col, uint8_t opa = 255);
// Текст із перенесенням слів у полі (x, y, w, h) — рядки за шириною й «\n»; scroll — зсув угору, точок.
// Повертає висоту всього тексту (щоб знати, чи прокручувати). draw = false — лише порахувати.
int text_wrap(m2::Gfx &g, Font *f, int x, int y, int w, int h, const char *s, uint16_t col, uint8_t align, float scroll,
              bool draw = true);

// RGB888 → RGB565
constexpr uint16_t c565(uint32_t c) {
  return (uint16_t) (((c >> 8) & 0xF800) | ((c >> 5) & 0x07E0) | ((c >> 3) & 0x001F));
}

}  // namespace esphome::pui
