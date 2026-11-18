"""Налаштування каналу панелі: секрет (той самий, що на панелі — «Віддалене: секрет каналу»), локальний порт для ESPHome,
адреса панелі вдома; 10.11 — ще зовнішня адреса HA і доповнення тунелю для сторожа (для іншого HA — свої; порожня
зовнішня адреса — сторож вимкнено). Усе змінюється й після встановлення («Налаштувати»)."""
from __future__ import annotations

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback

DOMAIN = "panel_tunnel"


def _schema(hass, d: dict) -> vol.Schema:
    ext = d.get("external_url")
    if ext is None:
        ext = hass.config.external_url or ""
    return vol.Schema({
        vol.Required("secret", default=d.get("secret", "")): str,
        vol.Optional("port", default=d.get("port", 16053)): int,
        vol.Optional("esphome_host", default=d.get("esphome_host", "192.168.1.32")): str,
        vol.Optional("external_url", default=ext): str,
        vol.Optional("cloudflared_addon", default=d.get("cloudflared_addon", "9074a9fa_cloudflared")): str,
    })


class PanelTunnelFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if user_input is not None:
            await self.async_set_unique_id(DOMAIN)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title="Панель: віддалене підключення", data=user_input)
        return self.async_show_form(step_id="user", data_schema=_schema(self.hass, {}))

    @staticmethod
    @callback
    def async_get_options_flow(entry):
        return PanelTunnelOptions()


class PanelTunnelOptions(config_entries.OptionsFlow):
    """«Налаштувати» на сторінці інтеграції: ті самі поля, поточні значення — типові."""

    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(step_id="init",
                                    data_schema=_schema(self.hass, {**self.config_entry.data, **self.config_entry.options}))
