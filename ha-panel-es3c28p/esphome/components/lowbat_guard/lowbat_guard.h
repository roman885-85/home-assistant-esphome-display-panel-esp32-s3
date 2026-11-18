#pragma once
// Сон панелі при розрядженому акумуляторі (власник 15.11.2026) — правила: lowbat_logic.h; тут залізо плати ES3C28P.
#include <cstdint>
#include <string>
#include "esphome/core/component.h"
#include "esphome/components/i2c/i2c_bus.h"
#include "lowbat_logic.h"

namespace esphome::lowbat_guard {

// main.cpp, до safe_mode і Wi-Fi: після сну через розряд — поміряти й вирішити (спати далі / значок на дотик / прокинутись);
// звичайний запуск — поміряти й, якщо акумулятор сів, одразу спати.
void early_boot();
// Вимкнутись із робочого стану (скрипт lowbat_sleep): глибокий сон, будить лише дотик (і один вимір-орієнтир через
// REF_S). test_wakes > 0 — стара перевірка: стільки пробуджень по check_s с, на 2-му — значок, наприкінці анімація
// зарядки й перезапуск у прошивку. test_real_s > 0 — перевірка за справжніми правилами, але не довше test_real_s секунд.
// bus — шина I2C сенсора й кодека (сенсор налаштувати будити дотиком, кодек знеструмити). Екран має бути вже приспаний
// (pui::lcd_off). Не повертається.
void sleep_now(uint8_t reason, uint16_t mv, uint8_t test_wakes, uint8_t check_s, i2c::I2CBus *bus, uint32_t test_real_s = 0);
// у роботі під навантаженням було вище порога (для журналу вимкнення)
void seen_above();
// 16.11: живлення ззовні — пам'ятати через програмний перезапуск (оновлення прошивки): remember_power кожні 4 с;
// power_before_restart — чи було живлення перед перезапуском (і напруга тоді), лише після програмного перезапуску
void remember_power(bool power, bool full, uint16_t mv);
bool power_before_restart(uint16_t &mv, bool &full);
// стан ШІМ підсвітки — регістри LEDC (консоль «bl regs»: чи йде таймер після міні-завантажувача)
std::string ledc_state();
// «Вимкнути панель» (15.11): глибокий сон, будить лише дотик до екрана, далі — звичайний запуск. test_timer_s > 0 —
// перевірка без рук (ще й таймер). Екран має бути вже приспаний (pui::lcd_off). Не повертається.
void power_off(i2c::I2CBus *bus, uint8_t test_timer_s = 0);
bool enabled();                // «Сон при розряді» — свій запис NVS «lowbat/on», типово увімкнено
void set_enabled(bool on);     // у флеш — лише коли змінилось (рішення власника)
const std::string &report();   // що було уві сні (для HA й журналу); "" — цей запуск не після сну
bool woke_on_charge();         // цей запуск — пробудження від зарядника
int boot_mv();                 // напруга на старті, до Wi-Fi (−1 — вимір не вдався)
const char *boot_reason();     // чому запустилась (подача живлення, просадка, після сну…)

class LowBatGuard : public Component {
 public:
  void setup() override;
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::DATA; }
};

}  // namespace esphome::lowbat_guard
