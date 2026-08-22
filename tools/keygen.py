import os
import sys
import json
import time
import base64
import rsa

KEY_DIR = os.path.join(os.path.dirname(__file__), "keys")

def generate_keys():
    """Generates a new RSA 2048-bit key pair."""
    os.makedirs(KEY_DIR, exist_ok=True)
    public_key, private_key = rsa.newkeys(2048)

    priv_pem = private_key.save_pkcs1()
    pub_pem = public_key.save_pkcs1()

    with open(os.path.join(KEY_DIR, "private_key.pem"), "wb") as f:
        f.write(priv_pem)
    with open(os.path.join(KEY_DIR, "public_key.pem"), "wb") as f:
        f.write(pub_pem)
    
    print("Keys generated in tools/keys/ directory.")
    print("WARNING: KEEP private_key.pem SECRET! NEVER commit it to git.")
    print("Copy the contents of public_key.pem to cli/license_manager.py")

def normalize_os_choice(raw_os: str) -> str:
    """Normalizes OS input string."""
    if not raw_os:
        return "universal"
    raw = str(raw_os).strip().lower()
    if raw in ["1", "mac", "macos", "darwin", "apple"]:
        return "mac"
    elif raw in ["2", "win", "windows", "win32", "pc"]:
        return "windows"
    elif raw in ["3", "linux", "ubuntu", "debian", "rocky"]:
        return "linux"
    elif raw in ["4", "all", "universal", "any", "multi"]:
        return "universal"
    return raw

def generate_license(email: str, tier: str = "PRO", name: str = None, os_target: str = "mac", out_dir: str = "."):
    """Generates a .lic file locked to a specific OS (or universal) for a given email."""
    priv_path = os.path.join(KEY_DIR, "private_key.pem")
    if not os.path.exists(priv_path):
        print("[!] ERROR: Private key not found. Run 'python keygen.py --gen-keys' first.")
        return None

    with open(priv_path, "rb") as f:
        private_key = rsa.PrivateKey.load_pkcs1(f.read())

    normalized_os = normalize_os_choice(os_target)
    os_display_map = {
        "mac": "macOS",
        "windows": "Windows",
        "linux": "Linux",
        "universal": "Universal (All Platforms)"
    }

    payload = {
        "email": email.strip(),
        "tier": tier.strip().upper(),
        "name": name.strip() if name else email.split("@")[0].capitalize(),
        "os_target": normalized_os,
        "issued_at": time.time(),
        "expires": "never"
    }
    payload_json = json.dumps(payload, separators=(',', ':')).encode('utf-8')
    
    # Sign the payload using SHA-256
    signature = rsa.sign(payload_json, private_key, 'SHA-256')
    
    # Encode as Base64
    lic_data = {
        "payload": base64.b64encode(payload_json).decode('utf-8'),
        "signature": base64.b64encode(signature).decode('utf-8')
    }
    
    os.makedirs(out_dir, exist_ok=True)
    out_file = os.path.join(out_dir, f"{email}.lic")
    with open(out_file, "w") as f:
        json.dump(lic_data, f, indent=2)
        
    print(f"\n[✓] SUCCESS: Official License Generated!")
    print(f"    File Location  : {out_file}")
    print(f"    Licensed To    : {payload.get('name')} <{payload.get('email')}>")
    print(f"    License Tier   : {payload.get('tier')}")
    print(f"    Target OS Lock : {os_display_map.get(normalized_os, normalized_os)}")
    print(f"    Validity       : Lifetime (Never Expires)")
    return out_file

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="LoaderFlow Official License Generator (Admin)")
    parser.add_argument("--gen-keys", action="store_true", help="Generate a new RSA 2048 key pair")
    parser.add_argument("--email", type=str, help="Email address of the buyer")
    parser.add_argument("--name", type=str, help="Full Name or Studio Name")
    parser.add_argument("--tier", type=str, default="PRO", help="License tier (PRO/STUDIO)")
    parser.add_argument("--os", type=str, default="mac", choices=["mac", "win", "windows", "linux", "all", "universal"], help="Target OS restriction (mac, win, linux, all)")
    parser.add_argument("--out", type=str, default=".", help="Output directory")
    
    args = parser.parse_args()
    
    if args.gen_keys:
        generate_keys()
    elif args.email:
        generate_license(args.email, args.tier, args.name, args.os, args.out)
    else:
        print("\n=======================================================")
        print("     🎬 LOADERFLOW - OFFICIAL LICENSE GENERATOR")
        print("=======================================================")
        email = input("Masukkan Email Pembeli   : ").strip()
        if not email:
            print("[!] Email tidak boleh kosong.")
            sys.exit(1)
        name = input("Nama Pembeli / Studio    : ").strip()
        tier_input = input("Tier (Default: PRO)      : ").strip() or "PRO"
        
        print("\nPilih Target Sistem Operasi (OS Lock):")
        print("  1. macOS (Khusus Apple Mac)")
        print("  2. Windows (Khusus PC Windows)")
        print("  3. Linux (Khusus Linux)")
        print("  4. Universal (Berlaku di Semua OS)")
        os_input = input("Pilihan OS [1-4, Default: 1 (macOS)]: ").strip() or "1"
        
        generate_license(email, tier_input, name or None, os_input)

