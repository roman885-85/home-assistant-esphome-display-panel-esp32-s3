#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Команди в терміналі доповнення «Terminal & SSH» (core_ssh) через ingress HA — коли комп'ютер поза домом і HA
не може сам забрати файли з комп'ютера (ha_put.py), а доступ є лише через зовнішню адресу (Cloudflare).

  HA_URL=https://ha.example.com ha_term.py --peek            — показати, що зараз на екрані терміналу
  HA_URL=… ha_term.py --cmd 'команда' [--wait 20] [--until ТЕКСТ]       — набрати команду, показати вивід
  HA_URL=… ha_term.py --put ЛОКАЛЬНИЙ_ФАЙЛ /tmp/шлях                  — передати файл (base64 рядками) і звірити md5

Протокол ttyd: перше повідомлення — JSON {AuthToken, columns, rows}; далі '0'+байти — введення; від сервера
'0'+байти — вивід. Термінал доповнення — tmux (сесія спільна з браузером власника): команди виконуються в
тому ж вікні, лише коли там проста оболонка («$» в останньому рядку). Сесія ingress — з WS supervisor/api /ingress/session (токен ~/.ha-token)."""
import base64, hashlib, json, os, re, socket, ssl, struct, sys, time
from urllib.parse import urlparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ha_ws

ADDON = "core_ssh"
ANSI = re.compile(rb"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b[()][0-9A-Za-z]|\x1b[=>78DEHMNOZc]|\x0f|\x0e")


def supervisor(ha, endpoint, method="get"):
    r = ha.call({"type": "supervisor/api", "endpoint": endpoint, "method": method})
    if not r.get("success"):
        sys.exit("supervisor/api %s: %s" % (endpoint, r.get("error")))
    return r["result"]


class TTY:
    def __init__(self, cols=230, rows=60):
        ha = ha_ws.HA()
        sess = supervisor(ha, "/ingress/session", "post")["session"]
        info = supervisor(ha, "/addons/%s/info" % ADDON)
        if info.get("state") != "started":
            sys.exit("доповнення %s не запущене (%s)" % (ADDON, info.get("state")))
        path = info["ingress_url"].rstrip("/") + "/ws"
        u = urlparse(ha_ws.HA_URL)
        tls = u.scheme == "https"
        host, port = u.hostname, u.port or (443 if tls else 80)
        s = socket.create_connection((host, port), timeout=30)
        if tls:
            s = ssl.create_default_context().wrap_socket(s, server_hostname=host)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: tty\r\n"
               "Cookie: ingress_session=%s\r\nUser-Agent: %s\r\nOrigin: %s://%s\r\n\r\n") % (
            path, host, key, sess, ha_ws.UA, u.scheme, host)
        s.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            c = s.recv(4096)
            if not c:
                sys.exit("ingress: з'єднання закрито під час рукостискання")
            resp += c
        head, self.buf = resp.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            sys.exit("ingress: немає 101: %r" % head[:300])
        self.s = s
        self.out = b""
        self._send(json.dumps({"AuthToken": "", "columns": cols, "rows": rows}).encode())

    def _send(self, data, opcode=2):
        hdr = bytes([0x80 | opcode])
        n = len(data)
        if n < 126:
            hdr += bytes([0x80 | n])
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            hdr += bytes([0x80 | 127]) + struct.pack("!Q", n)
        mask = os.urandom(4)
        self.s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _read(self, n):
        while len(self.buf) < n:
            c = self.s.recv(1 << 16)
            if not c:
                raise IOError("з'єднання закрито")
            self.buf += c
        o, self.buf = self.buf[:n], self.buf[n:]
        return o

    def pump(self, seconds, until=None):
        """Читати вивід seconds секунд (або доки в очищеному виводі не з'явиться until)."""
        end = time.time() + seconds
        while time.time() < end:
            self.s.settimeout(max(0.05, min(1.0, end - time.time())))
            try:
                b1, b2 = self._read(2)
            except (socket.timeout, ssl.SSLError):
                if until and re.search(until, self.text()):
                    return True
                continue
            self.s.settimeout(30)
            op, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            p = self._read(n)
            if op == 9:
                self._send(p, opcode=10)
            elif op == 8:
                raise IOError("сервер закрив з'єднання")
            elif op in (1, 2, 0) and p[:1] == b"0":
                self.out += p[1:]
            if until and re.search(until, self.text()):
                return True
        return False

    def text(self):
        return ANSI.sub(b"", self.out).replace(b"\r", b"").decode("utf-8", "replace")

    def keys(self, data: bytes, pause=0.25):
        self._send(b"0" + data)
        time.sleep(pause)

    def line(self, cmd: str, pause=0.25):
        self.keys(cmd.encode() + b"\r", pause)


def new_window(t):
    """Друкувати лише в простій оболонці: останній рядок екрана — запрошення «$». Інакше (у вікні щось
    працює, напр. журнал) — не втручатись."""
    t.pump(2.5)
    # рядок стану tmux (« *1  [bash]  Tue 11-10 16:23») — не вміст вікна
    bar = re.compile(r"\s*\*?\d+\s+\[[^\]]*\]\s+\w{3} \d\d-\d\d \d\d:\d\d")
    lines = [bar.sub("", l) for l in t.text().split("\n")]
    lines = [l for l in lines if l.strip()]
    last = lines[-1].rstrip() if lines else ""
    if not last.endswith("$"):
        sys.exit("термінал зайнятий (останній рядок: %r) — не друкую" % last[-120:])
    t.out = b""
    return True


def close_window(t, is_tmux):
    t.line("clear", 0.3)


def main():
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    t = TTY()
    if a[0] == "--peek":
        t.pump(3)
        print(t.text()[-3000:])
        return
    is_tmux = new_window(t)
    try:
        if a[0] == "--cmd":
            wait = float(a[a.index("--wait") + 1]) if "--wait" in a else 15
            until = a[a.index("--until") + 1] if "--until" in a else None
            t.line(a[1])
            t.pump(wait, until)
            print(t.text()[-6000:])
        elif a[0] == "--put":
            src, dst = a[1], a[2]
            data = open(src, "rb").read()
            md5 = hashlib.md5(data).hexdigest()
            b64 = base64.b64encode(data).decode()
            # 13.11: між рядками — читати вивід (pump), а не просто чекати: інакше сервер не отримує відповіді на свої
            # «ping» і за ~7 с закриває з'єднання (так обірвалась передача 31 КБ). Обрив — нове з'єднання й продовження
            # з того місця, яке вже записано у файл (розмір звіряється).
            STEP = 800
            t.line("rm -f %s.b64" % dst, 0.1)
            t.pump(0.8)
            sent, tries = 0, 0
            while sent < len(b64):
                try:
                    t.line("printf %%s '%s' >> %s.b64" % (b64[sent:sent + STEP], dst), 0.05)
                    t.pump(0.3)
                    t.out = b""
                    sent += STEP
                except (IOError, OSError) as err:
                    tries += 1
                    if tries > 10:
                        sys.exit("передача обривається раз у раз (%s) — зупиняюсь на %d з %d" % (err, sent, len(b64)))
                    print("обрив на %d з %d (%s) — нове з'єднання" % (sent, len(b64), err))
                    time.sleep(3)
                    t = TTY()
                    t.keys(b"\x03", 0.3)                     # якщо в рядку лишився недописаний текст — скасувати
                    new_window(t)
                    t.line("clear; echo \"@@SZ $(( $(cat %s.b64 2>/dev/null | wc -c) + 0 ))@@\"" % dst, 0.1)
                    t.pump(15, r"@@SZ \d+@@")
                    m = re.search(r"@@SZ (\d+)@@", t.text())
                    have = int(m.group(1)) if m else -1
                    t.out = b""
                    if have >= 0 and have % STEP == 0 and have <= len(b64):
                        sent = have
                    else:                                      # незрозумілий стан файлу — спочатку
                        t.line("rm -f %s.b64" % dst, 0.1)
                        t.pump(0.8)
                        sent = 0
            t.pump(1.5)
            t.out = b""
            t.line("clear; base64 -d %s.b64 > %s && echo \"@@PUT $(md5sum < %s | cut -c1-32) $(wc -c < %s)@@\"" % (dst, dst, dst, dst))
            t.pump(20, r"@@PUT [0-9a-f]{32} *\d+@@")
            m = re.search(r"@@PUT ([0-9a-f]{32}) *(\d+)@@", t.text())
            got = m.group(1) if m else None
            print("%s: локально md5 %s (%d байт), у HA %s" % (dst, md5, len(data), m.group(0) if m else "немає відповіді"))
            if got != md5:
                sys.exit("НЕ ЗБІГЛОСЯ")
            print("збіглося")
    finally:
        close_window(t, is_tmux)
        t.pump(1.0)


if __name__ == "__main__":
    main()
