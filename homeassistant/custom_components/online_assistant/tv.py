"""Т91 (10.11): керування телевізором Samsung UE40J6300 (2015, серія J) — те, що він справді виконує.

Замір 10.11 22:47–23:50: кнопки шифрованим каналом інтеграції samsungtv (порт 8000) ТВ підтверджує («receiveCommon»), але
частину не виконує (KEY_MUTE: 3 з 4; по одному з'єднанню «1-ша є, 2-га ні, 3-тя є»), кнопки живлення — жодної з ~10
(KEY_POWEROFF, KEY_POWER, обидві разом, на джерелах HDMI і ТВ; і каналом 8001 теж). Надійно (HTTP SOAP, з перевіркою):
UPnP RenderingControl (гучність, «без звуку» — порт 9197, інтеграції samsungtv/dlna_dmr) і Samsung MainTVAgent2 (порт 7677):
GetSourceList / GetCurrentExternalSource / SetMainTVSource, GetCurrentMainTVChannel. Тут: джерело — через MainTVAgent2;
канал — кнопками, але з перевіркою номера каналу й одним повтором; стан — для відповіді голосом.
MultiScreenService.SendKeyCode (порт 7676) відповідає «402 Invalid Args» на будь-які коди — не годиться.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)
_MTV = ("7677", "/MainTVServer2/control/MainTVAgent2", "urn:samsung.com:service:MainTVAgent2:1")
_RC = ("9197", "/upnp/control/RenderingControl1", "urn:schemas-upnp-org:service:RenderingControl:1")
SOURCES = {"TV": "TV", "HDMI": "HDMI1", "HDMI1": "HDMI1", "HDMI2": "HDMI2", "HDMI3": "HDMI3/DVI", "HDMI4": "HDMI4",
           "AV": "AV", "COMPONENT": "COMPONENT"}


def _bridge(hass: HomeAssistant):
    """Міст інтеграції samsungtv (entry.runtime_data — координатор, у нього .bridge)."""
    for e in hass.config_entries.async_entries("samsungtv"):
        rd = getattr(e, "runtime_data", None)
        if rd is not None and getattr(rd, "bridge", None) is not None:
            return rd.bridge
    return None


async def send_close(hass: HomeAssistant, keys: list[str]) -> bool:
    """Кнопки — як кнопка вимкнення в картці HA (media_player.turn_off): надіслати й ОДРАЗУ закрити з'єднання з ТВ.
    10.11 23:5x: власник — вимкнення з картки працює, а remote.send_command (без закриття) ТВ підтверджував і не виконував."""
    br = _bridge(hass)
    if br is None:
        return False
    await br.async_send_keys(list(keys))
    await br.async_close_remote()
    return True


def tv_host(hass: HomeAssistant) -> str | None:
    for e in hass.config_entries.async_entries("samsungtv"):
        if e.data.get("host"):
            return e.data["host"]
    return None


async def _soap(hass: HomeAssistant, host: str, svc: tuple, action: str, args: dict | None = None, timeout: float = 20) -> str:
    port, path, urn = svc
    a = "".join("<%s>%s</%s>" % (k, html.escape(str(v)), k) for k, v in (args or {}).items())
    body = ('<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><u:%s xmlns:u="%s">%s</u:%s></s:Body></s:Envelope>'
            % (action, urn, a, action))
    session = async_get_clientsession(hass)
    async with session.post("http://%s:%s%s" % (host, port, path), data=body.encode(),
                            headers={"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": '"%s#%s"' % (urn, action)},
                            timeout=aiohttp.ClientTimeout(total=timeout)) as r:
        return html.unescape(await r.text())


def _tag(xml: str, tag: str) -> str | None:
    m = re.search(r"<%s>([^<]*)</%s>" % (tag, tag), xml)
    return m.group(1) if m else None


async def state(hass: HomeAssistant) -> dict:
    """Джерело, канал, гучність, «без звуку» — прямо з ТВ (None, якщо не відповів)."""
    host = tv_host(hass)
    out = {"source": None, "channel": None, "volume": None, "muted": None}
    if not host:
        return out
    async def one(svc, action, args, tags):
        try:
            x = await _soap(hass, host, svc, action, args, timeout=15)
            return [_tag(x, t) for t in tags]
        except Exception as err:   # ТВ вимкнений або не відповів
            _LOGGER.debug("tv %s: %s", action, err)
            return [None] * len(tags)
    rc = {"InstanceID": 0, "Channel": "Master"}
    (src,), (ch,), (vol,), (mute,) = await asyncio.gather(
        one(_MTV, "GetCurrentExternalSource", None, ["CurrentExternalSource"]),
        one(_MTV, "GetCurrentMainTVChannel", None, ["MajorCh"]),
        one(_RC, "GetVolume", rc, ["CurrentVolume"]),
        one(_RC, "GetMute", rc, ["CurrentMute"]))
    out["source"] = src
    out["channel"] = int(ch) if ch and ch.isdigit() else None
    out["volume"] = int(vol) if vol and vol.isdigit() else None
    out["muted"] = (mute == "1") if mute in ("0", "1") else None
    return out


async def set_source(hass: HomeAssistant, source: str) -> dict:
    """Джерело через MainTVAgent2 з перевіркою; один повтор."""
    host = tv_host(hass)
    want = SOURCES.get(source.upper().replace(" ", ""), source)
    if not host:
        return {"ok": False, "error": "no_tv"}
    try:
        lst = await _soap(hass, host, _MTV, "GetSourceList")
    except Exception as err:
        return {"ok": False, "error": "tv_off", "detail": str(err)[:80]}
    ids = dict(re.findall(r"<SourceType>([^<]+)</SourceType><ID>(\d+)</ID>", lst))
    if want not in ids:
        return {"ok": False, "error": "no_source", "sources": list(ids)}
    for attempt in range(2):
        cur = _tag(await _soap(hass, host, _MTV, "GetCurrentExternalSource"), "CurrentExternalSource")
        if cur == want:
            return {"ok": True, "source": want, "attempts": attempt}
        await _soap(hass, host, _MTV, "SetMainTVSource", {"Source": want, "ID": ids[want], "UiID": -1})
        await asyncio.sleep(2)
    cur = _tag(await _soap(hass, host, _MTV, "GetCurrentExternalSource"), "CurrentExternalSource")
    return {"ok": cur == want, "source": cur}


async def _channel(hass: HomeAssistant, host: str) -> int | None:
    try:
        ch = _tag(await _soap(hass, host, _MTV, "GetCurrentMainTVChannel", timeout=15), "MajorCh")
        return int(ch) if ch and ch.isdigit() else None
    except Exception:
        return None


async def keys_checked(hass: HomeAssistant, remote: str, keys: list[str], expect: str = "change", number: int | None = None,
                       ensure_tv: bool = False) -> dict:
    """Кнопки (remote.send_command інтеграції samsungtv) з перевіркою каналу: expect = change (канал змінився) / number
    (канал = number). ТВ частину кнопок губить — один повтор, якщо не вийшло. ensure_tv — спершу джерело ТВ (на HDMI
    кнопки каналів нічого не перемикають)."""
    host = tv_host(hass)
    if ensure_tv and host:
        try:
            cur = _tag(await _soap(hass, host, _MTV, "GetCurrentExternalSource"), "CurrentExternalSource")
        except Exception:
            cur = None
        if cur and cur != "TV":
            await set_source(hass, "TV")
            await asyncio.sleep(1.5)
    before = await _channel(hass, host) if host else None
    for attempt in range(2):
        if not await send_close(hass, keys):
            await hass.services.async_call("remote", "send_command", {"entity_id": remote, "command": keys}, blocking=True)
        await asyncio.sleep(2.5 if expect == "change" else 3.5)
        after = await _channel(hass, host) if host else None
        ok = (after == number) if expect == "number" else (after is not None and after != before)
        if ok:
            return {"ok": True, "channel": after, "attempts": attempt + 1}
        if before is None and after is None:
            break   # MainTVAgent2 мовчить — перевірити нічим, не повторювати наосліп
    return {"ok": False, "channel": after, "before": before}


async def set_channel(hass: HomeAssistant, remote: str, number: int) -> dict:
    """Канал за номером: джерело — ТВ (якщо інше), далі цифри + KEY_ENTER з перевіркою номера."""
    host = tv_host(hass)
    if host:
        try:
            cur = _tag(await _soap(hass, host, _MTV, "GetCurrentExternalSource"), "CurrentExternalSource")
        except Exception:
            cur = None
        if cur and cur != "TV":
            await set_source(hass, "TV")
            await asyncio.sleep(1.5)
    keys = ["KEY_%s" % d for d in str(int(number))] + ["KEY_ENTER"]
    return await keys_checked(hass, remote, keys, expect="number", number=int(number))
