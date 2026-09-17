//! Configuration structures and preset generators for LED Videotron Processors.
//! Supports NovaStar (VX4S, VX600, VX1000) and Colorlight X-series.

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub enum LedScaleMode {
    /// Letterbox / Pillarbox preserving aspect ratio with black margins
    Fit = 0,
    /// Center crop filling the entire LED canvas
    Fill = 1,
    /// 1:1 pixel mapping with customizable X/Y offset
    PixelToPixel = 2,
    /// Direct stretch to target dimensions
    Stretch = 3,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct LedCanvasConfig {
    pub name: String,
    pub input_width: u32,
    pub input_height: u32,
    pub led_width: u32,
    pub led_height: u32,
    pub offset_x: u32,
    pub offset_y: u32,
    pub scale_mode: LedScaleMode,
}

impl Default for LedCanvasConfig {
    fn default() -> Self {
        Self {
            name: "Standard 1080p".to_string(),
            input_width: 1920,
            input_height: 1080,
            led_width: 1920,
            led_height: 1080,
            offset_x: 0,
            offset_y: 0,
            scale_mode: LedScaleMode::Fit,
        }
    }
}

impl LedCanvasConfig {
    pub fn preset_novastar_1536x768() -> Self {
        Self {
            name: "NovaStar 1536x768 (P3.91 Typical Stage)".to_string(),
            input_width: 1920,
            input_height: 1080,
            led_width: 1536,
            led_height: 768,
            offset_x: 0,
            offset_y: 0,
            scale_mode: LedScaleMode::Fill,
        }
    }

    pub fn preset_novastar_2048x1152() -> Self {
        Self {
            name: "NovaStar VX600/1000 Max Canvas".to_string(),
            input_width: 1920,
            input_height: 1080,
            led_width: 2048,
            led_height: 1152,
            offset_x: 0,
            offset_y: 0,
            scale_mode: LedScaleMode::Fit,
        }
    }

    pub fn preset_ultra_wide_2304x640() -> Self {
        Self {
            name: "LED Backdrop 2304x640 (Banner / Backdrop)".to_string(),
            input_width: 1920,
            input_height: 1080,
            led_width: 2304,
            led_height: 640,
            offset_x: 0,
            offset_y: 0,
            scale_mode: LedScaleMode::Fill,
        }
    }
}
