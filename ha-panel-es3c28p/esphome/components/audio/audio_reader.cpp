#include <algorithm>
#include "audio_reader.h"

#ifdef USE_ESP32

#include "esphome/core/defines.h"
#include "esphome/core/hal.h"
#include "esphome/core/helpers.h"
#include "esphome/core/log.h"

#if CONFIG_MBEDTLS_CERTIFICATE_BUNDLE
#include "esp_crt_bundle.h"
#endif
#include "esp_heap_caps.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <unistd.h>

namespace esphome::audio {

std::string (*audio_url_hook)(const std::string &) = nullptr;
std::atomic<int64_t> audio_last_content_length{0};
std::atomic<int64_t> audio_file_pos{0}, audio_file_size{0};

static const uint32_t READ_WRITE_TIMEOUT_MS = 20;

// Панель HA ES3C28P (03.11.2026): HA видає адресу озвучки одразу, а перші байти — лише коли хмарний синтезатор
// (Microsoft Edge) допише фразу, ~5 с. З 5000 мс заголовки не встигали, читач перепідключався, і HA віддавав уже
// лише залишок потоку — оголошення й відповіді помічника лунали ~0,7 с.
static const uint32_t CONNECTION_TIMEOUT_MS = 20000;
static const uint8_t MAX_FETCHING_HEADER_ATTEMPTS = 6;
// Т100 (12.11): саме з'єднання (TCP, поза домом — ще TLS) — окремо й коротше: 12.11 00:05–00:30 удома 4 відповіді з 6 «грали»
// 23–29 с без жодного байта, хоча готовий файл лежав у кеші HA (00:05 — за 2 с після запиту) — одна 20-секундна спроба й
// «чи є інтернет?». Поки з'єднання не відкрилось, HA запиту ще не бачив, тож нова спроба нічого не обрізає (на відміну від
// перепідключення посеред синтезу — див. вище). Чекання першого звуку й сам потік — як було, 20 с.
static const uint32_t CONNECT_TIMEOUT_HTTP_MS = 5000;
static const uint32_t CONNECT_TIMEOUT_HTTPS_MS = 10000;
static const uint8_t CONNECT_ATTEMPTS = 3;

static const size_t HTTP_STREAM_BUFFER_SIZE = 2048;

static const uint8_t MAX_REDIRECTIONS = 5;

static const char *const TAG = "audio_reader";

// Деякі поширені коди стану HTTP — запозичено з компонента http_request (дата звернення 20241224)
enum HttpStatus {
  HTTP_STATUS_OK = 200,
  HTTP_STATUS_NO_CONTENT = 204,
  HTTP_STATUS_PARTIAL_CONTENT = 206,

  /* 3xx - Переспрямування */
  HTTP_STATUS_MULTIPLE_CHOICES = 300,
  HTTP_STATUS_MOVED_PERMANENTLY = 301,
  HTTP_STATUS_FOUND = 302,
  HTTP_STATUS_SEE_OTHER = 303,
  HTTP_STATUS_NOT_MODIFIED = 304,
  HTTP_STATUS_TEMPORARY_REDIRECT = 307,
  HTTP_STATUS_PERMANENT_REDIRECT = 308,

  /* 4XX - ПОМИЛКА КЛІЄНТА */
  HTTP_STATUS_BAD_REQUEST = 400,
  HTTP_STATUS_UNAUTHORIZED = 401,
  HTTP_STATUS_FORBIDDEN = 403,
  HTTP_STATUS_NOT_FOUND = 404,
  HTTP_STATUS_METHOD_NOT_ALLOWED = 405,
  HTTP_STATUS_NOT_ACCEPTABLE = 406,
  HTTP_STATUS_LENGTH_REQUIRED = 411,

  /* 5xx - Помилка сервера */
  HTTP_STATUS_INTERNAL_ERROR = 500
};

AudioReader::~AudioReader() { this->cleanup_connection_(); }

esp_err_t AudioReader::add_sink(const std::weak_ptr<ring_buffer::RingBuffer> &output_ring_buffer) {
  if (current_audio_file_ != nullptr) {
    // Для локального файлу буфер передачі не потрібен
    this->file_ring_buffer_ = output_ring_buffer.lock();
    if (this->file_ring_buffer_ == nullptr) {
      return ESP_ERR_INVALID_STATE;
    }
    return ESP_OK;
  }

  if (this->output_transfer_buffer_ != nullptr) {
    this->output_transfer_buffer_->set_sink(output_ring_buffer);
    return ESP_OK;
  }

  return ESP_ERR_INVALID_STATE;
}

esp_err_t AudioReader::start(const AudioFile *audio_file, AudioFileType &file_type) {
  file_type = AudioFileType::NONE;

  this->current_audio_file_ = audio_file;

  this->file_current_ = audio_file->data;
  file_type = audio_file->file_type;

  return ESP_OK;
}

esp_err_t AudioReader::start(const std::string &uri, AudioFileType &file_type) {
  file_type = AudioFileType::NONE;

  this->cleanup_connection_();

  if (uri.empty()) {
    return ESP_ERR_INVALID_ARG;
  }
  if (uri.compare(0, 7, "file://") == 0) return this->card_start_(uri, file_type);   // медіатека на карті (Т170, крок 5)
  // 07.11: звідки затримка між «кінець» помічника і звуком — мітки часу відкриття, заголовків і перших даних
  this->t_open_ms_ = millis();
  this->t_first_logged_ = false;

  // панель поза домом: адресу HA (homeassistant.local) не видно — api_tunnel підмінює на зовнішню (06.11)
  const std::string url = audio_url_hook != nullptr ? audio_url_hook(uri) : uri;
  esp_http_client_config_t client_config = {};

  client_config.url = url.c_str();
  client_config.cert_pem = nullptr;
  client_config.disable_auto_redirect = false;
  client_config.max_redirection_count = MAX_REDIRECTIONS;
  client_config.event_handler = http_event_handler;
  client_config.user_data = this;
  client_config.buffer_size = HTTP_STREAM_BUFFER_SIZE;
  client_config.keep_alive_enable = true;
  // Т100: на з'єднання — коротко (спроби нижче); після відкриття — CONNECTION_TIMEOUT_MS на заголовки й потік
  const bool https = url.compare(0, 6, "https:") == 0;
  client_config.timeout_ms = https ? CONNECT_TIMEOUT_HTTPS_MS : CONNECT_TIMEOUT_HTTP_MS;

#if CONFIG_MBEDTLS_CERTIFICATE_BUNDLE
  // 10.11: за підміненою адресою (поза домом https), не за початковою http-адресою HA
  if (url.find("https:") != std::string::npos) {
    client_config.crt_bundle_attach = esp_crt_bundle_attach;
  }
#endif
  {
    // куди саме йде з'єднання — схема, хост і порт (без шляху: у ньому токени HA)
    const size_t p0 = url.find("://");
    const size_t p1 = p0 == std::string::npos ? std::string::npos : url.find('/', p0 + 3);
    ESP_LOGI(TAG, "звук: %s%s", url.substr(0, p1).c_str(), url.size() == uri.size() && url == uri ? "" : " (підмінено)");
  }

  // Т100: з'єднання — до CONNECT_ATTEMPTS спроб; кожна невдача — у журнал з причиною, часом і пам'яттю (W — потрапляє
  // в «Збій оголошення: журнал»), щоб наступний збій було видно, а не вгадувати
  esp_err_t err = ESP_FAIL;
  for (uint8_t attempt = 1; attempt <= CONNECT_ATTEMPTS; ++attempt) {
    this->client_ = esp_http_client_init(&client_config);
    if (this->client_ == nullptr) {
      ESP_LOGW(TAG, "HTTP: клієнт не створено (пам'ять?): внутр. %u Б, DMA %u Б (блок %u)",
               (unsigned) heap_caps_get_free_size(MALLOC_CAP_INTERNAL), (unsigned) heap_caps_get_free_size(MALLOC_CAP_DMA),
               (unsigned) heap_caps_get_largest_free_block(MALLOC_CAP_DMA));
      return ESP_FAIL;
    }
    const uint32_t t_try = millis();
    err = esp_http_client_open(this->client_, 0);
    if (err == ESP_OK) {
      if (attempt > 1) ESP_LOGW(TAG, "HTTP: з'єднання відкрилось зі спроби %u", (unsigned) attempt);
      break;
    }
    ESP_LOGW(TAG, "HTTP: з'єднання не відкрилось (%s) за %u мс, спроба %u з %u; внутр. %u Б, DMA %u Б (блок %u)",
             esp_err_to_name(err), (unsigned) (millis() - t_try), (unsigned) attempt, (unsigned) CONNECT_ATTEMPTS,
             (unsigned) heap_caps_get_free_size(MALLOC_CAP_INTERNAL), (unsigned) heap_caps_get_free_size(MALLOC_CAP_DMA),
             (unsigned) heap_caps_get_largest_free_block(MALLOC_CAP_DMA));
    this->cleanup_connection_();
    if (attempt < CONNECT_ATTEMPTS) vTaskDelay(pdMS_TO_TICKS(500));
  }

  if (err != ESP_OK) {
    ESP_LOGE(TAG, "Failed to open URL");
    this->cleanup_connection_();
    return err;
  }
  esp_http_client_set_timeout_ms(this->client_, CONNECTION_TIMEOUT_MS);   // заголовки (перший звук синтезу) і потік

  int64_t header_length = esp_http_client_fetch_headers(this->client_);
  uint8_t reattempt_count = 0;
  while ((header_length < 0) && (reattempt_count < MAX_FETCHING_HEADER_ATTEMPTS)) {
    this->cleanup_connection_();
    if (header_length != -ESP_ERR_HTTP_EAGAIN) {
      // Серйозна помилка, відновлення неможливе
      ESP_LOGW(TAG, "HTTP: заголовків немає (%lld) за %u мс після відкриття; внутр. %u Б, DMA %u Б (блок %u)", header_length,
               (unsigned) (millis() - this->t_open_ms_), (unsigned) heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
               (unsigned) heap_caps_get_free_size(MALLOC_CAP_DMA), (unsigned) heap_caps_get_largest_free_block(MALLOC_CAP_DMA));
      return ESP_FAIL;
    } else {
      // Перепідключаємося з чистого стану, щоб обійти ваду, коли заголовки так і не читаються, хоч уже надійшли
      this->client_ = esp_http_client_init(&client_config);
      esp_http_client_open(this->client_, 0);
      esp_http_client_set_timeout_ms(this->client_, CONNECTION_TIMEOUT_MS);
      header_length = esp_http_client_fetch_headers(this->client_);
      ++reattempt_count;
    }
  }

  if (header_length < 0) {
    ESP_LOGE(TAG, "Failed to fetch headers");
    this->cleanup_connection_();
    return ESP_FAIL;
  }

  int status_code = esp_http_client_get_status_code(this->client_);

  if ((status_code < HTTP_STATUS_OK) || (status_code > HTTP_STATUS_PERMANENT_REDIRECT)) {
    this->cleanup_connection_();
    return ESP_FAIL;
  }

  ssize_t redirect_count = 0;

  while ((esp_http_client_set_redirection(this->client_) == ESP_OK) && (redirect_count < MAX_REDIRECTIONS)) {
    err = esp_http_client_open(this->client_, 0);
    if (err != ESP_OK) {
      this->cleanup_connection_();
      return ESP_FAIL;
    }

    header_length = esp_http_client_fetch_headers(this->client_);
    if (header_length < 0) {
      this->cleanup_connection_();
      return ESP_FAIL;
    }

    status_code = esp_http_client_get_status_code(this->client_);

    if ((status_code < HTTP_STATUS_OK) || (status_code > HTTP_STATUS_PERMANENT_REDIRECT)) {
      this->cleanup_connection_();
      return ESP_FAIL;
    }

    ++redirect_count;
  }

  if (this->audio_file_type_ == AudioFileType::NONE) {
    // Не вдалося визначити тип файлу за заголовком — визначаємо за url
    char url[500];
    err = esp_http_client_get_url(this->client_, url, 500);
    if (err != ESP_OK) {
      this->cleanup_connection_();
      return err;
    }

    file_type = detect_audio_file_type(nullptr, url);
    if (file_type == AudioFileType::NONE) {
      this->cleanup_connection_();
      return ESP_ERR_NOT_SUPPORTED;
    }
  } else {
    file_type = this->audio_file_type_;
  }

  audio_last_content_length.store(header_length > 0 ? header_length : 0, std::memory_order_relaxed);
  this->last_data_read_ms_ = millis();
  ESP_LOGI(TAG, "HTTP: заголовки за %u мс, код %d, довжина %lld, спроб %u", (unsigned) (millis() - this->t_open_ms_), status_code,
           (long long) header_length, (unsigned) reattempt_count);

  this->output_transfer_buffer_ = AudioSinkTransferBuffer::create(this->buffer_size_);
  if (this->output_transfer_buffer_ == nullptr) {
    return ESP_ERR_NO_MEM;
  }

  return ESP_OK;
}

AudioReaderState AudioReader::read() {
  if (this->card_fd_ >= 0) {
    return this->card_read_();
  } else if (this->client_ != nullptr) {
    return this->http_read_();
  } else if (this->current_audio_file_ != nullptr) {
    return this->file_read_();
  }

  return AudioReaderState::FAILED;
}

// ---- медіатека на карті (18.11, Т170 крок 5): «file:///sd/шлях.mp3[#o=байт]» — читання через VFS (fopen/read працюють і
// без VFS_SUPPORT_DIR). Тип — за розширенням; з середини — лише MP3 (FLAC і WAV без заголовка не розібрати)
esp_err_t AudioReader::card_start_(const std::string &uri, AudioFileType &file_type) {
  file_type = AudioFileType::NONE;
  std::string path = uri.substr(7);
  int64_t off = 0;
  const size_t h = path.rfind("#o=");
  if (h != std::string::npos) {
    off = strtoll(path.c_str() + h + 3, nullptr, 10);
    path.resize(h);
  }
  std::string ext;
  const size_t dot = path.rfind('.');
  if (dot != std::string::npos)
    for (size_t i = dot + 1; i < path.size(); i++) ext += (char) tolower((unsigned char) path[i]);
#ifdef USE_AUDIO_MP3_SUPPORT
  if (ext == "mp3") file_type = AudioFileType::MP3;
#endif
#ifdef USE_AUDIO_FLAC_SUPPORT
  if (ext == "flac") file_type = AudioFileType::FLAC;
#endif
#ifdef USE_AUDIO_WAV_SUPPORT
  if (ext == "wav") file_type = AudioFileType::WAV;
#endif
#ifdef USE_AUDIO_OPUS_SUPPORT
  if (ext == "opus" || ext == "ogg") file_type = AudioFileType::OPUS;
#endif
  if (file_type == AudioFileType::NONE) {
    ESP_LOGE(TAG, "файл з карти: формат «%s» панель не грає (MP3, FLAC, WAV, Opus)", ext.c_str());
    return ESP_ERR_NOT_SUPPORTED;
  }
  this->card_fd_ = ::open(path.c_str(), O_RDONLY);
  if (this->card_fd_ < 0) {
    ESP_LOGE(TAG, "файл з карти не відкрився (%s): %s", strerror(errno), path.c_str());
    return ESP_ERR_NOT_FOUND;
  }
  const off_t size = ::lseek(this->card_fd_, 0, SEEK_END);
#ifdef USE_AUDIO_MP3_SUPPORT
  if (file_type != AudioFileType::MP3) off = 0;
#else
  off = 0;
#endif
  if (off < 0 || off >= size) off = 0;
  ::lseek(this->card_fd_, (off_t) off, SEEK_SET);
  this->card_eof_ = false;
  audio_file_size = size;
  audio_file_pos = off;
  audio_last_content_length = size > 0 ? size : 1;   // відома довжина: «файл дограв», не «потік обірвався»
  this->output_transfer_buffer_ = AudioSinkTransferBuffer::create(this->buffer_size_);
  if (this->output_transfer_buffer_ == nullptr) {
    this->cleanup_connection_();
    return ESP_ERR_NO_MEM;
  }
  this->last_data_read_ms_ = millis();
  ESP_LOGI(TAG, "файл з карти: %s — %.1f МБ, з %.0f %%", path.c_str(), size / 1048576.0f, size > 0 ? off * 100.0f / size : 0.0f);
  return ESP_OK;
}

AudioReaderState AudioReader::card_read_() {
  this->output_transfer_buffer_->transfer_data_to_sink(pdMS_TO_TICKS(READ_WRITE_TIMEOUT_MS), false);
  if (this->card_eof_) {
    if (this->output_transfer_buffer_->available() == 0) {
      this->cleanup_connection_();
      return AudioReaderState::FINISHED;
    }
    return AudioReaderState::READING;
  }
  // запас попереду — до 24 КБ у кільці (карта читає за мілісекунди; кільце плеєра — 1 МБ, і без межі читач забігав би на
  // хвилину вперед — закладка «де зупинились» була б далеко від почутого)
  static constexpr size_t CARD_AHEAD = 24 * 1024;
  if (this->output_transfer_buffer_->sink_available() + this->output_transfer_buffer_->available() >= CARD_AHEAD) {
    delay(READ_WRITE_TIMEOUT_MS);
    return AudioReaderState::READING;
  }
  // по 512 Б (сектор), до 4 КБ за прохід: буфер у PSRAM, тож драйвер карти на кожне читання бере проміжний із внутрішньої
  // пам'яті — так він найменший (її мало, особливо поки працює віднімання луни)
  const size_t want = std::min<size_t>(this->output_transfer_buffer_->free(), 4096) & ~(size_t) 511;
  size_t got = 0;
  while (got < want) {
    const ssize_t r = ::read(this->card_fd_, this->output_transfer_buffer_->get_buffer_end() + got, 512);
    if (r < 0) {
      ESP_LOGE(TAG, "файл з карти: помилка читання (%s)", strerror(errno));
      this->cleanup_connection_();
      return AudioReaderState::FAILED;
    }
    if (r == 0) {
      this->card_eof_ = true;
      break;
    }
    got += (size_t) r;
  }
  if (got > 0) {
    this->output_transfer_buffer_->increase_buffer_length(got);
    audio_file_pos += (int64_t) got;
    this->last_data_read_ms_ = millis();
  }
  return AudioReaderState::READING;
}

esp_err_t AudioReader::http_event_handler(esp_http_client_event_t *evt) {
  // За зразком https://github.com/maroc81/WeatherLily/tree/main/main/net (дата звернення 20241224)
  AudioReader *this_reader = (AudioReader *) evt->user_data;

  switch (evt->event_id) {
    case HTTP_EVENT_ON_HEADER:
      if (strcasecmp(evt->header_key, "Content-Type") == 0) {
        this_reader->audio_file_type_ = detect_audio_file_type(evt->header_value, nullptr);
      }
      break;
    default:
      break;
  }
  return ESP_OK;
}

AudioReaderState AudioReader::file_read_() {
  size_t remaining_bytes = this->current_audio_file_->length - (this->file_current_ - this->current_audio_file_->data);
  if (remaining_bytes > 0) {
    size_t bytes_written = this->file_ring_buffer_->write_without_replacement(this->file_current_, remaining_bytes,
                                                                              pdMS_TO_TICKS(READ_WRITE_TIMEOUT_MS));
    this->file_current_ += bytes_written;

    return AudioReaderState::READING;
  }

  return AudioReaderState::FINISHED;
}

AudioReaderState AudioReader::http_read_() {
  this->output_transfer_buffer_->transfer_data_to_sink(pdMS_TO_TICKS(READ_WRITE_TIMEOUT_MS), false);

  if (esp_http_client_is_complete_data_received(this->client_)) {
    if (this->output_transfer_buffer_->available() == 0) {
      this->cleanup_connection_();
      return AudioReaderState::FINISHED;
    }
  } else if (this->output_transfer_buffer_->free() > 0) {
    // Панель HA ES3C28P (14.11.2026, Т105): читати не більше 4 КБ за раз. esp_http_client_read чекає, доки набереться ВСЕ
    // запитане (до 24 КБ вільного місця), а живий потік радіо віддає 16 КБ/с — кожне читання тривало ~1,5 с, і початковий
    // запас (≈47 КБ: буфер розбору + поріг старту) набирався порціями по 24 КБ: тиша 2–9 с після вибору станції, хоча
    // сервер уже все надіслав. Малими порціями дані йдуть далі, щойно прийшли.
    const size_t want = std::min<size_t>(this->output_transfer_buffer_->free(), 4096);
    int received_len =
        esp_http_client_read(this->client_, (char *) this->output_transfer_buffer_->get_buffer_end(), want);

    if (received_len > 0) {
      this->output_transfer_buffer_->increase_buffer_length(received_len);
      this->last_data_read_ms_ = millis();
      if (!this->t_first_logged_) {
        this->t_first_logged_ = true;
        ESP_LOGI(TAG, "HTTP: перші дані (%d Б) за %u мс після відкриття; внутр. %u Б, DMA %u Б (блок %u)", received_len,
                 (unsigned) (millis() - this->t_open_ms_), (unsigned) heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                 (unsigned) heap_caps_get_free_size(MALLOC_CAP_DMA), (unsigned) heap_caps_get_largest_free_block(MALLOC_CAP_DMA));
      }
      return AudioReaderState::READING;
    } else if (received_len <= 0) {
      // Помилка читання HTTP
      if (received_len == -1) {
        // Справжня помилка з'єднання, відновитися не вийде
        this->cleanup_connection_();
        return AudioReaderState::FAILED;
      }

      // Тайм-аут читання: самі перевіряємо, чи не забагато часу минуло від останнього вдалого читання
      if ((millis() - this->last_data_read_ms_) > MAX_FETCHING_HEADER_ATTEMPTS * CONNECTION_TIMEOUT_MS) {
        ESP_LOGE(TAG, "Timed out");
        this->cleanup_connection_();
        return AudioReaderState::FAILED;
      }

      delay(READ_WRITE_TIMEOUT_MS);
    }
  }

  return AudioReaderState::READING;
}

void AudioReader::cleanup_connection_() {
  if (this->client_ != nullptr) {
    esp_http_client_close(this->client_);
    esp_http_client_cleanup(this->client_);
    this->client_ = nullptr;
  }
  if (this->card_fd_ >= 0) {   // файл із карти (медіатека)
    ::close(this->card_fd_);
    this->card_fd_ = -1;
  }
  this->card_eof_ = false;
}

}  // namespace esphome::audio

#endif
