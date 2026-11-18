"""Розпізнавання мови для «Розумного» через Groq Whisper (08.11, власник: «при нажатии внешнего голосового помощника
долго думает»).

Локальний Whisper (доповнення, модель base на процесорі NAS) розпізнавав фразу 6–7 с, а коли NAS зайнятий — 12–15 с.
Groq (той самий ключ, що й для відповідей, якщо обрано сервіс Groq) розпізнає модель whisper-large-v3-turbo за ~1 с і
точніше. Якщо Groq не налаштовано, недоступний чи не відповів за 8 с — той самий запис іде в локальний Whisper
(stt.faster_whisper), тож розпізнавання не пропадає. Звук іде в Groq лише для конвеєра, де вибрано цю сутність
(«Розумний»); звичайні команди («Okay Nabu») розпізнає Speech-to-Phrase на самому NAS.
"""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import re
import struct
import time
import zlib
from collections.abc import AsyncIterable

import aiohttp
import numpy as np

from homeassistant.components import stt
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_API_KEY, CONF_PROVIDER, DOMAIN, LOGGER, SILENCE
from .history import note

GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
# 12.11 (Т104, власник: «не распознает команды — выключи телевизор, отвечает — телевизор уже включен»): на записах 18:53
# whisper-large-v3-turbo чув «Включи телевизор» / «ВЫЛЛУБИТЕ ЛЕВИЗОР» замість «Выключи» / «Выруби» (2 з 3), а
# whisper-large-v3 — усі три правильно, з упевненістю −0,12…−0,16 проти −0,26…−0,66; час той самий (~0,2–0,35 с).
# Порівняння на 24 записах 09–12.11 (tools/stt_probe.py, model_cmp): справжні фрази — large-v3 14 з 14, turbo 11 з 14.
GROQ_STT_MODEL = "whisper-large-v3"
# Друга модель — лише для звірки сумнівного (див. _groq): у тиші й шумі моделі вигадують РІЗНЕ («Прошу сейчас за вас.» /
# «Дякую за перегляд!»), а справжню мову чують однаково.
GROQ_STT_CHECK_MODEL = "whisper-large-v3-turbo"
# Сумнівне — найкраща впевненість відрізків нижча за це. Заміри 12.11 (large-v3): справжні фрази −0,08…−0,21 (коротке
# «22.» — −0,79, тому його рятує звірка), вигадане в тиші/шумі −0,57…−0,75.
DOUBT_LOGPROB = -0.45
GROQ_CHECK_TIMEOUT = 4.0
LOCAL_STT = "stt.faster_whisper"
GROQ_TIMEOUT = 8.0
# підказка для Whisper: мова й слова цього дому (схиляє розпізнавання до української/російської, а не польської тощо)
PROMPT = "Розмова з домашнім помічником українською або російською. Разговор с домашним помощником."
# 09.11 назви мереж («Meest, Нова пошта, Укрпошта, АТБ, Сільпо, ПриватБанк, Дніпро») були в підказці — 11.11 прибрано: у тиші
# Whisper переказує підказку («Меністерка, АТБ, Сільпо, Парк, Дніпро», «Треба, Сільпо, Парк, Дніпро»), і модель розповідала,
# де найближчі магазини, коли в кімнаті ніхто не говорив (власник: «панель периодически начинает сама разговаривать»).
# Правопис назв — після розпізнавання (_SPELL), не підказкою.
_SPELL = [
    (re.compile(r"(?i)\b(м[іиеэ]ст|міс)[ -]?(пошт\w*|експрес\w*|экспресс?\w*)"), "Meest"),
]
# Ворота «є мова» до Groq: найгучніший кадр 20 мс має бути на SPEECH_MIN_RISE дБ над шумом запису (10-й процентиль) і не
# тихішим за SPEECH_MIN_PEAK. Замір 11.11 на 202 записах конвеєра (08–11.11): справжні фрази власника — від 19,7 дБ
# («Когда будет возобновление электроэнергии плановое?», не вдома, шум −53 дБ); порожні сеанси — 8,9–14,0 дБ
# («Дякую.» 12:45, «Меніст, Нова пошта, Сільнош.» 09.11). Поріг 15 дБ — із запасом ~5 дБ до найтихішої справжньої фрази.
SPEECH_MIN_RISE = 15.0
SPEECH_MIN_PEAK = -60.0
# 09.11 (історія голосу 11:03–11:04): у тиші й шумі Whisper «чує» фрази з YouTube-субтитрів і саму підказку
# («Дякую за перегляд!», «Розговор с домашним помічником») — модель на них відповідала. Такий текст = тиша.
_HALLU = re.compile(r"(?i)^\W*(дякую за перегляд|спасибо за просмотр|дякую за увагу|спасибо за внимание|продолжение следует|"
                    r"далі буде|субтитр|редактор субтитр|подписывайтесь|підписуйтесь|ставьте лайк|до нових зустрічей|"
                    r"до новых встреч|thank you for watching|розмова з домашн|разговор с домашн|розговор с домашн)")
# 11.11: у тиші (12:45, рівень шуму, жодного звуку) Whisper «чує» одне слово подяки чи мугикання — сама фраза, нічого більше
_HALLU_WHOLE = re.compile(r"(?i)^\W*(дякую|спасибо|спасибі|thank you|thanks|м(-?м)+|мгм|хм+|угу)\W*$")
_PROMPT_WORDS = set(re.findall(r"\w+", PROMPT.lower()))


def _hallucination(text: str) -> bool:
    t = (text or "").strip().lower()
    if not t or _HALLU.search(t) or _HALLU_WHOLE.match(t):
        return bool(t)
    words = re.findall(r"\w+", t)
    # відлуння підказки: майже всі слова — з неї
    return len(words) >= 3 and sum(w in _PROMPT_WORDS for w in words) / len(words) >= 0.7
LANGS = {"russian": "ru", "ukrainian": "uk", "english": "en", "ru": "ru", "uk": "uk", "en": "en"}


def _speech_level(pcm: bytes, rate: int) -> tuple[float, float]:
    """(підйом найгучнішого кадру 20 мс над 10-м процентилем, рівень цього кадру) — дБ повної шкали, 16 біт."""
    x = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    n = max(1, int(rate * 0.02))
    k = len(x) // n
    if k < 5:
        return 0.0, -120.0
    fr = x[: k * n].reshape(k, n)
    db = 10.0 * np.log10(np.mean(fr * fr, axis=1) + 1e-12)
    return float(db.max() - np.percentile(db, 10)), float(db.max())


def _no_speech(pcm: bytes, rate: int) -> tuple[bool, float, float]:
    try:
        rise, peak = _speech_level(pcm, rate)
    except Exception:  # noqa: BLE001 — не вдалось порахувати: вважати, що мова є
        return False, 0.0, 0.0
    return rise < SPEECH_MIN_RISE or peak < SPEECH_MIN_PEAK, rise, peak


_NUMW = {"нуль": 0, "ноль": 0, "один": 1, "одна": 1, "одну": 1, "два": 2, "дві": 2, "две": 2, "три": 3, "чотири": 4, "четыре": 4,
         "п'ять": 5, "пять": 5, "шість": 6, "шесть": 6, "сім": 7, "семь": 7, "вісім": 8, "восемь": 8, "дев'ять": 9, "девять": 9,
         "десять": 10, "одинадцять": 11, "одиннадцать": 11, "дванадцять": 12, "двенадцать": 12, "тринадцять": 13, "тринадцать": 13,
         "чотирнадцять": 14, "четырнадцать": 14, "п'ятнадцять": 15, "пятнадцать": 15, "шістнадцять": 16, "шестнадцать": 16,
         "сімнадцять": 17, "семнадцать": 17, "вісімнадцять": 18, "восемнадцать": 18, "дев'ятнадцять": 19, "девятнадцать": 19,
         "двадцять": 20, "двадцать": 20, "тридцять": 30, "тридцать": 30, "сорок": 40, "п'ятдесят": 50, "пятьдесят": 50,
         "шістдесят": 60, "шестьдесят": 60, "сімдесят": 70, "семьдесят": 70, "вісімдесят": 80, "восемьдесят": 80,
         "дев'яносто": 90, "девяносто": 90, "сто": 100}


def _norm_cmp(text: str) -> str:
    """Текст для звірки двох розпізнавань: малі літери, без розділових, числівники — цифрами («двадцать два» = «22»)."""
    words = re.findall(r"[\w']+", (text or "").lower().replace("ё", "е").replace("’", "'").replace("ʼ", "'"))
    out: list[str] = []
    i = 0
    while i < len(words):
        v = _NUMW.get(words[i])
        if v is None:
            out.append(words[i])
            i += 1
            continue
        if v >= 20 and v % 10 == 0 and i + 1 < len(words) and 1 <= _NUMW.get(words[i + 1], 0) <= 9:
            v += _NUMW[words[i + 1]]
            i += 1
        out.append(str(v))
        i += 1
    return " ".join(out)


def _agree(a: str, b: str) -> bool:
    """Чи чули дві моделі те саме (схожість ≥ 0,5): «ВЫЛЛУБИТЕ ЛЕВИЗОР» ~ «Выруби телевизор» — так; вигадане в тиші — ні."""
    x, y = _norm_cmp(a), _norm_cmp(b)
    return bool(x) and bool(y) and difflib.SequenceMatcher(None, x, y).ratio() >= 0.5


def _repetitive(text: str) -> bool:
    """Повтори-примари Whisper у шумі («4-4-4-4…», «5.5 kg. 5.5 kg. …»): стиснення gzip > 2,4 — те саме правило, яким
    сам Whisper відкидає зациклений текст (compression_ratio_threshold). Короткі справжні фрази — ~1,0."""
    b = text.encode("utf-8")
    return len(b) >= 24 and len(b) / max(1, len(zlib.compress(b))) > 2.4


def _spell(text: str) -> str:
    for rx, rep in _SPELL:
        text = rx.sub(rep, text)
    return text


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([GroqSTT(entry), CommandsThenGroqSTT(entry)])


def _wav(pcm: bytes, rate: int, bits: int, channels: int) -> bytes:
    block = channels * bits // 8
    return (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * block, block, bits) +
            b"data" + struct.pack("<I", len(pcm)) + pcm)


# Т101 (12.11, власник: «голос продолжал слушать и из-за этого недоступен»): 18:54:29–19:00:40 сеанс панелі в HA «слухав» понад
# 6 хв без жодного шматка звуку — панель вважала себе вільною, а HA чекав звуку вічно. Головне виправлення — у прошивці панелі;
# тут — захист з боку HA, бо сам HA (esphome/assist_satellite.py, 2026.10) попереднього сеансу при новому НЕ скасовує
# (handle_pipeline_start затирає _pipeline_task, а _cancel_running_pipeline скасовує сам себе) — обидва читають ОДНУ чергу звуку:
#  1) новий сеанс того самого сателіта одразу відсторонює попередній від черги (інакше шматки мови діляться навпіл між двома
#     сеансами — і обидва чують уривки); відсторонений нічого більше не читає й нічого панелі не шле (його «кінець» закрив би
#     на панелі НОВИЙ сеанс) — просто чекає, доки HA його скасує (перезавантаження запису ESPHome / перезапуск);
#  2) 8 с без звуку від пристрою — сеанс кинутий: кінець (тиша, без відповіді); понад 45 с — кінець за будь-яких умов.
#     Під час «перехоплення тиші» (binary_sensor.panel_ha_barge_in) панель шле звук лише коли хтось говорить — там чекати можна.
NO_AUDIO_SEC = 8.0
MAX_STREAM_SEC = 45.0
BARGE = "binary_sensor.panel_ha_barge_in"


class _Stream:
    """Один сеанс розпізнавання: звідки (назва задачі конвеєра HA: «<сателіт>_pipeline»), скільки звуку, чим скінчився."""

    __slots__ = ("source", "superseded", "aborted", "t0", "got", "reason")

    def __init__(self, source: str) -> None:
        self.source = source
        self.superseded = asyncio.Event()
        self.aborted = False   # сеанс скасовано (панель сказала «стоп») — потік закінчити, шматки нікому не передавати
        self.t0 = time.monotonic()
        self.got = 0
        self.reason = ""


_LIVE: list[_Stream] = []
_SPILL: dict[str, list[bytes]] = {}


def _open_stream() -> _Stream:
    """Новий сеанс: відсторонити від черги звуку попередні сеанси того самого сателіта."""
    task = asyncio.current_task()
    tok = _Stream(task.get_name() if task is not None else "")
    if tok.source.startswith("assist_satellite."):
        for old in [x for x in _LIVE if x.source == tok.source]:
            old.superseded.set()
            LOGGER.warning("Т101: новий сеанс %s, а попередній (%.0f с тому, %d Б звуку) ще читав чергу — відсторонено",
                           tok.source, time.monotonic() - old.t0, old.got)
    _SPILL.pop(tok.source, None)   # забране до цього сеансу — звук попереднього, новому не потрібен
    _LIVE.append(tok)
    return tok


def _successor(tok: _Stream) -> bool:
    """Чи є живий новіший сеанс того самого сателіта (йому й належить шматок, який цей устиг забрати з черги)."""
    return bool(tok.source) and any(x is not tok and x.source == tok.source and x.t0 >= tok.t0 for x in _LIVE)


async def _guarded(hass: HomeAssistant, stream: AsyncIterable[bytes], tok: _Stream):
    it = stream.__aiter__()
    barge = (st := hass.states.get(BARGE)) is not None and st.state == "on"
    sup = asyncio.ensure_future(tok.superseded.wait())
    nxt: asyncio.Future | None = None
    try:
        while True:
            left = MAX_STREAM_SEC - (time.monotonic() - tok.t0)
            if left <= 0 and not barge:
                LOGGER.warning("Т101: сеанс розпізнавання довше %.0f с — завершую (звуку %d Б)", MAX_STREAM_SEC, tok.got)
                tok.reason = "max"
                return
            if nxt is None:
                nxt = asyncio.ensure_future(it.__anext__())
            done, _pending = await asyncio.wait({nxt, sup}, timeout=None if barge else min(NO_AUDIO_SEC, left),
                                                return_when=asyncio.FIRST_COMPLETED)
            if sup in done:
                # цей сеанс відсторонено (новий сеанс) або скасовано («стоп» панелі): більше нічого не читати. Шматок, який
                # устиг забрати з черги, — звук наступника (HA перед новим сеансом чергу чистить): передати йому
                if nxt.done() and not nxt.cancelled() and nxt.exception() is None and _successor(tok):
                    _SPILL.setdefault(tok.source, []).append(nxt.result())
                tok.reason = "aborted" if tok.aborted else "superseded"
                return
            # шматки, які попередник устиг забрати з черги: вони старші за щойно отриманий — віддати першими
            spill = _SPILL.get(tok.source)
            got_spill = bool(spill)
            while spill:
                chunk = spill.pop(0)
                tok.got += len(chunk)
                yield chunk
            if not done:
                if got_spill:
                    continue
                LOGGER.warning("Т101: %.0f с без звуку від пристрою (було %d Б) — сеанс кинутий, завершую", NO_AUDIO_SEC, tok.got)
                tok.reason = "timeout"
                return
            try:
                chunk = nxt.result()
            except StopAsyncIteration:
                tok.reason = "end"
                return
            nxt = None
            tok.got += len(chunk)
            yield chunk
    finally:
        sup.cancel()
        if nxt is not None:
            if not nxt.done():
                nxt.cancel()   # інакше покинута задача й далі тягла б шматки з черги звуку
            elif not nxt.cancelled():
                nxt.exception()   # забрати (StopAsyncIteration) — інакше «Task exception was never retrieved» у журналі HA
        if tok in _LIVE:
            _LIVE.remove(tok)


# 12.11 (Т109): задачу Speech-to-Phrase НЕ скасовувати посеред потоку. Доповнення на кожен сеанс запускає окремий процес
# розпізнавання (Kaldi, online2-cli-nnet3-decode-faster) і завершує його лише на «кінець звуку» (AudioStop). Обрив з'єднання
# без AudioStop лишає процес жити назавжди: +112…120 МБ пам'яті на кожен обірваний сеанс (замір 20:28). Версія 1.9.7
# скасовувала задачу при «стоп» панелі — шість перевірочних «стопів» 12.11 20:05–20:06 з'їли пам'ять машини HA: HA відповідав
# по 4–12 с, Supervisor не відповідав, зовнішній доступ упав (20:06–20:25). Тепер: потік закінчується штатно (ознака
# aborted/superseded → _guarded повертається → клієнт Wyoming шле AudioStop), задача дороблює сама, результат відкидається.
# Запобіжник: якщо за S2P_GRACE секунд задача не скінчилась — скасувати (AudioStop на той час уже пішов).
S2P_GRACE = 20.0
S2P_START_SEC = 1.5   # за стільки Speech-to-Phrase має взятися за звук (з'єднання з доповненням — мілісекунди)
_DETACHED: set[asyncio.Task] = set()


def _retrieve(task: asyncio.Task) -> None:
    """Забрати виняток завершеної задачі (щоб у журналі HA не було «Task exception was never retrieved»)."""
    if not task.cancelled():
        task.exception()


def _release(task: asyncio.Task | None) -> None:
    if task is None:
        return
    if task.done():
        if not task.cancelled():
            task.exception()   # забрати виняток, якщо був
        return
    if task in _DETACHED:
        return
    _DETACHED.add(task)
    handle = asyncio.get_running_loop().call_later(S2P_GRACE, task.cancel)

    def _done(t: asyncio.Task) -> None:
        handle.cancel()
        _DETACHED.discard(t)
        if not t.cancelled() and t.exception() is not None:
            LOGGER.debug("Speech-to-Phrase (відкинутий сеанс): %s", t.exception().__class__.__name__)

    task.add_done_callback(_done)


async def _zombie(tok: _Stream) -> None:
    """Відсторонений сеанс: нічого не читає й нічого не віддає — чекає скасування (його події зламали б новий сеанс панелі)."""
    LOGGER.info("Т101: відсторонений сеанс %s чекає скасування (звуку було %d Б)", tok.source, tok.got)
    await asyncio.Event().wait()


class GroqSTT(stt.SpeechToTextEntity):
    """Groq Whisper з запасним локальним Whisper."""

    _attr_has_entity_name = True
    _attr_name = "Розпізнавання мови (Groq, запасний — Whisper)"

    def __init__(self, entry: ConfigEntry) -> None:
        self.entry = entry
        self._attr_unique_id = entry.entry_id + "_stt"
        self._attr_device_info = dr.DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=entry.title)

    @property
    def supported_languages(self) -> list[str]:
        return ["ru", "uk", "en"]

    @property
    def supported_formats(self) -> list[stt.AudioFormats]:
        return [stt.AudioFormats.WAV]

    @property
    def supported_codecs(self) -> list[stt.AudioCodecs]:
        return [stt.AudioCodecs.PCM]

    @property
    def supported_bit_rates(self) -> list[stt.AudioBitRates]:
        return [stt.AudioBitRates.BITRATE_16]

    @property
    def supported_sample_rates(self) -> list[stt.AudioSampleRates]:
        return [stt.AudioSampleRates.SAMPLERATE_16000]

    @property
    def supported_channels(self) -> list[stt.AudioChannels]:
        return [stt.AudioChannels.CHANNEL_MONO]

    def _key(self) -> str | None:
        o = {**self.entry.data, **self.entry.options}
        if o.get(CONF_PROVIDER) != "groq":
            return None
        return (o.get(CONF_API_KEY) or "").strip() or None

    async def async_process_audio_stream(self, metadata: stt.SpeechMetadata, stream: AsyncIterable[bytes]) -> stt.SpeechResult:
        tok = _open_stream()
        chunks = [c async for c in _guarded(self.hass, stream, tok)]
        if tok.reason == "superseded":
            chunks.clear()
            await _zombie(tok)
        pcm = b"".join(chunks)
        if not pcm:
            # Т101: звуку не було зовсім (кинутий сеанс) — тиша, без відповіді й без фрази про помилку на панелі
            LOGGER.info("сеанс без жодного звуку — тиша")
            return stt.SpeechResult(SILENCE, stt.SpeechResultState.SUCCESS)
        silent, rise, peak = _no_speech(pcm, int(metadata.sample_rate))
        if silent:
            LOGGER.info("тиша після слова: підйом %.1f дБ, пік %.1f дБ — без розпізнавання й відповіді", rise, peak)
            await note(self.hass, kind="почуто", src="тиша (рівень) — без відповіді", text="",
                       sec=round(len(pcm) / (2 * int(metadata.sample_rate)), 1))
            return stt.SpeechResult(SILENCE, stt.SpeechResultState.SUCCESS)
        key = self._key()
        if key:
            t0 = time.monotonic()
            text = await self._groq(key, pcm, metadata)
            if text == "":
                return stt.SpeechResult(SILENCE, stt.SpeechResultState.SUCCESS)
            if text is not None:
                LOGGER.debug("Groq: %.1f с, %d Б звуку: %s", time.monotonic() - t0, len(pcm), text)
                await note(self.hass, kind="почуто", src="Groq", text=text, sec=round(time.monotonic() - t0, 2))
                return stt.SpeechResult(text, stt.SpeechResultState.SUCCESS)
        res = await self._local(metadata, pcm)
        await note(self.hass, kind="почуто", src="Whisper", text=res.text if res.result == stt.SpeechResultState.SUCCESS else "")
        return res

    async def _groq(self, key: str, pcm: bytes, metadata: stt.SpeechMetadata, doubt: list[str] | None = None) -> str | None:
        session = async_get_clientsession(self.hass)
        rate = int(metadata.sample_rate)
        data = aiohttp.FormData()
        data.add_field("file", _wav(pcm, rate, int(metadata.bit_rate), int(metadata.channel)), filename="speech.wav", content_type="audio/wav")
        data.add_field("model", GROQ_STT_MODEL)
        data.add_field("response_format", "verbose_json")
        data.add_field("temperature", "0")
        data.add_field("prompt", PROMPT)
        try:
            async with session.post(GROQ_STT_URL, data=data, headers={"Authorization": "Bearer " + key},
                                    timeout=aiohttp.ClientTimeout(total=GROQ_TIMEOUT)) as r:
                body = await r.json(content_type=None)
                if r.status >= 400:
                    LOGGER.warning("Groq (розпізнавання): відповідь %d: %s", r.status, str(body)[:200])
                    return None
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            LOGGER.warning("Groq (розпізнавання): немає відповіді (%s) — локальний Whisper", err.__class__.__name__)
            return None
        text = ((body or {}).get("text") or "").strip()
        lang = LANGS.get(str((body or {}).get("language") or "").lower())
        segs = [s for s in ((body or {}).get("segments") or []) if isinstance(s, dict)]
        stats = [(round(float(s.get("no_speech_prob") or 0), 2), round(float(s.get("avg_logprob") or 0), 2),
                  round(float(s.get("compression_ratio") or 0), 2)) for s in segs]
        LOGGER.info("Groq: мова %s, відрізки (тиша, впевненість, стиснення) %s: «%s»", (body or {}).get("language"), stats[:6], text[:120])
        # 11.11 (Т95, записи 14:10 і 10:48 — шум і стуки): Groq «упізнає» шум як англійську (чи норвезьку) і під нашу
        # підказку пише кирилицею вигадане («Розвучить на культуру.», «Розвучить рамки.») з упевненістю −1,49…−1,56;
        # оцінку «мови немає» Groq не дає (завжди 0,0). Справжні фрази власника (7 записів 10–11.11): мова Russian,
        # упевненість −0,12…−0,27. Тож: мова не українська/російська і впевненість усіх відрізків < −1,0 — тиша.
        lang_raw = str((body or {}).get("language") or "").lower()
        if text and segs and lang_raw not in ("ukrainian", "russian", "uk", "ru") and all(st[1] < -1.0 for st in stats):
            LOGGER.info("Groq: «%s» — мова «%s», упевненість %s — вважаю тишею", text[:80], (body or {}).get("language"),
                        [st[1] for st in stats][:6])
            await note(self.hass, kind="почуто", src="Groq (чужа мова, невпевнено — відкинуто)", text=text[:200])
            return ""
        if text and lang is None:
            # мова не наша (коротка фраза «впізналась» польською тощо) — ще раз з мовою конвеєра
            LOGGER.info("Groq: мова «%s» — повтор з «%s»", (body or {}).get("language"), metadata.language)
            data = aiohttp.FormData()
            data.add_field("file", _wav(pcm, rate, int(metadata.bit_rate), int(metadata.channel)), filename="speech.wav", content_type="audio/wav")
            data.add_field("model", GROQ_STT_MODEL)
            data.add_field("language", metadata.language[:2] if metadata.language else "ru")
            data.add_field("temperature", "0")
            try:
                async with session.post(GROQ_STT_URL, data=data, headers={"Authorization": "Bearer " + key},
                                        timeout=aiohttp.ClientTimeout(total=GROQ_TIMEOUT)) as r:
                    body = await r.json(content_type=None)
                    if r.status < 400:
                        text = ((body or {}).get("text") or "").strip() or text
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
                pass
        # 10.11 (Т85: 19:15–19:20 тиша й відлуння панелі → «Мені, що ти збирала-убирала», «Опять», «Павісіло» — і модель
        # відповідала новинами): мова чи ні — оцінки самого Whisper по відрізках (поріг — як у самому Whisper)
        segs = [s for s in ((body or {}).get("segments") or []) if isinstance(s, dict)] or segs
        # «мови немає» за оцінкою моделі: як у самого Whisper — і невпевнений текст (< −1,0), і (11.11, Т95) зациклений
        # (стиснення > 2,4): у шумі Whisper упевнено повторює одне й те саме («4-4-4-4…», впевненість −0,14)
        if text and segs and all(float(s.get("no_speech_prob") or 0) > 0.6 and
                                 (float(s.get("avg_logprob") or 0) < -1.0 or float(s.get("compression_ratio") or 0) > 2.4) for s in segs):
            LOGGER.info("Groq: «%s» — оцінки моделі кажуть «мови немає», вважаю тишею", text)
            await note(self.hass, kind="почуто", src="Groq (тиша за оцінкою — відкинуто)", text=text)
            return ""
        if text and (_hallucination(text) or _repetitive(text) or not re.search(r"\w", text)):
            LOGGER.info("Groq: «%s» — схоже на шум (субтитри/підказка/повтори/самі розділові), вважаю тишею", text[:120])
            await note(self.hass, kind="почуто", src="Groq (шум — відкинуто)", text=text)
            return ""
        # 12.11 (Т104): сумнівне (найкраща впевненість відрізків < DOUBT_LOGPROB) звірити з другою моделлю. Справжню мову
        # обидві чують однаково («22.» ~ «Двадцать два.»), а в тиші й шумі вигадують різне: «Он говорит, что с домашним
        # помощником.» / «Можемо молиться за мою смовну очищение.» (19:05, фон кімнати — на це панель відповіла вголос).
        # Друга модель не відповіла — беремо першу (звірка не має ламати розпізнавання).
        if text and segs:
            conf = max(float(s.get("avg_logprob") or 0) for s in segs)
            if conf < DOUBT_LOGPROB:
                other = await self._groq_text(session, key, pcm, metadata, GROQ_STT_CHECK_MODEL)
                if other is not None and not _agree(text, other):
                    LOGGER.info("Groq: «%s» (упевненість %.2f), друга модель: «%s» — почули різне, вважаю тишею", text[:120], conf, other[:120])
                    await note(self.hass, kind="почуто", src="Groq (дві моделі почули різне — відкинуто)", text=text[:200], s2p=other[:200])
                    if doubt is not None:
                        doubt.extend([text, other])   # третій голос (Speech-to-Phrase) може підтвердити один з варіантів
                    return ""
                LOGGER.info("Groq: «%s» (упевненість %.2f) — звірено з другою моделлю: %s", text[:120], conf,
                            "та сама фраза" if other is not None else "не відповіла, беру як є")
        return _spell(text) if text else None

    async def _groq_text(self, session, key: str, pcm: bytes, metadata: stt.SpeechMetadata, model: str) -> str | None:
        """Лише текст іншою моделлю (для звірки); None — відповіді немає."""
        data = aiohttp.FormData()
        data.add_field("file", _wav(pcm, int(metadata.sample_rate), int(metadata.bit_rate), int(metadata.channel)), filename="speech.wav",
                       content_type="audio/wav")
        data.add_field("model", model)
        data.add_field("temperature", "0")
        data.add_field("prompt", PROMPT)
        try:
            async with session.post(GROQ_STT_URL, data=data, headers={"Authorization": "Bearer " + key},
                                    timeout=aiohttp.ClientTimeout(total=GROQ_CHECK_TIMEOUT)) as r:
                body = await r.json(content_type=None)
                if r.status >= 400:
                    LOGGER.warning("Groq (звірка, %s): відповідь %d", model, r.status)
                    return None
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            LOGGER.warning("Groq (звірка, %s): немає відповіді (%s)", model, err.__class__.__name__)
            return None
        return ((body or {}).get("text") or "").strip()

    async def _local(self, metadata: stt.SpeechMetadata, pcm: bytes) -> stt.SpeechResult:
        ent = stt.async_get_speech_to_text_entity(self.hass, LOCAL_STT)
        if ent is None:
            LOGGER.warning("запасного розпізнавання %s немає", LOCAL_STT)
            return stt.SpeechResult(None, stt.SpeechResultState.ERROR)

        async def gen():
            for i in range(0, len(pcm), 32000):
                yield pcm[i:i + 32000]

        return await ent.internal_async_process_audio_stream(metadata, gen())


LOCAL_COMMANDS = "stt.speech_to_phrase"
# 08.11 23:50 (замір tools/voice_latency.py на справжніх записах з панелі): від кінця фрази до першого звуку відповіді — 9,9 с, з
# них розпізнавання 8,5 с. Speech-to-Phrase на кожну фразу заново запускає декодер Kaldi й читає граф з диска (на ВМ — 4–7 с),
# а попередня версія цього класу ще й чекала кінця звуку, перш ніж віддати його S2P (без накладання на мову, +2,7 с). Тому
# звук іде в S2P одразу, поки людина говорить; щойно звук закінчився — паралельно Groq (~0,3 с). Хто вирішує — див. Т110 нижче
# (з 12.11 — Groq, а Speech-to-Phrase лишається для роботи без інтернету й без ключа Groq).
# 12.11 (Т110): скільки після кінця звуку чекати Groq, коли Speech-to-Phrase уже має текст (Groq зазвичай відповідає за 0,2–0,4 с;
# довше — поганий інтернет, тоді працюємо як без нього), і скільки чекати Speech-to-Phrase як третій голос у сумнівному
ARBITER_WAIT = 2.5
DOUBT_S2P_WAIT = 2.0


class CommandsThenGroqSTT(GroqSTT):
    """Команди дому (Speech-to-Phrase) і Groq паралельно; вирішує Groq, Speech-to-Phrase — коли Groq недоступний."""

    _attr_name = "Розпізнавання: команди, інакше Groq"

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry)
        self._attr_unique_id = entry.entry_id + "_stt_commands_groq"

    async def async_process_audio_stream(self, metadata: stt.SpeechMetadata, stream: AsyncIterable[bytes]) -> stt.SpeechResult:
        buf = bytearray()
        ended = asyncio.Event()
        started = asyncio.Event()
        tok = _open_stream()
        g = _guarded(self.hass, stream, tok)
        dropped = False

        async def tee():
            started.set()
            if dropped:   # Speech-to-Phrase узявся за звук запізно — його вже дочитує гілка Groq
                return
            try:
                async for chunk in g:
                    buf.extend(chunk)
                    yield chunk
            finally:
                ended.set()

        ent = stt.async_get_speech_to_text_entity(self.hass, LOCAL_COMMANDS)
        key = self._key()
        s2p_task: asyncio.Task | None = None
        try:
            if ent is not None:
                gen = tee()
                s2p_task = asyncio.create_task(ent.internal_async_process_audio_stream(metadata, gen))
                s2p_task.add_done_callback(_retrieve)
                # Т109: Speech-to-Phrase може не взятися за звук (доповнення зупинене, перезапускається, перевантажене) або
                # скінчити посеред нього (обрив з'єднання). Раніше сеанс тоді чекав кінця потоку, якого ніхто не читав, —
                # «слухаю» аж до сторожа панелі (30 с), хоча Groq міг розпізнати. Тепер звук дочитує ця гілка, розпізнає Groq.
                w = asyncio.ensure_future(started.wait())
                try:
                    await asyncio.wait({s2p_task, w}, timeout=S2P_START_SEC, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    w.cancel()
                if started.is_set():
                    w = asyncio.ensure_future(ended.wait())
                    try:
                        await asyncio.wait({s2p_task, w}, return_when=asyncio.FIRST_COMPLETED)
                    finally:
                        w.cancel()
                if not ended.is_set():
                    dropped = True
                    LOGGER.warning("Speech-to-Phrase %s — звук дочитую без нього, розпізнає Groq",
                                   "скінчив посеред звуку" if started.is_set() else "не взявся за звук за %.1f с" % S2P_START_SEC)
                    with contextlib.suppress(Exception):
                        await gen.aclose()
                    async for chunk in g:
                        buf.extend(chunk)
            else:
                async for chunk in g:
                    buf.extend(chunk)
            if tok.reason == "superseded":
                _release(s2p_task)
                buf.clear()
                await _zombie(tok)
        except asyncio.CancelledError:
            # Т101: сеанс скасовано (панель сказала «стоп») — задача Speech-to-Phrase не має далі читати чергу звуку: до 12.11
            # вона лишалась жити й забирала шматки мови в НАСТУПНОГО сеансу. Т109: але й не обривати її — закінчити потік
            # (ознака aborted будить _guarded, той повертається, клієнт шле AudioStop) і дати доробити саму.
            tok.aborted = True
            tok.superseded.set()
            _release(s2p_task)
            raise
        if not buf:
            _release(s2p_task)
            # Т101: звуку не було зовсім (кинутий сеанс) — тиша, без відповіді й без фрази про помилку на панелі
            LOGGER.info("сеанс без жодного звуку — тиша")
            return stt.SpeechResult(SILENCE, stt.SpeechResultState.SUCCESS)
        silent, rise, peak = _no_speech(bytes(buf), int(metadata.sample_rate))
        if silent:
            _release(s2p_task)
            LOGGER.info("тиша після слова: підйом %.1f дБ, пік %.1f дБ — без розпізнавання й відповіді", rise, peak)
            await note(self.hass, kind="почуто", src="тиша (рівень) — без відповіді", text="",
                       sec=round(len(buf) / (2 * int(metadata.sample_rate)), 1))
            return stt.SpeechResult(SILENCE, stt.SpeechResultState.SUCCESS)
        t_end = time.monotonic()
        doubt: list[str] = []
        groq_task = asyncio.create_task(self._groq(key, bytes(buf), metadata, doubt)) if key else None
        if groq_task is not None:
            groq_task.add_done_callback(_retrieve)

        def s2p_text(res) -> str | None:
            if res is not None and res.result == stt.SpeechResultState.SUCCESS and (res.text or "").strip():
                return res.text
            return None

        def s2p_now():
            """Результат Speech-to-Phrase, якщо він уже є: (результат, текст)."""
            if s2p_task is None or not s2p_task.done() or s2p_task.cancelled() or s2p_task.exception() is not None:
                return None, None
            return s2p_task.result(), s2p_text(s2p_task.result())

        async def s2p_wait(limit: float | None):
            if s2p_task is not None and not s2p_task.done():
                with contextlib.suppress(asyncio.TimeoutError, Exception):
                    await asyncio.wait_for(asyncio.shield(s2p_task), timeout=limit)
            return s2p_now()

        def sec() -> float:
            return round(time.monotonic() - t_end, 2)

        try:
            if groq_task is None:
                # без ключа Groq — лише Speech-to-Phrase, скільки треба
                res, txt = await s2p_wait(None)
                if txt:
                    await note(self.hass, kind="почуто", src="S2P", text=txt, sec=sec())
                    return res
                await note(self.hass, kind="почуто", src="—", text="", sec=sec())
                return stt.SpeechResult(None, stt.SpeechResultState.ERROR)
            # 12.11 (Т110): Groq — арбітр. Speech-to-Phrase будь-який звук зводить до найближчої з вивчених команд і сказати
            # «це не команда» не вміє: 12.11 20:50 з мови телевізора він зробив «часы выключи» (через 14 с), і екран годинника
            # вимкнувся — хоча Groq той самий запис відкинув як шум. Раніше текст Speech-to-Phrase ішов далі без звірки: і
            # коли встигав раніше за Groq, і коли Groq казав «мови немає». Тепер: Groq почув текст — іде текст Groq (на
            # записах 09–12.11 він правильний 14 з 14, зокрема «выключи/включи»); Groq каже «мови немає» — тиша; Groq не
            # відповів (немає інтернету, помилка) або мовчить довше ARBITER_WAIT при готовому Speech-to-Phrase — тоді
            # Speech-to-Phrase (робота без інтернету — як і була).
            answered = False
            g: str | None = None
            while True:
                _res, txt = s2p_now()
                waiting = {groq_task}
                if s2p_task is not None and not s2p_task.done():
                    waiting.add(s2p_task)
                done, _pending = await asyncio.wait(
                    waiting, timeout=max(0.0, ARBITER_WAIT - (time.monotonic() - t_end)) if txt else None, return_when=asyncio.FIRST_COMPLETED)
                if groq_task.done():
                    answered = True
                    g = None if groq_task.cancelled() or groq_task.exception() is not None else groq_task.result()
                    break
                if not done:   # Speech-to-Phrase має текст, а Groq не встиг
                    break
            if answered and g:
                _res, txt = s2p_now()
                LOGGER.info("Groq: %.2f с після кінця звуку: %s%s", sec(), g, (" (Speech-to-Phrase: «%s»)" % txt) if txt else "")
                await note(self.hass, kind="почуто", src="Groq", text=g, s2p=txt or "", sec=sec())
                return stt.SpeechResult(g, stt.SpeechResultState.SUCCESS)
            if answered and g == "":
                # Groq: «мови немає». Виняток — дві моделі Groq розійшлись (сумнівне): тоді Speech-to-Phrase — третій голос
                if doubt:
                    res, txt = await s2p_wait(DOUBT_S2P_WAIT)
                    if txt and any(_agree(txt, d) for d in doubt):
                        LOGGER.info("сумнівне («%s» / «%s»), Speech-to-Phrase підтвердив: «%s»", doubt[0][:60], doubt[1][:60], txt)
                        await note(self.hass, kind="почуто", src="S2P (підтвердив сумнівне)", text=txt, sec=sec())
                        return res
                _res, txt = s2p_now()
                if txt:
                    LOGGER.info("Speech-to-Phrase почув «%s», але Groq мови не почув — без відповіді", txt)
                await note(self.hass, kind="почуто", src="— (Groq: мови немає%s)" % (", S2P відкинуто" if txt else ""), text="", s2p=txt or "",
                           sec=sec())
                return stt.SpeechResult(SILENCE, stt.SpeechResultState.SUCCESS)
            # Groq не відповів або не встиг — запасний шлях: Speech-to-Phrase, скільки треба
            if not groq_task.done():
                groq_task.cancel()
            res, txt = await s2p_wait(None)
            if txt:
                LOGGER.info("Groq %s — беру Speech-to-Phrase (%.2f с після кінця звуку): %s",
                            "не відповів" if answered else "не встиг за %.1f с" % ARBITER_WAIT, sec(), txt)
                await note(self.hass, kind="почуто", src="S2P (Groq не відповів)" if answered else "S2P (Groq не встиг)", text=txt, sec=sec())
                return res
            await note(self.hass, kind="почуто", src="—", text="", sec=sec())
            return stt.SpeechResult(None, stt.SpeechResultState.ERROR)
        finally:
            if groq_task is not None and not groq_task.done():
                groq_task.cancel()
            _release(s2p_task)
