#pragma once
// Меню з ПОТУЖНОГО РАДІО на панелі — див. __init__.py. Тут: компонент ESPHome (цикл меню, дотики, вивід) і прив'язка
// сутностей панелі до сторінок (Bind, заповнюється в on_boot).
#include <functional>
#include <string>
#include "esphome/core/component.h"
#include "esphome/core/helpers.h"
#include "esphome/components/pui/pui.h"
#include "esphome/components/touch_latch/touch_latch.h"
#include "esphome/components/switch/switch.h"
#include "esphome/components/select/select.h"
#include "esphome/components/number/number.h"
#include "esphome/components/text_sensor/text_sensor.h"
#include "esphome/components/text/text.h"
#include "esphome/components/binary_sensor/binary_sensor.h"
#include "esphome/components/light/light_state.h"
#include "esphome/components/output/float_output.h"
#include "esphome/components/time/real_time_clock.h"
#include "m2ui.h"   // m2::M — і для консолі панелі (menu items, m2perf)

namespace esphome::m2menu {

struct Bind {
  switch_::Switch *wifi_home{nullptr}, *night{nullptr}, *led{nullptr}, *mic_mute{nullptr};
  select::Select *dim_after{nullptr}, *night_from{nullptr}, *night_to{nullptr}, *night_level{nullptr}, *ww1{nullptr}, *ww2{nullptr},
      *mic_gain{nullptr};
  number::Number *dim_pct{nullptr}, *led_level{nullptr};
  text_sensor::TextSensor *wifi_ssid{nullptr};
  light::LightState *backlight{nullptr};
  output::FloatOutput *bl_out{nullptr};
  time::RealTimeClock *clock{nullptr};
  std::string home_ssid;
  std::function<void()> wifi_page, calibrate, calib_reset, reboot;
  std::function<void(int)> dim_preview;   // яскравість пригашення під пальцем; 0 — більше не тягнуть
  switch_::Switch *say_errors{nullptr};               // «Озвучувати помилки» (панель)
  switch_::Switch *aec{nullptr};                      // «Чути мене, коли панель говорить» (віднімання луни, 10.11)
  switch_::Switch *stop_word{nullptr};                // «Стоп» без слова-пробудження, поки панель говорить (10.11)
  switch_::Switch *va_chime{nullptr};                 // сигнали помічника: почав / перестав слухати (16.11, Т159)
  switch_::Switch *voice_selfheal{nullptr};           // «Самовідновлення голосу»: скинути завислу розмову, перезапуск (Т87, Т99)
  binary_sensor::BinarySensor *notify_voice{nullptr};  // «Озвучувати сповіщення» — перемикач HA notify_voice_panel
  std::function<void(bool)> notify_voice_set;
  binary_sensor::BinarySensor *notify_window{nullptr};  // «Показувати вікном» — перемикач HA notify_panel_window (Т136)
  select::Select *msg_after{nullptr};                   // «Вікно після голосу» (15.11): 5/10/15/20/30 с
  std::function<void(bool)> notify_window_set;
  // 05.11 — з колишньої сторінки «Керування» (власник: керування — на «Дім», налаштування — у меню)
  std::function<int32_t()> bl_get, vol_get;          // яскравість екрана, гучність, %
  std::function<void(int32_t)> bl_set, vol_set;
  std::function<void()> sound_test;
  switch_::Switch *remote{nullptr};                  // «Віддалене підключення» (канал до HA поза домом)
  text::Text *rc_local{nullptr}, *rc_remote{nullptr}, *rc_secret{nullptr};   // адреси HA й секрет каналу (10.11)
  select::Select *assistant{nullptr};                // «Голос помічника» (Поліна/Остап/…) ↔ конвеєр HA
  switch_::Switch *touch_snd{nullptr};               // «Звук дотиків» (Р4)
  std::function<void(bool)> menu_snd;                // звук відкриття (true) / закриття (false) меню (Р4)
  switch_::Switch *saver{nullptr};                   // «Заставка при простої» (Р4)
  switch_::Switch *anim{nullptr}, *menu_snd_sw{nullptr}, *ann_retry{nullptr}, *room_sb{nullptr};   // Б74
  select::Select *fc_mode{nullptr};                  // «Прогноз: сторінкою / вікном»
  switch_::Switch *led_ev{nullptr}, *led_act{nullptr}, *led_unread{nullptr};   // світлодіод: події, дії, нове сповіщення
  select::Select *led_night{nullptr};                // світлодіод уночі
  select::Select *ww_sens{nullptr};                  // чутливість слова-пробудження
  std::function<void()> voice_demo;                  // «Послухати голос» — пробна фраза обраним голосом
  std::function<const char *()> remote_state;        // стан каналу для «Про пристрій»
  // Wi-Fi (07.11: сторінки меню замість сторінок LVGL — panel_wifi.cpp; пошук і підключення — скрипти YAML)
  std::function<void(bool)> wifi_page_open;          // сторінка відкрита/закрита (пошук іде, поки відкрита)
  std::function<void()> wifi_scan;                   // шукати ще раз
  std::function<bool()> wifi_scanning;
  std::function<int()> wifi_count;                   // знайдені мережі
  std::function<bool(int, std::string &, int &, bool &)> wifi_net;   // i → назва, сигнал дБм, з паролем
  std::function<void(const std::string &, const std::string &)> wifi_connect;   // спробувати (у пам'яті; у флеш — коли вийшло)
  std::function<void()> wifi_go_home;                // «Домашня» (пароль відомий)
  std::function<int()> wifi_try;                     // 0 — нічого, 1 — підключаюсь, 2 — вийшло, 3 — не вийшло
  // Т105 (13.11): радіо — сторінка «Радіо» (вимикач, станція зі списку HA, гучність)
  std::function<bool()> radio_get;                   // увімкнене
  std::function<void(bool)> radio_set;
  std::function<const char *()> radio_text;          // «грає: …», «чекає: …», «вимкнено»
  std::function<int()> radio_count;                  // станцій у списку (його надсилає HA)
  std::function<const char *(int)> radio_item;       // назва i-ї
  std::function<int()> radio_index;                  // поточна (−1 — немає в списку)
  std::function<void(int)> radio_pick;               // увімкнути i-ту (адресу дає HA)
  number::Number *radio_vol{nullptr};                // «Гучність радіо», %
  // 14.11: сторінки «Радіо» й «Радіостанції» як у ПОТУЖНОМУ РАДІО
  std::function<const char *(int)> radio_sub;        // адреса (вузол) i-ї станції — другий рядок у списку
  std::function<int()> radio_st;                     // 0 вимкнено, 1 підключаюсь, 2 грає, 3 чекає, 4 повтор, 5 не вдалося
  std::function<const char *()> radio_name;          // назва поточної станції
  std::function<const char *()> radio_fmt;           // «44,1 кГц · стерео» — що зараз грає
  std::function<void(float *)> radio_bars;           // рівні звуку за п'ятьма смугами, 0…1 (живі риски)
  // 14.11: звук як у ПОТУЖНОМУ РАДІО — еквалайзер на 10 смуг і обробка (sound_dsp.yaml, duplex_i2s/panel_dsp)
  std::function<int(int)> eq_get;                    // смуга 0…9 (31 Гц … 16 кГц), дБ
  std::function<void(int, int)> eq_set;              // смуга → дБ: пресет стає «свій», еквалайзер вмикається
  switch_::Switch *eq_on{nullptr};
  select::Select *eq_preset{nullptr};
  std::function<void(int)> eq_preset_set;            // пресет 0…7 (0 «свій» — смуги лишаються)
  select::Select *snd_guard{nullptr}, *snd_vbass{nullptr}, *snd_loud{nullptr};
  std::function<float(float)> eq_resp;               // АЧХ налаштованого, дБ — для графіка
  // 15.11: «Під кімнату» — замір мікрофоном (duplex_i2s/room_tune, sound_dsp.yaml)
  std::function<int(int)> room_get;                  // поправка смуги 0…9, дБ
  switch_::Switch *room_on{nullptr};                 // «Поправка увімкнена»
  std::function<void()> room_run;                    // «Зміряти» (і «Зупинити», поки міряє)
  std::function<int()> room_state;                   // 0 не міряли, 1 зупиняю звук, 2 міряю, 3 готово, 4 не вийшло
  std::function<int()> room_progress;                // 0…100
  std::function<const char *()> room_msg;
  // 15.11: акумулятор самої панелі (panel_battery.h, battery.yaml — код ПОТУЖНОГО РАДІО)
  switch_::Switch *bat_sb{nullptr};                  // «Акумулятор панелі: значок» (радіо: «Батарея на екрані»)
  std::function<const char *()> bat_state;           // «Стан акумулятора» (радіо: vBattery)
  std::function<const char *()> bat_info;            // «Про пристрій» → «Акумулятор» (радіо: vBat2)
  std::function<bool()> lowbat_get;                  // «Сон при розряді» (components/lowbat_guard, свій запис NVS)
  std::function<void(bool)> lowbat_set;
  std::function<void()> power_off;                   // «Вимкнути панель» (15.11): сон до дотику
  // 17.11 (Т171): «Карта пам'яті» (components/panel_sd, sd.yaml)
  std::function<const char *(int)> sd_info;          // 0 коротко, 1 стан, 2 обсяг, 3 вільно, 4 швидкість, 5 попередження
  std::function<bool()> sd_present;                  // карта є (можна готувати)
  std::function<void()> sd_format;                   // «Стерти й підготувати» — хід на весь екран
  switch_::Switch *sd_ask{nullptr};                  // «Пропонувати підготовку» (вікно-питання)
  switch_::Switch *sd_bb{nullptr};                   // 18.11 (Т170, крок 2): «Чорна скринька» — записи на карту по днях
  std::function<void()> sd_graphs;                   // 18.11 (Т170, крок 3): «Графіки» — сторінка з записів чорної скриньки
  switch_::Switch *voice_off{nullptr};               // 18.11 (Т170, крок 4): «Голос без HA» — фрази з карти
  std::function<const char *()> voice_off_info;      // скільки фраз на карті / завантаження
  std::function<void()> voice_off_say;               // «Сказати стан» — час, заряд, світло фразами з карти
  // 18.11 (Т170, крок 5, власник: «дальше медиатека»): файли з карти тим самим плеєром, що й радіо
  std::function<void(const char *)> media_ls;        // перелік теки (читає задача карти; готовий — за media_seq)
  std::function<uint32_t()> media_seq;
  std::function<int()> media_state;                  // 0 немає, 1 читаю, 2 готово, 3 теки чи карти немає
  std::function<int()> media_count;
  std::function<bool(int, char *, size_t, bool *, uint32_t *)> media_item;   // назва (у свій буфер), тека?, розмір
  std::function<void(const char *, const char *)> media_play;               // тека, файл — грати теку з цього файлу
  std::function<bool(const char *, char *, size_t)> media_mark;              // закладка теки — рядок «Продовжити …»
  std::function<void(const char *)> media_resume;    // продовжити книгу з закладки (тека — у переліку)
  std::function<bool()> media_now;                   // зараз «станція» — файл із карти
  std::function<const char *()> media_info;          // «3 з 12 · 42 %»
  std::function<void(int)> media_step;               // наступний / попередній файл
};
extern Bind B;

class M2Menu : public Component {
 public:
  void setup() override;
  void loop() override;
  // після pui (PROCESSOR − 20) і touch_latch (− 25)
  float get_setup_priority() const override { return setup_priority::PROCESSOR - 30.0f; }
  void set_parents(pui::Pui *ui, touch_latch::TouchLatch *tl) {
    ui_ = ui;
    tl_ = tl;
  }

 protected:
  pui::Pui *ui_{nullptr};
  touch_latch::TouchLatch *tl_{nullptr};
  HighFrequencyLoopRequester hf_;
  bool log_open_{false};
  m2::Page *log_top_{nullptr};
  bool hf_on_{false};
};

// з YAML і сторінок
void open();                                   // «Налаштування»
void open_wifi();                              // одразу «Wi-Fi» (значок Wi-Fi у рядку стану)
void open_radio();                             // одразу «Радіо» (значок радіо в рядку стану)
void close_now();                              // одразу (калібрування, сторінка Wi-Fi, консоль)
void toast(const char *msg);                   // рядок унизу меню (голос, повідомлення) — меню лишається відкритим
bool is_open();
void after_close(std::function<void()> f);     // що зробити, щойно меню закриється (калібрування)
void dim_preview(int v);                       // повзунок «Пригашений екран» під пальцем
bool touch(uint8_t kind, int16_t x, int16_t y);   // дотик (через pui): true — забрало меню
m2::Page *wifi_page();                         // «Wi-Fi» (panel_wifi.cpp)
m2::Page *radio_page();                        // «Радіо» (panel_pages.cpp)
// екранна клавіатура (panel_wifi.cpp): рядок у target (до max−1 знаків), done(true) — «Готово»
void kbd_open(char *target, size_t max, bool password, const char *title, void (*done)(bool ok));

}  // namespace esphome::m2menu
