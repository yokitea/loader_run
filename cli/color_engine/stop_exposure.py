"""
cli/color_engine/stop_exposure.py
Stop-Based False Color & Scene-Referred Exposure Analysis Engine
LoaderFlow Studio Edition — Phase 12, Sprint 1

Supports: ARRI LogC3, ARRI LogC4, RED Log3G10, Sony S-Log3,
          Blackmagic Film Gen5, Canon C-Log2, Canon C-Log3
"""

import math
import os
from typing import Optional

# ─── 18% Middle Gray Code Value Anchors (per-format log code values) ───
# Normalized code values (0.0–1.0) that encode 18% gray for each format
MIDDLE_GRAY_LOG = {
    "arri_logc3":     0.391,    # ARRI LogC3 EI800 — CV 400/1023
    "arri_logc4":     400/1023, # ARRI LogC4 EI800 — CV 400/1023 ≈ 0.3910
    "red_log3g10":    0.339,    # RED Log3G10
    "sony_slog3":     0.4105,   # Sony S-Log3 (410 CV / 41% IRE)
    "bmd_gen5":       0.384,    # Blackmagic Film Gen5
    "canon_clog2":    0.392,    # Canon C-Log2
    "canon_clog3":    0.363,    # Canon C-Log3
    "dji_dlog":       0.398,    # DJI D-Log (Ronin 4D, Inspire 3, Mavic 3 Pro)
    "dji_dlog_m":     0.380,    # DJI D-Log M (Pocket 3, Action 4/5, Air 3)
    "panasonic_vlog": 0.423,    # Panasonic V-Log
    "fuji_flog":      0.384,    # Fujifilm F-Log
}

# Pre-computed linear scene value of the middle gray anchor per format
# Populated after decoder functions are defined (see _init_gray_linears below)
MIDDLE_GRAY_LINEAR = 0.18
_GRAY_LINEAR: dict = {}


# ─── LOG DE-LINEARIZATION FORMULAS ───

def _decode_arri_logc3(v: float) -> float:
    """ARRI LogC3 (AWG3) → linear scene light"""
    if v < 0.1496582:
        return (v - 0.0928000) / 5.555556
    else:
        return (10 ** ((v - 0.385537) / 0.247190) - 0.052272) / 5.555556


def _decode_arri_logc4(v: float) -> float:
    """ARRI LogC4 (AWG4, Alexa 35) → linear scene light.
    Uses correct ratio-normalized output (same linear space as LogC3).
    Middle gray (CV=400/1023) decodes to ~0.1800 in this normalized space.
    """
    a = (2 ** 18 - 16) / 117.45
    b = (1023 - 95) / 1023
    c = 95 / 1023
    # Normalize so that middle gray CV (400/1023) → 0.18 linear
    lin_raw = (2 ** ((v - c) / b * 14.0) - 2 ** (-6)) / (a * 2 ** (-6))
    # Scale factor: at CV=400/1023, lin_raw ≈ 0.6956; normalize to 0.18
    _LOGC4_SCALE = 0.18 / 0.695612
    return max(0.0, lin_raw * _LOGC4_SCALE)


def _decode_red_log3g10(v: float) -> float:
    """RED Log3G10 → linear scene light"""
    a = 0.224282
    b = 155.975327
    c = 0.01
    g = 15.1927
    if v < 0.0:
        return (v / g) - c
    else:
        return (10 ** (v / a) - 1) / b - c


def _decode_sony_slog3(v: float) -> float:
    """Sony S-Log3 → linear scene light"""
    if v >= 171.2102946929 / 1023.0:
        return (10 ** ((v - 420.0 / 1023.0) / (261.5 / 1023.0) * (1 / 0.255)) * 0.18 - 0.01)
    else:
        return (v - 95.0 / 1023.0) * 0.01 / (171.2102946929 / 1023.0 - 95.0 / 1023.0)


def _decode_bmd_gen5(v: float) -> float:
    """Blackmagic Film Gen5 → linear scene light"""
    a = 0.08692876065491224
    b = 0.005494072432257808
    c = 0.6300586
    d = 8.283605932402494
    if v < 0.13388:
        return (v - b) / a
    else:
        return math.exp((v - c) * d)


def _decode_canon_clog2(v: float) -> float:
    """Canon C-Log2 → linear scene light"""
    a = 0.092864125
    b = 0.135529
    if v < 0.092864125:
        return -(10 ** ((0.092864125 - v) / 0.24136)) * 0.135529 + 0.135529
    else:
        return (10 ** ((v - 0.092864125) / 0.24136)) * 0.135529 - 0.135529


def _decode_canon_clog3(v: float) -> float:
    """Canon C-Log3 → linear scene light"""
    if v < 0.04076162:
        return -(10 ** ((0.069599 - v) / 0.42889)) + 1
    elif v <= 0.105357102:
        return (v - 0.073059) / 2.3265
    else:
        return (10 ** ((v - 0.069599) / 0.42889)) - 1


def _decode_dji_dlog(v: float) -> float:
    """DJI D-Log (Ronin 4D, Inspire 3, Mavic 3 Pro, X9) → linear scene light"""
    if v <= 0.14:
        return max(0.0, (v - 0.0929) / 6.025)
    return max(0.0, (10 ** ((v - 0.398) / 0.261) - 0.0054) / 0.9946)


def _decode_dji_dlog_m(v: float) -> float:
    """DJI D-Log M (Pocket 3, Action 4/5, Air 3) → linear scene light"""
    if v < 0.08:
        return max(0.0, v / 1.5)
    return max(0.0, ((v - 0.06) / 0.94) ** 2.4)


def _decode_panasonic_vlog(v: float) -> float:
    """Panasonic V-Log (VariCam, S1H, S5II, GH6/GH7) → linear scene light"""
    if v < 0.181:
        return max(0.0, (v - 0.125) / 5.6)
    return max(0.0, 10 ** ((v - 0.423) / 0.2415) - 0.0087)


def _decode_fuji_flog(v: float) -> float:
    """Fujifilm F-Log (X-T4, X-T5, X-H2S, GFX) → linear scene light"""
    if v < 0.100583:
        return max(0.0, (v - 0.092864) / 8.799461)
    return max(0.0, (10 ** ((v - 0.384316) / 0.245281) - 0.006497) / 0.993503)


_DECODERS = {
    "arri_logc3":     _decode_arri_logc3,
    "arri_logc4":     _decode_arri_logc4,
    "red_log3g10":    _decode_red_log3g10,
    "sony_slog3":     _decode_sony_slog3,
    "bmd_gen5":       _decode_bmd_gen5,
    "canon_clog2":    _decode_canon_clog2,
    "canon_clog3":    _decode_canon_clog3,
    "dji_dlog":       _decode_dji_dlog,
    "dji_dlog_m":     _decode_dji_dlog_m,
    "panasonic_vlog": _decode_panasonic_vlog,
    "fuji_flog":      _decode_fuji_flog,
}


def _init_gray_linears():
    """Pre-compute linear scene values for middle gray anchors per format."""
    for fmt, gray_code in MIDDLE_GRAY_LOG.items():
        fn = _DECODERS.get(fmt)
        if fn:
            lin = fn(max(0.0, min(1.0, gray_code)))
            _GRAY_LINEAR[fmt] = max(lin, 1e-9)

_init_gray_linears()


def decode_log_to_linear(pixel_norm: float, log_format: str) -> float:
    """
    Konversi normalized log code value (0.0–1.0) → linear scene light.
    Raises ValueError jika log_format tidak dikenal.
    """
    fn = _DECODERS.get(log_format)
    if fn is None:
        raise ValueError(f"Unknown log format: '{log_format}'. Supported: {list(_DECODERS.keys())}")
    return fn(max(0.0, min(1.0, pixel_norm)))


def compute_stop_ev(pixel_norm: float, log_format: str) -> float:
    """
    Hitung ΔEV relatif terhadap 18% Middle Gray (0 EV anchor).
    Formula: EV = log2(linear_pixel / linear_middle_gray)

    Uses per-format pre-computed middle gray linear reference so that
    decode(gray_code) / decode(gray_code) = 1.0, giving EV = 0 exactly at 18% gray.
    """
    linear = decode_log_to_linear(pixel_norm, log_format)
    if linear <= 0:
        return -12.0  # hard clamp ke black
    gray_linear = _GRAY_LINEAR.get(log_format, 0.18)
    return math.log2(linear / gray_linear)


# ─── 15-ZONE DISCRETE PALETTE ───

ZONE_PALETTE = [
    {"label": "Clip White",   "min_ev":  6.0,  "max_ev":  99.0, "hex": "#FFFFFF", "rgb": (255, 255, 255)},
    {"label": "Over +4–5",    "min_ev":  4.0,  "max_ev":   5.99,"hex": "#E60000", "rgb": (230,   0,   0)},
    {"label": "Skin Hi +2–3", "min_ev":  2.0,  "max_ev":   3.99,"hex": "#FFA500", "rgb": (255, 165,   0)},
    {"label": "Upper +1",     "min_ev":  1.0,  "max_ev":   1.99,"hex": "#76D7C4", "rgb": (118, 215, 196)},
    {"label": "Mid 0±0.5",    "min_ev": -0.5,  "max_ev":   0.99,"hex": "#808080", "rgb": (128, 128, 128)},
    {"label": "Low −1",       "min_ev": -1.99, "max_ev":  -0.51,"hex": "#3498DB", "rgb": ( 52, 152, 219)},
    {"label": "Shadow −2–3",  "min_ev": -3.99, "max_ev":  -2.0, "hex": "#1F4E79", "rgb": ( 31,  78, 121)},
    {"label": "Deep −4–5",    "min_ev": -5.99, "max_ev":  -4.0, "hex": "#6C3483", "rgb": (108,  52, 131)},
    {"label": "Clip Black",   "min_ev": -99.0, "max_ev":  -6.0, "hex": "#000000", "rgb": (  0,   0,   0)},
]


def ev_to_zone(ev: float) -> dict:
    """Map a single EV float to its ZONE_PALETTE entry."""
    for zone in ZONE_PALETTE:
        if zone["min_ev"] <= ev <= zone["max_ev"]:
            return zone
    # fallback: clamp to black if below -99 (shouldn't happen)
    return ZONE_PALETTE[-1]


def ev_to_false_color_hex(ev: float) -> str:
    """Return hex color string for a given EV value."""
    return ev_to_zone(ev)["hex"]


# ─── LOG FORMAT AUTO-DETECTION ───

def detect_log_format(file_path: str, codec_name: str = "", manufacturer: str = "") -> Optional[str]:
    """
    Auto-detect log format from file extension + codec + manufacturer metadata.
    Returns a log_format string, or None if detection fails.

    Strategy:
    1. File extension (.r3d → RED, .braw → BMD, .ari/.arx → ARRI LogC3)
    2. Codec name from ffprobe (prores_4444 w/ ARRI tags → ARRI, etc.)
    3. Manufacturer string from clip metadata
    """
    ext = os.path.splitext(file_path)[1].lower().strip(".")

    # Direct extension matches
    if ext == "r3d":
        return "red_log3g10"
    if ext == "braw":
        return "bmd_gen5"
    if ext in ("ari", "arx"):
        return "arri_logc3"  # older ARRI cameras

    # Manufacturer-based
    mfr = manufacturer.upper() if manufacturer else ""
    codec = codec_name.upper() if codec_name else ""

    if "ARRI" in mfr or "ALEXA" in mfr:
        # Alexa 35 → LogC4, others → LogC3
        if "ALEXA 35" in mfr or "A35" in mfr or "logc4" in codec.lower():
            return "arri_logc4"
        return "arri_logc3"

    if "SONY" in mfr or "VENICE" in mfr or "BURANO" in mfr or "FX" in mfr:
        return "sony_slog3"

    if "BLACKMAGIC" in mfr or "BMD" in mfr or "URSA" in mfr or "POCKET" in mfr:
        return "bmd_gen5"

    if "CANON" in mfr or "C300" in mfr or "C70" in mfr or "EOS" in mfr:
        return "canon_clog3"  # modern Canon default

    if "RED" in mfr or "KOMODO" in mfr or "MONSTRO" in mfr or "HELIUM" in mfr:
        return "red_log3g10"

    # Codec-based fallbacks
    if "PRORES" in codec and ext == "mxf":
        # Could be ARRI MXF
        if "ARRI" in file_path.upper() or "ALEXA" in file_path.upper():
            return "arri_logc3"

    return None  # Unknown — caller should prompt user


# ─── STILL IMAGE ANALYZER ───

def analyze_still_image(image_path: str, log_format: str, sample_step: int = 4) -> dict:
    """
    Analyze a still image (JPEG/PNG/TIFF) for EV distribution.

    Uses every `sample_step`-th pixel for performance (default: every 4th pixel).

    Returns:
    {
        "log_format": str,
        "zone_breakdown": [{"label", "hex", "rgb", "pct": float}, ...],
        "avg_ev": float,
        "peak_ev": float,
        "shadow_ev": float,
        "warning_overexposed": bool,  # >5% pixels in Clip White zone
        "warning_underexposed": bool, # >5% pixels in Clip Black zone
        "middle_gray_anchor": float,  # 0.18
        "zone_palette": ZONE_PALETTE
    }
    Raises ImportError if Pillow not installed.
    Raises FileNotFoundError if image_path doesn't exist.
    """
    try:
        from PIL import Image
    except ImportError:
        raise ImportError("Pillow is required for still analysis. Install with: pip install Pillow")

    if not os.path.exists(image_path):
        raise FileNotFoundError(f"Still image not found: {image_path}")

    img = Image.open(image_path).convert("RGB")
    width, height = img.size
    pixels = img.load()

    # Count pixels per zone
    zone_counts = {z["label"]: 0 for z in ZONE_PALETTE}
    ev_samples = []

    sampled = 0
    for y in range(0, height, sample_step):
        for x in range(0, width, sample_step):
            r, g, b = pixels[x, y]
            # Luminance: Rec.709 weighted
            luma = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0

            try:
                ev = compute_stop_ev(luma, log_format)
            except Exception:
                ev = 0.0

            zone = ev_to_zone(ev)
            zone_counts[zone["label"]] += 1
            ev_samples.append(ev)
            sampled += 1

    total = max(sampled, 1)
    avg_ev = sum(ev_samples) / len(ev_samples) if ev_samples else 0.0
    peak_ev = max(ev_samples) if ev_samples else 0.0
    shadow_ev = min(ev_samples) if ev_samples else 0.0

    zone_breakdown = []
    for zone in ZONE_PALETTE:
        count = zone_counts.get(zone["label"], 0)
        pct = round((count / total) * 100, 1)
        zone_breakdown.append({
            "label": zone["label"],
            "hex":   zone["hex"],
            "rgb":   zone["rgb"],
            "pct":   pct
        })

    clip_white_pct = zone_breakdown[0]["pct"]  # "Clip White"
    clip_black_pct = zone_breakdown[-1]["pct"]  # "Clip Black"

    return {
        "log_format": log_format,
        "zone_breakdown": zone_breakdown,
        "avg_ev": round(avg_ev, 3),
        "peak_ev": round(peak_ev, 3),
        "shadow_ev": round(shadow_ev, 3),
        "warning_overexposed": clip_white_pct > 5.0,
        "warning_underexposed": clip_black_pct > 5.0,
        "middle_gray_anchor": _GRAY_LINEAR.get(log_format, 0.18),
        "total_pixels_sampled": sampled,
    }


def get_supported_formats() -> list:
    """Return list of supported log format identifiers with human labels."""
    return [
        {"id": "arri_logc3",     "label": "ARRI LogC3 (AWG3 / Alexa Mini, LF, SXT)"},
        {"id": "arri_logc4",     "label": "ARRI LogC4 (AWG4 / Alexa 35)"},
        {"id": "red_log3g10",    "label": "RED Log3G10 (DSMC2, Komodo, Raptor)"},
        {"id": "sony_slog3",     "label": "Sony S-Log3 (Venice, Burano, FX3/FX6/FX9)"},
        {"id": "bmd_gen5",       "label": "Blackmagic Film Gen5 (URSA Mini Pro, Pocket 6K)"},
        {"id": "canon_clog2",    "label": "Canon C-Log2 (C300 MkII, C500 MkII)"},
        {"id": "canon_clog3",    "label": "Canon C-Log3 (EOS C70, R5C, C300 MkIII)"},
        {"id": "dji_dlog",       "label": "DJI D-Log (Ronin 4D, Inspire 3, Mavic 3 Pro, X9)"},
        {"id": "dji_dlog_m",     "label": "DJI D-Log M (Osmo Pocket 3, Action 4/5, Air 3)"},
        {"id": "panasonic_vlog", "label": "Panasonic V-Log (VariCam, S1H, S5II, GH6/GH7)"},
        {"id": "fuji_flog",      "label": "Fujifilm F-Log (X-T4, X-T5, X-H2S, GFX)"},
    ]
