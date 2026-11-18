"""Доступ до Telegram-бота для інших людей — власник сам, зі сторінки «Панель» у HA (11.11, Т98).

Власник: «можно ли чтобы чат ботом мог пользоваться другой человек?» → «только смотреть и иметь возможность посылать запросы
для ответов» → «сделай это через настройки дисплея в HA, чтобы я сам мог это сделать (напиши там полную инструкцию)».

Як працює:
  • людина пише боту «Старт» — інтеграція Telegram у HA її не пускає й пише в журнал помилку
    «Unauthorized update - neither user id … nor chat id …». Тут обробник журналу ловить цей рядок → sensor.telegram_bot_request
    (ім'я — запитом getChat до Telegram), людині — «запит надіслано власнику», власнику — повідомлення в Telegram і в HA;
  • служби (кнопки на сторінці «Панель» → «Telegram-бот: доступ»):
      online_assistant.telegram_allow   — дозволити (за замовчуванням — останній запит); full: true — повний доступ;
      online_assistant.telegram_reject  — відхилити запит;
      online_assistant.telegram_set_access — змінити доступ людини (за замовчуванням — обрана в input_select.telegram_user_pick);
      online_assistant.telegram_remove  — прибрати доступ (так само);
      online_assistant.telegram_refresh — перечитати список;
  • дозволений чат — підзапис «allowed_chat_ids» інтеграції Telegram (як «Додати дозволений чат» у її налаштуваннях);
    повний доступ — номер чату в input_text.telegram_full_access (бот: tools/mk_telegram.py), решта — перегляд і питання;
  • sensor.telegram_bot_users — хто має доступ (атрибут users), input_select.telegram_user_pick — вибір людини для змін.
Останній повний доступ прибрати чи понизити не можна (щоб власник не лишився без керування).

14.11 (власник: «второму клиенту чат бота не приходят оповещения»): сповіщення дому (script.notify_send) ішли лише в один
чат — input_text.notify_target. Тепер — усім, кому відкрито доступ: атрибут notify_entities датчика sensor.telegram_bot_users
(сутності notify.* дозволених чатів), його читає script.notify_send (tools/mk_notify_recipients.py). Кому не треба — кнопка
«Без сповіщень» (служба online_assistant.telegram_set_notify, on: false): номер чату йде в input_text.telegram_notify_off;
«Надсилати сповіщення» — назад. Основному отримувачу (notify_target) сповіщення надходять завжди.

12.11 (власник: «имя указано не правильно… изменить инструкцию без упоминания конкретного названия бота — на будущую
публикацию проекта, и бот может быть изменен»): імені бота в проєкті немає ніде. Хто підключений — питаємо в самого Telegram
(getMe тим самим ключем, що й інтеграція): атрибути bot / bot_name / bot_link датчика sensor.telegram_bot_users; сторінка
показує їх рядком «Підключений бот», тож замінили бота — рядок зміниться сам.
"""

from __future__ import annotations

import logging
import time
from datetime import timedelta
from types import MappingProxyType
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from .const import DOMAIN, LOGGER

TG = "telegram_bot"
SUB = "allowed_chat_ids"
FULL = "input_text.telegram_full_access"
NOTIFY_OFF = "input_text.telegram_notify_off"   # номери чатів, яким сповіщення дому НЕ надсилати (через кому); порожньо — усім
NOTIFY_TARGET = "input_text.notify_target"      # основний отримувач сповіщень (сутність notify.*) — йому завжди
PICK = "input_select.telegram_user_pick"
PICK_NONE = "— оберіть людину —"
S_REQ = "sensor.telegram_bot_request"
S_USERS = "sensor.telegram_bot_users"
NO_REQ = "немає"
_KEY = "tgaccess"
BOT_TTL = 1800.0   # як часто перепитувати Telegram, хто цей бот (бота можуть замінити)


def _entry(hass: HomeAssistant) -> ConfigEntry | None:
    entries = hass.config_entries.async_entries(TG)
    return entries[0] if entries else None


def _full_ids(hass: HomeAssistant) -> list[str]:
    st = hass.states.get(FULL)
    if st is None or st.state in ("unknown", "unavailable"):
        return []
    return [x for x in st.state.replace(" ", "").split(",") if x.lstrip("-").isdigit()]


async def _set_full(hass: HomeAssistant, ids: list[str]) -> None:
    await hass.services.async_call("input_text", "set_value", {"entity_id": FULL, "value": ",".join(ids)}, blocking=True)


def _notify_off_ids(hass: HomeAssistant) -> list[str]:
    st = hass.states.get(NOTIFY_OFF)
    if st is None or st.state in ("unknown", "unavailable"):
        return []
    return [x for x in st.state.replace(" ", "").split(",") if x.lstrip("-").isdigit()]


async def _set_notify_off(hass: HomeAssistant, ids: list[str]) -> bool:
    if hass.states.get(NOTIFY_OFF) is None:
        return False
    await hass.services.async_call("input_text", "set_value", {"entity_id": NOTIFY_OFF, "value": ",".join(ids)}, blocking=True)
    return True


def _notify_entity(hass: HomeAssistant, e: ConfigEntry, sub: ConfigSubentry) -> str | None:
    """Сутність notify.* цього дозволеного чату (її створює сама інтеграція Telegram для кожного підзапису)."""
    from homeassistant.helpers import entity_registry as er

    for ent in er.async_entries_for_config_entry(er.async_get(hass), e.entry_id):
        if ent.domain == "notify" and ent.config_subentry_id == sub.subentry_id and ent.disabled_by is None:
            return ent.entity_id
    return None


async def _api(hass: HomeAssistant, method: str, **params: Any) -> dict | None:
    """Пряме звернення до Telegram Bot API тим самим ботом (для людини, якої ще немає серед дозволених, служба HA не шле)."""
    e = _entry(hass)
    if e is None:
        return None
    token = e.data.get("api_key")
    if not token:
        return None
    try:
        async with async_get_clientsession(hass).post(f"https://api.telegram.org/bot{token}/{method}", json=params,
                                                      timeout=aiohttp.ClientTimeout(total=10)) as r:
            body = await r.json(content_type=None)
            return body.get("result") if isinstance(body, dict) and body.get("ok") else None
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        LOGGER.warning("Telegram %s: %s", method, err.__class__.__name__)
        return None


def _name(chat: dict | None, cid: str) -> tuple[str, str]:
    if not chat:
        return f"чат {cid}", ""
    n = " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x) or chat.get("title") or f"чат {cid}"
    return n, ("@" + chat["username"]) if chat.get("username") else ""


async def _bot(hass: HomeAssistant, force: bool = False) -> dict:
    """Хто цей бот — із самого Telegram (getMe); у проєкті його ім'я ніде не записане."""
    data = hass.data[_KEY]
    b = data.get("bot")
    if b and not force and time.time() - b.get("ts", 0) < BOT_TTL:
        return b
    me = await _api(hass, "getMe")
    if me and me.get("username"):
        b = {"username": "@" + str(me["username"]), "name": str(me.get("first_name") or ""),
             "link": "https://t.me/" + str(me["username"]), "ts": time.time()}
        data["bot"] = b
    elif _entry(hass) is None:
        data["bot"] = b = None   # інтеграції Telegram немає — нічого не показувати
    return b or {}


async def _bot_refresh(hass: HomeAssistant, force: bool = False) -> None:
    old = (hass.data[_KEY].get("bot") or {}).get("username")
    b = await _bot(hass, force)
    if b.get("username") != old:
        LOGGER.info("Telegram: підключений бот — %s", b.get("username") or "невідомо")
    _publish(hass)


@callback
def _publish(hass: HomeAssistant) -> None:
    """sensor.telegram_bot_users і перелік у input_select.telegram_user_pick — з підзаписів Telegram і повного доступу."""
    e = _entry(hass)
    full = set(_full_ids(hass))
    off = set(_notify_off_ids(hass))
    tgt = hass.states.get(NOTIFY_TARGET)
    target = tgt.state if tgt is not None else ""
    users = []
    notify_entities: list[str] = []
    if e is not None:
        for sub in e.subentries.values():
            if sub.subentry_type != SUB:
                continue
            cid = str(sub.data.get("chat_id", sub.unique_id))
            ent = _notify_entity(hass, e, sub)
            main = bool(ent) and ent == target
            gets = bool(ent) and (main or cid not in off)   # основному отримувачу — завжди
            if gets:
                notify_entities.append(ent)
            users.append({"name": sub.title, "chat_id": cid, "access": "повний" if cid in full else "перегляд",
                          "notify": "так (основний отримувач)" if main else ("так" if gets else ("ні" if ent else "немає сутності notify")),
                          "notify_entity": ent or ""})
    users.sort(key=lambda u: (u["access"] != "повний", u["name"]))
    bot = hass.data[_KEY].get("bot") or {}
    hass.states.async_set(S_USERS, str(len(users)), {"users": users, "notify_entities": sorted(notify_entities),
                                                     "friendly_name": "Telegram: хто має доступ",
                                                     "icon": "mdi:account-group", "unit_of_measurement": "осіб",
                                                     "bot": bot.get("username", ""), "bot_name": bot.get("name", ""),
                                                     "bot_link": bot.get("link", "")})
    opts = [PICK_NONE] + [f"{u['name']} · {u['access']} · {u['chat_id']}" for u in users]
    st = hass.states.get(PICK)
    if st is not None and list(st.attributes.get("options", [])) != opts:
        hass.async_create_task(hass.services.async_call("input_select", "set_options", {"entity_id": PICK, "options": opts}))


@callback
def _publish_req(hass: HomeAssistant) -> None:
    req = hass.data[_KEY].get("req")
    if not req:
        hass.states.async_set(S_REQ, NO_REQ, {"friendly_name": "Telegram: новий запит доступу", "icon": "mdi:account-question"})
        return
    hass.states.async_set(S_REQ, req["name"], {**req, "friendly_name": "Telegram: новий запит доступу", "icon": "mdi:account-question"})


async def _on_request(hass: HomeAssistant, user_id: str, chat_id: str) -> None:
    data = hass.data[_KEY]
    e = _entry(hass)
    if e is None:
        return
    allowed = {str(s.data.get("chat_id")) for s in e.subentries.values() if s.subentry_type == SUB}
    if chat_id in allowed or user_id in allowed:
        return
    now = time.time()
    old = data.get("req")
    if old and old["chat_id"] == chat_id and now - old["ts"] < 600:
        old["ts"] = now
        return
    name, username = _name(await _api(hass, "getChat", chat_id=int(chat_id)), chat_id)
    data["req"] = {"chat_id": chat_id, "user_id": user_id, "name": name, "username": username, "ts": now,
                   "time": time.strftime("%d.%m %H:%M", time.localtime(now))}
    _publish_req(hass)
    LOGGER.info("Telegram: запит доступу — %s %s (чат %s)", name, username, chat_id)
    await _api(hass, "sendMessage", chat_id=int(chat_id),
               text="Вітаю! Це бот дому. Запит на доступ надіслано власнику — коли він дозволить, я напишу тут.")
    who = f"{name} {username}".strip()
    for cid in _full_ids(hass):
        await _api(hass, "sendMessage", chat_id=int(cid),
                   text=f"🔔 Запит доступу до бота: {who}.\n\nДозволити чи відхилити — у HA: Огляд → Панель → «Telegram-бот: доступ».")
    await hass.services.async_call("persistent_notification", "create", {
        "notification_id": "telegram_access_request", "title": "Telegram-бот: запит доступу",
        "message": f"{who} хоче користуватися вашим Telegram-ботом. Дозволити чи відхилити — Огляд → Панель → «Telegram-бот: доступ»."})


class _Watch(logging.Handler):
    """Ловить «Unauthorized update - neither user id X nor chat id Y …» інтеграції Telegram."""

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(level=logging.WARNING)
        self.hass = hass

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if "Unauthorized update" not in str(record.msg) or not record.args or len(record.args) < 2:
                return
            user_id, chat_id = str(record.args[0]), str(record.args[1])
            if not chat_id.lstrip("-").isdigit():
                chat_id = user_id
            if not chat_id.lstrip("-").isdigit():
                return
            self.hass.loop.call_soon_threadsafe(lambda: self.hass.async_create_task(_on_request(self.hass, user_id, chat_id)))
        except Exception:  # noqa: BLE001 — журнал не має падати через нас
            pass


def _pick_id(hass: HomeAssistant, call: ServiceCall) -> str | None:
    if call.data.get("chat_id") not in (None, ""):
        return str(call.data["chat_id"]).strip()
    st = hass.states.get(PICK)
    if st is None or " · " not in st.state:
        return None
    return st.state.rsplit(" · ", 1)[-1].strip()


def _ok(text: str) -> ServiceResponse:
    LOGGER.info("Telegram доступ: %s", text)
    return {"result": text}


async def _note(hass: HomeAssistant, text: str) -> None:
    await hass.services.async_call("persistent_notification", "create", {
        "notification_id": "telegram_access_result", "title": "Telegram-бот: доступ", "message": text})


async def _allow(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    data = hass.data[_KEY]
    req = data.get("req")
    cid = str(call.data.get("chat_id") or (req or {}).get("chat_id") or "").strip()
    if not cid.lstrip("-").isdigit():
        await _note(hass, "Немає запиту: попросіть людину написати боту «Старт», запит з'явиться в блоці «Новий запит».")
        return _ok("немає запиту")
    e = _entry(hass)
    if e is None:
        return _ok("інтеграції Telegram немає")
    full = bool(call.data.get("full", False))
    name = (req or {}).get("name") if (req and req["chat_id"] == cid) else None
    if not name:
        name, _ = _name(await _api(hass, "getChat", chat_id=int(cid)), cid)
    exists = any(str(s.data.get("chat_id")) == cid for s in e.subentries.values() if s.subentry_type == SUB)
    if not exists:
        hass.config_entries.async_add_subentry(e, ConfigSubentry(data=MappingProxyType({"chat_id": int(cid)}), subentry_type=SUB,
                                                                 title=name, unique_id=cid))
    ids = _full_ids(hass)
    if full and cid not in ids:
        await _set_full(hass, ids + [cid])
    elif not full and cid in ids:
        if len(ids) == 1:
            await _note(hass, f"{name} — єдиний з повним доступом; понизити не можна.")
            return _ok("останній повний доступ")
        await _set_full(hass, [x for x in ids if x != cid])
    if req and req["chat_id"] == cid:
        data["req"] = None
        _publish_req(hass)
        await hass.services.async_call("persistent_notification", "dismiss", {"notification_id": "telegram_access_request"})
    what = "повний доступ (усе, як у власника)" if full else "перегляд стану дому й питання помічнику"
    await _api(hass, "sendMessage", chat_id=int(cid), text=f"✅ Доступ надано: {what}.\n\nНатисніть /start — з'являться кнопки.")
    _publish(hass)
    await _note(hass, f"{name}: доступ надано — {what}.")
    return _ok(f"{name}: {what}")


async def _reject(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    data = hass.data[_KEY]
    req = data.get("req")
    cid = str(call.data.get("chat_id") or (req or {}).get("chat_id") or "").strip()
    if not cid:
        return _ok("немає запиту")
    await _api(hass, "sendMessage", chat_id=int(cid), text="Власник не надав доступу до бота.")
    if req and req["chat_id"] == cid:
        data["req"] = None
        _publish_req(hass)
        await hass.services.async_call("persistent_notification", "dismiss", {"notification_id": "telegram_access_request"})
    return _ok(f"запит {cid} відхилено")


async def _set_access(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    cid = _pick_id(hass, call)
    if not cid:
        await _note(hass, "Оберіть людину в списку «Людина», потім натисніть кнопку.")
        return _ok("людину не обрано")
    e = _entry(hass)
    sub = next((s for s in (e.subentries.values() if e else []) if s.subentry_type == SUB and str(s.data.get("chat_id")) == cid), None)
    if sub is None:
        return _ok("такого чату серед дозволених немає")
    full = bool(call.data["full"])
    ids = _full_ids(hass)
    if full and cid not in ids:
        await _set_full(hass, ids + [cid])
    elif not full and cid in ids:
        if len(ids) == 1:
            await _note(hass, f"{sub.title} — єдиний з повним доступом; понизити не можна.")
            return _ok("останній повний доступ")
        await _set_full(hass, [x for x in ids if x != cid])
    _publish(hass)
    what = "повний доступ" if full else "перегляд і питання"
    await _api(hass, "sendMessage", chat_id=int(cid), text=f"Ваш доступ до бота змінено: {what}.")
    await _note(hass, f"{sub.title}: тепер {what}.")
    return _ok(f"{sub.title}: {what}")


async def _remove(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    cid = _pick_id(hass, call)
    if not cid:
        await _note(hass, "Оберіть людину в списку «Людина», потім натисніть «Прибрати доступ».")
        return _ok("людину не обрано")
    e = _entry(hass)
    sub = next((s for s in (e.subentries.values() if e else []) if s.subentry_type == SUB and str(s.data.get("chat_id")) == cid), None)
    if sub is None:
        return _ok("такого чату серед дозволених немає")
    ids = _full_ids(hass)
    if cid in ids and len(ids) == 1:
        await _note(hass, f"{sub.title} — єдиний з повним доступом; прибрати не можна.")
        return _ok("останній повний доступ")
    await _api(hass, "sendMessage", chat_id=int(cid), text="Доступ до бота прибрано власником.")
    hass.config_entries.async_remove_subentry(e, sub.subentry_id)
    if cid in ids:
        await _set_full(hass, [x for x in ids if x != cid])
    off = _notify_off_ids(hass)
    if cid in off:
        await _set_notify_off(hass, [x for x in off if x != cid])
    await hass.services.async_call("input_select", "select_option", {"entity_id": PICK, "option": PICK_NONE})
    _publish(hass)
    await _note(hass, f"{sub.title}: доступ прибрано.")
    return _ok(f"{sub.title}: прибрано")


async def _set_notify(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Надсилати чи ні сповіщення дому обраній людині (за замовчуванням — усім, кому відкрито доступ)."""
    cid = _pick_id(hass, call)
    if not cid:
        await _note(hass, "Оберіть людину в списку «Людина», потім натисніть «Надсилати сповіщення» або «Без сповіщень».")
        return _ok("людину не обрано")
    e = _entry(hass)
    sub = next((s for s in (e.subentries.values() if e else []) if s.subentry_type == SUB and str(s.data.get("chat_id")) == cid), None)
    if sub is None:
        return _ok("такого чату серед дозволених немає")
    on = bool(call.data["on"])
    ent = _notify_entity(hass, e, sub)
    tgt = hass.states.get(NOTIFY_TARGET)
    if not on and ent and tgt is not None and tgt.state == ent:
        await _note(hass, f"{sub.title} — основний отримувач сповіщень (його чат записано в «Куди надсилати»); йому вони надходять завжди.")
        return _ok("основний отримувач")
    off = _notify_off_ids(hass)
    new = [x for x in off if x != cid] if on else (off if cid in off else off + [cid])
    if new != off and not await _set_notify_off(hass, new):
        await _note(hass, "Немає помічника input_text.telegram_notify_off — запустіть tools/mk_notify_recipients.py.")
        return _ok("немає помічника")
    _publish(hass)
    what = "сповіщення дому надходитимуть" if on else "сповіщення дому більше не надходитимуть"
    await _note(hass, f"{sub.title}: {what}.")
    return _ok(f"{sub.title}: {what}")


async def async_setup(hass: HomeAssistant) -> None:
    """Обробник журналу, служби й датчики — один раз на запуск HA."""
    if _KEY in hass.data:
        return
    hass.data[_KEY] = {"req": None}
    watch = _Watch(hass)
    logging.getLogger("homeassistant.components.telegram_bot").addHandler(watch)

    def wrap(fn):
        async def _h(call: ServiceCall) -> ServiceResponse:
            return await fn(hass, call)
        return _h

    opt_id = vol.Optional("chat_id")
    for name, fn, schema in (
            ("telegram_allow", _allow, vol.Schema({opt_id: vol.Any(cv.string, int), vol.Optional("full", default=False): cv.boolean})),
            ("telegram_reject", _reject, vol.Schema({opt_id: vol.Any(cv.string, int)})),
            ("telegram_set_access", _set_access, vol.Schema({opt_id: vol.Any(cv.string, int), vol.Required("full"): cv.boolean})),
            ("telegram_set_notify", _set_notify, vol.Schema({opt_id: vol.Any(cv.string, int), vol.Required("on"): cv.boolean})),
            ("telegram_remove", _remove, vol.Schema({opt_id: vol.Any(cv.string, int)}))):
        hass.services.async_register(DOMAIN, name, wrap(fn), schema=schema, supports_response=SupportsResponse.OPTIONAL)

    async def _refresh(call: ServiceCall) -> ServiceResponse:
        await _bot_refresh(hass, force=True)
        _publish_req(hass)
        a = hass.states.get(S_USERS).attributes
        return {"users": a.get("users", []), "bot": a.get("bot", ""), "bot_name": a.get("bot_name", ""), "bot_link": a.get("bot_link", "")}

    hass.services.async_register(DOMAIN, "telegram_refresh", _refresh, schema=vol.Schema({}), supports_response=SupportsResponse.OPTIONAL)

    @callback
    def _later(_now=None) -> None:
        _publish(hass)
        _publish_req(hass)
        hass.async_create_task(_bot_refresh(hass, force=True))

    _later()

    @callback
    def _tick(_now) -> None:
        hass.async_create_task(_bot_refresh(hass, force=True))

    async_track_time_interval(hass, _tick, timedelta(seconds=BOT_TTL))

    @callback
    def _on_started(_event) -> None:
        _later()

    # input_text / input_select можуть піднятися пізніше за нас — ще раз, коли HA запуститься
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _on_started)
