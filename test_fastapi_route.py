import base64
import os

b64_dest_dir = "L1ZvbHVtZXMva3J1cHVrL2xvYWRlcl9ydW4="
rest_of_path = "reports/shoot_list_report.html"

pad = len(b64_dest_dir) % 4
if pad:
    b64_dest_dir += "=" * (4 - pad)
dest_dir = base64.urlsafe_b64decode(b64_dest_dir).decode("utf-8")
file_path = os.path.join(dest_dir, rest_of_path)
print(f"File path: {file_path}")
