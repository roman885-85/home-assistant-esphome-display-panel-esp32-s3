#pragma once
// Вивід кадру панелі — як у ПОТУЖНОМУ РАДІО (сцена малюється смугами прямо у внутрішню пам'ять, без кадру в PSRAM) і
// приймачі hearing-link (rxstrip.h: відбитки плиток 32×16 — на екран іде лише змінене). Смуга = рядок плиток (16
// рядків): задача дисплея малює в неї сцену з обрізанням, рахує відбитки плиток, змінений шматок (від першої зміненої
// плитки до останньої) ущільнює, переставляє байти (PIE) і шле DMA; поки він іде, малюється наступна смуга в другу.
// 07.11: кадр у PSRAM (як у LVGL-версії) на цій платі повільний — PSRAM одночасно тягнуть слово-пробудження й
// Bluetooth; 24 тис. точок малювались 30 мс. Копія екрана в PSRAM (mirror) лише дописується зміненими шматками — з неї
// переходи беруть старий екран.
#include <cstdint>
#include <cstring>
#include "pui_lcd.h"

namespace esphome::pui {

static constexpr int W = 320, H = 240;
static constexpr int SH = 16, TW = 32;                  // плитка 32×16
static constexpr int STRIPS = H / SH, TILES = W / TW;   // 15 × 10

struct Strips {
  Lcd *lcd = nullptr;
  uint16_t *mirror = nullptr;                           // що на екрані (PSRAM): для переходів і знімка
  uint32_t hash[STRIPS][TILES];
  bool valid = false;                                   // відбитки відповідають екрану
  uint32_t sentPx = 0, spans = 0;                       // для звіту (читаючий обнуляє)
  int nextBuf = 0;

  void begin(Lcd *l, uint16_t *m) {
    lcd = l;
    mirror = m;
    valid = false;
  }
  void invalidate() { valid = false; }                  // на екрані невідомо що: наступна смуга шле все

  static uint32_t tileHash(const uint16_t *p, int h, uint32_t seed, int stride) {
    uint32_t v = seed * 0x9E3779B1u + 0x7F4A7C15u;
    for (int r = 0; r < h; r++) {
      const uint32_t *q = (const uint32_t *) (p + r * stride);
      for (int i = 0; i < TW / 2; i++) {
        v ^= q[i];
        v *= 0x01000193u;
        v ^= v >> 15;
      }
    }
    return v;
  }
  // вільна смуга (та, що йшла дві посилки тому: esp_lcd перед новою адресою дочікується попередньої передачі)
  uint16_t *take() { return lcd->strip(nextBuf); }
  // Намальований прямокутник (плитки tx0…tx1 рядка st, рядки буфера — по sw точок): порівняти плитки, змінений шматок —
  // у копію екрана й на екран. full — слати весь (на екрані невідомо що).
  void diff_send(uint16_t *buf, int st, int tx0, int tx1) {
    const int sw = (tx1 - tx0 + 1) * TW, y = st * SH;
    int c0 = -1, c1 = -1;
    for (int t = tx0; t <= tx1; t++) {
      const uint32_t hv = tileHash(buf + (t - tx0) * TW, SH, (uint32_t) (st * TILES + t), sw);
      if (!valid || hv != hash[st][t]) {
        if (c0 < 0) c0 = t;
        c1 = t;
        hash[st][t] = hv;
      }
    }
    if (c0 < 0) return;
    const int cw = (c1 - c0 + 1) * TW, off = (c0 - tx0) * TW;
    if (mirror != nullptr)
      for (int r = 0; r < SH; r++) memcpy(mirror + (y + r) * W + c0 * TW, buf + r * sw + off, (size_t) cw * 2);
    if (off != 0 || cw != sw)   // ущільнити: рядки шматка підряд (зсув лише вліво — перекриття безпечне)
      for (int r = 0; r < SH; r++) memmove(buf + r * cw, buf + r * sw + off, (size_t) cw * 2);
    put(c0 * TW, y, cw, SH, buf);
  }
  // смуга як є (звичайний порядок байтів) → перестановка байтів PIE → DMA; наступна take() — друга смуга
  void put(int x, int y, int w, int h, uint16_t *buf) {
    swap16(buf, (uint32_t) w * h);
    lcd->send(x, y, w, h, buf);
    sentPx += (uint32_t) (w * h);
    spans++;
    nextBuf ^= 1;
  }
  // відбитки всіх плиток з копії екрана (після переходу на екрані саме вона)
  void rehash() {
    if (mirror == nullptr) {
      valid = false;
      return;
    }
    for (int st = 0; st < STRIPS; st++)
      for (int t = 0; t < TILES; t++)
        hash[st][t] = tileHash(mirror + st * SH * W + t * TW, SH, (uint32_t) (st * TILES + t), W);
    valid = true;
  }
};

}  // namespace esphome::pui
