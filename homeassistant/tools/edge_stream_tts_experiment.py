"""Голос Edge потоком (08.11, власник: «без тормозов и затыков»).

Замір 08.11 23:58 (нова фраза «Температура в кімнаті N градусів», Поліна): Microsoft віддає перший звук за 1,1–1,6 с, а через
інтеграцію edge_tts (HACS) перший байт приходить за 1,7–2,3 с — вона збирає звук речення ЦІЛКОМ і лише тоді віддає. Тут —
той самий голос і той самий сервіс, але кожен шматок звуку йде на панель одразу, як прийшов від Microsoft, і весь текст —
одним запитом (без поділу на речення: інтонація цілісна, перший звук — так само за ~1 с для будь-якої довжини).
"""

from __future__ import annotations

import time
from collections.abc import AsyncGenerator
from typing import Any

from homeassistant.components.tts import TextToSpeechEntity, TtsAudioType, TTSAudioRequest, TTSAudioResponse
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, LOGGER

DEFAULT_VOICE = "uk-UA-PolinaNeural"
LANG_VOICE = {"uk-UA": "uk-UA-PolinaNeural", "uk": "uk-UA-PolinaNeural", "ru-RU": "ru-RU-SvetlanaNeural", "ru": "ru-RU-SvetlanaNeural",
              "en-US": "en-US-AvaNeural", "en": "en-US-AvaNeural"}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([EdgeStreamTTS(entry)])


class EdgeStreamTTS(TextToSpeechEntity):
    """Microsoft Edge (безкоштовні нейроголоси) зі звуком потоком."""

    _attr_has_entity_name = True
    _attr_name = "Голос Edge потоком"

    def __init__(self, entry: ConfigEntry) -> None:
        self.entry = entry
        self._attr_unique_id = entry.entry_id + "_tts_edge_stream"
        self._attr_device_info = dr.DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=entry.title)

    @property
    def default_language(self) -> str:
        return "uk-UA"

    @property
    def supported_languages(self) -> list[str]:
        return list(LANG_VOICE)

    @property
    def supported_options(self) -> list[str]:
        return ["voice", "rate", "pitch", "volume"]

    async def _chunks(self, text: str, language: str, options: dict[str, Any] | None) -> AsyncGenerator[bytes]:
        import edge_tts  # ставить інтеграція edge_tts (HACS); тут — лише використання

        o = options or {}
        voice = o.get("voice") or LANG_VOICE.get(language) or DEFAULT_VOICE
        t0 = time.monotonic()
        first = None
        comm = edge_tts.Communicate(text, voice=voice, rate=o.get("rate", "+0%"), pitch=o.get("pitch", "+0Hz"), volume=o.get("volume", "+0%"))
        try:
            async for ch in comm.stream():
                if ch.get("type") == "audio" and ch.get("data"):
                    if first is None:
                        first = time.monotonic() - t0
                    yield ch["data"]
        except edge_tts.exceptions.NoAudioReceived as err:
            raise HomeAssistantError("Edge: немає звуку для «%s»" % text[:60]) from err
        LOGGER.debug("Edge потоком: перший звук %.2f с, усе %.2f с, %d симв.", first or -1, time.monotonic() - t0, len(text))

    async def async_get_tts_audio(self, message: str, language: str, options: dict[str, Any]) -> TtsAudioType:
        data = b"".join([c async for c in self._chunks(message, language, options)])
        if not data:
            raise HomeAssistantError("Edge: порожній звук")
        return "mp3", data

    async def async_stream_tts_audio(self, request: TTSAudioRequest) -> TTSAudioResponse:
        async def gen() -> AsyncGenerator[bytes]:
            # відповідь команд і онлайн-помічника приходить цілим текстом — синтез одним запитом, звук — шматками одразу
            text = "".join([m async for m in request.message_gen]).strip()
            if text:
                async for c in self._chunks(text, request.language, request.options):
                    yield c
        return TTSAudioResponse("mp3", gen())
