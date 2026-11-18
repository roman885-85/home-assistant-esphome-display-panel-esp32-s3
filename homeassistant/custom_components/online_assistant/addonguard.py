"""Сторож пам'яті доповнення Speech-to-Phrase (12.11, Т112).

12.11 20:06–20:23 машина HA (3 ГБ) захлинулась: HA відповідав по 4–12 с, Supervisor не відповідав, зовнішній доступ упав.
Причина — доповнення Speech-to-Phrase: на кожен сеанс воно запускає окремий процес розпізнавання (Kaldi) і, якщо з'єднання
обірвати посеред звуку, лишає його жити назавжди (+112…120 МБ на сеанс, замір 20:28). Шість обірваних сеансів — і пам'ять
скінчилась. Свою частину виправлено в stt.py (потік завжди закінчується штатно), але конвеєри «без інтернету» ходять у
Speech-to-Phrase напряму через HA, і там обрив посеред звуку лишається можливим. Тож — запобіжник:

  раз на CHECK_EVERY секунд — пам'ять доповнення (Supervisor); понад MEM_LIMIT_MB двічі поспіль і голосом ніхто не
  користується — перезапуск доповнення (≈30 с + ≈80 с довчання; розпізнавання в цей час веде Groq — stt.py це вміє),
  запис у журнал HA й сповіщення. Не частіше ніж раз на COOLDOWN секунд.

Служба online_assistant.addon_guard → стан сторожа (пам'ять, скільки перевірок і перезапусків, остання помилка);
check: true — перевірити зараз.

Звичайний рівень пам'яті доповнення: 112 МБ після запуску, ~235 МБ після перших сеансів (заміри 12.11 20:48–20:51).
"""

from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.helpers.event import async_track_time_interval

from .const import DOMAIN, LOGGER

ADDON = "core_speech-to-phrase"
CHECK_EVERY = 300
MEM_LIMIT_MB = 600.0
COOLDOWN = 1800.0
KEY = DOMAIN + "_addonguard"


async def _memory_mb(hass: HomeAssistant) -> float:
    """Пам'ять доповнення, МБ. Той самий шлях, яким ходить команда supervisor/api самого HA."""
    hassio = hass.data.get("hassio")
    if hassio is None or not hasattr(hassio, "send_command"):
        raise RuntimeError("Supervisor недоступний (HA без Supervisor?)")
    res = await hassio.send_command(f"/addons/{ADDON}/stats", method="get", timeout=20)
    data = (res or {}).get("data") if isinstance(res, dict) else None
    if not isinstance(data, dict) or "memory_usage" not in data:
        raise RuntimeError("немає даних про пам'ять")
    return float(data["memory_usage"]) / 1048576.0


def _voice_busy(hass: HomeAssistant) -> bool:
    return any(s.state not in ("idle", "unavailable", "unknown") for s in hass.states.async_all("assist_satellite"))


async def _check(hass: HomeAssistant) -> dict[str, Any]:
    st: dict[str, Any] = hass.data[KEY]
    st["checks"] += 1
    st["last_check"] = time.time()
    try:
        mb = await _memory_mb(hass)
    except Exception as err:  # noqa: BLE001 — сторож не має ламати інтеграцію
        st["last_error"] = f"{err.__class__.__name__}: {err}"[:200]
        if not st["warned"]:
            st["warned"] = True
            LOGGER.warning("сторож Speech-to-Phrase: пам'ять доповнення не читається (%s)", st["last_error"])
        return st
    st["last_error"] = None
    st["warned"] = False
    st["memory_mb"] = round(mb, 1)
    st["peak_mb"] = round(max(st["peak_mb"], mb), 1)
    if mb <= MEM_LIMIT_MB:
        st["over"] = 0
        return st
    st["over"] += 1
    if st["over"] < 2:
        return st
    if time.monotonic() - st["last_restart_mono"] < COOLDOWN:
        return st
    if _voice_busy(hass):
        return st   # розмова триває — наступного разу
    st["restarts"] += 1
    st["last_restart_mono"] = time.monotonic()
    st["last_restart"] = time.time()
    st["over"] = 0
    LOGGER.warning("сторож Speech-to-Phrase: пам'ять доповнення %.0f МБ (звичайно ~235, межа %.0f) — перезапускаю його; "
                   "поки довчається (~2 хв), команди розпізнає Groq", mb, MEM_LIMIT_MB)
    try:
        await hass.services.async_call("hassio", "addon_restart", {"addon": ADDON}, blocking=True)
    except Exception as err:  # noqa: BLE001
        st["last_error"] = f"перезапуск: {err.__class__.__name__}: {err}"[:200]
        LOGGER.warning("сторож Speech-to-Phrase: перезапустити доповнення не вдалося: %s", err)
        st["last_restart_mono"] = float("-inf")   # наступна перевірка спробує знову
        return st
    await hass.services.async_call(
        "persistent_notification", "create",
        {"notification_id": "online_assistant_s2p_guard", "title": "Голос: Speech-to-Phrase перезапущено",
         "message": "Доповнення Speech-to-Phrase зайняло %.0f МБ пам'яті (звичайно ~235 МБ) — сторож перезапустив його, щоб "
                    "Home Assistant не лишився без пам'яті. Кілька хвилин команди розпізнає Groq." % mb})
    return st


async def async_setup(hass: HomeAssistant) -> None:
    if KEY in hass.data:
        return
    hass.data[KEY] = {"addon": ADDON, "limit_mb": MEM_LIMIT_MB, "checks": 0, "restarts": 0, "memory_mb": None, "peak_mb": 0.0,
                      "over": 0, "last_error": None, "warned": False, "last_check": None, "last_restart": None,
                      "last_restart_mono": float("-inf")}

    async def _tick(_now: Any = None) -> None:
        await _check(hass)

    async_track_time_interval(hass, _tick, timedelta(seconds=CHECK_EVERY))

    async def _status(call: ServiceCall) -> ServiceResponse:
        st = await _check(hass) if call.data.get("check") else hass.data[KEY]
        return {k: v for k, v in st.items() if k not in ("warned", "last_restart_mono")}

    hass.services.async_register(DOMAIN, "addon_guard", _status, schema=vol.Schema({vol.Optional("check", default=False): bool}),
                                 supports_response=SupportsResponse.ONLY)
