import os
import json
import base64
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization

KEY_DIR = os.path.join(os.path.dirname(__file__), "keys")

def generate_keys():
    """Generates a new Ed25519 key pair."""
    os.makedirs(KEY_DIR, exist_ok=True)
    private_key = ed25519.Ed25519PrivateKey.generate()
    public_key = private_key.public_key()

    priv_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption()
    )
    pub_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo
    )

    with open(os.path.join(KEY_DIR, "private_key.pem"), "wb") as f:
        f.write(priv_pem)
    with open(os.path.join(KEY_DIR, "public_key.pem"), "wb") as f:
        f.write(pub_pem)
    
    print("Keys generated in tools/keys/ directory.")
    print("WARNING: KEEP private_key.pem SECRET! NEVER commit it to git.")
    print("Copy the contents of public_key.pem to cli/license_manager.py")

def generate_license(email: str, tier: str = "PRO"):
    """Generates a .lic file for a given email."""
    priv_path = os.path.join(KEY_DIR, "private_key.pem")
    if not os.path.exists(priv_path):
        print("Private key not found. Run 'python keygen.py --gen-keys' first.")
        return

    with open(priv_path, "rb") as f:
        private_key = serialization.load_pem_private_key(f.read(), password=None)

    payload = {
        "email": email,
        "tier": tier,
        "expires": "never"
    }
    payload_json = json.dumps(payload, separators=(',', ':')).encode('utf-8')
    
    # Sign the payload
    signature = private_key.sign(payload_json)
    
    # Encode as Base64 so it can be easily copied/stored as text
    lic_data = {
        "payload": base64.b64encode(payload_json).decode('utf-8'),
        "signature": base64.b64encode(signature).decode('utf-8')
    }
    
    out_file = f"{email}.lic"
    with open(out_file, "w") as f:
        json.dump(lic_data, f, indent=2)
        
    print(f"License generated: {out_file}")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="LoaderFlow License Keygen")
    parser.add_argument("--gen-keys", action="store_true", help="Generate a new key pair")
    parser.add_argument("--email", type=str, help="Email to generate license for")
    parser.add_argument("--tier", type=str, default="PRO", help="License tier (PRO/STUDIO)")
    
    args = parser.parse_args()
    
    if args.gen_keys:
        generate_keys()
    elif args.email:
        generate_license(args.email, args.tier)
    else:
        parser.print_help()
