#!/usr/bin/env python3
"""
Hardware Guard & Storage Bus Topology Detection Engine
Fast (10ms) inspection of storage controller interfaces (USB, Thunderbolt, PCIe, SATA)
to dynamically optimize multi-destination ingest safety and prevent bus contention.
"""

import os
import sys
import subprocess
import plistlib
from typing import Dict, List, Any, Optional

def _resolve_mount_point(path: str) -> str:
    cur = os.path.abspath(path)
    while not os.path.ismount(cur) and os.path.dirname(cur) != cur:
        cur = os.path.dirname(cur)
    return cur

def get_drive_bus_info(path: str) -> Dict[str, Any]:
    """
    Inspects hardware bus protocol (USB, Thunderbolt, PCIe, SATA) for a given folder/drive path.
    Executes in under 10ms on macOS using native diskutil info -plist.
    """
    default_info = {
        "status": "success",
        "path": path,
        "protocol": "Unknown",
        "is_internal": False,
        "is_shared_usb": False,
        "media_name": "",
        "device_node": "",
        "parent_disk": "",
        "mount_point": ""
    }
    
    if not path:
        return default_info
        
    real_path = os.path.realpath(path)
    default_info["path"] = real_path

    if sys.platform == "darwin":
        try:
            mount_point = _resolve_mount_point(real_path)
            # diskutil info -plist <mount_point> executes in ~10ms
            out = subprocess.check_output(["diskutil", "info", "-plist", mount_point], stderr=subprocess.DEVNULL)
            d = plistlib.loads(out)
            
            raw_protocol = str(d.get("BusProtocol", "")).strip()
            # Normalize protocol name
            protocol = "Unknown"
            if "Thunderbolt" in raw_protocol:
                protocol = "Thunderbolt"
            elif "USB" in raw_protocol:
                protocol = "USB"
            elif "PCI" in raw_protocol or "NVMe" in raw_protocol:
                protocol = "PCI-Express"
            elif "SATA" in raw_protocol or "SAS" in raw_protocol:
                protocol = "SATA"
            elif "NFS" in raw_protocol or "SMB" in raw_protocol or "AFP" in raw_protocol or "Network" in raw_protocol:
                protocol = "Network"
            elif raw_protocol:
                protocol = raw_protocol
            elif bool(d.get("Internal", False)):
                protocol = "Internal"
                
            is_internal = bool(d.get("Internal", False))
            is_ssd = bool(d.get("SolidState", False))
            media_name = str(d.get("MediaName", "")).strip() or str(d.get("VolumeName", "")).strip()
            device_node = str(d.get("DeviceNode", "")).strip()
            parent_disk = str(d.get("ParentWholeDisk", "")).strip() or str(d.get("DeviceIdentifier", "")).split("s")[0]
            
            return {
                "status": "success",
                "path": real_path,
                "protocol": protocol,
                "is_internal": is_internal,
                "is_ssd": is_ssd,
                "is_shared_usb": (protocol == "USB" and not is_internal),
                "media_name": media_name,
                "device_node": device_node,
                "parent_disk": parent_disk,
                "mount_point": mount_point
            }
        except Exception as e:
            mount_point = _resolve_mount_point(real_path)
            is_external = real_path.startswith("/Volumes/") and not real_path.startswith("/Volumes/Macintosh HD")
            return {
                "status": "fallback",
                "path": real_path,
                "protocol": "External" if is_external else "Internal",
                "is_internal": not is_external,
                "is_shared_usb": False,
                "media_name": os.path.basename(mount_point or real_path),
                "device_node": "",
                "parent_disk": "",
                "mount_point": mount_point or real_path
            }
            
    elif sys.platform.startswith("linux"):
        # Linux lsblk JSON inspection
        try:
            cmd = ["lsblk", "-J", "-o", "NAME,TRAN,TYPE,MOUNTPOINT,RM,MODEL", real_path]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode == 0:
                import json
                data = json.loads(res.stdout)
                devices = data.get("blockdevices", [])
                if devices:
                    dev = devices[0]
                    tran = str(dev.get("tran", "")).upper()
                    protocol = "USB" if "USB" in tran else ("PCI-Express" if "NVME" in tran else (tran or "SATA"))
                    return {
                        "status": "success",
                        "path": real_path,
                        "protocol": protocol,
                        "is_internal": not bool(dev.get("rm", False)),
                        "is_shared_usb": protocol == "USB",
                        "media_name": str(dev.get("model", "")).strip(),
                        "device_node": dev.get("name", ""),
                        "parent_disk": dev.get("name", "").split("p")[0],
                        "mount_point": dev.get("mountpoint", real_path)
                    }
        except Exception:
            pass
            
    # Windows / Generic Fallback
    return {
        "status": "success",
        "path": real_path,
        "protocol": "Internal" if not real_path.startswith(("/Volumes/", "E:", "F:", "G:", "D:")) else "USB",
        "is_internal": not real_path.startswith(("/Volumes/", "E:", "F:", "G:", "D:")),
        "is_shared_usb": real_path.startswith(("/Volumes/", "E:", "F:", "G:", "D:")),
        "media_name": os.path.basename(real_path),
        "device_node": "",
        "parent_disk": "",
        "mount_point": real_path
    }

def analyze_ingest_topology(src_path: str, dest_paths: List[str]) -> Dict[str, Any]:
    """
    Analyzes all participating storage devices in an Ingest operation.
    Detects shared USB controller contention and returns the optimal ingest strategy.
    """
    src_info = get_drive_bus_info(src_path)
    dest_infos = [get_drive_bus_info(dp) for dp in dest_paths]
    
    usb_drives_count = (1 if src_info.get("is_shared_usb") else 0) + sum(1 for d in dest_infos if d.get("is_shared_usb"))
    
    # Check if multiple destinations point to the exact same physical drive
    parent_disks = [d.get("parent_disk") for d in dest_infos if d.get("parent_disk")]
    same_physical_dest = len(parent_disks) > 1 and len(set(parent_disks)) < len(parent_disks)
    
    # Contention is present if:
    # 1. 2 or more devices are on USB (e.g. Card + Dest on USB, or Dest 1 + Dest 2 on USB)
    # 2. Or multiple destinations write to the same physical disk
    is_contention = (usb_drives_count >= 2 and len(dest_paths) > 1) or same_physical_dest
    
    # Select Strategy
    if len(dest_paths) <= 1:
        strategy = "DIRECT_STREAM"
        recommendation = "Single destination stream. Full bandwidth allocated."
    elif same_physical_dest:
        strategy = "CASCADING_SEQUENTIAL"
        recommendation = (
            "⚠️ Shared disk contention detected (multiple backups targeting same physical drive). "
            "Auto-activating Cascading Ingest: Stage 1 (Card -> Primary SSD), Stage 2 (Primary SSD -> Backup Drive) "
            "to prevent disk head thrashing."
        )
    elif usb_drives_count >= 2:
        strategy = "CASCADING_SEQUENTIAL"
        recommendation = (
            "⚠️ Shared USB controller contention detected. Auto-activating Cascading Ingest: "
            "Stage 1 (Card -> Primary SSD), Stage 2 (Primary SSD -> Backup Drive) to prevent bus I/O dropouts."
        )
    else:
        strategy = "PARALLEL_STREAM"
        recommendation = "🚀 Isolated high-speed buses detected (Thunderbolt/NVMe/USB). Parallel multi-write enabled."
        
    return {
        "src_info": src_info,
        "dest_infos": dest_infos,
        "usb_drives_count": usb_drives_count,
        "is_shared_usb_contention": is_contention,
        "strategy": strategy,
        "buffer_size": 8 * 1024 * 1024,  # 8MB optimal buffer
        "recommendation": recommendation
    }
