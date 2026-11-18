"""Дотики від components/radio_touch (код ПОТУЖНОГО РАДІО) → екран панелі (components/pui) і меню з радіо.
Поворот координат матриці (240×320) у екранні (320×240, поворот 90°), поправка калібрування (set_correction) і
калібрування на екрані (calib_start, чотири позначки) — як у ПОТУЖНОМУ РАДІО: біля країв FT6336 цієї плати занижує
координату. Журнал дотиків (рівень INFO) — де торкнулись і відпустили. Натиски, жести й прокрутку розпізнає pui
(до 07.11 тут була черга для LVGL — LVGL з панелі вирізано)."""
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.const import CONF_ID

tl_ns = cg.esphome_ns.namespace("touch_latch")
TouchLatch = tl_ns.class_("TouchLatch", cg.Component)

CONF_SCROLL_LIMIT = "scroll_limit"

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(TouchLatch),
        # поріг «з рухом» у журналі (pui рахує свій: 24 точки)
        cv.Optional(CONF_SCROLL_LIMIT, default=20): cv.int_range(1, 100),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(var.set_scroll_limit(config[CONF_SCROLL_LIMIT]))
