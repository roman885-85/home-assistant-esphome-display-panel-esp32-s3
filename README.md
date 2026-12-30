# Home Assistant + ESPHome touch display wall panel (ESP32-S3) — smart home with inverter, JK BMS battery and Ukrainian voice assistant

[☕ Пригостити автора кавою · Buy the author a coffee](https://ko-fi.com/romanbarakov)

**English summary.** A complete, working smart-home setup: a **2.8″ ESP32-S3 touch display wall panel** (board
ES3C28P) running **ESPHome** with custom components (own fast renderer without LVGL, menus, full-duplex audio with
echo cancellation, SD card, deep sleep on low battery), and the **Home Assistant** side: off-grid/backup power
monitoring (hybrid inverter via EyeBond logger, **JK BMS** over Bluetooth through the panel, Tuya **Wi-Fi breaker /
energy meter** via Tuya Local), notifications to Telegram and to the panel (voice + table popups), a **voice assistant
in Ukrainian** (on-device wake words, Speech-to-Phrase offline commands, LLM assistant with live home state), power
outage schedule, air-raid alerts, radio and media library on the panel, remote access through Cloudflare.
Documentation is in Ukrainian (`docs/` in each folder, also as PDF).

Keywords: home assistant display, esphome touch screen, esp32-s3 wall panel, smart home dashboard, voice assistant,
micro wake word, jk-bms, solar inverter, tuya breaker, energy monitoring, ukrainian.

---

# Розумний дім: Home Assistant і настінна сенсорна панель на ESP32-S3 (ESPHome)

Готовий робочий набір для дому з резервним живленням: **настінна панель 2,8″** на ESP32-S3 (плата ES3C28P) з
прошивкою ESPHome і власними компонентами, та **Home Assistant**: інвертор, батарея з JK BMS, автомат на вводі
(Tuya), сповіщення в Telegram і на панелі, голосовий помічник українською, графік відключень, тривоги, радіо й
медіатека. Усе з документацією українською, знімками екрана, інструментами збирання для macOS, Linux і Windows.

| Панель: енергія | Панель: дім | Панель: батарея | HA: енергія |
|---|---|---|---|
| ![](ha-panel-es3c28p/docs/img/panel-energiia.png) | ![](ha-panel-es3c28p/docs/img/panel-dim.png) | ![](ha-panel-es3c28p/docs/img/panel-bms.png) | ![](homeassistant/docs/img/ha-energiia.jpg) |

## Що всередині

| Тека | Що це | Почати з |
|---|---|---|
| [`ha-panel-es3c28p/`](ha-panel-es3c28p/) | прошивка панелі (ESPHome), свої компоненти, інструменти збирання й прошивки | [README](ha-panel-es3c28p/README.md), [ФУНКЦІЇ](ha-panel-es3c28p/docs/ФУНКЦІЇ.md), [ЗБІРКА](ha-panel-es3c28p/docs/ЗБІРКА.md) |
| [`homeassistant/`](homeassistant/) | свої інтеграції HA, генератори автоматизацій і панелей, шаблони, голосові команди | [README](homeassistant/README.md), [АРХІТЕКТУРА](homeassistant/docs/АРХІТЕКТУРА.md), [ОБЛАДНАННЯ](homeassistant/docs/ОБЛАДНАННЯ.md), [ВСТАНОВЛЕННЯ](homeassistant/docs/ВСТАНОВЛЕННЯ.md) |

Документація в PDF: `ha-panel-es3c28p/docs/ДОКУМЕНТАЦІЯ-ПАНЕЛЬ.pdf`, `homeassistant/docs/ДОКУМЕНТАЦІЯ-HA.pdf`.

## Швидкий старт

```bash
git clone https://github.com/roman885-85/home-assistant-esphome-display-panel-esp32-s3 ~/Documents/ha-public
# інструменти шукають теки поруч у ~/Documents — посилання на них:
ln -s ~/Documents/ha-public/homeassistant ~/Documents/homeassistant
ln -s ~/Documents/ha-public/ha-panel-es3c28p ~/Documents/ha-panel-es3c28p
cd ~/Documents/ha-panel-es3c28p
python3 tools/setup/setup_env.py                         # ESPHome 2026.10.1 (точна версія)
cp esphome/secrets.example.yaml esphome/secrets.yaml     # ваші Wi-Fi і ключі
python3 tools/build.py && python3 tools/flash.py --mac <MAC вашої плати>
```

Windows: замість `ln -s` — `mklink /J`, шлях проєкту без кирилиці й пробілів (докладно — `ha-panel-es3c28p/docs/ЗБІРКА.md`).
Редактор — VS Code (налаштування й задачі в `.vscode/` кожної теки).

## Під свій дім

Назви сутностей і адреси тут — як у домі автора (інвертор Anenji 4200, JK BMS, автомат TOMPD-63LW, громада для
тривог…). Що змінити — `homeassistant/docs/ВСТАНОВЛЕННЯ.md` (розділ «Що змінити для іншого об'єкта») і
`ha-panel-es3c28p/docs/ІНШИЙ_HA.md`. Особисті дані автора прибрано: домен — `ha.example.com`, MAC-адреси —
`AA:BB:CC:DD:EE:NN`, секретів у репозиторії немає (зразки — `secrets.example.yaml`).

## Ліцензія

GPL-3.0 (див. `LICENSE`; сторонній код — `THIRD_PARTY.md`).
