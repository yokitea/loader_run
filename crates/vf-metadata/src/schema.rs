#![allow(non_snake_case)]

use serde::{Deserialize, Serialize};

/// A loader's rating, in the three shapes LoaderFlow writes it.
///
/// **One field, three JSON types, and a schema that only accepts one of them is worse than
/// no schema at all.** The loader writes a string (`"OK"`, `"ALT"`, `"NG"`), a timeline
/// entry writes a number (`5`), and an unrated entry writes `null`. A `String` field failed
/// on the numeric ones, so `FlowProject` could not read the very file it is the contract
/// for. This is the shape the file actually has; `as_text` is how a UI asks for a label
/// without pretending the number was a word.
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
#[serde(untagged)]
pub enum Rating {
    Number(f64),
    Text(String),
    #[default]
    Null,
}

impl Rating {
    /// The rating as a label, for a UI that shows what the loader chose.
    pub fn as_text(&self) -> Option<String> {
        match self {
            Rating::Number(n) => Some(if n.fract() == 0.0 {
                format!("{n:.0}")
            } else {
                format!("{n}")
            }),
            Rating::Text(s) => Some(s.clone()),
            Rating::Null => None,
        }
    }

    /// The rating as a number, for a star count.
    pub fn as_number(&self) -> Option<f64> {
        match self {
            Rating::Number(n) => Some(*n),
            Rating::Text(s) => s.parse().ok(),
            Rating::Null => None,
        }
    }

    pub fn is_null(&self) -> bool {
        matches!(self, Rating::Null)
    }
}

/// `assert_eq!(clip.rating, "OK")` keeps working, which is what the loader's own conformance
/// test writes. The comparison is against the *label*, not against a JSON string.
impl PartialEq<&str> for Rating {
    fn eq(&self, other: &&str) -> bool {
        match self {
            Rating::Text(s) => s == *other,
            Rating::Number(n) => n.fract() == 0.0 && format!("{n:.0}") == *other,
            Rating::Null => false,
        }
    }
}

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
    #[serde(default)]
    pub project_prefix: String,
    #[serde(default)]
    pub cover_still_path: String,
    #[serde(default)]
    pub include_cover: bool,
    #[serde(default)]
    pub report_covers: ReportCovers,
}

/// The three stills LoaderFlow exports for its reports, keyed by report.
#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq)]
pub struct ReportCovers {
    #[serde(default)]
    pub daily: String,
    #[serde(default)]
    pub editor: String,
    #[serde(default)]
    pub global: String,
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
    pub rating: Rating,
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

fn default_one() -> f64 {
    1.0
}
fn default_true() -> bool {
    true
}
fn default_blend() -> String {
    "normal".to_string()
}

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

fn default_vec3_ones() -> [f32; 3] {
    [1.0, 1.0, 1.0]
}
fn default_one_f32() -> f32 {
    1.0
}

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

fn default_none_str() -> String {
    "none".to_string()
}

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
    pub rating: Rating,
    #[serde(default)]
    pub cdl: CDLGrade,
    /// Playback speed rate multiplier (1.0 = 100%, 0.5 = 50% slow-mo, 2.0 = 200% fast forward)
    #[serde(default = "default_speed")]
    pub speed: f64,
    /// Playback reverse flag
    #[serde(default)]
    pub reverse: bool,
}

fn default_v1() -> String {
    "V1".to_string()
}
fn default_fps() -> f64 {
    25.0
}
fn default_speed() -> f64 {
    1.0
}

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
            rating: Rating::Text("OK".to_string()),
            cdl: CDLGrade::default(),
            speed: 1.0,
            reverse: false,
        }
    }
}

/// LoaderFlow's project document, as a **read view**.
///
/// **This is not a document editor.** Serde ignores keys the struct does not name (a clip's
/// `_episode`, `metadata`, `isAudio`; a timeline entry's `mediaId`, `camera`, `scene`), so
/// parsing a project and writing it back would silently delete them. LoaderFlow owns the file;
/// SpeedFlow reads it and writes its own work under `speedflow/`. The day one app rewrites the
/// other's document, this struct needs `#[serde(flatten)] extra` and a merge policy first.
///
/// **`timeline_sequence` is the key LoaderFlow writes.** `timeline` is accepted as an alias
/// because the loader's conformance fixture and some older documents use it, and a contract
/// that refuses a document it used to accept teaches nobody anything. Serialization writes
/// `timeline_sequence`, the current name.
#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq)]
pub struct FlowProject {
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub last_edited_by: String,
    #[serde(default)]
    pub last_edited_time: String,
    #[serde(default)]
    pub project_metadata: ProjectMetadata,
    #[serde(default)]
    pub clips: Vec<MediaClip>,
    #[serde(default, alias = "timeline")]
    pub timeline_sequence: Vec<TimelineClip>,
}

impl FlowProject {
    pub fn from_json_str(json_str: &str) -> Result<Self, serde_json::Error> {
        serde_json::from_str(json_str)
    }

    pub fn to_json_string_pretty(&self) -> Result<String, serde_json::Error> {
        serde_json::to_string_pretty(self)
    }
}

/// Editorial summary exported by SpeedFlow for LoaderFlow DIT review.
///
/// Written to `speedflow/episodes/<Episode>/editorial_summary.json` or
/// `speedflow/reports/editorial_summary.json` without acquiring `.flow_metadata.lock/`.
#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq)]
pub struct EditorialSummaryManifest {
    #[serde(default)]
    pub project_title: String,
    #[serde(default)]
    pub episode: String,
    #[serde(default)]
    pub exported_at: u64,
    #[serde(default)]
    pub cuts: Vec<EditorialCut>,
}

impl EditorialSummaryManifest {
    pub fn from_json_str(json_str: &str) -> Result<Self, serde_json::Error> {
        serde_json::from_str(json_str)
    }

    pub fn to_json_string_pretty(&self) -> Result<String, serde_json::Error> {
        serde_json::to_string_pretty(self)
    }
}

/// A single cut within an editorial summary manifest.
#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq)]
pub struct EditorialCut {
    #[serde(default)]
    pub master_clip_id: String,
    #[serde(default)]
    pub clip_name: String,
    #[serde(default)]
    pub original_scene: String,
    #[serde(default)]
    pub editorial_scene: String,
    #[serde(default)]
    pub editorial_shot: usize,
    #[serde(default)]
    pub subclip_index: usize,
    #[serde(default)]
    pub source_in_frame: i64,
    #[serde(default)]
    pub source_out_frame: i64,
    #[serde(default)]
    pub timeline_start_frame: i64,
    #[serde(default)]
    pub fps: f64,
}
