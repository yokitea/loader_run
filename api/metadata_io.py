"""The shared metadata.json contract: one lock, one atomic writer, one reader.

Extracted from api/main.py so a router can take the project lock without
importing the application module. The semantics are unchanged:

- `metadata_lock` is reentrant: the backfill path holds it and then calls
  `load_metadata_safe`, which takes it again.
- `save_metadata_atomic` takes `.flow_metadata.lock/` across processes before
  the in-process lock, writes a unique temporary file, fsyncs, keeps a `.bak`
  and renames. A crash leaves either the old or the new document, never half.
  When another process holds the lock past the wait window the write is retried
  once and then `BlockingIOError` is raised, so contention is surfaced rather
  than swallowed; `project_lock` is reentrant for the holding thread, so a
  caller that already holds it does not stall against itself.
- `load_metadata_safe` falls back to the `.bak` when the document is corrupt and
  answers an empty document rather than raising.
"""

import json
import os
import shutil
import sys
import threading
import time

from cli.project_lock import project_lock

# Reentrant: the backfill path holds this lock and then calls
# `load_metadata_safe`, which takes it again. With a plain `Lock` that is a
# deadlock, not a wait.
metadata_lock = threading.RLock()

def save_metadata_atomic(dest_dir: str, data: dict, filename: str = "metadata.json") -> bool:
    """
    Thread-safe, crash-resilient atomic writer for metadata.json and audio_metadata.json.
    Writes to a unique .tmp file, flushes/syncs, and atomically replaces the target file.

    Safe to call while the caller's thread already holds `project_lock` on the
    same directory: the lock is reentrant for that thread. When another process
    (SpeedFlow) holds the lock past the wait window, the write is retried once
    and then `BlockingIOError` is raised so contention is surfaced instead of
    swallowed. Any other failure still logs and returns False.
    """
    if isinstance(data, str) and isinstance(filename, dict):
        filename, data = data, filename
    if not dest_dir or not isinstance(data, dict):
        return False
    try:
        os.makedirs(dest_dir, exist_ok=True)
    except Exception as e:
        print(f"[Error] Failed to atomically save {filename} at {dest_dir}: {e}", file=sys.stderr)
        return False

    target_path = os.path.join(dest_dir, filename)
    tmp_path = os.path.join(dest_dir, f".{filename}.tmp_{os.getpid()}_{threading.get_ident()}_{int(time.time()*1000)}")

    contention = None
    for attempt in range(2):
        try:
            with project_lock(dest_dir), metadata_lock:
                if os.path.exists(target_path):
                    try:
                        bak_path = target_path + ".bak"
                        shutil.copy2(target_path, bak_path)
                    except Exception:
                        pass
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=4, ensure_ascii=False)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, target_path)
                return True
        except BlockingIOError as e:
            contention = e
            if attempt == 0:
                time.sleep(0.25)
        except Exception as e:
            print(f"[Error] Failed to atomically save {filename} at {dest_dir}: {e}", file=sys.stderr)
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass
            return False
    raise contention

def load_metadata_safe(dest_dir: str, filename: str = "metadata.json") -> dict:
    """
    Thread-safe reader for metadata.json and audio_metadata.json with corrupt-file resilience.
    """
    if not dest_dir:
        return {"project_metadata": {}, "clips": []}
    target_path = os.path.join(dest_dir, filename)
    if not os.path.exists(target_path):
        return {"project_metadata": {}, "clips": []}
    
    with metadata_lock:
        try:
            with open(target_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[Warning] Failed to read {filename} at {dest_dir}: {e}", file=sys.stderr)
            # Try reading backup if main is corrupted
            bak_path = target_path + ".bak"
            if os.path.exists(bak_path):
                try:
                    with open(bak_path, "r", encoding="utf-8") as bf:
                        print(f"[Notice] Recovering from {filename}.bak at {dest_dir}")
                        return json.load(bf)
                except Exception:
                    pass
            return {"project_metadata": {}, "clips": []}
