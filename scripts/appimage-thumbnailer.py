#!/usr/bin/env python3
import sys
import os
import subprocess
import tempfile
import urllib.parse
from PIL import Image

def main():
    if len(sys.argv) < 3:
        sys.exit(1)
        
    input_arg = sys.argv[1]
    output_arg = sys.argv[2]
    size = int(sys.argv[3]) if len(sys.argv) > 3 else 256
    
    if input_arg.startswith("file://"):
        input_path = urllib.parse.unquote(urllib.parse.urlparse(input_arg).path)
    else:
        input_path = os.path.abspath(input_arg)
        
    if not os.path.exists(input_path):
        sys.exit(1)
        
    with tempfile.TemporaryDirectory() as tmpdir:
        try:
            subprocess.run(
                [input_path, "--appimage-extract", ".DirIcon"],
                cwd=tmpdir,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=True
            )
            icon_path = os.path.join(tmpdir, "squashfs-root", ".DirIcon")
            if os.path.exists(icon_path):
                img = Image.open(icon_path).convert("RGBA")
                img.thumbnail((size, size), Image.LANCZOS)
                os.makedirs(os.path.dirname(os.path.abspath(output_arg)), exist_ok=True)
                img.save(output_arg, "PNG")
                sys.exit(0)
        except Exception:
            pass

    sys.exit(1)

if __name__ == "__main__":
    main()
