"""Мікрофон повнодуплексної шини: 16 кГц, моно, 16 біт (зведено з 48 кГц фільтром) — для micro_wake_word і Assist."""
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import audio, microphone
from esphome.const import CONF_BITS_PER_SAMPLE, CONF_ID, CONF_NUM_CHANNELS, CONF_SAMPLE_RATE

from . import CONF_DUPLEX_I2S_ID, DuplexI2S, duplex_ns

DEPENDENCIES = ["duplex_i2s"]
DuplexMicrophone = duplex_ns.class_("DuplexMicrophone", microphone.Microphone, cg.Component)


def _limits(config):
    config[CONF_SAMPLE_RATE] = 16000
    config[CONF_BITS_PER_SAMPLE] = 16
    config[CONF_NUM_CHANNELS] = 1
    audio.set_stream_limits(min_bits_per_sample=16, max_bits_per_sample=16, min_channels=1, max_channels=1,
                            min_sample_rate=16000, max_sample_rate=16000)(config)
    return config


CONFIG_SCHEMA = cv.All(
    microphone.MICROPHONE_SCHEMA.extend(
        {
            cv.GenerateID(): cv.declare_id(DuplexMicrophone),
            cv.GenerateID(CONF_DUPLEX_I2S_ID): cv.use_id(DuplexI2S),
            # Т88: вхід для помічника (звук лише коли говорить людина в режимі перехоплення тиші)
            cv.Optional("va", default=False): cv.boolean,
        }
    ).extend(cv.COMPONENT_SCHEMA),
    _limits,
)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    await microphone.register_microphone(var, config)
    hub = await cg.get_variable(config[CONF_DUPLEX_I2S_ID])
    if config["va"]:
        cg.add(hub.set_microphone_va(var))
    else:
        cg.add(hub.set_microphone(var))
