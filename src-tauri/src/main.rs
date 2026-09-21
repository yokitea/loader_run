#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    #[cfg(target_os = "linux")]
    {
        // ── Linux / WebKitGTK Video & WebGL 60fps Hardware Acceleration ───
        // 1. Force hardware-accelerated GPU compositing for WebKitGTK & WebGL canvas
        std::env::set_var("WEBKIT_FORCE_COMPOSITING_MODE", "1");

        // 2. Disable DMA-BUF sink ONLY for GStreamer media pipeline. This prevents GStreamer
        //    from pushing raw unmanaged NV12 buffers into WebGL textures (eliminating 2x3 tiling
        //    and magenta scanlines), while preserving full GPU compositing & EGL hardware WebGL!
        std::env::set_var("WEBKIT_GST_DMABUF_SINK_DISABLED", "1");

        // 3. For NVIDIA driver stability on Wayland & X11 compositors
        std::env::set_var("__NV_DISABLE_EXPLICIT_SYNC", "1");

        // 4. Clean GStreamer autoplugger ranking for pure video stability
        std::env::set_var(
            "GST_PLUGIN_FEATURE_RANK",
            "vah264dec:NONE,vah265dec:NONE,vaav1dec:NONE,vavp8dec:NONE,vavp9dec:NONE,vampeg2dec:NONE,vulkanh264dec:NONE,vulkanh265dec:NONE,vadeinterlace:NONE,vacompositor:NONE",
        );
        std::env::set_var("GST_VAAPI_ALL_DRIVERS", "0");
    }

    loaderflow_lib::run()
}
