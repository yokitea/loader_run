import base64
import json
import os
import shutil
import sys
import tempfile
import time
from unittest import mock

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cli.license_manager as lm


def test_demo_state():
    print("\n========================================================")
    print("🧪 TESTING 14-DAY DEMO CLOCK (signed, mirrored, tamper-aware)")
    print("========================================================")

    temp_dir = tempfile.mkdtemp(prefix="lf_test_demo_")
    primary = os.path.join(temp_dir, "home", ".loaderflow", ".registry")
    secondary = os.path.join(temp_dir, "config", "loaderflow", ".demo_state")

    try:
        with mock.patch.object(lm, "REGISTRY_FILE", primary), \
             mock.patch.object(lm, "_secondary_registry_path", return_value=secondary), \
             mock.patch.object(lm, "get_machine_id", return_value="test-machine"):
            # 1. Fresh state: 14 days, two mirrors written.
            status = lm.get_demo_status()
            print(f"1. Fresh demo          : {status}")
            assert status["demo_days"] == 14
            assert status["days_left"] == 14
            assert status["expired"] is False
            assert os.path.exists(primary) and os.path.exists(secondary)

            now = time.time()

            # 2. Day 13: still alive, one day left.
            state = {"first_launch": now - 13 * 86400, "last_seen": now, "version": 2}
            lm._write_state_file(primary, state)
            lm._write_state_file(secondary, state)
            status = lm.get_demo_status()
            print(f"2. Day 13              : {status}")
            assert status["days_left"] == 1
            assert status["expired"] is False

            # 3. Day 15: expired.
            state = {"first_launch": now - 15 * 86400, "last_seen": now, "version": 2}
            lm._write_state_file(primary, state)
            lm._write_state_file(secondary, state)
            status = lm.get_demo_status()
            print(f"3. Day 15              : {status}")
            assert status["expired"] is True

            # 4. One mirror deleted: the surviving copy restores it.
            state = {"first_launch": now - 2 * 86400, "last_seen": now, "version": 2}
            lm._write_state_file(primary, state)
            os.remove(secondary)
            status = lm.get_demo_status()
            print(f"4. Mirror restored     : {status}")
            assert status["expired"] is False
            assert lm._read_state_file(secondary) is not None

            # 5. One mirror corrupted: still survives.
            with open(secondary, "w") as f:
                f.write("not-a-signed-state")
            status = lm.get_demo_status()
            print(f"5. Corrupt mirror      : {status}")
            assert status["expired"] is False
            assert lm._read_state_file(secondary) is not None

            # 6. Both corrupted: expired, not a fresh demo.
            with open(primary, "w") as f:
                f.write("garbage")
            with open(secondary, "w") as f:
                f.write("garbage")
            status = lm.get_demo_status()
            print(f"6. Both corrupt        : {status}")
            assert status["expired"] is True
            assert status["tampered"] is True

            # 7. Clock rollback does not buy time.
            state = {"first_launch": now - 10 * 86400, "last_seen": now, "version": 2}
            lm._write_state_file(primary, state)
            lm._write_state_file(secondary, state)
            with mock.patch("time.time", return_value=now - 5 * 86400):
                status = lm.get_demo_status()
            print(f"7. Clock rollback      : {status}")
            assert status["days_left"] == 4, status

            # 8. A legacy unsigned v1 registry is honoured, not reset.
            legacy = base64.b64encode(json.dumps({"first_launch": now - 20 * 86400}).encode()).decode()
            with open(primary, "w") as f:
                f.write(legacy)
            os.remove(secondary)
            status = lm.get_demo_status()
            print(f"8. Legacy v1 registry  : {status}")
            assert status["expired"] is True

            # 9. A different machine cannot reuse the state.
            state = {"first_launch": now - 1 * 86400, "last_seen": now, "version": 2}
            lm._write_state_file(primary, state)
            lm._write_state_file(secondary, state)
            with mock.patch.object(lm, "get_machine_id", return_value="other-machine"):
                status = lm.get_demo_status()
            print(f"9. Other machine       : {status}")
            assert status["expired"] is True

        print("\n✅ ALL DEMO CLOCK TESTS PASSED 100%!")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    test_demo_state()
