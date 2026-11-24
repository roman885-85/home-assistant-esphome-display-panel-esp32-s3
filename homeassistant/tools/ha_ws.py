# -*- coding: utf-8 -*-
"""Клієнт WebSocket API Home Assistant без сторонніх пакетів (лише stdlib).

Використання:
  /usr/bin/python3 ha_ws.py '{"type": "config/entity_registry/list"}'
  /usr/bin/python3 ha_ws.py --file команди.json      # масив команд, відповіді — масивом
  /usr/bin/python3 ha_ws.py --sub '{"type": "subscribe_events"}' --seconds 10

Токен — з ~/.ha-token (chmod 600) або змінної HA_TOKEN. Адреса — HA_URL (типово http://homeassistant.local:8123; поза домом — https://ha.example.com).
Увага: на macOS лише системний /usr/bin/python3 бачить локальну мережу (python.org-версія дає «No route to host»).
"""
import base64, json, os, socket, struct, sys, time
from urllib.parse import urlparse

HA_URL = os.environ.get("HA_URL", "http://homeassistant.local:8123")

def token():
    t = os.environ.get("HA_TOKEN")
    if t:
        return t.strip()
    with open(os.path.expanduser("~/.ha-token")) as f:
        return f.read().strip()

class WS:
    def __init__(self, url, timeout=60):
        u = urlparse(url)
        tls = u.scheme in ("https", "wss")
        self.host, self.port = u.hostname, u.port or (443 if tls else 80)
        self.sock = socket.create_connection((self.host, self.port), timeout=timeout)
        if tls:  # зовнішня адреса HA (cloudflared) — лише через TLS
            import ssl
            self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=self.host)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET /api/websocket HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n") % (self.host, self.port, key)
        self.sock.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise IOError("з'єднання закрито під час рукостискання")
            resp += chunk
        head, self.buf = resp.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise IOError("немає 101: %r" % head[:200])

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(1 << 16)
            if not chunk:
                raise IOError("з'єднання закрито")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, obj, opcode=1):
        data = json.dumps(obj, ensure_ascii=False).encode() if opcode == 1 else obj
        hdr = bytes([0x80 | opcode])
        n = len(data)
        if n < 126:
            hdr += bytes([0x80 | n])
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            hdr += bytes([0x80 | 127]) + struct.pack("!Q", n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(hdr + mask + masked)

    def recv(self):
        parts = []
        while True:
            b1, b2 = self._read(2)
            fin, op, n = b1 & 0x80, b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            mask = self._read(4) if b2 & 0x80 else None
            payload = self._read(n)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if op == 9:          # ping → pong
                self.send(payload, opcode=10); continue
            if op == 10:
                continue
            if op == 8:
                raise IOError("сервер закрив з'єднання")
            parts.append(payload)
            if fin:
                return json.loads(b"".join(parts).decode())

# Cloudflare перед зовнішньою адресою відкидає підпис «Python-urllib» (403) — даємо звичайний.
UA = "Mozilla/5.0 (Macintosh) ha-tools/1.0"

def rest(method, path, body=None, timeout=90):
    """REST API HA з токеном і підписом клієнта; повертає розібраний JSON (або None)."""
    import urllib.request
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(HA_URL + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return json.loads(raw) if raw else None

def rest_text(method, path, body=None, timeout=90):
    """Те саме, але відповідь — текст як є (/api/template повертає не JSON, а сам результат шаблону)."""
    import urllib.request
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(HA_URL + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")

class HA:
    def __init__(self, url=HA_URL):
        self.ws = WS(url)
        m = self.ws.recv()
        assert m.get("type") == "auth_required", m
        self.ws.send({"type": "auth", "access_token": token()})
        m = self.ws.recv()
        if m.get("type") != "auth_ok":
            raise SystemExit("авторизація не вдалася: %s" % m)
        self.version = m.get("ha_version")
        self.next_id = 1

    def call(self, msg):
        msg = dict(msg); msg["id"] = self.next_id; self.next_id += 1
        self.ws.send(msg)
        while True:
            r = self.ws.recv()
            if r.get("id") == msg["id"] and r.get("type") == "result":
                return r
            # події від підписок і т.п. — пропускаємо

    def events(self, msg, seconds):
        msg = dict(msg); msg["id"] = self.next_id; self.next_id += 1
        self.ws.send(msg)
        end = time.time() + seconds
        self.ws.sock.settimeout(1)
        out = []
        while time.time() < end:
            try:
                out.append(self.ws.recv())
            except socket.timeout:
                pass
        return out

if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__); sys.exit(1)
    ha = HA()
    if a[0] == "--file":
        cmds = json.load(open(a[1]))
        print(json.dumps([ha.call(c) for c in cmds], ensure_ascii=False, indent=1))
    elif a[0] == "--sub":
        secs = float(a[a.index("--seconds") + 1]) if "--seconds" in a else 10
        print(json.dumps(ha.events(json.loads(a[1]), secs), ensure_ascii=False, indent=1))
    elif a[0] == "--version":
        print(ha.version)
    else:
        print(json.dumps(ha.call(json.loads(a[0])), ensure_ascii=False, indent=1))
