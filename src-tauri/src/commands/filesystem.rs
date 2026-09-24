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
                path: home.clone(),
                is_dir: true,
                project_info: None,
            });

            let downloads = Path::new(&home).join("Downloads");
            if downloads.exists() {
                items.push(FsItem {
                    name: "Downloads".to_string(),
                    path: downloads.to_string_lossy().to_string(),
                    is_dir: true,
                    project_info: None,
                });
            }
        }
        if Path::new("/").exists() {
            items.push(FsItem {
                name: "Root (/) ".to_string(),
                path: "/".to_string(),
                is_dir: true,
                project_info: None,
            });
        }
        if cfg!(target_os = "windows") {
            for drive_letter in b'A'..=b'Z' {
                let drive_str = format!("{}:\\", drive_letter as char);
                if Path::new(&drive_str).exists() {
                    items.push(FsItem {
                        name: format!("Drive ({}:)", drive_letter as char),
                        path: drive_str.replace('\\', "/"),
                        is_dir: true,
                        project_info: None,
                    });
                }
            }
        }
        if cfg!(target_os = "macos") && Path::new("/Volumes").exists() {
            items.push(FsItem {
                name: "Volumes (External Drives)".to_string(),
                path: "/Volumes".to_string(),
                is_dir: true,
                project_info: None,
            });
        }
        #[cfg(target_os = "linux")]
        {
            if Path::new("/run/media").exists() {
                items.push(FsItem {
                    name: "External Drives (/run/media)".to_string(),
                    path: "/run/media".to_string(),
                    is_dir: true,
                    project_info: None,
                });
            }
            if Path::new("/media").exists() {
                items.push(FsItem {
                    name: "Media (/media)".to_string(),
                    path: "/media".to_string(),
                    is_dir: true,
                    project_info: None,
                });
            }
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
        return Err("Path not found".to_string());
    }

    let current_project = detect_project(dir);

    let mut items: Vec<FsItem> = Vec::new();
    let entries = fs::read_dir(dir).map_err(|e| e.to_string())?;

    for entry in entries.flatten() {
        // Python os.scandir().is_dir() follows symlinks; a dangling link
        // reports is_dir() == False but must still be listed.
        let is_dir = entry.path().is_dir();
        // Detect through the joined dir path so symlinked project dirs read
        // their real metadata.json, like Python load_metadata_safe().
        let project_info = if is_dir { detect_project(&dir.join(entry.file_name())) } else { None };
        let entry_path = entry.path().to_string_lossy().replace('\\', "/");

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
pub struct ScanRootParams {
    #[serde(alias = "targetDir", alias = "target_dir")]
    pub target_dir: Option<String>,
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
pub fn scan_root(
    target_dir: Option<String>,
    params: Option<ScanRootParams>,
) -> Result<ScanResult, String> {
    // Python takes {"target_dir"}; App.jsx sends {targetDir}. Accept either direct target_dir or nested params,
    // and match Python by returning zero projects when the dir is unusable.
    let resolved_target = target_dir.or_else(|| params.and_then(|p| p.target_dir));
    let Some(target_dir) = resolved_target else {
        return Ok(ScanResult { projects: Vec::new() });
    };
    let dir = Path::new(&target_dir);
    if !dir.is_dir() {
        return Ok(ScanResult { projects: Vec::new() });
    }

    let mut projects = Vec::new();

    // 1. Check if root itself is a project
    if dir.join("metadata.json").is_file() {
        if let Some(info) = detect_project(dir) {
            projects.push(ScannedProject {
                title: info.title,
                // Python echoes the request path verbatim, un-normalized.
                path: target_dir.clone(),
                r#type: info.r#type,
            });
            return Ok(ScanResult { projects });
        }
    }

    // 2. Scan immediate subdirectories. Python os.path.isdir follows
    // symlinks; os.listdir iteration errors are swallowed -> [] behavior.
    if let Ok(entries) = fs::read_dir(dir) {
        let mut subdirs: Vec<_> = entries
            .flatten()
            .filter(|e| dir.join(e.file_name()).is_dir())
            .collect();
        subdirs.sort_by_key(|e| e.file_name());

        for entry in subdirs {
            // Python load_metadata_safe(d, ...) resolves symlinked dirs.
            if let Some(info) = detect_project(&dir.join(entry.file_name())) {
                projects.push(ScannedProject {
                    title: info.title,
                    path: entry.path().to_string_lossy().replace('\\', "/"),
                    // Python defaults subdir projects to "series", root to "movie".
                    // Only apply the default when metadata.json omits project_type.
                    r#type: {
                        let raw = fs::read_to_string(dir.join(entry.file_name()).join("metadata.json"))
                            .ok()
                            .and_then(|c| serde_json::from_str::<serde_json::Value>(&c).ok())
                            .and_then(|d| d.get("project_metadata")?.get("project_type")?.as_str().map(str::to_string));
                        raw.unwrap_or_else(|| "series".to_string())
                    },
                });
            }
        }
    }

    Ok(ScanResult { projects })
}

#[tauri::command]
pub async fn pick_file_dialog(
    title: Option<String>,
    filter_name: Option<String>,
    extensions: Option<Vec<String>>,
    default_path: Option<String>,
) -> Result<Option<String>, String> {
    tokio::task::spawn_blocking(move || {
        let mut dialog = rfd::FileDialog::new();
        if let Some(ref t) = title {
            dialog = dialog.set_title(t);
        }
        if let Some(ref dp) = default_path {
            let p = Path::new(dp);
            if p.exists() {
                dialog = dialog.set_directory(p);
            }
        } else if let Some(downloads) = dirs::download_dir() {
            if downloads.exists() {
                dialog = dialog.set_directory(&downloads);
            }
        }
        if let Some(ref exts) = extensions {
            let ext_slices: Vec<&str> = exts.iter().map(|s| s.as_str()).collect();
            let name = filter_name.as_deref().unwrap_or("Supported Files");
            dialog = dialog.add_filter(name, &ext_slices);
        }
        let res = dialog.pick_file();
        Ok(res.map(|p| p.to_string_lossy().to_string()))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn pick_folder_dialog(
    title: Option<String>,
    default_path: Option<String>,
) -> Result<Option<String>, String> {
    tokio::task::spawn_blocking(move || {
        let mut dialog = rfd::FileDialog::new();
        if let Some(ref t) = title {
            dialog = dialog.set_title(t);
        }
        if let Some(ref dp) = default_path {
            let p = Path::new(dp);
            if p.exists() {
                dialog = dialog.set_directory(p);
            }
        }
        let res = dialog.pick_folder();
        Ok(res.map(|p| p.to_string_lossy().to_string()))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    use std::sync::atomic::{AtomicU64, Ordering};
    static TEST_COUNTER: AtomicU64 = AtomicU64::new(0);

    fn temp_test_dir() -> std::path::PathBuf {
        let ts = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let counter = TEST_COUNTER.fetch_add(1, Ordering::SeqCst);
        let path = std::env::temp_dir().join(format!("loaderflow_fs_test_{}_{}_{}", std::process::id(), ts, counter));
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
    fn test_list_directory_errors_sort_and_symlinks_match_python() {
        let base = temp_test_dir();
        fs::create_dir_all(base.join("beta")).unwrap();
        fs::create_dir_all(base.join(" 日本 Project")).unwrap();
        fs::write(
            base.join(" 日本 Project").join("metadata.json"),
            r#"{"project_metadata": {"project_title": "JP", "project_type": "movie"}, "clips": []}"#,
        )
        .unwrap();
        fs::write(base.join("a.mov"), b"").unwrap();
        fs::write(base.join("Zeta.txt"), b"").unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::symlink;
            symlink(base.join(" 日本 Project"), base.join("alias_proj")).unwrap();
            symlink(base.join("missing_target"), base.join("dangling.mov")).unwrap();
        }

        let res = list_directory(base.to_str().unwrap().to_string()).unwrap();
        assert_eq!(res.items[0].name, " 日本 Project");
        assert!(res.items[0].project_info.is_some());
        #[cfg(unix)]
        {
            let alias = res.items.iter().find(|i| i.name == "alias_proj").unwrap();
            assert!(alias.is_dir);
            assert_eq!(alias.project_info.as_ref().unwrap().title, "JP");
            let dangling = res.items.iter().find(|i| i.name == "dangling.mov").unwrap();
            assert!(!dangling.is_dir);
            assert!(dangling.project_info.is_none());
        }

        // Error strings match the FastAPI HTTPException detail exactly.
        assert_eq!(list_directory(base.join("nope").to_str().unwrap().to_string()).unwrap_err(), "Path not found");
        assert_eq!(list_directory(String::new()).unwrap().current_path, "");
        if cfg!(target_os = "macos") || cfg!(target_os = "linux") {
            let root = list_directory(String::new()).unwrap();
            assert!(root.items.iter().any(|i| i.name == "Root (/) "));
        }

        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn test_scan_root_parity_with_python() {
        let base = temp_test_dir();
        // Root-with-metadata short-circuits, echoing the path verbatim.
        fs::write(
            base.join("metadata.json"),
            r#"{"project_metadata": {"project_title": "Root Movie"}, "clips": []}"#,
        )
        .unwrap();
        fs::create_dir_all(base.join("Ep01")).unwrap();
        fs::write(
            base.join("Ep01").join("metadata.json"),
            r#"{"project_metadata": {"project_title": "Ep One"}, "clips": []}"#,
        )
        .unwrap();
        let root_only = scan_root(
            Some(base.to_str().unwrap().to_string()),
            None,
        )
        .unwrap();
        assert_eq!(root_only.projects.len(), 1);
        assert_eq!(root_only.projects[0].title, "Root Movie");
        assert_eq!(root_only.projects[0].r#type, "movie");
        assert_eq!(root_only.projects[0].path, base.to_str().unwrap().to_string());

        fs::remove_file(base.join("metadata.json")).unwrap();
        let sub = scan_root(
            None,
            Some(ScanRootParams {
                target_dir: Some(base.to_str().unwrap().to_string()),
            }),
        )
        .unwrap();
        assert_eq!(sub.projects.len(), 1);
        assert_eq!(sub.projects[0].title, "Ep One");
        assert_eq!(sub.projects[0].r#type, "series");

        // Unusable dirs return zero projects, exactly like Python.
        assert!(scan_root(None, None).unwrap().projects.is_empty());
        let gone = base.join("gone").to_str().unwrap().to_string();
        assert!(scan_root(Some(gone), None).unwrap().projects.is_empty());
        // serde alias accepts the Python-side {"target_dir"} key.
        let formatted_path = base.to_str().unwrap().replace('\\', "/");
        let aliased: ScanRootParams = serde_json::from_str(
            &format!(r#"{{"target_dir": "{}"}}"#, formatted_path),
        )
        .unwrap();
        assert_eq!(aliased.target_dir, Some(formatted_path));

        let _ = fs::remove_dir_all(&base);
    }
}
