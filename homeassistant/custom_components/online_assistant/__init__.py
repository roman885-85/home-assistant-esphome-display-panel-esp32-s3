"""Онлайн-помічник для Home Assistant: розмовний агент на мовній моделі через OpenAI-сумісний сервіс.

Власник 08.11: «добавь полноценного онлайн помощника типа gpt или deepseek». Безкоштовно без ключа — GPT-OSS 20B
(відкрита модель OpenAI) через Pollinations (1 відповідь на 45 с з однієї адреси); з ключем — DeepSeek, Gemini, OpenAI,
OpenRouter, Groq або будь-який сумісний сервіс. Ключ вписує власник (Налаштування → Пристрої та служби →
Онлайн-помічник → Налаштувати); якщо сервіс з ключем не відповів — запасний безкоштовний.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

PLATFORMS = [Platform.CONVERSATION, Platform.STT]   # STT — розпізнавання через Groq (stt.py), 08.11
DOMAIN_TTS_OK = "online_assistant_tts_ok"   # записи, для яких запущено платформу синтезу (tts.py)
# 08.11 00:10: пробував свій голос Edge «потоком» заради швидкості — виграшу не було, не ввімкнув. 13.11 (Т115) — заради
# НАДІЙНОСТІ: завислий запит штатної edge_tts блокував фразу на хвилини; сутність tts.edge_robust (tts.py, edgesynth.py)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Підняти агента."""
    from homeassistant.helpers import llm

    from .web import WebAPI

    # пошук в інтернеті (web.py) — набір інструментів для моделі; знімається при вивантаженні
    entry.async_on_unload(llm.async_register_api(hass, WebAPI(hass, entry)))
    _register_services(hass)
    # 11.11 (Т98): доступ до Telegram-бота для інших людей — кнопками на сторінці «Панель» (tgaccess.py)
    from . import tgaccess
    await tgaccess.async_setup(hass)
    # 12.11 (Т103): перевірка розпізнавання на записах конвеєра — служба online_assistant.stt_probe (sttprobe.py)
    from . import sttprobe
    await sttprobe.async_setup(hass)
    # 12.11 (Т112): сторож пам'яті доповнення Speech-to-Phrase — служба online_assistant.addon_guard (addonguard.py)
    from . import addonguard
    await addonguard.async_setup(hass)
    # 13.11 (Т105): радіо на панелі — служба online_assistant.radio_url (radio.py): адреса перекодування HA для станцій не в MP3.
    # Під захистом: без неї станції з MP3 грають і так, а розмова, розпізнавання й голос від радіо не залежать
    try:
        from . import radio
        await radio.async_setup(hass)
    except Exception as err:  # noqa: BLE001
        from .const import LOGGER
        LOGGER.error("радіо: служба не піднялась (%s: %s)", err.__class__.__name__, err)
    # 14.11: каталог станцій — список у сховищі HA, служби radio_station_*, сторінка «Радіо» в бічному меню (radiocat.py).
    # Теж під захистом: без каталогу розмова й голос працюють, а script.radio_play скаже, що служби радіо немає
    try:
        from . import radiocat
        await radiocat.async_setup(hass)
    except Exception as err:  # noqa: BLE001
        from .const import LOGGER
        LOGGER.error("радіо: каталог станцій не піднявся (%s: %s)", err.__class__.__name__, err)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # 13.11 (Т115): надійний голос Edge (tts.py). Окремо від решти й під захистом: якщо синтез не підніметься (інша
    # версія HA, немає бібліотеки, помилка в tts.py) — розмова й розпізнавання мають працювати далі, а голос — штатний
    try:
        await hass.config_entries.async_forward_entry_setups(entry, [Platform.TTS])
        hass.data.setdefault(DOMAIN_TTS_OK, set()).add(entry.entry_id)
    except Exception as err:  # noqa: BLE001
        from .const import LOGGER
        LOGGER.error("надійний синтез не піднявся (%s: %s) — працює штатний edge_tts", err.__class__.__name__, err)
    # помилку всередині платформи HA лише пише в журнал (сюди вона не долітає), тож після запуску перевіряємо результат
    from homeassistant.helpers.start import async_at_started

    entry.async_on_unload(async_at_started(hass, _tts_guard))
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _tts_guard(hass: HomeAssistant) -> None:
    """Сутності надійного синтезу немає, а конвеєри помічника налаштовано на неї — повернути їм штатний голос Edge
    (інакше помічник мовчав би до мого втручання) і сказати про це сповіщенням. Сценарії сповіщень мають свою умову
    (tools/voices.py fallback). Назад — tools/mk_tts_robust.py, коли сутність знову є."""
    from .const import LOGGER, TTS_ORIGINAL, TTS_ROBUST

    state = hass.states.get(TTS_ROBUST)
    if state is not None and state.state != "unavailable":
        return
    moved: list[str] = []
    try:
        from homeassistant.components.assist_pipeline.pipeline import async_get_pipelines, async_update_pipeline

        for pipeline in list(async_get_pipelines(hass)):
            if pipeline.tts_engine == TTS_ROBUST:
                await async_update_pipeline(hass, pipeline, tts_engine=TTS_ORIGINAL)
                moved.append(pipeline.name)
    except Exception as err:  # noqa: BLE001 — сторож не має валити запуск
        LOGGER.error("надійний синтез: сутності немає, а повернути конвеєрам штатний голос не вдалося (%s: %s)", err.__class__.__name__, err)
        return
    if not moved:
        return
    LOGGER.error("надійний синтез: сутності %s немає — конвеєрам повернуто штатний голос: %s", TTS_ROBUST, ", ".join(moved))
    try:
        from homeassistant.components import persistent_notification

        persistent_notification.async_create(
            hass,
            "Сутність «Голос Edge (надійний)» не завантажилась, тому помічники (%s) тимчасово говорять через штатний Edge TTS. "
            "Подробиці — в журналі Home Assistant (online_assistant)." % ", ".join(moved),
            title="Голос помічника: запасний шлях", notification_id="online_assistant_tts_guard")
    except Exception:  # noqa: BLE001
        pass


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Зупинити агента."""
    platforms = list(PLATFORMS)
    if entry.entry_id in hass.data.get(DOMAIN_TTS_OK, set()):
        platforms.append(Platform.TTS)
        hass.data[DOMAIN_TTS_OK].discard(entry.entry_id)
        if hass.data.get("online_assistant_tts") == entry.entry_id:
            hass.data.pop("online_assistant_tts", None)
    return await hass.config_entries.async_unload_platforms(entry, platforms)


def _register_services(hass: HomeAssistant) -> None:
    """09.11 (Р5): online_assistant.reminder_parse — «через 10 хвилин зняти чайник» → коли й що (remind.py). Голосова команда
    «нагадай …» (tools/mk_reminders.py) кладе результат у список «Нагадування»; у свій час — голос на панелі й Telegram."""
    import voluptuous as vol

    from homeassistant.core import ServiceCall, ServiceResponse, SupportsResponse
    from homeassistant.helpers import config_validation as cv
    from homeassistant.util import dt as dt_util

    from .const import DOMAIN
    from .remind import parse

    async def _parse(call: ServiceCall) -> ServiceResponse:
        due, what = parse(call.data["text"], dt_util.now())
        return {"ok": due is not None, "due": due.isoformat() if due else None, "what": what}

    async def _hist(call: ServiceCall) -> ServiceResponse:
        from .history import get   # 09.11: історія голосу (history.py) — останні count записів

        return {"items": await get(hass).last(int(call.data.get("count", 50)))}

    async def _reauth(call: ServiceCall) -> ServiceResponse:
        # 10.11 (Т89): повторне сполучення інтеграції. HA пропонує його сам лише тоді, коли інтеграція помітила відмову;
        # Samsung UE40J6300 (шифрований канал, порт 8000) застарілий ключ мовчки ігнорує — кнопки «Повторна
        # автентифікація» не з'являється, а «Переналаштувати» в samsungtv змінює лише адресу. Після виклику в
        # «Налаштування → Пристрої та служби» з'являється картка повторної автентифікації (PIN з екрана ТВ вводить власник)
        eid = call.data.get("entry_id")
        entries = [hass.config_entries.async_get_entry(eid)] if eid else hass.config_entries.async_entries(call.data.get("domain") or "")
        started = []
        for e in entries:
            if e is not None:
                e.async_start_reauth(hass)
                started.append({"entry_id": e.entry_id, "title": e.title, "domain": e.domain})
        return {"started": started}

    # Т91 (10.11 23:5x): телевізор — джерело (MainTVAgent2), канал і кнопки з перевіркою, стан прямо з ТВ (tv.py)
    from . import tv as tvmod

    TV_REMOTE = "remote.ue40j6300"

    async def _tv_state(call: ServiceCall) -> ServiceResponse:
        return await tvmod.state(hass)

    async def _tv_source(call: ServiceCall) -> ServiceResponse:
        return await tvmod.set_source(hass, call.data["source"])

    async def _tv_channel(call: ServiceCall) -> ServiceResponse:
        return await tvmod.set_channel(hass, call.data.get("remote", TV_REMOTE), int(call.data["number"]))

    async def _tv_keys(call: ServiceCall) -> ServiceResponse:
        keys = call.data["keys"]
        keys = [keys] if isinstance(keys, str) else list(keys)
        if call.data.get("check", "none") == "change":
            return await tvmod.keys_checked(hass, call.data.get("remote", TV_REMOTE), keys, expect="change", ensure_tv=True)
        if not await tvmod.send_close(hass, keys):
            await hass.services.async_call("remote", "send_command", {"entity_id": call.data.get("remote", TV_REMOTE), "command": keys}, blocking=True)
        return {"ok": True}

    for name, fn, schema in (
            ("tv_state", _tv_state, vol.Schema({})),
            ("tv_source", _tv_source, vol.Schema({vol.Required("source"): cv.string})),
            ("tv_channel", _tv_channel, vol.Schema({vol.Required("number"): vol.Coerce(int), vol.Optional("remote"): cv.entity_id})),
            ("tv_keys", _tv_keys, vol.Schema({vol.Required("keys"): vol.Any(cv.string, [cv.string]), vol.Optional("check", default="none"): vol.In(["none", "change"]),
                                              vol.Optional("remote"): cv.entity_id}))):
        if not hass.services.has_service(DOMAIN, name):
            hass.services.async_register(DOMAIN, name, fn, schema=schema, supports_response=SupportsResponse.OPTIONAL)
    if not hass.services.has_service(DOMAIN, "start_reauth"):
        hass.services.async_register(DOMAIN, "start_reauth", _reauth,
                                     schema=vol.Schema({vol.Optional("entry_id"): cv.string, vol.Optional("domain"): cv.string}),
                                     supports_response=SupportsResponse.OPTIONAL)
    async def _tts_check(call: ServiceCall) -> ServiceResponse:
        # 13.11 (Т115): чи є все, від чого залежить надійний синтез і його запасні шляхи — без жодних змін у HA.
        # Після оновлення HA: бібліотека на місці, служби конвеєрів (ними _tts_guard повертає штатний голос) не перейменовано.
        import importlib
        import inspect

        from .const import TTS_ORIGINAL, TTS_ROBUST, TTS_SWITCH

        out: dict = {}
        try:
            mod = await hass.async_add_import_executor_job(importlib.import_module, "edge_tts")
            out["edge_tts"] = str(getattr(mod, "__version__", "є"))
            out["communicate"] = [p for p in inspect.signature(mod.Communicate.__init__).parameters if p != "self"]
        except Exception as err:  # noqa: BLE001
            out["edge_tts"] = "помилка: %r" % (err,)
        try:
            from homeassistant.components.assist_pipeline.pipeline import async_get_pipelines, async_update_pipeline

            out["pipeline_update"] = list(inspect.signature(async_update_pipeline).parameters)
            out["pipelines"] = {p.name: p.tts_engine for p in async_get_pipelines(hass)}
        except Exception as err:  # noqa: BLE001
            out["pipeline_update"] = "помилка: %r" % (err,)
        try:
            from homeassistant.components.tts import TTSAudioRequest

            out["tts_request"] = list(getattr(TTSAudioRequest, "__dataclass_fields__", {}))
        except Exception as err:  # noqa: BLE001
            out["tts_request"] = "помилка: %r" % (err,)
        import sys

        core = sys.modules.get(__package__ + ".edgesynth")
        out["core_version"] = str(getattr(core, "VERSION", None)) if core is not None else None
        st = hass.states.get(TTS_ROBUST)
        out["entity"] = st.state if st is not None else None
        comp = hass.data.get("tts")
        try:
            stock = comp.get_entity(TTS_ORIGINAL) if comp is not None else None
            out["stock_entity"] = stock is not None
            out["stock_streams"] = bool(stock is not None and stock.async_supports_streaming_input())
            robust = comp.get_entity(TTS_ROBUST) if comp is not None else None
            out["robust_streams"] = bool(robust is not None and robust.async_supports_streaming_input())
        except Exception as err:  # noqa: BLE001
            out["stock_entity"] = "помилка: %r" % (err,)
        sw = hass.states.get(TTS_SWITCH)
        out["switch"] = sw.state if sw is not None else None
        return out

    async def _tts_reload(call: ServiceCall) -> ServiceResponse:
        # 13.11 (Т115): підхопити зміни ядра синтезу (edgesynth.py: правила поділу тексту, межі часу, підстраховка) БЕЗ
        # перезапуску HA — ядро від HA не залежить. Новий код спершу завантажується окремо; якщо в ньому помилка, старе
        # ядро лишається недоторканим. Фрази, що саме озвучуються, договорюються старим кодом.
        import importlib.util
        import sys

        name = __package__ + ".edgesynth"
        old = sys.modules.get(name)
        if old is None:
            return {"ok": False, "error": "ядро синтезу не завантажене (сутності немає?)"}
        before = str(getattr(old, "VERSION", "?"))
        need = ("Info", "Splitter", "SynthError", "plan", "stream")

        def _load():
            spec = importlib.util.spec_from_file_location(name, old.__file__)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            for n in need + ("VERSION",):
                getattr(mod, n)
            return mod

        try:
            new = await hass.async_add_executor_job(_load)
        except Exception as err:  # noqa: BLE001 — новий файл із помилкою: працюємо на старому
            return {"ok": False, "error": "%s: %s" % (err.__class__.__name__, err), "version": before}
        sys.modules[name] = new
        tts_mod = sys.modules.get(__package__ + ".tts")
        if tts_mod is not None:
            for n in need:
                setattr(tts_mod, n, getattr(new, n))
        keys = ("HEDGE", "FIRST_TOTAL", "GAP", "RESUMES", "SINGLE_MAX", "FAST_MAX", "CUT_FROM", "CUT_TO", "COMMA_TAIL", "SENT_TAIL", "ONE_MAX")
        return {"ok": True, "before": before, "version": str(new.VERSION), "settings": {k: getattr(new, k, None) for k in keys}}

    if not hass.services.has_service(DOMAIN, "tts_reload"):
        hass.services.async_register(DOMAIN, "tts_reload", _tts_reload, schema=vol.Schema({}), supports_response=SupportsResponse.ONLY)
    if not hass.services.has_service(DOMAIN, "tts_check"):
        hass.services.async_register(DOMAIN, "tts_check", _tts_check, schema=vol.Schema({}), supports_response=SupportsResponse.ONLY)
    if not hass.services.has_service(DOMAIN, "reminder_parse"):
        hass.services.async_register(DOMAIN, "reminder_parse", _parse, schema=vol.Schema({vol.Required("text"): cv.string}),
                                     supports_response=SupportsResponse.ONLY)
    if not hass.services.has_service(DOMAIN, "voice_history"):
        hass.services.async_register(DOMAIN, "voice_history", _hist,
                                     schema=vol.Schema({vol.Optional("count", default=50): vol.All(vol.Coerce(int), vol.Range(min=1, max=400))}),
                                     supports_response=SupportsResponse.ONLY)
