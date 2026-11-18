#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Сутність надійного голосу (custom_components/online_assistant/tts.py) без Home Assistant і без інтернету:
потокова віддача, порядок і одночасність частин, текст потоком від моделі, збій, вимикач «Надійний синтез» (передати
штатній), запасний шлях після помилки коду, лічильники й підписи, вибір запису-власника.
  .venv-tts/bin/python tools/tests/tts_entity_test.py"""
import asyncio, importlib.util, logging, os, sys, types

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "custom_components", "online_assistant")


def _mod(name, **attrs):
    m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules[name] = m; return m


class TextToSpeechEntity:
    hass = None
    last_state = None
    def async_write_ha_state(self): self.writes = getattr(self, "writes", 0) + 1
    async def async_added_to_hass(self): pass
    async def async_get_last_state(self): return self.last_state


class TTSAudioRequest:
    def __init__(self, language, options, message_gen): self.language, self.options, self.message_gen = language, options, message_gen


class TTSAudioResponse:
    def __init__(self, extension, data_gen): self.extension, self.data_gen = extension, data_gen


class Voice:
    def __init__(self, voice_id, name): self.voice_id, self.name = voice_id, name


class HomeAssistantError(Exception):
    pass


ORIG = {"ent": None}


class _Comp:
    def get_entity(self, eid): return ORIG["ent"] if eid == "tts.edge_tts_service_edge_tts" else None


_mod("homeassistant"); _mod("homeassistant.components"); _mod("homeassistant.helpers")
_mod("homeassistant.components.tts", TextToSpeechEntity=TextToSpeechEntity, TtsAudioType=tuple, TTSAudioRequest=TTSAudioRequest,
     TTSAudioResponse=TTSAudioResponse, Voice=Voice)
_mod("homeassistant.config_entries", ConfigEntry=object)
_mod("homeassistant.core", HomeAssistant=object)
_mod("homeassistant.exceptions", HomeAssistantError=HomeAssistantError)
_mod("homeassistant.helpers.entity_platform", AddConfigEntryEntitiesCallback=object)
pkg = _mod("online_assistant"); pkg.__path__ = [ROOT]
for name in ("const", "edgesynth", "tts"):
    spec = importlib.util.spec_from_file_location("online_assistant." + name, os.path.join(ROOT, name + ".py"))
    m = importlib.util.module_from_spec(spec); sys.modules["online_assistant." + name] = m; spec.loader.exec_module(m)
T = sys.modules["online_assistant.tts"]; E = sys.modules["online_assistant.edgesynth"]; C = sys.modules["online_assistant.const"]


class State:
    def __init__(self, s, attrs=None): self.state = s; self.attributes = attrs or {}


class States:
    def __init__(self): self.d = {}
    def get(self, e): return self.d.get(e)


class Hass:
    def __init__(self): self.states = States(); self.data = {"tts": _Comp()}


class FakeStream:
    """Замість edgesynth.stream: звук = «<текст» + «>|» двома порціями; рахує одночасні виклики.
    fail — текст, на якому сервіс не відповів (SynthError); bug — текст, на якому падає код ДО звуку; bug_late — ПІСЛЯ першої порції."""
    def __init__(self, fail=None, bug=None, bug_late=None, delay=0.05):
        self.now = 0; self.peak = 0; self.calls = []; self.fail = fail; self.bug = bug; self.bug_late = bug_late; self.delay = delay

    async def __call__(self, text, voice, *, rate="+0%", pitch="+0Hz", volume="+0%", info=None, tail=None):
        self.now += 1; self.peak = max(self.peak, self.now); self.calls.append((text, voice, rate)); self.tails = getattr(self, "tails", []) + [tail]
        try:
            await asyncio.sleep(self.delay * (2 if len(self.calls) == 1 else 1))   # перша частина — найповільніша: порядок має триматись
            if self.fail and self.fail in text:
                raise E.SynthError("голос не озвучив фразу за 1.0 с: з'єднання 1: …", ["з'єднання 1: …"])
            if self.bug and self.bug in text:
                raise TypeError("помилка в коді")
            info.attempts = 2 if "підстраховка" in text else 1
            info.reasons = ["з'єднання 1: без звуку 2.5 с — закрито"] if "підстраховка" in text else []
            info.first_ms = 20
            yield ("<%s" % text).encode()
            await asyncio.sleep(self.delay)
            if self.bug_late and self.bug_late in text:
                raise TypeError("помилка в коді посеред фрази")
            yield b">|"
        finally:
            self.now -= 1


FAIL = []


def check(cond, msg):
    print(("  ✓ " if cond else "  ✗ ") + msg); (None if cond else FAIL.append(msg))


LONG = ("Сьогодні пʼятниця, тринадцяте листопада. зе-ес-у звільнили село, переговори з є-ес тривають, курс ен-бе-у — сорок одна гривня за "
        "долар. Надворі пʼять градусів, дощ, вологість девʼяносто три відсотки, вітер чотири метри за секунду. Завтра вдень до восьми "
        "градусів, уночі шість, опади одна ціла сім десятих міліметра. Тривоги немає. Світло є. Заряд батареї девʼяносто чотири відсотки. "
        "Пральна машина вимкнена, плита вимкнена, інтернет є, телевізор вимкнений, таймер не йде, нагадувань немає.")
HUGE = " ".join("Речення номер %d про погоду, курс валют і новини дня, яке тягнеться досить довго." % i for i in range(1, 61))


def said(pieces):
    return "".join("<%s>|" % p for p in pieces)


def ent(fake):
    e = T.RobustEdgeTTS(); e.hass = Hass(); T.stream = fake; return e


class Orig:
    """Штатна edge_tts: озвучує цілий текст одним шматком; hang — ніколи не відповідає."""
    def __init__(self, hang=False): self.hang = hang; self.got = []

    async def async_stream_tts_audio(self, req):
        text = "".join([c async for c in req.message_gen]); self.got.append((text, req.language, dict(req.options or {})))

        async def gen():
            if self.hang:
                await asyncio.sleep(3600)
            yield b"ORIG:" + text.encode()
        return TTSAudioResponse("mp3", gen())


async def collect(resp):
    return b"".join([c async for c in resp.data_gen])


async def main():
    print("1. Коротка фраза — одним запитом")
    f = FakeStream(); e = ent(f)
    ext, data = await e.async_get_tts_audio("Екран годинника вимкнено.", "uk-UA", {"voice": "uk-UA-PolinaNeural"})
    check(ext == "mp3" and data.decode() == said(["Екран годинника вимкнено."]) and len(f.calls) == 1, "один запит, mp3")
    check(f.calls[0][1] == "uk-UA-PolinaNeural" and e._st["phrases"] == 1 and e._st["parts"] == 1 and e._st["last_chars"] == 25
          and e._st["last_first_ms"] is not None and e._st["last_total_ms"] >= e._st["last_first_ms"],
          "голос з налаштувань конвеєра; лічильники: фраз 1, до першого звуку %s мс, усього %s мс" % (e._st["last_first_ms"], e._st["last_total_ms"]))
    print("2. Готова довга відповідь (%d знаків) — перше речення окремо (швидкий початок), решта ОДНИМ запитом: без пауз на комах" % len(LONG))
    f = FakeStream(); e = ent(f)
    ext, data = await e.async_get_tts_audio(LONG, "uk-UA", {})
    check(len(f.calls) == 2 and f.calls[0][0] == "Сьогодні пʼятниця, тринадцяте листопада." and " ".join(c[0] for c in f.calls) == LONG
          and data.decode() == said([c[0] for c in f.calls]) and f.tails == [E.SENT_TAIL, None], "два запити: «%s» + решта (%d знаків)" % (f.calls[0][0], len(f.calls[1][0])))
    MID = "Квартира зараз споживає сорок сім ват. За сьогодні спожито 1,4 кіловат-години."
    f = FakeStream(); e = ent(f)
    ext, data = await e.async_get_tts_audio(MID, "uk-UA", {})
    check(len(f.calls) == 1 and data.decode() == said([MID]), "відповідь до 80 знаків — одним запитом")
    print("2а. Довге перше речення — початок до першої коми окремим запитом (звук на секунду раніше), решта — одним")
    f = FakeStream(); e = ent(f)
    t1 = "Заряд батареї девʼяносто чотири відсотки, світла немає, до відключення приблизно два дні. Гарного дня."
    ext, data = await e.async_get_tts_audio(t1, "uk-UA", {})
    check([c[0] for c in f.calls] == ["Заряд батареї девʼяносто чотири відсотки,", "світла немає, до відключення приблизно два дні. Гарного дня."]
          and f.tails == [E.COMMA_TAIL, None] and data.decode() == said([c[0] for c in f.calls]) and f.peak == 2,
          "два запити одночасно, звук по порядку; тишу зрізати лише в першого (tail=%s)" % f.tails)
    check(e._st["phrases"] == 1 and e._st["parts"] == 2 and e._st["last_chars"] == len(t1), "лічильники: фраза 1, частин 2")
    print("3. Звук іде порціями: перша порція в HA раніше, ніж сервіс договорив фразу")
    f = FakeStream(delay=0.1); e = ent(f)

    async def one(text):
        yield text
    resp = await e.async_stream_tts_audio(TTSAudioRequest("uk-UA", {}, one(LONG)))
    loop = asyncio.get_event_loop(); t0 = loop.time(); stamps = []
    async for chunk in resp.data_gen:
        stamps.append(loop.time() - t0)
    check(len(stamps) == 4 and stamps[1] - stamps[0] > 0.08 and stamps[0] < stamps[-1] - 0.08, "порції йдуть у міру готовності: %s с" % " ".join("%.2f" % x for x in stamps))
    print("4. Довжелезний готовий текст (%d знаків) — великими частинами, по порядку, не більше двох запитів одночасно" % len(HUGE))
    f = FakeStream(); e = ent(f)
    ext, data = await e.async_get_tts_audio(HUGE, "uk-UA", {})
    pieces = [x[0] for x in E.plan(HUGE)]
    check(len(pieces) >= 3 and data.decode() == said(pieces) and " ".join(pieces) == HUGE, "частин %d, звук у порядку тексту" % len(pieces))
    check(f.peak == 2 and e._st["parts"] == len(pieces) and e._st["phrases"] == 1, "одночасно не більше двох запитів (було %d)" % f.peak)
    print("5. Текст надходить потоком від моделі — частинами по реченнях; звук першої частини раніше, ніж модель дописала")
    f = FakeStream(); e = ent(f)
    got = []; marks = {}

    async def mg():
        for i in range(0, len(LONG), 9):
            await asyncio.sleep(0.004); yield LONG[i:i + 9]
        marks["text_done"] = asyncio.get_event_loop().time()
    resp = await e.async_stream_tts_audio(TTSAudioRequest("uk-UA", {"voice": "uk-UA-OstapNeural"}, mg()))
    async for chunk in resp.data_gen:
        marks.setdefault("first_audio", asyncio.get_event_loop().time()); got.append(chunk)
    texts = [c[0] for c in f.calls]
    check(len(texts) >= 3 and " ".join(texts) == LONG and b"".join(got).decode() == said(texts) and all(t[-1] in ".!?…" for t in texts),
          "частин %d, різано лише на межах речень, звук у порядку тексту" % len(texts))
    check(marks["first_audio"] < marks["text_done"], "перший звук готовий до кінця тексту")
    check(f.calls[0][1] == "uk-UA-OstapNeural" and e._st["last_chars"] == len(LONG), "голос — з налаштувань запиту; знаків пораховано %s" % e._st["last_chars"])
    print("6. Короткий текст потоком — одним запитом (не різати дрібно)")
    f = FakeStream(); e = ent(f)

    async def mg2():
        for part in ("Заряд батареї девʼяносто ", "чотири відсотки. Світла немає. ", "До відключення приблизно два дні."):
            await asyncio.sleep(0.01); yield part
    data = await collect(await e.async_stream_tts_audio(TTSAudioRequest("uk-UA", {}, mg2())))
    check(len(f.calls) == 1 and data.decode() == said(["Заряд батареї девʼяносто чотири відсотки. Світла немає. До відключення приблизно два дні."]),
          "один запит на всю коротку відповідь")
    print("7. Сервіс не відповів за всі спроби — помилка HA, решту скасовано, лічильник збоїв")
    f = FakeStream(fail="номер 20"); e = ent(f)
    try:
        await e.async_get_tts_audio(HUGE, "uk-UA", {}); err = None
    except HomeAssistantError as x:
        err = x
    await asyncio.sleep(0.2)
    check(err is not None and e._st["failures"] == 1 and "не озвучив" in str(err) and f.now == 0 and e._st["last_error"] and e._st["fallbacks"] == 0,
          "помилка зрозуміла, незавершених запитів немає, штатну не кликано; запис: %s" % (e._st["last_error"] or "")[:60])
    print("8. Підстраховку видно в лічильниках")
    f = FakeStream(); e = ent(f)
    await e.async_get_tts_audio("Це фраза, де спрацювала підстраховка.", "uk-UA", {})
    check(e._st["hedges"] == 1 and "без звуку" in (e._st["last_hedge"] or "") and e._st["failures"] == 0, "підстраховок 1, причина записана: %s" % (e._st["last_hedge"] or "")[:70])
    print("9. Вимикач «Надійний синтез» вимкнено — запит іде штатній edge_tts, як було")
    f = FakeStream(); e = ent(f)
    ORIG["ent"] = Orig(); e.hass.states.d[C.TTS_SWITCH] = State("off")
    ext, data = await e.async_get_tts_audio("Перевірка.", "uk-UA", {"voice": "uk-UA-OstapNeural"})
    check(data == "ORIG:Перевірка.".encode() and not f.calls and e._st["passed"] == 1 and ORIG["ent"].got[0][2] == {"voice": "uk-UA-OstapNeural"},
          "штатна відповіла (голос передано), свій синтез не кликався")
    e.hass.states.d[C.TTS_SWITCH] = State("on")
    ext, data = await e.async_get_tts_audio("Перевірка.", "uk-UA", {})
    check(data.decode() == said(["Перевірка."]), "увімкнено — свій синтез")
    ORIG["ent"] = None; e.hass.states.d[C.TTS_SWITCH] = State("off")
    ext, data = await e.async_get_tts_audio("Перевірка.", "uk-UA", {})
    check(data.decode() == said(["Перевірка."]), "вимкнено, але штатної немає — свій синтез (голос не має зникнути)")
    e.hass.states.d.pop(C.TTS_SWITCH); ORIG["ent"] = Orig()
    ext, data = await e.async_get_tts_audio("Перевірка.", "uk-UA", {})
    check(data.decode() == said(["Перевірка."]), "вимикача ще немає — свій синтез (типово увімкнено)")
    print("10. Помилка МОГО коду до першого звуку — фразу озвучує штатна, а не тиша")
    f = FakeStream(bug="Заряд"); e = ent(f); ORIG["ent"] = Orig()
    ext, data = await e.async_get_tts_audio("Заряд батареї девʼяносто відсотків.", "uk-UA", {"voice": "uk-UA-PolinaNeural"})
    check(data == "ORIG:Заряд батареї девʼяносто відсотків.".encode() and e._st["fallbacks"] == 1 and e._st["phrases"] == 1 and e._st["failures"] == 0,
          "штатна озвучила весь текст; «озвучено штатним після помилки» = 1")
    check("TypeError" in (e._st["last_error"] or "") and ORIG["ent"].got[0][1] == "uk-UA", "помилку записано: %s" % (e._st["last_error"] or "")[:80])
    print("11. Та сама помилка, а текст ще надходить від моделі — штатна отримує ВЕСЬ текст, а не початок")
    f = FakeStream(bug="пʼятниця"); e = ent(f); ORIG["ent"] = Orig()

    async def mg3():
        for i in range(0, len(LONG), 40):
            await asyncio.sleep(0.01); yield LONG[i:i + 40]
    data = await collect(await e.async_stream_tts_audio(TTSAudioRequest("uk-UA", {}, mg3())))
    check(data == b"ORIG:" + LONG.encode() and e._st["fallbacks"] == 1, "штатній передано всі %d знаків" % len(LONG))
    print("12. Помилка коду ПІСЛЯ початку звуку — чесна помилка (склеювати зі штатною не можна: фраза почалась би знову)")
    f = FakeStream(bug_late="Заряд"); e = ent(f); ORIG["ent"] = Orig()
    resp = await e.async_stream_tts_audio(TTSAudioRequest("uk-UA", {}, one("Заряд батареї девʼяносто відсотків.")))
    got = []
    try:
        async for chunk in resp.data_gen:
            got.append(chunk)
        err = None
    except HomeAssistantError as x:
        err = x
    check(err is not None and len(got) == 1 and e._st["failures"] == 1 and e._st["fallbacks"] == 0 and not ORIG["ent"].got, "одна порція, далі помилка; штатну не кликано")
    print("13. Запасний шлях теж із межею часу: штатна висить — помилка, а не вічне очікування")
    T.STOCK_FIRST = 0.3
    f = FakeStream(bug="Заряд"); e = ent(f); ORIG["ent"] = Orig(hang=True)
    t0 = asyncio.get_event_loop().time()
    try:
        await e.async_get_tts_audio("Заряд батареї.", "uk-UA", {}); err = None
    except HomeAssistantError as x:
        err = x
    dt = asyncio.get_event_loop().time() - t0
    check(err is not None and dt < 1.0 and e._st["failures"] == 1 and "штатний" in str(err), "помилка через %.2f с: %s" % (dt, err))
    print("14. Порожній текст і помилка джерела тексту")
    f = FakeStream(); e = ent(f); ORIG["ent"] = None
    try:
        await e.async_get_tts_audio("   ", "uk-UA", {}); err = None
    except HomeAssistantError as x:
        err = x
    check(err is not None and "Немає тексту" in str(err) and not f.calls, "порожній текст — зрозуміла помилка, сервіс не кликано")

    async def bad():
        yield "Початок відповіді, яку модель не дописала. "
        raise RuntimeError("модель обірвалась")
    try:
        await collect(await e.async_stream_tts_audio(TTSAudioRequest("uk-UA", {}, bad()))); err = None
    except RuntimeError as x:
        err = x
    await asyncio.sleep(0.1)
    check(err is not None and "модель" in str(err) and f.now == 0, "помилка моделі доходить до HA як є; незавершених запитів немає")
    print("15. Слухач пішов після першої порції («стоп») — синтез скасовано")
    f = FakeStream(delay=0.2); e = ent(f)
    resp = await e.async_stream_tts_audio(TTSAudioRequest("uk-UA", {}, one(HUGE)))
    g = resp.data_gen; first = await g.__anext__(); await g.aclose(); await asyncio.sleep(0.05)
    check(first.startswith(b"<") and f.now == 0, "запитів до сервісу не лишилось")
    print("16. Голос за мовою, коли конвеєр голосу не передав")
    V = T.RobustEdgeTTS._voice
    check(V("uk-UA", {}) == "uk-UA-PolinaNeural" and V("ru-RU", {}) == "ru-RU-SvetlanaNeural" and V("uk-UA-OstapNeural", {}) == "uk-UA-OstapNeural"
          and V("xx", None) == "uk-UA-PolinaNeural" and V("ru-RU", {"voice": "uk-UA-OstapNeural"}) == "uk-UA-OstapNeural",
          "uk-UA → Поліна, ru-RU → Світлана, назва голосу замість мови, невідоме → Поліна, явний голос важливіший")
    e = ent(FakeStream())
    check(e.supported_languages == list(T.VOICES) and "voice" in e.supported_options and not getattr(e, "default_options", None)
          and [v.voice_id for v in e.async_get_supported_voices("uk-UA")] == ["uk-UA-PolinaNeural", "uk-UA-OstapNeural"],
          "мови %s; типового голосу в параметрах немає (інакше російський текст читала б Поліна)" % e.supported_languages)
    print("17. Атрибути — українською; лічильники переживають перезапуск")
    f = FakeStream(); e = ent(f)
    await e.async_get_tts_audio("Перевірка.", "uk-UA", {})
    a = e.extra_state_attributes
    check(a["фраз озвучено"] == 1 and a["збоїв (фраза не озвучена)"] == 0 and "остання фраза: до першого звуку, мс" in a and "лічба з" in a
          and e.entity_id == "tts.edge_robust", "підписи зрозумілі: %s" % list(a)[:4])
    e2 = ent(FakeStream()); e2.last_state = State("2026-11-13T10:00:00", dict(a, **{"фраз озвучено": 41, "збоїв (фраза не озвучена)": 2, "лічба з": "01.11"}))
    await e2.async_added_to_hass()
    check(e2._st["phrases"] == 41 and e2._st["failures"] == 2 and e2._st["since"] == "01.11" and e2._st["last_total_ms"] is None, "відновлено: фраз 41, збоїв 2, лічба з 01.11")
    e3 = ent(FakeStream()); e3.last_state = State("unknown", {"фраз озвучено": "багато", "збоїв (фраза не озвучена)": -5})
    await e3.async_added_to_hass()
    check(e3._st["phrases"] == 0 and e3._st["failures"] == 0, "зіпсовані значення не відновлюються")
    print("18. Сутність створює один запис інтеграції (з найменшим ідентифікатором); без бібліотеки — не створює")

    class Ent:
        def __init__(self, i, off=None): self.entry_id = i; self.disabled_by = off

    class CE:
        def __init__(self, entries): self.entries = entries
        def async_entries(self, domain): return self.entries

    async def setup(entry, entries, lib=True):
        h = Hass(); h.config_entries = CE(entries); added = []

        async def ensure(hass):
            if not lib:
                raise ImportError("No module named 'edge_tts'")
        T._ensure_library = ensure
        await T.async_setup_entry(h, entry, lambda ents: added.extend(ents))
        return h, added
    a1, a2, a0 = Ent("b2"), Ent("c3"), Ent("a1", off="user")
    h, added = await setup(a1, [a2, a1, a0])
    check(len(added) == 1 and h.data[T.DATA_OWNER] == "b2" and added[0].entity_id == C.TTS_ROBUST and added[0]._attr_unique_id == "online_assistant_tts_edge_robust",
          "запис b2 (найменший з увімкнених) створив %s" % (added[0].entity_id if added else None))
    h, added = await setup(a2, [a2, a1, a0])
    check(not added and T.DATA_OWNER not in h.data, "запис c3 сутності не створює")
    h, added = await setup(a1, [a1], lib=False)
    check(not added and T.DATA_OWNER not in h.data, "без бібліотеки edge-tts сутності немає (спрацює запасний шлях)")
    print("\nПІДСУМОК: %s" % ("усе гаразд" if not FAIL else "ЗБОЇ: " + "; ".join(FAIL)))
    return 1 if FAIL else 0


logging.basicConfig(level=logging.CRITICAL)
sys.exit(asyncio.run(main()))
