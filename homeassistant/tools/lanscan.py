# Пошук пристроїв у підмережі: хто відповідає на типових портах інверторів/ESPHome/MQTT
import asyncio, sys
net = sys.argv[1] if len(sys.argv) > 1 else "192.168.1."
PORTS = [80, 502, 1883, 6053, 8899, 8080, 8000, 23, 4196, 8123]
res = {}
async def probe(sem, h, p):
    async with sem:
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection(h, p), 0.7)
            res.setdefault(h, []).append(p); w.close()
        except Exception:
            pass
async def main():
    sem = asyncio.Semaphore(400)
    await asyncio.gather(*(probe(sem, net + str(i), p) for i in range(1, 255) for p in PORTS))
    for h in sorted(res, key=lambda x: int(x.split(".")[-1])):
        print(h, sorted(res[h]))
asyncio.run(main())
