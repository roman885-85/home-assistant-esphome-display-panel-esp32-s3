// Малювання сторінок панелі без LVGL: та сама розмітка, що була в ha-panel.yaml (координати, шрифти, кольори), але
// примітивами m2::Gfx — згладжені краї, дробові координати для руху. Усе малюється з обрізанням g: задача дисплея
// перемальовує лише ділянки, де щось рухається, і ціле — коли змінились дані.
#include "pui_int.h"
#ifdef USE_ESP32
#pragma GCC optimize("O2")
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <esp_heap_caps.h>

namespace esphome::pui {


static inline int lh(Font *f) { return f != nullptr ? f->get_height() : 16; }
static inline const Label &LB(View &v, int id) { return v.m->L[id]; }

Geo *GEO = nullptr;
uint8_t g_where = WH_NONE;
// місце напису: поле (якщо задано ширину) або сам текст; угору — запас на підстрибування
Rect label_rect(Font *f, int x, int y, uint8_t al, int bw, const char *t) {
  int x0 = x, w = bw;
  if (bw <= 0) {
    w = text_w(f, t);
    if (al == AL_C) x0 = x - w / 2;
    else if (al == AL_R) x0 = x - w;
  }
  return Rect((int16_t) (x0 - 1), (int16_t) (y - 6), (int16_t) (w + 2), (int16_t) (lh(f) + 7));
}

// напис зі слота моделі: схований, «дихання», підстрибування
static void label(Gfx &g, View &v, int id, Font *f, int x, int y, uint8_t al = AL_L, int bw = 0) {
  const Label &l = LB(v, id);
  if (GEO != nullptr) {
    Geo &q = GEO[id];
    q.x = (int16_t) x;
    q.y = (int16_t) y;
    q.bw = (int16_t) bw;
    q.al = al;
    q.f = f;
    q.where = g_where;
  }
  if (l.hidden || l.t[0] == 0) return;
  if (!g.visible(-2000, (int16_t) (y - 6), 4000, (int16_t) (lh(f) + 7))) return;   // рядок не в цій смузі
  const uint8_t opa = v.pre ? 255 : pulse_opa(l, v.now);
  const uint16_t c = c565(l.col);
  if (!v.pre && v.bt0[id]) {
    const float k = (float) (v.now - v.bt0[id]) / 450.0f;
    const float dy = -5.0f * sinf(clamp01(k) * 3.14159265f);
    int x0 = x;
    const int tw = text_w(f, l.t);
    if (al == AL_C) x0 = bw > 0 ? x + (bw - tw) / 2 : x - tw / 2;
    else if (al == AL_R) x0 = bw > 0 ? x + bw - tw : x - tw;
    textf(g, f, (float) x0, (float) y + dy, l.t, c, opa);
    return;
  }
  text(g, f, x, y, l.t, c, al, bw, opa);
}
// напис по центру поля за висотою (align: LEFT_MID у LVGL)
static void label_mid(Gfx &g, View &v, int id, Font *f, int x, int y, int h, uint8_t al = AL_L, int bw = 0) {
  label(g, v, id, f, x, y + (h - lh(f)) / 2, al, bw);
}
static void stext(Gfx &g, Font *f, int x, int y, const char *s, uint16_t c, uint8_t al = AL_L, int bw = 0, uint8_t opa = 255) {
  text(g, f, x, y, s, c, al, bw, opa);
}

// смужка з дробовою довжиною (вказівник під кнопками, стовпчики): ціла частина й згладжений край
// стовпчик знизу вгору з дробовою висотою (верхній рядок — з прозорістю): «Споживання»
static void vbar(Gfx &g, int x, int base, int w, float h, uint16_t c) {
  if (h <= 0.05f) return;
  const float y = base - h;
  const int yi = (int) ceilf(y);
  if (base - yi > 0) g.fill((int16_t) x, (int16_t) yi, (int16_t) w, (int16_t) (base - yi), c);
  const float f = (float) yi - y;
  if (f > 0.01f) g.fillA((int16_t) x, (int16_t) (yi - 1), (int16_t) w, 1, c, (uint8_t) (clamp01(f) * 255));
}
static void hbar(Gfx &g, float x, int y, float w, int h, uint16_t c) {
  if (w <= 0) return;
  const int x0 = (int) floorf(x), x1 = (int) floorf(x + w);
  const float f0 = 1.0f - (x - x0), f1 = (x + w) - x1;
  if (x1 == x0) {
    g.fillA((int16_t) x0, (int16_t) y, 1, (int16_t) h, c, (uint8_t) (w * 255));
    return;
  }
  if (f0 > 0.001f) g.fillA((int16_t) x0, (int16_t) y, 1, (int16_t) h, c, (uint8_t) (clamp01(f0) * 255));
  if (x1 - x0 - 1 > 0) g.fill((int16_t) (x0 + 1), (int16_t) y, (int16_t) (x1 - x0 - 1), (int16_t) h, c);
  if (f1 > 0.001f) g.fillA((int16_t) x1, (int16_t) y, 1, (int16_t) h, c, (uint8_t) (clamp01(f1) * 255));
}

// ================================================================ кільце заряду
// Кільце 144×144 у (4,30), товщина 12, від 135° до 45° за LVGL (у m2 — від 225° через верх, 270°). Рахується по точках
// лише смуги кільця в рядках, що зараз малюються (межі рядка — з радіусів), кут — швидким наближенням atan2 (похибка
// < 0,25°, ≈0,3 точки на краю); таблиця точок у PSRAM (перша спроба) читалась повільно — PSRAM ділять слово й Bluetooth.
static constexpr float RCX = 76.0f, RCY = 102.0f, RR = 66.0f, RHW = 6.0f, RSTART = 225.0f, RSPAN = 270.0f;

void ring_init() {}

// кут точки (dx, dy від центру) у градусах m2 (0 — угору, за годинниковою), 0…360
static inline float fast_angle(float dx, float dy) {
  // atan2(dx, -dy): наближення atan(z) ≈ z·(π/4 + 0,273·(1 − |z|)) для |z| ≤ 1
  const float ax = fabsf(dx), ay = fabsf(dy);
  const float mn = ax < ay ? ax : ay, mx = ax < ay ? ay : ax;
  const float z = mx > 0 ? mn / mx : 0;
  float a = z * (0.785398f + 0.273f * (1.0f - z));   // 0…π/4
  if (ax > ay) a = 1.570796f - a;                     // кут від осі «угору» (−dy) до (dx)
  // a — кут у першій чверті між віссю «угору» й точкою; розкласти за знаками
  float deg = a * 57.29578f;
  if (dy > 0) deg = 180.0f - deg;                     // нижня половина
  if (dx < 0) deg = 360.0f - deg;                     // ліва половина
  if (deg >= 360.0f) deg -= 360.0f;
  return deg;
}
// покриття відрізка дуги [s0, s1] (градуси від початку) у точці (u — її кут від початку, rc — поперек) з округлими кінцями
static inline float seg_cov(float px, float py, float u, float rc, float s0, float s1) {
  if (s1 - s0 < 0.05f) return 0;
  if (u >= s0 && u <= s1) return rc;
  float d0 = fabsf(u - s0), d1 = fabsf(u - s1);
  if (d0 > 180) d0 = 360 - d0;
  if (d1 > 180) d1 = 360 - d1;
  if ((d0 < d1 ? d0 : d1) > 7.5f) return 0;
  const float s = d0 < d1 ? s0 : s1;
  const float th = (RSTART + s) * 0.01745329f;
  const float cx = RCX + RR * sinf(th), cy = RCY - RR * cosf(th);
  const float ex = px + 0.5f - cx, ey = py + 0.5f - cy;
  return clamp01(RHW - sqrtf(ex * ex + ey * ey) + 0.5f);
}
static uint16_t soc_color(float pct) {
  const float t = pct * 10.0f;
  if (t <= 150) return C_RED;
  if (t < 350) return mix565(C_RED, C_YELLOW, (t - 150) / 200.0f);
  if (t < 600) return mix565(C_YELLOW, C_GREEN, (t - 350) / 250.0f);
  return C_GREEN;
}
// відблиск заряду: дуга до 24°, на початку шляху виростає з нуля, наприкінці стискається (як cfx_draw)
static bool hl_angles(View &v, float &a0, float &a1) {
  if (v.cdir == 0 || std::isnan(v.soc) || v.pre) return false;
  float span = RSPAN * fminf(v.soc, 100.0f) / 100.0f;
  if (span < 12) span = 12;
  const float u = v.cphase;
  const float ramp = u < 0.18f ? u / 0.18f : (u > 0.82f ? (1.0f - u) / 0.18f : 1.0f);
  const float len = 24.0f * ramp;
  const float head = (v.cdir > 0 ? u : 1.0f - u) * span;
  a0 = v.cdir > 0 ? head - len : head;
  a1 = v.cdir > 0 ? head : head + len;
  if (a0 < 0) a0 = 0;
  if (a1 > span) a1 = span;
  return a1 - a0 > 0.05f;
}
static void ring_draw(Gfx &g, View &v) {
  if (!g.visible(4, 30, 144, 144)) return;
  int16_t tx, ty, tw;
  uint16_t *px = g.raw(tx, ty, tw);
  const Rect c = g.clipRect();
  const bool known = !std::isnan(v.soc);
  const float sv = known ? RSPAN * fminf(fmaxf(v.soc, 0), 100) / 100.0f : 0;
  const uint16_t ic = known ? soc_color(v.soc) : C_GREEN;
  float h0 = 0, h1 = 0;
  const bool hl = hl_angles(v, h0, h1);
  const float ro = RR + RHW + 1.0f, ri = RR - RHW - 1.0f;
  int y0 = (int) floorf(RCY - ro), y1 = (int) ceilf(RCY + ro);
  if (y0 < c.y) y0 = c.y;
  if (y1 > c.y + c.h - 1) y1 = c.y + c.h - 1;
  for (int py = y0; py <= y1; py++) {
    const float dy = py + 0.5f - RCY;
    if (fabsf(dy) > ro) continue;
    const float xo = sqrtf(ro * ro - dy * dy), xi = fabsf(dy) < ri ? sqrtf(ri * ri - dy * dy) : 0.0f;
    // ліва й права частини кільця в цьому рядку (угорі й унизу — одна)
    const int xs[2][2] = {{(int) floorf(RCX - xo), (int) ceilf(RCX - xi)}, {(int) floorf(RCX + xi), (int) ceilf(RCX + xo)}};
    for (int k = 0; k < 2; k++) {
      int xa = xs[k][0], xb = xs[k][1];
      if (k == 1 && xi == 0.0f) break;                 // одна частина — уже пройдено (див. нижче)
      if (xi == 0.0f) xb = xs[1][1];
      if (xa < c.x) xa = c.x;
      if (xb > c.x + c.w - 1) xb = c.x + c.w - 1;
      uint16_t *row = px + (py - ty) * tw - tx;
      for (int x = xa; x <= xb; x++) {
        const float dx = x + 0.5f - RCX;
        const float d = sqrtf(dx * dx + dy * dy);
        const float band = fabsf(d - RR);
        if (band > RHW + 1.0f) continue;
        const float rc = clamp01(RHW - band + 0.5f);
        float u = fast_angle(dx, dy) - RSTART;
        if (u < 0) u += 360.0f;
        uint16_t col = C_PAGE;   // кружок лежить на тлі сторінки: краї згладжуються до нього (17.11 — чорного)
        const float ct = seg_cov(x, py, u, rc, 0, RSPAN);
        if (ct > 0) col = Gfx::blend(col, C_TRACK, (uint8_t) (ct * 255));
        if (sv > 0.05f) {
          const float ci = seg_cov(x, py, u, rc, 0, sv);
          if (ci > 0) col = Gfx::blend(col, ic, (uint8_t) (ci * 255));
        }
        if (hl) {
          const float ch = seg_cov(x, py, u, rc, h0, h1);
          if (ch > 0) col = Gfx::blend(col, 0xFFFF, (uint8_t) (ch * 140));
        }
        row[x] = col;
      }
    }
  }
}
// межі дуги [a0, a1] (градуси від початку) на екрані — для перемальовування лише відблиску
static Rect arc_rect(float a0, float a1) {
  float x0 = 1e9f, y0 = 1e9f, x1 = -1e9f, y1 = -1e9f;
  for (int k = 0; k <= 8; k++) {
    const float a = a0 + (a1 - a0) * k / 8.0f;
    const float th = (RSTART + a) * 0.01745329f;
    const float x = RCX + RR * sinf(th), y = RCY - RR * cosf(th);
    x0 = fminf(x0, x);
    y0 = fminf(y0, y);
    x1 = fmaxf(x1, x);
    y1 = fmaxf(y1, y);
  }
  const int m = (int) RHW + 3;
  return Rect((int16_t) (x0 - m), (int16_t) (y0 - m), (int16_t) (x1 - x0 + 2 * m), (int16_t) (y1 - y0 + 2 * m));
}
Rect runion(const Rect &a, const Rect &b) {
  if (a.empty()) return b;
  if (b.empty()) return a;
  const int x0 = std::min(a.x, b.x), y0 = std::min(a.y, b.y);
  const int x1 = std::max(a.x + a.w, b.x + b.w), y1 = std::max(a.y + a.h, b.y + b.h);
  return Rect((int16_t) x0, (int16_t) y0, (int16_t) (x1 - x0), (int16_t) (y1 - y0));
}

// ================================================================ погода сценою (Б79)
static constexpr uint32_t WX_SUN = 0xF0599, WX_MOON = 0xF0F65, WX_CLOUD = 0xF015F, WX_DROP = 0xF058C, WX_FLAKE = 0xF0717,
                          WX_BOLT = 0xF0241, WX_WIND = 0xF059D, WX_STAR = 0xF0AE2, WX_HAIL = 0xF09DF, WX_ALERT = 0xF0026;
static constexpr uint16_t K_SUN = c565(0xFFC53D), K_MOON = c565(0xF4E9B8), K_CLOUD = c565(0xE1E7EE),
                          K_CLOUD2 = c565(0x8E9BA8), K_DROP = c565(0x5CB2FF), K_SNOW = c565(0xFFFFFF),
                          K_BOLT = c565(0xFFD447), K_WIND = c565(0xC3D6E8), K_ALERT = c565(0xF39C12);

// туди-сюди: від −d до +d за ms і назад (косинус — без ривків на розворотах)
static inline float swing(uint32_t t, float d, uint32_t ms, uint32_t delay = 0) {
  if (t < delay) return -d;
  const float ph = (float) ((t - delay) % (2 * ms)) / (float) ms;   // 0…2
  return -d * cosf(ph * 3.14159265f);
}
static inline uint8_t opa_swing(uint32_t t, uint8_t hi, uint8_t lo, uint32_t ms, uint32_t delay = 0) {
  if (t < delay) return hi;
  const float ph = (float) ((t - delay) % (2 * ms)) / (float) ms;
  const float k = 0.5f + 0.5f * cosf(ph * 3.14159265f);   // 1 → 0 → 1
  return (uint8_t) (lo + (hi - lo) * k);
}
static void sun(Gfx &g, float cx, float cy, float size, uint32_t t, bool anim) {
  const float R = size / 2.0f;
  g.circle(cx, cy, R * 0.40f, K_SUN);
  const float base = anim ? (float) (t % 4000) / 4000.0f * 45.0f : 0.0f;
  const float w = R >= 20 ? 3.0f : 2.0f;
  for (int i = 0; i < 8; i++) {
    const float th = (base + i * 45.0f) * 0.01745329f;
    const float c0 = cosf(th), s0 = sinf(th), r1 = R * 0.60f, r2 = R * 0.92f;
    g.line(cx + r1 * c0, cy + r1 * s0, cx + r2 * c0, cy + r2 * s0, w, K_SUN);
  }
}
static void wx_scene(Gfx &g, View &v, int bx, int by, int bw, int bh, float M, const char *cond) {
  if (cond == nullptr || cond[0] == 0 || !g.visible(bx, by, bw, bh)) return;
  const bool big = M >= 40;
  Font *fm = big ? F.wl : F.wm, *fp = big ? F.wpl : F.wps, *fb = big ? F.wm : F.wpl;
  const bool anim = !v.pre && (v.m->flags & F_ANIM);
  const uint32_t t = anim ? v.now : 0;
  const float cx = bx + bw / 2.0f, cy = by + bh / 2.0f;
  auto P = [M](float k) { return k * M; };
  const Rect prev = g.narrow((int16_t) bx, (int16_t) by, (int16_t) bw, (int16_t) bh);
  const std::string c = cond;
  if (c == "sunny") {
    sun(g, cx, cy, P(1.0f), t, anim);
  } else if (c == "clear-night") {
    const float bob = anim ? swing(t, P(0.05f), 2600) : 0;
    icon_c(g, fm, WX_MOON, cx - P(0.10f), cy + P(0.02f) + bob, K_MOON);
    icon_c(g, fp, WX_STAR, cx + P(0.36f), cy - P(0.30f), K_MOON, anim ? opa_swing(t, 255, 50, 1300) : 255);
    icon_c(g, fp, WX_STAR, cx + P(0.30f), cy + P(0.26f), K_MOON, anim ? opa_swing(t, 255, 50, 1700, 700) : 255);
  } else if (c == "partlycloudy") {
    sun(g, cx + P(0.20f), cy - P(0.18f), P(0.82f), t, anim);
    icon_c(g, fm, WX_CLOUD, cx - P(0.10f) + (anim ? swing(t, P(0.10f), 3200) : 0), cy + P(0.14f), K_CLOUD);
  } else if (c == "cloudy") {
    icon_c(g, fm, WX_CLOUD, cx + P(0.18f) + (anim ? swing(t, P(0.08f), 4200, 1500) : 0), cy - P(0.16f), K_CLOUD2);
    icon_c(g, fm, WX_CLOUD, cx - P(0.10f) + (anim ? swing(t, P(0.10f), 3200) : 0), cy + P(0.12f), K_CLOUD);
  } else if (c == "windy" || c == "windy-variant") {
    if (c == "windy-variant")
      icon_c(g, fm, WX_CLOUD, cx + P(0.10f) + (anim ? swing(t, P(0.06f), 3600) : 0), cy - P(0.18f), K_CLOUD2);
    icon_c(g, fm, WX_WIND, cx - P(0.02f) + (anim ? swing(t, P(0.14f), 1500) : 0), cy + (c == "windy" ? 0 : P(0.10f)),
           K_WIND, anim ? opa_swing(t, 255, 120, 1500) : 255);
  } else if (c == "fog") {
    icon_c(g, fm, WX_CLOUD, cx + (anim ? swing(t, P(0.06f), 3800) : 0), cy - P(0.14f), K_CLOUD2);
    const int bh2 = big ? 4 : 3;
    for (int i = 0; i < 3; i++) {
      const float w = P(0.80f) - i * P(0.12f);
      const float x = cx + (i % 2 ? P(0.06f) : -P(0.04f)) + (anim ? swing(t, P(0.10f), 2400 + i * 500, i * 600) : 0);
      const float y = cy + P(0.20f) + i * P(0.13f);
      const uint8_t a = (uint8_t) (200 - i * 30);
      g.line(x - w / 2 + bh2 / 2.0f, y, x + w / 2 - bh2 / 2.0f, y, (float) bh2, K_CLOUD2, a);
    }
  } else if (c == "exceptional") {
    icon_c(g, fm, WX_ALERT, cx, cy, K_ALERT, anim ? opa_swing(t, 255, 80, 700) : 255);
  } else {
    const bool rain = c == "rainy" || c == "pouring" || c == "lightning-rainy" || c == "snowy-rainy";
    const bool snow = c == "snowy" || c == "snowy-rainy";
    const bool hail = c == "hail";
    const bool bolt = c == "lightning" || c == "lightning-rainy";
    if (!(rain || snow || hail || bolt)) {
      icon_c(g, fm, WX_CLOUD, cx, cy, K_CLOUD2);   // невідома погода — нерухома хмара
    } else {
      const float y0 = P(0.20f), dist = P(0.30f);
      int n = 3;
      if (c == "pouring") n = 5;
      else if (c == "snowy-rainy" || hail) n = 4;
      else if (c == "lightning-rainy") n = 2;
      else if (c == "lightning") n = 0;
      // частинки — під хмарою (у LVGL вони були створені після неї й ішли зверху; так природніше: падають з-під хмари)
      for (int i = 0; i < n; i++) {
        float x = n == 1 ? 0.0f : P(-0.36f + 0.72f * (float) i / (float) (n - 1));
        if (c == "lightning-rainy") x = i == 0 ? -P(0.26f) : P(0.32f);
        const bool flake = snow && (c == "snowy" || i % 2 == 1);
        const uint32_t cp = hail ? WX_HAIL : (flake ? WX_FLAKE : WX_DROP);
        const uint16_t col = hail ? K_SNOW : (flake ? K_SNOW : K_DROP);
        if (!anim) {
          icon_c(g, fp, cp, cx + x, cy + y0 + dist / 2, col);
          continue;
        }
        const uint32_t period = hail ? 650 : (flake ? 2400 : (c == "pouring" ? 650 : 950));
        const uint32_t delay = (uint32_t) (i * period / (uint32_t) n);
        const float u = (float) ((t + period - delay % period) % period) / (float) period;
        const uint8_t a = (uint8_t) (255.0f * sinf(u * 3.14159265f));
        float xx = x;
        if (flake) xx += swing(t, P(0.06f), 1200, (uint32_t) (i * 300));
        icon_c(g, fp, cp, cx + xx, cy + y0 + dist * u, col, a);
      }
      icon_c(g, fm, WX_CLOUD, cx + (anim ? swing(t, P(0.06f), 3400) : 0), cy - P(0.18f), bolt ? K_CLOUD2 : K_CLOUD);
      if (bolt) {
        uint8_t a = 255;
        if (anim) {
          const uint32_t ph = t % 2550;
          a = ph < 400 ? 0 : (ph < 490 ? (uint8_t) ((ph - 400) * 255 / 90) : (ph < 650 ? (uint8_t) ((650 - ph) * 255 / 160) : 0));
        }
        if (a) icon_c(g, fb, WX_BOLT, cx + P(0.04f), cy + P(0.28f), K_BOLT, a);
      }
    }
  }
  g.restore(prev);
}

// ================================================================ рядок стану
// 15.11: акумулятор панелі — значок ПОТУЖНОГО РАДІО (m2player.cpp, _drawTop): рамка 19×12 з носиком, заповнення за зарядом;
// від зарядки чи комп'ютера — зелена блискавка перед батарейкою. Радіо малює в рядку висотою 38 з центром на 19, тут рядок
// 26 — центр на 13 (рамка з y = 7 замість 13).
static constexpr int SB_W_BAT = 21, SB_W_BOLT = 11;
static void bat_icon(Gfx &g, int x, int pct, bool pwr, uint16_t c) {
  int bx = x;
  if (pwr) {
    static const float BOLT[] = {5.5f, 0, 0.5f, 7, 3.6f, 7, 2.5f, 12, 7.5f, 5, 4.4f, 5};
    float pts[12];
    for (uint8_t k = 0; k < 12; k += 2) {
      pts[k] = (float) x + 1 + BOLT[k];
      pts[k + 1] = 7 + BOLT[k + 1];
    }
    g.poly(pts, 6, C_GREEN);
    bx += SB_W_BOLT;
  }
  g.frame((int16_t) bx, 7, 19, 12, 3, c, 1);
  g.box((int16_t) (bx + 19), 10, 2, 6, 1, c);
  int16_t fw = (int16_t) (15 * pct / 100);
  if (fw < 1) fw = 1;
  g.box((int16_t) (bx + 2), 9, fw, 8, 2, c);
}
// 15.11 (власник: «после полного заряда, должен измениться индикатор батареи на питание от usb»): заряджено — знак USB
// (тризуб: кружок біля основи, стрілка, верхня гілка з кружком, нижня з квадратиком), зелений, у тій самій висоті 7…19
static constexpr int SB_W_USB = 24;
static void usb_icon(Gfx &g, int x, uint16_t c) {
  const float y = 13.0f;
  g.circle((float) x + 2.6f, y, 2.4f, c);                        // основа
  g.line((float) x + 3.0f, y, (float) x + 18.5f, y, 1.8f, c);     // стовбур
  const float tip[] = {(float) x + 23.5f, y, (float) x + 18.0f, y - 3.2f, (float) x + 18.0f, y + 3.2f};
  g.poly(tip, 3, c);                                             // стрілка
  g.line((float) x + 6.5f, y, (float) x + 10.0f, y - 4.6f, 1.5f, c);   // верхня гілка
  g.line((float) x + 10.0f, y - 4.6f, (float) x + 13.5f, y - 4.6f, 1.5f, c);
  g.circle((float) x + 14.6f, y - 4.6f, 1.9f, c);
  g.line((float) x + 9.0f, y, (float) x + 12.5f, y + 4.6f, 1.5f, c);   // нижня гілка
  g.line((float) x + 12.5f, y + 4.6f, (float) x + 15.0f, y + 4.6f, 1.5f, c);
  g.box((int16_t) (x + 14), 15, 4, 4, 0, c);
}

void draw_status(Gfx &g, View &v) {
  if (!g.visible(0, 0, 320, 26)) return;
  g_where = WH_STATUS;
  g.fill(0, 0, 320, 26, C_BAR);
  const Model &m = *v.m;
  label(g, v, T_CLOCK, F.m, 8, 3);
  // правий ряд значків (як flex у LVGL): таймер, кімната, тривога, мережа, мікрофон, Bluetooth, Wi-Fi
  struct It {
    int id;
    Font *f;
    const char *t;
    uint16_t c;
    uint8_t opa;
  };
  It it[12];
  int n = 0;
  auto add = [&](int id, Font *f) {
    const Label &l = m.L[id];
    if (l.hidden || l.t[0] == 0) return;
    it[n++] = It{id, f, l.t, c565(l.col), v.pre ? (uint8_t) 255 : pulse_opa(l, v.now)};
  };
  add(T_SB_TMR_IC, F.icon);
  add(T_SB_TMR, F.m);
  const int room_at = n;
  add(T_SB_ROOM_IC, F.icon);
  add(T_SB_ROOM, F.m);
  const int room_n = n - room_at;
  add(T_IC_ALARM, F.icon);
  add(T_IC_GRID, F.icon);
  add(T_IC_RADIO, F.icon);
  // мікрофон — за фазою голосу
  const int ph = m.va_phase;
  int mic_k = -1;
  if (ph == 6) {
    // немає зв'язку з Home Assistant (08.11: HA завис, а панель мовчки показувала застарілі дані) — значок «роз'єднано»,
    // помаранчевий, пульсує; дотик — вікно з поясненням (A_INFO 5)
    mic_k = n;
    Label tmp{};
    tmp.plo = 90;
    tmp.pms = 900;
    it[n++] = It{T_IC_MIC, F.icon, "\U000F0319", C_ORANGE, v.pre ? (uint8_t) 255 : pulse_opa(tmp, v.now)};
  } else {
    mic_k = n;
    const uint16_t mc = ph == 5 ? C_RED : ((ph >= 1 && ph <= 3) ? C_BLUE : C_DIM);
    uint8_t mo = 255;
    if (ph == 1 && !v.pre) {
      Label tmp{};
      tmp.plo = 70;
      tmp.pms = 650;
      mo = pulse_opa(tmp, v.now);
    }
    it[n++] = It{T_IC_MIC, F.icon, ph == 5 ? "\U000F036D" : "\U000F036C", mc, mo};
  }
  add(T_IC_BT, F.icon);
  // 15.11: акумулятор панелі — ліворуч від Wi-Fi, як у радіо. Колір завжди за станом (радіо: «інакше, щойно батарея
  // дозарядилась, значок сірів»): від зарядки — зелений; від акумулятора — за рівнем (менше 10 % — червоний, 30 — помаранчевий)
  if (m.bat_show) {
    const uint16_t bc = m.bat_pwr ? C_GREEN : ((m.bat_low || m.bat_pct < 10) ? C_RED : (m.bat_pct < 30 ? C_ORANGE : C_GREEN));
    it[n++] = It{SB_BAT, nullptr, "", bc, 255};
  }
  add(T_IC_WIFI, F.icon);
  int w[12], total = 0;
  for (int i = 0; i < n; i++) {
    w[i] = it[i].id == SB_BAT ? (m.bat_full ? SB_W_USB : SB_W_BAT + (m.bat_pwr ? SB_W_BOLT : 0)) : text_w(it[i].f, it[i].t);
    total += w[i] + (i ? 8 : 0);
  }
  const int clock_r = 8 + text_w(F.m, m.L[T_CLOCK].t) + 6;
  const int date_r = 62 + text_w(F.s, m.L[T_DATE].t) + 6;
  bool show_date = m.L[T_DATE].t[0] != 0, show_room = room_n > 0;
  int row_x = 314 - total;
  if (row_x < date_r) {
    show_date = false;   // дата поступається першою
    if (row_x < clock_r && show_room) {
      show_room = false;
      for (int i = room_at; i < room_at + room_n; i++) total -= w[i] + 8;
      row_x = 314 - total;
    }
  }
  if (show_date) label(g, v, T_DATE, F.s, 62, 6);
  int x = row_x;
  v.mic_x0 = v.mic_x1 = -1;
  v.sb_n = 0;
  // годинник і дата — теж дотиком (власник 07.11: «по нажатию по часам и календарю ничего не происходит»)
  v.sb_x0[v.sb_n] = 4;
  v.sb_x1[v.sb_n] = (int16_t) (clock_r - 6);
  v.sb_id[v.sb_n++] = T_CLOCK;
  if (show_date) {
    v.sb_x0[v.sb_n] = 58;
    v.sb_x1[v.sb_n] = (int16_t) (date_r - 6);
    v.sb_id[v.sb_n++] = T_DATE;
  }
  for (int i = 0; i < n; i++) {
    if (!show_room && i >= room_at && i < room_at + room_n) continue;
    if (v.sb_n < 14) {
      v.sb_x0[v.sb_n] = (int16_t) x;
      v.sb_x1[v.sb_n] = (int16_t) (x + w[i]);
      v.sb_id[v.sb_n] = (int16_t) it[i].id;
      v.sb_n++;
    }
    if (it[i].id == SB_BAT) {   // значок малюється, а не шрифтом
      if (m.bat_full) usb_icon(g, x, C_GREEN);
      else bat_icon(g, x, m.bat_pct, m.bat_pwr != 0, it[i].c);
      x += w[i] + 8;
      continue;
    }
    const int y = 3 + (20 - lh(it[i].f)) / 2;
    if (it[i].id == T_IC_MIC && i == mic_k) {
      text(g, it[i].f, x, y, it[i].t, it[i].c, AL_L, 0, it[i].opa);
      v.mic_x0 = x;
      v.mic_x1 = x + w[i];
    } else {
      label(g, v, it[i].id, it[i].f, x, y);
    }
    x += w[i] + 8;
  }
}

int status_dyn(View &v, Rect *out, int max) {
  if (max <= 0) return 0;
  const Model &m = *v.m;
  static const int ids[] = {T_SB_TMR_IC, T_SB_TMR, T_SB_ROOM_IC, T_SB_ROOM, T_IC_ALARM, T_IC_GRID, T_IC_RADIO, T_IC_BT, T_IC_WIFI, T_CLOCK};
  bool dyn = m.va_phase == 1 || m.va_phase == 6;
  for (int id : ids)
    if (!m.L[id].hidden && (m.L[id].plo || v.bt0[id])) dyn = true;
  if (!dyn) return 0;
  out[0] = Rect(0, 0, 320, 26);
  return 1;
}

// ================================================================ кнопки сторінок
void draw_nav(Gfx &g, View &v) {
  if (!g.visible(0, 196, 320, 44)) return;
  g.fill(0, 196, 320, 44, C_BAR);
  // 09.11 (власник: «не могу просмотреть статистику потребления в дисплее, не понятно как»): п'ята вкладка — графік
  // 14.11 (власник: «выход на радио должен быть не через настройки… а с главного меню снизу экрана отдельной
  // пиктограммой»): шоста вкладка — «Радіо» (перед «Налаштуваннями»). Це не сторінка, а вхід на екран відтворення;
  // значок кольором показує стан радіо — як значок у рядку стану (грає — зелений, підключається — жовтий, чекає — сірий).
  static const char *const ic[NAV_N] = {"\U000F140B", "\U000F0079", "\U000F02DC", "\U000F0128", "\U000F0439", "\U000F0493"};
  const int p = v.page;
  const int ni = (p == PG_STATS || p == PG_LOG) ? 3 : (p == PG_BMSMORE ? 1 : ((p == PG_FC || p == PG_FCD || p == PG_SAVER) ? 2 : (p > 2 ? NAV_N - 1 : p)));
  for (int i = 0; i < NAV_N; i++) {
    uint16_t c = i == ni ? C_TEXT : C_DIM;
    if (i == NAV_RADIO && v.m != nullptr && !v.m->L[T_IC_RADIO].hidden) c = c565(v.m->L[T_IC_RADIO].col);
    stext(g, F.icon, (int16_t) nav_x0(i), 196 + (44 - lh(F.icon)) / 2, ic[i], c, AL_C, (int16_t) nav_w(i));
  }
  hbar(g, v.nav_x, 196, 40, 3, C_BLUE);
}

// ================================================================ сторінки
static void page_energy(Gfx &g, View &v) {
  const Model &m = *v.m;
  ring_draw(g, v);
  char b[16];
  if (std::isnan(v.soc)) strcpy(b, "—");
  else snprintf(b, sizeof b, "%d%%", (int) lroundf(v.soc));
  stext(g, F.xl, 4, 60, b, C_TEXT, AL_C, 144);
  label(g, v, T_SOC_SUB, F.s, 4, 108, AL_C, 144);
  label(g, v, T_SOC_SUB2, F.s, 26, 126, AL_C, 100);
  label(g, v, T_LBL_BATT, F.s, 2, 176, AL_C, 150);
  // схема: мережа — дім угорі, батарея внизу; точки біжать від джерела до споживача
  const int OX = 152, OY = 28;
  static const int16_t ln[3][4] = {{30, 12, 136, 12}, {14, 34, 70, 108}, {96, 108, 152, 34}};
  if (g.visible(OX, OY, 166, 166)) {
    for (int i = 0; i < 3; i++) {
      const bool on = m.lon[i];
      const uint16_t c = on ? Gfx::blend(C_BG, c565(m.lcol[i]), 150) : C_TRACK;
      g.line(OX + ln[i][0], OY + ln[i][1], OX + ln[i][2], OY + ln[i][3], 3, c);
    }
    for (int i = 0; i < 3; i++) {
      if (!m.lon[i]) continue;
      const uint16_t c = c565(m.lcol[i]);
      for (int k = 0; k < 3; k++) {
        float u = (v.pre ? 0.0f : v.lphase[i]) + k / 3.0f;
        u -= floorf(u);
        const float x = OX + ln[i][0] + (ln[i][2] - ln[i][0]) * u, y = OY + ln[i][1] + (ln[i][3] - ln[i][1]) * u;
        const float o = u < 0.14f ? u / 0.14f : (u > 0.86f ? (1 - u) / 0.14f : 1.0f);
        g.circle(x, y, 4.0f, c, (uint8_t) (clamp01(o) * 255));
      }
    }
    label(g, v, T_IC_GRID_N, F.icon, OX + 4, OY + 2);
    label(g, v, T_LB_GRID, F.s, OX + 0, OY + 24, AL_L, 84);
    stext(g, F.icon, OX + 142, OY + 2, "\U000F02DC", C_TEXT);
    label(g, v, T_LB_HOUSE, F.s, OX + 82, OY + 24, AL_R, 84);
    label(g, v, T_IC_BATT_N, F.icon, OX + 73, OY + 112);
    label(g, v, T_LB_BATT_N, F.s, OX + 13, OY + 134, AL_C, 140);
    label(g, v, T_LB_MODE, F.s, OX + 0, OY + 150, AL_C, 166);
  }
}

static void num_text(char *b, size_t cap, const NumM &n, float v) {
  if (std::isnan(v)) {
    snprintf(b, cap, "—");
    return;
  }
  char t[24];
  snprintf(t, sizeof t, n.dec == 0 ? "%.0f" : (n.dec == 1 ? "%.1f" : "%.2f"), v);
  for (char *q = t; *q; q++)
    if (*q == '.') *q = ',';
  snprintf(b, cap, "%s%s%s", (n.plus && v >= 0) ? "+" : "", t, n.unit);
}

static void page_bms(Gfx &g, View &v) {
  const Model &m = *v.m;
  char b[32];
  const bool off = (m.flags & F_BMS_OFF) != 0;   // не на зв'язку — лише картка зв'язку (краї старих карток не видно)
  // картка заряду
  if (!off && g.visible(4, 26, 168, 168)) {
    g.box(4, 26, 168, 168, 12, C_CARD);
    num_text(b, sizeof b, m.N[N_BM_SOC], v.num[N_BM_SOC]);
    stext(g, F.xl, 12, 30, b, C_TEXT, AL_C, 152);
    stext(g, F.icon, 148, 30, "\U000F0142", C_BLUE);
    label(g, v, T_BM_STATE, F.s, 12, 82, AL_C, 152);
    g.fill(12, 106, 152, 1, c565(0x34414D));
    stext(g, F.s, 12, 116, "Напруга", C_DIM);
    num_text(b, sizeof b, m.N[N_BM_V], v.num[N_BM_V]);
    stext(g, F.m, 84, 114, b, C_TEXT, AL_R, 80);
    stext(g, F.s, 12, 140, "Струм", C_DIM);
    num_text(b, sizeof b, m.N[N_BM_I], v.num[N_BM_I]);
    stext(g, F.m, 84, 138, b, C_TEXT, AL_R, 80);
    stext(g, F.s, 12, 164, "Потужність", C_DIM);
    label(g, v, T_BM_P, F.m, 84, 162, AL_R, 80);
  }
  // комірки
  if (!off && g.visible(176, 26, 140, 168)) {
    g.box(176, 26, 140, 168, 12, C_CARD);
    stext(g, F.s, 184, 34, "Комірки", C_DIM);
    label(g, v, T_BC_BAL_IC, F.icon, 240, 31);
    label(g, v, T_BC_DL, F.s, 248, 34, AL_R, 60);
    for (int k = 0; k < 6; k++) {
      const int y = 58 + 21 * k;
      if (k % 2 == 0) g.box(184, (int16_t) y, 124, 20, 4, C_ROW);
      char nb[4] = {(char) ('1' + k), 0};
      stext(g, F.s, 187, y + 1, nb, C_DIM);
      g.box(200, (int16_t) (y + 5), 60, 9, 4, C_TRACK);
      const float pct = fminf(fmaxf(v.pre ? m.cell[k] : v.cell[k], 0), 100);
      const float w = 60.0f * pct / 100.0f;
      if (w >= 1) {
        const int wi = (int) w;
        g.box(200, (int16_t) (y + 5), (int16_t) wi, 9, (uint8_t) std::min(4, wi / 2), c565(m.ccol[k]));
        if (w - wi > 0.05f && wi < 60) g.fillA((int16_t) (200 + wi), (int16_t) (y + 6), 1, 7, c565(m.ccol[k]), (uint8_t) ((w - wi) * 255));
      }
      label(g, v, T_BC_V1 + k, F.s, 264, y + 1, AL_R, 40);
    }
  }
  // BMS не на зв'язку — поверх
  if (off && g.visible(14, 28, 292, 166)) {
    g.box(14, 28, 292, 166, 12, C_CARD);
    if (m.flags & F_BO_SPIN) {
      g.arc(35, 46, 9.5f, 3, C_BAR);
      const float a = v.pre ? 0 : (float) (v.now % 900) / 900.0f * 360.0f;
      g.arc(35, 46, 9.5f, 3, C_YELLOW, a, a + 90);
    }
    label(g, v, T_BO_HEAD, F.m, 54, 36, AL_L, 246);
    stext(g, F.s, 20, 64, "Сигнал", C_DIM);
    stext(g, F.s, 20, 82, "Спроби", C_DIM);
    stext(g, F.s, 20, 100, "На зв’язку була", C_DIM);
    label(g, v, T_BO_R1, F.s, 129, 64, AL_R, 171);
    label(g, v, T_BO_R2, F.s, 129, 82, AL_R, 171);
    label(g, v, T_BO_R3, F.s, 129, 100, AL_R, 171);
    const Label &h = LB(v, T_BO_HINT);
    if (h.t[0]) text_wrap(g, F.s, 20, 120, 280, 34, h.t, c565(h.col), AL_L, 0);
    g.box(70, 154, 180, 34, 10, C_BAR);
    stext(g, F.s, 70, 154 + (34 - lh(F.s)) / 2, "Перепідключити", C_TEXT, AL_C, 180);
  }
}

static void page_bms_more(Gfx &g, View &v) {
  if (!g.visible(4, 26, 312, 168)) return;
  g.box(4, 26, 312, 168, 12, C_CARD);
  stext(g, F.icon, 10, 28, "\U000F0141", C_BLUE);
  stext(g, F.s, 32, 30, "Подробиці BMS", C_DIM);
  static const char *const names[7] = {"Температура", "Ключі", "Ємність", "Цикли", "Балансування", "Bluetooth", "Заряд і розряд"};
  static const int ids[7] = {T_BM_T, T_BM_TM, T_BM_C, T_BM_CYC, T_BM_BAL, T_BM_BT, T_BM_SW};
  for (int k = 0; k < 7; k++) {
    const int y = 49 + 19 * k;
    if (k % 2 == 0) g.box(10, (int16_t) y, 300, 19, 4, C_ROW);
    stext(g, F.m, 18, y + 1, names[k], C_DIM);
    label(g, v, ids[k], F.m, 162, y + 1, AL_R, 140);
  }
}

static void page_home(Gfx &g, View &v) {
  const Model &m = *v.m;
  // тривога
  if (g.visible(4, 28, 312, 44)) {
    uint16_t bg = C_CARD;
    if ((m.flags & F_ALARM) && !v.pre) {
      const float ph = (float) (v.now % 1800) / 1800.0f;
      const float k = (40.0f + 215.0f * (0.5f - 0.5f * cosf(ph * 6.2831853f))) / 255.0f;
      bg = mix565(C_CARD, c565(0x8E2A22), k);
    }
    g.box(4, 28, 312, 44, 12, bg);
    label_mid(g, v, T_AL_ICON, F.big, 10, 34, 32);
    label(g, v, T_AL_TITLE, F.m, 58, 31, AL_L, 252);
    stext(g, F.s, 58, 50, "м. Дніпро та Дніпровська громада", C_DIM, AL_L, 252);
  }
  // погода
  if (g.visible(4, 76, 312, 44)) {
    g.box(4, 76, 312, 44, 12, C_CARD);
    wx_scene(g, v, 8, 76, 48, 44, 30, m.sc[SC_HOME]);
    label_mid(g, v, T_W_TEMP, F.t, 58, 82, 32);
    label(g, v, T_W_COND, F.s, 110, 79, AL_L, 176);
    label(g, v, T_W_MORE, F.s, 110, 98, AL_L, 200);
    stext(g, F.icon, 312, 77, "\U000F0142", C_BLUE, AL_R);
  }
  // «Світло», «Говорити» і ✦ (онлайн-помічник, 08.11: «добавь полноценного онлайн помощника типа gpt или deepseek»)
  if (g.visible(4, 124, 312, 40)) {
    const bool on = m.flags & F_LIGHT_ON, known = m.flags & F_LIGHT_KNOWN;
    uint16_t bg = on ? C_YELLOW : C_CARD, fg = on ? c565(0x101010) : C_TEXT;
    if (!known) {
      bg = mix565(C_BG, bg, 0.5f);
      fg = mix565(C_BG, fg, 0.5f);
    }
    g.box(4, 124, 116, 40, 12, bg);
    {
      const Label &l = LB(v, T_BTN_LIGHT_IC);
      const uint8_t o = v.pre ? 255 : pulse_opa(l, v.now);
      stext(g, F.icon, 16, 124 + (40 - lh(F.icon)) / 2, l.t, fg, AL_L, 0, o);
    }
    stext(g, F.m, 44, 124 + (40 - lh(F.m)) / 2, "Світло", fg);
    const bool talk = m.va_phase >= 1 && m.va_phase <= 3;
    const bool online = talk && (m.flags & F_ONLINE);
    g.box(124, 124, 140, 40, 12, talk && !online ? C_BLUE : C_CARD);
    stext(g, F.icon, 136, 124 + (40 - lh(F.icon)) / 2, "\U000F036C", C_TEXT);
    stext(g, F.m, 166, 124 + (40 - lh(F.m)) / 2, talk && !online ? "Зупинити" : "Говорити", C_TEXT);
    g.box(268, 124, 48, 40, 12, online ? C_BLUE : C_CARD);
    stext(g, F.icon, 268, 124 + (40 - lh(F.icon)) / 2, "\U000F0674", online ? C_TEXT : c565(0xB39DDB), AL_C, 48);
  }
  // яскравість світла
  if (g.visible(0, 166, 320, 30)) {
    stext(g, F.icon, 10, 171, "\U000F0335", C_DIM);
    char b[16];
    const bool live = v.sl_drag || (int32_t) (v.now - v.sl_hold) < 0;
    if (live) {
      snprintf(b, sizeof b, "%d %%", v.light_pct);
      stext(g, F.s, 266, 174, b, C_DIM, AL_R, 48);
    } else {
      label(g, v, T_LB_LIGHT_BR, F.s, 266, 174, AL_R, 48);
    }
    const float pct = (float) std::max(0, std::min(100, v.light_pct));
    g.box(42, 177, 216, 10, 5, C_TRACK);
    const float kx = 42 + 216.0f * pct / 100.0f;
    if (kx - 42 >= 2) g.box(42, 177, (int16_t) (kx - 42 + 1), 10, 5, C_YELLOW);
    g.circle(kx, 182, v.sl_drag ? 10.0f : 8.0f, C_TEXT);
  }
}

static void page_saver(Gfx &g, View &v) {
  const Model &m = *v.m;
  label(g, v, T_SV_H, F.xl, 50, 34, AL_R, 104);
  uint8_t co = 255;
  if ((m.flags & F_ANIM) && !v.pre) {
    Label tmp{};
    tmp.plo = 25;
    tmp.pms = 1000;
    co = pulse_opa(tmp, v.now);
  }
  // 16.11 (Т154): двокрапка — окремо (мигає), тож і посередині цифр — вручну (у шрифті вона на 3 точки нижче)
  stext(g, F.xl, 160, 34 + colon_dy(F.xl), ":", C_TEXT, AL_C, 0, co);
  label(g, v, T_SV_M, F.xl, 166, 34, AL_L, 104);
  label(g, v, T_SV_DATE, F.m, 0, 84, AL_C, 320);
  wx_scene(g, v, 46, 100, 72, 64, 46, m.sc[SC_SAVER]);
  label(g, v, T_SV_WTEMP, F.t, 122, 118);
  label(g, v, T_SV_WCOND, F.s, 122, 142, AL_L, 170);
  label(g, v, T_SV_ROOM, F.m, 0, 166, AL_C, 320);
}

static void page_fc(Gfx &g, View &v) {
  const Model &m = *v.m;
  stext(g, F.s, 8, 28, "Прогноз · м. Дніпро · дотик — назад", C_DIM);
  for (int j = 0; j < 3; j++) {
    const int x = 4 + 106 * j;
    label(g, v, T_FP_N0 + j, F.m, x, 46, AL_C, 100);
    wx_scene(g, v, 29 + 106 * j, 62, 50, 46, 30, m.sc[SC_FP0 + j]);
    label(g, v, T_FP_T0 + j, F.t, x, 108, AL_C, 100);
    label(g, v, T_FP_L0 + j, F.s, x, 132, AL_C, 100);
    label(g, v, T_FP_P0 + j, F.s, x, 148, AL_C, 100);
  }
  for (int i = 0; i < 6; i++) {
    label(g, v, T_FP_V0 + i, F.icon, 2 + 53 * i, 160, AL_C, 52);
    label(g, v, T_FP_H0 + i, F.s, 2 + 53 * i, 180, AL_C, 52);
  }
}

static void page_fcd(Gfx &g, View &v) {
  if (!g.visible(6, 26, 308, 168)) return;
  g.box(6, 26, 308, 168, 12, C_BLUE);
  g.box(8, 28, 304, 164, 10, C_WIN);
  label(g, v, T_FCD_TITLE, F.s, 18, 32, AL_L, 228);
  stext(g, F.s, 248, 32, "закрити", C_DIM, AL_R, 58);
  const bool empty = LB(v, T_FCD_C0 + 1).t[0] == 0;
  for (int i = 0; i < 8; i++) {
    const int y = 52 + 17 * i;
    const int b = T_FCD_C0 + i * 6;
    label(g, v, b + 0, F.s, 18, y, AL_L, (i == 0 && empty) ? 280 : 44);
    label(g, v, b + 1, F.icon, 60, y - 2, AL_C, 24);
    label(g, v, b + 2, F.m, 88, y - 1, AL_R, 40);
    label(g, v, b + 3, F.s, 136, y, AL_L, 84);
    label(g, v, b + 4, F.s, 220, y, AL_R, 46);
    label(g, v, b + 5, F.s, 268, y, AL_R, 40);
  }
}

// «Споживання» (09.11, Р5): 7 діб — усе спожите (синій, сьогодні — світліший) і з мережі (сірий, вужчий), число над
// стовпчиком; угорі — зараз (потужність і звідки живлення), унизу — підсумок. Дотик/жест — назад на «Енергію».
static void page_stats(Gfx &g, View &v) {
  // 10.11 (власник: «статистика в панели дисплея не информативна»): угорі — тиждень і середнє за добу; картка вибраного дня
  // (дата, усе великим, мережа й батарея з часткою, зараз чи порівняння із середнім); стовпчики — мережа (синій, як потік
  // «мережа → дім» на «Енергії») + батарея (помаранчевий), підпис — день і число; дотик по стовпчику — цей день у картку.
  // Розкладку перевірено макетом на комп'ютері (tools/mock_stats.py) — тими самими шрифтами й координатами.
  const Model &m = *v.m;
  // 18.11 (Т170, крок 3): праворуч угорі — «Графіки ›» (з карти пам'яті); підсумок тижня коротший («7 днів: … · за добу …»)
  label(g, v, T_ST_SUM, F.s, 8, 28, AL_L, 228);
  if (g.visible(240, 27, 74, 18)) {
    g.box(240, 27, 74, 18, 9, C_CARD);
    stext(g, F.s, 240, 27 + (18 - lh(F.s)) / 2, "Графіки ›", C_TEXT, AL_C, 74);
  }
  if (g.visible(4, 46, 312, 64)) g.box(4, 46, 312, 64, 8, C_CARD);
  label(g, v, T_ST_CAP, F.s, 12, 50, AL_L, 156);
  label(g, v, T_ST_TOT, F.t, 12, 66, AL_L, 156);
  label(g, v, T_ST_NOW, F.s, 12, 92, AL_L, 300);
  g.fill(172, 56, 10, 10, C_BLUE);
  stext(g, F.s, 186, 52, "мережа", C_DIM);
  label(g, v, T_ST_G, F.s, 240, 52, AL_R, 72);
  g.fill(172, 76, 10, 10, C_ORANGE);
  stext(g, F.s, 186, 72, "батарея", C_DIM);
  label(g, v, T_ST_B, F.s, 240, 72, AL_R, 72);
  const int base = 174, hmax = 46;
  const int n = m.st_n > 7 ? 7 : m.st_n;
  auto tot = [&](int i) {
    const float gs = std::isnan(m.st_g[i]) ? 0 : m.st_g[i], bs = std::isnan(m.st_b[i]) ? 0 : m.st_b[i];
    return std::isnan(m.st_h[i]) ? gs + bs : fmaxf(m.st_h[i], gs + bs);
  };
  float mx = 0;
  for (int i = 0; i < n; i++) mx = fmaxf(mx, tot(i));
  if (mx < 1) mx = 1;
  float k = 1;
  if (m.flags & F_ANIM) {
    const int32_t dt = (int32_t) (v.now - v.st_t0);
    k = dt <= 0 ? 0.0f : ease_out(clamp01(dt / 600.0f));
  }
  if (n > 0 && m.st_sel < n) {
    const int xs = 4 + 44 * m.st_sel;
    if (g.visible((int16_t) xs, 112, 43, 83)) g.box((int16_t) xs, 112, 43, 83, 6, C_ROW);
  }
  if (g.visible(8, base, 304, 1)) g.fill(8, base, 304, 1, C_TRACK);
  static const uint16_t C_TODAY_G = c565(0x7FB8E6), C_TODAY_B = c565(0xF7C46C);
  for (int i = 0; i < n; i++) {
    const int x0 = 4 + 44 * i;
    const bool today = i == n - 1;
    float gg = std::isnan(m.st_g[i]) ? 0 : m.st_g[i] / mx * hmax * k;
    const float bb = std::isnan(m.st_b[i]) ? 0 : m.st_b[i] / mx * hmax * k;
    if (gg <= 0 && bb <= 0 && !std::isnan(m.st_h[i])) gg = m.st_h[i] / mx * hmax * k;   // частин немає — усе одним кольором
    const int gi = (int) lroundf(gg);
    if (gi > 0 && g.visible((int16_t) (x0 + 10), (int16_t) (base - gi), 24, (int16_t) gi))
      g.fill((int16_t) (x0 + 10), (int16_t) (base - gi), 24, (int16_t) gi, today ? C_TODAY_G : C_BLUE);
    vbar(g, x0 + 10, base - gi, 24, bb, today ? C_TODAY_B : C_ORANGE);
    label(g, v, T_ST_V0 + i, F.s, x0, (int) (base - gi - bb - 16), AL_C, 44);
    label(g, v, T_ST_D0 + i, F.s, x0, base + 3, AL_C, 44);
  }
}

// ================================================================ «Графіки» (18.11, Т170 крок 3)
// Власник: «графики и панели». Дані — чорна скринька на карті (panel_sd: дні по 10 хв і по годинах). Угорі — що (світло,
// батарея, мережа) і за скільки (7 чи 30 днів), під ними — підсумок рядком (за весь час чи за вибраний день), далі графік:
//   світло — рядок на день, 24 год по 10 хв: зелений — світло було, червоний — не було, сірий — невідомо (HA не на зв'язку
//            чи панель вимкнена), сьогодні після «зараз» — порожньо;
//   батарея — заряд BMS, %: смуга мін…макс у кожному стовпчику точок, під нею — заливка; жовтий нижче 40 %, червоний — 20 %;
//   мережа — напруга, В: смуга мін…макс; нижче 207 В — червоним, вище 253 В — помаранчевим.
// Дотик по графіку — підсумок цього дня (рядок/стовпчик підсвічено), той самий удруге — знову за весь час.
static constexpr int LG_Y0 = 72, LG_Y1 = 176, LG_X0 = 48, LG_W = 264;
static const char *const LG_WD[7] = {"Нд", "Пн", "Вт", "Ср", "Чт", "Пт", "Сб"};
static inline int lg_days(const View &v) { return v.lg_period ? 30 : 7; }
static void lg_dur(char *b, size_t n, uint32_t min) {   // «6 год 5 хв», «40 хв», «3 год»
  if (min < 60) snprintf(b, n, "%u хв", (unsigned) min);
  else if (min % 60 == 0) snprintf(b, n, "%u год", (unsigned) (min / 60));
  else snprintf(b, n, "%u год %u хв", (unsigned) (min / 60), (unsigned) (min % 60));
}
static void lg_kwh(char *b, size_t n, uint32_t wh) {   // «4,2»
  snprintf(b, n, "%.1f", wh / 1000.0f);
  for (char *p = b; *p; p++)
    if (*p == '.') *p = ',';
}
// перший варіант, що влазить у ширину (від найповнішого до найкоротшого); не влазить жоден — найкоротший
static const char *lg_fit(const char *const *cand, int n, int w) {
  const char *last = "";
  for (int i = 0; i < n; i++) {
    if (cand[i] == nullptr || !cand[i][0]) continue;
    if (text_w(F.s, cand[i]) <= w) return cand[i];
    last = cand[i];
  }
  return last;
}
// перша мала літера кирилиці — велика (рядок без «Ср 18.11 — » спереду починається з неї): а…п → А…П, р…я → Р…Я
static void lg_cap(char *s) {
  uint8_t *u = (uint8_t *) s;
  if (u[0] == 0xD0 && u[1] >= 0xB0 && u[1] <= 0xBF) u[1] -= 0x20;
  else if (u[0] == 0xD1 && u[1] >= 0x80 && u[1] <= 0x8F) {
    u[0] = 0xD0;
    u[1] += 0x20;
  }
}
static int lg_now_min(const LogDay &today) {   // хвилин від півночі, якщо today — справді сьогодні; інакше 24 год
  const time_t t = ::time(nullptr);
  struct tm tm {};
  localtime_r(&t, &tm);
  if (tm.tm_year + 1900 != today.y || tm.tm_mon + 1 != today.mo || tm.tm_mday != today.d) return 24 * 60;
  return tm.tm_hour * 60 + tm.tm_min;
}

// підсумок рядком: дні [a, b] (індекси в масиві)
static void lg_summary(Gfx &g, View &v, const LogDay *d, int a, int b, const char *pre) {
  char s[4][160], t1[24], t2[24], t3[24];
  const char *cand[4] = {s[0], s[1], s[2], s[3]};
  for (auto &x : s) x[0] = 0;
  const int M = v.lg_metric;
  if (M == 0) {
    // відключення — підряд відрізки, де світла не було хоч хвилину (і через північ); відрізок «то було, то ні» після
    // відключення — його кінець (світло повернулось), без відключення перед ним — початок; невідоме розриває (не склеюємо
    // відключення через час, коли панель не знала)
    uint32_t on = 0, off = 0, runs = 0, run = 0, longest = 0;
    bool in_run = false;
    for (int i = a; i <= b; i++)
      for (int k = 0; k < 144; k++) {
        const uint8_t n1 = d[i].on[k], n0 = d[i].off[k];
        on += n1;
        off += n0;
        const bool was = in_run;
        if (n0 > 0) {
          if (!in_run) {
            runs++;
            run = 0;
            in_run = true;
          }
          run += n0;
          longest = std::max(longest, run);
          if (n1 > 0 && was) in_run = false;
        } else {
          in_run = false;
        }
      }
    if (on + off == 0) {
      snprintf(s[0], sizeof s[0], "%s%s", pre, "записів немає");
    } else if (off == 0) {
      lg_dur(t1, sizeof t1, on);
      snprintf(s[0], sizeof s[0], "%sсвітло було весь час (відомо %s)", pre, t1);
      snprintf(s[1], sizeof s[1], "%sсвітло було весь час", pre);
    } else {
      lg_dur(t1, sizeof t1, off);
      lg_dur(t2, sizeof t2, longest);
      const char *rz = (runs % 10 >= 2 && runs % 10 <= 4 && (runs % 100 < 12 || runs % 100 > 14)) ? "рази" : "разів";
      if (runs % 10 == 1 && runs % 100 != 11) rz = "раз";
      snprintf(s[0], sizeof s[0], "%sбез світла %s · %u %s · найдовше %s", pre, t1, (unsigned) runs, rz, t2);
      snprintf(s[1], sizeof s[1], "%sбез світла %s · %u %s", pre, t1, (unsigned) runs, rz);
      snprintf(s[2], sizeof s[2], "%sбез світла %s", pre, t1);
    }
  } else if (M == 1) {
    int mn = 255, mx = -1;
    uint32_t ein = 0, eout = 0;
    for (int i = a; i <= b; i++)
      for (int h = 0; h < 24; h++) {
        const LogHour &x = d[i].h[h];
        if (x.s_min != 255) mn = std::min(mn, (int) x.s_min);
        if (x.s_max != 255) mx = std::max(mx, (int) x.s_max);
        ein += x.e_in;
        eout += x.e_out;
      }
    if (mx < 0) {
      snprintf(s[0], sizeof s[0], "%s%s", pre, "записів BMS немає");
    } else {
      lg_kwh(t1, sizeof t1, ein);
      lg_kwh(t2, sizeof t2, eout);
      // одиниця лишається в кожному варіанті (знімок 18.11: «… віддано 90,4» без «кВт·год» — незрозуміло, чого)
      snprintf(s[0], sizeof s[0], "%sзаряд %d…%d %% · заряджено %s · віддано %s кВт·год", pre, mn, mx, t1, t2);
      snprintf(s[1], sizeof s[1], "%s%d…%d %% · заряджено %s · віддано %s кВт·год", pre, mn, mx, t1, t2);
      snprintf(s[2], sizeof s[2], "%sзаряд %d…%d %% · +%s / −%s кВт·год", pre, mn, mx, t1, t2);
      snprintf(s[3], sizeof s[3], "%s%d…%d %% · +%s / −%s кВт·год", pre, mn, mx, t1, t2);
    }
  } else {
    int mn = 10000, mx = 0;
    uint32_t lo = 0, hi = 0;
    for (int i = a; i <= b; i++)
      for (int h = 0; h < 24; h++) {
        const LogHour &x = d[i].h[h];
        if (x.v_min) mn = std::min(mn, (int) x.v_min);
        if (x.v_max) mx = std::max(mx, (int) x.v_max);
        lo += x.lo;
        hi += x.hi;
      }
    if (mx == 0) {
      snprintf(s[0], sizeof s[0], "%s%s", pre, "напруги мережі в записах немає");
    } else {
      lg_dur(t1, sizeof t1, lo);
      lg_dur(t2, sizeof t2, hi);
      if (lo == 0 && hi == 0) {
        snprintf(s[0], sizeof s[0], "%sмережа %d…%d В · у межах 207…253 В", pre, mn, mx);
        snprintf(s[1], sizeof s[1], "%sмережа %d…%d В", pre, mn, mx);
      } else {
        snprintf(t3, sizeof t3, "%s", lo ? t1 : t2);
        if (lo && hi)
          snprintf(s[0], sizeof s[0], "%sмережа %d…%d В · нижче 207 В — %s, вище 253 В — %s", pre, mn, mx, t1, t2);
        else
          snprintf(s[0], sizeof s[0], "%sмережа %d…%d В · %s %s — %s", pre, mn, mx, lo ? "нижче" : "вище", lo ? "207 В" : "253 В", t3);
        snprintf(s[1], sizeof s[1], "%s%d…%d В · %s %s — %s", pre, mn, mx, lo ? "нижче" : "вище", lo ? "207" : "253", t3);
        snprintf(s[2], sizeof s[2], "%s%d…%d В", pre, mn, mx);
      }
    }
  }
  if (!pre[0])
    for (auto &x : s) lg_cap(x);
  stext(g, F.s, 8, 52, lg_fit(cand, 4, 304), C_TEXT);
}

static void lg_center(Gfx &g, const char *s) {
  if (g.visible(8, LG_Y0, 304, LG_Y1 - LG_Y0)) text_wrap(g, F.s, 20, LG_Y0 + 30, 280, 60, s, C_DIM, AL_C, 0);
}

static void page_log(Gfx &g, View &v) {
  // що й за скільки
  static const char *const MN[3] = {"Світло", "Батарея", "Мережа"};
  static const char *const PN[2] = {"7 днів", "30 днів"};
  if (g.visible(0, 26, 320, 24)) {
    for (int i = 0; i < 3; i++) {
      const bool on = v.lg_metric == i;
      g.box((int16_t) (4 + 66 * i), 28, 64, 20, 10, on ? C_BLUE : C_CARD);
      stext(g, F.s, 4 + 66 * i, 28 + (20 - lh(F.s)) / 2, MN[i], on ? C_TEXT : C_DIM, AL_C, 64);
    }
    for (int j = 0; j < 2; j++) {
      const bool on = v.lg_period == j;
      g.box((int16_t) (206 + 56 * j), 28, 54, 20, 10, on ? C_BLUE : C_CARD);
      stext(g, F.s, 206 + 56 * j, 28 + (20 - lh(F.s)) / 2, PN[j], on ? C_TEXT : C_DIM, AL_C, 54);
    }
  }
  int n = 0, st = LOG_NONE;
  const LogDay *d = log_view(n, st);
  if (st != LOG_READY || n <= 0) {
    const char *msg = st == LOG_NOCARD   ? "Карти пам'яті немає — графіки беруться з її записів (чорна скринька)."
                      : st == LOG_UNPREP ? "Карта не підготовлена: Налаштування → Карта пам'яті → Підготувати карту."
                      : st == LOG_NOTIME ? "Чекаю час від Home Assistant, щоб знайти записи потрібних днів…"
                                         : "Читаю записи з карти…";
    lg_center(g, msg);
    return;
  }
  const int P = lg_days(v), i0 = std::max(0, n - P), cnt = n - i0;
  bool any = false;
  for (int i = i0; i < n; i++) any |= d[i].has != 0;
  int sel = v.lg_sel;
  if (sel >= cnt) sel = -1;
  // підсумок: за весь час чи за вибраний день («Ср 18.11 — …»)
  if (g.visible(0, 50, 320, 20)) {
    char pre[24] = "";
    if (sel >= 0) {
      const LogDay &x = d[i0 + sel];
      snprintf(pre, sizeof pre, "%s %u.%02u — ", LG_WD[x.wd % 7], x.d, x.mo);
      lg_summary(g, v, d, i0 + sel, i0 + sel, pre);
    } else if (any) {
      lg_summary(g, v, d, i0, n - 1, "");
    }
  }
  if (!any) {
    lg_center(g, "Записів за цей час на карті немає (панель була вимкнена чи чорна скринька вимкнена).");
    return;
  }
  const int H = LG_Y1 - LG_Y0;
  if (v.lg_metric == 0) {
    // світло: рядок на день
    const int now_min = lg_now_min(d[n - 1]);
    static const uint16_t C_OFF = c565(0xC0392B), C_UNK = C_TRACK;
    for (int r = 0; r < cnt; r++) {
      const int ya = LG_Y0 + r * H / cnt, yb = LG_Y0 + (r + 1) * H / cnt;
      const int gap = cnt <= 7 ? 4 : 0, hh = std::max(1, yb - ya - gap);
      const LogDay &x = d[i0 + r];
      // вибраний день — тло (у місяці рядок 3–4 точки, тож тло ширше за нього)
      if (r == sel) g.box(2, (int16_t) (ya - (gap ? 2 : 3)), 316, (int16_t) (hh + (gap ? 4 : 6)), 3, C_ROW);
      // підпис: тиждень — кожен день; місяць — сьогодні й кожен 7-й день назад (і вибраний). Вищий за рядок місяця, тож
      // малюється поза перевіркою видимості рядка — інакше на межі смуг кадру його половина губилась би
      if (cnt <= 7 || (cnt - 1 - r) % 7 == 0 || r == sel) {
        char lb[16];
        if (cnt <= 7) snprintf(lb, sizeof lb, "%s %u", LG_WD[x.wd % 7], x.d);
        else snprintf(lb, sizeof lb, "%u.%02u", x.d, x.mo);
        const int ly = cnt <= 7 ? ya + (hh - lh(F.s)) / 2 : ya + hh / 2 - lh(F.s) / 2;
        // біля вибраного дня (місяць) — лише його підпис, сусідні періодичні наклались би
        if (cnt <= 7 || sel < 0 || r == sel || std::abs(r - sel) > 4) stext(g, F.s, 4, ly, lb, r == sel ? C_TEXT : C_DIM);
      }
      if (!g.visible(0, (int16_t) (ya - 3), 320, (int16_t) (yb - ya + 6))) continue;
      const int lim = (r == cnt - 1 && i0 + r == n - 1) ? now_min : 24 * 60;   // сьогодні — до «зараз»
      // смуга: 264 точки на 144 відрізки, однакові кольори — одним прямокутником
      int run0 = 0;
      uint16_t run_c = 0;
      bool run_on = false;
      for (int px = 0; px <= LG_W; px++) {
        bool draw = false;
        uint16_t c = 0;
        if (px < LG_W) {
          const int k = px * 144 / LG_W;
          if (k * 10 < lim) {
            draw = true;
            const uint8_t a1 = x.on[k], a0 = x.off[k];
            if (a1 + a0 == 0) c = C_UNK;
            else if (a0 == 0) c = C_GREEN;
            else if (a1 == 0) c = C_OFF;
            else c = mix565(C_OFF, C_GREEN, (float) a1 / (float) (a1 + a0));
          }
        }
        if (run_on && (!draw || c != run_c || px == LG_W)) {
          g.fill((int16_t) (LG_X0 + run0), (int16_t) ya, (int16_t) (px - run0), (int16_t) hh, run_c);
          run_on = false;
        }
        if (draw && !run_on) {
          run_on = true;
          run0 = px;
          run_c = c;
        }
      }
    }
    // години: 6, 12, 18 — тонкі темні риски; підписи знизу
    for (int hr = 6; hr < 24; hr += 6) {
      const int xx = LG_X0 + LG_W * hr / 24;
      if (g.visible((int16_t) xx, LG_Y0, 1, (int16_t) H)) g.fillA((int16_t) xx, LG_Y0, 1, (int16_t) H, C_PAGE, 150);
    }
    if (g.visible(0, LG_Y1 + 1, 320, 18)) {
      for (int hr = 0; hr <= 24; hr += 6) {
        char b[4];
        snprintf(b, sizeof b, "%d", hr);
        const int xx = LG_X0 + LG_W * hr / 24;
        stext(g, F.s, xx, LG_Y1 + 2, b, C_DIM, hr == 0 ? AL_L : (hr == 24 ? AL_R : AL_C));
      }
    }
    return;
  }
  // батарея / мережа: шкала, дні, смуга мін…макс у кожному стовпчику точок
  const bool bat = v.lg_metric == 1;
  const float lo = bat ? 0.0f : 180.0f, hi = bat ? 100.0f : 260.0f;
  auto Y = [&](float val) { return LG_Y1 - (val - lo) * (float) H / (hi - lo); };
  // вибраний день — тло
  if (sel >= 0) {
    const int xa = LG_X0 + LG_W * sel / cnt, xb = LG_X0 + LG_W * (sel + 1) / cnt;
    if (g.visible((int16_t) xa, LG_Y0 - 2, (int16_t) (xb - xa), (int16_t) (H + 4))) g.box((int16_t) xa, LG_Y0 - 2, (int16_t) (xb - xa), (int16_t) (H + 4), 3, C_ROW);
  }
  // сітка й підписи шкали
  static const int GB[3] = {0, 50, 100}, GV[3] = {200, 220, 240};
  for (int k = 0; k < 3; k++) {
    const float val = bat ? (float) GB[k] : (float) GV[k];
    const int yy = (int) lroundf(Y(val));
    if (g.visible(LG_X0, (int16_t) yy, LG_W, 1)) g.fill(LG_X0, (int16_t) yy, LG_W, 1, C_TRACK);
    char b[8];
    snprintf(b, sizeof b, bat ? "%d%%" : "%d", bat ? GB[k] : GV[k]);
    const int ty = std::min(LG_Y1 - lh(F.s) + 2, std::max(LG_Y0 - 4, yy - lh(F.s) / 2));
    stext(g, F.s, 44, ty, b, C_DIM, AL_R);
  }
  if (!bat) {   // межі 207 і 253 В — пунктиром
    for (int k = 0; k < 2; k++) {
      const int yy = (int) lroundf(Y(k ? 253.0f : 207.0f));
      if (!g.visible(LG_X0, (int16_t) yy, LG_W, 1)) continue;
      for (int xx = 0; xx < LG_W; xx += 6) g.fill((int16_t) (LG_X0 + xx), (int16_t) yy, 3, 1, k ? C_ORANGE : C_RED);
    }
  }
  // межі днів і підписи
  for (int r = 0; r < cnt; r++) {
    const int xa = LG_X0 + LG_W * r / cnt, xb = LG_X0 + LG_W * (r + 1) / cnt;
    const LogDay &x = d[i0 + r];
    const bool mark = cnt <= 7 ? r > 0 : x.wd == 1;   // місяць — понеділки
    if (mark && g.visible((int16_t) xa, LG_Y0, 1, (int16_t) H)) g.fill((int16_t) xa, LG_Y0, 1, (int16_t) H, C_TRACK);
    if (!g.visible(0, LG_Y1 + 1, 320, 18)) continue;
    if (cnt <= 7) {
      stext(g, F.s, xa, LG_Y1 + 2, LG_WD[x.wd % 7], r == sel ? C_TEXT : C_DIM, AL_C, xb - xa);
    } else if (x.wd == 1 && xa + 36 <= LG_X0 + LG_W) {
      char b[8];
      snprintf(b, sizeof b, "%u.%02u", x.d, x.mo);
      stext(g, F.s, xa + 1, LG_Y1 + 2, b, C_DIM);
    }
  }
  // дані: кожен стовпчик точок — свої години
  const int HT = cnt * 24;
  for (int px = 0; px < LG_W; px++) {
    if (!g.visible((int16_t) (LG_X0 + px), LG_Y0, 1, (int16_t) H)) continue;
    const int ha = px * HT / LG_W, hb = std::max(ha + 1, (px + 1) * HT / LG_W);
    int mn = 100000, mx = -1, lo_m = 0, hi_m = 0;
    for (int hh = ha; hh < hb && hh < HT; hh++) {
      const LogHour &x = d[i0 + hh / 24].h[hh % 24];
      if (bat) {
        if (x.s_min == 255) continue;
        mn = std::min(mn, (int) x.s_min);
        mx = std::max(mx, (int) x.s_max);
      } else {
        if (x.v_min == 0) continue;
        mn = std::min(mn, (int) x.v_min);
        mx = std::max(mx, (int) x.v_max);
        lo_m += x.lo;
        hi_m += x.hi;
      }
    }
    if (mx < 0) continue;
    const float fmn = std::max(lo, std::min(hi, (float) mn)), fmx = std::max(lo, std::min(hi, (float) mx));
    int ya = (int) lroundf(Y(fmx)), yb = (int) lroundf(Y(fmn));
    if (yb - ya < 2) yb = ya + 2;
    const int16_t xx = (int16_t) (LG_X0 + px);
    if (bat) {
      const uint16_t c = mn < 20 ? C_RED : (mn < 40 ? C_YELLOW : C_GREEN);
      if (LG_Y1 - yb > 0) g.fill(xx, (int16_t) yb, 1, (int16_t) (LG_Y1 - yb), Gfx::blend(C_PAGE, c, 70));   // заливка під смугою
      g.fill(xx, (int16_t) ya, 1, (int16_t) (yb - ya), c);
    } else {
      g.fill(xx, (int16_t) ya, 1, (int16_t) (yb - ya), C_BLUE);
      if (lo_m > 0 || mn < 207) {   // нижче 207 В — червоним
        const int y207 = (int) lroundf(Y(207.0f));
        const int a2 = std::max(ya, y207);
        if (yb > a2) g.fill(xx, (int16_t) a2, 1, (int16_t) (yb - a2), C_RED);
      }
      if (hi_m > 0 || mx > 253) {   // вище 253 В — помаранчевим
        const int y253 = (int) lroundf(Y(253.0f));
        const int b2 = std::min(yb, y253);
        if (b2 > ya) g.fill(xx, (int16_t) ya, 1, (int16_t) (b2 - ya), C_ORANGE);
      }
    }
  }
}

void draw_page(Gfx &g, View &v, int page) {
  g_where = (uint8_t) page;
  switch (page) {
    case PG_ENERGY: page_energy(g, v); break;
    case PG_BMS: page_bms(g, v); break;
    case PG_BMSMORE: page_bms_more(g, v); break;
    case PG_HOME: page_home(g, v); break;
    case PG_SAVER: page_saver(g, v); break;
    case PG_FC: page_fc(g, v); break;
    case PG_FCD: page_fcd(g, v); break;
    case PG_STATS: page_stats(g, v); break;
    case PG_LOG: page_log(g, v); break;
    default: break;
  }
}

// ділянки, що рухаються на поточній сторінці
static bool pul(View &v, int id) { return !LB(v, id).hidden && (LB(v, id).plo || v.bt0[id]); }
static inline bool differs(float a, float b) { return (std::isnan(a) != std::isnan(b)) || (!std::isnan(a) && a != b); }
int page_dyn(View &v, Rect *out, int max, bool commit) {
  const Model &m = *v.m;
  int n = 0;
  auto add = [&](int x, int y, int w, int h) {
    if (n < max) out[n++] = Rect((int16_t) x, (int16_t) y, (int16_t) w, (int16_t) h);
  };
  const bool anim = (m.flags & F_ANIM) != 0;
  switch (v.page) {
    case PG_ENERGY: {
      float a0, a1;
      Rect cur;
      if (hl_angles(v, a0, a1)) cur = arc_rect(a0, a1);
      if (differs(v.soc, v.d_soc)) {
        add(4, 30, 144, 144);
      } else {
        const Rect r = runion(v.hl_prev, cur);
        if (!r.empty() && n < max) out[n++] = r;
      }
      if (commit) {
        v.d_soc = v.soc;
        v.hl_prev = cur;
      }
      static const int16_t ln[3][4] = {{30, 12, 136, 12}, {14, 34, 70, 108}, {96, 108, 152, 34}};
      for (int i = 0; i < 3; i++) {
        if (!m.lon[i]) continue;
        const int x0 = std::min(ln[i][0], ln[i][2]), x1 = std::max(ln[i][0], ln[i][2]);
        const int y0 = std::min(ln[i][1], ln[i][3]), y1 = std::max(ln[i][1], ln[i][3]);
        add(152 + x0 - 6, 28 + y0 - 6, x1 - x0 + 12, y1 - y0 + 12);
      }
      if (pul(v, T_IC_GRID_N)) add(152, 24, 34, 34);
      if (pul(v, T_SOC_SUB)) add(4, 106, 144, 22);
      break;
    }
    case PG_BMS:
      if ((m.flags & F_BMS_OFF) && (m.flags & F_BO_SPIN)) add(22, 33, 26, 26);
      for (int k = 0; k < 6; k++)
        if (differs(v.cell[k], v.d_cell[k])) add(200, 58 + 21 * k + 4, 62, 11);
      if (differs(v.num[N_BM_SOC], v.d_num[N_BM_SOC])) add(12, 30, 152, 50);
      if (differs(v.num[N_BM_V], v.d_num[N_BM_V])) add(84, 112, 80, 24);
      if (differs(v.num[N_BM_I], v.d_num[N_BM_I])) add(84, 136, 80, 24);
      if (pul(v, T_BC_BAL_IC)) add(238, 29, 26, 26);
      break;
    case PG_BMSMORE:
      break;
    case PG_HOME:
      if (anim && m.sc[SC_HOME][0]) add(8, 76, 48, 44);
      if ((m.flags & F_ALARM) || pul(v, T_AL_ICON)) add(4, 28, 312, 44);
      if (pul(v, T_BTN_LIGHT_IC)) add(22, 128, 28, 32);
      break;
    case PG_SAVER:
      if (anim) add(146, 30, 28, 54);
      if (anim && m.sc[SC_SAVER][0]) add(46, 100, 72, 64);
      break;
    case PG_FC:
      if (anim)
        for (int j = 0; j < 3; j++)
          if (m.sc[SC_FP0 + j][0]) add(29 + 106 * j, 62, 50, 46);
      break;
    case PG_STATS:   // стовпчики ростуть 600 мс після входу
      if (anim && (int32_t) (v.now - v.st_t0) < 700) add(4, 56, 312, 124);
      break;
    default: break;
  }
  if (commit) {
    for (int i = 0; i < N_COUNT; i++) v.d_num[i] = v.num[i];
    for (int k = 0; k < 6; k++) v.d_cell[k] = v.cell[k];
    if (v.page != PG_ENERGY) {
      v.d_soc = v.soc;
      v.hl_prev = Rect();
    }
  }
  return n;
}

// ================================================================ вікна
Rect overlay_rect(int which) {
  switch (which) {
    case 0: return Rect(16, 34, 288, 156);
    case 1: return Rect(8, 28, 304, 166);
    default: return Rect(40, 34, 240, 156);
  }
}
static float scroll_of(uint32_t dt, int total, int box) {
  if (total <= box) return 0;
  const float dist = (float) (total - box);
  const float tm = dist / 25.0f * 1000.0f;   // 25 точок за секунду
  const float cyc = 1500 + tm + 1500 + tm;
  const float ph = fmodf((float) dt, cyc);
  if (ph < 1500) return 0;
  if (ph < 1500 + tm) return (ph - 1500) / tm * dist;
  if (ph < 3000 + tm) return dist;
  return dist - (ph - 3000 - tm) / tm * dist;
}
// 15.11 (власник: «все всплывающие сообщения в виде таблиц сделай»): вікно таблицею. Текст із табуляцією — рядки
// «назва\tзначення\n…»: назва ліворуч сірим, значення — у другій колонці білим (довге переноситься), між рядками — тонка
// лінія; рядок без табуляції — примітка на всю ширину (сірим). Не влазить — прокручується, як звичайний текст. Текст без
// табуляції (сповіщення HA, помилки голосу) — як був.
static int msg_table(Gfx &g, Font *f, int x, int y, int w, const char *s, float scroll, bool draw) {
  int lw = 0;   // колонка назв — за найширшою назвою, не більше половини
  for (const char *p = s; *p;) {
    const char *e = strchr(p, '\n');
    if (e == nullptr) e = p + strlen(p);
    const char *t = (const char *) memchr(p, '\t', (size_t) (e - p));
    if (t != nullptr) lw = std::max(lw, text_wn(f, p, (int) (t - p)));
    p = *e ? e + 1 : e;
  }
  if (lw > w / 2) lw = w / 2;
  const int gap = 12, vx = x + lw + gap, vw = w - lw - gap, row_gap = 7, lhh = lh(f);
  char cell[256];
  int yy = 0;
  bool first = true;
  for (const char *p = s; *p;) {
    const char *e = strchr(p, '\n');
    if (e == nullptr) e = p + strlen(p);
    const char *t = (const char *) memchr(p, '\t', (size_t) (e - p));
    const int ry = y + yy - (int) scroll;
    const char *v0 = t != nullptr ? t + 1 : p;
    size_t n = std::min<size_t>((size_t) (e - v0), sizeof cell - 1);
    memcpy(cell, v0, n);
    cell[n] = 0;
    int rh = text_wrap(g, f, t != nullptr ? vx : x, ry, t != nullptr ? vw : w, 2000, cell, C_TEXT, AL_L, 0, false);
    if (rh < lhh) rh = lhh;
    if (draw) {
      // лінія між рядками — світліша за C_TRACK: на тлі вікна (C_WIN) та майже не видна (знімок 17:00)
      if (!first) g.fill((int16_t) x, (int16_t) (ry - (row_gap + 1) / 2), (int16_t) w, 1, c565(0x45525E));
      if (t != nullptr) {
        char lb[96];
        const size_t ln = std::min<size_t>((size_t) (t - p), sizeof lb - 1);
        memcpy(lb, p, ln);
        lb[ln] = 0;
        text(g, f, x, ry, lb, C_DIM, AL_L, lw);
        text_wrap(g, f, vx, ry, vw, rh, cell, C_TEXT, AL_L, 0, true);
      } else {
        text_wrap(g, f, x, ry, w, rh, cell, C_DIM, AL_L, 0, true);
      }
    }
    yy += rh + row_gap;
    first = false;
    p = *e ? e + 1 : e;
  }
  return yy > 0 ? yy - row_gap : 0;
}
// висота вмісту вікна повідомлення (таблиця чи текст) — для прокрутки
static int msg_height(Gfx &g, const char *s) {
  if (strchr(s, '\t') != nullptr) return msg_table(g, F.s, 26, 70, 268, s, 0, false);
  return text_wrap(g, F.s, 26, 70, 268, 76, s, C_TEXT, AL_L, 0, false);
}

// ---------------------------------------------------------------- Т169: прокрутка вмісту вікна повідомлення
// 17.11 (власник: «пролистывание текста всплывающего окна во время оповещения голосом — тормозит»). Було: поки довга
// таблиця прокручується, кожен кадр кожна смуга під нею (~6) малювала заново сторінку (під вікном її не видно), а вікно
// двічі розкладало всю таблицю (висота + малювання) — ~12 розкладок тексту на кадр; під час голосу декодер звуку (те саме
// ядро, вищий пріоритет) ще й рве кадри — прокрутка (за годинником) стрибає. Тепер: висота — раз на текст; вміст (таблиця
// чи текст) — картинкою раз на текст (PSRAM 268 × до 640), кадр бере з неї смужку зі зсувом; сторінка під непрозорим
// вікном не малюється — лише поля обабіч (pui.cpp, draw_all). Консоль «scr 0|1» — по-старому / по-новому.
volatile bool g_scr_new = true;
static uint32_t text_hash(const char *s) {
  uint32_t h = 2166136261u;
  for (; *s; s++) {
    h ^= (uint8_t) *s;
    h *= 16777619u;
  }
  return h;
}
static constexpr int MSGL_W = 268, MSGL_H = 640;
static struct {
  uint32_t hh{0}, ph{0};   // відбиток тексту, для якого порахована висота / намальована картинка
  int h{-1};
  uint16_t *px{nullptr};
  bool ok{false};
} g_msgl;
// висота вмісту — раз на текст (а не щокадру для кожної смуги)
static int msg_total(Gfx &g, const char *s) {
  if (!g_scr_new) return msg_height(g, s);
  const uint32_t h = text_hash(s);
  if (g_msgl.h < 0 || g_msgl.hh != h) {
    g_msgl.h = msg_height(g, s);
    g_msgl.hh = h;
  }
  return g_msgl.h;
}
bool msg_scrolling(View &v) {
  if (v.m == nullptr || !v.m->msg_on) return false;
  Gfx dummy;
  return msg_total(dummy, v.m->msg_text) > 76;
}
// вміст картинкою (раз на текст): тло вікна, таблиця чи текст від (26, 70) без прокрутки
static bool msg_layer(const char *s, int total) {
  if (total <= 0 || total > MSGL_H) return false;
  const uint32_t h = text_hash(s);
  if (g_msgl.ok && g_msgl.ph == h) return true;
  if (g_msgl.px == nullptr) {
    g_msgl.px = (uint16_t *) heap_caps_malloc((size_t) MSGL_W * MSGL_H * 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (g_msgl.px == nullptr) return false;
  }
  Gfx lg;
  lg.target(g_msgl.px, 26, 70, MSGL_W, (int16_t) total);
  lg.fill(26, 70, MSGL_W, (int16_t) total, C_WIN);
  if (strchr(s, '\t') != nullptr) msg_table(lg, F.s, 26, 70, 268, s, 0, true);
  else text_wrap(lg, F.s, 26, 70, 268, total, s, C_TEXT, AL_L, 0);
  g_msgl.ph = h;
  g_msgl.ok = true;
  return true;
}

// кнопки вікна: звичайне — «Повторити» (106…216) і OK (224…294); питання (Т171, msg_rep 2) — ширша червона «так»
// ліворуч і «ні» праворуч (на місці OK — той самий дотик закриває). Ті самі прямокутники — і для дотику (hit)
static Rect msg_btn_yes(const Model &m) { return m.msg_rep == 2 ? Rect(26, 146, 160, 34) : Rect(106, 146, 110, 34); }
static Rect msg_btn_no(const Model &m) { return m.msg_rep == 2 ? Rect(194, 146, 100, 34) : Rect(224, 146, 70, 34); }

static void ov_msg(Gfx &g, View &v) {
  const Model &m = *v.m;
  g.box(16, 34, 288, 156, 12, C_BLUE);
  g.box(18, 36, 284, 152, 10, C_WIN);
  stext(g, F.m, 26, 44, m.msg_title, C_TEXT, AL_L, 268);
  const int total = msg_total(g, m.msg_text);
  const float sc = v.pre ? 0 : scroll_of(v.now - v.msg_t0, total, 76);
  if (g_scr_new && total > 76 && msg_layer(m.msg_text, total)) {
    // Т169: смужка картинки вмісту зі зсувом (рядки 69…145 вікна; над вмістом — тло вікна)
    const Rect prev = g.narrow(26, 69, 268, 77);
    const Rect c = g.clipRect();
    int16_t tx, ty, tw;
    uint16_t *px = g.raw(tx, ty, tw);
    const int si = (int) sc, ox = g.ox(), oy = g.oy();
    for (int y = c.y; y < c.y + c.h && c.w > 0; y++) {
      uint16_t *d = px + (y - ty) * tw + (c.x - tx);
      const int ly = (y - oy) - 70 + si;
      if (ly < 0 || ly >= total) {
        for (int x = 0; x < c.w; x++) d[x] = C_WIN;
        continue;
      }
      memcpy(d, g_msgl.px + ly * MSGL_W + ((c.x - ox) - 26), (size_t) c.w * 2);
    }
    g.restore(prev);
  } else if (strchr(m.msg_text, '\t') != nullptr) {
    const Rect prev = g.narrow(26, 69, 268, 77);   // таблиця не вилазить на заголовок і кнопки (під заголовком — зазор)
    msg_table(g, F.s, 26, 70, 268, m.msg_text, sc, true);
    g.restore(prev);
  } else {
    text_wrap(g, F.s, 26, 70, 268, 76, m.msg_text, C_TEXT, AL_L, sc);
  }
  const Rect ry = msg_btn_yes(m), rn = msg_btn_no(m);
  if (m.msg_rep) {   // «Повторити» чи (питання, Т171) червона «так»
    g.box(ry.x, ry.y, ry.w, ry.h, 12, m.msg_rep == 2 ? C_RED : C_CARD);
    stext(g, F.s, ry.x, ry.y + (ry.h - lh(F.s)) / 2, m.msg_rep == 2 ? m.msg_yes : "Повторити", C_TEXT, AL_C, ry.w);
  }
  g.box(rn.x, rn.y, rn.w, rn.h, 12, C_CARD);
  stext(g, F.s, rn.x, rn.y + (rn.h - lh(F.s)) / 2, m.msg_rep == 2 ? m.msg_no : "OK", C_TEXT, AL_C, rn.w);
}
static void ov_fcb(Gfx &g, View &v) {
  g.box(8, 28, 304, 166, 12, C_WIN);
  stext(g, F.s, 18, 34, "Найближчі години", C_DIM);
  stext(g, F.icon, 304, 32, "\U000F0156", C_DIM, AL_R);
  for (int i = 0; i < 6; i++) {
    const int x = 13 + 49 * i;
    label(g, v, T_FH_T0 + i, F.s, x, 54, AL_C, 49);
    label(g, v, T_FH_I0 + i, F.icon, x, 72, AL_C, 49);
    label(g, v, T_FH_V0 + i, F.s, x, 94, AL_C, 49);
  }
  g.fill(18, 116, 284, 1, c565(0x37474F));
  for (int j = 0; j < 4; j++) {
    const int x = 12 + 74 * j;
    label(g, v, T_FD_N0 + j, F.s, x, 122, AL_C, 74);
    label(g, v, T_FD_I0 + j, F.icon, x, 140, AL_C, 74);
    label(g, v, T_FD_T0 + j, F.s, x, 162, AL_C, 74);
    label(g, v, T_FD_P0 + j, F.s, x, 178, AL_C, 74);
  }
}
static void ov_va(Gfx &g, View &v) {
  const Model &m = *v.m;
  g.box(40, 34, 240, 156, 14, C_BLUE);
  g.box(42, 36, 236, 152, 12, c565(0x1A232B));
  const int ph = v.va_phase;
  const uint32_t t = v.now - v.va_t0;
  const float cx = 160, cy = 76;
  if (ph == 1 && !v.pre) {
    // кільце розходиться навколо мікрофона
    const float k = ease_out((float) (t % 1100) / 1100.0f);
    const float size = 50 + 26 * k;
    g.circle(cx, cy, size / 2, C_BLUE, (uint8_t) ((1 - k) * 190 * 0.55f));
  }
  if (ph == 2) {
    g.arc(cx, cy, 25.5f, 5, C_TRACK);
    const float a = v.pre ? 0 : (float) (t % 1100) / 1100.0f * 360.0f;
    g.arc(cx, cy, 25.5f, 5, C_BLUE, a, a + 80);
  }
  if (ph == 3) {
    static const uint32_t ms[5] = {260, 340, 210, 300, 380};
    for (int i = 0; i < 5; i++) {
      float h = 8;
      if (!v.pre && t > (uint32_t) (i * 70)) {
        const float q = (float) ((t - i * 70) % (2 * ms[i])) / (float) ms[i];
        h = 8 + 26 * (0.5f - 0.5f * cosf(q * 3.14159265f));
      }
      const float x = cx - 29.5f + i * 13;
      g.box((int16_t) lroundf(x), (int16_t) lroundf(cy - h / 2), 7, (int16_t) lroundf(h), 3, C_BLUE);
    }
  }
  if (ph == 1 || ph == 4) {
    const char *ic = ph == 4 ? "\U000F0026" : "\U000F036C";
    stext(g, F.big, 42, 56, ic, ph == 4 ? C_RED : C_TEXT, AL_C, 236);
  }
  static const char *const st[] = {"", "Слухаю…", "Думаю…", "Відповідаю…", "Не вдалося"};
  if (ph >= 1 && ph <= 4) stext(g, F.m, 42, 114, st[ph], C_TEXT, AL_C, 236);
  const char *tx = (ph == 1 && m.va_txt[0] == 0)
                       ? ((m.flags & F_ONLINE) ? "Питайте · дотик — закрити" : "Говоріть · дотик — закрити")
                       : m.va_txt;
  const int total = text_wrap(g, F.s, 52, 136, 220, 50, tx, C_DIM, AL_C, 0, false);
  const float sc = v.pre ? 0 : scroll_of(v.now - v.va_txt_t0, total, 50);
  text_wrap(g, F.s, 52, 136, 220, 50, tx, C_DIM, AL_C, sc);
}
static void ov_cal(Gfx &g, View &v) {
  const Model &m = *v.m;
  g.fill(0, 0, 320, 240, c565(0x10161C));
  stext(g, F.m, 0, 120 - 22 - lh(F.m) / 2, "Калібрування сенсора", C_TEXT, AL_C, 320);
  const Label &h = LB(v, T_CAL_HINT);
  text_wrap(g, F.s, 35, 120 + 6 - lh(F.s) / 2, 250, 40, h.t, C_DIM, AL_C, 0);
  text_wrap(g, F.s, 35, 120 + 40 - lh(F.s) / 2, 250, 40, "Скасування — само за 30 с", C_DIM, AL_C, 0);
  const int i = m.cal_step < 0 ? 0 : (m.cal_step > 3 ? 3 : m.cal_step);
  const int x = touch_latch::TouchLatch::calib_target_x(i), y = touch_latch::TouchLatch::calib_target_y(i);
  g.fill((int16_t) (x - 16), (int16_t) (y - 1), 33, 3, C_ORANGE);
  g.fill((int16_t) (x - 1), (int16_t) (y - 16), 3, 33, C_ORANGE);
}
void draw_overlay_one(Gfx &g, View &v, int which) {
  const Rect r = overlay_rect(which);
  if (!g.visible(r.x, r.y, r.w, r.h)) return;
  g_where = (uint8_t) (WH_OVL0 + which);
  if (which == 0) ov_msg(g, v);
  else if (which == 1) ov_fcb(g, v);
  else ov_va(g, v);
}
void draw_overlays(Gfx &g, View &v, bool msg, bool fcb, bool va, bool cal) {
  if (msg) draw_overlay_one(g, v, 0);
  if (fcb) draw_overlay_one(g, v, 1);
  if (va) draw_overlay_one(g, v, 2);
  if (cal) ov_cal(g, v);
}
int overlay_dyn(View &v, Rect *out, int max) {
  int n = 0;
  auto add = [&](const Rect &r) {
    if (n < max) out[n++] = r;
  };
  auto popping = [](const Pop &p) { return (p.want && p.a < 1) || (!p.want && p.a > 0); };
  const Pop *pp[3] = {&v.msg, &v.fcb, &v.va};
  for (int w = 0; w < 3; w++) {
    if (popping(*pp[w])) {
      Rect r = overlay_rect(w);
      r.h += 12;
      add(r);
    }
  }
  if (v.va.a > 0 && (v.va_phase >= 1 && v.va_phase <= 3)) add(Rect(104, 44, 112, 66));
  if (v.va.a > 0) {
    const char *tx = (v.va_phase == 1 && v.m->va_txt[0] == 0)
                         ? ((v.m->flags & F_ONLINE) ? "Питайте · дотик — закрити" : "Говоріть · дотик — закрити")
                         : v.m->va_txt;
    Gfx dummy;
    if (text_wrap(dummy, F.s, 52, 136, 220, 50, tx, 0, AL_C, 0, false) > 50) add(Rect(52, 136, 220, 50));
  }
  if (v.msg.a > 0) {
    Gfx dummy;
    if (msg_total(dummy, v.m->msg_text) > 76) add(Rect(26, 69, 268, 77));   // Т169: висота — раз на текст
  }
  return n;
}

// ================================================================ що під пальцем
int hit(View &v, int x, int y, Rect &r, uint8_t &rad) {
  const Model &m = *v.m;
  auto in = [&](int rx, int ry, int rw, int rh) { return x >= rx && y >= ry && x < rx + rw && y < ry + rh; };
  rad = 0;
  if (m.cal_on) return W_NONE;
  if (v.va.a > 0.5f && in(40, 34, 240, 156)) {
    r = Rect(40, 34, 240, 156);
    rad = 14;
    return W_VA;
  }
  if (v.fcb.a > 0.5f && in(8, 28, 304, 166)) {
    r = Rect(8, 28, 304, 166);
    rad = 12;
    return W_FCB;
  }
  if (v.msg.a > 0.5f) {
    const Rect rn = msg_btn_no(m), ry = msg_btn_yes(m);
    if (in(rn.x, rn.y, rn.w, rn.h)) {
      r = rn;
      rad = 12;
      return W_MSG_OK;
    }
    if (m.msg_rep && in(ry.x, ry.y, ry.w, ry.h)) {
      r = ry;
      rad = 12;
      return W_MSG_REP;
    }
    if (in(16, 34, 288, 156)) return W_MSG_BOX;
  }
  // рядок стану: кожен значок (з запасом 6 точок обабіч і 12 донизу) — найближчий до пальця. 18.11: крім кнопок сторінки
  // впритул під рядком («Графіки ›» на «Споживанні», перемикачі «Графіків») — нижче рядка вони важливіші за запас значків
  // (перевірка знімком: дотик по «Графіки ›» відкрив «Акумулятор панелі»)
  const bool top_btn = y >= 27 && (v.page == PG_LOG || (v.page == PG_STATS && x >= 232));
  if (y < 26 + 12 && v.sb_n > 0 && !top_btn) {
    int best = -1, bd = 1000;
    for (int k = 0; k < v.sb_n; k++) {
      const int c = (v.sb_x0[k] + v.sb_x1[k]) / 2, d = abs(x - c);
      if (x >= v.sb_x0[k] - 6 && x < v.sb_x1[k] + 6 && d < bd) {
        bd = d;
        best = k;
      }
    }
    if (best >= 0) {
      const int id = v.sb_id[best];
      int x0 = v.sb_x0[best], x1 = v.sb_x1[best];
      // таймер і кімната — значок і число разом
      for (int k = 0; k < v.sb_n; k++) {
        const int o = v.sb_id[k];
        const bool pair = ((id == T_SB_TMR_IC || id == T_SB_TMR) && (o == T_SB_TMR_IC || o == T_SB_TMR)) ||
                          ((id == T_SB_ROOM_IC || id == T_SB_ROOM) && (o == T_SB_ROOM_IC || o == T_SB_ROOM));
        if (pair) {
          x0 = std::min<int>(x0, v.sb_x0[k]);
          x1 = std::max<int>(x1, v.sb_x1[k]);
        }
      }
      r = Rect((int16_t) (x0 - 4), 0, (int16_t) (x1 - x0 + 8), 26);
      rad = 6;
      switch (id) {
        case T_IC_MIC: return W_MIC_SB;
        case T_SB_TMR_IC:
        case T_SB_TMR: return W_SB_TMR;
        case T_SB_ROOM_IC:
        case T_SB_ROOM: return W_SB_ROOM;
        case T_IC_ALARM: return W_SB_ALARM;
        case T_IC_GRID: return W_SB_GRID;
        case T_IC_BT: return W_SB_BT;
        case T_IC_WIFI: return W_SB_WIFI;
        case T_IC_RADIO: return W_SB_RADIO;
        case SB_BAT: return W_SB_BAT;
        case T_CLOCK: return W_SB_CLOCK;
        case T_DATE: return W_SB_DATE;
        default: break;
      }
    }
  }
  if (y >= 196) {
    const int i = std::min(NAV_N - 1, std::max(0, x * NAV_N / 320));
    r = Rect((int16_t) nav_x0(i), 196, (int16_t) nav_w(i), 44);
    return W_NAV0 + i;
  }
  if (y < 26) return W_NONE;
  switch (v.page) {
    case PG_ENERGY:
      // схема: мережа (значок і напруга), дім (значок і потужність), батарея (значок і стан); кільце — теж батарея
      if (in(152, 28, 86, 44)) {
        r = Rect(152, 28, 86, 44);
        rad = 8;
        return W_E_GRID;
      }
      if (in(234, 28, 84, 44)) {
        r = Rect(234, 28, 84, 44);
        rad = 8;
        return W_E_HOUSE;
      }
      if (in(160, 136, 150, 46) || in(4, 30, 144, 144)) {
        r = in(4, 30, 144, 144) ? Rect(4, 30, 144, 144) : Rect(160, 136, 150, 46);
        rad = in(4, 30, 144, 144) ? 72 : 8;
        return W_E_BATT;
      }
      break;
    case PG_BMS:
      if (m.flags & F_BMS_OFF) {
        if (in(70, 154, 180, 34)) {
          r = Rect(70, 154, 180, 34);
          rad = 10;
          return W_BO_BTN;
        }
        if (in(14, 28, 292, 166)) return W_BO_CARD;
      }
      if (in(4, 26, 168, 168)) {
        r = Rect(4, 26, 168, 168);
        rad = 12;
        return W_BMS_CARD;
      }
      if (in(176, 26, 140, 168)) {
        r = Rect(176, 26, 140, 168);
        rad = 12;
        return W_BMS_CARD;
      }
      break;
    case PG_BMSMORE:
      if (in(4, 26, 312, 168)) {
        r = Rect(4, 26, 312, 168);
        rad = 12;
        return W_BMSMORE_CARD;
      }
      break;
    case PG_HOME:
      if (in(4, 76, 312, 44)) {
        r = Rect(4, 76, 312, 44);
        rad = 12;
        return W_WCARD;
      }
      if (in(4, 124, 116, 40)) {
        r = Rect(4, 124, 116, 40);
        rad = 12;
        return W_LIGHT;
      }
      if (in(124, 124, 140, 40)) {
        r = Rect(124, 124, 140, 40);
        rad = 12;
        return W_MIC;
      }
      if (in(268, 124, 48, 40)) {
        r = Rect(268, 124, 48, 40);
        rad = 12;
        return W_ONLINE;
      }
      if (in(30, 166, 240, 30)) return W_SLIDER;
      break;
    case PG_FC:
      for (int j = 0; j < 3; j++)
        if (in(4 + 106 * j, 44, 100, 114)) {
          r = Rect((int16_t) (4 + 106 * j), 44, 100, 114);
          rad = 12;
          return W_FC_D0 + j;
        }
      return W_FC_PAGE;
    case PG_FCD:
      r = Rect(6, 26, 308, 168);
      rad = 12;
      return W_FCD_PAGE;
    case PG_SAVER: return W_SAVER;
    case PG_STATS:   // 10.11: стовпчики днів — вибрати день у картку
      if (y >= 112) {
        const int i = std::min(6, std::max(0, (x - 4) / 44));
        r = Rect((int16_t) (4 + 44 * i), 112, 43, 83);
        rad = 6;
        return W_ST_D0 + i;
      }
      if (y < 46 && x >= 232) {   // 18.11: «Графіки ›»
        r = Rect(240, 27, 74, 18);
        rad = 9;
        return W_ST_LOG;
      }
      break;
    case PG_LOG: {   // 18.11 (Т170, крок 3): що, за скільки, день
      if (y < 50) {
        for (int i = 0; i < 3; i++)
          if (x >= 4 + 66 * i && x < 4 + 66 * i + 64) {
            r = Rect((int16_t) (4 + 66 * i), 28, 64, 20);
            rad = 10;
            return W_LG_M0 + i;
          }
        for (int j = 0; j < 2; j++)
          if (x >= 206 + 56 * j && x < 206 + 56 * j + 54) {
            r = Rect((int16_t) (206 + 56 * j), 28, 54, 20);
            rad = 10;
            return W_LG_P0 + j;
          }
        break;
      }
      if (y < LG_Y0 - 4 || y > LG_Y1 + 2) break;
      int n = 0, st = LOG_NONE;
      log_view(n, st);
      if (st != LOG_READY || n <= 0) break;
      const int cnt = std::min(n, lg_days(v)), H = LG_Y1 - LG_Y0;
      if (v.lg_metric == 0) {   // світло — рядок на день
        const int row = std::min(cnt - 1, std::max(0, (y - LG_Y0) * cnt / H));
        const int ya = LG_Y0 + row * H / cnt, yb = LG_Y0 + (row + 1) * H / cnt;
        r = Rect(2, (int16_t) (ya - 1), 316, (int16_t) std::max(4, yb - ya + 2));
        rad = 4;
        return W_LG_D0 + row;
      }
      const int col = std::min(cnt - 1, std::max(0, (x - LG_X0) * cnt / LG_W));   // батарея, мережа — стовпчик дня
      const int xa = LG_X0 + LG_W * col / cnt, xb = LG_X0 + LG_W * (col + 1) / cnt;
      r = Rect((int16_t) xa, LG_Y0 - 2, (int16_t) std::max(4, xb - xa), (int16_t) (H + 4));
      rad = 3;
      return W_LG_D0 + col;
    }
    default: break;
  }
  return W_NONE;
}

}  // namespace esphome::pui
#endif
