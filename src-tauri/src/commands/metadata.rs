use vf_metadata::{FlowProject, CDLGrade};
use std::path::Path;
use std::fs;

#[tauri::command]
pub fn load_metadata(dest_dir: String) -> Result<FlowProject, String> {
    let path = Path::new(&dest_dir).join("metadata.json");

    if !path.exists() {
        return Ok(FlowProject::default());
    }

    let content = fs::read_to_string(&path)
        .map_err(|e| format!("Failed to read metadata.json: {}", e))?;

    let project: FlowProject = serde_json::from_str(&content)
        .map_err(|e| format!("Failed to parse metadata.json: {}", e))?;

    Ok(project)
}

#[tauri::command]
pub fn save_metadata(dest_dir: String, project: FlowProject) -> Result<(), String> {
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
pub fn get_clip_cdl(dest_dir: String, clip_id: String) -> Result<CDLGrade, String> {
    let project = load_metadata(dest_dir)?;

    let clip = project.timeline.iter()
        .find(|c| {
            match &c.id {
                serde_json::Value::String(s) => s == &clip_id,
                serde_json::Value::Number(n) => n.to_string() == clip_id,
                _ => false,
            }
        })
        .ok_or_else(|| format!("Clip not found: {}", clip_id))?;

    Ok(clip.cdl.clone())
}

#[tauri::command]
pub fn update_clip_cdl(dest_dir: String, clip_id: String, cdl: CDLGrade) -> Result<(), String> {
    let mut project = load_metadata(dest_dir.clone())?;

    let clip = project.timeline.iter_mut()
        .find(|c| {
            match &c.id {
                serde_json::Value::String(s) => s == &clip_id,
                serde_json::Value::Number(n) => n.to_string() == clip_id,
                _ => false,
            }
        })
        .ok_or_else(|| format!("Clip not found: {}", clip_id))?;

    clip.cdl = cdl;

    save_metadata(dest_dir, project)
}
