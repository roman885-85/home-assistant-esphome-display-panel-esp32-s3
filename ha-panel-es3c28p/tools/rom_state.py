#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Що з платою, яка «темна й не в мережі» (14.11.2026: панель зникла в мить перезапуску HA, екран темний).

  /usr/bin/python3 tools/rom_state.py [порт]          # порт типово — перший /dev/cu.usbmodem*

НІЧОГО не перезапускає й не пише: порт відкривається без DTR/RTS (як tools/panel.py — інакше рідний USB ESP32-S3
скидає плату й стан губиться), далі лише читання.
  1. 4 с слухає порт: програма панелі пише журнал, завантажувач ПЗП у колі невдалих запусків — рядки «rst:0x… boot:0x…».
  2. Якщо тихо — питає завантажувач ПЗП його ж мовою (SLIP: SYNC, READ_REG): відповів — плата в режимі завантаження.
     Тоді читає: причину останнього скидання, защіпнуті при скиданні виводи (GPIO0 — режим запуску, GPIO45 — напруга
     пам'яті VDD_SPI: на цій платі на GPIO45 підсвітка!), ознаку «примусово в завантажувач» і запобіжники VDD_SPI.
Висновок — словами. Після цього плату можна перезапускати (кнопка RST або живлення) і дивитись запуск: tools/boot_log.py."""
import fcntl, glob, os, select, struct, subprocess, sys, termios, time

RESET = {1: "увімкнення живлення", 3: "програмний перезапуск (esp_restart, паніка)", 5: "вихід із глибокого сну",
         7: "сторож таймера 0 (уся система)", 8: "сторож таймера 1 (уся система)", 9: "сторож RTC (уся система)",
         11: "сторож таймера 0 (ядро)", 12: "програмний перезапуск ядра", 13: "сторож RTC (ядро)",
         15: "просідання живлення (brownout)", 16: "сторож RTC — скидання з перечитуванням виводів запуску",
         17: "сторож таймера 1 (ядро)", 18: "супер-сторож", 19: "збій тактового генератора", 20: "помилка запобіжників",
         21: "скидання з USB (порт: RTS)", 22: "скидання з USB (JTAG)", 23: "збій живлення (glitch)"}
REG_RESET, REG_STRAP, REG_OPT1, REG_EFUSE_VDD = 0x60008038, 0x60004038, 0x6000812C, 0x60007034


def open_port(port):
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    fcntl.ioctl(fd, 0x8004746d, struct.pack("I", 0x002 | 0x004))  # TIOCMBIC: зняти DTR і RTS одразу — без перезапуску
    a = termios.tcgetattr(fd)
    a[0] = a[1] = a[3] = 0
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[4] = a[5] = termios.B115200
    a[6][termios.VMIN] = 0
    a[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, a)
    fcntl.ioctl(fd, 0x8004746d, struct.pack("I", 0x002 | 0x004))
    return fd


def read_for(fd, secs):
    out, end = b"", time.time() + secs
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try:
                out += os.read(fd, 4096)
            except OSError:
                break
    return out


def slip(data):
    return b"\xc0" + data.replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc") + b"\xc0"


def unslip(buf):
    frames, cur, on = [], b"", False
    i = 0
    while i < len(buf):
        c = buf[i:i + 1]
        if c == b"\xc0":
            if on and cur:
                frames.append(cur)
            cur, on = b"", True
        elif on:
            if c == b"\xdb" and i + 1 < len(buf):
                i += 1
                cur += b"\xc0" if buf[i:i + 1] == b"\xdc" else b"\xdb"
            else:
                cur += c
        i += 1
    return frames


def command(fd, op, data, timeout=1.0):
    os.write(fd, slip(struct.pack("<BBHI", 0, op, len(data), 0) + data))
    buf, end = b"", time.time() + timeout
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                buf += os.read(fd, 4096)
            except OSError:
                break
            for f in unslip(buf):
                if len(f) >= 8 and f[0] == 1 and f[1] == op:
                    return struct.unpack("<I", f[4:8])[0], f[8:]
    return None, buf


def sync(fd):
    for _ in range(5):
        v, _ = command(fd, 0x08, b"\x07\x07\x12\x20" + b"\x55" * 32, 0.4)
        if v is not None:
            read_for(fd, 0.2)   # на SYNC завантажувач відповідає кілька разів — дочитати
            return True
    return False


def read_reg(fd, addr):
    v, _ = command(fd, 0x0A, struct.pack("<I", addr))
    return v


def main():
    ports = [sys.argv[1]] if len(sys.argv) > 1 else sorted(glob.glob("/dev/cu.usbmodem*"))
    if not ports:
        sys.exit("порту плати немає (/dev/cu.usbmodem*): кабель без даних, плата без живлення або процесор стоїть так, що й USB мовчить")
    port = ports[0]
    busy = subprocess.run(["lsof", port], capture_output=True, text=True).stdout.strip()
    if busy:
        sys.exit("порт %s зайнятий іншою програмою — не чіпаю:\n%s" % (port, busy))
    print("порт:", port)
    fd = open_port(port)
    text = read_for(fd, 4.0)
    if text.strip(b"\x00\r\n "):
        s = text.decode("utf-8", "replace")
        print("плата сама щось пише (%d Б за 4 с):" % len(text))
        print("\n".join("   " + l for l in s.splitlines()[-25:]))
        if "rst:0x" in s:
            print("висновок: завантажувач ПЗП у колі запусків — дивитись рядки «rst:… boot:…» вище (причина скидання й режим запуску)")
        else:
            print("висновок: процесор працює й пише журнал — отже темний екран і мовчання мережі вже в самій програмі")
        return
    print("плата мовчить 4 с — питаю завантажувач ПЗП (лише читання)")
    if not sync(fd):
        print("завантажувач ПЗП не відповів: плата не в режимі завантаження. Процесор або завис у програмі (USB живий, а коду немає),")
        print("або порт не її. Далі — перезапуск кнопкою RST із записом запуску: tools/boot_log.py")
        return
    print("завантажувач ПЗП ВІДПОВІВ: плата в режимі завантаження (програма не запущена — тому екран темний і мережі немає)")
    rs, st, o1, ef = read_reg(fd, REG_RESET), read_reg(fd, REG_STRAP), read_reg(fd, REG_OPT1), read_reg(fd, REG_EFUSE_VDD)
    if rs is not None:
        print("причина останнього скидання: ядро 0 — %d (%s), ядро 1 — %d (%s)   [RTC_CNTL_RESET_STATE = 0x%08x]" % (
            rs & 63, RESET.get(rs & 63, "?"), (rs >> 6) & 63, RESET.get((rs >> 6) & 63, "?"), rs))
    if st is not None:
        print("виводи, защіпнуті при скиданні: 0x%04x — GPIO0 %s; GPIO45 (підсвітка) %s" % (
            st & 0xFFFF, "високий (звичайний запуск)" if st & 8 else "НИЗЬКИЙ (режим завантаження)",
            "ВИСОКИЙ → пам'ять на 1,8 В" if st & 16 else "низький → пам'ять на 3,3 В"))
    if o1 is not None:
        print("ознака «примусово в завантажувач» (ставить USB-порт сигналом DTR або програма): %s" % ("ТАК" if o1 & 1 else "ні"))
    if ef is not None:
        print("запобіжники VDD_SPI: FORCE=%d TIEH=%d XPD=%d → %s" % (
            (ef >> 6) & 1, (ef >> 5) & 1, (ef >> 4) & 1,
            "напругу задають запобіжники, GPIO45 на неї не впливає" if ef & 64 else "напругу пам'яті вибирає GPIO45 при скиданні"))
    os.close(fd)


if __name__ == "__main__":
    main()
