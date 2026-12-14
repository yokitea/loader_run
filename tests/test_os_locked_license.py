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

import rsa
import cli.license_manager as lm


def _payload(**overrides):
    payload = {
        "email": "user@loaderflow.com",
        "name": "Test User",
        "product": "loaderflow",
        "tier": "CORE",
        "features": ["ingest"],
        "os_target": "mac",
        "issued_at": time.time(),
        "expires": "never",
    }
    payload.update(overrides)
    return payload


def _write_license(path, private_key, payload):
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    data = {
        "payload": base64.b64encode(raw).decode("utf-8"),
        "signature": base64.b64encode(rsa.sign(raw, private_key, "SHA-256")).decode("utf-8"),
    }
    with open(path, "w") as f:
        json.dump(data, f)
    return path


def test_os_locked_licensing():
    print("\n========================================================")
    print("🧪 TESTING SIGNED LICENSE: OS LOCK, PRODUCT, EXPIRY, MACHINE")
    print("========================================================")

    # A throwaway key pair: the production key never enters the test suite.
    public_key, private_key = rsa.newkeys(2048)
    temp_dir = tempfile.mkdtemp(prefix="lf_test_os_lic_")

    try:
        with mock.patch.object(lm, "PUBLIC_KEY_PEM", public_key.save_pkcs1()):
            mac_lic = _write_license(os.path.join(temp_dir, "mac.lic"), private_key, _payload())

            # 1. macOS license on macOS
            with mock.patch.object(lm, "get_current_os_platform", return_value="mac"):
                payload, err = lm.verify_license_file(mac_lic)
            print(f"1. macOS license on macOS       : {payload is not None} ({err})")
            assert payload is not None, err
            assert payload["os_target"] == "mac"

            # 2. Same license on Windows must fail
            with mock.patch.object(lm, "get_current_os_platform", return_value="windows"):
                payload, err = lm.verify_license_file(mac_lic)
            print(f"2. macOS license on Windows     : {payload is not None} ({err})")
            assert payload is None
            assert "dikunci khusus untuk macOS" in err

            # 3. Universal license passes everywhere
            universal = _write_license(
                os.path.join(temp_dir, "universal.lic"), private_key, _payload(os_target="universal")
            )
            for os_name in ("mac", "windows", "linux"):
                with mock.patch.object(lm, "get_current_os_platform", return_value=os_name):
                    payload, err = lm.verify_license_file(universal)
                assert payload is not None, (os_name, err)
            print("3. Universal license             : passed on mac/windows/linux")

            # 4. Unknown product is rejected
            wrong_product = _write_license(
                os.path.join(temp_dir, "wrong_product.lic"), private_key, _payload(product="other_app")
            )
            with mock.patch.object(lm, "get_current_os_platform", return_value="mac"):
                payload, err = lm.verify_license_file(wrong_product)
            print(f"4. Unknown product              : {payload is not None} ({err})")
            assert payload is None
            assert "bukan untuk produk LoaderFlow" in err

            # 5. Missing product is rejected
            no_product = _payload()
            no_product.pop("product")
            no_product_lic = _write_license(
                os.path.join(temp_dir, "no_product.lic"), private_key, no_product
            )
            with mock.patch.object(lm, "get_current_os_platform", return_value="mac"):
                payload, err = lm.verify_license_file(no_product_lic)
            assert payload is None
            print("5. Missing product              : rejected")

            # 6. Expired license is rejected
            expired = _write_license(
                os.path.join(temp_dir, "expired.lic"), private_key, _payload(expires=time.time() - 10)
            )
            with mock.patch.object(lm, "get_current_os_platform", return_value="mac"):
                payload, err = lm.verify_license_file(expired)
            print(f"6. Expired license              : {payload is not None} ({err})")
            assert payload is None
            assert "kedaluwarsa" in err

            # 7. Invalid expiry value is rejected
            bad_expiry = _write_license(
                os.path.join(temp_dir, "bad_expiry.lic"), private_key, _payload(expires="tomorrow")
            )
            with mock.patch.object(lm, "get_current_os_platform", return_value="mac"):
                payload, err = lm.verify_license_file(bad_expiry)
            assert payload is None
            print("7. Invalid expiry value         : rejected")

            # 8. Machine mismatch is rejected
            bound = _write_license(
                os.path.join(temp_dir, "bound.lic"), private_key, _payload(machine_id="machine-a")
            )
            with mock.patch.object(lm, "get_current_os_platform", return_value="mac"), \
                 mock.patch.object(lm, "get_machine_id", return_value="machine-b"):
                payload, err = lm.verify_license_file(bound)
            print(f"8. Bound license, wrong machine : {payload is not None} ({err})")
            assert payload is None
            assert "terikat ke mesin lain" in err

            # 9. Machine match passes
            with mock.patch.object(lm, "get_current_os_platform", return_value="mac"), \
                 mock.patch.object(lm, "get_machine_id", return_value="machine-a"):
                payload, err = lm.verify_license_file(bound)
            assert payload is not None, err
            print("9. Bound license, right machine : passed")

            # 10. Tampered payload fails the signature
            with open(mac_lic, "r") as f:
                data = json.load(f)
            tampered = json.loads(base64.b64decode(data["payload"]).decode("utf-8"))
            tampered["product"] = "loaderflow_pro"
            data["payload"] = base64.b64encode(
                json.dumps(tampered, separators=(",", ":")).encode("utf-8")
            ).decode("utf-8")
            tampered_path = os.path.join(temp_dir, "tampered.lic")
            with open(tampered_path, "w") as f:
                json.dump(data, f)
            with mock.patch.object(lm, "get_current_os_platform", return_value="mac"):
                payload, err = lm.verify_license_file(tampered_path)
            print(f"10. Tampered payload            : {payload is not None} ({err})")
            assert payload is None
            assert "Tanda tangan digital tidak valid" in err

            # 11. Capabilities are derived from the payload
            pro = _payload(product="loaderflow_pro", tier="PRO", features=["quick_cdl", "decklink"])
            caps = lm.license_capabilities(pro)
            assert caps["product_label"] == "LoaderFlow Pro"
            assert caps["tier"] == "PRO"
            assert caps["features"] == ["quick_cdl", "decklink"]
            print(f"11. Capabilities                : {caps}")

        print("\n✅ ALL SIGNED LICENSE TESTS PASSED 100%!")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    test_os_locked_licensing()
