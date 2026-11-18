"""Повнодуплексний I2S для ES3C28P: мікрофон і динамік ОДНОЧАСНО на одній шині ES8311 (як у ПОТУЖНОМУ РАДІО).
Штатні i2s_audio-мікрофон і динамік ділять шину під замком і працюють лише по черзі, тож поки звучить відповідь,
слово-пробудження не чути. Тут шина відкрита одразу на запис і відтворення (одна пара каналів IDF), 48 кГц,
одна задача: кожні 10 мс читає мікрофон (зводить до 16 кГц для слова й Assist) і пише в динамік (тиша, коли грати нічого).

echo_cancel: true — віднімання луни, як у ПОТУЖНОМУ РАДІО (yoMic.cpp): esp_aec з ESP-SR тієї ж версії 2.2.0, що в ядрі
Arduino радіо (libesp_audio_processor.a байт у байт). Опора — правий слот АЦП ES8311 (REG44 = 0x58: кодек повертає туди
сигнал свого ЦАП), обидва слоти зводяться до 16 кГц тим самим фільтром. Поки панель говорить, мікрофон чує не себе, а людину."""
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome import pins
from esphome.const import CONF_ID, CONF_SAMPLE_RATE

DEPENDENCIES = ["esp32"]
AUTO_LOAD = ["ring_buffer"]
CODEOWNERS = []

duplex_ns = cg.esphome_ns.namespace("duplex_i2s")
DuplexI2S = duplex_ns.class_("DuplexI2S", cg.Component)

CONF_DUPLEX_I2S_ID = "duplex_i2s_id"
CONF_MCLK_PIN = "mclk_pin"
CONF_BCLK_PIN = "bclk_pin"
CONF_LRCLK_PIN = "lrclk_pin"
CONF_DOUT_PIN = "dout_pin"
CONF_DIN_PIN = "din_pin"
CONF_MIC_CHANNEL = "mic_channel"
CONF_ECHO_CANCEL = "echo_cancel"
CONF_AEC_MODE = "aec_mode"
CONF_AEC_FILTER_LENGTH = "aec_filter_length"

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(DuplexI2S),
        cv.Required(CONF_MCLK_PIN): pins.internal_gpio_output_pin_number,
        cv.Required(CONF_BCLK_PIN): pins.internal_gpio_output_pin_number,
        cv.Required(CONF_LRCLK_PIN): pins.internal_gpio_output_pin_number,
        cv.Required(CONF_DOUT_PIN): pins.internal_gpio_output_pin_number,
        cv.Required(CONF_DIN_PIN): pins.internal_gpio_input_pin_number,
        cv.Optional(CONF_SAMPLE_RATE, default=48000): cv.one_of(48000, int=True),
        cv.Optional(CONF_MIC_CHANNEL, default="left"): cv.one_of("left", "right", lower=True),
        cv.Optional(CONF_ECHO_CANCEL, default=False): cv.boolean,
        # 0 — SR low cost (як у радіо), 1 — SR high perf, 3/4 — VOIP low/high (ті глушать і голос людини сильніше)
        cv.Optional(CONF_AEC_MODE, default=0): cv.one_of(0, 1, 3, 4, int=True),
        # 3 дає вихід гучніший за вхід (замір 10.11) — лише 1, 2, 4, 8
        cv.Optional(CONF_AEC_FILTER_LENGTH, default=4): cv.one_of(1, 2, 4, 8, int=True),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(var.set_pins(config[CONF_MCLK_PIN], config[CONF_BCLK_PIN], config[CONF_LRCLK_PIN],
                        config[CONF_DOUT_PIN], config[CONF_DIN_PIN]))
    cg.add(var.set_sample_rate(config[CONF_SAMPLE_RATE]))
    cg.add(var.set_mic_right(config[CONF_MIC_CHANNEL] == "right"))
    if config[CONF_ECHO_CANCEL]:
        from esphome.components import esp32

        # та сама версія, що в ядрі Arduino ПОТУЖНОГО РАДІО (там віднімання луни перевірене)
        esp32.add_idf_component(name="espressif/esp-sr", ref="2.2.0")
        # ESP-SR вимагає json і spiffs (свої файли моделей; самі моделі панелі не потрібні)
        esp32.include_builtin_idf_component("json")
        esp32.include_builtin_idf_component("spiffs")
        cg.add_define("USE_DUPLEX_AEC")
        cg.add(var.set_aec(config[CONF_AEC_MODE], config[CONF_AEC_FILTER_LENGTH]))
