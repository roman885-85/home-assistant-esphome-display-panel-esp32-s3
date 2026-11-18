# -*- coding: utf-8 -*-
"""Локальна перевірка сторожа зовнішнього доступу panel_tunnel (12.11, Т112) без HA.
  /usr/bin/python3 tools/tests/panel_tunnel_watch_test.py   — потрібен лише Python; aiohttp замінено заглушкою"""
import asyncio, os, sys, types, importlib.util, time

def mod(name, **kw):
    m = types.ModuleType(name); m.__dict__.update(kw); sys.modules[name] = m; return m
class HomeAssistantView:
    url = ""; name = ""; requires_auth = True
class _Any:
    def __getattr__(self, k): return _Any()
    def __call__(self, *a, **k): return _Any()
mod("homeassistant"); mod("homeassistant.components"); mod("homeassistant.helpers")
mod("homeassistant.components.http", HomeAssistantView=HomeAssistantView)
mod("homeassistant.config_entries", ConfigEntry=object)
mod("homeassistant.core", HomeAssistant=object, callback=lambda f: f, CoreState=_Any())
mod("homeassistant.helpers.start", async_at_started=lambda h, cb: None)
mod("homeassistant.helpers.dispatcher", async_dispatcher_send=lambda *a, **k: None)
if "aiohttp" not in sys.modules:
    try:
        import aiohttp  # noqa: F401
    except ImportError:
        mod("aiohttp", WSMsgType=_Any(), web=_Any(), ClientTimeout=lambda **k: None)

class Resp:
    def __init__(self, status, delay): self.status, self.delay = status, delay
    async def __aenter__(self):
        await asyncio.sleep(self.delay); return self
    async def __aexit__(self, *a): return False
    async def read(self): return b""
class Session:
    """Відповіді за адресою: зовнішня → ext (код або виняток), локальна → (код, затримка)."""
    def __init__(self): self.ext = 200; self.local = (200, 0.0)
    def get(self, url, **k):
        if "127.0.0.1" in url: return Resp(self.local[0], self.local[1])
        if isinstance(self.ext, Exception): raise self.ext
        return Resp(self.ext, 0.0)
SESSION = Session()
mod("homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda h: SESSION)
path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "custom_components", "panel_tunnel", "__init__.py")
spec = importlib.util.spec_from_file_location("panel_tunnel", path, submodule_search_locations=[])
pt = importlib.util.module_from_spec(spec); sys.modules["panel_tunnel"] = pt; spec.loader.exec_module(pt)
pt.START_RETRY_SEC = 0.01

class Services:
    def __init__(self): self.calls = []; self.start_fail = 0
    async def async_call(self, domain, service, data=None, blocking=False):
        self.calls.append((domain, service))
        if (domain, service) == ("hassio", "addon_stop") and self.stop_exc: raise self.stop_exc
        if (domain, service) == ("hassio", "addon_start") and self.start_fail > 0:
            self.start_fail -= 1; raise RuntimeError("Another job is running for job group")
    stop_exc = None
class States:
    def get(self, e): return None
class Http: server_port = 8123
class Hass:
    def __init__(self): self.services = Services(); self.states = States(); self.http = Http(); self.loop = asyncio.get_event_loop()

FAIL = []
def check(cond, msg):
    print(("  ✓ " if cond else "  ✗ ") + msg); (None if cond else FAIL.append(msg))

async def cycle(w, n):
    """n обертів циклу сторожа без пауз (тіло _run між sleep)."""
    for _ in range(n):
        ok = await w._check(); w.checks += 1
        if ok: w.fails = 0; w.last_ok = time.monotonic()
        elif not w.state.startswith("код ") and await w._local_slow(): w.state += " (сам HA відповідає повільно — тунель не чіпаю)"
        else:
            w.fails += 1
            if w.fails >= pt.WATCH_FAILS and time.monotonic() - w.last_restart > pt.WATCH_COOLDOWN:
                w.fails = 0 if await w._restart_addon() else pt.WATCH_FAILS - 1

async def main():
    orig_sleep = asyncio.sleep
    async def fast_sleep(t, *a): await orig_sleep(min(t, 0.01))
    pt.asyncio.sleep = fast_sleep
    # цикл у тесті має збігатися з кодом сторожа
    src = open(path, encoding="utf-8").read()
    check('elif not self.state.startswith("код ") and await self._local_slow():' in src and "self.fails = 0 if await self._restart_addon() else WATCH_FAILS - 1" in src,
          "цикл сторожа в коді той самий, що перевіряється тут")
    print("1. Тунель мертвий (Cloudflare 530), запуск вдається одразу")
    h = Hass(); w = pt.ExternalWatch(h, "https://x/manifest.json", "addon"); SESSION.ext = 530; SESSION.local = (200, 0.0)
    await cycle(w, 2)
    check(w.restarts == 1 and h.services.calls.count(("hassio", "addon_start")) == 1 and w.fails == 0, "два провали → один перезапуск, лічильник з нуля")
    print("2. Запуск після зупинки двічі відхилено («Another job is running»), третя спроба вдала")
    h = Hass(); h.services.start_fail = 2; w = pt.ExternalWatch(h, "https://x/manifest.json", "addon")
    await cycle(w, 2)
    check(h.services.calls.count(("hassio", "addon_start")) == 3 and w.fails == 0 and w.last_restart != pt.NEVER, "три спроби запуску, доповнення запущено")
    print("3. Запуск не вдається зовсім (6 спроб) — пауза знята, наступна перевірка пробує знову")
    h = Hass(); h.services.start_fail = 99; w = pt.ExternalWatch(h, "https://x/manifest.json", "addon")
    await cycle(w, 2)
    n1 = h.services.calls.count(("hassio", "addon_start"))
    check(n1 == pt.START_TRIES and w.last_restart == pt.NEVER and w.fails == pt.WATCH_FAILS - 1, "6 спроб, пауза 15 хв знята, наступний провал знову веде до перезапуску")
    h.services.start_fail = 0
    await cycle(w, 1)
    check(h.services.calls.count(("hassio", "addon_start")) == n1 + 1 and w.fails == 0, "наступна перевірка (через 5 хв) запускає доповнення")
    print("4. Як 12.11 20:15: зовнішня перевірка без відповіді, а сам HA відповідає повільно — тунель не чіпати")
    h = Hass(); w = pt.ExternalWatch(h, "https://x/manifest.json", "addon"); SESSION.ext = asyncio.TimeoutError(); SESSION.local = (200, 6.0)
    pt.asyncio.sleep = orig_sleep   # тут затримка локальної відповіді має бути справжньою
    t0 = time.monotonic(); await cycle(w, 2)
    check(w.restarts == 0 and w.fails == 0 and ("hassio", "addon_stop") not in h.services.calls, "жодного перезапуску (стан: %s)" % w.state)
    print("5. Зовнішня перевірка без відповіді, сам HA швидкий — це тунель: перезапуск")
    pt.asyncio.sleep = fast_sleep
    h = Hass(); w = pt.ExternalWatch(h, "https://x/manifest.json", "addon"); SESSION.ext = asyncio.TimeoutError(); SESSION.local = (200, 0.0)
    await cycle(w, 2)
    check(w.restarts == 1, "перезапуск є")
    print("6. Усе гаразд — нічого не чіпати")
    h = Hass(); w = pt.ExternalWatch(h, "https://x/manifest.json", "addon"); SESSION.ext = 200
    await cycle(w, 3)
    check(w.restarts == 0 and not h.services.calls, "жодного виклику")
    print("\nПІДСУМОК: %s" % ("усе гаразд" if not FAIL else "ЗБОЇ: " + "; ".join(FAIL)))
    return 1 if FAIL else 0

sys.exit(asyncio.run(main()))
