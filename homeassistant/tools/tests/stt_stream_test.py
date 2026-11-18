#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка потоку звуку в custom_components/online_assistant/stt.py без Home Assistant (12.11, Т109).

Імітує: чергу звуку сателіта HA (_wrap_audio_stream), клієнта Wyoming до Speech-to-Phrase (AudioStart … AudioStop) і Groq.
Головне, що перевіряється: Speech-to-Phrase НІКОЛИ не лишається з початим і не закінченим потоком (AudioStart без AudioStop —
у справжньому доповненні це процес Kaldi, що живе вічно: +112…120 МБ на сеанс, 12.11 20:06 з'їло пам'ять машини HA).

  /usr/bin/python3 tools/tests/stt_stream_test.py        — усі сценарії; код виходу 0, якщо все гаразд
"""
import asyncio, importlib.util, logging, os, struct, sys, types, math

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "custom_components", "online_assistant")


# ───────────── заглушки Home Assistant ─────────────
def _mod(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


class _Enum:
    def __init__(self, v): self.value = v
    def __repr__(self): return "<%s>" % self.value


class SpeechResultState:
    SUCCESS = _Enum("success")
    ERROR = _Enum("error")


class SpeechResult:
    def __init__(self, text, result):
        self.text, self.result = text, result


class SpeechMetadata:
    language = "ru"; sample_rate = 16000; bit_rate = 16; channel = 1


class SpeechToTextEntity:
    hass = None


class _Any:
    def __getattr__(self, k): return _Any()
    def __call__(self, *a, **k): return _Any()


S2P_ENTITY = {"ent": None}
stt_stub = _mod("homeassistant.components.stt", SpeechToTextEntity=SpeechToTextEntity, SpeechResult=SpeechResult,
                SpeechResultState=SpeechResultState, SpeechMetadata=SpeechMetadata, AudioBitRates=_Any(), AudioSampleRates=_Any(),
                AudioChannels=_Any(), AudioCodecs=_Any(), AudioFormats=_Any(),
                async_get_speech_to_text_entity=lambda hass, eid: S2P_ENTITY["ent"] if eid == "stt.speech_to_phrase" else None)
_mod("homeassistant")
_mod("homeassistant.components", stt=stt_stub)
_mod("homeassistant.config_entries", ConfigEntry=object)
_mod("homeassistant.core", HomeAssistant=object)
_mod("homeassistant.helpers", device_registry=_Any())
_mod("homeassistant.helpers.device_registry", DeviceInfo=_Any())
_mod("homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda hass: None)
_mod("homeassistant.helpers.entity_platform", AddConfigEntryEntitiesCallback=object)
_mod("aiohttp", FormData=_Any(), ClientTimeout=_Any(), ClientError=Exception)
pkg = _mod("online_assistant"); pkg.__path__ = [ROOT]
LOG = logging.getLogger("online_assistant")
_mod("online_assistant.const", CONF_API_KEY="api_key", CONF_PROVIDER="provider", DOMAIN="online_assistant", LOGGER=LOG, SILENCE="…")


async def _note(*a, **k): return None
_mod("online_assistant.history", note=_note)
spec = importlib.util.spec_from_file_location("online_assistant.stt", os.path.join(ROOT, "stt.py"))
S = importlib.util.module_from_spec(spec); sys.modules["online_assistant.stt"] = S
spec.loader.exec_module(S)
S.NO_AUDIO_SEC = 0.6; S.MAX_STREAM_SEC = 3.0; S.S2P_START_SEC = 0.3; S.S2P_GRACE = 1.0; S.ARBITER_WAIT = 0.4; S.DOUBT_S2P_WAIT = 0.5


# ───────────── імітація HA і доповнення ─────────────
class States:
    def get(self, eid): return None


class Hass:
    states = States()


class Sat:
    """Черга звуку сателіта HA, як у esphome/assist_satellite.py."""
    def __init__(self): self.q = asyncio.Queue()

    async def stream(self):
        while True:
            chunk = await self.q.get()
            if chunk is None: break
            if not chunk: continue
            yield chunk

    def clear(self):   # handle_pipeline_start: «Clear audio queue»
        while not self.q.empty(): self.q.get_nowait()


class FakeS2P:
    """Клієнт Wyoming до Speech-to-Phrase: AudioStart → шматки → AudioStop → чекає текст. Рахує незакриті потоки."""
    def __init__(self, mode="ok", delay=0.0, answer_after=0.05, text="увімкни світло"):
        self.mode, self.delay, self.answer_after, self.text = mode, delay, answer_after, text
        self.sessions = []   # [{"start": bool, "stop": bool, "bytes": int}]

    @property
    def leaked(self): return sum(1 for s in self.sessions if s["start"] and not s["stop"])

    async def internal_async_process_audio_stream(self, metadata, stream):
        if self.mode == "down":   # доповнення зупинене: з'єднатися не вдалося
            return SpeechResult(None, SpeechResultState.ERROR)
        if self.delay: await asyncio.sleep(self.delay)   # повільне з'єднання
        s = {"start": True, "stop": False, "bytes": 0, "seq": []}; self.sessions.append(s)
        n = 0
        async for chunk in stream:
            s["bytes"] += len(chunk); n += 1
            s["seq"].append(struct.unpack_from("<h", chunk)[0])   # перший відлік шматка — його номер (див. feed)
            if self.mode == "die" and n == 2:   # з'єднання обірвалось посеред звуку (доповнення впало) — процесу вже немає
                s["stop"] = True
                return SpeechResult(None, SpeechResultState.ERROR)
        s["stop"] = True   # AudioStop пішов — Kaldi отримає кінець звуку й завершиться
        await asyncio.sleep(self.answer_after)   # доповнення дорозпізнає
        return SpeechResult(self.text if s["bytes"] else "", SpeechResultState.SUCCESS)


def tone(ms=20, amp=12000):
    n = 16 * ms
    return struct.pack("<%dh" % n, *[int(amp * math.sin(i * 0.3)) for i in range(n)])


QUIET = struct.pack("<320h", *([3] * 320))


class Ent(S.CommandsThenGroqSTT):
    """groq: текст | "" (мови немає) | None (не відповів); groq_after — за скільки секунд; doubt — що дві моделі почули різне."""
    def __init__(self, groq="текст від Groq", groq_after=0.02, key="k", doubt=None):
        self.hass = Hass(); self.groq_calls = 0
        self.g, self.g_after, self.k, self.d = groq, groq_after, key, doubt

    def _key(self): return self.k

    async def _groq(self, key, pcm, metadata, doubt=None):
        self.groq_calls += 1
        await asyncio.sleep(self.g_after)
        if self.d and doubt is not None: doubt.extend(self.d)
        return self.g


def named(coro, name):
    t = asyncio.ensure_future(coro)
    try: t.set_name(name)
    except AttributeError: pass
    return t


async def feed(sat, n=10, gap=0.01, loud=True, base=100):
    """n шматків по 20 мс; перший відлік кожного — його номер (base, base+1, …), щоб перевіряти порядок і повноту."""
    for i in range(n):
        c = bytearray(tone() if loud and i >= 2 else QUIET)
        struct.pack_into("<h", c, 0, base + i)
        sat.q.put_nowait(bytes(c))
        if gap is not None: await asyncio.sleep(gap)


FAILS = []


def check(name, cond, detail=""):
    print("  %s %s%s" % ("✓" if cond else "✗", name, (" — " + detail) if detail else ""))
    if not cond: FAILS.append(name)


async def settle(s2p, limit=3.0):
    t = 0.0
    while (S._DETACHED or s2p.leaked) and t < limit:
        await asyncio.sleep(0.05); t += 0.05


async def sc_normal():
    print("1. Звичайний сеанс: звук → кінець → текст")
    s2p = FakeS2P(); S2P_ENTITY["ent"] = s2p; sat = Sat(); e = Ent()
    t = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
    await feed(sat); sat.q.put_nowait(None)
    r = await asyncio.wait_for(t, 3)
    await settle(s2p)
    check("результат — текст Groq (він арбітр)", r.result is SpeechResultState.SUCCESS and r.text == "текст від Groq", repr(r.text))
    check("Speech-to-Phrase закрито штатно", s2p.leaked == 0 and len(s2p.sessions) == 1)


async def sc_abort():
    print("2. «Стоп» панелі посеред звуку (HA: None у чергу + скасування задачі)")
    s2p = FakeS2P(); S2P_ENTITY["ent"] = s2p; sat = Sat(); e = Ent()
    t = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
    await feed(sat, 5)
    sat.q.put_nowait(None); t.cancel()
    try: await t; ok = False
    except asyncio.CancelledError: ok = True
    await settle(s2p)
    check("сеанс скасовано без затримки", ok)
    check("Speech-to-Phrase отримав кінець звуку (процес не лишився)", s2p.leaked == 0 and len(s2p.sessions) == 1, "незакритих %d" % s2p.leaked)
    check("відкинутих задач не лишилось", not S._DETACHED)


async def sc_abort_restart():
    print("3. «Стоп» і одразу новий сеанс (HA чистить чергу — None зникає): старий не краде звук нового")
    s2p = FakeS2P(); S2P_ENTITY["ent"] = s2p; sat = Sat(); e = Ent()
    t1 = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
    await feed(sat, 5)
    sat.q.put_nowait(None); t1.cancel(); sat.clear()   # новий запит прийшов раніше, ніж старий дочитав None
    t2 = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
    await asyncio.sleep(0)
    await feed(sat, 10, base=200); sat.q.put_nowait(None)
    r = await asyncio.wait_for(t2, 3)
    try: await t1
    except asyncio.CancelledError: pass
    await settle(s2p)
    check("новий сеанс дав результат", r.result is SpeechResultState.SUCCESS and bool(r.text))
    check("новий сеанс отримав увесь свій звук по порядку (10 шматків)", len(s2p.sessions) == 2 and s2p.sessions[1]["seq"] == list(range(200, 210)), str([s["seq"] for s in s2p.sessions]))
    check("старий сеанс не отримав звуку нового", all(x < 200 for x in s2p.sessions[0]["seq"]), str(s2p.sessions[0]["seq"]))
    check("обидва потоки Speech-to-Phrase закрито", s2p.leaked == 0)


async def sc_supersede():
    print("4. Новий сеанс при живому старому (HA старий не скасував): старий відсторонено й закрито, новий чує все")
    s2p = FakeS2P(); S2P_ENTITY["ent"] = s2p; sat = Sat(); e = Ent()
    t1 = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
    await feed(sat, 4)
    sat.clear()
    t2 = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
    await asyncio.sleep(0)
    await feed(sat, 10, base=200); sat.q.put_nowait(None)
    r = await asyncio.wait_for(t2, 3)
    await settle(s2p)
    check("новий сеанс дав результат", r.result is SpeechResultState.SUCCESS and bool(r.text))
    check("новий сеанс отримав увесь свій звук по порядку", s2p.sessions[1]["seq"] == list(range(200, 210)), str([s["seq"] for s in s2p.sessions]))
    check("старий нічого не віддає (чекає скасування)", not t1.done())
    check("обидва потоки Speech-to-Phrase закрито", s2p.leaked == 0)
    t1.cancel()
    try: await t1
    except asyncio.CancelledError: pass


async def sc_restart_burst():
    print("3а. Те саме, але звук нового сеансу вже лежить у черзі, коли старий іще не прокинувся (найгірший порядок подій)")
    for label, cancel in (("«стоп» + новий", True), ("новий при живому старому", False)):
        s2p = FakeS2P(); S2P_ENTITY["ent"] = s2p; sat = Sat(); e = Ent()
        t1 = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
        await feed(sat, 4)
        if cancel: sat.q.put_nowait(None); t1.cancel()
        sat.clear()
        t2 = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
        await feed(sat, 3, gap=None, base=200)   # три шматки одразу, без жодного оберту циклу
        await asyncio.sleep(0.05)
        await feed(sat, 2, base=203); sat.q.put_nowait(None)
        r = await asyncio.wait_for(t2, 3)
        await settle(s2p)
        seqs = [s["seq"] for s in s2p.sessions]
        new = [q for q in seqs if q and q[0] >= 200]
        check("%s: новий сеанс отримав усі 5 шматків по порядку" % label, len(new) == 1 and new[0] == list(range(200, 205)), str(seqs))
        check("%s: потоки Speech-to-Phrase закрито" % label, s2p.leaked == 0)
        if not t1.done(): t1.cancel()
        try: await t1
        except asyncio.CancelledError: pass


async def sc_s2p_down():
    print("5. Speech-to-Phrase недоступний (доповнення зупинене): сеанс не висить, розпізнає Groq")
    s2p = FakeS2P("down"); S2P_ENTITY["ent"] = s2p; sat = Sat(); e = Ent()
    t = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
    await feed(sat); sat.q.put_nowait(None)
    try: r = await asyncio.wait_for(t, 3)
    except asyncio.TimeoutError: r = None
    check("сеанс скінчився (не висить)", r is not None)
    check("текст — від Groq", r is not None and r.text == "текст від Groq", repr(r.text if r else None))


async def sc_s2p_die():
    print("6. Speech-to-Phrase обірвався посеред звуку: звук дочитано, розпізнає Groq")
    s2p = FakeS2P("die"); S2P_ENTITY["ent"] = s2p; sat = Sat(); e = Ent()
    t = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
    await feed(sat); sat.q.put_nowait(None)
    try: r = await asyncio.wait_for(t, 3)
    except asyncio.TimeoutError: r = None
    check("сеанс скінчився (не висить)", r is not None)
    check("текст — від Groq", r is not None and r.text == "текст від Groq", repr(r.text if r else None))
    check("Groq отримав увесь звук (10 шматків)", r is not None and e.groq_calls == 1)


async def sc_s2p_slow():
    print("7. Speech-to-Phrase береться за звук запізно (перевантажений): Groq не чекає, пізній потік закрито порожнім")
    s2p = FakeS2P(delay=0.8); S2P_ENTITY["ent"] = s2p; sat = Sat(); e = Ent()
    t = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
    await feed(sat, 10, gap=0.05); sat.q.put_nowait(None)
    try: r = await asyncio.wait_for(t, 3)
    except asyncio.TimeoutError: r = None
    await settle(s2p)
    check("сеанс скінчився, текст від Groq", r is not None and r.text == "текст від Groq", repr(r.text if r else None))
    check("пізній потік Speech-to-Phrase закрито (без звуку)", s2p.leaked == 0 and all(s["bytes"] == 0 for s in s2p.sessions), str(s2p.sessions))


async def sc_no_audio():
    print("8. Звуку немає зовсім (кинутий сеанс): тиша без відповіді, потік закрито")
    s2p = FakeS2P(); S2P_ENTITY["ent"] = s2p; sat = Sat(); e = Ent()
    t = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
    try: r = await asyncio.wait_for(t, 3)
    except asyncio.TimeoutError: r = None
    await settle(s2p)
    check("сеанс скінчився сам за NO_AUDIO_SEC", r is not None and r.text == "…", repr(r.text if r else None))
    check("потік Speech-to-Phrase закрито", s2p.leaked == 0)


async def sc_abort_many():
    print("9. Шість «стопів» поспіль (як перевірка 12.11 20:05–20:06): жодного незакритого потоку")
    s2p = FakeS2P(); S2P_ENTITY["ent"] = s2p; e = Ent()
    for k in range(6):
        sat = Sat()
        t = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
        await feed(sat, 3 + k)
        sat.q.put_nowait(None); t.cancel()
        try: await t
        except asyncio.CancelledError: pass
    await settle(s2p)
    check("6 сеансів, незакритих 0", len(s2p.sessions) == 6 and s2p.leaked == 0, "сеансів %d, незакритих %d" % (len(s2p.sessions), s2p.leaked))
    check("живих сеансів у обліку не лишилось", not S._LIVE and not S._DETACHED, "%d / %d" % (len(S._LIVE), len(S._DETACHED)))


async def sc_abort_after_end():
    print("10. Скасування вже після кінця звуку (поки чекаємо текст): потік закрито")
    s2p = FakeS2P(); S2P_ENTITY["ent"] = s2p; sat = Sat(); e = Ent()

    async def slow_groq(key, pcm, metadata, doubt=None):
        await asyncio.sleep(1.0); return "пізно"
    e._groq = slow_groq
    t = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
    await feed(sat); sat.q.put_nowait(None)
    await asyncio.sleep(0.03); t.cancel()
    try: await t
    except asyncio.CancelledError: pass
    await settle(s2p)
    check("потік Speech-to-Phrase закрито", s2p.leaked == 0 and len(s2p.sessions) == 1)


async def run_one(s2p, e, n=10):
    S2P_ENTITY["ent"] = s2p; sat = Sat()
    t = named(e.async_process_audio_stream(SpeechMetadata(), sat.stream()), "assist_satellite.x_pipeline")
    await feed(sat, n); sat.q.put_nowait(None)
    try: r = await asyncio.wait_for(t, 4)
    except asyncio.TimeoutError: r = None
    await settle(s2p)
    return r


async def sc_arbiter():
    print("11. Хто вирішує (Т110): Groq — арбітр, Speech-to-Phrase — запасний")
    # як 12.11 20:50: Groq «мови немає», Speech-to-Phrase пізно каже «часы выключи» → тиша, а не команда
    s2p = FakeS2P(answer_after=0.6, text="часы выключи"); r = await run_one(s2p, Ent(groq=""))
    check("шум: Groq «мови немає», Speech-to-Phrase пізно «часы выключи» → тиша, не команда", r is not None and r.text == "…", repr(r.text if r else None))
    check("   і потік Speech-to-Phrase закрито", s2p.leaked == 0)
    s2p = FakeS2P(answer_after=0.01, text="часы выключи"); r = await run_one(s2p, Ent(groq="", groq_after=0.15))
    check("шум: Speech-to-Phrase встиг першим, Groq потім «мови немає» → тиша", r is not None and r.text == "…", repr(r.text if r else None))
    s2p = FakeS2P(answer_after=0.01, text="включи телевизор"); r = await run_one(s2p, Ent(groq="Выключи телевизор.", groq_after=0.15))
    check("«выключи/включи»: Speech-to-Phrase «включи», Groq «Выключи» → іде Groq", r is not None and r.text == "Выключи телевизор.", repr(r.text if r else None))
    s2p = FakeS2P(answer_after=0.01, text="включи свет"); r = await run_one(s2p, Ent(groq="пізній Groq", groq_after=1.5))
    check("Groq мовчить довше ARBITER_WAIT, Speech-to-Phrase готовий → Speech-to-Phrase", r is not None and r.text == "включи свет", repr(r.text if r else None))
    s2p = FakeS2P(answer_after=0.7, text="включи свет"); r = await run_one(s2p, Ent(groq=None))
    check("Groq не відповів (немає інтернету), Speech-to-Phrase пізній → Speech-to-Phrase", r is not None and r.text == "включи свет", repr(r.text if r else None))
    s2p = FakeS2P(answer_after=0.3, text="включи свет"); r = await run_one(s2p, Ent(key=None))
    check("без ключа Groq → Speech-to-Phrase", r is not None and r.text == "включи свет", repr(r.text if r else None))
    s2p = FakeS2P("down"); r = await run_one(s2p, Ent(groq=None))
    check("ні Groq, ні Speech-to-Phrase → помилка розпізнавання (не тиша й не зависання)", r is not None and r.result is SpeechResultState.ERROR)
    s2p = FakeS2P(answer_after=0.2, text="выруби телевизор"); r = await run_one(s2p, Ent(groq="", doubt=["Выруби телевизор.", "ВЫЛЛУБИТЕ ЛЕВИЗОР"]))
    check("сумнівне (моделі Groq розійшлись), Speech-to-Phrase підтвердив → команда", r is not None and r.text == "выруби телевизор", repr(r.text if r else None))
    s2p = FakeS2P(answer_after=0.2, text="часы выключи"); r = await run_one(s2p, Ent(groq="", doubt=["Он говорит, что с домашним помощником.", "Можемо молиться за мою смовну очищение."]))
    check("сумнівне, Speech-to-Phrase каже інше → тиша", r is not None and r.text == "…", repr(r.text if r else None))
    s2p = FakeS2P(answer_after=3.0, text="часы выключи"); r = await run_one(s2p, Ent(groq="", doubt=["а", "б"]))
    check("сумнівне, Speech-to-Phrase не встиг за DOUBT_S2P_WAIT → тиша (без зависання)", r is not None and r.text == "…", repr(r.text if r else None))


async def main():
    unraised = []
    asyncio.get_event_loop().set_exception_handler(lambda loop, ctx: unraised.append(ctx.get("message", "") + " " + repr(ctx.get("exception"))))
    for sc in (sc_normal, sc_abort, sc_abort_restart, sc_restart_burst, sc_supersede, sc_s2p_down, sc_s2p_die, sc_s2p_slow, sc_no_audio, sc_abort_many,
               sc_abort_after_end, sc_arbiter):
        S._LIVE.clear(); S._SPILL.clear()
        await sc()
    await asyncio.sleep(1.3)
    import gc; gc.collect(); await asyncio.sleep(0.05)
    check("у журналі циклу немає «exception was never retrieved» / «Task was destroyed»", not unraised, "; ".join(unraised)[:300])
    print("\nПІДСУМОК: %s" % ("усе гаразд" if not FAILS else "ЗБОЇ: " + "; ".join(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.ERROR)
    sys.exit(asyncio.run(main()))
