use crate::audio_resample::AudioDriftResampler;
use crate::sources::{CaptureSourceDescriptor, CaptureSourceType};
use crate::sync_buffer::{AntiJitterFrameSync, RawVideoFrame};
use serde::{Deserialize, Serialize};
use std::sync::{Arc, Mutex};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChannelStatus {
    pub channel_id: usize,
    pub source_id: String,
    pub source_name: String,
    pub is_active: bool,
    pub current_fps: f64,
    pub dropped_frames: u64,
    pub duplicated_frames: u64,
    pub audio_level_db: f32,
    pub is_iso_recording: bool,
}

pub struct CaptureChannel {
    pub id: usize,
    pub descriptor: Option<CaptureSourceDescriptor>,
    pub frame_sync: AntiJitterFrameSync,
    pub audio_resampler: AudioDriftResampler,
    pub is_active: bool,
    pub is_iso_recording: bool,
    pub current_pts: u64,
}

impl CaptureChannel {
    pub fn new(id: usize, target_fps: f64) -> Self {
        Self {
            id,
            descriptor: None,
            frame_sync: AntiJitterFrameSync::new(target_fps),
            audio_resampler: AudioDriftResampler::new(48_000, 2),
            is_active: false,
            is_iso_recording: false,
            current_pts: 0,
        }
    }

    pub fn assign_source(&mut self, source: CaptureSourceDescriptor) {
        self.descriptor = Some(source);
        self.is_active = true;
    }

    pub fn get_next_frame(&mut self, presentation_time_us: u64) -> RawVideoFrame {
        if !self.is_active {
            return self.frame_sync.pull_mixer_frame(presentation_time_us);
        }

        if let Some(ref desc) = self.descriptor {
            if desc.source_type == CaptureSourceType::TestPatternGenerator {
                // Generate procedural SMPTE 75% bars
                return generate_smpte_bars(
                    desc.default_width,
                    desc.default_height,
                    presentation_time_us,
                );
            }
        }

        self.frame_sync.pull_mixer_frame(presentation_time_us)
    }

    pub fn status(&self) -> ChannelStatus {
        let (drops, dups) = self.frame_sync.stats();
        ChannelStatus {
            channel_id: self.id,
            source_id: self
                .descriptor
                .as_ref()
                .map(|d| d.id.clone())
                .unwrap_or_else(|| "none".to_string()),
            source_name: self
                .descriptor
                .as_ref()
                .map(|d| d.name.clone())
                .unwrap_or_else(|| "Offline".to_string()),
            is_active: self.is_active,
            current_fps: 50.0,
            dropped_frames: drops,
            duplicated_frames: dups,
            audio_level_db: -18.0, // Broadcast reference level
            is_iso_recording: self.is_iso_recording,
        }
    }
}

pub struct HybridCapturePipeline {
    pub channels: Vec<Arc<Mutex<CaptureChannel>>>,
    pub master_fps: f64,
}

impl HybridCapturePipeline {
    pub fn new(num_channels: usize, master_fps: f64) -> Self {
        let mut channels = Vec::with_capacity(num_channels);
        for i in 0..num_channels {
            channels.push(Arc::new(Mutex::new(CaptureChannel::new(i, master_fps))));
        }
        Self {
            channels,
            master_fps,
        }
    }

    pub fn get_channel_status(&self, channel_id: usize) -> Option<ChannelStatus> {
        self.channels
            .get(channel_id)
            .map(|c| c.lock().unwrap().status())
    }

    pub fn list_all_statuses(&self) -> Vec<ChannelStatus> {
        self.channels
            .iter()
            .map(|c| c.lock().unwrap().status())
            .collect()
    }
}

/// Generate SMPTE 75% color bars frame in RGBA format
pub fn generate_smpte_bars(width: u32, height: u32, pts: u64) -> RawVideoFrame {
    // 7 standard primary/secondary colors at 75% intensity
    let colors: [[u8; 4]; 7] = [
        [191, 191, 191, 255], // 75% White
        [191, 191, 0, 255],   // Yellow
        [0, 191, 191, 255],   // Cyan
        [0, 191, 0, 255],     // Green
        [191, 0, 191, 255],   // Magenta
        [191, 0, 0, 255],     // Red
        [0, 0, 191, 255],     // Blue
    ];

    let mut data = vec![0u8; (width * height * 4) as usize];
    let bar_width = width / 7;

    for y in 0..height {
        for x in 0..width {
            let col_idx = ((x / bar_width).min(6)) as usize;
            let pixel_offset = ((y * width + x) * 4) as usize;
            data[pixel_offset] = colors[col_idx][0];
            data[pixel_offset + 1] = colors[col_idx][1];
            data[pixel_offset + 2] = colors[col_idx][2];
            data[pixel_offset + 3] = colors[col_idx][3];
        }
    }

    RawVideoFrame {
        frame_number: pts / 20000,
        timestamp_pts: pts,
        width,
        height,
        format: "RGBA".to_string(),
        data,
        is_duplicate: false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_pipeline_channel_initialization() {
        let pipeline = HybridCapturePipeline::new(8, 50.0);
        assert_eq!(pipeline.channels.len(), 8);

        let statuses = pipeline.list_all_statuses();
        assert_eq!(statuses.len(), 8);
        assert_eq!(statuses[0].channel_id, 0);
        assert!(!statuses[0].is_active);
    }

    #[test]
    fn test_smpte_color_bars_generation() {
        let frame = generate_smpte_bars(1920, 1080, 40000);
        assert_eq!(frame.width, 1920);
        assert_eq!(frame.height, 1080);
        assert_eq!(frame.format, "RGBA");
        assert_eq!(frame.data.len(), 1920 * 1080 * 4);

        // Top-left pixel should be 75% White (191, 191, 191, 255)
        assert_eq!(frame.data[0], 191);
        assert_eq!(frame.data[1], 191);
        assert_eq!(frame.data[2], 191);
        assert_eq!(frame.data[3], 255);
    }
}
