"""Історія голосу (09.11, Р3: «доповнювати каталог за вашими реальними фразами з журналу»): що розпізнано й ким
(Speech-to-Phrase / Groq / Whisper), що відповів онлайн-помічник і яким шляхом. Журнал конвеєра HA живе лише в пам'яті
й зникає з кожним перезапуском HA (09.11 так загубилась фраза власника 09:33) — тут останні 400 записів у сховищі HA
(.storage/online_assistant.voice_history), переживають перезапуск. Читає служба online_assistant.voice_history
(tools/voice_history.py на комп'ютері)."""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

KEY = "online_assistant.voice_history"
MAX = 400


class History:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store: Store = Store(hass, 1, KEY)
        self.items: list[dict[str, Any]] | None = None

    async def _load(self) -> None:
        if self.items is None:
            data = await self.store.async_load()
            self.items = list((data or {}).get("items", []))

    async def add(self, **kw: Any) -> None:
        await self._load()
        kw["t"] = dt_util.now().isoformat(timespec="seconds")
        self.items.append(kw)
        del self.items[:-MAX]
        self.store.async_delay_save(lambda: {"items": self.items}, 15)

    async def last(self, n: int) -> list[dict[str, Any]]:
        await self._load()
        return self.items[-n:] if n > 0 else []


def get(hass: HomeAssistant) -> History:
    h = hass.data.get("online_assistant_history")
    if h is None:
        h = hass.data["online_assistant_history"] = History(hass)
    return h


async def note(hass: HomeAssistant, **kw: Any) -> None:
    """Записати й не заважати: збій історії не має ламати розпізнавання чи відповідь."""
    try:
        await get(hass).add(**kw)
    except Exception:  # noqa: BLE001
        pass
