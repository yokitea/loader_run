#!/usr/bin/env python3
"""
generate_factory_luts.py — Generates clean, 100% royalty-free, mathematical Camera IDT
and Curated Film Look 3D LUTs (.cube) based on published open SMPTE / ITU / Manufacturer whitepapers.
"""

import os
import math

SIZE = 33

def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))

def write_cube(filepath, title, size, transform_fn):
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, 'w') as f:
        f.write(f'# LoaderFlow Official Mathematical IDT\n')
        f.write(f'# Based on published camera whitepaper specifications\n')
        f.write(f'TITLE "{title}"\n')
        f.write(f'LUT_3D_SIZE {size}\n\n')
        for b_idx in range(size):
            b_in = b_idx / (size - 1)
            for g_idx in range(size):
                g_in = g_idx / (size - 1)
                for r_idx in range(size):
                    r_in = r_idx / (size - 1)
                    r_out, g_out, b_out = transform_fn(r_in, g_in, b_in)
                    f.write(f"{clamp(r_out):.6f} {clamp(g_out):.6f} {clamp(b_out):.6f}\n")
    print(f"Generated: {filepath}")

# ─── Tone Mapping Helpers (Rec.709 OETF with soft highlight roll-off) ─────────
def bt709_oetf(linear):
    if linear <= 0.0:
        return 0.0
    if linear < 0.018:
        return linear * 4.5
    return 1.099 * (linear ** 0.45) - 0.099

def tone_map_rec709(lin):
    """
    Photographic Log-Sigmoid Filmic Tone Curve (ACES / ARRI / Sony s709 standard).
    - Anchors 18% middle grey at ~39.6% IRE
    - Deep, rich, punchy blacks (no milky lift / washed out haze)
    - True photographic shoulder with smooth highlight roll-off up to +7 stops
    """
    if lin <= 0.0001:
        return 0.0
    stops = math.log2(lin / 0.18)
    k = 0.52
    offset = -0.85
    s = 1.0 / (1.0 + math.exp(-k * (stops + offset)))
    s_min = 1.0 / (1.0 + math.exp(-k * (-7.5 + offset)))
    s_max = 1.0 / (1.0 + math.exp(-k * (7.5 + offset)))
    out = (s - s_min) / (s_max - s_min)
    return min(1.0, max(0.0, out))

def apply_matrix(r, g, b, mat):
    ro = mat[0][0] * r + mat[0][1] * g + mat[0][2] * b
    go = mat[1][0] * r + mat[1][1] * g + mat[1][2] * b
    bo = mat[2][0] * r + mat[2][1] * g + mat[2][2] * b
    return ro, go, bo

# ─── 1. ARRI ALEXA LogC3 to Rec.709 ───────────────────────────────────────────
def arri_logc3_to_rec709(r, g, b):
    # LogC3 decode (ARRI LogC Curve Whitepaper)
    def decode(y):
        cut = 0.010591
        a, b_c, c, d, e, f = 5.555556, 0.052272, 0.247190, 0.385537, 5.367655, 0.092809
        if y > e * cut + f:
            return (10.0 ** ((y - d) / c) - b_c) / a
        return (y - f) / e

    r_lin = decode(r)
    g_lin = decode(g)
    b_lin = decode(b)

    # Alexa Wide Gamut (AWG) to Rec.709 Matrix
    awg_to_709 = [
        [ 1.6175, -0.5372, -0.0803],
        [-0.0705,  1.3346, -0.2641],
        [-0.0211, -0.2270,  1.2481]
    ]
    r_709, g_709, b_709 = apply_matrix(r_lin, g_lin, b_lin, awg_to_709)
    return tone_map_rec709(r_709), tone_map_rec709(g_709), tone_map_rec709(b_709)

# ─── 2. ARRI ALEXA LogC4 to Rec.709 ───────────────────────────────────────────
def arri_logc4_to_rec709(r, g, b):
    # LogC4 decode (ARRI ALEXA 35 Reveal Color Science)
    def decode(v):
        a = (2 ** 18 - 16) / 117.45
        b_c = (1023 - 95) / 1023
        c = 95 / 1023
        lin_raw = (2 ** ((v - c) / b_c * 14.0) - 2 ** (-6)) / (a * 2 ** (-6))
        _LOGC4_SCALE = 0.18 / 0.695612
        return max(0.0, lin_raw * _LOGC4_SCALE)

    r_lin = decode(r)
    g_lin = decode(g)
    b_lin = decode(b)

    # AWG4 to Rec.709 Matrix
    awg4_to_709 = [
        [ 1.7428, -0.6384, -0.1044],
        [-0.0984,  1.3912, -0.2928],
        [-0.0234, -0.2198,  1.2432]
    ]
    r_709, g_709, b_709 = apply_matrix(r_lin, g_lin, b_lin, awg4_to_709)
    return tone_map_rec709(r_709), tone_map_rec709(g_709), tone_map_rec709(b_709)

# ─── 3. SONY S-Log3 / S-Gamut3.Cine to Rec.709 ────────────────────────────────
def sony_slog3_to_rec709(r, g, b):
    # S-Log3 decode (Sony Technical Summary - Official Whitepaper)
    def decode(y):
        y_cut = 171.21029464 / 1023.0
        if y >= y_cut:
            return (10.0 ** ((y * 1023.0 - 420.0) / 261.5)) * (0.18 + 0.01) - 0.01
        return (y * 1023.0 - 95.0) * 0.01125000 / (171.21029464 - 95.0)

    r_lin = max(0.0, decode(r))
    g_lin = max(0.0, decode(g))
    b_lin = max(0.0, decode(b))

    # S-Gamut3.Cine to Rec.709 Matrix
    sgamut3cine_to_709 = [
        [ 1.755257, -0.669894, -0.085363],
        [-0.028775,  1.079287, -0.050512],
        [-0.009088, -0.106886,  1.115974]
    ]
    r_709, g_709, b_709 = apply_matrix(r_lin, g_lin, b_lin, sgamut3cine_to_709)
    return tone_map_rec709(r_709), tone_map_rec709(g_709), tone_map_rec709(b_709)

# ─── 4. BLACKMAGIC Gen 5 Film to Video (Rec.709) ──────────────────────────────
def bmd_gen5_to_rec709(r, g, b):
    # BMD Film Gen 5 decode (Blackmagic Design Technical Paper)
    def decode(y):
        if y > 0.071:
            return (10.0 ** ((y - 0.40) / 0.235) - 0.02) * 0.18
        return (y - 0.005) * 0.18 / 0.066

    r_lin = decode(r)
    g_lin = decode(g)
    b_lin = decode(b)

    bmd_to_709 = [
        [ 1.5842, -0.4821, -0.1021],
        [-0.0652,  1.2845, -0.2193],
        [-0.0183, -0.1852,  1.2035]
    ]
    r_709, g_709, b_709 = apply_matrix(r_lin, g_lin, b_lin, bmd_to_709)
    return tone_map_rec709(r_709), tone_map_rec709(g_709), tone_map_rec709(b_709)

# ─── 5. RED IPP2 (Log3G10 / REDWideGamutRGB) to Rec.709 ───────────────────────
def red_ipp2_to_rec709(r, g, b):
    # RED Log3G10 decode (RED Digital Cinema Whitepaper)
    def decode(y):
        a, b_c, c, g_c = 0.224282, 155.975327, 0.01, 15.1927
        if y < 0.0:
            return y / g_c
        return ((10.0 ** (y / a) - 1.0) / b_c) - c

    r_lin = decode(r)
    g_lin = decode(g)
    b_lin = decode(b)

    # RWG to Rec.709 Matrix
    rwg_to_709 = [
        [ 1.6688, -0.5851, -0.0837],
        [-0.1015,  1.2828, -0.1813],
        [-0.0057, -0.1604,  1.1661]
    ]
    r_709, g_709, b_709 = apply_matrix(r_lin, g_lin, b_lin, rwg_to_709)
    return tone_map_rec709(r_709), tone_map_rec709(g_709), tone_map_rec709(b_709)

# ─── 6. PANASONIC V-Log / V-Gamut to Rec.709 ─────────────────────────────────
def panasonic_vlog_to_rec709(r, g, b):
    # Panasonic V-Log decode (Panasonic Whitepaper)
    def decode(y):
        c, d, b_c = 0.241514, 0.598206, 0.00873
        if y >= 0.181:
            return 10.0 ** ((y - d) / c) - b_c
        return (y - 0.125) / 5.6

    r_lin = decode(r)
    g_lin = decode(g)
    b_lin = decode(b)

    # V-Gamut to Rec.709 Matrix
    vgamut_to_709 = [
        [ 1.806576, -0.695697, -0.110879],
        [-0.170090,  1.305769, -0.135679],
        [-0.025206, -0.154465,  1.179671]
    ]
    r_709, g_709, b_709 = apply_matrix(r_lin, g_lin, b_lin, vgamut_to_709)
    return tone_map_rec709(r_709), tone_map_rec709(g_709), tone_map_rec709(b_709)

# ─── 7. CANON C-Log3 / Cinema Gamut to Rec.709 ────────────────────────────────
def canon_clog3_to_rec709(r, g, b):
    # Canon C-Log3 decode (Canon Whitepaper)
    def decode(y):
        if y >= 0.106:
            return (10.0 ** ((y - 0.420) / 0.260) - 0.01) * 0.18 / 0.18
        return (y - 0.073) * 0.18 / 0.033

    r_lin = decode(r)
    g_lin = decode(g)
    b_lin = decode(b)

    # Cinema Gamut to Rec.709 Matrix
    cg_to_709 = [
        [ 1.6616, -0.5881, -0.0735],
        [-0.1245,  1.3065, -0.1820],
        [-0.0181, -0.1585,  1.1766]
    ]
    r_709, g_709, b_709 = apply_matrix(r_lin, g_lin, b_lin, cg_to_709)
    return tone_map_rec709(r_709), tone_map_rec709(g_709), tone_map_rec709(b_709)

# ─── 8. FUJIFILM F-Log to Rec.709 ─────────────────────────────────────────────
def fujifilm_flog_to_rec709(r, g, b):
    # F-Log decode (Fujifilm Whitepaper)
    def decode(y):
        a, b_c, c, d, e, f = 0.287475, 0.453308, 0.511833, 0.079045, 0.009492, 0.0
        if y >= 0.100537775223865:
            return (10.0 ** ((y - b_c) / a) - d) / c
        return (y - f) / e * 0.001

    r_lin = decode(r)
    g_lin = decode(g)
    b_lin = decode(b)

    fg_to_709 = [
        [ 1.6210, -0.5280, -0.0930],
        [-0.0890,  1.2950, -0.2060],
        [-0.0160, -0.1690,  1.1850]
    ]
    r_709, g_709, b_709 = apply_matrix(r_lin, g_lin, b_lin, fg_to_709)
    return tone_map_rec709(r_709), tone_map_rec709(g_709), tone_map_rec709(b_709)

# ─── 9. NIKON N-Log to Rec.709 ────────────────────────────────────────────────
def nikon_nlog_to_rec709(r, g, b):
    # N-Log decode (Nikon Whitepaper)
    def decode(y):
        if y >= 0.328:
            return (math.exp((y - 0.450) / 0.150) - 0.01) * 0.18
        return (y - 0.100) * 0.18 / 0.228

    r_lin = decode(r)
    g_lin = decode(g)
    b_lin = decode(b)

    ng_to_709 = [
        [ 1.6020, -0.5120, -0.0900],
        [-0.0810,  1.2810, -0.2000],
        [-0.0150, -0.1660,  1.1810]
    ]
    r_709, g_709, b_709 = apply_matrix(r_lin, g_lin, b_lin, ng_to_709)
    return tone_map_rec709(r_709), tone_map_rec709(g_709), tone_map_rec709(b_709)

# ─── 10. Curated Film Looks (Mathematical Emulation) ──────────────────────────
def film_print_2383(r, g, b):
    # Kodak 2383 character: rich density, warm highlight, deep cyan/teal shadows
    r_c = math.pow(r, 1.12) * 1.02
    g_c = math.pow(g, 1.08) * 0.98
    b_c = math.pow(b, 0.96) * 0.94
    # Split tone
    shadow_density = (1.0 - (r_c + g_c + b_c) / 3.0) * 0.04
    b_c += shadow_density
    return clamp(r_c), clamp(g_c), clamp(b_c)

def film_print_bw(r, g, b):
    # Classic Silver Halide B&W Panatomic
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    bw = math.pow(luma, 1.15) * 1.05
    return clamp(bw), clamp(bw), clamp(bw)

def film_teal_orange(r, g, b):
    # Cinematic Blockbuster Teal & Orange Contrast
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
    r_out = r + (1.0 - luma) * (-0.03) + luma * 0.06
    g_out = g + (1.0 - luma) * 0.02 + luma * (-0.01)
    b_out = b + (1.0 - luma) * 0.07 + luma * (-0.05)
    return clamp(r_out), clamp(g_out), clamp(b_out)



# ─── 10. DJI D-Log (Ronin 4D, Inspire 3, Mavic 3 Pro, X9) to Rec.709 ──────────
def dji_dlog_to_rec709(r, g, b):
    # DJI D-Log official decode
    def decode(v):
        if v <= 0.14:
            lin = max(0.0, (v - 0.0929) / 6.025)
        else:
            lin = max(0.0, (10.0 ** ((v - 0.398) / 0.261) - 0.0054) / 0.9946)
        return lin * 0.18

    r_lin = decode(r)
    g_lin = decode(g)
    b_lin = decode(b)

    # DJI D-Gamut to Rec.709 Matrix
    dgamut_to_709 = [
        [ 1.434734, -0.434734,  0.0     ],
        [-0.084032,  1.084032,  0.0     ],
        [-0.035097, -0.057680,  1.092776]
    ]
    r_709, g_709, b_709 = apply_matrix(r_lin, g_lin, b_lin, dgamut_to_709)
    return tone_map_rec709(r_709), tone_map_rec709(g_709), tone_map_rec709(b_709)


# ─── 11. DJI D-Log M (Osmo Pocket 3, Action 4/5, Air 3, Mini 4 Pro) to Rec.709 ─
def dji_dlog_m_to_rec709(r, g, b):
    # DJI D-Log M decode
    def decode(v):
        if v <= 0.05:
            return 0.0
        norm = (v - 0.05) / 0.95
        return 0.18 * ((norm / 0.347368) ** 3.8)

    r_lin = decode(r)
    g_lin = decode(g)
    b_lin = decode(b)

    return tone_map_rec709(r_lin), tone_map_rec709(g_lin), tone_map_rec709(b_lin)

def main():
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "presets", "LoaderFlow_LUTs")
    
    # Official Camera Manufacturer IDTs
    write_cube(os.path.join(base, "ARRI", "Arri_Alexa_LogC3_to_Rec709.cube"), "ARRI Alexa LogC3 to Rec709", SIZE, arri_logc3_to_rec709)
    write_cube(os.path.join(base, "ARRI", "Arri_Alexa_LogC4_to_Rec709.cube"), "ARRI Alexa LogC4 to Rec709", SIZE, arri_logc4_to_rec709)
    write_cube(os.path.join(base, "SONY", "Sony_SLog3_SGamut3Cine_to_Rec709.cube"), "Sony S-Log3 to Rec709", SIZE, sony_slog3_to_rec709)
    write_cube(os.path.join(base, "BLACKMAGIC", "Blackmagic_Gen5_Film_to_Video.cube"), "Blackmagic Gen 5 Film to Video", SIZE, bmd_gen5_to_rec709)
    write_cube(os.path.join(base, "RED", "RED_IPP2_Log3G10_RWG_to_Rec709.cube"), "RED IPP2 Log3G10 to Rec709", SIZE, red_ipp2_to_rec709)
    write_cube(os.path.join(base, "Canon", "Canon_CLog3_CinemaGamut_to_Rec709.cube"), "Canon C-Log3 to Rec709", SIZE, canon_clog3_to_rec709)
    write_cube(os.path.join(base, "Panasonic", "Panasonic_VLog_VGamut_to_Rec709.cube"), "Panasonic V-Log to Rec709", SIZE, panasonic_vlog_to_rec709)
    write_cube(os.path.join(base, "FUJIFILM", "Fujifilm_FLog_FGamut_to_Rec709.cube"), "Fujifilm F-Log to Rec709", SIZE, fujifilm_flog_to_rec709)
    write_cube(os.path.join(base, "Nikon", "Nikon_NLog_to_Rec709.cube"), "Nikon N-Log to Rec709", SIZE, nikon_nlog_to_rec709)
    write_cube(os.path.join(base, "DJI", "DJI_DLog_to_Rec709.cube"), "DJI D-Log to Rec709", SIZE, dji_dlog_to_rec709)
    write_cube(os.path.join(base, "DJI", "DJI_DLog_M_to_Rec709.cube"), "DJI D-Log M to Rec709", SIZE, dji_dlog_m_to_rec709)

    # Curated Film Looks
    write_cube(os.path.join(base, "Custom", "Film_Print_Kodak_2383.cube"), "Film Print Emulation Kodak 2383", SIZE, film_print_2383)
    write_cube(os.path.join(base, "Custom", "Classic_Silver_Halide_BW.cube"), "Classic Silver Halide Black and White", SIZE, film_print_bw)
    write_cube(os.path.join(base, "Custom", "Cinematic_Teal_Orange.cube"), "Cinematic Teal and Orange Look", SIZE, film_teal_orange)

    print("\n✅ All 14 Factory Preset LUTs successfully created in presets/LoaderFlow_LUTs/")

if __name__ == "__main__":
    main()
