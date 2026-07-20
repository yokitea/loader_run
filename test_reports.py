import os
from cli.exporters import export_pdf_report, export_ale

project_metadata = {
    "project_title": "Interstellar",
    "director": "Chris Nolan",
    "dop": "Hoyte van Hoytema",
    "loader": "Rush",
    "shoot_date": "2026-07-17",
    "location": "Iceland"
}

clips = [
    {
        "name": "A001C001_260717_RUSH.mxf",
        "rating": "OK",
        "scene": "1A",
        "take": "1",
        "start_tc": "01:00:00:00",
        "end_tc": "01:00:05:00",
        "duration_seconds": 5.0,
        "fps": 24.0,
        "resolution": "4096x2160",
        "still_path": "/tmp/dummy_still.jpg",
        "notes": "Great take, keep this."
    },
    {
        "name": "A001C002_260717_RUSH.mxf",
        "rating": "NG",
        "scene": "1A",
        "take": "2",
        "start_tc": "01:00:05:00",
        "end_tc": "01:00:10:00",
        "duration_seconds": 5.0,
        "fps": 24.0,
        "resolution": "4096x2160",
        "still_path": "",
        "notes": "Camera shake."
    }
]

# Create a dummy image
from PIL import Image
Image.new('RGB', (160, 90), color='red').save('/tmp/dummy_still.jpg')

export_pdf_report(clips, "test_report.pdf", project_metadata)
export_ale(clips, "test_metadata.ale", project_metadata)

print("Check test_report.pdf and test_metadata.ale")
