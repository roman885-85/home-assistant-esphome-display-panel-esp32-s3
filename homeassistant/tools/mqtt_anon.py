# Мінімальна перевірка MQTT 3.1.1: чи пускає брокер без логіна
import socket, struct, sys, time
host = sys.argv[1]; port = int(sys.argv[2]) if len(sys.argv) > 2 else 1883
def enc_str(s):
    b = s.encode(); return struct.pack("!H", len(b)) + b
def remlen(n):
    out = b""
    while True:
        d = n % 128; n //= 128
        if n: d |= 0x80
        out += bytes([d])
        if not n: return out
vh = enc_str("MQTT") + bytes([4, 0x02]) + struct.pack("!H", 30)
pl = enc_str("claude-probe-%d" % int(time.time()))
pkt = bytes([0x10]) + remlen(len(vh + pl)) + vh + pl
s = socket.create_connection((host, port), timeout=5)
s.sendall(pkt)
r = s.recv(4)
codes = {0: "ПРИЙНЯТО (анонімний вхід дозволено)", 1: "bad protocol", 2: "id rejected", 3: "server unavailable", 4: "bad user/pass", 5: "НЕ АВТОРИЗОВАНО (потрібен логін)"}
print("CONNACK raw:", r.hex(), "->", codes.get(r[3], r[3]) if len(r) >= 4 else "?")
s.close()
