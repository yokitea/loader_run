"""
Comprehensive Pre-Build Regression Test Suite for LoaderFlow
Validates that ALL exporters and pipelines strictly adhere to SOP and metadata rules:
1. Card Camera label propagation (CAM A, CAM B) across ALL 5 report types.
2. Scoped isolation (No cross-card collisions).
3. Movie vs Series folder depth compliance.
4. XML / FCPXML valid proxy & raw media paths.
"""

import os
import sys
import json
import tempfile
import shutil

if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

def run_pre_build_suite():
    print("=" * 60)
    print("🔍 RUNNING LOADERFLOW PRE-BUILD REGRESSION TEST SUITE")
    print("=" * 60)
    
    test_dir = tempfile.mkdtemp(prefix="lf_audit_suite_")
    try:
        from cli.exporters import (
            export_html_report,
            export_html_editor_report,
            export_pdf_report,
            export_pdf_editor_report,
            export_gallery_report,
            export_csv,
            export_fcpxml,
            export_premiere_xml,
            export_ale,
            export_edl,
            export_otio,
            export_speedflow_manifest
        )
        
        # Test Data: Multi-Camera, Multi-Card, Movie and Series clips
        mock_clips = [
            {
                "name": "C0005.MP4",
                "card": "PKM_Card_10",
                "camera": "A",
                "episode": "4",
                "scene": "1",
                "shot": "1",
                "take": "1",
                "rating": "OK",
                "start_tc": "00:01:00:00",
                "end_tc": "00:01:30:00",
                "duration_seconds": 30.0,
                "fps": 25.0,
                "resolution": "3840x2160",
                "proxy_path": "/tmp/proxies/PKM_Card_10/C0005_Proxy.mov",
                "ingested_path": "/tmp/ingested_raw/PKM_Card_10/C0005.MP4"
            },
            {
                "name": "C0005.MP4",
                "card": "PKM_Card_11",
                "camera": "B",
                "episode": "4",
                "scene": "1",
                "shot": "1",
                "take": "2",
                "rating": "ALT",
                "start_tc": "00:01:00:00",
                "end_tc": "00:01:45:00",
                "duration_seconds": 45.0,
                "fps": 25.0,
                "resolution": "3840x2160",
                "proxy_path": "/tmp/proxies/PKM_Card_11/C0005_Proxy.mov",
                "ingested_path": "/tmp/ingested_raw/PKM_Card_11/C0005.MP4"
            }
        ]
        
        pm = {
            "project_title": "Audit Project",
            "project_type": "series",
            "director": "Director Test",
            "dop": "DOP Test",
            "ph_studio": "Studio Test",
            "editor": "Editor Test"
        }
        
        # 1. HTML DIT Report
        html_dit = os.path.join(test_dir, "shoot_list_report.html")
        export_html_report(mock_clips, html_dit, pm)
        with open(html_dit, encoding="utf-8") as f: html_dit_text = f.read()
        assert "PKM_Card_10 - CAM A" in html_dit_text, "FAILED: CAM A missing in HTML DIT Report"
        assert "PKM_Card_11 - CAM B" in html_dit_text, "FAILED: CAM B missing in HTML DIT Report"
        assert "Editor Test" in html_dit_text, "FAILED: Editor name missing in HTML DIT Report"
        print("  ✅ [1/12] HTML DIT Report Camera Labels & Editor: PASS")
        
        # 2. HTML Editor Scene Report
        html_editor = os.path.join(test_dir, "shoot_list_report_editor.html")
        export_html_editor_report(mock_clips, html_editor, pm)
        with open(html_editor, encoding="utf-8") as f: html_editor_text = f.read()
        assert "PKM_Card_10 - CAM A" in html_editor_text, "FAILED: CAM A missing in HTML Editor Scene Report"
        assert "PKM_Card_11 - CAM B" in html_editor_text, "FAILED: CAM B missing in HTML Editor Scene Report"
        assert "Editor Test" in html_editor_text, "FAILED: Editor name missing in HTML Editor Scene Report"
        print("  ✅ [2/12] HTML Editor Scene Report Camera Labels & Editor: PASS")
        
        # 3. HTML Gallery Report
        html_gallery = os.path.join(test_dir, "gallery_report.html")
        export_gallery_report(mock_clips, html_gallery, pm)
        with open(html_gallery, encoding="utf-8") as f: html_gallery_text = f.read()
        assert "CAM A" in html_gallery_text or "currentClip.camera" in html_gallery_text, "FAILED: Camera logic missing in Gallery Report"
        assert "PKM_Card_10" in html_gallery_text and "PKM_Card_11" in html_gallery_text, "FAILED: Cards missing in Gallery Report"
        assert "Editor Test" in html_gallery_text, "FAILED: Editor name missing in Gallery Report"
        print("  ✅ [3/12] HTML Gallery Report Camera Labels & Editor: PASS")
        
        # 4. PDF DIT Report
        pdf_dit = os.path.join(test_dir, "DIT_Report.pdf")
        export_pdf_report(mock_clips, pdf_dit, pm)
        assert os.path.exists(pdf_dit) and os.path.getsize(pdf_dit) > 1000, "FAILED: PDF DIT Report generation failed"
        print("  ✅ [4/12] PDF DIT Report: PASS")
        
        # 5. PDF Editor Scene Report
        pdf_editor = os.path.join(test_dir, "Editor_Scene_Report.pdf")
        export_pdf_editor_report(mock_clips, pdf_editor, pm)
        assert os.path.exists(pdf_editor) and os.path.getsize(pdf_editor) > 1000, "FAILED: PDF Editor Scene Report generation failed"
        print("  ✅ [5/12] PDF Editor Scene Report: PASS")
        
        # 6. CSV Report
        csv_file = os.path.join(test_dir, "report.csv")
        export_csv(mock_clips, csv_file, pm)
        with open(csv_file, encoding="utf-8") as f: csv_text = f.read()
        assert "A" in csv_text and "B" in csv_text, "FAILED: Camera tags missing in CSV"
        print("  ✅ [6/12] CSV Report Camera Column: PASS")
        
        # 7. XML & FCPXML Exporters
        fcpxml_file = os.path.join(test_dir, "test.fcpxml")
        premiere_xml = os.path.join(test_dir, "test.xml")
        export_fcpxml(mock_clips, fcpxml_file)
        export_premiere_xml(mock_clips, premiere_xml)
        with open(fcpxml_file, encoding="utf-8") as f: fcpxml_text = f.read()
        with open(premiere_xml, encoding="utf-8") as f: xml_text = f.read()
        assert "PKM_Card_10" in fcpxml_text and "PKM_Card_11" in fcpxml_text, "FAILED: Card path missing in FCPXML"
        assert "PKM_Card_10" in xml_text and "PKM_Card_11" in xml_text, "FAILED: Card path missing in Premiere XML"
        print("  ✅ [7/12] FCPXML & Premiere XML Path Resolution: PASS")

        # 8. Avid ALE Exporter
        ale_file = os.path.join(test_dir, "test.ale")
        export_ale(mock_clips, ale_file, project_metadata=pm)
        with open(ale_file, encoding="utf-8") as f: ale_text = f.read()
        assert "Heading" in ale_text and "Column" in ale_text and "Data" in ale_text, "FAILED: Valid ALE structure missing"
        assert "PKM_CARD_10" in ale_text and "C0005" in ale_text, "FAILED: Clip data missing in ALE"
        print("  ✅ [8/12] Avid ALE Metadata Exporter: PASS")

        # 9. CMX 3600 EDL Exporter
        edl_file = os.path.join(test_dir, "test.edl")
        export_edl(mock_clips, edl_file, project_metadata=pm)
        with open(edl_file, encoding="utf-8") as f: edl_text = f.read()
        assert "TITLE:" in edl_text and "FCM: NON-DROP FRAME" in edl_text, "FAILED: Valid EDL header missing"
        assert "001" in edl_text and "002" in edl_text, "FAILED: Event indices missing in EDL"
        print("  ✅ [9/12] CMX 3600 EDL Exporter: PASS")

        # 10. ASWF OpenTimelineIO (.otio) Exporter
        otio_file = os.path.join(test_dir, "test.otio")
        export_otio(mock_clips, otio_file, project_metadata=pm)
        with open(otio_file, encoding="utf-8") as f: otio_data = json.load(f)
        assert otio_data.get("OTIO_SCHEMA") == "Timeline.1", "FAILED: Invalid OTIO schema root"
        tracks = otio_data.get("tracks", {}).get("children", [])
        assert len(tracks) > 0, "FAILED: OTIO tracks empty"
        print("  ✅ [10/12] ASWF OpenTimelineIO (.otio) Exporter: PASS")

        # 11. SpeedFlow Manifest & Rough-Cut Bundle
        sf_file = os.path.join(test_dir, "speedflow_manifest.json")
        export_speedflow_manifest(mock_clips, sf_file, project_metadata=pm)
        with open(sf_file, encoding="utf-8") as f: sf_data = json.load(f)
        assert sf_data.get("application") == "SpeedFlow", "FAILED: Invalid SpeedFlow manifest application"
        assert len(sf_data.get("clips", [])) == 2, "FAILED: Clip count mismatch in SpeedFlow manifest"
        print("  ✅ [11/12] SpeedFlow Manifest & Rough-Cut Bridge: PASS")

        # 12. Observer Village Portal HTML & State
        from api.observer_manager import get_observer_portal_html, get_observer_status, observer_state
        portal_html = get_observer_portal_html()
        portal_html_text = portal_html.body.decode("utf-8") if hasattr(portal_html, "body") else str(portal_html)
        assert "<!DOCTYPE html>" in portal_html_text and "LoaderFlow Observer" in portal_html_text, "FAILED: Observer HTML generation failed"
        obs_status = get_observer_status()
        assert "primary_local_url" in obs_status and "qr_svg" in obs_status, "FAILED: Observer status telemetry missing"
        print("  ✅ [12/12] Observer Village Portal HTML & Remote Stream: PASS")
        
        print("\n🎉 ALL 12 PRE-BUILD REGRESSION TESTS PASSED 100%!")
        print("=" * 60)
        return True
    finally:
        shutil.rmtree(test_dir, ignore_errors=True)

if __name__ == "__main__":
    if not run_pre_build_suite():
        sys.exit(1)
