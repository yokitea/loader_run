#![allow(non_snake_case)]

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq)]
pub struct ProjectMetadata {
    pub project_title: String,
    #[serde(default)]
    pub project_type: String,
    #[serde(default)]
    pub episode: String,
    #[serde(default)]
    pub project_code: String,
    #[serde(default)]
    pub director: String,
    #[serde(default)]
    pub dop: String,
    #[serde(default)]
    pub ph_studio: String,
    #[serde(default)]
    pub editor: String,
    #[serde(default)]
    pub loader: String,
    #[serde(default)]
    pub shoot_date: String,
    #[serde(default)]
    pub location: String,
    #[serde(default)]
    pub project_dirs: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq)]
pub struct MediaClip {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub original_path: String,
    #[serde(default)]
    pub ingested_path: String,
    #[serde(default)]
    pub proxy_path: String,
    #[serde(default)]
    pub still_path: String,
    #[serde(default)]
    pub checksum: String,
    #[serde(default)]
    pub duration_seconds: f64,
    #[serde(default)]
    pub resolution: String,
    #[serde(default)]
    pub fps: f64,
    #[serde(default)]
    pub fps_str: String,
    #[serde(default)]
    pub start_tc: String,
    #[serde(default)]
    pub end_tc: String,
    #[serde(default)]
    pub card: String,
    #[serde(default)]
    pub scene: String,
    #[serde(default)]
    pub shot: String,
    #[serde(default)]
    pub take: String,
    #[serde(default)]
    pub rating: String,
    #[serde(default)]
    pub notes: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Transform {
    #[serde(default = "default_one")]
    pub scale: f64,
    #[serde(default = "default_one")]
    pub scaleX: f64,
    #[serde(default = "default_one")]
    pub scaleY: f64,
    #[serde(default = "default_true")]
    pub uniformScale: bool,
    #[serde(default)]
    pub posX: f64,
    #[serde(default)]
    pub posY: f64,
    #[serde(default)]
    pub rotation: f64,
    #[serde(default)]
    pub flipH: bool,
    #[serde(default)]
    pub flipV: bool,
    #[serde(default)]
    pub cropLeft: f64,
    #[serde(default)]
    pub cropRight: f64,
    #[serde(default)]
    pub cropTop: f64,
    #[serde(default)]
    pub cropBottom: f64,
    #[serde(default = "default_one")]
    pub opacity: f64,
    #[serde(default = "default_blend")]
    pub blendMode: String,
}

fn default_one() -> f64 { 1.0 }
fn default_true() -> bool { true }
fn default_blend() -> String { "normal".to_string() }

impl Default for Transform {
    fn default() -> Self {
        Self {
            scale: 1.0,
            scaleX: 1.0,
            scaleY: 1.0,
            uniformScale: true,
            posX: 0.0,
            posY: 0.0,
            rotation: 0.0,
            flipH: false,
            flipV: false,
            cropLeft: 0.0,
            cropRight: 0.0,
            cropTop: 0.0,
            cropBottom: 0.0,
            opacity: 1.0,
            blendMode: "normal".to_string(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CDLGrade {
    #[serde(default = "default_vec3_ones")]
    pub slope: [f32; 3],
    #[serde(default)]
    pub offset: [f32; 3],
    #[serde(default = "default_vec3_ones")]
    pub power: [f32; 3],
    #[serde(default = "default_one_f32")]
    pub saturation: f32,
    #[serde(default)]
    pub custom_lut_path: Option<String>,
}

fn default_vec3_ones() -> [f32; 3] { [1.0, 1.0, 1.0] }
fn default_one_f32() -> f32 { 1.0 }

impl Default for CDLGrade {
    fn default() -> Self {
        Self {
            slope: [1.0, 1.0, 1.0],
            offset: [0.0, 0.0, 0.0],
            power: [1.0, 1.0, 1.0],
            saturation: 1.0,
            custom_lut_path: None,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq)]
pub struct TransitionConfig {
    #[serde(default = "default_none_str")]
    pub r#type: String,
    #[serde(default)]
    pub durationMs: u64,
}

fn default_none_str() -> String { "none".to_string() }

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct TimelineClip {
    #[serde(default)]
    pub id: serde_json::Value,
    pub name: String,
    #[serde(default)]
    pub videoPath: String,
    #[serde(default)]
    pub sourceIn: f64,
    #[serde(default)]
    pub sourceOut: f64,
    #[serde(default)]
    pub timelineStart: f64,
    #[serde(default)]
    pub timelineEnd: f64,
    #[serde(default = "default_v1")]
    pub track: String,
    #[serde(default = "default_fps")]
    pub fps: f64,
    #[serde(default)]
    pub transform: Transform,
    #[serde(default)]
    pub transitionAfter: TransitionConfig,
    #[serde(default)]
    pub fadeIn: TransitionConfig,
    #[serde(default)]
    pub fadeOut: TransitionConfig,
    #[serde(default)]
    pub rating: String,
    #[serde(default)]
    pub cdl: CDLGrade,
    /// Playback speed rate multiplier (1.0 = 100%, 0.5 = 50% slow-mo, 2.0 = 200% fast forward)
    #[serde(default = "default_speed")]
    pub speed: f64,
    /// Playback reverse flag
    #[serde(default)]
    pub reverse: bool,
}

fn default_v1() -> String { "V1".to_string() }
fn default_fps() -> f64 { 25.0 }
fn default_speed() -> f64 { 1.0 }

impl Default for TimelineClip {
    fn default() -> Self {
        Self {
            id: serde_json::Value::Null,
            name: String::new(),
            videoPath: String::new(),
            sourceIn: 0.0,
            sourceOut: 0.0,
            timelineStart: 0.0,
            timelineEnd: 0.0,
            track: "V1".to_string(),
            fps: 25.0,
            transform: Transform::default(),
            transitionAfter: TransitionConfig::default(),
            fadeIn: TransitionConfig::default(),
            fadeOut: TransitionConfig::default(),
            rating: "OK".to_string(),
            cdl: CDLGrade::default(),
            speed: 1.0,
            reverse: false,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq)]
pub struct FlowProject {
    pub project_metadata: ProjectMetadata,
    #[serde(default)]
    pub clips: Vec<MediaClip>,
    #[serde(default)]
    pub timeline: Vec<TimelineClip>,
}

impl FlowProject {
    pub fn from_json_str(json_str: &str) -> Result<Self, serde_json::Error> {
        serde_json::from_str(json_str)
    }

    pub fn to_json_string_pretty(&self) -> Result<String, serde_json::Error> {
        serde_json::to_string_pretty(self)
    }
}
