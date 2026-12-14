import os
import sys
import json
import time
import base64
import hashlib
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

INITIAL_TRIAL_DAYS = 30
FIRST_EXTENSION_DAYS = 15
SECOND_EXTENSION_DAYS = 7
MAX_EXTENSIONS = 2
TRIAL_DAYS = INITIAL_TRIAL_DAYS


def _ensure_registry():
    os.makedirs(REGISTRY_DIR, exist_ok=True)
    if not os.path.exists(REGISTRY_FILE):
        # Record first launch time
        data = {
            "first_launch": time.time(),
            "trial_duration_days": INITIAL_TRIAL_DAYS,
            "extension_count": 0,
            "extension_history": []
        }
        # Base64 encode it so it's not immediately obvious to casual users
        encoded = base64.b64encode(json.dumps(data).encode('utf-8')).decode('utf-8')
        with open(REGISTRY_FILE, "w") as f:
            f.write(encoded)


def get_trial_info():
    """Returns (days_left, is_expired)"""
    _ensure_registry()
    try:
        with open(REGISTRY_FILE, "r") as f:
            encoded = f.read().strip()
            data = json.loads(base64.b64decode(encoded).decode('utf-8'))
            first_launch = data.get("first_launch", time.time())
            trial_duration_days = data.get("trial_duration_days", INITIAL_TRIAL_DAYS)

        elapsed_seconds = time.time() - first_launch
        elapsed_days = elapsed_seconds / (24 * 3600)
        days_left = max(0, trial_duration_days - elapsed_days)
        is_expired = days_left <= 0
        return int(days_left), is_expired
    except Exception:
        # If file is tampered with, assume expired to be safe
        return 0, True


def get_extension_details():
    """Returns detailed trial and extension metrics."""
    _ensure_registry()
    try:
        with open(REGISTRY_FILE, "r") as f:
            encoded = f.read().strip()
            data = json.loads(base64.b64decode(encoded).decode('utf-8'))
            first_launch = data.get("first_launch", time.time())
            trial_duration_days = data.get("trial_duration_days", INITIAL_TRIAL_DAYS)
            extension_count = data.get("extension_count", 0)
            history = data.get("extension_history", [])

        elapsed_seconds = time.time() - first_launch
        elapsed_days = elapsed_seconds / (24 * 3600)
        days_left = max(0, trial_duration_days - elapsed_days)
        is_expired = days_left <= 0

        can_extend = extension_count < MAX_EXTENSIONS
        next_extension_days = FIRST_EXTENSION_DAYS if extension_count == 0 else (SECOND_EXTENSION_DAYS if extension_count == 1 else 0)

        return {
            "days_left": int(days_left),
            "is_expired": is_expired,
            "trial_duration_days": trial_duration_days,
            "extension_count": extension_count,
            "max_extensions": MAX_EXTENSIONS,
            "can_extend": can_extend,
            "next_extension_days": next_extension_days,
            "history": history
        }
    except Exception:
        return {
            "days_left": 0,
            "is_expired": True,
            "trial_duration_days": INITIAL_TRIAL_DAYS,
            "extension_count": MAX_EXTENSIONS,
            "max_extensions": MAX_EXTENSIONS,
            "can_extend": False,
            "next_extension_days": 0,
            "history": []
        }


def extend_trial():
    """
    Extends trial for beta testers:
    - Slot 1 (extension_count == 0): +15 days
    - Slot 2 (extension_count == 1): +7 days
    - Slot 3+ (extension_count >= 2): Refused (Max limit reached)
    Returns (success: bool, message: str, new_days_left: int)
    """
    _ensure_registry()
    try:
        with open(REGISTRY_FILE, "r") as f:
            encoded = f.read().strip()
            data = json.loads(base64.b64decode(encoded).decode('utf-8'))

        extension_count = data.get("extension_count", 0)
        history = data.get("extension_history", [])

        if extension_count >= MAX_EXTENSIONS:
            return False, "Batas perpanjangan trial beta sudah habis. Anda sudah menggunakan 2x kesempatan perpanjangan (+15 hari & +7 hari). Silakan hubungi admin untuk lisensi resmi.", 0

        if extension_count == 0:
            new_duration = FIRST_EXTENSION_DAYS
            extension_count = 1
            msg = f"Selamat! Trial LoaderFlow berhasil diperpanjang +{FIRST_EXTENSION_DAYS} Hari. (Ekstensi 1 dari {MAX_EXTENSIONS} terpakai)"
        elif extension_count == 1:
            new_duration = SECOND_EXTENSION_DAYS
            extension_count = 2
            msg = f"Selamat! Trial LoaderFlow berhasil diperpanjang +{SECOND_EXTENSION_DAYS} Hari. (Ekstensi 2 dari {MAX_EXTENSIONS} terpakai - ini adalah perpanjangan terakhir)"
        else:
            return False, "Batas perpanjangan trial habis.", 0

        now_ts = time.time()
        history.append({
            "extended_at": now_ts,
            "days_added": new_duration,
            "stage": extension_count
        })

        data["first_launch"] = now_ts
        data["trial_duration_days"] = new_duration
        data["extension_count"] = extension_count
        data["extension_history"] = history

        new_encoded = base64.b64encode(json.dumps(data).encode('utf-8')).decode('utf-8')
        with open(REGISTRY_FILE, "w") as f:
            f.write(new_encoded)

        return True, msg, new_duration
    except Exception as e:
        return False, f"Gagal memperpanjang trial: {str(e)}", 0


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
