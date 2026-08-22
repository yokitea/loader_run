import os
import sys
import json
import base64
import time
import shutil
import tempfile
from pathlib import Path
from unittest import mock

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cli.license_manager as lm
from LoaderFlow_Trial_Extender import get_status, extend_trial

def test_tiered_trial_extension_lifecycle():
    print("\n========================================================")
    print("🧪 TESTING TIERED TRIAL EXTENSION LIFECYCLE")
    print("========================================================")

    # Use a temporary directory for registry during test
    temp_dir = tempfile.mkdtemp(prefix="lf_test_license_")
    mock_reg_file = os.path.join(temp_dir, ".registry")
    mock_lic_file = os.path.join(temp_dir, "loaderflow.lic")

    lm.REGISTRY_DIR = temp_dir
    lm.REGISTRY_FILE = mock_reg_file
    lm.LICENSE_FILE = mock_lic_file

    import LoaderFlow_Trial_Extender as extender
    extender.REGISTRY_DIR = Path(temp_dir)
    extender.REGISTRY_FILE = Path(mock_reg_file)
    extender.LICENSE_FILE = Path(mock_lic_file)

    try:
        # 1. Fresh Install State
        status = extender.get_status()
        print(f"1. Fresh Install: {status}")
        assert status["days_left"] == 30
        assert status["extension_count"] == 0
        assert status["can_extend"] == True
        assert status["next_extension_days"] == 15

        # 2. Simulate Expiration of Initial 30 days
        with mock.patch("time.time", return_value=time.time() + (35 * 86400)):
            status = extender.get_status()
            print(f"2. Expired (After 35 days): {status}")
            assert status["days_left"] == 0
            assert status["is_expired"] == True
            assert status["extension_count"] == 0
            assert status["can_extend"] == True
            assert status["next_extension_days"] == 15

            # 3. Apply Extension 1 (+15 Days)
            ok, msg = extender.extend_trial()
            print(f"3. Extension 1 Result: ok={ok}, msg={msg}")
            assert ok == True
            assert "15 Hari" in msg

            # Check new status immediately after extension 1
            status = extender.get_status()
            print(f"   Status after Extension 1: {status}")
            assert status["days_left"] == 15
            assert status["is_expired"] == False
            assert status["extension_count"] == 1
            assert status["can_extend"] == True
            assert status["next_extension_days"] == 7

        # 4. Simulate Expiration of Extension 1 (+20 days later)
        with mock.patch("time.time", return_value=time.time() + (60 * 86400)):
            status = extender.get_status()
            print(f"4. Expired Extension 1 (After 60 days): {status}")
            assert status["days_left"] == 0
            assert status["is_expired"] == True
            assert status["extension_count"] == 1
            assert status["can_extend"] == True
            assert status["next_extension_days"] == 7

            # 5. Apply Extension 2 (+7 Days)
            ok, msg = extender.extend_trial()
            print(f"5. Extension 2 Result: ok={ok}, msg={msg}")
            assert ok == True
            assert "7 Hari" in msg

            # Check new status immediately after extension 2
            status = extender.get_status()
            print(f"   Status after Extension 2: {status}")
            assert status["days_left"] == 7
            assert status["is_expired"] == False
            assert status["extension_count"] == 2
            assert status["can_extend"] == False
            assert status["next_extension_days"] == 0

        # 6. Simulate Expiration of Extension 2 (+10 days later)
        with mock.patch("time.time", return_value=time.time() + (75 * 86400)):
            status = extender.get_status()
            print(f"6. Expired Extension 2 (After 75 days): {status}")
            assert status["days_left"] == 0
            assert status["is_expired"] == True
            assert status["extension_count"] == 2
            assert status["can_extend"] == False

            # 7. Attempt Extension 3 (Should be REFUSED)
            ok, msg = extender.extend_trial()
            print(f"7. Extension 3 Result (Should Fail): ok={ok}, msg={msg}")
            assert ok == False
            assert "habis" in msg.lower()

        print("\n✅ ALL TIERED TRIAL EXTENSION TESTS PASSED 100%!")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

if __name__ == "__main__":
    test_tiered_trial_extension_lifecycle()
