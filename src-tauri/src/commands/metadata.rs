use serde_json::Value as JsonValue;
use std::path::Path;
use std::fs;

#[tauri::command]
pub fn load_metadata(dest_dir: String) -> Result<JsonValue, String> {
    let path = Path::new(&dest_dir).join("metadata.json");

    if !path.exists() {
        return Ok(serde_json::json!({ "clips": [], "timeline": [] }));
    }

    let content = fs::read_to_string(&path)
        .map_err(|e| format!("Failed to read metadata.json: {}", e))?;

    let data: JsonValue = serde_json::from_str(&content)
        .map_err(|e| format!("Failed to parse metadata.json: {}", e))?;

    Ok(data)
}

#[tauri::command]
pub fn save_metadata(dest_dir: String, project: JsonValue) -> Result<(), String> {
    let path = Path::new(&dest_dir).join("metadata.json");
    let bak_path = Path::new(&dest_dir).join("metadata.json.bak");

    if path.exists() {
        fs::copy(&path, &bak_path)
            .map_err(|e| format!("Failed to create backup: {}", e))?;
    }

    let tmp_path = Path::new(&dest_dir).join(".metadata.json.tmp");
    let content = serde_json::to_string_pretty(&project)
        .map_err(|e| format!("Failed to serialize project: {}", e))?;

    fs::write(&tmp_path, &content)
        .map_err(|e| format!("Failed to write temp file: {}", e))?;

    fs::rename(&tmp_path, &path)
        .map_err(|e| format!("Failed to atomic rename: {}", e))?;

    Ok(())
}

#[tauri::command]
pub fn get_clip_cdl(dest_dir: String, clip_id: String) -> Result<JsonValue, String> {
    let data = load_metadata(dest_dir)?;

    let clips = data.get("clips").and_then(|c| c.as_array()).ok_or("No clips array")?;

    let clip = clips.iter()
        .find(|c| {
            let id = c.get("id").or_else(|| c.get("clip_id"));
            match id {
                Some(JsonValue::String(s)) => s == &clip_id,
                Some(JsonValue::Number(n)) => n.to_string() == clip_id,
                _ => false,
            }
        })
        .ok_or_else(|| format!("Clip not found: {}", clip_id))?;

    // Try multiple CDL field locations
    let cdl = clip.get("cdl")
        .or_else(|| clip.get("cdl_data"))
        .cloned()
        .unwrap_or(serde_json::json!({
            "slope": [1, 1, 1],
            "offset": [0, 0, 0],
            "power": [1, 1, 1],
            "saturation": 1
        }));

    Ok(cdl)
}

#[tauri::command]
pub fn update_clip_cdl(dest_dir: String, clip_id: String, cdl: JsonValue) -> Result<(), String> {
    let mut data = load_metadata(dest_dir.clone())?;

    let clips = data.get_mut("clips").and_then(|c| c.as_array_mut()).ok_or("No clips array")?;

    let clip = clips.iter_mut()
        .find(|c| {
            let id = c.get("id").or_else(|| c.get("clip_id"));
            match id {
                Some(JsonValue::String(s)) => s == &clip_id,
                Some(JsonValue::Number(n)) => n.to_string() == clip_id,
                _ => false,
            }
        })
        .ok_or_else(|| format!("Clip not found: {}", clip_id))?;

    // Write to both cdl and cdl_data for compatibility
    if clip.get("cdl").is_some() {
        clip["cdl"] = cdl.clone();
    }
    if clip.get("cdl_data").is_some() {
        clip["cdl_data"] = cdl;
    }

    save_metadata(dest_dir, data)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn temp_test_dir() -> std::path::PathBuf {
        let ts = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let path = std::env::temp_dir().join(format!("loaderflow_test_{}", ts));
        fs::create_dir_all(&path).unwrap();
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
    fn test_save_and_update_cdl() {
        let dir = temp_test_dir();
        let dir_str = dir.to_str().unwrap().to_string();

        let initial_project = serde_json::json!({
            "project_metadata": {
                "project_title": "Test Production"
            },
            "clips": [
                {
                    "id": "CLIP_001",
                    "path": "/Volumes/krupuk/A001_C001.mov",
                    "cdl": {
                        "slope": [1.0, 1.0, 1.0],
                        "offset": [0.0, 0.0, 0.0],
                        "power": [1.0, 1.0, 1.0],
                        "saturation": 1.0
                    }
                }
            ]
        });

        // 1. Save metadata
        save_metadata(dir_str.clone(), initial_project).unwrap();
        assert!(dir.join("metadata.json").exists());

        // 2. Get CDL
        let cdl = get_clip_cdl(dir_str.clone(), "CLIP_001".to_string()).unwrap();
        assert_eq!(cdl.get("saturation").unwrap().as_f64().unwrap(), 1.0);

        // 3. Update CDL
        let updated_cdl = serde_json::json!({
            "slope": [1.2, 1.1, 0.9],
            "offset": [0.05, 0.02, -0.01],
            "power": [1.0, 1.0, 1.0],
            "saturation": 1.25
        });
        update_clip_cdl(dir_str.clone(), "CLIP_001".to_string(), updated_cdl).unwrap();

        // 4. Verify backup and updated value
        assert!(dir.join("metadata.json.bak").exists());
        let verified = get_clip_cdl(dir_str, "CLIP_001".to_string()).unwrap();
        assert_eq!(verified.get("saturation").unwrap().as_f64().unwrap(), 1.25);

        let _ = fs::remove_dir_all(&dir);
    }
}
