#include <metal_stdlib>
using namespace metal;

// 16-byte aligned struct for ASC CDL parameters
struct CDLUniforms {
    packed_float3 slope;
    float pad1;
    packed_float3 offset;
    float pad2;
    packed_float3 power;
    float pad3;
    float saturation;
    float pad4[3];
};

// ASC CDL Formula: Out = ((In * Slope) + Offset) ^ Power
inline float3 applyCDL(float3 rgb, constant CDLUniforms &cdl) {
    float3 slope = float3(cdl.slope);
    float3 offset = float3(cdl.offset);
    float3 power = float3(cdl.power);

    // 1. Slope & Offset (clamped to non-negative)
    float3 graded = max(float3(0.0), rgb * slope + offset);

    // 2. Power
    graded = pow(graded, power);

    // 3. Saturation (Rec.709 Luma coefficients)
    float luma = dot(graded, float3(0.2126, 0.7152, 0.0722));
    graded = luma + cdl.saturation * (graded - luma);

    return graded;
}

// Main Compute Kernel: 3-Tier Look Stack (Scene Base -> Clip CDL -> 3D LUT)
kernel void processSceneAndClipGrade(
    texture2d<float, access::read>   sourceTexture   [[texture(0)]], // Source RAW/YUV/RGBA
    texture2d<float, access::write>  outputTexture   [[texture(1)]], // Output to DeckLink / Viewport
    texture3d<float, access::sample> showLut3D       [[texture(2)]], // 33x33x33 / 65x65x65 3D LUT
    sampler                          lutSampler      [[sampler(0)]],
    constant CDLUniforms            &sceneCDL        [[buffer(0)]],  // Tier 1: Scene Base Grade
    constant CDLUniforms            &clipCDL         [[buffer(1)]],  // Tier 2: Shot Match CDL
    uint2                            gid             [[thread_position_in_grid]]
) {
    if (gid.x >= outputTexture.get_width() || gid.y >= outputTexture.get_height()) {
        return;
    }

    float4 srcColor = sourceTexture.read(gid);
    float3 rgb = srcColor.rgb;

    // --- Tier 1: Scene Base Grade ---
    rgb = applyCDL(rgb, sceneCDL);

    // --- Tier 2: Clip Level Shot Match ---
    rgb = applyCDL(rgb, clipCDL);

    // --- Tier 3: 3D Show LUT & Output Transform ---
    float3 lutCoord = clamp(rgb, 0.0, 1.0);
    float3 finalColor = showLut3D.sample(lutSampler, lutCoord).rgb;

    outputTexture.write(float4(finalColor, srcColor.a), gid);
}
