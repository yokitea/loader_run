import os
import json
import time
import base64
from pathlib import Path
import rsa

PUBLIC_KEY_PEM = b"""-----BEGIN RSA PUBLIC KEY-----
MIIBCgKCAQEAu6e7kVj0GgsNads4egMw6Iyec31wjM/Ayb9IjmzbjSqBA3e+89Ax
KgjWi39c5PKwEmLkBXzwkLHK0dy/5czn/k6TCPlcWvF8/3zN3sYPfGf3/YPTkWei
uac91NjEEn5p4LfvcQzcsWvkCaEAAJBblyD0zeZeAKmtQ0W1RC+KZj7wIz7ymh1b
ItuBc7nA+fbbeCBvLQ5vCOThKM9DN4UFHbdBCOQfB8dQSZzY8+lvyLIq8JoT3bo3
UybQPgwFhDKN+h+irNqf1nrFC5iGyIG4sdLBbSuLwtNzWvQkA5yk+c1iQB+0INfb
n5V1Y3eNhxjwzqEIhy3AGLmjtOJDAcrd4wIDAQAB
-----END RSA PUBLIC KEY-----"""

REGISTRY_DIR = os.path.expanduser("~/.loaderflow")
REGISTRY_FILE = os.path.join(REGISTRY_DIR, ".registry")
LICENSE_FILE = os.path.join(REGISTRY_DIR, "loaderflow.lic")
TRIAL_DAYS = 30

def _ensure_registry():
    os.makedirs(REGISTRY_DIR, exist_ok=True)
    if not os.path.exists(REGISTRY_FILE):
        # Record first launch time
        data = {"first_launch": time.time()}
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
            
        elapsed_seconds = time.time() - first_launch
        elapsed_days = elapsed_seconds / (24 * 3600)
        days_left = max(0, TRIAL_DAYS - elapsed_days)
        is_expired = days_left <= 0
        return int(days_left), is_expired
    except Exception:
        # If file is tampered with, assume expired to be safe
        return 0, True

def verify_license_file(lic_path: str):
    """Verifies a .lic file and returns the payload if valid."""
    if not os.path.exists(lic_path):
        return None
        
    try:
        with open(lic_path, "r") as f:
            lic_data = json.load(f)
            
        payload_json = base64.b64decode(lic_data["payload"])
        signature = base64.b64decode(lic_data["signature"])
        
        public_key = rsa.PublicKey.load_pkcs1(PUBLIC_KEY_PEM)
        
        # Verify (will raise VerificationError if invalid)
        rsa.verify(payload_json, signature, public_key)
        
        # If verify doesn't raise an exception, it's valid
        payload = json.loads(payload_json.decode('utf-8'))
        return payload
    except rsa.VerificationError:
        print("License verification failed: Invalid Signature")
        return None
    except Exception as e:
        print(f"License parsing error: {e}")
        return None

def get_license_status():
    """Checks the current license and trial status."""
    status = {
        "is_licensed": False,
        "is_trial": True,
        "trial_expired": False,
        "days_left": 0,
        "email": None,
        "tier": "FREE"
    }
    
    # Check if a valid license exists
    if os.path.exists(LICENSE_FILE):
        payload = verify_license_file(LICENSE_FILE)
        if payload:
            status["is_licensed"] = True
            status["is_trial"] = False
            status["email"] = payload.get("email")
            status["tier"] = payload.get("tier", "PRO")
            return status
            
    # If no valid license, check trial
    days_left, is_expired = get_trial_info()
    status["days_left"] = days_left
    status["trial_expired"] = is_expired
    
    return status

def install_license(source_lic_path: str):
    """Copies a valid .lic file to the registry directory."""
    payload = verify_license_file(source_lic_path)
    if not payload:
        return False, "Invalid or corrupted license file."
        
    try:
        import shutil
        os.makedirs(REGISTRY_DIR, exist_ok=True)
        shutil.copy2(source_lic_path, LICENSE_FILE)
        return True, "License activated successfully!"
    except Exception as e:
        return False, f"Failed to install license: {e}"
