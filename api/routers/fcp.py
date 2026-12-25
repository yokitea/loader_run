"""Final Cut Pro hand-off endpoints."""

from fastapi import APIRouter
import os
from fastapi import HTTPException
from api.metadata_io import load_metadata_safe
from api.models import ExportFCPRequest, FcpSendRequest
import logging
from cli.exporters import export_fcpxml, export_premiere_xml, export_otio, export_speedflow_manifest

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/api/export_fcp")
def run_export_fcp(req: ExportFCPRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    data = load_metadata_safe(req.dest_dir, "metadata.json")
        
    clips = data.get("clips", [])
    if not clips:
        raise HTTPException(status_code=400, detail="No clips found")
        
    audio_clips = []
    audio_metadata_path = os.path.join(req.dest_dir, "audio_metadata.json")
    if os.path.exists(audio_metadata_path):
        audio_data = load_metadata_safe(req.dest_dir, "audio_metadata.json")
        audio_clips = audio_data.get("clips", [])
            
    fcpxml_ok_path = os.path.join(req.target_dir, "timeline_ok.fcpxml")
    export_fcpxml(clips, fcpxml_ok_path, ok_only=True, audio_clips_data=audio_clips)
    
    fcpxml_all_path = os.path.join(req.target_dir, "timeline_all.fcpxml")
    export_fcpxml(clips, fcpxml_all_path, ok_only=False, audio_clips_data=audio_clips)
    
    xml_ok_path = os.path.join(req.target_dir, "timeline_ok.xml")
    export_premiere_xml(clips, xml_ok_path, ok_only=True, audio_clips_data=audio_clips)
    
    xml_all_path = os.path.join(req.target_dir, "timeline_all.xml")
    export_premiere_xml(clips, xml_all_path, ok_only=False, audio_clips_data=audio_clips)
    
    otio_ok_path = os.path.join(req.target_dir, "timeline_ok.otio")
    export_otio(clips, otio_ok_path, ok_only=True, audio_clips_data=audio_clips, project_metadata=data.get("project_metadata", {}))
    
    otio_all_path = os.path.join(req.target_dir, "timeline_all.otio")
    export_otio(clips, otio_all_path, ok_only=False, audio_clips_data=audio_clips, project_metadata=data.get("project_metadata", {}))
    
    sf_manifest_path = os.path.join(req.target_dir, "speedflow_manifest.json")
    export_speedflow_manifest(clips, sf_manifest_path, data.get("project_metadata", {}))
    
    return {
        "status": "success",
        "fcpxml_ok_path": fcpxml_ok_path,
        "fcpxml_all_path": fcpxml_all_path,
        "otio_ok_path": otio_ok_path,
        "otio_all_path": otio_all_path,
        "speedflow_manifest_path": sf_manifest_path
    }

@router.post("/api/fcp/send")
def send_to_fcp(req: FcpSendRequest):
    import subprocess
    import sys
    
    xml_dir = os.path.join(req.dest_dir, "export_xml")
    os.makedirs(xml_dir, exist_ok=True)
    
    try:
        data = load_metadata_safe(req.dest_dir, "metadata.json")
        c_list = data.get("clips", [])
        audio_c_list = []
        audio_meta_path = os.path.join(req.dest_dir, "audio_metadata.json")
        if os.path.exists(audio_meta_path):
            a_data = load_metadata_safe(req.dest_dir, "audio_metadata.json")
            audio_c_list = a_data.get("clips", [])
        
        fcpxml_ok_path = os.path.join(xml_dir, "timeline_ok.fcpxml")
        fcpxml_all_path = os.path.join(xml_dir, "timeline_all.fcpxml")
        
        export_fcpxml(c_list, fcpxml_ok_path, ok_only=True, audio_clips_data=audio_c_list)
        export_fcpxml(c_list, fcpxml_all_path, ok_only=False, audio_clips_data=audio_c_list)
        
        target_file = fcpxml_ok_path if req.ok_only else fcpxml_all_path
        
        if sys.platform.startswith("darwin"):
            fcp_app = "/Applications/Final Cut Pro.app"
            env = os.environ.copy()
            env.pop("DYLD_LIBRARY_PATH", None)
            env.pop("LD_LIBRARY_PATH", None)
            if os.path.exists(fcp_app):
                subprocess.run(["open", "-a", "Final Cut Pro", target_file], env=env)
                return {"status": "success", "file": target_file}
            else:
                subprocess.run(["open", "-R", target_file], env=env)
                return {"status": "success", "file": target_file, "message": "FCP not installed, revealed in Finder"}
        else:
            return {"status": "success", "file": target_file}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
