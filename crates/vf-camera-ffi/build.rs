// The link flags for the camera SDK bridges, and the cfg that says whether they are here.
//
// **These flags are the reason this crate exists.** They used to be in the application's
// build script, which meant the application linked -- and loaded, and ran the static
// initialisers of -- two C++ camera SDKs that its own Rust bindings never called. The
// application could not start on a machine without the SDKs installed.
//
// A build script cannot tell a test build from a normal one, so the link cannot be made
// conditional on the tests inside the application; it has to live in a crate that only the
// tests build.

fn main() {
    println!("cargo:rerun-if-changed=build.rs");

    let target_os = std::env::var("CARGO_CFG_TARGET_OS").unwrap_or_default();

    // R3D SDK shim -- a C wrapper around the C++ R3DSDK.
    //
    // The shim is built separately and installed alongside the SDK.
    if target_os == "macos" {
        let r3d_shim_path = "/Users/rush/.speedflow/sdks/r3d";
        if std::path::Path::new(r3d_shim_path)
            .join("libr3d_shim.dylib")
            .exists()
        {
            println!("cargo:rustc-link-search=native={}", r3d_shim_path);
            println!("cargo:rustc-link-lib=dylib=r3d_shim");
            println!("cargo:rustc-link-arg=-Wl,-rpath,{}", r3d_shim_path);
            println!("cargo:rustc-cfg=has_r3d_shim");
        }
    } else if target_os == "windows" {
        // Windows: R3D SDK typically installed at C:\Program Files\RED Digital Cinema\R3D SDK
        let r3d_shim_path = r"C:\Program Files\RED Digital Cinema\R3D SDK\lib\x64";
        let lib_path = std::path::Path::new(r3d_shim_path).join("r3d_shim.lib");
        if lib_path.exists() {
            println!("cargo:rustc-link-search=native={}", r3d_shim_path);
            println!("cargo:rustc-link-lib=r3d_shim");
            println!("cargo:rustc-cfg=has_r3d_shim");
        }
    }

    // BRAW SDK shim
    if target_os == "macos" {
        let braw_shim_path = "/Users/rush/.speedflow/sdks/braw";
        if std::path::Path::new(braw_shim_path)
            .join("libbraw_shim.dylib")
            .exists()
        {
            println!("cargo:rustc-link-search=native={}", braw_shim_path);
            println!("cargo:rustc-link-lib=dylib=braw_shim");
            println!("cargo:rustc-link-arg=-Wl,-rpath,{}", braw_shim_path);
        }
    } else if target_os == "windows" {
        // Windows: BRAW SDK typically installed at C:\Program Files\Blackmagic Design\Blackmagic RAW SDK
        let braw_shim_path = r"C:\Program Files\Blackmagic Design\Blackmagic RAW SDK\lib\x64";
        let lib_path = std::path::Path::new(braw_shim_path).join("braw_shim.lib");
        if lib_path.exists() {
            println!("cargo:rustc-link-search=native={}", braw_shim_path);
            println!("cargo:rustc-link-lib=braw_shim");
            // BRAW SDK also needs the main BRAW DLL
            let braw_dll = r"C:\Program Files\Blackmagic Design\Blackmagic RAW SDK\bin\x64\BlackmagicRawAPI.dll";
            if std::path::Path::new(braw_dll).exists() {
                println!("cargo:rustc-link-search=native=C:\\Program Files\\Blackmagic Design\\Blackmagic RAW SDK\\bin\\x64");
                println!("cargo:rustc-link-lib=BlackmagicRawAPI");
            }
        }
    }

    // Declared after the cfg emission so it is not an unexpected-cfg warning.
    println!("cargo:rustc-check-cfg=cfg(has_r3d_shim)");
}
