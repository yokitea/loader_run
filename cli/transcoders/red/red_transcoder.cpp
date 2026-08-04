#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "R3DSDK.h"

using namespace R3DSDK;

// The R3D SDK requires that the output buffer is 16-byte aligned
unsigned char * AlignedMalloc(size_t & sizeNeeded)
{
	unsigned char * buffer = (unsigned char *)malloc(sizeNeeded + 15U);
	if (!buffer) return NULL;
	sizeNeeded = 0U;
	uintptr_t ptr = (uintptr_t)buffer;
	if ((ptr % 16U) == 0U) return buffer;
	sizeNeeded = 16U - (ptr % 16U);
	return buffer + sizeNeeded;
}

void printUsage() {
    fprintf(stderr, "Usage:\n");
    fprintf(stderr, "  red_transcoder --info <file.r3d>\n");
    fprintf(stderr, "  red_transcoder --decode <file.r3d> [--res full|half|quarter|eighth] [--cst]\n");
}

int main(int argc, char * argv[])
{
    if (argc < 3) {
        printUsage();
        return -1;
    }

    bool isInfo = (strcmp(argv[1], "--info") == 0);
    bool isDecode = (strcmp(argv[1], "--decode") == 0);

    if (!isInfo && !isDecode) {
        printUsage();
        return -1;
    }

    const char* filename = nullptr;
    const char* libpath = ".";
    VideoDecodeMode resMode = DECODE_HALF_RES_GOOD;
    size_t scale_divisor = 2;

    for (int i = 2; i < argc; ++i) {
        if (strcmp(argv[i], "--res") == 0 && i + 1 < argc) {
            const char* resStr = argv[++i];
            if (strcmp(resStr, "full") == 0) {
                resMode = DECODE_FULL_RES_PREMIUM;
                scale_divisor = 1;
            } else if (strcmp(resStr, "half") == 0) {
                resMode = DECODE_HALF_RES_GOOD;
                scale_divisor = 2;
            } else if (strcmp(resStr, "quarter") == 0) {
                resMode = DECODE_QUARTER_RES_GOOD;
                scale_divisor = 4;
            } else if (strcmp(resStr, "eighth") == 0) {
                resMode = DECODE_EIGHT_RES_GOOD;
                scale_divisor = 8;
            }
        } else if (strcmp(argv[i], "--libpath") == 0 && i + 1 < argc) {
            libpath = argv[++i];
        } else if (strcmp(argv[i], "--cst") == 0) {
            // Apply Color Space Transform
        } else if (filename == nullptr) {
            filename = argv[i];
        }
    }
    
    // Check again for --cst flag and --frame
    bool auto_cst = false;
    int target_frame = -1;
    for (int i = 2; i < argc; ++i) {
        if (strcmp(argv[i], "--cst") == 0) {
            auto_cst = true;
        } else if (strcmp(argv[i], "--frame") == 0 && i + 1 < argc) {
            target_frame = atoi(argv[i+1]);
        }
    }

    if (filename == nullptr) {
        printUsage();
        return -1;
    }

    // Initialize the R3DSDK with appropriate OS acceleration
#ifdef _WIN32
    unsigned int initOption = 0x00; // Use CPU by default on Windows to avoid CUDA/OpenCL crashes if drivers missing
#elif __APPLE__
    unsigned int initOption = 0x08; // Metal on Mac
#else
    unsigned int initOption = 0x00;
#endif
    InitializeStatus status = InitializeSdk(libpath, initOption);
    if (status != ISInitializeOK) {
        fprintf(stderr, "Failed to initialize SDK at %s: %d\n", libpath, status);
        return 1;
    }
    
    // Load the clip
    Clip *clip = new Clip(filename);
    if (clip->Status() != LSClipLoaded) {
        fprintf(stderr, "Error loading %s\n", filename);
        delete clip;
        FinalizeSdk();
        return -1;
    }

    if (isInfo) {
        // Output JSON info
        size_t width = clip->Width();
        size_t height = clip->Height();
        float fps = clip->VideoAudioFramerate();
        size_t frameCount = clip->VideoFrameCount();

        printf("{\n");
        printf("  \"width\": %zu,\n", width);
        printf("  \"height\": %zu,\n", height);
        printf("  \"framerate\": %f,\n", fps);
        printf("  \"frame_count\": %zu\n", frameCount);
        printf("}\n");

        delete clip;
        FinalizeSdk();
        return 0;
    }

    if (isDecode) {
        size_t width = clip->Width() / scale_divisor;
        size_t height = clip->Height() / scale_divisor;
        size_t frameCount = clip->VideoFrameCount();

        // 3 channels (RGB) in 16-bit (2 bytes)
        size_t memNeeded = width * height * 3U * 2U;
        size_t adjusted = memNeeded;

        unsigned char * imgbuffer = AlignedMalloc(adjusted);
        if (imgbuffer == NULL) {
            fprintf(stderr, "Failed to allocate memory\n");
            delete clip;
            FinalizeSdk();
            return -1;
        }

        VideoDecodeJob job;
        job.OutputBufferSize = memNeeded;
        job.Mode = resMode;
        job.OutputBuffer = imgbuffer;
        job.PixelType = PixelType_16Bit_RGB_Interleaved;
        
        ImageProcessingSettings imgSettings;
        clip->GetDefaultImageProcessingSettings(imgSettings);
        
        // Force IPP2 for predictable color pipeline
        imgSettings.Version = ColorVersion3;

        if (auto_cst) {
            imgSettings.ImagePipelineMode = Full_Graded;
            imgSettings.ColorSpace = ImageColorRec709;
            imgSettings.GammaCurve = ImageGammaBT1886;
            imgSettings.OutputToneMap = ToneMap_Medium;
            imgSettings.HighlightRollOff = RollOff_Medium;
        } else {
            // Force LOG output for standard proxy pipeline
            imgSettings.ImagePipelineMode = Primary_Development_Only;
            imgSettings.ColorSpace = ImageColorREDWideGamutRGB;
            imgSettings.GammaCurve = ImageGammaLog3G10;
        }
        job.ImageProcessing = &imgSettings;

        // Write raw frames to stdout
        if (target_frame >= 0 && target_frame < frameCount) {
            // Decode only the target frame
            if (clip->DecodeVideoFrame(target_frame, job) == DSDecodeOK) {
                fwrite(imgbuffer, 1, memNeeded, stdout);
            } else {
                fprintf(stderr, "Decode failed at frame %d\n", target_frame);
            }
        } else {
            // Decode all frames
            for (size_t i = 0; i < frameCount; ++i) {
                if (clip->DecodeVideoFrame(i, job) != DSDecodeOK) {
                    fprintf(stderr, "Decode failed at frame %zu\n", i);
                    break;
                }
                fwrite(imgbuffer, 1, memNeeded, stdout);
            }
        }

        free(imgbuffer - adjusted);
        delete clip;
        FinalizeSdk();
        return 0;
    }

    return 0;
}
