"""Т170 (17.11.2026, власник обрав «Карта памяти»): карта microSD панелі ES3C28P — SDMMC 4 біти (CLK 38, CMD 40, D0 39,
D1 41, D2 48, D3 47; підтяжки 10 к на платі — паспорт плати, журнали SDR і KryonOS).

Окрема задача (стек у PSRAM, ядро 0, низький пріоритет) підключає карту в /sd, стежить, чи її не вийняли, рахує вільне
місце й один раз міряє швидкість. Головний цикл ESPHome не чекає на карту (без карти спроба підключення триває до ~1 с).
Карту панель НІКОЛИ не форматує сама (format_if_mount_failed = false): не та файлова система — лише повідомлення в HA.

ESPHome типово викидає fatfs, sdmmc, esp_driver_sdmmc, wear_levelling — тут вони повертаються. Буфери FAT — у PSRAM
(внутрішньої пам'яті на панелі мінімум 14 КБ), довгі імена (кирилиця) — UTF-8."""
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components.esp32 import add_idf_sdkconfig_option, include_builtin_idf_component
from esphome.const import CONF_ID

DEPENDENCIES = ["esp32"]
CODEOWNERS = []

panel_sd_ns = cg.esphome_ns.namespace("panel_sd")
PanelSd = panel_sd_ns.class_("PanelSd", cg.Component)

CONFIG_SCHEMA = cv.Schema({cv.GenerateID(): cv.declare_id(PanelSd)}).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    for name in ("fatfs", "sdmmc", "esp_driver_sdmmc", "esp_driver_sdspi", "wear_levelling"):
        include_builtin_idf_component(name)
    add_idf_sdkconfig_option("CONFIG_FATFS_LFN_HEAP", True)
    add_idf_sdkconfig_option("CONFIG_FATFS_MAX_LFN", 255)
    add_idf_sdkconfig_option("CONFIG_FATFS_API_ENCODING_UTF_8", True)
    add_idf_sdkconfig_option("CONFIG_FATFS_ALLOC_PREFER_EXTRAM", True)
