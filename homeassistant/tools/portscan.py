# Швидке TCP-сканування всіх портів одного хоста
import asyncio, sys
host = sys.argv[1]
lo, hi = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else (1, 65535)
sem = None
found = []
async def probe(p):
    async with sem:
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection(host, p), 0.8)
            found.append(p); w.close()
        except Exception:
            pass
async def main():
    global sem
    sem = asyncio.Semaphore(600)
    await asyncio.gather(*(probe(p) for p in range(lo, hi + 1)))
    print(host, "open:", sorted(found))
asyncio.run(main())
