import asyncio, websockets, json, time

BINS = 0
FIRST_BIN = None

async def main():
    global BINS, FIRST_BIN
    t0 = time.time()
    seen = set()
    try:
        async with websockets.connect('ws://127.0.0.1:8765', open_timeout=4) as ws:
            await asyncio.wait_for(ws.recv(), timeout=3)
            print(f'[{time.time()-t0:5.1f}s] WS OK -- MONITOR 25s', flush=True)
            while time.time() - t0 < 25:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=0.8)
                    if isinstance(raw, (bytes, bytearray)):
                        BINS += 1
                        if FIRST_BIN is None:
                            FIRST_BIN = raw
                            print(f'[{time.time()-t0:5.1f}s] FIRST BINARY {len(raw)}B', flush=True)
                            if len(raw) >= 16 and raw[:4] == b'LFPV':
                                import struct
                                w, h = struct.unpack_from('<HH', raw, 8)
                                pts = struct.unpack_from('<i', raw, 12)[0]
                                print(f'  -> LFPV {w}x{h} fmt={raw[5]} flip={raw[6]} pts={pts}ms', flush=True)
                            continue
                        if BINS % 50 == 1:
                            print(f'[{time.time()-t0:5.1f}s] binary #{BINS} {len(raw)}B', flush=True)
                        continue
                    m = json.loads(raw)
                    e = m.get('type') or m.get('event')
                    seen.add(e)
                    print(f'[{time.time()-t0:5.1f}s] {e} time={m.get("time")}', flush=True)
                except asyncio.TimeoutError:
                    pass
    except Exception as ex:
        print(f'[{time.time()-t0:5.1f}s] ERR: {ex}', flush=True)
    print(f'=== binary_relay={BINS} event={sorted(seen)} ===', flush=True)

asyncio.run(main())
