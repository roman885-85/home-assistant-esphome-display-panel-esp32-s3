"""Синтез голосу Edge з межами часу, підстраховкою й продовженням після обриву (13.11, Т115) — без Home Assistant
усередині, щоб перевірятись на комп'ютері.

Чому. Власник: «дисплейный модуль сообщал о недоступности голосового помощника… хотя все было исправно». 13.11 00:54–00:59
запит озвучки однієї фрази завис, і ця сама фраза не озвучувалась іще ~5 хв (три спроби — таймаут), хоча інші фрази — за
1–2 с. Інтеграція edge_tts (0.7.8) кличе `edge_tts.Communicate(...).stream_sync()` у фоновому потоці без загальної межі часу
(бібліотека: з'єднання 10 с, КОЖНЕ читання 60 с, загальної межі немає; потік не скасувати), а HA однакові запити зводить до
одного завдання синтезу — повтори чекають те саме завислe.

Заміри сервісу 13.11 (voice_rec/tts_cmp/first_chunk.py, same_audio.py, meta.py):
  • перша порція звуку — за 0,7–1,5 с за БУДЬ-ЯКОЇ довжини тексту; весь звук — ≈ 1 с + 0,0125 с на знак (330 знаків — 5 с):
    сервіс віддає звук у 5–6 разів швидше, ніж він звучить. Тому звук треба віддавати порціями одразу, а не чекати фразу цілою;
  • MP3 24 кГц моно 48 кбіт/с, кадри рівно по 144 Б (24 мс), 6000 Б на секунду;
  • два запити того самого тексту дають звук ТІЄЇ САМОЇ довжини (байт у байт за кількістю), відрізняються лише дрібні
    деталі хвилі — тож після обриву можна відкрити нове з'єднання й продовжити з того самого байта;
  • службове повідомлення «межа речення» містить кінець речення в часі; кінець останнього = довжина всього звуку
    (±0,06 с) — так видно звук, обрізаний без помилки (бібліотека тихо завершує потік, якщо сервіс закрив з'єднання);
  • перший звук сервіс віддає лише коли синтезував ПЕРШЕ РЕЧЕННЯ цілим (first_vs_len.py, по 10 запитів): коротке речення
    (~42 знаки) — медіана 1,23 с (жодного довше 1,8 с); одне довге (~100 знаків) — 2,16 с (половина довше 1,8 с); довгий
    текст із коротким першим реченням — 1,25 с. Тому довге перше речення ріжеться на першій комі (cut_first), а зайва
    тиша наприкінці шматка (сервіс додає ~0,9 с після останнього слова) зрізається до паузи, як після коми (tail);
  • межі слів (boundary="WordBoundary") дають кінець останнього слова — за ним видно, скільки наприкінці тиші.

Тут: той самий сервіс і ті самі голоси (бібліотека edge-tts), але
  • асинхронно в циклі подій — завислe з'єднання справді можна закрити;
  • звук іде далі порціями, щойно надійшов (stream());
  • ПІДСТРАХОВКА до першого звуку: немає його за HEDGE[0] секунд — відкривається друге з'єднання, а перше лишається; ще за
    HEDGE[1] — третє. Чий звук прийшов першим, того й беремо, решту закриваємо. Завислe з'єднання обходиться за ~3,5 с, а
    просто ПОВІЛЬНИЙ сервіс (перший звук за 7 с) усе одно дасть відповідь — панель чекає початку звуку до 20 с
    (audio_reader.cpp CONNECTION_TIMEOUT_MS), і кидати живе з'єднання було б гірше, ніж у штатній;
  • ОБРИВ посеред фрази (тиша довше GAP, помилка, або звук коротший за обіцяний межами речень) — нове з'єднання, з його
    звуку пропускається вже віддане, далі — продовження (до RESUMES разів); слухач чує щонайбільше коротку заминку;
  • помилка з'єднання чи порожня відповідь («NoAudioReceived») до першого звуку — наступна спроба одразу;
  • першого звуку немає за FIRST_TOTAL — SynthError (HA віддасть панелі помилку, а не тримає запит хвилинами).
Помилки КОДУ чи параметрів (TypeError, ValueError…) не повторюються й летять назовні як є — сутність (tts.py) тоді
озвучує цю фразу штатною edge_tts: новий шар не має бути гіршим за старий за жодної моєї помилки.
Що відбувалось (скільки з'єднань, час до першого звуку, продовження, причини) — в Info: це йде в журнал і в атрибути
сутності, щоб «застрягання» було видно, а не вгадувалось.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any, Callable

VERSION = "2026-11-13.5"     # показує служба online_assistant.tts_reload — щоб бачити, який код зараз працює
                             # .5: помилка читання посеред фрази (і зіпсовані дані) — продовження, а не обрив фрази
ATTEMPTS = 3                 # щонайбільше з'єднань у гонці до першого звуку
HEDGE = (2.5, 4.0)           # секунд без першого звуку до 2-го і до 3-го з'єднання (звичайно перший звук за 0,7–1,5 с)
FIRST_TOTAL = 14.0           # секунд на перший звук разом з усіма спробами (панель чекає 20 с)
GAP = 4.0                    # секунд тиші посеред фрази — з'єднання вважається обірваним (звичайно порції йдуть щомиті)
RESUMES = 2                  # скільки разів продовжувати фразу після обриву
RESUME_ATTEMPTS = 2          # з'єднань у гонці при продовженні
RESUME_TOTAL = 8.0           # секунд на перший звук при продовженні
RETRY_PAUSE = 0.2            # пауза перед новою спробою після помилки (не молотити сервіс)
CONNECT = 10                 # межі самої бібліотеки: на з'єднання…
RECEIVE = 30                 # …і на читання із сокета (свої межі суворіші; ці — про всяк випадок)
BYTES_PER_SEC = 6000.0       # 48 кбіт/с
FRAME = 144                  # байтів у кадрі MP3 (24 мс) — різати можна лише по межі кадру
MAX_TRIM = 1.3               # зрізання хвоста: якщо «тиші» наприкінці виходить більше, ніж стільки секунд, межам слів не вірити
SHORT_BY = 0.5               # звук коротший за обіцяний межами речень на стільки секунд — обрізаний
# помилки коду чи параметрів: повтор не допоможе — назовні як є (json.JSONDecodeError теж ValueError — рідкість, піде штатній)
FATAL = (TypeError, AttributeError, NameError, ImportError, ValueError, AssertionError)


class SynthError(Exception):
    """Синтез не вдався за всі спроби."""

    def __init__(self, message: str, reasons: list[str]) -> None:
        super().__init__(message)
        self.reasons = reasons


@dataclass
class Info:
    """Що відбувалось під час озвучення однієї частини тексту."""

    attempts: int = 0            # скільки з'єднань відкривалось
    resumes: int = 0             # скільки разів звук продовжено після обриву
    first_ms: int = 0            # від початку до першого звуку, мс
    ms: int = 0                  # усього, мс
    size: int = 0                # байтів звуку віддано
    reasons: list[str] = field(default_factory=list)   # що сталося з невдалими з'єднаннями


@dataclass
class Result:
    """Уся фраза одразу (synth()) — для перевірок і порівнянь."""

    audio: bytes
    attempts: int = 1
    resumes: int = 0
    ms: int = 0
    first_ms: int = 0
    reasons: list[str] = field(default_factory=list)


def _factory() -> Callable[..., Any]:
    import edge_tts   # не на рівні модуля: перевірка без бібліотеки теж працює; у HA її завчасно завантажує tts.py

    return edge_tts.Communicate


def _communicate(make: Callable[..., Any], text: str, voice: str, rate: str, pitch: str, volume: str, words: bool = False) -> Any:
    try:
        if words:        # межі слів замість меж речень — щоб знати, де кінчається останнє слово
            return make(text, voice, rate=rate, volume=volume, pitch=pitch, connect_timeout=CONNECT, receive_timeout=RECEIVE,
                        boundary="WordBoundary")
        return make(text, voice, rate=rate, volume=volume, pitch=pitch, connect_timeout=CONNECT, receive_timeout=RECEIVE)
    except TypeError:
        return make(text, voice, rate=rate, volume=volume, pitch=pitch)   # давня бібліотека без меж часу: свої межі лишаються


def _why(err: BaseException) -> str:
    if isinstance(err, asyncio.TimeoutError):
        return str(err) or "немає відповіді"
    return "%s: %s" % (err.__class__.__name__, str(err)[:80])


class _Try:
    """Одна спроба — окреме з'єднання із сервісом."""

    def __init__(self, n: int, com: Any) -> None:
        self.n = n
        self.agen = com.stream().__aiter__()
        self.head = b""              # перша порція звуку (її читає гонка)
        self.t0 = time.monotonic()
        self.first_s = 0.0
        self.promised = 0.0          # кінець останнього речення/слова за службовими повідомленнями, с
        self.words = 0               # скільки меж слів надійшло (для зрізання тиші наприкінці)

    def _audio(self, chunk: Any) -> bytes:
        """Порція звуку з повідомлення бібліотеки (b"" — службове: запам'ятати обіцяну довжину)."""
        if chunk.get("type") == "audio":
            return chunk.get("data") or b""
        try:
            self.promised = max(self.promised, (float(chunk["offset"]) + float(chunk["duration"])) / 1e7)
            self.words += 1 if chunk.get("type") == "WordBoundary" else 0
        except (KeyError, TypeError, ValueError):
            pass
        return b""

    async def first(self) -> None:
        """Дочекатись першого звуку (службові повідомлення пропускаємо). Межу часу тримає гонка."""
        while not self.head:
            try:
                chunk = await self.agen.__anext__()
            except StopAsyncIteration:
                raise RuntimeError("сервіс не надіслав звуку") from None
            self.head = self._audio(chunk)
        self.first_s = time.monotonic() - self.t0

    async def next(self, gap: float) -> bytes | None:
        """Наступна порція звуку; None — потік закінчився. Тиша довше gap — TimeoutError."""
        while True:
            try:
                chunk = await asyncio.wait_for(self.agen.__anext__(), timeout=gap)
            except StopAsyncIteration:
                return None
            except asyncio.TimeoutError:
                raise asyncio.TimeoutError("тиша %.0f с посеред фрази" % gap) from None
            data = self._audio(chunk)
            if data:
                return data

    async def close(self) -> None:
        """Закрити з'єднання спроби, хоч би чим вона скінчилась (і не чекати на це довше секунди)."""
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self.agen.aclose(), timeout=1.0)


async def _drop(task: asyncio.Task, tr: _Try) -> None:
    """Зупинити очікування першого звуку й закрити з'єднання."""
    if not task.done():
        task.cancel()
        await asyncio.wait([task], timeout=1.0)
    if task.done() and not task.cancelled():
        task.exception()          # забрати виняток, щоб не було «Task exception was never retrieved»
    await tr.close()


class _Run:
    """Озвучення однієї частини: гонки до першого звуку (на початку й після обриву) з підстраховкою."""

    def __init__(self, make: Callable[..., Any], text: str, voice: str, rate: str, pitch: str, volume: str,
                 hedge: tuple[float, ...], info: Info, words: bool = False) -> None:
        self.args = (make, text, voice, rate, pitch, volume, words)
        self.hedge = hedge
        self.info = info
        self.pending: dict[asyncio.Task, _Try] = {}     # очікування першого звуку → спроба

    async def first(self, attempts: int, total: float) -> _Try | None:
        """Гонка: відкриває до attempts з'єднань за розкладом підстраховки, повертає те, що першим дало звук.
        None — не вдалося за total секунд / усі спроби (причини — в info.reasons). Помилки коду летять назовні."""
        info, pending = self.info, self.pending
        deadline = time.monotonic() + total
        started = 0
        next_at = 0.0                              # коли можна відкривати наступне з'єднання
        while True:
            now = time.monotonic()
            if now >= deadline:
                info.reasons += ["з'єднання %d: без звуку %.1f с" % (tr.n, now - tr.t0) for tr in pending.values()]
                info.reasons.append("час вийшов (%.1f с)" % total)
                await self.close()
                return None
            if started < attempts and (not pending or now >= next_at):
                started += 1
                info.attempts += 1
                tr = _Try(info.attempts, _communicate(*self.args))
                pending[asyncio.ensure_future(tr.first())] = tr
                next_at = now + self.hedge[min(started, len(self.hedge)) - 1]
            if not pending:
                return None                        # спроби вичерпано, жодна не триває
            wait = deadline - now
            if started < attempts:
                wait = min(wait, max(0.0, next_at - now))
            done, _ = await asyncio.wait(list(pending), timeout=wait, return_when=asyncio.FIRST_COMPLETED)
            winner: _Try | None = None
            for task in sorted(done, key=lambda t: pending[t].n):
                tr = pending.pop(task)
                err = task.exception()
                if err is None and winner is None:
                    winner = tr
                    continue
                if err is not None:
                    if isinstance(err, FATAL):
                        await tr.close()
                        raise err
                    info.reasons.append("з'єднання %d: %s" % (tr.n, _why(err)))
                await tr.close()
            if winner is None:
                if done and not pending and started < attempts:
                    await asyncio.sleep(RETRY_PAUSE)      # спроба впала одразу — наступна за мить, не чекаючи підстраховки
                    next_at = time.monotonic()
                continue
            info.reasons += ["з'єднання %d: без звуку %.1f с — закрито" % (tr.n, time.monotonic() - tr.t0) for tr in pending.values()]
            await self.close()                     # перший звук є: решту з'єднань закрити
            return winner

    async def close(self) -> None:
        for task, tr in list(self.pending.items()):
            await _drop(task, tr)
        self.pending.clear()


def hedge_for(text: str) -> tuple[float, ...]:
    """Коли відкривати підстраховку для цього тексту. Сервіс мовчить, доки не синтезує перше речення ціле: 42 знаки — до
    1,55 с, 100 знаків — медіана 2,2 с, до 3,1 с (first_vs_len.py). Тож для довгого першого речення перша підстраховка
    пізніша (інакше друге з'єднання відкривалось би майже щоразу — без шкоди, але й без користі)."""
    points = _cut_points(text or "", strict=False)
    first = points[0] if points else len(text or "")
    extra = min(2.0, 0.015 * max(0, first - 45))
    return (HEDGE[0] + extra,) + HEDGE[1:]


async def stream(text: str, voice: str, *, rate: str = "+0%", pitch: str = "+0Hz", volume: str = "+0%", info: Info | None = None,
                 attempts: int = ATTEMPTS, hedge: tuple[float, ...] | None = None, gap: float = GAP, first_total: float = FIRST_TOTAL,
                 resumes: int = RESUMES, resume_total: float = RESUME_TOTAL, tail: float | None = None,
                 make: Callable[..., Any] | None = None) -> AsyncGenerator[bytes]:
    """Озвучити text голосом voice: звук порціями, щойно надходить. SynthError — не вдалося (до першого звуку або обрив,
    який не вдалося продовжити); інші винятки — помилка коду чи параметрів. info заповнюється по ходу.
    tail — скільки секунд тиші лишити після останнього слова (для шматка, за яким одразу йде наступний: сервіс додає
    ~0,9 с, а після коми треба ~0,25 с); None — звук як є. Зрізається лише тиша: якщо межі слів не надійшли або за ними
    виходить понад MAX_TRIM секунд «тиші», зрізання не робиться."""
    info = info if info is not None else Info()
    run = _Run(make or _factory(), text, voice, rate, pitch, volume, hedge or hedge_for(text), info, words=tail is not None)
    t0 = time.monotonic()
    sent = 0                     # байтів віддано слухачеві
    tr: _Try | None = None
    try:
        tr = await run.first(attempts, first_total)
        while True:
            if tr is None:
                raise SynthError("голос не озвучив фразу за %.1f с%s: %s" % (
                    time.monotonic() - t0, " (обрив після %.1f с звуку)" % (sent / BYTES_PER_SEC) if sent else "",
                    "; ".join(info.reasons) or "невідомо"), info.reasons)
            got = 0              # байтів отримано цим з'єднанням (місце в звуці фрази: з'єднання різні, довжина та сама)
            held = bytearray()   # отримане, але ще не віддане: хвіст, який, можливо, доведеться зрізати
            trim = tail is not None
            hold = int(MAX_TRIM * BYTES_PER_SEC) // FRAME * FRAME
            why = None
            chunk: bytes | None = tr.head
            while True:
                if chunk:
                    held += chunk
                    got += len(chunk)
                # Скільки з отриманого можна віддати вже зараз. Без зрізання — усе. Зі зрізанням: межі слів надходять
                # пачками й можуть відставати від звуку, тож рішення «де різати» — лише в кінці потоку; доти не
                # віддаємо останні MAX_TRIM секунд (більше не зріжеться ніколи) — крім звуку до кінця вже відомих слів.
                start = got - len(held)          # місце першого байта held у звуці фрази
                if not trim:
                    upto = got
                elif chunk is not None:
                    known = int(tr.promised * BYTES_PER_SEC) // FRAME * FRAME if tr.words else 0
                    upto = max(start, got - hold, min(got, known))
                else:                            # кінець потоку: тепер відомо, де кінчається останнє слово
                    limit = -(-int((tr.promised + tail) * BYTES_PER_SEC) // FRAME) * FRAME if tr.words else got
                    if limit < got - hold:
                        limit = got              # «тиші» понад MAX_TRIM — межі слів не сходяться зі звуком: не різати
                        info.reasons.append("з'єднання %d: хвіст не зрізано (межі слів не сходяться зі звуком)" % tr.n)
                    upto = max(start, min(got, limit))
                n = max(0, upto - start)
                if n:
                    out = bytes(held[:n])
                    del held[:n]
                    fresh = out[max(0, sent - start):] if start < sent else out       # після обриву: вже віддане пропустити
                    if fresh:
                        if not sent:
                            info.first_ms = round((time.monotonic() - t0) * 1000)
                        sent += len(fresh)
                        info.size = sent
                        yield fresh
                if chunk is None:
                    break                        # кінець потоку: що лишилось у held — зрізана тиша
                try:
                    chunk = await tr.next(gap)
                except Exception as err:  # noqa: BLE001 — тиша, обрив чи зіпсовані дані від сервісу посеред фрази
                    # Після першого звуку будь-яка помилка читання — це обрив, а не «помилка коду»: продовжуємо новим
                    # з'єднанням (до того FATAL обривав фразу назовсім, хоч це могла бути одна зіпсована порція).
                    why = _why(err)
                    break
            if why is None and tr.promised and got / BYTES_PER_SEC < tr.promised - SHORT_BY:
                why = "звук обрізано: %.1f с з обіцяних %.1f с" % (got / BYTES_PER_SEC, tr.promised)
            await tr.close()
            if why is None:
                return
            info.reasons.append("з'єднання %d: %s" % (tr.n, why))
            tr = None
            if info.resumes >= resumes:
                continue                     # → SynthError вище
            info.resumes += 1
            await asyncio.sleep(RETRY_PAUSE)
            tr = await run.first(RESUME_ATTEMPTS, resume_total)
    finally:
        info.ms = round((time.monotonic() - t0) * 1000)
        await run.close()
        if tr is not None:
            await tr.close()


async def synth(text: str, voice: str, **kw: Any) -> Result:
    """Уся фраза одразу (для перевірок і порівнянь): збирає stream()."""
    info = Info()
    audio = bytearray()
    async for chunk in stream(text, voice, info=info, **kw):
        audio += chunk
    return Result(audio=bytes(audio), attempts=info.attempts, resumes=info.resumes, ms=info.ms, first_ms=info.first_ms, reasons=info.reasons)


# ───────────── поділ тексту на частини ─────────────
# Інтеграція edge_tts різала текст на КОЖНІЙ комі й крапці (після 20 знаків) і озвучувала шматки окремими запитами: кожен
# запит сервіс закінчує ~0,9 с тиші, тож у 30-секундній відповіді виходило 10 пауз по 1,1 с (10 с тиші) і «скидання»
# інтонації на кожній комі (замір 13.11, voice_rec/tts_cmp). Звук тепер іде потоком, тож різати заради швидкого початку
# не треба:
#   • ГОТОВИЙ текст (так його подає HA: відповідь команди, сповіщення, відповідь онлайн-помічника) до ONE_MAX знаків —
#     ОДНИМ запитом, без жодного стику; довший — частинами від BIG_MIN знаків на межах речень;
#   • виняток — ПОЧАТОК готового тексту, довшого за SINGLE_MAX знаків (cut_first): перший запит має бути коротким, бо
#     сервіс мовчить, доки не синтезує перше речення ціле (≈2,2 с на 100 знаків проти 1,2 с на 40), а довгий запит і з
#     коротким першим реченням у чверті випадків починається за 1,8–2,9 с (заміри в HA: 3 з 11; короткий — жодного з 15).
#     Тому початок іде окремим коротким запитом, решта — одним: перше речення ціле (стик на межі речень, пауза як між
#     реченнями — SENT_TAIL), а якщо воно довге — до першої коми (пауза як після коми — COMMA_TAIL). У штатній так
#     різалось на КОЖНІЙ комі й із секундною паузою;
#   • текст, що НАДХОДИТЬ ПОТОКОМ (модель пише відповідь; зараз так не буває, але HA це вміє) — Splitter: поки текст
#     короткий (до WHOLE знаків), чекаємо; далі перша частина — від FIRST_MIN знаків до кінця речення, наступні — від
#     NEXT_MIN. Стик частин = пауза ~1 с (як між реченнями, трохи довша).
ONE_MAX = 1500     # готовий текст до стількох знаків — одним запитом (бібліотека сама ріже після 4096 байтів ≈ 2000 знаків)
BIG_MIN = 600      # довший готовий текст — частинами щонайменше по стільки знаків
WHOLE = 220        # потік: до стількох знаків — не різати, чекати ще
FIRST_MIN = 60     # потік: найменша перша частина
NEXT_MIN = 200     # потік: найменша наступна частина
PIECE_MAX = 500    # потік: речення, довше за це, ділимо на комі/пробілі
SINGLE_MAX = 80    # готовий текст до стількох знаків — одним запитом (перший звук і так за ~1,2 с)
FAST_MAX = 55      # перше речення до стількох знаків іде початком ціле; довше — ріжеться на комі
CUT_FROM = 18      # найменший перший шматок (до коми включно)…
CUT_GOOD = 25      # …а краще не менший за це: поки він звучить, має встигнути початись решта
CUT_TO = 75        # кома має бути не далі цього знака
SENT_TAIL = 0.78   # те саме для шматка, що кінчається реченням: разом з 0,22 с тиші на початку наступного запиту — 1,0 с,
                   # як пауза між реченнями в одному запиті (0,96–1,04 с); без зрізання було б 1,12–1,17 с
COMMA_TAIL = 0.10  # секунд після кінця останнього слова шматка, що кінчається комою (None — тишу не зрізати). Замір 13.11
                   # (real_split.py): звук слова стихає в межах ±0,04 с від «кінця слова» сервісу, а кожен запит починається
                   # з 0,22 с тиші — разом пауза ~0,32 с, як природна після коми (0,22–0,31 с); з 0,25 було 0,47 с

_END = ".!?…"


def _cut_points(text: str, strict: bool = True) -> list[int]:
    """Місця, де можна різати (індекс після пробілу за кінцем речення). «В. Зеленський», «т. д.», «24. Потім» — не кінець.
    strict=False — мала літера після крапки не заважає (для cut_first: «…листопада. зе-ес-у звільнили…» — це кінець
    речення, просто абревіатуру вже записано для вимови малими)."""
    out = []
    n = len(text)
    for i, ch in enumerate(text):
        if ch == "\n":
            out.append(i + 1)
            continue
        if ch not in _END or i + 1 >= n or not text[i + 1].isspace():
            continue
        j = i + 1
        while j < n and text[j].isspace():
            j += 1
        if j >= n:
            continue
        if ch == ".":
            k = i - 1
            while k >= 0 and (text[k].isalpha() or text[k] in "'ʼ’-"):
                k -= 1
            word = text[k + 1:i]
            if not word or word.isdigit():              # «24. Потім» — нумерація чи дата, не кінець речення
                continue
            if len(word) == 1 and not (word.islower() and text[j].isupper()):
                continue                                # ініціал «В. Зеленський», «т. д.»; а «Світло є. Батарея…» — кінець речення
            if strict and (text[j].islower() or text[j].isdigit()):   # після крапки мала літера/цифра — скорочення, не кінець речення
                continue
        out.append(j)
    return out


def _hard_split(piece: str, limit: int = PIECE_MAX) -> list[str]:
    """Надто довге речення — по комі чи пробілу біля limit."""
    out = []
    while len(piece) > limit:
        cut = max(piece.rfind(", ", 0, limit), piece.rfind("; ", 0, limit))
        cut = cut + 2 if cut > limit // 2 else (piece.rfind(" ", 0, limit) + 1 or limit)
        out.append(piece[:cut].strip())
        piece = piece[cut:]
    if piece.strip():
        out.append(piece.strip())
    return out


class Splitter:
    """Текст надходить шматками (модель пише відповідь): feed() віддає готові частини, flush() — залишок."""

    def __init__(self, first_min: int = FIRST_MIN, next_min: int = NEXT_MIN, whole: int = WHOLE, piece_max: int = PIECE_MAX) -> None:
        self.first_min, self.next_min, self.whole, self.piece_max = first_min, next_min, whole, piece_max
        self.buf = ""
        self.count = 0

    def feed(self, chunk: str) -> list[str]:
        self.buf += chunk or ""
        out: list[str] = []
        if self.count == 0 and len(self.buf) <= self.whole:
            return out      # поки текст короткий — не різати: коротка відповідь озвучується цілою
        while True:
            need = self.first_min if self.count == 0 else self.next_min
            cut = next((c for c in _cut_points(self.buf) if c >= need), None)
            if cut is None:
                if len(self.buf) > self.piece_max * 2:     # речення без кінця — не тримати вічно
                    parts = _hard_split(self.buf, self.piece_max)
                    self.buf = parts.pop() if parts else ""
                    out += parts
                    self.count += len(parts)
                break
            piece, self.buf = self.buf[:cut].strip(), self.buf[cut:]
            for p in _hard_split(piece, self.piece_max):
                out.append(p)
                self.count += 1
        return out

    def flush(self) -> list[str]:
        rest, self.buf = self.buf.strip(), ""
        if not rest:
            return []
        parts = _hard_split(rest, self.piece_max)
        self.count += len(parts)
        return parts


def split(text: str) -> list[str]:
    """Готовий текст: на які частини його озвучувати (звичайно — одна)."""
    text = (text or "").strip()
    if len(text) <= ONE_MAX:
        return [text] if text else []
    sp = Splitter(first_min=BIG_MIN, next_min=BIG_MIN, whole=0, piece_max=ONE_MAX)
    out = sp.feed(text) + sp.flush()
    if len(out) > 1 and len(out[-1]) < NEXT_MIN and len(out[-2]) + len(out[-1]) < ONE_MAX:
        out[-2:] = [out[-2] + " " + out[-1]]             # куций хвіст — не окремим запитом
    return out


def cut_first(text: str) -> tuple[str, str, float | None] | None:
    """Готовий текст → (короткий початок, решта, скільки тиші лишити наприкінці початку); None — не різати (одним запитом).
    Початок — перше речення ціле (якщо воно коротке; дуже коротке — разом із наступним), а з довгого — до першої коми.
    Ріжемо лише після кінця речення або після «,», «;», «:» з пробілом за ними (число «24,5» не чіпаємо), не всередині
    лапок чи дужок."""
    text = (text or "").strip()
    if len(text) <= SINGLE_MAX:
        return None
    points = _cut_points(text, strict=False)
    end1 = points[0] if points else len(text)
    first = text[:end1].rstrip()
    if len(first) <= FAST_MAX:
        # перше речення коротке: воно (а якщо зовсім куце — з наступними, доки влазить) і є початок
        cut = next((c for c in points if len(text[:c].rstrip()) >= CUT_FROM), None)
        if cut is None or len(text[:cut].rstrip()) > CUT_TO:
            return None
        head, rest, tail = text[:cut].strip(), text[cut:].strip(), SENT_TAIL
    else:
        depth = 0
        quote = False
        found: list[int] = []
        for i, ch in enumerate(first[:CUT_TO]):
            if ch in "«(“„[":
                depth += 1
            elif ch in "»)”]":
                depth = max(0, depth - 1)
            elif ch == '"':
                quote = not quote
            elif ch in ",;:" and depth == 0 and not quote and i + 1 < len(first) and first[i + 1] == " " and i + 1 >= CUT_FROM:
                found.append(i + 1)
        if found:
            cut = next((c for c in found if CUT_GOOD <= c <= 45), found[0])     # краще 25–45 знаків; немає такої коми — найперша
            head, rest, tail = text[:cut].strip(), text[cut:].strip(), COMMA_TAIL
        elif len(first) <= CUT_TO and end1 < len(text):
            head, rest, tail = first, text[end1:].strip(), SENT_TAIL            # ком немає, але речення ще не надто довге
        else:
            return None
    if len(rest) < 15:
        return None
    return head, rest, tail


def plan(text: str) -> list[tuple[str, float | None]]:
    """Готовий текст → [(частина, скільки тиші лишити наприкінці або None — як є)]."""
    text = (text or "").strip()
    if not text:
        return []
    cut = cut_first(text)
    if cut is None:
        return [(p, None) for p in split(text)]
    return [(cut[0], cut[2])] + [(p, None) for p in split(cut[1])]

