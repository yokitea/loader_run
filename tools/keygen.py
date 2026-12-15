"""LoaderFlow license generator (admin tool).

The signing key must never live inside this repository. By default it is read
from ~/.config/loaderflow-license/private_key.pem; override the location with
LOADERFLOW_LICENSE_PRIVATE_KEY.
"""

import argparse
import base64
import json
import os
import sys
import time

import rsa

KEY_ENV = "LOADERFLOW_LICENSE_PRIVATE_KEY"
DEFAULT_KEY_DIR = os.path.expanduser("~/.config/loaderflow-license")
DEFAULT_KEY_PATH = os.path.join(DEFAULT_KEY_DIR, "private_key.pem")

PRODUCTS = ("loaderflow", "loaderflow_pro")
DEFAULT_FEATURES = {
    "loaderflow": ["ingest", "reports", "transcode", "nle_export", "speedflow_bridge", "themes"],
    "loaderflow_pro": ["ingest", "reports", "transcode", "nle_export", "speedflow_bridge", "themes",
                       "quick_cdl", "decklink", "live_feed", "multicam_live"],
}
DEFAULT_TIERS = {"loaderflow": "CORE", "loaderflow_pro": "PRO"}


def private_key_path() -> str:
    return os.environ.get(KEY_ENV) or DEFAULT_KEY_PATH


def _assert_outside_repo(path: str) -> None:
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    resolved = os.path.abspath(path)
    try:
        inside_repo = os.path.commonpath([resolved, repo_root]) == repo_root
    except ValueError:
        # Different drives on Windows: the path cannot be inside the repo.
        inside_repo = False
    if inside_repo:
        raise SystemExit(
            "Refusing to use a signing key stored inside the repository. "
            f"Move it outside {repo_root} first."
        )


def generate_keys(out_dir: str = None) -> None:
    """Generates a new RSA 2048-bit key pair outside the repository."""
    out_dir = out_dir or os.path.dirname(private_key_path())
    os.makedirs(out_dir, exist_ok=True)
    priv_path = os.path.join(out_dir, "private_key.pem")
    pub_path = os.path.join(out_dir, "public_key.pem")
    _assert_outside_repo(priv_path)

    public_key, private_key = rsa.newkeys(2048)
    with open(priv_path, "wb") as f:
        f.write(private_key.save_pkcs1())
    os.chmod(priv_path, 0o600)
    with open(pub_path, "wb") as f:
        f.write(public_key.save_pkcs1())

    print(f"Keys generated:\n  private: {priv_path} (keep offline, never commit)\n  public : {pub_path}")
    print("Embed public_key.pem into cli/license_manager.py (PUBLIC_KEY_PEM).")


def load_private_key():
    path = private_key_path()
    _assert_outside_repo(path)
    if not os.path.exists(path):
        raise SystemExit(
            f"Private key not found at {path}. Run 'python tools/keygen.py --gen-keys' "
            f"or set {KEY_ENV}."
        )
    with open(path, "rb") as f:
        return rsa.PrivateKey.load_pkcs1(f.read())


def normalize_product(value: str) -> str:
    raw = (value or "loaderflow").strip().lower()
    aliases = {"core": "loaderflow", "loaderflow": "loaderflow", "pro": "loaderflow_pro", "loaderflow_pro": "loaderflow_pro"}
    product = aliases.get(raw)
    if product not in PRODUCTS:
        raise SystemExit(f"Unknown product {value!r}. Use one of: {', '.join(PRODUCTS)}")
    return product


def normalize_os_choice(raw_os: str) -> str:
    if not raw_os:
        return "universal"
    raw = str(raw_os).strip().lower()
    if raw in ["1", "mac", "macos", "darwin", "apple"]:
        return "mac"
    if raw in ["2", "win", "windows", "win32", "pc"]:
        return "windows"
    if raw in ["3", "linux", "ubuntu", "debian", "rocky"]:
        return "linux"
    if raw in ["4", "all", "universal", "any", "multi"]:
        return "universal"
    return raw


def generate_license(
    email: str,
    product: str = "loaderflow",
    tier: str = None,
    name: str = None,
    os_target: str = "mac",
    features=None,
    machine_id: str = None,
    expires="never",
    out_dir: str = ".",
):
    """Generates a signed .lic file for one buyer."""
    private_key = load_private_key()
    product = normalize_product(product)
    normalized_os = normalize_os_choice(os_target)

    if features is None:
        features = DEFAULT_FEATURES[product]
    elif isinstance(features, str):
        features = [item.strip() for item in features.split(",") if item.strip()]

    payload = {
        "email": email.strip(),
        "name": name.strip() if name else email.split("@")[0].capitalize(),
        "product": product,
        "tier": (tier or DEFAULT_TIERS[product]).strip().upper(),
        "features": list(features),
        "os_target": normalized_os,
        "issued_at": time.time(),
        "expires": expires,
    }
    if machine_id:
        payload["machine_id"] = machine_id.strip()

    payload_json = json.dumps(payload, separators=(',', ':')).encode('utf-8')
    signature = rsa.sign(payload_json, private_key, 'SHA-256')

    lic_data = {
        "payload": base64.b64encode(payload_json).decode('utf-8'),
        "signature": base64.b64encode(signature).decode('utf-8')
    }

    os.makedirs(out_dir, exist_ok=True)
    out_file = os.path.join(out_dir, f"{email}.lic")
    with open(out_file, "w") as f:
        json.dump(lic_data, f, indent=2)

    print("\n[✓] License generated")
    print(f"    File        : {out_file}")
    print(f"    Licensed to : {payload['name']} <{payload['email']}>")
    print(f"    Product     : {product} / {payload['tier']}")
    print(f"    Features    : {', '.join(payload['features'])}")
    print(f"    OS lock     : {normalized_os}")
    print(f"    Machine     : {payload.get('machine_id', 'unbound')}")
    print(f"    Expires     : {expires}")
    return out_file


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="LoaderFlow license generator (admin)")
    parser.add_argument("--gen-keys", action="store_true", help="Generate a new RSA 2048 key pair outside the repo")
    parser.add_argument("--key-dir", help="Directory for --gen-keys (default: next to the configured key)")
    parser.add_argument("--email", help="Buyer email")
    parser.add_argument("--name", help="Buyer / studio name")
    parser.add_argument("--product", default="loaderflow", help="loaderflow or loaderflow_pro")
    parser.add_argument("--tier", help="CORE / PRO (default follows the product)")
    parser.add_argument("--os", default="mac", choices=["mac", "win", "windows", "linux", "all", "universal"])
    parser.add_argument("--features", help="Comma-separated feature list (default: product defaults)")
    parser.add_argument("--machine-id", help="Pin the license to a machine fingerprint")
    parser.add_argument("--bind-this-machine", action="store_true", help="Pin to this machine's fingerprint")
    parser.add_argument("--expires", default="never", help="'never' or a Unix timestamp")
    parser.add_argument("--out", default=".", help="Output directory")

    args = parser.parse_args()

    if args.gen_keys:
        generate_keys(args.key_dir)
    elif args.email:
        machine_id = args.machine_id
        if args.bind_this_machine:
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            from cli.license_manager import get_machine_id
            machine_id = get_machine_id()
        generate_license(
            args.email, args.product, args.tier, args.name, args.os,
            args.features, machine_id, args.expires, args.out,
        )
    else:
        print("\n=======================================================")
        print("     LOADERFLOW - OFFICIAL LICENSE GENERATOR")
        print("=======================================================")
        email = input("Buyer Email             : ").strip()
        if not email:
            print("[!] Email is required.")
            sys.exit(1)
        name = input("Buyer / Studio Name     : ").strip()
        product = input("Product [core/pro]      : ").strip() or "core"
        tier = input("Tier (blank = default)  : ").strip() or None
        print("\nTarget OS:  1 macOS   2 Windows   3 Linux   4 Universal")
        os_input = input("Choice [1-4, default 1] : ").strip() or "1"
        machine_id = input("Machine ID (blank = unbound): ").strip() or None
        generate_license(email, product, tier, name or None, os_input, machine_id=machine_id)
