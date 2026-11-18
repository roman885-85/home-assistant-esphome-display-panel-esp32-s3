#pragma once
// Обробка звуку панелі перед динаміком — з ПОТУЖНОГО РАДІО (source/yoRadio/src/extras/yoDsp.cpp), власник 14.11: «добавь
// все настройки звука с радио». Ланцюг і числа ті самі:
//   захист динаміка → віртуальний бас → поправка під кімнату + еквалайзер на 10 смуг → тонкомпенсація → запас під
//   підйоми → гучність радіо → обмежувач.
// Відмінності панелі: динамік один (моно — балансу немає); загальна гучність — у кодеку ES8311 ПІСЛЯ обробки, тож запас під
// підйоми береться завжди, коли гучність радіо його не дає; усе вимкнено — звук іде повз обробку, як до 14.11 (ні множення,
// ні обмежувача). Коефіцієнти рахує головний цикл (сотні синусів) і передає задачі звуку цілим набором під замком —
// напівзаписаних фільтрів не буває.
#include <atomic>
#include <cstddef>
#include <cstdint>
#include "freertos/FreeRTOS.h"

namespace esphome::duplex_i2s {

static constexpr int EQ_BANDS = 10;
static constexpr int EQ_PRESETS = 8;

struct DspSettings {
  int8_t eq[EQ_BANDS]{};       // еквалайзер, дБ (−12…+12)
  bool eq_on{false};
  uint8_t loud{0};             // тонкомпенсація, коли тихо: 0 вимк, 1 м'яка, 2 сильна
  uint8_t guard{0};            // захист динаміка: 0 вимк, 1 м'який (100 Гц), 2 сильний (160 Гц, крутіше)
  uint8_t vbass{0};            // віртуальний бас: 0 вимк, 1…3 сила
  int8_t room[EQ_BANDS]{};     // поправка під кімнату з заміру мікрофоном, дБ
  bool room_on{false};
  float att_db{0};             // наскільки зараз тихіше за повну гучність (кодек + гучність радіо), дБ — для тонкомпенсації
};

class PanelDsp {
 public:
  static const uint16_t BAND_HZ[EQ_BANDS];
  static const char *const PRESET_NAME[EQ_PRESETS];
  static const int8_t PRESET[EQ_PRESETS][EQ_BANDS];

  // головний цикл: нові налаштування → коефіцієнти → задачі звуку (з наступного блоку)
  void configure(const DspSettings &s, float fs = 48000.0f);
  bool active() const { return this->active_.load(std::memory_order_relaxed); }
  // задача звуку: блок (стерео з однаковими каналами) на місці; g0 → g1 — програмна гучність радіо плавно по блоку
  void process(int16_t *stereo, size_t frames, float g0, float g1);
  // АЧХ налаштованого (без віртуального басу й обмежувача), дБ — для сторінки й перевірки
  float response_db(float hz) const;
  float max_boost_db() const { return this->mx_db_; }
  uint32_t limiter_hits() const { return this->lim_hits_; }
  float us_per_frame() const { return this->us_avg_; }
  // скільки коштує кадр (шум через увесь ланцюг; лише коли звук не йде — стан фільтрів спільний)
  float bench(uint32_t frames);

 protected:
  struct Bq {
    float b0{1}, b1{0}, b2{0}, a1{0}, a2{0};
  };
  static constexpr int MAXQ = 16;
  struct Coefs {
    Bq q[MAXQ];
    uint8_t n{0}, n_guard{0};
    Bq vb_lo[2], vb_hi[2];
    float vb_k{0};
    float head{1.0f};   // 10^(−найбільший підйом / 20): запас, щоб підйоми не переповнили 16 біт
    bool on{false};
  };
  static void peak_(Bq &q, float fs, float f, float Q, float db);
  static void low_shelf_(Bq &q, float fs, float f, float db);
  static void high_shelf_(Bq &q, float fs, float f, float db);
  static void hpf_(Bq &q, float fs, float f, float Q);
  static void lpf_(Bq &q, float fs, float f, float Q);
  static float mag_db_(const Bq &q, float fs, float hz);
  static uint8_t build_(Bq *q, float fs, const DspSettings &s, uint8_t *n_guard);

  // спільне: пише головний цикл, читає задача звуку (під замком, ~300 байтів)
  Coefs pub_;
  portMUX_TYPE mux_ = portMUX_INITIALIZER_UNLOCKED;
  std::atomic<uint32_t> ver_{0};
  std::atomic<bool> active_{false};
  DspSettings last_{};
  float fs_{48000.0f};
  float mx_db_{0};
  // лише задача звуку
  Coefs cur_;
  uint32_t cur_ver_{0};
  float z1_[MAXQ]{}, z2_[MAXQ]{};
  float vz1_[4]{}, vz2_[4]{};
  float lim_{1.0f}, pre_{-1.0f};
  uint32_t lim_hits_{0}, n_{0};
  float us_avg_{0};
};

}  // namespace esphome::duplex_i2s
