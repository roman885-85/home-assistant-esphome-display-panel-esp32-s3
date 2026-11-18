"""Сенсор FT6336 — код ПОТУЖНОГО РАДІО цілком (власник 05.11: «возьми весь код работы с радио — там все идеально
работает»): читання — src/FT6336_Touchscreen/yoFT6336.cpp (стан 0x02, потім кожна точка окремо по 4 байти, без
відбору подій), опитування й розбір — src/core/touchscreen.cpp (раз на >10 мс, натиск → ведення → відпускання в
останній точці; дотик до пригашеного екрана лише будить його і до відпускання нічого не натискає).
Дотик іде в touch_latch: там меню з радіо (components/m2menu) або LVGL, поправка калібрування й журнал.
Перерахунок сирих координат — той самий, що робив штатний touchscreen ESPHome (calibration x/y min/max), тож пальці
влучають туди ж, куди й раніше."""
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome import automation
from esphome.components import i2c
from esphome.const import CONF_ID

DEPENDENCIES = ["i2c", "touch_latch"]

ns = cg.esphome_ns.namespace("radio_touch")
RadioTouch = ns.class_("RadioTouch", cg.Component, i2c.I2CDevice)
tl_ns = cg.esphome_ns.namespace("touch_latch")
TouchLatch = tl_ns.class_("TouchLatch", cg.Component)

CONF_TOUCH_LATCH_ID = "touch_latch_id"
CONF_X_MIN, CONF_X_MAX, CONF_Y_MIN, CONF_Y_MAX = "x_min", "x_max", "y_min", "y_max"
CONF_ON_TOUCH = "on_touch"

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(RadioTouch),
        cv.Required(CONF_TOUCH_LATCH_ID): cv.use_id(TouchLatch),
        cv.Optional(CONF_X_MIN, default=0): cv.int_range(0, 4095),
        cv.Optional(CONF_X_MAX, default=240): cv.int_range(1, 4095),
        cv.Optional(CONF_Y_MIN, default=0): cv.int_range(0, 4095),
        cv.Optional(CONF_Y_MAX, default=320): cv.int_range(1, 4095),
        cv.Optional(CONF_ON_TOUCH): automation.validate_automation(single=True),
    }
).extend(cv.COMPONENT_SCHEMA).extend(i2c.i2c_device_schema(0x38))


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    await i2c.register_i2c_device(var, config)
    cg.add(var.set_latch(await cg.get_variable(config[CONF_TOUCH_LATCH_ID])))
    cg.add(var.set_calibration(config[CONF_X_MIN], config[CONF_X_MAX], config[CONF_Y_MIN], config[CONF_Y_MAX]))
    if conf := config.get(CONF_ON_TOUCH):
        await automation.build_automation(var.get_touch_trigger(), [], conf)
