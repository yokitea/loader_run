#import <Metal/Metal.h>
#import <Foundation/Foundation.h>
#include "metal_color_grader.h"
#include <iostream>
#include <vector>
#include <cmath>
#include <mutex>

static const char* kMetalShaderSource = R"(
#include <metal_stdlib>
using namespace metal;

struct MetalUniforms {
    int view_mode;       // 0=lut1, 1=log, 2=false_color, 3=zebra, 4=blue_only, 5=mono
    int bypass;          // 0 or 1
    int zebra_mode;      // 0=highlights, 1=skin, 2=gray
    int log_format_idx;  // 0=LogC3, 1=LogC4, 2=Log3G10, 3=S-Log3, 4=BMD Gen5, etc.
    float highlights;
    float shadows;
    float saturation;
    float lut_mix;
    int has_lut;         // 0 or 1
    int no_flip;         // 0=RGBA, 1=BGRA
    float exposure;      // EV offset for False Color zone shift
};

// ─── Mathematical Assists & Log Helpers ────────────────────────────────────

static inline float DecodeLogLuma(float v, int fmt) {
    v = clamp(v, 0.0f, 1.0f);
    if (fmt == 0) { // ARRI LogC3
        if (v < 0.1496582f) return max(0.0f, (v - 0.0928f) / 5.555556f);
        return max(0.0f, (pow(10.0f, (v - 0.385537f) / 0.247190f) - 0.052272f) / 5.555556f);
    }
    if (fmt == 1) { // ARRI LogC4
        float a = (262144.0f - 16.0f) / 117.45f;
        float b = 928.0f / 1023.0f;
        float c = 95.0f / 1023.0f;
        float lin = (pow(2.0f, (v - c) / b * 14.0f) - 0.015625f) / (a * 0.015625f);
        return max(0.0f, lin * (0.18f / 0.695612f));
    }
    if (fmt == 2) { // RED Log3G10
        if (v < 0.0f) return max(0.0f, (v / 15.1927f) - 0.01f);
        return max(0.0f, (pow(10.0f, v / 0.224282f) - 1.0f) / 155.975327f - 0.01f);
    }
    if (fmt == 3) { // Sony S-Log3
        if (v >= 0.16736f) return max(0.0f, pow(10.0f, (v - 0.410557f) / 0.25562f) * 0.18f - 0.01f);
        return max(0.0f, (v - 0.09286f) * 0.01f / (0.16736f - 0.09286f));
    }
    if (fmt == 4) { // BMD Gen5
        if (v < 0.13388f) return max(0.0f, (v - 0.005494f) / 0.086928f);
        return max(0.0f, exp((v - 0.6300586f) * 8.2836059f));
    }
    if (fmt == 5 || fmt == 6) { // Canon C-Log2 / C-Log3
        if (v < 0.09286f) return max(0.0f, -(pow(10.0f, (0.09286f - v) / 0.24136f)) * 0.135529f + 0.135529f);
        return max(0.0f, (pow(10.0f, (v - 0.24136f)) * 0.135529f - 0.135529f));
    }
    if (fmt == 7) { // DJI D-Log
        if (v <= 0.14f) return max(0.0f, (v - 0.0929f) / 6.025f);
        return max(0.0f, (pow(10.0f, (v - 0.398f) / 0.261f) - 0.0054f) / 0.9946f);
    }
    if (fmt == 8) { // DJI D-Log M
        if (v < 0.08f) return max(0.0f, v / 1.5f);
        return max(0.0f, pow(max(0.0f, (v - 0.06f) / 0.94f), 2.4f));
    }
    if (fmt == 9) { // Panasonic V-Log
        if (v < 0.181f) return max(0.0f, (v - 0.125f) / 5.6f);
        return max(0.0f, pow(10.0f, (v - 0.423f) / 0.2415f) - 0.0087f);
    }
    if (fmt == 10) { // Fujifilm F-Log
        if (v < 0.100583f) return max(0.0f, (v - 0.092864f) / 8.799461f);
        return max(0.0f, (pow(10.0f, (v - 0.384316f) / 0.245281f) - 0.006497f) / 0.993503f);
    }
    if (fmt == 11) { // Rec.709 / BT.709 Standard Gamma 2.4 (Proxy Playback)
        return pow(v, 2.4f);
    }
    return v;
}

static inline float3 GetFalseColorRGB(float ev) {
    // 15-Zone EL Zone Standard (Ed Lachman, ASC) — matches WebGL shader and CPU pipeline exactly
    if      (ev >= 6.0f)   return float3(1.000f, 1.000f, 1.000f); // Zone 15: Clip White
    else if (ev >= 4.5f)   return float3(1.000f, 0.160f, 0.000f); // Zone 14: Hot Red
    else if (ev >= 3.5f)   return float3(1.000f, 0.500f, 0.000f); // Zone 13: Warning Orange
    else if (ev >= 2.5f)   return float3(1.000f, 0.840f, 0.000f); // Zone 12: Bright Yellow
    else if (ev >= 1.5f)   return float3(0.900f, 0.900f, 0.000f); // Zone 11: Yellow-Green
    else if (ev >= 0.5f)   return float3(0.100f, 0.800f, 0.000f); // Zone 10: Green (1 stop above 18% gray)
    else if (ev >= -0.25f) return float3(0.000f, 0.520f, 0.000f); // Zone  9: Dark Green (18% Gray band)
    else if (ev >= -0.75f) return float3(0.200f, 0.800f, 0.200f); // Zone  8: Middle Green (18% Gray center)
    else if (ev >= -1.5f)  return float3(0.000f, 0.700f, 0.900f); // Zone  7: Cyan (1 stop below gray)
    else if (ev >= -2.5f)  return float3(0.000f, 0.400f, 0.900f); // Zone  6: Mid Blue
    else if (ev >= -3.5f)  return float3(0.000f, 0.100f, 0.700f); // Zone  5: Dark Blue
    else if (ev >= -4.5f)  return float3(0.600f, 0.000f, 0.700f); // Zone  4: Purple
    else if (ev >= -5.5f)  return float3(0.900f, 0.000f, 0.200f); // Zone  3: Magenta
    else if (ev >= -6.0f)  return float3(0.100f, 0.100f, 0.100f); // Zone  2: Near Black
    else                   return float3(0.000f, 0.000f, 0.000f); // Zone  1: Clip Black
}

kernel void metal_color_grade_kernel(texture2d<float, access::read> inTex [[texture(0)]],
                                     texture2d<float, access::write> outTex [[texture(1)]],
                                     texture3d<float, access::sample> lutTex [[texture(2)]],
                                     sampler lutSampler [[sampler(0)]],
                                     constant MetalUniforms& u [[buffer(0)]],
                                     constant float* lut1d_r [[buffer(1)]],
                                     constant float* lut1d_g [[buffer(2)]],
                                     constant float* lut1d_b [[buffer(3)]],
                                     uint2 gid [[thread_position_in_grid]]) {
    if (gid.x >= inTex.get_width() || gid.y >= inTex.get_height()) return;

    uint2 inCoord = u.no_flip ? gid : uint2(gid.x, inTex.get_height() - 1 - gid.y);
    float4 inCol = inTex.read(inCoord);

    // Interpret raw bytes based on no_flip (BGRA vs RGBA)
    float r_raw, g_raw, b_raw;
    if (u.no_flip) {
        b_raw = inCol.r;
        g_raw = inCol.g;
        r_raw = inCol.b;
    } else {
        r_raw = inCol.r;
        g_raw = inCol.g;
        b_raw = inCol.b;
    }

    // Output is ALWAYS BGRA for Blackmagic DeckLink SDI hardware!
    // Out format: .r = Blue, .g = Green, .b = Red, .a = Alpha

    // If WebGL Push Stream (!no_flip) or pure log view:
    // WebGL canvas has already applied CDL, 3D LUT, and View Assists in GPU shaders.
    // Direct passthrough to DeckLink SDI BGRA without double-grading:
    if (!u.no_flip || u.view_mode == 1) {
        outTex.write(float4(b_raw, g_raw, r_raw, 1.0f), gid);
        return;
    }

    float r, g, b;

    if (u.bypass) {
        r = r_raw;
        g = g_raw;
        b = b_raw;
    } else {
        // 1. 1D Primary ASC CDL / Exposure / WB / Curves via hardware buffer LUT
        int idx_r = clamp(int(r_raw * 255.0f + 0.5f), 0, 255);
        int idx_g = clamp(int(g_raw * 255.0f + 0.5f), 0, 255);
        int idx_b = clamp(int(b_raw * 255.0f + 0.5f), 0, 255);

        r = lut1d_r[idx_r];
        g = lut1d_g[idx_g];
        b = lut1d_b[idx_b];

        // 2. Highlights & Shadows Rolloff
        if (u.highlights != 0.0f || u.shadows != 0.0f) {
            float avgLuma = (r + g + b) * 0.33333333f;
            if (u.shadows != 0.0f) {
                float sToe = clamp(1.0f - avgLuma * 1.6f, 0.0f, 1.0f);
                float sCurve = sToe * sToe * (3.0f - 2.0f * sToe);
                float sAdj = u.shadows * 0.45f * sCurve;
                r += sAdj * (1.0f - r * 0.4f);
                g += sAdj * (1.0f - g * 0.4f);
                b += sAdj * (1.0f - b * 0.4f);
            }
            if (u.highlights != 0.0f) {
                float hShoulder = clamp((avgLuma - 0.35f) * 1.54f, 0.0f, 1.0f);
                float hCurve = hShoulder * hShoulder * (3.0f - 2.0f * hShoulder);
                float hAdj = u.highlights * 0.45f * hCurve;
                r -= hAdj * r;
                g -= hAdj * g;
                b -= hAdj * b;
            }
            r = clamp(r, 0.0f, 1.0f);
            g = clamp(g, 0.0f, 1.0f);
            b = clamp(b, 0.0f, 1.0f);
        }

        // 3. Saturation (Rec.709 Luma)
        if (u.saturation != 1.0f && u.view_mode != 2) {
            float luma = 0.2126f * r + 0.7152f * g + 0.0722f * b;
            r = clamp(luma + u.saturation * (r - luma), 0.0f, 1.0f);
            g = clamp(luma + u.saturation * (g - luma), 0.0f, 1.0f);
            b = clamp(luma + u.saturation * (b - luma), 0.0f, 1.0f);
        }

        // 4. 3D LUT Hardware Trilinear Interpolation
        if (u.has_lut && u.view_mode != 2) {
            float3 lutIn = clamp(float3(r, g, b), 0.0f, 1.0f);
            float3 lutOut = lutTex.sample(lutSampler, lutIn).rgb;
            r = mix(r, lutOut.r, u.lut_mix);
            g = mix(g, lutOut.g, u.lut_mix);
            b = mix(b, lutOut.b, u.lut_mix);
        }
    }

    // 5. Assists (False Color, Zebra, Blue Only, Mono) - active regardless of bypass (on graded or raw)
    if (u.view_mode == 2) { // false_color
        // False color EV must be computed from raw camera log values (before CDL grading).
        // DecodeLogLuma expects log-space input (0.0–1.0 camera code value).
        float luma_raw = 0.2126f * r_raw + 0.7152f * g_raw + 0.0722f * b_raw;
        float lin = DecodeLogLuma(luma_raw, u.log_format_idx);
        float ev = (lin <= 0.00001f) ? -12.0f : log2(max(0.000001f, lin * (1.0f / 0.18f)));
        ev += u.exposure; // Exposure slider shifts zone boundaries
        float3 fc = GetFalseColorRGB(ev);
        r = fc.r; g = fc.g; b = fc.b;
    } else if (u.view_mode == 3) { // zebra
        float luma = 0.2126f * r + 0.7152f * g + 0.0722f * b;
        float zMin = 0.95f, zMax = 1.05f;
        if (u.zebra_mode == 1) { // skin
            zMin = 0.68f; zMax = 0.76f;
        } else if (u.zebra_mode == 2) { // gray
            zMin = 0.38f; zMax = 0.44f;
        }
        bool is_masked = (luma >= zMin && luma <= zMax && luma > 0.02f);
        if (is_masked) {
            int diag = int(gid.x + gid.y) & 15;
            if (diag < 8) { r = 1.0f; g = 1.0f; b = 1.0f; }
            else         { r = 0.0f; g = 0.0f; b = 0.0f; }
        } else {
            r *= 0.85f;
            g *= 0.85f;
            b *= 0.85f;
        }
    } else if (u.view_mode == 4) { // blue_only
        r = b; g = b;
    } else if (u.view_mode == 5) { // mono
        float luma = 0.2126f * r + 0.7152f * g + 0.0722f * b;
        r = luma; g = luma; b = luma;
    }

    // Write BGRA for DeckLink hardware playout (Red in .b, Blue in .r)
    outTex.write(float4(clamp(b, 0.0f, 1.0f), clamp(g, 0.0f, 1.0f), clamp(r, 0.0f, 1.0f), 1.0f), gid);
}
)";

struct MetalColorGrader::Impl {
    id<MTLDevice> device = nil;
    id<MTLCommandQueue> commandQueue = nil;
    id<MTLComputePipelineState> pso = nil;
    id<MTLSamplerState> sampler = nil;

    id<MTLTexture> inTexture = nil;
    id<MTLTexture> outTexture = nil;
    id<MTLTexture> lutTexture = nil;

    id<MTLBuffer> uniformBuffer = nil;
    id<MTLBuffer> lut1d_r = nil;
    id<MTLBuffer> lut1d_g = nil;
    id<MTLBuffer> lut1d_b = nil;
    id<MTLBuffer> readbackBuffer = nil;

    int curWidth = 0;
    int curHeight = 0;
    int curLutSize = 0;
    std::string deviceName = "";
    bool initialized = false;
    std::mutex mtlMutex;

    struct ShaderUniforms {
        int view_mode;
        int bypass;
        int zebra_mode;
        int log_format_idx;
        float highlights;
        float shadows;
        float saturation;
        float lut_mix;
        int has_lut;
        int no_flip;
        float exposure;
    };
};

MetalColorGrader::MetalColorGrader() : pImpl(new Impl()) {}

MetalColorGrader::~MetalColorGrader() {
    delete pImpl;
}

bool MetalColorGrader::isAvailable() const {
    return pImpl && pImpl->initialized;
}

const char* MetalColorGrader::getDeviceName() const {
    return pImpl ? pImpl->deviceName.c_str() : "None";
}

bool MetalColorGrader::init(int width, int height) {
    @autoreleasepool {
        id<MTLDevice> dev = MTLCreateSystemDefaultDevice();
        if (!dev) {
            NSArray<id<MTLDevice>>* devices = MTLCopyAllDevices();
            if (devices && [devices count] > 0) dev = [devices firstObject];
        }
        if (!dev) {
            std::cerr << "[MetalColorGrader] No Metal GPU device detected" << std::endl;
            return false;
        }

        pImpl->device = dev;
        pImpl->deviceName = [[dev name] UTF8String];
        pImpl->commandQueue = [dev newCommandQueue];

        NSError* error = nil;
        NSString* src = [NSString stringWithUTF8String:kMetalShaderSource];
        id<MTLLibrary> lib = [dev newLibraryWithSource:src options:nil error:&error];
        if (!lib) {
            std::cerr << "[MetalColorGrader] Shader compilation failed: " << [[error localizedDescription] UTF8String] << std::endl;
            return false;
        }

        id<MTLFunction> fn = [lib newFunctionWithName:@"metal_color_grade_kernel"];
        pImpl->pso = [dev newComputePipelineStateWithFunction:fn error:&error];
        if (!pImpl->pso) {
            std::cerr << "[MetalColorGrader] Pipeline creation failed: " << [[error localizedDescription] UTF8String] << std::endl;
            return false;
        }

        // Create linear trilinear sampler for 3D LUT
        MTLSamplerDescriptor* sDesc = [MTLSamplerDescriptor new];
        sDesc.minFilter = MTLSamplerMinMagFilterLinear;
        sDesc.magFilter = MTLSamplerMinMagFilterLinear;
        sDesc.sAddressMode = MTLSamplerAddressModeClampToEdge;
        sDesc.tAddressMode = MTLSamplerAddressModeClampToEdge;
        sDesc.rAddressMode = MTLSamplerAddressModeClampToEdge;
        pImpl->sampler = [dev newSamplerStateWithDescriptor:sDesc];

        // Allocate textures
        pImpl->curWidth = width;
        pImpl->curHeight = height;

        MTLTextureDescriptor* inDesc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
                                                                                          width:width
                                                                                         height:height
                                                                                      mipmapped:NO];
        inDesc.usage = MTLTextureUsageShaderRead;
        pImpl->inTexture = [dev newTextureWithDescriptor:inDesc];

        MTLTextureDescriptor* outDesc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
                                                                                           width:width
                                                                                          height:height
                                                                                       mipmapped:NO];
        outDesc.usage = MTLTextureUsageShaderWrite;
        pImpl->outTexture = [dev newTextureWithDescriptor:outDesc];

        // Allocate Uniform & 1D LUT Buffers & Readback Buffer
        pImpl->uniformBuffer = [dev newBufferWithLength:sizeof(Impl::ShaderUniforms) options:MTLResourceStorageModeShared];
        pImpl->lut1d_r = [dev newBufferWithLength:256 * sizeof(float) options:MTLResourceStorageModeShared];
        pImpl->lut1d_g = [dev newBufferWithLength:256 * sizeof(float) options:MTLResourceStorageModeShared];
        pImpl->lut1d_b = [dev newBufferWithLength:256 * sizeof(float) options:MTLResourceStorageModeShared];
        pImpl->readbackBuffer = [dev newBufferWithLength:width * height * 4 options:MTLResourceStorageModeShared];

        // Default 2x2x2 Identity 3D LUT
        updateLut(nullptr, 0);

        pImpl->initialized = true;
        std::cerr << "[MetalColorGrader] INITIALIZED on GPU: " << pImpl->deviceName << " (" << width << "x" << height << ")" << std::endl;
        return true;
    }
}

void MetalColorGrader::updateLut(const float* lutData, int lutSize) {
    if (!pImpl || !pImpl->device) return;
    @autoreleasepool {
        int size = (lutData && lutSize >= 2) ? lutSize : 2;
        MTLTextureDescriptor* desc = [MTLTextureDescriptor new];
        desc.textureType = MTLTextureType3D;
        desc.pixelFormat = MTLPixelFormatRGBA32Float;
        desc.width = size;
        desc.height = size;
        desc.depth = size;
        desc.usage = MTLTextureUsageShaderRead;

        id<MTLTexture> newLut = [pImpl->device newTextureWithDescriptor:desc];
        std::vector<float> rgbaTable(size * size * size * 4);

        if (lutData && lutSize >= 2) {
            for (int i = 0; i < size * size * size; ++i) {
                rgbaTable[i * 4 + 0] = lutData[i * 3 + 0];
                rgbaTable[i * 4 + 1] = lutData[i * 3 + 1];
                rgbaTable[i * 4 + 2] = lutData[i * 3 + 2];
                rgbaTable[i * 4 + 3] = 1.0f;
            }
        } else {
            // Identity LUT for size=2
            for (int b = 0; b < 2; ++b) {
                for (int g = 0; g < 2; ++g) {
                    for (int r = 0; r < 2; ++r) {
                        int idx = (b * 4 + g * 2 + r) * 4;
                        rgbaTable[idx + 0] = (float)r;
                        rgbaTable[idx + 1] = (float)g;
                        rgbaTable[idx + 2] = (float)b;
                        rgbaTable[idx + 3] = 1.0f;
                    }
                }
            }
        }

        [newLut replaceRegion:MTLRegionMake3D(0, 0, 0, size, size, size)
                  mipmapLevel:0
                        slice:0
                    withBytes:rgbaTable.data()
                  bytesPerRow:size * 4 * sizeof(float)
                bytesPerImage:size * size * 4 * sizeof(float)];

        {
            std::lock_guard<std::mutex> lock(pImpl->mtlMutex);
            pImpl->lutTexture = newLut;
            pImpl->curLutSize = size;
        }
    }
}

bool MetalColorGrader::render(const uint8_t* srcBgra, uint8_t* dstBgra, int width, int height, bool noFlip, const MetalColorParams& params) {
    if (!pImpl || !pImpl->initialized || !srcBgra || !dstBgra) return false;

    std::lock_guard<std::mutex> lock(pImpl->mtlMutex);
    @autoreleasepool {
        // Reallocate textures if dimensions change
        if (width != pImpl->curWidth || height != pImpl->curHeight) {
            MTLTextureDescriptor* inDesc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
                                                                                              width:width
                                                                                             height:height
                                                                                          mipmapped:NO];
            inDesc.usage = MTLTextureUsageShaderRead;
            pImpl->inTexture = [pImpl->device newTextureWithDescriptor:inDesc];

            MTLTextureDescriptor* outDesc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
                                                                                               width:width
                                                                                              height:height
                                                                                           mipmapped:NO];
            outDesc.usage = MTLTextureUsageShaderWrite;
            pImpl->outTexture = [pImpl->device newTextureWithDescriptor:outDesc];
            pImpl->readbackBuffer = [pImpl->device newBufferWithLength:width * height * 4 options:MTLResourceStorageModeShared];

            pImpl->curWidth = width;
            pImpl->curHeight = height;
        }

        // Upload source frame to GPU
        [pImpl->inTexture replaceRegion:MTLRegionMake2D(0, 0, width, height)
                            mipmapLevel:0
                              withBytes:srcBgra
                            bytesPerRow:width * 4];

        // Populate uniforms
        Impl::ShaderUniforms u;
        u.view_mode = params.view_mode;
        u.bypass = params.bypass ? 1 : 0;
        u.zebra_mode = params.zebra_mode;
        u.log_format_idx = params.log_format_idx;
        u.highlights = params.highlights;
        u.shadows = params.shadows;
        u.saturation = params.saturation;
        u.lut_mix = params.lut_mix;
        u.has_lut = params.has_lut ? 1 : 0;
        u.no_flip = noFlip ? 1 : 0;
        u.exposure = params.exposure;

        memcpy([pImpl->uniformBuffer contents], &u, sizeof(u));
        memcpy([pImpl->lut1d_r contents], params.primary_lut_r, 256 * sizeof(float));
        memcpy([pImpl->lut1d_g contents], params.primary_lut_g, 256 * sizeof(float));
        memcpy([pImpl->lut1d_b contents], params.primary_lut_b, 256 * sizeof(float));

        // Dispatch compute kernel
        id<MTLCommandBuffer> cb = [pImpl->commandQueue commandBuffer];
        id<MTLComputeCommandEncoder> enc = [cb computeCommandEncoder];
        [enc setComputePipelineState:pImpl->pso];
        [enc setTexture:pImpl->inTexture atIndex:0];
        [enc setTexture:pImpl->outTexture atIndex:1];
        [enc setTexture:pImpl->lutTexture atIndex:2];
        [enc setSamplerState:pImpl->sampler atIndex:0];
        [enc setBuffer:pImpl->uniformBuffer offset:0 atIndex:0];
        [enc setBuffer:pImpl->lut1d_r offset:0 atIndex:1];
        [enc setBuffer:pImpl->lut1d_g offset:0 atIndex:2];
        [enc setBuffer:pImpl->lut1d_b offset:0 atIndex:3];

        MTLSize tgSize = MTLSizeMake(16, 16, 1);
        MTLSize gridSize = MTLSizeMake((width + 15) / 16, (height + 15) / 16, 1);
        [enc dispatchThreadgroups:gridSize threadsPerThreadgroup:tgSize];
        [enc endEncoding];

        // Blit readback from private GPU texture to shared host memory buffer
        id<MTLBlitCommandEncoder> blit = [cb blitCommandEncoder];
        [blit copyFromTexture:pImpl->outTexture
                  sourceSlice:0
                  sourceLevel:0
                 sourceOrigin:MTLOriginMake(0, 0, 0)
                   sourceSize:MTLSizeMake(width, height, 1)
                     toBuffer:pImpl->readbackBuffer
            destinationOffset:0
        destinationBytesPerRow:width * 4
        destinationBytesPerImage:width * height * 4];
        [blit endEncoding];

        [cb commit];
        [cb waitUntilCompleted];

        if (cb.status == MTLCommandBufferStatusError) {
            std::cerr << "[MetalColorGrader] Command buffer execution failed: "
                      << (cb.error ? [[cb.error localizedDescription] UTF8String] : "Unknown error")
                      << std::endl;
            return false;
        }

        // Copy directly into Blackmagic DeckLink hardware frame buffer
        memcpy(dstBgra, [pImpl->readbackBuffer contents], width * height * 4);

        return true;
    }
}
