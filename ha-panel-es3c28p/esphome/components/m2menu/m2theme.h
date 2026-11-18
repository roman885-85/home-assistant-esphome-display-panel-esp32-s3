/*  Меню (з ПОТУЖНОГО РАДІО, src/m2/m2theme.h): кольори, розміри, шрифти — у гамі панелі (ha-panel.yaml: c_bg, c_card…;
    акцент — синій панелі замість жовтого радіо).  */
#ifndef m2theme_h
#define m2theme_h
#include "m2compat.h"
#include "font_m2Title.h"
#include "font_m2Mid.h"
#include "font_m2Row.h"
#include "font_m2RowB.h"
#include "font_m2Sm.h"
#include "font_m2SmB.h"
#include "font_m2Key.h"

namespace m2 {

constexpr uint16_t RGB(uint8_t r, uint8_t g, uint8_t b){ return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3); }

/* 17.11 23:4x (власник: «вместо серого фона ... сделай абсолютно черный фон (для лучшей контрастности изображения)»;
   о 23:53: «полоски ... и другие элементы черными делать не нужно было - только фон»): C_PAGEBG — тло сторінок меню —
   чорне (смуга вгорі — перехід від C_BGTOP до нього); C_BG і C_BGTOP — як були (від них рахуються кольори елементів) */
const uint16_t C_PAGEBG = RGB(0x00, 0x00, 0x00);   /* тло сторінок */
const uint16_t C_BG     = RGB(0x0E, 0x12, 0x16);   /* c_bg */
const uint16_t C_BGTOP  = RGB(0x16, 0x1C, 0x22);   /* c_bar */
const uint16_t C_SURF   = RGB(0x1C, 0x24, 0x2C);   /* c_card — картки */
const uint16_t C_SURF2  = RGB(0x2A, 0x36, 0x42);   /* кнопки на картках, доріжки */
const uint16_t C_LINE   = RGB(0x2C, 0x38, 0x44);   /* роздільники */
const uint16_t C_TXT    = RGB(0xE8, 0xEE, 0xF2);   /* c_text */
const uint16_t C_TXT2   = RGB(0xB4, 0xC0, 0xCA);   /* c_dim — другорядне; світліше з 06.11 («серый плохо воспринимается») */
const uint16_t C_TXT3   = RGB(0x5C, 0x66, 0x70);   /* вимкнене */
const uint16_t C_ACC    = RGB(0x34, 0x98, 0xDB);   /* c_blue — акцент панелі */
const uint16_t C_ACCTXT = RGB(0xFF, 0xFF, 0xFF);   /* текст на акценті */
const uint16_t C_KNOB   = RGB(250, 250, 248);
const uint16_t C_ORANGE = RGB(0xF3, 0x9C, 0x12);
const uint16_t C_BLUE   = RGB(0x34, 0x98, 0xDB);
const uint16_t C_TEAL   = RGB(52, 211, 160);
const uint16_t C_VIOLET = RGB(176, 124, 255);
const uint16_t C_RED    = RGB(0xE7, 0x4C, 0x3C);
const uint16_t C_GREY   = RGB(152, 162, 176);
const uint16_t C_PINK   = RGB(255, 99, 160);
const uint16_t C_GREEN  = RGB(0x2E, 0xCC, 0x71);
const uint16_t C_YELLOW = RGB(0xF1, 0xC4, 0x0F);
const uint16_t C_REC    = RGB(235, 60, 60);

const int16_t SW = 320, SH = 240;
const int16_t HDR = 40;                        /* шапка */
const int16_t CH = SH - HDR;                   /* висота вмісту */
const int16_t MX = 10;                         /* поля карток */
const int16_t CWID = SW - 2 * MX;              /* ширина картки */
const uint8_t R_CARD = 12, R_BTN = 10, R_BADGE = 7;

#define F_TITLE (&m2Title)
#define F_BIG   (&m2Mid)
#define F_MID   (&m2Mid)
#define F_ROW   (&m2Row)
#define F_ROWB  (&m2RowB)
#define F_SM    (&m2Sm)
#define F_SMB   (&m2SmB)
#define F_KEY   (&m2Key)
#define F_TINY  (&m2Sm)
#define F_POP   (&m2Mid)

}  // namespace m2
#endif
