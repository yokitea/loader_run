use crate::jobs::JobManager;
use serde_json::Value;
use std::path::PathBuf;
use std::time::Duration;

const BACKEND_PORT: u16 = 8000;

/// Structured failure for `job_get_status`, serialized across the IPC bridge so
/// the webview can map each failure mode to the correct HTTP status. A stringly
/// typed error used to collapse "sidecar is down" and "job does not exist" into
/// the same "Job not found", so a crashed backend masqueraded as a lost job and
/// the UI polled forever for a job that could never appear.
#[derive(serde::Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum JobStatusError {
    /// Sidecar process unreachable: down, still booting, or not answering.
    BackendUnavailable { detail: String },
    /// Sidecar is up and answered 404 for this job id.
    JobNotFound,
    /// Sidecar answered with another non-2xx status.
    SidecarError { status: u16, detail: String },
    /// Failure inside the native layer itself.
    Internal { detail: String },
}

#[tauri::command]
pub async fn job_get_status(job_id: String) -> Result<Value, JobStatusError> {
    // 1. Check native Rust JobManager first (0ms latency, zero HTTP overhead)
    if let Some(state) = JobManager::global().get_job_status(&job_id) {
        return serde_json::to_value(state).map_err(|e| JobStatusError::Internal {
            detail: format!("failed to serialize native job state: {}", e),
        });
    }

    // 2. Fallback to Python FastAPI sidecar if not found in native memory.
    //    Async reqwest, same contract as `invoke_backend`: Tauri runs sync
    //    commands on the main thread (a 1500ms stall per poll tick froze the
    //    webview), and reqwest::blocking dropped on an async worker panics.
    let url = format!("http://127.0.0.1:{}/api/status/{}", BACKEND_PORT, job_id);
    let client = reqwest::Client::builder()
        .timeout(Duration::from_millis(1500))
        .build()
        .map_err(|e| JobStatusError::Internal {
            detail: format!("backend client build failed: {}", e),
        })?;

    match client.get(&url).send().await {
        Ok(res) => {
            let status = res.status();
            if status.is_success() {
                let text = res.text().await.map_err(|e| JobStatusError::SidecarError {
                    status: status.as_u16(),
                    detail: format!("failed to read sidecar response body: {}", e),
                })?;
                let body: Value = serde_json::from_str(&text).unwrap_or_else(|_| Value::String(text));
                Ok(body)
            } else if status.as_u16() == 404 {
                Err(JobStatusError::JobNotFound)
            } else {
                Err(JobStatusError::SidecarError {
                    status: status.as_u16(),
                    detail: format!("sidecar returned error status: {}", status),
                })
            }
        }
        Err(e) => Err(JobStatusError::BackendUnavailable {
            detail: format!("sidecar at {} unreachable: {}", url, e),
        }),
    }
}

#[tauri::command]
pub async fn job_cancel(job_id: String) -> Result<Value, String> {
    // 1. Signal cancellation and terminate child processes in native JobManager
    let native_cancelled = JobManager::global().request_cancel(&job_id);

    // 2. Also signal sidecar cancellation in case this job is running in Python.
    //    Async reqwest like job_get_status so a dead sidecar cannot stall the
    //    main thread. Both endpoints are best-effort mirrors of the native path;
    //    a completed response (even 404/500) proves the sidecar is alive.
    let mut sidecar_reached = false;
    if let Ok(client) = reqwest::Client::builder()
        .timeout(Duration::from_millis(600))
        .build()
    {
        // Attempt ingest cancel endpoint
        let ingest_url = format!("http://127.0.0.1:{}/api/ingest/cancel/{}", BACKEND_PORT, job_id);
        if client.post(&ingest_url).send().await.is_ok() {
            sidecar_reached = true;
        }

        // Attempt transcode cancel endpoint
        let transcode_url = format!("http://127.0.0.1:{}/api/transcode/cancel", BACKEND_PORT);
        let transcode_body = serde_json::json!({ "job_id": job_id }).to_string();
        if client
            .post(&transcode_url)
            .header("Content-Type", "application/json")
            .body(transcode_body)
            .send()
            .await
            .is_ok()
        {
            sidecar_reached = true;
        }
    }

    // Only claim success when something actually received the cancellation.
    // Previously this returned Ok unconditionally, so a dead sidecar plus a
    // job that was never tracked natively reported "cancelled" while nothing
    // was cancelled.
    if !native_cancelled && !sidecar_reached {
        return Err(format!(
            "BACKEND_UNAVAILABLE: job {} is not tracked natively and the sidecar did not answer",
            job_id
        ));
    }

    Ok(serde_json::json!({ "status": "cancelled" }))
}

#[tauri::command]
pub fn start_offload_job(
    job_id: String,
    source_file: String,
    destinations: Vec<String>,
) -> Result<Value, String> {
    let src_path = PathBuf::from(&source_file);
    if !src_path.exists() {
        return Err(format!("Source file does not exist: {}", source_file));
    }
    if destinations.is_empty() {
        return Err("At least one destination path is required".to_string());
    }

    let dest_paths: Vec<PathBuf> = destinations.iter().map(PathBuf::from).collect();

    JobManager::global().register_job(
        job_id.clone(),
        "ingest".to_string(),
        format!("Copying {}...", src_path.file_name().and_then(|f| f.to_str()).unwrap_or("")),
        Some(destinations.clone()),
    );

    let j_id = job_id.clone();
    let j_id_progress = job_id.clone();
    let dests_clone = destinations.clone();

    std::thread::spawn(move || {
        let is_cancelled = || JobManager::global().is_cancel_requested(&j_id);

        let res = vf_io::offload::copy_and_hash_file_with_cancel(
            &src_path,
            &dest_paths,
            1024 * 1024, // 1MB chunk size
            move |prog| {
                for d in &dests_clone {
                    JobManager::global().update_destination_progress(
                        &j_id_progress,
                        d,
                        "running",
                        prog.percentage,
                        &format!("{:.1} MB/s", prog.current_mb_per_sec),
                    );
                }
            },
            is_cancelled,
        );

        match res {
            Ok(_) => {
                JobManager::global().complete_job(&j_id, Some("Offload completed successfully."));
            }
            Err(e) => {
                if is_cancelled() {
                    JobManager::global().request_cancel(&j_id);
                } else {
                    JobManager::global().fail_job(&j_id, &e);
                }
                // Cleanup partial files on destination
                for d in &dest_paths {
                    if d.exists() {
                        let _ = std::fs::remove_file(d);
                    }
                }
            }
        }
    });

    Ok(serde_json::json!({
        "job_id": job_id,
        "status": "running"
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs::File;
    use std::io::Write;
    use std::sync::atomic::{AtomicU64, Ordering};

    static TEST_COUNTER: AtomicU64 = AtomicU64::new(1);

    fn temp_test_dir(label: &str) -> PathBuf {
        let n = TEST_COUNTER.fetch_add(1, Ordering::SeqCst);
        let dir = std::env::temp_dir().join(format!(
            "loaderflow_jobs_{}_{}_{}",
            label,
            std::process::id(),
            n
        ));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn test_job_manager_lifecycle_and_cancel() {
        let jm = JobManager::new();
        let job_id = "test-job-1".to_string();

        jm.register_job(
            job_id.clone(),
            "transcode".to_string(),
            "Starting transcode".to_string(),
            None,
        );

        let st = jm.get_job_status(&job_id).expect("Job should exist");
        assert_eq!(st.overall_status, "running");
        assert_eq!(st.status, "running");
        assert_eq!(st.progress, 0.0);

        jm.update_progress(&job_id, Some("running"), Some(45.5), Some("Rendering frame 100"), Some("2m"));
        let st2 = jm.get_job_status(&job_id).unwrap();
        assert_eq!(st2.progress, 45.5);
        assert_eq!(st2.eta.as_deref(), Some("2m"));

        // Test cancel
        let cancelled = jm.request_cancel(&job_id);
        assert!(cancelled);
        assert!(jm.is_cancel_requested(&job_id));
        let st3 = jm.get_job_status(&job_id).unwrap();
        assert_eq!(st3.overall_status, "cancelled");
        assert_eq!(st3.status, "cancelled");
    }

    #[test]
    fn test_job_manager_destinations_aggregate() {
        let jm = JobManager::new();
        let job_id = "test-ingest-1".to_string();
        let dests = vec!["/dest/A".to_string(), "/dest/B".to_string()];

        jm.register_job(
            job_id.clone(),
            "ingest".to_string(),
            "Copying files".to_string(),
            Some(dests.clone()),
        );

        jm.update_destination_progress(&job_id, "/dest/A", "running", 50.0, "50 MB/s");
        jm.update_destination_progress(&job_id, "/dest/B", "running", 100.0, "100 MB/s");

        let st = jm.get_job_status(&job_id).unwrap();
        assert_eq!(st.progress, 75.0); // (50 + 100) / 2
        let dest_map = st.destinations.unwrap();
        assert_eq!(dest_map["/dest/A"].progress, 50.0);
        assert_eq!(dest_map["/dest/B"].progress, 100.0);

        jm.complete_job(&job_id, Some("Ingest done"));
        let st_done = jm.get_job_status(&job_id).unwrap();
        assert_eq!(st_done.overall_status, "completed");
        assert_eq!(st_done.status, "completed");
        assert_eq!(st_done.progress, 100.0);
    }

    #[test]
    fn test_native_offload_job_execution() {
        let dir = temp_test_dir("offload");
        let src_file = dir.join("src.bin");
        let dst_1 = dir.join("dst1/out.bin");
        let dst_2 = dir.join("dst2/out.bin");

        let payload = vec![0xEEu8; 1024 * 1024]; // 1MB
        let mut f = File::create(&src_file).unwrap();
        f.write_all(&payload).unwrap();
        f.flush().unwrap();

        let job_id = format!("job-offload-{}", std::process::id());
        let res = start_offload_job(
            job_id.clone(),
            src_file.to_string_lossy().to_string(),
            vec![
                dst_1.to_string_lossy().to_string(),
                dst_2.to_string_lossy().to_string(),
            ],
        )
        .expect("start_offload_job should succeed");

        assert_eq!(res["status"], "running");

        // Wait up to 5 seconds for completion
        let start = std::time::Instant::now();
        loop {
            if let Some(st) = JobManager::global().get_job_status(&job_id) {
                if st.overall_status == "completed" {
                    break;
                }
                if st.overall_status == "error" {
                    panic!("Job failed: {:?}", st.error);
                }
            }
            if start.elapsed().as_secs() > 5 {
                panic!("Offload timed out");
            }
            std::thread::sleep(Duration::from_millis(50));
        }

        assert_eq!(std::fs::read(&dst_1).unwrap(), payload);
        assert_eq!(std::fs::read(&dst_2).unwrap(), payload);

        let _ = std::fs::remove_dir_all(&dir);
    }
}
