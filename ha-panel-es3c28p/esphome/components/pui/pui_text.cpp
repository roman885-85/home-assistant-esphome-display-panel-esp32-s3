#include "pui_text.h"
#pragma GCC optimize("O2")
#include <cmath>
#include <cstring>

namespace esphome::pui {

uint32_t utf8_next(const char *&s) {
  const uint8_t c = (uint8_t) *s;
  if (c == 0) return 0;
  if (c < 0x80) { s++; return c; }
  int n = (c & 0xE0) == 0xC0 ? 1 : ((c & 0xF0) == 0xE0 ? 2 : ((c & 0xF8) == 0xF0 ? 3 : 0));
  uint32_t cp = n == 1 ? (c & 0x1F) : (n == 2 ? (c & 0x0F) : (c & 0x07));
  s++;
  for (int i = 0; i < n; i++) {
    const uint8_t d = (uint8_t) *s;
    if ((d & 0xC0) != 0x80) return 0xFFFD;
    cp = (cp << 6) | (d & 0x3F);
    s++;
  }
  return n == 0 ? 0xFFFD : cp;
}

// Кеш гліфів у внутрішній пам'яті (07.11): Font::find_glyph шукає двійковим пошуком по таблиці у флеші — до 8 звернень на
// символ, а кеш процесора на цій платі постійно витісняють слово-пробудження й Bluetooth (смуга 64×16 малювалась 2 мс).
// 128 комірок × 16 Б: символ → розміри й адреса картинки.
struct GC {
  uint32_t key;          // код символу | (номер шрифту + 1) << 24
  const uint8_t *data;
  int8_t adv, ox, oy;
  uint8_t w, h, ok;
};
static GC s_gc[128];
static Font *s_fonts[15];
static uint32_t font_key(Font *f) {
  for (uint32_t i = 0; i < 15; i++) {
    if (s_fonts[i] == f) return i + 1;
    if (s_fonts[i] == nullptr) {
      s_fonts[i] = f;
      return i + 1;
    }
  }
  return 15;
}
static const GC *gfind(Font *f, uint32_t cp) {
  const uint32_t key = (cp & 0xFFFFFF) | (font_key(f) << 24);
  GC &e = s_gc[((key * 2654435761u) >> 25) & 127];
  if (e.key == key) return e.ok ? &e : nullptr;
  const auto *g = f->find_glyph(cp);
  e.key = key;
  e.ok = g != nullptr;
  if (g != nullptr) {
    e.data = g->data;
    e.adv = (int8_t) g->advance;
    e.ox = (int8_t) g->offset_x;
    e.oy = (int8_t) g->offset_y;
    e.w = (uint8_t) g->width;
    e.h = (uint8_t) g->height;
  }
  return e.ok ? &e : nullptr;
}

static int adv(Font *f, uint32_t cp) {
  const GC *g = gfind(f, cp);
  if (g != nullptr) return g->adv;
  const GC *sp = gfind(f, ' ');
  return sp != nullptr ? sp->adv : f->get_height() / 3;
}

int text_w(Font *f, const char *s) {
  if (f == nullptr || s == nullptr) return 0;
  int w = 0;
  for (uint32_t cp; (cp = utf8_next(s)) != 0;) w += adv(f, cp);
  return w;
}

int line_h(Font *f) { return f != nullptr ? f->get_height() : 0; }

// 16.11 (Т154, власник: «в часах дисплея, точки находятся не на середине цифр»): двокрапку шрифт ставить на рівні рядкових
// літер — у великому годиннику на 3 точки нижче середини цифр, у рядку стану на 1,5. Для часу («12:21», «07:30» —
// двокрапка МІЖ цифрами) — зсув на різницю середин видимої частини «0» і «:» самого шрифту (рахується раз на шрифт).
// Двокрапки після слів («Напруга: …») — як були.
int colon_dy(Font *f) {
  static Font *cf[8] = {nullptr};
  static int8_t cd[8];
  for (int i = 0; i < 8; i++) {
    if (cf[i] == f) return cd[i];
    if (cf[i] == nullptr) {
      const GC *d = gfind(f, '0');
      int v = 0;
      if (d != nullptr) {
        const int dm2 = 2 * d->oy + d->h;          // подвоєна середина цифри (від верху рядка)
        const GC *c = gfind(f, ':');
        if (c != nullptr) {
          const int t = dm2 - (2 * c->oy + c->h);   // подвоєна різниця
          v = t >= 0 ? (t + 1) / 2 : -((-t + 1) / 2);   // до найближчого цілого
        }
      }
      cf[i] = f;
      cd[i] = (int8_t) v;
      return v;
    }
  }
  return 0;
}
static inline bool is_dig(uint32_t c) { return c >= '0' && c <= '9'; }

static void glyph(m2::Gfx &g, Font *f, const GC *gl, int x, int y, uint16_t col, uint8_t opa) {
  if (gl->w > 0 && gl->h > 0)
    g.mask((int16_t) (x + gl->ox), (int16_t) (y + gl->oy), (int16_t) gl->w, (int16_t) gl->h, gl->data, f->get_bpp(), col,
           opa);
}

int text(m2::Gfx &g, Font *f, int x, int y, const char *s, uint16_t col, uint8_t align, int box_w, uint8_t opa) {
  if (f == nullptr || s == nullptr || *s == 0) return 0;
  if (!g.visible(-2000, (int16_t) (y - 2), 4000, (int16_t) (f->get_height() + 4))) return 0;   // рядок не в цій смузі
  const int tw = text_w(f, s);
  int x0 = x;
  if (box_w > 0 && tw <= box_w) {
    if (align == AL_C) x0 = x + (box_w - tw) / 2;
    else if (align == AL_R) x0 = x + box_w - tw;
  } else if (box_w <= 0) {
    if (align == AL_C) x0 = x - tw / 2;
    else if (align == AL_R) x0 = x - tw;
  }
  // не влазить у поле — обрізати з «…»
  const bool cut = box_w > 0 && tw > box_w;
  const GC *ell = cut ? gfind(f, 0x2026) : nullptr;
  const int ell_w = ell != nullptr ? ell->adv : 0;
  int pen = x0;
  uint32_t prev = 0;
  for (uint32_t cp; (cp = utf8_next(s)) != 0;) {
    const GC *gl = gfind(f, cp);
    const int a = gl != nullptr ? gl->adv : adv(f, cp);
    if (cut && pen + a > x0 + box_w - ell_w) {
      if (ell != nullptr) glyph(g, f, ell, pen, y, col, opa);
      return box_w;
    }
    // двокрапка часу (між цифрами) — посередині цифр
    const int dy = cp == ':' && is_dig(prev) && is_dig((uint32_t) (uint8_t) *s) ? colon_dy(f) : 0;
    if (gl != nullptr) glyph(g, f, gl, pen, y + dy, col, opa);
    pen += a;
    prev = cp;
  }
  return pen - x0;
}

bool glyph_box(Font *f, uint32_t cp, int &w, int &h) {
  const GC *gl = f != nullptr ? gfind(f, cp) : nullptr;
  if (gl == nullptr) return false;
  w = gl->w;
  h = gl->h;
  return true;
}

void icon_c(m2::Gfx &g, Font *f, uint32_t cp, float cx, float cy, uint16_t col, uint8_t opa) {
  const GC *gl = f != nullptr ? gfind(f, cp) : nullptr;
  if (gl == nullptr || gl->w == 0) return;
  if (!g.visible((int16_t) (cx - gl->w / 2.0f - 1), (int16_t) (cy - gl->h / 2.0f - 1), (int16_t) (gl->w + 3),
                 (int16_t) (gl->h + 3)))
    return;
  g.maskf(cx - gl->w / 2.0f, cy - gl->h / 2.0f, (int16_t) gl->w, (int16_t) gl->h, gl->data, f->get_bpp(), col, opa);
}

void icon(m2::Gfx &g, Font *f, uint32_t cp, int x, int y, uint16_t col, uint8_t opa) {
  const GC *gl = f != nullptr ? gfind(f, cp) : nullptr;
  if (gl != nullptr) glyph(g, f, gl, x, y, col, opa);
}

int text_wn(Font *f, const char *s, int n) {
  if (f == nullptr || s == nullptr) return 0;
  const char *end = s + n;
  int w = 0;
  while (s < end && *s) {
    const uint32_t cp = utf8_next(s);
    if (cp == 0) break;
    w += adv(f, cp);
  }
  return w;
}

void textf(m2::Gfx &g, Font *f, float x, float y, const char *s, uint16_t col, uint8_t opa) {
  if (f == nullptr || s == nullptr) return;
  if (!g.visible(-2000, (int16_t) (y - 2), 4000, (int16_t) (f->get_height() + 4))) return;
  float pen = x;
  uint32_t prev = 0;
  for (uint32_t cp; (cp = utf8_next(s)) != 0;) {
    const GC *gl = gfind(f, cp);
    const int dy = cp == ':' && is_dig(prev) && is_dig((uint32_t) (uint8_t) *s) ? colon_dy(f) : 0;   // час — як у text()
    if (gl != nullptr && gl->w > 0 && gl->h > 0)
      g.maskf(pen + gl->ox, y + gl->oy + dy, (int16_t) gl->w, (int16_t) gl->h, gl->data, f->get_bpp(), col, opa);
    pen += gl != nullptr ? gl->adv : adv(f, cp);
    prev = cp;
  }
}

int text_wrap(m2::Gfx &g, Font *f, int x, int y, int w, int h, const char *s, uint16_t col, uint8_t align, float scroll,
              bool draw) {
  if (f == nullptr || s == nullptr) return 0;
  const int lh = f->get_height();
  int ly = 0;
  const char *p = s;
  m2::Rect prev;
  if (draw) prev = g.narrow((int16_t) x, (int16_t) y, (int16_t) w, (int16_t) h);
  const int sy = (int) lroundf(scroll);
  while (*p) {
    // рядок: якомога більше слів, що влазять у w
    const char *ls = p, *best = nullptr;
    const char *q = p;
    while (*q && *q != '\n') {
      const char *we = q;
      while (*we && *we != ' ' && *we != '\n') we++;
      if (text_wn(f, ls, (int) (we - ls)) > w && best != nullptr) break;
      best = we;
      if (*we == ' ') we++;
      q = we;
      if (text_wn(f, ls, (int) (best - ls)) > w) break;   // одне слово ширше за поле — хай обріжеться
    }
    const char *le = best != nullptr ? best : q;
    if (le == ls && *le && *le != '\n') {   // порожній рядок не з «\n» — уперлось у дуже довге слово
      while (*le && *le != ' ' && *le != '\n') le++;
    }
    if (draw) {
      const int yy = y + ly - sy;
      if (yy + lh > y && yy < y + h) {
        char buf[160];
        int n = (int) (le - ls);
        if (n > (int) sizeof buf - 1) n = sizeof buf - 1;
        memcpy(buf, ls, n);
        buf[n] = 0;
        text(g, f, x, yy, buf, col, align, w);
      }
    }
    ly += lh;
    p = le;
    while (*p == ' ') p++;
    if (*p == '\n') p++;
  }
  if (draw) g.restore(prev);
  return ly;
}

}  // namespace esphome::pui
