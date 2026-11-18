"""Запит до OpenAI-сумісного сервісу з ланцюжком «сервіс з ключем → безкоштовний»."""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .speak import to_speech
from .const import (
    CONF_API_KEY,
    CONF_FALLBACK_FREE,
    CONF_MAX_TOKENS,
    CONF_MODEL,
    CONF_PROVIDER,
    CONF_TEMPERATURE,
    CONF_TIMEOUT,
    CONF_URL,
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    DEFAULT_TIMEOUT,
    FREE,
    LOGGER,
    PROVIDERS,
)


class AssistantError(Exception):
    """Помилка, яку можна сказати людині (текст — українською)."""


@dataclass
class Endpoint:
    name: str
    url: str
    model: str
    key: str | None
    tokens_param: str = "max_tokens"
    free: bool = False


# безкоштовний рівень Pollinations: одна відповідь на 45 с з адреси — пам'ятаємо, коли можна знову
_free_next_ok: float = 0.0


# запасні моделі Groq з окремими лімітами (уміють інструменти) — у порядку переваги; які з них справді є, Groq каже сам
# (GET /models, раз за запуск; 08.11 23:58: llama-4-scout і llama-3.3-70b уже прибрано — «model does not exist»)
GROQ_FALLBACK_MODELS = ["openai/gpt-oss-20b", "qwen/qwen3.8-27b", "moonshotai/kimi-k2-instruct-0905", "moonshotai/kimi-k2-instruct", "qwen/qwen3-32b",
                        "meta-llama/llama-4-maverick-17b-128e-instruct", "meta-llama/llama-4-scout-17b-16e-instruct", "llama-3.3-70b-versatile"]
_groq_models: set[str] | None = None


async def _groq_available(hass: HomeAssistant, url: str, key: str) -> set[str] | None:
    """Моделі, які Groq зараз дає цьому ключу (кеш на час роботи HA); None — не вдалося дізнатись."""
    global _groq_models
    if _groq_models is not None:
        return _groq_models
    base = url.split("/chat/completions")[0]
    try:
        async with async_get_clientsession(hass).get(base + "/models", headers={"Authorization": "Bearer " + key},
                                                     timeout=aiohttp.ClientTimeout(total=4)) as r:
            if r.status != 200:
                return None
            data = await r.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return None
    _groq_models = {m.get("id") for m in (data or {}).get("data", []) if m.get("id") and m.get("active", True) is not False}
    LOGGER.info("Groq: доступні моделі: %s", ", ".join(sorted(_groq_models)))
    return _groq_models


def endpoints(opts: dict[str, Any]) -> list[Endpoint]:
    """Ланцюжок сервісів у порядку спроб."""
    prov = opts.get(CONF_PROVIDER, FREE)
    p = PROVIDERS.get(prov, PROVIDERS[FREE])
    key = (opts.get(CONF_API_KEY) or "").strip() or None
    out: list[Endpoint] = []
    if prov != FREE and (key or not p.get("key")):
        url = (opts.get(CONF_URL) or "").strip() or p["url"]
        if prov == "custom" and url and not url.rstrip("/").endswith("completions"):
            url = url.rstrip("/") + "/chat/completions"
        model = (opts.get(CONF_MODEL) or "").strip() or p["model"]
        if url and model:
            out.append(Endpoint(prov, url, model, key, p.get("tokens_param", "max_tokens"), free=False))
            # 08.11 23:55: ліміт безкоштовного Groq — 8 тис. токенів/хв на МОДЕЛЬ; два-три питання за хвилину давали 429, і
            # помічник чекав до 12 с (замір: відповідь 12,3 с). Інші моделі Groq мають окремі ліміти — на 429 одразу до них
            if prov == "groq":
                for fb in GROQ_FALLBACK_MODELS:
                    if fb != model:
                        out.append(Endpoint(prov, url, fb, key, p.get("tokens_param", "max_tokens"), free=False))
    if prov == FREE or opts.get(CONF_FALLBACK_FREE, True) or not out:
        f = PROVIDERS[FREE]
        model = (opts.get(CONF_MODEL) or "").strip() if prov == FREE else ""
        out.append(Endpoint(FREE, f["url"], model or f["model"], None, free=True))
    return out


def _retry_after(text: str) -> int | None:
    """Через скільки секунд можна знову: Pollinations — «Retry after 33s», Groq — «Please try again in 6.35s» / «in 1m2.5s»."""
    m = re.search(r"[Rr]etry after (\d+)\s*s", text)
    if m:
        return int(m.group(1))
    m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", text)
    if m:
        return int((int(m.group(1) or 0) * 60) + float(m.group(2)) + 0.999)
    return None


def _fix_tool_call(text: str, tools: list[dict] | None) -> dict | None:
    """Groq 400 «tool_use_failed» (08.11 20:55: модель викликала «light__HassLightSet», а інструмент зветься «HassLightSet»):
    з failed_generation дістати виклик і, якщо ім'я впізнається серед справжніх інструментів (точно, після «…__», без
    регістру), — повернути його як звичайну відповідь моделі з tool_calls. Не впізнається — None."""
    import json as _json

    if not tools:
        return None
    try:
        err = (_json.loads(text) or {}).get("error") or {}
    except ValueError:
        return None
    if err.get("code") != "tool_use_failed":
        return None
    gen = err.get("failed_generation") or ""
    names = {(t.get("function") or {}).get("name", ""): 1 for t in tools}
    lower = {n.lower(): n for n in names if n}
    found: list[tuple[str, Any]] = []
    try:
        obj = _json.loads(gen)
        for o in obj if isinstance(obj, list) else [obj]:
            if isinstance(o, dict) and o.get("name"):
                found.append((o["name"], o.get("arguments", o.get("parameters", {}))))
    except ValueError:
        for m in re.finditer(r"<function=([\w.\-]+)[^>]*>\s*(\{.*?\})\s*</function>", gen, re.S):
            found.append((m.group(1), m.group(2)))
    calls = []
    for i, (name, args) in enumerate(found):
        real = name if name in names else lower.get(name.lower())
        if real is None:
            # HA 2026.10 дає інструментам простір імен: «assist__light__HassLightSet»; модель пише «light__HassLightSet»,
            # «HassLightSet» чи «functions.HassLightSet» — шукаємо справжнє ім'я з тим самим закінченням (лише якщо воно одне)
            tail = re.split(r"__|\.|:", name)[-1].lower()
            short = re.sub(r"^(functions?|tools?)[.:]", "", name).lower()
            cand = [n for n in names if n and (n.lower().endswith("__" + short) or re.split(r"__", n)[-1].lower() == tail)]
            real = cand[0] if len(cand) == 1 else None
        if real is None:
            return None
        if not isinstance(args, str):
            args = _json.dumps(args or {}, ensure_ascii=False)
        calls.append({"id": "call_fix_%d_%d" % (int(time.time()), i), "type": "function", "function": {"name": real, "arguments": args}})
    if not calls:
        return None
    LOGGER.info("виклик інструмента виправлено: %s → %s", [f[0] for f in found], [c["function"]["name"] for c in calls])
    return {"role": "assistant", "content": "", "tool_calls": calls}


async def complete(hass: HomeAssistant, opts: dict[str, Any], messages: list[dict], tools: list[dict] | None) -> tuple[dict, str]:
    """Відповідь моделі (message з choices[0]) і назва сервісу, що відповів."""
    global _free_next_ok
    session = async_get_clientsession(hass)
    timeout = aiohttp.ClientTimeout(total=float(opts.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)))
    errors: list[str] = []
    eps = endpoints(opts)
    # запасні моделі Groq — лише ті, що є (інакше кожна відсутня — зайвий запит і помилка)
    gk = next((e for e in eps if e.name == "groq" and e.key), None)
    if gk is not None and sum(1 for e in eps if e.name == "groq") > 1:
        have = await _groq_available(hass, gk.url, gk.key)
        if have:
            first = True
            kept = []
            for e in eps:
                if e.name != "groq":
                    kept.append(e)
                elif first or e.model in have:
                    kept.append(e)
                first = first and e.name != "groq"
            eps = kept
    for n_ep, ep in enumerate(eps):
        more_keyed = any(not e.free for e in eps[n_ep + 1:])
        body: dict[str, Any] = {"model": ep.model, "messages": messages}
        body[ep.tokens_param] = int(opts.get(CONF_MAX_TOKENS, DEFAULT_MAX_TOKENS))
        if ep.tokens_param == "max_tokens":
            body["temperature"] = float(opts.get(CONF_TEMPERATURE, DEFAULT_TEMPERATURE))
        if tools:
            body["tools"] = tools
        if ep.free:
            body["reasoning_effort"] = "low"   # GPT-OSS міркує перед відповіддю: «low» — ~4 с замість ~7
            body["referrer"] = "home-assistant-online-assistant"
        headers = {"Content-Type": "application/json"}
        if ep.key:
            headers["Authorization"] = "Bearer " + ep.key
        if ep.name == "openrouter":
            headers["X-Title"] = "Home Assistant"
        for attempt in range(2):
            if ep.free:
                wait = _free_next_ok - time.monotonic()
                if wait > 0:
                    # до 25 с — дочекатись (на панелі тим часом «думаю»), довше — чесно сказати, коли можна знову
                    if wait > 25:
                        errors.append("free:wait%d" % int(wait))
                        break
                    await asyncio.sleep(wait)
            t0 = time.monotonic()
            try:
                async with session.post(ep.url, json=body, headers=headers, timeout=timeout) as r:
                    text = await r.text()
                    status = r.status
            except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                LOGGER.warning("%s: немає відповіді (%s)", ep.name, err.__class__.__name__)
                errors.append("%s:%s" % (ep.name, err.__class__.__name__))
                break
            if ep.free:
                _free_next_ok = time.monotonic() + 46
            if status in (402, 429):
                ra = _retry_after(text)
                if ep.free and ra is not None:
                    _free_next_ok = time.monotonic() + ra + 1
                LOGGER.info("%s (%s): обмеження частоти (%d), повтор через %s с%s", ep.name, ep.model, status, ra,
                            " — спершу інша модель" if more_keyed else "")
                if attempt == 0 and ra is not None and ra <= (25 if ep.free else 12) and not more_keyed:
                    await asyncio.sleep(ra + 1)
                    continue
                errors.append("%s/%s:limit%s" % (ep.name, ep.model.split("/")[-1], "" if ra is None else ra))
                break
            if status == 400 and tools and "tool_use_failed" in text:
                fixed = _fix_tool_call(text, tools)
                if fixed is not None:
                    return fixed, ep.name
                if attempt == 0:
                    # ім'я не впізнали — ще раз, з переліком справжніх назв (раз; далі — наступний сервіс)
                    names = ", ".join((t.get("function") or {}).get("name", "") for t in tools)
                    body = dict(body)
                    body["messages"] = list(messages) + [{"role": "system", "content":
                        "Попередній виклик інструмента мав неіснуючу назву. Викликай інструменти лише з цими назвами, точно: "
                        + names + ". Або відповідай текстом."}]
                    LOGGER.info("%s: неіснуючий інструмент — повтор з переліком назв", ep.name)
                    continue
            if status in (400, 404) and "model" in text.lower() and ("not exist" in text.lower() or "decommission" in text.lower() or "not found" in text.lower()):
                LOGGER.info("%s: моделі %s немає — далі", ep.name, ep.model)
                errors.append("%s/%s:nomodel" % (ep.name, ep.model.split("/")[-1]))
                break
            if status >= 400:
                LOGGER.warning("%s (%s): відповідь %d: %s", ep.name, ep.model, status, text[:300])
                errors.append("%s:%d" % (ep.name, status))
                break
            try:
                import json as _json

                data = _json.loads(text)
                msg = data["choices"][0]["message"] or {}
            except (ValueError, KeyError, IndexError, TypeError):
                LOGGER.warning("%s: незрозуміла відповідь: %s", ep.name, text[:300])
                errors.append("%s:bad" % ep.name)
                break
            LOGGER.debug("%s (%s): %.1f с, токенів %s", ep.name, ep.model, time.monotonic() - t0, (data.get("usage") or {}).get("prompt_tokens"))
            return msg, ep.name
    LOGGER.warning("жоден сервіс не відповів: %s", ", ".join(errors))
    waits = [e for e in errors if e.startswith("free:wait") or e.startswith("free:limit")]
    if waits:
        n = re.findall(r"\d+", waits[-1])
        sec = int(n[0]) if n else 45
        keyed = any(e.startswith("groq") or ":limit" in e for e in errors if not e.startswith("free"))
        raise AssistantError(
            ("Онлайн-помічник вичерпав ліміт запитів на зараз. Спитайте ще раз за %d %s — або скажіть команду дому." if keyed
             else "Безкоштовний онлайн-помічник відповідає раз на сорок п'ять секунд. Спитайте ще раз за %d %s.")
            % (sec, _seconds(sec))
        )
    raise AssistantError("Онлайн-помічник зараз недоступний: немає відповіді від сервісу. Спробуйте трохи згодом.")


def _seconds(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return "секунду"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "секунди"
    return "секунд"


_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F900-\U0001F9FF\U00002B00-\U00002BFF️‍]+"
)


# Узгодження роду, яке модель плутає (08.11 22:10: «не зовсім зрозуміла ваша питання»): присвійний/вказівний займенник
# жіночого роду перед іменником середнього роду на -ння/-ття → середній рід.
_NEUTER = r"(питання|запитання|прохання|повідомлення|завдання|рішення|бажання|зауваження|звернення|значення|налаштування|життя|свято|місто|слово)"
_FEM2NEU = {"ваша": "ваше", "твоя": "твоє", "моя": "моє", "наша": "наше", "своя": "своє", "ця": "це", "така": "таке", "яка": "яке"}   # «та» — ще й сполучник «і»: не чіпаємо
_AGREE = re.compile(r"\b(" + "|".join(_FEM2NEU) + r")(\s+)" + _NEUTER + r"\b", re.I)


def _grammar(t: str) -> str:
    def fix(m: re.Match) -> str:
        w = m.group(1)
        n = _FEM2NEU[w.lower()]
        n = n.capitalize() if w[:1].isupper() else n
        return n + m.group(2) + m.group(3)
    return _AGREE.sub(fix, t)


def for_text(text: str | None, max_chars: int = 3500) -> str:
    """Відповідь для чату (Telegram, 08.11): цифри лишаються цифрами, лише прибрати розмітку, яку чат показав би зірочками."""
    if not text:
        return ""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)
    t = t.replace("**", "").replace("__", "").replace("`", "")
    # 11.11 (власник: «список не имеет разделений между пунктами»): кожен рядок (пункт переліку) — через порожній рядок
    t = re.sub(r"[ \t]+\n", "\n", t)
    t = re.sub(r"\n\s*\n+", "\n", t.strip()).replace("\n", "\n\n")
    t = _grammar(t)
    return t if len(t) <= max_chars else t[:max_chars].rstrip() + "…"


def for_voice(text: str | None, max_chars: int) -> str:
    """Відповідь для озвучки: без розмітки, емодзі, посилань; не довша за max_chars (по межі речення)."""
    if not text:
        return ""
    t = text
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"\[([^\]]+)\]\((?:https?://)[^)]+\)", r"\1", t)     # [текст](посилання) → текст
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)               # заголовки
    t = re.sub(r"^\s*[-*•]\s+", "", t, flags=re.M)                     # маркери списків
    t = re.sub(r"^\s*(\d+)[.)]\s+", r"\1) ", t, flags=re.M)
    t = t.replace("**", "").replace("__", "").replace("`", "")
    t = re.sub(r"(?<!\w)[*_](\S[^*_]*?)[*_](?!\w)", r"\1", t)
    t = _EMOJI.sub("", t)
    # рядки (заголовки, пункти) — окремими реченнями
    lines = [ln.strip() for ln in t.split("\n") if ln.strip()]
    t = " ".join(ln if ln[-1] in ".!?…:;," else ln + "." for ln in lines)
    t = re.sub(r"\s+([.,!?:;…])", r"\1", t)
    t = re.sub(r"[:;,]\s*$", ".", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    t = to_speech(_grammar(t))   # одиниці словами, 1 і 2 перед годиною/хвилиною — у жіночому роді (speak.py)
    if len(t) > max_chars:
        cut = t[:max_chars]
        p = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "), cut.rfind("… "))
        t = cut[: p + 1] if p > max_chars // 3 else cut.rstrip() + "…"
    return t
