import os
import sys
import json
import time
import base64
import hashlib
import hmac
import math
import platform
import re
import subprocess
import uuid
from pathlib import Path

import rsa

# The matching private key is NOT in this repository. It lives outside the
# source tree (see tools/keygen.py) and must never be committed.
PUBLIC_KEY_PEM = b"""-----BEGIN RSA PUBLIC KEY-----
MIIBCgKCAQEAukcPDJwi+vsd/4eTUBiPuwJ6+a/VOaIDhyqJKrbgHlEjQh7BMGuF
HkQVbrlRExCuR5B7NJ44MeF2v8C1NSGYTc060u/P+3t5GSEkeh7tQ2CVeBbEH5dO
x/oS7/O0ChQk2W2/Jg8kTQDT+NZmKXZ+kUohI6IJCxbrFmLQkk+GB1WWjUIahbMU
+ubK+lbnnLItnxlNSQkcBxj1wiuTCC65rlEIzebdsfbfcJ5pmOX6dfLzqoAGSuGs
Ck9SObyDbwlJTWLDDTxcgBsg0H3b3bHhG7RqDp8Ge51n9xVMHSH8yhqQ8RPLbDPK
kJp+T/V2cBqCa+AU0JSRWzTZgq2yuClAhQIDAQAB
-----END RSA PUBLIC KEY-----"""

REGISTRY_DIR = os.path.expanduser("~/.loaderflow")
REGISTRY_FILE = os.path.join(REGISTRY_DIR, ".registry")
LICENSE_FILE = os.path.join(REGISTRY_DIR, "loaderflow.lic")

# Two products share one codebase: the core app and the hardware/live
# flagship. A license names exactly one of them.
PRODUCT_CORE = "loaderflow"
PRODUCT_PRO = "loaderflow_pro"
KNOWN_PRODUCTS = (PRODUCT_CORE, PRODUCT_PRO)
TIER_CORE = "CORE"
TIER_PRO = "PRO"

PRODUCT_LABELS = {
    PRODUCT_CORE: "LoaderFlow",
    PRODUCT_PRO: "LoaderFlow Pro",
}

DEMO_DAYS = 14
TRIAL_DAYS = DEMO_DAYS

# The demo clock is signed and mirrored in two locations. This is obfuscation,
# not a security boundary: a determined user can patch the binary. It stops the
# obvious "edit the JSON / delete one file" bypass.
_DEMO_SECRET = b"LF-DEMO-2026-v2-clock"
_LAST_SEEN_WRITE_INTERVAL = 3600


def _secondary_registry_path() -> str:
    if sys.platform.startswith("darwin"):
        base = os.path.expanduser("~/Library/Application Support/LoaderFlow")
    elif sys.platform.startswith("win"):
        base = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "LoaderFlow")
    else:
        base = os.path.expanduser("~/.config/loaderflow")
    return os.path.join(base, ".demo_state")


def _demo_key() -> bytes:
    return _DEMO_SECRET + get_machine_id().encode("utf-8")


def _encode_state(state: dict) -> str:
    raw = json.dumps(state, sort_keys=True, separators=(",", ":")).encode("utf-8")
    signature = hmac.new(_demo_key(), raw, hashlib.sha256).hexdigest().encode("ascii")
    return base64.b64encode(raw + b"\n" + signature).decode("ascii")


def _decode_state(encoded: str):
    try:
        blob = base64.b64decode(encoded.strip())
        raw, signature = blob.rsplit(b"\n", 1)
        expected = hmac.new(_demo_key(), raw, hashlib.sha256).hexdigest().encode("ascii")
        if not hmac.compare_digest(signature, expected):
            return None
        state = json.loads(raw.decode("utf-8"))
        if not isinstance(state.get("first_launch"), (int, float)):
            return None
        return state
    except Exception:
        return None


def _read_state_file(path: str):
    try:
        with open(path, "r") as f:
            return _decode_state(f.read())
    except Exception:
        return None


def _write_state_file(path: str, state: dict) -> None:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(_encode_state(state))
    except Exception:
        pass


def _legacy_first_launch(path: str):
    """The v1 registry was unsigned base64 JSON. Honour its clock once."""
    try:
        with open(path, "r") as f:
            data = json.loads(base64.b64decode(f.read().strip()).decode("utf-8"))
        value = data.get("first_launch")
        return float(value) if isinstance(value, (int, float)) else None
    except Exception:
        return None


def _load_demo_state():
    paths = [REGISTRY_FILE, _secondary_registry_path()]
    states = [state for state in (_read_state_file(p) for p in paths) if state]
    existed = any(os.path.exists(p) for p in paths)

    if not states:
        legacy = [ts for ts in (_legacy_first_launch(p) for p in paths) if ts is not None]
        if existed and not legacy:
            # A state file exists but none is authentic: do not hand out a new demo.
            return {"first_launch": 0.0, "last_seen": 0.0, "tampered": True}, paths
        now = time.time()
        first_launch = min(legacy) if legacy else now
        state = {"first_launch": first_launch, "last_seen": now, "version": 2}
        for path in paths:
            _write_state_file(path, state)
        return dict(state, tampered=False), paths

    first_launch = min(state["first_launch"] for state in states)
    last_seen = max(state.get("last_seen", 0) for state in states)
    merged = {"first_launch": first_launch, "last_seen": last_seen, "version": 2}

    # Repair a missing or corrupt mirror from the surviving copy.
    for path in paths:
        if _read_state_file(path) != merged:
            _write_state_file(path, merged)

    return dict(merged, tampered=False), paths


def get_demo_status():
    """The 14-day demo clock, shared by the API and the license gate."""
    state, paths = _load_demo_state()
    now = time.time()
    first_launch = state["first_launch"]
    last_seen = state.get("last_seen", 0)

    # A clock moved backwards must not buy more demo time.
    effective_now = max(now, last_seen)
    elapsed = max(0.0, effective_now - first_launch)
    seconds_left = max(0.0, DEMO_DAYS * 86400 - elapsed)
    days_left = int(math.ceil(seconds_left / 86400))
    expired = seconds_left <= 0

    if not expired and (now - last_seen) > _LAST_SEEN_WRITE_INTERVAL:
        updated = {"first_launch": first_launch, "last_seen": now, "version": 2}
        for path in paths:
            _write_state_file(path, updated)

    return {
        "days_remaining": days_left,
        "days_left": days_left,
        "expired": expired,
        "is_expired": expired,
        "demo_days": DEMO_DAYS,
        "tampered": bool(state.get("tampered")),
    }


def get_trial_info():
    """Backward-compatible (days_left, is_expired) tuple."""
    status = get_demo_status()
    return status["days_left"], status["expired"]


def get_current_os_platform() -> str:
    """Returns normalized OS platform: 'mac', 'windows', or 'linux'."""
    if sys.platform.startswith("darwin"):
        return "mac"
    elif sys.platform.startswith("win"):
        return "windows"
    else:
        return "linux"


def normalize_os_name(os_name: str) -> str:
    """Normalizes OS string to standard identifier."""
    if not os_name:
        return "universal"
    raw = str(os_name).strip().lower()
    if raw in ["mac", "macos", "darwin", "osx", "apple"]:
        return "mac"
    elif raw in ["win", "windows", "win32", "win64"]:
        return "windows"
    elif raw in ["linux", "ubuntu", "debian", "rocky", "centos", "redhat"]:
        return "linux"
    elif raw in ["all", "universal", "any", "multi"]:
        return "universal"
    return raw


# ─── Machine binding ─────────────────────────────────────────────────────────
# A license may name one machine. The fingerprint is derived from the OS's
# stable machine identity and hashed before it ever leaves this process, so a
# .lic file never contains a raw serial number or MAC address.

def _raw_machine_identity() -> str:
    try:
        if sys.platform.startswith("darwin"):
            out = subprocess.run(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                capture_output=True, text=True, timeout=5,
            ).stdout
            match = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', out)
            if match:
                return match.group(1)
        elif sys.platform.startswith("win"):
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
            ) as key:
                return str(winreg.QueryValueEx(key, "MachineGuid")[0])
        else:
            for candidate in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
                if os.path.exists(candidate):
                    with open(candidate, "r") as fh:
                        value = fh.read().strip()
                    if value:
                        return value
    except Exception:
        pass
    # Last resort: hostname + first NIC. Less stable, but never empty.
    return f"{platform.node()}-{uuid.getnode()}"


def get_machine_id() -> str:
    """Stable, privacy-preserving fingerprint of this machine."""
    raw = _raw_machine_identity()
    return hashlib.sha256(("loaderflow-license:" + raw).encode("utf-8")).hexdigest()[:32]


# ─── Signed license files ───────────────────────────────────────────────────

def _os_error_message(target_os: str, current_os: str) -> str:
    os_display_map = {
        "mac": "macOS",
        "windows": "Windows",
        "linux": "Linux",
        "universal": "Universal (All OS)",
    }
    return (
        f"Lisensi ini dikunci khusus untuk {os_display_map.get(target_os, target_os)}, "
        f"tidak dapat digunakan pada {os_display_map.get(current_os, current_os)}. "
        f"Silakan hubungi admin jika Anda membutuhkan lisensi untuk platform ini."
    )


def verify_license_file(lic_path: str, check_machine: bool = True):
    """
    Verifies a .lic file and returns (payload, error_message).

    A license is accepted only when:
      * the RSA-2048 signature is valid,
      * the OS lock matches this machine,
      * it names a known LoaderFlow product,
      * it has not expired,
      * and, when the payload pins a machine, the machine matches.
    """
    if not os.path.exists(lic_path):
        return None, "File lisensi tidak ditemukan."

    try:
        with open(lic_path, "r") as f:
            lic_data = json.load(f)

        payload_json = base64.b64decode(lic_data["payload"])
        signature = base64.b64decode(lic_data["signature"])

        public_key = rsa.PublicKey.load_pkcs1(PUBLIC_KEY_PEM)

        # Verify RSA digital signature
        rsa.verify(payload_json, signature, public_key)

        payload = json.loads(payload_json.decode('utf-8'))
    except rsa.VerificationError:
        print("License verification failed: Invalid Signature")
        return None, "Tanda tangan digital tidak valid atau file lisensi telah dimodifikasi."
    except Exception as e:
        print(f"License parsing error: {e}")
        return None, f"Gagal membaca file lisensi: {str(e)}"

    product = str(payload.get("product") or "").strip().lower()
    if product not in KNOWN_PRODUCTS:
        return None, "File lisensi ini bukan untuk produk LoaderFlow."

    target_os = normalize_os_name(payload.get("os_target") or payload.get("os") or "universal")
    current_os = get_current_os_platform()
    if target_os != "universal" and target_os != current_os:
        err_msg = _os_error_message(target_os, current_os)
        print(f"License OS restriction mismatch: {err_msg}")
        return None, err_msg

    expires = payload.get("expires", "never")
    if expires not in (None, "", "never"):
        try:
            expires_at = float(expires)
        except (TypeError, ValueError):
            return None, "Tanggal kedaluwarsa lisensi tidak valid."
        if time.time() > expires_at:
            return None, "Lisensi sudah kedaluwarsa. Silakan perpanjang atau hubungi admin."

    bound_machine = payload.get("machine_id")
    if bound_machine and check_machine and str(bound_machine) != get_machine_id():
        return None, "Lisensi ini terikat ke mesin lain dan tidak dapat dipakai di sini."

    return payload, None


def license_capabilities(payload: dict) -> dict:
    """The product/features a verified payload grants."""
    product = str(payload.get("product") or "").strip().lower()
    tier = str(payload.get("tier") or (TIER_PRO if product == PRODUCT_PRO else TIER_CORE)).upper()
    features = payload.get("features") or []
    if isinstance(features, str):
        features = [item.strip() for item in features.split(",") if item.strip()]
    return {
        "product": product,
        "product_label": PRODUCT_LABELS.get(product, "LoaderFlow"),
        "tier": tier,
        "features": list(features),
        "expires": payload.get("expires", "never"),
        "machine_bound": bool(payload.get("machine_id")),
    }


def get_possible_license_paths():
    """
    Returns candidate license file paths in priority order:
    1. Portable next to the running executable / app (Portable SSD / Dongle mode)
    2. Current working directory / project root
    3. User Home Registry (~/.loaderflow/loaderflow.lic)
    """
    candidates = []

    # 1. Next to the running binary (Portable Dongle mode)
    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates.append(os.path.join(exe_dir, "loaderflow.lic"))
        candidates.append(os.path.join(exe_dir, "license.lic"))

        # On macOS, check parent folder outside .app bundle (e.g. /Applications or SSD root)
        if sys.platform.startswith("darwin") and ".app" in exe_dir:
            parent_of_app = exe_dir
            while parent_of_app and not parent_of_app.endswith(".app") and parent_of_app != "/":
                parent_of_app = os.path.dirname(parent_of_app)
            if parent_of_app.endswith(".app"):
                app_parent_dir = os.path.dirname(parent_of_app)
                candidates.append(os.path.join(app_parent_dir, "loaderflow.lic"))
                candidates.append(os.path.join(app_parent_dir, "license.lic"))
    else:
        # Dev mode root
        root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        candidates.append(os.path.join(root_dir, "loaderflow.lic"))
        candidates.append(os.path.join(root_dir, "license.lic"))

    # 2. Current working directory
    cwd = os.getcwd()
    candidates.append(os.path.join(cwd, "loaderflow.lic"))
    candidates.append(os.path.join(cwd, "license.lic"))

    # 3. Standard User Registry
    candidates.append(LICENSE_FILE)

    # Deduplicate while preserving priority order
    seen = set()
    result = []
    for c in candidates:
        norm = os.path.abspath(c)
        if norm not in seen:
            seen.add(norm)
            result.append(norm)

    return result


def get_license_status():
    """Checks the current license and trial status across portable paths and registry."""
    status = {
        "is_licensed": False,
        "is_trial": True,
        "trial_expired": False,
        "days_left": 0,
        "email": None,
        "name": None,
        "tier": "DEMO",
        "product": None,
        "product_label": None,
        "features": [],
        "expires": None,
        "machine_bound": False,
        "machine_id": get_machine_id(),
        "os_target": "universal",
        "current_os": get_current_os_platform(),
        "is_portable_dongle": False
    }

    # Check candidate license locations (prioritizing portable next to exe/app)
    for lic_candidate in get_possible_license_paths():
        if os.path.exists(lic_candidate):
            payload, err = verify_license_file(lic_candidate)
            if payload:
                status.update(license_capabilities(payload))
                status.update({
                    "is_licensed": True,
                    "is_trial": False,
                    "email": payload.get("email"),
                    "name": payload.get("name"),
                    "os_target": normalize_os_name(payload.get("os_target") or payload.get("os") or "universal"),
                    "is_portable_dongle": (os.path.abspath(lic_candidate) != os.path.abspath(LICENSE_FILE)),
                })
                return status

    # If no valid license found in any path, fallback to trial check
    days_left, is_expired = get_trial_info()
    status["days_left"] = days_left
    status["trial_expired"] = is_expired

    return status


def install_license(source_lic_path: str):
    """Copies a valid .lic file to the registry directory."""
    payload, err_msg = verify_license_file(source_lic_path)
    if not payload:
        return False, err_msg or "File lisensi tidak valid atau rusak."

    try:
        import shutil
        os.makedirs(REGISTRY_DIR, exist_ok=True)
        shutil.copy2(source_lic_path, LICENSE_FILE)

        caps = license_capabilities(payload)
        target_os = normalize_os_name(payload.get("os_target") or payload.get("os") or "universal")
        os_label = "macOS" if target_os == "mac" else ("Windows" if target_os == "windows" else ("Linux" if target_os == "linux" else "Universal"))

        return True, f"Lisensi {caps['product_label']} {caps['tier']} ({os_label}) berhasil diaktifkan!"
    except Exception as e:
        return False, f"Failed to install license: {e}"
