#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Самоперевірка панелі по USB без перезапуску плати (порт — як tools/cmd.py ПОТУЖНОГО РАДІО).
  panel.py shot файл.png            — знімок екрана (RGB565 з панелі → PNG; те, що малює LVGL)
  panel.py lcdshot файл.png         — справжній знімок: пам'ять самої матриці ILI9341 (RAMRD)
  panel.py tap X Y [мс]             — натиск у точку (екран 320×240, лівий верхній кут — 0,0)
  panel.py drag X1 Y1 X2 Y2 [мс]   — проведення пальцем
  panel.py cmd "page 1"            — команда панелі: page N, demo N, perf
  panel.py seq "page 0; wait 1; shot a.png; tap 120 220; wait 0.5; shot b.png"   — кілька кроків одним відкриттям"""
import fcntl, glob, os, re, select, struct, subprocess, sys, termios, time


def open_port():
    port = os.environ.get("PORT") or sorted(glob.glob("/dev/cu.usbmodem*"))[0]
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    a = termios.tcgetattr(fd)
    a[0] = a[1] = a[3] = 0
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[4] = a[5] = termios.B115200
    a[6][termios.VMIN] = 0
    a[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, a)
    fcntl.ioctl(fd, 0x8004746d, struct.pack("I", 0x002 | 0x004))  # TIOCMBIC: зняти DTR і RTS — без перезапуску
    time.sleep(0.3)
    read_for(fd, 0.2)
    return fd


def read_for(fd, secs):
    out = b""
    end = time.time() + secs
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                out += os.read(fd, 65536)
            except OSError:
                pass
    return out


def read_until(fd, pred, timeout):
    out = b""
    end = time.time() + timeout
    while time.time() < end and not pred(out):
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try:
                out += os.read(fd, 65536)
            except OSError:
                pass
    return out


def send(fd, line):
    os.write(fd, (line + "\n").encode())


def reply(fd, timeout=5.0):
    buf = read_until(fd, lambda b: b"\n@@ " in b and b.split(b"\n@@ ", 1)[1].find(b"\n") >= 0, timeout)
    if b"\n@@ " not in buf:
        return None
    return buf.split(b"\n@@ ", 1)[1].split(b"\n", 1)[0].decode("utf-8", "replace").strip()


def write_bmp(path, w, h, rgb):
    row = w * 3
    pad = (4 - row % 4) % 4
    size = 54 + (row + pad) * h
    hdr = b"BM" + struct.pack("<IHHI", size, 0, 0, 54) + struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 24, 0, size - 54, 2835, 2835, 0, 0)
    with open(path, "wb") as f:
        f.write(hdr)
        for y in range(h):
            f.write(rgb[y * row:(y + 1) * row] + b"\0" * pad)


def shot(fd, path, cmd="shot"):
    read_for(fd, 0.05)
    send(fd, cmd)
    def done(b):
        i = b.find(b"@@SHOT ")
        if i < 0:
            return False
        j = b.find(b"\n", i)
        if j < 0:
            return False
        n = int(b[i:j].split()[4])
        return len(b) >= j + 1 + n
    buf = read_until(fd, done, 15)
    i = buf.find(b"@@SHOT ")
    if i < 0:
        print("знімка немає:", buf[-200:])
        return False
    j = buf.find(b"\n", i)
    _, w, h, fmt, n = buf[i:j].split()
    w, h, n = int(w), int(h), int(n)
    px = buf[j + 1:j + 1 + n]
    if len(px) < n:
        print("знімок неповний:", len(px), "з", n)
        return False
    rgb = bytearray(w * h * 3)
    for k in range(w * h):
        v = px[2 * k] | (px[2 * k + 1] << 8)
        r, g, b = (v >> 11) & 31, (v >> 5) & 63, v & 31
        rgb[3 * k + 0] = b << 3 | b >> 2          # BMP: B, G, R
        rgb[3 * k + 1] = g << 2 | g >> 4
        rgb[3 * k + 2] = r << 3 | r >> 2
    bmp = path[:-4] + ".bmp" if path.endswith(".png") else path
    write_bmp(bmp, w, h, bytes(rgb))
    if path.endswith(".png"):
        subprocess.run(["sips", "-s", "format", "png", bmp, "--out", path], capture_output=True)
        os.remove(bmp)
    print("знімок:", path)
    return True


def step(fd, s):
    s = s.strip()
    if not s:
        return
    a = s.split()
    if a[0] == "wait":
        time.sleep(float(a[1]))
    elif a[0] == "log":   # log СЕКУНД [слово] — рядки журналу за цей час (з цим словом)
        data = read_for(fd, float(a[1])).decode("utf-8", "replace")
        for line in data.splitlines():
            line = re.sub(r"\x1b\[[0-9;]*m", "", line).rstrip()
            if line and (len(a) < 3 or a[2] in line):
                print(line)
    elif a[0] == "shot":
        shot(fd, a[1] if len(a) > 1 else "shot.png")
    elif a[0] == "lcdshot":   # справжній знімок із пам'яті екрана (≈1 с: читання на 4 МГц)
        shot(fd, a[1] if len(a) > 1 else "lcd.png", "lcdshot")
    elif a[0] in ("tap", "drag"):
        send(fd, s)
        r = reply(fd, 8)
        print(s, "→", r)
    else:
        send(fd, s)
        print(s, "→", reply(fd, 5))


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(1)
    fd = open_port()
    try:
        if args[0] == "seq":
            for s in " ".join(args[1:]).split(";"):
                step(fd, s)
        elif args[0] == "cmd":
            step(fd, " ".join(args[1:]))
        else:
            step(fd, " ".join(args))
    finally:
        os.close(fd)
