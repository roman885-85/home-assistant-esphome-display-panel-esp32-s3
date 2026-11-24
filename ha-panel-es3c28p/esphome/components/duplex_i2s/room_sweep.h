#pragma once
// Замір кімнати — «двигун» (15.11.2026, власник: «делай «Під кімнату»»). Це yoMic::sweep ПОТУЖНОГО РАДІО
// (source/yoRadio/src/extras/yoMic.cpp) на звуковій шині панелі; та сама плата ES3C28P, той самий кодек ES8311 і мікрофон.
//
// 25 тонів терціями 63 Гц…16 кГц ідуть у динамік повз медіаплеєр; мікрофон слухає на 48 кГц — ДО проріджування до 16 кГц
// (інакше вище 7 кГц не зміряти). Розклад радіо: 200 мс тиші (підсилювач устоявся) → 300 мс тиші, з них 250 мс — фон
// кімнати → кожен тон 600 мс (10 мс наростання й спаду — без клацань), аналіз з 300-ї мс 250 мс → 100 мс тиші.
// На кожній частоті: рівень тону в мікрофоні, фон на тій самій частоті, 2-га й 3-тя гармоніки відносно тону, найбільший
// відлік мікрофона (упор АЦП — ознака спотворення).
//
// Аналіз — та сама величина, що Гёрцель радіо з вікном Ганна (амплітуда = 2·|Σ x·w·e^(−iωn)| / Σ w), але ковзний: відліки
// не зберігаються, кожен одразу додається до сум. У задачі шини на це йде ~0,5 мс на блок 10 мс (фон — 25 частот разом),
// на тоні — 3 частоти. Без залежностей від ESP: перевіряється на комп'ютері (tools/roomtest).
#include <atomic>
#include <cstddef>
#include <cstdint>

namespace esphome::duplex_i2s {

class RoomSweep {
 public:
  static constexpr int N = 25;   // терції від 63 Гц до 16 кГц
  static uint16_t hz(int i);

  // Головний цикл: почати. nullptr — почали, інакше причина відмови. dbfs — рівень тону до обробки (−40…−6 дБ повної
  // шкали), gain — множник гучності на час заміру (радіо: «гучність замість людської»), mask — котрі з N частот міряти,
  // dsp — тони йдуть через обробку радіо (еквалайзер, поправка, захист) — тоді множник дає сама обробка (process(gain)).
  const char *start(int8_t dbfs, float gain, uint32_t mask, bool dsp);
  void abort() {
    if (this->state_.load() == 1) this->stop_.store(true);
  }
  int state() const { return this->state_.load(); }   // 0 не міряли, 1 міряє, 2 готово, 3 перервано
  int pos() const { return this->pos_.load(); }       // скільки частот пройдено (для поступу)
  float db(int i) const { return this->db_[i]; }       // тон у мікрофоні, дБ повної шкали (NaN — не міряли)
  float noise(int i) const { return this->noise_[i]; } // та сама частота в тиші
  float h2(int i) const { return this->h2_[i]; }       // 2-га гармоніка відносно тону, дБ
  float h3(int i) const { return this->h3_[i]; }
  int peak() const { return this->peak_; }             // найбільший відлік мікрофона під час тонів
  const char *why() const { return this->why_; }       // чому перервано
  bool dsp() const { return this->dsp_; }
  float gain() const { return this->gain_; }

  // Задача шини: чи йде замір (тоді block() замість дзвіночків і самоперевірки).
  bool running() const { return this->state_.load(std::memory_order_acquire) == 1; }
  // Задача шини, кожен блок: пише тони в tx (стерео, frames кадрів) і слухає мікрофон rx (слот ch; rx_frames — скільки
  // справді прийнято). other — у динамік просилось щось інше (оголошення, радіо): замір переривається, а tx лишається як
  // є — той звук іде. Повертає true, якщо tx — тони заміру (тоді, коли dsp(), викликач проганяє їх через обробку з gain()).
  bool block(int16_t *tx, size_t frames, const int16_t *rx, size_t rx_frames, int ch, bool other, float fs);

 protected:
  // одна частота аналізу: поточний фазор e^(−iωn), його крок і накопичені суми
  struct Bin {
    float cr{1}, ci{0}, sr{1}, si{0}, ar{0}, ai{0};
    void init(float f, float fs);
    void renorm();
    float amp(float wsum) const;
  };
  enum Seg : uint8_t { SEG_SETTLE = 0, SEG_NOISE, SEG_TONE, SEG_GAP, SEG_DONE };
  void begin_(float fs);
  void next_tone_(int from, float fs);   // наступний тон від номера from (або кінець)
  void finish_tone_();

  std::atomic<int> state_{0}, pos_{0};
  std::atomic<bool> req_{false}, stop_{false};
  int8_t dbfs_{-12};
  float gain_{0.35f};
  uint32_t mask_{0x1FFFFFFu};
  bool dsp_{false};
  const char *why_{""};
  float db_[N]{}, noise_[N]{}, h2_[N]{}, h3_[N]{};
  int peak_{0};

  // робоче — лише задача шини
  float fs_{48000.0f};
  uint8_t seg_{SEG_SETTLE};
  uint32_t seg_t_{0}, seg_len_{0};
  int tone_{-1};
  uint32_t w0_{0}, wn_{0};          // вікно аналізу в поточному сегменті: від, довжина (кадрів)
  float amp_{0};                    // амплітуда тону, частка повної шкали
  float gc_{1}, gs_{0}, gwc_{1}, gws_{0};   // генератор тону: фазор і його крок
  float hc_{1}, hs_{0}, hwc_{1}, hws_{0};   // вікно Ганна: фазор cos(2πk/(W−1))
  float wsum_{0};
  Bin nb_[N];                       // фон: усі частоти разом
  Bin tb_[3];                       // тон: f, 2f, 3f
  bool tb_on_[3]{};
};

}  // namespace esphome::duplex_i2s
