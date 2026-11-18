"""Інтерфейс панелі без LVGL (власник 07.11.2026: «путь один — LVGL вырезать полностью», «используй векторное ускорение
и оптимизацию как в радио»; «быстро работает графика в проекте для глухих — оттуда тоже есть что взять»).

Як у передавачі для слабочуючих (hearing-link: rxstrip.h) і ПОТУЖНОМУ РАДІО (m2): сцена малюється примітивами зі
згладженим краєм (m2::Gfx радіо) один раз за кадр у кадр у PSRAM; кадр порівнюється з тим, що на екрані, за
відбитками плиток, і змінені шматки йдуть на екран двома смугами у внутрішній пам'яті через DMA (байти
переставляються векторними командами ESP32-S3). Малює окрема задача дисплея (як у радіо), дотики й дані — з головного
циклу через черги. Меню «Налаштування» (m2menu, код радіо) малюється тією ж задачею через той самий вивід."""
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import esp32
from esphome.const import CONF_ID

DEPENDENCIES = ["esp32", "touch_latch", "font"]
CODEOWNERS = []

pui_ns = cg.esphome_ns.namespace("pui")
Pui = pui_ns.class_("Pui", cg.Component)
touch_latch_ns = cg.esphome_ns.namespace("touch_latch")
font_ns = cg.esphome_ns.namespace("font")
Font = font_ns.class_("Font")

CONF_CS_PIN = "cs_pin"
CONF_DC_PIN = "dc_pin"
CONF_DATA_RATE = "data_rate"
CONF_LINES = "lines"
CONF_TOUCH_LATCH_ID = "touch_latch_id"
CONF_FONTS = "fonts"
# шрифти розмітки (ті самі, що були в LVGL): текст 14 і 16, заголовок 20, великі цифри 40, значки 20 і 40,
# сцени погоди (Б79): головний гліф 30/46 і частинки 12/18
FONT_KEYS = ["s", "m", "t", "xl", "icon", "big", "wx_m", "wx_l", "wx_ps", "wx_pl"]

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(Pui),
        cv.Required(CONF_TOUCH_LATCH_ID): cv.use_id(touch_latch_ns.class_("TouchLatch")),
        # ті самі виводи, що в mipi_spi (він лише ініціалізує екран і далі їх не чіпає)
        cv.Required(CONF_CS_PIN): cv.int_range(0, 48),
        cv.Required(CONF_DC_PIN): cv.int_range(0, 48),
        cv.Optional(CONF_DATA_RATE, default="40MHz"): cv.frequency,
        cv.Optional(CONF_LINES, default=17): cv.int_range(8, 120),
        cv.Required(CONF_FONTS): cv.Schema({cv.Required(k): cv.use_id(Font) for k in FONT_KEYS}),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    esp32.include_builtin_idf_component("esp_lcd")
    # Т102 (12.11): статичні дані прошивки (main.cpp, меню) — у PSRAM: фрагмент компонувальника idf_components/panel_mem
    # (діє з CONFIG_SPIRAM_ALLOW_BSS_SEG_EXTERNAL_MEMORY; без нього — нічого не міняє)
    from pathlib import Path

    esp32.add_idf_component(
        name="panel_mem", path=str(Path(__file__).resolve().parent.parent.parent / "idf_components" / "panel_mem")
    )
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    tl = await cg.get_variable(config[CONF_TOUCH_LATCH_ID])
    cg.add(var.set_touch(tl))
    cg.add(var.set_pins(config[CONF_CS_PIN], config[CONF_DC_PIN]))
    cg.add(var.set_data_rate(int(config[CONF_DATA_RATE])))
    cg.add(var.set_lines(config[CONF_LINES]))
    fonts = [await cg.get_variable(config[CONF_FONTS][k]) for k in FONT_KEYS]
    cg.add(var.set_fonts(*fonts))
