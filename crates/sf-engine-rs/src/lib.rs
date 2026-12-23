//! Rust bindings for the sf_engine compositor.
//!
//! [`sys`] is a transcription of `sf_engine/src/sf_engine_abi.h` and is not safe to
//! touch. [`Engine`] is the safe surface, and it is what everything else in the app
//! should use.

mod engine;
pub mod sys;

// Internal alias for references to `crate::sf_engine`
pub(crate) mod sf_engine {
    pub use crate::*;
}

pub use sys::{
    PREVIEW_SEGMENT, PREVIEW_SEGMENT_MAX, SF_ENGINE_MAX_SPEED_MILLI, SF_ENGINE_PATH_MAX,
    SF_ERR_ABI_MISMATCH, SF_ERR_BAD_STATE, SF_ERR_BUFFER, SF_ERR_DECODE_FAILED,
    SF_ERR_FILE_NOT_FOUND, SF_ERR_INVALID, SF_ERR_NOT_FOUND, SF_ERR_NO_DEVICE, SF_ERR_NO_MEMORY,
    SF_ERR_REJECTED, SF_ERR_UNSUPPORTED, SF_MAX_VIDEO_PLANES, SF_OK,
};

pub use engine::{
    status_message, transition, ArtStyle, BlendMode, Cdl, Clip, Config, DeckLinkDevice, Engine,
    Error, Grade, GradePath, Layer, LayerRole, LiftGammaGain, Result, SlowestCall, SourceInfo,
    Stage, Telemetry, Tonal, VideoPlane, WheelVector,
};
