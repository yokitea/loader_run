"""
cli/color_engine/cdl_engine.py
ASC CDL (Color Decision List) Mini Grading Engine
LoaderFlow Edition — Phase 12, Sprint 1

Implements:
- ASC CDL v1.2 math (Slope, Offset, Power, Saturation)
- .cdl XML export (compatible with DaVinci Resolve, Baselight, Flame)
- .cube 3D LUT export (standard Resolve/Premiere/.cube format)
"""

import os
import json
import struct
import math
import numpy as np
from typing import List, Tuple, Optional
from dataclasses import dataclass, field


# ─── CDL PARAMETER DATACLASS ───

@dataclass
class CDLParams:
    """ASC CDL & Primary Color Decision parameters."""
    slope:       Tuple[float, float, float] = (1.0, 1.0, 1.0)   # Gain / Highlights
    offset:      Tuple[float, float, float] = (0.0, 0.0, 0.0)   # Lift / Blacks
    power:       Tuple[float, float, float] = (1.0, 1.0, 1.0)   # Gamma / Midtones
    saturation:  float = 1.0                                      # Global saturation
    exposure:    float = 0.0                                      # Stops / EV offset
    contrast:    float = 1.0                                      # Contrast multiplier
    pivot:       float = 0.18                                     # Contrast center
    temperature: float = 0.0                                      # Kelvin warmth (-1 to 1)
    tint:        float = 0.0                                      # Green/Magenta (-1 to 1)
    highlights:  float = 0.0                                      # Soft rolloff (-1 to 1)
    shadows:     float = 0.0                                      # Shadow lift (-1 to 1)
    clip_name:   str = ""
    notes:       str = ""
    log_format:  str = ""
    custom_lut_name: Optional[str] = None
    custom_lut_path: Optional[str] = None
    custom_lut_mix:  float = 1.0
    curves:          Optional[dict] = None

    def to_dict(self) -> dict:
        return {
            "slope":           list(self.slope),
            "offset":          list(self.offset),
            "power":           list(self.power),
            "saturation":      self.saturation,
            "exposure":        self.exposure,
            "contrast":        self.contrast,
            "pivot":           self.pivot,
            "temperature":     self.temperature,
            "tint":            self.tint,
            "highlights":      self.highlights,
            "shadows":         self.shadows,
            "clip_name":       self.clip_name,
            "notes":           self.notes,
            "log_format":      self.log_format,
            "custom_lut_name": self.custom_lut_name,
            "custom_lut_path": self.custom_lut_path,
            "custom_lut_mix":  self.custom_lut_mix,
            "curves":          self.curves,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CDLParams":
        return cls(
            slope           = tuple(d.get("slope",           [1.0, 1.0, 1.0])),
            offset          = tuple(d.get("offset",          [0.0, 0.0, 0.0])),
            power           = tuple(d.get("power",           [1.0, 1.0, 1.0])),
            saturation      = float(d.get("saturation",      1.0)),
            exposure        = float(d.get("exposure",        0.0)),
            contrast        = float(d.get("contrast",        1.0)),
            pivot           = float(d.get("pivot",           0.18)),
            temperature     = float(d.get("temperature",     0.0)),
            tint            = float(d.get("tint",            0.0)),
            highlights      = float(d.get("highlights",      0.0)),
            shadows         = float(d.get("shadows",         0.0)),
            clip_name       = d.get("clip_name", ""),
            notes           = d.get("notes", ""),
            log_format      = d.get("log_format", ""),
            custom_lut_name = d.get("custom_lut_name", None),
            custom_lut_path = d.get("custom_lut_path", None),
            custom_lut_mix  = float(d.get("custom_lut_mix",  1.0)),
            curves          = d.get("curves", None),
        )

    def is_neutral(self) -> bool:
        """Returns True if all params are at default (no grade applied)."""
        has_curve = False
        if self.curves and isinstance(self.curves, dict):
            for ch in ("master", "red", "green", "blue"):
                pts = self.curves.get(ch)
                if pts and len(pts) >= 2:
                    for p in pts:
                        px = float(p.get("x", 0) if isinstance(p, dict) else p[0])
                        py = float(p.get("y", 0) if isinstance(p, dict) else p[1])
                        if abs(px - py) > 1e-3:
                            has_curve = True
                            break
        return (
            abs(self.slope[0] - 1.0) < 1e-4 and
            abs(self.slope[1] - 1.0) < 1e-4 and
            abs(self.slope[2] - 1.0) < 1e-4 and
            abs(self.offset[0]) < 1e-4 and
            abs(self.offset[1]) < 1e-4 and
            abs(self.offset[2]) < 1e-4 and
            abs(self.power[0] - 1.0) < 1e-4 and
            abs(self.power[1] - 1.0) < 1e-4 and
            abs(self.power[2] - 1.0) < 1e-4 and
            abs(self.saturation - 1.0) < 1e-4 and
            abs(self.exposure) < 1e-4 and
            abs(self.contrast - 1.0) < 1e-4 and
            abs(self.temperature) < 1e-4 and
            abs(self.tint) < 1e-4 and
            abs(self.highlights) < 1e-4 and
            abs(self.shadows) < 1e-4 and
            not self.custom_lut_path and
            not self.custom_lut_name and
            not has_curve
        )


# ─── ASC CDL & PRIMARY MATH ───

def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def evaluate_curve_1d(val: float, points: Optional[list]) -> float:
    """
    Evaluate 1D spline curve for an input value val in [0.0, 1.0] using Monotone Cubic Hermite interpolation.
    """
    if not points or len(points) < 2:
        return _clamp(val)
    
    pts = []
    for p in points:
        if isinstance(p, dict):
            pts.append((float(p.get('x', 0)), float(p.get('y', 0))))
        elif isinstance(p, (list, tuple)) and len(p) >= 2:
            pts.append((float(p[0]), float(p[1])))
    
    if len(pts) < 2:
        return _clamp(val)
        
    pts.sort(key=lambda item: item[0])
    
    if val <= pts[0][0]:
        return _clamp(pts[0][1])
    if val >= pts[-1][0]:
        return _clamp(pts[-1][1])
        
    n = len(pts)
    idx = 0
    for i in range(n - 1):
        if pts[i][0] <= val <= pts[i+1][0]:
            idx = i
            break
            
    x0, y0 = pts[idx]
    x1, y1 = pts[idx + 1]
    dx = x1 - x0
    if dx <= 1e-6:
        return _clamp(y0)
        
    # Secants
    secants = []
    for i in range(n - 1):
        seg_dx = pts[i+1][0] - pts[i][0]
        secants.append((pts[i+1][1] - pts[i][1]) / seg_dx if seg_dx > 1e-6 else 0.0)
        
    # Tangents
    tangents = [secants[0]]
    for i in range(1, n - 1):
        if secants[i-1] * secants[i] <= 0:
            tangents.append(0.0)
        else:
            tangents.append((secants[i-1] + secants[i]) * 0.5)
    tangents.append(secants[-1])
    
    t = (val - x0) / dx
    t2 = t * t
    t3 = t2 * t
    
    h00 = 2.0 * t3 - 3.0 * t2 + 1.0
    h10 = t3 - 2.0 * t2 + t
    h01 = -2.0 * t3 + 3.0 * t2
    h11 = t3 - t2
    
    m0 = tangents[idx]
    m1 = tangents[idx + 1]
    
    out_y = h00 * y0 + h10 * dx * m0 + h01 * y1 + h11 * dx * m1
    return _clamp(out_y)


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
    Apply full Primary corrections + ASC CDL + Color Curves (Slope, Offset, Power, Saturation, Curves) to an RGB pixel (normalized 0–1).
    """
    # 1. White Balance: Temperature & Tint
    if cdl.temperature != 0.0 or cdl.tint != 0.0:
        r *= (1.0 + cdl.temperature * 0.4 + cdl.tint * 0.2)
        g *= (1.0 - cdl.tint * 0.4)
        b *= (1.0 - cdl.temperature * 0.4 + cdl.tint * 0.2)
        r, g, b = _clamp(r), _clamp(g), _clamp(b)

    # 2. Exposure (Stops)
    if cdl.exposure != 0.0:
        exp_mult = 2.0 ** cdl.exposure
        r *= exp_mult
        g *= exp_mult
        b *= exp_mult

    # 3. ASC CDL Slope & Offset
    r2 = _clamp(r * cdl.slope[0] + cdl.offset[0])
    g2 = _clamp(g * cdl.slope[1] + cdl.offset[1])
    b2 = _clamp(b * cdl.slope[2] + cdl.offset[2])

    # 4. Contrast around Pivot
    if cdl.contrast != 1.0:
        r2 = _clamp((r2 - cdl.pivot) * cdl.contrast + cdl.pivot)
        g2 = _clamp((g2 - cdl.pivot) * cdl.contrast + cdl.pivot)
        b2 = _clamp((b2 - cdl.pivot) * cdl.contrast + cdl.pivot)

    # 5. ASC CDL Power (Gamma)
    if cdl.power[0] != 1.0 and r2 > 0: r2 = r2 ** cdl.power[0]
    if cdl.power[1] != 1.0 and g2 > 0: g2 = g2 ** cdl.power[1]
    if cdl.power[2] != 1.0 and b2 > 0: b2 = b2 ** cdl.power[2]
    r2, g2, b2 = _clamp(r2), _clamp(g2), _clamp(b2)

    # 6. Highlights / Shadows recovery
    if cdl.shadows != 0.0:
        l = (r2 + g2 + b2) / 3.0
        mask = max(0.0, 1.0 - (l / 0.4))
        r2 += cdl.shadows * 0.2 * mask
        g2 += cdl.shadows * 0.2 * mask
        b2 += cdl.shadows * 0.2 * mask
    if cdl.highlights != 0.0:
        l = (r2 + g2 + b2) / 3.0
        mask = max(0.0, (l - 0.6) / 0.4)
        r2 += cdl.highlights * 0.2 * mask
        g2 += cdl.highlights * 0.2 * mask
        b2 += cdl.highlights * 0.2 * mask
    r2, g2, b2 = _clamp(r2), _clamp(g2), _clamp(b2)

    # 7. Saturation (Rec.709 luma weighted)
    if cdl.saturation != 1.0:
        luma = 0.2126 * r2 + 0.7152 * g2 + 0.0722 * b2
        r2 = _clamp(luma + cdl.saturation * (r2 - luma))
        g2 = _clamp(luma + cdl.saturation * (g2 - luma))
        b2 = _clamp(luma + cdl.saturation * (b2 - luma))

    # 7.5 RGB & Master Color Curves
    if cdl.curves and isinstance(cdl.curves, dict):
        if cdl.curves.get("red"):
            r2 = evaluate_curve_1d(r2, cdl.curves.get("red"))
        if cdl.curves.get("green"):
            g2 = evaluate_curve_1d(g2, cdl.curves.get("green"))
        if cdl.curves.get("blue"):
            b2 = evaluate_curve_1d(b2, cdl.curves.get("blue"))
        if cdl.curves.get("master"):
            r2 = evaluate_curve_1d(r2, cdl.curves.get("master"))
            g2 = evaluate_curve_1d(g2, cdl.curves.get("master"))
            b2 = evaluate_curve_1d(b2, cdl.curves.get("master"))
        r2, g2, b2 = _clamp(r2), _clamp(g2), _clamp(b2)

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


# ─── .CUBE 3D LUT EXPORT (COMPOSITE SHOW LUT) ───

def load_cube_lut(cube_path: str):
    """
    Parse a standard .cube 3D LUT file into a NumPy array of shape (S, S, S, 3).
    Returns dict with {array, size, domain_min, domain_max} or None on error.
    """
    if not cube_path or not os.path.exists(cube_path):
        return None
    try:
        import numpy as np
        size = 33
        data_points = []
        domain_min = np.array([0.0, 0.0, 0.0], dtype=np.float32)
        domain_max = np.array([1.0, 1.0, 1.0], dtype=np.float32)

        with open(cube_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split()
                if parts[0].upper() == "LUT_3D_SIZE":
                    size = int(parts[1])
                elif parts[0].upper() == "DOMAIN_MIN":
                    domain_min = np.array([float(x) for x in parts[1:4]], dtype=np.float32)
                elif parts[0].upper() == "DOMAIN_MAX":
                    domain_max = np.array([float(x) for x in parts[1:4]], dtype=np.float32)
                elif parts[0].upper() in ("TITLE", "LUT_1D_SIZE", "LUT_1D_INPUT_RANGE"):
                    continue
                elif len(parts) >= 3:
                    try:
                        r, g, b = float(parts[0]), float(parts[1]), float(parts[2])
                        data_points.append((r, g, b))
                    except ValueError:
                        continue

        if len(data_points) == size * size * size:
            lut_array = np.array(data_points, dtype=np.float32).reshape((size, size, size, 3))
            return {
                "array": lut_array,
                "size": size,
                "domain_min": domain_min,
                "domain_max": domain_max
            }
    except Exception as e:
        print(f"[Warning] Failed to load .cube LUT {cube_path}: {e}")
    return None


def sample_lut3d_np(lut_info: dict, rgb_coords: "np.ndarray") -> "np.ndarray":
    """
    Trilinear interpolation for an array of RGB coordinates shaped (N, 3) in [0, 1].
    Standard .cube format stores data with B slowest (axis 0), G medium (axis 1), R fastest (axis 2).
    Returns interpolated RGB array shaped (N, 3).
    """
    import numpy as np
    lut = lut_info["array"] # Shape: (size_B, size_G, size_R, 3)
    size = lut_info["size"]
    d_min = lut_info["domain_min"]
    d_max = lut_info["domain_max"]

    # Normalize coords to [0, size - 1]
    norm_coords = (rgb_coords - d_min) / (d_max - d_min + 1e-7)
    norm_coords = np.clip(norm_coords, 0.0, 1.0) * (size - 1)

    r = norm_coords[:, 0]
    g = norm_coords[:, 1]
    b = norm_coords[:, 2]

    r0 = np.floor(r).astype(np.int32)
    r1 = np.clip(r0 + 1, 0, size - 1)
    g0 = np.floor(g).astype(np.int32)
    g1 = np.clip(g0 + 1, 0, size - 1)
    b0 = np.floor(b).astype(np.int32)
    b1 = np.clip(b0 + 1, 0, size - 1)

    dr = (r - r0)[:, np.newaxis]
    dg = (g - g0)[:, np.newaxis]
    db = (b - b0)[:, np.newaxis]

    # In array shape (B, G, R, 3):
    c000 = lut[b0, g0, r0]
    c001 = lut[b0, g0, r1]
    c010 = lut[b0, g1, r0]
    c011 = lut[b0, g1, r1]
    c100 = lut[b1, g0, r0]
    c101 = lut[b1, g0, r1]
    c110 = lut[b1, g1, r0]
    c111 = lut[b1, g1, r1]

    # Interpolate along R
    c00 = c000 * (1.0 - dr) + c001 * dr
    c01 = c010 * (1.0 - dr) + c011 * dr
    c10 = c100 * (1.0 - dr) + c101 * dr
    c11 = c110 * (1.0 - dr) + c111 * dr

    # Interpolate along G
    c0 = c00 * (1.0 - dg) + c01 * dg
    c1 = c10 * (1.0 - dg) + c11 * dg

    # Interpolate along B
    out = c0 * (1.0 - db) + c1 * db
    return out


def generate_cube_3d(cdl: CDLParams, size: int = 33) -> List[Tuple[float, float, float]]:
    """
    Generate an all-in-one Show 3D LUT table matching the Live Inspector WebGL shader:
    1. Apply ASC CDL & Primary corrections to RAW lattice coordinates
    2. Sample Base Technical 3D LUT (if custom_lut_path is specified, with custom_lut_mix)
    
    Returns list of (R, G, B) output values in standard .cube file order
    (R-fastest, G-medium, B-slowest iteration).
    """
    try:
        import numpy as np
        grid = np.linspace(0.0, 1.0, size, dtype=np.float32)
        # In .cube format: B slowest, G medium, R fastest
        B_grid, G_grid, R_grid = np.meshgrid(grid, grid, grid, indexing='ij')
        rgb_coords = np.stack([R_grid.reshape(-1), G_grid.reshape(-1), B_grid.reshape(-1)], axis=-1)

        # Step 1: Apply ASC CDL & Primaries to RAW input signal
        cdl_applied = np.zeros_like(rgb_coords)
        for i in range(len(rgb_coords)):
            r_in, g_in, b_in = float(rgb_coords[i, 0]), float(rgb_coords[i, 1]), float(rgb_coords[i, 2])
            cdl_applied[i] = apply_cdl_rgb(r_in, g_in, b_in, cdl)

        # Step 2: Base Technical 3D LUT interpolation (e.g. S-Log3 -> Rec.709, BMD Film -> Rec.709)
        base_lut_info = None
        if cdl.custom_lut_path and os.path.exists(cdl.custom_lut_path):
            base_lut_info = load_cube_lut(cdl.custom_lut_path)

        if base_lut_info is not None:
            sampled_base = sample_lut3d_np(base_lut_info, cdl_applied)
            mix = max(0.0, min(1.0, float(cdl.custom_lut_mix)))
            if mix < 1.0:
                working_rgb = (1.0 - mix) * cdl_applied + mix * sampled_base
            else:
                working_rgb = sampled_base
        else:
            working_rgb = cdl_applied

        lut = [(float(working_rgb[i, 0]), float(working_rgb[i, 1]), float(working_rgb[i, 2])) for i in range(len(working_rgb))]
        return lut
    except Exception as e:
        print(f"[Warning] NumPy 3D LUT generator fallback: {e}")
        # Pure Python Fallback (B slowest, G medium, R fastest)
        base_lut_info = None
        if cdl.custom_lut_path and os.path.exists(cdl.custom_lut_path):
            base_lut_info = load_cube_lut(cdl.custom_lut_path)
            
        lut = []
        step = 1.0 / (size - 1)
        for b_i in range(size):
            for g_i in range(size):
                for r_i in range(size):
                    r_in = r_i * step
                    g_in = g_i * step
                    b_in = b_i * step
                    r_cdl, g_cdl, b_cdl = apply_cdl_rgb(r_in, g_in, b_in, cdl)
                    lut.append((r_cdl, g_cdl, b_cdl))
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
        f"# Generated by LoaderFlow — ASC CDL Mini Grading Engine",
        f"# Slope:  {cdl.slope[0]:.4f} {cdl.slope[1]:.4f} {cdl.slope[2]:.4f}",
        f"# Offset: {cdl.offset[0]:.4f} {cdl.offset[1]:.4f} {cdl.offset[2]:.4f}",
        f"# Power:  {cdl.power[0]:.4f} {cdl.power[1]:.4f} {cdl.power[2]:.4f}",
        f"# Saturation: {cdl.saturation:.4f}",
        f"# Base LUT: {cdl.custom_lut_name or 'None'}",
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


# ─── BLACKMAGIC RAW (.braw) .SIDECAR EXPORT ───

def export_braw_sidecar_file(cdl: CDLParams, output_path: str, iso: int = 800, kelvin: int = 5600, tint: int = 0) -> str:
    """
    Write a standard Blackmagic RAW .sidecar JSON file.
    Compatible with: DaVinci Resolve (Camera RAW tab auto-load), BRAW Player, Premiere BRAW plugin.
    
    Returns the path written.
    """
    final_kelvin = int(kelvin + (cdl.temperature * 2000.0))
    final_kelvin = max(2000, min(50000, final_kelvin))
    final_tint = int(tint + round(cdl.tint * 50.0))
    final_tint = max(-50, min(50, final_tint))

    sidecar_data = {
        "schema_version": 1,
        "clip_settings": {
            "exposure": round(float(cdl.exposure), 4),
            "white_balance_kelvin": final_kelvin,
            "white_balance_tint": final_tint,
            "iso": int(iso),
            "color_space": "Blackmagic Design",
            "gamma": "Blackmagic Design Film",
            "highlight_recovery": 1 if cdl.highlights < -0.05 else 0,
            "tone_curve_contrast": round(float(cdl.contrast), 4),
            "tone_curve_saturation": round(float(cdl.saturation), 4)
        }
    }

    os.makedirs(os.path.dirname(output_path) if os.path.dirname(output_path) else ".", exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(sidecar_data, f, indent=2)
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
    If cdl is neutral (default), remove the look from session_looks.json.
    Returns True on success.
    """
    import json
    looks_path = os.path.join(dest_dir, "session_looks.json")
    looks = load_session_looks(dest_dir)

    stem = os.path.splitext(clip_id)[0]
    clip_name = cdl.clip_name or clip_id
    clip_stem = os.path.splitext(clip_name)[0]
    keys_to_affect = {clip_id, stem, clip_name, clip_stem}

    if cdl.is_neutral():
        for k in keys_to_affect:
            looks.pop(k, None)
    else:
        d = cdl.to_dict()
        for k in keys_to_affect:
            looks[k] = d

    try:
        with open(looks_path, "w", encoding="utf-8") as f:
            json.dump(looks, f, indent=2, ensure_ascii=False)
        return True
    except Exception:
        return False


def save_session_looks_batch(dest_dir: str, looks_to_update: dict) -> bool:
    """
    Atomically save or update multiple CDL looks to session_looks.json.
    looks_to_update is a dict mapping clip_id -> CDLParams or dict.
    If a look is neutral, remove it from session_looks.json.
    """
    import json
    looks_path = os.path.join(dest_dir, "session_looks.json")
    looks = load_session_looks(dest_dir)
    for k, v in looks_to_update.items():
        is_neut = False
        if hasattr(v, 'is_neutral'):
            is_neut = v.is_neutral()
            val_dict = v.to_dict()
        elif isinstance(v, dict):
            try:
                cp = CDLParams.from_dict(v)
                is_neut = cp.is_neutral()
            except Exception:
                is_neut = False
            val_dict = v
        else:
            val_dict = v

        if is_neut:
            looks.pop(k, None)
        else:
            looks[k] = val_dict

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
