pub mod audio_resample;
pub mod pipeline;
pub mod sources;
pub mod sync_buffer;

use lazy_static::lazy_static;
use std::sync::{Arc, Mutex};

pub use audio_resample::AudioDriftResampler;
pub use pipeline::{generate_smpte_bars, CaptureChannel, ChannelStatus, HybridCapturePipeline};
pub use sources::{enumerate_capture_sources, CaptureSourceDescriptor, CaptureSourceType};
pub use sync_buffer::{AntiJitterFrameSync, RawVideoFrame};

lazy_static! {
    pub static ref GLOBAL_CAPTURE_PIPELINE: Arc<Mutex<HybridCapturePipeline>> =
        Arc::new(Mutex::new(HybridCapturePipeline::new(8, 50.0)));
}

pub fn list_sources() -> Vec<CaptureSourceDescriptor> {
    enumerate_capture_sources()
}

pub fn get_channel_statuses() -> Vec<ChannelStatus> {
    GLOBAL_CAPTURE_PIPELINE.lock().unwrap().list_all_statuses()
}

pub fn assign_source_to_channel(channel_id: usize, source_id: &str) -> Result<(), String> {
    let sources = enumerate_capture_sources();
    let found = sources
        .into_iter()
        .find(|s| s.id == source_id)
        .ok_or_else(|| format!("Source not found: {}", source_id))?;

    let pipeline = GLOBAL_CAPTURE_PIPELINE.lock().unwrap();
    if let Some(channel) = pipeline.channels.get(channel_id) {
        channel.lock().unwrap().assign_source(found);
        Ok(())
    } else {
        Err(format!("Invalid channel id: {}", channel_id))
    }
}

pub fn pull_channel_frame(channel_id: usize, pts_us: u64) -> Result<RawVideoFrame, String> {
    let pipeline = GLOBAL_CAPTURE_PIPELINE.lock().unwrap();
    if let Some(channel) = pipeline.channels.get(channel_id) {
        Ok(channel.lock().unwrap().get_next_frame(pts_us))
    } else {
        Err(format!("Invalid channel id: {}", channel_id))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_global_pipeline_and_source_assignment() {
        let sources = list_sources();
        assert!(!sources.is_empty());

        let gen_source = sources
            .iter()
            .find(|s| s.id == "gen://smpte-bars-75")
            .unwrap();
        assign_source_to_channel(0, &gen_source.id).unwrap();

        let statuses = get_channel_statuses();
        assert_eq!(statuses[0].channel_id, 0);
        assert!(statuses[0].is_active);
        assert_eq!(statuses[0].source_id, "gen://smpte-bars-75");

        let frame = pull_channel_frame(0, 1000).unwrap();
        assert_eq!(frame.width, 1920);
        assert_eq!(frame.height, 1080);
        assert_eq!(frame.format, "RGBA");
    }
}
