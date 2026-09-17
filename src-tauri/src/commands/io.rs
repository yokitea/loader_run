use std::io::Read;
use serde_json::Value as JsonValue;
use vf_io::StreamHasher;
use vf_io::mhl::{MhlFileEntry, MhlManifestOptions, generate_ascmhl_v2};

#[tauri::command]
pub fn hash_file_checksum(path: String) -> Result<JsonValue, String> {
    let mut file = std::fs::File::open(&path)
        .map_err(|e| format!("Cannot open file {:?}: {}", path, e))?;

    let mut hasher = StreamHasher::new(true);
    let mut buffer = vec![0u8; 1024 * 1024]; // 1MB chunked buffer

    loop {
        let n = file.read(&mut buffer).map_err(|e| format!("Read error: {}", e))?;
        if n == 0 {
            break;
        }
        hasher.update(&buffer[..n]);
    }

    let res = hasher.finalize();
    Ok(serde_json::json!({
        "path": path,
        "xxhash64": res.xxhash64,
        "md5": res.md5,
        "sha1": res.sha1
    }))
}

#[tauri::command]
pub fn generate_mhl(entries: Vec<JsonValue>, creator_name: Option<String>) -> Result<String, String> {
    let mhl_entries: Vec<MhlFileEntry> = entries
        .into_iter()
        .map(|v| MhlFileEntry {
            relative_path: v.get("path").or_else(|| v.get("relative_path")).and_then(|p| p.as_str()).unwrap_or("").to_string(),
            size_bytes: v.get("size").or_else(|| v.get("size_bytes")).and_then(|s| s.as_u64()).unwrap_or(0),
            xxhash64: v.get("xxhash64").and_then(|h| h.as_str()).unwrap_or("").to_string(),
            md5: v.get("md5").and_then(|h| h.as_str()).unwrap_or("").to_string(),
            sha1: v.get("sha1").and_then(|h| h.as_str()).map(|s| s.to_string()),
        })
        .collect();

    let mut opts = MhlManifestOptions::default();
    if let Some(name) = creator_name {
        opts.creator_tool = name;
    }

    Ok(generate_ascmhl_v2(&mhl_entries, &opts))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_hash_file_checksum() {
        use std::time::{SystemTime, UNIX_EPOCH};
        let ts = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let path = std::env::temp_dir().join(format!("loaderflow_hash_test_{}.txt", ts));
        std::fs::write(&path, b"LoaderFlow Studio Fast Hashing Test Data 12345").unwrap();

        let res = hash_file_checksum(path.to_str().unwrap().to_string()).unwrap();
        assert!(res.get("xxhash64").is_some());
        assert!(res.get("md5").is_some());
        let _ = std::fs::remove_file(path);
    }
}
