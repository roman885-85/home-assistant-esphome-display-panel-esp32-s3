import logging

import esphome.codegen as cg
from esphome.components import ble_client
import esphome.config_validation as cv
from esphome.const import CONF_ID, CONF_THROTTLE

_LOGGER = logging.getLogger(__name__)

CODEOWNERS = ["@syssi", "@txubelaxu"]
DOMAIN = "jk_bms_ble"
DEPENDENCIES = ["ble_client"]
AUTO_LOAD = [
    "binary_sensor",
    "button",
    "number",
    "select",
    "sensor",
    "switch",
    "text_sensor",
]
MULTI_CONF = True


def deprecated_renames(renames: dict[str, str]):
    def validator(config):
        config = config.copy()
        for old, new in renames.items():
            if old in config:
                if new in config:
                    raise cv.Invalid(
                        f"Cannot specify both '{old}' and '{new}'; use only '{new}'.",
                        path=[old],
                    )
                _LOGGER.warning(
                    "'%s' is deprecated, use '%s' instead. Will be removed in a future release.",
                    old,
                    new,
                )
                config[new] = config.pop(old)
        return config

    return validator


CONF_JK_BMS_BLE_ID = "jk_bms_ble_id"
CONF_PROTOCOL_VERSION = "protocol_version"
CONF_ERROR_OVERRIDES = "error_overrides"

# fmt: off
DEFAULT_ERRORS_JK02 = (
    "Wire resistance",                      # біт 0
    "MOSFET overtemperature",               # біт 1
    "Cell count is not equal to settings",  # біт 2
    "",                                     # біт 3 (раніше: "Current sensor anomaly")
    "Battery is fully charged",             # біт 4
    "Battery pack overvoltage",             # біт 5
    "Charge overcurrent",                   # біт 6
    "Charge short circuit",                 # біт 7
    "Charge overtemperature",               # біт 8
    "Charge undertemperature",              # біт 9
    "Coprocessor communication error",      # біт 10
    "Cell undervoltage",                    # біт 11
    "Battery pack undervoltage",            # біт 12
    "Discharge overcurrent",                # біт 13
    "Discharge short circuit",              # біт 14
    "Discharge overtemperature",            # біт 15
    "Charging MOSFET abnormal",             # біт 16
    "Discharging MOSFET abnormal",          # біт 17
    "GPS disconnected",                     # біт 18
    "Modify password in time",              # біт 19
    "Discharge on failed",                  # біт 20
    "Battery overtemperature",              # біт 21
    "Temperature sensor anomaly",           # біт 22
    "PL module anomaly",                    # біт 23
    "SCP release failed",                   # біт 24
    "Discharge OCP II",                     # біт 25
    "Discharge OCP III",                    # біт 26
    "Discharge undertemperature alarm",     # біт 27
    "GPS remote lock",                      # біт 28
    "",                                     # біт 29
    "",                                     # біт 30
    "",                                     # біт 31
)
# fmt: on
MAX_ERROR_BIT = len(DEFAULT_ERRORS_JK02) - 1


def error_overrides(value):
    # Звичайна схема {cv.int_range(...): cv.string_strict} відхиляє біт поза діапазоном
    # повідомленням voluptuous "extra keys not allowed", яке користувачеві нічого не каже.
    value = cv.Schema({cv.string: cv.string_strict})(value)

    overrides = {}
    for key, label in value.items():
        try:
            bit = cv.int_(key)
        except cv.Invalid:
            raise cv.Invalid(
                f"'{key}' is not a valid error bit, expected a number between 0 and {MAX_ERROR_BIT}",
                path=[key],
            ) from None
        if not 0 <= bit <= MAX_ERROR_BIT:
            raise cv.Invalid(
                f"Error bit {bit} is out of range, must be between 0 and {MAX_ERROR_BIT}",
                path=[key],
            )
        # Завантажувач YAML уже перетворює ключі без лапок, як-от 0x1, на "1" і відхиляє
        # дублікати. Записи в лапках ("0x1", "01", " 1") надходять до нас як є; приймаємо
        # лише звичайну десяткову форму, щоб два ключі ніколи не позначали той самий біт.
        if key != str(bit):
            raise cv.Invalid(f"Write error bit '{key}' as {bit}", path=[key])
        overrides[bit] = label

    return overrides


jk_bms_ble_ns = cg.esphome_ns.namespace("jk_bms_ble")
JkBmsBle = jk_bms_ble_ns.class_(
    "JkBmsBle", ble_client.BLEClientNode, cg.PollingComponent
)

ProtocolVersion = jk_bms_ble_ns.enum("ProtocolVersion")
PROTOCOL_VERSION_OPTIONS = {
    "JK04": ProtocolVersion.PROTOCOL_VERSION_JK04,
    "JK02_24S": ProtocolVersion.PROTOCOL_VERSION_JK02_24S,
    "JK02_32S": ProtocolVersion.PROTOCOL_VERSION_JK02_32S,
}

JK_BMS_BLE_COMPONENT_SCHEMA = cv.Schema(
    {
        cv.GenerateID(CONF_JK_BMS_BLE_ID): cv.use_id(JkBmsBle),
    }
)

CONFIG_SCHEMA = cv.All(
    cv.require_esphome_version(2026, 1, 0),
    cv.Schema(
        {
            cv.GenerateID(): cv.declare_id(JkBmsBle),
            cv.Required(CONF_PROTOCOL_VERSION): cv.enum(
                PROTOCOL_VERSION_OPTIONS, upper=True
            ),
            cv.Optional(
                CONF_THROTTLE, default="2s"
            ): cv.positive_time_period_milliseconds,
            cv.Optional(CONF_ERROR_OVERRIDES): error_overrides,
        }
    )
    .extend(ble_client.BLE_CLIENT_SCHEMA)
    .extend(cv.polling_component_schema("5s")),
)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    await ble_client.register_ble_node(var, config)

    cg.add(var.set_throttle(config[CONF_THROTTLE]))
    cg.add(var.set_protocol_version(config[CONF_PROTOCOL_VERSION]))

    errors_jk02 = list(DEFAULT_ERRORS_JK02)
    for bit, label in config.get(CONF_ERROR_OVERRIDES, {}).items():
        errors_jk02[bit] = label

    arr_name = f"{config[CONF_ID]}_ERRORS_JK02"
    entries = ", ".join(str(cg.safe_exp(label)) for label in errors_jk02)
    cg.add_global(
        cg.RawStatement(
            f"static constexpr const char *const {arr_name}[] = {{{entries}}};"
        )
    )
    cg.add(var.set_errors_jk02_table(cg.RawExpression(arr_name), len(errors_jk02)))
