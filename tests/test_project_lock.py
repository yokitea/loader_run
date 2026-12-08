"""Tests for the cross-process project lock shared with SpeedFlow.

Run with `python -m unittest discover -s tests` (or `pytest tests/test_project_lock.py`).
No FastAPI, no ffmpeg: the lock is filesystem behaviour.
"""

import json
import os
import tempfile
import threading
import time
import unittest

from cli.project_lock import (
    LOCK_DIR_NAME,
    LOCK_STALE_AFTER,
    acquire_project_lock,
    lock_is_stale,
    project_lock,
    release_project_lock,
)


class ProjectLockTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lf_lock_")
        self.root = self._tmp.name
        self.lock_dir = os.path.join(self.root, LOCK_DIR_NAME)

    def tearDown(self):
        self._tmp.cleanup()

    def _foreign_owner(self, acquired_at):
        os.makedirs(self.lock_dir, exist_ok=True)
        with open(os.path.join(self.lock_dir, "owner.json"), "w") as handle:
            json.dump(
                {
                    "pid": 4242,
                    "host": "edit-bay",
                    "actor": "SpeedFlow",
                    "acquired_at": acquired_at,
                },
                handle,
            )

    def test_acquire_writes_the_owner_and_release_removes_the_directory(self):
        held = acquire_project_lock(self.root, actor="LoaderFlow")
        self.assertTrue(os.path.isdir(held))
        with open(os.path.join(held, "owner.json")) as handle:
            owner = json.load(handle)
        self.assertEqual(owner["actor"], "LoaderFlow")
        self.assertEqual(owner["pid"], os.getpid())
        self.assertGreater(owner["acquired_at"], 0)
        release_project_lock(held)
        self.assertFalse(os.path.exists(self.lock_dir))

    def test_a_live_writers_lock_is_waited_on_and_then_named(self):
        self._foreign_owner(int(time.time()))
        started = time.monotonic()
        with self.assertRaises(BlockingIOError) as caught:
            acquire_project_lock(self.root, timeout=0.3)
        self.assertGreaterEqual(time.monotonic() - started, 0.25)
        self.assertIn("SpeedFlow", str(caught.exception))
        self.assertIn("4242", str(caught.exception))
        self.assertTrue(os.path.isdir(self.lock_dir), "a live lock must not be broken")

    def test_a_stale_lock_is_broken_and_reacquired(self):
        self._foreign_owner(int(time.time()) - LOCK_STALE_AFTER - 80)
        self.assertTrue(lock_is_stale(self.lock_dir))
        held = acquire_project_lock(self.root, timeout=0.5)
        with open(os.path.join(held, "owner.json")) as handle:
            self.assertEqual(json.load(handle)["actor"], "LoaderFlow")
        release_project_lock(held)

    def test_without_an_owner_file_the_directory_mtime_decides(self):
        os.makedirs(self.lock_dir)
        old = time.time() - LOCK_STALE_AFTER - 80
        os.utime(self.lock_dir, (old, old))
        self.assertTrue(lock_is_stale(self.lock_dir))
        with project_lock(self.root, timeout=0.5) as held:
            self.assertTrue(os.path.isdir(held))
        self.assertFalse(os.path.exists(self.lock_dir))

    def test_two_threads_do_not_overlap(self):
        order = []

        def worker(tag):
            with project_lock(self.root, timeout=2.0):
                order.append((tag, "in"))
                time.sleep(0.15)
                order.append((tag, "out"))

        threads = [threading.Thread(target=worker, args=(tag,)) for tag in "AB"]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertIn(
            order,
            (
                [("A", "in"), ("A", "out"), ("B", "in"), ("B", "out")],
                [("B", "in"), ("B", "out"), ("A", "in"), ("A", "out")],
            ),
        )


if __name__ == "__main__":
    unittest.main()
