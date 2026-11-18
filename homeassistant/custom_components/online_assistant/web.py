"""Інтернет для «Розумного» (08.11, власник: «дать голосовому помощнику доступ в интернет для ответов с использованием
интернета»).

Інструменти, які модель кличе сама, коли питання потребує свіжих даних. Усі — безкоштовні відкриті джерела без ключів,
результат — коротка довідка (сотні знаків), щоб не впиратись у ліміт токенів Groq (безкоштовний рівень — ~8 тис. на
хвилину, а питання з пошуком — це два запити до моделі):
  • exchange_rates — курси валют: офіційний НБУ (bank.gov.ua) і готівковий ПриватБанку (api.privatbank.ua);
  • news — свіжі новини: Google News RSS українською (заголовок, джерело, час);
  • weather_city — погода в будь-якому місті: Open-Meteo (геокодування й прогноз на 3 дні);
  • web_search — решта (ціни, розклад, факти): DuckDuckGo (назва, уривок, сайт перших результатів).
Моделі Groq з вбудованим пошуком (groq/compound) за ключем власника недоступні (404, 08.11).
"""

from __future__ import annotations

import asyncio
import html
import re
from email.utils import parsedate_to_datetime
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

import aiohttp
import probatio

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .const import DOMAIN, LOGGER

API_ID = "online_assistant_web"
UA = "Mozilla/5.0 (X11; Linux x86_64) HomeAssistant-online-assistant/1.3 (home voice assistant)"
TIMEOUT = aiohttp.ClientTimeout(total=8)
RO = llm.ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=True)

# коди погоди WMO → слова
WMO = {0: "ясно", 1: "переважно ясно", 2: "мінлива хмарність", 3: "хмарно", 45: "туман", 48: "туман з памороззю",
       51: "мряка", 53: "мряка", 55: "сильна мряка", 56: "крижана мряка", 57: "крижана мряка", 61: "невеликий дощ",
       63: "дощ", 65: "сильний дощ", 66: "крижаний дощ", 67: "крижаний дощ", 71: "невеликий сніг", 73: "сніг",
       75: "сильний сніг", 77: "снігові зерна", 80: "короткочасний дощ", 81: "зливи", 82: "сильні зливи",
       85: "снігопад", 86: "сильний снігопад", 95: "гроза", 96: "гроза з градом", 99: "гроза з градом"}


async def _get(hass: HomeAssistant, url: str, as_json: bool = True) -> Any:
    session = async_get_clientsession(hass)
    async with session.get(url, headers={"User-Agent": UA, "Accept-Language": "uk,ru;q=0.8,en;q=0.5"}, timeout=TIMEOUT) as r:
        r.raise_for_status()
        return await r.json(content_type=None) if as_json else await r.text()


WEEKDAYS = ["понеділок", "вівторок", "середа", "четвер", "пʼятниця", "субота", "неділя"]
MONTHS = ["січня", "лютого", "березня", "квітня", "травня", "червня", "липня", "серпня", "вересня", "жовтня", "листопада", "грудня"]
# 08.11: коди валют синтез читав літерами («ю-ес-ді»), а модель повторює те, що бачить, — тому назви
CURRENCY = {"USD": "долар США", "EUR": "євро", "PLN": "польський злотий", "GBP": "фунт стерлінгів", "CHF": "швейцарський франк",
            "CZK": "чеська крона", "CAD": "канадський долар", "JPY": "японська єна", "CNY": "китайський юань", "TRY": "турецька ліра"}


def uk_date(d, weekday: bool = False) -> str:
    """«8 листопада» / «неділя, 8 листопада 2026» — без «08.11», яке модель може прочитати як 11 серпня."""
    return ("%s, " % WEEKDAYS[d.weekday()] if weekday else "") + "%d %s" % (d.day, MONTHS[d.month - 1]) + (" %d" % d.year if weekday else "")


def _uah(v: float) -> str:
    return ("%.2f" % float(v)).replace(".", ",") + " грн"


def _err(text: str) -> llm.ToolResult:
    return llm.ToolResult(data={"error": text}, error=True)


class ExchangeRatesTool(llm.Tool):
    name = "exchange_rates"
    description = "Курси валют до гривні: офіційний НБУ на сьогодні (і на завтра, якщо вже оприлюднено) та готівковий ПриватБанку."
    parameters = probatio.Schema({probatio.Optional("currencies", description="коди валют через кому, типово USD,EUR"): str})
    annotations = RO
    integration = DOMAIN

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        want = [c.strip().upper() for c in str(tool_input.tool_args.get("currencies") or "USD,EUR").split(",") if c.strip()][:6]
        today = dt_util.now().date()
        tomorrow = today + timedelta(days=1)
        out: dict[str, Any] = {"сьогодні": uk_date(today, True)}
        # 08.11: без дати НБУ віддає курс, що діє НАЙБЛИЖЧОЇ дати (після ~15:30 — завтрашній), і модель казала «сьогодні,
        # 9 листопада» — тому запит саме на сьогодні, а завтрашній — окремо й підписано
        for day, label in ((today, "НБУ, офіційний на сьогодні (%s)" % uk_date(today)), (tomorrow, "НБУ на завтра (%s), уже оприлюднено" % uk_date(tomorrow))):
            try:
                nbu = await _get(hass, "https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?json&date=%s" % day.strftime("%Y%m%d"))
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
                LOGGER.warning("курси НБУ: %s", err.__class__.__name__)
                continue
            rates = {CURRENCY.get(x["cc"], x["cc"]): _uah(x["rate"]) for x in nbu or [] if x.get("cc") in want and x.get("exchangedate") == day.strftime("%d.%m.%Y")}
            if rates:
                out[label] = rates
        try:
            pb = await _get(hass, "https://api.privatbank.ua/p24api/pubinfo?exchange&coursid=5")
            out["ПриватБанк, готівка: купівля і продаж"] = {CURRENCY.get(x["ccy"], x["ccy"]): "купівля %s, продаж %s" % (_uah(x["buy"]), _uah(x["sale"]))
                                                          for x in pb if x.get("ccy") in want}
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError) as err:
            LOGGER.warning("курси ПриватБанку: %s", err.__class__.__name__)
        return llm.ToolResult(data=out) if len(out) > 1 else _err("курси зараз недоступні")


class NewsTool(llm.Tool):
    name = "news"
    description = "Свіжі новини українською (Google News): заголовки з джерелом і часом. Запит — тема або місто."
    parameters = probatio.Schema({probatio.Required("query", description="тема новин, напр. «Дніпро», «енергетика»"): str})
    annotations = RO
    integration = DOMAIN

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        q = str(tool_input.tool_args.get("query") or "Україна").strip()
        try:
            t = await _get(hass, "https://news.google.com/rss/search?q=%s+when:2d&hl=uk&gl=UA&ceid=UA:uk" % quote(q), as_json=False)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            return _err("новини зараз недоступні (%s)" % err.__class__.__name__)
        items = []
        for title, date in re.findall(r"<item>.*?<title>(.*?)</title>.*?<pubDate>(.*?)</pubDate>", t, re.S)[:7]:
            title = html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", title)).strip()
            try:
                t0 = dt_util.as_local(parsedate_to_datetime(date))   # «Sun, 08 Nov 2026 10:52:00 GMT»
                when = uk_date(t0) + ", " + t0.strftime("%H:%M")
            except (TypeError, ValueError, IndexError):
                when = date[:22]
            items.append("%s (%s)" % (title, when))
        return llm.ToolResult(data={"сьогодні": uk_date(dt_util.now().date(), True), "новини": items}) if items else _err("новин за запитом не знайдено")


class WeatherCityTool(llm.Tool):
    name = "weather_city"
    description = "Погода зараз і на 3 дні в будь-якому місті світу (Open-Meteo). Для Дніпра дані вже є в підказці."
    parameters = probatio.Schema({probatio.Required("city", description="назва міста"): str})
    annotations = RO
    integration = DOMAIN

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        city = str(tool_input.tool_args.get("city") or "").strip()
        if not city:
            return _err("не вказано місто")
        try:
            g = await _get(hass, "https://geocoding-api.open-meteo.com/v1/search?name=%s&count=1&language=uk" % quote(city))
            loc = (g.get("results") or [None])[0]
            if not loc:
                return _err("місто «%s» не знайдено" % city)
            f = await _get(hass, "https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&current=temperature_2m,weather_code,"
                                 "wind_speed_10m&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code&timezone=auto"
                                 "&forecast_days=3&wind_speed_unit=ms" % (loc["latitude"], loc["longitude"]))
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError) as err:
            return _err("погода зараз недоступна (%s)" % err.__class__.__name__)
        c, d = f.get("current", {}), f.get("daily", {})
        days = []
        for i, day in enumerate(d.get("time", [])[:3]):
            # 08.11 23:35: «опадів нуль міліметрів» (модель переказувала «опади 0 мм») — нуль кажемо «без опадів»
            pr = d["precipitation_sum"][i] or 0
            rain = "без опадів" if pr < 0.1 else "опади %s мм" % str(round(pr, 1)).replace(".", ",")
            days.append("%s: %s, від %s до %s °C, %s" % (uk_date(dt_util.parse_date(day), True), WMO.get(d["weather_code"][i], "?"), round(d["temperature_2m_min"][i]),
                                                       round(d["temperature_2m_max"][i]), rain))
        return llm.ToolResult(data={"місто": "%s (%s)" % (loc.get("name"), loc.get("country", "")),
                                    "зараз": "%s °C, %s, вітер %s м/с" % (round(c.get("temperature_2m", 0)), WMO.get(c.get("weather_code"), "?"),
                                                                       c.get("wind_speed_10m")),
                                    "дні": days})


class WebSearchTool(llm.Tool):
    name = "web_search"
    description = ("Пошук в інтернеті (DuckDuckGo): ціни, розклад, події, факти, яких ти не знаєш напевно. Повертає назви, "
                   "уривки й сайти перших результатів. Запит — коротко, ключовими словами, з містом/датою, якщо важливо.")
    parameters = probatio.Schema({probatio.Required("query", description="пошуковий запит"): str})
    annotations = RO
    integration = DOMAIN

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        q = str(tool_input.tool_args.get("query") or "").strip()
        if not q:
            return _err("порожній запит")
        # 08.11: без фільтра свіжості DuckDuckGo віддав січневу статтю («світло до 21:00 8 січня»), і модель назвала її
        # сьогоднішньою — тому спершу лише за останній тиждень
        res: list[dict[str, str]] = []
        fresh = True
        for df in ("w", ""):
            try:
                t = await _get(hass, "https://html.duckduckgo.com/html/?q=%s&kl=ua-uk%s" % (quote(q), ("&df=" + df) if df else ""), as_json=False)
            except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                return _err("пошук зараз недоступний (%s)" % err.__class__.__name__)
            if "anomaly" in t[:5000].lower():
                return _err("пошук тимчасово відмовив")
            for href, title, snip in re.findall(
                    r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>.*?class="result__snippet"[^>]*>(.*?)</a>', t, re.S)[:6]:
                url = parse_qs(urlparse(html.unescape(href)).query).get("uddg", [href])[0]
                site = urlparse(url).netloc.replace("www.", "")
                clean = lambda x: html.unescape(re.sub(r"<[^>]+>", "", x)).strip()
                res.append({"сайт": site, "назва": clean(title)[:120], "уривок": clean(snip)[:300]})
            if res:
                fresh = df == "w"
                break
        if not res:
            return _err("нічого не знайдено")
        data: dict[str, Any] = {"сьогодні": uk_date(dt_util.now().date(), True), "запит": q,
                                "свіжість": "за останній тиждень" if fresh else "БЕЗ фільтра свіжості — перевір дату в тексті, старе не видавай за сьогоднішнє",
                                "результати": res}
        return llm.ToolResult(data=data)


# 09.11 (власник: «помощник не может указать адреса мест по запросу… meest пошта определяет как мистпошта и не находит
# адрес»): місця й адреси — пошук OpenStreetMap (Nominatim: 0,2–1,2 с, адреса одразу в результаті). Overpass не беру:
# публічний сервер 09.11 був «at capacity» (502), а пошук за назвою по місту — 40 с. Спершу — у районі дому (межі округлено
# до ~2 км, точні координати дому назовні не йдуть), далі — по всьому Дніпру; відстань рахується тут. Правило Nominatim —
# не частіше запиту на секунду. Спотворені голосом назви брендів («мистпошта», «Mistexpress») зводяться до справжніх.
CITY_BOX = (34.80, 48.60, 35.20, 48.33)   # Дніпро: захід, північ, схід, південь (viewbox Nominatim)
_NOM_LOCK = asyncio.Lock()
_NOM_LAST = [0.0]
# (як могли почути, як шукати — варіанти назви, як назвати)
BRANDS = [
    # «мистпошта», «Mistexpress», «Мишст» (Groq 09.11), «міст експрес»; не «место», не «містечко»
    (r"m[ie]e?st|меест|мисть|м[іиє]ш?ст\s*(пошт|почт|експрес|экспресс|express)|(^|\W)м[іиє]ш?ст(\W|$)",
     ["Meest Express", "Міст Експрес", "Meest"], "Meest (Міст Експрес)"),
    (r"нов[аоуі]\s*(пошт|почт)|nova\s*posh", ["Нова пошта"], "Нова пошта"),
    (r"укрпошт|укрпочт|ukrposh", ["Укрпошта"], "Укрпошта"),
    (r"(^|\W)атб(\W|$)|(^|\W)atb(\W|$)", ["АТБ"], "АТБ"),
    (r"сільпо|сильпо|silpo", ["Сільпо"], "Сільпо"),
    (r"варус|varus", ["Varus"], "Varus"),
    (r"епіцентр|эпицентр|epicentr", ["Епіцентр"], "Епіцентр"),
    (r"приват|privat", ["ПриватБанк"], "ПриватБанк"),
    (r"ощад|oschad", ["Ощадбанк"], "Ощадбанк"),
    (r"(^|\W)окко|okko", ["ОККО"], "ОККО"),
    (r"(^|\W)wog|(^|\W)вог(\W|$)", ["WOG"], "WOG"),
]
# вид місця → слово для пошуку (Nominatim розуміє «аптека», «банкомат»…)
CATS = [
    (r"поштомат|почтомат|parcel", "поштомат"),
    (r"аптек|pharm", "аптека"),
    (r"банкомат|atm", "банкомат"),
    (r"заправк|азс|fuel|бензин", "АЗС"),
    (r"супермаркет|продукт", "супермаркет"),
    (r"лікарн|больниц|hospital", "лікарня"),
    (r"поліклінік|поликлиник|амбулатор", "поліклініка"),
    (r"кафе|кав'?ярн|кофейн|cafe", "кафе"),
    (r"ресторан|restaurant", "ресторан"),
    (r"(^|\W)банк(\W|$)|bank", "банк"),
    (r"шиномонтаж|автосервіс|автосервис|(^|\W)сто(\W|$)", "СТО"),
    (r"ветеринар|ветклінік", "ветеринарна клініка"),
    (r"церкв|храм|собор", "церква"),
    (r"пошт|почт|відділен|отделени|посилк|посылк", "пошта"),
]
_FILLER = re.compile(r"(?i)\b(де|где|знаходиться|находится|найближч\w*|ближайш\w*|адрес\w*|скажи|підкажи|подскажи|"
                     r"будь|ласка|пожалуйста|мені|мне|у|в|на|поруч|рядом|біля|возле|відділення|отделение|отделения|"
                     r"дніпр\w*|днепр\w*)\b")


def _dist_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    import math
    p = math.pi / 180
    a = 0.5 - math.cos((lat2 - lat1) * p) / 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * (1 - math.cos((lon2 - lon1) * p)) / 2
    return 12742 * math.asin(math.sqrt(a))


def _fmt_km(d: float) -> str:
    return "%d м" % (round(d * 1000 / 10) * 10) if d < 1 else ("%.1f км" % d).replace(".", ",")


async def _nominatim(hass: HomeAssistant, q: str, box: tuple) -> list[dict[str, Any]]:
    import time as _t
    async with _NOM_LOCK:
        wait = 1.1 - (_t.monotonic() - _NOM_LAST[0])
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            url = ("https://nominatim.openstreetmap.org/search?format=jsonv2&addressdetails=1&limit=40&countrycodes=ua"
                   "&bounded=1&accept-language=uk&viewbox=%.4f,%.4f,%.4f,%.4f&q=%s" % (box + (quote(q),)))
            return await _get(hass, url) or []
        finally:
            _NOM_LAST[0] = _t.monotonic()


class PlacesTool(llm.Tool):
    name = "places"
    description = ("Найближчі до дому місця в Дніпрі з адресами (OpenStreetMap): відділення пошти (Нова пошта, Укрпошта, "
                   "Meest), поштомати, аптеки, банкомати, банки, магазини (АТБ, Сільпо…), АЗС, лікарні, кафе тощо. "
                   "Запит — назва чи вид місця як почуто («мистпошта» = Meest — інструмент сам виправить назву).")
    parameters = probatio.Schema({probatio.Required("query", description="що шукати: бренд або вид місця"): str,
                                  probatio.Optional("count", description="скільки найближчих (1–5)"): int})
    annotations = RO
    integration = DOMAIN

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        q = str(tool_input.tool_args.get("query") or "").strip()
        if not q:
            return _err("порожній запит")
        try:
            n = max(1, min(5, int(tool_input.tool_args.get("count") or 3)))
        except (TypeError, ValueError):
            n = 3
        low = q.lower().replace("’", "'").replace("ʼ", "'")
        brand = next(((variants, lbl) for hear, variants, lbl in BRANDS if re.search(hear, low)), None)
        cat = next((word for hear, word in CATS if re.search(hear, low)), None)
        if brand:
            # «поштомат нової пошти» — разом з видом; «відділення Meest» — лише назва (вид «пошта» звузив би до одного)
            queries = [(v + " " + cat) if cat in ("поштомат", "банкомат") else v for v in brand[0]]
        elif cat:
            queries = [cat]
        else:
            core = re.sub(r"\s+", " ", _FILLER.sub(" ", low)).strip(" ,.?!")
            if len(core) < 2:
                return _err("не зрозумів, що шукати")
            queries = [core]
        home = (hass.config.latitude, hass.config.longitude)
        g = 0.02   # район дому: межі, округлені до ~2 км
        la, lo = round(home[0] / g) * g, round(home[1] / g) * g
        near = (lo - 0.06, la + 0.04, lo + 0.06, la - 0.04)
        seen: dict[Any, tuple] = {}
        try:
            for box in (near, CITY_BOX):
                for qq in queries:
                    for x in await _nominatim(hass, qq, box):
                        key = (x.get("osm_type"), x.get("osm_id"))
                        if key in seen or x.get("lat") is None:
                            continue
                        seen[key] = (_dist_km(home[0], home[1], float(x["lat"]), float(x["lon"])), x)
                if len(seen) >= n:
                    break
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            if not seen:
                return _err("карта зараз недоступна (%s) — спробуй web_search" % err.__class__.__name__)
        if not seen:
            return _err("у даних OpenStreetMap у Дніпрі нічого не знайшлось — спробуй web_search (назва + Дніпро)")
        res = []
        for d, x in sorted(seen.values(), key=lambda v: v[0])[:n]:
            a = x.get("address") or {}
            road = a.get("road") or a.get("pedestrian") or a.get("square") or ""
            addr = ("%s, %s" % (road, a["house_number"])) if road and a.get("house_number") else road
            area = a.get("suburb") or a.get("city_district") or ""
            item = {"назва": x.get("name") or (x.get("display_name") or "").split(",")[0],
                    "адреса": (addr + (" (" + area + ")" if area else "")) if addr else (area or "адреси в даних немає"),
                    "відстань від дому": _fmt_km(d)}
            res.append(item)
        what = brand[1] if brand else (cat or q)
        return llm.ToolResult(data={"шукали": what, "найближчі (за прямою від дому)": res,
                                    "примітка": "OpenStreetMap — даних може бракувати (Meest там відмічено лише частково); "
                                                "якщо потрібного нема, скажи про це й спробуй web_search"})


class HomeCommandTool(llm.Tool):
    """10.11 (Т85, власник: «максимально все возможные команды для ассистента и отработка их в случае отсутствия команды»):
    фраза не збіглась із командою дому дослівно (інший порядок слів, «в ждущем режиме», зайві слова) — модель переказує її
    коротко, як у каталозі, і виконує тут: локальний розбір HA, спершу як є, далі транслітерацією (як _try_local_translit)."""
    name = "home_command"
    description = ("Виконати команду дому: панель (яскравість, пригашений екран, гучність, нічний режим, заставка, звук дотиків), "
                   "світло в коридорі, телевізор, таймер, нагадування, звук і світлодіод сповіщень за видами, стан дому. Передай "
                   "КОРОТКУ команду російською, як її сказала б людина: «яркость экрана 50 процентов», «яркость ждущего режима 30 "
                   "процентов», «громкость 40 процентов», «выключи озвучку тревог», «включи светодиод для батареи», «таймер на 5 "
                   "минут», «выключи свет в коридоре», «выключи звук», «включи ночной режим». Відповідь — що сказав дім; «не "
                   "розпізнано» — спробуй інше коротке формулювання (не більше 2 разів), інакше підкажи, як сказати.")
    parameters = probatio.Schema({probatio.Required("command", description="коротка команда російською"): str})
    integration = DOMAIN

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        from homeassistant.components import conversation  # noqa: PLC0415 — лише тут, щоб не зациклити імпорт
        from homeassistant.helpers import intent  # noqa: PLC0415
        from .conversation import _TR  # noqa: PLC0415
        text = str(tool_input.tool_args.get("command") or "").strip()
        if not text:
            return _err("порожня команда")
        tries = [text]
        tr = "".join(_TR.get(ch, ch) for ch in text.lower())
        if tr != text.lower():
            tries.append(tr)
        for t in tries:
            try:
                res = await conversation.async_converse(hass, t, None, llm_context.context, language="ru",
                                                        agent_id="conversation.home_assistant", device_id=llm_context.device_id)
            except Exception as err:  # noqa: BLE001
                return _err("помилка виконання: %s" % err)
            if res.response.response_type != intent.IntentResponseType.ERROR:
                sp = ((res.response.speech or {}).get("plain") or {}).get("speech", "")
                LOGGER.info("home_command: «%s» → виконано («%s»)", text, t)
                return llm.ToolResult(data={"виконано": t, "відповідь дому": sp or "(виконано мовчки)"})
        LOGGER.info("home_command: «%s» — не розпізнано", text)
        return _err("не розпізнано: «%s»" % text)


class WebAPI(llm.API):
    """Набір інструментів «Інтернет»."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass=hass, id=API_ID, name="Internet")
        self.entry = entry

    async def async_get_api_instance(self, llm_context: llm.LLMContext) -> llm.APIInstance:
        now = dt_util.now()
        return llm.APIInstance(
            api=self,
            api_prompt=("Свіжі дані з інтернету: курси — exchange_rates, новини — news, погода в інших містах — weather_city, "
                        "адреси й найближчі місця в Дніпрі (пошта, аптеки, банкомати, магазини, АЗС) — places, "
                        "решта — web_search. Команди дому (панель, світло, звук, таймер, сповіщення), сформульовані "
                        "не так, як у каталозі, — home_command з короткою командою. Сьогодні %s. Відповідай за знайденим коротко; дату в знайденому звіряй із сьогоднішньою — "
                        "старе (інший місяць чи рік) не видавай за нинішнє; що не знайшлось — так і скажи." % uk_date(now.date(), True)),
            llm_context=llm_context,
            tools=[ExchangeRatesTool(), NewsTool(), WeatherCityTool(), PlacesTool(), WebSearchTool(), HomeCommandTool()],
        )
