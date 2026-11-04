//! The shared project document, edited without destroying what LoaderFlow wrote.
//!
//! `metadata.json` is not a schema-owned file. LoaderFlow writes a Python dictionary with
//! loader-only keys (`metadata`, `_episode`, `cdl`, `still_paths`, report fields), and serde
//! drops every key a typed struct does not name. A read view is enough for playback; a writer
//! needs the original JSON.
//!
//! This module keeps that original `serde_json::Value`, changes only the editorial fields
//! SpeedFlow is allowed to own, and writes the result through a lock plus an atomic replace.
//! Unknown keys, unknown clip keys and unknown nested keys survive because they are never
//! deserialized into a narrower type.
//!
//! ## What this module does *not* do
//!
//! * It does not move media. Commit/path planning is a separate operation.
//! * It does not write `timeline_sequence`, `session_looks.json`, `cdl`, `still_paths`, or a
//!   LoaderFlow report field.
//! * It does not invent a value for a clip it cannot match. A missing or ambiguous key is
//!   reported, not guessed.
//!
//! ## Lock protocol
//!
//! `<project>/.flow_metadata.lock/` is created with `mkdir`, which is atomic on every
//! platform this application targets. The owner writes `owner.json` inside it. A second
//! writer waits, then fails with `WouldBlock` rather than overwriting the first writer's
//! merge. A lock older than [`LOCK_STALE_AFTER`] is treated as a crashed writer and may be
//! broken. LoaderFlow has to implement the same directory-and-owner protocol; the contract
//! document is the shared specification.

use crate::schema::Rating;
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const METADATA_FILE: &str = "metadata.json";
pub const LOCK_DIR_NAME: &str = ".flow_metadata.lock";
pub const LOCK_STALE_AFTER: Duration = Duration::from_secs(120);

static TEMP_COUNTER: AtomicU64 = AtomicU64::new(0);

#[derive(Debug)]
pub enum DocumentError {
    Io(io::Error),
    Json(serde_json::Error),
    NotAnObject,
    ClipsNotArray,
}

impl std::fmt::Display for DocumentError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Io(error) => write!(f, "{error}"),
            Self::Json(error) => write!(f, "invalid project JSON: {error}"),
            Self::NotAnObject => write!(f, "the project document must be a JSON object"),
            Self::ClipsNotArray => write!(f, "the project document's `clips` must be an array"),
        }
    }
}

impl std::error::Error for DocumentError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Io(error) => Some(error),
            Self::Json(error) => Some(error),
            Self::NotAnObject | Self::ClipsNotArray => None,
        }
    }
}

impl From<io::Error> for DocumentError {
    fn from(error: io::Error) -> Self {
        Self::Io(error)
    }
}

impl From<serde_json::Error> for DocumentError {
    fn from(error: serde_json::Error) -> Self {
        Self::Json(error)
    }
}

/// Whether the project is a movie or a series.
///
/// LoaderFlow writes `project_type` as a plain string. A missing or unknown value is a movie,
/// because that is the shape that has no episode layer; it is not treated as a series with no
/// episodes.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ProjectKind {
    Movie,
    Series,
}

/// One episode, counted from the clips that actually carry it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Episode {
    /// The folder LoaderFlow uses, always normalised to `Episode_<label>`.
    pub folder: String,
    /// The label without the folder prefix, for a picker.
    pub label: String,
    /// Every clip tagged with this episode, committed or still in `_inbox`.
    pub clips: usize,
    /// Clips tagged with this episode whose media is still in staging.
    pub staged: usize,
}

impl Episode {
    /// An episode can be opened only when at least one clip has reached its final folder.
    pub fn is_committed(&self) -> bool {
        self.clips > self.staged
    }
}

/// The fields SpeedFlow's metadata editor may change.
///
/// `None` means "leave this field alone"; `Some("")` means "clear it". Every field is mirrored
/// into LoaderFlow's `metadata` object so the shoot list and the reports read the same value.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct EditorialUpdate {
    /// `id`, `clip_id`, `card|name`, or `ingested_path`. A bare filename is not accepted.
    pub clip: String,
    pub episode: Option<String>,
    pub scene: Option<String>,
    pub shot: Option<String>,
    pub take: Option<String>,
    pub rating: Option<Rating>,
    pub notes: Option<String>,
}

impl EditorialUpdate {
    pub fn new(clip: impl Into<String>) -> Self {
        Self {
            clip: clip.into(),
            ..Self::default()
        }
    }

    pub fn is_empty(&self) -> bool {
        self.episode.is_none()
            && self.scene.is_none()
            && self.shot.is_none()
            && self.take.is_none()
            && self.rating.is_none()
            && self.notes.is_none()
    }
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct ApplyReport {
    pub updated: usize,
    pub missing: Vec<String>,
    pub ambiguous: Vec<String>,
}

/// Why a clip key did not identify exactly one record.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ClipLookupError {
    Missing(String),
    Ambiguous(String),
}

impl std::fmt::Display for ClipLookupError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Missing(key) => write!(f, "no clip matches '{key}'"),
            Self::Ambiguous(key) => write!(f, "'{key}' matches more than one clip"),
        }
    }
}

impl std::error::Error for ClipLookupError {}

/// LoaderFlow's project document, as JSON.
#[derive(Debug, Clone)]
pub struct ProjectDocument {
    value: Value,
}

impl ProjectDocument {
    /// Parse a document and check only the shape this module relies on.
    pub fn from_json_str(text: &str) -> Result<Self, DocumentError> {
        let value: Value = serde_json::from_str(text)?;
        Self::from_value(value)
    }

    pub fn from_value(value: Value) -> Result<Self, DocumentError> {
        let object = value.as_object().ok_or(DocumentError::NotAnObject)?;
        if let Some(clips) = object.get("clips") {
            if !clips.is_array() {
                return Err(DocumentError::ClipsNotArray);
            }
        }
        Ok(Self { value })
    }

    pub fn read(root: &Path) -> Result<Self, DocumentError> {
        let path = root.join(METADATA_FILE);
        let text = fs::read_to_string(&path).map_err(|error| {
            DocumentError::Io(io::Error::new(
                error.kind(),
                format!("{}: {error}", path.display()),
            ))
        })?;
        Self::from_json_str(&text)
    }

    pub fn value(&self) -> &Value {
        &self.value
    }

    pub fn into_value(self) -> Value {
        self.value
    }

    pub fn project_type(&self) -> &str {
        self.value
            .pointer("/project_metadata/project_type")
            .and_then(Value::as_str)
            .unwrap_or("")
    }

    pub fn kind(&self) -> ProjectKind {
        if self.project_type().eq_ignore_ascii_case("series") {
            ProjectKind::Series
        } else {
            ProjectKind::Movie
        }
    }

    pub fn clips(&self) -> &[Value] {
        self.value
            .get("clips")
            .and_then(Value::as_array)
            .map(Vec::as_slice)
            .unwrap_or(&[])
    }

    /// Append whole clip records that a caller already built and verified.
    ///
    /// **This is not an editorial edit.** It exists for SF ingest, which creates a new record
    /// only after the source file has been copied and checked. The caller must hold the project
    /// lock and must have de-duplicated against a fresh read; this method deliberately does not
    /// guess an identity or rewrite an existing clip.
    pub fn append_clips(&mut self, additions: Vec<Value>) -> Result<usize, DocumentError> {
        if additions.is_empty() {
            return Ok(0);
        }
        let object = self
            .value
            .as_object_mut()
            .ok_or(DocumentError::NotAnObject)?;
        if !object.contains_key("clips") {
            object.insert("clips".to_string(), Value::Array(Vec::new()));
        }
        let clips = object
            .get_mut("clips")
            .and_then(Value::as_array_mut)
            .ok_or(DocumentError::ClipsNotArray)?;
        let added = additions.len();
        clips.extend(additions);
        Ok(added)
    }

    /// Find the one clip a key identifies, or say why it cannot.
    ///
    /// **The editor is allowed to refuse; it is not allowed to guess.** A bare filename can
    /// exist on two cards, and an older LoaderFlow record without a stable id can share a
    /// `card|name` after a rename. Both are reported instead of editing the first match.
    pub fn clip(&self, key: &str) -> Result<&Value, ClipLookupError> {
        let key = key.trim();
        if key.is_empty() {
            return Err(ClipLookupError::Missing(key.to_string()));
        }
        let matches: Vec<&Value> = self
            .clips()
            .iter()
            .filter(|clip| clip_matches(clip, key))
            .collect();
        match matches.as_slice() {
            [] => Err(ClipLookupError::Missing(key.to_string())),
            [clip] => Ok(clip),
            _ => Err(ClipLookupError::Ambiguous(key.to_string())),
        }
    }

    /// Apply one explicit change to one clip, addressed by the same strict key as [`Self::clip`].
    ///
    /// Commit uses this for path fields. It is deliberately narrow: the caller cannot serialize
    /// the document back into a typed struct, and an ambiguous key is still refused.
    pub fn with_clip_mut<T>(
        &mut self,
        key: &str,
        edit: impl FnOnce(&mut Value) -> T,
    ) -> Result<T, ClipLookupError> {
        let key = key.trim().to_string();
        if key.is_empty() {
            return Err(ClipLookupError::Missing(key));
        }
        let index = {
            let clips = self
                .value
                .get("clips")
                .and_then(Value::as_array)
                .ok_or_else(|| ClipLookupError::Missing(key.clone()))?;
            let matches: Vec<usize> = clips
                .iter()
                .enumerate()
                .filter(|(_, clip)| clip_matches(clip, &key))
                .map(|(index, _)| index)
                .collect();
            match matches.as_slice() {
                [] => return Err(ClipLookupError::Missing(key)),
                [index] => *index,
                _ => return Err(ClipLookupError::Ambiguous(key)),
            }
        };
        let clips = self
            .value
            .get_mut("clips")
            .and_then(Value::as_array_mut)
            .ok_or_else(|| ClipLookupError::Missing(key.clone()))?;
        Ok(edit(&mut clips[index]))
    }

    /// Keys for a batch edit, with every supplied filter applied.
    ///
    /// A series scene is not unique without its episode, so `episode` narrows scene and card
    /// scopes as well. An empty string is not "all" here: it names a scope that cannot match,
    /// and returns no keys rather than silently widening the edit to the whole project.
    pub fn clip_keys_in_scope(
        &self,
        episode: Option<&str>,
        scene: Option<&str>,
        card: Option<&str>,
    ) -> Vec<String> {
        let wanted_episode = match episode {
            Some(value) => match normalize_episode(value) {
                Some(folder) => Some(folder),
                None => return Vec::new(),
            },
            None => None,
        };
        let wanted_scene = match scene {
            Some(value) if !value.trim().is_empty() => Some(value.trim()),
            Some(_) => return Vec::new(),
            None => None,
        };
        let wanted_card = match card {
            Some(value) if !value.trim().is_empty() => Some(value.trim()),
            Some(_) => return Vec::new(),
            None => None,
        };

        let mut keys: Vec<String> = Vec::new();
        for clip in self.clips() {
            if let Some(folder) = &wanted_episode {
                if clip_episode_folder(clip).as_deref() != Some(folder.as_str()) {
                    continue;
                }
            }
            if let Some(scene) = wanted_scene {
                let current = clip_text(clip, "scene");
                if current != scene {
                    continue;
                }
            }
            if let Some(card) = wanted_card {
                if clip_text(clip, "card") != card {
                    continue;
                }
            }
            if let Some(key) = clip_key(clip) {
                if !keys.contains(&key) {
                    keys.push(key);
                }
            }
        }
        keys
    }

    /// Keys of **staged** clips inside one review scope.
    ///
    /// Inbox review is not an episode. Batch edit still has to match the values the editor
    /// opened on, and it must never reach a committed clip on the same card: an empty `episode`
    /// means "only clips with no episode", not "every episode".
    pub fn clip_keys_in_staged_scope(
        &self,
        episode: Option<&str>,
        scene: Option<&str>,
        card: Option<&str>,
    ) -> Vec<String> {
        let unassigned_only = matches!(episode, Some(value) if value.trim().is_empty());
        let wanted_episode = if unassigned_only {
            None
        } else {
            match episode {
                Some(value) => match normalize_episode(value) {
                    Some(folder) => Some(folder),
                    None => return Vec::new(),
                },
                None => None,
            }
        };
        let wanted_scene = match scene {
            Some(value) if !value.trim().is_empty() => Some(value.trim()),
            Some(_) => return Vec::new(),
            None => None,
        };
        let wanted_card = match card {
            Some(value) if !value.trim().is_empty() => Some(value.trim()),
            Some(_) => return Vec::new(),
            None => None,
        };

        let mut keys = Vec::new();
        for clip in self.clips() {
            if !clip_is_staged(clip) {
                continue;
            }
            if unassigned_only && clip_episode_folder(clip).is_some() {
                continue;
            }
            if let Some(folder) = &wanted_episode {
                if clip_episode_folder(clip).as_deref() != Some(folder.as_str()) {
                    continue;
                }
            }
            if let Some(scene) = wanted_scene {
                if clip_text(clip, "scene") != scene {
                    continue;
                }
            }
            if let Some(card) = wanted_card {
                if clip_text(clip, "card") != card {
                    continue;
                }
            }
            if let Some(key) = clip_key(clip) {
                if !keys.contains(&key) {
                    keys.push(key);
                }
            }
        }
        keys
    }

    /// Every episode that has at least one clip, with staged and committed counts.
    ///
    /// The list comes from the clip records, not from a folder scan. A card can hold
    /// `Episode_5` and `Episode_6` at the same time, and the same episode can be spread over
    /// several cards; neither fact is visible in a directory listing.
    pub fn episodes(&self) -> Vec<Episode> {
        use std::collections::BTreeMap;

        let mut by_folder: BTreeMap<String, Episode> = BTreeMap::new();
        for clip in self.clips() {
            let Some(folder) = clip_episode_folder(clip) else {
                continue;
            };
            let entry = by_folder.entry(folder.clone()).or_insert_with(|| Episode {
                label: episode_label(&folder),
                folder,
                clips: 0,
                staged: 0,
            });
            entry.clips += 1;
            if clip_is_staged(clip) {
                entry.staged += 1;
            }
        }

        let mut episodes: Vec<Episode> = by_folder.into_values().collect();
        episodes.sort_by(|a, b| natural_episode_order(&a.folder, &b.folder));
        episodes
    }

    /// Episodes that have at least one clip outside staging.
    pub fn committed_episodes(&self) -> Vec<Episode> {
        self.episodes()
            .into_iter()
            .filter(Episode::is_committed)
            .collect()
    }

    /// Every clip tagged with an episode, including clips still in staging.
    pub fn clips_for_episode(&self, episode: &str) -> Vec<&Value> {
        let Some(wanted) = normalize_episode(episode) else {
            return Vec::new();
        };
        self.clips()
            .iter()
            .filter(|clip| clip_episode_folder(clip).as_deref() == Some(wanted.as_str()))
            .collect()
    }

    /// Clips that have reached their final episode folder.
    pub fn committed_clips_for_episode(&self, episode: &str) -> Vec<&Value> {
        self.clips_for_episode(episode)
            .into_iter()
            .filter(|clip| !clip_is_staged(clip))
            .collect()
    }

    pub fn staged_clips(&self) -> Vec<&Value> {
        self.clips()
            .iter()
            .filter(|clip| clip_is_staged(clip))
            .collect()
    }

    /// Apply explicit editorial edits by clip key.
    ///
    /// Only the named fields change. A clip that cannot be found is reported; a key that
    /// matches more than one clip is reported and left untouched. This is deliberately
    /// stricter than LoaderFlow's filename fallback, which can edit the wrong card.
    pub fn apply_editorial(&mut self, updates: &[EditorialUpdate]) -> ApplyReport {
        let mut report = ApplyReport::default();
        let Some(clips) = self.value.get_mut("clips").and_then(Value::as_array_mut) else {
            report
                .missing
                .extend(updates.iter().map(|update| update.clip.clone()));
            return report;
        };

        for update in updates {
            if update.is_empty() {
                continue;
            }
            let matches: Vec<usize> = clips
                .iter()
                .enumerate()
                .filter(|(_, clip)| clip_matches(clip, &update.clip))
                .map(|(index, _)| index)
                .collect();

            match matches.as_slice() {
                [] => report.missing.push(update.clip.clone()),
                [index] => {
                    if apply_update(&mut clips[*index], update) {
                        report.updated += 1;
                    } else {
                        report.missing.push(update.clip.clone());
                    }
                }
                _ => report.ambiguous.push(update.clip.clone()),
            }
        }

        report
    }

    /// Write this document to `<root>/metadata.json` atomically.
    pub fn write_to(&self, root: &Path) -> Result<PathBuf, DocumentError> {
        let path = root.join(METADATA_FILE);
        write_json_atomic(&path, &self.value)?;
        Ok(path)
    }

    pub fn to_json_string_pretty(&self) -> Result<String, serde_json::Error> {
        serde_json::to_string_pretty(&self.value)
    }
}

/// Normalise `5`, `Eps_5`, `Episode_5` and `episode_5` to `Episode_5`.
///
/// LoaderFlow also replaces path separators before it builds a folder. This function does the
/// same, so an episode label can never create a second directory level.
pub fn normalize_episode(value: &str) -> Option<String> {
    let cleaned = value.trim().replace(['/', '\\'], "-");
    let cleaned = cleaned.trim();
    if cleaned.is_empty() {
        return None;
    }
    let lower = cleaned.to_ascii_lowercase();
    let label = if lower.starts_with("episode_") {
        &cleaned["episode_".len()..]
    } else if lower.starts_with("eps_") {
        &cleaned["eps_".len()..]
    } else {
        cleaned
    };
    let label = label.trim();
    if label.is_empty() {
        return None;
    }
    Some(format!("Episode_{label}"))
}

/// The display label of a normalised episode folder.
pub fn episode_label(episode: &str) -> String {
    normalize_episode(episode)
        .as_deref()
        .and_then(|folder| folder.strip_prefix("Episode_"))
        .unwrap_or(episode)
        .to_string()
}

/// A clip's canonical edit key: stable id first, then `clip_id`, then `card|name`, then the
/// ingested path. A bare filename is never enough to identify a clip.
pub fn clip_key(clip: &Value) -> Option<String> {
    for field in ["id", "clip_id"] {
        if let Some(value) = clip.get(field).and_then(Value::as_str) {
            let value = value.trim();
            if !value.is_empty() {
                return Some(value.to_string());
            }
        }
    }
    let card = clip_text(clip, "card");
    let name = clip_text(clip, "name");
    if !card.is_empty() && !name.is_empty() {
        return Some(format!("{card}|{name}"));
    }
    let ingested = clip_text(clip, "ingested_path");
    if !ingested.is_empty() {
        return Some(ingested);
    }
    None
}

/// The normalised episode folder a clip belongs to, from `episode_folder` or the older
/// `episode` tag. A clip in the Inbox has neither, which is not the same as Episode 0.
pub fn clip_episode_folder(clip: &Value) -> Option<String> {
    clip.get("episode_folder")
        .and_then(Value::as_str)
        .and_then(normalize_episode)
        .or_else(|| {
            clip.get("episode")
                .and_then(Value::as_str)
                .and_then(normalize_episode)
        })
}

fn clip_text(clip: &Value, key: &str) -> String {
    clip.get(key)
        .and_then(Value::as_str)
        .or_else(|| {
            clip.get("metadata")
                .and_then(|metadata| metadata.get(key))
                .and_then(Value::as_str)
        })
        .unwrap_or("")
        .trim()
        .to_string()
}

/// A clip is staged when it has no scene or when any of its media paths still names an
/// inbox folder.
///
/// LoaderFlow currently parks media under `<tree>/<card>/_inbox/` and
/// `<tree>/<card>/Episode_N/_inbox/`. The root `Inbox/` spelling is accepted as a read
/// variant so a project produced by a different LoaderFlow build is still understood.
pub fn clip_is_staged(clip: &Value) -> bool {
    let scene = clip
        .get("scene")
        .and_then(Value::as_str)
        .or_else(|| clip.pointer("/metadata/scene").and_then(Value::as_str))
        .unwrap_or("")
        .trim();
    if scene.is_empty() {
        return true;
    }

    [
        "ingested_path",
        "proxy_path",
        "proxy_path_symlink",
        "still_path",
        "preview_still_path",
    ]
    .iter()
    .any(|key| {
        clip.get(*key)
            .and_then(Value::as_str)
            .map(path_has_inbox_component)
            .unwrap_or(false)
    })
}

fn path_has_inbox_component(path: &str) -> bool {
    path.replace('\\', "/")
        .split('/')
        .any(|part| part.eq_ignore_ascii_case("_inbox") || part.eq_ignore_ascii_case("inbox"))
}

fn clip_matches(clip: &Value, key: &str) -> bool {
    let key = key.trim();
    if key.is_empty() {
        return false;
    }
    for field in ["id", "clip_id", "ingested_path"] {
        if clip.get(field).and_then(Value::as_str) == Some(key) {
            return true;
        }
    }
    if let Some((card, name)) = key.split_once('|') {
        return clip.get("card").and_then(Value::as_str) == Some(card)
            && clip.get("name").and_then(Value::as_str) == Some(name);
    }
    false
}

fn apply_update(clip: &mut Value, update: &EditorialUpdate) -> bool {
    let Some(object) = clip.as_object_mut() else {
        return false;
    };

    if let Some(episode) = &update.episode {
        let cleaned = episode.trim().replace(['/', '\\'], "-");
        object.insert("episode".to_string(), Value::String(cleaned.clone()));
        let folder = normalize_episode(&cleaned);
        object.insert(
            "episode_folder".to_string(),
            folder.map(Value::String).unwrap_or(Value::Null),
        );
        mirror_metadata(object, "episode", Value::String(cleaned));
    }
    if let Some(scene) = &update.scene {
        object.insert("scene".to_string(), Value::String(scene.clone()));
        mirror_metadata(object, "scene", Value::String(scene.clone()));
    }
    if let Some(shot) = &update.shot {
        object.insert("shot".to_string(), Value::String(shot.clone()));
        mirror_metadata(object, "shot", Value::String(shot.clone()));
    }
    if let Some(take) = &update.take {
        object.insert("take".to_string(), Value::String(take.clone()));
        mirror_metadata(object, "take", Value::String(take.clone()));
    }
    if let Some(rating) = &update.rating {
        let value = match rating {
            Rating::Text(text) => Value::String(text.to_uppercase()),
            Rating::Number(number) => serde_json::json!(number),
            Rating::Null => Value::Null,
        };
        object.insert("rating".to_string(), value.clone());
        mirror_metadata(object, "rating", value);
    }
    if let Some(notes) = &update.notes {
        object.insert("notes".to_string(), Value::String(notes.clone()));
        mirror_metadata(object, "notes", Value::String(notes.clone()));
    }

    true
}

/// Update LoaderFlow's `metadata` mirror without replacing the object, so extra keys inside
/// it survive. A non-object `metadata` value is replaced with an object, not silently kept in
/// a shape the loader cannot read.
fn mirror_metadata(clip: &mut Map<String, Value>, key: &str, value: Value) {
    match clip.get_mut("metadata") {
        Some(Value::Object(metadata)) => {
            metadata.insert(key.to_string(), value);
        }
        _ => {
            let mut metadata = Map::new();
            metadata.insert(key.to_string(), value);
            clip.insert("metadata".to_string(), Value::Object(metadata));
        }
    }
}

fn natural_episode_order(a: &str, b: &str) -> std::cmp::Ordering {
    let a_label = a.strip_prefix("Episode_").unwrap_or(a);
    let b_label = b.strip_prefix("Episode_").unwrap_or(b);
    match (a_label.parse::<u64>(), b_label.parse::<u64>()) {
        (Ok(a_number), Ok(b_number)) => a_number.cmp(&b_number).then_with(|| a.cmp(b)),
        (Ok(_), Err(_)) => std::cmp::Ordering::Less,
        (Err(_), Ok(_)) => std::cmp::Ordering::Greater,
        (Err(_), Err(_)) => a_label.cmp(b_label),
    }
}

/// Write a JSON value through a temporary file and an atomic rename.
///
/// The previous file is copied to `<name>.bak` first. A failed write leaves the original
/// document and its backup intact. The temporary file lives in the same directory so the
/// rename cannot cross a filesystem boundary.
pub fn write_json_atomic(path: &Path, value: &Value) -> Result<(), DocumentError> {
    let parent = path.parent().ok_or_else(|| {
        DocumentError::Io(io::Error::new(
            io::ErrorKind::InvalidInput,
            "the project document has no parent directory",
        ))
    })?;
    fs::create_dir_all(parent)?;

    let bytes = {
        let mut bytes = serde_json::to_vec_pretty(value)?;
        bytes.push(b'\n');
        bytes
    };

    let backup = backup_path(path);
    let had_original = path.is_file();
    if had_original {
        fs::copy(path, &backup)?;
        if let Ok(file) = File::open(&backup) {
            let _ = file.sync_all();
        }
    }

    let temp = temporary_path(path);
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&temp)?;
    let write_result = (|| -> io::Result<()> {
        file.write_all(&bytes)?;
        file.sync_all()?;
        if had_original {
            if let Ok(metadata) = fs::metadata(path) {
                let _ = fs::set_permissions(&temp, metadata.permissions());
            }
        }
        Ok(())
    })();
    drop(file);

    if let Err(error) = write_result {
        let _ = fs::remove_file(&temp);
        return Err(DocumentError::Io(error));
    }

    #[cfg(windows)]
    if path.exists() {
        // Windows cannot rename over an existing file. The backup above is the recovery path.
        fs::remove_file(path)?;
    }

    if let Err(error) = fs::rename(&temp, path) {
        let _ = fs::remove_file(&temp);
        return Err(DocumentError::Io(error));
    }

    #[cfg(unix)]
    if let Ok(directory) = File::open(parent) {
        let _ = directory.sync_all();
    }

    Ok(())
}

fn backup_path(path: &Path) -> PathBuf {
    let mut name = path
        .file_name()
        .map(|name| name.to_os_string())
        .unwrap_or_else(|| "metadata.json".into());
    name.push(".bak");
    path.with_file_name(name)
}

fn temporary_path(path: &Path) -> PathBuf {
    let mut name = std::ffi::OsString::from(".");
    if let Some(file_name) = path.file_name() {
        name.push(file_name);
    } else {
        name.push(METADATA_FILE);
    }
    name.push(format!(
        ".tmp.{}.{}",
        std::process::id(),
        TEMP_COUNTER.fetch_add(1, Ordering::Relaxed)
    ));
    path.with_file_name(name)
}

/// The owner record inside the lock directory.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct LockOwner {
    pub pid: u32,
    pub host: String,
    pub actor: String,
    pub acquired_at: u64,
}

/// A held project metadata lock. Dropping it removes the lock directory.
#[derive(Debug)]
pub struct ProjectLock {
    dir: PathBuf,
}

impl ProjectLock {
    /// Acquire the project lock, waiting up to `timeout` for another writer to finish.
    ///
    /// A stale lock is broken only after [`LOCK_STALE_AFTER`]; a live writer is never
    /// interrupted just because it is slow.
    pub fn acquire(root: &Path, actor: &str, timeout: Duration) -> io::Result<Self> {
        let dir = root.join(LOCK_DIR_NAME);
        let deadline = Instant::now() + timeout;

        loop {
            match fs::create_dir(&dir) {
                Ok(()) => {
                    let owner = LockOwner {
                        pid: std::process::id(),
                        host: host_name(),
                        actor: actor.to_string(),
                        acquired_at: now_secs(),
                    };
                    let owner_path = dir.join("owner.json");
                    let write_result = serde_json::to_vec_pretty(&owner)
                        .map_err(io::Error::other)
                        .and_then(|bytes| fs::write(&owner_path, bytes));
                    if let Err(error) = write_result {
                        let _ = fs::remove_dir_all(&dir);
                        return Err(error);
                    }
                    return Ok(Self { dir });
                }
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
                    if lock_is_stale(&dir) {
                        let _ = fs::remove_dir_all(&dir);
                        continue;
                    }
                    if Instant::now() >= deadline {
                        return Err(io::Error::new(
                            io::ErrorKind::WouldBlock,
                            format!("project metadata is locked by {}", describe_owner(&dir)),
                        ));
                    }
                    std::thread::sleep(Duration::from_millis(25));
                }
                Err(error) => return Err(error),
            }
        }
    }

    pub fn path(&self) -> &Path {
        &self.dir
    }
}

impl Drop for ProjectLock {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.dir);
    }
}

fn lock_is_stale(dir: &Path) -> bool {
    let now = now_secs();
    let owner_path = dir.join("owner.json");
    if let Ok(text) = fs::read_to_string(&owner_path) {
        if let Ok(owner) = serde_json::from_str::<LockOwner>(&text) {
            return now.saturating_sub(owner.acquired_at) > LOCK_STALE_AFTER.as_secs();
        }
    }
    fs::metadata(dir)
        .and_then(|metadata| metadata.modified())
        .ok()
        .and_then(|modified| SystemTime::now().duration_since(modified).ok())
        .map(|age| age > LOCK_STALE_AFTER)
        .unwrap_or(false)
}

fn describe_owner(dir: &Path) -> String {
    let owner_path = dir.join("owner.json");
    fs::read_to_string(owner_path)
        .ok()
        .and_then(|text| serde_json::from_str::<LockOwner>(&text).ok())
        .map(|owner| {
            format!(
                "{} (pid {}, host {}, since {})",
                owner.actor, owner.pid, owner.host, owner.acquired_at
            )
        })
        .unwrap_or_else(|| "an unknown writer".to_string())
}

fn host_name() -> String {
    std::env::var("HOSTNAME")
        .or_else(|_| std::env::var("COMPUTERNAME"))
        .unwrap_or_else(|_| "unknown".to_string())
}

fn now_secs() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_secs())
        .unwrap_or(0)
}
