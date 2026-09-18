//! Native implementation of GET /api/fs/list_videos.

use serde::Serialize;
use serde_json::{json, Value};
use std::{fs, path::Path};

#[derive(Debug, Serialize)]
pub struct VideoReply {
    pub status: u16,
    pub body: Value,
}

// Keep in sync with api/main.py::list_videos. Sidecars such as .rmd are
// deliberately included; AppleDouble files are not.
const VIDEO_EXTENSIONS: &[&str] = &[
    "mov", "mp4", "mxf", "avi", "r3d", "braw", "crm", "ari", "arri",
    "dng", "rmd", "mkv", "wmv", "webm", "flv",
];

fn scan_videos(path: String) -> VideoReply {
    let root = Path::new(&path);
    if !root.exists() {
        return VideoReply { status: 404, body: json!({"detail": "Path not found"}) };
    }
    let mut videos = Vec::new();
    let mut pending = vec![root.to_path_buf()];
    while let Some(dir) = pending.pop() {
        // Python os.walk without onerror skips unreadable directories and
        // returns an empty result when the root is a regular file.
        let Ok(entries) = fs::read_dir(&dir) else { continue };
        let mut children = Vec::new();
        for entry in entries.flatten() {
            let full_path = entry.path();
            if full_path.is_dir() {
                if !full_path.is_symlink() { children.push(full_path); }
                continue;
            }
            let name = entry.file_name().to_string_lossy().into_owned();
            let extension = full_path.extension().and_then(|s| s.to_str())
                .unwrap_or("").to_ascii_lowercase();
            if !name.starts_with("._") && VIDEO_EXTENSIONS.contains(&extension.as_str()) {
                let relative = full_path.strip_prefix(root).unwrap_or(&full_path);
                videos.push(json!({
                    "name": name,
                    "path": full_path.to_string_lossy().replace('\\', "/"),
                    "rel_path": relative.to_string_lossy().replace('\\', "/"),
                }));
            }
        }
        // Process subdirectories in enumeration order, like os.walk.
        pending.extend(children.into_iter().rev());
    }
    videos.sort_by_cached_key(|item| item["name"].as_str().unwrap_or("").to_lowercase());
    VideoReply { status: 200, body: json!({
        "current_path": path.replace('\\', "/"), "videos": videos,
    }) }
}

#[tauri::command]
pub async fn fs_list_videos(path: Option<String>) -> Result<VideoReply, String> {
    let Some(path) = path else {
        return Ok(VideoReply { status: 422, body: json!({"detail": [{
            "type": "missing", "loc": ["query", "path"],
            "msg": "Field required", "input": null,
        }]}) });
    };
    tauri::async_runtime::spawn_blocking(move || scan_videos(path))
        .await.map_err(|error| format!("Video scan worker failed: {error}"))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{fs, path::PathBuf, time::{SystemTime, UNIX_EPOCH}};

    struct Fixture(PathBuf);
    impl Fixture {
        fn new() -> Self {
            let dir = std::env::temp_dir().join(format!("loaderflow-videos-{}-{}",
                std::process::id(), SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()));
            fs::create_dir_all(dir.join("Camera 日本")).unwrap();
            Self(dir)
        }
        fn path(&self) -> String { self.0.to_string_lossy().into_owned() }
    }
    impl Drop for Fixture {
        fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
    }

    #[test]
    fn list_videos_contract() {
        let fixture = Fixture::new();
        for name in ["z.MOV", "Camera 日本/a.BRAW", "Camera 日本/B.r3d", "._ignore.mp4", "notes.txt"] {
            fs::write(fixture.0.join(name), b"").unwrap();
        }
        let reply = scan_videos(fixture.path());
        assert_eq!(reply.status, 200);
        assert_eq!(reply.body["current_path"], fixture.path().replace('\\', "/"));
        let videos = reply.body["videos"].as_array().unwrap();
        assert_eq!(videos.len(), 3);
        assert_eq!(videos[0]["name"], "a.BRAW");
        assert_eq!(videos[0]["rel_path"], "Camera 日本/a.BRAW");
        assert_eq!(videos[0]["path"], fixture.0.join("Camera 日本/a.BRAW").to_string_lossy().replace('\\', "/"));
        assert_eq!(videos[1]["name"], "B.r3d");
        assert_eq!(videos[2]["name"], "z.MOV");
    }

    #[test]
    fn missing_empty_and_file_roots_match_python() {
        let fixture = Fixture::new();
        let missing = scan_videos(fixture.0.join("missing").to_string_lossy().into_owned());
        assert_eq!(missing.status, 404);
        assert_eq!(missing.body, serde_json::json!({"detail": "Path not found"}));
        assert_eq!(scan_videos(String::new()).status, 404);
        assert_eq!(scan_videos(fixture.path()).body["videos"], serde_json::json!([]));
        fs::write(fixture.0.join("clip.mov"), b"").unwrap();
        let file = scan_videos(fixture.0.join("clip.mov").to_string_lossy().into_owned());
        assert_eq!(file.status, 200);
        assert_eq!(file.body["videos"], serde_json::json!([]));
    }

    #[cfg(unix)]
    #[test]
    fn directory_symlinks_are_not_followed_but_file_symlinks_are_listed() {
        use std::os::unix::fs::symlink;
        let fixture = Fixture::new();
        fs::write(fixture.0.join("Camera 日本/original.mov"), b"").unwrap();
        symlink(&fixture.0, fixture.0.join("Camera 日本/loop")).unwrap();
        symlink(fixture.0.join("Camera 日本"), fixture.0.join("directory.mov")).unwrap();
        symlink(fixture.0.join("Camera 日本/original.mov"), fixture.0.join("alias.mov")).unwrap();
        symlink(fixture.0.join("missing"), fixture.0.join("broken.mov")).unwrap();
        let reply = scan_videos(fixture.path());
        let names: Vec<_> = reply.body["videos"].as_array().unwrap().iter()
            .map(|v| v["name"].as_str().unwrap()).collect();
        assert_eq!(names, ["alias.mov", "broken.mov", "original.mov"]);
    }
}
