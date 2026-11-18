"""Графік відключень YASNO (ДТЕК) для Дніпра (09.11.2026, Р5; власник найчастіше питає «когда дадут свет»).

Раз на 10 хв — відкритий API YASNO для обох операторів Дніпра (ДнЕМ і ЦЕК); вибір черги й оператора — помічники
input_select.outage_group / input_select.outage_dso (сторінка «Енергія»). Сенсори: «Графік відключень» (стан: діє графік /
аварійні відключення / графік ще не оприлюднено; атрибути — проміжки сьогодні й завтра), «наступне відключення» й «світло
дадуть» (час за графіком). Голос («Когда дадут свет?», «Коли буде світло?») — tools/mk_voice.py, voice_outage. Без
інтернету — останні отримані дані з позначкою часу."""
from __future__ import annotations

import asyncio
from datetime import timedelta

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import API, DOMAIN, DSOS, LOGGER, REGION, UPDATE_MINUTES

PLATFORMS = ["sensor"]


class YasnoCoordinator(DataUpdateCoordinator):
    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(hass, LOGGER, name=DOMAIN, update_interval=timedelta(minutes=UPDATE_MINUTES))
        self.fetched = None
        self.error = None

    async def _async_update_data(self):
        session = async_get_clientsession(self.hass)
        out = dict(self.data or {})
        errors = []
        for name, dso in DSOS.items():
            try:
                async with session.get(API.format(region=REGION, dso=dso), timeout=aiohttp.ClientTimeout(total=20),
                                       headers={"User-Agent": "HomeAssistant outage_schedule"}) as r:
                    if r.status != 200:
                        raise ValueError("HTTP %d" % r.status)
                    out[name] = await r.json(content_type=None)
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
                errors.append("%s: %s" % (name, err.__class__.__name__ if not str(err) else err))
        if errors:
            self.error = "; ".join(errors)
            LOGGER.warning("YASNO: %s", self.error)
            if not out:
                raise UpdateFailed(self.error)
        else:
            self.error = None
            self.fetched = dt_util.now()
        return out


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coord = YasnoCoordinator(hass)
    await coord.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coord
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return ok
