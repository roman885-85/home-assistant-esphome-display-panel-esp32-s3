// Т170/Т171 (17.11.2026): карта microSD панелі — підключення, стеження, перевірка підготовки, підготовка (FAT32, мітка,
// теки) з докладним ходом, вільне місце, швидкість. Див. __init__.py.
#include "panel_sd.h"
#include "esphome/core/hal.h"
#include "esphome/core/log.h"
#include "esphome/components/pui/pui.h"   // «Графіки» (Т170, крок 3): дні — у pui::log_data

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

#include "diskio_impl.h"
#include "diskio_sdmmc.h"
#include "driver/sdmmc_host.h"
#include "esp_heap_caps.h"
#include "esp_http_client.h"   // голос без HA: пакет фраз — з адреси в мережі на карту
#include "esp_system.h"   // esp_reset_reason
#include "esp_timer.h"
#include "esp_vfs_fat.h"
#include "ff.h"
#include "sd_protocol_defs.h"   // SD_OCR_SDHC_CAP
#include "sdmmc_cmd.h"

namespace esphome::panel_sd {

static const char *const TAG = "sd";

// теки підготовленої карти (від кореня): системна panel (журнали, голос, тимчасове) і для власника (закидати файли з
// комп'ютера); усе — через FatFs (див. PanelSd::drv_)
static const char *const SYS_DIRS[] = {"/panel", "/panel/logs", "/panel/voice", "/panel/cache"};
// 18.11 (власник: «запись проповедей на карте не нужны»): теки «Проповіді» більше немає — див. drop_old_dirs_()
static const char *const USER_DIRS[] = {"/Музика", "/Аудіокниги", "/Фото"};
static const char *const OLD_DIRS[] = {"/Проповіді"};
static constexpr int N_DIRS = sizeof(SYS_DIRS) / sizeof(SYS_DIRS[0]) + sizeof(USER_DIRS) / sizeof(USER_DIRS[0]);
static const char *const README = "/ПРО КАРТУ.txt";
static const char *const SPEED_TMP = "/panel/speed.tmp";
static const char *const README_TEXT =
    "\xEF\xBB\xBF"   // UTF-8 з позначкою — щоб і старий Блокнот Windows показав кирилицю
    "Карта панелі «Панель HA».\r\n\r\n"
    "Теки для вас — закидайте файли з комп'ютера:\r\n"
    "  Музика — пісні (MP3, FLAC)\r\n"
    "  Аудіокниги — кожна книга своєю текою (MP3)\r\n"
    "  Фото — фото для заставки (JPEG)\r\n\r\n"
    "Записи панелі по днях (чорна скринька): тека panel → logs, файли РРРР-ММ-ДД.csv — відкриваються в Excel\r\n"
    "і LibreOffice (світло, мережа, батарея, зв'язок щохвилини й події: запуск, вимкнення, світло зникло…).\r\n"
    "Системна тека panel — не змінювати: журнали (logs), голос (voice), тимчасове (cache).\r\n"
    "Формат — FAT32, мітка PANEL HA.\r\n"
    "Підготувати заново: меню панелі — Налаштування — Карта пам'яті — Підготувати карту\r\n"
    "(усе на карті буде стерто).\r\n";
static const char LABEL[] = "PANEL HA   ";   // мітка тому: 11 знаків, доповнено пробілами

static void comma(char *b) {
  for (char *p = b; *p; p++)
    if (*p == '.') *p = ',';
}
static void gbs(char *b, size_t n, float mb) {   // «1,9» — ГБ з комою
  snprintf(b, n, "%.1f", mb / 1024.0f);
  comma(b);
}
static const char *fs_name(int t) { return t == 3 ? "FAT32" : (t == 2 ? "FAT16" : (t == 1 ? "FAT12" : "FAT")); }

static sdmmc_host_t host_cfg() {
  sdmmc_host_t host = SDMMC_HOST_DEFAULT();
  host.max_freq_khz = SDMMC_FREQ_DEFAULT;   // 20 МГц — надійно з підтяжками 10 к на платі
  return host;
}
static sdmmc_slot_config_t slot_cfg() {
  sdmmc_slot_config_t slot = SDMMC_SLOT_CONFIG_DEFAULT();
  slot.width = 4;
  slot.clk = GPIO_NUM_38;
  slot.cmd = GPIO_NUM_40;
  slot.d0 = GPIO_NUM_39;
  slot.d1 = GPIO_NUM_41;
  slot.d2 = GPIO_NUM_48;
  slot.d3 = GPIO_NUM_47;
  return slot;
}

// ---------------------------------------------------------------- форматування з лічбою записаних секторів
// f_mkfs не каже, скільки зроблено. Тож форматування — не штатним esp_vfs_fat_sdcard_format_cfg (у 5.5.6 після невдачі
// воно лишає зайнятим опис тому, а томів у збірці один — CONFIG_FATFS_VOLUME_COUNT=1, і карта не підключилась би до
// перезапуску), а напряму: карту відключено від файлової системи, на диск поставлено свою таблицю функцій — ті самі
// sdmmc_read/write_sectors, що в ESP-IDF (diskio_sdmmc.c), лише запис рахує сектори й рухає хід 5…80 %.
static sdmmc_card_t *s_fc = nullptr;
static PanelSd *s_fself = nullptr;
static uint32_t s_fdone = 0, s_fexpect = 1;
static DSTATUS f_init(BYTE) { return sdmmc_get_status(s_fc) == ESP_OK ? 0 : STA_NOINIT; }
static DSTATUS f_status(BYTE) { return 0; }
static DRESULT f_read(BYTE, BYTE *b, DWORD s, UINT n) { return sdmmc_read_sectors(s_fc, b, s, n) == ESP_OK ? RES_OK : RES_ERROR; }
static DRESULT f_write(BYTE, const BYTE *b, DWORD s, UINT n) {
  if (sdmmc_write_sectors(s_fc, b, s, n) != ESP_OK) return RES_ERROR;
  s_fdone += n;
  if (s_fself != nullptr) {
    const float k = std::min(1.0f, (float) s_fdone / (float) s_fexpect);
    char ln[112], a[16], c[16];
    snprintf(a, sizeof a, "%.1f", std::min(s_fdone, s_fexpect) * 512.0f / 1048576.0f);
    snprintf(c, sizeof c, "%.1f", s_fexpect * 512.0f / 1048576.0f);
    comma(a);
    comma(c);
    snprintf(ln, sizeof ln, "Форматую: %s з %s МБ", a, c);
    s_fself->job_progress_(5.0f + 75.0f * k, ln);
  }
  return RES_OK;
}
static DRESULT f_ioctl(BYTE, BYTE cmd, void *buf) {
  switch (cmd) {
    case CTRL_SYNC:
      return RES_OK;
    case GET_SECTOR_COUNT:
      *((DWORD *) buf) = s_fc->csd.capacity;
      return RES_OK;
    case GET_SECTOR_SIZE:
      *((WORD *) buf) = s_fc->csd.sector_size;
      return RES_OK;
    default:
      return RES_ERROR;   // GET_BLOCK_SIZE, CTRL_TRIM — як у ESP-IDF: «немає» (f_mkfs обходиться)
  }
}
static const ff_diskio_impl_t s_count_impl = {&f_init, &f_status, &f_read, &f_write, &f_ioctl};

static uint32_t rd16(const uint8_t *p) { return p[0] | (p[1] << 8); }
static uint32_t rd32(const uint8_t *p) { return p[0] | (p[1] << 8) | (p[2] << 16) | ((uint32_t) p[3] << 24); }

// мітка тому «PANEL HA» одразу після f_mkfs: у цій збірці FatFs без f_setlabel (CONFIG_FATFS_USE_LABEL вимкнено, а
// ввімкнути — перезбирання всього ESP-IDF), тож напряму — у завантажувальному секторі (FAT32 — і в його копії, +6) і
// записом-міткою першим у щойно порожньому корені (його й показують Windows та macOS)
static bool label_raw(sdmmc_card_t *card) {
  uint8_t *b = (uint8_t *) heap_caps_aligned_alloc(64, 512, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
  if (b == nullptr) return false;
  bool ok = false;
  do {
    if (sdmmc_read_sectors(card, b, 0, 1) != ESP_OK || b[510] != 0x55 || b[511] != 0xAA) break;
    uint32_t vbr = 0;   // f_mkfs без FM_SFD: таблиця розділів, один розділ
    const uint8_t pt = b[446 + 4];
    if (pt == 0x0C || pt == 0x0B || pt == 0x06 || pt == 0x04 || pt == 0x01 || pt == 0x0E) vbr = rd32(b + 446 + 8);
    if (sdmmc_read_sectors(card, b, vbr, 1) != ESP_OK || b[510] != 0x55 || b[511] != 0xAA) break;
    const uint32_t bps = rd16(b + 11), spc = b[13], rsv = rd16(b + 14), nf = b[16];
    const uint32_t fsz16 = rd16(b + 22), fsz32 = rd32(b + 36), rootc = rd32(b + 44);
    if (bps != 512 || spc == 0 || nf == 0) break;
    const bool f32 = fsz16 == 0;
    memcpy(b + (f32 ? 71 : 43), LABEL, 11);
    if (sdmmc_write_sectors(card, b, vbr, 1) != ESP_OK) break;
    if (f32 && sdmmc_write_sectors(card, b, vbr + 6, 1) != ESP_OK) break;
    const uint32_t root = f32 ? vbr + rsv + nf * fsz32 + (rootc - 2) * spc : vbr + rsv + nf * fsz16;
    if (sdmmc_read_sectors(card, b, root, 1) != ESP_OK || b[0] != 0) break;   // корінь має бути порожній
    memset(b, 0, 32);
    memcpy(b, LABEL, 11);
    b[11] = 0x08;   // AM_VOL — мітка тому
    ok = sdmmc_write_sectors(card, b, root, 1) == ESP_OK;
  } while (false);
  heap_caps_free(b);
  return ok;
}

// ---------------------------------------------------------------- задача карти
void PanelSd::setup() {
  this->bb_rtc_ok_ = esp_reset_reason() != ESP_RST_DEEPSLEEP;   // після сну — час лише від HA (див. bb_time_synced)
  // ядро 0 (там екран; ядро 1 — слово й віднімання луни, йому не заважати), пріоритет 1, стек у PSRAM
  if (!this->task_h_.create_pinned(task_, "sd", 8192, this, 1, true, 0)) ESP_LOGE(TAG, "задачу карти не створено");
}

void PanelSd::task_(void *arg) { static_cast<PanelSd *>(arg)->run_(); }

void PanelSd::wait_(uint32_t ms) {   // чекати, але команду («дописати чорну скриньку зараз», «графіки», голос) брати одразу
  for (uint32_t t = 0; t < ms && this->req_.load() == 0 && !this->bb_flush_req_.load() && !this->gr_req_.load() &&
                       !this->vg_req_.load() && this->vs_state_.load() != VS_REQ && !this->ml_req_.load();
       t += 50)
    vTaskDelay(pdMS_TO_TICKS(50));
}

void PanelSd::run_() {
  this->wait_(8000);   // після запуску спершу Wi-Fi, HA, голос
  uint32_t tries = 0, n = 0;
  for (;;) {
    const int rq = this->req_.exchange(0);
    if (rq == REQ_FORMAT) {
      this->format_();
      continue;
    }
    if (!this->mounted()) {
      if (this->mount_()) {
        tries = 0;
        this->check_prepared_();
        // швидкість і чорна скринька — лише на підготовленій: на чужу карту панель сама нічого не пише
        if (this->prepared()) {
          this->drop_old_dirs_();
          this->voice_load_();
          this->marks_load_();
          this->bb_scan_();
          this->measure_(-1, -1);
          this->bb_flush_();
        }
      } else {
        tries++;
      }
      if (this->gr_req_.exchange(false))   // «Графіки» без карти: чому порожньо
        pui::log_state(this->state_.load() == ST_BADFS ? pui::LOG_UNPREP : pui::LOG_NOCARD);
      if (this->vg_req_.exchange(false)) {   // голос без HA: пакет нікуди класти
        ESP_LOGW(TAG, "голос без HA: карти немає — пакет не завантажено");
        this->vg_err_ = -1;
      }
      if (this->vs_state_.load() == VS_REQ) this->vs_state_ = VS_IDLE;
      if (this->ml_req_.exchange(false)) this->media_list_();   // медіатека без карти — «теки немає»
      if (this->mounted()) continue;   // щойно підключилась — одразу далі (графіки, чорна скринька)
      // карти немає — пробувати раз на 10 с першу хвилину, далі раз на 30 с (вставили — побачимо за ≤ 30 с)
      this->wait_(tries < 6 ? 10000 : 30000);
      continue;
    }
    if (rq == REQ_TEST) this->measure_(-1, -1);
    else if (rq == REQ_LS) this->list_();
    else if (rq == REQ_UNPREP) this->unprep_();
    else if (rq == REQ_RM) {   // «sd rm /шлях»: файл чи порожня тека (FatFs теку з вмістом не видаляє); panel/… і корінь — ні
      char rel[160], p[200];
      {
        std::lock_guard<std::mutex> lk(this->vs_mx_);
        snprintf(rel, sizeof rel, "%s", this->vg_dst_);
      }
      if (rel[0] != '/' || rel[1] == 0 || strncmp(rel, "/panel", 6) == 0) {
        ESP_LOGW(TAG, "«sd rm %s» — ні (лише свої файли медіатеки, не panel і не корінь)", rel);
      } else {
        this->path_(p, sizeof p, rel);
        const FRESULT r = f_unlink(p);
        ESP_LOGI(TAG, "«sd rm %s» — %s (FatFs %d)", rel, r == FR_OK ? "прибрано" : "не прибрано", (int) r);
        this->media_mark(rel, "", -1);   // тека книги — і її закладку (якщо була)
      }
    }
    else if (rq == REQ_BBTAIL) {
      this->bb_flush_();   // спершу дописати чергу — щоб у хвості було й щойно додане
      this->bb_tail_();
    }
    // карта є — чи не вийняли (CMD13, мілісекунди)
    if (sdmmc_get_status((sdmmc_card_t *) this->card_) != ESP_OK) {
      ESP_LOGW(TAG, "карту вийняли — відключаю");
      this->unmount_();
      continue;
    }
    if (++n % 12 == 0) {   // вільне місце — раз на хвилину
      uint64_t t = 0, f = 0;
      if (esp_vfs_fat_info(ROOT, &t, &f) == ESP_OK) this->free_mb_ = (uint32_t) (f >> 20);
    }
    if (this->prepared()) this->bb_flush_();   // чорна скринька — що назбиралось
    if (this->gr_req_.exchange(false)) {       // «Графіки» (після дописування — щоб і остання хвилина була)
      if (this->prepared()) this->graph_update_();
      else pui::log_state(pui::LOG_UNPREP);
    }
    // голос без HA: речення — найперше (людина чекає), пакет — коли попросили
    if (this->vs_state_.load() == VS_REQ) {
      if (this->prepared() && this->vp_n_.load() > 0) this->voice_build_();
      else this->vs_state_ = VS_IDLE;
    }
    if (this->vg_req_.exchange(false)) {
      if (this->prepared()) this->voice_fetch_();
      else this->vg_err_ = -1;
    }
    // медіатека: перелік теки (меню чекає) і закладки (не частіше раз на 10 с — книга грає, позиція змінюється щохвилини)
    if (this->ml_req_.exchange(false)) this->media_list_();
    {
      bool save = false;
      {
        std::lock_guard<std::mutex> lk(this->ml_mx_);
        save = this->marks_dirty_ && millis() - this->marks_ms_ > 10000;
      }
      if (save && this->prepared()) this->marks_save_();
    }
    this->wait_(5000);
  }
}

bool PanelSd::mount_() {
  sdmmc_host_t host = host_cfg();
  sdmmc_slot_config_t slot = slot_cfg();
  esp_vfs_fat_mount_config_t mc = {};
  mc.format_if_mount_failed = false;   // панель НІКОЛИ не форматує сама — лише за дією власника (format_)
  mc.max_files = 4;
  mc.allocation_unit_size = 16 * 1024;
  mc.disk_status_check_enable = false;
  sdmmc_card_t *card = nullptr;
  const esp_err_t e = esp_vfs_fat_sdmmc_mount(ROOT, &host, &slot, &mc, &card);
  if (e != ESP_OK) {
    // ESP_FAIL — карта відповідає, але файлової системи FAT немає (exFAT, NTFS, не розмічена);
    // TIMEOUT / NOT_FOUND / INVALID_RESPONSE / CRC — карти немає (чи вставлена не до кінця)
    const bool none = e == ESP_ERR_TIMEOUT || e == ESP_ERR_NOT_FOUND || e == ESP_ERR_INVALID_RESPONSE ||
                      e == ESP_ERR_INVALID_CRC;
    const int st = e == ESP_FAIL ? ST_BADFS : (none ? ST_NONE : ST_ERR);
    if (this->err_.exchange((int) e) != (int) e || this->state_.load() != st)
      ESP_LOGI(TAG, "%s (%s)", st == ST_BADFS ? "карта є, але не FAT — сама не форматую, пропоную підготувати"
                                              : (st == ST_NONE ? "карти немає" : "карта не підключилась"),
               esp_err_to_name(e));
    this->state_ = st;
    if (st == ST_NONE) this->prompted_ = false;   // вийняли — наступну пропонувати знову
    if (st == ST_BADFS && !this->prompted_) {
      this->prompted_ = true;
      this->prompt_kind_ = ST_BADFS;
      this->prompt_seq_++;
    }
    return false;
  }
  this->card_ = card;
  const bool hc = (card->ocr & SD_OCR_SDHC_CAP) != 0;
  snprintf(this->info_, sizeof this->info_, "%.5s, %s, %d біти", card->cid.name, hc ? "SDHC/SDXC" : "SD",
           1 << card->log_bus_width);
  uint64_t t = 0, f = 0;
  if (esp_vfs_fat_info(ROOT, &t, &f) == ESP_OK) {
    this->total_mb_ = (uint32_t) (t >> 20);
    this->free_mb_ = (uint32_t) (f >> 20);
  }
  this->drv_[0] = (char) ('0' + ff_diskio_get_pdrv_card(card));
  this->drv_[1] = ':';
  this->drv_[2] = 0;
  FATFS *fs = nullptr;
  DWORD ncl = 0;
  this->fs_type_ = (f_getfree(this->drv_, &ncl, &fs) == FR_OK && fs != nullptr) ? fs->fs_type : 0;
  this->w_x10_ = 0;
  this->r_x10_ = 0;
  this->test_err_ = 0;
  this->err_ = 0;
  this->state_ = ST_UNPREP;   // чи підготовлена — check_prepared_()
  ESP_LOGI(TAG, "карта підключена: %s, %s; %.1f ГБ, вільно %.1f ГБ; шина %u кГц", this->info_,
           fs_name(this->fs_type_.load()), this->total_mb_ / 1024.0f, this->free_mb_ / 1024.0f,
           (unsigned) card->max_freq_khz);
  return true;
}

void PanelSd::unmount_() {
  if (this->card_ != nullptr) esp_vfs_fat_sdcard_unmount(ROOT, (sdmmc_card_t *) this->card_);
  this->card_ = nullptr;
  this->state_ = ST_NONE;
  this->total_mb_ = 0;
  this->free_mb_ = 0;
  this->prompted_ = false;
}

void PanelSd::path_(char *b, size_t n, const char *rel) const { snprintf(b, n, "%s%s", this->drv_, rel); }

// FatFs: FIL з буфером сектора (FF_MAX_SS = 4096) і FILINFO з довгим іменем — у PSRAM, не на стеку задачі
struct FsWork {
  FIL f;
  FILINFO fi;
  FF_DIR d;
};
static FsWork *fs_work() {
  static FsWork *w = nullptr;
  if (w == nullptr) w = (FsWork *) heap_caps_calloc(1, sizeof(FsWork), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  return w;
}
static bool is_dir(const char *p) {
  FsWork *w = fs_work();
  return w != nullptr && f_stat(p, &w->fi) == FR_OK && (w->fi.fattrib & AM_DIR);
}

// підготовлена — є всі теки панелі; ні — стан «не підготовлена» і (раз на вставлення) пропозиція підготувати
void PanelSd::check_prepared_() {
  char p[96];
  int missing = 0;
  for (const char *d : SYS_DIRS) {
    this->path_(p, sizeof p, d);
    if (!is_dir(p)) missing++;
  }
  for (const char *d : USER_DIRS) {
    this->path_(p, sizeof p, d);
    if (!is_dir(p)) missing++;
  }
  if (missing == 0) {
    this->state_ = ST_OK;
    return;
  }
  this->state_ = ST_UNPREP;
  ESP_LOGI(TAG, "карта не підготовлена для панелі: бракує тек — %d з %d; пропоную підготувати", missing, N_DIRS);
  if (!this->prompted_) {
    this->prompted_ = true;
    this->prompt_kind_ = ST_UNPREP;
    this->prompt_seq_++;
  }
}

void PanelSd::prepare_dirs_() {
  char p[96];
  for (const char *d : SYS_DIRS) {
    this->path_(p, sizeof p, d);
    const FRESULT r = f_mkdir(p);
    if (r != FR_OK && r != FR_EXIST) ESP_LOGW(TAG, "теку %s не створено (FatFs %d)", d, (int) r);
  }
  for (const char *d : USER_DIRS) {
    this->path_(p, sizeof p, d);
    const FRESULT r = f_mkdir(p);
    if (r != FR_OK && r != FR_EXIST) ESP_LOGW(TAG, "теку %s не створено (FatFs %d)", d, (int) r);
  }
  this->write_readme_();
}

void PanelSd::write_readme_() {
  FsWork *w = fs_work();
  char p[64];
  this->path_(p, sizeof p, README);
  if (w != nullptr && f_open(&w->f, p, FA_WRITE | FA_CREATE_ALWAYS) == FR_OK) {
    UINT bw = 0;
    f_write(&w->f, README_TEXT, strlen(README_TEXT), &bw);
    f_close(&w->f);
  }
}

// теки, яких панель більше не створює (18.11: «Проповіді»), — на карті, підготовленій раніше, прибрати, якщо ПОРОЖНІ (теку з
// файлами FatFs не видаляє — FR_DENIED, тож нічого вашого не зникне) і тоді переписати свій опис «ПРО КАРТУ.txt»
void PanelSd::drop_old_dirs_() {
  char p[96];
  for (const char *d : OLD_DIRS) {
    this->path_(p, sizeof p, d);
    if (!is_dir(p)) continue;
    const FRESULT r = f_unlink(p);
    if (r == FR_OK) {
      ESP_LOGI(TAG, "тека %s більше не потрібна — порожню прибрано, опис карти оновлено", d + 1);
      this->write_readme_();
    } else {
      ESP_LOGI(TAG, "тека %s більше не потрібна, але в ній є файли — лишаю (FatFs %d)", d + 1, (int) r);
    }
  }
}

// ---------------------------------------------------------------- хід підготовки
void PanelSd::job_set_(int stage, float pct, const char *line, const char *sub) {
  {
    std::lock_guard<std::mutex> lk(this->job_mx_);
    if (line != nullptr) snprintf(this->job_line_, sizeof this->job_line_, "%s", line);
    if (sub != nullptr) snprintf(this->job_sub_, sizeof this->job_sub_, "%s", sub);
  }
  this->job_x10_ = (uint32_t) lroundf(std::max(0.0f, std::min(100.0f, pct)) * 10.0f);
  this->job_ = stage;
  this->job_seq_++;
}
void PanelSd::job_progress_(float pct, const char *line) { this->job_set_(JOB_RUN, pct, line); }
void PanelSd::job_text(std::string &line, std::string &sub) const {
  std::lock_guard<std::mutex> lk(this->job_mx_);
  line = this->job_line_;
  sub = this->job_sub_;
}

// Т171: підготовка — лише за дією власника (меню «Карта пам'яті» чи вікно-питання): відключити → FAT32 з лічбою ходу →
// мітка PANEL HA → підключити → теки й опис → перевірка запису й читання
void PanelSd::format_() {
  const int64_t t0 = esp_timer_get_time();
  ESP_LOGW(TAG, "підготовка карти за дією власника: форматую, мітка, теки, перевірка");
  this->prompted_ = true;   // що б не вийшло — до наступного вставлення не питати
  this->state_ = ST_FMT;
  this->job_set_(JOB_RUN, 1, "Відключаю карту…", "");
  if (this->card_ != nullptr) esp_vfs_fat_sdcard_unmount(ROOT, (sdmmc_card_t *) this->card_);
  this->card_ = nullptr;
  this->total_mb_ = 0;
  this->free_mb_ = 0;
  this->w_x10_ = 0;
  this->r_x10_ = 0;
  // карта напряму, без файлової системи
  this->job_set_(JOB_RUN, 2, "Перевіряю карту…");
  sdmmc_host_t host = host_cfg();
  sdmmc_slot_config_t slot = slot_cfg();
  static sdmmc_card_t card;   // поза стеком задачі (стек у PSRAM)
  memset(&card, 0, sizeof card);
  BYTE pdrv = 0xFF;
  esp_err_t e = sdmmc_host_init();
  if (e == ESP_OK) e = sdmmc_host_init_slot(host.slot, &slot);
  if (e == ESP_OK) e = sdmmc_card_init(&host, &card);
  if (e == ESP_OK && ff_diskio_get_drive(&pdrv) != ESP_OK) e = ESP_ERR_NO_MEM;
  if (e != ESP_OK) {
    sdmmc_host_deinit();
    this->state_ = ST_NONE;
    char ln[112];
    snprintf(ln, sizeof ln, "Карта не відповідає (%s)", esp_err_to_name(e));
    ESP_LOGE(TAG, "%s", ln);
    this->job_set_(JOB_FAIL, 2, ln);
    return;
  }
  const uint32_t ss = card.csd.sector_size ? card.csd.sector_size : 512, nsec = card.csd.capacity;
  char sub[64], g[16];
  gbs(g, sizeof g, (float) ((uint64_t) nsec * ss >> 20));
  snprintf(sub, sizeof sub, "карта %s ГБ · %.5s", g, card.cid.name);
  // кластер: до 8 ГБ — 16 КБ, до 32 ГБ — 32 КБ, більші — 64 КБ (менше таблиця — швидше форматування й робота)
  const uint64_t bytes = (uint64_t) nsec * ss;
  const uint32_t au = bytes <= (8ULL << 30) ? 16384 : (bytes <= (32ULL << 30) ? 32768 : 65536);
  const uint32_t pau = au / ss, ncl = nsec / pau;
  const bool f32 = ncl > 65525;   // менше кластерів — f_mkfs сам зробить FAT16 (малі карти)
  // скільки секторів запише f_mkfs: дві таблиці FAT, корінь, завантажувальні й службові
  s_fexpect = f32 ? 2 * ((ncl * 4 + 8 + ss - 1) / ss) + pau + 5 : 2 * ((ncl * 2 + 4 + ss - 1) / ss) + 32 + 2;
  s_fdone = 0;
  s_fc = &card;
  s_fself = this;
  this->job_set_(JOB_RUN, 5, "Форматую…", sub);
  ff_diskio_register(pdrv, &s_count_impl);
  static constexpr UINT WORK = 32 * 1024;   // 64 сектори за запис
  void *work = heap_caps_malloc(WORK, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  char drv[3] = {(char) ('0' + pdrv), ':', 0};
  // дані — з межі 4 МБ (як у SD Formatter: запис кластерами без перетину сторінок флешу); лише для FAT32
  const MKFS_PARM opt = {(BYTE) FM_ANY, 2, f32 ? 8192u : 0u, 0, au};
  const FRESULT r = work != nullptr ? f_mkfs(drv, &opt, work, WORK) : FR_NOT_ENOUGH_CORE;
  heap_caps_free(work);
  s_fself = nullptr;
  bool lbl = false;
  if (r == FR_OK) {
    this->job_set_(JOB_RUN, 80, "Ставлю мітку PANEL HA…");
    lbl = label_raw(&card);
  }
  ff_diskio_unregister(pdrv);
  sdmmc_host_deinit();
  ESP_LOGI(TAG, "f_mkfs: %d; записано %u секторів (очікував %u); кластер %u КБ; мітка %s", (int) r, (unsigned) s_fdone,
           (unsigned) s_fexpect, (unsigned) (au / 1024), lbl ? "так" : "ні");
  if (r != FR_OK) {
    this->state_ = ST_NONE;   // задача далі сама спробує підключити (і покаже, що на карті)
    char ln[112];
    snprintf(ln, sizeof ln, "Не вдалося відформатувати (код FatFs %d)", (int) r);
    this->job_set_(JOB_FAIL, this->job_pct(), ln);
    return;
  }
  // підключити як завжди — і теки
  this->job_set_(JOB_RUN, 82, "Підключаю й створюю теки…");
  if (!this->mount_()) {
    this->job_set_(JOB_FAIL, 82, "Після форматування карта не підключилась");
    return;
  }
  this->prepare_dirs_();
  this->check_prepared_();   // теки на місці — «підготовлена»
  this->bb_scan_();          // чорна скринька — з чистого аркуша
  if (!this->prepared()) {
    this->job_set_(JOB_FAIL, 85, "Не вдалося створити теки");
    return;
  }
  const bool speed = this->measure_(85, 99);
  uint64_t t = 0, f = 0;
  if (esp_vfs_fat_info(ROOT, &t, &f) == ESP_OK) {
    this->total_mb_ = (uint32_t) (t >> 20);
    this->free_mb_ = (uint32_t) (f >> 20);
  }
  char ln[112], fr[16];
  gbs(fr, sizeof fr, (float) this->free_mb_.load());
  if (speed) {
    snprintf(ln, sizeof ln, "Готово за %u с: %s, вільно %s ГБ", (unsigned) ((esp_timer_get_time() - t0) / 1000000),
             fs_name(this->fs_type_.load()), fr);
    this->job_set_(JOB_DONE, 100, ln);
    ESP_LOGI(TAG, "карту підготовано: %s", ln);
  } else {
    snprintf(ln, sizeof ln, "Перевірка запису не пройшла (FatFs %d)", this->test_err_.load());
    this->job_set_(JOB_FAIL, 99, ln);
  }
}

// швидкість: 2 МБ записати й прочитати шматками по 32 КБ з PSRAM (як і буде в роботі), файл одразу стерти.
// p0 ≥ 0 — підготовка: хід p0…p1 (запис — перша половина, читання — друга)
bool PanelSd::measure_(float p0, float p1) {
  static constexpr size_t CH = 32 * 1024, TOT = 2 * 1024 * 1024;
  const bool job = p0 >= 0;
  const float pm = (p0 + p1) / 2;
  uint8_t *buf = (uint8_t *) heap_caps_malloc(CH, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (buf == nullptr) {
    this->test_err_ = -3;
    return false;
  }
  for (size_t i = 0; i < CH; i++) buf[i] = (uint8_t) (i * 7);
  FsWork *wk = fs_work();
  if (wk == nullptr) {
    heap_caps_free(buf);
    this->test_err_ = -3;
    return false;
  }
  char fn[64], pd[64];
  this->path_(fn, sizeof fn, SPEED_TMP);
  this->path_(pd, sizeof pd, PANEL);
  this->test_err_ = 0;
  f_mkdir(pd);   // на підготовленій — уже є (FR_EXIST); «sd test» на непідготовленій — створить лише panel
  if (job) this->job_set_(JOB_RUN, p0, "Перевіряю запис…");
  FRESULT r = f_open(&wk->f, fn, FA_WRITE | FA_CREATE_ALWAYS);
  if (r != FR_OK) {
    this->test_err_ = (int) r;
    ESP_LOGW(TAG, "перевірка швидкості: файл не створено (FatFs %d)", (int) r);
    heap_caps_free(buf);
    return false;
  }
  int64_t t0 = esp_timer_get_time();
  size_t n = 0;
  while (n < TOT) {
    UINT bw = 0;
    r = f_write(&wk->f, buf, CH, &bw);
    if (r != FR_OK || bw != CH) {
      this->test_err_ = r != FR_OK ? (int) r : 100;   // 100 — карта повна
      ESP_LOGW(TAG, "перевірка швидкості: записано %u з %u Б (FatFs %d)", (unsigned) (n + bw), (unsigned) TOT, (int) r);
      break;
    }
    n += CH;
    if (job) this->job_progress_(p0 + (pm - p0) * n / TOT, "Перевіряю запис…");
  }
  f_sync(&wk->f);
  f_close(&wk->f);
  int64_t t1 = esp_timer_get_time();
  ESP_LOGI(TAG, "перевірка швидкості: записано %u Б за %.2f с", (unsigned) n, (t1 - t0) / 1e6f);
  if (n == TOT && t1 > t0)
    this->w_x10_ = std::max<uint32_t>(1, (uint32_t) lroundf((float) TOT / ((t1 - t0) / 1e6f) / 1e5f));
  r = f_open(&wk->f, fn, FA_READ);
  if (r == FR_OK) {
    t0 = esp_timer_get_time();
    size_t m = 0;
    for (;;) {
      UINT br = 0;
      if (f_read(&wk->f, buf, CH, &br) != FR_OK || br == 0) break;
      m += br;
      if (job) this->job_progress_(pm + (p1 - pm) * m / TOT, "Перевіряю читання…");
    }
    f_close(&wk->f);
    t1 = esp_timer_get_time();
    ESP_LOGI(TAG, "перевірка швидкості: прочитано %u Б за %.2f с", (unsigned) m, (t1 - t0) / 1e6f);
    if (m == TOT && t1 > t0)
      this->r_x10_ = std::max<uint32_t>(1, (uint32_t) lroundf((float) TOT / ((t1 - t0) / 1e6f) / 1e5f));
  } else {
    ESP_LOGW(TAG, "перевірка швидкості: файл не відкрився на читання (FatFs %d)", (int) r);
  }
  r = f_unlink(fn);
  if (r != FR_OK) ESP_LOGW(TAG, "перевірка швидкості: файл не стерто (FatFs %d)", (int) r);
  heap_caps_free(buf);
  ESP_LOGI(TAG, "швидкість карти: запис %.1f МБ/с, читання %.1f МБ/с", this->write_mbs(), this->read_mbs());
  return this->test_err_.load() == 0 && n == TOT;
}

// корінь карти — у журнал (перевірка читання): скільки тек і файлів, обсяг файлів; імен не виводить (на карті — дані
// власника)
void PanelSd::list_() {
  FsWork *w = fs_work();
  char p[8];
  this->path_(p, sizeof p, "/");
  FRESULT r = w != nullptr ? f_opendir(&w->d, p) : FR_NOT_ENOUGH_CORE;
  if (r != FR_OK) {
    ESP_LOGW(TAG, "корінь карти не відкрився (FatFs %d)", (int) r);
    return;
  }
  int nd = 0, nf = 0, panel = 0;
  uint64_t bytes = 0;
  while (f_readdir(&w->d, &w->fi) == FR_OK && w->fi.fname[0] != 0) {
    if (w->fi.fattrib & AM_DIR) {
      nd++;
      if (strcmp(w->fi.fname, "panel") == 0) panel = 1;
    } else {
      nf++;
      bytes += w->fi.fsize;
    }
  }
  f_closedir(&w->d);
  ESP_LOGI(TAG, "корінь карти читається: тек %d, файлів %d (%.1f МБ); теки panel %s", nd, nf, bytes / 1048576.0,
           panel ? "є" : "немає");
}

// консоль «sd unprep» (18.11, власник: «Да, проверим» — кнопку «Підготувати» у вікні на цій карті): прибрати порожню
// службову теку panel/cache і перевірити підготовку знову — стан «не підготовлена» і нова пропозиція (вікно-питання)
void PanelSd::unprep_() {
  char p[64];
  this->path_(p, sizeof p, "/panel/cache");
  const FRESULT r = f_unlink(p);   // тека з вмістом — FR_DENIED, нічого не видаляється
  ESP_LOGW(TAG, "«sd unprep»: тека panel/cache %s (FatFs %d); вільно %u МБ з %u — перевіряю підготовку знову",
           r == FR_OK ? "прибрана" : "НЕ прибрана", (int) r, (unsigned) this->free_mb_.load(),
           (unsigned) this->total_mb_.load());
  this->prompted_ = false;   // для перевірки — пропонувати знову
  this->check_prepared_();
}

// ---------------------------------------------------------------- чорна скринька (Т170, крок 2)
static const char *const BB_HEAD =
    "\xEF\xBB\xBF"
    "час;подія;світло;мережа В;BMS В;заряд %;струм А;потужність Вт;комірка мін В;комірка макс В;темп. °C;"
    "навантаження Вт;HA;BMS;панель %\r\n";
static constexpr time_t BB_TIME_OK = 1735689600;   // 2025-01-01: раніше — годинник ще не виставлено

// копія з обрізанням лише по межі літери UTF-8 (18.11: snprintf у 40 байтах обірвав «дотику» посеред «и» — у файлі
// зламаний байт, Excel показав би сміття)
static void utf8_copy(char *dst, size_t n, const char *src) {
  size_t len = strlen(src);
  if (len >= n) {
    len = n - 1;
    while (len > 0 && ((unsigned char) src[len] & 0xC0) == 0x80) len--;   // src[len] — продовження літери: різати перед нею
  }
  memcpy(dst, src, len);
  dst[len] = 0;
}

// час годиться для записів: виставлений і (після виходу з глибокого сну) уже звірений з HA. Після сну HA може й не бути
// (блекаут без інтернету — саме тоді записи найпотрібніші): за 10 хв без HA — годинник панелі (до ±5 % часу сну), з
// позначкою у файлі (bb_flush_), ніж губити рядки
static constexpr uint32_t BB_WAIT_HA_MS = 10 * 60 * 1000;
bool PanelSd::bb_time_ok_() const {
  if (::time(nullptr) < BB_TIME_OK) return false;
  return this->bb_synced_.load() || this->bb_rtc_ok_ || millis() > BB_WAIT_HA_MS;
}

void PanelSd::bb_add(const char *event, const char *data) {
  if (!this->bb_on_.load()) return;
  std::lock_guard<std::mutex> lk(this->bb_mx_);
  if (this->bb_q_ == nullptr) {   // при першому рядку (бувають ще до setup — подія запуску)
    this->bb_q_ = (BbLine *) heap_caps_calloc(BB_CAP, sizeof(BbLine), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (this->bb_q_ == nullptr) return;
  }
  if (this->bb_n_ == BB_CAP) {   // повна (довго без карти чи без часу) — найстаріший геть, лічимо
    this->bb_head_ = (this->bb_head_ + 1) % BB_CAP;
    this->bb_n_--;
    this->bb_lost_++;
  }
  BbLine &l = this->bb_q_[(this->bb_head_ + this->bb_n_) % BB_CAP];
  l.seq = ++this->bb_seq_;
  l.ms = millis();
  utf8_copy(l.ev, sizeof l.ev, event != nullptr ? event : "");
  utf8_copy(l.data, sizeof l.data, data != nullptr ? data : "");
  for (char *p = l.ev; *p; p++)   // «;» і переводи рядка в події розірвали б стовпці
    if (*p == ';' || *p == '\r' || *p == '\n') *p = ',';
  if (l.ev[0])   // у події подробиці йдуть у той самий стовпець
    for (char *p = l.data; *p; p++)
      if (*p == ';' || *p == '\r' || *p == '\n') *p = ',';
  this->bb_n_++;
}

int PanelSd::bb_pending() {
  std::lock_guard<std::mutex> lk(this->bb_mx_);
  return this->bb_n_;
}

bool PanelSd::bb_sync(uint32_t timeout_ms) {
  if (this->bb_pending() == 0) return true;
  if (!this->prepared() || !this->bb_time_ok_()) return false;   // нікуди чи ще без часу — не чекати марно
  this->bb_flush_req_ = true;
  const uint32_t t0 = millis();
  while (millis() - t0 < timeout_ms) {
    vTaskDelay(pdMS_TO_TICKS(20));
    if (this->bb_pending() == 0) return true;
  }
  return false;
}

// скільки днів записано (файлів .csv у /panel/logs)
void PanelSd::bb_scan_() {
  FsWork *w = fs_work();
  char p[48];
  this->path_(p, sizeof p, "/panel/logs");
  int n = 0;
  if (w != nullptr && f_opendir(&w->d, p) == FR_OK) {
    while (f_readdir(&w->d, &w->fi) == FR_OK && w->fi.fname[0] != 0)
      if (!(w->fi.fattrib & AM_DIR) && strstr(w->fi.fname, ".csv") != nullptr) n++;
    f_closedir(&w->d);
  }
  this->bb_days_ = n;
}

void PanelSd::bb_query(const char *arg) {
  {
    std::lock_guard<std::mutex> lk(this->bb_mx_);
    snprintf(this->bb_arg_, sizeof this->bb_arg_, "%s", arg != nullptr ? arg : "");
  }
  this->request(REQ_BBTAIL);
}

// консоль «sd bb [РРРР-ММ-ДД] [ГГ:ХХ | події]»: стан і рядки файлу дня — у журнал. По рядку з паузою 40 мс: журнал інших
// задач ESPHome — кільце в пам'яті, яке головний цикл віддає в мережу; 20 рядків одним духом (18.11) — половина губилась
void PanelSd::bb_tail_() {
  char arg[40];
  int q;
  {
    std::lock_guard<std::mutex> lk(this->bb_mx_);
    snprintf(arg, sizeof arg, "%s", this->bb_arg_);
    this->bb_arg_[0] = 0;
    q = this->bb_n_;
  }
  ESP_LOGI(TAG, "чорна скринька: %s; днів %d; у черзі %d; помилка %d; час %s", this->bb_on_.load() ? "увімкнена" : "вимкнена",
           this->bb_days_.load(), q, this->bb_err_.load(),
           this->bb_time_ok_() ? "є" : (this->bb_rtc_ok_ ? "ще не виставлено" : "після сну — чекає HA"));
  FsWork *w = fs_work();
  if (w == nullptr || !this->prepared()) return;
  const char *a = arg;
  while (*a == ' ') a++;
  char day[16] = "";
  if (strlen(a) >= 10 && a[4] == '-' && a[7] == '-') {   // свій день
    memcpy(day, a, 10);
    day[10] = 0;
    a += 10;
    while (*a == ' ') a++;
  } else {
    const time_t now = ::time(nullptr);
    if (now < BB_TIME_OK) {
      ESP_LOGI(TAG, "чорна скринька: годинник ще не виставлено — вкажіть день: sd bb РРРР-ММ-ДД …");
      return;
    }
    struct tm tm {};
    localtime_r(&now, &tm);
    strftime(day, sizeof day, "%Y-%m-%d", &tm);
  }
  const bool events = strncmp(a, "події", strlen("події")) == 0 || strcmp(a, "ev") == 0;
  int from = -1, hh = 0, mm = 0;
  if (!events && sscanf(a, "%d:%d", &hh, &mm) == 2 && hh >= 0 && hh < 24 && mm >= 0 && mm < 60) from = hh * 60 + mm;
  const bool tail = !events && from < 0;
  char p[64];
  snprintf(p, sizeof p, "%s/panel/logs/%s.csv", this->drv_, day);
  if (f_open(&w->f, p, FA_READ) != FR_OK) {
    ESP_LOGI(TAG, "чорна скринька: файлу %s.csv немає", day);
    return;
  }
  const FSIZE_t sz = f_size(&w->f);
  const FSIZE_t pos = (tail && sz > 1500) ? sz - 1500 : 0;
  if (pos > 0) f_lseek(&w->f, pos);
  ESP_LOGI(TAG, "чорна скринька: %s.csv, %u Б; %s:", day, (unsigned) sz,
           events ? "події дня" : (tail ? "останні рядки" : "від заданого часу"));
  // читання по 512 Б: буфер у PSRAM, тож драйвер карти бере для кожного читання проміжний з внутрішньої пам'яті — малий
  static char *buf = nullptr, *ln = nullptr;
  if (buf == nullptr) buf = (char *) heap_caps_malloc(512, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (ln == nullptr) ln = (char *) heap_caps_malloc(320, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (buf == nullptr || ln == nullptr) {
    f_close(&w->f);
    return;
  }
  const int limit = events ? 80 : 25;
  int ll = 0, shown = 0, more = 0;
  bool skip = pos > 0, started = false;   // хвіст: перший рядок обрізаний — пропустити
  UINT br = 0;
  while (more == 0 && f_read(&w->f, buf, 512, &br) == FR_OK && br > 0) {
    for (UINT i = 0; i < br && more == 0; i++) {
      const char c = buf[i];
      if (c != '\n') {
        if (c != '\r' && ll < 319) ln[ll++] = c;
        continue;
      }
      ln[ll] = 0;
      const int len = ll;
      ll = 0;
      if (skip) {
        skip = false;
        continue;
      }
      // рядок записів: «ГГ:ХХ:СС;подія;…» (заголовок і порожні — ні)
      const bool rec = len >= 9 && isdigit((unsigned char) ln[0]) && isdigit((unsigned char) ln[1]) && ln[2] == ':' &&
                       ln[8] == ';';
      bool show = true;   // хвіст — усе
      if (events) {
        show = rec && ln[9] != ';' && ln[9] != 0;   // подія — стовпець «подія» не порожній
      } else if (from >= 0) {
        if (!started && rec && ((ln[0] - '0') * 10 + (ln[1] - '0')) * 60 + (ln[3] - '0') * 10 + (ln[4] - '0') >= from)
          started = true;
        show = started;
      }
      if (!show) continue;
      if (shown == limit) {
        more = 1;
        break;
      }
      ESP_LOGI(TAG, "  %s", ln);
      shown++;
      vTaskDelay(pdMS_TO_TICKS(40));
    }
  }
  f_close(&w->f);
  if (more) ESP_LOGI(TAG, "  … далі ще є (показано %d)", shown);
  ESP_LOGI(TAG, "чорна скринька: кінець виводу (%d рядків)", shown);
}

// черга → файли днів (задача карти): копія порції під замком, запис без нього; з черги геть — лише записане (за номером)
void PanelSd::bb_flush_() {
  this->bb_flush_req_ = false;
  if (!this->prepared()) return;
  const time_t now = ::time(nullptr);
  if (!this->bb_time_ok_()) return;   // часу ще немає (до синхронізації з HA; після сну — до першого часу від HA) — чекають
  if (!this->bb_rtc_ok_ && !this->bb_synced_.load() && !this->bb_rtc_noted_) {   // після сну 10 хв без HA — сказати у файлі
    this->bb_rtc_noted_ = true;
    this->bb_add("час — з годинника панелі", "після сну 10 хв без HA, може відхилятись до ±5 % від тривалості сну");
  }
  FsWork *w = fs_work();
  static BbLine *batch = nullptr;
  if (batch == nullptr) batch = (BbLine *) heap_caps_malloc(sizeof(BbLine) * 64, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (w == nullptr || batch == nullptr) return;
  for (int round = 0; round < 12; round++) {   // до 768 рядків за раз (черга — до 600)
    int n = 0;
    uint32_t lost = 0;
    {
      std::lock_guard<std::mutex> lk(this->bb_mx_);
      if (this->bb_q_ == nullptr || this->bb_n_ == 0) return;
      n = std::min(this->bb_n_, 64);
      for (int i = 0; i < n; i++) batch[i] = this->bb_q_[(this->bb_head_ + i) % BB_CAP];
      lost = this->bb_lost_;
      this->bb_lost_ = 0;
    }
    const uint32_t ms_now = millis();
    char day_open[16] = "", p[64], ln[288];
    bool open = false, ok = true;
    uint32_t done = 0;
    FRESULT r = FR_OK;
    for (int i = 0; i < n; i++) {
      const BbLine &l = batch[i];
      const time_t t = now - (time_t) ((uint32_t) (ms_now - l.ms) / 1000u);   // справжній час рядка (і запізнілого)
      struct tm tm {};
      localtime_r(&t, &tm);
      char day[16];
      strftime(day, sizeof day, "%Y-%m-%d", &tm);
      if (!open || strcmp(day, day_open) != 0) {   // новий день — свій файл
        if (open) f_close(&w->f);
        open = false;
        snprintf(p, sizeof p, "%s/panel/logs/%s.csv", this->drv_, day);
        r = f_open(&w->f, p, FA_WRITE | FA_OPEN_APPEND);
        if (r != FR_OK) {
          ok = false;
          break;
        }
        open = true;
        snprintf(day_open, sizeof day_open, "%s", day);
        if (f_size(&w->f) == 0) {   // новий файл — заголовок
          UINT bw = 0;
          f_write(&w->f, BB_HEAD, strlen(BB_HEAD), &bw);
          const int d = this->bb_days_.load();
          this->bb_days_ = d < 0 ? 1 : d + 1;
        }
      }
      int k;
      if (lost != 0) {   // черга переповнювалась — сказати про це в самому файлі
        k = snprintf(ln, sizeof ln, "%02d:%02d:%02d;втрачено рядків: %u (довго не було карти чи часу)\r\n", tm.tm_hour,
                     tm.tm_min, tm.tm_sec, (unsigned) lost);
        UINT bw = 0;
        f_write(&w->f, ln, (UINT) k, &bw);
        lost = 0;
      }
      if (l.ev[0])   // подія: «час;подія: подробиці»
        k = snprintf(ln, sizeof ln, "%02d:%02d:%02d;%s%s%s\r\n", tm.tm_hour, tm.tm_min, tm.tm_sec, l.ev, l.data[0] ? ": " : "",
                     l.data);
      else   // щохвилинний: «час;;стовпці»
        k = snprintf(ln, sizeof ln, "%02d:%02d:%02d;;%s\r\n", tm.tm_hour, tm.tm_min, tm.tm_sec, l.data);
      if (k >= (int) sizeof ln) k = sizeof ln - 1;
      UINT bw = 0;
      r = f_write(&w->f, ln, (UINT) k, &bw);
      if (r != FR_OK || bw != (UINT) k) {
        ok = false;
        break;
      }
      done = l.seq;
      this->bb_last_t_ = (uint32_t) t;
    }
    if (open) f_close(&w->f);   // закрити щоразу: запис на карті цілий, навіть якщо зараз зникне живлення
    if (done != 0) {
      std::lock_guard<std::mutex> lk(this->bb_mx_);
      while (this->bb_n_ > 0 && (int32_t) (this->bb_q_[this->bb_head_].seq - done) <= 0) {
        this->bb_head_ = (this->bb_head_ + 1) % BB_CAP;
        this->bb_n_--;
      }
    }
    if (!ok) {
      if (this->bb_err_.exchange((int) (r ? r : 100)) == 0) ESP_LOGW(TAG, "чорна скринька: запис не вдався (FatFs %d)", (int) r);
      return;
    }
    if (this->bb_err_.exchange(0) != 0) ESP_LOGI(TAG, "чорна скринька: запис знову йде");
    if (n < 64) return;
  }
}

// ---------------------------------------------------------------- «Графіки» (18.11, Т170 крок 3)
// Дні — з файлів чорної скриньки: щохвилинні рядки → відрізки по 10 хв (світло було / ні) і години (заряд, мережа,
// енергія батареї). Кеш на 31 день у PSRAM; кожен файл дочитується з місця, де спинились (сьогоднішній росте щохвилини),
// минулий день після 00:10 і дочитаний до кінця більше не відкривається. Події й заголовок пропускаються.
struct GrDay {
  uint32_t key;     // РРРРММДД
  uint32_t off;     // скільки байтів файлу розібрано (до кінця останнього цілого рядка)
  uint8_t fin;      // минулий день дочитано — не відкривати
  float ein[24], eout[24];
  pui::LogDay o;
};
static GrDay *s_gr = nullptr, *s_gr_tmp = nullptr;
static pui::LogDay *s_gr_out = nullptr;

static float gr_num(const char *s) {   // «-65», «25,01»
  char b[16];
  size_t i = 0;
  for (; s[i] && i < sizeof b - 1; i++) b[i] = s[i] == ',' ? '.' : s[i];
  b[i] = 0;
  return strtof(b, nullptr);
}

// щохвилинний рядок «ГГ:ХХ:СС;;світло;мережа В;BMS В;заряд %;струм А;потужність Вт;…» → у день (рядок ріжеться на місці)
static void gr_line(GrDay &d, char *ln, int len) {
  if (len < 12 || !isdigit((unsigned char) ln[0]) || !isdigit((unsigned char) ln[1]) || ln[2] != ':' || ln[8] != ';' ||
      ln[9] != ';')
    return;
  const int hh = (ln[0] - '0') * 10 + (ln[1] - '0'), mm = (ln[3] - '0') * 10 + (ln[4] - '0');
  if (hh > 23 || mm > 59) return;
  char *f[13];
  int nf = 0;
  f[nf++] = ln + 10;
  for (char *q = ln + 10; *q && nf < 13; q++)
    if (*q == ';') {
      *q = 0;
      f[nf++] = q + 1;
    }
  if (nf < 6) return;
  pui::LogDay &o = d.o;
  o.has = 1;
  const int k = (hh * 60 + mm) / 10;
  const bool g1 = f[0][0] == '1', g0 = f[0][0] == '0';
  if (g1 && o.on[k] < 10) o.on[k]++;
  else if (g0 && o.off[k] < 10) o.off[k]++;
  pui::LogHour &h = o.h[hh];
  if (f[3][0]) {   // заряд BMS
    int s = atoi(f[3]);
    s = s < 0 ? 0 : (s > 100 ? 100 : s);
    if (h.s_min == 255 || s < h.s_min) h.s_min = (uint8_t) s;
    if (h.s_max == 255 || s > h.s_max) h.s_max = (uint8_t) s;
    h.s_last = (uint8_t) s;
  }
  if (g1 && f[1][0]) {   // напруга мережі — лише коли світло є
    const int v = atoi(f[1]);
    if (v > 50 && v < 400) {
      if (h.v_min == 0 || v < h.v_min) h.v_min = (uint16_t) v;
      if (v > h.v_max) h.v_max = (uint16_t) v;
      if (v < 207 && h.lo < 60) h.lo++;
      if (v > 253 && h.hi < 60) h.hi++;
    }
  }
  if (f[5][0]) {   // середня потужність батареї за хвилину, Вт: + заряд, − розряд → Вт·год
    const float p = gr_num(f[5]);
    if (p > 0) d.ein[hh] += p / 60.0f;
    else d.eout[hh] += -p / 60.0f;
  }
}

void PanelSd::graph_parse_(void *day) {
  GrDay &d = *(GrDay *) day;
  FsWork *w = fs_work();
  static char *buf = nullptr, *ln = nullptr;
  if (buf == nullptr) buf = (char *) heap_caps_malloc(512, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (ln == nullptr) ln = (char *) heap_caps_malloc(320, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (w == nullptr || buf == nullptr || ln == nullptr) return;
  char p[64];
  snprintf(p, sizeof p, "%s/panel/logs/%04u-%02u-%02u.csv", this->drv_, (unsigned) d.o.y, (unsigned) d.o.mo, (unsigned) d.o.d);
  if (f_open(&w->f, p, FA_READ) != FR_OK) return;   // файлу немає — день без записів
  const FSIZE_t sz = f_size(&w->f);
  if (sz <= d.off) {
    f_close(&w->f);
    return;
  }
  if (d.off > 0) f_lseek(&w->f, d.off);
  uint32_t pos = d.off, line0 = d.off;
  int ll = 0;
  UINT br = 0;
  while (f_read(&w->f, buf, 512, &br) == FR_OK && br > 0) {
    for (UINT i = 0; i < br; i++) {
      const char c = buf[i];
      pos++;
      if (c != '\n') {
        if (c != '\r' && ll < 319) ln[ll++] = c;
        continue;
      }
      ln[ll] = 0;
      gr_line(d, ln, ll);
      ll = 0;
      line0 = pos;
    }
  }
  f_close(&w->f);
  d.off = line0;   // недописаний рядок — наступного разу
}

void PanelSd::graph_update_() {
  if (!this->bb_time_ok_()) {
    pui::log_state(pui::LOG_NOTIME);
    return;
  }
  if (s_gr == nullptr) s_gr = (GrDay *) heap_caps_calloc(pui::LOG_DAYS, sizeof(GrDay), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (s_gr_tmp == nullptr) s_gr_tmp = (GrDay *) heap_caps_calloc(pui::LOG_DAYS, sizeof(GrDay), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (s_gr_out == nullptr)
    s_gr_out = (pui::LogDay *) heap_caps_calloc(pui::LOG_DAYS, sizeof(pui::LogDay), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (s_gr == nullptr || s_gr_tmp == nullptr || s_gr_out == nullptr) return;
  pui::log_state(pui::LOG_READING);   // поверх готових даних «читаю» не показується (pui)
  const int64_t t0 = esp_timer_get_time();
  const time_t now = ::time(nullptr);
  struct tm tn {};
  localtime_r(&now, &tn);
  // вікно днів: сьогодні − 30 … сьогодні; що вже є в кеші — переноситься, нове — порожнє
  for (int i = 0; i < pui::LOG_DAYS; i++) {
    struct tm t = tn;
    t.tm_mday -= pui::LOG_DAYS - 1 - i;
    t.tm_hour = 12;
    t.tm_min = t.tm_sec = 0;
    t.tm_isdst = -1;
    mktime(&t);   // нормалізує (кінці місяців)
    const uint32_t key = (uint32_t) (t.tm_year + 1900) * 10000u + (uint32_t) (t.tm_mon + 1) * 100u + (uint32_t) t.tm_mday;
    GrDay &dst = s_gr_tmp[i];
    bool found = false;
    for (int j = 0; j < pui::LOG_DAYS && !found; j++)
      if (s_gr[j].key == key) {
        dst = s_gr[j];
        found = true;
      }
    if (!found) {
      dst = GrDay{};   // нулі, а в o — свої «немає даних» (255)
      dst.key = key;
      dst.o.y = (uint16_t) (t.tm_year + 1900);
      dst.o.mo = (uint8_t) (t.tm_mon + 1);
      dst.o.d = (uint8_t) t.tm_mday;
      dst.o.wd = (uint8_t) t.tm_wday;
    }
  }
  memcpy(s_gr, s_gr_tmp, sizeof(GrDay) * pui::LOG_DAYS);
  // дочитати нове; минулий день після 00:10 (запізнілі рядки черги вже дописані) — остаточний
  const bool past_final = tn.tm_hour > 0 || tn.tm_min >= 10;
  int opened = 0;
  for (int i = 0; i < pui::LOG_DAYS; i++) {
    GrDay &d = s_gr[i];
    if (d.fin) continue;
    this->graph_parse_(&d);
    opened++;
    if (i < pui::LOG_DAYS - 1 && past_final) d.fin = 1;
  }
  for (int i = 0; i < pui::LOG_DAYS; i++) {
    s_gr_out[i] = s_gr[i].o;
    for (int h = 0; h < 24; h++) {
      s_gr_out[i].h[h].e_in = (uint16_t) std::min(65535L, lroundf(s_gr[i].ein[h]));
      s_gr_out[i].h[h].e_out = (uint16_t) std::min(65535L, lroundf(s_gr[i].eout[h]));
    }
  }
  pui::log_data(s_gr_out, pui::LOG_DAYS, pui::LOG_READY);
  const unsigned ms = (unsigned) ((esp_timer_get_time() - t0) / 1000);
  if (opened > 1) ESP_LOGI(TAG, "графіки: %d днів дочитано за %u мс", opened, ms);   // перший раз (далі — лише сьогодні)
  else ESP_LOGD(TAG, "графіки: дочитано за %u мс", ms);
}

// ---------------------------------------------------------------- голос без HA (18.11, Т170 крок 4)
// як у tools/voice_pack.py (зразки — так само); 110 мс між шматками звучали окремими реченнями — 40 злитніше
static constexpr uint32_t VOICE_GAP_MS = 40, VOICE_SENT_MS = 380;

void PanelSd::voice_get(const char *url) {
  {
    std::lock_guard<std::mutex> lk(this->vs_mx_);
    snprintf(this->vg_url_, sizeof this->vg_url_, "%s", url != nullptr ? url : "");
    this->vg_dst_[0] = 0;   // пакет голосу
  }
  this->vg_req_ = true;
}

void PanelSd::card_rm(const char *path) {
  {
    std::lock_guard<std::mutex> lk(this->vs_mx_);
    snprintf(this->vg_dst_, sizeof this->vg_dst_, "%s", path != nullptr ? path : "");
  }
  this->request(REQ_RM);
}

void PanelSd::card_get(const char *url, const char *path) {
  {
    std::lock_guard<std::mutex> lk(this->vs_mx_);
    snprintf(this->vg_url_, sizeof this->vg_url_, "%s", url != nullptr ? url : "");
    snprintf(this->vg_dst_, sizeof this->vg_dst_, "%s", path != nullptr ? path : "");
  }
  this->vg_req_ = true;
}

bool PanelSd::voice_say(const char *keys) {
  if (keys == nullptr || !keys[0] || this->vp_n_.load() == 0) return false;
  int expected = VS_IDLE;
  {
    std::lock_guard<std::mutex> lk(this->vs_mx_);
    if (this->vs_state_.load() != VS_IDLE) return false;
    snprintf(this->vs_keys_, sizeof this->vs_keys_, "%s", keys);
  }
  return this->vs_state_.compare_exchange_strong(expected, VS_REQ);
}

const uint8_t *PanelSd::voice_wav(size_t &len) {
  int expected = VS_READY;
  if (!this->vs_state_.compare_exchange_strong(expected, VS_PLAY)) return nullptr;
  len = this->vs_len_;
  return this->vs_buf_;
}

bool PanelSd::voice_has(const char *key) const {
  std::lock_guard<std::mutex> lk(this->vs_mx_);
  for (int i = 0; i < this->vp_n_.load(); i++)
    if (strncmp(this->vp_[i].key, key, sizeof this->vp_[i].key) == 0) return true;
  return false;
}

std::string PanelSd::voice_status() const {
  char b[64];
  const int pct = this->vg_pct_.load(), n = this->vp_n_.load(), e = this->vg_err_.load();
  if (pct >= 0) snprintf(b, sizeof b, "завантажую пакет %d %%", pct);
  else if (n > 0) snprintf(b, sizeof b, "%d фраз на карті", n);
  else if (e != 0) snprintf(b, sizeof b, "пакет не завантажено (%d)", e);
  else snprintf(b, sizeof b, "пакета фраз немає");
  return b;
}

// покажчик пакета: заголовок і записи (ключ, зсув, довжина) — у PSRAM; звук читається з карти, коли складаємо речення
void PanelSd::voice_load_() {
  FsWork *w = fs_work();
  char p[64];
  this->path_(p, sizeof p, "/panel/voice/voice.pvp");
  if (w == nullptr || f_open(&w->f, p, FA_READ) != FR_OK) {
    std::lock_guard<std::mutex> lk(this->vs_mx_);
    this->vp_n_ = 0;
    return;
  }
  uint8_t h[12];
  UINT br = 0;
  const FSIZE_t sz = f_size(&w->f);
  uint32_t n = 0, rate = 0;
  if (f_read(&w->f, h, sizeof h, &br) == FR_OK && br == sizeof h && memcmp(h, "PVP1", 4) == 0) {
    memcpy(&n, h + 4, 4);
    memcpy(&rate, h + 8, 4);
  }
  if (n == 0 || n > 4000 || rate < 8000 || rate > 48000) {
    f_close(&w->f);
    ESP_LOGW(TAG, "голос без HA: voice.pvp не той (n=%u, частота %u)", (unsigned) n, (unsigned) rate);
    std::lock_guard<std::mutex> lk(this->vs_mx_);
    this->vp_n_ = 0;
    return;
  }
  VpEnt *e = (VpEnt *) heap_caps_malloc(n * sizeof(VpEnt), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  bool ok = e != nullptr && f_read(&w->f, e, n * sizeof(VpEnt), &br) == FR_OK && br == n * sizeof(VpEnt);
  f_close(&w->f);
  for (uint32_t i = 0; ok && i < n; i++) {
    e[i].key[sizeof e[i].key - 1] = 0;
    if ((uint64_t) e[i].off + e[i].len > sz || (e[i].len & 1)) ok = false;
  }
  if (!ok) {
    if (e != nullptr) heap_caps_free(e);
    ESP_LOGW(TAG, "голос без HA: покажчик пакета пошкоджений");
    std::lock_guard<std::mutex> lk(this->vs_mx_);
    this->vp_n_ = 0;
    return;
  }
  {
    std::lock_guard<std::mutex> lk(this->vs_mx_);
    if (this->vp_ != nullptr) heap_caps_free(this->vp_);
    this->vp_ = e;
    this->vp_rate_ = rate;
    this->vp_n_ = (int) n;
  }
  ESP_LOGI(TAG, "голос без HA: пакет — %u фраз, %u Гц, %.1f МБ", (unsigned) n, (unsigned) rate, sz / 1048576.0f);
}

// завантажити пакет за адресою (HTTP) у тимчасовий файл, перевірити, замінити старий. Пишемо по 512 Б: буфер у PSRAM, тож
// драйвер карти бере проміжний з внутрішньої пам'яті — так він найменший
void PanelSd::voice_fetch_() {
  char url[160], rel[160];
  {
    std::lock_guard<std::mutex> lk(this->vs_mx_);
    snprintf(url, sizeof url, "%s", this->vg_url_);
    snprintf(rel, sizeof rel, "%s", this->vg_dst_);
  }
  const bool pack = rel[0] == 0;   // пакет голосу; інакше — файл на карту за шляхом (медіатека: перевірочні файли)
  FsWork *w = fs_work();
  static uint8_t *buf = nullptr;
  if (buf == nullptr) buf = (uint8_t *) heap_caps_malloc(4096, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (w == nullptr || buf == nullptr || strncmp(url, "http://", 7) != 0 || (!pack && rel[0] != '/')) {
    ESP_LOGW(TAG, "завантаження: «%s» → «%s» — потрібна адреса http://… і шлях від кореня карти", url, rel);
    this->vg_err_ = -2;
    return;
  }
  char tmp[200], dst[200];
  if (pack) {
    char dir[48];
    this->path_(dir, sizeof dir, "/panel/voice");
    f_mkdir(dir);
    this->path_(tmp, sizeof tmp, "/panel/voice/voice.tmp");
    this->path_(dst, sizeof dst, "/panel/voice/voice.pvp");
  } else {
    this->path_(dst, sizeof dst, rel);
    snprintf(tmp, sizeof tmp, "%s.tmp", dst);
    for (char *q = dst + 3; *q; q++)   // теки по дорозі («0:/Аудіокниги/Книга/01.mp3» → дві)
      if (*q == '/') {
        *q = 0;
        f_mkdir(dst);
        *q = '/';
      }
  }
  ESP_LOGI(TAG, "%s %s", pack ? "голос без HA: завантажую пакет" : "завантажую на карту:", url);
  this->vg_pct_ = 0;
  int err = 0;
  const int64_t t0 = esp_timer_get_time();
  esp_http_client_config_t cfg = {};
  cfg.url = url;
  cfg.timeout_ms = 20000;
  cfg.buffer_size = 2048;
  cfg.buffer_size_tx = 512;
  esp_http_client_handle_t c = esp_http_client_init(&cfg);
  int64_t len = -1, got = 0;
  bool opened = false;
  if (c == nullptr) err = -3;
  else if (esp_http_client_open(c, 0) != ESP_OK) err = -4;
  else {
    len = esp_http_client_fetch_headers(c);
    const int st = esp_http_client_get_status_code(c);
    if (st != 200) err = st;
    else if (f_open(&w->f, tmp, FA_WRITE | FA_CREATE_ALWAYS) != FR_OK) err = -5;
    else opened = true;
  }
  int last10 = 0;
  while (opened && err == 0) {
    const int r = esp_http_client_read(c, (char *) buf, 4096);
    if (r < 0) {
      err = -6;
      break;
    }
    if (r == 0) {
      if (!esp_http_client_is_complete_data_received(c) && (len < 0 || got < len)) err = -7;   // обрив
      break;
    }
    for (int o = 0; o < r && err == 0; o += 512) {
      const UINT k = (UINT) std::min(512, r - o);
      UINT bw = 0;
      if (f_write(&w->f, buf + o, k, &bw) != FR_OK || bw != k) err = -8;
    }
    got += r;
    if (len > 0) {
      const int pct = (int) (got * 100 / len);
      this->vg_pct_ = std::min(99, pct);
      if (pct / 10 > last10) {
        last10 = pct / 10;
        ESP_LOGI(TAG, "голос без HA: %d %% (%.1f з %.1f МБ)", pct, got / 1048576.0f, len / 1048576.0f);
      }
    }
  }
  if (opened) f_close(&w->f);
  if (c != nullptr) {
    esp_http_client_close(c);
    esp_http_client_cleanup(c);
  }
  if (err == 0 && len > 0 && got != len) err = -9;
  if (err == 0 && pack) {   // справді пакет: заголовок
    uint8_t h[4] = {0};
    UINT br = 0;
    if (f_open(&w->f, tmp, FA_READ) == FR_OK) {
      f_read(&w->f, h, 4, &br);
      f_close(&w->f);
    }
    if (memcmp(h, "PVP1", 4) != 0) err = -10;
  }
  if (err == 0) {
    f_unlink(dst);
    if (f_rename(tmp, dst) != FR_OK) err = -11;
  } else {
    f_unlink(tmp);
  }
  this->vg_pct_ = -1;
  this->vg_err_ = err;
  const float s = (esp_timer_get_time() - t0) / 1e6f;
  if (err == 0 && !pack) {
    ESP_LOGI(TAG, "завантажено на карту: %s — %.1f МБ за %.0f с", rel, got / 1048576.0f, s);
  } else if (err == 0) {
    ESP_LOGI(TAG, "голос без HA: пакет завантажено — %.1f МБ за %.0f с", got / 1048576.0f, s);
    this->voice_load_();
  } else {
    ESP_LOGW(TAG, "голос без HA: пакет не завантажено (код %d; отримано %.1f МБ за %.0f с) — старий лишився", err,
             got / 1048576.0f, s);
  }
}

// речення з шматків у WAV (PCM 16 біт моно): ключі через пробіл, «.» — пауза між реченнями; невідомий ключ — пропустити
void PanelSd::voice_build_() {
  char keys[256];
  {
    std::lock_guard<std::mutex> lk(this->vs_mx_);
    snprintf(keys, sizeof keys, "%s", this->vs_keys_);
  }
  struct Part {
    uint32_t off, len, gap;   // gap — відліків тиші перед шматком
  };
  Part parts[48];
  int np = 0;
  const uint32_t rate = this->vp_rate_, g_word = rate * VOICE_GAP_MS / 1000, g_sent = rate * VOICE_SENT_MS / 1000;
  uint32_t pend = 0, total = 0;
  char *save = nullptr;
  {
    std::lock_guard<std::mutex> lk(this->vs_mx_);
    for (char *t = strtok_r(keys, " ", &save); t != nullptr && np < 48; t = strtok_r(nullptr, " ", &save)) {
      if (strcmp(t, ".") == 0) {
        if (np > 0) pend = g_sent;
        continue;
      }
      int idx = -1;
      for (int i = 0; i < this->vp_n_.load() && idx < 0; i++)
        if (strncmp(this->vp_[i].key, t, sizeof this->vp_[i].key) == 0) idx = i;
      if (idx < 0) {
        ESP_LOGW(TAG, "голос без HA: шматка «%s» у пакеті немає", t);
        continue;
      }
      const uint32_t gap = np == 0 ? 0 : std::max(pend, g_word);
      parts[np++] = {this->vp_[idx].off, this->vp_[idx].len, gap};
      total += gap * 2 + this->vp_[idx].len;
      pend = 0;
    }
  }
  if (np == 0) {
    this->vs_state_ = VS_IDLE;
    return;
  }
  const size_t need = 44 + total;
  if (need > this->vs_cap_) {
    uint8_t *nb = (uint8_t *) heap_caps_realloc(this->vs_buf_, need, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (nb == nullptr) {
      ESP_LOGW(TAG, "голос без HA: немає %u Б PSRAM на речення", (unsigned) need);
      this->vs_state_ = VS_IDLE;
      return;
    }
    this->vs_buf_ = nb;
    this->vs_cap_ = need;
  }
  uint8_t *b = this->vs_buf_;
  auto u32 = [](uint8_t *p, uint32_t v) { memcpy(p, &v, 4); };
  auto u16 = [](uint8_t *p, uint16_t v) { memcpy(p, &v, 2); };
  memcpy(b, "RIFF", 4);
  u32(b + 4, (uint32_t) (36 + total));
  memcpy(b + 8, "WAVEfmt ", 8);
  u32(b + 16, 16);
  u16(b + 20, 1);   // PCM
  u16(b + 22, 1);   // моно
  u32(b + 24, rate);
  u32(b + 28, rate * 2);
  u16(b + 32, 2);
  u16(b + 34, 16);
  memcpy(b + 36, "data", 4);
  u32(b + 40, total);
  FsWork *w = fs_work();
  char p[64];
  this->path_(p, sizeof p, "/panel/voice/voice.pvp");
  if (w == nullptr || f_open(&w->f, p, FA_READ) != FR_OK) {
    this->vs_state_ = VS_IDLE;
    return;
  }
  size_t pos = 44;
  bool ok = true;
  for (int i = 0; i < np && ok; i++) {
    memset(b + pos, 0, parts[i].gap * 2);
    pos += parts[i].gap * 2;
    if (f_lseek(&w->f, parts[i].off) != FR_OK) ok = false;
    for (uint32_t o = 0; ok && o < parts[i].len; o += 2048) {   // по 2 КБ — менший проміжний буфер драйвера
      const UINT k = (UINT) std::min<uint32_t>(2048, parts[i].len - o);
      UINT br = 0;
      if (f_read(&w->f, b + pos + o, k, &br) != FR_OK || br != k) ok = false;
    }
    pos += parts[i].len;
  }
  f_close(&w->f);
  if (!ok) {
    ESP_LOGW(TAG, "голос без HA: шматки не прочитались");
    this->vs_state_ = VS_IDLE;
    return;
  }
  this->vs_len_ = need;
  ESP_LOGI(TAG, "голос без HA: «%s» — %d шматків, %.1f с", this->vs_keys_, np, total / 2.0f / rate);
  this->vs_state_ = VS_READY;
}

// ---------------------------------------------------------------- медіатека (18.11, Т170 крок 5)
static bool media_ext(const char *n) {   // що панель уміє грати
  const char *d = strrchr(n, '.');
  if (d == nullptr) return false;
  char e[8];
  size_t i = 0;
  for (d++; *d && i < sizeof e - 1; d++) e[i++] = (char) tolower((unsigned char) *d);
  e[i] = 0;
  return !strcmp(e, "mp3") || !strcmp(e, "flac") || !strcmp(e, "wav") || !strcmp(e, "opus") || !strcmp(e, "ogg");
}
// за назвою, числа — числами («2 Розділ» перед «10 Розділ»), латиниця — без різниці великих/малих
static int nat_cmp(const char *a, const char *b) {
  while (*a && *b) {
    if (isdigit((unsigned char) *a) && isdigit((unsigned char) *b)) {
      while (*a == '0' && isdigit((unsigned char) a[1])) a++;
      while (*b == '0' && isdigit((unsigned char) b[1])) b++;
      const char *as = a, *bs = b;
      while (isdigit((unsigned char) *a)) a++;
      while (isdigit((unsigned char) *b)) b++;
      if (a - as != b - bs) return (a - as) < (b - bs) ? -1 : 1;
      const int c = strncmp(as, bs, (size_t) (a - as));
      if (c != 0) return c;
      continue;
    }
    const int ca = tolower((unsigned char) *a), cb = tolower((unsigned char) *b);
    if (ca != cb) return ca < cb ? -1 : 1;
    a++;
    b++;
  }
  return *a ? 1 : (*b ? -1 : 0);
}
// у корені — без службових тек (panel, Фото — заставка, системні Windows/Android/macOS)
static bool media_skip(const char *n, bool dir, bool root) {
  if (n[0] == '.' || n[0] == '$') return true;
  if (!root || !dir) return false;
  return !strcmp(n, "panel") || !strcmp(n, "Фото") || !strcmp(n, "System Volume Information") || !strcmp(n, "LOST.DIR") ||
         !strcmp(n, "Android");
}

void PanelSd::media_ls(const char *dir) {
  {
    std::lock_guard<std::mutex> lk(this->ml_mx_);
    this->ml_req_dir_ = dir != nullptr ? dir : "";
  }
  this->ml_state_ = 1;
  this->ml_req_ = true;
}
int PanelSd::media_count() const {
  std::lock_guard<std::mutex> lk(this->ml_mx_);
  return this->ml_n_;
}
bool PanelSd::media_item(int i, MEnt &out) const {
  std::lock_guard<std::mutex> lk(this->ml_mx_);
  if (i < 0 || i >= this->ml_n_ || this->ml_ == nullptr) return false;
  out = this->ml_[i];
  return true;
}
std::string PanelSd::media_ls_dir() const {
  std::lock_guard<std::mutex> lk(this->ml_mx_);
  return this->ml_dir_;
}

void PanelSd::media_list_() {
  std::string dir;
  {
    std::lock_guard<std::mutex> lk(this->ml_mx_);
    dir = this->ml_req_dir_;
  }
  FsWork *w = fs_work();
  static MEnt *tmp = nullptr;
  if (this->ml_ == nullptr) this->ml_ = (MEnt *) heap_caps_calloc(ML_MAX, sizeof(MEnt), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (tmp == nullptr) tmp = (MEnt *) heap_caps_calloc(ML_MAX, sizeof(MEnt), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (w == nullptr || this->ml_ == nullptr || tmp == nullptr || !this->mounted()) {
    this->ml_state_ = 3;
    this->ml_seq_++;
    return;
  }
  char p[240];
  snprintf(p, sizeof p, "%s%s", this->drv_, dir.empty() ? "/" : dir.c_str());
  int n = 0, skipped = 0;
  const FRESULT r = f_opendir(&w->d, p);
  if (r == FR_OK) {
    while (n < ML_MAX && f_readdir(&w->d, &w->fi) == FR_OK && w->fi.fname[0] != 0) {
      const bool isdir = (w->fi.fattrib & AM_DIR) != 0;
      if ((w->fi.fattrib & (AM_HID | AM_SYS)) || media_skip(w->fi.fname, isdir, dir.empty())) continue;
      if (!isdir && !media_ext(w->fi.fname)) {
        skipped++;
        continue;
      }
      if (strlen(w->fi.fname) >= sizeof tmp[0].name) continue;
      snprintf(tmp[n].name, sizeof tmp[n].name, "%s", w->fi.fname);
      tmp[n].dir = isdir ? 1 : 0;
      tmp[n].size = (uint32_t) w->fi.fsize;
      n++;
    }
    f_closedir(&w->d);
  }
  std::sort(tmp, tmp + n, [](const MEnt &a, const MEnt &b) {
    if (a.dir != b.dir) return a.dir > b.dir;   // теки — спершу
    return nat_cmp(a.name, b.name) < 0;
  });
  {
    std::lock_guard<std::mutex> lk(this->ml_mx_);
    if (n > 0) memcpy(this->ml_, tmp, sizeof(MEnt) * n);
    this->ml_n_ = n;
    this->ml_dir_ = dir;
  }
  this->ml_state_ = r == FR_OK ? 2 : 3;
  this->ml_seq_++;
  ESP_LOGI(TAG, "медіатека: «%s» — %d (інших файлів %d)%s", dir.empty() ? "/" : dir.c_str(), n, skipped,
           r == FR_OK ? "" : " — теки немає");
}

// закладки: рядок на книгу «тека<Tab>файл<Tab>байт<Tab>час» у panel/cache/marks.tsv
void PanelSd::marks_load_() {
  FsWork *w = fs_work();
  char p[64];
  this->path_(p, sizeof p, "/panel/cache/marks.tsv");
  std::vector<Mark> v;
  if (w != nullptr && f_open(&w->f, p, FA_READ) == FR_OK) {
    // увесь файл (до 32 КБ) і по рядках — f_gets у цій збірці FatFs немає (FF_USE_STRFUNC = 0)
    const UINT sz = (UINT) std::min<FSIZE_t>(f_size(&w->f), 32768);
    char *buf = (char *) heap_caps_malloc(sz + 1, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    UINT br = 0;
    if (buf != nullptr && f_read(&w->f, buf, sz, &br) == FR_OK) {
      buf[br] = 0;
      char *save = nullptr;
      for (char *ln = strtok_r(buf, "\r\n", &save); ln != nullptr; ln = strtok_r(nullptr, "\r\n", &save)) {
        char *b = strchr(ln, '\t'), *c = b ? strchr(b + 1, '\t') : nullptr, *d = c ? strchr(c + 1, '\t') : nullptr;
        if (b == nullptr || c == nullptr) continue;
        *b = 0;
        *c = 0;
        if (d != nullptr) *d = 0;
        Mark m;
        m.dir = ln;
        m.file = b + 1;
        m.off = strtoll(c + 1, nullptr, 10);
        m.t = d != nullptr ? (uint32_t) strtoul(d + 1, nullptr, 10) : 0;
        v.push_back(m);
      }
    }
    if (buf != nullptr) heap_caps_free(buf);
    f_close(&w->f);
  }
  std::lock_guard<std::mutex> lk(this->ml_mx_);
  this->marks_ = v;
  this->marks_loaded_ = true;
  this->marks_dirty_ = false;
  if (!v.empty()) ESP_LOGI(TAG, "медіатека: закладок %u", (unsigned) v.size());
}

void PanelSd::marks_save_() {
  std::vector<Mark> v;
  {
    std::lock_guard<std::mutex> lk(this->ml_mx_);
    v = this->marks_;
    this->marks_dirty_ = false;
  }
  FsWork *w = fs_work();
  char p[64];
  this->path_(p, sizeof p, "/panel/cache/marks.tsv");
  if (w == nullptr || f_open(&w->f, p, FA_WRITE | FA_CREATE_ALWAYS) != FR_OK) return;
  for (const auto &m : v) {
    char ln[480];
    const int k = snprintf(ln, sizeof ln, "%s\t%s\t%lld\t%u\n", m.dir.c_str(), m.file.c_str(), (long long) m.off, (unsigned) m.t);
    if (k > 0 && k < (int) sizeof ln) {
      UINT bw = 0;
      f_write(&w->f, ln, (UINT) k, &bw);
    }
  }
  f_close(&w->f);
}

void PanelSd::media_mark(const std::string &dir, const std::string &file, int64_t off) {
  std::lock_guard<std::mutex> lk(this->ml_mx_);
  for (size_t i = 0; i < this->marks_.size(); i++)
    if (this->marks_[i].dir == dir) {
      if (off < 0) this->marks_.erase(this->marks_.begin() + i);
      else {
        this->marks_[i].file = file;
        this->marks_[i].off = off;
        this->marks_[i].t = (uint32_t) ::time(nullptr);
      }
      this->marks_dirty_ = true;
      this->marks_ms_ = millis();
      return;
    }
  if (off < 0) return;
  if (this->marks_.size() >= 60) this->marks_.erase(this->marks_.begin());   // найдавніша
  this->marks_.push_back({dir, file, off, (uint32_t) ::time(nullptr)});
  this->marks_dirty_ = true;
  this->marks_ms_ = millis();
}

bool PanelSd::media_mark_get(const std::string &dir, std::string &file, int64_t &off) const {
  std::lock_guard<std::mutex> lk(this->ml_mx_);
  for (const auto &m : this->marks_)
    if (m.dir == dir) {
      file = m.file;
      off = m.off;
      return true;
    }
  return false;
}

// ---------------------------------------------------------------- рядки для HA й меню
std::string PanelSd::status() const {
  char b[256], t[16], f[16], w[16], r[16];
  gbs(t, sizeof t, (float) this->total_mb_.load());
  gbs(f, sizeof f, (float) this->free_mb_.load());
  snprintf(w, sizeof w, "%.1f", this->write_mbs());
  snprintf(r, sizeof r, "%.1f", this->read_mbs());
  comma(w);
  comma(r);
  switch (this->state_.load()) {
    case ST_OK:
    case ST_UNPREP: {
      const char *prep = this->state_.load() == ST_OK ? "підготовлена" : "НЕ підготовлена (немає тек панелі)";
      const char *fs = fs_name(this->fs_type_.load());
      if (this->test_err_.load() != 0)
        snprintf(b, sizeof b, "%s ГБ, вільно %s ГБ · %s · %s · перевірка запису не вдалась (FatFs %d) · %s", t, f, fs,
                 prep, this->test_err_.load(), this->info_);
      else if (this->w_x10_.load() > 0)
        snprintf(b, sizeof b, "%s ГБ, вільно %s ГБ · %s · %s · запис %s, читання %s МБ/с · %s", t, f, fs, prep, w, r,
                 this->info_);
      else
        snprintf(b, sizeof b, "%s ГБ, вільно %s ГБ · %s · %s · %s", t, f, fs, prep, this->info_);
      std::string s = b;
      if (this->state_.load() == ST_OK) s += " · чорна скринька: " + this->info(6);   // Т170, крок 2
      return s;
    }
    case ST_FMT:
      return "Іде підготовка карти (форматування) — не виймайте";
    case ST_BADFS:
      return "Карта є, але не FAT (exFAT чи NTFS) — підготуйте в меню панелі (Карта пам'яті)";
    case ST_ERR:
      snprintf(b, sizeof b, "Карта не підключилась: %s", esp_err_to_name((esp_err_t) this->err_.load()));
      return b;
    default:
      return "Карти немає";
  }
}

std::string PanelSd::info(int k) const {
  char b[160], t[16], f[16], u[16];
  const int st = this->state_.load();
  const bool mnt = st == ST_OK || st == ST_UNPREP;
  gbs(t, sizeof t, (float) this->total_mb_.load());
  gbs(f, sizeof f, (float) this->free_mb_.load());
  gbs(u, sizeof u, (float) this->used_mb());
  switch (k) {
    case 0:
      switch (st) {
        case ST_OK: snprintf(b, sizeof b, "вільно %s ГБ", f); return b;
        case ST_UNPREP: return "не підготовлена";
        case ST_BADFS: return "не FAT";
        case ST_FMT: return "готую…";
        case ST_ERR: return "помилка";
        default: return "немає";
      }
    case 1:
      switch (st) {
        case ST_OK: return "готова";
        case ST_UNPREP: return "немає тек панелі";
        case ST_BADFS: return "не FAT (exFAT, NTFS)";
        case ST_FMT: return "готую… не виймайте";
        case ST_ERR: snprintf(b, sizeof b, "помилка: %s", esp_err_to_name((esp_err_t) this->err_.load())); return b;
        default: return "немає карти";
      }
    case 2:
      if (!mnt) return "—";
      snprintf(b, sizeof b, "%s ГБ · %s", t, fs_name(this->fs_type_.load()));
      return b;
    case 3:
      if (!mnt) return "—";
      snprintf(b, sizeof b, "%s ГБ (зайнято %s)", f, u);
      return b;
    case 4:
      if (!mnt) return "—";
      if (this->test_err_.load() != 0) {
        snprintf(b, sizeof b, "не заміряно (FatFs %d)", this->test_err_.load());
        return b;
      }
      if (this->w_x10_.load() == 0) return st == ST_OK ? "міряю…" : "після підготовки";
      snprintf(b, sizeof b, "%.1f / %.1f МБ/с", this->write_mbs(), this->read_mbs());
      comma(b);
      return b;
    case 6: {   // чорна скринька
      if (!this->bb_on_.load()) return "вимкнено";
      if (st != ST_OK) return "чекає підготовленої карти";
      if (this->bb_err_.load() != 0) {
        snprintf(b, sizeof b, "не пише (FatFs %d)", this->bb_err_.load());
        return b;
      }
      const uint32_t lt = this->bb_last_t_.load();
      int q;
      {
        std::lock_guard<std::mutex> lk(this->bb_mx_);
        q = this->bb_n_;
      }
      if (lt == 0) {
        if (q > 0 && !this->bb_time_ok_()) snprintf(b, sizeof b, "%d в черзі — чекає часу від HA", q);
        else snprintf(b, sizeof b, "перший запис — за хвилину");
        return b;
      }
      const int d = std::max(this->bb_days_.load(), 1), m10 = d % 10, m100 = d % 100;
      const char *w = (m10 == 1 && m100 != 11) ? "день" : ((m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) ? "дні" : "днів");
      time_t t = lt;
      struct tm tm {};
      localtime_r(&t, &tm);
      snprintf(b, sizeof b, "%d %s · останній %02d:%02d", d, w, tm.tm_hour, tm.tm_min);
      return b;
    }
    case 5:   // попередження перед підготовкою (сторінка підтвердження)
      if (st == ST_NONE || st == ST_ERR) return "Карти немає — вставте карту microSD.";
      if (mnt && this->used_mb() >= 1)
        snprintf(b, sizeof b, "Усе на карті (зайнято %s ГБ) буде стерто.\nПотім — FAT32, мітка PANEL HA і теки панелі.", u);
      else
        snprintf(b, sizeof b, "Усе на карті буде стерто.\nПотім — FAT32, мітка PANEL HA і теки панелі.");
      return b;
    default:
      return "";
  }
}

}  // namespace esphome::panel_sd
