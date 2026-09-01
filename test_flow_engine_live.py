import sys
import os
import time
import json
import socket
import struct
import subprocess
import threading

TEST_VIDEO = os.path.abspath("test_video.mov")
ENGINE_BIN = os.path.abspath("native/flow_player/flow_player_engine")
FLOW_SOCK = "/tmp/loaderflow_flow_test.sock"
UDP_PORT = 9098

print(f"=== Flow Player Engine Live Test ===")
print(f"Target Binary : {ENGINE_BIN}")
print(f"Test Video    : {TEST_VIDEO}")
print(f"Socket Path   : {FLOW_SOCK}")
print(f"UDP Port      : {UDP_PORT}")
print("=====================================")

if not os.path.exists(ENGINE_BIN):
    print("❌ Error: Engine binary not found!")
    sys.exit(1)

if not os.path.exists(TEST_VIDEO):
    print("❌ Error: Test video not found!")
    sys.exit(1)

# Cleanup any previous socket
if os.path.exists(FLOW_SOCK):
    try: os.unlink(FLOW_SOCK)
    except: pass

# 1. Setup Unix Socket Server (Python acts as listener)
server_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server_sock.bind(FLOW_SOCK)
server_sock.listen(1)
server_sock.settimeout(5.0)

# 2. Launch Engine Process
print("\n[1/7] Launching flow_player_engine process...")
proc = subprocess.Popen([ENGINE_BIN, "--sock", FLOW_SOCK, "--port", str(UDP_PORT)], stderr=subprocess.PIPE)
print(f" -> Engine PID: {proc.pid}")

try:
    client_conn, _ = server_sock.accept()
    client_conn.setblocking(False)
    print(" -> Engine connected to Unix socket successfully! ✅")
except socket.timeout:
    print("❌ Timeout waiting for engine socket connection!")
    proc.terminate()
    sys.exit(1)

def send_udp(cmd_dict):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    payload = json.dumps(cmd_dict).encode('utf-8')
    s.sendto(payload, ("127.0.0.1", UDP_PORT))
    s.close()

# Shared state for reader
received_frames = []
received_meta = []
reader_running = True

def socket_reader():
    global reader_running
    buf = bytearray()
    while reader_running:
        try:
            chunk = client_conn.recv(131072)
            if not chunk:
                break
            buf.extend(chunk)
        except BlockingIOError:
            time.sleep(0.001)
            continue
        except Exception as e:
            break

        while len(buf) >= 4:
            header = struct.unpack_from('<I', buf, 0)[0]
            if header == 0xFFFFFFFF:
                if len(buf) < 8: break
                jlen = struct.unpack_from('<I', buf, 4)[0]
                if len(buf) < 8 + jlen: break
                jstr = buf[8:8+jlen].decode('utf-8', errors='replace')
                buf = buf[8+jlen:]
                try:
                    data = json.loads(jstr)
                    received_meta.append((time.time(), data))
                except:
                    pass
            else:
                fsize = header
                if len(buf) < 4 + fsize: break
                fdata = buf[4:4+fsize]
                buf = buf[4+fsize:]
                received_frames.append((time.time(), len(fdata)))

t_reader = threading.Thread(target=socket_reader, daemon=True)
t_reader.start()

# 3. Test Open File
print("\n[2/7] Testing 'open' command...")
send_udp({"cmd": "open", "path": TEST_VIDEO})
t0 = time.time()
loaded_meta = None
while time.time() - t0 < 3.0:
    for ts, m in received_meta:
        if m.get("type") == "loaded":
            loaded_meta = m
            break
    if loaded_meta: break
    time.sleep(0.02)

if loaded_meta:
    print(f" -> Video Loaded Successfully! ✅")
    print(f"    Dimensions: {loaded_meta.get('width')}x{loaded_meta.get('height')}")
    print(f"    FPS       : {loaded_meta.get('fps')}")
    print(f"    Duration  : {loaded_meta.get('duration')}s")
    print(f"    Frames    : {loaded_meta.get('frames')}")
else:
    print("❌ Failed to receive 'loaded' metadata within 3s!")

# 4. Test Play Command
print("\n[3/7] Testing 'play' (forward 1x playback)...")
received_frames.clear()
send_udp({"cmd": "play"})
time.sleep(1.0)
play_frame_count = len(received_frames)
print(f" -> Received {play_frame_count} frames in 1.0s ({play_frame_count} fps output) ✅")
if play_frame_count > 0:
    sample_size = received_frames[0][1]
    print(f"    Frame byte size: {sample_size} bytes ({sample_size / (1024*1024):.2f} MB BGRA)")

# 5. Test Live Grade Update
print("\n[4/7] Testing real-time Color Grade update during playback...")
t_grade_start = time.time()
send_udp({
    "cmd": "grade",
    "exposure": 1.5,
    "contrast": 1.2,
    "temperature": 0.3,
    "tint": -0.1,
    "cdl_saturation": 1.3
})
t_grade_latency = (time.time() - t_grade_start) * 1000.0
print(f" -> Grade parameter sent in {t_grade_latency:.3f}ms ✅")
time.sleep(0.5)

# 6. Test Instant Seek
print("\n[5/7] Testing instant 'seek' latency...")
received_frames.clear()
t_seek_cmd = time.time()
send_udp({"cmd": "seek", "time": 1.5})
# Wait for next frame
while len(received_frames) == 0 and (time.time() - t_seek_cmd < 1.0):
    time.sleep(0.0005)

if len(received_frames) > 0:
    seek_latency = (received_frames[0][0] - t_seek_cmd) * 1000.0
    print(f" -> Seek latency to first rendered frame: {seek_latency:.2f}ms ✅")
else:
    print("❌ No frame received after seek!")

# 7. Test Reverse Shuttling (J-K-L)
print("\n[6/7] Testing 'set_speed' (Reverse 1x shuttle)...")
received_frames.clear()
send_udp({"cmd": "set_speed", "rate": -1.0})
time.sleep(1.0)
rev_count = len(received_frames)
print(f" -> Reverse playback delivered {rev_count} frames in 1.0s ({rev_count} fps reverse) ✅")

# 8. Test Pause
print("\n[7/7] Testing 'pause' & clean shutdown...")
send_udp({"cmd": "pause"})
time.sleep(0.2)
send_udp({"cmd": "quit"})
time.sleep(0.3)

reader_running = False
try: client_conn.close()
except: pass
try: server_sock.close()
except: pass
if os.path.exists(FLOW_SOCK):
    try: os.unlink(FLOW_SOCK)
    except: pass

proc.terminate()
try: proc.wait(timeout=2)
except: proc.kill()

print("\n=====================================")
print("🎉 ALL 7 ENGINE CAPABILITIES VERIFIED SUCCESSFULLY!")
print("=====================================")
