// Extracted from QuickCDLModal.jsx (frontend split, phase 1). No React, no state.

export const ENABLE_ENGINE_PREVIEW = true;
// The minimal Windows DeckLink engine does NOT stream preview frames during
// reverse/shuttle (only macOS does). On Windows, the GUI must keep driving the
// HTML5 <video> seek mirror from the engine clock even while native playback is
// active, otherwise the canvas freezes on the frame where J was first pressed.
export const IS_MAC_PLATFORM = typeof navigator !== 'undefined' && (navigator.platform?.toUpperCase().includes('MAC') || navigator.userAgent?.includes('Mac'));
export const ENGINE_PUSHES_PREVIEW = Boolean(IS_MAC_PLATFORM);
// ─── Reverse (J) field diagnostics ───
// The packaged GUI has no visible stdout, so reverse-mirror tracing is opt-in from a
// running WebView2 session (F12 → Console), no rebuild required:
//   localStorage.setItem('loaderflow_debug_reverse', '1'); location.reload();
//   … press J … read "[REVDBG …]" lines …
//   localStorage.removeItem('loaderflow_debug_reverse'); location.reload();
export const DEBUG_REVERSE = (() => {
  try {
    if (typeof localStorage === 'undefined') return false;
    return localStorage.getItem('loaderflow_debug_reverse') === '1';
  } catch (_) {
    return false;
  }
})();
// A backward seek that never completes on the WebView2 <video> element is treated as a
// wedged pipeline once it has reported seeking === true for longer than this. While the
// DeckLink engine decodes the same proxy for SDI the element can stall this way, and a
// stuck `seeking` gates BOTH the WebGL texture upload and the next reverse seek.
export const REVERSE_STUCK_SEEK_MS = 1200;
// ─── Supported log formats (fetched from /api/color/formats) ───
export const FALLBACK_FORMATS = [
  { id: 'arri_logc3',  label: 'ARRI LogC3 (AWG3 / Alexa Mini, LF, SXT)' },
  { id: 'arri_logc4',  label: 'ARRI LogC4 (AWG4 / Alexa 35)' },
  { id: 'red_log3g10', label: 'RED Log3G10 (DSMC2, Komodo, Raptor)' },
  { id: 'sony_slog3',  label: 'Sony S-Log3 (Venice, Burano, FX3/FX6/FX9)' },
  { id: 'bmd_gen5',    label: 'Blackmagic Film Gen5 (URSA Mini Pro, Pocket 6K)' },
  { id: 'canon_clog2', label: 'Canon C-Log2 (C300 MkII, C500 MkII)' },
  { id: 'canon_clog3', label: 'Canon C-Log3 (EOS C70, R5C, C300 MkIII)' },
];

export const LOG_FORMAT_INDEX = {
  'arri_logc3':     0,
  'arri_logc4':     1,
  'red_log3g10':    2,
  'sony_slog3':     3,
  'bmd_gen5':       4,
  'canon_clog2':    5,
  'canon_clog3':    6,
  'dji_dlog':       7,
  'dji_dlog_m':     8,
  'panasonic_vlog': 9,
  'fuji_flog':      10,
  'rec709':         11,
};

// ─── Camera IDT / Factory Rec.709 LUT Matcher ───
export const VS_SOURCE = `#version 300 es
in vec2 a_position;
in vec2 a_texCoord;
out vec2 v_texCoord;
void main() {
    gl_Position = vec4(a_position, 0.0, 1.0);
    v_texCoord = a_texCoord;
}
`;

export const FS_SOURCE = `#version 300 es
precision highp float;
precision highp sampler3D;
in vec2 v_texCoord;
out vec4 fragColor;

uniform sampler2D u_image;

// Native WebGL2 Hardware 3D LUT Texture Layer (0ms Trilinear GPU Silicon Sampling)
uniform sampler3D u_lut3D;
uniform int u_lutEnabled;
uniform float u_lutMix;

// 1D Curves Texture Layer
uniform sampler2D u_curveTexture;
uniform int u_curveEnabled;

// Primary Controls
uniform float u_exposure;     // EV stops (-4.0 to +4.0)
uniform float u_contrast;     // Contrast multiplier (1.0 = normal)
uniform float u_pivot;        // Contrast center (default 0.18)
uniform float u_temperature;  // Kelvin warmth (-1.0 to +1.0)
uniform float u_tint;         // Green/Magenta (-1.0 to +1.0)
uniform float u_highlights;   // Soft rolloff (-1.0 to +1.0)
uniform float u_shadows;      // Shadow lift (-1.0 to +1.0)

// ASC CDL SOP
uniform vec3 u_slope;         // Gain
uniform vec3 u_offset;        // Lift
uniform vec3 u_power;         // Gamma
uniform float u_saturation;   // Global Saturation

// Monitor Assists
uniform int u_viewMode;
uniform int u_logFormat;
uniform int u_bypass;
uniform float u_zebraMin;
uniform float u_zebraMax;

float decodeLog(float v, int fmt) {
    v = clamp(v, 0.0, 1.0);
    if (fmt == 0) { // ARRI LogC3
        if (v < 0.1496582) return max(0.0, (v - 0.0928) / 5.555556);
        return max(0.0, (pow(10.0, (v - 0.385537) / 0.247190) - 0.052272) / 5.555556);
    }
    if (fmt == 1) { // ARRI LogC4
        float a = (262144.0 - 16.0) / 117.45;
        float b = 928.0 / 1023.0;
        float c = 95.0 / 1023.0;
        float lin = (pow(2.0, (v - c) / b * 14.0) - 0.015625) / (a * 0.015625);
        return max(0.0, lin * (0.18 / 0.695612));
    }
    if (fmt == 2) { // RED Log3G10
        if (v < 0.0) return max(0.0, (v / 15.1927) - 0.01);
        return max(0.0, (pow(10.0, v / 0.224282) - 1.0) / 155.975327 - 0.01);
    }
    if (fmt == 3) { // Sony S-Log3
        if (v >= 0.16736) return max(0.0, pow(10.0, (v - 0.410557) / 0.25562) * 0.18 - 0.01);
        return max(0.0, (v - 0.09286) * 0.01 / (0.16736 - 0.09286));
    }
    if (fmt == 4) { // BMD Gen5
        if (v < 0.13388) return max(0.0, (v - 0.005494) / 0.086928);
        return max(0.0, exp((v - 0.6300586) * 8.2836059));
    }
    if (fmt == 5 || fmt == 6) { // Canon C-Log2 / C-Log3
        if (v < 0.09286) return max(0.0, -(pow(10.0, (0.09286 - v) / 0.24136)) * 0.135529 + 0.135529);
        return max(0.0, (pow(10.0, (v - 0.24136)) * 0.135529 - 0.135529));
    }
    if (fmt == 7) { // DJI D-Log
        if (v <= 0.14) return max(0.0, (v - 0.0929) / 6.025);
        return max(0.0, (pow(10.0, (v - 0.398) / 0.261) - 0.0054) / 0.9946);
    }
    if (fmt == 8) { // DJI D-Log M
        if (v < 0.08) return max(0.0, v / 1.5);
        return max(0.0, pow(max(0.0, (v - 0.06) / 0.94), 2.4));
    }
    if (fmt == 9) { // Panasonic V-Log
        if (v < 0.181) return max(0.0, (v - 0.125) / 5.6);
        return max(0.0, pow(10.0, (v - 0.423) / 0.2415) - 0.0087);
    }
    if (fmt == 10) { // Fujifilm F-Log
        if (v < 0.100583) return max(0.0, (v - 0.092864) / 8.799461);
        return max(0.0, (pow(10.0, (v - 0.384316) / 0.245281) - 0.006497) / 0.993503);
    }
    if (fmt == 11) { // Rec.709 / BT.709 Standard Gamma 2.4
        return pow(v, 2.4);
    }
    return v;
}

vec3 getFalseColor(float ev) {
    if (ev >= 5.0) return vec3(1.0, 1.0, 1.0);
    if (ev >= 3.0) return vec3(0.902, 0.0, 0.0);
    if (ev >= 1.5) return vec3(1.0, 0.647, 0.0);
    if (ev >= 0.5) return vec3(0.950, 0.550, 0.650);
    if (ev >= -0.5) return vec3(0.200, 0.800, 0.200);
    if (ev >= -1.5) return vec3(0.200, 0.700, 0.900);
    if (ev >= -3.0) return vec3(0.100, 0.300, 0.800);
    if (ev >= -5.0) return vec3(0.400, 0.100, 0.500);
    return vec3(0.0, 0.0, 0.0);
}

void main() {
    vec2 flipped_uv = vec2(v_texCoord.x, 1.0 - v_texCoord.y);
    vec4 color = texture(u_image, flipped_uv);
    vec3 cdl = color.rgb;

    if (u_bypass == 0 && u_viewMode != 1) {
        // 1. White Balance
        if (u_temperature != 0.0 || u_tint != 0.0) {
            cdl.r *= (1.0 + u_temperature * 0.4 + u_tint * 0.2);
            cdl.g *= (1.0 - u_tint * 0.4);
            cdl.b *= (1.0 - u_temperature * 0.4 + u_tint * 0.2);
            cdl = clamp(cdl, 0.0, 1.0);
        }

        // 2. Exposure
        if (u_exposure != 0.0) {
            cdl *= pow(2.0, u_exposure);
        }

        // 3. Slope & Offset
        cdl = cdl * u_slope + u_offset;
        cdl = max(vec3(0.0), cdl);

        // 4. Contrast around Pivot
        if (u_contrast != 1.0) {
            cdl = (cdl - u_pivot) * u_contrast + u_pivot;
            cdl = max(vec3(0.0), cdl);
        }

        // 5. Power (Gamma)
        if (u_power.r != 1.0 && cdl.r > 0.0) cdl.r = pow(cdl.r, u_power.r);
        if (u_power.g != 1.0 && cdl.g > 0.0) cdl.g = pow(cdl.g, u_power.g);
        if (u_power.b != 1.0 && cdl.b > 0.0) cdl.b = pow(cdl.b, u_power.b);
        cdl = clamp(cdl, 0.0, 1.0);

        // 6. Highlights & Shadows
        float avgLuma = (cdl.r + cdl.g + cdl.b) * 0.33333333;
        if (u_shadows != 0.0) {
            float sToe = clamp(1.0 - avgLuma * 1.6, 0.0, 1.0);
            float sCurve = sToe * sToe * (3.0 - 2.0 * sToe);
            cdl += u_shadows * 0.45 * sCurve * (1.0 - cdl * 0.4);
            cdl = max(vec3(0.0), cdl);
        }
        if (u_highlights != 0.0) {
            float hShoulder = clamp((avgLuma - 0.35) * 1.54, 0.0, 1.0);
            float hCurve = hShoulder * hShoulder * (3.0 - 2.0 * hShoulder);
            cdl -= u_highlights * 0.45 * hCurve * cdl;
            cdl = clamp(cdl, 0.0, 1.0);
        }

        // 7. Saturation
        if (u_saturation != 1.0 && u_viewMode != 2) {
            float lumaVal = 0.2126 * cdl.r + 0.7152 * cdl.g + 0.0722 * cdl.b;
            cdl = clamp(lumaVal + u_saturation * (cdl - lumaVal), 0.0, 1.0);
        }

        // 7.5 RGB & Master Color Curves Layer
        if (u_curveEnabled == 1 && u_viewMode != 1 && u_viewMode != 2) {
            vec3 curved;
            curved.r = texture(u_curveTexture, vec2(cdl.r, 0.5)).r;
            curved.g = texture(u_curveTexture, vec2(cdl.g, 0.5)).g;
            curved.b = texture(u_curveTexture, vec2(cdl.b, 0.5)).b;
            curved.r = texture(u_curveTexture, vec2(curved.r, 0.5)).a;
            curved.g = texture(u_curveTexture, vec2(curved.g, 0.5)).a;
            curved.b = texture(u_curveTexture, vec2(curved.b, 0.5)).a;
            cdl = clamp(curved, 0.0, 1.0);
        }

        // 8. Native Hardware 3D LUT (Zero-cost Hardware Trilinear Sampling in Silicon)
        if (u_lutEnabled == 1 && u_viewMode != 1 && u_viewMode != 2) {
            vec3 lutCol = texture(u_lut3D, cdl).rgb;
            cdl = mix(cdl, lutCol, u_lutMix);
            cdl = clamp(cdl, 0.0, 1.0);
        }
    }

    float luma = 0.2126 * cdl.r + 0.7152 * cdl.g + 0.0722 * cdl.b;

    if (u_viewMode == 2) {
        float lin = decodeLog(luma, u_logFormat);
        float ev = (lin <= 0.00001) ? -12.0 : (log2(lin / 0.18));
        vec3 fc = getFalseColor(ev);
        fragColor = vec4(fc, 1.0);
    } else if (u_viewMode == 3) {
        if (luma >= u_zebraMin && luma <= u_zebraMax && luma > 0.02) {
            float stripe = sin((gl_FragCoord.x + gl_FragCoord.y) * 0.45);
            fragColor = (stripe > 0.0) ? vec4(1.0, 1.0, 1.0, 1.0) : vec4(0.0, 0.0, 0.0, 1.0);
        } else {
            fragColor = vec4(cdl * 0.85, 1.0);
        }
    } else if (u_viewMode == 4) {
        fragColor = vec4(cdl.b, cdl.b, cdl.b, 1.0);
    } else if (u_viewMode == 5) {
        fragColor = vec4(luma, luma, luma, 1.0);
    } else {
        fragColor = vec4(cdl, 1.0);
    }
}
`;
