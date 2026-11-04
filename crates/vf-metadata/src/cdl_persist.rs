//! Atomic CDL and look persistence under `.flow_metadata.lock/`.
//!
//! Synchronizes ASC CDL, RGB curves, and custom LUT metadata between
//! `session_looks.json` and `metadata.json` without clobbering loader-only fields.

use crate::document::{write_json_atomic, ProjectLock, METADATA_FILE};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::path::{Path, PathBuf};
use std::time::Duration;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct QuickCdlPayload {
    pub project_dir: PathBuf,
    pub clip_id: String,
    #[serde(default)]
    pub clip_name: Option<String>,
    #[serde(default)]
    pub subclip_index: usize,
    #[serde(default = "default_vec3_ones")]
    pub slope: [f32; 3],
    #[serde(default)]
    pub offset: [f32; 3],
    #[serde(default = "default_vec3_ones")]
    pub power: [f32; 3],
    #[serde(default = "default_one_f32")]
    pub saturation: f32,
    #[serde(default)]
    pub exposure: f32,
    #[serde(default = "default_one_f32")]
    pub contrast: f32,
    #[serde(default = "default_pivot_f32")]
    pub pivot: f32,
    #[serde(default)]
    pub temperature: f32,
    #[serde(default)]
    pub tint: f32,
    #[serde(default)]
    pub highlights: f32,
    #[serde(default)]
    pub shadows: f32,
    #[serde(default)]
    pub log_format: Option<String>,
    #[serde(default)]
    pub curves: Option<Value>,
    #[serde(default)]
    pub custom_lut_name: Option<String>,
    #[serde(default)]
    pub custom_lut_path: Option<String>,
    #[serde(default = "default_one_f32")]
    pub custom_lut_mix: f32,
    #[serde(default)]
    pub notes: String,
}

fn default_vec3_ones() -> [f32; 3] {
    [1.0, 1.0, 1.0]
}

fn default_one_f32() -> f32 {
    1.0
}

fn default_pivot_f32() -> f32 {
    0.18
}

impl Default for QuickCdlPayload {
    fn default() -> Self {
        Self {
            project_dir: PathBuf::new(),
            clip_id: String::new(),
            clip_name: None,
            subclip_index: 0,
            slope: [1.0, 1.0, 1.0],
            offset: [0.0, 0.0, 0.0],
            power: [1.0, 1.0, 1.0],
            saturation: 1.0,
            exposure: 0.0,
            contrast: 1.0,
            pivot: 0.18,
            temperature: 0.0,
            tint: 0.0,
            highlights: 0.0,
            shadows: 0.0,
            log_format: None,
            curves: None,
            custom_lut_name: None,
            custom_lut_path: None,
            custom_lut_mix: 1.0,
            notes: String::new(),
        }
    }
}

/// Checks if the color payload represents a neutral (default) grade.
pub fn is_cdl_neutral(payload: &QuickCdlPayload) -> bool {
    let is_approx = |a: f32, b: f32| (a - b).abs() < 1e-4;

    if !is_approx(payload.slope[0], 1.0)
        || !is_approx(payload.slope[1], 1.0)
        || !is_approx(payload.slope[2], 1.0)
    {
        return false;
    }
    if !is_approx(payload.offset[0], 0.0)
        || !is_approx(payload.offset[1], 0.0)
        || !is_approx(payload.offset[2], 0.0)
    {
        return false;
    }
    if !is_approx(payload.power[0], 1.0)
        || !is_approx(payload.power[1], 1.0)
        || !is_approx(payload.power[2], 1.0)
    {
        return false;
    }
    if !is_approx(payload.saturation, 1.0) {
        return false;
    }
    if !is_approx(payload.exposure, 0.0) {
        return false;
    }
    if !is_approx(payload.contrast, 1.0) {
        return false;
    }
    if !is_approx(payload.temperature, 0.0) {
        return false;
    }
    if !is_approx(payload.tint, 0.0) {
        return false;
    }
    if !is_approx(payload.highlights, 0.0) {
        return false;
    }
    if !is_approx(payload.shadows, 0.0) {
        return false;
    }
    if let Some(lut) = &payload.custom_lut_path {
        if !lut.trim().is_empty() {
            return false;
        }
    }
    if !payload.notes.trim().is_empty() {
        return false;
    }
    if let Some(curves) = &payload.curves {
        if !curves.is_null() && curves != &serde_json::json!({}) {
            return false;
        }
    }
    true
}

/// Atomically persists CDL to both `session_looks.json` and `metadata.json` under `.flow_metadata.lock/`.
/// Returns `Ok(is_neutral)` indicating whether the look was pruned (neutral) or saved.
pub fn save_quick_cdl_atomic(payload: &QuickCdlPayload) -> Result<bool, String> {
    let dest_dir = &payload.project_dir;
    if !dest_dir.exists() {
        return Err(format!(
            "Project directory does not exist: {}",
            dest_dir.display()
        ));
    }

    // 1. Acquire ProjectLock under destination directory
    let _lock = ProjectLock::acquire(dest_dir, "QuickCDL_Native", Duration::from_secs(15))
        .map_err(|e| format!("Lock acquisition failed: {e}"))?;

    let neutral = is_cdl_neutral(payload);

    let cdl_dict = serde_json::json!({
        "slope": payload.slope,
        "offset": payload.offset,
        "power": payload.power,
        "saturation": payload.saturation,
        "exposure": payload.exposure,
        "contrast": payload.contrast,
        "pivot": payload.pivot,
        "temperature": payload.temperature,
        "tint": payload.tint,
        "highlights": payload.highlights,
        "shadows": payload.shadows,
        "clip_name": payload.clip_name.clone().unwrap_or_else(|| payload.clip_id.clone()),
        "log_format": payload.log_format.clone().unwrap_or_default(),
        "curves": payload.curves.clone().unwrap_or(Value::Null),
        "custom_lut_name": payload.custom_lut_name.clone(),
        "custom_lut_path": payload.custom_lut_path.clone(),
        "custom_lut_mix": payload.custom_lut_mix,
        "notes": payload.notes.clone(),
    });

    let clip_id = payload.clip_id.clone();
    let clip_name = payload.clip_name.clone().unwrap_or_else(|| clip_id.clone());
    let stem = Path::new(&clip_id)
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or(&clip_id)
        .to_string();
    let name_stem = Path::new(&clip_name)
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or(&clip_name)
        .to_string();
    let keys_to_affect = vec![
        clip_id.clone(),
        stem.clone(),
        clip_name.clone(),
        name_stem.clone(),
    ];

    // 2. Read-Modify-Write session_looks.json
    let session_looks_path = dest_dir.join("session_looks.json");
    let mut session_looks: Value = if session_looks_path.is_file() {
        std::fs::read_to_string(&session_looks_path)
            .ok()
            .and_then(|s| serde_json::from_str(&s).ok())
            .unwrap_or_else(|| serde_json::json!({}))
    } else {
        serde_json::json!({})
    };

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
    write_json_atomic(&session_looks_path, &session_looks)
        .map_err(|e| format!("Failed writing session_looks.json: {e}"))?;

    // 3. Read-Modify-Write metadata.json preserving all unmodeled keys
    let metadata_path = dest_dir.join(METADATA_FILE);
    if metadata_path.is_file() {
        let content = std::fs::read_to_string(&metadata_path)
            .map_err(|e| format!("Failed reading metadata.json: {e}"))?;
        let mut meta: Value = serde_json::from_str(&content)
            .map_err(|e| format!("Invalid metadata.json JSON: {e}"))?;

        if let Some(clips) = meta.get_mut("clips").and_then(|c| c.as_array_mut()) {
            let mut matched = false;
            for c in clips.iter_mut() {
                let cid = c.get("id").and_then(|v| v.as_str()).unwrap_or("");
                let c_clip_id = c.get("clip_id").and_then(|v| v.as_str()).unwrap_or("");
                let cname = c.get("name").and_then(|v| v.as_str()).unwrap_or("");
                let cstem = Path::new(cname)
                    .file_stem()
                    .and_then(|s| s.to_str())
                    .unwrap_or(cname);

                if keys_to_affect
                    .iter()
                    .any(|k| k == cid || k == c_clip_id || k == cname || k == cstem)
                {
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
                write_json_atomic(&metadata_path, &meta)
                    .map_err(|e| format!("Failed writing metadata.json: {e}"))?;
            }
        }
    }

    Ok(neutral)
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;

    #[test]
    fn test_neutral_cdl_detection() {
        let mut payload = QuickCdlPayload::default();
        assert!(is_cdl_neutral(&payload));

        payload.exposure = 0.5;
        assert!(!is_cdl_neutral(&payload));

        payload.exposure = 0.0;
        payload.saturation = 1.2;
        assert!(!is_cdl_neutral(&payload));

        payload.saturation = 1.0;
        payload.custom_lut_path = Some("C:/LUTs/film.cube".to_string());
        assert!(!is_cdl_neutral(&payload));

        payload.custom_lut_path = None;
        payload.notes = "Warmer look".to_string();
        assert!(!is_cdl_neutral(&payload));

        payload.notes = String::new();
        payload.curves = Some(serde_json::json!({"red": [0.0, 1.0]}));
        assert!(!is_cdl_neutral(&payload));
    }

    #[test]
    fn test_save_quick_cdl_atomic_workflow() {
        let dir = tempdir().unwrap();
        let project_dir = dir.path().to_path_buf();

        // 1. Setup metadata.json with a sample clip
        let metadata_path = project_dir.join("metadata.json");
        let initial_meta = serde_json::json!({
            "project_metadata": { "project_title": "Test Production" },
            "clips": [
                {
                    "id": "A001_C001_1022_001.MOV",
                    "name": "A001_C001_1022_001.MOV",
                    "fps": 24.0,
                    "scene": "10",
                    "take": "1",
                    "custom_loader_field": "do_not_erase_me"
                }
            ]
        });
        std::fs::write(&metadata_path, serde_json::to_string_pretty(&initial_meta).unwrap()).unwrap();

        // 2. Save non-neutral grade
        let mut payload = QuickCdlPayload::default();
        payload.project_dir = project_dir.clone();
        payload.clip_id = "A001_C001_1022_001.MOV".to_string();
        payload.slope = [1.2, 1.0, 0.9];
        payload.exposure = 0.5;
        payload.saturation = 1.1;

        let neutral = save_quick_cdl_atomic(&payload).expect("Save should succeed");
        assert!(!neutral);

        // 3. Verify session_looks.json
        let session_looks_path = project_dir.join("session_looks.json");
        assert!(session_looks_path.is_file());
        let looks_val: Value = serde_json::from_str(&std::fs::read_to_string(&session_looks_path).unwrap()).unwrap();
        assert!(looks_val.get("A001_C001_1022_001.MOV").is_some());
        assert!(looks_val.get("A001_C001_1022_001").is_some());

        // 4. Verify metadata.json updated and preserved unmodeled field
        let meta_val: Value = serde_json::from_str(&std::fs::read_to_string(&metadata_path).unwrap()).unwrap();
        let clip = &meta_val["clips"][0];
        assert_eq!(clip["custom_loader_field"], "do_not_erase_me");
        assert_eq!(clip["cdl_data"]["exposure"], 0.5);
        assert_eq!(clip["cdl"]["exposure"], 0.5);

        // 5. Save neutral grade -> verify pruning
        let mut neutral_payload = QuickCdlPayload::default();
        neutral_payload.project_dir = project_dir.clone();
        neutral_payload.clip_id = "A001_C001_1022_001.MOV".to_string();

        let is_neut = save_quick_cdl_atomic(&neutral_payload).expect("Save neutral should succeed");
        assert!(is_neut);

        let looks_after: Value = serde_json::from_str(&std::fs::read_to_string(&session_looks_path).unwrap()).unwrap();
        assert!(looks_after.get("A001_C001_1022_001.MOV").is_none());
        assert!(looks_after.get("A001_C001_1022_001").is_none());

        let meta_after: Value = serde_json::from_str(&std::fs::read_to_string(&metadata_path).unwrap()).unwrap();
        let clip_after = &meta_after["clips"][0];
        assert_eq!(clip_after["custom_loader_field"], "do_not_erase_me");
        assert!(clip_after.get("cdl_data").is_none());
        assert!(clip_after.get("cdl").is_none());
    }
}
