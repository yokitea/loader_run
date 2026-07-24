import os
from pathlib import Path

lib_dir = Path("/Users/rush/Library/Application Support/LoaderFlow/engines/arri/art-cmd_1.0.0_macos_universal/lib")
for f in lib_dir.iterdir():
    if f.is_file() and f.stat().st_size < 100:
        with open(f, "r") as text_file:
            target = text_file.read().strip()
        if (lib_dir / target).exists():
            f.unlink()
            os.symlink(target, f)
            print(f"Fixed symlink: {f.name} -> {target}")
