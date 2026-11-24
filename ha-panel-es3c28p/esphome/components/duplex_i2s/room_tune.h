#pragma once
// «Під кімнату» — процедура (15.11.2026, власник: «делай «Під кімнату»»). Це YoDsp::roomTick ПОТУЖНОГО РАДІО
// (source/yoRadio/src/extras/yoDsp.cpp) з тими самими числами:
//   0) звук стоїть; обробка — рівно (лише захист динаміка лишається), кодек — 0 дБ, мікрофон — 24 дБ (як у радіо за
//      замовчуванням), тони −12 дБ повної шкали × 0,35 («гучність замість людської»);
//   1) чи тракт лінійний: тон 1 кГц на двох рівнях, на 12 дБ різних, мусить і в мікрофоні дати 12 ± 2 дБ, а відліки — не
//      впиратись у стелю АЦП (пік ≤ 29 000). Ні — менше підсилення мікрофона (−12 дБ), далі — тихіші тони; до 4 спроб;
//   2) базовий замір → поправка: 70 % різниці від опори (середнє 500 Гц…4 кГц), підйом до +6, зріз до −9 дБ; лише там, де
//      тон вибивається з фону на 10 дБ і динамік узагалі звучить (не нижче опори на 15 дБ);
//   3) контрольні заміри вже з поправкою: що лишилось — доправляємо (60 % залишку), до трьох разів, кращий варіант
//      зберігаємо;
//   4) нерівність (відхилення смуг 500 Гц…16 кГц) не зменшилась хоч на 1 дБ — поправку не вмикаємо.
// Наприкінці — підсилення мікрофона, гучність і обробка людини назад. Без залежностей від ESP: перевіряється на комп'ютері.
#include <cstdint>
#include <functional>
#include "panel_dsp.h"
#include "room_sweep.h"

namespace esphome::duplex_i2s {

class RoomTune {
 public:
  // що потрібно від панелі (ставить YAML / DuplexSpeaker)
  std::function<void(uint8_t)> mic_gain;          // крок підсилення мікрофона ES8311: 0…7 = 0…42 дБ (регістр 0x16)
  // що поставити наприкінці: 0…7 — цей крок; 0xFF — «як у людини» (панель: скрипт mic_apply за налаштуванням «Чутливість
  // мікрофона»; 15.11 тут стояло 7, а власник має 36 дБ — після заміру мікрофон лишився на 42 дБ, поки не поправив)
  uint8_t mic_gain_normal{7};
  std::function<void(bool)> codec_test;            // true — кодек на 0 дБ без приглушення; false — гучність людини назад
  std::function<bool()> playing;                   // у динаміку щось є — чекати тиші
  std::function<void(const char *)> log;           // рядок у журнал

  void bind(RoomSweep *sw, PanelDsp *dsp) {
    this->sw_ = sw;
    this->dsp_ = dsp;
  }
  // Почати (nullptr — почали). user — нинішні налаштування обробки людини: на час заміру з них лишається захист динаміка,
  // наприкінці вони повертаються (з новою поправкою, якщо вийшло).
  const char *start(const DspSettings &user, uint32_t now);
  void tick(uint32_t now);
  void abort();
  int state() const;                     // 0 не міряли, 1 зупиняю звук, 2 міряю, 3 готово, 4 не вийшло
  bool busy() const { return this->st_ > RT_IDLE && this->st_ < RT_DONE; }
  uint8_t progress() const;              // 0…100
  const char *msg() const { return this->msg_; }
  float before() const { return this->before_; }   // нерівність до й після, дБ (−1 — не міряли)
  float after() const { return this->after_; }
  // Результат (раз після завершення): поправка по смугах, чи вмикати, чи вдалося. Не вдалося — room і on як були.
  bool take(int8_t room[EQ_BANDS], bool &on, bool &ok);
  // для сторінки й перевірок: останні рівні смуг (дБ відносно опори; NaN — смуга не чутна)
  float band_rel(int b) const { return this->rel_[b]; }

 protected:
  enum St : uint8_t { RT_IDLE = 0, RT_STOP, RT_LIN, RT_BASE, RT_VERIFY, RT_DONE, RT_FAIL };
  bool sweep_(int8_t level, uint32_t mask);
  void finish_(bool ok, const char *msg);
  void logf_(const char *fmt, ...);
  void apply_room_(bool on);

  RoomSweep *sw_{nullptr};
  PanelDsp *dsp_{nullptr};
  uint8_t st_{RT_IDLE};
  uint32_t t_{0};
  DspSettings user_{}, meas_{};
  int8_t old_room_[EQ_BANDS]{};
  bool old_on_{false};
  int8_t room_[EQ_BANDS]{};
  bool room_on_{false};
  uint8_t gain_step_{4};
  float test_gain_{0.35f};
  uint8_t lin_step_{0}, lin_tries_{0};
  float lin_a_{0};
  int lin_peak_{0};
  uint8_t iter_{0};
  bool can_[EQ_BANDS]{};
  float corr_[EQ_BANDS]{};
  int8_t best_[EQ_BANDS]{};
  float best_spread_{99};
  float before_{-1}, after_{-1};
  float rel_[EQ_BANDS]{};
  char msg_[96]{};   // кирилиця — 2 байти на літеру
  bool res_ready_{false}, res_ok_{false};
};

}  // namespace esphome::duplex_i2s
