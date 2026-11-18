"""«Панель: поза домом» — увімкнено, поки панель тримає канал до HA через інтернет."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DOMAIN, SIGNAL


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([PanelRemote(hass.data[DOMAIN][entry.entry_id], entry)])


class PanelRemote(BinarySensorEntity):
    _attr_has_entity_name = False
    _attr_name = "Панель: поза домом"
    _attr_icon = "mdi:cloud-sync"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_should_poll = False

    def __init__(self, tunnel, entry: ConfigEntry) -> None:
        self._t = tunnel
        self._attr_unique_id = entry.entry_id + "_remote"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL, self._update))

    @callback
    def _update(self) -> None:
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool:
        return self._t.remote

    @property
    def extra_state_attributes(self) -> dict:
        w = self.hass.data[DOMAIN].get("_watch") if self.hass else None
        a = {"панель": self._t.hello, "адреса": self._t.peer, "ESPHome через канал": self._t.switched,
             "байтів до панелі": self._t.bytes_out, "байтів від панелі": self._t.bytes_in,
             "протокол": self._t.proto, "з'єднань ESPHome": self._t.sess,
             "відкинуто хвостів, байтів": self._t.dropped, "запізнілих close": self._t.stale_close}
        if w is not None:   # сторож зовнішнього доступу (cloudflared)
            a.update({"зовнішній доступ": w.state, "перевірок": w.checks, "провалів поспіль": w.fails, "перезапусків cloudflared": w.restarts})
        return a
