#pragma once
// Т170/Т171 (17.11.2026): карта microSD панелі ES3C28P (SDMMC 4 біти) — див. __init__.py. Усе з картою — в окремій задачі;
// назовні — лише готові значення (атомарні чи під замком), щоб головний цикл, екран і HA не чекали на карту.
#include "esphome/core/component.h"
#include "esphome/components/duplex_i2s/pinned_task.h"
#include <atomic>
#include <cstdint>
#include <mutex>
#include <string>
#include <vector>

namespace esphome::panel_sd {

class PanelSd : public Component {
 public:
  void setup() override;
  float get_setup_priority() const override { return setup_priority::AFTER_WIFI; }

  // стан карти. ST_UNPREP — читається, але не підготовлена для панелі (немає її тек); ST_FMT — іде підготовка
  enum { ST_NONE = 0, ST_OK = 1, ST_BADFS = 2, ST_ERR = 3, ST_FMT = 4, ST_UNPREP = 5 };
  int state() const { return this->state_.load(); }
  bool mounted() const {
    const int s = this->state_.load();
    return s == ST_OK || s == ST_UNPREP;
  }
  bool prepared() const { return this->state_.load() == ST_OK; }
  uint32_t total_mb() const { return this->total_mb_.load(); }
  uint32_t free_mb() const { return this->free_mb_.load(); }
  uint32_t used_mb() const {
    const uint32_t t = this->total_mb_.load(), f = this->free_mb_.load();
    return t > f ? t - f : 0;
  }
  float write_mbs() const { return this->w_x10_.load() / 10.0f; }
  float read_mbs() const { return this->r_x10_.load() / 10.0f; }
  std::string status() const;     // рядок для HA: обсяг, вільно, швидкість, тип — або чому карта не годиться
  // меню «Карта пам'яті»: 0 — коротко (корінь), 1 стан, 2 обсяг, 3 вільно, 4 запис / читання, 5 попередження перед
  // підготовкою, 6 чорна скринька (скільки днів, коли останній запис)
  std::string info(int k) const;

  // команди — виконує задача карти (головний цикл не чекає). Консоль через HA (esphome.ha_panel_ui_cmd): «sd test»,
  // «sd ls»; підготовка — з меню чи з вікна-питання (Т171), лише за дією власника
  // REQ_UNPREP — консоль «sd unprep» (перевірка вікна-питання): прибрати ПОРОЖНЮ службову теку panel/cache — карта знову
  // «не підготовлена», і вікно з'являється (теку з вмістом FatFs не видаляє — нічого чужого не зникне)
  // REQ_BBTAIL — консоль «sd bb»: останні рядки сьогоднішнього файлу чорної скриньки — у журнал (перевірка без карти в руках)
  // REQ_RM — консоль «sd rm /шлях»: прибрати файл чи ПОРОЖНЮ теку (перевірочні файли медіатеки); panel/… і корінь — ні
  enum { REQ_TEST = 1, REQ_LS = 2, REQ_FORMAT = 3, REQ_UNPREP = 4, REQ_BBTAIL = 5, REQ_RM = 6 };
  void request(int what) { this->req_.store(what); }

  // Т171: пропозиція підготувати — номер росте, коли знайдено карту не FAT чи без тек панелі (раз на вставлення)
  uint32_t prompt_seq() const { return this->prompt_seq_.load(); }
  int prompt_kind() const { return this->prompt_kind_.load(); }   // ST_BADFS чи ST_UNPREP

  // Т171: хід підготовки — для екрана ходу (той самий, що оновлення прошивки)
  enum { JOB_IDLE = 0, JOB_RUN = 1, JOB_DONE = 2, JOB_FAIL = 3 };
  int job() const { return this->job_.load(); }
  float job_pct() const { return this->job_x10_.load() / 10.0f; }
  uint32_t job_seq() const { return this->job_seq_.load(); }
  void job_text(std::string &line, std::string &sub) const;
  void job_progress_(float pct, const char *line);   // і для лічильника записаних секторів (.cpp)

  // 18.11 (Т170, крок 2 — «чорна скринька», власник: «Да, делай»): записи на карту по днях — /panel/logs/РРРР-ММ-ДД.csv
  // (UTF-8 з позначкою, «;», коми в числах — для Excel і LibreOffice українською): щохвилини світло, мережа, BMS (напруга,
  // заряд, середні струм і потужність, комірки, температура), навантаження, зв'язок; події — запуск з причиною, світло
  // зникло/з'явилось, зв'язок з HA і BMS, сон, вимкнення, оновлення прошивки. Рядки додає головний цикл (bb_add — лише в
  // чергу в PSRAM), пише задача карти раз на 5 с. Поки часу ще немає (після запуску до синхронізації з HA) чи карти —
  // рядки чекають у черзі (до BB_CAP; час рядка — за millis(), тож і запізнілий запис має свій справжній час)
  void bb_enable(bool on) { this->bb_on_ = on; }
  bool bb_enabled() const { return this->bb_on_.load(); }
  void bb_add(const char *event, const char *data);
  bool bb_sync(uint32_t timeout_ms);   // записати чергу зараз (перед сном) і дочекатись; false — не встигла чи нікуди
  int bb_pending();
  static constexpr int BB_CAP = 600;   // ~10 год щохвилинних рядків
  // 18.11: після виходу з глибокого сну годинник панелі йде з RTC, а він за сон помиляється до ±5 % (18.11: 5 год 04 хв сну —
  // на 13 хв уперед, запуск записано «14:05:33» замість 13:52:28; «була вимкнена 5 год 16 хв»). Тоді рядки чекають часу від HA
  // (time: on_time_sync → bb_time_synced) і пишуться вже з ним; після інших перезапусків час RTC вірний — як і було
  void bb_time_synced() { this->bb_synced_ = true; }
  // консоль «sd bb [РРРР-ММ-ДД] [ГГ:ХХ | події]»: без нічого — останні рядки сьогодні; «08:40» — 25 рядків від цього
  // часу; «події» — лише події дня (до 80). У журнал — з паузами, щоб мережевий журнал не губив рядки (18.11 губив половину)
  void bb_query(const char *arg);
  // 18.11 (Т170, крок 3): «Графіки» — сторінка просить дані (перехід на неї й щохвилини, поки відкрита); задача карти
  // рахує 31 день із файлів чорної скриньки (дочитує лише нове) і віддає в pui::log_data
  void bb_graph_request() { this->gr_req_ = true; }

  // 18.11 (Т170, крок 4, власник: «затем сразу голос офлайн»): голос без HA — пакет шматків фраз на карті
  // (/panel/voice/voice.pvp, робить tools/voice_pack.py: голос сповіщень HA, PCM 16 кГц). voice_get — завантажити пакет за
  // адресою (задача карти: HTTP → тимчасовий файл → перевірка → заміна); voice_say — скласти речення з шматків («now h14 m35 .
  // bat p87»: між шматками 40 мс, «.» — 380 мс) у WAV у PSRAM; готове бере головний цикл (voice_wav) і грає плеєром панелі
  // (play_file — той самий шлях, що фрази з прошивки: віднімання луни, підсилювач, гучність). Поки складається чи грає —
  // нове не приймається (voice_done — відіграно).
  void voice_get(const char *url);
  bool voice_say(const char *keys);
  bool voice_ready() const { return this->vs_state_.load() == VS_READY; }
  const uint8_t *voice_wav(size_t &len);   // VS_READY → VS_PLAY; nullptr — нічого
  void voice_done() { this->vs_state_ = VS_IDLE; }
  bool voice_busy() const { return this->vs_state_.load() != VS_IDLE; }
  int voice_count() const { return this->vp_n_.load(); }
  bool voice_has(const char *key) const;
  std::string voice_status() const;   // для меню й HA: «226 фраз» / «пакета немає» / «завантажую 34 %»
  enum { VS_IDLE = 0, VS_REQ = 1, VS_READY = 2, VS_PLAY = 3 };

  // 18.11 (Т170, крок 5, власник: «дальше медиатека»): медіатека — що на карті для слухання (аудіокниги, музика). Перелік
  // теки читає задача карти (media_ls; меню бере готовий за номером media_ls_seq): спершу теки, далі файли MP3/FLAC/WAV/Opus,
  // за назвою з числами по-людськи («2» перед «10»); корінь ("") — теки й файли карти без службових (panel, Фото…).
  // Закладки — тека книги → файл і байт (media_mark; карта: panel/cache/marks.tsv, пишеться не частіше раз на 10 с).
  struct MEnt {
    char name[200];
    uint8_t dir;
    uint32_t size;
  };
  void media_ls(const char *dir);
  uint32_t media_ls_seq() const { return this->ml_seq_.load(); }
  int media_ls_state() const { return this->ml_state_.load(); }   // 0 — немає, 1 — читаю, 2 — готово, 3 — теки немає
  int media_count() const;
  bool media_item(int i, MEnt &out) const;
  std::string media_ls_dir() const;
  void media_mark(const std::string &dir, const std::string &file, int64_t off);   // off < 0 — прибрати
  bool media_mark_get(const std::string &dir, std::string &file, int64_t &off) const;
  // завантажити файл за адресою на карту (консоль «sd get http://… /Музика/x.mp3») — перевірочні файли без кардрідера
  void card_get(const char *url, const char *path);
  void card_rm(const char *path);   // консоль «sd rm /шлях» (REQ_RM)

  static constexpr const char *ROOT = "/sd";            // корінь карти (VFS — для fopen/fread; теки — FatFs, див. drv_)
  static constexpr const char *PANEL = "/panel";        // системна тека панелі (від кореня карти)

 protected:
  static void task_(void *arg);
  void run_();
  bool mount_();
  void unmount_();
  void check_prepared_();
  bool measure_(float p0, float p1);
  void list_();
  void unprep_();
  void format_();
  void bb_flush_();
  void bb_scan_();
  void bb_tail_();
  bool bb_time_ok_() const;
  void graph_update_();
  void graph_parse_(void *day);   // GrDay* (panel_sd.cpp)
  void voice_load_();
  void voice_fetch_();
  void voice_build_();
  void media_list_();
  void marks_load_();
  void marks_save_();
  void prepare_dirs_();
  void write_readme_();
  void drop_old_dirs_();
  void job_set_(int stage, float pct, const char *line, const char *sub = nullptr);
  void wait_(uint32_t ms);

  PinnedStaticTask task_h_;
  void *card_{nullptr};                 // sdmmc_card_t* (підключена до файлової системи)
  std::atomic<int> state_{ST_NONE};
  std::atomic<int> err_{0};             // останній esp_err_t підключення
  std::atomic<int> req_{0};
  std::atomic<int> test_err_{0};        // errno невдалої перевірки швидкості (0 — вдалась чи не було)
  std::atomic<int> fs_type_{0};         // 1 FAT12, 2 FAT16, 3 FAT32 (FatFs FS_*)
  std::atomic<uint32_t> total_mb_{0}, free_mb_{0}, w_x10_{0}, r_x10_{0};
  std::atomic<uint32_t> prompt_seq_{0};
  std::atomic<int> prompt_kind_{0};
  bool prompted_{false};                // для цього вставлення вже пропонували (лише задача карти)
  std::atomic<int> job_{JOB_IDLE};
  std::atomic<uint32_t> job_x10_{0}, job_seq_{0};
  mutable std::mutex job_mx_;
  char job_line_[112]{}, job_sub_[64]{};
  char info_[48]{};                     // назва й тип карти — пишеться до state_ = ST_OK/ST_UNPREP
  // диск FatFs («0:») — теки й файли через FatFs напряму: у збірці ESPHome CONFIG_VFS_SUPPORT_DIR вимкнено, і mkdir,
  // stat, unlink, opendir через POSIX завжди відмовляють (ENOSYS; так і не мірялась швидкість у кроці 1)
  char drv_[4]{"0:"};
  void path_(char *b, size_t n, const char *rel) const;

  // чорна скринька: кільце рядків у PSRAM (головний цикл додає, задача карти пише)
  struct BbLine {   // подія: «ev: data» у стовпці «подія»; щохвилинний рядок: ev порожньо, data — стовпці через «;»
    uint32_t seq, ms;
    char ev[64];     // 18.11: було 40 — «вимкнення: сон до дотику» (44 Б UTF-8) обірвалось посеред літери
    char data[192];
  };
  BbLine *bb_q_{nullptr};
  int bb_head_{0}, bb_n_{0};
  uint32_t bb_seq_{0}, bb_lost_{0};
  mutable std::mutex bb_mx_;
  std::atomic<bool> bb_on_{true}, bb_flush_req_{false}, bb_synced_{false}, gr_req_{false};
  // голос без HA: покажчик пакета (PSRAM), завантаження, складання речення
  struct VpEnt {
    char key[12];
    uint32_t off, len;
  };
  VpEnt *vp_{nullptr};
  std::atomic<int> vp_n_{0};
  uint32_t vp_rate_{16000};
  std::atomic<bool> vg_req_{false};
  std::atomic<int> vg_pct_{-1};          // −1 — не завантажується
  std::atomic<int> vg_err_{0};           // остання помилка завантаження (0 — гаразд)
  char vg_url_[160]{};
  std::atomic<int> vs_state_{VS_IDLE};
  char vs_keys_[256]{};
  uint8_t *vs_buf_{nullptr};
  size_t vs_cap_{0}, vs_len_{0};
  mutable std::mutex vs_mx_;
  char vg_dst_[160]{};                   // куди класти завантажене: порожньо — пакет голосу (voice.pvp), інакше шлях файлу
  // медіатека: перелік теки (PSRAM) і закладки
  static constexpr int ML_MAX = 400;
  MEnt *ml_{nullptr};
  int ml_n_{0};
  std::string ml_dir_, ml_req_dir_;
  std::atomic<bool> ml_req_{false};
  std::atomic<int> ml_state_{0};
  std::atomic<uint32_t> ml_seq_{0};
  mutable std::mutex ml_mx_;
  struct Mark {
    std::string dir, file;
    int64_t off;
    uint32_t t;
  };
  std::vector<Mark> marks_;
  bool marks_dirty_{false}, marks_loaded_{false};
  uint32_t marks_ms_{0};
  bool bb_rtc_ok_{true};                  // час RTC вірний (не вихід із глибокого сну) — setup()
  bool bb_rtc_noted_{false};              // позначку «час — з годинника панелі» вже додано (лише задача карти)
  char bb_arg_[40]{};                     // аргумент «sd bb …» (під bb_mx_)
  std::atomic<int> bb_days_{-1};          // днів (файлів) у /panel/logs; −1 — ще не рахували
  std::atomic<uint32_t> bb_last_t_{0};    // час (epoch) останнього записаного рядка
  std::atomic<int> bb_err_{0};            // остання помилка FatFs запису (0 — гаразд)
};

}  // namespace esphome::panel_sd
