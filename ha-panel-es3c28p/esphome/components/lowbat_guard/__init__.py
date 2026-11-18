"""Сон панелі при розрядженому акумуляторі (власник 15.11.2026) — правила в lowbat_logic.h, залізо в lowbat_guard.cpp.

Перевірка на старті має бути в main.cpp РАНІШЕ за safe_mode: він на кожному запуску пише лічильник невдалих запусків у
флеш і після 10 «коротких» запусків вмикає безпечний режим — а пробудження для виміру раз на хвилину для нього саме такі.
Пріоритет коду 50,5: після preferences (51 — NVS уже відкрито) і перед safe_mode (50).

16.11 (власник: «анимация должна появиться сразу без касания на 10 сек, как только подключится зарядка»): вимкнену
панель стереже співпроцесор ULP (FSM) — міряє акумулятор кожні 0,1 с і будить при стрибку від зарядника. Для нього —
компонент ESP-IDF «ulp» (ESPHome типово його виключає) і пам'ять RTC під програму.
"""
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.const import CONF_ID
from esphome.core import coroutine_with_priority
from esphome.components.esp32 import add_idf_sdkconfig_option, include_builtin_idf_component

DEPENDENCIES = ["esp32"]
CODEOWNERS = []

lowbat_ns = cg.esphome_ns.namespace("lowbat_guard")
LowBatGuard = lowbat_ns.class_("LowBatGuard", cg.Component)

CONFIG_SCHEMA = cv.Schema({cv.GenerateID(): cv.declare_id(LowBatGuard)}).extend(cv.COMPONENT_SCHEMA)


@coroutine_with_priority(50.5)
async def to_code(config):
    include_builtin_idf_component("ulp")
    add_idf_sdkconfig_option("CONFIG_ULP_COPROC_ENABLED", True)
    add_idf_sdkconfig_option("CONFIG_ULP_COPROC_TYPE_FSM", True)
    add_idf_sdkconfig_option("CONFIG_ULP_COPROC_RESERVE_MEM", 512)
    cg.add(cg.RawExpression("esphome::lowbat_guard::early_boot()"))
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
