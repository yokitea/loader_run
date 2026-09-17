use std::collections::BTreeMap;
use std::path::Path;
use serde_json::Value as JsonValue;
use vf_color::{AscCdl, Lut3D};

#[tauri::command]
pub fn list_luts(custom_dir: Option<String>) -> Result<JsonValue, String> {
    let base_dir = custom_dir.unwrap_or_else(|| {
        let home = std::env::var("HOME").unwrap_or_else(|_| ".".to_string());
        if cfg!(target_os = "macos") {
            format!("{}/Movies/LoaderFlow_LUTs", home)
        } else {
            format!("{}/Videos/LoaderFlow_LUTs", home)
        }
    });

    let base_path = Path::new(&base_dir);
    if !base_path.exists() {
        let _ = std::fs::create_dir_all(base_path);
    }

    let mut categories: BTreeMap<String, Vec<JsonValue>> = BTreeMap::new();

    if let Ok(entries) = std::fs::read_dir(base_path) {
        for entry in entries.flatten() {
            let path = entry.path();
            if path.is_dir() {
                let cat_name = entry.file_name().to_string_lossy().to_string();
                if cat_name.starts_with('.') {
                    continue;
                }
                let mut luts = Vec::new();
                if let Ok(sub_entries) = std::fs::read_dir(&path) {
                    for sub in sub_entries.flatten() {
                        let sub_path = sub.path();
                        if let Some(ext) = sub_path.extension() {
                            let ext_str = ext.to_string_lossy().to_lowercase();
                            if ext_str == "cube" || ext_str == "dat" || ext_str == "3dl" {
                                let filename = sub.file_name().to_string_lossy().to_string();
                                if !filename.starts_with("._") {
                                    let stem = sub_path
                                        .file_stem()
                                        .map(|s| s.to_string_lossy().to_string())
                                        .unwrap_or_else(|| filename.clone());
                                    luts.push(serde_json::json!({
                                        "name": stem.replace('_', " "),
                                        "filename": filename,
                                        "path": sub_path.to_string_lossy().to_string(),
                                        "category": cat_name
                                    }));
                                }
                            }
                        }
                    }
                }
                luts.sort_by(|a, b| a["filename"].as_str().cmp(&b["filename"].as_str()));
                if !luts.is_empty() {
                    categories.insert(cat_name, luts);
                }
            } else if let Some(ext) = path.extension() {
                let ext_str = ext.to_string_lossy().to_lowercase();
                if ext_str == "cube" || ext_str == "dat" || ext_str == "3dl" {
                    let filename = entry.file_name().to_string_lossy().to_string();
                    if !filename.starts_with("._") {
                        let cat_name = "Root".to_string();
                        let stem = path
                            .file_stem()
                            .map(|s| s.to_string_lossy().to_string())
                            .unwrap_or_else(|| filename.clone());
                        categories
                            .entry(cat_name.clone())
                            .or_insert_with(Vec::new)
                            .push(serde_json::json!({
                                "name": stem.replace('_', " "),
                                "filename": filename,
                                "path": path.to_string_lossy().to_string(),
                                "category": cat_name
                            }));
                    }
                }
            }
        }
    }

    let cat_list: Vec<JsonValue> = categories
        .into_iter()
        .map(|(k, v)| {
            serde_json::json!({
                "category": k,
                "luts": v
            })
        })
        .collect();

    Ok(serde_json::json!({
        "base_dir": base_dir,
        "categories": cat_list
    }))
}

#[tauri::command]
pub fn open_lut_folder(custom_dir: Option<String>) -> Result<(), String> {
    let base_dir = custom_dir.unwrap_or_else(|| {
        let home = std::env::var("HOME").unwrap_or_else(|_| ".".to_string());
        if cfg!(target_os = "macos") {
            format!("{}/Movies/LoaderFlow_LUTs", home)
        } else {
            format!("{}/Videos/LoaderFlow_LUTs", home)
        }
    });

    let _ = std::fs::create_dir_all(&base_dir);

    #[cfg(target_os = "macos")]
    let _ = std::process::Command::new("open").arg(&base_dir).spawn();

    #[cfg(target_os = "linux")]
    let _ = std::process::Command::new("xdg-open").arg(&base_dir).spawn();

    #[cfg(target_os = "windows")]
    let _ = std::process::Command::new("explorer").arg(&base_dir).spawn();

    Ok(())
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
}
