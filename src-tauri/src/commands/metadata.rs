use serde::{Deserialize, Serialize};
use serde_json::Value as JsonValue;
use std::fs;
use std::io::Write;
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};
use uuid::Uuid;

static TMP_FILE_COUNTER: AtomicU64 = AtomicU64::new(0);

/// Crash-resilient, atomic writer for JSON metadata and session looks.
/// Writes to a unique .tmp file, flushes/syncs to disk (fsync), and atomically replaces the target file.
pub fn save_metadata_atomic(dest_dir: &Path, filename: &str, data: &JsonValue) -> Result<(), String> {
    if !dest_dir.exists() {
        fs::create_dir_all(dest_dir).map_err(|e| format!("Failed to create directory {}: {}", dest_dir.display(), e))?;
    }

    let target_path = dest_dir.join(filename);
    let bak_path = dest_dir.join(format!("{}.bak", filename));

    // 1. Create backup of current target if it exists
    if target_path.exists() {
        let _ = fs::copy(&target_path, &bak_path);
    }

    // 2. Generate unique temp filename to avoid collisions between concurrent writes
    let ts = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
    let counter = TMP_FILE_COUNTER.fetch_add(1, Ordering::SeqCst);
    let tmp_name = format!(".{}.tmp_{}_{}_{}", filename, std::process::id(), ts, counter);
    let tmp_path = dest_dir.join(tmp_name);

    // 3. Serialize and write with explicit sync
    let content = serde_json::to_string_pretty(data)
        .map_err(|e| format!("Failed to serialize {}: {}", filename, e))?;

    let write_res = (|| -> Result<(), std::io::Error> {
        let mut file = fs::File::create(&tmp_path)?;
        file.write_all(content.as_bytes())?;
        file.flush()?;
        file.sync_all()?;
        Ok(())
    })();

    if let Err(e) = write_res {
        let _ = fs::remove_file(&tmp_path);
        return Err(format!("Failed to write temp file {}: {}", tmp_path.display(), e));
    }

    // 4. Atomic rename / replace
    if let Err(e) = fs::rename(&tmp_path, &target_path) {
        let _ = fs::remove_file(&tmp_path);
        return Err(format!("Failed to atomic rename to {}: {}", target_path.display(), e));
    }

    Ok(())
}

/// Robust, corrupt-resilient reader that automatically falls back to .bak if target is damaged.
pub fn load_metadata_safe(dest_dir: &Path, filename: &str) -> JsonValue {
    let target_path = dest_dir.join(filename);
    let bak_path = dest_dir.join(format!("{}.bak", filename));

    // Try reading primary file
    if target_path.is_file() {
        if let Ok(content) = fs::read_to_string(&target_path) {
            if let Ok(data) = serde_json::from_str::<JsonValue>(&content) {
                return data;
            }
        }
    }

    // Primary missing or corrupt -> attempt recovery from backup
    if bak_path.is_file() {
        if let Ok(content) = fs::read_to_string(&bak_path) {
            if let Ok(data) = serde_json::from_str::<JsonValue>(&content) {
                eprintln!("[Notice] Recovered {} from .bak at {}", filename, dest_dir.display());
                return data;
            }
        }
    }

    serde_json::json!({ "project_metadata": {}, "clips": [] })
}

fn reanchor_path(path_str: &str, dest_dir: &str, clip: Option<&JsonValue>) -> String {
    if path_str.is_empty() {
        return String::new();
    }
    let norm = path_str.replace('\\', "/");
    let dest_norm = dest_dir.replace('\\', "/").trim_end_matches('/').to_string();

    // 1. If already under dest_norm and exists on disk, keep it
    if norm.starts_with(&dest_norm) && Path::new(&norm).exists() {
        return norm;
    }

    let known_folders = [
        "/ingested_raw/",
        "/ingested_audio/",
        "/proxies/",
        "/stills/",
        "/export_xml/",
        "/reports/",
        "/davinci_project/",
        "/session_looks/",
    ];

    for folder in &known_folders {
        if let Some(idx) = norm.rfind(folder) {
            let rel_part = &norm[idx + 1..]; // e.g. "stills/PL_BRAW/A001_Thumb.jpg"
            let direct = format!("{}/{}", dest_norm, rel_part);
            if Path::new(&direct).exists() {
                return direct;
            }

            // Basename search in card/category directory
            let basename = Path::new(rel_part).file_name().and_then(|n| n.to_str()).unwrap_or("");
            if !basename.is_empty() {
                let cat = folder.trim_matches('/'); // e.g. "stills" or "proxies"
                let card = clip.and_then(|c| c.get("card")).and_then(|v| v.as_str()).unwrap_or("");
                let ep = clip.and_then(|c| c.get("episode_folder")).and_then(|v| v.as_str()).unwrap_or("");

                // Check cat/card/ep
                if !card.is_empty() && !ep.is_empty() {
                    let cand = format!("{}/{}/{}/{}/{}", dest_norm, cat, card, ep, basename);
                    if Path::new(&cand).exists() {
                        return cand;
                    }
                }
                // Check cat/card
                if !card.is_empty() {
                    let cand = format!("{}/{}/{}/{}", dest_norm, cat, card, basename);
                    if Path::new(&cand).exists() {
                        return cand;
                    }
                }
                // Check cat/ep
                if !ep.is_empty() {
                    let cand = format!("{}/{}/{}/{}", dest_norm, cat, ep, basename);
                    if Path::new(&cand).exists() {
                        return cand;
                    }
                }
                // Check cat direct
                let cand = format!("{}/{}/{}", dest_norm, cat, basename);
                if Path::new(&cand).exists() {
                    return cand;
                }
            }

            return direct;
        }
    }

    // Relative path without leading slash
    if !norm.starts_with('/') && !norm.contains(':') {
        return format!("{}/{}", dest_norm, norm);
    }

    norm
}

#[tauri::command]
pub fn load_metadata(dest_dir: String) -> Result<JsonValue, String> {
    let dir = Path::new(&dest_dir);
    if !dir.exists() {
        return Ok(serde_json::json!({ "project_metadata": {}, "clips": [] }));
    }

    let mut data = load_metadata_safe(dir, "metadata.json");

    if let Some(clips) = data.get_mut("clips").and_then(|c| c.as_array_mut()) {
        // 1. Auto-purge quarantine clips from active shoot list
        clips.retain(|c| {
            let ip = c.get("ingested_path").and_then(|v| v.as_str()).unwrap_or("");
            let pp = c.get("proxy_path").and_then(|v| v.as_str()).unwrap_or("");
            let sp = c.get("still_path").and_then(|v| v.as_str()).unwrap_or("");
            let card = c.get("card").and_then(|v| v.as_str()).unwrap_or("");
            !ip.contains("_quarantine") && !pp.contains("_quarantine") && !sp.contains("_quarantine") && card != "_quarantine"
        });

        // 2. Ensure every clip has a persistent UUID id & dest_dir reference
        let dest_str = dir.to_string_lossy().to_string();
        for c in clips.iter_mut() {
            let has_id = c.get("id").and_then(|v| v.as_str()).map(|s| !s.trim().is_empty()).unwrap_or(false);
            if !has_id {
                c["id"] = JsonValue::String(Uuid::new_v4().to_string());
            }
            c["dest_dir"] = JsonValue::String(dest_str.clone());
        }

        // 3. Volume-Agnostic Re-anchoring for Cross-Drive & Multi-OS Portability
        for c in clips.iter_mut() {
            let clip_ref = c.clone();
            let clip_opt = Some(&clip_ref);

            for field in [
                "ingested_path",
                "proxy_path",
                "still_path",
                "proxy_still_path",
                "preview_still_path",
                "ingest_still_path",
            ] {
                if let Some(old_p) = c.get(field).and_then(|v| v.as_str()) {
                    if !old_p.is_empty() {
                        let new_p = reanchor_path(old_p, &dest_str, clip_opt);
                        c[field] = JsonValue::String(new_p);
                    }
                }
            }

            for dict_field in ["still_paths", "preview_still_paths"] {
                if let Some(dict) = c.get_mut(dict_field).and_then(|v| v.as_object_mut()) {
                    for (_k, v) in dict.iter_mut() {
                        if let Some(old_p) = v.as_str() {
                            if !old_p.is_empty() {
                                *v = JsonValue::String(reanchor_path(old_p, &dest_str, clip_opt));
                            }
                        }
                    }
                }
            }
        }

        // 4. Sort clips alphabetically by filename to guarantee chronological sequence
        clips.sort_by(|a, b| {
            let name_a = a.get("name").and_then(|v| v.as_str()).unwrap_or("").to_lowercase();
            let name_b = b.get("name").and_then(|v| v.as_str()).unwrap_or("").to_lowercase();
            name_a.cmp(&name_b)
        });
    }

    Ok(data)
}

#[tauri::command]
pub fn save_metadata(dest_dir: String, project: JsonValue) -> Result<(), String> {
    save_metadata_atomic(Path::new(&dest_dir), "metadata.json", &project)
}

#[tauri::command]
pub fn load_session_looks(dest_dir: String) -> Result<JsonValue, String> {
    let path = Path::new(&dest_dir).join("session_looks.json");
    if !path.is_file() {
        return Ok(serde_json::json!({}));
    }
    let content = fs::read_to_string(&path).unwrap_or_default();
    let val: JsonValue = serde_json::from_str(&content).unwrap_or_else(|_| serde_json::json!({}));
    Ok(val)
}

fn is_cdl_neutral(val: &JsonValue) -> bool {
    let is_approx = |a: f64, b: f64| (a - b).abs() < 1e-4;

    if let Some(slope) = val.get("slope").and_then(|v| v.as_array()) {
        if slope.len() >= 3 && (!is_approx(slope[0].as_f64().unwrap_or(1.0), 1.0)
            || !is_approx(slope[1].as_f64().unwrap_or(1.0), 1.0)
            || !is_approx(slope[2].as_f64().unwrap_or(1.0), 1.0))
        {
            return false;
        }
    }
    if let Some(offset) = val.get("offset").and_then(|v| v.as_array()) {
        if offset.len() >= 3 && (!is_approx(offset[0].as_f64().unwrap_or(0.0), 0.0)
            || !is_approx(offset[1].as_f64().unwrap_or(0.0), 0.0)
            || !is_approx(offset[2].as_f64().unwrap_or(0.0), 0.0))
        {
            return false;
        }
    }
    if let Some(power) = val.get("power").and_then(|v| v.as_array()) {
        if power.len() >= 3 && (!is_approx(power[0].as_f64().unwrap_or(1.0), 1.0)
            || !is_approx(power[1].as_f64().unwrap_or(1.0), 1.0)
            || !is_approx(power[2].as_f64().unwrap_or(1.0), 1.0))
        {
            return false;
        }
    }
    if let Some(sat) = val.get("saturation").and_then(|v| v.as_f64()) {
        if !is_approx(sat, 1.0) { return false; }
    }
    if let Some(exp) = val.get("exposure").and_then(|v| v.as_f64()) {
        if !is_approx(exp, 0.0) { return false; }
    }
    if let Some(cnt) = val.get("contrast").and_then(|v| v.as_f64()) {
        if !is_approx(cnt, 1.0) { return false; }
    }
    if let Some(lut_path) = val.get("custom_lut_path").and_then(|v| v.as_str()) {
        if !lut_path.trim().is_empty() { return false; }
    }
    if let Some(notes) = val.get("notes").and_then(|v| v.as_str()) {
        if !notes.trim().is_empty() { return false; }
    }
    true
}

#[derive(Debug, Serialize, Deserialize)]
pub struct CDLSavePayload {
    pub dest_dir: String,
    pub clip_id: String,
    #[serde(default)]
    pub clip_name: Option<String>,
    #[serde(default)]
    pub slope: Option<Vec<f64>>,
    #[serde(default)]
    pub offset: Option<Vec<f64>>,
    #[serde(default)]
    pub power: Option<Vec<f64>>,
    #[serde(default)]
    pub saturation: Option<f64>,
    #[serde(default)]
    pub exposure: Option<f64>,
    #[serde(default)]
    pub contrast: Option<f64>,
    #[serde(default)]
    pub pivot: Option<f64>,
    #[serde(default)]
    pub temperature: Option<f64>,
    #[serde(default)]
    pub tint: Option<f64>,
    #[serde(default)]
    pub highlights: Option<f64>,
    #[serde(default)]
    pub shadows: Option<f64>,
    #[serde(default)]
    pub log_format: Option<String>,
    #[serde(default)]
    pub custom_lut_name: Option<String>,
    #[serde(default)]
    pub custom_lut_path: Option<String>,
    #[serde(default)]
    pub custom_lut_mix: Option<f64>,
    #[serde(default)]
    pub notes: Option<String>,
}

#[tauri::command]
pub fn color_cdl_save(payload: CDLSavePayload) -> Result<JsonValue, String> {
    let dest_dir = Path::new(&payload.dest_dir);
    if !dest_dir.exists() {
        return Err(format!("Directory not found: {}", payload.dest_dir));
    }

    let cdl_dict = serde_json::json!({
        "slope": payload.slope.clone().unwrap_or_else(|| vec![1.0, 1.0, 1.0]),
        "offset": payload.offset.clone().unwrap_or_else(|| vec![0.0, 0.0, 0.0]),
        "power": payload.power.clone().unwrap_or_else(|| vec![1.0, 1.0, 1.0]),
        "saturation": payload.saturation.unwrap_or(1.0),
        "exposure": payload.exposure.unwrap_or(0.0),
        "contrast": payload.contrast.unwrap_or(1.0),
        "pivot": payload.pivot.unwrap_or(0.18),
        "temperature": payload.temperature.unwrap_or(0.0),
        "tint": payload.tint.unwrap_or(0.0),
        "highlights": payload.highlights.unwrap_or(0.0),
        "shadows": payload.shadows.unwrap_or(0.0),
        "clip_name": payload.clip_name.clone().unwrap_or_else(|| payload.clip_id.clone()),
        "log_format": payload.log_format.clone().unwrap_or_default(),
        "custom_lut_name": payload.custom_lut_name.clone(),
        "custom_lut_path": payload.custom_lut_path.clone(),
        "custom_lut_mix": payload.custom_lut_mix.unwrap_or(1.0),
        "notes": payload.notes.clone().unwrap_or_default(),
    });

    let neutral = is_cdl_neutral(&cdl_dict);

    // 1. Update session_looks.json
    let mut session_looks = load_session_looks(payload.dest_dir.clone())?;
    if !session_looks.is_object() {
        session_looks = serde_json::json!({});
    }

    let clip_id = payload.clip_id.clone();
    let clip_name = payload.clip_name.clone().unwrap_or_else(|| clip_id.clone());
    let stem = Path::new(&clip_id).file_stem().and_then(|s| s.to_str()).unwrap_or(&clip_id).to_string();
    let name_stem = Path::new(&clip_name).file_stem().and_then(|s| s.to_str()).unwrap_or(&clip_name).to_string();

    let keys_to_affect = vec![clip_id.clone(), stem.clone(), clip_name.clone(), name_stem.clone()];

    if let Some(obj) = session_looks.as_object_mut() {
        if neutral {
            for k in &keys_to_affect {
                obj.remove(k);
            }
        } else {
            for k in &keys_to_affect {
                obj.insert(k.clone(), cdl_dict.clone());
            }
        }
    }

    save_metadata_atomic(dest_dir, "session_looks.json", &session_looks)?;

    // 2. Sync metadata.json
    let mut meta = load_metadata_safe(dest_dir, "metadata.json");
    if let Some(clips) = meta.get_mut("clips").and_then(|c| c.as_array_mut()) {
        let mut matched = false;
        for c in clips.iter_mut() {
            let cid = c.get("id").and_then(|v| v.as_str()).unwrap_or("");
            let cname = c.get("name").and_then(|v| v.as_str()).unwrap_or("");
            let cstem = Path::new(cname).file_stem().and_then(|s| s.to_str()).unwrap_or(cname);

            if keys_to_affect.iter().any(|k| k == cid || k == cname || k == cstem) {
                matched = true;
                if neutral {
                    if let Some(obj) = c.as_object_mut() {
                        obj.remove("cdl_data");
                        obj.remove("cdl_look");
                        obj.remove("cdl");
                    }
                } else {
                    c["cdl_data"] = cdl_dict.clone();
                    c["cdl"] = cdl_dict.clone();
                }
            }
        }
        if matched {
            let _ = save_metadata_atomic(dest_dir, "metadata.json", &meta);
        }
    }

    Ok(serde_json::json!({
        "ok": true,
        "clip_id": payload.clip_id,
        "is_neutral": neutral,
        "looks": session_looks
    }))
}

#[tauri::command]
pub fn get_clip_cdl(dest_dir: String, clip_id: String) -> Result<JsonValue, String> {
    let dir = Path::new(&dest_dir);
    let data = load_metadata_safe(dir, "metadata.json");

    let stem = Path::new(&clip_id).file_stem().and_then(|s| s.to_str()).unwrap_or(&clip_id);

    // 1. Search in metadata.json
    if let Some(clips) = data.get("clips").and_then(|c| c.as_array()) {
        if let Some(clip) = clips.iter().find(|c| {
            let id = c.get("id").and_then(|v| v.as_str()).unwrap_or("");
            let name = c.get("name").and_then(|v| v.as_str()).unwrap_or("");
            let cstem = Path::new(name).file_stem().and_then(|s| s.to_str()).unwrap_or(name);
            id == clip_id || name == clip_id || cstem == stem
        }) {
            if let Some(cdl) = clip.get("cdl_data").or_else(|| clip.get("cdl")) {
                return Ok(cdl.clone());
            }
        }
    }

    // 2. Search in session_looks.json
    let looks = load_session_looks(dest_dir)?;
    if let Some(obj) = looks.as_object() {
        if let Some(l) = obj.get(&clip_id).or_else(|| obj.get(stem)) {
            return Ok(l.clone());
        }
    }

    // 3. Default neutral CDL
    Ok(serde_json::json!({
        "slope": [1.0, 1.0, 1.0],
        "offset": [0.0, 0.0, 0.0],
        "power": [1.0, 1.0, 1.0],
        "saturation": 1.0
    }))
}

#[tauri::command]
pub fn update_clip_cdl(dest_dir: String, clip_id: String, cdl: JsonValue) -> Result<(), String> {
    let dir = Path::new(&dest_dir);
    let mut data = load_metadata_safe(dir, "metadata.json");

    let stem = Path::new(&clip_id).file_stem().and_then(|s| s.to_str()).unwrap_or(&clip_id).to_string();

    // 1. Update metadata.json
    if let Some(clips) = data.get_mut("clips").and_then(|c| c.as_array_mut()) {
        for clip in clips.iter_mut() {
            let id = clip.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let name = clip.get("name").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let cstem = Path::new(&name).file_stem().and_then(|s| s.to_str()).unwrap_or(&name).to_string();

            if id == clip_id || name == clip_id || cstem == stem {
                clip["cdl_data"] = cdl.clone();
                clip["cdl"] = cdl.clone();
            }
        }
    }
    save_metadata_atomic(dir, "metadata.json", &data)?;

    // 2. Update session_looks.json
    let mut session_looks = load_session_looks(dest_dir.clone())?;
    if !session_looks.is_object() {
        session_looks = serde_json::json!({});
    }
    if let Some(obj) = session_looks.as_object_mut() {
        if is_cdl_neutral(&cdl) {
            obj.remove(&clip_id);
            obj.remove(&stem);
        } else {
            obj.insert(clip_id.clone(), cdl.clone());
            obj.insert(stem, cdl);
        }
    }
    save_metadata_atomic(dir, "session_looks.json", &session_looks)?;

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    static TEST_COUNTER: AtomicU64 = AtomicU64::new(0);

    fn temp_test_dir() -> PathBuf {
        let ts = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let counter = TEST_COUNTER.fetch_add(1, Ordering::SeqCst);
        let path = std::env::temp_dir().join(format!("loaderflow_meta_test_{}_{}_{}", std::process::id(), ts, counter));
        let _ = fs::create_dir_all(&path);
        path
    }

    #[test]
    fn test_load_metadata_empty() {
        let dir = temp_test_dir();
        let result = load_metadata(dir.to_str().unwrap().to_string()).unwrap();
        assert_eq!(result.get("clips").unwrap().as_array().unwrap().len(), 0);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_save_atomic_and_corrupt_recovery() {
        let dir = temp_test_dir();
        let dir_str = dir.to_str().unwrap().to_string();

        let initial_project = serde_json::json!({
            "project_metadata": { "project_title": "Atomic Film" },
            "clips": [{ "id": "C1", "name": "A001_C001.mov" }]
        });

        // 1. Save valid metadata
        save_metadata(dir_str.clone(), initial_project).unwrap();
        assert!(dir.join("metadata.json").is_file());

        // 2. Save an update so .bak is created with the previous state
        let updated_project = serde_json::json!({
            "project_metadata": { "project_title": "Atomic Film Updated" },
            "clips": [{ "id": "C1", "name": "A001_C001.mov" }]
        });
        save_metadata(dir_str.clone(), updated_project).unwrap();
        assert!(dir.join("metadata.json.bak").is_file());

        // 3. Corrupt metadata.json to simulate an abrupt power loss / partial write
        fs::write(dir.join("metadata.json"), b"{\"project_metadata\": { truncated json ...").unwrap();

        // 4. load_metadata should auto-recover from .bak!
        let recovered = load_metadata(dir_str).unwrap();
        assert_eq!(recovered["project_metadata"]["project_title"], "Atomic Film");

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_save_and_update_cdl_roundtrip() {
        let dir = temp_test_dir();
        let dir_str = dir.to_str().unwrap().to_string();

        let initial_project = serde_json::json!({
            "project_metadata": { "project_title": "CDL Test" },
            "clips": [
                {
                    "id": "CLIP_001",
                    "name": "A001_C001.mov",
                    "cdl": {
                        "slope": [1.0, 1.0, 1.0],
                        "offset": [0.0, 0.0, 0.0],
                        "power": [1.0, 1.0, 1.0],
                        "saturation": 1.0
                    }
                }
            ]
        });

        save_metadata(dir_str.clone(), initial_project).unwrap();

        // 1. Initial CDL
        let cdl = get_clip_cdl(dir_str.clone(), "CLIP_001".to_string()).unwrap();
        assert_eq!(cdl["saturation"].as_f64().unwrap(), 1.0);

        // 2. Update CDL
        let updated_cdl = serde_json::json!({
            "slope": [1.2, 1.1, 0.9],
            "offset": [0.05, 0.02, -0.01],
            "power": [1.0, 1.0, 1.0],
            "saturation": 1.25
        });
        update_clip_cdl(dir_str.clone(), "CLIP_001".to_string(), updated_cdl).unwrap();

        // 3. Verify in metadata.json and session_looks.json
        let verified = get_clip_cdl(dir_str.clone(), "CLIP_001".to_string()).unwrap();
        assert_eq!(verified["saturation"].as_f64().unwrap(), 1.25);

        let looks = load_session_looks(dir_str.clone()).unwrap();
        assert!(looks.get("CLIP_001").is_some());

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_color_cdl_save_neutral_and_custom() {
        let dir = temp_test_dir();
        let dir_str = dir.to_str().unwrap().to_string();

        let initial = serde_json::json!({
            "project_metadata": { "project_title": "Grade Test" },
            "clips": [{ "id": "CLIP_A", "name": "Take1.mov" }]
        });
        save_metadata(dir_str.clone(), initial).unwrap();

        // 1. Save active grade
        let payload = CDLSavePayload {
            dest_dir: dir_str.clone(),
            clip_id: "CLIP_A".to_string(),
            clip_name: Some("Take1.mov".to_string()),
            slope: Some(vec![1.5, 1.0, 0.8]),
            offset: Some(vec![0.0, 0.0, 0.0]),
            power: Some(vec![1.0, 1.0, 1.0]),
            saturation: Some(1.3),
            exposure: Some(0.5),
            contrast: Some(1.1),
            pivot: Some(0.18),
            temperature: Some(0.0),
            tint: Some(0.0),
            highlights: Some(0.0),
            shadows: Some(0.0),
            log_format: Some("arri_logc3".to_string()),
            custom_lut_name: None,
            custom_lut_path: None,
            custom_lut_mix: Some(1.0),
            notes: Some("Hero shot look".to_string()),
        };

        let res = color_cdl_save(payload).unwrap();
        assert_eq!(res["ok"], true);
        assert_eq!(res["is_neutral"], false);
        assert!(res["looks"]["CLIP_A"].is_object());

        // 2. Save neutral grade -> look removed from session_looks
        let neutral_payload = CDLSavePayload {
            dest_dir: dir_str.clone(),
            clip_id: "CLIP_A".to_string(),
            clip_name: Some("Take1.mov".to_string()),
            slope: Some(vec![1.0, 1.0, 1.0]),
            offset: Some(vec![0.0, 0.0, 0.0]),
            power: Some(vec![1.0, 1.0, 1.0]),
            saturation: Some(1.0),
            exposure: Some(0.0),
            contrast: Some(1.0),
            pivot: Some(0.18),
            temperature: Some(0.0),
            tint: Some(0.0),
            highlights: Some(0.0),
            shadows: Some(0.0),
            log_format: Some("arri_logc3".to_string()),
            custom_lut_name: None,
            custom_lut_path: None,
            custom_lut_mix: Some(1.0),
            notes: None,
        };

        let neutral_res = color_cdl_save(neutral_payload).unwrap();
        assert_eq!(neutral_res["is_neutral"], true);
        assert!(neutral_res["looks"].get("CLIP_A").is_none());

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_quarantine_sanitization_and_sorting() {
        let dir = temp_test_dir();
        let dir_str = dir.to_str().unwrap().to_string();

        let project = serde_json::json!({
            "project_metadata": { "project_title": "Shoot List" },
            "clips": [
                { "name": "B_camera.mov", "ingested_path": "/proj/ingested_raw/CARD_A/B_camera.mov" },
                { "name": "Deleted.mov", "ingested_path": "/proj/_quarantine/Deleted.mov" },
                { "name": "A_camera.mov", "ingested_path": "/proj/ingested_raw/CARD_A/A_camera.mov" }
            ]
        });
        save_metadata(dir_str.clone(), project).unwrap();

        let loaded = load_metadata(dir_str).unwrap();
        let clips = loaded["clips"].as_array().unwrap();

        // Deleted clip in _quarantine must be purged
        assert_eq!(clips.len(), 2);
        // Clips must be sorted alphabetically by name
        assert_eq!(clips[0]["name"], "A_camera.mov");
        assert_eq!(clips[1]["name"], "B_camera.mov");
        // Each clip must have received a valid UUID id
        assert!(clips[0]["id"].as_str().unwrap().len() > 10);
        assert!(clips[1]["id"].as_str().unwrap().len() > 10);

        let _ = fs::remove_dir_all(&dir);
    }
}
