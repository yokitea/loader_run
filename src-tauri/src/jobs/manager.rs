use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::sync::{Arc, OnceLock, RwLock};

/// Grace period (ms) between SIGTERM and SIGKILL in [`kill_pid`] so child
/// processes can shut down cleanly before being force-killed (P2-9).
const KILL_GRACE_MS: u64 = 500;

/// Upper bound on tracked jobs. Once exceeded, finished jobs (completed /
/// cancelled / error) are dropped so the map stays bounded; running jobs are
/// never evicted (P2-9).
const MAX_TRACKED_JOBS: usize = 200;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DestinationProgress {
    pub status: String,
    pub progress: f64,
    pub description: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct JobState {
    pub job_id: String,
    pub job_type: String, // "ingest", "transcode", "generic"
    pub overall_status: String, // "running", "completed", "cancelled", "error"
    #[serde(default)]
    pub status: String, // Mirror of overall_status for transcode UI parity
    pub progress: f64,
    pub description: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub eta: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub destinations: Option<HashMap<String, DestinationProgress>>,
    #[serde(default)]
    pub transcode_log: Vec<String>,
    pub cancel_requested: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    #[serde(skip)]
    pub child_pids: Vec<u32>,
}

pub struct JobManager {
    jobs: Arc<RwLock<HashMap<String, JobState>>>,
}

static INSTANCE: OnceLock<JobManager> = OnceLock::new();

impl JobManager {
    pub fn new() -> Self {
        Self {
            jobs: Arc::new(RwLock::new(HashMap::new())),
        }
    }

    pub fn global() -> &'static JobManager {
        INSTANCE.get_or_init(Self::new)
    }

    pub fn register_job(
        &self,
        job_id: String,
        job_type: String,
        description: String,
        destinations: Option<Vec<String>>,
    ) {
        let mut dest_map = None;
        if let Some(dests) = destinations {
            let mut map = HashMap::new();
            for d in dests {
                map.insert(
                    d,
                    DestinationProgress {
                        status: "running".to_string(),
                        progress: 0.0,
                        description: "Waiting...".to_string(),
                    },
                );
            }
            dest_map = Some(map);
        }

        let state = JobState {
            job_id: job_id.clone(),
            job_type,
            overall_status: "running".to_string(),
            status: "running".to_string(),
            progress: 0.0,
            description,
            eta: None,
            destinations: dest_map,
            transcode_log: Vec::new(),
            cancel_requested: false,
            error: None,
            child_pids: Vec::new(),
        };

        if let Ok(mut guard) = self.jobs.write() {
            guard.insert(job_id, state);
            // Bound the job map (P2-9): once we exceed the cap, drop finished
            // jobs so the map does not grow unbounded. Running jobs are kept.
            if guard.len() > MAX_TRACKED_JOBS {
                guard.retain(|_, j| j.overall_status == "running");
            }
        }
    }

    pub fn register_child_pid(&self, job_id: &str, pid: u32) {
        if let Ok(mut guard) = self.jobs.write() {
            if let Some(job) = guard.get_mut(job_id) {
                if !job.child_pids.contains(&pid) {
                    job.child_pids.push(pid);
                }
            }
        }
    }

    pub fn update_progress(
        &self,
        job_id: &str,
        status: Option<&str>,
        progress: Option<f64>,
        description: Option<&str>,
        eta: Option<&str>,
    ) {
        if let Ok(mut guard) = self.jobs.write() {
            if let Some(job) = guard.get_mut(job_id) {
                if let Some(st) = status {
                    job.overall_status = st.to_string();
                    job.status = st.to_string();
                }
                if let Some(p) = progress {
                    job.progress = p.clamp(0.0, 100.0);
                }
                if let Some(desc) = description {
                    job.description = desc.to_string();
                }
                if let Some(e) = eta {
                    job.eta = Some(e.to_string());
                }
            }
        }
    }

    pub fn update_destination_progress(
        &self,
        job_id: &str,
        dest: &str,
        status: &str,
        progress: f64,
        description: &str,
    ) {
        if let Ok(mut guard) = self.jobs.write() {
            if let Some(job) = guard.get_mut(job_id) {
                if let Some(dest_map) = &mut job.destinations {
                    dest_map.insert(
                        dest.to_string(),
                        DestinationProgress {
                            status: status.to_string(),
                            progress: progress.clamp(0.0, 100.0),
                            description: description.to_string(),
                        },
                    );

                    // Compute aggregate progress across destinations
                    if !dest_map.is_empty() {
                        let total: f64 = dest_map.values().map(|d| d.progress).sum();
                        job.progress = (total / dest_map.len() as f64).clamp(0.0, 100.0);
                    }
                }
            }
        }
    }

    pub fn append_transcode_log(&self, job_id: &str, line: String) {
        if let Ok(mut guard) = self.jobs.write() {
            if let Some(job) = guard.get_mut(job_id) {
                job.transcode_log.push(line);
            }
        }
    }

    pub fn is_cancel_requested(&self, job_id: &str) -> bool {
        if let Ok(guard) = self.jobs.read() {
            if let Some(job) = guard.get(job_id) {
                return job.cancel_requested;
            }
        }
        false
    }

    pub fn request_cancel(&self, job_id: &str) -> bool {
        let mut pids_to_kill = Vec::new();
        let mut found = false;

        if let Ok(mut guard) = self.jobs.write() {
            if let Some(job) = guard.get_mut(job_id) {
                found = true;
                job.cancel_requested = true;
                job.overall_status = "cancelled".to_string();
                job.status = "cancelled".to_string();
                job.description = "Operation cancelled by user.".to_string();

                if let Some(dest_map) = &mut job.destinations {
                    for entry in dest_map.values_mut() {
                        if entry.status == "running" {
                            entry.status = "cancelled".to_string();
                            entry.description = "Cancelled by user.".to_string();
                        }
                    }
                }

                pids_to_kill = job.child_pids.clone();
                job.child_pids.clear();
            }
        }

        for pid in pids_to_kill {
            kill_pid(pid);
        }

        found
    }

    pub fn complete_job(&self, job_id: &str, description: Option<&str>) {
        if let Ok(mut guard) = self.jobs.write() {
            if let Some(job) = guard.get_mut(job_id) {
                job.overall_status = "completed".to_string();
                job.status = "completed".to_string();
                job.progress = 100.0;
                if let Some(desc) = description {
                    job.description = desc.to_string();
                }
                if let Some(dest_map) = &mut job.destinations {
                    for entry in dest_map.values_mut() {
                        if entry.status == "running" {
                            entry.status = "completed".to_string();
                            entry.progress = 100.0;
                        }
                    }
                }
                job.child_pids.clear();
            }
        }
    }

    pub fn fail_job(&self, job_id: &str, error_msg: &str) {
        let mut pids_to_kill = Vec::new();
        if let Ok(mut guard) = self.jobs.write() {
            if let Some(job) = guard.get_mut(job_id) {
                job.overall_status = "error".to_string();
                job.status = "error".to_string();
                job.error = Some(error_msg.to_string());
                job.description = format!("Error: {}", error_msg);
                pids_to_kill = job.child_pids.clone();
                job.child_pids.clear();
            }
        }
        for pid in pids_to_kill {
            kill_pid(pid);
        }
    }

    pub fn get_job_status(&self, job_id: &str) -> Option<JobState> {
        if let Ok(guard) = self.jobs.read() {
            guard.get(job_id).cloned()
        } else {
            None
        }
    }

    pub fn kill_all_active(&self) {
        let mut pids = Vec::new();
        if let Ok(mut guard) = self.jobs.write() {
            for job in guard.values_mut() {
                if job.overall_status == "running" {
                    job.overall_status = "cancelled".to_string();
                    job.status = "cancelled".to_string();
                    job.cancel_requested = true;
                    pids.extend(job.child_pids.drain(..));
                }
            }
        }
        for pid in pids {
            kill_pid(pid);
        }
    }
}

pub fn kill_pid(pid: u32) {
    if pid == 0 {
        return;
    }
    #[cfg(unix)]
    {
        // Try gentle SIGTERM first
        let _ = std::process::Command::new("kill")
            .arg("-TERM")
            .arg(pid.to_string())
            .output();
        // Grace period (P2-9): give the process a moment to handle SIGTERM and
        // exit cleanly before we force-kill it. Without this the SIGKILL lands
        // immediately and the graceful shutdown never gets a chance to run.
        std::thread::sleep(std::time::Duration::from_millis(KILL_GRACE_MS));
        // Send SIGKILL to ensure no zombie processes remain
        let _ = std::process::Command::new("kill")
            .arg("-9")
            .arg(pid.to_string())
            .output();
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let mut cmd = std::process::Command::new("taskkill");
        cmd.creation_flags(0x08000000);
        let _ = cmd.args(&["/F", "/PID", &pid.to_string()]).output();
    }
}
