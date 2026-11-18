"""Надійний голос помічника (13.11, Т115) — сутність синтезу поверх тих самих голосів Microsoft Edge.

Чому не штатна інтеграція edge_tts — див. edgesynth.py: завислий запит блокував фразу на хвилини («голос відповіді не
прийшов»), а довга відповідь різалась на кожній комі (паузи по 1,1 с). Ця сутність:
  • озвучує з межами часу, підстраховкою другим/третім з'єднанням і продовженням після обриву (edgesynth.stream);
  • звук віддає порціями, щойно надійшов: початок — за ~1 с за будь-якої довжини відповіді;
  • готовий текст озвучує ОДНИМ запитом (без стиків і пауз на комах); лише текст, що надходить потоком від моделі,
    ділить на межах речень (edgesynth.Splitter), частини синтезує наперед (по дві одночасно) і віддає по порядку;
  • веде лічбу (фраз, підстраховок, продовжень, збоїв, час останньої фрази) — в атрибутах сутності: видно в HA без журналу.

Новий шар не має бути гіршим за старий за жодних обставин:
  • вимикач «Надійний синтез голосу» (input_boolean.tts_robust, сторінка «Панель») вимкнено — запит просто передається
    штатній edge_tts (як було до 13.11): власник може порівняти й повернути старе без мене;
  • несподівана помилка МОГО коду до першого звуку — цю фразу озвучує штатна edge_tts (лічильник «озвучено штатним після
    помилки» й запис у журналі), а не тиша;
  • сутності немає взагалі (не завантажилась) — конвеєри повертає на штатну __init__._tts_guard, сповіщення — умова в
    самих сценаріях (tools/voices.py fallback).
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import sys
import time
from collections.abc import AsyncGenerator
from typing import Any

from homeassistant.components.tts import TextToSpeechEntity, TtsAudioType, TTSAudioRequest, TTSAudioResponse
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, LOGGER, TTS_ORIGINAL, TTS_ROBUST, TTS_SWITCH
from .edgesynth import Info, Splitter, SynthError, plan, stream

DATA_OWNER = DOMAIN + "_tts"          # який запис інтеграції веде сутність
REQUIREMENT = "edge-tts>=7.0.0"       # ставиться лише якщо бібліотеки немає (звичайно її вже поставила штатна edge_tts)
DEFAULT_LANG = "uk-UA"
# мова → голоси (перший — типовий, коли конвеєр голосу не передав)
VOICES = {
    "uk-UA": ["uk-UA-PolinaNeural", "uk-UA-OstapNeural"],
    "ru-RU": ["ru-RU-SvetlanaNeural", "ru-RU-DmitryNeural"],
    "en-US": ["en-US-AvaNeural", "en-US-AndrewNeural", "en-US-EmmaNeural", "en-US-GuyNeural"],
    "en-GB": ["en-GB-SoniaNeural", "en-GB-RyanNeural"],
    "pl-PL": ["pl-PL-ZofiaNeural", "pl-PL-MarekNeural"],
    "de-DE": ["de-DE-KatjaNeural", "de-DE-ConradNeural"],
}
AHEAD = 2            # скільки частин синтезувати одночасно
TEXT_WAIT = 60.0     # запасний шлях: скільки чекати, поки модель допише текст
STOCK_FIRST = 20.0   # запасний шлях: скільки чекати перший звук штатної (панель чекає 20 с)
STOCK_GAP = 30.0     # …і наступні порції

# лічильники й остання фраза: ключ у коді → підпис в атрибутах сутності (українською — їх читає власник)
LABELS = {
    "since": "лічба з",
    "phrases": "фраз озвучено",
    "parts": "частин (запитів до сервісу)",
    "hedges": "підстраховок (додаткових з'єднань)",
    "resumes": "продовжень після обриву",
    "failures": "збоїв (фраза не озвучена)",
    "fallbacks": "озвучено штатним після помилки",
    "passed": "передано штатному (вимикач вимкнено)",
    "last_total_ms": "остання фраза: усього, мс",
    "last_first_ms": "остання фраза: до першого звуку, мс",
    "last_chars": "остання фраза: знаків",
    "last_hedge": "остання підстраховка",
    "last_error": "останній збій",
}
COUNTERS = ("phrases", "parts", "hedges", "resumes", "failures", "fallbacks", "passed")


def _stamp() -> str:
    try:
        from homeassistant.util import dt as dt_util

        return dt_util.now().strftime("%d.%m %H:%M:%S")
    except Exception:  # noqa: BLE001 — перевірка без HA
        return time.strftime("%d.%m %H:%M:%S")


async def _ensure_library(hass: HomeAssistant) -> None:
    """Бібліотека edge-tts: завантажити поза циклом подій; немає — поставити (як це робить HA для вимог інтеграцій)."""
    if "edge_tts" in sys.modules:
        return       # уже завантажена (штатною edge_tts): не ставати в чергу завантажень на старті HA (13.11 — понад 10 с)
    load = getattr(hass, "async_add_import_executor_job", hass.async_add_executor_job)
    try:
        await load(importlib.import_module, "edge_tts")
        return
    except ImportError:
        pass
    from homeassistant.requirements import async_process_requirements

    await async_process_requirements(hass, DOMAIN, [REQUIREMENT])
    await load(importlib.import_module, "edge_tts")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    # одна сутність на весь HA; її веде запис із найменшим ідентифікатором (порядок запуску записів не визначений,
    # а сутність має лишатись тією самою — на неї налаштовано конвеєри)
    owner = min((e.entry_id for e in hass.config_entries.async_entries(DOMAIN) if not e.disabled_by), default=entry.entry_id)
    if entry.entry_id != owner:
        return
    try:
        await _ensure_library(hass)
    except Exception as err:  # noqa: BLE001 — без бібліотеки сутність марна: не створюємо, спрацює запасний шлях
        LOGGER.error("надійний синтез: бібліотеки edge-tts немає (%s: %s) — сутність не створено", err.__class__.__name__, err)
        return
    async_add_entities([RobustEdgeTTS()])
    hass.data[DATA_OWNER] = entry.entry_id


class RobustEdgeTTS(TextToSpeechEntity):
    """Голоси Edge з межами часу, підстраховкою й запасним шляхом."""

    _attr_has_entity_name = True
    _attr_name = "Голос Edge (надійний)"
    _attr_unique_id = DOMAIN + "_tts_edge_robust"
    _attr_icon = "mdi:account-voice"

    def __init__(self) -> None:
        self.entity_id = TTS_ROBUST      # сталий ідентифікатор (не від назви): він записаний у конвеєрах і сценаріях
        self._st: dict[str, Any] = {k: (0 if k in COUNTERS else None) for k in LABELS}
        self._st["since"] = _stamp()[:5]

    async def async_added_to_hass(self) -> None:
        """Лічильники переживають перезапуск HA (інакше «збоїв: 0» означало б лише «від останнього запуску»)."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is None:
            return
        for key in COUNTERS:
            value = last.attributes.get(LABELS[key])
            if isinstance(value, int) and value >= 0:
                self._st[key] = value
        for key in ("since", "last_hedge", "last_error"):
            if isinstance(last.attributes.get(LABELS[key]), str):
                self._st[key] = last.attributes[LABELS[key]]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {LABELS[k]: v for k, v in self._st.items()}

    @property
    def default_language(self) -> str:
        return DEFAULT_LANG

    @property
    def supported_languages(self) -> list[str]:
        return list(VOICES)

    @property
    def supported_options(self) -> list[str]:
        return ["voice", "rate", "pitch", "volume"]

    def async_get_supported_voices(self, language: str):
        try:
            from homeassistant.components.tts import Voice
        except ImportError:
            return None
        return [Voice(v, v.split("-")[2].replace("Neural", "")) for v in VOICES.get(language, [])] or None

    # ── вибір шляху ──
    def _stock(self):
        """Штатна сутність edge_tts (HACS), якщо вона є."""
        try:
            comp = self.hass.data.get("tts")      # EntityComponent синтезу (ключ HassKey("tts") дорівнює рядку)
            return comp.get_entity(TTS_ORIGINAL) if comp is not None else None
        except Exception:  # noqa: BLE001 — інша версія HA: без штатної обійдемось
            return None

    def _switched_off(self) -> bool:
        st = self.hass.states.get(TTS_SWITCH)
        return st is not None and st.state == "off"

    @staticmethod
    def _voice(language: str, options: dict[str, Any] | None) -> str:
        v = (options or {}).get("voice")
        if v:
            return v
        if language in VOICES:
            return VOICES[language][0]
        if language and language.count("-") >= 2:      # як у edge_tts: назву голосу передано мовою
            return language
        return VOICES[DEFAULT_LANG][0]

    # ── синтез частин ──
    async def _one(self, text: str, voice: str, o: dict[str, Any], tail: float | None = None) -> AsyncGenerator[bytes]:
        """Одна частина тексту: звук порціями; лічба й журнал. tail — скільки тиші лишити наприкінці (None — як є)."""
        info = Info()
        try:
            async for chunk in stream(text, voice, rate=o.get("rate", "+0%"), pitch=o.get("pitch", "+0Hz"), volume=o.get("volume", "+0%"),
                                      info=info, tail=tail):
                yield chunk
        except SynthError as err:
            self._note(info, text)
            self._fail(str(err))
            LOGGER.warning("надійний синтез: %s («%s»)", err, text[:60])
            raise HomeAssistantError(f"Голос не озвучив фразу: {err}") from err
        self._st["parts"] += 1
        self._note(info, text)

    def _note(self, info: Info, text: str) -> None:
        """Підстраховки й продовження однієї частини — в лічильники й журнал."""
        if info.attempts <= 1 and not info.resumes:
            return
        self._st["hedges"] += max(0, info.attempts - 1 - info.resumes)
        self._st["resumes"] += info.resumes
        what = "з'єднань %d, продовжень %d, перший звук за %d мс: %s" % (info.attempts, info.resumes, info.first_ms, "; ".join(info.reasons))
        self._st["last_hedge"] = ("%s — %s" % (_stamp(), what))[:250]
        LOGGER.warning("надійний синтез: «%s» — %s", text[:60], what)

    def _fail(self, why: str) -> None:
        self._st["failures"] += 1
        self._st["last_error"] = ("%s — %s" % (_stamp(), why))[:250]
        self.async_write_ha_state()

    @staticmethod
    async def _pieces(queue: asyncio.Queue) -> AsyncGenerator[tuple[str, float | None]]:
        """Текст із черги → частини для озвучення: (текст, скільки тиші лишити наприкінці або None). Якщо текст прийшов
        одразу весь (так HA подає готову відповідь) — plan(): звичайно одна частина, а довге перше речення — ще й
        початок до першої коми окремо (звук починається на секунду раніше); якщо надходить потоком (модель пише) —
        Splitter, частинами по реченнях."""
        sp = Splitter()
        streaming = False
        end = False
        while not end:
            item = await queue.get()
            text = ""
            while True:                      # забрати все, що вже є в черзі
                if item is None:
                    end = True
                    break
                text += item
                if queue.empty():
                    break
                item = queue.get_nowait()
            if end and not streaming:
                parts = plan(text)           # весь текст відомий від початку
            else:
                streaming = True
                parts = [(p, None) for p in sp.feed(text) + (sp.flush() if end else [])]
            for p in parts:
                yield p

    async def _parts(self, pieces: AsyncGenerator[tuple[str, float | None]], voice: str, o: dict[str, Any]) -> AsyncGenerator[bytes]:
        """Частини тексту → звук по порядку, порціями. Перша частина йде слухачеві одразу, наступні синтезуються наперед
        (до AHEAD одночасно) у свої черги."""
        order: asyncio.Queue[asyncio.Queue | None] = asyncio.Queue()
        sem = asyncio.Semaphore(AHEAD)
        tasks: list[asyncio.Task] = []

        async def speak(text: str, tail: float | None, out: asyncio.Queue) -> None:
            try:
                async with sem:
                    async for chunk in self._one(text, voice, o, tail):
                        out.put_nowait(chunk)
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001 — помилку частини побачить той, хто читає її чергу
                out.put_nowait(err)
            else:
                out.put_nowait(None)

        async def produce() -> None:
            try:
                async for piece, tail in pieces:
                    if piece.strip():
                        out: asyncio.Queue = asyncio.Queue()
                        tasks.append(asyncio.ensure_future(speak(piece, tail, out)))
                        order.put_nowait(out)
            finally:
                order.put_nowait(None)

        producer = asyncio.ensure_future(produce())
        try:
            while (out := await order.get()) is not None:
                while (item := await out.get()) is not None:
                    if isinstance(item, Exception):
                        raise item
                    yield item
            await producer
        finally:
            every = [producer, *tasks]
            for t in every:
                if not t.done():
                    t.cancel()
            await asyncio.wait(every, timeout=2.0)       # дати з'єднанням закритись
            for t in every:
                if t.done() and not t.cancelled():
                    t.exception()                        # забрати винятки частин, до яких не дійшло

    # ── вхід від HA: текст потоком (HA і готовий текст подає так само — одним шматком) ──
    async def async_stream_tts_audio(self, request: TTSAudioRequest) -> TTSAudioResponse:
        if self._switched_off():
            stock = self._stock()
            if stock is not None:
                self._st["passed"] += 1
                self.async_write_ha_state()
                return await stock.async_stream_tts_audio(request)
        return TTSAudioResponse("mp3", self._stream(request))

    async def async_get_tts_audio(self, message: str, language: str, options: dict[str, Any]) -> TtsAudioType:
        async def one() -> AsyncGenerator[str]:
            yield message

        resp = await self.async_stream_tts_audio(TTSAudioRequest(language=language, options=options or {}, message_gen=one()))
        return resp.extension, b"".join([chunk async for chunk in resp.data_gen])

    async def _stream(self, request: TTSAudioRequest) -> AsyncGenerator[bytes]:
        t0 = time.monotonic()
        options = dict(request.options or {})
        seen: list[str] = []
        queue: asyncio.Queue[str | None] = asyncio.Queue()

        async def read() -> None:
            # текст читає окрема задача: якщо мій поділ чи синтез упаде, текст однаково дочитається — для запасного шляху
            try:
                async for chunk in request.message_gen:
                    if chunk:
                        seen.append(chunk)
                        queue.put_nowait(chunk)
            finally:
                queue.put_nowait(None)

        reader = asyncio.ensure_future(read())
        sent = 0
        first_ms: int | None = None
        bug: Exception | None = None
        try:
            try:
                voice = self._voice(request.language, options)
                # aclosing: слухач пішов («стоп») — синтез частин скасовується одразу, а не коли дійде черга збирача сміття
                async with contextlib.aclosing(self._parts(self._pieces(queue), voice, options)) as parts:
                    async for audio in parts:
                        if first_ms is None:
                            first_ms = round((time.monotonic() - t0) * 1000)
                        sent += len(audio)
                        yield audio
            except HomeAssistantError:
                raise                                   # сервіс не відповів за всі спроби — штатна теж не відповість
            except Exception as err:  # noqa: BLE001 — помилка мого коду (або параметрів): не лишати дім без голосу
                bug = err
            if bug is None:
                await reader                            # обірвалось джерело тексту (модель) — помилка звідти, як є
                if not sent:
                    raise HomeAssistantError("Немає тексту для озвучення")
            else:
                stock = self._stock()
                if sent or stock is None:
                    self._fail("помилка шару синтезу: %r" % (bug,))
                    LOGGER.error("надійний синтез: помилка %r після %d Б звуку, штатної %s", bug, sent, "немає" if stock is None else "не кличу",
                                 exc_info=bug)
                    raise HomeAssistantError(f"Голос не озвучив фразу: {bug!r}") from bug
                LOGGER.error("надійний синтез: несподівана помилка %r — фразу озвучує штатна edge_tts", bug, exc_info=bug)
                try:
                    await asyncio.wait_for(asyncio.shield(reader), TEXT_WAIT)
                except asyncio.TimeoutError:
                    self._fail("помилка шару синтезу (%r), а текст не дочитався за %d с" % (bug, TEXT_WAIT))
                    raise HomeAssistantError("Голос не озвучив фразу: текст не дочитався") from bug
                self._st["fallbacks"] += 1
                self._st["last_error"] = ("%s — озвучено штатним після помилки: %r" % (_stamp(), bug))[:250]
                async for audio in self._via_stock(stock, "".join(seen), request):
                    if first_ms is None:
                        first_ms = round((time.monotonic() - t0) * 1000)
                    sent += len(audio)
                    yield audio
        finally:
            if not reader.done():
                reader.cancel()
            elif not reader.cancelled():
                reader.exception()
        self._st["phrases"] += 1
        self._st["last_chars"] = len("".join(seen))
        self._st["last_total_ms"] = round((time.monotonic() - t0) * 1000)
        self._st["last_first_ms"] = first_ms
        self.async_write_ha_state()

    async def _via_stock(self, stock: Any, text: str, request: TTSAudioRequest) -> AsyncGenerator[bytes]:
        """Запасний шлях: фразу озвучує штатна edge_tts — теж із межами очікування (її потік не скасувати, але й не чекаємо вічно)."""
        async def one() -> AsyncGenerator[str]:
            yield text

        try:
            resp = await asyncio.wait_for(
                stock.async_stream_tts_audio(TTSAudioRequest(language=request.language, options=request.options, message_gen=one())),
                STOCK_FIRST)
            if resp.extension != "mp3":
                raise HomeAssistantError(f"Штатний синтез віддав {resp.extension}, а не mp3")
            agen = resp.data_gen.__aiter__()
            first = True
            try:
                while True:
                    try:
                        chunk = await asyncio.wait_for(agen.__anext__(), STOCK_FIRST if first else STOCK_GAP)
                    except StopAsyncIteration:
                        break
                    first = False
                    yield chunk
            finally:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(agen.aclose(), 1.0)
        except asyncio.TimeoutError:
            self._fail("штатний синтез (запасний шлях) не відповів")
            raise HomeAssistantError("Голос не озвучив фразу: штатний синтез не відповів") from None
