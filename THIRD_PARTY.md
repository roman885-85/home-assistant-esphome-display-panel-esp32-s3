# Сторонній код і матеріали / Third-party code

| Що | Де в репозиторії | Ліцензія |
|---|---|---|
| ESPHome — доопрацьовані копії компонентів `audio`, `speaker`, `http_request`, `micro_wake_word`, `voice_assistant`, `spi`, `font` | `ha-panel-es3c28p/esphome/components/…` | C++ — GPL-3.0, Python — MIT ([ESPHome License](https://github.com/esphome/esphome/blob/dev/LICENSE)); наші зміни позначено коментарями з датами |
| cpp-httplib (Yuji Hirose) | `ha-panel-es3c28p/esphome/components/http_request/httplib.h` | MIT (заголовок у файлі збережено дослівно) |
| Графіка й меню «Потужного радіо» (m2gfx, m2ui) | `ha-panel-es3c28p/esphome/components/m2menu`, `pui` | власний код автора |
| Шрифти Roboto (Apache-2.0) і Montserrat (SIL OFL 1.1) — растрові таблиці | `ha-panel-es3c28p/esphome/components/m2menu/font_*.h` | ліцензії шрифтів |
| Фрази голосу в прошивці й пакеті голосу без HA | `ha-panel-es3c28p/esphome/sounds/` | синтезовано Microsoft Edge TTS (голос Поліна) |
| Інтеграції Home Assistant (`online_assistant`, `outage_schedule`, `panel_tunnel`) | `homeassistant/custom_components/` | власний код, GPL-3.0 |

Решта — власний код автора, GPL-3.0 (див. `LICENSE`).
