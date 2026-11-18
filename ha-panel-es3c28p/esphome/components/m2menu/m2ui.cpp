// Меню ПОТУЖНОГО РАДІО (source/yoRadio/src/m2/m2ui.cpp) на панелі ES3C28P. Власник 04.11.2026: «в радио работа с меню
// была отработана, возьми оттуда код работы». Логіка дотику, прокрутки, інерції, пружин, хвилі й малювання — як у радіо;
// змінено лише стик: вивід — смуги й DMA компонента pui (m2bridge_panel.h; до 07.11 — fast_lcd), калібрування сенсора — своє в панелі.
#include "m2ui.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "esphome/core/log.h"
#include "m2simd.h"
#include "m2bridge_panel.h"

volatile uint32_t g_m2Frames = 0;

namespace m2 {

Menu M;

static const int16_t STRIP_PX = 320 * 32;      /* найбільша смуга за раз */
static const uint32_t T_TRANS = 240;           /* перехід між сторінками, мс */

static inline float easeOut(float t){ if(t < 0) t = 0; if(t > 1) t = 1; float u = 1 - t; return 1 - u * u * u; }

/*  =================== Page =================== */
void Page::back(){ M.pop(); }

/*  =================== спільні елементи =================== */
void drawCard(Gfx& g, int16_t x, int16_t y, int16_t w, int16_t h, bool first, bool last, uint16_t c){
  if(first && last){ g.box(x, y, w, h, R_CARD, c); return; }
  if(!first && !last){ g.fill(x, y, w, h, c); return; }
  Rect s = g.narrow(x, y, w, h);
  if(first) g.box(x, y, w, h + R_CARD, R_CARD, c);
  else      g.box(x, y - R_CARD, w, h + R_CARD, R_CARD, c);
  g.restore(s);
}

void drawSwitch(Gfx& g, int16_t x, int16_t y, float pos, bool enabled){
  if(pos < 0) pos = 0; if(pos > 1) pos = 1;
  uint16_t track = Gfx::blend(C_SURF2, C_ACC, (uint8_t)(pos * 255));
  if(!enabled) track = Gfx::blend(track, C_SURF, 140);
  g.box(x, y, 40, 24, 12, track);
  g.circle(x + 12 + pos * 16, y + 12, 9.2f, enabled ? C_KNOB : C_TXT3);
}

void drawSeg(Gfx& g, int16_t x, int16_t y, int16_t w, int16_t h, const char* const* opts, uint8_t n, float pos, bool enabled){
  if(!n) return;
  g.box(x, y, w, h, 9, C_SURF2);
  const float pw = (w - 4) / (float)n;
  if(pos >= 0){
    int16_t px = (int16_t)lroundf(x + 2 + pos * pw);
    g.box(px, y + 2, (int16_t)pw, h - 4, 7, enabled ? C_ACC : C_TXT3);
  }
  for(uint8_t i = 0; i < n; i++){
    bool on = pos >= 0 && fabsf(pos - i) < 0.5f;
    int16_t cx = (int16_t)(x + 2 + pw * i + pw / 2);
    g.text(cx, y + h / 2 + 4, opts[i], F_SMB, on ? C_ACCTXT : (enabled ? C_TXT : C_TXT3), AL_C, (int16_t)pw - 4);
  }
}

void drawSlider(Gfx& g, int16_t x, int16_t y, int16_t w, float frac, bool enabled, float zero){
  if(frac < 0) frac = 0; if(frac > 1) frac = 1;
  const float kx = x + 9 + frac * (w - 18);
  g.box(x, y - 2, w, 4, 2, C_SURF2);
  uint16_t ac = enabled ? C_ACC : C_TXT3;
  if(zero >= 0){
    const float zx = x + 9 + zero * (w - 18);
    float a = zx < kx ? zx : kx, b = zx < kx ? kx : zx;
    if(b - a >= 1) g.fill((int16_t)a, y - 2, (int16_t)(b - a), 4, ac);
    g.fill((int16_t)zx - 1, y - 6, 2, 12, C_TXT3);
  }else if(kx - x >= 3) g.box(x, y - 2, (int16_t)(kx - x) + 2, 4, 2, ac);
  g.circle(kx, y, 9, enabled ? C_KNOB : C_TXT3);
}

void drawBadge(Gfx& g, int16_t x, int16_t y, uint8_t ic, uint16_t color){
  g.box(x, y, 28, 28, R_BADGE, color);
  /*  на світлих плашках (жовта) — темний значок  */
  uint16_t r = (color >> 11) & 31, gg = (color >> 5) & 63, b = color & 31;
  bool light = (r * 2 + gg * 3 + b) > 190;
  icon(g, ic, x + 14, y + 14, light ? RGB(40, 36, 16) : 0xFFFF, color);
}

/*  =================== рядки =================== */
Item iSection(const char* label){ Item i; i.type = IT_SECTION; i.label = label; return i; }
Item iNav(const char* label, uint8_t ic, uint16_t badge, TextFn value, ActFn act){ Item i; i.type = IT_NAV; i.label = label; i.icon = ic; i.badge = badge; i.text = value; i.act = act; return i; }
Item iSwitch(const char* label, uint8_t ic, uint16_t badge, GetFn get, SetFn set){ Item i; i.type = IT_SWITCH; i.label = label; i.icon = ic; i.badge = badge; i.get = get; i.set = set; return i; }
Item iSlider(const char* label, int16_t lo, int16_t hi, GetFn get, SetFn set, const char* unit){ Item i; i.type = IT_SLIDER; i.label = label; i.lo = lo; i.hi = hi; i.get = get; i.set = set; i.unit = unit; return i; }
Item iSliderPlay(const char* label, int16_t lo, int16_t hi, GetFn get, SetFn set, const char* unit, ActFn play){ Item i = iSlider(label, lo, hi, get, set, unit); i.act = play; return i; }
/*  кнопка ▶ повзунка: праворуч у рядку підпису; дотик ловимо ширше за саму кнопку  */
static const int16_t PLAY_W = 34, PLAY_H = 24, PLAY_ZONE = 56, PLAY_LINE = 34;
static Rect playRect(const Item& it){ return Rect(MX + CWID - 12 - PLAY_W, it.y + 6, PLAY_W, PLAY_H); }
static bool onPlay(const Item& it, int16_t x, int16_t y){ return it.act && y < it.y + PLAY_LINE && x >= MX + CWID - PLAY_ZONE; }
Item iSeg(const char* label, const char* const* opts, uint8_t n, GetFn get, SetFn set){ Item i; i.type = IT_SEG; i.label = label; i.opts = opts; i.nopts = n; i.get = get; i.set = set; return i; }
Item iButton(const char* label, uint8_t ic, ActFn act, uint16_t color){ Item i; i.type = IT_BUTTON; i.label = label; i.icon = ic; i.act = act; i.color = color; return i; }
Item iInfo(const char* label, TextFn value){ Item i; i.type = IT_INFO; i.label = label; i.text = value; return i; }
Item iNote(TextFn text, int16_t h){ Item i; i.type = IT_NOTE; i.text = text; i.h = h; return i; }
Item iGap(int16_t h){ Item i; i.type = IT_GAP; i.h = h; return i; }
Item iCustom(int16_t h, void (*draw)(Gfx&, int16_t, int16_t, int16_t, int16_t)){ Item i; i.type = IT_CUSTOM; i.h = h; i.cdraw = draw; return i; }

static bool isCard(uint8_t t){ return t == IT_NAV || t == IT_SWITCH || t == IT_SLIDER || t == IT_SEG || t == IT_BUTTON || t == IT_INFO; }
/*  власний рядок усередині картки (color == 1): тло картки малює список  */
static bool isCardItem(const Item& it){ return isCard(it.type) || (it.type == IT_CUSTOM && it.color == 1); }

void ListPage::enter(){
  for(uint8_t i = 0; i < _n; i++){ _it[i].ai = false; _it[i].sig = 0; }
  _layout();
}

void ListPage::_layout(){
  int16_t y = 4;
  for(uint8_t i = 0; i < _n; i++){
    Item& it = _it[i];
    it.vis = !it.show || it.show();
    if(!it.vis){ it.hh = 0; continue; }
    switch(it.type){
      case IT_SECTION: it.hh = (y <= 4) ? 22 : 30; break;
      case IT_GAP:     it.hh = it.h ? it.h : 8; break;
      case IT_NOTE:    it.hh = it.h ? it.h : 22; break;
      case IT_SLIDER:  it.hh = 58; break;
      case IT_SEG:     it.hh = (it.label && it.label[0]) ? 66 : 46; break;
      case IT_CUSTOM:  it.hh = it.h; break;
      default:         it.hh = 44; break;
    }
    it.y = y; y += it.hh;
  }
  /*  картка — підряд рядки-картки; перший і останній мають заокруглені кути  */
  int prev = -1;
  for(uint8_t i = 0; i < _n; i++){
    Item& it = _it[i];
    if(!it.vis) continue;
    bool card = isCardItem(it);
    it.first = card && (prev < 0 || !isCardItem(_it[prev]));
    it.last = card;
    if(card && prev >= 0 && isCardItem(_it[prev])) _it[prev].last = false;
    prev = i;
  }
  _h = y + 12;
  if(_h < CH) _h = CH;
}

uint32_t ListPage::_sigOf(Item& it){
  uint32_t h = 2166136261UL;
  auto mix = [&](uint32_t v){ h = (h ^ v) * 16777619UL; };
  if(it.enabled) mix(it.enabled() ? 1 : 2);
  if(it.get) mix((uint32_t)it.get());
  if(it.text){ const char* s = it.text(); if(s) for(; *s; s++) mix((uint8_t)*s); }
  return h;
}

void ListPage::tick(uint32_t now){
  /*  раз на 150 мс: чи не змінились видимість і значення  */
  if(now - _sigT >= 150){
    _sigT = now;
    bool relay = false;
    for(uint8_t i = 0; i < _n; i++) if(_it[i].show && _it[i].show() != _it[i].vis) relay = true;
    if(relay){ _layout(); M.inval(Rect(0, 0, SW, _h > 1000 ? 1000 : _h + 200)); }
    for(uint8_t i = 0; i < _n; i++){
      Item& it = _it[i];
      if(!it.vis || it.type == IT_SECTION || it.type == IT_GAP) continue;
      uint32_t s = _sigOf(it);
      if(s != it.sig){ if(it.sig) M.inval(Rect(0, it.y, SW, it.hh)); it.sig = s; }
    }
  }
  /*  плавні перемикачі, плашки вибору, повзунки  */
  static uint32_t lastT = 0;
  float k = (now - lastT) / 16.0f * 0.32f; if(k > 1) k = 1; if(k <= 0) k = 0.32f;
  lastT = now;
  for(uint8_t i = 0; i < _n; i++){
    Item& it = _it[i];
    if(!it.vis || !it.get) continue;
    if(it.type != IT_SWITCH && it.type != IT_SEG && it.type != IT_SLIDER) continue;
    float target = it.type == IT_SWITCH ? (it.get() ? 1.0f : 0.0f) : (float)it.get();
    if(it.type == IT_SLIDER && _dragId == i && now < _dragHold) target = _dragV;
    if(!it.ai){ it.anim = target; it.ai = true; continue; }
    float d = target - it.anim;
    if(fabsf(d) < 0.001f) continue;
    float lim = it.type == IT_SLIDER ? 0.5f : 0.02f;
    it.anim = fabsf(d) < lim ? target : it.anim + d * k;
    M.inval(Rect(0, it.y, SW, it.hh));
  }
}

void ListPage::draw(Gfx& g){
  for(uint8_t i = 0; i < _n; i++){
    Item& it = _it[i];
    if(!it.vis || !it.hh) continue;
    if(!g.visible(0, it.y, SW, it.hh)) continue;
    _drawItem(g, it);
  }
}

void ListPage::_drawItem(Gfx& g, Item& it){
  const bool en = !it.enabled || it.enabled();
  const int16_t x = MX, w = CWID, y = it.y, h = it.hh;
  uint16_t tc = en ? C_TXT : C_TXT3;
  switch(it.type){
    case IT_SECTION:
      if(it.label) g.text(x + 12, y + h - 9, it.label, F_SMB, C_TXT2);
      return;
    case IT_GAP: return;
    case IT_NOTE: {
      if(!it.text) return;
      /*  Переклад беремо для всього напису, а вже потім ріжемо на рядки:
          сам рядок із «\n» до Gfx::text не доходить (m2lang).  */
      const char* s = tr(it.text());
      if(!s) return;
      char line[96]; int16_t by = y + 15;
      while(*s){
        const char* e = strchr(s, '\n');
        size_t n = e ? (size_t)(e - s) : strlen(s);
        if(n >= sizeof(line)) n = sizeof(line) - 1;
        memcpy(line, s, n); line[n] = 0;
        g.text(x + 12, by, line, F_SM, C_TXT2, AL_L, w - 24);
        by += 14;
        if(!e) break;
        s = e + 1;
      }
      return;
    }
    case IT_CUSTOM:
      if(it.color == 1) drawCard(g, x, y, w, h, it.first, it.last);
      if(it.cdraw) it.cdraw(g, x, y, w, h);
      return;
    default: break;
  }
  drawCard(g, x, y, w, h, it.first, it.last);
  int16_t lx = x + 14;
  if(!it.first) g.fill(x + (it.icon ? 50 : 14), y, w - (it.icon ? 50 : 14), 1, C_LINE);
  if(it.icon && it.type != IT_BUTTON){
    drawBadge(g, x + 12, y + (h - 28) / 2, it.icon, en ? it.badge : C_TXT3);
    lx = x + 50;
  }
  switch(it.type){
    case IT_NAV: {
      int16_t vw = 0;
      icon(g, IC_CHEV, x + w - 16, y + h / 2, C_TXT2, C_SURF);
      if(it.text){
        const char* v = it.text();
        if(v && *v) vw = g.text(x + w - 28, y + h / 2 + 4, v, F_SM, C_TXT2, AL_R, 120);
      }
      g.text(lx, y + h / 2 + 4, it.label, F_ROW, tc, AL_L, x + w - 36 - vw - lx);
      break;
    }
    case IT_SWITCH:
      g.text(lx, y + h / 2 + 4, it.label, F_ROW, tc, AL_L, x + w - 64 - lx);
      drawSwitch(g, x + w - 52, y + (h - 24) / 2, !it.ai ? (it.get && it.get() ? 1 : 0) : it.anim, en);
      break;
    case IT_INFO: {
      const char* v = it.text ? it.text() : "";
      int16_t vw = g.text(x + w - 14, y + h / 2 + 4, v ? v : "", F_SM, C_TXT2, AL_R, 170);
      g.text(lx, y + h / 2 + 4, it.label, F_ROW, tc, AL_L, x + w - 22 - vw - lx);
      break;
    }
    case IT_BUTTON: {
      uint16_t c = it.color ? it.color : C_ACC;
      if(!en) c = C_TXT3;
      const char* l = (it.text && it.text()) ? it.text() : it.label;
      int16_t tw = Gfx::textW(l, F_ROWB);
      int16_t total = tw + (it.icon ? 26 : 0);
      int16_t sx = x + (w - total) / 2;
      if(it.icon){ icon(g, it.icon, sx + 10, y + h / 2, c, C_SURF); sx += 26; }
      g.text(sx, y + h / 2 + 4, l, F_ROWB, c, AL_L, w - 20);
      break;
    }
    case IT_SLIDER: {
      float v = !it.ai ? (float)(it.get ? it.get() : it.lo) : it.anim;
      char b[20];
      int32_t iv = (_dragId >= 0 && &_it[_dragId] == &it && millis() < _dragHold) ? (int32_t)_dragV : (it.get ? it.get() : 0);
      snprintf(b, sizeof(b), "%d%s", (int)iv, it.unit ? it.unit : "");
      int16_t vx = x + w - 14;
      if(it.act){
        Rect pr = playRect(it);
        g.box(pr.x, pr.y, pr.w, pr.h, pr.h / 2, en ? C_SURF2 : C_SURF);
        icon(g, IC_PLAY, pr.x + pr.w / 2 + 1, pr.y + pr.h / 2, en ? C_ACC : C_TXT2, C_SURF2);
        vx = pr.x - 8;
      }
      int16_t vw = g.text(vx, y + 22, b, F_ROWB, tc, AL_R);
      g.text(x + 14, y + 22, it.label, F_ROW, tc, AL_L, vx - vw - x - 26);
      float frac = (v - it.lo) / (float)(it.hi - it.lo);
      float zero = (it.lo < 0 && it.hi > 0) ? (0 - it.lo) / (float)(it.hi - it.lo) : -1;
      drawSlider(g, x + 12, y + 40, w - 24, frac, en, zero);
      break;
    }
    case IT_SEG: {
      bool hasL = it.label && it.label[0];
      if(hasL) g.text(x + 14, y + 21, it.label, F_ROW, tc, AL_L, w - 28);
      float pos = !it.ai ? (float)(it.get ? it.get() : -1) : it.anim;
      drawSeg(g, x + 8, y + (hasL ? 30 : 8), w - 16, 30, it.opts, it.nopts, pos, en);
      break;
    }
    default: break;
  }
}

int16_t ListPage::hit(int16_t x, int16_t y, Rect& r, uint8_t& radius){
  (void)x;
  for(uint8_t i = 0; i < _n; i++){
    Item& it = _it[i];
    if(!it.vis || !isCard(it.type) || it.type == IT_INFO) continue;
    if(y < it.y || y >= it.y + it.hh) continue;
    if(it.enabled && !it.enabled()) return -1;
    r = Rect(MX, it.y, CWID, it.hh);
    radius = (it.first || it.last) ? R_CARD : 0;
    /*  Неточний дотик теж спрацьовує: увесь рядок — і смуга вибору (варіант під
        пальцем по горизонталі), і повзунок.  */
    if(it.type == IT_SEG){
      int16_t sy = it.y + ((it.label && it.label[0]) ? 30 : 8);
      r = Rect(MX + 8, sy, CWID - 16, 30); radius = 9;
    }
    _onPlay = it.type == IT_SLIDER && onPlay(it, x, y);
    if(_onPlay){ r = playRect(it); radius = PLAY_H / 2; }
    return i;
  }
  return -1;
}

uint8_t ListPage::grab(int16_t id){
  if(id < 0 || id >= _n) return 0;
  return _it[id].type == IT_SLIDER && !_onPlay ? 1 : 0;   /* з кнопки ▶ повзунок не тягнемо */
}

int32_t ListPage::_sliderAt(const Item& it, int16_t x) const {
  const float x0 = MX + 12 + 9, w = CWID - 24 - 18;
  /*  краї липкі: біля кінця доріжки — одразу мінімум чи максимум  */
  float f = (x - x0 - 6) / (w - 12);
  if(f < 0) f = 0; if(f > 1) f = 1;
  int32_t v = it.lo + lroundf(f * (it.hi - it.lo));
  /*  двобічний: середина притягує  */
  if(it.lo < 0 && it.hi > 0){
    const float zx = x0 + (0 - it.lo) / (float)(it.hi - it.lo) * w;
    if(fabsf(x - zx) <= 6) v = 0;
  }
  return v;
}

void ListPage::drag(int16_t id, int16_t x, int16_t y, bool end){
  (void)y;
  if(id < 0 || id >= _n || _it[id].type != IT_SLIDER) return;
  int32_t v = _sliderAt(_it[id], x);
  _dragId = id; _dragV = (float)v; _dragHold = millis() + (end ? 600 : 100000);
  M.inval(Rect(0, _it[id].y, SW, _it[id].hh));
  M.postValue(id, v, end);
}

void ListPage::tap(int16_t id, int16_t x, int16_t y){
  (void)y;
  if(id < 0 || id >= _n) return;
  Item& it = _it[id];
  if(it.enabled && !it.enabled()) return;
  switch(it.type){
    case IT_NAV: case IT_BUTTON: if(it.act) it.act(); break;
    case IT_SWITCH: if(it.get && it.set) it.set(it.get() ? 0 : 1); break;
    case IT_SEG: {
      if(!it.set || !it.nopts) break;
      const int16_t x0 = MX + 8, w = CWID - 16;
      int i = (x - x0) * it.nopts / w;
      if(i < 0) i = 0; if(i >= it.nopts) i = it.nopts - 1;
      it.set(i);
      break;
    }
    case IT_SLIDER:
      if(onPlay(it, x, y)){ it.act(); break; }
      if(it.set) it.set(_sliderAt(it, x));
      break;
    default: break;
  }
}

void ListPage::value(int16_t id, int32_t v){
  if(id < 0 || id >= _n) return;
  if(_it[id].type == IT_SLIDER && _it[id].set) _it[id].set(v);
}

/*  Екран маленький, палець великий: не влучив — шукаємо найближчий елемент
    довкола, кільцями до 18 пікселів. Діє на всіх сторінках, без їхньої участі.  */
static int16_t hitNear(Page* p, int16_t x, int16_t y, Rect& r, uint8_t& rad){
  static const int8_t OFF[][2] = {
    { 0, 6 }, { 0, -6 }, { -6, 0 }, { 6, 0 }, { -6, 6 }, { 6, 6 }, { -6, -6 }, { 6, -6 },
    { 0, 12 }, { 0, -12 }, { -12, 0 }, { 12, 0 }, { -9, 9 }, { 9, 9 }, { -9, -9 }, { 9, -9 },
    { 0, 18 }, { 0, -18 }, { -18, 0 }, { 18, 0 }, { -13, 13 }, { 13, 13 }, { -13, -13 }, { 13, -13 } };
  int16_t id = p->hit(x, y, r, rad);
  if(id >= 0) return id;
  for(uint8_t i = 0; i < sizeof(OFF) / sizeof(OFF[0]); i++){
    id = p->hit(x + OFF[i][0], y + OFF[i][1], r, rad);
    if(id >= 0) return id;
  }
  return -1;
}

/*  =================== меню: черги =================== */
enum : uint8_t { C_OPEN = 1, C_PUSH, C_POP, C_POPTO, C_REPLACE, C_CLOSE };
enum : uint8_t { T_PRESS = 1, T_DRAG, T_RELEASE };
enum : uint8_t { A_TAP = 1, A_HOLD, A_BACK, A_VALUE };

void Menu::_cmdPush(uint8_t op, Page* p){
  portENTER_CRITICAL(&_mux);
  uint8_t n = (_cmdH + 1) % QN;
  if(n != _cmdT){ _cmd[_cmdH].op = op; _cmd[_cmdH].p = p; _cmdH = n; }
  portEXIT_CRITICAL(&_mux);
}

void Menu::_post(uint8_t kind, Page* p, int16_t id, int16_t x, int16_t y, int32_t v){
  portENTER_CRITICAL(&_mux);
  uint8_t n = (_aqH + 1) % 16;
  if(n != _aqT){ Act& a = _aq[_aqH]; a.kind = kind; a.p = p; a.id = id; a.x = x; a.y = y; a.v = v; _aqH = n; }
  portEXIT_CRITICAL(&_mux);
}

void Menu::postValue(int16_t id, int32_t v, bool final){
  uint32_t now = millis();
  if(!final && now - _valT < 80) return;
  _valT = now;
  _post(A_VALUE, top(), id, 0, 0, v);
}

/*  Логічний стек — у головному циклі: з ним працюють enter/leave. Задача
    дисплея отримує ті самі зміни чергою.  */
static Page* s_lst[10];
static uint8_t s_ld = 0;

Page* Menu::ltop() const { return s_ld ? s_lst[s_ld - 1] : nullptr; }

void Menu::open(Page* root){
  if(_open || _openReq || !root) return;
  while(s_ld) s_lst[--s_ld]->leave();
  root->scroll = 0;
  root->enter();
  s_lst[s_ld++] = root;
  _lastTouch = millis();
  _openReq = true;
  _cmdPush(C_OPEN, root);
}

void Menu::push(Page* p){
  if(!p || s_ld >= 10) return;
  p->scroll = 0;
  p->enter();
  s_lst[s_ld++] = p;
  _cmdPush(C_PUSH, p);
}

void Menu::pop(){
  if(s_ld <= 1){ close(); return; }
  s_lst[--s_ld]->leave();
  _cmdPush(C_POP, nullptr);
}

void Menu::popTo(Page* p){
  while(s_ld > 1 && s_lst[s_ld - 1] != p){ s_lst[--s_ld]->leave(); _cmdPush(C_POP, nullptr); }
}

void Menu::replace(Page* p){
  if(!p) return;
  if(s_ld) s_lst[s_ld - 1]->leave();
  else s_ld = 1;
  p->scroll = 0;
  p->enter();
  s_lst[s_ld - 1] = p;
  _cmdPush(C_REPLACE, p);
}

void Menu::close(){
  if(!s_ld && !_open) return;
  _closeAt = millis() + 170;                     /* хвилю від дотику ще видно */
  _cmdPush(C_CLOSE, nullptr);
}

void Menu::closeNow(){
  if(!s_ld && !_open) return;
  _closeAt = millis();
  _cmdPush(C_CLOSE, nullptr);
}

void Menu::onPress(uint16_t x, uint16_t y){
  portENTER_CRITICAL(&_mux);
  uint8_t n = (_tqH + 1) % 24;
  if(n != _tqT){ _tq[_tqH] = { T_PRESS, (int16_t)x, (int16_t)y, millis() }; _tqH = n; }
  portEXIT_CRITICAL(&_mux);
}
void Menu::onDrag(uint16_t x, uint16_t y){
  portENTER_CRITICAL(&_mux);
  /*  кілька рухів підряд — достатньо останнього  */
  uint8_t prev = (_tqH + 23) % 24;
  if(_tqH != _tqT && _tq[prev].kind == T_DRAG){ _tq[prev].x = x; _tq[prev].y = y; _tq[prev].t = millis(); }
  else{
    uint8_t n = (_tqH + 1) % 24;
    if(n != _tqT){ _tq[_tqH] = { T_DRAG, (int16_t)x, (int16_t)y, millis() }; _tqH = n; }
  }
  portEXIT_CRITICAL(&_mux);
}
void Menu::onRelease(uint16_t x, uint16_t y){
  portENTER_CRITICAL(&_mux);
  uint8_t n = (_tqH + 1) % 24;
  if(n != _tqT){ _tq[_tqH] = { T_RELEASE, (int16_t)x, (int16_t)y, millis() }; _tqH = n; }
  portEXIT_CRITICAL(&_mux);
}

/*  =================== головний цикл =================== */
void Menu::loop(){
  /*  меню закрилось (задача дисплея вже погасила й намалювала плеєр) — прибираємо сторінки  */
  if(s_ld && !_open && !_openReq){
    while(s_ld) s_lst[--s_ld]->leave();
    portENTER_CRITICAL(&_mux);
    _aqT = _aqH;
    portEXIT_CRITICAL(&_mux);
    return;
  }
  if(!s_ld && !_open) return;
  uint32_t now = millis();
  for(;;){
    Act a;
    portENTER_CRITICAL(&_mux);
    bool any = _aqT != _aqH;
    if(any){ a = _aq[_aqT]; _aqT = (_aqT + 1) % 16; }
    portEXIT_CRITICAL(&_mux);
    if(!any) break;
    if(!a.p) continue;
    bool live = false;
    for(uint8_t i = 0; i < s_ld; i++) if(s_lst[i] == a.p) live = true;
    if(!live) continue;                          /* сторінку вже закрили */
    switch(a.kind){
      case A_TAP:   a.p->tap(a.id, a.x, a.y); break;
      case A_HOLD:  if(!a.p->hold(a.id)) a.p->tap(a.id, a.x, a.y); break;
      case A_BACK:  if(a.p->canBack()) a.p->back(); break;
      case A_VALUE: a.p->value(a.id, a.v); break;
    }
  }
  if(s_ld) s_lst[s_ld - 1]->loop(now);
  /*  хвилину без дотиків — назад на плеєр  */
  if(s_ld && _open && !s_lst[s_ld - 1]->keepOpen() && now - _lastTouch > 60000UL){ _lastTouch = now; close(); }
}

/*  =================== задача дисплея =================== */
void Menu::_markRaw(int16_t x, int16_t y, int16_t w, int16_t h, bool loud){
  if(w <= 0 || h <= 0) return;
  int16_t x1 = x + w - 1, y1 = y + h - 1;
  if(x < 0) x = 0; if(y < 0) y = 0;
  if(x1 >= SW) x1 = SW - 1; if(y1 >= SH) y1 = SH - 1;
  if(x > x1 || y > y1) return;
  int tx0 = x / 16, tx1 = x1 / 16, ty0 = y / 16, ty1 = y1 / 16;
  uint32_t bits = (((1UL << (tx1 - tx0 + 1)) - 1) << tx0);
  portENTER_CRITICAL(&_mux);
  for(int ty = ty0; ty <= ty1; ty++) _dirty[ty] |= bits;
  if(loud) _loud = true;
  portEXIT_CRITICAL(&_mux);
}
void Menu::invalScreen(int16_t x, int16_t y, int16_t w, int16_t h){ _markRaw(x, y, w, h); }
void Menu::invalAll(){ _markRaw(0, 0, SW, SH); }
void Menu::_inval(const Rect& r, bool loud){
  Page* p = top();
  if(!p) return;
  if(_tDir){ invalAll(); return; }
  int16_t y0 = r.y + HDR - p->scroll, y1 = y0 + r.h;
  if(y0 < HDR) y0 = HDR;
  if(y1 > SH) y1 = SH;
  if(y1 > y0) _markRaw(r.x, y0, r.w, y1 - y0, loud);
}
void Menu::inval(const Rect& r){ _inval(r, true); }
void Menu::invalQuiet(const Rect& r){ _inval(r, false); }

void Menu::toast(const char* msg){
  strlcpy(_toast, msg ? msg : "", sizeof(_toast));
  _toastT = millis(); _toastOn = true;
  _markRaw(0, SH - 44, SW, 44);
}

int16_t Menu::_maxScroll(Page* p){
  int16_t m = p->height() - CH;
  return m > 0 ? m : 0;
}

void Menu::_startSnap(Page* p, uint32_t now){
  const int16_t st = p ? p->snapStep() : 0;
  if(st <= 0) return;
  const int16_t mx = _maxScroll(p);
  float cur = _scrollF;
  if(cur < 0) cur = 0;
  if(cur > mx) cur = mx;
  /*  куди приїхав би накат ще за мить — до найближчого рядка там; швидкість
      наката переходить у пружину, тож список перелітає й повертається  */
  const float ahead = cur + _vel * 0.12f;
  int32_t to = (int32_t)lroundf(ahead / st) * st;
  if(to < 0) to = 0;
  if(to > mx) to = mx;
  if(fabsf(to - _scrollF) < 0.5f && fabsf(_vel) < 20){ p->scroll = (int16_t)to; return; }
  _spring = true; _spX = _scrollF; _spV = _vel; _spTo = (float)to; _spLast = now;
}

void Menu::_startTransition(Page* from, int8_t dir){
  _from = from; _tDir = dir; _tT0 = millis(); _tPos = 0;
  _ripOn = false; _tm = TM_DEAD;
  _slideK = -1;                                   /* аркуші — першим кадром переходу (задача дисплея) */
  invalAll();
}

/*  Перехід між сторінками — як у ПОТУЖНОМУ РАДІО (його m2ui.cpp: _drawScene і T_TRANS). Власник 14.11: «присутствует
    притормаживание меню в эффекте сдвига (в проекте радио и передатчике для глухих все работает без тормозов - бери за
    эталон и используй от туда код)».
    Що було (07–14.11): зсув «кроком на кадр» — 11 кроків 73, 62, 50 … 7, 4, 1 точка, як у передавачі hearing-link. Там
    екран RGB сам оновлюється 60 разів на секунду (16,7 мс на крок, перехід 0,18 с); тут кадр — це 153 600 байтів шиною
    SPI 40 МГц, ~31 мс, і ті самі 11 кроків тягнулись ~0,35 с, а останні чотири кадри (~0,12 с) зсували сторінку на 23
    точки: кінець повз — це й було «притормаживание». Повільний кадр (радіо, Bluetooth) ще й зупиняв рух.
    Тепер — як у радіо (той самий екран і та сама шина 40 МГц): положення рахується від ЧАСУ, 240 мс, крива easeOut радіо;
    нова сторінка насувається поверх старої, стара відходить на 30 % ширини й темнішає до 120/255 (fillA радіо).
    Від передавача лишились аркуші: обидві сторінки малюються ОДИН раз у PSRAM, кадр лише складається з них — кадри
    рівні й часті. Годинник переходу стартує, коли аркуші готові (мінус один кадр), — перший кадр без стрибка й одразу
    з рухом. Після кожного переходу — рядок у журнал: скільки малювались аркуші, кадри (мс), разом.  */
/*  16.11 (Т153, власник: «стиль отображения и еффекты в меню настроек и радио сильно отличаются от общего вида и еффектов.
    Если все работает с ееффектом сдвига, то и в настройках и в радио те же ефекты должны быть, кнопка возврата должна
    указывать на напрвление еффекта сдвига, куда будет сдвигаться картинка при выходе»; на вибір — «Вверх-вниз»): зсув —
    як у сторінок панелі (pui, TR_UP/TR_DOWN): обидві картинки їдуть цілком, без затемнення й «відходу на 30 %», 240 мс,
    та сама крива. Уперед (нова сторінка, відкриття меню) — нова виїжджає знизу, стара йде вгору; назад (кнопка «∨»,
    закриття) — поточна з'їжджає вниз, попередня (чи сторінки панелі) приходить згори. Відкриття й закриття меню — теж
    зсувом (було затемнення): стара/нова — копія екрана сторінок панелі.  */
static const uint32_t TR_FRAME_MS = 31;           /* кадр на шині 40 МГц: на стільки годинник переходу «вже йде» */
static uint16_t* s_sheetA = nullptr;              /* стара сторінка */
static uint16_t* s_sheetB = nullptr;              /* нова */
static uint32_t s_trTap = 0;                      /* замір: коли почався перехід (дотик оброблено), мс */
static int64_t s_trPrev = 0;                      /* попередній кадр, мкс */
static uint32_t s_trSheetMs = 0;
static uint16_t s_trF[24];
static uint8_t s_trN = 0;
static uint32_t s_trCompUs = 0, s_trSendUs = 0, s_trWaitUs = 0, s_trFrames = 0;   /* замір кадру: складання, шина (чекання), кінець */
static uint32_t s_trCpuUs = 0;                    /* з них саме складання смуг (копіювання, затемнення, байти) */

bool Menu::_slideFrame(){
  if(!s_sheetA) s_sheetA = (uint16_t*)heap_caps_malloc((size_t)SW * SH * 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if(!s_sheetB) s_sheetB = (uint16_t*)heap_caps_malloc((size_t)SW * SH * 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  uint16_t* half[2] = { bridgeStrip(0), bridgeStrip(1) };
  int32_t cap = bridgeStripPx();
  if(!s_sheetA || !s_sheetB || !half[0] || !half[1] || cap < SW * 16) return false;
  const int16_t rows = (int16_t)(cap / SW);
  const int64_t f0 = esp_timer_get_time();
  if(_slideK < 0){
    /*  аркуші: кожна сторінка — смугами у внутрішній пам'яті (швидко), у PSRAM — лише готові рядки  */
    s_trTap = _tT0;
    for(int pg = 0; pg < 2; pg++){
      uint16_t* sheet = pg == 0 ? s_sheetA : s_sheetB;
      if((pg == 0 && _trOpen) || (pg == 1 && _trClose)){   /* сторінки панелі: що зараз на екрані / що буде після закриття */
        if(pg == 1) bridgeRenderPui();
        const uint16_t* scr = bridgeScreen();
        if(scr) memcpy(sheet, scr, (size_t)SW * SH * 2);
        else memset(sheet, 0, (size_t)SW * SH * 2);
        continue;
      }
      Page* pp = pg == 0 ? _from : top();
      for(int16_t y = 0; y < SH; y += rows){
        const int16_t h = SH - y < rows ? SH - y : rows;
        Gfx g; g.target(half[0], 0, y, SW, h);
        _drawPage(g, pp, 0, false);
        memcpy(sheet + (int32_t)y * SW, half[0], (size_t)SW * h * 2);
      }
    }
    _slideK = 0;
    s_trSheetMs = (uint32_t)((esp_timer_get_time() - f0) / 1000);
    s_trN = 0;
    s_trCompUs = s_trSendUs = s_trWaitUs = s_trFrames = s_trCpuUs = 0;
    s_trPrev = esp_timer_get_time();
    _tT0 = millis() - TR_FRAME_MS;               /* годинник переходу — від готових аркушів */
  }else{
    const int64_t now = esp_timer_get_time();
    if(s_trN < sizeof(s_trF) / sizeof(s_trF[0])) s_trF[s_trN++] = (uint16_t)((now - s_trPrev) / 1000);
    s_trPrev = now;
  }
  float t = (millis() - _tT0) / (float)T_TRANS;
  if(t > 1) t = 1;
  if(t < 0) t = 0;
  _tPos = t;
  const float e = easeOut(t);
  _frameT = millis();
  /*  зсув по вертикалі, як pui (TR_UP / TR_DOWN): off — на скільки рядків з'їхало  */
  int16_t off = (int16_t)lroundf(e * SH);
  if(off < 0) off = 0;
  if(off > SH) off = SH;
  uint8_t hi = 0;
  /*  кадр — одним записом у пам'ять екрана (як spidma радіо): вікно на весь екран, далі смуги без команд; перед записом
      у буфер — дочекатися, поки його смуга (дві тому) пішла шиною  */
  { const int64_t s0 = esp_timer_get_time(); bridgeStreamBegin(0, 0, SW, SH); s_trSendUs += (uint32_t)(esp_timer_get_time() - s0); }
  for(int16_t y = 0; y < SH; y += rows){
    const int16_t h = SH - y < rows ? SH - y : rows;
    uint16_t* buf = half[hi];
    { const int64_t s0 = esp_timer_get_time(); bridgeStreamFree(1); s_trSendUs += (uint32_t)(esp_timer_get_time() - s0); }
    const int64_t c0 = esp_timer_get_time();
    for(int16_t r = 0; r < h; r++){
      uint16_t* d = buf + (int32_t)r * SW;
      const int16_t yy = y + r;
      const uint16_t* src;
      if(_tDir > 0)                                /* уперед: стара йде вгору, нова виїжджає знизу */
        src = yy + off < SH ? s_sheetA + (int32_t)(yy + off) * SW : s_sheetB + (int32_t)(yy + off - SH) * SW;
      else                                         /* назад: поточна з'їжджає вниз, попередня приходить згори */
        src = yy < off ? s_sheetB + (int32_t)(SH - off + yy) * SW : s_sheetA + (int32_t)(yy - off) * SW;
      memcpy(d, src, (size_t)SW * 2);
    }
    sSwap16(buf, (uint32_t)SW * h);
    const int64_t s0 = esp_timer_get_time();
    s_trCpuUs += (uint32_t)(s0 - c0);
    bridgeStreamPut(buf, (uint32_t)SW * h * 2);
    s_trSendUs += (uint32_t)(esp_timer_get_time() - s0);
    hi ^= 1;
  }
  { const int64_t w0 = esp_timer_get_time(); bridgeStreamEnd(); s_trWaitUs += (uint32_t)(esp_timer_get_time() - w0); }
  s_trFrames++;
  s_trCompUs += (uint32_t)(esp_timer_get_time() - f0);
  pfFrames++; g_m2Frames++; _drewT = millis();
  if(t >= 1){
    char fl[24 * 5 + 4];
    int o = 0;
    for(uint8_t i = 0; i < s_trN && o < (int)sizeof(fl) - 6; i++) o += snprintf(fl + o, sizeof(fl) - o, i ? " %u" : "%u", (unsigned)s_trF[i]);
    fl[o] = 0;
    const uint32_t nf = s_trFrames ? s_trFrames : 1;
    ESP_LOGI("m2", "TR %s sheets=%u frames=[%s] total=%u | per-frame ms: all=%.1f cpu=%.1f send=%.1f wait=%.1f rows=%d",
             _tDir > 0 ? "fwd" : "back", (unsigned)s_trSheetMs, o ? fl : "-", (unsigned)(millis() - s_trTap),
             (s_trCompUs - s_trSheetMs * 1000) / 1000.0f / nf, s_trCpuUs / 1000.0f / nf, s_trSendUs / 1000.0f / nf,
             s_trWaitUs / 1000.0f / nf, (int)rows);
    _tDir = 0; _from = nullptr; _tm = TM_NONE; _slideK = -1; _tPos = 1;
    _trOpen = false;
    if(_trClose){ _trClose = false; _finishCloseSlide(); }
  }
  return true;
}

/*  меню з'їхало вниз: на екрані вже сторінки панелі (їхній кадр — у копії екрана, відбитки пораховані)  */
void Menu::_finishCloseSlide(){
  _open = false; _openReq = false;
  _depth = 0; _tDir = 0; _from = nullptr; _ripOn = false; _toastOn = false; _fling = false; _fade = 0;
  portENTER_CRITICAL(&_mux);
  _tqT = _tqH;
  portEXIT_CRITICAL(&_mux);
  bridgeClosed();                       /* головний цикл закриє сторінки меню */
}

void Menu::_applyCmds(){
  for(;;){
    Cmd c;
    portENTER_CRITICAL(&_mux);
    bool any = _cmdT != _cmdH;
    if(any){ c = _cmd[_cmdT]; _cmdT = (_cmdT + 1) % QN; }
    portEXIT_CRITICAL(&_mux);
    if(!any) break;
    switch(c.op){
      case C_OPEN:
        _depth = 0; _stack[_depth++] = c.p;
        _open = true; _openReq = false;
        _tDir = 0; _from = nullptr; _tm = TM_NONE; _ripOn = false; _toastOn = false; _fling = false;
        _trOpen = true; _trClose = false;              /* 16.11: зсувом угору поверх сторінок панелі (було затемнення) */
        _startTransition(nullptr, 1);
        break;
      case C_PUSH:
        if(_depth < MAXD){ Page* f = top(); _stack[_depth++] = c.p; if(f) _startTransition(f, 1); }
        break;
      case C_POP:
        if(_depth > 1){ Page* f = _stack[--_depth]; _startTransition(f, -1); }
        break;
      case C_REPLACE:
        if(_depth){ Page* f = _stack[_depth - 1]; _stack[_depth - 1] = c.p; _startTransition(f, 1); }
        break;
      case C_CLOSE:
        if(_open && !_trClose){ _trClose = true; _trOpen = false; _startTransition(top(), -1); }   /* зсувом униз */
        break;
    }
  }
}

void Menu::_fadeRun(){
  uint32_t now = millis();
  if(_fade == 3 && (int32_t)(now - _closeAt) < 0) return;      /* хвиля ще йде */
  if(now - _fadeTick < 12) return;
  _fadeTick = now;
  const int8_t STEPS = 8;
  uint16_t full = bridgeBright();
  if(_fade == 1 || _fade == 3){
    bridgeFade(full - full * (_fadeStep + 1) / STEPS);
    if(++_fadeStep >= STEPS){
      if(_fade == 1){
        /*  у темряві — вся сторінка одним проходом  */
        invalAll();
        _flush();
        _fade = 2; _fadeStep = 0;
      }else _finishClose();
    }
  }else if(_fade == 2){
    bridgeFade(full * (_fadeStep + 1) / STEPS);
    if(++_fadeStep >= STEPS){ _fade = 0; bridgeFade(0xFFFF); }
  }
}

void Menu::_finishClose(){
  _open = false; _openReq = false;
  _depth = 0; _tDir = 0; _from = nullptr; _ripOn = false; _toastOn = false; _fling = false;
  portENTER_CRITICAL(&_mux);
  _tqT = _tqH;
  portEXIT_CRITICAL(&_mux);
  bridgeClosed();                       /* плеєр — наново, ще в темряві; головний цикл закриє сторінки */
  _fade = 2; _fadeStep = 0;
}

void Menu::_processTouch(){
  Page* p = top();
  for(;;){
    Touch t;
    portENTER_CRITICAL(&_mux);
    bool any = _tqT != _tqH;
    if(any){ t = _tq[_tqT]; _tqT = (_tqT + 1) % 24; }
    portEXIT_CRITICAL(&_mux);
    if(!any || !p) break;
    _lastTouch = t.t;
    if(t.kind == T_PRESS){
      _px0 = _plx = t.x; _py0 = _ply = t.y; _pressT = t.t; _held = false; _pressId = -1;
      _lastMoveT = t.t; _vel = 0;
      if(_tDir){ _tm = TM_DEAD; continue; }
      /*  Дотик одразу після прокрутки там само, де палець відпустили, — не натискання:
          так сенсор інколи «повторює» кінець жесту (з радіо ES3C35P, 03.11; на панелі — 07.11, власник: «при скроллинге
          срабатывают касания»).  */
      const bool afterScroll = (uint32_t)(t.t - _scrollEndT) < 250 && abs(t.x - _scrollEndX) < 30 && abs(t.y - _scrollEndY) < 30;
      bool caught = _fling || _spring || afterScroll;
      _fling = false; _spring = false;
      /*  «назад» притягує дотик: трохи нижче шапки й правіше самої кнопки теж  */
      if(t.y < HDR + 8 && t.x < 64 && p->canBack()) t.y = 0;
      if(t.y < HDR){
        if(t.x < 64 && p->canBack()){
          _tm = TM_BACK;
          _ripHdr = true; _ripT0 = t.t; _ripOn = true; _ripUp = false; _ripPage = p;
        }else _tm = TM_DEAD;
        continue;
      }
      int16_t cy = t.y - HDR + p->scroll;
      Rect r; uint8_t rad = 0;
      /*  палець зупинив список, що ще їхав: далі його можна вести, але цей дотик нічого не натискає  */
      int16_t id = caught ? -1 : hitNear(p, t.x, cy, r, rad);
      _pressId = id;
      _tm = TM_UNDECIDED;
      if(id >= 0){
        /*  хвиля — з найближчої до пальця точки елемента  */
        int16_t rx = t.x < r.x ? r.x : (t.x >= r.x + r.w ? r.x + r.w - 1 : t.x);
        int16_t ry = cy < r.y ? r.y : (cy >= r.y + r.h ? r.y + r.h - 1 : cy);
        _rip = r; _ripR = rad; _ripX = rx; _ripY = ry; _ripT0 = t.t; _ripOn = true; _ripUp = false; _ripHdr = false; _ripPage = p;
        if(p->grab(id) == 2){ _tm = TM_GRAB; p->drag(id, t.x, cy, false); _ripOn = false; }
      }
      /*  дробова позиція, якщо вона ще та сама (накат, пружина) — без стрибка на піксель  */
      _scrollF = lroundf(_scrollF) == p->scroll ? _scrollF : (float)p->scroll;
      _scroll0 = p->scroll;
      _dTarget = _scrollF; _dVel = 0; _dT = 0;
    }else if(t.kind == T_DRAG){
      if(_tm == TM_UNDECIDED){
        int16_t dx = t.x - _px0, dy = t.y - _py0;
        /*  Під пальцем повзунок — прокрутка забирає жест лише тоді, коли рух
            угору-вниз явно переважає (вдвічі). Інакше на ялозі панелі поперечний
            рух ловився як прокрутка: повзунок не рухався, список їхав і
            пружинив назад.  */
        const uint8_t gr = _pressId >= 0 ? p->grab(_pressId) : 0;
        /*  Прокрутка не всякий раз ловилась (власник радіо 02.11.2026: «скролінг не завжди спрацьовує»): вимагали,
            щоб угору-вниз було не менше, ніж убік (45°), а щойно палець відходив на 14 точок — жест «мертвів»
            до кінця. Свайп великим пальцем іде дугою, і на перших точках бік часто більший. Тепер: до ~55° від
            вертикалі — прокрутка одразу; після 14 точок — і до ~63°; «мертвий» — лише явно поперечний рух.
            Над повзунком, як і було, угору-вниз має бути вдвічі більше. (Радіо ES3C35P, 03.11.)  */
        const int16_t ady = (int16_t)abs(dy), adx = (int16_t)abs(dx);
        const bool canScroll = p->scrollable() && _maxScroll(p) > 0;
        const bool far = adx > 14 || ady > 14;
        const bool vert = gr == 1 ? ady >= adx * 2 : (far ? ady * 2 >= adx : ady * 10 >= adx * 7);
        if(ady > 8 && vert && canScroll){
          _tm = TM_SCROLL; _py0 = t.y; _ripOn = false;
          _scrollF = lroundf(_scrollF) == p->scroll ? _scrollF : (float)p->scroll;
          _scroll0 = p->scroll;
          _dTarget = _scrollF; _dVel = 0; _dT = 0; _ply = t.y; _lastMoveT = t.t;
          if(_pressId >= 0) inval(_rip);
        }else if(abs(dx) > 5 && gr == 1){
          _tm = TM_GRAB; _ripUp = true; _ripUpT = t.t;
        }else if(far && (!canScroll || adx > ady * 2 || ady > 40)){
          _tm = TM_DEAD;
          /*  у журнал — щоб невдалі спроби прокрутки було видно числами, не питаючи людину  */
          if(canScroll) ESP_LOGI("m2", "жест не став прокруткою: убік %d, угору-вниз %d за %u мс", (int)dx, (int)dy, (unsigned)(t.t - _pressT));
          if(_ripOn){ if((uint32_t)(t.t - _ripT0) < 90) _ripOn = false; else { _ripUp = true; _ripUpT = t.t; } }
        }
      }
      if(_tm == TM_SCROLL){
        float target = _scroll0 - (t.y - _py0);
        const int16_t mx = _maxScroll(p);
        if(target < 0) target *= 0.35f;
        if(target > mx) target = mx + (target - mx) * 0.35f;
        uint32_t dt = t.t - _lastMoveT;
        if(dt > 0){
          float v = -(float)(t.y - _ply) * 1000.0f / dt;
          _vel = _vel * 0.5f + v * 0.5f;                     /* для накату після відпускання */
          /*  Для самого руху швидкість згладжуємо сильніше й за часом, а не
              за кількістю дотиків: інакше рідкі й часті відліки давали б
              різну плавність.  */
          const float k = (float)dt / (float)(dt + 70);      /* стала часу 70 мс */
          _dVel += (v - _dVel) * k;
          /*  Один різкий стрибок пальця міряється як шалена швидкість —
              обмежуємо, інакше він потім довго штовхає список.  */
          if(_dVel >  1800.0f) _dVel =  1800.0f;
          if(_dVel < -1800.0f) _dVel = -1800.0f;
        }
        _ply = t.y; _lastMoveT = t.t;
        _dTarget = target;                                   /* сам список посуне такт нижче */
      }else if(_tm == TM_GRAB){
        p->drag(_pressId, t.x, t.y - HDR + p->scroll, false);
      }
      _plx = t.x;
    }else if(t.kind == T_RELEASE){
      if(_tm == TM_SCROLL){
        _scrollEndT = t.t; _scrollEndX = t.x; _scrollEndY = t.y;
        /*  палець зупинився перед відпусканням (радіо: 90 мс були замало — швидкий змах то котився, то ставав)  */
        if(t.t - _lastMoveT > 150) _vel = 0;
        _fling = true;
        if(lroundf(_scrollF) != p->scroll) _scrollF = p->scroll;   /* дробову частину лишаємо — накат без стрибка */
      }else if(_tm == TM_GRAB){
        p->drag(_pressId, _plx, t.y - HDR + p->scroll, true);
        _vel = 0; _scrollF = p->scroll;
        _startSnap(p, t.t);
      }else if(_tm == TM_UNDECIDED){
        /*  жест, що так і не став прокруткою, але палець пішов далеко від дотику, — не натискання  */
        const bool moved = abs(t.x - _px0) > 14 || abs(t.y - _py0) > 14;
        if(_pressId >= 0 && !_held && !moved) _post(A_TAP, p, _pressId, _ripX, _ripY, 0);
        if(moved) ESP_LOGI("m2", "відпустили, не вирішивши: убік %d, угору-вниз %d за %u мс",
                           (int)(t.x - _px0), (int)(t.y - _py0), (unsigned)(t.t - _pressT));
      }else if(_tm == TM_BACK){
        _post(A_BACK, p, -1, 0, 0, 0);
      }
      if(_ripOn && !_ripUp){ _ripUp = true; _ripUpT = t.t; }
      _tm = TM_NONE;
    }
  }
}

void Menu::render(){
  if(!_open && !_openReq && _fade == 0) return;
  _applyCmds();
  if(_fade){
    _fadeRun();
    bool waiting = _fade == 3 && (int32_t)(millis() - _closeAt) < 0;   /* закриття чекає, поки видно хвилю */
    if(!waiting && (_fade == 1 || _fade == 3 || !_open)) return;
  }
  if(!_open) return;
  Page* p = top();
  if(!p) return;
  uint32_t now = millis();
  _processTouch();
  p = top();

  /*  перехід — аркушами, крок на кадр (див. _slideFrame); без PSRAM — як було, малюванням обох сторінок  */
  if(_tDir){
    if(_slideFrame()){
      portENTER_CRITICAL(&_mux);
      memset(_dirty, 0, sizeof(_dirty));          /* на екрані — цілий кадр переходу */
      portEXIT_CRITICAL(&_mux);
      return;
    }
    /*  аркушів немає (PSRAM) — без руху: одразу нова сторінка (чи закрити)  */
    _tDir = 0; _from = nullptr; _tm = TM_NONE; _tPos = 1; _trOpen = false;
    if(_trClose){ _trClose = false; _finishCloseSlide(); return; }
    invalAll();
  }
  /*  довгий дотик  */
  if(_tm == TM_UNDECIDED && !_held && _pressId >= 0 && now - _pressT > 550){
    _held = true;
    _post(A_HOLD, p, _pressId, _ripX, _ripY, 0);
  }
  /*  Ведення пальцем: список іде за згладженою швидкістю, а до пальця його
      підтягує слабка пружина. Забігати вперед пальця більш ніж на кілька
      пікселів не даємо — інакше на зупинці був би помітний відкат.  */
  if(_tm == TM_SCROLL){
    float dt = _dT ? (now - _dT) / 1000.0f : 0.016f;
    _dT = now;
    if(dt > 0.05f) dt = 0.05f;
    if(now - _lastMoveT > 60) _dVel = 0;             /* палець стоїть — і список стає */
    else _dVel *= powf(0.22f, dt);
    _scrollF += _dVel * dt + (_dTarget - _scrollF) * 9.0f * dt;
    /*  Відставати дозволяємо помітно — саме в цьому запасі й гаситься ривок,
        список надолужує його приблизно за 100 мс. А обганяти палець не даємо
        зовсім: інакше після кожного ривка список проскакував на кілька
        пікселів і майже півсекунди повз назад — це було видно як гойдання.  */
    const float LAG = 0.28f * (float)smooth, LEAD = 0.5f;
    if(_scrollF - _dTarget >  LEAD) _scrollF = _dTarget + LEAD;
    if(_scrollF - _dTarget < -LAG)  _scrollF = _dTarget - LAG;
    int16_t s = (int16_t)lroundf(_scrollF);
    if(s != p->scroll){ p->scroll = s; invalScreen(0, HDR - 1, SW, CH + 1); }
    if(_trOn && _trN < TR_N){ _trT[_trN] = (uint16_t)(now - _trT0); _trS[_trN] = s; _trG[_trN] = (int16_t)lroundf(_dTarget); _trN++; }
  }else _dT = 0;
  /*  Сторінка стала коротшою, коли її вже прогорнули (оновився список мереж, сховався рядок): позиція лишалась за
      кінцем — повертаємо тим самим накатом, що й після відпускання пальця (з радіо ES3C35P).  */
  if(!_fling && !_spring && _tm == TM_NONE && !_tDir && p->scrollable()){
    const int16_t mx = _maxScroll(p);
    if(p->scroll > mx || p->scroll < 0){ _scrollF = p->scroll; _vel = 0; _fling = true; }
  }
  /*  інерція прокрутки й пружина на краях  */
  if(_fling && _tm != TM_SCROLL){
    static uint32_t ft = 0;
    float dt = ft ? (now - ft) / 1000.0f : 0.016f; ft = now;
    if(dt > 0.05f) dt = 0.05f;
    const int16_t mx = _maxScroll(p);
    _scrollF += _vel * dt;
    _vel *= powf(0.06f, dt);                        /* тертя */
    if(_scrollF < 0){ _scrollF += (0 - _scrollF) * (dt * 14); _vel *= 0.7f; }
    if(_scrollF > mx){ _scrollF += (mx - _scrollF) * (dt * 14); _vel *= 0.7f; }
    int16_t s = (int16_t)lroundf(_scrollF);
    if(s != p->scroll){ p->scroll = s; invalScreen(0, HDR - 1, SW, CH + 1); }
    /*  сторінка з кроком віддає накат пружині ще на ходу  */
    const float stopV = p->snapStep() > 0 ? 380.0f : 15.0f;
    if(fabsf(_vel) < stopV && _scrollF >= -0.5f && _scrollF <= mx + 0.5f){
      _fling = false; ft = 0;
      if(p->scroll < 0) p->scroll = 0;
      if(p->scroll > mx) p->scroll = mx;
      _scrollF = p->snapStep() > 0 ? _scrollF : p->scroll;
      _startSnap(p, now);
      _vel = 0;
      invalScreen(0, HDR - 1, SW, CH + 1);
    }
  }
  /*  пружина до рядка (затухання 0,45, 16 рад/с): з місця — перелітає на кілька
      пікселів, з наката — помітно далі, і м'яко вертається  */
  if(_spring && _tm != TM_SCROLL){
    float dt = (now - _spLast) / 1000.0f; _spLast = now;
    if(dt > 0.06f) dt = 0.06f;
    const float w0 = 16.0f, zeta = 0.45f;
    for(float t = 0; t < dt; t += 0.004f){
      const float h = dt - t < 0.004f ? dt - t : 0.004f;
      const float a = -w0 * w0 * (_spX - _spTo) - 2 * zeta * w0 * _spV;
      _spV += a * h; _spX += _spV * h;
    }
    int16_t s = (int16_t)lroundf(_spX);
    if(fabsf(_spX - _spTo) < 0.5f && fabsf(_spV) < 12){ _spring = false; s = (int16_t)_spTo; }
    _scrollF = _spX;
    if(s != p->scroll){ p->scroll = s; invalScreen(0, HDR - 1, SW, CH + 1); }
  }
  /*  хвиля  */
  if(_ripOn){
    if(_ripUp && now - _ripUpT > 260) _ripOn = false;
    if(_ripPage != p) _ripOn = false;
    else if(_ripHdr) invalScreen(0, 0, 44, HDR - 1);
    else if((int32_t)(now - _ripStart()) >= 0) inval(_rip);    /* до початку хвилі малювати нічого */
  }
  /*  повідомлення  */
  if(_toastOn){
    uint32_t age = now - _toastT;
    if(age > 2600){ _toastOn = false; _markRaw(0, SH - 44, SW, 44); }
    else if(age < 220 || age > 2380) _markRaw(0, SH - 44, SW, 44);
  }
  /*  годинник у шапці  */
  { char b[8]; uint8_t mn = 255; if(bridgeClock(b, sizeof(b), mn) && mn != _hdrMin){ _hdrMin = mn; _markRaw(SW - 110, 0, 110, HDR - 1); } }
  { int64_t t0 = esp_timer_get_time(); p->tick(now); pfTickUs += (uint32_t)(esp_timer_get_time() - t0); }
  _flush();
}

void Menu::_flush(){
  uint32_t rows[15];
  portENTER_CRITICAL(&_mux);
  memcpy(rows, _dirty, sizeof(rows));
  memset(_dirty, 0, sizeof(_dirty));
  const bool loud = _loud;
  _loud = false;
  portEXIT_CRITICAL(&_mux);
  bool any = false;
  for(int r = 0; r < 15; r++) if(rows[r]){ any = true; break; }
  if(!any) return;
  /*  Спільний буфер ділимо навпіл: смуга по 16 рядків малюється в одну
      половину, поки попередня йде шиною з другої. Шина (40 МГц) — найдовша
      частина кадру, і малювання раніше чекало на неї без діла.  */
  /*  панель: дві смуги pui (внутрішня пам'ять, DMA) — у радіо це половини спільного буфера  */
  int32_t HALF = bridgeStripPx();
  if(HALF > STRIP_PX / 2) HALF = STRIP_PX / 2;
  uint16_t* half[2] = { bridgeStrip(0), bridgeStrip(1) };
  if(!half[0] || !half[1] || HALF < SW * 16) return;
  uint8_t hi = 0;
  Gfx g;
  const int64_t f0 = esp_timer_get_time();
  _frameT = millis();                        /* одна мить на весь кадр — хвиля й повідомлення не рвуться між смугами */
  for(int r = 0; r < 15; r++){
    while(rows[r]){
      uint32_t m = rows[r];
      int s = __builtin_ctz(m), e = s;
      while(e < 20 && ((m >> e) & 1)) e++;
      uint32_t run = (((1UL << (e - s)) - 1) << s);
      rows[r] &= ~run;
      int16_t x0 = s * 16, w = (e - s) * 16;
      if(x0 + w > SW) w = SW - x0;
      int16_t y0 = r * 16, h = 16;
      for(int rr = r + 1; rr < 15 && (rows[rr] & run) == run && (int32_t)w * (h + 16) <= HALF; rr++){ rows[rr] &= ~run; h += 16; }
      if(y0 + h > SH) h = SH - y0;
      uint16_t* buf = half[hi];
      g.target(buf, x0, y0, w, h);
      int64_t u0 = esp_timer_get_time();
      _drawScene(g);
      int64_t u1 = esp_timer_get_time();
      const uint32_t n = (uint32_t)w * h;
      sSwap16(buf, n);
      /*  адреса й передача: pui (esp_lcd) спершу дочікується попередньої смуги (тож друга половина вже вільна), потім
          ставить DMA і повертається одразу — наступна смуга малюється, поки ця йде шиною  */
      bridgeSend(x0, y0, w, h, buf);
      hi ^= 1;
      pfDrawUs += (uint32_t)(u1 - u0); pfXferUs += (uint32_t)(esp_timer_get_time() - u1); pfStrips++;
    }
  }
  { int64_t w0 = esp_timer_get_time(); bridgeWait(); pfXferUs += (uint32_t)(esp_timer_get_time() - w0); }
  { uint32_t us = (uint32_t)(esp_timer_get_time() - f0); if(us > pfMaxUs) pfMaxUs = us; }
  pfFrames++; g_m2Frames++;
  if(loud) _drewT = millis();               /* лише риски (invalQuiet) — не «рух»: без кадрів упритул */
}

void Menu::_drawHeader(Gfx& g, Page* p){
  if(!g.visible(0, 0, SW, HDR)) return;
  if(p->canBack()){
    g.circle(20, 20, 14, C_SURF);
    icon(g, IC_DOWN, 19, 20, C_TXT, C_SURF);   /* 16.11 (Т153): вихід — зсув униз, тож і стрілка вниз */
  }
  int16_t tx = p->canBack() ? 42 : 14;
  char clk[8]; uint8_t mn = 0;
  int16_t rightW = 0;
  if(bridgeClock(clk, sizeof(clk), mn)){
    rightW = g.text(SW - 12, 25, clk, F_SMB, C_TXT2, AL_R);
    int8_t rs = bridgeRssi();
    uint8_t lv = rs == 0 ? 0 : rs > -55 ? 4 : rs > -65 ? 3 : rs > -75 ? 2 : 1;
    signalBars(g, SW - 12 - rightW - 22, 24, lv, C_TXT2, C_SURF2);
    rightW += 30;
  }
  g.text(tx, 26, p->title(), F_TITLE, C_TXT, AL_L, SW - tx - rightW - 18);
  if(p->scroll > 0) g.fill(0, HDR - 1, SW, 1, C_LINE);
}

void Menu::_drawPage(Gfx& g, Page* p, int16_t dx, bool overlays){
  if(!p) return;
  g.origin(0, 0);
  Rect s0 = g.narrow(dx, 0, SW, SH);
  if(g.clipRect().empty()){ g.restore(s0); return; }
  g.origin(dx, 0);
  g.vgrad(0, 0, SW, 90, C_BGTOP, C_PAGEBG);   // смуга вгорі — як була, переходить у чорне тло (17.11)
  g.fill(0, 90, SW, SH - 90, C_PAGEBG);
  _drawHeader(g, p);
  if(overlays && _ripOn && _ripHdr && _ripPage == p){
    int32_t up = _frameT - _ripUpT;
    int a = !_ripUp ? 80 : (up >= 260 ? 0 : (int)(80 * (1 - up / 260.0f)));
    if(a > 0) g.lighten(Rect(6, 6, 28, 28), 14, 20, 20, 20, (uint8_t)a);
  }
  Rect s1 = g.narrow(0, HDR, SW, CH);
  g.origin(dx, HDR - p->scroll);
  p->draw(g);
  if(overlays && _ripOn && !_ripHdr && _ripPage == p && (int32_t)(_frameT - _ripStart()) >= 0){
    uint32_t now = _frameT;
    float k = (now - _ripStart()) / 280.0f; if(k > 1) k = 1;
    float e = easeOut(k);
    float dxm = _ripX - _rip.x > _rip.x + _rip.w - _ripX ? _ripX - _rip.x : _rip.x + _rip.w - _ripX;
    float dym = _ripY - _rip.y > _rip.y + _rip.h - _ripY ? _ripY - _rip.y : _rip.y + _rip.h - _ripY;
    float rmax = sqrtf(dxm * dxm + dym * dym) + 2;
    float rad = 8 + (rmax - 8) * e;
    int a = 58;
    if(_ripUp){ int32_t up = now - _ripUpT; a = up >= 260 ? 0 : (int)(58 * (1 - up / 260.0f)); }
    if(a > 0) g.lighten(_rip, _ripR, _ripX, _ripY, rad, (uint8_t)a);
  }
  /*  смужка прокрутки  */
  const int16_t mx = _maxScroll(p);
  if(overlays && mx > 0 && (_tm == TM_SCROLL || _fling)){
    g.origin(dx, HDR);
    int16_t ph = p->height();
    int16_t bh = (int16_t)((int32_t)CH * CH / ph); if(bh < 18) bh = 18;
    int16_t s = p->scroll < 0 ? 0 : (p->scroll > mx ? mx : p->scroll);
    int16_t by = (int16_t)((int32_t)(CH - bh - 8) * s / mx) + 4;
    g.box(SW - 5, by, 3, bh, 1, C_TXT3);
  }
  g.restore(s1);
  g.origin(0, 0);
  g.restore(s0);
}

void Menu::_drawScene(Gfx& g){
  Page* p = top();
  _drawPage(g, p, 0, !_tDir);
  /*  повідомлення знизу  */
  if(_toastOn){
    uint32_t age = _frameT - _toastT;
    float k = age < 220 ? easeOut(age / 220.0f) : (age > 2380 ? 1 - (age - 2380) / 220.0f : 1);
    if(k < 0) k = 0;
    int16_t tw = Gfx::textW(_toast, F_ROW) + 32; if(tw > SW - 24) tw = SW - 24;
    int16_t ty = SH - (int16_t)(40 * k);
    g.origin(0, 0);
    g.box((SW - tw) / 2, ty, tw, 32, 16, C_SURF2);
    g.text(SW / 2, ty + 20, _toast, F_ROW, C_TXT, AL_C, tw - 20);
  }
}


/*  ---------- службове: перелік елементів і пряма прокрутка (консоль) ---------- */

static const char* itName(uint8_t t){
  switch(t){
    case IT_SECTION: return "section";
    case IT_NAV:     return "nav";
    case IT_SWITCH:  return "switch";
    case IT_SLIDER:  return "slider";
    case IT_SEG:     return "seg";
    case IT_BUTTON:  return "button";
    case IT_INFO:    return "info";
    case IT_NOTE:    return "note";
    case IT_CUSTOM:  return "custom";
    default:         return "gap";
  }
}

void ListPage::dump(){
  for(uint8_t i = 0; i < _n; i++){
    Item& it = _it[i];
    if(!it.vis) continue;
    long v = it.get ? (long)it.get() : 0;
    ESP_LOGI("m2", "ITEM\t%u\t%s\t%d\t%d\t%ld\t%ld\t%ld\t%d\t%s",
                  (unsigned)i, itName(it.type), (int)it.y, (int)it.hh,
                  it.get ? v : (long)0, (long)it.lo, (long)it.hi,
                  (it.enabled && !it.enabled()) ? 0 : 1,
                  it.label ? it.label : "");
  }
}

void Menu::dumpTop(){
  Page* p = top();
  if(!p){ ESP_LOGI("m2", "PAGE\t-\t0\t0"); return; }
  ESP_LOGI("m2", "PAGE\t%s\t%d\t%d", p->title(), (int)p->scroll, (int)p->height());
  p->dump();
  ESP_LOGI("m2", "ENDPAGE");
}

void Menu::traceStart(){ _trN = 0; _trT0 = millis(); _trOn = true; }
void Menu::traceDump(){
  _trOn = false;
  ESP_LOGI("m2", "SCRTRACE тактів %u  (мс: список -> палець)", (unsigned)_trN);
  for(uint8_t i = 0; i < _trN; i++) ESP_LOGI("m2", "  %4u: %4d -> %4d", (unsigned)_trT[i], (int)_trS[i], (int)_trG[i]);
}

void Menu::setScroll(int16_t s){
  Page* p = top();
  if(!p) return;
  const int16_t mx = _maxScroll(p);
  if(s < 0) s = 0;
  if(s > mx) s = mx;
  p->scroll = s; _scrollF = s; _fling = false; _spring = false;
  _dTarget = s; _dVel = 0; _dT = 0;
  invalAll();
}

}  // namespace m2
