import os
import sys
import json
import base64
import time
import shutil
import tempfile
from unittest import mock

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cli.license_manager as lm
from tools.keygen import generate_license

def test_os_locked_licensing():
    print("\n========================================================")
    print("🧪 TESTING OS-LOCKED RSA CRYPTOGRAPHIC LICENSES")
    print("========================================================")

    temp_dir = tempfile.mkdtemp(prefix="lf_test_os_lic_")
    
    try:
        # 1. Generate macOS-locked license
        mac_lic = generate_license(
            email="mac_user@loaderflow.com",
            name="Mac Editor",
            tier="PRO",
            os_target="mac",
            out_dir=temp_dir
        )
        print(f"1. Generated macOS license: {mac_lic}")

        # 2. Verify on macOS (current OS = mac)
        with mock.patch("cli.license_manager.get_current_os_platform", return_value="mac"):
            payload, err = lm.verify_license_file(mac_lic)
            print(f"   Verify on Mac: payload={payload is not None}, err={err}")
            assert payload is not None
            assert payload["os_target"] == "mac"
            assert err is None

        # 3. Verify same macOS license on Windows (should FAIL)
        with mock.patch("cli.license_manager.get_current_os_platform", return_value="windows"):
            payload, err = lm.verify_license_file(mac_lic)
            print(f"   Verify Mac license on Windows (Should Fail): payload={payload is not None}, err={err}")
            assert payload is None
            assert "dikunci khusus untuk macOS" in err

        # 4. Generate Windows-locked license
        win_lic = generate_license(
            email="win_user@loaderflow.com",
            name="Windows DIT",
            tier="PRO",
            os_target="win",
            out_dir=temp_dir
        )
        print(f"\n4. Generated Windows license: {win_lic}")

        # 5. Verify Windows license on macOS (should FAIL)
        with mock.patch("cli.license_manager.get_current_os_platform", return_value="mac"):
            payload, err = lm.verify_license_file(win_lic)
            print(f"   Verify Windows license on Mac (Should Fail): payload={payload is not None}, err={err}")
            assert payload is None
            assert "dikunci khusus untuk Windows" in err

        # 6. Verify Windows license on Windows (should PASS)
        with mock.patch("cli.license_manager.get_current_os_platform", return_value="windows"):
            payload, err = lm.verify_license_file(win_lic)
            print(f"   Verify on Windows: payload={payload is not None}, err={err}")
            assert payload is not None
            assert payload["os_target"] == "windows"
            assert err is None

        # 7. Generate Universal License (ALL OS)
        univ_lic = generate_license(
            email="studio_vip@loaderflow.com",
            name="Studio All-Access",
            tier="STUDIO",
            os_target="universal",
            out_dir=temp_dir
        )
        print(f"\n7. Generated Universal license: {univ_lic}")

        # Universal should pass on both Mac and Windows
        with mock.patch("cli.license_manager.get_current_os_platform", return_value="mac"):
            payload, err = lm.verify_license_file(univ_lic)
            assert payload is not None
            assert payload["os_target"] == "universal"

        with mock.patch("cli.license_manager.get_current_os_platform", return_value="windows"):
            payload, err = lm.verify_license_file(univ_lic)
            assert payload is not None
            assert payload["os_target"] == "universal"

        # 8. Tamper Test: Try to change `os_target` from `mac` to `universal` manually
        print("\n8. Testing Tamper Resistance on OS Lock...")
        with open(mac_lic, "r") as f:
            lic_data = json.load(f)
        
        # Tamper payload
        tampered_dict = json.loads(base64.b64decode(lic_data["payload"]).decode("utf-8"))
        tampered_dict["os_target"] = "universal"
        lic_data["payload"] = base64.b64encode(json.dumps(tampered_dict).encode("utf-8")).decode("utf-8")
        
        tampered_path = os.path.join(temp_dir, "tampered.lic")
        with open(tampered_path, "w") as f:
            json.dump(lic_data, f)
            
        with mock.patch("cli.license_manager.get_current_os_platform", return_value="windows"):
            payload, err = lm.verify_license_file(tampered_path)
            print(f"   Verify Tampered License: payload={payload is not None}, err={err}")
            assert payload is None
            assert "Tanda tangan digital tidak valid" in err

        print("\n✅ ALL OS-LOCKED RSA LICENSE TESTS PASSED 100%!")

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

if __name__ == "__main__":
    test_os_locked_licensing()
