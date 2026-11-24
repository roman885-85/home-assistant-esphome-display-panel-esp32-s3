# -*- coding: utf-8 -*-
"""Перевірка, що до комп'ютера підключена саме потрібна плата (за MAC). Код виходу 0 — та, 3 — інша, 2 — немає порту."""
import glob, re, subprocess, sys
WANT = sys.argv[1].lower() if len(sys.argv) > 1 else "aa:bb:cc:dd:ee:05"
ports = sorted(glob.glob("/dev/cu.usbmodem*"))
if not ports:
    print("порт не знайдено"); sys.exit(2)
port = ports[0]
out = subprocess.run([sys.executable, "-m", "esptool", "--chip", "esp32s3", "-p", port, "--before", "default_reset", "--after", "no_reset", "read_mac"],
                     capture_output=True, text=True).stdout
m = re.search(r"MAC:\s*([0-9a-f:]{17})", out, re.I)
mac = m.group(1).lower() if m else None
print("порт", port, "MAC", mac)
sys.exit(0 if mac == WANT else 3)
