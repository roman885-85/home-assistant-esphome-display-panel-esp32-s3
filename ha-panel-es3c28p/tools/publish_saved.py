#!/usr/bin/python3
# Встановити через HA збережену збірку (а не ту, що зараз у теці збирання): publish_saved.py ТЕКА "що нового"
import sys, os
d = os.path.abspath(sys.argv[1]); summary = sys.argv[2]
sys.path.insert(0, os.path.expanduser("~/Documents/ha-panel-es3c28p/tools"))
import publish_ota as P
P.OTA_BIN = os.path.join(d, "firmware.ota.bin")
P.BUILD_INFO = os.path.join(d, "build_info_data.cpp")
import publish_ota_remote as R
sys.argv = ["publish_ota_remote.py", "--install", summary]
R.main()
