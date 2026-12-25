"""Request bodies for the LoaderFlow API.

They were 39 classes scattered through api/main.py, between endpoints and
helpers. Nothing about a request body depends on the route that consumes it, and
keeping them together is what makes a shape change one file instead of a search.

Imported back into api/main.py with `from api.models import (...)`, so an
endpoint's signature is unchanged.
"""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel

class AnalyzeStillRequest(BaseModel):
    still_path: str
    log_format: str                  # e.g. "arri_logc4"
    sample_step: Optional[int] = 4  # 4 = analyze every 4th pixel

class CDLSaveRequest(BaseModel):
    dest_dir: str
    clip_id: str
    clip_name: Optional[str] = ""
    slope: Optional[List[float]] = [1.0, 1.0, 1.0]
    offset: Optional[List[float]] = [0.0, 0.0, 0.0]
    power: Optional[List[float]] = [1.0, 1.0, 1.0]
    saturation: Optional[float] = 1.0
    exposure: Optional[float] = 0.0
    contrast: Optional[float] = 1.0
    pivot: Optional[float] = 0.18
    temperature: Optional[float] = 0.0
    tint: Optional[float] = 0.0
    highlights: Optional[float] = 0.0
    shadows: Optional[float] = 0.0
    log_format: Optional[str] = ""
    notes: Optional[str] = ""
    custom_lut_name: Optional[str] = None
    custom_lut_path: Optional[str] = None
    custom_lut_mix: Optional[float] = 1.0
    curves: Optional[dict] = None

class CDLExportRequest(BaseModel):
    dest_dir: str
    clip_id: str
    clip_name: Optional[str] = ""
    slope: Optional[List[float]] = [1.0, 1.0, 1.0]
    offset: Optional[List[float]] = [0.0, 0.0, 0.0]
    power: Optional[List[float]] = [1.0, 1.0, 1.0]
    saturation: Optional[float] = 1.0
    exposure: Optional[float] = 0.0
    contrast: Optional[float] = 1.0
    pivot: Optional[float] = 0.18
    temperature: Optional[float] = 0.0
    tint: Optional[float] = 0.0
    highlights: Optional[float] = 0.0
    shadows: Optional[float] = 0.0
    log_format: Optional[str] = ""
    lut_size: Optional[int] = 33   # 17, 33, or 65
    custom_lut_name: Optional[str] = None
    custom_lut_path: Optional[str] = None
    custom_lut_mix: Optional[float] = 1.0
    curves: Optional[dict] = None
    custom_export_name: Optional[str] = None
    notes: Optional[str] = ""

class CDLBatchApplyRequest(BaseModel):
    dest_dir: str
    target_type: str  # "clip_ids" | "scene" | "card" | "all"
    clip_ids: Optional[List[str]] = []
    scene: Optional[str] = None
    card: Optional[str] = None
    slope: Optional[List[float]] = [1.0, 1.0, 1.0]
    offset: Optional[List[float]] = [0.0, 0.0, 0.0]
    power: Optional[List[float]] = [1.0, 1.0, 1.0]
    saturation: Optional[float] = 1.0
    exposure: Optional[float] = 0.0
    contrast: Optional[float] = 1.0
    pivot: Optional[float] = 0.18
    temperature: Optional[float] = 0.0
    tint: Optional[float] = 0.0
    highlights: Optional[float] = 0.0
    shadows: Optional[float] = 0.0
    log_format: Optional[str] = ""
    notes: Optional[str] = ""
    custom_lut_name: Optional[str] = None
    custom_lut_path: Optional[str] = None
    custom_lut_mix: Optional[float] = 1.0

class DetectFormatRequest(BaseModel):
    file_path: Optional[str] = None
    clip_name: Optional[str] = None
    dest_dir: Optional[str] = None
    clip_id: Optional[str] = None

class RefreshStillRequest(BaseModel):
    dest_dir: str
    clip_id: str
    video_path: str
    still_path: str

class SetThumbnailFrameRequest(BaseModel):
    dest_dir: str
    clip_id: str
    time_pos: Optional[float] = None
    time: Optional[float] = None
    timecode: Optional[str] = None
    image_base64: Optional[str] = None

class UpdateMarksRequest(BaseModel):
    dest_dir: str
    clip_id: str
    mark_in: Optional[float] = None
    mark_out: Optional[float] = None
    mark_in_tc: Optional[str] = None
    mark_out_tc: Optional[str] = None

class MatchShotRequest(BaseModel):
    source_still: Optional[str] = None       # Path to current clip's still (source to be adjusted)
    reference_still: Optional[str] = None    # Path to reference clip's still (target look)
    source_base64: Optional[str] = None      # Live viewport frame snapshot (base64 data URL)
    reference_base64: Optional[str] = None   # Live reference frame snapshot (base64 data URL)
    log_format: Optional[str] = "arri_logc3"
    dest_dir: Optional[str] = None

class BRAWExportRequest(BaseModel):
    dest_dir: str
    clip_id: str
    clip_name: Optional[str] = ""
    ingested_path: Optional[str] = ""
    slope: Optional[List[float]] = [1.0, 1.0, 1.0]
    offset: Optional[List[float]] = [0.0, 0.0, 0.0]
    power: Optional[List[float]] = [1.0, 1.0, 1.0]
    saturation: Optional[float] = 1.0
    exposure: Optional[float] = 0.0
    contrast: Optional[float] = 1.0
    pivot: Optional[float] = 0.18
    temperature: Optional[float] = 0.0
    tint: Optional[float] = 0.0
    highlights: Optional[float] = 0.0
    shadows: Optional[float] = 0.0
    log_format: Optional[str] = ""
    iso: Optional[int] = 800
    kelvin: Optional[int] = 5600

class ExportReportRequest(BaseModel):
    dest_dir: str
    report_type: str  # "pdf", "html", "csv", "xml_fcp", "xml_premiere"
    project_prefix: Optional[str] = None
    project_title: Optional[str] = None
    project_type: Optional[str] = "movie"
    director: Optional[str] = None
    dop: Optional[str] = None
    ph_studio: Optional[str] = None
    editor: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    clips: Optional[list] = None

class PathRequest(BaseModel):
    path: str

class OptimizeStillsRequest(BaseModel):
    dest_dir: str

class LicenseActivateRequest(BaseModel):
    lic_path: str

class IngestRequest(BaseModel):
    src_dirs: Optional[List[str]] = None
    src_dir: Optional[str] = None
    dest_dirs: List[str]
    project_title: Optional[str] = None
    project_type: Optional[str] = "movie"
    episode: Optional[str] = None
    project_code: Optional[str] = None
    director: Optional[str] = None
    dop: Optional[str] = None
    ph_studio: Optional[str] = None
    editor: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    ingest_type: str = "camera"
    card_names: list[str] = []
    card_name: Optional[str] = None
    quick_mode: bool = False
    force_overwrite: bool = False
    backup_dirs: Optional[List[str]] = None
    copy_card_structure: bool = False

class TranscodeRequest(BaseModel):
    dest_dir: str
    lut: Optional[str] = None
    lut2: Optional[str] = None
    engine: str = "ffmpeg"
    project_type: Optional[str] = "movie"
    project_title: Optional[str] = None
    episode: Optional[str] = None
    burn_in_metadata: bool = False
    director: Optional[str] = None
    dop: Optional[str] = None
    ph_studio: Optional[str] = None
    editor: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    rename_proxy: Optional[bool] = False
    rename_template: Optional[str] = "{prefix}_{basename}_SC{scene}_SH{shot}"
    quality: Optional[str] = "proxy"
    resolution: Optional[str] = "same"
    thermal_safe: Optional[bool] = True
    proxy_structure: Optional[str] = "flat"
    stills_structure: Optional[str] = "flat"
    skip_existing: Optional[bool] = True
    selected_cards: Optional[List[str]] = None
    card_lut_map: Optional[dict] = {}
    embed_sync_audio: bool = True

class TranscodeSingleRequest(BaseModel):
    src_file: str
    dest_dir: str
    lut: Optional[str] = None
    engine: str = "ffmpeg"
    quality: Optional[str] = "proxy"
    resolution: Optional[str] = "1080p"
    rename_proxy: Optional[bool] = False
    rename_template: Optional[str] = "{prefix}_{basename}_SC{scene}_SH{shot}"
    thermal_safe: Optional[bool] = False
    burn_in_metadata: Optional[bool] = False
    embed_sync_audio: bool = True

class CancelRequest(BaseModel):
    job_id: str

class FcpExportRequest(BaseModel):
    dest_dir: str
    project_prefix: Optional[str] = None
    project_title: Optional[str] = None
    project_type: Optional[str] = "movie"
    director: Optional[str] = None
    dop: Optional[str] = None
    ph_studio: Optional[str] = None
    editor: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    clips: Optional[list] = None
    card_lut_map: Optional[dict] = {}
    skip_existing: Optional[bool] = True

class ExportFCPRequest(BaseModel):
    dest_dir: str
    target_dir: str

class ExportDeliveryRequest(BaseModel):
    dest_dir: str
    target_dir: str
    report_type: str
    report_date: Optional[str] = None
    episode_filter: Optional[str] = None
    scene_filter: Optional[str] = None
    card_filter: Optional[str] = None
    copy_raw: bool = True
    copy_proxy: bool = True
    copy_stills: bool = True
    copy_nle: bool = True
    rename_proxy: bool = False
    rename_template: Optional[str] = "{prefix}_{basename}_SC{scene}_SH{shot}"

class DeleteClipRequest(BaseModel):
    dest_dir: str
    clip_id: str
    card: Optional[str] = None

class TagRequest(BaseModel):
    dest_dir: str
    clip_id: str
    target_card: Optional[str] = None
    card: Optional[str] = None
    scene: Optional[str] = None
    shot: Optional[str] = None
    isolate_shot: Optional[bool] = None
    take: Optional[str] = None
    rating: Optional[str] = None
    notes: Optional[str] = None
    is_ot: Optional[bool] = None
    int_ext: Optional[str] = None
    location: Optional[str] = None
    shoot_date: Optional[str] = None
    episode: Optional[str] = None

class MoveClipRequest(BaseModel):
    source_dir: str
    target_dir: str
    clip_ids: list[str]

class InitProjectRequest(BaseModel):
    target_dir: str
    project_metadata: dict

class CreateEpisodeRequest(BaseModel):
    current_dest_dir: str
    episode_number: str

class PreviewStillsRequest(BaseModel):
    dest_dir: str
    lut: Optional[str] = None
    lut2: Optional[str] = None
    project_type: str = "movie"
    stills_structure: str = "by_card"
    selected_cards: list[str] = []
    card_lut_map: Optional[dict] = None
    skip_existing: bool = False
    clip_name: Optional[str] = None

class ScanRootRequest(BaseModel):
    target_dir: str

class FcpSendRequest(BaseModel):
    dest_dir: str
    ok_only: bool = True

class SpeedflowExportRequest(BaseModel):
    dest_dir: str
    extract_stills: bool = True

class ReportActionRequest(BaseModel):
    dest_dir: str
    report_type: Optional[str] = None
    target_dir: Optional[str] = None
    report_date: Optional[str] = None

class SyncAutoRequest(BaseModel):
    dest_dir: str
    pairs: Optional[list] = None

class GenerateReportRequest(BaseModel):
    dest_dir: str
    report_type: str  # 'global', 'editor', 'daily'
    report_date: Optional[str] = None
    episode_filter: Optional[str] = None
    scene_filter: Optional[str] = None
    card_filter: Optional[str] = None
    include_cover: Optional[bool] = False
    cover_still_path: Optional[str] = None

class SetReportCoverRequest(BaseModel):
    dest_dir: str
    cover_still_path: Optional[str] = None
    include_cover: Optional[bool] = True
    report_type: Optional[str] = "global"

class OpenUrlRequest(BaseModel):
    url: str

class ProjectMergeInspectRequest(BaseModel):
    target_dest_dir: str
    source_project_dir: str

class ProjectMergeExecuteRequest(BaseModel):
    target_dest_dir: str
    source_project_dir: str
    include_raw: Optional[bool] = True
    include_proxies: Optional[bool] = True
    include_stills: Optional[bool] = True
    include_audio: Optional[bool] = True
    copy_mode: Optional[str] = "copy" # "copy" | "move"

class RevealPathRequest(BaseModel):
    path: str

class FolderManageRequest(BaseModel):
    dest_dir: str
    folder_path: str
    target_card_name: Optional[str] = None
    camera: Optional[str] = None
    episode: Optional[str] = None
    permanent: Optional[bool] = False

class PreviewRequest(BaseModel):
    clip_path: str
    mode: str = "fullscreen"
