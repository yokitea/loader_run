"""Process-wide runtime state shared by the API and its job workers.

These lived in api/main.py, which meant a transcode worker could only be moved
if the router importing it also imported the application module. A dict is
shared by reference, so importing it back into main.py keeps every writer
mutating the same object.
"""

import atexit
import os
import subprocess
import sys
import threading
import time

job_progress = {}
job_cancel_events = {}

global_io_state = {
    "state": "idle",       # "idle" | "writing" | "flushing"
    "active_op": "",       # "Ingest" | "Transcode" | "Organize"
    "description": "",
    "progress": 0,
    "last_updated": time.time()
}

class PowerAssertionGuard:
    """
    Prevents macOS from entering idle sleep / system sleep / disk sleep during critical operations
    (Ingest, Transcode, Audio Sync, Delivery Export) using native Apple caffeinate.
    Thread-safe reference counting: caffeinate stays active as long as at least 1 job is running.
    """
    _proc = None
    _active_count = 0
    _lock = threading.Lock()

    @classmethod
    def acquire(cls, job_name: str = "Task"):
        with cls._lock:
            cls._active_count += 1
            if not sys.platform.startswith("darwin"):
                return
            if cls._proc is None or cls._proc.poll() is not None:
                try:
                    # -i: prevent idle sleep, -m: prevent disk sleep, -s: prevent system sleep on AC
                    cls._proc = subprocess.Popen(
                        ["/usr/bin/caffeinate", "-i", "-m", "-s"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True
                    )
                    print(f"[PowerGuard] macOS Caffeinate Sleep Prevention ACTIVATED for {job_name} (pid={cls._proc.pid})")
                except Exception as e:
                    print(f"[PowerGuard] Notice: Could not start caffeinate: {e}", file=sys.stderr)

    @classmethod
    def release(cls, job_name: str = "Task"):
        with cls._lock:
            cls._active_count = max(0, cls._active_count - 1)
            if not sys.platform.startswith("darwin"):
                return
            if cls._active_count == 0 and cls._proc is not None:
                try:
                    if cls._proc.poll() is None:
                        cls._proc.terminate()
                        try:
                            cls._proc.wait(timeout=1.0)
                        except subprocess.TimeoutExpired:
                            cls._proc.kill()
                    print(f"[PowerGuard] macOS Caffeinate Sleep Prevention RELEASED ({job_name} ended)")
                except Exception as e:
                    print(f"[PowerGuard] Notice: Error releasing caffeinate: {e}", file=sys.stderr)
                finally:
                    cls._proc = None

def _cleanup_power_guard():
    if PowerAssertionGuard._proc is not None:
        try:
            PowerAssertionGuard._proc.terminate()
        except Exception:
            pass

atexit.register(_cleanup_power_guard)

def update_global_io(state: str, active_op: str = "", description: str = "", progress: float = 0):
    global_io_state["state"] = state
    global_io_state["active_op"] = active_op
    global_io_state["description"] = description
    global_io_state["progress"] = progress
    global_io_state["last_updated"] = time.time()

def safe_hardware_sync():
    """Forces operating system kernel to flush all dirty buffers to physical storage media (USB/SATA)."""
    try:
        if hasattr(os, 'sync'):
            os.sync()
    except Exception as e:
        print(f"Notice: Hardware sync: {e}")
