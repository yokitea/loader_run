import os
import sys
import json
import base64
import time
from unittest import mock

# Add project root to path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from cli.license_manager import get_license_status, install_license, REGISTRY_DIR, REGISTRY_FILE, LICENSE_FILE
from tools.keygen import generate_license

def cleanup():
    if os.path.exists(REGISTRY_FILE):
        os.remove(REGISTRY_FILE)
    if os.path.exists(LICENSE_FILE):
        os.remove(LICENSE_FILE)
    if os.path.exists("test_valid.lic"):
        os.remove("test_valid.lic")
    if os.path.exists("test_hacked.lic"):
        os.remove("test_hacked.lic")

def run_tests():
    print("--- STARTING DRM/LICENSE TESTS ---")
    cleanup()

    # 1. Fresh Install Check
    status = get_license_status()
    print(f"1. Fresh Install Status: {status}")
    assert status["is_trial"] == True
    assert status["days_left"] in [29, 30]
    assert status["trial_expired"] == False

    # 2. Time Travel (+35 days)
    with mock.patch('time.time', return_value=time.time() + (35 * 24 * 3600)):
        status_expired = get_license_status()
        print(f"2. Time Travel (+35 days) Status: {status_expired}")
        assert status_expired["is_trial"] == True
        assert status_expired["trial_expired"] == True

    # 3. Generate Valid License
    generate_license("test@yokitea.com", "PRO")
    os.rename("test@yokitea.com.lic", "test_valid.lic")
    print("3. Valid license generated: test_valid.lic")

    # 4. Install Valid License (while still in "expired" mode to ensure it overrides)
    with mock.patch('time.time', return_value=time.time() + (35 * 24 * 3600)):
        success, msg = install_license("test_valid.lic")
        print(f"4. Install Valid License: Success={success}, Msg={msg}")
        
        status_licensed = get_license_status()
        print(f"   Status after install: {status_licensed}")
        assert status_licensed["is_licensed"] == True
        assert status_licensed["email"] == "test@yokitea.com"

    # 5. Hacked License Check
    # Let's create a fake license
    fake_payload = base64.b64encode(b'{"email": "hacker@hacker.com", "tier": "PRO", "expires": "never"}').decode('utf-8')
    with open("test_valid.lic", "r") as f:
        valid_data = json.load(f)
    
    # Keep the valid signature, but change the payload (classic tamper attempt)
    hacked_data = {
        "payload": fake_payload,
        "signature": valid_data["signature"]
    }
    with open("test_hacked.lic", "w") as f:
        json.dump(hacked_data, f)
        
    cleanup() # Reset to remove valid license from system
    print("5. Created test_hacked.lic and wiped system license")
    
    # First launch to set registry
    get_license_status()
    
    with mock.patch('time.time', return_value=time.time() + (35 * 24 * 3600)):
        success, msg = install_license("test_hacked.lic")
        print(f"   Install Hacked License: Success={success}, Msg={msg}")
        assert success == False
        
        status_hacked = get_license_status()
        print(f"   Status after hacked install: {status_hacked}")
        assert status_hacked["is_licensed"] == False
        assert status_hacked["trial_expired"] == True

    print("--- ALL TESTS PASSED! ---")
    cleanup()

if __name__ == "__main__":
    run_tests()
