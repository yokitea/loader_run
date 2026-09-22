#include <iostream>
#include <string>
#include <chrono>
#include <thread>
#include <atomic>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#include <CoreFoundation/CoreFoundation.h>
#elif defined(_WIN32)
#include <windows.h>
#include <comutil.h>
#pragma comment(lib, "comsuppw.lib")
#else
// Linux: the Blackmagic RAW SDK uses plain C strings (see LinuxCOM.h)
#include <unistd.h>
#include <cstdlib>
#include <cstring>
#endif
#include "BlackmagicRawAPI.h"


#ifdef __APPLE__
    typedef StringRef StringRef;
    #define CREATE_STRING(x) CFStringCreateWithCString(NULL, x, kCFStringEncodingUTF8)
    #define RELEASE_STRING(x) if(x) RELEASE_STRING(x)
    #define GET_CSTRING(src, dst, size) CFStringGetCString(src, dst, size, kCFStringEncodingUTF8)
#elif defined(_WIN32)
    typedef BSTR StringRef;
    #define CREATE_STRING(x) _com_util::ConvertStringToBSTR(x)
    #define RELEASE_STRING(x) if(x) SysFreeString(x)
    #define GET_CSTRING(src, dst, size) { char* tmp = _com_util::ConvertBSTRToString(src); strncpy_s(dst, size, tmp, _TRUNCATE); delete[] tmp; }
#else
    typedef const char* StringRef;
    #define CREATE_STRING(x) (x)
    #define RELEASE_STRING(x) ((void)0)
    #define GET_CSTRING(src, dst, size) { strncpy((dst), (src), (size)-1); (dst)[(size)-1] = 0; }
#endif

#define VERIFY(condition) if (FAILED(condition)) { std::cerr << "Failed at " << __LINE__ << std::endl; return 1; }

static const BlackmagicRawResourceFormat s_resourceFormat = blackmagicRawResourceFormatRGBAU8;
static std::atomic<int> s_jobsInFlight{0};
static const int s_maxJobsInFlight = 1; // 1 to ensure ordered stdout piping

struct UserData {
    uint64_t frameIndex;
};

class CameraCodecCallback : public IBlackmagicRawCallback {
public:
    explicit CameraCodecCallback() = default;
    virtual ~CameraCodecCallback() = default;
    
    virtual void ReadComplete(IBlackmagicRawJob* readJob, HRESULT result, IBlackmagicRawFrame* frame) {
        UserData* userData = nullptr;
        if (FAILED(readJob->GetUserData((void**)&userData))) return;
        
        IBlackmagicRawJob* decodeJob = nullptr;
        if (result == S_OK) result = frame->SetResourceFormat(s_resourceFormat);
        if (result == S_OK) result = frame->CreateJobDecodeAndProcessFrame(nullptr, nullptr, &decodeJob);
        if (result == S_OK) result = decodeJob->SetUserData(userData);
        if (result == S_OK) result = decodeJob->Submit();
        
        if (result != S_OK) {
            if (decodeJob) decodeJob->Release();
            delete userData;
        }
        readJob->Release();
    }
    
    virtual void ProcessComplete(IBlackmagicRawJob* job, HRESULT result, IBlackmagicRawProcessedImage* processedImage) {
        UserData* userData = nullptr;
        if (FAILED(job->GetUserData((void**)&userData))) return;
        
        if (result == S_OK) {
            uint32_t width = 0, height = 0, sizeBytes = 0;
            void* imageData = nullptr;
            
            processedImage->GetWidth(&width);
            processedImage->GetHeight(&height);
            processedImage->GetResourceSizeBytes(&sizeBytes);
            processedImage->GetResource(&imageData);
            
            if (imageData && sizeBytes > 0) {
                // Write directly to stdout
                std::cout.write(reinterpret_cast<const char*>(imageData), sizeBytes);
                std::cout.flush();
            }
        }
        
        delete userData;
        job->Release();
        --s_jobsInFlight;
    }
    
    virtual void DecodeComplete(IBlackmagicRawJob*, HRESULT) {}
    virtual void TrimProgress(IBlackmagicRawJob*, float) {}
    virtual void TrimComplete(IBlackmagicRawJob*, HRESULT) {}
    virtual void SidecarMetadataParseWarning(IBlackmagicRawClip*, StringRef, uint32_t, StringRef) {}
    virtual void SidecarMetadataParseError(IBlackmagicRawClip*, StringRef, uint32_t, StringRef) {}
    virtual void PreparePipelineComplete(void*, HRESULT) {}
    
    virtual HRESULT STDMETHODCALLTYPE QueryInterface(REFIID, LPVOID*) { return E_NOTIMPL; }
    virtual ULONG STDMETHODCALLTYPE AddRef(void) { return 0; }
    virtual ULONG STDMETHODCALLTYPE Release(void) { return 0; }
};

int main(int argc, char* argv[]) {
    if (argc < 2) {
        std::cerr << "Usage: " << argv[0] << " [--info] <file.braw>" << std::endl;
        return 1;
    }
    
    bool infoOnly = false;
    bool auto_cst = false;
    int targetFrame = -1;
    std::string filePath;
    
    for (int i = 1; i < argc; ++i) {
        if (std::string(argv[i]) == "--info") {
            infoOnly = true;
        } else if (std::string(argv[i]) == "--cst") {
            auto_cst = true;
        } else if (std::string(argv[i]) == "--frame" && i + 1 < argc) {
            targetFrame = std::stoi(argv[++i]);
        } else {
            filePath = argv[i];
        }
    }
    
    if (filePath.empty()) {
        std::cerr << "Usage: " << argv[0] << " [--info] [--cst] <file.braw>" << std::endl;
        return 1;
    }
    
    StringRef clipName = CREATE_STRING(filePath.c_str());
    
    IBlackmagicRawFactory* factory = nullptr;
#ifdef __APPLE__
    char execPath[1024];
    uint32_t size = sizeof(execPath);
    if (_NSGetExecutablePath(execPath, &size) == 0) {
        char realPath[1024];
        if (realpath(execPath, realPath) != NULL) {
            std::string execDir = std::string(realPath);
            size_t lastSlash = execDir.find_last_of('/');
            if (lastSlash != std::string::npos) {
                execDir = execDir.substr(0, lastSlash);
            }
            std::string sdkPath = execDir + "/sdk";
            StringRef sdkPathRef = CREATE_STRING(sdkPath.c_str());
            factory = CreateBlackmagicRawFactoryInstanceFromPath(sdkPathRef);
            RELEASE_STRING(sdkPathRef);
        }
    }
    
    if (!factory) {
        factory = CreateBlackmagicRawFactoryInstance();
    }
#elif defined(_WIN32)
    CoInitializeEx(NULL, COINIT_MULTITHREADED);
    CoCreateInstance(CLSID_CBlackmagicRawFactory, NULL, CLSCTX_INPROC_SERVER, IID_IBlackmagicRawFactory, (void**)&factory);
#else
    // Linux: resolve the SDK directory from our own executable path so the
    // deployment can live anywhere (e.g. ~/.loaderflow/engines/braw/).
    {
        char execPath[4096];
        ssize_t n = readlink("/proc/self/exe", execPath, sizeof(execPath) - 1);
        if (n > 0) {
            execPath[n] = '\0';
            std::string execDir = std::string(execPath);
            size_t lastSlash = execDir.find_last_of('/');
            if (lastSlash != std::string::npos) {
                execDir = execDir.substr(0, lastSlash);
            }
            // Ensure decoder plugins (libDecoder*.so / libInstructionSetServices*.so)
            // resolve from the same directory regardless of the calling environment.
            const char* existing = getenv("LD_LIBRARY_PATH");
            std::string ldPath = execDir + (existing && existing[0] ? (":" + std::string(existing)) : "");
            setenv("LD_LIBRARY_PATH", ldPath.c_str(), 1);
            factory = CreateBlackmagicRawFactoryInstanceFromPath(execDir.c_str());
        }
    }
    if (!factory) {
        factory = CreateBlackmagicRawFactoryInstance();
    }
#endif
    
    if (!factory) {
        std::cerr << "Failed to create IBlackmagicRawFactory (SDK not loaded?)" << std::endl;
        return 1;
    }
    
    IBlackmagicRaw* codec = nullptr;
    if (FAILED(factory->CreateCodec(&codec))) return 1;
    
    IBlackmagicRawClip* clip = nullptr;
    if (FAILED(codec->OpenClip(clipName, &clip))) {
        std::cerr << "Failed to open clip: " << filePath << std::endl;
        return 1;
    }
    
    uint32_t width = 0, height = 0;
    float fps = 0.0f;
    uint64_t frameCount = 0;
    StringRef tcRef = nullptr;
    
    clip->GetWidth(&width);
    clip->GetHeight(&height);
    clip->GetFrameRate(&fps);
    clip->GetFrameCount(&frameCount);
    clip->GetTimecodeForFrame(0, &tcRef);
    
    char tcStr[64] = "00:00:00:00";
    if (tcRef) {
        GET_CSTRING(tcRef, tcStr, sizeof(tcStr));
        RELEASE_STRING(tcRef);
    }
    
    if (infoOnly) {
        std::cout << width << "," << height << "," << fps << "," << frameCount << "," << tcStr << std::endl;
        return 0;
    }
    
    // Transcode mode
    CameraCodecCallback callback;
    codec->SetCallback(&callback);
    
    if (auto_cst) {
        IBlackmagicRawClipProcessingAttributes* clipAttributes = nullptr;
        if (SUCCEEDED(clip->QueryInterface(IID_IBlackmagicRawClipProcessingAttributes, (void**)&clipAttributes))) {
#ifdef __linux__
            Variant vColorSpace, vGamma;
#else
            VARIANT vColorSpace, vGamma;
#endif
            VariantInit(&vColorSpace);
            VariantInit(&vGamma);
            
            vColorSpace.vt = blackmagicRawVariantTypeString;
            vColorSpace.bstrVal = CREATE_STRING("Rec.709");
            clipAttributes->SetClipAttribute(blackmagicRawClipProcessingAttributeGamut, &vColorSpace);
#ifdef __linux__
            vColorSpace.bstrVal = nullptr;
#endif
            VariantClear(&vColorSpace);
            
            vGamma.vt = blackmagicRawVariantTypeString;
            vGamma.bstrVal = CREATE_STRING("Gamma 2.4");
            clipAttributes->SetClipAttribute(blackmagicRawClipProcessingAttributeGamma, &vGamma);
#ifdef __linux__
            vGamma.bstrVal = nullptr;
#endif
            VariantClear(&vGamma);
            
            clipAttributes->Release();
        }
    }
    
    uint64_t startFrame = (targetFrame >= 0 && targetFrame < frameCount) ? targetFrame : 0;
    uint64_t endFrame = (targetFrame >= 0 && targetFrame < frameCount) ? targetFrame + 1 : frameCount;
    
    for (uint64_t i = startFrame; i < endFrame; ++i) {
        while (s_jobsInFlight >= s_maxJobsInFlight) {
            std::this_thread::sleep_for(std::chrono::microseconds(100));
        }
        
        IBlackmagicRawJob* jobRead = nullptr;
        if (SUCCEEDED(clip->CreateJobReadFrame(i, &jobRead))) {
            UserData* userData = new UserData();
            userData->frameIndex = i;
            jobRead->SetUserData(userData);
            
            if (SUCCEEDED(jobRead->Submit())) {
                ++s_jobsInFlight;
            } else {
                delete userData;
                jobRead->Release();
            }
        }
    }
    
    codec->FlushJobs();
    while (s_jobsInFlight > 0) {
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    
    if (clip) clip->Release();
    if (codec) codec->Release();
    if (factory) factory->Release();
    RELEASE_STRING(clipName);
    
    return 0;
}
