//
// native_viewport.mm — SpeedFlow NLE
// ===================================
// Ultra-low latency, zero-copy native viewport rendering engine on macOS.
// Displays the active C++ DeckLink output frame directly from shared IOSurface
// via CAMetalLayer, driven by hardware CVDisplayLink (VSYNC 60/120Hz).
//

#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#import <CoreVideo/CVDisplayLink.h>
#import <IOSurface/IOSurface.h>
#import <WebKit/WebKit.h>
#include <sys/mman.h>
#include <fcntl.h>
#include <unistd.h>
#include <atomic>
#include <iostream>
#include <simd/simd.h>

struct SharedViewportHeader {
    uint32_t magic;                          // 0x5350464C ("SPFL")
    uint32_t width;                          // 1920
    uint32_t height;                         // 1080
    std::atomic<uint32_t> current_surface_id;// Atomic active IOSurfaceID
    std::atomic<uint64_t> frame_index;       // Monotonically incrementing counter
    int64_t  pts_microseconds;               // Presentation timestamp
};

static const char* kSpeedFlowShmName = "/speedflow_viewport_shm";

static const char* kPassthroughShader = R"(
#include <metal_stdlib>
using namespace metal;

struct VertexOut {
    float4 position [[position]];
    float2 uv;
};

vertex VertexOut vp_vertex(uint vid [[vertex_id]]) {
    const float2 pos[4] = { float2(-1.0, -1.0), float2(1.0, -1.0), float2(-1.0, 1.0), float2(1.0, 1.0) };
    const float2 uv[4]  = { float2(0.0, 1.0),   float2(1.0, 1.0),  float2(0.0, 0.0),   float2(1.0, 0.0) };
    VertexOut out;
    out.position = float4(pos[vid], 0.0, 1.0);
    out.uv = uv[vid];
    return out;
}

fragment float4 vp_fragment(VertexOut in [[stage_in]],
                            texture2d<float> tex [[texture(0)]],
                            sampler smp [[sampler(0)]]) {
    return tex.sample(smp, in.uv);
}
)";

static WKWebView* FindWebViewRecursively(NSView* view) {
    if (!view) return nil;
    if ([view isKindOfClass:[WKWebView class]]) {
        return (WKWebView*)view;
    }
    for (NSView* sub in view.subviews) {
        WKWebView* found = FindWebViewRecursively(sub);
        if (found) return found;
    }
    return nil;
}

@interface SpeedFlowPassthroughMetalView : NSView
@end

@implementation SpeedFlowPassthroughMetalView
- (NSView *)hitTest:(NSPoint)point {
    return nil; // Transparent to clicks/drags: pass all mouse events straight through to WKWebView!
}
@end

@interface NativeMetalViewport : NSObject
@property (nonatomic, weak) NSWindow* parentWindow;
@property (nonatomic, weak) WKWebView* webView;
@property (nonatomic, strong) NSView* metalContainerView;
@property (nonatomic, strong) NSView* backgroundView;
@property (nonatomic, strong) CAMetalLayer* metalLayer;
@property (nonatomic, strong) id<MTLDevice> device;
@property (nonatomic, strong) id<MTLCommandQueue> commandQueue;
@property (nonatomic, strong) id<MTLRenderPipelineState> pipelineState;
@property (nonatomic, strong) id<MTLSamplerState> samplerState;
@property (nonatomic, assign) double viewportWidth;
@property (nonatomic, assign) double viewportHeight;
// Phase 5: Safe JSON string literal for evaluateJavaScript injection
- (NSString*)jsonStringFromNSString:(NSString*)str;
@end

@implementation NativeMetalViewport {
    CVDisplayLinkRef _displayLink;
    SharedViewportHeader* _shmHeader;
    int _shmFd;
    uint64_t _lastRenderedFrameIndex;
    std::atomic<bool> _needsRedraw;
    BOOL _isInitialized;
    // Phase 5: Physical pixel dimension cache.
    // Guard against redundant CAMetalLayer drawableSize updates.
    // MUST use physical pixels (CSS px * backingScaleFactor) — NOT CSS px.
    // At backingScaleFactor=1.0: physW == cssW (this machine).
    // At backingScaleFactor=2.0 (Retina): physW == cssW*2.
    NSInteger _currentPhysW;
    NSInteger _currentPhysH;
}


static NativeMetalViewport* g_viewportInstance = nil;

static CVReturn DisplayLinkCallback(CVDisplayLinkRef displayLink,
                                    const CVTimeStamp* inNow,
                                    const CVTimeStamp* inOutputTime,
                                    CVOptionFlags flagsIn,
                                    CVOptionFlags* flagsOut,
                                    void* displayLinkContext) {
    @autoreleasepool {
        NativeMetalViewport* vp = (__bridge NativeMetalViewport*)displayLinkContext;
        if (vp) {
            [vp renderNextFrame];
        }
    }
    return kCVReturnSuccess;
}

- (instancetype)initWithWindow:(NSWindow*)window {
    if (self = [super init]) {
        _currentPhysW = 0;
        _currentPhysH = 0;
        _parentWindow = window;
        _shmFd = -1;
        _shmHeader = nullptr;
        _lastRenderedFrameIndex = 0;
        _needsRedraw.store(true);
        _isInitialized = NO;
        _viewportWidth = 1920;
        _viewportHeight = 1080;

        [self setupMetalAndViews];
        [self setupSharedMemory];
        [self setupDisplayLink];
    }
    return self;
}

// Fallback symbol for compiler-rt if Clang or any linked library references ___isPlatformVersionAtLeast
// when targeting macOS versions with rustc's -nodefaultlibs.
extern "C" int __isPlatformVersionAtLeast(uint32_t platform, uint32_t major, uint32_t minor, uint32_t subminor) {
    (void)platform;
    NSOperatingSystemVersion v = [[NSProcessInfo processInfo] operatingSystemVersion];
    if ((uint32_t)v.majorVersion > major) return 1;
    if ((uint32_t)v.majorVersion == major && (uint32_t)v.minorVersion > minor) return 1;
    if ((uint32_t)v.majorVersion == major && (uint32_t)v.minorVersion == minor && (uint32_t)v.patchVersion >= subminor) return 1;
    return 0;
}

- (void)configureWebViewTransparency:(WKWebView*)wv {
    if (!wv) return;
    [wv setValue:@NO forKey:@"drawsBackground"];
    if ([wv respondsToSelector:@selector(setUnderPageBackgroundColor:)]) {
        wv.underPageBackgroundColor = [NSColor clearColor];
    }
    if ([wv respondsToSelector:@selector(setInspectable:)]) {
        [wv performSelector:@selector(setInspectable:) withObject:@(YES)];
    }
    wv.wantsLayer = YES;
    wv.layer.zPosition = 0.0;
    wv.layer.backgroundColor = [NSColor clearColor].CGColor;
    NSLog(@"[Native Viewport] Configured WKWebView transparency and z-order.");
}

// Phase 5: Safely encode an NSString as a JSON string literal for evaluateJavaScript injection.
// Escapes backslash, double-quote, and control characters to prevent JS injection.
- (NSString*)jsonStringFromNSString:(NSString*)str {
    if (!str) return @"null";
    NSMutableString* result = [NSMutableString stringWithString:@"\""];
    for (NSUInteger i = 0; i < str.length; i++) {
        unichar c = [str characterAtIndex:i];
        if (c == '\\')      [result appendString:@"\\\\"];
        else if (c == '"')  [result appendString:@"\\\""];
        else if (c == '\n') [result appendString:@"\\n"];
        else if (c == '\r') [result appendString:@"\\r"];
        else if (c == '\t') [result appendString:@"\\t"];
        else                [result appendFormat:@"%C", c];
    }
    [result appendString:@"\""];
    return result;
}

- (void)setupMetalAndViews {
    _device = MTLCreateSystemDefaultDevice();
    if (!_device) {
        NSLog(@"[Native Viewport] Error: Metal is not supported on this Mac.");
        return;
    }

    _commandQueue = [_device newCommandQueue];

    NSError* err = nil;

    id<MTLLibrary> library = [_device newLibraryWithSource:[NSString stringWithUTF8String:kPassthroughShader]
                                                  options:nil
                                                    error:&err];
    if (!library || err) {
        NSString* msg = [NSString stringWithFormat:@"[SpeedFlow] Metal shader compilation failed: %@", err.localizedDescription];
        NSLog(@"[Native Viewport] Shader compilation error: %@", err);
        // Phase 5: Propagate shader error to JS layer for toast display
        if (_webView) {
            NSString* js = [NSString stringWithFormat:
                @"window.dispatchEvent(new CustomEvent('speedflow:shaderError', { detail: { message: %@ } }))",
                [self jsonStringFromNSString:msg]];
            dispatch_async(dispatch_get_main_queue(), ^{
                [self->_webView evaluateJavaScript:js completionHandler:nil];
            });
        }
    } else {
        id<MTLFunction> vertFunc = [library newFunctionWithName:@"vp_vertex"];
        id<MTLFunction> fragFunc = [library newFunctionWithName:@"vp_fragment"];

        MTLRenderPipelineDescriptor* pipeDesc = [[MTLRenderPipelineDescriptor alloc] init];
        pipeDesc.vertexFunction = vertFunc;
        pipeDesc.fragmentFunction = fragFunc;
        pipeDesc.colorAttachments[0].pixelFormat = MTLPixelFormatBGRA8Unorm;

        _pipelineState = [_device newRenderPipelineStateWithDescriptor:pipeDesc error:&err];
        if (err) {
            NSString* msg = [NSString stringWithFormat:@"[SpeedFlow] Metal pipeline creation failed: %@", err.localizedDescription];
            NSLog(@"[Native Viewport] Pipeline creation error: %@", err);
            // Phase 5: Propagate pipeline error to JS layer
            if (_webView) {
                NSString* js = [NSString stringWithFormat:
                    @"window.dispatchEvent(new CustomEvent('speedflow:shaderError', { detail: { message: %@ } }))",
                    [self jsonStringFromNSString:msg]];
                dispatch_async(dispatch_get_main_queue(), ^{
                    [self->_webView evaluateJavaScript:js completionHandler:nil];
                });
            }
        }
    }


    MTLSamplerDescriptor* sampDesc = [[MTLSamplerDescriptor alloc] init];
    sampDesc.minFilter = MTLSamplerMinMagFilterLinear;
    sampDesc.magFilter = MTLSamplerMinMagFilterLinear;
    sampDesc.sAddressMode = MTLSamplerAddressModeClampToEdge;
    sampDesc.tAddressMode = MTLSamplerAddressModeClampToEdge;
    _samplerState = [_device newSamplerStateWithDescriptor:sampDesc];

    // Configure window and contentView with solid cinema black background (#000000)
    NSColor* darkThemeColor = [NSColor colorWithRed:0.0 green:0.0 blue:0.0 alpha:1.0];
    [_parentWindow setBackgroundColor:darkThemeColor];
    [_parentWindow setOpaque:YES];

    NSView* contentView = _parentWindow.contentView;
    contentView.wantsLayer = YES;
    contentView.layer.backgroundColor = darkThemeColor.CGColor;

    // Recursively locate the WKWebView in contentView
    _webView = FindWebViewRecursively(contentView);
    if (_webView) {
        [self configureWebViewTransparency:_webView];
    }

    // Create a full-window dark theme background view strictly behind everything (#000000)
    _backgroundView = [[NSView alloc] initWithFrame:contentView.bounds];
    _backgroundView.wantsLayer = YES;
    _backgroundView.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    _backgroundView.layer.backgroundColor = darkThemeColor.CGColor;
    _backgroundView.layer.zPosition = -2.0;
    [contentView addSubview:_backgroundView positioned:NSWindowBelow relativeTo:nil];

    // Create metal container view (hidden until DOM layout passes valid bounds)
    _metalContainerView = [[SpeedFlowPassthroughMetalView alloc] initWithFrame:NSMakeRect(0, 0, 1920, 1080)];
    _metalContainerView.hidden = YES;

    _metalLayer = [CAMetalLayer layer];
    _metalLayer.device = _device;
    _metalLayer.pixelFormat = MTLPixelFormatBGRA8Unorm;
    _metalLayer.framebufferOnly = YES;
    _metalLayer.displaySyncEnabled = YES;
    _metalLayer.contentsScale = _parentWindow.backingScaleFactor > 0 ? _parentWindow.backingScaleFactor : 1.0;
    _metalLayer.zPosition = 100.0;
    _metalLayer.contentsGravity = kCAGravityResize;
    _metalLayer.opaque = YES;
    _metalLayer.backgroundColor = darkThemeColor.CGColor;

    _metalContainerView.layer = _metalLayer;
    _metalContainerView.wantsLayer = YES;

    // Insert metal view ABOVE webView so it renders live frames directly in front of DOM canvas
    if (_webView && _webView.superview == contentView) {
        [contentView addSubview:_metalContainerView positioned:NSWindowAbove relativeTo:_webView];
    } else {
        [contentView addSubview:_metalContainerView positioned:NSWindowAbove relativeTo:nil];
    }

    _isInitialized = YES;
    NSLog(@"[Native Viewport] Initialized CAMetalLayer passthrough view above WKWebView on NSWindow: %@", _parentWindow);
}

- (void)setupSharedMemory {
    _shmFd = shm_open(kSpeedFlowShmName, O_RDONLY, 0666);
    if (_shmFd >= 0) {
        void* ptr = mmap(nullptr, sizeof(SharedViewportHeader), PROT_READ, MAP_SHARED, _shmFd, 0);
        if (ptr != MAP_FAILED) {
            _shmHeader = static_cast<SharedViewportHeader*>(ptr);
            NSLog(@"[Native Viewport] Successfully mapped shared memory: %s", kSpeedFlowShmName);
        } else {
            NSLog(@"[Native Viewport] Failed to mmap shared memory.");
        }
    } else {
        // Will be retried on first render if engine hasn't started yet
    }
}

- (void)setupDisplayLink {
    CVReturn ret = CVDisplayLinkCreateWithActiveCGDisplays(&_displayLink);
    if (ret == kCVReturnSuccess) {
        CVDisplayLinkSetOutputCallback(_displayLink, DisplayLinkCallback, (__bridge void*)self);
        CVDisplayLinkStart(_displayLink);
        NSLog(@"[Native Viewport] CVDisplayLink started at native display refresh rate.");
    } else {
        NSLog(@"[Native Viewport] Failed to create CVDisplayLink: %d", ret);
    }
}

- (void)renderNextFrame {
    if (!_isInitialized || !_metalLayer || self.metalContainerView.isHidden) return;

    // Retry connecting to shm if engine was started after window launch
    if (!_shmHeader) {
        _shmFd = shm_open(kSpeedFlowShmName, O_RDONLY, 0666);
        if (_shmFd >= 0) {
            void* ptr = mmap(nullptr, sizeof(SharedViewportHeader), PROT_READ, MAP_SHARED, _shmFd, 0);
            if (ptr != MAP_FAILED) {
                _shmHeader = static_cast<SharedViewportHeader*>(ptr);
            }
        }
        if (!_shmHeader) return;
    }

    // Atomic acquire fence to ensure zero torn reads
    std::atomic_thread_fence(std::memory_order_acquire);
    uint64_t currentFrameIndex = _shmHeader->frame_index.load(std::memory_order_acquire);

    bool forceRedraw = _needsRedraw.exchange(false, std::memory_order_acq_rel);

    // Only render if a new frame index is published, forced redraw, or on initial pass
    if (!forceRedraw && currentFrameIndex == _lastRenderedFrameIndex && _lastRenderedFrameIndex != 0) {
        return;
    }

    uint32_t surfaceId = _shmHeader->current_surface_id.load(std::memory_order_acquire);
    if (surfaceId == 0) {
        if (forceRedraw) {
            id<CAMetalDrawable> drawable = [_metalLayer nextDrawable];
            if (drawable) {
                MTLRenderPassDescriptor* passDesc = [MTLRenderPassDescriptor renderPassDescriptor];
                passDesc.colorAttachments[0].texture = drawable.texture;
                passDesc.colorAttachments[0].loadAction = MTLLoadActionClear;
                passDesc.colorAttachments[0].clearColor = MTLClearColorMake(0.0, 0.0, 0.0, 1.0);
                passDesc.colorAttachments[0].storeAction = MTLStoreActionStore;
                id<MTLCommandBuffer> cmdBuf = [_commandQueue commandBuffer];
                id<MTLRenderCommandEncoder> enc = [cmdBuf renderCommandEncoderWithDescriptor:passDesc];
                [enc endEncoding];
                [cmdBuf presentDrawable:drawable];
                [cmdBuf commit];
            }
        }
        return;
    }

    IOSurfaceRef surface = IOSurfaceLookup(surfaceId);
    if (!surface) return;

    size_t width = IOSurfaceGetWidth(surface);
    size_t height = IOSurfaceGetHeight(surface);

    MTLTextureDescriptor* desc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
                                                                                   width:width
                                                                                  height:height
                                                                               mipmapped:NO];
    desc.usage = MTLTextureUsageShaderRead;

    id<MTLTexture> srcTexture = [_device newTextureWithDescriptor:desc iosurface:surface plane:0];
    if (!srcTexture) {
        CFRelease(surface);
        return;
    }

    id<CAMetalDrawable> drawable = [_metalLayer nextDrawable];
    if (!drawable) {
        CFRelease(surface);
        return;
    }

    MTLRenderPassDescriptor* passDesc = [MTLRenderPassDescriptor renderPassDescriptor];
    passDesc.colorAttachments[0].texture = drawable.texture;
    passDesc.colorAttachments[0].loadAction = MTLLoadActionClear;
    passDesc.colorAttachments[0].clearColor = MTLClearColorMake(0.0, 0.0, 0.0, 1.0); // Pure cinema black letterbox (#000000)
    passDesc.colorAttachments[0].storeAction = MTLStoreActionStore;

    id<MTLCommandBuffer> cmdBuf = [_commandQueue commandBuffer];
    id<MTLRenderCommandEncoder> enc = [cmdBuf renderCommandEncoderWithDescriptor:passDesc];

    if (_pipelineState && _samplerState) {
        double dw = (double)drawable.texture.width;
        double dh = (double)drawable.texture.height;
        if (dw > 0 && dh > 0 && width > 0 && height > 0) {
            double vAspect = (double)width / (double)height;
            double cAspect = dw / dh;
            double vpW, vpH, vpX, vpY;
            if (cAspect > vAspect) {
                // Viewport container is wider than video: Pillarbox (bars on left/right)
                vpH = dh;
                vpW = dh * vAspect;
                vpX = (dw - vpW) * 0.5;
                vpY = 0.0;
            } else {
                // Viewport container is taller than video: Letterbox (bars on top/bottom)
                vpW = dw;
                vpH = dw / vAspect;
                vpX = 0.0;
                vpY = (dh - vpH) * 0.5;
            }

            MTLViewport vp = {
                .originX = vpX,
                .originY = vpY,
                .width = vpW,
                .height = vpH,
                .znear = 0.0,
                .zfar = 1.0
            };
            [enc setViewport:vp];
        }

        [enc setRenderPipelineState:_pipelineState];
        [enc setFragmentTexture:srcTexture atIndex:0];
        [enc setFragmentSamplerState:_samplerState atIndex:0];
        [enc drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
    }

    [enc endEncoding];
    [cmdBuf presentDrawable:drawable];
    [cmdBuf commit];

    CFRelease(surface);
    _lastRenderedFrameIndex = currentFrameIndex;
}

- (void)updateRectX:(double)x y:(double)y width:(double)w height:(double)h {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (w <= 0 || h <= 0) {
            self.metalContainerView.hidden = YES;
            return;
        }

        NSView* contentView = self.parentWindow.contentView;
        if (!contentView) {
            NSLog(@"[Native Viewport] updateRectX ignored: contentView is nil");
            return;
        }

        // Lazily find and configure WKWebView if it was attached after initial setup
        if (!self.webView) {
            self.webView = FindWebViewRecursively(contentView);
            if (self.webView) {
                [self configureWebViewTransparency:self.webView];
            }
        }

        // Maintain full-window dark theme background view
        if (self.backgroundView) {
            self.backgroundView.frame = contentView.bounds;
            if (self.backgroundView.superview != contentView) {
                [contentView addSubview:self.backgroundView positioned:NSWindowBelow relativeTo:nil];
            }
        }

        NSView* targetParent = (self.webView && self.webView.superview) ? self.webView.superview : contentView;

        // In macOS titled windows with FullSizeContentView (transparent window mode),
        // the top ~28px is occupied by the window titlebar and traffic lights.
        // WebKit DOM getBoundingClientRect() measures coordinates relative to the HTML document area.
        // We must add topInset so the native Metal viewport aligns pixel-perfectly with DOM elements.
        CGFloat topInset = 0.0;
        if (self.parentWindow) {
            CGFloat winH = self.parentWindow.frame.size.height;
            CGFloat contentH = self.parentWindow.contentLayoutRect.size.height;
            CGFloat titleBarH = winH - contentH;
            if (titleBarH > 0.0) {
                topInset = titleBarH;
            } else if ([contentView respondsToSelector:@selector(safeAreaInsets)]) {
                if (self.webView && [self.webView respondsToSelector:@selector(safeAreaInsets)] && self.webView.safeAreaInsets.top > 0.0) {
                    topInset = self.webView.safeAreaInsets.top;
                } else if (contentView && contentView.safeAreaInsets.top > 0.0) {
                    topInset = contentView.safeAreaInsets.top;
                }
            }
            if (topInset <= 0.0 && (self.parentWindow.styleMask & NSWindowStyleMaskTitled)) {
                topInset = 28.0;
            }
        }

        double realY = y + topInset;

        // Convert top-left DOM coordinates in webView to exact Cocoa coordinates in targetParent
        NSRect domRectInWv = NSMakeRect(x, realY, w, h);
        NSRect convertedRect;
        if (self.webView) {
            convertedRect = [targetParent convertRect:domRectInWv fromView:self.webView];
        } else {
            CGFloat winH = targetParent.bounds.size.height;
            CGFloat cocoaY = winH - realY - h;
            convertedRect = NSMakeRect(x, cocoaY, w, h);
        }

        // Maintain metalContainerView directly in targetParent positioned ABOVE webView
        if (self.metalContainerView.superview != targetParent) {
            if (self.webView && self.webView.superview == targetParent) {
                [targetParent addSubview:self.metalContainerView positioned:NSWindowAbove relativeTo:self.webView];
            } else {
                [targetParent addSubview:self.metalContainerView positioned:NSWindowAbove relativeTo:nil];
            }
        } else if (self.webView && self.webView.superview == targetParent) {
            [targetParent addSubview:self.metalContainerView positioned:NSWindowAbove relativeTo:self.webView];
        }

        CGFloat scale = self.parentWindow.backingScaleFactor;
        if (scale < 1.0) scale = 1.0;

        // Phase 5: Physical pixel dimension guard.
        // Only update CAMetalLayer drawableSize if physical pixel dimensions actually changed.
        // This prevents unnecessary Metal texture reallocations on spurious resize events
        // (e.g. window layout recalculations, scroll, or minor sub-pixel DOM changes).
        // INVARIANT: compare physical pixels (ceil'd), never CSS pixels.
        NSInteger newPhysW = (NSInteger)ceil(w * scale);
        NSInteger newPhysH = (NSInteger)ceil(h * scale);
        BOOL physDimsChanged = (newPhysW != _currentPhysW || newPhysH != _currentPhysH);

        self.viewportWidth  = w;
        self.viewportHeight = h;

        [CATransaction begin];
        [CATransaction setDisableActions:YES];

        self.metalContainerView.frame = convertedRect;
        self.metalLayer.contentsGravity = kCAGravityResize;
        self.metalLayer.contentsScale = scale;

        if (physDimsChanged) {
            // Only reallocate Metal drawable when physical size truly changes.
            _currentPhysW = newPhysW;
            _currentPhysH = newPhysH;
            self.metalLayer.drawableSize = CGSizeMake((CGFloat)newPhysW, (CGFloat)newPhysH);
            NSLog(@"[Native Viewport] drawableSize updated: %ldx%ld physical px (scale=%.1f, CSS=%.0fx%.0f)",
                  (long)newPhysW, (long)newPhysH, scale, w, h);
        }
        self.metalContainerView.hidden = NO;

        [CATransaction commit];
        self->_needsRedraw.store(true, std::memory_order_release);
    });
}


- (void)dealloc {
    if (_displayLink) {
        CVDisplayLinkStop(_displayLink);
        CVDisplayLinkRelease(_displayLink);
        _displayLink = nil;
    }
    if (_shmHeader && _shmHeader != MAP_FAILED) {
        munmap(_shmHeader, sizeof(SharedViewportHeader));
        _shmHeader = nullptr;
    }
    if (_shmFd >= 0) {
        close(_shmFd);
        _shmFd = -1;
    }
}

static SharedViewportHeader* g_standaloneShmHeader = nullptr;
static int g_standaloneShmFd = -1;

static bool copy_shm_surface_rgb(SharedViewportHeader* header, uint8_t* outRGB, int outW, int outH, uint64_t* outFrameIdx) {
    if (!header || !outRGB || outW <= 0 || outH <= 0) return false;

    uint32_t surfaceId = header->current_surface_id.load(std::memory_order_acquire);
    if (surfaceId == 0) return false;

    IOSurfaceRef surface = IOSurfaceLookup(surfaceId);
    if (!surface) return false;

    if (outFrameIdx) {
        *outFrameIdx = header->frame_index.load(std::memory_order_acquire);
    }

    IOSurfaceLock(surface, kIOSurfaceLockReadOnly, NULL);
    const uint8_t* base = (const uint8_t*)IOSurfaceGetBaseAddress(surface);
    size_t in_w = IOSurfaceGetWidth(surface);
    size_t in_h = IOSurfaceGetHeight(surface);
    size_t stride = IOSurfaceGetBytesPerRow(surface);

    if (base && in_w > 0 && in_h > 0) {
        for (int y = 0; y < outH; ++y) {
            size_t in_y = (size_t)y * in_h / outH;
            const uint8_t* row = base + in_y * stride;
            uint8_t* out_row = outRGB + (size_t)y * outW * 3;
            for (int x = 0; x < outW; ++x) {
                size_t in_x = (size_t)x * in_w / outW;
                const uint8_t* px = row + in_x * 4; // BGRA format
                out_row[x * 3]     = px[2]; // R
                out_row[x * 3 + 1] = px[1]; // G
                out_row[x * 3 + 2] = px[0]; // B
            }
        }
    }

    IOSurfaceUnlock(surface, kIOSurfaceLockReadOnly, NULL);
    CFRelease(surface);
    return true;
}

- (BOOL)copyActiveFrameRGB:(uint8_t*)outRGB width:(int)outW height:(int)outH frameIndex:(uint64_t*)outFrameIdx {
    if (!outRGB || outW <= 0 || outH <= 0) return NO;

    if (!_shmHeader) {
        _shmFd = shm_open(kSpeedFlowShmName, O_RDONLY, 0666);
        if (_shmFd >= 0) {
            void* ptr = mmap(nullptr, sizeof(SharedViewportHeader), PROT_READ, MAP_SHARED, _shmFd, 0);
            if (ptr != MAP_FAILED) {
                _shmHeader = static_cast<SharedViewportHeader*>(ptr);
            }
        }
        if (!_shmHeader) return NO;
    }

    return copy_shm_surface_rgb(_shmHeader, outRGB, outW, outH, outFrameIdx) ? YES : NO;
}

@end

// ─── C-Callable FFI for Rust / Tauri ────────────────────────────────────────

extern "C" {

void init_native_viewport(void* ns_window_ptr) {
    if (!ns_window_ptr) return;
    dispatch_async(dispatch_get_main_queue(), ^{
        NSWindow* win = (__bridge NSWindow*)ns_window_ptr;
        if (!g_viewportInstance) {
            g_viewportInstance = [[NativeMetalViewport alloc] initWithWindow:win];
        }
    });
}

void update_native_viewport_rect(double x, double y, double width, double height) {
    if (g_viewportInstance) {
        [g_viewportInstance updateRectX:x y:y width:width height:height];
    }
}

bool get_native_viewport_frame(uint8_t* out_rgb, int out_w, int out_h, uint64_t* out_frame_idx) {
    if (g_viewportInstance) {
        return [g_viewportInstance copyActiveFrameRGB:out_rgb width:out_w height:out_h frameIndex:out_frame_idx];
    }

    // Standalone fallback: read directly from /speedflow_viewport_shm if g_viewportInstance is not yet created
    if (!out_rgb || out_w <= 0 || out_h <= 0) return false;
    if (!g_standaloneShmHeader) {
        g_standaloneShmFd = shm_open(kSpeedFlowShmName, O_RDONLY, 0666);
        if (g_standaloneShmFd >= 0) {
            void* ptr = mmap(nullptr, sizeof(SharedViewportHeader), PROT_READ, MAP_SHARED, g_standaloneShmFd, 0);
            if (ptr != MAP_FAILED) {
                g_standaloneShmHeader = static_cast<SharedViewportHeader*>(ptr);
            }
        }
    }
    if (g_standaloneShmHeader) {
        return copy_shm_surface_rgb(g_standaloneShmHeader, out_rgb, out_w, out_h, out_frame_idx);
    }
    return false;
}

}
