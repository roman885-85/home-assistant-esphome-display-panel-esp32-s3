"""Перевірка розпізнавання на записах без перезапусків HA (12.11, Т103).

Власник: «не распознает команды — выключи телевизор, отвечает — телевизор уже включен». У записах конвеєра
(/share/assist_pipeline/…/01_stt-….wav) «вы» є, а Groq whisper-large-v3-turbo чує «Включи телевизор». Щоб порівнювати моделі й
параметри на тих самих записах, не чіпаючи робочого розпізнавання:

  online_assistant.stt_probe
    path:        запис WAV (лише /share/assist_pipeline або /config/dbg)
    model:       модель Groq (типово — робоча з stt.py)
    language:    мова («ru», «uk») — типово не задається (як у робочому)
    prompt:      підказка; не задано — робоча; порожній рядок — без підказки
    temperature: типово 0
    gain_db:     підсилити запис перед відправкою (з обмеженням), типово 0
  → {text, language, segments: [[тиша, впевненість, стиснення, текст], …], ms}

Ключ Groq — той, що в налаштуваннях інтеграції; назовні не віддається.
"""

from __future__ import annotations

import io
import os
import time
import wave

import aiohttp
import numpy as np
import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_API_KEY, CONF_PROVIDER, DOMAIN, LOGGER

# 13.11: не /config/www/dbg — усе в /config/www HA віддає за адресою /local/… БЕЗ входу (і назовні через тунель): там з 07.11
# лежали мої копії записів голосу власника. Тепер — /config/dbg, якого вебсервер не бачить.
ALLOWED = ("/share/assist_pipeline/", "/config/dbg/", "/homeassistant/dbg/")
URL = "https://api.groq.com/openai/v1/audio/transcriptions"


def _read(path: str, gain_db: float) -> tuple[bytes, float]:
    real = os.path.realpath(path)
    if not any(real.startswith(a) for a in ALLOWED) or not real.endswith(".wav"):
        raise ValueError("шлях поза дозволеними теками")
    with wave.open(real, "rb") as w:
        rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        pcm = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError("лише 16 біт")
    if gain_db:
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) * (10.0 ** (gain_db / 20.0))
        pcm = np.clip(x, -32768, 32767).astype(np.int16).tobytes()
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return out.getvalue(), len(pcm) / (2 * ch * rate)


async def async_setup(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, "stt_probe"):
        return

    async def _probe(call: ServiceCall) -> ServiceResponse:
        from .stt import GROQ_STT_MODEL, PROMPT

        key = None
        for e in hass.config_entries.async_entries(DOMAIN):
            o = {**e.data, **e.options}
            if o.get(CONF_PROVIDER) == "groq" and (o.get(CONF_API_KEY) or "").strip():
                key = o[CONF_API_KEY].strip()
                break
        if not key:
            return {"error": "немає ключа Groq у налаштуваннях інтеграції"}
        try:
            wav, sec = await hass.async_add_executor_job(_read, call.data["path"], float(call.data.get("gain_db", 0)))
        except (OSError, ValueError, wave.Error) as err:
            return {"error": f"запис: {err}"}
        data = aiohttp.FormData()
        data.add_field("file", wav, filename="speech.wav", content_type="audio/wav")
        data.add_field("model", call.data.get("model") or GROQ_STT_MODEL)
        data.add_field("response_format", "verbose_json")
        data.add_field("temperature", str(call.data.get("temperature", 0)))
        prompt = call.data.get("prompt")
        if prompt is None:
            prompt = PROMPT
        if prompt:
            data.add_field("prompt", prompt)
        if call.data.get("language"):
            data.add_field("language", call.data["language"])
        t0 = time.monotonic()
        try:
            async with async_get_clientsession(hass).post(URL, data=data, headers={"Authorization": "Bearer " + key},
                                                          timeout=aiohttp.ClientTimeout(total=30)) as r:
                body = await r.json(content_type=None)
                if r.status >= 400:
                    return {"error": f"Groq {r.status}: {str(body)[:200]}"}
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            return {"error": f"Groq: {err.__class__.__name__}"}
        segs = [[round(float(s.get("no_speech_prob") or 0), 2), round(float(s.get("avg_logprob") or 0), 2),
                 round(float(s.get("compression_ratio") or 0), 2), str(s.get("text") or "").strip()]
                for s in (body.get("segments") or []) if isinstance(s, dict)]
        res = {"text": (body.get("text") or "").strip(), "language": body.get("language"), "segments": segs,
               "ms": round((time.monotonic() - t0) * 1000), "sec": round(sec, 2)}
        LOGGER.info("stt_probe %s: %s", os.path.basename(os.path.dirname(call.data["path"])), res["text"][:80])
        return res

    hass.services.async_register(
        DOMAIN, "stt_probe", _probe,
        schema=vol.Schema({vol.Required("path"): cv.string, vol.Optional("model"): cv.string, vol.Optional("language"): cv.string,
                           vol.Optional("prompt"): cv.string, vol.Optional("temperature", default=0): vol.Coerce(float),
                           vol.Optional("gain_db", default=0): vol.Coerce(float)}),
        supports_response=SupportsResponse.ONLY)
