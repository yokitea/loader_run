use serde::{Deserialize, Serialize};
use std::process::Command;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub enum CaptureSourceType {
    DeckLinkSdi,
    DeckLinkHdmi,
    UvcUsb,
    NdiNetwork,
    ScreenCaptureKit,
    TestPatternGenerator,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CaptureSourceDescriptor {
    pub id: String,
    pub name: String,
    pub source_type: CaptureSourceType,
    pub default_width: u32,
    pub default_height: u32,
    pub default_fps: f64,
    pub formats_supported: Vec<String>,
    pub is_available: bool,
}

/// Enumerate available capture devices on host system
pub fn enumerate_capture_sources() -> Vec<CaptureSourceDescriptor> {
    let mut sources = Vec::new();

    // 1. Built-in SMPTE Color Bar Test Generator (Always Available)
    sources.push(CaptureSourceDescriptor {
        id: "gen://smpte-bars-75".to_string(),
        name: "SMPTE 75% Color Bars + 1kHz Tone".to_string(),
        source_type: CaptureSourceType::TestPatternGenerator,
        default_width: 1920,
        default_height: 1080,
        default_fps: 50.0,
        formats_supported: vec!["RGBA".to_string(), "UYVY".to_string()],
        is_available: true,
    });

    // 2. ScreenCaptureKit / Desktop Presenter Grab
    #[cfg(target_os = "macos")]
    {
        sources.push(CaptureSourceDescriptor {
            id: "screen://primary-display".to_string(),
            name: "macOS ScreenCaptureKit (Primary Display)".to_string(),
            source_type: CaptureSourceType::ScreenCaptureKit,
            default_width: 1920,
            default_height: 1080,
            default_fps: 60.0,
            formats_supported: vec!["BGRA".to_string(), "RGBA".to_string()],
            is_available: true,
        });
    }

    // 3. Blackmagic DeckLink SDI Inputs
    // Check if DeckLink hardware engine is discoverable
    let dl_devices = vf_decklink::list_devices().unwrap_or(serde_json::json!({ "devices": [] }));
    if let Some(dev_list) = dl_devices.get("devices").and_then(|d| d.as_array()) {
        for (idx, dev) in dev_list.iter().enumerate() {
            let name = dev
                .get("name")
                .and_then(|n| n.as_str())
                .unwrap_or("DeckLink Device");
            sources.push(CaptureSourceDescriptor {
                id: format!("decklink://input-{}", idx),
                name: format!("DeckLink SDI/HDMI: {}", name),
                source_type: CaptureSourceType::DeckLinkSdi,
                default_width: 1920,
                default_height: 1080,
                default_fps: 50.0,
                formats_supported: vec!["v210".to_string(), "UYVY".to_string(), "RGBA".to_string()],
                is_available: true,
            });
        }
    }

    // 4. UVC Devices (AVFoundation on macOS / MediaFoundation on Windows)
    #[cfg(target_os = "macos")]
    {
        let uvc_list = list_macos_avfoundation_devices();
        for uvc in uvc_list {
            sources.push(uvc);
        }
    }

    // 5. NDI LAN Receiver
    sources.push(CaptureSourceDescriptor {
        id: "ndi://network-feed".to_string(),
        name: "NDI Network Receiver (Auto-Discovery)".to_string(),
        source_type: CaptureSourceType::NdiNetwork,
        default_width: 1920,
        default_height: 1080,
        default_fps: 59.94,
        formats_supported: vec!["UYVY".to_string(), "RGBA".to_string()],
        is_available: true,
    });

    sources
}

#[cfg(target_os = "macos")]
fn list_macos_avfoundation_devices() -> Vec<CaptureSourceDescriptor> {
    let mut uvc_devices = Vec::new();

    // Query system_profiler SPCameraDataType
    if let Ok(output) = Command::new("system_profiler")
        .arg("SPCameraDataType")
        .output()
    {
        if output.status.success() {
            let text = String::from_utf8_lossy(&output.stdout);
            for line in text.lines() {
                let trimmed = line.trim();
                if trimmed.ends_with(':')
                    && !trimmed.starts_with("Camera:")
                    && !trimmed.contains("SPCamera")
                {
                    let dev_name = trimmed.trim_end_matches(':');
                    uvc_devices.push(CaptureSourceDescriptor {
                        id: format!("uvc://{}", dev_name.replace(' ', "_")),
                        name: format!("UVC: {}", dev_name),
                        source_type: CaptureSourceType::UvcUsb,
                        default_width: 1920,
                        default_height: 1080,
                        default_fps: 60.0,
                        formats_supported: vec![
                            "NV12".to_string(),
                            "MJPEG".to_string(),
                            "RGBA".to_string(),
                        ],
                        is_available: true,
                    });
                }
            }
        }
    }

    if uvc_devices.is_empty() {
        // Fallback generic USB Cam Link entry
        uvc_devices.push(CaptureSourceDescriptor {
            id: "uvc://usb-video-capture-generic".to_string(),
            name: "USB Video Capture Dongle (MS2109 / Cam Link)".to_string(),
            source_type: CaptureSourceType::UvcUsb,
            default_width: 1920,
            default_height: 1080,
            default_fps: 60.0,
            formats_supported: vec!["NV12".to_string(), "MJPEG".to_string(), "RGBA".to_string()],
            is_available: true,
        });
    }

    uvc_devices
}

#[cfg(not(target_os = "macos"))]
fn list_macos_avfoundation_devices() -> Vec<CaptureSourceDescriptor> {
    Vec::new()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_enumeration_includes_generator_and_ndi() {
        let sources = enumerate_capture_sources();
        assert!(!sources.is_empty());
        assert!(sources
            .iter()
            .any(|s| s.source_type == CaptureSourceType::TestPatternGenerator));
        assert!(sources
            .iter()
            .any(|s| s.source_type == CaptureSourceType::NdiNetwork));
    }
}
