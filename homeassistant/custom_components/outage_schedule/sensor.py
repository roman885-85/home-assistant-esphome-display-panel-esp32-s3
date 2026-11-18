"""Сенсори графіка відключень: стан черги, наступне відключення, коли дадуть світло (за графіком)."""
from __future__ import annotations

from datetime import timedelta

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN, DSO_SELECT, GROUP_SELECT, STALE_HOURS, UNKNOWN_GROUP
from .schedule import compute


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coord = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        OutageSensor(coord, entry, "status", "Графік відключень", "sensor.outage_schedule"),
        OutageSensor(coord, entry, "next_off", "За графіком: наступне відключення", "sensor.outage_next_off"),
        OutageSensor(coord, entry, "next_on", "За графіком: світло дадуть", "sensor.outage_next_on"),
    ])


class OutageSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = False

    def __init__(self, coord, entry: ConfigEntry, kind: str, name: str, entity_id: str) -> None:
        super().__init__(coord)
        self.kind = kind
        self._attr_name = name
        self._attr_unique_id = "%s_%s" % (entry.entry_id, kind)
        self.entity_id = entity_id
        self._attr_icon = {"status": "mdi:calendar-clock", "next_off": "mdi:power-plug-off", "next_on": "mdi:power-plug"}[kind]
        if kind != "status":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        self._attr_device_info = dr.DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name="Графік відключень (YASNO)",
                                               manufacturer="YASNO / ДТЕК", entry_type=dr.DeviceEntryType.SERVICE)
        self._res: dict = {}

    def _choice(self) -> tuple[str, str]:
        dso = self.hass.states.get(DSO_SELECT)
        grp = self.hass.states.get(GROUP_SELECT)
        return (dso.state if dso else "ДнЕМ"), (grp.state if grp else UNKNOWN_GROUP)

    @callback
    def _recalc(self) -> None:
        dso, grp = self._choice()
        data = (self.coordinator.data or {}).get(dso)
        self._res = compute(data, grp, dt_util.now())
        self._res["dso"] = dso
        f = self.coordinator.fetched
        self._res["fetched"] = f.isoformat() if f else None
        self._res["stale"] = f is None or (dt_util.now() - f) > timedelta(hours=STALE_HOURS)
        self._res["error"] = self.coordinator.error

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._recalc()

        @callback
        def _changed(_event: Event | None = None) -> None:
            self._recalc()
            self.async_write_ha_state()

        @callback
        def _tick(_now) -> None:
            # 09.11: має бути @callback — звичайну функцію (було lambda) HA виконує в окремому потоці, і запис стану звідти
            # (72 попередження «async_write_ha_state from a thread other than the event loop» за 24 хв) небезпечний
            _changed()

        self.async_on_remove(async_track_state_change_event(self.hass, [DSO_SELECT, GROUP_SELECT], _changed))
        self.async_on_remove(async_track_time_interval(self.hass, _tick, timedelta(minutes=1)))

    @callback
    def _handle_coordinator_update(self) -> None:
        self._recalc()
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        return bool(self.coordinator.data)

    @property
    def native_value(self):
        if self.kind == "status":
            return self._res.get("state")
        return self._res.get(self.kind)

    @property
    def extra_state_attributes(self):
        if self.kind != "status":
            return {"uncertain": self._res.get("next_on_uncertain")} if self.kind == "next_on" else None
        r = dict(self._res)
        r.pop("state", None)
        for k in ("next_off", "next_on"):
            if r.get(k) is not None:
                r[k] = r[k].isoformat()
        return r
