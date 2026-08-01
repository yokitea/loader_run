import sys, os
sys.path.insert(0, os.path.abspath('.'))
from cli.exporters import export_pdf_report

clips = [
    {"name": "C0008.MP4", "card": "CAM_B", "shoot_date": "2026-07-30", "duration_seconds": 20.64, "fps": 25.0, "resolution": "3840x2160"}
]
project_metadata = {"project_title": "Test", "director": "Dir"}
export_pdf_report(clips, "test_output.pdf", project_metadata)
print("PDF OK")
