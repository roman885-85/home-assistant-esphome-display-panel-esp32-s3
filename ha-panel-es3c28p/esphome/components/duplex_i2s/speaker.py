"""Динамік повнодуплексної шини: приймає 16-бітний звук 8–48 кГц (моно або стерео) у кільцевий буфер;
у 48 кГц шини перераховує сам (кубічна інтерполяція, duplex_i2s.cpp: DuplexSpeaker::pull)."""
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import audio, speaker
from esphome.const import CONF_ID

from . import CONF_DUPLEX_I2S_ID, DuplexI2S, duplex_ns

DEPENDENCIES = ["duplex_i2s"]
DuplexSpeaker = duplex_ns.class_("DuplexSpeaker", speaker.Speaker, cg.Component)
CONF_BUFFER_DURATION = "buffer_duration"


def _limits(config):
    audio.set_stream_limits(min_bits_per_sample=16, max_bits_per_sample=16, min_channels=1, max_channels=2,
                            min_sample_rate=8000, max_sample_rate=48000)(config)
    return config


CONFIG_SCHEMA = cv.All(
    speaker.SPEAKER_SCHEMA.extend(
        {
            cv.GenerateID(): cv.declare_id(DuplexSpeaker),
            cv.GenerateID(CONF_DUPLEX_I2S_ID): cv.use_id(DuplexI2S),
            cv.Optional(CONF_BUFFER_DURATION, default="500ms"): cv.positive_time_period_milliseconds,
        }
    ).extend(cv.COMPONENT_SCHEMA),
    _limits,
)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    await speaker.register_speaker(var, config)
    hub = await cg.get_variable(config[CONF_DUPLEX_I2S_ID])
    cg.add(hub.set_speaker(var))
    cg.add(var.set_buffer_duration(config[CONF_BUFFER_DURATION]))
