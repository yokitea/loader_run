use serde::{Deserialize, Serialize};
use std::path::Path;
use std::fs;

#[derive(Debug, Serialize, Deserialize)]
pub struct FsItem {
    pub name: String,
    pub path: String,
    pub is_dir: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub project_info: Option<ProjectInfo>,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct ProjectInfo {
    pub is_project: bool,
    pub title: String,
    #[serde(default)]
    pub r#type: String,
    #[serde(default)]
    pub director: String,
    #[serde(default)]
    pub dop: String,
    #[serde(default)]
    pub shoot_date: String,
    #[serde(default)]
    pub clips_count: usize,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct ListResult {
    pub current_path: String,
    pub parent_path: String,
    pub items: Vec<FsItem>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub current_project: Option<ProjectInfo>,
}

fn detect_project(dir_path: &Path) -> Option<ProjectInfo> {
    let meta_file = dir_path.join("metadata.json");
    if !meta_file.exists() {
        return None;
    }
    let content = fs::read_to_string(&meta_file).ok()?;
    let data: serde_json::Value = serde_json::from_str(&content).ok()?;

    let clips = data.get("clips").and_then(|c| c.as_array()).map(|a| a.len()).unwrap_or(0);
    let folder_name = dir_path.file_name()?.to_str()?.to_string();

    let pm = data.get("project_metadata");

    let title = pm
        .and_then(|p| p.get("project_title"))
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    let title = if title.is_empty() { folder_name.clone() } else { title };

    let r#type = pm
        .and_then(|p| p.get("project_type"))
        .and_then(|v| v.as_str())
        .unwrap_or("movie")
        .to_string();

    let director = pm
        .and_then(|p| p.get("director"))
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();

    let dop = pm
        .and_then(|p| p.get("dop"))
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();

    let shoot_date = pm
        .and_then(|p| p.get("shoot_date"))
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();

    Some(ProjectInfo {
        is_project: true,
        title,
        r#type,
        director,
        dop,
        shoot_date,
        clips_count: clips,
    })
}


#[tauri::command]
pub fn list_directory(path: String) -> Result<ListResult, String> {
    if path.is_empty() {
        let home = dirs::home_dir()
            .map(|p| p.to_string_lossy().to_string())
            .unwrap_or_default();

        let mut items = Vec::new();
        if !home.is_empty() && Path::new(&home).exists() {
            items.push(FsItem {
                name: "Home Folder".to_string(),
                path: home,
                is_dir: true,
                project_info: None,
            });
        }
        if Path::new("/").exists() {
            items.push(FsItem {
                name: "Root (/)".to_string(),
                path: "/".to_string(),
                is_dir: true,
                project_info: None,
            });
        }
        if cfg!(target_os = "macos") && Path::new("/Volumes").exists() {
            items.push(FsItem {
                name: "Volumes (External Drives)".to_string(),
                path: "/Volumes".to_string(),
                is_dir: true,
                project_info: None,
            });
        }

        return Ok(ListResult {
            current_path: String::new(),
            parent_path: String::new(),
            items,
            current_project: None,
        });
    }

    let dir = Path::new(&path);
    if !dir.exists() {
        return Err(format!("Path not found: {}", path));
    }

    let current_project = detect_project(dir);

    let mut items: Vec<FsItem> = Vec::new();
    let entries = fs::read_dir(dir).map_err(|e| format!("Cannot read directory: {}", e))?;

    for entry in entries.flatten() {
        let is_dir = entry.file_type().map(|t| t.is_dir()).unwrap_or(false);
        let entry_path = entry.path().to_string_lossy().replace('\\', "/");
        let project_info = if is_dir { detect_project(&entry.path()) } else { None };

        items.push(FsItem {
            name: entry.file_name().to_string_lossy().to_string(),
            path: entry_path,
            is_dir,
            project_info,
        });
    }

    items.sort_by(|a, b| {
        a.is_dir.cmp(&b.is_dir).reverse()
            .then(a.project_info.is_some().cmp(&b.project_info.is_some()).reverse())
            .then(a.name.to_lowercase().cmp(&b.name.to_lowercase()))
    });

    let parent = dir.parent()
        .map(|p| p.to_string_lossy().replace('\\', "/"))
        .unwrap_or_default();

    Ok(ListResult {
        current_path: path.replace('\\', "/"),
        parent_path: parent,
        items,
        current_project,
    })
}

#[derive(Debug, Serialize, Deserialize)]
pub struct ScannedProject {
    pub title: String,
    pub path: String,
    #[serde(default)]
    pub r#type: String,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct ScanResult {
    pub projects: Vec<ScannedProject>,
}

#[tauri::command]
pub fn scan_root(target_dir: String) -> Result<ScanResult, String> {
    let dir = Path::new(&target_dir);
    if !dir.is_dir() {
        return Ok(ScanResult { projects: Vec::new() });
    }

    let mut projects = Vec::new();

    // 1. Check if root itself is a project
    let root_meta = dir.join("metadata.json");
    if root_meta.is_file() {
        if let Some(info) = detect_project(dir) {
            projects.push(ScannedProject {
                title: info.title,
                path: dir.to_string_lossy().replace('\\', "/"),
                r#type: info.r#type,
            });
            return Ok(ScanResult { projects });
        }
    }

    // 2. Scan immediate subdirectories
    if let Ok(entries) = fs::read_dir(dir) {
        let mut subdirs: Vec<_> = entries
            .flatten()
            .filter(|e| e.file_type().map(|t| t.is_dir()).unwrap_or(false))
            .collect();
        subdirs.sort_by_key(|e| e.file_name());

        for entry in subdirs {
            if let Some(info) = detect_project(&entry.path()) {
                projects.push(ScannedProject {
                    title: info.title,
                    path: entry.path().to_string_lossy().replace('\\', "/"),
                    r#type: info.r#type,
                });
            }
        }
    }

    Ok(ScanResult { projects })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn temp_test_dir() -> std::path::PathBuf {
        let ts = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let path = std::env::temp_dir().join(format!("loaderflow_fs_test_{}", ts));
        fs::create_dir_all(&path).unwrap();
        path
    }

    #[test]
    fn test_list_directory_empty_path() {
        let res = list_directory("".to_string()).unwrap();
        assert!(!res.items.is_empty());
        assert!(res.items.iter().any(|i| i.name.contains("Home") || i.name.contains("Root")));
    }

    #[test]
    fn test_list_directory_and_scan_root() {
        let base = temp_test_dir();
        let proj_dir = base.join("MyProject");
        fs::create_dir_all(&proj_dir).unwrap();

        let meta_content = r#"{
            "project_metadata": {
                "project_title": "Cool Film",
                "project_type": "commercial"
            },
            "clips": [{"id": "1"}, {"id": "2"}]
        }"#;
        fs::write(proj_dir.join("metadata.json"), meta_content).unwrap();

        // 1. Test list_directory inside MyProject
        let list_res = list_directory(proj_dir.to_str().unwrap().to_string()).unwrap();
        assert!(list_res.current_project.is_some());
        let info = list_res.current_project.unwrap();
        assert_eq!(info.title, "Cool Film");
        assert_eq!(info.clips_count, 2);

        // 2. Test scan_root from base directory
        let scan_res = scan_root(base.to_str().unwrap().to_string()).unwrap();
        assert_eq!(scan_res.projects.len(), 1);
        assert_eq!(scan_res.projects[0].title, "Cool Film");

        let _ = fs::remove_dir_all(&base);
    }
}
