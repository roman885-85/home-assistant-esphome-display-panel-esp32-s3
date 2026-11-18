# -*- coding: utf-8 -*-
"""Локальна перевірка panel_tunnel 2.4.0 (протокол з номерами) без HA: заглушки homeassistant.*, справжній aiohttp."""
import asyncio, os, sys, types, importlib.util, socket

# ---- заглушки homeassistant ----
def mod(name, **kw):
    m = types.ModuleType(name); m.__dict__.update(kw); sys.modules[name] = m; return m
class HomeAssistantView:
    url = ""; name = ""; requires_auth = True
mod("homeassistant"); mod("homeassistant.components"); mod("homeassistant.helpers")
mod("homeassistant.components.http", HomeAssistantView=HomeAssistantView)
mod("homeassistant.config_entries", ConfigEntry=object)
class CoreState:
    not_running = "not_running"; starting = "starting"; running = "running"
STARTED_CB = []
def async_at_started(hass, cb):
    if hass.state == CoreState.running: cb(hass)
    else: STARTED_CB.append(cb)
mod("homeassistant.core", HomeAssistant=object, callback=lambda f: f, CoreState=CoreState)
mod("homeassistant.helpers.start", async_at_started=async_at_started)
mod("homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda h: None)
mod("homeassistant.helpers.dispatcher", async_dispatcher_send=lambda *a, **k: None)

spec = importlib.util.spec_from_file_location("panel_tunnel", sys.argv[1], submodule_search_locations=[])
pt = importlib.util.module_from_spec(spec); sys.modules["panel_tunnel"] = pt; spec.loader.exec_module(pt)
from aiohttp import web, ClientSession, WSMsgType

class Entries:
    def __init__(self, es=None): self.es = es or []; self.reloads = []
    def async_entries(self, d): return [e for e in self.es if d == "esphome"]
    def async_update_entry(self, e, data): e.data = data
    async def async_reload(self, entry_id): self.reloads.append(entry_id); await asyncio.sleep(0.01); return True
class EspEntry:
    def __init__(self, host): self.data = {"host": host, "port": 6053 if host != "127.0.0.1" else 16053}; self.entry_id = "esp1"
class Hass:
    def __init__(self, es=None, state="running"):
        self.config_entries = Entries(es); self.loop = asyncio.get_event_loop(); self.state = state
    def async_create_background_task(self, coro, name): return asyncio.ensure_future(coro)
class Entry:
    def __init__(self, port): self.data = {"secret": "s3", "port": port}; self.options = {}; self.entry_id = "e1"

def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

FAIL = []
def check(cond, msg):
    print(("  ок  " if cond else "  ПОМИЛКА  ") + msg); (None if cond else FAIL.append(msg))

async def read_some(reader, t=1.0):
    try:
        return await asyncio.wait_for(reader.read(100), t)
    except asyncio.TimeoutError:
        return b"<timeout>"

async def main():
    lp = free_port(); hp = free_port()
    t = pt.Tunnel(Hass(), Entry(lp)); await t.start()
    app = web.Application(); app.router.add_get("/api/panel_tunnel", t.panel)
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", hp).start()
    url = "http://127.0.0.1:%d/api/panel_tunnel" % hp
    async with ClientSession() as cs:
        # ---------- протокол 2 ----------
        print("протокол 2 (панель каже v=2):")
        ws = await cs.ws_connect(url, headers={"X-Panel-Secret": "s3"})
        await ws.send_str("hello remote=1 rssi=-50 v=2"); await asyncio.sleep(0.2)
        check(t.proto == 2, "HA бачить протокол 2")
        r1, w1 = await asyncio.open_connection("127.0.0.1", lp)       # клієнт ESPHome №1
        m = await ws.receive(); check(m.data == "open 1", "HA → панель: %r" % m.data)
        w1.write(b"CLIENT1"); await w1.drain()
        m = await ws.receive(); check(m.type == WSMsgType.BINARY and m.data == b"CLIENT1", "дані клієнта №1 → панель")
        await ws.send_bytes(b"EARLY-BEFORE-OPENED")                     # до «opened 1» — має відкинутись
        await ws.send_str("opened 1"); await ws.send_bytes(b"DATA1")
        got = await read_some(r1); check(got == b"DATA1", "клієнт №1 отримав лише DATA1 (до opened відкинуто): %r" % got)
        # клієнт №2 приходить, поки панель ще шле дані №1
        r2, w2 = await asyncio.open_connection("127.0.0.1", lp)
        m = await ws.receive(); check(m.data == "open 2", "HA → панель: %r" % m.data)
        e1 = await read_some(r1, 0.5); check(e1 == b"", "клієнт №1 закрито, коли прийшов №2 (EOF)")
        await ws.send_bytes(b"OLD1-LATE-FRAME")                         # запізнілий кадр №1 — у №2 не можна
        await ws.send_str("close 1")                                   # запізніле close №1 — №2 не закривати
        await ws.send_str("opened 2"); await ws.send_bytes(b"DATA2")
        got = await read_some(r2); check(got == b"DATA2", "клієнт №2 отримав DATA2 без хвоста №1: %r" % got)
        await asyncio.sleep(0.2)
        check(t.writer is not None and t.cur == 2, "клієнт №2 живий після запізнілого «close 1»")
        check(t.dropped == len(b"EARLY-BEFORE-OPENED") + len(b"OLD1-LATE-FRAME"), "відкинуто %d байтів хвостів" % t.dropped)
        check(t.stale_close == 1, "запізнілих close: %d" % t.stale_close)
        # клієнт №2 сам закривається → HA шле «close 2»
        w2.close(); await asyncio.sleep(0.2)
        m = await ws.receive(); check(m.data == "close 2", "клієнт закрився → HA → панель: %r" % m.data)
        # панель закриває своє з'єднання №3 → HA закриває клієнта
        r3, w3 = await asyncio.open_connection("127.0.0.1", lp)
        m = await ws.receive(); check(m.data == "open 3", "HA → панель: %r" % m.data)
        await ws.send_str("opened 3"); await ws.send_bytes(b"D3")
        check(await read_some(r3) == b"D3", "клієнт №3 отримав D3")
        await ws.send_str("close 3"); e3 = await read_some(r3, 1.0)
        check(e3 == b"", "«close 3» від панелі закрив клієнта №3")
        # панель не змогла відкрити свій API: «close 4» замість «opened 4»
        r4, w4 = await asyncio.open_connection("127.0.0.1", lp)
        m = await ws.receive(); check(m.data == "open 4", "HA → панель: %r" % m.data)
        await ws.send_str("close 4"); e4 = await read_some(r4, 1.0)
        check(e4 == b"", "«close 4» замість opened — клієнт №4 закрито")
        await ws.close(); await asyncio.sleep(0.3)
        check(t.remote is False and t.ws is None, "панель відключилась — стан скинуто")
        # ---------- стара прошивка ----------
        print("стара прошивка (без v=2):")
        ws = await cs.ws_connect(url, headers={"X-Panel-Secret": "s3"})
        await ws.send_str("hello remote=1 rssi=-60"); await asyncio.sleep(0.2)
        check(t.proto == 1, "протокол 1")
        r5, w5 = await asyncio.open_connection("127.0.0.1", lp)
        m = await ws.receive(); check(m.data == "open", "HA → панель: %r (без номера)" % m.data)
        await ws.send_bytes(b"D5")
        check(await read_some(r5) == b"D5", "дані одразу, без opened (як раніше)")
        await ws.send_str("close"); check(await read_some(r5, 1.0) == b"", "«close» без номера закриває клієнта")
        r6, w6 = await asyncio.open_connection("127.0.0.1", lp)
        m = await ws.receive(); check(m.data == "open", "HA → панель: %r" % m.data)
        w6.close(); await asyncio.sleep(0.2)
        m = await ws.receive(); check(m.data == "close", "клієнт закрився → «close» без номера: %r" % m.data)
        await ws.close(); await asyncio.sleep(0.3)
        # ---------- клієнт раніше за hello ----------
        print("клієнт ESPHome підключився раніше, ніж прийшло hello v=2:")
        ws = await cs.ws_connect(url, headers={"X-Panel-Secret": "s3"})
        await asyncio.sleep(0.1)
        r7, w7 = await asyncio.open_connection("127.0.0.1", lp)
        m = await ws.receive(); check(m.data == "open", "перше з'єднання — без номера: %r" % m.data)
        await ws.send_str("hello remote=1 rssi=-55 v=2"); await asyncio.sleep(0.2)
        await ws.send_bytes(b"D7"); check(await read_some(r7) == b"D7", "дані без номера йдуть (з'єднання відкрито без номера)")
        await ws.send_str("close 9"); await asyncio.sleep(0.2)
        check(t.writer is not None, "«close 9» (чужий номер) не закрив з'єднання без номера")
        r8, w8 = await asyncio.open_connection("127.0.0.1", lp)
        m = await ws.receive(); check(m.data.startswith("open ") and t.proto == 2, "наступне — з номером: %r" % m.data)
        await ws.send_str("close")                                     # запізніле close без номера — №8 не чіпати
        await asyncio.sleep(0.2); check(t.writer is not None, "запізніле «close» без номера не закрило нумероване")
        await ws.close(); await asyncio.sleep(0.3)
        # ---------- обрив на вимогу (panel_tunnel.reconnect), протокол 2 ----------
        print("обрив з'єднання посеред потоку (reconnect), протокол 2:")
        ws = await cs.ws_connect(url, headers={"X-Panel-Secret": "s3"})
        await ws.send_str("hello remote=1 rssi=-50 v=2"); await asyncio.sleep(0.2)
        ra, wa = await asyncio.open_connection("127.0.0.1", lp)
        m = await ws.receive(); na = t._num(m.data); check(m.data.startswith("open "), "HA → панель: %r" % m.data)
        await ws.send_str("opened %d" % na); await ws.send_bytes(b"DUMP-A-1")
        check(await read_some(ra) == b"DUMP-A-1", "клієнт A отримує потік")
        d0 = t.dropped
        check(t.reconnect() is True, "reconnect() обірвав з'єднання")
        m = await ws.receive(); check(m.data == "close %d" % na, "HA → панель після обриву: %r" % m.data)
        check(await read_some(ra, 1.0) == b"", "клієнт A бачить кінець з'єднання")
        await ws.send_bytes(b"DUMP-A-2-IN-FLIGHT")          # панель ще не обробила close — кадри A в дорозі
        rc, wc = await asyncio.open_connection("127.0.0.1", lp)   # ESPHome перепідключився
        m = await ws.receive(); nc = t._num(m.data); check(nc == na + 1, "HA → панель: %r" % m.data)
        await ws.send_bytes(b"DUMP-A-3-IN-FLIGHT")
        await ws.send_str("opened %d" % nc); await ws.send_bytes(b"HELLO-C")
        got = await read_some(rc); check(got == b"HELLO-C", "новий клієнт C бачить лише своє: %r" % got)
        check(t.dropped - d0 == len(b"DUMP-A-2-IN-FLIGHT") + len(b"DUMP-A-3-IN-FLIGHT"), "хвіст A відкинуто: %d байтів" % (t.dropped - d0))
        await ws.close(); await asyncio.sleep(0.3)
        # ---------- те саме зі старою прошивкою: хвіст потрапляє в нове з'єднання (як було) ----------
        print("той самий обрив зі старою прошивкою (для порівняння):")
        ws = await cs.ws_connect(url, headers={"X-Panel-Secret": "s3"})
        await ws.send_str("hello remote=1 rssi=-60"); await asyncio.sleep(0.2)
        ra, wa = await asyncio.open_connection("127.0.0.1", lp)
        m = await ws.receive(); await ws.send_bytes(b"DUMP-A-1"); await read_some(ra)
        t.reconnect(); m = await ws.receive(); check(m.data == "close", "HA → панель: %r" % m.data)
        rc, wc = await asyncio.open_connection("127.0.0.1", lp)
        m = await ws.receive(); check(m.data == "open", "HA → панель: %r" % m.data)
        await ws.send_bytes(b"DUMP-A-3-IN-FLIGHT"); await ws.send_bytes(b"HELLO-C")
        got = await read_some(rc); check(got.startswith(b"DUMP-A-3"), "стара прошивка: новий клієнт отримав хвіст старого (%r) — саме ця вада" % got[:20])
        await ws.close(); await asyncio.sleep(0.3)
    await t.stop(); await runner.cleanup()
    await switching()
    print("ПОМИЛОК: %d" % len(FAIL)); sys.exit(1 if FAIL else 0)


async def switching():
    """2.4.1: перемикання ESPHome — лише після запуску HA і якщо канал тримається SWITCH_DELAY; «open» у закритий канал."""
    pt.SWITCH_DELAY = 0.3
    lp = free_port(); hp = free_port()
    esp = EspEntry("192.168.1.32")
    hass = Hass([esp], state=CoreState.starting)
    t = pt.Tunnel(hass, Entry(lp)); await t.start()
    app = web.Application(); app.router.add_get("/api/panel_tunnel", t.panel)
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", hp).start()
    url = "http://127.0.0.1:%d/api/panel_tunnel" % hp
    async with ClientSession() as cs:
        print("перемикання ESPHome (2.4.1):")
        # HA ще запускається: канал відкрився й тримається — до «started» не чіпати ESPHome
        ws = await cs.ws_connect(url, headers={"X-Panel-Secret": "s3"})
        await ws.send_str("hello remote=1 rssi=-50 v=2"); await asyncio.sleep(0.6)
        check(hass.config_entries.reloads == [] and esp.data["host"] == "192.168.1.32", "HA запускається — ESPHome не чіпали")
        check(t.hello == "remote=1 rssi=-50 v=2" and t.proto == 2, "hello прочитано одразу, не чекаючи перемикання")
        hass.state = CoreState.running
        for cb in STARTED_CB: cb(hass)
        await asyncio.sleep(0.6)
        check(esp.data["host"] == "127.0.0.1" and len(hass.config_entries.reloads) == 1 and t.switched, "після запуску HA й затримки — ESPHome на каналі")
        await ws.close(); await asyncio.sleep(0.8)
        check(esp.data["host"] == "192.168.1.32" and len(hass.config_entries.reloads) == 2 and not t.switched, "канал закрився — ESPHome напряму")
        # канал на секунду (перевірка «чи вдома»): ESPHome не смикати
        ws = await cs.ws_connect(url, headers={"X-Panel-Secret": "s3"})
        await asyncio.sleep(0.05); await ws.close(); await asyncio.sleep(0.8)
        check(len(hass.config_entries.reloads) == 2 and esp.data["host"] == "192.168.1.32", "короткий канал (0,05 с) — без перезавантажень ESPHome")
        check(t.remote is False and t.ws is None, "після короткого каналу «поза домом» вимкнено")
        # «open» у канал, що саме закривається: клієнт закривається, обробник не падає
        ws = await cs.ws_connect(url, headers={"X-Panel-Secret": "s3"})
        await asyncio.sleep(0.1)
        real = t.ws.send_str
        async def boom(*a, **k): raise ConnectionResetError("Cannot write to closing transport")
        t.ws.send_str = boom
        r9, w9 = await asyncio.open_connection("127.0.0.1", lp)
        e9 = await read_some(r9, 1.0)
        check(e9 == b"" and t.writer is None and t.cur == 0, "збій «open» — клієнта закрито, стан чистий")
        t.ws.send_str = real
        await ws.close(); await asyncio.sleep(0.8)
    await t.stop(); await runner.cleanup()
    # HA перезапустився, запис ESPHome лишився на каналі, а панель каналом не підключилась — повернути напряму
    esp2 = EspEntry("127.0.0.1"); hass2 = Hass([esp2], state=CoreState.running)
    t2 = pt.Tunnel(hass2, Entry(free_port())); await t2.start()
    check(t2.switched is True, "після запуску: запис на каналі — прапорець відповідає")
    await asyncio.sleep(0.6)
    check(esp2.data["host"] == "192.168.1.32" and hass2.config_entries.reloads == ["esp1"], "панелі в каналі немає — ESPHome повернуто напряму")
    await t2.stop()

asyncio.run(main())
