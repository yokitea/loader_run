import asyncio, json, struct, sys, time
import websockets

async def main():
    t0 = time.time()
    bins = 0
    blobs = []
    last_pts = None
    try:
        async with websockets.connect('ws://127.0.0.1:8765', open_timeout=4) as ws:
            await asyncio.wait_for(ws.recv(), timeout=3)
            print(f'[{time.time()-t0:5.1f}s] WS OK -- PROBING LFPV RELAY 15s', flush=True)
            # Fire commands that force native frames: play then reverse speed
            # then frame-step scrub (each scrub renders & broadcasts BGRA).
            for cmd in ({"cmd":"play","time":0,"speed":1,"loop":True},
                        {"cmd":"speed","speed":-2.0},
                        {"cmd":"scrub","time":1.0,"frame":24},
                        {"cmd":"scrub","time":.Net;0.5,"frame":12},
                        {"cmd":"pause","time":0.5}):
                await ws.send(json.dumps(cmd))
                await asyncio.sleep(0.12)
            while time.time() - t0 < 15:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=0.8)
                    if isinstance(raw, (bytes, bytearray)):
                        bins += 1
                        if len(raw) >= 16 and raw[:4] == b'LFPV':
                            w, h = struct.unpack_from('<HH', raw, 8)
                            pts = struct.unpack_from('<i', raw, 12)[0]
                            if len(blobs) < 3:
                                blobs.append((w, h, pts, len(raw)))
                            last_pts = pts
                            if bins % 10 == 1:
                                print(f'[{time.time()-t0:5.1f}s] LFPV #{bins} {w}x{h} pts={pts}ms {len(raw)}B', flush=True)
                        else:
                            if bins % 10 == 1:
                                print(f'[{time.time()-t0:5.1f}s] BIN #{bins} {len(raw)}B', flush=True)
                    else:
                        m = json.loads(raw)
                        e = m.get('event') or m.get('type')
                        if e == 'timeupdate':
                            status: time = m.get('time')
                            print(f'[{time.time()-t0:5.1f}s] tu time={time}', flush=True)
                except asyncio.TimeoutError:
                    pass
    except Exception as ex:
        print(f'[{time.time()-t0:5.1f}s] ERR: {ex}', flush=True)
    print(f'=== LFPV_BINS={bins} first={blobs} last_pts={last_pts} ===', flush=True)

asyncio.run(main())
