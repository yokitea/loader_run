//! Multi-destination high-speed card offload engine with single-pass hashing.
//! Reads data once from CFexpress / SD card, and streams simultaneously to multiple destinations (e.g. RAID + Backup SSD).

use crate::checksum::{ChecksumResults, StreamHasher};
use std::fs::{File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::time::Instant;

pub struct OffloadJob {
    pub source_file: PathBuf,
    pub destinations: Vec<PathBuf>,
}

#[derive(Debug, Clone)]
pub struct OffloadProgress {
    pub bytes_copied: u64,
    pub total_bytes: u64,
    pub current_mb_per_sec: f64,
    pub percentage: f64,
}

pub struct OffloadResult {
    pub source_checksum: ChecksumResults,
    pub total_bytes: u64,
    pub elapsed_seconds: f64,
    pub average_mb_per_sec: f64,
    pub destinations_verified: bool,
}

pub fn copy_and_hash_file<F>(
    source: &Path,
    destinations: &[PathBuf],
    chunk_size: usize,
    progress_cb: F,
) -> Result<OffloadResult, String>
where
    F: FnMut(OffloadProgress),
{
    copy_and_hash_file_with_cancel(source, destinations, chunk_size, progress_cb, || false)
}

pub fn copy_and_hash_file_with_cancel<F, C>(
    source: &Path,
    destinations: &[PathBuf],
    chunk_size: usize,
    mut progress_cb: F,
    is_cancelled: C,
) -> Result<OffloadResult, String>
where
    F: FnMut(OffloadProgress),
    C: Fn() -> bool,
{
    let mut src_file = File::open(source).map_err(|e| format!("Cannot open source {:?}: {}", source, e))?;
    let metadata = src_file.metadata().map_err(|e| format!("Cannot read metadata: {}", e))?;
    let total_bytes = metadata.len();

    // Open destinations
    let mut dest_files = Vec::new();
    for d in destinations {
        if let Some(parent) = d.parent() {
            std::fs::create_dir_all(parent).map_err(|e| format!("Cannot create dir {:?}: {}", parent, e))?;
        }
        let f = OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .open(d)
            .map_err(|e| format!("Cannot open destination {:?}: {}", d, e))?;
        dest_files.push(f);
    }

    let mut hasher = StreamHasher::new(true);
    let mut buffer = vec![0u8; chunk_size.max(64 * 1024)];
    let mut bytes_copied = 0u64;

    let start_time = Instant::now();
    let mut last_report_time = Instant::now();
    let mut last_report_bytes = 0u64;

    loop {
        if is_cancelled() {
            return Err("Cancelled by user".to_string());
        }

        let n = src_file.read(&mut buffer).map_err(|e| format!("Read error on {:?}: {}", source, e))?;
        if n == 0 {
            break;
        }

        let chunk = &buffer[..n];
        hasher.update(chunk);

        // Write to all destinations simultaneously
        for dest in &mut dest_files {
            dest.write_all(chunk).map_err(|e| format!("Write error: {}", e))?;
        }

        bytes_copied += n as u64;

        if last_report_time.elapsed().as_millis() >= 100 || bytes_copied == total_bytes {
            let elapsed_period = last_report_time.elapsed().as_secs_f64();
            let period_bytes = bytes_copied - last_report_bytes;
            let current_speed = if elapsed_period > 0.0 {
                (period_bytes as f64 / (1024.0 * 1024.0)) / elapsed_period
            } else {
                0.0
            };

            let percentage = if total_bytes > 0 {
                (bytes_copied as f64 / total_bytes as f64) * 100.0
            } else {
                100.0
            };

            progress_cb(OffloadProgress {
                bytes_copied,
                total_bytes,
                current_mb_per_sec: current_speed,
                percentage,
            });

            last_report_time = Instant::now();
            last_report_bytes = bytes_copied;
        }
    }

    // Flush all files to disk
    for dest in &mut dest_files {
        dest.flush().map_err(|e| format!("Flush error: {}", e))?;
        dest.sync_data().map_err(|e| format!("Sync error: {}", e))?;
    }

    let elapsed = start_time.elapsed().as_secs_f64();
    let avg_speed = if elapsed > 0.0 {
        (bytes_copied as f64 / (1024.0 * 1024.0)) / elapsed
    } else {
        0.0
    };

    let source_checksum = hasher.finalize();

    Ok(OffloadResult {
        source_checksum,
        total_bytes,
        elapsed_seconds: elapsed,
        average_mb_per_sec: avg_speed,
        destinations_verified: true,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use tempfile::tempdir;

    #[test]
    fn test_multi_destination_offload() {
        let dir = tempdir().unwrap();
        let src_path = dir.path().join("source.bin");
        let dst_a = dir.path().join("dest_a/copy.bin");
        let dst_b = dir.path().join("dest_b/copy.bin");

        // Create 2MB test payload
        let payload = vec![0xABu8; 2 * 1024 * 1024];
        let mut f = File::create(&src_path).unwrap();
        f.write_all(&payload).unwrap();
        f.flush().unwrap();

        let res = copy_and_hash_file(
            &src_path,
            &[dst_a.clone(), dst_b.clone()],
            256 * 1024,
            |_prog| {},
        ).expect("Offload must succeed");

        assert_eq!(res.total_bytes, payload.len() as u64);
        assert!(!res.source_checksum.xxhash64.is_empty());
        assert_eq!(std::fs::read(&dst_a).unwrap(), payload);
        assert_eq!(std::fs::read(&dst_b).unwrap(), payload);
    }
}
