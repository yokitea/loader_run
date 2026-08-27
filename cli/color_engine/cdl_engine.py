"""
cli/color_engine/cdl_engine.py
ASC CDL (Color Decision List) Mini Grading Engine
LoaderFlow Studio Edition — Phase 12, Sprint 1

Implements:
- ASC CDL v1.2 math (Slope, Offset, Power, Saturation)
- .cdl XML export (compatible with DaVinci Resolve, Baselight, Flame)
- .cube 3D LUT export (standard Resolve/Premiere/.cube format)
"""

import os
import struct
import math
from typing import List, Tuple, Optional
from dataclasses import dataclass, field


# ─── CDL PARAMETER DATACLASS ───

@dataclass
class CDLParams:
    """ASC CDL Color Decision parameters. All channels are R, G, B tuples."""
    slope:      Tuple[float, float, float] = (1.0, 1.0, 1.0)   # Gain / Highlights
    offset:     Tuple[float, float, float] = (0.0, 0.0, 0.0)   # Lift / Blacks
    power:      Tuple[float, float, float] = (1.0, 1.0, 1.0)   # Gamma / Midtones
    saturation: float = 1.0                                      # Global saturation
    clip_name:  str = ""
    notes:      str = ""
    log_format: str = ""

    def to_dict(self) -> dict:
        return {
            "slope":      list(self.slope),
            "offset":     list(self.offset),
            "power":      list(self.power),
            "saturation": self.saturation,
            "clip_name":  self.clip_name,
            "notes":      self.notes,
            "log_format": self.log_format,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CDLParams":
        return cls(
            slope      = tuple(d.get("slope",      [1.0, 1.0, 1.0])),
            offset     = tuple(d.get("offset",     [0.0, 0.0, 0.0])),
            power      = tuple(d.get("power",      [1.0, 1.0, 1.0])),
            saturation = float(d.get("saturation", 1.0)),
            clip_name  = d.get("clip_name", ""),
            notes      = d.get("notes", ""),
            log_format = d.get("log_format", ""),
        )

    def is_neutral(self) -> bool:
        """Returns True if all params are at default (no grade applied)."""
        return (
            self.slope      == (1.0, 1.0, 1.0) and
            self.offset     == (0.0, 0.0, 0.0) and
            self.power      == (1.0, 1.0, 1.0) and
            self.saturation == 1.0
        )


# ─── ASC CDL MATH ───

def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def apply_cdl_channel(v: float, slope: float, offset: float, power: float) -> float:
    """
    Apply ASC CDL formula to a single channel:
    out = clamp(in * Slope + Offset) ^ Power
    """
    out = _clamp(v * slope + offset)
    if power != 1.0 and out > 0:
        out = out ** power
    return _clamp(out)


def apply_cdl_rgb(r: float, g: float, b: float, cdl: CDLParams) -> Tuple[float, float, float]:
    """
    Apply full ASC CDL (Slope, Offset, Power, Saturation) to an RGB pixel (normalized 0–1).
    """
    # 1. SOP per channel
    r2 = apply_cdl_channel(r, cdl.slope[0], cdl.offset[0], cdl.power[0])
    g2 = apply_cdl_channel(g, cdl.slope[1], cdl.offset[1], cdl.power[1])
    b2 = apply_cdl_channel(b, cdl.slope[2], cdl.offset[2], cdl.power[2])

    # 2. Saturation: luma-weighted desaturation
    if cdl.saturation != 1.0:
        luma = 0.2126 * r2 + 0.7152 * g2 + 0.0722 * b2
        r2 = _clamp(luma + cdl.saturation * (r2 - luma))
        g2 = _clamp(luma + cdl.saturation * (g2 - luma))
        b2 = _clamp(luma + cdl.saturation * (b2 - luma))

    return (r2, g2, b2)


# ─── .CDL XML EXPORT (ASC CDL v1.2) ───

def export_cdl_file(cdl: CDLParams, output_path: str) -> str:
    """
    Write an ASC CDL v1.2 compliant .cdl XML file.
    Compatible with: DaVinci Resolve, Baselight, Flame, Scratch, Avid.

    Returns the path written.
    """
    slope_str  = " ".join(f"{v:.6f}" for v in cdl.slope)
    offset_str = " ".join(f"{v:.6f}" for v in cdl.offset)
    power_str  = " ".join(f"{v:.6f}" for v in cdl.power)

    # Safe clip ID — CDL id must be XML-safe
    clip_id = (cdl.clip_name or "LF_CDL_001").replace(" ", "_").replace("/", "_")

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<ColorDecisionList xmlns="urn:ASC:CDL:v1.2">
  <ColorDecision>
    <ColorCorrection id="{clip_id}">
      <SOPNode>
        <Slope>{slope_str}</Slope>
        <Offset>{offset_str}</Offset>
        <Power>{power_str}</Power>
      </SOPNode>
      <SatNode>
        <Saturation>{cdl.saturation:.6f}</Saturation>
      </SatNode>
    </ColorCorrection>
  </ColorDecision>
</ColorDecisionList>
"""
    os.makedirs(os.path.dirname(output_path) if os.path.dirname(output_path) else ".", exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(xml)
    return output_path


# ─── .CUBE 3D LUT EXPORT ───

def generate_cube_3d(cdl: CDLParams, size: int = 33) -> List[Tuple[float, float, float]]:
    """
    Generate a 3D LUT table by applying CDL to each lattice point.
    Returns list of (R, G, B) output values in .cube file order
    (B-fastest, G-medium, R-slowest iteration).

    size: lattice size (17, 33, or 65 — 33 is standard for Resolve)
    """
    lut = []
    step = 1.0 / (size - 1)
    for r_i in range(size):
        for g_i in range(size):
            for b_i in range(size):
                r_in = r_i * step
                g_in = g_i * step
                b_in = b_i * step
                r_out, g_out, b_out = apply_cdl_rgb(r_in, g_in, b_in, cdl)
                lut.append((r_out, g_out, b_out))
    return lut


def export_cube_file(cdl: CDLParams, output_path: str, size: int = 33) -> str:
    """
    Write a standard .cube 3D LUT file (Resolve, Premiere, Nuke compatible).
    Returns the path written.
    """
    lut = generate_cube_3d(cdl, size)
    clip_title = (cdl.clip_name or "LoaderFlow_CDL").replace(" ", "_")

    lines = [
        f"TITLE {clip_title}",
        f"# Generated by LoaderFlow Studio — ASC CDL Mini Grading Engine",
        f"# Slope:  {cdl.slope[0]:.4f} {cdl.slope[1]:.4f} {cdl.slope[2]:.4f}",
        f"# Offset: {cdl.offset[0]:.4f} {cdl.offset[1]:.4f} {cdl.offset[2]:.4f}",
        f"# Power:  {cdl.power[0]:.4f} {cdl.power[1]:.4f} {cdl.power[2]:.4f}",
        f"# Saturation: {cdl.saturation:.4f}",
        f"LUT_3D_SIZE {size}",
        "DOMAIN_MIN 0.0 0.0 0.0",
        "DOMAIN_MAX 1.0 1.0 1.0",
        "",
    ]
    for r_out, g_out, b_out in lut:
        lines.append(f"{r_out:.6f} {g_out:.6f} {b_out:.6f}")

    os.makedirs(os.path.dirname(output_path) if os.path.dirname(output_path) else ".", exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return output_path


# ─── SESSION LOOKS MANAGER ───

def load_session_looks(dest_dir: str) -> dict:
    """Load session_looks.json from project directory."""
    import json
    looks_path = os.path.join(dest_dir, "session_looks.json")
    if not os.path.exists(looks_path):
        return {}
    try:
        with open(looks_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_session_look(dest_dir: str, clip_id: str, cdl: CDLParams) -> bool:
    """
    Save or update CDL for a specific clip_id to session_looks.json.
    Returns True on success.
    """
    import json
    looks_path = os.path.join(dest_dir, "session_looks.json")
    looks = load_session_looks(dest_dir)
    looks[clip_id] = cdl.to_dict()
    try:
        with open(looks_path, "w", encoding="utf-8") as f:
            json.dump(looks, f, indent=2, ensure_ascii=False)
        return True
    except Exception:
        return False


def get_clip_look(dest_dir: str, clip_id: str) -> Optional[CDLParams]:
    """
    Load CDL for a clip_id from session_looks.json.
    Returns CDLParams or None if not found.
    """
    looks = load_session_looks(dest_dir)
    d = looks.get(clip_id)
    if d is None:
        return None
    return CDLParams.from_dict(d)
