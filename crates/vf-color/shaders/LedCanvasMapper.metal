#include <metal_stdlib>
using namespace metal;

struct LedMappingUniforms {
    uint inputWidth;
    uint inputHeight;
    uint ledWidth;
    uint ledHeight;
    uint offsetX;
    uint offsetY;
    uint scaleMode; // 0 = Fit/Letterbox, 1 = Fill/Crop, 2 = Pixel-to-Pixel 1:1, 3 = Custom Scale
};

kernel void mapToLedVideotron(
    texture2d<float, access::sample> programTexture  [[texture(0)]], // PGM video feed (e.g. 1080p / 4K)
    texture2d<float, access::write>  ledCanvasOutput [[texture(1)]], // Target output (e.g. 1536x768 NovaStar)
    sampler                          linearSampler   [[sampler(0)]],
    constant LedMappingUniforms     &params          [[buffer(0)]],
    uint2                            gid             [[thread_position_in_grid]]
) {
    if (gid.x >= params.ledWidth || gid.y >= params.ledHeight) {
        return;
    }

    float2 uv;

    if (params.scaleMode == 2) {
        // 1:1 Pixel Mapping with Offset
        int srcX = int(gid.x) - int(params.offsetX);
        int srcY = int(gid.y) - int(params.offsetY);
        if (srcX < 0 || srcX >= int(params.inputWidth) || srcY < 0 || srcY >= int(params.inputHeight)) {
            ledCanvasOutput.write(float4(0.0, 0.0, 0.0, 1.0), gid);
            return;
        }
        uv = float2((float(srcX) + 0.5) / float(params.inputWidth), (float(srcY) + 0.5) / float(params.inputHeight));
    } else {
        // Uniform Fit or Fill
        float ledAspect = float(params.ledWidth) / float(params.ledHeight);
        float inAspect = float(params.inputWidth) / float(params.inputHeight);

        float2 normPos = float2(float(gid.x) / float(params.ledWidth), float(gid.y) / float(params.ledHeight));

        if (params.scaleMode == 0) {
            // Fit (Letterbox / Pillarbox)
            if (ledAspect > inAspect) {
                float visibleWidthNorm = inAspect / ledAspect;
                float padX = (1.0 - visibleWidthNorm) * 0.5;
                if (normPos.x < padX || normPos.x > (1.0 - padX)) {
                    ledCanvasOutput.write(float4(0.0, 0.0, 0.0, 1.0), gid);
                    return;
                }
                uv = float2((normPos.x - padX) / visibleWidthNorm, normPos.y);
            } else {
                float visibleHeightNorm = ledAspect / inAspect;
                float padY = (1.0 - visibleHeightNorm) * 0.5;
                if (normPos.y < padY || normPos.y > (1.0 - padY)) {
                    ledCanvasOutput.write(float4(0.0, 0.0, 0.0, 1.0), gid);
                    return;
                }
                uv = float2(normPos.x, (normPos.y - padY) / visibleHeightNorm);
            }
        } else {
            // Fill (Center Crop)
            if (ledAspect > inAspect) {
                float cropHeight = inAspect / ledAspect;
                float offset = (1.0 - cropHeight) * 0.5;
                uv = float2(normPos.x, normPos.y * cropHeight + offset);
            } else {
                float cropWidth = ledAspect / inAspect;
                float offset = (1.0 - cropWidth) * 0.5;
                uv = float2(normPos.x * cropWidth + offset, normPos.y);
            }
        }
    }

    float4 color = programTexture.sample(linearSampler, uv);
    ledCanvasOutput.write(color, gid);
}
