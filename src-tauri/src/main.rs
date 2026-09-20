#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    #[cfg(target_os = "linux")]
    {
        // ── Linux / WebKitGTK Video & WebGL Stability ──────────────────────
        // 1. Disable DMABuf renderer to prevent raw NV12 hardware frames being bound
        //    as GL_RGBA in WebGL textures (which causes 2x3 grid tiling and magenta noise).
        std::env::set_var("WEBKIT_DISABLE_DMABUF_RENDERER", "1");

        // 2. Disable VA-API and Vulkan hardware decoders in GStreamer autoplugger so
        //    video decoding uses libav/FFmpeg software decoder (avdec_h264, avdec_h265),
        //    which performs clean YUV->RGBA conversion into CPU/GL textures without driver corruption.
        std::env::set_var(
            "GST_PLUGIN_FEATURE_RANK",
            "vah264dec:NONE,vah265dec:NONE,vaav1dec:NONE,vavp8dec:NONE,vavp9dec:NONE,vampeg2dec:NONE,vulkanh264dec:NONE,vulkanh265dec:NONE,vadeinterlace:NONE,vacompositor:NONE",
        );
        std::env::set_var("GST_VAAPI_ALL_DRIVERS", "0");
    }

    loaderflow_lib::run()
}
