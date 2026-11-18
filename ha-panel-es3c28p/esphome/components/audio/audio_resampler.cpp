#include "audio_resampler.h"

#ifdef USE_ESP32

#include "esphome/core/hal.h"

#include <cstring>

namespace esphome::audio {

static const uint32_t READ_WRITE_TIMEOUT_MS = 20;

AudioResampler::AudioResampler(size_t input_buffer_size, size_t output_buffer_size)
    : input_buffer_size_(input_buffer_size), output_buffer_size_(output_buffer_size) {
  this->output_transfer_buffer_ = AudioSinkTransferBuffer::create(output_buffer_size);
}

esp_err_t AudioResampler::add_source(std::weak_ptr<ring_buffer::RingBuffer> &input_ring_buffer) {
  // RingBufferAudioSource без копіювання створюється відкладено, під час першого виклику resample(), коли вже є і
  // кільцевий буфер (зберігається тут), і параметри вхідного потоку (задає start()), байдуже, що з'явилося першим.
  this->source_ring_buffer_ = input_ring_buffer.lock();
  if (this->source_ring_buffer_ == nullptr) {
    return ESP_ERR_INVALID_STATE;
  }
  return ESP_OK;
}

esp_err_t AudioResampler::add_sink(std::weak_ptr<ring_buffer::RingBuffer> &output_ring_buffer) {
  if (this->output_transfer_buffer_ != nullptr) {
    this->output_transfer_buffer_->set_sink(output_ring_buffer);
    return ESP_OK;
  }
  return ESP_ERR_NO_MEM;
}

#ifdef USE_SPEAKER
esp_err_t AudioResampler::add_sink(speaker::Speaker *speaker) {
  if (this->output_transfer_buffer_ != nullptr) {
    this->output_transfer_buffer_->set_sink(speaker);
    return ESP_OK;
  }
  return ESP_ERR_NO_MEM;
}
#endif

esp_err_t AudioResampler::start(AudioStreamInfo &input_stream_info, AudioStreamInfo &output_stream_info,
                                uint16_t number_of_taps, uint16_t number_of_filters) {
  this->input_stream_info_ = input_stream_info;
  this->output_stream_info_ = output_stream_info;

  if (this->output_transfer_buffer_ == nullptr) {
    return ESP_ERR_NO_MEM;
  }

  if ((input_stream_info.get_bits_per_sample() > 32) || (output_stream_info.get_bits_per_sample() > 32) ||
      (input_stream_info_.get_channels() != output_stream_info.get_channels())) {
    return ESP_ERR_NOT_SUPPORTED;
  }

  // Одразу відкидаємо розміри кадру, непридатні для вирівнювання джерела без копіювання: тут викликач перевіряє
  // код повернення. Відкладений create() у resample() має власну перевірку, бо вона стоїть до приведення в uint8_t.
  const size_t bytes_per_frame = this->input_stream_info_.frames_to_bytes(1);
  if ((bytes_per_frame == 0) || (bytes_per_frame > RingBufferAudioSource::MAX_ALIGNMENT_BYTES)) {
    return ESP_ERR_NOT_SUPPORTED;
  }

  if ((input_stream_info.get_sample_rate() != output_stream_info.get_sample_rate()) ||
      (input_stream_info.get_bits_per_sample() != output_stream_info.get_bits_per_sample())) {
    this->resampler_ = make_unique<esp_audio_libs::resampler::Resampler>(
        input_stream_info.bytes_to_samples(this->input_buffer_size_),
        output_stream_info.bytes_to_samples(this->output_buffer_size_));

    // Під час зниження частоти дискретизації вмикаємо каскадні біквадратні фільтри проти накладання спектрів
    bool use_pre_filter = output_stream_info.get_sample_rate() < input_stream_info.get_sample_rate();

    esp_audio_libs::resampler::ResamplerConfiguration resample_config = {
        .source_sample_rate = static_cast<float>(input_stream_info.get_sample_rate()),
        .target_sample_rate = static_cast<float>(output_stream_info.get_sample_rate()),
        .source_bits_per_sample = input_stream_info.get_bits_per_sample(),
        .target_bits_per_sample = output_stream_info.get_bits_per_sample(),
        .channels = input_stream_info_.get_channels(),
        .use_pre_or_post_filter = use_pre_filter,
        .subsample_interpolate = false,  // Подвоює навантаження на процесор. Краще збільшити кількість фільтрів
        .number_of_taps = number_of_taps,
        .number_of_filters = number_of_filters,
    };

    if (!this->resampler_->initialize(resample_config)) {
      // Не вдалося виділити внутрішні буфери ресемплера
      return ESP_ERR_NO_MEM;
    }
  }

  return ESP_OK;
}

AudioResamplerState AudioResampler::resample(bool stop_gracefully, int32_t *ms_differential) {
  if (this->audio_source_ == nullptr) {
    // Джерело без копіювання створюємо відкладено, під час першого використання. Читання з вирівнюванням по кадрах
    // гарантує, що багатоканальні кадри ніколи не розриваються на межі завороту кільцевого буфера.
    const size_t bytes_per_frame = this->input_stream_info_.frames_to_bytes(1);
    if ((bytes_per_frame == 0) || (bytes_per_frame > RingBufferAudioSource::MAX_ALIGNMENT_BYTES)) {
      // Параметри потоку не задано або кадр завеликий для вирівнювання; приведення до uint8_t нижче обрізало б
      // його значення, і джерело могло б розривати кадри.
      return AudioResamplerState::FAILED;
    }
    // Передаємо shared_ptr копією, щоб невдалий create() не зачепив source_ring_buffer_; своє посилання
    // звільняємо лише після того, як джерело перейняло володіння.
    this->audio_source_ = RingBufferAudioSource::create(this->source_ring_buffer_, this->input_buffer_size_,
                                                        static_cast<uint8_t>(bytes_per_frame));
    if (this->audio_source_ == nullptr) {
      return AudioResamplerState::FAILED;
    }
    this->source_ring_buffer_.reset();
  }

  if (stop_gracefully) {
    if (!this->audio_source_->has_buffered_data() && (this->output_transfer_buffer_->available() == 0)) {
      return AudioResamplerState::FINISHED;
    }
  }

  if (!this->pause_output_) {
    // Передаємо аудіодані приймачу, не зсуваючи даних у вихідному буфері передачі, щоб уникнути зайвих повільних
    // переміщень
    this->output_transfer_buffer_->transfer_data_to_sink(pdMS_TO_TICKS(READ_WRITE_TIMEOUT_MS), false);
  } else {
    // На паузі блокуємося, щоб не марнувати ресурси процесора
    delay(READ_WRITE_TIMEOUT_MS);
  }

  // Надаємо фрагмент внутрішнього сховища кільцевого буфера. RingBufferAudioSource ігнорує pre_shift
  // (немає проміжного буфера передачі, який треба ущільнювати).
  this->audio_source_->fill(pdMS_TO_TICKS(READ_WRITE_TIMEOUT_MS), false);

  if (this->audio_source_->available() == 0) {
    // Немає відліків для обробки
    return AudioResamplerState::RESAMPLING;
  }

  const size_t bytes_free = this->output_transfer_buffer_->free();
  const uint32_t frames_free = this->output_stream_info_.bytes_to_frames(bytes_free);

  const size_t bytes_available = this->audio_source_->available();
  const uint32_t frames_available = this->input_stream_info_.bytes_to_frames(bytes_available);

  if ((this->input_stream_info_.get_sample_rate() != this->output_stream_info_.get_sample_rate()) ||
      (this->input_stream_info_.get_bits_per_sample() != this->output_stream_info_.get_bits_per_sample())) {
    // Коригуємо підсилення на -3 dB, щоб уникнути кліпінгу через перетворення частоти дискретизації
    esp_audio_libs::resampler::ResamplerResults results =
        this->resampler_->resample(this->audio_source_->data(), this->output_transfer_buffer_->get_buffer_end(),
                                   frames_available, frames_free, -3);

    this->audio_source_->consume(this->input_stream_info_.frames_to_bytes(results.frames_used));
    this->output_transfer_buffer_->increase_buffer_length(
        this->output_stream_info_.frames_to_bytes(results.frames_generated));

    // Перетворення частоти дискретизації дає невелику різницю між тривалістю використаного й створеного звуку.
    // Обчислюємо її в мілісекундах. Зворотний виклик, що передає тривалість відтвореного звуку, за цією різницею
    // перераховує вихідну тривалість у вхідну.
    this->accumulated_frames_used_ += results.frames_used;
    this->accumulated_frames_generated_ += results.frames_generated;

    const int32_t used_ms =
        this->input_stream_info_.frames_to_milliseconds_with_remainder(&this->accumulated_frames_used_);
    const int32_t generated_ms =
        this->output_stream_info_.frames_to_milliseconds_with_remainder(&this->accumulated_frames_generated_);

    *ms_differential = used_ms - generated_ms;

  } else {
    // Перетворення частоти дискретизації не потрібне — копіюємо відліки просто у вихідний буфер передачі
    *ms_differential = 0;

    const size_t bytes_to_transfer = std::min(this->output_stream_info_.frames_to_bytes(frames_free),
                                              this->input_stream_info_.frames_to_bytes(frames_available));

    std::memcpy((void *) this->output_transfer_buffer_->get_buffer_end(), (const void *) this->audio_source_->data(),
                bytes_to_transfer);

    this->audio_source_->consume(bytes_to_transfer);
    this->output_transfer_buffer_->increase_buffer_length(bytes_to_transfer);
  }

  return AudioResamplerState::RESAMPLING;
}

}  // namespace esphome::audio

#endif
