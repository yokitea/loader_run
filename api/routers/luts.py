"""LUT library discovery, portals and folder pickers."""

from fastapi import APIRouter
import os
import sys
from fastapi import HTTPException
from api.paths import get_lut_library_dir, init_lut_directories
from api.config_manager import get_config, save_config
import logging

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/luts")
def list_luts():
    luts = []
    lut_dir = get_lut_library_dir()
    if os.path.exists(lut_dir):
        for root, _, files in os.walk(lut_dir):
            for file in files:
                if file.lower().endswith((".cube", ".dat", ".3dl")) and not file.startswith("._"):
                    full_path = os.path.join(root, file)
                    rel_path = os.path.relpath(full_path, lut_dir).replace('\\', '/')
                    brand = "Custom"
                    parts = rel_path.split('/')
                    if len(parts) > 1:
                        brand = parts[0]
                    luts.append({
                        "name": rel_path,
                        "path": full_path,
                        "brand": brand
                    })

    def _lut_sort_key(x):
        nl = x["name"].lower()
        if "user_graded" in nl:
            return (0, nl)
        return (1, nl)

    return {"luts": sorted(luts, key=_lut_sort_key), "path": lut_dir}

@router.get("/api/luts/status")
def get_lut_status():
    base_dir = get_lut_library_dir()
    if not os.path.exists(base_dir):
        init_lut_directories()
    
    status = {}
    for brand in ["ARRI", "SONY", "BLACKMAGIC", "RED", "Canon", "Panasonic", "FUJIFILM", "Nikon", "Custom"]:
        brand_dir = os.path.join(base_dir, brand)
        if os.path.exists(brand_dir):
            allowed_exts = (".cube", ".dat", ".3dl")
            luts = [f for f in os.listdir(brand_dir) if f.lower().endswith(allowed_exts)]
            status[brand] = len(luts)
        else:
            status[brand] = 0
            
    return {"status": "ok", "counts": status, "path": base_dir}

@router.post("/api/luts/restore_factory_presets")
def restore_factory_presets():
    init_lut_directories()
    return get_lut_status()

@router.get("/api/luts/official_portals")
def get_official_lut_portals():
    return {
        "portals": [
            {
                "brand": "Sony",
                "title": "Sony Pro Official S-Log3 LUTs",
                "url": "https://pro.sony/en_GB/products/luts",
                "desc": "Official LC-709, LC-709TypeA, and Cine+709 3D LUTs for FX3, FX6, FX9, VENICE."
            },
            {
                "brand": "ARRI",
                "title": "ARRI Official Look Library & LUT Generator",
                "url": "https://www.arri.com/en/learn-help/learn-help-camera-system/tools/lut-generator",
                "desc": "Official ARRI LogC3 and LogC4 transforms for ALEXA 35, ALEXA Mini, and AMIRA."
            },
            {
                "brand": "RED",
                "title": "RED Digital Cinema LUT Downloads",
                "url": "https://www.red.com/download/red-lut-kit",
                "desc": "Official RED IPP2 SDR/HDR Core 3D LUT packages."
            },
            {
                "brand": "Blackmagic Design",
                "title": "Blackmagic Design Support & LUTs",
                "url": "https://www.blackmagicdesign.com/support",
                "desc": "Official Generation 5 Film to Video and Extended Video LUT packages."
            },
            {
                "brand": "Panasonic",
                "title": "Panasonic LUMIX V-Log LUT Library",
                "url": "https://pro-av.panasonic.net/en/products/varicam_lut/",
                "desc": "Official VariCam & LUMIX V-Log to V-709 3D LUTs."
            },
            {
                "brand": "Canon",
                "title": "Canon Cinema EOS LUT Library",
                "url": "https://www.usa.canon.com/support/p/cinema-eos-c300-mark-iii",
                "desc": "Official Canon C-Log2 and C-Log3 3D LUT transforms."
            }
        ]
    }

@router.post("/api/luts/open_folder")
def open_lut_folder():
    base_dir = get_lut_library_dir()
    if not os.path.exists(base_dir):
        init_lut_directories()
        
    import subprocess
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", base_dir])
        elif sys.platform == "win32":
            os.startfile(base_dir)
        else:
            subprocess.run(["xdg-open", base_dir])
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/settings/pick_lut_dir")
def pick_lut_dir():
    from cli.utils import native_choose_folder
    chosen = native_choose_folder(prompt="Select LUT Directory")
    if chosen:
        try:
            config = get_config()
            config["lut_dir"] = chosen
            save_config(config)
        except Exception:
            pass
        return {"path": chosen}
    return {"path": None}

@router.post("/api/settings/pick_lut_file")
def pick_lut_file():
    from cli.utils import native_choose_file
    chosen = native_choose_file(
        prompt="Select 3D LUT File",
        allowed_extensions=["cube", "dat", "3dl"]
    )
    if chosen:
        return {"path": chosen}
    return {"path": None}
