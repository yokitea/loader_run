"""P2-LICENSE-CLOCK: verify the clock-patk rule in get_demo_status().

The demo clock uses effective_now = max(now, last_seen) so that moving the
system clock backwards does not buy extra trial time. This test verifies:
1. Normal forward clock progression works correctly.
2. Clock moved backwards is capped at last_seen (no extra time gained).
3. Mirror merge logic prevents reset by deleting one file.
4. Tampered detection when state files exist but none are authentic.
"""

import os
import sys
import tempfile
import time
from unittest import mock

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cli.license_manager as lm


def _write_state(path, state):
    """Write a signed state file using the module's encoder."""
    lm._write_state_file(path, state)


def test_clock_cap_normal_forward():
    """Normal forward clock progression: days_remaining decreases correctly."""
    print("\n========================================================")
    print("🧪 TESTING CLOCK CAP: NORMAL FORWARD PROGRESSION")
    print("========================================================")

    with tempfile.TemporaryDirectory(prefix="lf_test_clock_") as temp_dir:
        registry_path = os.path.join(temp_dir, ".registry")
        secondary_path = os.path.join(temp_dir, "secondary", ".demo_state")

        # Mock the paths to use our temp dir
        with mock.patch.object(lm, "REGISTRY_FILE", registry_path):
            with mock.patch.object(lm, "_secondary_registry_path", return_value=secondary_path):
                # First launch: now
                first_launch = time.time() - 7 * 86400  # 7 days ago
                last_seen = time.time() - 1 * 86400      # 1 day ago

                state = {"first_launch": first_launch, "last_seen": last_seen, "version": 2}
                _write_state(registry_path, state)
                _write_state(secondary_path, state)

                # Mock time.time() to return a fixed value
                now = time.time()
                with mock.patch.object(lm.time, "time", return_value=now):
                    result = lm.get_demo_status()

                expected_days_left = 7  # 14 - 7 = 7 days remaining
                assert result["days_remaining"] == expected_days_left, \
                    f"Expected {expected_days_left} days, got {result['days_remaining']}"
                assert not result["expired"], "Demo should not be expired"
                print(f"✓ Normal forward: {result['days_remaining']} days remaining (expected {expected_days_left})")


def test_clock_cap_backwards():
    """Clock moved backwards: effective_now = max(now, last_seen) prevents time gain."""
    print("\n========================================================")
    print("🧪 TESTING CLOCK CAP: BACKWARDS MOVEMENT")
    print("========================================================")

    with tempfile.TemporaryDirectory(prefix="lf_test_clock_") as temp_dir:
        registry_path = os.path.join(temp_dir, ".registry")
        secondary_path = os.path.join(temp_dir, "secondary", ".demo_state")

        with mock.patch.object(lm, "REGISTRY_FILE", registry_path):
            with mock.patch.object(lm, "_secondary_registry_path", return_value=secondary_path):
                # First launch: 10 days ago
                first_launch = time.time() - 10 * 86400
                # Last seen: 5 days ago (user ran app 5 days ago)
                last_seen = time.time() - 5 * 86400

                state = {"first_launch": first_launch, "last_seen": last_seen, "version": 2}
                _write_state(registry_path, state)
                _write_state(secondary_path, state)

                # Now: user moves clock backwards to 8 days ago (before last_seen)
                now = time.time() - 8 * 86400

                with mock.patch.object(lm.time, "time", return_value=now):
                    result = lm.get_demo_status()

                # effective_now = max(now, last_seen) = max(-8 days, -5 days) = -5 days
                # elapsed = -5 days - (-10 days) = 5 days
                # seconds_left = 14 days - 5 days = 9 days
                expected_days_left = 9

                assert result["days_remaining"] == expected_days_left, \
                    f"Expected {expected_days_left} days (capped at last_seen), got {result['days_remaining']}"
                print(f"✓ Clock backwards: {result['days_remaining']} days remaining (capped at last_seen)")


def test_mirror_merge_prevents_reset():
    """Mirror merge: deleting one file doesn't reset the trial."""
    print("\n========================================================")
    print("🧪 TESTING MIRROR MERGE: PREVENTS RESET")
    print("========================================================")

    with tempfile.TemporaryDirectory(prefix="lf_test_clock_") as temp_dir:
        registry_path = os.path.join(temp_dir, ".registry")
        secondary_path = os.path.join(temp_dir, "secondary", ".demo_state")

        with mock.patch.object(lm, "REGISTRY_FILE", registry_path):
            with mock.patch.object(lm, "_secondary_registry_path", return_value=secondary_path):
                # First launch: 10 days ago
                first_launch = time.time() - 10 * 86400
                last_seen = time.time() - 2 * 86400

                state = {"first_launch": first_launch, "last_seen": last_seen, "version": 2}
                _write_state(registry_path, state)
                # Only write the primary registry, not the secondary

                now = time.time()
                with mock.patch.object(lm.time, "time", return_value=now):
                    result = lm.get_demo_status()

                # Merge logic: first_launch = min(all), last_seen = max(all)
                # Since only one file exists, it uses that state
                expected_days_left = 4  # 14 - 10 = 4 days remaining

                assert result["days_remaining"] == expected_days_left, \
                    f"Expected {expected_days_left} days, got {result['days_remaining']}"
                print(f"✓ Mirror merge: {result['days_remaining']} days remaining (single file used)")


def test_tampered_detection():
    """Tampered detection: state files exist but none are authentic."""
    print("\n========================================================")
    print("🧪 TESTING TAMPERED DETECTION")
    print("========================================================")

    with tempfile.TemporaryDirectory(prefix="lf_test_clock_") as temp_dir:
        registry_path = os.path.join(temp_dir, ".registry")
        secondary_path = os.path.join(temp_dir, "secondary", ".demo_state")

        with mock.patch.object(lm, "REGISTRY_FILE", registry_path):
            with mock.patch.object(lm, "_secondary_registry_path", return_value=secondary_path):
                # Write garbage to both files (not valid signed state)
                os.makedirs(os.path.dirname(registry_path), exist_ok=True)
                os.makedirs(os.path.dirname(secondary_path), exist_ok=True)

                with open(registry_path, "w") as f:
                    f.write("garbage data")
                with open(secondary_path, "w") as f:
                    f.write("more garbage")

                now = time.time()
                with mock.patch.object(lm.time, "time", return_value=now):
                    result = lm.get_demo_status()

                # Tampered detection: files exist but none authentic → tampered=True
                assert result["tampered"] is True, \
                    f"Expected tampered=True, got {result['tampered']}"
                print(f"✓ Tampered detection: tampered={result['tampered']}")


def test_clock_cap_expired():
    """Clock cap with expired demo: days_remaining = 0, expired = True."""
    print("\n========================================================")
    print("🧪 TESTING CLOCK CAP: EXPIRED DEMO")
    print("========================================================")

    with tempfile.TemporaryDirectory(prefix="lf_test_clock_") as temp_dir:
        registry_path = os.path.join(temp_dir, ".registry")
        secondary_path = os.path.join(temp_dir, "secondary", ".demo_state")

        with mock.patch.object(lm, "REGISTRY_FILE", registry_path):
            with mock.patch.object(lm, "_secondary_registry_path", return_value=secondary_path):
                # First launch: 20 days ago (past 14-day demo)
                first_launch = time.time() - 20 * 86400
                last_seen = time.time() - 15 * 86400

                state = {"first_launch": first_launch, "last_seen": last_seen, "version": 2}
                _write_state(registry_path, state)
                _write_state(secondary_path, state)

                now = time.time()
                with mock.patch.object(lm.time, "time", return_value=now):
                    result = lm.get_demo_status()

                assert result["days_remaining"] == 0, \
                    f"Expected 0 days, got {result['days_remaining']}"
                assert result["expired"] is True, \
                    f"Expected expired=True, got {result['expired']}"
                print(f"✓ Expired demo: {result['days_remaining']} days remaining, expired={result['expired']}")


if __name__ == "__main__":
    test_clock_cap_normal_forward()
    test_clock_cap_backwards()
    test_mirror_merge_prevents_reset()
    test_tampered_detection()
    test_clock_cap_expired()
    print("\n========================================================")
    print("✅ ALL CLOCK CAP TESTS PASSED")
    print("========================================================")
