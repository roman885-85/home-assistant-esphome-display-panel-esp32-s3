# -*- coding: utf-8 -*-
"""Каталог радіостанцій панелі (14.11.2026). Власник: «сделай каталог станций и добавь новые: как в проекте радио».

У ПОТУЖНОМУ РАДІО список станцій редагується на веб-сторінці радіо: пошук у вільних каталогах (radio-browser.info, Icecast),
«послухати», «додати», свій список — переставити, змінити, прибрати, імпорт і експорт. Тут те саме для панелі:

  * список станцій живе в Home Assistant (сховище .storage/online_assistant_radio), а не у файлі на комп'ютері — додати станцію можна
    зі сторінки, без перепрошивок і без tools/mk_radio.py;
  * сторінка «Радіо» в бічному меню HA (www/radio-panel.js): «Мої станції» і «Каталог»;
  * після кожної зміни список одразу йде в input_select.radio_station і на панель (дія esphome.ha_panel_radio_list);
  * script.radio_play бере станцію звідси (служба radio_pick), тож голос, кнопки панелі й сторінка бачать один список.

Служби (усі повертають відповідь):
  radio_stations                                  → {stations, count, names, table, lines, max}
  radio_pick {station?, step?, current?}          → {ok, name, url, via} — яку станцію грати (назва зі слів — radio.match)
  radio_probe {url}                               → підсумок перевірки адреси (radioprobe.probe)
  radio_station_add {name, url, check?, force?, position?, aliases?, favicon?, homepage?, country?, tags?}
                                                  → {ok, station} або {ok: false, code, why[, probe]}
  radio_station_remove {name}                     → {ok, removed}
  radio_station_move {name, to? | step?}          → {ok, position}
  radio_station_update {name, new_name?, url?, aliases?, via?, hidden?, check?} → {ok, station}
  radio_stations_set {stations? | csv?, replace?} → {ok, added, skipped} — імпорт (файл радіо playlist.csv або список)
  radio_check_all                                 → {ok, checked, failed: […]} — перевірити всі станції
Відмова, яку має побачити власник (така назва вже є, станція не відповіла…), — це відповідь {ok: false, why}, а не помилка
служби: сторінка показує текст, сценарії можуть його читати."""

from __future__ import annotations

import asyncio
from pathlib import Path
import time

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store

from . import radiolist as rl
from .const import DOMAIN, LOGGER

KEY = DOMAIN + "_radiocat"
STORE_KEY = DOMAIN + "_radio"
SELECT = "input_select.radio_station"
PANEL_LIST = ("esphome", "ha_panel_radio_list")
STATIC_URL = "/online_assistant_static"
PANEL_PATH = "radio"


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


class Catalog:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store: Store = Store(hass, 1, STORE_KEY)
        self.st: list = []
        self.lock = asyncio.Lock()
        self.loaded = False

    async def load(self) -> None:
        data = await self.store.async_load()
        if isinstance(data, dict) and isinstance(data.get("stations"), list):
            self.st = [rl.normalize(x) for x in data["stations"] if isinstance(x, dict) and x.get("name") and x.get("url")]
        self.loaded = True

    async def save(self) -> None:
        await self.store.async_save({"stations": self.st, "saved": _now()})

    async def sync(self) -> dict:
        """Список → вибір станції в HA і на панель. Що не вдалось — у відповідь (панель може бути не на зв'язку)."""
        v = rl.view(self.st)
        out = {"select": None, "panel": None}
        hass = self.hass
        try:
            if hass.states.get(SELECT) is not None and v["names"]:
                await hass.services.async_call("input_select", "set_options", {"entity_id": SELECT, "options": v["names"]}, blocking=True)
                out["select"] = True
        except Exception as err:  # noqa: BLE001
            out["select"] = False
            LOGGER.warning("радіо: вибір станції не оновлено (%s: %s)", err.__class__.__name__, err)
        try:
            if hass.services.has_service(*PANEL_LIST):
                await hass.services.async_call(*PANEL_LIST, {"names": v["lines"]}, blocking=True)
                out["panel"] = True
        except Exception as err:  # noqa: BLE001 — панель не на зв'язку: вона сама попросить список, коли підключиться
            out["panel"] = False
            LOGGER.debug("радіо: список панелі не надіслано (%s: %s)", err.__class__.__name__, err)
        return out

    async def select(self, name: str) -> None:
        try:
            if self.hass.states.get(SELECT) is not None:
                await self.hass.services.async_call("input_select", "select_option", {"entity_id": SELECT, "option": name}, blocking=True)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("радіо: вибір «%s» не поставлено (%s)", name, err)

    async def probe(self, url: str, timeout: float = 12.0) -> dict:
        from . import radioprobe

        return await self.hass.async_add_executor_job(radioprobe.probe, url, 0, timeout)


def _fail(err: rl.ListError, **more) -> dict:
    return {"ok": False, "code": err.code, "why": err.text, **more}


async def async_setup(hass: HomeAssistant) -> None:
    if KEY in hass.data:
        return
    cat = Catalog(hass)
    await cat.load()
    hass.data[KEY] = cat

    async def _stations(call: ServiceCall) -> ServiceResponse:
        return rl.view(cat.st)

    async def _pick(call: ServiceCall) -> ServiceResponse:
        from . import radio

        return rl.pick(cat.st, call.data.get("station") or "", int(call.data.get("step") or 0), call.data.get("current") or "",
                       matcher=radio.match)

    async def _probe(call: ServiceCall) -> ServiceResponse:
        url = rl.clean_url(call.data["url"])
        try:
            rl._check_url(url)  # noqa: SLF001
        except rl.ListError as err:
            return _fail(err)
        return await cat.probe(url)

    async def _add(call: ServiceCall) -> ServiceResponse:
        d = dict(call.data)
        check, force = d.pop("check", True), d.pop("force", False)
        position = d.pop("position", None)
        item = rl.normalize(d)
        async with cat.lock:
            try:   # спершу те, що видно без мережі: назва, адреса, повтори, місце в списку
                trial = list(cat.st)
                rl.add(trial, dict(item), position)
            except rl.ListError as err:
                return _fail(err)
            pr = None
            if check:
                pr = await cat.probe(item["url"])
                if not pr.get("ok") and "timed out" in (pr.get("note") or ""):
                    pr = await cat.probe(item["url"], 25.0)   # не встигла — ще раз, довше
                if pr.get("final") and pr["final"] != item["url"] and pr.get("ok") and "плейлист" in (pr.get("note") or ""):
                    item["url"] = pr["final"]          # дали плейлист — зберігаємо справжню адресу потоку
                if not pr.get("ok") and not force:
                    return {"ok": False, "code": "no_answer", "probe": pr,
                            "why": "Станція не відповіла як звук (%s). Додати все одно?" % (pr.get("note") or "причина невідома")}
                rl.apply_probe(item, pr, _now())
            item["added"] = _now()
            try:
                s = rl.add(cat.st, item, position)
            except rl.ListError as err:
                return _fail(err)
            await cat.save()
            sync = await cat.sync()
        LOGGER.info("радіо: додано станцію «%s» (%s, %s)", s["name"], s.get("codec") or "формат невідомий", s.get("via"))
        return {"ok": True, "station": s, "probe": pr, "sync": sync}

    async def _remove(call: ServiceCall) -> ServiceResponse:
        async with cat.lock:
            try:
                if len(rl.active(cat.st)) <= 1 and not cat.st[rl._need(cat.st, call.data["name"])].get("hidden"):  # noqa: SLF001
                    return {"ok": False, "code": "last", "why": "Це остання станція на панелі — список не може бути порожнім"}
                s = rl.remove(cat.st, call.data["name"])
            except rl.ListError as err:
                return _fail(err)
            await cat.save()
            sync = await cat.sync()
        LOGGER.info("радіо: прибрано станцію «%s»", s["name"])
        return {"ok": True, "removed": s, "sync": sync}

    async def _move(call: ServiceCall) -> ServiceResponse:
        async with cat.lock:
            try:
                pos = rl.move(cat.st, call.data["name"], call.data.get("to"), call.data.get("step"))
            except rl.ListError as err:
                return _fail(err)
            await cat.save()
            sync = await cat.sync()
        return {"ok": True, "position": pos, "sync": sync}

    async def _update(call: ServiceCall) -> ServiceResponse:
        d = dict(call.data)
        name, check = d.pop("name"), d.pop("check", False)
        async with cat.lock:
            try:
                i = rl._need(cat.st, name)  # noqa: SLF001
                before = dict(cat.st[i])
                trial = [dict(x) for x in cat.st]
                rl.update(trial, name, d)          # спершу на копії: відмова не лишає список напівзміненим
                if d.get("hidden") and len(rl.active(trial)) < 1:
                    return {"ok": False, "code": "last", "why": "Це остання станція на панелі — приховати не можна"}
                s = rl.update(cat.st, name, d)
            except rl.ListError as err:
                return _fail(err)
            pr = None
            if check or s.get("url") != before.get("url"):
                pr = await cat.probe(s["url"])
                rl.apply_probe(s, pr, _now())
            was_selected = False
            st_sel = hass.states.get(SELECT)
            if st_sel is not None and st_sel.state == before.get("name") and s["name"] != before.get("name"):
                was_selected = True
            await cat.save()
            sync = await cat.sync()
            if was_selected and not s.get("hidden"):
                await cat.select(s["name"])
        return {"ok": True, "station": s, "probe": pr, "sync": sync}

    async def _set(call: ServiceCall) -> ServiceResponse:
        incoming = call.data.get("stations")
        if incoming is None:
            incoming = rl.parse_csv(call.data.get("csv") or "")
        if not isinstance(incoming, list) or not incoming:
            return {"ok": False, "code": "empty", "why": "Не знайдено жодної станції: потрібні рядки «назва<Tab>адреса» (файл playlist.csv радіо)"}
        async with cat.lock:
            try:
                res = rl.merge(cat.st, [x for x in incoming if isinstance(x, dict)], bool(call.data.get("replace")))
            except rl.ListError as err:
                return _fail(err)
            await cat.save()
            sync = await cat.sync()
        LOGGER.info("радіо: імпорт — додано %d, пропущено %d", len(res["added"]), len(res["skipped"]))
        return {"ok": True, **res, "count": len(cat.st), "sync": sync}

    async def _check_all(call: ServiceCall) -> ServiceResponse:
        async with cat.lock:
            urls = [(s["name"], s["url"]) for s in cat.st]
        sem = asyncio.Semaphore(6)

        async def one(url: str) -> dict:
            async with sem:
                return await cat.probe(url)

        res = await asyncio.gather(*(one(u) for _, u in urls))
        # ще раз, по одній: частина серверів відмовляє на паралельні запити
        for k, r in enumerate(res):
            if not r.get("ok"):
                await asyncio.sleep(0.5)
                r2 = await cat.probe(urls[k][1], 25.0)   # повільний сервер — не «не відповіла»: дати йому час
                if r2.get("ok"):
                    res[k] = r2
        failed = []
        async with cat.lock:
            for (name, url), r in zip(urls, res):
                i = rl.index(cat.st, name)
                if i < 0 or cat.st[i].get("url") != url:
                    continue
                rl.apply_probe(cat.st[i], r, _now())
                if not r.get("ok"):
                    failed.append({"name": name, "why": r.get("note") or "не відповіла"})
            await cat.save()
        return {"ok": True, "checked": len(urls), "failed": failed}

    reg = hass.services.async_register
    opt = SupportsResponse.OPTIONAL
    reg(DOMAIN, "radio_stations", _stations, schema=vol.Schema({}), supports_response=opt)
    reg(DOMAIN, "radio_pick", _pick, supports_response=opt,
        schema=vol.Schema({vol.Optional("station"): vol.Any(None, cv.string), vol.Optional("step"): vol.Any(None, vol.Coerce(int)),
                           vol.Optional("current"): vol.Any(None, cv.string)}))
    reg(DOMAIN, "radio_probe", _probe, schema=vol.Schema({vol.Required("url"): cv.string}), supports_response=opt)
    reg(DOMAIN, "radio_station_add", _add, supports_response=opt,
        schema=vol.Schema({vol.Required("name"): cv.string, vol.Required("url"): cv.string,
                           vol.Optional("check", default=True): cv.boolean, vol.Optional("force", default=False): cv.boolean,
                           vol.Optional("position"): vol.Any(None, vol.Coerce(int)), vol.Optional("aliases"): vol.Any(None, cv.string, [cv.string]),
                           vol.Optional("favicon"): vol.Any(None, cv.string), vol.Optional("homepage"): vol.Any(None, cv.string),
                           vol.Optional("country"): vol.Any(None, cv.string), vol.Optional("tags"): vol.Any(None, cv.string)}))
    reg(DOMAIN, "radio_station_remove", _remove, schema=vol.Schema({vol.Required("name"): cv.string}), supports_response=opt)
    reg(DOMAIN, "radio_station_move", _move, supports_response=opt,
        schema=vol.Schema({vol.Required("name"): cv.string, vol.Optional("to"): vol.Any(None, vol.Coerce(int)),
                           vol.Optional("step"): vol.Any(None, vol.Coerce(int))}))
    reg(DOMAIN, "radio_station_update", _update, supports_response=opt,
        schema=vol.Schema({vol.Required("name"): cv.string, vol.Optional("new_name"): vol.Any(None, cv.string),
                           vol.Optional("url"): vol.Any(None, cv.string), vol.Optional("aliases"): vol.Any(None, cv.string, [cv.string]),
                           vol.Optional("via"): vol.Any(None, vol.In(["direct", "ha", "auto"])), vol.Optional("hidden"): vol.Any(None, cv.boolean),
                           vol.Optional("check", default=False): cv.boolean}))
    reg(DOMAIN, "radio_stations_set", _set, supports_response=opt,
        schema=vol.Schema({vol.Optional("stations"): vol.Any(None, list), vol.Optional("csv"): vol.Any(None, cv.string),
                           vol.Optional("replace", default=False): cv.boolean}))
    reg(DOMAIN, "radio_check_all", _check_all, schema=vol.Schema({}), supports_response=opt)

    await _register_panel(hass)


async def _register_panel(hass: HomeAssistant) -> None:
    """Сторінка «Радіо» в бічному меню. Під захистом: без сторінки служби й радіо працюють далі."""
    try:
        from homeassistant.components import panel_custom
        from homeassistant.components.http import StaticPathConfig

        www = Path(__file__).parent / "www"
        # мітка версії в адресі — час зміни файла сторінки: оновили файл і перезапустили HA — браузер бере новий
        tag = await hass.async_add_executor_job(lambda: int((www / "radio-panel.js").stat().st_mtime))
        await hass.http.async_register_static_paths([StaticPathConfig(STATIC_URL, str(www), False)])
        await panel_custom.async_register_panel(
            hass, frontend_url_path=PANEL_PATH, webcomponent_name="oa-radio-panel", sidebar_title="Радіо", sidebar_icon="mdi:radio",
            module_url=f"{STATIC_URL}/radio-panel.js?v={tag}", embed_iframe=False, require_admin=False, config={})
    except Exception as err:  # noqa: BLE001
        LOGGER.error("радіо: сторінка каталогу не піднялась (%s: %s)", err.__class__.__name__, err)
