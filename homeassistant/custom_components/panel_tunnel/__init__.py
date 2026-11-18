"""Віддалене підключення панелі ES3C28P (власник 05.11.2026: «добавить функцию для удаленного подключения монитора,
а не только по локальной сети»).

Дім за CGNAT: до панелі ззовні не достукатись, і HA не підключиться до неї, коли вона не вдома. Тому панель поза домом
сама відкриває канал до HA — WebSocket /api/panel_tunnel через https://ha.example.com (Cloudflare). Тут, у
HA, — локальний порт 127.0.0.1:16053: поки канал відкритий, інтеграція ESPHome переводиться на цей порт (запис
host/port у її config entry міняється й вона перезавантажується), і байти API ESPHome ідуть каналом до власного API
панелі (127.0.0.1:6053 на самій панелі) й назад; щойно панель повертається додому й закриває канал — host/port
повертаються (192.168.1.32:6053). Сам API ESPHome зашифрований ключем панелі (noise) — канал його не бачить. Вхід у
канал — за секретом панелі (заголовок X-Panel-Secret), без нього 401. Стан — binary_sensor «Панель: поза домом».

Протокол каналу: двійкові кадри — дані API; текстові: «open» (HA підключився — панель відкриває свій API), «close»
(з'єднання закрито), «hello …» (панель: адреса, remote=1 — у журнал і в сенсор).

Протокол 2 (2.4.0, 10.11; панель каже «v=2» у hello): з'єднання мають номери — «open N» → панель відповідає
«opened N» (або «close N», якщо свій API не відкрився), «close N» в обидва боки. Без номерів після «open» нового
клієнта ESPHome ще доходили кадри попереднього з'єднання (новий клієнт бачив сміття замість привітання — «Unknown
protocol selected by client 64», ×328 за 10.11), а запізніле «close» старого з'єднання закривало вже нове. Тепер HA
відкидає дані панелі до «opened N» і «close» чужих номерів. Стара прошивка (без v=2) — як раніше, без номерів.

2.4.1 (10.11 18:22, перезапуск HA при панелі вдома): поки HA перезапускався, панель не бачила його порту й на секунду
відкрила канал через інтернет — інтеграція тут же перевела ESPHome на канал і перезавантажила її посеред запуску HA
(«Error setting up integration esphome … InvalidStateError»), «open» у вже закритий канал впав без обробки, а стан
«поза домом» залишився хибно ввімкненим. Тепер: читання каналу починається одразу, усе прибирання — у finally;
перемикання ESPHome — окремою задачею, лише коли HA вже запущено і канал тримається довше SWITCH_DELAY;
збій надсилання «open» закриває клієнта."""
from __future__ import annotations

import asyncio
import hmac
import logging
import time

import aiohttp
from aiohttp import WSMsgType, web

from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.start import async_at_started

_LOGGER = logging.getLogger(__name__)
DOMAIN = "panel_tunnel"
SIGNAL = "panel_tunnel_update"
LISTEN_HOST = "127.0.0.1"
CONF_SECRET = "secret"
CONF_PORT = "port"
CONF_ESPHOME_HOST = "esphome_host"   # адреса панелі вдома (щоб повернути після каналу)
PLATFORMS = ["binary_sensor"]
# Скільки канал має протриматись, перш ніж переводити ESPHome на нього: панель відкриває канал і на секунду-дві
# (вийшла з дому, перевірка «чи вдома», перезапуск HA) — кожне перемикання перезавантажує інтеграцію ESPHome.
SWITCH_DELAY = 5.0

# Сторож зовнішнього доступу (Б55/Т19, 07.11): після перезапуску чи «заминки» HA доповнення cloudflared лишається «started»,
# а тунель мертвий (06.11 21:42 і 22:12) — ззовні 502/530, канал панелі поза домом не працює. Раз на 5 хв запит на
# https://ha.example.com/api/ через інтернет (401 без токена = тунель живий); два провали поспіль при наявному
# інтернеті (binary_sensor.internet_available) → stop + start доповнення (restart через Supervisor давав unknown_error),
# не частіше ніж раз на 15 хв; про перезапуск — сповіщення в HA і журнал.
# /manifest.json — без входу (200): запит на /api/ без токена HA лічить як невдалий вхід (http.ban, попередження щоразу)
# 10.11: адреса й доповнення — з налаштувань інтеграції (для іншого HA — свої); тут — лише типові
WATCH_URL = "https://ha.example.com/manifest.json"
WATCH_EVERY = 300
WATCH_FAILS = 2
WATCH_COOLDOWN = 900
CLOUDFLARED = "9074a9fa_cloudflared"
START_TRIES = 6
NEVER = float("-inf")
START_RETRY_SEC = 20
INTERNET_SENSOR = "binary_sensor.internet_available"


class ExternalWatch:
    """Перевірка зовнішнього доступу й перезапуск cloudflared, коли тунель помер."""

    def __init__(self, hass: HomeAssistant, url: str = WATCH_URL, addon: str = CLOUDFLARED) -> None:
        self.hass = hass
        self.url = url
        self.addon = addon
        self.fails = 0
        self.checks = 0
        self.restarts = 0
        self.last_ok = 0.0
        self.last_restart = NEVER   # «ще не перезапускав»: 0.0 не годиться — годинник від запуску машини, перші 15 хв це «щойно»
        self.state = "ще не перевірялось"
        self.task: asyncio.Task | None = None

    def start(self) -> None:
        self.task = self.hass.loop.create_task(self._run())

    async def stop(self) -> None:
        if self.task is not None:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
            self.task = None

    async def _check(self) -> bool:
        try:
            session = async_get_clientsession(self.hass)
            async with session.get(self.url, timeout=aiohttp.ClientTimeout(total=20), allow_redirects=False) as r:
                self.state = "код %d" % r.status
                return r.status == 200   # відповідь від самого HA; 502/503/530 — від Cloudflare без тунелю
        except Exception as e:  # noqa: BLE001 — будь-який обрив — провал перевірки
            self.state = "помилка: %s" % (str(e)[:60] or type(e).__name__)
            return False

    async def _local_slow(self) -> bool:
        """Чи сам HA зараз відповідає повільно (запит до себе ж, без інтернету й тунелю).

        12.11 20:15: машина HA захлиналась без пам'яті, зовнішня перевірка двічі не дочекалась відповіді — і сторож узявся
        перезапускати cloudflared, хоча тунель був справний: зупинка зависла, запуск не вдався, зовнішній доступ лежав до
        ручного запуску. Якщо HA й сам собі відповідає довше 5 с — провал не рахувати."""
        try:
            t0 = time.monotonic()
            session = async_get_clientsession(self.hass)
            port = getattr(self.hass.http, "server_port", None) or 8123
            async with session.get("http://127.0.0.1:%d/manifest.json" % port, timeout=aiohttp.ClientTimeout(total=10)) as r:
                await r.read()
                return r.status != 200 or time.monotonic() - t0 > 5.0
        except Exception:  # noqa: BLE001
            return True

    async def _restart_addon(self) -> bool:
        """Зупинити й запустити cloudflared. True — запущено; False — не вдалося (наступна перевірка спробує знову)."""
        if not self.addon:
            self.state += " (перезапуск доповнення вимкнено)"
            return True
        self.restarts += 1
        self.last_restart = time.monotonic()
        _LOGGER.warning("зовнішній доступ: %s %d рази поспіль — перезапускаю cloudflared", self.state, self.fails)
        try:
            await self.hass.services.async_call("hassio", "addon_stop", {"addon": self.addon}, blocking=True)
        except Exception as e:  # noqa: BLE001
            _LOGGER.warning("зовнішній доступ: зупинити cloudflared не вдалося: %s", e)
        await asyncio.sleep(5)
        # 12.11: запуск одразу після зупинки, що зависла, Supervisor відхилив («Another job is running») — і до наступної
        # спроби було 15 хв. Тепер — до 6 спроб через 20 с; не вийшло — пауза між перезапусками знімається.
        started = False
        for attempt in range(1, START_TRIES + 1):
            try:
                await self.hass.services.async_call("hassio", "addon_start", {"addon": self.addon}, blocking=True)
                started = True
                break
            except Exception as e:  # noqa: BLE001
                _LOGGER.warning("зовнішній доступ: запустити cloudflared не вдалося (спроба %d з %d): %s", attempt, START_TRIES, e)
                await asyncio.sleep(START_RETRY_SEC)
        if not started:
            self.last_restart = NEVER
        await self.hass.services.async_call(
            "persistent_notification", "create",
            {"notification_id": "panel_tunnel_cloudflared", "title": "Зовнішній доступ",
             "message": ("Тунель Cloudflare не відповідав (%s) — доповнення cloudflared перезапущено (сторож panel_tunnel)." if started else
                         "Тунель Cloudflare не відповідав (%s), а запустити доповнення cloudflared після зупинки не вдалося — сторож "
                         "спробує ще раз за 5 хв. Якщо зовнішнього доступу немає — запустіть доповнення cloudflared вручну.") % self.state})
        return started

    async def _run(self) -> None:
        await asyncio.sleep(120)   # після старту HA — дати тунелю піднятись
        while True:
            try:
                ok = await self._check()
                self.checks += 1
                if ok:
                    self.fails = 0
                    self.last_ok = time.monotonic()
                else:
                    inet = self.hass.states.get(INTERNET_SENSOR)
                    if inet is not None and inet.state == "off":
                        self.state += " (інтернету немає — не рахую)"
                    elif not self.state.startswith("код ") and await self._local_slow():
                        # відповіді не було зовсім (не код від Cloudflare), і сам HA відповідає повільно — тунель ні до чого
                        self.state += " (сам HA відповідає повільно — тунель не чіпаю)"
                    else:
                        self.fails += 1
                        if self.fails >= WATCH_FAILS and time.monotonic() - self.last_restart > WATCH_COOLDOWN:
                            self.fails = 0 if await self._restart_addon() else WATCH_FAILS - 1
                async_dispatcher_send(self.hass, SIGNAL)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 — сторож не має вмирати
                _LOGGER.warning("зовнішній доступ: сторож: %s", e)
            await asyncio.sleep(WATCH_EVERY)


class Tunnel:
    """Один канал панелі й одне з'єднання інтеграції ESPHome до нього."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        cfg = {**entry.data, **entry.options}   # 10.11: «Налаштувати» (options) переважає
        self.secret: str = cfg[CONF_SECRET]
        self.port: int = int(cfg.get(CONF_PORT, 16053))
        self.home_host: str = cfg.get(CONF_ESPHOME_HOST, "192.168.1.32")
        self.ws: web.WebSocketResponse | None = None
        self.writer: asyncio.StreamWriter | None = None
        self.server: asyncio.base_events.Server | None = None
        self.hello = ""
        self.remote = False       # панель на зв'язку каналом (поза домом)
        self.switched = False     # інтеграцію ESPHome переведено на канал
        self.peer = ""
        self.bytes_in = 0
        self.bytes_out = 0
        self.proto = 1            # 2 — панель розуміє номери з'єднань («v=2» у hello); скидається з кожним каналом
        self.sess = 0             # номер останнього з'єднання ESPHome («open N»)
        self.cur = 0              # номер поточного з'єднання (0 — немає)
        self.cur_v2 = False       # поточне відкрито з номером
        self.ready = True         # «opened N» прийшло — дані панелі належать поточному з'єднанню
        self.dropped = 0          # байтів від панелі відкинуто як хвіст попереднього з'єднання
        self.stale_close = 0      # «close» попередніх з'єднань, що не закрили нове
        self._switch_task: asyncio.Task | None = None
        self._switch_again = False

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._client, LISTEN_HOST, self.port)
        e = self._esphome_entry()
        self.switched = bool(e is not None and e.data.get("host") == LISTEN_HOST)
        # ESPHome лишилась на каналі (HA перезапустився, поки панель була поза домом, чи збій) — якщо панель після запуску
        # HA каналом не підключиться, повернути ESPHome напряму (інакше HA не бачить панель удома)
        if self.switched:
            self._schedule_switch()
        _LOGGER.info("канал панелі: чекаю інтеграцію ESPHome на %s:%d", LISTEN_HOST, self.port)

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        await self._drop_client()
        if self._switch_task is not None and not self._switch_task.done():
            self._switch_task.cancel()
        if self.ws is not None:
            await self.ws.close()
        await self._esphome_home()

    @callback
    def _notify(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL)

    # ---- інтеграція ESPHome: на канал і назад — окремою задачею, після запуску HA і з затримкою ----
    def _schedule_switch(self) -> None:
        if self._switch_task is not None and not self._switch_task.done():
            self._switch_again = True   # уже звіряє — після неї звірити ще раз
            return
        self._switch_task = self.hass.async_create_background_task(self._switch_loop(), "panel_tunnel: ESPHome")

    async def _switch_loop(self) -> None:
        if self.hass.state is not CoreState.running:
            started = asyncio.Event()
            async_at_started(self.hass, lambda _hass: started.set())
            await started.wait()
        while True:
            self._switch_again = False
            await asyncio.sleep(SWITCH_DELAY)
            want = self.remote and self.ws is not None and not self.ws.closed
            try:
                if want:
                    await self._esphome_tunnel()
                else:
                    await self._esphome_home()
            except Exception as e:  # noqa: BLE001 — сторож перемикання не має вмирати
                _LOGGER.warning("канал панелі: перемкнути ESPHome не вдалося: %s", e)
            self._notify()
            if not self._switch_again:
                return


    def _esphome_entry(self) -> ConfigEntry | None:
        for e in self.hass.config_entries.async_entries("esphome"):
            if e.data.get("host") in (self.home_host, LISTEN_HOST):
                return e
        return None

    async def _esphome_tunnel(self) -> None:
        e = self._esphome_entry()
        if e is None:
            _LOGGER.warning("канал панелі: запису ESPHome з адресою %s не знайдено", self.home_host)
            return
        if e.data.get("host") == LISTEN_HOST and int(e.data.get("port", 0)) == self.port:
            self.switched = True
            return
        self.hass.config_entries.async_update_entry(e, data={**e.data, "host": LISTEN_HOST, "port": self.port})
        self.switched = True
        _LOGGER.info("канал панелі: інтеграцію ESPHome переведено на %s:%d", LISTEN_HOST, self.port)
        await self.hass.config_entries.async_reload(e.entry_id)

    async def _esphome_home(self) -> None:
        # за справжньою адресою в записі, не за прапорцем: після перезапуску HA запис міг лишитись на 127.0.0.1
        self.switched = False
        e = self._esphome_entry()
        if e is None:
            return
        if e.data.get("host") == self.home_host:
            return
        self.hass.config_entries.async_update_entry(e, data={**e.data, "host": self.home_host, "port": 6053})
        _LOGGER.info("канал панелі: інтеграцію ESPHome повернуто на %s:6053", self.home_host)
        await self.hass.config_entries.async_reload(e.entry_id)

    # ---- локальний порт для інтеграції ESPHome ----
    def reconnect(self) -> bool:
        """Обірвати поточне з'єднання ESPHome через канал (як при збої в aioesphomeapi): клієнт ESPHome перепідключиться
        сам. Ремонт завислого з'єднання і перевірка, що хвіст старого з'єднання не потрапляє в нове (10.11)."""
        w = self.writer
        if w is None:
            return False
        w.close()   # _client побачить кінець і сам надішле панелі «close [N]»
        return True

    @staticmethod
    def _num(text: str) -> int:
        try:
            return int(text.split(" ", 1)[1])
        except (IndexError, ValueError):
            return -1

    async def _drop_client(self) -> None:
        w, self.writer = self.writer, None
        self.cur = 0
        if w is not None:
            w.close()
            try:
                await w.wait_closed()
            except Exception:  # noqa: BLE001 — уже закрите
                pass

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        ws = self.ws
        if ws is None or ws.closed:
            writer.close()   # панель не на зв'язку — ESPHome спробує знову сама
            return
        await self._drop_client()   # одне з'єднання: попереднє (обірване) — геть
        self.sess += 1
        n = self.sess
        v2 = self.proto >= 2
        self.writer = writer
        self.cur = n
        self.cur_v2 = v2
        self.ready = not v2           # з номером — дані панелі лише після «opened N»
        try:
            await ws.send_str("open %d" % n if v2 else "open")
        except Exception:  # noqa: BLE001 — канал саме закривається: клієнт ESPHome спробує знову
            if self.writer is writer:
                self.writer = None
                self.cur = 0
            writer.close()
            return
        try:
            while True:
                data = await reader.read(4096)
                if not data or ws.closed:
                    break
                self.bytes_out += len(data)
                await ws.send_bytes(data)
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            if self.writer is writer:
                self.writer = None
                self.cur = 0
                if not ws.closed:
                    try:
                        await ws.send_str("close %d" % n if v2 else "close")
                    except Exception:  # noqa: BLE001
                        pass
            writer.close()

    # ---- канал від панелі ----
    async def panel(self, request: web.Request) -> web.StreamResponse:
        got = request.headers.get("X-Panel-Secret", "")
        if not self.secret or not hmac.compare_digest(got, self.secret):
            _LOGGER.warning("канал панелі: невірний секрет з %s", request.remote)
            return web.Response(status=401)
        ws = web.WebSocketResponse(heartbeat=25, max_msg_size=1 << 20)
        await ws.prepare(request)
        old, self.ws = self.ws, ws
        try:
            if old is not None and not old.closed:
                await old.close()
            await self._drop_client()
            self.proto = 1   # нова панель (чи прошивка) — номери лише після її «hello … v=2»
            self.hello = ""
            self.peer = request.headers.get("CF-Connecting-IP", request.remote or "")
            self.remote = True
            self._notify()
            _LOGGER.info("канал панелі: панель на зв'язку (%s)", self.peer)
            self._schedule_switch()   # ESPHome на канал — якщо канал протримається SWITCH_DELAY (і HA вже запущено)
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    w = self.writer
                    if w is not None and self.ready:
                        self.bytes_in += len(msg.data)
                        w.write(msg.data)
                        await w.drain()
                    else:   # до «opened N» чи без клієнта — хвіст попереднього з'єднання
                        self.dropped += len(msg.data)
                elif msg.type == WSMsgType.TEXT:
                    d = msg.data
                    if d == "close":   # без номера: стара прошивка або з'єднання, відкрите до «hello»
                        if self.cur and not self.cur_v2:
                            await self._drop_client()
                        elif self.cur:
                            self.stale_close += 1
                    elif d.startswith("close "):
                        if self.cur and self._num(d) == self.cur:
                            await self._drop_client()
                        else:
                            self.stale_close += 1
                            _LOGGER.debug("канал панелі: запізніле %s (поточне %d) — пропущено", d, self.cur)
                    elif d.startswith("opened "):
                        if self.cur and self._num(d) == self.cur:
                            self.ready = True
                            self._notify()
                    elif d.startswith("hello"):
                        self.hello = d[5:].strip()
                        if "v=2" in self.hello.split():
                            self.proto = 2
                        self._notify()
                        _LOGGER.info("канал панелі: %s", self.hello)
                elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                    break
        finally:
            if self.ws is ws:
                self.ws = None
                await self._drop_client()
                self.remote = False
                _LOGGER.info("канал панелі: панель відключилась")
                self._schedule_switch()   # ESPHome назад напряму (якщо перемикали)
                self._notify()
        return ws


class TunnelView(HomeAssistantView):
    url = "/api/panel_tunnel"
    name = "api:panel_tunnel"
    requires_auth = False   # вхід — за секретом панелі (Tunnel.panel)

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request) -> web.StreamResponse:
        tunnels = [t for k, t in self.hass.data.get(DOMAIN, {}).items() if k != "_view"]
        if not tunnels:
            return web.Response(status=503)
        return await tunnels[0].panel(request)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    tunnel = Tunnel(hass, entry)
    await tunnel.start()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = tunnel
    if not hass.data[DOMAIN].get("_view"):
        hass.http.register_view(TunnelView(hass))
        hass.data[DOMAIN]["_view"] = True
    if not hass.services.has_service(DOMAIN, "reconnect"):
        async def _reconnect(call) -> None:
            for t in list(hass.data.get(DOMAIN, {}).values()):
                if isinstance(t, Tunnel) and t.reconnect():
                    _LOGGER.info("канал панелі: з'єднання ESPHome №%d обірвано на вимогу — перепідключиться саме", t.cur)
        hass.services.async_register(DOMAIN, "reconnect", _reconnect)
    if not hass.data[DOMAIN].get("_watch"):
        cfg = {**entry.data, **entry.options}
        ext = cfg.get("external_url")
        if ext is None:   # запис, створений до 10.11 (поля ще не було) — як було: зовнішня адреса HA або типова
            ext = hass.config.external_url or WATCH_URL.rsplit("/manifest.json", 1)[0]
        ext = ext.strip().rstrip("/")
        if ext:   # порожня зовнішня адреса — сторож вимкнено (HA без зовнішнього доступу)
            watch = ExternalWatch(hass, ext + "/manifest.json", (cfg.get("cloudflared_addon") if cfg.get("cloudflared_addon") is not None else CLOUDFLARED).strip())
            watch.start()
            hass.data[DOMAIN]["_watch"] = watch
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    return True


async def _options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Змінили налаштування («Налаштувати») — перезапустити інтеграцію з новими."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    tunnel: Tunnel = hass.data[DOMAIN].pop(entry.entry_id)
    await tunnel.stop()
    watch = hass.data[DOMAIN].pop("_watch", None)
    if watch is not None:
        await watch.stop()
    return True
