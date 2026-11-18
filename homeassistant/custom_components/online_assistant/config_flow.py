"""Налаштування Онлайн-помічника (одна служба; сервіс, ключ, модель, підказка)."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import AssistantError, complete
from .const import (
    CONF_API_KEY,
    CONF_CONTROL,
    CONF_FALLBACK_FREE,
    CONF_MAX_CHARS,
    CONF_MAX_TOKENS,
    CONF_MODEL,
    CONF_PROMPT,
    CONF_PROVIDER,
    CONF_TEMPERATURE,
    CONF_TIMEOUT,
    CONF_URL,
    DEFAULT_MAX_CHARS,
    DEFAULT_MAX_TOKENS,
    DEFAULT_PROMPT,
    DEFAULT_TEMPERATURE,
    DEFAULT_TIMEOUT,
    DOMAIN,
    FREE,
    PROVIDERS,
)

TITLE = "Онлайн-помічник"


def _schema(d: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_PROVIDER, default=d.get(CONF_PROVIDER, FREE)): SelectSelector(
                SelectSelectorConfig(
                    options=[SelectOptionDict(value=k, label=v["label"]) for k, v in PROVIDERS.items()],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(CONF_API_KEY, description={"suggested_value": d.get(CONF_API_KEY, "")}): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
            vol.Optional(CONF_MODEL, description={"suggested_value": d.get(CONF_MODEL, "")}): TextSelector(),
            vol.Optional(CONF_URL, description={"suggested_value": d.get(CONF_URL, "")}): TextSelector(
                TextSelectorConfig(type=TextSelectorType.URL)
            ),
            vol.Required(CONF_FALLBACK_FREE, default=d.get(CONF_FALLBACK_FREE, True)): BooleanSelector(),
            vol.Required(CONF_CONTROL, default=d.get(CONF_CONTROL, False)): BooleanSelector(),
            vol.Required(CONF_PROMPT, default=d.get(CONF_PROMPT, DEFAULT_PROMPT)): TextSelector(
                TextSelectorConfig(multiline=True)
            ),
            vol.Required(CONF_MAX_CHARS, default=d.get(CONF_MAX_CHARS, DEFAULT_MAX_CHARS)): NumberSelector(
                NumberSelectorConfig(min=150, max=3000, step=50, mode=NumberSelectorMode.BOX)
            ),
            vol.Required(CONF_MAX_TOKENS, default=d.get(CONF_MAX_TOKENS, DEFAULT_MAX_TOKENS)): NumberSelector(
                NumberSelectorConfig(min=100, max=4000, step=50, mode=NumberSelectorMode.BOX)
            ),
            vol.Required(CONF_TEMPERATURE, default=d.get(CONF_TEMPERATURE, DEFAULT_TEMPERATURE)): NumberSelector(
                NumberSelectorConfig(min=0, max=1.5, step=0.1, mode=NumberSelectorMode.SLIDER)
            ),
            vol.Required(CONF_TIMEOUT, default=d.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)): NumberSelector(
                NumberSelectorConfig(min=10, max=120, step=5, mode=NumberSelectorMode.BOX, unit_of_measurement="с")
            ),
        }
    )


async def _validate(hass, data: dict[str, Any]) -> str | None:
    """Пробний запит до сервісу з ключем (безкоштовний не чіпаємо — у нього одна відповідь на 45 с)."""
    prov = data.get(CONF_PROVIDER, FREE)
    p = PROVIDERS.get(prov, PROVIDERS[FREE])
    if prov == FREE:
        return None
    if p.get("key") and not (data.get(CONF_API_KEY) or "").strip():
        return "need_key"
    if prov == "custom" and not ((data.get(CONF_URL) or "").strip() and (data.get(CONF_MODEL) or "").strip()):
        return "need_url"
    probe = {**data, CONF_FALLBACK_FREE: False, CONF_MAX_TOKENS: 50, CONF_TIMEOUT: 30}
    try:
        await complete(hass, probe, [{"role": "user", "content": "Відповідай одним словом: так."}], None)
    except AssistantError:
        return "cannot_connect"
    return None


class OnlineAssistantConfigFlow(ConfigFlow, domain=DOMAIN):
    """Додавання служби."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        errors: dict[str, str] = {}
        if user_input is not None:
            err = await _validate(self.hass, user_input)
            if err is None:
                return self.async_create_entry(title=TITLE, data={}, options=user_input)
            errors["base"] = err
        return self.async_show_form(step_id="user", data_schema=_schema(user_input or {}), errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return OnlineAssistantOptionsFlow()


class OnlineAssistantOptionsFlow(OptionsFlow):
    """Зміна сервісу, ключа, моделі, підказки."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            err = await _validate(self.hass, user_input)
            if err is None:
                return self.async_create_entry(title="", data=user_input)
            errors["base"] = err
        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(step_id="init", data_schema=_schema(user_input or current), errors=errors)
