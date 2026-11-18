"""Меню з ПОТУЖНОГО РАДІО (source/yoRadio/src/m2) на панелі: «Налаштування» малює й веде саме меню радіо — дотик,
прокрутка зі згладженням, накат, пружини, хвиля, перемикачі й повзунки, як у радіо (власник 04.11.2026: «в радио работа
с меню была отработана, возьми оттуда код работы»). Вивід — смуги й DMA компонента pui (екран без LVGL, 07.11): меню
малює задача дисплея pui, поки воно відкрите; дотики — з touch_latch через pui. Сторінки — panel_pages.cpp і
panel_wifi.cpp (дані — сутності панелі, прив'язуються в on_boot: m2menu::B.…)."""
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.const import CONF_ID

DEPENDENCIES = ["pui", "touch_latch"]

m2_ns = cg.esphome_ns.namespace("m2menu")
M2Menu = m2_ns.class_("M2Menu", cg.Component)
pui_ns = cg.esphome_ns.namespace("pui")
touch_latch_ns = cg.esphome_ns.namespace("touch_latch")

CONF_PUI_ID = "pui_id"
CONF_TOUCH_LATCH_ID = "touch_latch_id"

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(M2Menu),
        cv.Required(CONF_PUI_ID): cv.use_id(pui_ns.class_("Pui")),
        cv.Required(CONF_TOUCH_LATCH_ID): cv.use_id(touch_latch_ns.class_("TouchLatch")),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    ui = await cg.get_variable(config[CONF_PUI_ID])
    tl = await cg.get_variable(config[CONF_TOUCH_LATCH_ID])
    cg.add(var.set_parents(ui, tl))
