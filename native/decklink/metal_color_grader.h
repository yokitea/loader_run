#pragma once

#include <cstdint>
#include <string>
#include <vector>

struct MetalColorParams {
    int view_mode = 0;       // 0=lut1, 1=log, 2=false_color, 3=zebra, 4=blue_only, 5=mono
    bool bypass = false;
    int zebra_mode = 0;      // 0=highlights, 1=skin, 2=gray
    int log_format_idx = 3;  // 0=LogC3, 1=LogC4, 2=Log3G10, 3=S-Log3, 4=BMD Gen5, etc.
    float highlights = 0.0f;
    float shadows = 0.0f;
    float saturation = 1.0f;
    float lut_mix = 1.0f;
    bool has_lut = false;
    float exposure = 0.0f;   // EV offset applied to False Color zone thresholds
    float primary_lut_r[256];
    float primary_lut_g[256];
    float primary_lut_b[256];
};

class MetalColorGrader {
public:
    MetalColorGrader();
    ~MetalColorGrader();

    bool init(int width, int height);
    bool isAvailable() const;
    const char* getDeviceName() const;

    void updateLut(const float* lutData, int lutSize);
    bool render(const uint8_t* srcBgra, uint8_t* dstBgra, int width, int height, bool noFlip, const MetalColorParams& params);

private:
    struct Impl;
    Impl* pImpl;
};
