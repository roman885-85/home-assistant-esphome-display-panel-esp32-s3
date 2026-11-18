"""Розмовний агент «Онлайн-помічник»."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncGenerator
from typing import Any, Literal

from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er, intent, llm
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.json import json_dumps

from .abbr import variants as abbr_variants
from .api import AssistantError, complete, for_text, for_voice
from .web import API_ID as WEB_API_ID
from .const import (
    CONF_CONTROL,
    CONF_MAX_CHARS,
    CONF_PROMPT,
    CONF_PROVIDER,
    DEFAULT_MAX_CHARS,
    DEFAULT_PROMPT,
    PROMPT_V1,
    DOMAIN,
    FREE,
    LOGGER,
    MAX_TOOL_ITERATIONS,
    PROVIDERS,
    SILENCE,
)
from .history import note


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([OnlineAssistantEntity(entry)])


_UK_WORDS = re.compile(r"(?i)(?<!\w)(що|чи|яка|який|яке|які|скільки|увімкни|вимкни|зроби|постав|покажи|скажи|котра|надворі|зараз|будь|ласка)(?!\w)")
# українська → запис «як звучить» російськими літерами (tools/mk_voice.py tr())
# 10.11 (Т88, власник: «команды тишины во время оповещения так и не работают»): поки панель говорить оголошення, вона слухає
# без слова-пробудження (датчик «Barge-in» увімкнено) — приймаємо лише фрази тиші, решту мовчки пропускаємо (без моделі:
# інакше кожне оголошення витрачало б квоту Groq на відлуння самої панелі)
_STOP_RE = re.compile(r"(тиш|тихо|замолч|замолк|умолк|заткн|замовк|замовч|помолч|помовч|мовч|молчи|хватит|досить|годі|годи\b|"
                      r"стоп|stop|перестан|прекрат|припин|останов|зупин|достаточно|довольно|не говори|не балакай|відбій|отбой|"
                      r"відміна|отмена|закрийся|закройся)")
_TR = {"и": "ы", "і": "и", "е": "э", "є": "е", "ї": "йи", "щ": "шч", "ґ": "г", "'": "ъ", "’": "ъ", "ʼ": "ъ"}


def _opts(entry: ConfigEntry) -> dict[str, Any]:
    return {**entry.data, **entry.options}


def _prompt(o: dict[str, Any]) -> str:
    """Підказка з налаштувань; якщо там досі стара типова (власник її не правив) — нова типова (08.11 v2)."""
    p = o.get(CONF_PROMPT) or ""
    norm = lambda x: " ".join(x.split())
    if not p.strip() or norm(p) == norm(PROMPT_V1):
        return DEFAULT_PROMPT
    return p


def _trim(messages: list[dict[str, Any]], turns: int = 3) -> list[dict[str, Any]]:
    """Підказка + останні `turns` питань з відповідями (08.11: уся розмова за 5 хв з кожним питанням роздувала запит, а
    безкоштовний Groq пропускає ~8 тис. токенів на хвилину)."""
    users = [i for i, m in enumerate(messages) if m["role"] == "user"]
    if len(users) <= turns:
        return messages
    cut = users[-turns]
    return [m for m in messages[:cut] if m["role"] == "system"] + messages[cut:]


def _format_tool(tool: llm.Tool, custom_serializer: Any) -> dict[str, Any]:
    """Інструмент HA (керування пристроями) → опис функції OpenAI."""
    try:
        import probatio  # HA 2026.x

        schema = probatio.to_openapi(tool.parameters, custom_serializer=custom_serializer, openapi_version="3.1.0")
    except ImportError:  # старіші HA
        from voluptuous_openapi import convert

        schema = convert(tool.parameters, custom_serializer=custom_serializer)
    schema = {k: v for k, v in schema.items() if k not in ("oneOf", "anyOf", "allOf")}
    fn: dict[str, Any] = {"name": tool.name, "parameters": schema}
    if tool.description:
        fn["description"] = tool.description
    return {"type": "function", "function": fn}


_TOOLS_KEEP = ("HassTurnOn", "HassTurnOff", "HassLightSet", "GetLiveContext")


def _wanted(name: str) -> bool:
    """Інструменти для моделі: керування світлом і вимикачами, стан дому, інтернет (web.py)."""
    return name.startswith("internet__") or name.split("__")[-1] in _TOOLS_KEEP


def _honest_result(hass: HomeAssistant, msg: dict[str, Any]) -> dict[str, Any]:
    """HA відповідає «виконано» і для недоступного пристрою (08.11 22:38: «вимкни світло в коридорі» при знеструмленому
    світильнику — success, і модель казала «вимкнено»). Якщо всі цілі-сутності недоступні — повернути моделі помилку."""
    try:
        body = json.loads(msg.get("content") or "{}")
        data = body.get("data") or {}
        # результат інтенту: {"speech", "response_type", "data": {"success": [...], "failed": [...]}} — цілі на рівень глибше
        inner = data.get("data") if isinstance(data.get("data"), dict) else data
        ents = [t.get("id") for t in (inner.get("success") or []) if str(t.get("type", "")).lower().endswith("entity")]
    except (ValueError, AttributeError, TypeError):
        return msg
    if not ents:
        return msg
    dead = [e for e in ents if (st := hass.states.get(e)) is None or st.state in ("unavailable", "unknown")]
    if len(dead) < len(ents):
        return msg
    grid = hass.states.get("binary_sensor.grid_available")
    why = ("не на зв'язку — без світла (електрики) його концентратор не відповідає" if grid is not None and grid.state == "off"
           else "не на зв'язку — концентратор не відповідає")
    names = ", ".join((hass.states.get(e).name if hass.states.get(e) else e) for e in dead)
    return {**msg, "content": json.dumps({"error": "Команду НЕ виконано: пристрій " + why + ": " + names,
                                         "data": {"response_type": "error", "data": {"success": [], "failed": dead}}}, ensure_ascii=False)}


def _to_message(content: conversation.Content) -> dict[str, Any] | None:
    if isinstance(content, conversation.ToolResultContent):
        return {
            "role": "tool",
            "tool_call_id": content.tool_call_id,
            "content": json_dumps({"data": content.result.data, "error": content.result.error}),
        }
    if content.role == "system" and content.content:
        return {"role": "system", "content": content.content}
    if content.role == "user" and content.content:
        return {"role": "user", "content": content.content}
    if content.role == "assistant":
        msg: dict[str, Any] = {"role": "assistant", "content": content.content or ""}
        if isinstance(content, conversation.AssistantContent) and content.tool_calls:
            msg["tool_calls"] = [
                {
                    "type": "function",
                    "id": tc.id,
                    "function": {"name": tc.tool_name, "arguments": json_dumps(tc.tool_args)},
                }
                for tc in content.tool_calls
            ]
        return msg
    return None


# 11.11 (власник про другу людину в боті: «только смотреть и иметь возможность посылать запросы для ответов»): розмова
# «telegram_view_…» (tools/mk_telegram.py для чатів без повного доступу) — лише відповіді: без команд дому (транслітом через
# агента HA), без керування пристроями (Assist API) і без інструмента home_command; модель прямо попереджена.
VIEW_ONLY = ("Цей співрозмовник у чаті має доступ лише на перегляд: відповідай на питання (стан дому нижче, погода, новини, "
             "пошук), але нічим у домі не керуй і не обіцяй керувати; на прохання щось увімкнути, вимкнути чи змінити — коротко "
             "скажи, що керувати домом може лише власник.")


def _view_only(conversation_id: str | None) -> bool:
    return (conversation_id or "").startswith("telegram_view_")


TG_FORMAT = ("Це чат Telegram, відповідь читають з екрана телефона: якщо в ній кілька пунктів (місця, магазини, дні, кроки, "
             "варіанти), пиши кожен пункт окремим рядком, а не одним абзацом через крапки; без розмітки Markdown.")


class OnlineAssistantEntity(conversation.ConversationEntity):
    """Агент розмови на мовній моделі."""

    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, entry: ConfigEntry) -> None:
        self.entry = entry
        o = _opts(entry)
        prov = o.get(CONF_PROVIDER, FREE)
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = dr.DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Онлайн-помічник",
            model=PROVIDERS.get(prov, PROVIDERS[FREE])["label"].split(" (")[0].split(" — ")[0],
            entry_type=dr.DeviceEntryType.SERVICE,
        )
        if o.get(CONF_CONTROL):
            self._attr_supported_features = conversation.ConversationEntityFeature.CONTROL

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
        return MATCH_ALL

    def _barge_on(self, user_input: conversation.ConversationInput) -> bool:
        """Чи слухає зараз саме цей пристрій «тишу» під час оголошення (його binary_sensor …_barge_in увімкнено)."""
        if not user_input.device_id:
            return False
        for ent in er.async_entries_for_device(er.async_get(self.hass), user_input.device_id):
            if ent.domain == "binary_sensor" and ent.entity_id.endswith("_barge_in"):
                st = self.hass.states.get(ent.entity_id)
                return st is not None and st.state == "on"
        return False

    async def _barge(self, user_input: conversation.ConversationInput) -> conversation.ConversationResult | None:
        if not self._barge_on(user_input):
            return None
        t = (user_input.text or "").strip().lower()
        words = set(re.findall(r"\w+", t))
        said = " ".join(st.state for e in ("input_text.last_notification", "input_text.last_answer")
                        if (st := self.hass.states.get(e)) is not None).lower()
        echo = bool(words) and words <= set(re.findall(r"\w+", said))   # відлуння самої панелі: усі слова — з її оголошення
        if t and _STOP_RE.search(t) and not echo:
            self._path = "перехоплення: тиша"
            try:
                res = await conversation.async_converse(self.hass, "тишина", None, user_input.context, language="ru",
                                                        agent_id="conversation.home_assistant", device_id=user_input.device_id)
                return conversation.ConversationResult(response=res.response, conversation_id=user_input.conversation_id)
            except Exception as err:  # noqa: BLE001
                LOGGER.warning("перехоплення: тиша не виконалась: %s", err)
        else:
            self._path = "перехоплення: " + ("відлуння панелі" if echo else "не тиша") + " — пропущено"
        resp = intent.IntentResponse(language=user_input.language)
        resp.async_set_speech("")
        return conversation.ConversationResult(response=resp, conversation_id=user_input.conversation_id)

    async def _try_local_translit(self, user_input: conversation.ConversationInput) -> conversation.ConversationResult | None:
        text = (user_input.text or "").strip()
        if not text:
            return None
        tr = "".join(_TR.get(ch, ch) for ch in text.lower())
        # 09.11 (Р3, tools/intent_probe.py): транслітерацію пробуємо завжди, а не лише з і/ї/є чи словами зі списку
        # _UK_WORDS — «Скасуй таймер», «Як справи вдома» українські, але без таких ознак ішли в модель (секунди, квота,
        # без інтернету — ніяк). Локальний розбір — мілісекунди; якщо від транслітерації текст не змінився — нема чого пробувати.
        if tr == text.lower():
            return None
        try:
            res = await conversation.async_converse(self.hass, tr, None, user_input.context, language="ru",
                                                    agent_id="conversation.home_assistant", device_id=user_input.device_id,
                                                    satellite_id=getattr(user_input, "satellite_id", None))
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("транслітерація: %s", err)
            return None
        if res.response.response_type == intent.IntentResponseType.ERROR:
            return None
        LOGGER.debug("команда дому через транслітерацію: «%s» → «%s»", text, tr)
        return res

    async def _try_local_abbr(self, user_input: conversation.ConversationInput) -> conversation.ConversationResult | None:
        """12.11 (Т107): скорочення й абревіатури («выключи ТВ», «заряд АКБ», «стан ДБЖ», «таймер на 5 мин», а з мови —
        «вимкни тебе» замість «вимкни ТБ») — переписати у слова, які місцеві команди знають (abbr.py), і спробувати ще раз:
        як є й транслітом. Не взялося — далі мовна модель отримає початковий текст."""
        text = (user_input.text or "").strip()
        for cand in abbr_variants(text):
            for t in (cand, "".join(_TR.get(ch, ch) for ch in cand.lower())):
                if t.lower() == text.lower():
                    continue
                try:
                    res = await conversation.async_converse(self.hass, t, None, user_input.context, language="ru",
                                                            agent_id="conversation.home_assistant", device_id=user_input.device_id,
                                                            satellite_id=getattr(user_input, "satellite_id", None))
                except Exception as err:  # noqa: BLE001
                    LOGGER.debug("скорочення: %s", err)
                    continue
                if res.response.response_type != intent.IntentResponseType.ERROR:
                    LOGGER.info("команда дому через скорочення: «%s» → «%s»", text, t)
                    return res
        return None

    async def _async_handle_message(
        self, user_input: conversation.ConversationInput, chat_log: conversation.ChatLog
    ) -> conversation.ConversationResult:
        # 09.11: кожна розмова — в історію голосу (history.py): текст, шлях (транслітом / модель), відповідь
        self._path = "модель"
        res = await self._handle(user_input, chat_log)
        try:
            sp = (res.response.speech or {}).get("plain", {}).get("speech", "")
            await note(self.hass, kind="розмова", text=user_input.text, path=self._path, answer=sp[:400],
                       error=res.response.response_type == intent.IntentResponseType.ERROR)
        except Exception:  # noqa: BLE001
            pass
        return res

    async def _handle(
        self, user_input: conversation.ConversationInput, chat_log: conversation.ChatLog
    ) -> conversation.ConversationResult:
        o = _opts(self.entry)
        # 11.11: маркер розпізнавання «мови не було» (stt.py SILENCE) — порожня відповідь, HA не озвучує нічого
        if (user_input.text or "").strip() == SILENCE:
            self._path = "тиша — без відповіді"
            resp = intent.IntentResponse(language=user_input.language)
            resp.async_set_speech("")
            return conversation.ConversationResult(response=resp, conversation_id=user_input.conversation_id)
        barge = await self._barge(user_input)
        if barge is not None:
            return barge
        # 08.11 23:50: український текст від Groq («увімкни світло») з командами дому не збігається — їх записано
        # російськими літерами «як звучать» (так їх видає Speech-to-Phrase: «увимкны свитло»). Перш ніж кликати модель —
        # той самий текст тим записом через агента HA (як у Telegram, tools/mk_telegram.py).
        viewer = _view_only(user_input.conversation_id)
        local = None if viewer else await self._try_local_translit(user_input)
        if local is not None:
            self._path = "транслітом (місцеві команди)"
            return conversation.ConversationResult(response=local.response, conversation_id=chat_log.conversation_id)
        local = None if viewer else await self._try_local_abbr(user_input)
        if local is not None:
            self._path = "скорочення (місцеві команди)"
            return conversation.ConversationResult(response=local.response, conversation_id=chat_log.conversation_id)
        extra = user_input.extra_system_prompt
        if (user_input.conversation_id or "").startswith("telegram_"):
            # 11.11: у чаті перелік (місця, дні, пункти) — кожен пункт окремим рядком; голосом — як і раніше, реченнями
            extra = ((extra + "\n") if extra else "") + TG_FORMAT
        if viewer:
            extra = ((extra + "\n") if extra else "") + VIEW_ONLY
        try:
            await chat_log.async_provide_llm_data(
                user_input.as_llm_context(DOMAIN),
                # пошук в інтернеті (web.py) — завжди; керування пристроями — якщо увімкнено
                ([llm.LLM_API_ASSIST] if (o.get(CONF_CONTROL) and not viewer) else []) + [WEB_API_ID],
                _prompt(o),
                extra,
            )
        except conversation.ConverseError as err:
            return err.as_conversation_result()

        tools = None
        if chat_log.llm_api:
            # 08.11 22:45: лише потрібні інструменти (було 19: плеєри, таймери, оголошення, дата) — кожен опис займає токени, а
            # безкоштовний Groq пропускає 8 тис. токенів на хвилину: команда (2 запити) впиралась у 429
            tools = [_format_tool(t, chat_log.llm_api.custom_serializer) for t in chat_log.llm_api.tools
                     if _wanted(t.name) and not (viewer and t.name.split("__")[-1] == "home_command")]
        messages = _trim([m for c in chat_log.content if (m := _to_message(c))])
        max_chars = int(o.get(CONF_MAX_CHARS, DEFAULT_MAX_CHARS))
        try:
            for _ in range(MAX_TOOL_ITERATIONS):
                msg, served = await complete(self.hass, o, messages, tools)
                LOGGER.debug("відповів %s", served)
                # Telegram (розмова «telegram_…», 08.11) — текстом для читання: цифри цифрами; голос — для озвучки
                text_chat = (chat_log.conversation_id or "").startswith("telegram_")
                content = for_text(msg.get("content")) if text_chat else for_voice(msg.get("content"), max_chars)
                delta: dict[str, Any] = {"role": "assistant", "content": content}
                calls = []
                for tc in msg.get("tool_calls") or []:
                    if tc.get("type", "function") != "function":
                        continue
                    fn = tc.get("function") or {}
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except ValueError:
                        args = {}
                    calls.append(llm.ToolInput(id=tc.get("id") or fn.get("name", "call"), tool_name=fn.get("name", ""), tool_args=args))
                if calls:
                    delta["tool_calls"] = calls
                    # текст разом із викликом — «вимкнено» ще ДО виконання (і потім задвоювався з підсумковим) — не брати
                    delta["content"] = ""

                async def _gen(d: dict[str, Any] = delta) -> AsyncGenerator[conversation.AssistantContentDeltaDict]:
                    yield d  # type: ignore[misc]

                messages.extend(
                    [(_honest_result(self.hass, m) if m.get("role") == "tool" else m)
                     async for c in chat_log.async_add_delta_content_stream(self.entity_id, _gen()) if (m := _to_message(c))]
                )
                if not chat_log.unresponded_tool_results:
                    break
        except AssistantError as err:
            resp = intent.IntentResponse(language=user_input.language)
            resp.async_set_error(intent.IntentResponseErrorCode.UNKNOWN, str(err))
            return conversation.ConversationResult(response=resp, conversation_id=chat_log.conversation_id)

        result = conversation.async_get_result_from_chat_log(user_input, chat_log)
        # порожня відповідь (модель повернула лише міркування) — сказати чесно, а не мовчати
        speech = (result.response.speech or {}).get("plain", {}).get("speech", "")
        if not speech.strip():
            resp = intent.IntentResponse(language=user_input.language)
            resp.async_set_speech("Вибачте, я не знайшов відповіді. Спробуйте спитати інакше.")
            return conversation.ConversationResult(response=resp, conversation_id=chat_log.conversation_id)
        return result
