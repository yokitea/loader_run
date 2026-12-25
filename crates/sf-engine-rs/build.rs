// build.rs — link the sf_engine C ABI into sf-engine-rs.

use std::path::{Path, PathBuf};

/// The engine's build directory, relative to workspace root.
fn engine_build_dir(workspace_root: &Path) -> PathBuf {
    workspace_root.join("sf_engine").join("build")
}

/// Find FFmpeg library directory on macOS, Linux, or Windows.
fn find_ffmpeg_dir(workspace_root: &Path, target_arch: &str, target_os: &str) -> Option<PathBuf> {
    let arch = match target_arch {
        "aarch64" | "arm64" => "arm64",
        _ => "x86_64",
    };

    if target_os == "windows" {
        // Windows: check native_decklink/ffmpeg_win/lib
        let win_ffmpeg = workspace_root
            .join("native_decklink")
            .join("ffmpeg_win")
            .join("lib");
        if win_ffmpeg.is_dir() {
            return Some(win_ffmpeg);
        }
        return None;
    }

    // macOS/Linux
    // 1. Check bundled FFmpeg path
    let bundled = workspace_root
        .join("native_decklink")
        .join("ffmpeg")
        .join(arch)
        .join("lib");
    if bundled.is_dir() {
        return Some(bundled);
    }

    // 2. Check Homebrew Intel
    let brew_intel = PathBuf::from("/usr/local/opt/ffmpeg/lib");
    if brew_intel.is_dir() {
        return Some(brew_intel);
    }

    // 3. Check Homebrew ARM
    let brew_arm = PathBuf::from("/opt/homebrew/opt/ffmpeg/lib");
    if brew_arm.is_dir() {
        return Some(brew_arm);
    }

    None
}

/// Archive name per platform
fn abi_archive_name(target_os: &str, target_env: &str) -> &'static str {
    if target_os == "windows" && target_env == "msvc" {
        "sf_engine_abi.lib"
    } else {
        "libsf_engine_abi.a"
    }
}

fn main() {
    let manifest = PathBuf::from(
        std::env::var("CARGO_MANIFEST_DIR").expect("CARGO_MANIFEST_DIR is always set"),
    );
    let workspace_root = manifest
        .parent()
        .and_then(|p| p.parent())
        .expect("workspace root exists");

    let target_arch = std::env::var("CARGO_CFG_TARGET_ARCH").unwrap_or_default();
    let target_os = std::env::var("CARGO_CFG_TARGET_OS").unwrap_or_default();
    let target_env = std::env::var("CARGO_CFG_TARGET_ENV").unwrap_or_default();

    // On Windows, the engine is a separate executable (decklink_output_engine.exe)
    // not a static library. The Rust code communicates via UDP/TCP with the
    // external process. No static linking needed on Windows.
    let target_os_windows = target_os == "windows";

    if target_os_windows {
        // On Windows, we use the external decklink_output_engine.exe process.
        // No static library to link. Just ensure FFmpeg DLLs are available.
        println!("cargo:rustc-cfg=decklink_windows_external");
        println!("cargo:rustc-cfg=decklink_windows_external_binary");
        
        // FFmpeg DLLs are in native_decklink/ffmpeg_win/lib - they need to be
        // alongside the executable at runtime. Link FFmpeg import libs for
        // any direct FFmpeg usage in Rust code.
        let win_ffmpeg = workspace_root.join("native_decklink").join("ffmpeg_win").join("lib");
        if win_ffmpeg.is_dir() {
            println!("cargo:rustc-link-search=native={}", win_ffmpeg.display());
        }
        
        // Windows system libraries for the engine process
        for lib in ["Ole32", "OleAut32", "Ws2_32", "Advapi32", "User32", "Gdi32", "Version", "Shlwapi"] {
            println!("cargo:rustc-link-lib={lib}");
        }
        
        // FFmpeg libraries (import libs)
        for lib in ["avformat", "avcodec", "swscale", "swresample", "avutil"] {
            println!("cargo:rustc-link-lib={lib}");
        }
        
        // Tell Cargo we don't need to build the C++ engine
        println!("cargo:rustc-cfg=decklink_no_static_engine");
        
        return;
    }

    // Non-Windows (macOS/Linux) - build static library via Makefile
    let manifest = PathBuf::from(
        std::env::var("CARGO_MANIFEST_DIR").expect("CARGO_MANIFEST_DIR is always set"),
    );
    let workspace_root = manifest
        .parent()
        .and_then(|p| p.parent())
        .expect("workspace root exists");

    let target_arch = std::env::var("CARGO_CFG_TARGET_ARCH").unwrap_or_default();
    let target_os = std::env::var("CARGO_CFG_TARGET_OS").unwrap_or_default();
    let target_env = std::env::var("CARGO_CFG_TARGET_ENV").unwrap_or_default();

    let engine_dir = workspace_root.join("sf_engine");
    println!(
        "cargo:rerun-if-changed={}",
        engine_dir.join("Makefile").display()
    );
    for dir in ["src", "tests"] {
        let d = engine_dir.join(dir);
        if let Ok(entries) = std::fs::read_dir(&d) {
            for e in entries.flatten() {
                println!("cargo:rerun-if-changed={}", e.path().display());
            }
        }
    }

    let build_dir = engine_build_dir(workspace_root);
    let archive_name = abi_archive_name(&target_os, &target_env);
    let archive = build_dir.join(archive_name);

    if !archive.exists() {
        // Degrade gracefully when the C ABI archive is absent (fresh clone /
        // git-ignored `sf_engine/`): warn and skip linking so the crate still
        // cargo-checks (FFI declarations only). Build the archive with
        // `make -C sf_engine abi-lib` for a linked build.
        println!(
            "cargo:warning=sf-engine-rs: C ABI archive missing ({}); skipping link. Build with `make -C sf_engine abi-lib`.",
            archive.display()
        );
        return;
    }

    // Refuse a stale archive
    let ask = |args: &[&str]| -> std::io::Result<std::process::Output> {
        std::process::Command::new("make")
            .arg("-C")
            .arg(&engine_dir)
            .args(args)
            .output()
    };

    match ask(&["-q", "abi-lib"]) {
        Ok(out) if out.status.code() == Some(1) => {
            let would = ask(&["-n", "abi-lib"])
                .ok()
                .map(|o| String::from_utf8_lossy(&o.stdout).into_owned())
                .map(|s| {
                    s.lines()
                        .find(|l| !l.trim().is_empty())
                        .unwrap_or("")
                        .trim()
                        .to_string()
                })
                .filter(|l| !l.is_empty())
                .unwrap_or_else(|| "(make did not say)".to_string());
            panic!(
                "\n\n  sf_engine's C ABI library is out of date with its sources.\n\n      archive:  {}\n      would rebuild: {}\n\n  Rebuild it:\n      make -C sf_engine abi-lib\n\n",
                archive.display(),
                would
            );
        }
        _ => {}
    }

    println!("cargo:rustc-link-search=native={}", build_dir.display());
    
    // Link the archive (name differs by platform)
    if target_os == "windows" && target_env == "msvc" {
        println!("cargo:rustc-link-lib=static=sf_engine_abi");
    } else {
        println!("cargo:rustc-link-lib=static=sf_engine_abi");
    }

    // The C++ runtime
    if target_os == "macos" {
        println!("cargo:rustc-link-lib=dylib=c++");
    } else if target_env == "msvc" {
        // MSVC has no separate C++ runtime to name
    } else {
        println!("cargo:rustc-link-lib=dylib=stdc++");
    }

    // FFmpeg libraries
    if let Some(ffmpeg) = find_ffmpeg_dir(workspace_root, &target_arch, &target_os) {
        println!("cargo:rustc-link-search=native={}", ffmpeg.display());
    }
    for lib in ["avformat", "avcodec", "swscale", "swresample", "avutil"] {
        println!("cargo:rustc-link-lib={lib}");
    }

    // System frameworks / libraries
    if target_os == "macos" {
        for fw in [
            "CoreFoundation",
            "CoreMedia",
            "CoreVideo",
            "VideoToolbox",
            "Foundation",
            "Metal",
            "QuartzCore",
            "Cocoa",
            "IOSurface",
            "CoreGraphics",
        ] {
            println!("cargo:rustc-link-lib=framework={fw}");
        }
    } else if target_os == "linux" {
        for lib in ["dl", "m", "pthread"] {
            println!("cargo:rustc-link-lib=dylib={lib}");
        }
    } else if target_os == "windows" {
        // Windows system libraries
        for lib in ["Ole32", "OleAut32", "Ws2_32", "Advapi32", "User32", "Gdi32", "Version", "Shlwapi"] {
            println!("cargo:rustc-link-lib={lib}");
        }
    }
}
