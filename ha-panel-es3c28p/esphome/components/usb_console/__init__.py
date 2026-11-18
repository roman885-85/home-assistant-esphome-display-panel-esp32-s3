"""Консоль USB панелі (як у радіо): самоперевірка без мережі й без рук власника.
Команди рядком у порт USB Serial/JTAG (той самий, що й журнал):
  shot              — знімок екрана (кадр pui): «@@SHOT w h 565 <байт>», далі сирі пікселі RGB565, потім «@@END»
  tap X Y [мс]      — натиск у точку (тим самим шляхом, що й палець: touch_latch → pui / меню)
  drag X1 Y1 X2 Y2 [мс] — проведення пальцем
  інше              — у тригер on_command (рядок x): сторінки, пробні дані тощо
Відповіді — рядки «@@ …». Порт відкривати без перезапуску плати (tools/panel.py)."""
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome import automation
from esphome.const import CONF_ID, CONF_TRIGGER_ID

DEPENDENCIES = ["logger", "esp32"]
CODEOWNERS = []

usb_ns = cg.esphome_ns.namespace("usb_console")
UsbConsole = usb_ns.class_("UsbConsole", cg.Component)
CommandTrigger = usb_ns.class_("CommandTrigger", automation.Trigger.template(cg.std_string))
CONF_ON_COMMAND = "on_command"

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(UsbConsole),
        cv.Optional(CONF_ON_COMMAND): automation.validate_automation(
            {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(CommandTrigger)}
        ),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    for conf in config.get(CONF_ON_COMMAND, []):
        trig = cg.new_Pvariable(conf[CONF_TRIGGER_ID], var)
        await automation.build_automation(trig, [(cg.std_string, "x")], conf)
