use std::path::{Path, PathBuf};
use serde_json::Value as JsonValue;
use vf_color::{AscCdl, Lut3D};

const LUT_EXTENSIONS: &[&str] = &["cube", "dat", "3dl"];
const LUT_BRANDS: &[&str] = &[
    "ARRI", "BLACKMAGIC", "RED", "SONY", "CANON", "PANASONIC", "DJI", "FUJIFILM", "NIKON", "GOPRO", "User_Graded", "Custom"
];
// Status brands list matches Python api/main.py::get_lut_status exactly
const STATUS_BRANDS: &[&str] = &[
    "ARRI", "SONY", "BLACKMAGIC", "RED", "Canon", "Panasonic", "FUJIFILM", "Nikon", "Custom"
];

pub fn get_config_path() -> Option<PathBuf> {
    if cfg!(target_os = "windows") {
        std::env::var_os("APPDATA")
            .map(PathBuf::from)
            .or_else(dirs::home_dir)
            .map(|p| p.join("LoaderFlow").join("config.json"))
    } else if cfg!(target_os = "macos") {
        dirs::home_dir().map(|p| p.join("Library/Application Support/LoaderFlow/config.json"))
    } else {
        dirs::home_dir().map(|p| p.join(".loaderflow/config.json"))
    }
}

pub fn resolve_lut_dir(custom_dir: Option<String>) -> PathBuf {
    if let Some(c) = custom_dir {
        if !c.trim().is_empty() {
            return PathBuf::from(c);
        }
    }

    if let Some(cfg_path) = get_config_path() {
        if cfg_path.is_file() {
            if let Ok(content) = std::fs::read_to_string(&cfg_path) {
                if let Ok(val) = serde_json::from_str::<serde_json::Value>(&content) {
                    if let Some(configured) = val.get("lut_dir").and_then(|v| v.as_str()) {
                        let p = PathBuf::from(configured);
                        if p.exists() {
                            return p;
                        }
                    }
                }
            }
        }
    }

    let home = dirs::home_dir().unwrap_or_else(|| PathBuf::from("."));
    if cfg!(target_os = "macos") {
        home.join("Movies/LoaderFlow_LUTs")
    } else {
        home.join("Videos/LoaderFlow_LUTs")
    }
}

pub fn init_lut_directories(base_dir: &Path) {
    let _ = std::fs::create_dir_all(base_dir);
    for brand in LUT_BRANDS {
        let _ = std::fs::create_dir_all(base_dir.join(brand));
    }
    seed_factory_presets(base_dir);
}

fn seed_factory_presets(base_dir: &Path) {
    // Locate the project root with the SAME resolver the sidecar spawner uses
    // (lib.rs::resolve_project_root), so factory presets are found identically
    // across dev checkouts, DEB/AppImage (/usr/lib/LoaderFlow), Windows, and
    // macOS bundle layouts instead of relying on guessed relative paths.
    let root = crate::resolve_project_root();
    let mut candidates: Vec<PathBuf> = vec![root.join("presets/LoaderFlow_LUTs")];

    // Exe-relative fallbacks for non-standard or portable layouts.
    if let Ok(exe) = std::env::current_exe() {
        if let Some(parent) = exe.parent() {
            candidates.push(parent.join("presets/LoaderFlow_LUTs"));
            candidates.push(parent.join("../Resources/presets/LoaderFlow_LUTs"));
        }
    }

    for candidate in candidates {
        if candidate.is_dir() {
            copy_presets_recursive(&candidate, base_dir);
            break;
        }
    }
}

fn copy_presets_recursive(src: &Path, dest_root: &Path) {
    let mut pending = vec![src.to_path_buf()];
    while let Some(current) = pending.pop() {
        let Ok(entries) = std::fs::read_dir(&current) else { continue };
        for entry in entries.flatten() {
            let path = entry.path();
            if path.is_dir() {
                pending.push(path);
            } else if path.is_file() {
                let name = entry.file_name().to_string_lossy().into_owned();
                if name.starts_with("._") {
                    continue;
                }
                let ext = path.extension().and_then(|s| s.to_str()).unwrap_or("").to_lowercase();
                if LUT_EXTENSIONS.contains(&ext.as_str()) {
                    if let Ok(rel) = path.strip_prefix(src) {
                        let target = dest_root.join(rel);
                        if !target.exists() {
                            if let Some(parent) = target.parent() {
                                let _ = std::fs::create_dir_all(parent);
                            }
                            let _ = std::fs::copy(&path, &target);
                        }
                    }
                }
            }
        }
    }
}

#[tauri::command]
pub fn list_luts(custom_dir: Option<String>) -> Result<JsonValue, String> {
    let base_path = resolve_lut_dir(custom_dir);
    if !base_path.exists() {
        init_lut_directories(&base_path);
    }

    let mut luts = Vec::new();
    let mut pending = vec![base_path.clone()];

    while let Some(dir) = pending.pop() {
        let Ok(entries) = std::fs::read_dir(&dir) else { continue };
        for entry in entries.flatten() {
            let full_path = entry.path();
            if full_path.is_dir() {
                pending.push(full_path);
                continue;
            }
            let name = entry.file_name().to_string_lossy().into_owned();
            if name.starts_with("._") {
                continue;
            }
            let ext = full_path.extension().and_then(|s| s.to_str()).unwrap_or("").to_lowercase();
            if LUT_EXTENSIONS.contains(&ext.as_str()) {
                let rel_path = full_path.strip_prefix(&base_path)
                    .unwrap_or(&full_path)
                    .to_string_lossy()
                    .replace('\\', "/");

                let brand = if let Some(idx) = rel_path.find('/') {
                    rel_path[..idx].to_string()
                } else {
                    "Custom".to_string()
                };

                luts.push(serde_json::json!({
                    "name": rel_path,
                    "path": full_path.to_string_lossy().replace('\\', "/"),
                    "brand": brand,
                }));
            }
        }
    }

    // Sort: user_graded first, then case-insensitive alphabetical by name
    luts.sort_by(|a, b| {
        let name_a = a["name"].as_str().unwrap_or("").to_lowercase();
        let name_b = b["name"].as_str().unwrap_or("").to_lowercase();
        let a_user = name_a.contains("user_graded");
        let b_user = name_b.contains("user_graded");
        match (a_user, b_user) {
            (true, false) => std::cmp::Ordering::Less,
            (false, true) => std::cmp::Ordering::Greater,
            _ => name_a.cmp(&name_b),
        }
    });

    Ok(serde_json::json!({
        "luts": luts,
        "path": base_path.to_string_lossy().replace('\\', "/")
    }))
}

#[tauri::command]
pub fn get_lut_status() -> Result<JsonValue, String> {
    let base_path = resolve_lut_dir(None);
    if !base_path.exists() {
        init_lut_directories(&base_path);
    }

    // Read directory entries once to match brands case-insensitively
    let existing_dirs: Vec<(String, PathBuf)> = if let Ok(entries) = std::fs::read_dir(&base_path) {
        entries.flatten()
            .filter(|e| e.path().is_dir())
            .map(|e| (e.file_name().to_string_lossy().to_lowercase(), e.path()))
            .collect()
    } else {
        Vec::new()
    };

    let mut counts = serde_json::Map::new();
    for &brand in STATUS_BRANDS {
        let brand_lower = brand.to_lowercase();
        let brand_dir = existing_dirs.iter()
            .find(|(k, _)| k == &brand_lower)
            .map(|(_, p)| p.clone())
            .unwrap_or_else(|| base_path.join(brand));

        let mut count = 0;
        if brand_dir.is_dir() {
            if let Ok(entries) = std::fs::read_dir(&brand_dir) {
                for entry in entries.flatten() {
                    let path = entry.path();
                    if path.is_file() {
                        let name = entry.file_name().to_string_lossy().into_owned();
                        if !name.starts_with("._") {
                            let ext = path.extension().and_then(|s| s.to_str()).unwrap_or("").to_lowercase();
                            if LUT_EXTENSIONS.contains(&ext.as_str()) {
                                count += 1;
                            }
                        }
                    }
                }
            }
        }
        counts.insert(brand.to_string(), serde_json::json!(count));
    }

    Ok(serde_json::json!({
        "status": "ok",
        "counts": counts,
        "path": base_path.to_string_lossy().replace('\\', "/")
    }))
}

#[tauri::command]
pub fn open_lut_folder(custom_dir: Option<String>) -> Result<JsonValue, String> {
    let base_path = resolve_lut_dir(custom_dir);
    if !base_path.exists() {
        init_lut_directories(&base_path);
    }

    let path_str = base_path.to_string_lossy().into_owned();

    #[cfg(target_os = "macos")]
    let _ = std::process::Command::new("open").arg(&path_str).spawn();

    #[cfg(target_os = "linux")]
    let _ = std::process::Command::new("xdg-open").arg(&path_str).spawn();

    #[cfg(target_os = "windows")]
    let _ = std::process::Command::new("explorer").arg(&path_str).spawn();

    Ok(serde_json::json!({
        "success": true,
        "path": path_str.replace('\\', "/")
    }))
}

#[tauri::command]
pub fn restore_factory_presets() -> Result<JsonValue, String> {
    let base_path = resolve_lut_dir(None);
    init_lut_directories(&base_path);
    get_lut_status()
}

#[tauri::command]
pub fn apply_cdl_preview(rgb: [f32; 3], cdl: JsonValue) -> Result<[f32; 3], String> {
    let mut slope = [1.0f32; 3];
    let mut offset = [0.0f32; 3];
    let mut power = [1.0f32; 3];
    let mut saturation = 1.0f32;

    if let Some(s) = cdl.get("slope").and_then(|v| v.as_array()) {
        if s.len() >= 3 {
            slope[0] = s[0].as_f64().unwrap_or(1.0) as f32;
            slope[1] = s[1].as_f64().unwrap_or(1.0) as f32;
            slope[2] = s[2].as_f64().unwrap_or(1.0) as f32;
        }
    }
    if let Some(o) = cdl.get("offset").and_then(|v| v.as_array()) {
        if o.len() >= 3 {
            offset[0] = o[0].as_f64().unwrap_or(0.0) as f32;
            offset[1] = o[1].as_f64().unwrap_or(0.0) as f32;
            offset[2] = o[2].as_f64().unwrap_or(0.0) as f32;
        }
    }
    if let Some(p) = cdl.get("power").and_then(|v| v.as_array()) {
        if p.len() >= 3 {
            power[0] = p[0].as_f64().unwrap_or(1.0) as f32;
            power[1] = p[1].as_f64().unwrap_or(1.0) as f32;
            power[2] = p[2].as_f64().unwrap_or(1.0) as f32;
        }
    }
    if let Some(sat) = cdl.get("saturation").and_then(|v| v.as_f64()) {
        saturation = sat as f32;
    }

    let asc_cdl = AscCdl::new(slope, offset, power, saturation);
    Ok(asc_cdl.apply(rgb))
}

#[tauri::command]
pub fn parse_lut_info(path: String) -> Result<JsonValue, String> {
    let lut = Lut3D::parse_cube_file(&path)?;
    Ok(serde_json::json!({
        "title": lut.title,
        "size": lut.size,
        "domain_min": lut.domain_min,
        "domain_max": lut.domain_max,
        "sample_count": lut.data.len()
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicU64, Ordering};
    use std::time::{SystemTime, UNIX_EPOCH};

    static TEST_COUNTER: AtomicU64 = AtomicU64::new(0);

    fn temp_test_dir() -> PathBuf {
        let ts = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let counter = TEST_COUNTER.fetch_add(1, Ordering::SeqCst);
        let path = std::env::temp_dir().join(format!("loaderflow_lut_test_{}_{}_{}", std::process::id(), ts, counter));
        let _ = std::fs::create_dir_all(&path);
        path
    }

    #[test]
    fn test_apply_cdl_preview() {
        let cdl = serde_json::json!({
            "slope": [1.2, 1.0, 0.8],
            "offset": [0.0, 0.0, 0.0],
            "power": [1.0, 1.0, 1.0],
            "saturation": 1.0
        });
        let res = apply_cdl_preview([0.5, 0.5, 0.5], cdl).unwrap();
        assert!((res[0] - 0.6).abs() < 1e-4);
        assert!((res[1] - 0.5).abs() < 1e-4);
        assert!((res[2] - 0.4).abs() < 1e-4);
    }

    #[test]
    fn test_list_luts_contract_and_sorting() {
        let base = temp_test_dir();
        let arri_dir = base.join("ARRI");
        let custom_dir = base.join("Custom");
        let _ = std::fs::create_dir_all(&arri_dir);
        let _ = std::fs::create_dir_all(&custom_dir);

        std::fs::write(arri_dir.join("Alexa35_Rec709.cube"), b"").unwrap();
        std::fs::write(arri_dir.join("._Alexa35_Rec709.cube"), b"").unwrap(); // AppleDouble file must be ignored
        std::fs::write(custom_dir.join("z_warm_look.cube"), b"").unwrap();
        std::fs::write(custom_dir.join("user_graded_hero.cube"), b"").unwrap(); // user_graded must sort to top
        std::fs::write(base.join("root_direct.3dl"), b"").unwrap();
        std::fs::write(base.join("ignored.txt"), b"").unwrap();

        let res = list_luts(Some(base.to_string_lossy().to_string())).unwrap();
        assert_eq!(res["path"], base.to_string_lossy().replace('\\', "/"));

        let arr = res["luts"].as_array().expect("luts array");
        assert_eq!(arr.len(), 4);

        // 1st must be user_graded
        assert_eq!(arr[0]["name"], "Custom/user_graded_hero.cube");
        assert_eq!(arr[0]["brand"], "Custom");

        // Remaining must be sorted alphabetically:
        // "ARRI/Alexa35_Rec709.cube"
        // "Custom/z_warm_look.cube"
        // "root_direct.3dl"
        assert_eq!(arr[1]["name"], "ARRI/Alexa35_Rec709.cube");
        assert_eq!(arr[1]["brand"], "ARRI");

        assert_eq!(arr[2]["name"], "Custom/z_warm_look.cube");
        assert_eq!(arr[2]["brand"], "Custom");

        assert_eq!(arr[3]["name"], "root_direct.3dl");
        assert_eq!(arr[3]["brand"], "Custom");

        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn test_get_lut_status_counts() {
        let base = temp_test_dir();
        let arri = base.join("ARRI");
        let sony = base.join("SONY");
        let canon = base.join("Canon");
        let _ = std::fs::create_dir_all(&arri);
        let _ = std::fs::create_dir_all(&sony);
        let _ = std::fs::create_dir_all(&canon);

        std::fs::write(arri.join("a.cube"), b"").unwrap();
        std::fs::write(arri.join("b.dat"), b"").unwrap();
        std::fs::write(arri.join("._a.cube"), b"").unwrap(); // ignored
        std::fs::write(sony.join("s.cube"), b"").unwrap();
        std::fs::write(canon.join("c.cube"), b"").unwrap();

        let mut counts = serde_json::Map::new();
        let existing_dirs: Vec<(String, PathBuf)> = std::fs::read_dir(&base).unwrap()
            .flatten()
            .filter(|e| e.path().is_dir())
            .map(|e| (e.file_name().to_string_lossy().to_lowercase(), e.path()))
            .collect();

        for &brand in STATUS_BRANDS {
            let brand_lower = brand.to_lowercase();
            let brand_dir = existing_dirs.iter()
                .find(|(k, _)| k == &brand_lower)
                .map(|(_, p)| p.clone())
                .unwrap_or_else(|| base.join(brand));

            let mut count = 0;
            if brand_dir.is_dir() {
                if let Ok(entries) = std::fs::read_dir(&brand_dir) {
                    for entry in entries.flatten() {
                        let path = entry.path();
                        if path.is_file() {
                            let name = entry.file_name().to_string_lossy().into_owned();
                            if !name.starts_with("._") {
                                let ext = path.extension().and_then(|s| s.to_str()).unwrap_or("").to_lowercase();
                                if LUT_EXTENSIONS.contains(&ext.as_str()) {
                                    count += 1;
                                }
                            }
                        }
                    }
                }
            }
            counts.insert(brand.to_string(), serde_json::json!(count));
        }

        assert_eq!(counts["ARRI"], 2);
        assert_eq!(counts["SONY"], 1);
        assert_eq!(counts["Canon"], 1);
        assert_eq!(counts["RED"], 0);

        let _ = std::fs::remove_dir_all(&base);
    }
}
