"""The cross-process project lock shared with SpeedFlow.

SpeedFlow's `crates/vf-metadata/src/document.rs` (`ProjectLock`) is the specification,
and this is the same protocol on the LoaderFlow side -- not a second one:

    <project>/.flow_metadata.lock/          a directory; `mkdir` is the atomic claim
    <project>/.flow_metadata.lock/owner.json  {pid, host, actor, acquired_at}

Acquire by creating the directory. On `EEXIST`, wait for the owner, unless the lock is
stale: older than 120 seconds according to `owner.json` (or the directory's mtime when
the owner file is unreadable). A live writer is never interrupted for being slow. Give
up after 5 seconds with a message that names the owner.

Acquire is reentrant for the thread that holds it: the claim is counted per thread, so
a helper that locks a directory its caller's thread already holds returns immediately
instead of waiting against its own lock. A different thread still serialises on the
on-disk claim, so two threads never overlap. The on-disk protocol is unchanged, so
SpeedFlow sees the same directory.

Why this exists at all: `metadata.json` has two writers (LoaderFlow and SpeedFlow) and
each does read-modify-write. The in-process `threading.Lock` in `api/main.py` only
serialises threads of one process; without this directory lock a SpeedFlow commit and a
LoaderFlow ingest can both read the same document and the later `os.replace` silently
drops the other's fields.
"""

import json
import os
import shutil
import socket
import threading
import time
from contextlib import contextmanager

LOCK_DIR_NAME = ".flow_metadata.lock"
#: Seconds after which a lock is treated as a crashed writer's. Same value as SF's
#: `LOCK_STALE_AFTER`.
LOCK_STALE_AFTER = 120
#: How long to wait for a live writer before refusing. Same as SF's default.
LOCK_TIMEOUT = 5.0
_POLL_SECONDS = 0.025

#: Per-thread reference counts of locks the calling thread holds. `mkdir` is a
#: single-shot claim, so a nested acquire on the holding thread would otherwise wait
#: out the full timeout against its own lock and fail with `BlockingIOError`.
#: Counting per thread makes acquire reentrant for that thread, while a different
#: thread still serialises on the on-disk claim (two threads never overlap). The
#: on-disk protocol and SpeedFlow's view are unchanged.
_HELD = threading.local()


def _held_counts():
    """The calling thread's {lock_dir: refcount} map, created on first use."""
    counts = getattr(_HELD, "counts", None)
    if counts is None:
        counts = {}
        _HELD.counts = counts
    return counts


def _now_secs():
    return int(time.time())


def _host_name():
    return (
        os.environ.get("HOSTNAME")
        or os.environ.get("COMPUTERNAME")
        or socket.gethostname()
        or "unknown"
    )


def _read_owner(lock_dir):
    try:
        with open(os.path.join(lock_dir, "owner.json"), "r") as handle:
            owner = json.load(handle)
        return owner if isinstance(owner, dict) else None
    except (OSError, ValueError):
        return None


def lock_is_stale(lock_dir):
    """Whether `lock_dir` belongs to a writer that is no longer alive."""
    owner = _read_owner(lock_dir)
    if owner and isinstance(owner.get("acquired_at"), (int, float)):
        return _now_secs() - int(owner["acquired_at"]) > LOCK_STALE_AFTER
    try:
        age = time.time() - os.path.getmtime(lock_dir)
    except OSError:
        return False
    return age > LOCK_STALE_AFTER


def describe_owner(lock_dir):
    owner = _read_owner(lock_dir) or {}
    if owner:
        return "{} (pid {}, host {}, since {})".format(
            owner.get("actor", "a writer"),
            owner.get("pid", "?"),
            owner.get("host", "?"),
            owner.get("acquired_at", "?"),
        )
    return "an unknown writer"


def acquire_project_lock(project_dir, actor="LoaderFlow", timeout=LOCK_TIMEOUT):
    """Claim `<project_dir>/.flow_metadata.lock/` and return its path.

    Reentrant for the calling thread: locking a directory this thread already
    holds only bumps a per-thread count. Raises `BlockingIOError` naming the
    owner when a live writer in another process holds it past `timeout`. The
    caller must release it, normally through `project_lock`.
    """
    lock_dir = os.path.join(os.path.abspath(project_dir), LOCK_DIR_NAME)
    held = _held_counts()
    if lock_dir in held:
        held[lock_dir] += 1
        return lock_dir
    deadline = time.monotonic() + timeout
    while True:
        try:
            os.mkdir(lock_dir)
        except FileExistsError:
            if lock_is_stale(lock_dir):
                # The owner is gone (or was killed mid-write). Breaking it is safe
                # only after the stale window, which is the rule SF applies too.
                shutil.rmtree(lock_dir, ignore_errors=True)
                continue
            if time.monotonic() >= deadline:
                raise BlockingIOError(
                    "project metadata is locked by {}".format(describe_owner(lock_dir))
                )
            time.sleep(_POLL_SECONDS)
        except OSError:
            raise
        else:
            owner = {
                "pid": os.getpid(),
                "host": _host_name(),
                "actor": actor,
                "acquired_at": _now_secs(),
            }
            try:
                with open(os.path.join(lock_dir, "owner.json"), "w") as handle:
                    json.dump(owner, handle)
            except OSError:
                shutil.rmtree(lock_dir, ignore_errors=True)
                raise
            held[lock_dir] = held.get(lock_dir, 0) + 1
            return lock_dir


def release_project_lock(lock_dir):
    """Drop one reference; the directory is removed when the last one goes."""
    held = _held_counts()
    key = os.path.abspath(lock_dir)
    count = held.get(key, 0)
    if count > 1:
        held[key] = count - 1
        return
    held.pop(key, None)
    shutil.rmtree(lock_dir, ignore_errors=True)


@contextmanager
def project_lock(project_dir, actor="LoaderFlow", timeout=LOCK_TIMEOUT):
    """Hold the project lock for one read-modify-write of `metadata.json`.

    Reentrant for the calling thread: nesting this on a directory the same
    thread already holds only bumps the per-thread count.
    """
    lock_dir = acquire_project_lock(project_dir, actor, timeout)
    try:
        yield lock_dir
    finally:
        release_project_lock(lock_dir)