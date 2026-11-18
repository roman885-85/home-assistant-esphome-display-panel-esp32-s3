#pragma once

#ifdef USE_ESP32

#include "audio_pipeline.h"

#include "esphome/components/audio/audio.h"
#include "esphome/components/media_player/media_player.h"
#include "esphome/components/speaker/speaker.h"

#include "esphome/core/automation.h"
#include "esphome/core/component.h"
#include "esphome/core/defines.h"
#include "esphome/core/preferences.h"

#ifdef USE_OTA_STATE_LISTENER
#include "esphome/components/ota/ota_backend.h"
#endif

#include <deque>
#include <functional>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>

namespace esphome::speaker {

struct MediaCallCommand {
  optional<media_player::MediaPlayerCommand> command;
  optional<float> volume;
  optional<bool> announce;
  optional<std::string *> url;  // Після отримання цієї структури з черги треба видалити вручну
  optional<const audio::AudioFile *> file;
  optional<bool> enqueue;
};

struct PlaylistItem {
  optional<std::string> url;
  optional<const audio::AudioFile *> file;
};

struct VolumeRestoreState {
  float volume;
  bool is_muted;
};

class SpeakerMediaPlayer final : public Component,
                                 public media_player::MediaPlayer
#ifdef USE_OTA_STATE_LISTENER
    ,
                                 public ota::OTAGlobalStateListener
#endif
{
 public:
  float get_setup_priority() const override { return esphome::setup_priority::PROCESSOR; }
  void setup() override;
  void loop() override;

#ifdef USE_OTA_STATE_LISTENER
  void on_ota_global_state(ota::OTAState state, float progress, uint8_t error, ota::OTAComponent *comp) override;
#endif

  // Реалізації методів MediaPlayer
  media_player::MediaPlayerTraits get_traits() override;
  bool is_muted() const override { return this->is_muted_; }

  void set_buffer_size(size_t buffer_size) { this->buffer_size_ = buffer_size; }
  void set_task_stack_in_psram(bool task_stack_in_psram) { this->task_stack_in_psram_ = task_stack_in_psram; }

  // На скільки відсотків збільшувати чи зменшувати гучність за командами «гучніше» й «тихіше»
  void set_volume_increment(float volume_increment) { this->volume_increment_ = volume_increment; }

  // Початкова гучність під час першого запуску, коли збереженої гучності ще немає
  void set_volume_initial(float volume_initial) { this->volume_initial_ = volume_initial; }

  void set_volume_max(float volume_max) { this->volume_max_ = volume_max; }
  void set_volume_min(float volume_min) { this->volume_min_ = volume_min; }

  void set_announcement_speaker(Speaker *announcement_speaker) { this->announcement_speaker_ = announcement_speaker; }
  void set_announcement_format(const media_player::MediaPlayerSupportedFormat &announcement_format) {
    this->announcement_format_ = announcement_format;
  }
  void set_media_speaker(Speaker *media_speaker) { this->media_speaker_ = media_speaker; }
  void set_media_format(const media_player::MediaPlayerSupportedFormat &media_format) {
    this->media_format_ = media_format;
  }

  Trigger<> *get_mute_trigger() { return &this->mute_trigger_; }
  Trigger<> *get_unmute_trigger() { return &this->unmute_trigger_; }
  Trigger<float> *get_volume_trigger() { return &this->volume_trigger_; }

  void play_file(const audio::AudioFile *media_file, bool announcement, bool enqueue);

  void set_playlist_delay_ms(AudioPipelineType pipeline_type, uint32_t delay_ms);

  // Режим радіо панелі (13.11, Т105). Плеєр з одним конвеєром не змінює стан, коли новий потік перебиває старий (радіо →
  // оголошення): «оголошення» як було, так і лишається. Тому прошивка впізнає, ЩО саме зараз у динаміку, за адресою
  // останнього запущеного потоку (порожня — файл із пам'яті панелі) і номером запуску (зростає з кожним новим потоком).
  // Зворотний виклик — у ту саму мить, коли потік запускається (до першого звуку): гучність радіо/оголошення.
  const std::string &current_url() const { return this->current_url_; }
  uint32_t play_seq() const { return this->play_seq_; }
  void set_start_callback(std::function<void(const std::string &)> &&cb) { this->start_cb_ = std::move(cb); }
  // у мить, коли плеєр виконує команду «стоп» (з HA, з прошивки) — радіо відрізняє «зупинив користувач» від «потік обірвався»
  void set_stop_callback(std::function<void()> &&cb) { this->stop_cb_ = std::move(cb); }
  // «відтворити» з HA БЕЗ позначки оголошення (медіабраузер, картка плеєра): це не оголошення — прошивка забирає адресу в
  // режим радіо (true) або лишає плеєру (false). 13.11 23:03 такий запуск ішов як оголошення: обриви, «оголошення без звуку»
  // і непрошений повтор останнього сповіщення.
  void set_media_callback(std::function<bool(const std::string &)> &&cb) { this->media_cb_ = std::move(cb); }
  // останнє відкрите за адресою — файл відомої довжини (він скінчиться), а не потік
  bool last_stream_finite() const;

 protected:
  void note_start_(const std::string &url);
  std::string current_url_;
  uint32_t play_seq_{0};
  std::function<void(const std::string &)> start_cb_;
  std::function<void()> stop_cb_;
  std::function<bool(const std::string &)> media_cb_;

  // Отримує команди від HA або від компонента голосового помічника
  // Надсилає команди в media_control_commanda_queue_
  void control(const media_player::MediaPlayerCall &call) override;

  /// @brief Оновлює this->volume і, якщо publish = true, зберігає гучність і стан «без звуку» у флеш для відновлення.
  void set_volume_(float volume, bool publish = true);

  /// @brief Задає стан «без звуку». Якщо звук вмикається, відновлює попередню гучність. Завжди зберігає гучність і
  /// стан «без звуку» у флеш для відновлення.
  /// @param mute_state Якщо true, звук буде вимкнено. Якщо false, звук буде ввімкнено
  void set_mute_state_(bool mute_state);

  /// @brief Зберігає поточну гучність і стан «без звуку» у флеш для відновлення.
  void save_volume_restore_state_();

  /// Повертає true, якщо в медіаплеєра визначено лише конвеєр оголошень, і false, якщо визначено обидва конвеєри —
  /// оголошень і медіа.
  inline bool single_pipeline_() { return (this->media_speaker_ == nullptr); }

  /// Зупиняє медіаконвеєр і опитує, доки він не зупиниться, щоб зняти паузу без чутного збою.
  void stop_and_unpause_media_();

  // Обробляє команди з media_control_command_queue_.
  void watch_media_commands_();

  std::unique_ptr<AudioPipeline> announcement_pipeline_;
  std::unique_ptr<AudioPipeline> media_pipeline_;
  Speaker *media_speaker_{nullptr};
  Speaker *announcement_speaker_{nullptr};

  optional<media_player::MediaPlayerSupportedFormat> media_format_;
  AudioPipelineState media_pipeline_state_{AudioPipelineState::STOPPED};
  bool media_repeat_one_{false};
  // Ставиться в разі помилки медіаконвеєра, споживається під час його зупинки, щоб відкинути невдалий елемент
  bool media_item_failed_{false};
  uint32_t media_playlist_delay_ms_{0};

  optional<media_player::MediaPlayerSupportedFormat> announcement_format_;
  AudioPipelineState announcement_pipeline_state_{AudioPipelineState::STOPPED};
  bool announcement_repeat_one_{false};
  // Ставиться в разі помилки конвеєра оголошень, споживається під час його зупинки, щоб відкинути невдалий елемент
  bool announcement_item_failed_{false};
  uint32_t announcement_playlist_delay_ms_{0};

  QueueHandle_t media_control_command_queue_;

  std::deque<PlaylistItem> announcement_playlist_;
  std::deque<PlaylistItem> media_playlist_;

  size_t buffer_size_;

  bool task_stack_in_psram_;

  bool is_paused_{false};
  bool is_muted_{false};
#ifdef USE_SPEAKER_MEDIA_PLAYER_ON_OFF
  bool is_turn_off_{false};
#endif
  uint8_t unpause_media_remaining_{0};
  uint8_t unpause_announcement_remaining_{0};

  // На скільки змінювати гучність за командами «гучніше»/«тихіше»
  float volume_increment_;

  // Початкова гучність, яку бере Setup, коли попередню гучність не збережено
  float volume_initial_;

  float volume_max_;
  float volume_min_;

  // Для збереження гучності/стану «без звуку», щоб відновити їх після перезавантаження
  ESPPreferenceObject pref_;

  Trigger<> mute_trigger_;
  Trigger<> unmute_trigger_;
  Trigger<float> volume_trigger_;
};

}  // namespace esphome::speaker

#endif
