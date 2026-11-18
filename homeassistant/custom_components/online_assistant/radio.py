"""Радіо на панелі (13.11, Т105): адреса потоку, яку панель зможе зіграти.

Панель (ESP32-S3, ESPHome) сама декодує лише MP3/FLAC/WAV. Станції з MP3 вона бере напряму з інтернету (працює й без HA,
і поза домом). Решту (AAC, HLS, плейлисти) HA перекодовує тим самим посередником, яким інтеграція ESPHome готує звук для
своїх колонок (homeassistant.components.esphome.ffmpeg_proxy): ffmpeg читає станцію й віддає MP3 48 кГц моно — саме такий
звук іде на шину панелі без перерахунку частоти.

Служба online_assistant.radio_url:
  url      — адреса станції
  player   — медіаплеєр панелі (типово media_player.panel_ha_speaker): перекодування прив'язане до пристрою ESPHome
  rate, channels — формат (типово 48000, 1)
→ {"url": повна адреса для панелі (внутрішня адреса HA; поза домом панель сама міняє її на зовнішню), "path": шлях}

Служба online_assistant.radio_match: query — назва станції зі слів («рокс», «хит фм», «kiss»), table — {назва: {aliases: […]}}
→ {"name": назва зі списку або "", "score", "second", "near": три найближчі}.

Адреса перекодування живе, доки для цього пристрою не створено дві новіші (HA тримає не більше двох на пристрій), і зникає з
перезапуском HA — тому панель для кожної нової спроби після збою просить свіжу (script.radio_play).
"""

from __future__ import annotations

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, entity_registry as er

from .const import DOMAIN, LOGGER

PLAYER = "media_player.panel_ha_speaker"
KEY = DOMAIN + "_radio"

# ---------------------------------------------------------------- назва станції зі слів
# «включи радио рокс», «хит фм», «kiss», «джаз» → назва зі списку. Розпізнавання дає назву як чує: кирилицею, російською чи
# українською, з «фм»/«радио» чи без. Тому обидва боки зводяться до одного запису: латиниця → кирилиця за звучанням, близькі
# голосні й приголосні — до однієї літери, службові слова («радіо», «фм», «станція») геть; далі — приблизний збіг (difflib).
_LAT = {"a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф", "g": "г", "h": "х", "i": "и", "j": "дж", "k": "к", "l": "л",
        "m": "м", "n": "н", "o": "о", "p": "п", "q": "к", "r": "р", "s": "с", "t": "т", "u": "у", "v": "в", "w": "в", "x": "кс",
        "y": "и", "z": "з"}
_FOLD = {"і": "и", "ї": "и", "й": "и", "ы": "и", "є": "е", "э": "е", "ё": "е", "ґ": "г", "ъ": "", "ь": "", "'": "", "’": "", "ʼ": "",
         "щ": "ш", "ў": "у"}
_STOP = {"радио", "радиостанция", "радиостанцию", "станция", "станцию", "фм", "fm", "radio", "канал", "волна", "хвиля", "хвилю",
         "волну", "на", "the"}


def norm(text: str) -> str:
    import re

    t = text.lower()
    t = re.sub(r"[a-z]", lambda m: _LAT[m.group(0)], t)
    t = "".join(_FOLD.get(ch, ch) for ch in t)
    words = [w for w in re.findall(r"[0-9а-я]+", t) if w not in _STOP]
    out = []
    for w in words:
        out.append(re.sub(r"(.)\1+", r"\1", w))   # подвоєні літери — одна («кисс» = «кис»)
    return " ".join(out)


def match(query: str, table: dict) -> dict:
    """Найближча назва → {"name", "score", "second"}; name порожня, якщо збігу немає або він неоднозначний."""
    import difflib

    q = norm(query)
    if not q:
        return {"name": "", "score": 0.0, "second": 0.0, "heard": q, "near": []}
    scored = []
    for name, item in table.items():
        best = 0.0
        for cand in [name, *((item or {}).get("aliases") or [])]:
            c = norm(cand)
            if not c:
                continue
            r = difflib.SequenceMatcher(None, q, c).ratio()
            if q == c:
                r = 1.0
            elif r < 0.97 and set(q.split()) <= set(c.split()):
                r = max(r, 0.80 + 0.15 * len(q) / max(len(c), 1))   # усі сказані слова є в назві («рокс балади» ⊂ «рокс балади …»)
            best = max(best, r)
        scored.append((best, name))
    scored.sort(key=lambda x: -x[0])
    top, second = scored[0], (scored[1] if len(scored) > 1 else (0.0, ""))
    ok = top[0] >= 0.62 and (top[0] - second[0] >= 0.04 or top[0] >= 0.97)
    if not ok and top[0] >= 0.80:
        # кілька станцій однієї родини («рок» → Radio ROKS, … Новий рок, … Classic Rock) — головна: з найкоротшою назвою
        near = [(sc, n) for sc, n in scored if top[0] - sc < 0.04]
        base = min(near, key=lambda x: len(norm(x[1])))
        if all(norm(base[1]).split()[0] in norm(n) for _, n in near):
            top, ok = base, True
    return {"name": top[1] if ok else "", "score": round(top[0], 3), "second": round(second[0], 3), "heard": q,
            "near": [n for _, n in scored[:3]]}


def _device_id(hass: HomeAssistant, player: str) -> str:
    entry = er.async_get(hass).async_get(player)
    if entry is None or not entry.device_id:
        raise HomeAssistantError(f"радіо: плеєра {player} немає або він без пристрою")
    if entry.platform != "esphome":
        raise HomeAssistantError(f"радіо: {player} — не пристрій ESPHome ({entry.platform})")
    return entry.device_id


async def async_setup(hass: HomeAssistant) -> None:
    if KEY in hass.data:
        return
    hass.data[KEY] = {"made": 0, "last": None}

    async def _url(call: ServiceCall) -> ServiceResponse:
        from homeassistant.components.esphome.ffmpeg_proxy import async_create_proxy_url
        from homeassistant.components.media_player import async_process_play_media_url

        src = call.data["url"].strip()
        if not src.lower().startswith(("http://", "https://")):
            raise HomeAssistantError("радіо: адреса станції має починатись з http:// або https://")
        player = call.data.get("player") or PLAYER
        device_id = _device_id(hass, player)
        try:
            path = async_create_proxy_url(hass, device_id, src, "mp3", rate=call.data["rate"], channels=call.data["channels"])
        except Exception as err:  # noqa: BLE001 — інша версія HA: сказати зрозуміло, а не слідом
            raise HomeAssistantError(f"радіо: посередник перекодування HA недоступний ({err.__class__.__name__}: {err})") from err
        url = async_process_play_media_url(hass, path)
        st = hass.data[KEY]
        st["made"] += 1
        st["last"] = src
        LOGGER.debug("радіо: перекодування %s → %s", src, path)
        return {"url": url, "path": path, "device_id": device_id}

    async def _match(call: ServiceCall) -> ServiceResponse:
        table = call.data["table"]
        if not isinstance(table, dict):
            raise HomeAssistantError("радіо: table має бути словником «назва → {aliases}»")
        return match(call.data["query"], table)

    hass.services.async_register(DOMAIN, "radio_match", _match,
                                 schema=vol.Schema({vol.Required("query"): cv.string, vol.Required("table"): dict}),
                                 supports_response=SupportsResponse.ONLY)
    hass.services.async_register(
        DOMAIN, "radio_url", _url,
        schema=vol.Schema({vol.Required("url"): cv.string, vol.Optional("player"): cv.entity_id,
                           vol.Optional("rate", default=48000): vol.All(vol.Coerce(int), vol.In([16000, 22050, 24000, 32000, 44100, 48000])),
                           vol.Optional("channels", default=1): vol.All(vol.Coerce(int), vol.In([1, 2]))}),
        supports_response=SupportsResponse.ONLY)
