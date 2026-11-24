"""Віддалене підключення панелі (власник 05.11.2026: «добавить функцию для удаленного подключения монитора, а не только по
локальной сети»). Дім за CGNAT — до панелі ззовні не достукатись, тож панель сама тримає канал до HA: WebSocket
/api/panel_tunnel (удома — напряму, поза домом — через https://ha.example.com). У HA цей канал приймає
custom_components/panel_tunnel і дає інтеграції ESPHome порт 127.0.0.1:16053 — HA говорить з панеллю як завжди (API
ESPHome, голос, кнопки), а байти йдуть каналом до власного API панелі 127.0.0.1:6053. API зашифрований ключем панелі.
Звук відповідей і сповіщень HA дає адресами своєї локальної мережі — поза домом панель бере їх через зовнішню адресу
(rewrite_url)."""
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.const import CONF_ID

DEPENDENCIES = ["wifi", "api"]
ns = cg.esphome_ns.namespace("api_tunnel")
ApiTunnel = ns.class_("ApiTunnel", cg.Component)

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(ApiTunnel),
        cv.Required("url_home"): cv.string,      # ws://homeassistant.local:8123/api/panel_tunnel
        cv.Required("url_remote"): cv.string,    # wss://ha.example.com/api/panel_tunnel
        cv.Required("secret"): cv.string,
        cv.Required("ha_local"): cv.string,      # http://homeassistant.local:8123 — так HA дає адреси звуку
        cv.Required("ha_remote"): cv.string,     # https://ha.example.com
        cv.Optional("api_port", default=6053): cv.port,
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(var.set_urls(config["url_home"], config["url_remote"]))
    cg.add(var.set_secret(config["secret"]))
    cg.add(var.set_ha(config["ha_local"], config["ha_remote"]))
    cg.add(var.set_api_port(config["api_port"]))
