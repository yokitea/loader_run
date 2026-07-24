from cli.exporters import export_pdf_report
clips_data = [
    {"name": "A001C001_240722_R1J1.braw", "card": "A001", "scene": "1", "take": "1", "start_tc": "01:00:00:00", "end_tc": "01:00:10:00", "duration_seconds": 10, "resolution": "4K", "fps": 24.0}
]
project_metadata = {"project_title": "Test Project", "director": "John Doe"}
export_pdf_report(clips_data, "test_output.pdf", project_metadata)
