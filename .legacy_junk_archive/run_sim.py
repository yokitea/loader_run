from pydantic import BaseModel
from typing import Optional, List

card_names = ["CAM_A", "CAM_B"]
prefix = "PGYM"

for idx, src_dir in enumerate(["src1", "src2"]):
    c_name = card_names[idx] if card_names and idx < len(card_names) else None
    print(f"c_name: {c_name}, type: {type(c_name)}")
    if c_name:
        safe_c_name = f"{prefix}_{c_name}" if prefix and not c_name.startswith(prefix) else c_name
        print(safe_c_name)
