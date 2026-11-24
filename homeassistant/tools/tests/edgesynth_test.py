#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Перевірка синтезу з межами часу (custom_components/online_assistant/edgesynth.py) на комп'ютері, без HA й без інтернету:
сервіс Edge замінено заглушкою, що вміє зависати, обриватись, мовчати й обрізати звук без помилки.
  .venv-tts/bin/python tools/tests/edgesynth_test.py        (Python 3.10+; системний 3.9 не годиться)"""
import asyncio, importlib.util, os, sys, time
spec = importlib.util.spec_from_file_location("edgesynth", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "custom_components",
                                              "online_assistant", "edgesynth.py"))
E = importlib.util.module_from_spec(spec); sys.modules["edgesynth"] = E; spec.loader.exec_module(E)
E.RETRY_PAUSE = 0.05

CH, N = 3000, 5                                        # порцій 5 по 3000 Б = 2,5 с «звуку» (6000 Б/с)
FULL = bytes(k % 251 for k in range(CH * N))           # звук залежить лише від місця у фразі — як у сервісу: з'єднання різні, довжина та сама


class Fake:
    """Заглушка edge_tts.Communicate: сценарій на кожне з'єднання — ok / hang_first / hang_mid / error / error_mid / cut /
    empty / bug / ("slow", секунд до першого звуку)."""
    def __init__(self, plan, old_lib=False):
        self.plan = list(plan); self.calls = 0; self.open = 0; self.peak = 0; self.args = []; self.old_lib = old_lib; self.coms = []

    def __call__(self, text, voice, **kw):
        if self.old_lib and "connect_timeout" in kw:
            raise TypeError("__init__() got an unexpected keyword argument 'connect_timeout'")
        self.calls += 1; self.args.append((text, voice, kw))
        c = _Com(self, self.plan[min(self.calls, len(self.plan)) - 1], self.calls, kw); self.coms.append(c)
        return c


WORDS_END = 1.6        # заглушка з межами слів: останнє слово кінчається на 1,6 с із 2,5 с звуку (0,9 с тиші, як у сервісу)


class _Com:
    def __init__(self, fake, mode, n, kw=None): self.f, self.mode, self.n, self.given, self.kw = fake, mode, n, 0, kw or {}

    async def stream(self):
        self.f.open += 1; self.f.peak = max(self.f.peak, self.f.open)
        try:
            if self.mode == "hang_first":
                await asyncio.sleep(3600)
            if self.mode == "error":
                raise ConnectionError("з'єднання скинуто")
            if self.mode == "bug":
                raise TypeError("'NoneType' object is not subscriptable")
            if self.mode == "empty":
                return
            if isinstance(self.mode, tuple):
                await asyncio.sleep(self.mode[1])
            words = self.kw.get("boundary") == "WordBoundary" and self.mode != "no_words"
            if not words:
                # як у сервісу: межа речення (з кінцем у часі) приходить поруч із першим звуком
                yield {"type": "SentenceBoundary", "offset": 0, "duration": int(CH * N / 6000.0 * 1e7), "text": "…"}
            elif self.mode != "late_words":
                yield {"type": "WordBoundary", "offset": 0, "duration": int(0.6e7), "text": "раз"}          # слово 1: 0–0,6 с
            for i in range(N):
                await asyncio.sleep(0.02)
                yield {"type": "audio", "data": FULL[i * CH:(i + 1) * CH]}
                self.given += 1
                if words and i == 2:
                    # останнє слово кінчається на WORDS_END с; далі до кінця (2,5 с) — тиша сервісу
                    end = 0.3 if self.mode == "bad_words" else WORDS_END
                    yield {"type": "WordBoundary", "offset": int((end - 0.4) * 1e7), "duration": int(0.4e7), "text": "два"}
                if i == 1:
                    if self.mode == "hang_mid":
                        await asyncio.sleep(3600)
                    if self.mode == "error_mid":
                        raise ConnectionResetError("обрив")
                    if self.mode == "glitch_mid":
                        raise ValueError("зіпсовані дані в службовому повідомленні")
                    if self.mode == "cut":
                        return                      # сервіс закрив з'єднання: бібліотека завершує потік БЕЗ помилки
        finally:
            self.f.open -= 1


FAIL = []


def check(cond, msg):
    print(("  ✓ " if cond else "  ✗ ") + msg); (None if cond else FAIL.append(msg))


KW = dict(hedge=(0.3, 0.4), gap=0.3, first_total=4.0, resume_total=1.5)


async def run(plan, old_lib=False, **kw):
    """Зібрати весь звук через stream(); повертає (заглушка, звук, info, помилка, секунд, час першої порції)."""
    f = Fake(plan, old_lib); t0 = time.monotonic(); info = E.Info(); audio = bytearray(); err = None; t_first = None
    try:
        async for chunk in E.stream("Перевірка.", "uk-UA-PolinaNeural", make=f, info=info, **dict(KW, **kw)):
            if t_first is None:
                t_first = time.monotonic() - t0
            audio += chunk
    except E.SynthError as e:
        err = e
    dt = time.monotonic() - t0
    await asyncio.sleep(0.05)
    return f, bytes(audio), info, err, dt, t_first


async def main():
    print("1. Звичайний синтез — одне з'єднання, звук порціями одразу")
    f, a, info, err, dt, tf = await run(["ok"])
    check(err is None and info.attempts == 1 and a == FULL and f.open == 0 and not info.reasons, "одне з'єднання, звук цілий, з'єднання закрито")
    check(f.args[0][2].get("connect_timeout") == E.CONNECT and f.args[0][0] == "Перевірка.", "бібліотеці передано текст, голос і межу з'єднання")
    check(tf is not None and tf < dt - 0.06 and info.first_ms < 60, "перша порція віддана за %d мс — до кінця фрази (%.0f мс)" % (info.first_ms, dt * 1000))
    print("2. Перше з'єднання зависло до першого звуку (як 13.11 00:54) → підстраховка другим")
    f, a, info, err, dt, tf = await run(["hang_first", "ok"])
    check(err is None and info.attempts == 2 and a == FULL and f.coms[1].given == N, "звук від другого з'єднання, цілий")
    check(300 <= info.first_ms < 450, "друге відкрито через 0,3 с, перший звук за %d мс — а не за хвилини" % info.first_ms)
    check(f.open == 0 and info.reasons and "без звуку" in info.reasons[0], "завислe з'єднання закрито, причину записано: %s" % info.reasons)
    print("3. Сервіс просто ПОВІЛЬНИЙ (перший звук за 0,55 с при підстраховці 0,3 с) — живе з'єднання не кидається")
    f, a, info, err, dt, tf = await run([("slow", 0.55), ("slow", 0.55), ("slow", 0.55)])
    check(err is None and a == FULL and f.coms[0].given == N and f.coms[1].given == 0, "звук дало ПЕРШЕ з'єднання (а не «кинули й почали знову»)")
    check(550 <= info.first_ms < 700 and info.attempts == 2 and f.open == 0, "перший звук за %d мс; підстраховку (2-ге) відкрито й закрито" % info.first_ms)
    print("4. Дуже повільний сервіс: відкрито всі три, перемагає те, що відповіло першим")
    f, a, info, err, dt, tf = await run([("slow", 3.0), ("slow", 0.9), "ok"])
    check(err is None and info.attempts == 3 and a == FULL and f.coms[2].given == N and f.peak == 3 and f.open == 0,
          "три з'єднання одночасно, звук від третього (перший звук за %d мс), решту закрито" % info.first_ms)
    print("5. Тиша посеред фрази → нове з'єднання, продовження з того самого байта (без повтору й без дірки)")
    f, a, info, err, dt, tf = await run(["hang_mid", "ok"])
    check(err is None and a == FULL, "звук цілий і без повтору: %d Б з %d" % (len(a), len(FULL)))
    check(info.resumes == 1 and info.attempts == 2 and "тиша" in info.reasons[0] and f.open == 0, "продовжень 1; причина: %s" % info.reasons[0])
    print("6. Помилка з'єднання посеред фрази → так само продовження")
    f, a, info, err, dt, tf = await run(["error_mid", "ok"])
    check(err is None and a == FULL and info.resumes == 1 and "ConnectionResetError" in info.reasons[0], "звук цілий; причина: %s" % info.reasons[0])
    print("6а. Зіпсовані дані посеред фрази (помилка розбору в бібліотеці) — теж продовження, а не обрив фрази")
    f, a, info, err, dt, tf = await run(["glitch_mid", "ok"])
    check(err is None and a == FULL and info.resumes == 1 and "ValueError" in info.reasons[0], "звук цілий; причина: %s" % info.reasons[0])
    print("7. Сервіс обрізав звук БЕЗ помилки (бібліотека цього не бачить) → помічено за межею речення, продовжено")
    f, a, info, err, dt, tf = await run(["cut", "ok"])
    check(err is None and a == FULL and info.resumes == 1 and "обрізано" in info.reasons[0], "звук цілий; причина: %s" % info.reasons[0])
    print("8. Обрив і при продовженні перше з'єднання висить → підстраховка працює й там")
    f, a, info, err, dt, tf = await run(["hang_mid", "hang_first", "ok"])
    check(err is None and a == FULL and info.resumes == 1 and info.attempts == 3, "звук цілий: з'єднань 3, продовжень 1")
    print("9. Дві помилки з'єднання, третя спроба вдала — без очікування підстраховки")
    f, a, info, err, dt, tf = await run(["error", "error", "ok"])
    check(err is None and info.attempts == 3 and len(info.reasons) == 2 and "ConnectionError" in info.reasons[0] and dt < 0.5, "три спроби за %.2f с, дві причини" % dt)
    print("10. Сервіс відповів без звуку → наступна спроба")
    f, a, info, err, dt, tf = await run(["empty", "ok"])
    check(err is None and info.attempts == 2 and a == FULL and "не надіслав звуку" in info.reasons[0], "друга спроба дала звук")
    print("11. Усе висить → помилка за відведений час, а не нескінченне очікування")
    f, a, info, err, dt, tf = await run(["hang_first"], first_total=1.2)
    check(err is not None and f.calls == 3 and 1.15 < dt < 1.6 and f.open == 0 and not a, "три з'єднання, помилка через %.2f с, жодного не лишилось" % dt)
    check(err is not None and "з'єднання 3" in str(err) and "час вийшов" in str(err), "у помилці — що з кожним з'єднанням: %s" % (str(err)[:160] if err else ""))
    print("12. Усі спроби з помилкою → SynthError одразу після третьої")
    f, a, info, err, dt, tf = await run(["error"])
    check(err is not None and f.calls == 3 and dt < 0.5 and len(err.reasons) == 3, "три спроби за %.2f с" % dt)
    print("13. Обрив щоразу → після двох продовжень помилка; слухач отримав лише початок, без повторів")
    f, a, info, err, dt, tf = await run(["hang_mid"])
    check(err is not None and info.resumes == E.RESUMES and a == FULL[:2 * CH] and "обрив після 1.0 с звуку" in str(err) and f.open == 0,
          "продовжень %d, віддано %d Б (2 порції), помилка: %s" % (info.resumes, len(a), (str(err)[:70] if err else "")))
    print("14. Скасування (панель сказала «стоп») — одразу, з'єднання закрито")
    for wait, calls in ((0.1, 1), (0.5, 2)):
        f = Fake(["hang_first"])
        t = asyncio.ensure_future(E.synth("Перевірка.", "uk-UA-PolinaNeural", make=f, **KW))
        await asyncio.sleep(wait); t.cancel(); t0 = time.monotonic()
        try:
            await t; ok = False
        except asyncio.CancelledError:
            ok = True
        await asyncio.sleep(0.05)
        check(ok and time.monotonic() - t0 < 0.3 and f.open == 0 and f.calls == calls, "скасовано на %.1f с: відкритих з'єднань 0 (було %d)" % (wait, f.calls))
    f = Fake([("slow", 0.01)]); g = E.stream("Перевірка.", "uk-UA-PolinaNeural", make=f, **KW)
    first = await g.__anext__(); await g.aclose(); await asyncio.sleep(0.05)
    check(first == FULL[:CH] and f.open == 0, "слухач пішов після першої порції — з'єднання закрито")
    print("15. Помилка коду чи параметрів — без повторів, назовні як є (сутність тоді озвучить штатною)")
    f = Fake(["bug", "ok"]); t0 = time.monotonic()
    try:
        await E.synth("Перевірка.", "uk-UA-PolinaNeural", make=f, **KW); got = None
    except E.SynthError as e:
        got = e
    except TypeError as e:
        got = e
    await asyncio.sleep(0.05)
    check(isinstance(got, TypeError) and f.calls == 1 and f.open == 0 and time.monotonic() - t0 < 0.3, "TypeError одразу, одна спроба, з'єднання закрито")
    print("16. Давня бібліотека без меж часу — працює (свої межі лишаються)")
    f, a, info, err, dt, tf = await run(["hang_first", "ok"], old_lib=True)
    check(err is None and a == FULL and "connect_timeout" not in f.args[0][2], "звук є, зависання обійдено")
    print("17. synth() — уся фраза одразу")
    r = await E.synth("Перевірка.", "uk-UA-PolinaNeural", make=Fake(["hang_mid", "ok"]), **KW)
    check(r.audio == FULL and r.attempts == 2 and r.resumes == 1, "звук цілий, з'єднань 2, продовжень 1")

    print("17а. Зрізання тиші наприкінці шматка (tail): лишається задане (тут 0,25 с) після останнього слова, різ по межі кадру")
    f, a, info, err, dt, tf = await run(["ok"], tail=0.25)
    want = -(-int((WORDS_END + 0.25) * 6000) // 144) * 144
    check(err is None and a == FULL[:want] and len(a) % 144 == 0 and f.args[0][2].get("boundary") == "WordBoundary",
          "віддано %d Б із %d (%.2f с із 2,50 с), запит — із межами слів" % (len(a), len(FULL), len(a) / 6000.0))
    check(tf is not None and tf < dt - 0.04, "звук до кінця відомих слів іде одразу, не чекаючи кінця потоку (перша порція за %.0f мс із %.0f)" % (tf * 1000, dt * 1000))
    f, a, info, err, dt, tf = await run(["ok"])
    check(a == FULL and "boundary" not in f.args[0][2], "без tail — звук як є, запит звичайний")
    f, a, info, err, dt, tf = await run(["no_words"], tail=0.25)
    check(err is None and a == FULL, "меж слів не надійшло — нічого не зрізано")
    f, a, info, err, dt, tf = await run(["bad_words"], tail=0.25)
    check(err is None and a == FULL and any("не зрізано" in r for r in info.reasons), "межі слів не сходяться зі звуком (тиші було б 2 с) — не зрізано, причину записано")
    f, a, info, err, dt, tf = await run(["late_words"], tail=0.25)
    check(err is None and a == FULL[:want], "межі слів прийшли із запізненням — зрізано так само, слова цілі")
    f, a, info, err, dt, tf = await run(["hang_mid", "ok"], tail=0.25)
    check(err is None and a == FULL[:want] and info.resumes == 1, "обрив посеред шматка зі зрізанням — продовжено, результат той самий")
    f, a, info, err, dt, tf = await run(["hang_first", "ok"], old_lib=True, tail=0.25)
    check(err is None and a == FULL, "давня бібліотека без меж слів — звук як є")
    print("17б. Початок готового тексту, довшого за 80 знаків, — окремим коротким запитом; решта — одним")
    P = E.plan
    check(P("Екран годинника вимкнено.") == [("Екран годинника вимкнено.", None)] and P("") == [], "коротка відповідь — одна частина")
    t = "Квартира зараз споживає сорок сім ват. За сьогодні спожито 1,4 кіловат-години."
    check(P(t) == [(t, None)], "до 80 знаків — одним запитом, хоч речень і два")
    check(P("Заряд батареї вісімдесят вісім відсотків. Світла немає. До відключення інвертора приблизно чотири дні три години.")
          == [("Заряд батареї вісімдесят вісім відсотків.", E.SENT_TAIL), ("Світла немає. До відключення інвертора приблизно чотири дні три години.", None)],
          "коротке перше речення — початок цілим реченням (пауза як між реченнями), решта одним запитом")
    check(P("Заряд батареї девʼяносто чотири відсотки, світла немає, до відключення приблизно два дні.")
          == [("Заряд батареї девʼяносто чотири відсотки,", E.COMMA_TAIL), ("світла немає, до відключення приблизно два дні.", None)],
          "довге перше речення — початок до першої коми (пауза як після коми)")
    t = "Так. Світло є з другої години ночі, батарея заряджена повністю, а інвертор працює від мережі без жодних попереджень."
    check(P(t) == [(t, None)], "куце перше речення («Так.»), а далі лише одне — не різати: сервіс і так почне з «Так.»")
    check(P("Так. Світло є з другої години. Батарея заряджена повністю, а інвертор працює від мережі без жодних попереджень.")[0]
          == ("Так. Світло є з другої години.", E.SENT_TAIL), "куце перше речення береться разом із наступним")
    check(P("Телевізор «Самсунг, сорок дюймів» у вітальні зараз вимкнений, а пральна машина закінчить прання за двадцять хвилин.")[0]
          == ("Телевізор «Самсунг, сорок дюймів» у вітальні зараз вимкнений,", E.COMMA_TAIL), "кома в лапках — не місце розрізу")
    t = "Напруга батареї 24,5 вольта при струмі 3,3 ампера і температурі двадцять градусів за Цельсієм без мережі."
    check(P(t) == [(t, None)], "«24,5» — не кома між словами; коми з пробілом немає — одним запитом")
    check(P("За даними Нацбанку: долар — сорок одна гривня двадцять копійок, євро — сорок сім гривень.")[0] == ("За даними Нацбанку:", E.COMMA_TAIL),
          "двокрапка теж годиться; береться найперша, якщо в межах 25–45 знаків немає")
    check(P("Надворі пʼять градусів, дощ, вологість девʼяносто три відсотки, вітер чотири метри за секунду. Завтра тепліше.")[0][0] == "Надворі пʼять градусів, дощ,",
          "із двох ком береться та, що дає шматок 25–45 знаків")
    check(P("Речення на шістдесят знаків без жодної коми всередині себе ось. А далі ще одне речення, щоб текст був довший.")[0]
          == ("Речення на шістдесят знаків без жодної коми всередині себе ось.", E.SENT_TAIL), "ком немає, речення до 75 знаків — початок цілим реченням")
    t = "Тривога у місті Дніпро та Дніпровській територіальній громаді триває вже одну годину дванадцять хвилин. Чекайте відбою."
    check(P(t) == [(t, None)], "перше речення довге й без ком — не різати посеред слів (почнеться пізніше, ~2 с)")
    t = "Так, світло є. Батарея заряджена повністю, інвертор працює від мережі без попереджень, а квартира споживає сорок ват."
    check(P(t) == [(t, None)], "«…світло є. Батарея…» — «є.» це кінець речення, а не ініціал: початок і так короткий, не різати")
    C = E._cut_points
    check(C("Світло є. Батарея заряджена. Усе добре.") == [10, 29] and C("Про це повідомив В. Зеленський у вівторок. Далі.") == [43]
          and C("Курс зріс на 0,5 грн і т. д. за даними банку. Далі.") == [46] and C("Пункт 24. Потім інше. Кінець.") == [22],
          "межі речень: «є. Батарея» — так; «В. Зеленський», «т. д.», «24. Потім» — ні")
    for t in ("Заряд батареї девʼяносто чотири відсотки, світла немає, до відключення приблизно два дні.",
              "Заряд батареї вісімдесят вісім відсотків. Світла немає. До відключення інвертора приблизно чотири дні три години.",
              "За даними Нацбанку: долар — сорок одна гривня двадцять копійок, євро — сорок сім гривень."):
        check(" ".join(x[0] for x in P(t)) == t, "текст після поділу цілий (%d знаків)" % len(t))
    big = P(" ".join("Речення номер %d про погоду, курс валют і новини дня, яке тягнеться досить довго." % i for i in range(1, 61)))
    check(big[0] == ("Речення номер 1 про погоду,", E.COMMA_TAIL) and all(x[1] is None and len(x[0]) >= 200 for x in big[1:]) and len(big) >= 4,
          "довжелезний текст: короткий початок «%s» + великі частини (%d)" % (big[0][0], len(big) - 1))
    h1, h2 = E.hedge_for("Екран годинника вимкнено."), E.hedge_for("Тривога у місті Дніпро та Дніпровській територіальній громаді триває вже одну годину дванадцять хвилин.")
    h3 = E.hedge_for("Сьогодні пʼятниця, тринадцяте листопада. " + "Надворі дощ. " * 40)
    check(h1 == E.HEDGE and h3 == E.HEDGE and 3.2 < h2[0] < 3.5 and h2[1:] == E.HEDGE[1:],
          "підстраховка: коротке перше речення — через %.1f с, довге (103 знаки без ком) — через %.1f с" % (h1[0], h2[0]))
    print("18. Поділ тексту: готовий — одним запитом; довжелезний — великими частинами на межах речень")
    s1 = "Заряд батареї девʼяносто чотири відсотки. Світла немає. До відключення приблизно два дні."
    long = " ".join("Речення номер %d про погоду, курс валют і новини дня, яке тягнеться досить довго." % i for i in range(1, 61))
    check(E.split(s1) == [s1] and E.split("") == [] and E.split("  ") == [], "коротка відповідь — одна частина; порожня — жодної")
    mid = long[:1400]
    check(E.split(mid) == [mid.strip()], "1400 знаків — усе одно одна частина (без стиків)")
    parts = E.split(long)
    check(len(parts) >= 3 and all(600 <= len(p) <= 1700 for p in parts[:-1]) and 200 <= len(parts[-1]) <= 1700 and " ".join(parts) == long and all(p[-1] == "." for p in parts),
          "%d знаків → %d частин по %s знаків, різано лише після крапки, текст цілий" % (len(long), len(parts), [len(p) for p in parts]))
    print("19. Текст потоком (модель пише): короткий — цілим, довгий — по реченнях; скорочення не рвуться")
    sp = E.Splitter(); out = []
    for i in range(0, len(s1), 7):
        out += sp.feed(s1[i:i + 7])
    check(out == [] and sp.flush() == [s1], "короткий текст потоком — не різано, одна частина наприкінці")
    txt = ("Про це повідомив В. Зеленський у вівторок. Курс долара зріс на 0,5 грн і т. д. за даними банку. Надворі 5 градусів. "
           + long[:500])
    sp = E.Splitter(); out = []
    for i in range(0, len(txt), 11):
        out += sp.feed(txt[i:i + 11])
    out += sp.flush()
    check(" ".join(out) == txt.strip() and len(out) >= 3 and out[0].startswith("Про це повідомив В. Зеленський у вівторок."), "текст цілий, частин %d" % len(out))
    check(all(not p.endswith(" В.") and not p.endswith(" т.") and not p.endswith(" і т. д.") for p in out[:-1]) and len(out[0]) >= 60,
          "«В. Зеленський» і «т. д.» не розірвано; перша частина %d знаків" % len(out[0]))
    print("\nПІДСУМОК: %s" % ("усе гаразд" if not FAIL else "ЗБОЇ: " + "; ".join(FAIL)))
    return 1 if FAIL else 0

sys.exit(asyncio.run(main()))
