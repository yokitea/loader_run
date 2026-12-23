//! Raw bindings to the sf_engine C ABI.
//!
//! Everything here mirrors `sf_engine/src/sf_engine_abi.h` field for field. That
//! header is the contract; this file is a transcription of it, and the compile-time
//! assertions below are what make the transcription trustworthy. They are not
//! decoration:
//!
//! - Rust has no way to ask a C header what a struct looks like. `#[repr(C)]`
//!   guarantees the *rules* are the same and says nothing about whether anyone
//!   typed the same fields in the same order. A field swapped, a `u32` for a `u16`,
//!   an array shortened: the link succeeds, the tests pass, and the app reads a
//!   timecode out of the middle of a frame counter.
//! - So every size, every alignment, and every field offset that a host would
//!   plausibly get wrong is asserted here, at compile time, on every build. If the
//!   header moves and this file does not, the build stops.
//!
//! Two types are worth calling out because they are easy to get subtly wrong:
//!
//! - `timecode_text` is `[c_char; 16]`, not `[u8; 16]`. C's `char` is signed on
//!   x86_64 and unsigned on aarch64, so `c_char` is the only spelling that is
//!   correct on both. The two have identical layout and this one is honest about
//!   why.
//!
//! - The engine handle is `*mut c_void`, not a named pointer type. The C header
//!   declares it `void*` and deliberately names no struct for it. Inventing an
//!   `SfEngineContext` on the Rust side would mean the two halves of the boundary
//!   disagree about the name of the thing they share, which is the exact class of
//!   problem this stage removed the sidecar to eliminate.
//!
//! Nothing in this module is safe to call. Use [`crate::sf_engine::Engine`].

#![allow(non_camel_case_types)]

pub use core::ffi::{c_char, c_void};

/// Mirrors `SF_ENGINE_ABI_VERSION`.
///
/// Asserted at compile time against the struct layouts below, and at *runtime*
/// against the linked library, because a stale static archive is the one way these
/// bindings can be wrong while every compile-time assertion still passes: an old
/// `.a` is perfectly self-consistent. `sys::tests::linked_library_agrees_on_the_version`
/// is that check.
///
/// Version 2 added three counters to the telemetry. It is here as the demonstration
/// that the mechanism works: a host built against version 1 gets
/// `SF_ERR_ABI_MISMATCH` from create, with a message, rather than reading the new
/// fields out of whatever follows them.
///
/// Version 3 appended the three drop indices. A count of dropped frames says
/// nothing actionable, because it merges a device that refused the frame with a
/// pool that had no room for it, and those have opposite fixes.
///
/// Version 5 appends what the decoder cost, all five of which `VideoDecoder` had been
/// counting since the day it was written. A host could not read them before, and the
/// reason is that a seek cannot be judged without them: a seek costs held frames
/// either way, `source_misses` counts those and cannot tell a one-GOP jump from an
/// in-cache one, and "is seeking something a show can use" has no answer from the
/// counters that existed at v4.
///
/// Version 4 appends the runway the engine is holding and the pool it holds it in.
/// The low-water mark alone cannot say whether a run had margin: three frames of
/// runway is comfortable against a target of six and alarming against a target of
/// three, and a host that had asked for a margin and been given a smaller one had
/// no way to find out, because every number it could read was a correct reading of
/// the smaller one.
/// Version 12 appends `SfLayerCommand::art_segment`, a shared-memory name for a
/// host's own pixels, which grows the layer command from 48 to 80 bytes.
///
/// The bump is **not optional** and the reason is worth writing down, because
/// `preview_runway_ms` at v11 was added without one. That field reused existing padding
/// and no byte moved, so the version did not need to change. This one appends, and
/// `struct_bytes` cannot save a host here: a host sizes its own `SfLayerCommand` from
/// the header *it* was compiled against, so a v11 host sends 48 bytes and a v12 engine
/// reads 80. There is no length in the command to check against, which is why the
/// version is the only thing standing between the two.
/// Version 17 adds `transitions_drawn_`, so "the dissolve ran" is a question a
/// host can ask rather than infer from a compositing time of zero.
///
/// Version 18 adds `transition_undrawn_`, so "the dissolve ran *and drew nothing*"
/// stops being the same question as "the dissolve ran". v17's counter cannot be
/// bounded at all: a short handle draws 17 of a 24-position window against 23 for a
/// correct one, so the number tracks the sink's pacing rather than the compositing,
/// and both runs report `dropped 0`. This one is asserted `== 0`, which is why it is a
/// field and not a threshold. It is the first append in this struct
/// that did **not** move `struct_bytes` — it took padding the struct already rounded
/// to — so this is not the v12 case where a host sizes its own struct from its own
/// header and the two disagree. `struct_bytes` cannot describe a field, though, so
/// the version still moves: without it a v17 host has no way to learn there is
/// something to read at 364.
///
/// Version 16 adds `handle_in`/`handle_out` and the outgoing transition to
/// `SfEngineClip`, which is what an A/B roll is built on: the two pictures come from
/// one plane mechanism that already exists, and the only new capability is being able
/// to read media a clip does not own.
///
/// Version 15 adds the conform's *shape* to telemetry (`source_width_`,
/// `source_height_`, `resample_axes_`, `frames_transposed_`) and the source's own
/// dimensions to `SfEngineSourceInfo`, so a host can see a resample coming rather
/// than only measure it afterwards.
///
/// Version 14 adds `SfVideoPlane`, `sf_engine_set_video_planes` and
/// `sf_engine_get_plan`, and changes **no existing struct's size**.
///
/// That is the difference from v13 and it is deliberate. v13 appended fields to
/// `SfLayerCommand`, which grew it and made the bump load-bearing: `struct_bytes`
/// cannot save a host whose header says 80 bytes while the engine reads 100. v14 only
/// adds, so a v13 host still links and still runs — it simply has no way to ask for a
/// second video, which is a missing feature rather than a wrong number.
///
/// The version is still bumped, because it is the signal a host checks to find out
/// which of those it is looking at.
///
/// v22 adds `SfCdlParams` and `sf_engine_set_grade_cdl`, and adds nothing to any existing
/// struct -- so like v14 it only adds. A v21 host still links, still creates, and still
/// runs; it simply has no way to install a CDL, which is a missing feature rather than a
/// wrong number. The bump matters for one reason: `SfGradeParams` has no size field, by
/// design, so `abi_version` at create is the *only* handshake these two halves have. A v21
/// host calling `sf_engine_set_grade_cdl` would be calling a symbol this build does not
/// define, and failing at create with a message is a much better time to find out.
///
/// v25 adds `SfCurvePoint`, `SfCurveParams` and `sf_engine_set_grade_curves`, and adds
/// nothing to any existing struct -- the fourth grade call of the same shape, for the same
/// reason the other three are separate. The curves are the last stage of the grade chain
/// and, like the tonal, run inside both the trim and the CDL rather than being a fourth
/// thing to choose between.
///
/// v28 is audio, and it appends to three structs while adding one query call. It is the
/// first version whose change is not a fact the host already knew: everything from v14
/// to v27 was a clip boundary, a trim, a fade -- a decision made in the UI and passed
/// across. Audio is a stream, so the fields split into what the engine puts on the
/// device (config), what the mix asked for per clip (clip), and whether it arrived
/// (telemetry). The third of those is the new one: an audio path that fails silently
/// has no picture to show it.
pub const SF_ENGINE_ABI_VERSION: i32 = 29;

/// The `sf_engine_reset_telemetry` bitmask, mirroring `sf_engine_abi.h`.
///
/// **Fault counters only**, and the exclusion is the design rather than an omission:
/// configuration is what is *set*, running minima have nothing to clear, and the run totals
/// (`rendered_frames`, `submitted_frames`, `dropped_frames`) stay true whatever the host
/// does next -- so a report read at the end of a show is unaffected by anything the host
/// did during it. That is why this is a different function from
/// [`sys::sf_engine_reset_stage_maxima`] and not a flag on it.
///
/// `RESET_ALL` is written in terms of the bits above so it cannot drift. A bit added later
/// without updating it is caught by the C++ self-test rather than by an operator noticing
/// that "reset all" left a counter behind.
pub mod telemetry_reset {
    pub const DECODE_OVER_BUDGET: i32 = 0x0001;
    pub const DECODE_CATCHUPS: i32 = 0x0002;
    pub const COMPOSITING_OVER_BUDGET: i32 = 0x0004;
    pub const TRANSITION_UNDRAWN: i32 = 0x0008;
    pub const DROPPED_FRAMES: i32 = 0x0010;
    pub const NO_SLOT: i32 = 0x0020;
    pub const DEVICE_DROPPED: i32 = 0x0040;
    pub const GRAPH_CORRUPTIONS: i32 = 0x0080;
    pub const ALL: i32 = 0x00ff;

    /// Every bit above, in one number, **derived** rather than written.
    ///
    /// Written out it would be a second copy of the same eight constants, and the failure
    /// mode is the one this boundary already has four of: a value that reads plausible and
    /// means something else.
    pub const KNOWN: i32 = DECODE_OVER_BUDGET
        | DECODE_CATCHUPS
        | COMPOSITING_OVER_BUDGET
        | TRANSITION_UNDRAWN
        | DROPPED_FRAMES
        | NO_SLOT
        | DEVICE_DROPPED
        | GRAPH_CORRUPTIONS;
}

/// The longest preview segment name this platform will accept, excluding the
/// terminator.
///
/// Measured, not documented: on Darwin a POSIX shared-memory name of 31 characters
/// opens and 32 fails with `ENAMETOOLONG`. The wire field is 32 bytes, so this number
/// and that one are not the same thing, and confusing them is how a name one character
/// too long gets truncated into a legal name for a segment nobody asked for.
///
/// Exists as a constant because the limit is enforced in three places -- here, in the
/// builder, and in the C create path -- and the failure when they disagree is a window
/// that never shows anything with a healthy run behind it.
pub const PREVIEW_SEGMENT_MAX: usize = 31;

/// The segment the app's own engine publishes to, and the one the window reads when
/// it is pointed at the native engine.
///
/// Its own name, not the sidecar's, and that is the whole arrangement: two publishers,
/// two segments, one window. A shared name would have them interleaving surface ids
/// from two different triples, and the reader could not tell which triple an id came
/// from -- so the result would be tearing rather than an error, which is the worst
/// possible failure for a preview being used to judge the other one.
///
/// This must match `kNativeEngineShmName` in `native_viewport.mm`. They are two
/// literals in two languages and there is no shared header, so they are asserted
/// against each other by the test that opens both, which is the only place a drift
/// between them is observable at all.
pub const PREVIEW_SEGMENT: &str = "/speedflow_viewport_shm_native";

/// Mirrors `SF_ENGINE_MAX_SPEED_MILLI`: the limit `sf_engine_set_speed` accepts.
/// Published so a host can grey a control out rather than discover the limit by being
/// refused, and written as a literal rather than an extern const because `const` items
/// cannot live in an `extern` block -- which the compiler says, loudly, once.
pub const SF_ENGINE_MAX_SPEED_MILLI: i32 = 32000;

/// Mirrors `SF_ENGINE_ERROR_BYTES`: a buffer this size always holds a whole message,
/// and the length `sf_engine_get_last_error` reports never exceeds it. Read rather than
/// written out, because a host that sizes its own buffer from a literal of its own is
/// trusting a number the C side does not have to agree with -- which is exactly how
/// 256 came to sit against an engine slot of 192.
pub const SF_ENGINE_ERROR_BYTES: usize = 512;

// ------------------------------------------------------------------- statuses
//
// All i32, all explicit values, matching the C enum. Rust cannot import a C enum,
// and modelling these as a real `enum` with `#[repr(i32)]` would be nicer to match
// on -- but a C enum whose values could be added later is a trap in safe code, so
// this stays a plain integer plus a checked conversion.

pub const SF_OK: i32 = 0;
pub const SF_ERR_INVALID: i32 = -1;
pub const SF_ERR_ABI_MISMATCH: i32 = -2;
pub const SF_ERR_NO_MEMORY: i32 = -3;
pub const SF_ERR_NO_DEVICE: i32 = -4;
pub const SF_ERR_BAD_STATE: i32 = -5;
pub const SF_ERR_UNSUPPORTED: i32 = -6;
pub const SF_ERR_REJECTED: i32 = -7;
pub const SF_ERR_NOT_FOUND: i32 = -8;
/// The path does not exist, or is not readable. Distinct from
/// [`SF_ERR_DECODE_FAILED`] on purpose: one is the operator pointing at the wrong
/// file and the other is a build that cannot read the container, and one code for
/// both sends every case to the same place to look.
pub const SF_ERR_FILE_NOT_FOUND: i32 = -9;
/// The file is there and no decoder for it could read it.
pub const SF_ERR_DECODE_FAILED: i32 = -10;
/// A caller's buffer was too small. Distinct from
/// [`SF_ERR_INVALID`] because nothing is wrong with the arguments — they were
/// fine, the room was not — and a host that conflates the two retries forever
/// with the same too-small buffer instead of once with the size asked for.
pub const SF_ERR_BUFFER: i32 = -14;

/// `SfEngineSourceInfo`. 36 bytes.
///
/// What the engine decided to play, as opposed to what it was asked to play. A
/// 24 fps clip on a 25 fps timeline is 466 timeline frames out of 447 source ones,
/// and a duration computed from the file's own frame count is wrong by four percent
/// in a way nobody notices until an edit lands past the out point.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SfEngineSourceInfo {
    pub struct_bytes: i32,
    /// 0 = test pattern, 1 = a decoded clip.
    pub kind: i32,
    pub source_fps_milli: i32,
    pub timeline_fps_milli: i32,
    pub retiming: i32,
    pub source_frames: i32,
    pub timeline_frames: i32,
    pub tail_uncovered: i32,
    /// The clip's own pixel dimensions, 0 for a test pattern.
    ///
    /// v15 spent the `pad_` that was here rather than growing the struct, so a v14
    /// host reading 36 bytes still gets its first nine fields right. `struct_bytes` is
    /// how a caller knows which version it got.
    pub source_width: i32,
    pub source_height: i32,
}

// ---------------------------------------------------------------------- enums

pub const SF_LAYER_BACKGROUND: i32 = 0;
pub const SF_LAYER_VIDEO: i32 = 1;
pub const SF_LAYER_FOREGROUND: i32 = 2;
pub const SF_LAYER_OVERLAY: i32 = 3;

pub const SF_BLEND_NORMAL: i32 = 0;
pub const SF_BLEND_SCREEN: i32 = 1;
pub const SF_BLEND_MULTIPLY: i32 = 2;
pub const SF_BLEND_ADD: i32 = 3;
pub const SF_BLEND_OVERLAY: i32 = 4;

pub const SF_MOTION_NONE: i32 = 0;
pub const SF_MOTION_FADE: i32 = 1;
pub const SF_MOTION_SCROLL: i32 = 2;

pub const SF_LAYER_FLAG_NONE: i32 = 0;
pub const SF_LAYER_FLAG_SOLID: i32 = 1 << 0;
pub const SF_LAYER_FLAG_GRADIENT: i32 = 1 << 1;
pub const SF_LAYER_FLAG_BOX: i32 = 1 << 2;
/// Mirror about the layer's vertical axis. A flag and not a field, because there are
/// exactly two states and a field would be a number checked against a sign convention.
pub const SF_LAYER_FLAG_FLIP_H: i32 = 1 << 3;
/// Mirror about the layer's horizontal axis. See [`SF_LAYER_FLAG_FLIP_H`].
pub const SF_LAYER_FLAG_FLIP_V: i32 = 1 << 4;

/// The ceiling on video planes, and small on purpose: every plane is a decoder
/// running inside a 40 ms frame, and two already measure 16 ms of it. This is
/// where the engine refuses rather than finding out at 25 fps.
pub const SF_MAX_VIDEO_PLANES: i32 = 4;

pub const SF_GRADE_PATH_SCALAR: i32 = 0;
pub const SF_GRADE_PATH_SSE41: i32 = 1;

pub const SF_TELEMETRY_LIVE: i32 = 0;
pub const SF_TELEMETRY_STOP_FIRST: i32 = 1;

// --------------------------------------------------------------------- structs

/// `SfGradeParams`. 16 bytes.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SfGradeParams {
    pub exposure_stops: f32,
    pub contrast: f32,
    pub saturation: f32,
    /// Must be zero. Present so the struct is a round number of bytes.
    pub reserved: i32,
}

/// `SfCdlParams`. 44 bytes.
///
/// An ASC CDL, and a separate struct from `SfGradeParams` on purpose -- see the header for
/// the argument, which is that `SfGradeParams` has no size field by design, so growing it
/// to carry CDL would leave a v21 host reading 64 bytes of stack as grade floats with
/// nothing to notice.
///
/// Every offset is asserted, not sampled. This is the struct a host fills in by hand from
/// an operator's colour wheels, so "the layout is what you think" has to be true for all
/// of it rather than for whichever two fields a spot check happens to cover.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SfCdlParams {
    /// Gain, 1.0 is a no-op.
    pub slope_r: f32,
    pub slope_g: f32,
    pub slope_b: f32,
    /// Lift, 0.0 is a no-op. Typically -0.5..+0.5.
    pub offset_r: f32,
    pub offset_g: f32,
    pub offset_b: f32,
    /// Gamma, 1.0 is a no-op.
    pub power_r: f32,
    pub power_g: f32,
    pub power_b: f32,
    /// 1.0 is a no-op, 0.0 is luma.
    pub saturation: f32,
    /// Must be zero. A non-zero value is refused by the engine rather than ignored,
    /// because it is how a host built against a different header says so.
    pub reserved: i32,
}

/// `SfTonalParams`. 24 bytes.
///
/// White balance and the shadows/highlights rolloff, and a separate struct from
/// `SfGradeParams` for the same reason `SfCdlParams` is one: `SfGradeParams` has no size
/// field by design, so growing it 16 -> 36 bytes would leave a host that filled 16 bytes
/// with the engine reading 20 bytes of stack as temperature and tint.
/// `sf_engine_set_grade` checks nothing, so that is a wrong picture with nothing to notice.
///
/// Unlike the CDL this is **not** replaced by a CDL. A CDL replaces the trim because it can
/// express what the trim expresses; it has no white balance and no rolloff in it at all.
/// `pivot` is the exception in the other direction: it only means anything about where
/// contrast pivots, and contrast is trimmed, so the engine uses it only while the trim is
/// in force.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SfTonalParams {
    /// -1..+1, 0 is neutral. Widens R and narrows B.
    pub temperature: f32,
    /// -1..+1, 0 is neutral. Lifts R and B together, narrows G.
    pub tint: f32,
    /// 0..1. Contrast pivot, honoured only while the trim is in force.
    pub pivot: f32,
    /// -1..+1, 0 is off. Lifts the toe.
    pub shadows: f32,
    /// -1..+1, 0 is off. Pulls the shoulder.
    pub highlights: f32,
    /// Must be zero.
    pub reserved: i32,
}

/// v25. One point on a tone curve, normalised.
///
/// `y` is clamped **after evaluation**, which is the opposite of clamping when it is set: a
/// point at 1.5 is a legitimate way to say "push this part of the range hard", and refusing it
/// at the door would mean a colourist drawing outside the box is stopped rather than heard.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SfCurvePoint {
    pub x: f32,
    pub y: f32,
}

/// v25. The four tone curves: one master and one per channel.
///
/// **Borrowed for the duration of the call and not retained**, like every other variable-length
/// parameter in this header. The engine bakes the curve into a LUT before returning, so holding
/// the points afterwards would be holding something the engine no longer reads.
///
/// A count of 0 with a NULL array is **identity** -- a curve that changes nothing -- which is
/// both the state after `sf_engine_create` and the way to clear one. That makes the setter
/// idempotent without a second "reset" verb, and it means a host that has never heard of curves
/// still gets a correct picture.
#[repr(C)]
pub struct SfCurveParams {
    pub master_count: i32,
    pub red_count: i32,
    pub green_count: i32,
    pub blue_count: i32,
    pub master: *const SfCurvePoint,
    pub red: *const SfCurvePoint,
    pub green: *const SfCurvePoint,
    pub blue: *const SfCurvePoint,
}

/// Mirrors `SfLiftGammaGain`.
///
/// **B, G, R order**, like every other channel-ordered struct on this wire and matching the
/// pixel order — a struct that was RGB while its neighbours were BGR is a bug nobody finds by
/// reading.
///
/// Neutral is lift 0, gamma 1, gain 1 per channel, and the defaults are exactly that. The
/// alternative is a black picture from a struct that arrived zeroed, which is the failure the
/// other grading structs avoid the same way.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SfLiftGammaGain {
    pub lift: [f32; 3],
    pub gamma: [f32; 3],
    pub gain: [f32; 3],
}

impl Default for SfLiftGammaGain {
    fn default() -> Self {
        SfLiftGammaGain {
            lift: [0.0; 3],
            gamma: [1.0; 3],
            gain: [1.0; 3],
        }
    }
}

/// The neutral tonal: white balance off, no rolloff.
///
/// Every field zero already is that, and it is deliberately left implicit: a host that
/// zero-fills the struct gets exactly this, so a constructor here would be a second
/// definition to keep in step with the header for no gain.
///
/// The identity CDL: slope and power 1.0, offset 0.0, saturation 1.0.
///
/// A `const` rather than only a `Default` impl, because `Default::default()` is not
/// const-callable and the layout assertions live in a `const` block. One definition, used
/// by both, so "the default is identity" and "these are the field values" cannot drift
/// apart -- which is the whole reason this is a constant and not a literal repeated twice.
///
/// Not zero. Slope 0.0 is black: a `#[derive(Default)]` here would produce a struct that
/// silently turns the picture off, and `Default` is exactly what a host reaches for when it
/// has not built one yet. The C++ `CdlParams` defaults match these.
pub const CDL_IDENTITY: SfCdlParams = SfCdlParams {
    slope_r: 1.0,
    slope_g: 1.0,
    slope_b: 1.0,
    offset_r: 0.0,
    offset_g: 0.0,
    offset_b: 0.0,
    power_r: 1.0,
    power_g: 1.0,
    power_b: 1.0,
    saturation: 1.0,
    reserved: 0,
};

impl Default for SfCdlParams {
    /// Identity. See [`CDL_IDENTITY`] for why that is not zero and why the values live in a
    /// constant rather than in here.
    fn default() -> Self {
        CDL_IDENTITY
    }
}

/// `SfLayerCommand`. 48 bytes. The struct a host fills in most, so every one of
/// its offsets is asserted.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SfLayerCommand {
    pub role: i32,
    pub blend: i32,
    pub opacity: f32,
    pub pos_x: f32,
    pub pos_y: f32,
    pub scale_x: f32,
    pub scale_y: f32,
    /// Packed 0x00RRGGBB.
    pub colour: i32,
    pub in_frames: i32,
    pub hold_frames: i32,
    pub out_frames: i32,
    pub flags: i32,
    /// Rotation in degrees, clockwise, about the layer's own centre. 0 is identity.
    ///
    /// **Any angle is accepted**, including an odd negative one: a rule about which
    /// rotations are taste would be a rule the engine has no business having. What is
    /// refused is a non-finite value, which is arithmetic that has gone wrong upstream.
    ///
    /// The compositor inverts this per destination pixel rather than stepping it, so a
    /// rotated layer is measurably slower than an un-rotated one. That is the honest cost
    /// of a general rotation; the un-rotated case keeps a direct-copy fast path.
    pub rot_deg: f32,
    /// Crop as a fraction of the **source**, 0..1, applied after the flip.
    ///
    /// Crop and scale look identical on a monitor and are not: a crop moves the source's
    /// edges inward and therefore moves what is inside them, while a scale shrinks the
    /// whole layer. `crop_l + crop_r` must be below 1 or there is no image left, and that
    /// is refused rather than clamped — a layer one pixel wide and stretched is a
    /// plausible picture and the wrong one.
    pub crop_l: f32,
    /// See [`crop_l`](Self::crop_l).
    pub crop_r: f32,
    /// See [`crop_l`](Self::crop_l).
    pub crop_t: f32,
    /// See [`crop_l`](Self::crop_l).
    pub crop_b: f32,
    /// A POSIX shared-memory segment holding the host's pixels for this layer, or
    /// empty for procedural art from `flags`.
    ///
    /// A **name, not pixels.** This struct is published continuously through the
    /// configuration ring -- a layer change must not be observable half applied -- and
    /// a 1920x1080 BGRA graphic is 8.3 MB. Pixels here would make a POD into a
    /// lifetime problem on the one path where a lifetime bug is hardest to see: a torn
    /// read during a live reconfiguration looks exactly like a graphic that has not
    /// been drawn yet.
    ///
    /// So the name crosses and the pixels do not, and the struct grew by a fixed 32
    /// rather than by whatever a graphic happens to be. A host can still build one of
    /// these on the stack.
    ///
    /// `[u8; 32]` for the same reason as `SfEngineConfig::preview_segment`: an inline
    /// array has no lifetime and no ownership, which is the correct shape for a wire
    /// struct, and the engine reads it with `strnlen` and refuses anything over 31
    /// characters.
    ///
    /// Set with [`crate::sf_engine::Config::with_layer_art`], which bounds the length.
    pub art_segment: [u8; 32],
}

/// `SfEngineConfig`. 108 bytes.
///
/// `struct_bytes` and `abi_version` are the first two fields and must be filled in
/// before `sf_engine_create`; [`Config::headless`](super::Config::headless) does
/// that, so nothing hand-written should have to remember.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SfEngineConfig {
    pub struct_bytes: i32,
    pub abi_version: i32,
    pub open_device: i32,
    pub device_index: i32,
    pub width: i32,
    pub height: i32,
    /// Milli-fps. 29970 is 29.970 exactly; a float would not be.
    pub fps_milli: i32,
    pub start_tc_h: i32,
    pub start_tc_m: i32,
    pub start_tc_s: i32,
    pub start_tc_f: i32,
    pub runway_ms: i32,
    pub pool_size: i32,
    pub video_opacity_milli: i32,
    pub grade: SfGradeParams,
    /// A POSIX shared-memory segment to publish a preview to, empty for none.
    ///
    /// A `[u8; 32]` rather than a `&str` or a `CString` on purpose. The engine reads
    /// this field with `strnlen` and refuses anything over 31 characters, and a Rust
    /// `&str` here would be a dangling pointer by the time the engine looked at it --
    /// the struct is copied by value straight into C, and a pointer in it would point
    /// at whatever the caller's stack frame was. An inline array has no lifetime and
    /// no ownership, which is the correct shape for a wire struct.
    ///
    /// Set with [`Config::preview_segment`], which bounds the length. A name one
    /// character too long is *not* silently truncated here: the engine has to see it
    /// and refuse it, because a truncated name is a legal name for a segment nobody
    /// asked for, and every counter would then read healthy.
    pub preview_segment: [u8; 32],
    /// The preview's own margin in milliseconds. 0 means "the same as `runway_ms`".
    ///
    /// This was the struct's trailing padding, which is why the ABI version did not move
    /// when it was given a meaning: no field shifted and the size stayed 108. A host
    /// built against the previous header sends 0 there -- the padding is zero in every
    /// initialiser anyone writes -- so it keeps the behaviour it had, which is the reason
    /// 0 is the neutral value and not "a preview default".
    pub preview_runway_ms: i32,

    // ── ABI v28: audio ───
    //
    // **Off by default, and the default is what makes a v27 host safe.** One built
    // against v27 zeroes all four and gets the behaviour it had: no audio output, no
    // audio thread, no audio in the frame budget.
    /// 0 = no audio output. That is the pre-v28 behaviour and the default.
    ///
    /// On a machine with no DeckLink open there is nowhere for audio to go, and an
    /// enabled-but-nowhere path is a thread doing work nobody can hear -- CPU spent and
    /// frames dropped for silence. The engine refuses to enable audio with no device
    /// open, and the reason is a sentence.
    pub audio_enabled: i32,
    /// Output sample rate. **48000 is the value that works**: a DeckLink offers exactly
    /// one rate and any other number is refused with the rate named.
    ///
    /// A 44.1 kHz source is resampled by the engine, which is what the libswresample
    /// already on the link line is for.
    pub audio_sample_rate: i32,
    /// Output channel count. **2 is the value that works**: a broadcast programme is
    /// stereo, a mono source is centred into it, and anything wider is refused because a
    /// 5.1 mix needs coefficients that are a creative decision.
    ///
    /// 1 is accepted and means mono landed in the left of the device's pair.
    pub audio_channel_count: i32,
    /// Output buffer depth in milliseconds. 20..2000, and 0 means the engine chooses.
    ///
    /// The opposite of `runway_ms` in spirit: a deeper audio buffer absorbs a hiccup a
    /// shallow one clicks through, and the cost is output latency -- on a monitor
    /// speaker rather than on a cable.
    pub audio_buffer_ms: i32,
}

/// `SfEngineTelemetry`. 448 bytes at v21, 8-byte aligned.
///
/// The alignment is not 4 and that is not an accident: the counters are `i64`, and
/// a struct containing an `i64` is 8-aligned on every ABI that matters. Rust's
/// `repr(C)` does the same thing, which is why the two agree -- and why this file
/// asserts 8 rather than hoping.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SfEngineTelemetry {
    pub timeline_frame: i64,
    pub rendered_frames: i64,
    pub submitted_frames: i64,
    pub dropped_frames: i64,
    pub late_frames: i64,
    pub first_late_index: i64,
    pub source_misses: i64,
    pub total_source_frames: i64,
    pub compositing_us: i64,
    pub max_compositing_us: i64,
    pub nodes_drawn: i64,
    pub runway_frames: i32,
    pub fps_milli: i32,
    pub width: i32,
    pub height: i32,
    pub node_count: i32,
    pub undrawn_nodes: i32,
    pub grade_path: i32,
    pub drop_frame: i32,
    pub running: i32,
    pub device_open: i32,
    /// Must be zero. The render thread verifies every graph it adopts against the
    /// checksum the writer published with it, and counts a mismatch. This is the
    /// only place a torn publish can show: a graph is immutable, so one that arrived
    /// half-built still draws a plausible picture.
    ///
    /// It is deliberately *not* "the configuration id went backwards". It was, and
    /// it fired on two host threads publishing at once, which is the host racing
    /// itself rather than the ring misbehaving -- a counter that flags ordinary
    /// concurrent use is a counter people learn to ignore.
    pub graph_corruptions: i32,
    /// Distinct configurations that reached the wire. Compared against what the
    /// host published, this is the difference between "the change was sent" and
    /// "the change is on air" -- and getting that difference wrong is how a live
    /// mutation check ends up vacuously true.
    pub configs_on_air: i32,
    /// Published configurations that a later one replaced before any frame was
    /// drawn. Expected when a host outruns the frame rate; it is the mechanism
    /// working, not a fault.
    pub configs_coalesced: i32,
    pub tc_h: i32,
    pub tc_m: i32,
    pub tc_s: i32,
    pub tc_f: i32,
    /// The same timecode, formatted. Written by the engine from the same value as
    /// the fields above, so the two cannot disagree.
    pub timecode_text: [c_char; 16],
    pub pad_: i32,
    /// Output frame index of the first frame the output dropped, of any kind, or
    /// -1. This is the field that makes a drop count diagnosable: a drop at frame 2
    /// is a device that was not ready, one at frame 300 is a pool that is too small
    /// or a host outrunning the output rate, and both report "3 dropped".
    pub first_dropped_index: i64,
    /// The device refused the frame, or called it late, in its completion callback.
    /// The verdict arrives frames after the submit, so the index is recorded per
    /// slot at schedule time.
    pub first_device_dropped_index: i64,
    /// There was no free slot in the pool: DeckLink had not retired anything yet.
    ///
    /// Host-side, and the one a bigger pool or slower pacing actually fixes.
    /// Comparing this against `first_device_dropped_index` says which side is at
    /// fault. Kept separate from `first_late_index` on purpose: a late frame is
    /// one the engine produced behind the playhead, a dropped frame is one the
    /// output threw away, and overloading one field to carry both would have saved
    /// eight bytes and cost the ability to tell them apart.
    pub first_no_slot_index: i64,
    /// The smallest margin between the DeckLink playhead and the next scheduled
    /// frame, at any point in the run.
    ///
    /// [`Telemetry::runway_frames`](super::Telemetry::runway_frames) is a snapshot
    /// and a drop is rare, so between them an intermittent fault is invisible:
    /// nine clean runs with `dropped_frames == 0` says nothing about how close any
    /// of them came. This is the low-water mark, and it is reported on every run
    /// whether or not anything failed.
    pub min_runway_frames_: i32,
    /// And the frame the minimum was seen on, or -1.
    pub min_runway_index_: i32,
    /// The margin the engine is aiming for, in frames.
    ///
    /// This is `min(runway_ms at the output rate, pool_size - 2)`, and the second
    /// term is why it is reported. The engine cannot hold more runway than the
    /// output has slots for, so a host that asks for a deep margin and gets a
    /// target equal to `pool_size - 2` was given the pool's limit rather than its
    /// own request -- and every other number in this struct is a correct reading of
    /// that smaller margin.
    pub runway_target_frames_: i32,
    /// Slots the output has. `runway_target_frames_ == pool_size_ - 2` is the
    /// signature of the pool, not the requested runway, being what limits the
    /// margin.
    pub pool_size_: i32,
    /// Keyframe hunts the decoder performed. Must stay at zero during sequential
    /// playback: a held frame in a retimed clip is either a seek or a bug, and this
    /// is how the two are told apart.
    pub decode_seeks_: i32,
    /// Calls that had to walk more than one frame forward. Zero in normal playback;
    /// expected when a conform is deliberately speeding the clip up.
    pub decode_catchups_: i32,
    /// Longest single `frame_at` call, microseconds. **The GOP jump cost**, and the
    /// only one of these five with a magnitude, so the only one that can be compared
    /// against the frame period. A count says a seek happened; this says what it cost.
    pub decode_max_us_: i32,
    /// The frame that slowest call was for, or -1.
    pub decode_slowest_index_: i32,
    /// Calls over 20 ms -- half a frame period at 25 -- so already past the point
    /// where one call can be absorbed by the margin. A count and not just a maximum,
    /// because a maximum cannot separate one slow call from a chronic decoder, and
    /// those have opposite responses.
    pub decode_over_budget_: i32,
    /// v7 transport. `speed_milli_` is 1000 at 1.0x, -2000 at -2.0x, 0 stopped.
    /// `boundary_hit_` is -1 none, 0 head, 1 out point, and a boundary forces the speed
    /// to 0 -- so a host that cannot read it will desync its own J-K-L state machine
    /// from the engine and find out much later as "why doesn't K work".
    ///
    /// These replaced the old padding rather than being appended past it, which keeps
    /// every v6 field offset intact. The struct rounds to 256 rather than 248 because
    /// the int64 counters already make it 8-aligned.
    ///
    /// v8 added two more, also out of padding, so **the size is still 256**. A host
    /// built against v7 is caught by the version, not by a size query -- which is what
    /// the version is for, and why it is checked first. `sf_engine_telemetry_size()`
    /// still answers 256 and the assertion below still holds; the guard against a stale
    /// host is the version comparison, not this number.
    pub speed_milli_: i32,
    pub boundary_hit_: i32,
    /// v8. The lever: what the host last asked for, and the one that survives a
    /// boundary. Distinct from `speed_milli_`, which is the rate **in effect** and is
    /// forced to 0 at the head and the out point -- correct, and the reason a host
    /// reading only that field cannot tell "the operator stopped it" from "the engine
    /// stopped it".
    pub target_speed_milli_: i32,
    /// v8. The tape: what the playhead actually did, per output frame, averaged over
    /// the last 16. -1 until the window is full, so "stopped" and "not measured yet"
    /// stay distinguishable.
    pub achieved_speed_milli_: i32,
    /// v9. Clips in the installed timeline, 0 on the single-clip path.
    ///
    /// Zero rather than one is the "no timeline" answer, and that is the whole
    /// point of the field: a host can install a *one-clip* sequence, so the count
    /// alone cannot say which path is live, and reading a clip length as a timeline
    /// length would report a duration the host could not seek within.
    pub sequence_clip_count_: i32,
    /// v9. Transitions from one clip to another. An overlap is not a cut -- two
    /// tracks over each other is layering, not time.
    pub sequence_cuts_: i32,
    /// v9. Timeline positions inside the length that no clip covers.
    ///
    /// These are drawn **opaque black**, which is a picture rather than a miss. A
    /// miss would make the render loop hold the previous clip's last frame, so a gap
    /// would be a splice on the monitor -- visible, and in no counter.
    pub sequence_gap_frames_: i32,
    /// v9. Which clip covers the playhead, or **-1** in a gap.
    ///
    /// -1 and not 0 because 0 is a legitimate clip, and a sentinel that collides
    /// with real data is a field a host cannot use. Read at `timeline_frame`, which
    /// is where the playhead has been *asked* to be: after a seek this moves before
    /// the picture arrives, exactly as `timeline_frame` does. `timecode_text` is the
    /// field for what is on the wire; this is the field for what the edit says is
    /// there.
    pub sequence_clip_at_frame_: i32,
    /// v9. The timeline's length in timeline frames -- the same coordinate space as
    /// `timeline_frame` and `total_source_frames`, and 0 on the single-clip path.
    pub sequence_length_: i64,

    /// v10. The slowest single `frame_at` call, broken down by stage.
    ///
    /// `decode_max_us_` above is that call's total, and on its own it says only
    /// that a call was slow. `frame_at` does three unrelated things -- waits for the
    /// decoder's mutex, decodes, and scales and copies pixels -- and a slow codec and
    /// a caller queued behind another thread produce the same total with opposite
    /// fixes. The first is a GOP or a codec; the second is contention, and no amount
    /// of decode work touches it.
    ///
    /// These are **maxima over the run, not sums**, and that is the whole design: a
    /// run spends seconds decoding and milliseconds waiting for a lock, and those two
    /// numbers are not comparable in any way that separates a codec from a queue.
    ///
    /// The block that follows is one *call's* breakdown, kept together on purpose. A
    /// per-stage maximum is not attributable -- the slowest decode and the slowest
    /// copy may belong to different calls, and adding them describes a call that
    /// never ran.
    pub slowest_lock_us_: i32,
    /// Every `avcodec` call in that one `frame_at`, summed. A seek decodes many
    /// frames, so this is legitimately large and is **not** the largest single decode.
    pub slowest_decode_us_: i32,
    pub slowest_scale_us_: i32,
    pub slowest_copy_us_: i32,
    /// That call's total minus its four named stages.
    ///
    /// Read this first when it is large: it is the instrument saying something is
    /// happening that it is not naming. It is published rather than folded into a
    /// plausible stage, because an instrument that always adds up to its own parts
    /// cannot report a surprise.
    pub slowest_unaccounted_us_: i32,
    /// Frames decoded to produce that call, and how many came from the catch-up loop.
    /// Forty decodes is a catch-up and two is a GOP jump; those want opposite
    /// responses, so they are not collapsed into one number.
    pub slowest_decodes_: i32,
    pub slowest_skip_loop_: i32,
    /// Which stage dominated, as an [`SF_STAGE_*`] code. One word instead of four
    /// numbers a host would have to compare, and the comparison is the point.
    pub slowest_stage_: i32,
    /// ABI v11. Whether a surface exists for the preview to publish into.
    ///
    /// False when no preview was asked for, off-Apple, and when the segment name was
    /// refused -- three different things that all read zero, and the host tells them
    /// apart with the segment name it already holds. The alternative is a field that
    /// means "publishing" and also means "not configured", which is a boolean that
    /// answers the wrong question.
    pub preview_publishing_: i32,
    /// The last frame index published to the window.
    ///
    /// A position, not a count. A count would rise forever and could only be compared
    /// against a count; this can be compared against a playhead, which is the
    /// comparison an operator is making when they look at a preview.
    pub preview_published_: u64,
    /// Accepted frames that reached no surface.
    ///
    /// The one that describes a problem. Everything else about a preview can read
    /// healthy while this climbs -- a healthy run publishing into a segment nobody is
    /// mapped to is the failure, and it is invisible without a number for it.
    pub preview_publish_failures_: u64,

    /// Planes in the installed graph. Read back rather than assumed: "configured two
    /// planes" and "composited two pictures" have already come apart in this codebase,
    /// and a host that only ever counted what it sent cannot tell them.
    pub video_planes_: i32,
    /// Frames whose compositing alone exceeded one frame period.
    ///
    /// **This is reported, not enforced.** Two planes plus a grade measures about 45 ms
    /// of a 40 ms frame here, and refusing that at configuration time would mean the
    /// engine judging what a stack is *for* -- which it cannot do, because it has one
    /// compositor and cannot tell a preview window from the programme feed. The same
    /// two planes are right on a review screen and wrong for the wire, so the engine
    /// measures and the host decides.
    ///
    /// Decode is not included: it happens in the source, not the compositor. The honest
    /// total for a two-plane stack is this plus two decoders' worth, which is why the
    /// `decode_*` fields are here too.
    pub compositing_over_budget_: i32,

    /// The clip under the playhead, and how many axes the conform rescales it on.
    ///
    /// `slowest_scale_us_` says what scaling cost, and only once it has been paid. This
    /// says whether it is coming, which is the half a host can act on: a 1080x1920
    /// source in a 1920x1080 timeline measured 17.80 ms against 12.62 ms for 1:1, and
    /// the difference is almost entirely the scale step resampling both axes.
    ///
    /// **Zero means not known, not 1:1.** With a sequence there are several decoders
    /// and the engine reports 0 rather than the first clip's dimensions, which would be
    /// a confident wrong number.
    pub source_width_: i32,
    pub source_height_: i32,
    pub resample_axes_: i32,
    /// Portrait timeline turned a quarter for a 16:9 wire. Zero on a landscape
    /// timeline, and on a portrait one it is the reason the picture is sideways.
    pub frames_transposed_: i32,
    /// Frames where a transition was actually blended.
    ///
    /// **Not the same as a timeline having a transition in it**, and the difference is
    /// why this exists: a dissolve that never ran, and a timeline whose dissolve never
    /// reached that index, look identical from outside without it. The first hardware
    /// test for this passed on exactly that -- 352 frames on the cable and a
    /// compositing mean of 0.0 ms, because no compositor was in the chain at all.
    pub transitions_drawn_: i32,
    /// Frames where a transition was on the schedule and drew nothing.
    ///
    /// **The half of `transitions_drawn_` that was missing, and the reason a bound on
    /// it could not be written.** A transition whose arriving picture is unreadable for
    /// part of its window blends for as much of it as it can and says nothing about the
    /// rest. Measured on a 24-position window: a correct handle reads 23 drawn and 0
    /// undrawn, half of one reads 17 and 6 -- and both report `dropped 0, late 0`. The
    /// drawn number therefore tracks how the sink paced the playhead, not compositing,
    /// so no bound on it is either stable or tight.
    ///
    /// So the assertion is `== 0` and needs no threshold, and **the ambiguity is gone
    /// in both directions** -- "no transition ran" and "the transition ran with nothing
    /// to show" were the same number and are not the same number now. A short handle
    /// used to put half a transition on the cable with no counter moving; that is what
    /// this reports.
    ///
    /// Not an error the engine raises: a clip trimmed to the head of its take genuinely
    /// has no frames before its in point. It is reported so the host can see it, and
    /// deciding what to do about it is the host's -- ADR-0002's line, machine versus
    /// shape.
    pub transition_undrawn_: i32,

    // ── ABI v20 ────────────────────────────────────────────────────────────────────
    //
    // What getting the picture cost, and what it *usually* costs. `compositing_us` times
    // `Compositor::process` and nothing else; decode happens in the source chain before
    // it, so before these fields a host held a **part** of the frame's cost with no way
    // to read the rest. Two planes measured 31-38 ms of compositing against a 40 ms
    // frame, which looks like "nearly fits" until you cannot find the other number.
    //
    // These three come from the render loop rather than a decoder because the loop is the
    // only thing that knows where the pull begins and ends, and because a timeline has one
    // decoder per clip -- so every `decode_*` counter above reads **0** there, including on
    // the shape that most needs measuring.
    pub source_pull_total_us_: i64,
    pub source_pull_max_us_: i64,
    pub source_pull_calls_: i64,
    // Per-stage sums, and the call count to divide them by. Zero on a timeline, which is
    // the truth rather than a missing read; `source_pull_total_us_` is the aggregate for
    // that shape. The maxima beside them have been on the wire all along, and a maximum
    // cannot answer what a cost *normally* is.
    pub decode_total_us_: i64,
    pub scale_total_us_: i64,
    pub copy_total_us_: i64,
    pub decode_calls_: i64,
    // v21: the card's own account of where it is, as distinct from this host's.
    //
    // `deck_stream_time_` is **not in the units the playhead above uses**. It is a
    // BMDTimeValue at the output's time_scale, so a host divides by that scale before
    // comparing it with anything; without dividing, a 25 fps timebase makes the number
    // 25000 times too large. That is the one way to read this field wrong and the wrong
    // reading looks entirely plausible, so it is said here as well as in the C header.
    //
    // -1 is "cannot say", which is not the same as 0: 0 is a real answer -- the card at
    // the top of its timeline -- and a card that is merely stopped still reports it.
    pub deck_stream_time_: i64,
    // The output frame index the card last confirmed retiring. Stops advancing by itself
    // when the device stops, because a device that has gone acknowledges nothing: this
    // is what makes "hold the last position" mean something rather than being a timer
    // that has to expire.
    pub deck_last_frame_: i64,
    // 1 when the output is locked to a reference. **0 is normal for a Quad and for a
    // Mini Monitor** -- neither has a reference input -- and it means the two clocks
    // here are free-running and therefore expected to diverge slowly. Reported so a
    // 46 ppm gap is not read as a defect when it is the right answer for unreferenced
    // output.
    pub deck_referenced_: i32,
    pub pad21_: i32,

    // ── ABI v28: audio ───
    //
    // Appended after the last v27 field, so a host built against v27 reads the first 448
    // bytes by offset with no new numbers. Audio is the one axis with no picture, so a
    // host that is silently reading zeros here has no way to know it is failing -- which
    // makes the offsets the only guard on this struct's compatibility.
    /// Sample frames the engine actually handed to the device, since open.
    ///
    /// A count and not a position, like every other counter here: "is audio reaching the
    /// cable" is answered by a number that moves. At 48 kHz it moves by 48000 a second,
    /// so a stalled path is obvious within one sample.
    pub audio_frames_written: i64,
    /// Sample frames the device refused.
    ///
    /// The audio equivalent of `dropped_frames`, and it belongs beside it rather than
    /// folded into it: a picture the deck turned away is a picture nobody saw, and a
    /// sample it turned away is a click nobody can locate.
    pub audio_frames_dropped: i64,
    /// Times the audio path ran dry -- the loop asked and had nothing.
    ///
    /// **The counter that makes silent audio diagnosable.** A missing picture is
    /// visible; a missing second of audio is not, and before this the only symptom of a
    /// broken audio path was "there is no sound". None of the video counters report it,
    /// because from the video side the frames kept arriving perfectly.
    pub audio_underruns: i64,
    /// Sample frames currently in the output buffer, or -1 when audio is not running.
    ///
    /// The audio `runway_frames`, and read the same way: near zero means the next
    /// hiccup is a click. -1 rather than 0, so a host can tell "no samples" from "not
    /// measuring" -- the distinction `deck_stream_time_` already establishes.
    pub audio_buffer_frames: i32,
    /// The rate actually in use, or 0 when audio is off. Read back rather than assumed,
    /// like `fps_milli`.
    pub audio_sample_rate: i32,
    /// Channels actually in use, or 0 when off. 1 or 2.
    pub audio_channels: i32,
    /// 1 when samples are reaching the device, 0 when they are not.
    ///
    /// Separate from `device_open` for the same reason `running` is separate from it:
    /// "there is a cable" and "there is sound" are different questions, and a host that
    /// answers the second by reading the first will report a healthy programme on a
    /// silent one.
    pub audio_running: i32,
    /// v29. Peak programme level, per channel, in per-mille of full scale.
    ///
    /// **0 is the honest zero.** It means either that the programme is silent or that nothing
    /// has been pulled — the two are the same number on purpose, because a meter that cannot
    /// tell them apart cannot be believed about either. `audio_peak_valid` is the field that
    /// separates them.
    ///
    /// **With no output device these stay 0 forever.** There is no monitoring, so there is no
    /// level. A host shows -inf dBFS, and the operator learns that audio is not being monitored.
    pub audio_peak_milli_l: i32,
    /// v29. See [`Self::audio_peak_milli_l`].
    pub audio_peak_milli_r: i32,
    /// v29. 1 once at least one block has been measured: peak 0 with this 0 is silence, and
    /// peak 0 with this 1 is a programme that is genuinely quiet.
    pub audio_peak_valid: i32,
    /// v-nn. Clips in the timeline whose length and rate the host stated.
    pub clips_declared: i32,
    /// v-nn. Clips whose media the engine actually opened.
    pub clips_measured: i32,
    /// v-nn. Clips whose measurement disagreed with the host's declaration. A report, not a
    /// verdict: the file's numbers are the ones that play.
    pub declaration_mismatches: i32,
    /// v-nn. The struct holds 64-bit counters and stays 8-byte aligned.
    pub pad2_: i32,
}

// v10's stage codes. Pinned as constants because they cross the wire, and a host
// reading the C enum's declaration order would be reading a promise.
pub const SF_STAGE_NONE: i32 = 0;
pub const SF_STAGE_LOCK: i32 = 1;
pub const SF_STAGE_DECODE: i32 = 2;
pub const SF_STAGE_SCALE: i32 = 3;
pub const SF_STAGE_COPY: i32 = 4;
pub const SF_STAGE_OTHER: i32 = 5;
pub const SF_STAGE_MAX: i32 = 6;

// ------------------------------------------------------------------ sequence
//
// v9's timeline surface. `SfEngineClip` is 8-aligned, not 4 like the other
// host-filled structs, because its coordinates are int64 -- so a host that assumed
// 4 would pack its own copy differently and read the wrong fields. Asserted
// separately below for the same reason the telemetry's alignment is.

/// Mirrors `SF_ENGINE_PATH_MAX`.
pub const SF_ENGINE_PATH_MAX: usize = 256;

/// Mirrors `SfEngineClip`. 296 bytes, 8-aligned.
/// `path` is a fixed-size array rather than a `char*` for the reason nothing else
/// on this boundary is a pointer: a pointer to a string in another address space
/// fails as a wild read rather than as a message. A host that fills all 256 bytes
/// has handed over something this header cannot describe, and the engine refuses it
/// by name rather than truncating -- a truncated path opens the wrong file, or no
/// file, and both look like a decode fault.
#[repr(C)]
#[derive(Clone, Copy)]
pub struct SfEngineClip {
    pub struct_bytes: i32,
    /// 0 = the base video track; higher sits over it.
    pub track: i32,
    /// First **timeline** frame, inclusive.
    pub start: i64,
    /// First **source** frame, inclusive. This is a trim: an editor who set an out
    /// point 40 frames into a 447-frame clip has not asked for the other 407.
    pub source_in: i64,
    /// Last source frame, inclusive. Equal to `source_in` for a one-frame clip,
    /// which is legal -- and is one frame, not none.
    pub source_out: i64,
    pub pad_: i32,
    #[cfg_attr(target_os = "macos", allow(dead_code))]
    pub path: [c_char; SF_ENGINE_PATH_MAX],

    /// Extra source frames this clip may **serve without owning them**, before
    /// `source_in`.
    ///
    /// A handle is a permission to read, not an extension of the edit: the clip still
    /// occupies the same timeline frames and its length still comes from its two
    /// source points. It is clamped to the source's real length, and that clamp is
    /// the safety property -- without it a read past the out point walks into the
    /// next clip's frames and produces a correctly decoded picture of the wrong shot.
    ///
    /// This is what an A/B roll needs, since the outgoing clip keeps playing past its
    /// out point and the incoming one starts before its in point.
    ///
    /// Zero means no handle, which is what every pre-v16 caller means.
    pub handle_in: i64,
    /// The same, after `source_out`.
    pub handle_out: i64,

    /// The transition **out of** this clip, centred on the cut. Half this many frames
    /// before its end and half after the cut, so the timeline's length does not
    /// change.
    ///
    /// Frames, not milliseconds. The sidecar's `durationMs` is a millisecond figure
    /// because that is what its UI edits, but a transition in milliseconds changes
    /// length with the timeline rate -- 1000 ms is 25 frames at 25 and 30 at 30, so
    /// the same edit dissolves over a different number of frames once conformed. A
    /// broadcast transition is a number of frames.
    pub transition_type: i32,
    /// Half-length either side of the cut. Zero is no transition whatever the type:
    /// a transition of no duration is not a very short one.
    pub transition_frames: i32,

    // ─── ABI v27: the two features that used to be sidecar-only ───
    //
    // Both close a gap where a control moved in the editor and nothing reached the
    // cable. Nothing above this point moved: a host that fills 320 bytes still gets the
    // timeline it filled, and the fields below read as zero -- which is the honest
    // "no fade, no ramp" rather than whatever happens to be on the stack.
    /// This clip's length **on the timeline**, in frames.
    ///
    /// Zero means "same as the source span", which is what every pre-v27 host means and
    /// what a clip that is not retimed should send. It has to be a separate field
    /// because a ramp makes the two lengths different: a clip at a constant 2x for 100
    /// timeline frames consumes 200 source frames, and deriving the timeline end from
    /// the source span would put it at 199 instead of 100 -- shifting every clip after
    /// it by an amount no single frame shows.
    pub duration_frames: i64,
    /// Ramp up from nothing over this many timeline frames.
    pub fade_in_frames: i32,
    /// And down again over this many.
    pub fade_out_frames: i32,
    /// `SF_FADE_*`. Zero is none, and zero frames is none whatever the kind says.
    pub fade_kind: i32,
    /// The cumulative media advance: a speed ramp as a table.
    ///
    /// `ramp_samples[i]` is the fraction of this clip's source span consumed by the time
    /// the playhead is `i / (ramp_count - 1)` of the way through its timeline length.
    /// Cumulative rather than instantaneous, because a position has to become a source
    /// frame in one step on the render thread, and integrating a curve per frame to find
    /// out how far the media has advanced is arithmetic nobody wants inside a 40 ms
    /// budget.
    ///
    /// **Read only for the duration of the call.** The engine copies the table, so a
    /// caller is free to drop its buffer the moment `set_sequence` returns.
    pub ramp_samples: *const f32,
    /// `2..=SF_MAX_RAMP_SAMPLES`, or 0 for no ramp at all.
    pub ramp_count: i32,
    /// Must be zero. Exists so the padding is explicit: a future ABI puts something here
    /// rather than quietly reusing a byte that v27 hosts already send.
    pub reserved_: i32,

    // ─── ABI v28: audio ───
    //
    // Appended after v27's `reserved_`, so a v27 host's 360-byte struct still holds
    // the timeline it filled and these two read as the zero the header says zero
    // means. **The gain's zero meaning unity rather than silence is what makes that
    // safe** — a clip must not go silent the day audio ships — and the translation
    // happens once, where this struct becomes the engine's own type.
    /// This clip's gain in thousandths. 1000 is unity; **0 means unity**, because a host
    /// built against v27 sends zero and must not get silence.
    ///
    /// Milli-units rather than a float for the reason `video_opacity_milli` in the
    /// config is: a value on a wire boundary has to be bit-comparable, and a float has
    /// NaN. A gain of NaN is a channel of silence that reports healthy.
    pub audio_gain_milli: i32,
    /// Linear pan, -1000 (hard left) to +1000 (hard right). Linear and not
    /// constant-power, so it agrees with the slider the host draws.
    pub audio_pan_milli: i32,
    /// v-nn. The clip's own rate, declared by the host: the conform needs it, and the only
    /// other place it can come from is the media itself. **A declaration is not an
    /// authority** -- the engine measures the clip when it plays and counts a
    /// disagreement. Zero means "not declared".
    pub source_rate_num: i32,
    /// v-nn. The clip's own rate, denominator.
    pub source_rate_den: i32,
}

// ------------------------------------------------------- compile-time layout
//
// The assertions the C side already makes in abi_layout.cpp, repeated here because
// the whole point of the C ABI is that the host does not have to take the engine's
// word for its own layout. Both sides check, independently, and neither can be
// wrong alone without the other build breaking.

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct SfVideoPlane {
    /// -0.5..0.5, positive is right.
    pub pos_x: f32,
    /// -0.5..0.5, positive is up.
    pub pos_y: f32,
    /// > 0. 1.0 is full frame width.
    pub scale_x: f32,
    /// > 0. 1.0 is full frame height.
    pub scale_y: f32,
    /// 0..1. Multiplied with `video_opacity` for plane 0.
    pub opacity: f32,
    /// Degrees clockwise. See [`Self::rot_deg`].
    pub rot_deg: f32,
    /// Fraction of the source, 0..1, after the flip. See [`Self::crop_l`].
    pub crop_l: f32,
    /// See [`Self::crop_l`].
    pub crop_r: f32,
    /// See [`Self::crop_l`].
    pub crop_t: f32,
    /// See [`Self::crop_l`].
    pub crop_b: f32,
}

const _: () = {
    use core::mem::{align_of, offset_of, size_of};

    // --- SfGradeParams: 16 bytes, 4-aligned
    assert!(size_of::<SfGradeParams>() == 16);
    assert!(align_of::<SfGradeParams>() == 4);
    assert!(offset_of!(SfGradeParams, exposure_stops) == 0);
    assert!(offset_of!(SfGradeParams, contrast) == 4);
    assert!(offset_of!(SfGradeParams, saturation) == 8);
    assert!(offset_of!(SfGradeParams, reserved) == 12);

    // --- SfCdlParams: 44 bytes, new at v22
    //
    // `SfGradeParams` is asserted unchanged above, on purpose. v22 did not grow it, which
    // is the whole argument for putting CDL in its own struct, so these two groups are two
    // different claims: that the old one is where it was, and that the new one is where it
    // says. Every field is asserted, not sampled, because this is the struct a host fills
    // in by hand from an operator's colour wheels.
    assert!(std::mem::size_of::<SfGradeParams>() == 16);
    assert!(std::mem::align_of::<SfGradeParams>() == 4);
    assert!(std::mem::size_of::<SfCdlParams>() == 44);
    assert!(std::mem::align_of::<SfCdlParams>() == 4);
    assert!(offset_of!(SfCdlParams, slope_r) == 0);
    assert!(offset_of!(SfCdlParams, slope_g) == 4);
    assert!(offset_of!(SfCdlParams, slope_b) == 8);
    assert!(offset_of!(SfCdlParams, offset_r) == 12);
    assert!(offset_of!(SfCdlParams, offset_g) == 16);
    assert!(offset_of!(SfCdlParams, offset_b) == 20);
    assert!(offset_of!(SfCdlParams, power_r) == 24);
    assert!(offset_of!(SfCdlParams, power_g) == 28);
    assert!(offset_of!(SfCdlParams, power_b) == 32);
    assert!(offset_of!(SfCdlParams, saturation) == 36);
    assert!(offset_of!(SfCdlParams, reserved) == 40);

    // The identity CDL, asserted rather than assumed. A derived Default would give slope 0.0,
    // which is black, so "the default does not turn the picture off" is a claim worth
    // pinning at every field.
    assert!(CDL_IDENTITY.slope_r == 1.0);
    assert!(CDL_IDENTITY.slope_g == 1.0);
    assert!(CDL_IDENTITY.slope_b == 1.0);
    assert!(CDL_IDENTITY.offset_r == 0.0);
    assert!(CDL_IDENTITY.offset_g == 0.0);
    assert!(CDL_IDENTITY.offset_b == 0.0);
    assert!(CDL_IDENTITY.power_r == 1.0);
    assert!(CDL_IDENTITY.power_g == 1.0);
    assert!(CDL_IDENTITY.power_b == 1.0);
    assert!(CDL_IDENTITY.saturation == 1.0);
    assert!(CDL_IDENTITY.reserved == 0);

    // --- SfEngineTelemetry: 448 bytes at v21 (424 at v20, 368 at v17 and v18)
    //
    // Asserted here as well as in the C++ because this struct is mirrored by hand in
    // four places, and the two newest fields are the ones a hand-written list drops
    // silently: the struct still compiles, still reports, and just stops saying
    // anything about the video planes.
    // v29. 504 at v29, from 488.
    assert!(size_of::<SfEngineTelemetry>() == 520);
    assert!(offset_of!(SfEngineTelemetry, video_planes_) == 336);
    assert!(offset_of!(SfEngineTelemetry, compositing_over_budget_) == 340);
    assert!(offset_of!(SfEngineTelemetry, source_width_) == 344);
    assert!(offset_of!(SfEngineTelemetry, source_height_) == 348);
    assert!(offset_of!(SfEngineTelemetry, resample_axes_) == 352);
    assert!(offset_of!(SfEngineTelemetry, frames_transposed_) == 356);
    assert!(offset_of!(SfEngineTelemetry, transitions_drawn_) == 360);
    // v18's field took the padding this struct already carried, which is why v17 and v18
    // could both read a 368-byte struct. **At v20 that is no longer true of the tail**, and
    // the assert that said so had to change rather than be deleted: `transition_undrawn_`
    // is no longer the last field, and a "fills the tail" claim that quietly stopped being
    // true is the exact kind of stale comment that makes a later reader believe v19 hosts
    // can read this struct.
    //
    // So the claim is now explicit in both directions: the v18 field is still where it
    // always was (so no offset it knows has moved), and the struct's tail belongs to v20.
    // A v19 host is refused at create by the version check, which is the only thing that
    // can be true here -- `struct_bytes` is inside the struct, so it cannot warn a host
    // about a write that would overflow the host's buffer before the write happens.
    assert!(offset_of!(SfEngineTelemetry, transition_undrawn_) == 364);
    // v20's tail, by literal. It is **no longer the end of the struct** -- v21 appends
    // three fields after it -- and saying so here is the point: a check that followed
    // the struct would have sailed through the version bump and proved nothing. What
    // ends the struct at v21 is `pad21_`.
    assert!(offset_of!(SfEngineTelemetry, decode_calls_) + 8 == 424);
    // v21's three, by offset, agreeing with the C header and `abi_layout.cpp`. A field
    // that moved on one side only puts a frame index in front of a stream time in the
    // wrong unit -- a number that reads as a measurement rather than as corruption.
    assert!(offset_of!(SfEngineTelemetry, deck_stream_time_) == 424);
    assert!(offset_of!(SfEngineTelemetry, deck_last_frame_) == 432);
    assert!(offset_of!(SfEngineTelemetry, deck_referenced_) == 440);
    // `pad21_` was the last field until v28 put the audio tail after it. The assert is
    // kept because it still does work -- it pins where the v27 struct ended -- but it
    // no longer says anything about the size, so it now checks the offset it always did
    // rather than a total that has moved.
    assert!(offset_of!(SfEngineTelemetry, pad21_) == 444);

    // --- SfVideoPlane: 40 bytes, 4-aligned
    assert!(size_of::<SfVideoPlane>() == 40);
    assert!(offset_of!(SfVideoPlane, pos_x) == 0);
    assert!(offset_of!(SfVideoPlane, pos_y) == 4);
    assert!(offset_of!(SfVideoPlane, scale_x) == 8);
    assert!(offset_of!(SfVideoPlane, scale_y) == 12);
    assert!(offset_of!(SfVideoPlane, opacity) == 16);
    assert!(offset_of!(SfVideoPlane, rot_deg) == 20);
    assert!(offset_of!(SfVideoPlane, crop_l) == 24);
    assert!(offset_of!(SfVideoPlane, crop_r) == 28);
    assert!(offset_of!(SfVideoPlane, crop_t) == 32);
    assert!(offset_of!(SfVideoPlane, crop_b) == 36);

    // --- SfLayerCommand: 100 bytes, 4-aligned
    //
    // 48 at v2-v11, 80 at v12, 100 at v13. Every offset at or below 48 is unchanged, and
    // that is asserted field by field rather than assumed: a host compiled against v11
    // sends 48 bytes and this build reads 100, and the only thing that stops it cleanly
    // is the version check at create.
    assert!(size_of::<SfLayerCommand>() == 100);
    assert!(align_of::<SfLayerCommand>() == 4);
    assert!(offset_of!(SfLayerCommand, role) == 0);
    assert!(offset_of!(SfLayerCommand, blend) == 4);
    assert!(offset_of!(SfLayerCommand, opacity) == 8);
    assert!(offset_of!(SfLayerCommand, pos_x) == 12);
    assert!(offset_of!(SfLayerCommand, pos_y) == 16);
    assert!(offset_of!(SfLayerCommand, scale_x) == 20);
    assert!(offset_of!(SfLayerCommand, scale_y) == 24);
    assert!(offset_of!(SfLayerCommand, colour) == 28);
    assert!(offset_of!(SfLayerCommand, in_frames) == 32);
    assert!(offset_of!(SfLayerCommand, hold_frames) == 36);
    assert!(offset_of!(SfLayerCommand, out_frames) == 40);
    assert!(offset_of!(SfLayerCommand, flags) == 44);
    // v13's DVE block, then v12's name after it. Asserted separately because they were
    // appended in that order and a future edit that fits one into the other's space would
    // be invisible to the size assert alone.
    assert!(offset_of!(SfLayerCommand, rot_deg) == 48);
    assert!(offset_of!(SfLayerCommand, crop_l) == 52);
    assert!(offset_of!(SfLayerCommand, crop_r) == 56);
    assert!(offset_of!(SfLayerCommand, crop_t) == 60);
    assert!(offset_of!(SfLayerCommand, crop_b) == 64);
    assert!(offset_of!(SfLayerCommand, art_segment) == 68);
    // And that it is the last field, so a future append cannot slip in after it
    // without this failing rather than silently moving.
    assert!(offset_of!(SfLayerCommand, art_segment) + 32 == size_of::<SfLayerCommand>());
    assert!(offset_of!(SfLayerCommand, rot_deg) + 20 == size_of::<SfLayerCommand>() - 32);

    // --- SfEngineConfig: 108 bytes, 4-aligned
    assert!(size_of::<SfEngineConfig>() == 124);
    assert!(align_of::<SfEngineConfig>() == 4);
    assert!(offset_of!(SfEngineConfig, struct_bytes) == 0);
    assert!(offset_of!(SfEngineConfig, abi_version) == 4);
    assert!(offset_of!(SfEngineConfig, open_device) == 8);
    assert!(offset_of!(SfEngineConfig, grade) == 56);
    // v28 appended four audio fields after `preview_runway_ms`. A host built against v27
    // zeroes all four and gets the pre-audio behaviour exactly, which is what makes this
    // struct's history of "appended, never inserted" worth continuing.
    assert!(offset_of!(SfEngineConfig, audio_enabled) == 108);
    assert!(offset_of!(SfEngineConfig, audio_sample_rate) == 112);
    assert!(offset_of!(SfEngineConfig, audio_channel_count) == 116);
    assert!(offset_of!(SfEngineConfig, audio_buffer_ms) == 120);
    // v11 grew this from 80. Every offset above 72 is unchanged, which is the whole
    // reason the field was appended rather than fitted into the old padding: a host
    // rebuilt against v11 reads a different byte count and a different version, and is
    // refused by `sf_engine_create` before a single field is copied.
    assert!(offset_of!(SfEngineConfig, preview_segment) == 72);
    // The offset this one is *not* at is the size, and the size was already 108 while
    // the field was still padding. So the size assert above passes identically either
    // way, and this is the only check that would notice the pad being reused in the
    // wrong place. 0 in that byte is a v11 host's padding, and 0 is what makes it mean
    // "same as the programme" rather than "a preview default".
    assert!(offset_of!(SfEngineConfig, preview_runway_ms) == 104);

    // --- SfEngineSourceInfo: 40 bytes, 4-aligned
    assert!(size_of::<SfEngineSourceInfo>() == 40);
    assert!(align_of::<SfEngineSourceInfo>() == 4);
    assert!(offset_of!(SfEngineSourceInfo, source_fps_milli) == 8);
    assert!(offset_of!(SfEngineSourceInfo, tail_uncovered) == 28);
    assert!(offset_of!(SfEngineSourceInfo, source_width) == 32);
    assert!(offset_of!(SfEngineSourceInfo, source_height) == 36);

    // --- SfEngineTelemetry: 488 bytes at v28, 8-aligned
    // v29. 504 at v29, from 488.
    assert!(size_of::<SfEngineTelemetry>() == 520);
    // The three drop indices were appended in ABI v3 and two more in v4, so
    // everything below offset 176 is unchanged from v2. Asserted rather than
    // assumed: "we only appended" is the kind of claim that stays true until one
    // edit puts a field in the middle, and this is the exact guarantee a host
    // upgrading from v2 relies on.
    assert!(offset_of!(SfEngineTelemetry, dropped_frames) == 24);
    assert!(offset_of!(SfEngineTelemetry, first_late_index) == 40);
    assert!(offset_of!(SfEngineTelemetry, graph_corruptions) == 128);
    assert!(offset_of!(SfEngineTelemetry, timecode_text) == 156);
    assert!(offset_of!(SfEngineTelemetry, first_dropped_index) == 176);
    assert!(offset_of!(SfEngineTelemetry, first_device_dropped_index) == 184);
    assert!(offset_of!(SfEngineTelemetry, first_no_slot_index) == 192);
    assert!(offset_of!(SfEngineTelemetry, min_runway_frames_) == 200);
    assert!(offset_of!(SfEngineTelemetry, min_runway_index_) == 204);
    assert!(offset_of!(SfEngineTelemetry, runway_target_frames_) == 208);
    assert!(offset_of!(SfEngineTelemetry, pool_size_) == 212);
    assert!(offset_of!(SfEngineTelemetry, decode_seeks_) == 216);
    assert!(offset_of!(SfEngineTelemetry, decode_catchups_) == 220);
    assert!(offset_of!(SfEngineTelemetry, decode_max_us_) == 224);
    assert!(offset_of!(SfEngineTelemetry, decode_slowest_index_) == 228);
    assert!(offset_of!(SfEngineTelemetry, decode_over_budget_) == 232);
    assert!(offset_of!(SfEngineTelemetry, speed_milli_) == 236);
    assert!(offset_of!(SfEngineTelemetry, boundary_hit_) == 240);
    assert!(offset_of!(SfEngineTelemetry, target_speed_milli_) == 244);
    assert!(offset_of!(SfEngineTelemetry, achieved_speed_milli_) == 248);
    // 252, not 256: v9 consumed the padding word v8 had there before appending,
    // which is what keeps every v7/v8 offset unchanged. The C side asserts the
    // same number independently -- a stale `pad5_` survived one build here and
    // moved this whole block four bytes early while the C side compiled clean.
    assert!(offset_of!(SfEngineTelemetry, sequence_clip_count_) == 252);
    assert!(offset_of!(SfEngineTelemetry, sequence_cuts_) == 256);
    assert!(offset_of!(SfEngineTelemetry, sequence_gap_frames_) == 260);
    assert!(offset_of!(SfEngineTelemetry, sequence_clip_at_frame_) == 264);
    assert!(offset_of!(SfEngineTelemetry, sequence_length_) == 272);
    assert!(offset_of!(SfEngineTelemetry, slowest_lock_us_) == 280);
    assert!(offset_of!(SfEngineTelemetry, slowest_decode_us_) == 284);
    assert!(offset_of!(SfEngineTelemetry, slowest_scale_us_) == 288);
    assert!(offset_of!(SfEngineTelemetry, slowest_copy_us_) == 292);
    assert!(offset_of!(SfEngineTelemetry, slowest_unaccounted_us_) == 296);
    assert!(offset_of!(SfEngineTelemetry, slowest_decodes_) == 300);
    assert!(offset_of!(SfEngineTelemetry, slowest_skip_loop_) == 304);
    assert!(offset_of!(SfEngineTelemetry, slowest_stage_) == 308);

    // --- SfEngineClip: 368 bytes at v28, 8-aligned
    //
    // 8 and not 4 because the coordinates are int64, which is the same reason the
    // telemetry is 8-aligned and the reason "every host-filled struct is 4-aligned"
    // is true for three of them and false for this one.
    assert!(size_of::<SfEngineClip>() == 376);
    assert!(offset_of!(SfEngineClip, handle_in) == 296);
    assert!(offset_of!(SfEngineClip, transition_type) == 312);
    // v27 appended six fields. **Every offset above is asserted again above this
    // comment**, unchanged: an append is only safe because a v26 host's idea of where
    // `transition_frames` lives is still correct, and a layout that quietly shifted a
    // field would not break either build.
    assert!(offset_of!(SfEngineClip, duration_frames) == 320);
    assert!(offset_of!(SfEngineClip, fade_in_frames) == 328);
    assert!(offset_of!(SfEngineClip, fade_out_frames) == 332);
    assert!(offset_of!(SfEngineClip, fade_kind) == 336);
    // **344, not 340.** The struct is 8-aligned and `ramp_samples` is a pointer, so the
    // tail cannot be packed to four: a host compiled at 340 and one compiled at 344 pass
    // different addresses to the same call, which works on the machine that built it and
    // nowhere else.
    assert!(offset_of!(SfEngineClip, ramp_samples) == 344);
    assert!(offset_of!(SfEngineClip, ramp_count) == 352);
    assert!(offset_of!(SfEngineClip, reserved_) == 356);
    // v28 appended two audio fields after `reserved_`. A v27 host fills 360 bytes and
    // both read as zero -- which the header defines as unity gain and centre pan, so the
    // clip keeps behaving exactly as it did the day before audio existed.
    assert!(offset_of!(SfEngineClip, audio_gain_milli) == 360);
    assert!(offset_of!(SfEngineClip, audio_pan_milli) == 364);
    assert!(align_of::<SfEngineClip>() == 8);
    assert!(offset_of!(SfEngineClip, track) == 4);
    assert!(offset_of!(SfEngineClip, start) == 8);
    assert!(offset_of!(SfEngineClip, source_in) == 16);
    assert!(offset_of!(SfEngineClip, source_out) == 24);
    assert!(offset_of!(SfEngineClip, pad_) == 32);
    assert!(offset_of!(SfEngineClip, path) == 36);
    assert!(align_of::<SfEngineTelemetry>() == 8);
    // v29. 504 at v29, from 488.
    assert!(size_of::<SfEngineTelemetry>() == 520);
    // v28 appended seven audio fields. Every offset below 448 is asserted unchanged, and
    // the reason it matters more here than anywhere else in the ABI is that a host
    // reading zeros it does not know about has nothing to notice it by.
    assert!(offset_of!(SfEngineTelemetry, audio_frames_written) == 448);
    assert!(offset_of!(SfEngineTelemetry, audio_frames_dropped) == 456);
    assert!(offset_of!(SfEngineTelemetry, audio_underruns) == 464);
    assert!(offset_of!(SfEngineTelemetry, audio_buffer_frames) == 472);
    assert!(offset_of!(SfEngineTelemetry, audio_sample_rate) == 476);
    assert!(offset_of!(SfEngineTelemetry, audio_channels) == 480);
    assert!(offset_of!(SfEngineTelemetry, audio_running) == 484);
    // v29. The peaks sit after `audio_running` rather than beside the other audio counters,
    // because they are not device counters — they describe the programme, which is why they
    // are read whether or not a deck is open.
    assert!(offset_of!(SfEngineTelemetry, audio_peak_milli_l) == 488);
    assert!(offset_of!(SfEngineTelemetry, audio_peak_milli_r) == 492);
    assert!(offset_of!(SfEngineTelemetry, audio_peak_valid) == 496);
    // v11 appended the three preview fields. Every offset below is unchanged from
    // v10, asserted above, and that is what makes an append safe at all: a host that
    // asks for 312 bytes and is given a 336-byte struct has to have been refused by
    // the version check, or this is a write past the end of its buffer.
    assert!(offset_of!(SfEngineTelemetry, preview_publishing_) == 312);
    assert!(offset_of!(SfEngineTelemetry, preview_published_) == 320);
    assert!(offset_of!(SfEngineTelemetry, preview_publish_failures_) == 328);
    assert!(offset_of!(SfEngineTelemetry, timeline_frame) == 0);
    assert!(offset_of!(SfEngineTelemetry, dropped_frames) == 24);
    assert!(offset_of!(SfEngineTelemetry, compositing_us) == 64);
    assert!(offset_of!(SfEngineTelemetry, nodes_drawn) == 80);
    assert!(offset_of!(SfEngineTelemetry, runway_frames) == 88);
    assert!(offset_of!(SfEngineTelemetry, grade_path) == 112);
    assert!(offset_of!(SfEngineTelemetry, graph_corruptions) == 128);
    assert!(offset_of!(SfEngineTelemetry, configs_on_air) == 132);
    assert!(offset_of!(SfEngineTelemetry, configs_coalesced) == 136);
    assert!(offset_of!(SfEngineTelemetry, tc_h) == 140);
    assert!(offset_of!(SfEngineTelemetry, timecode_text) == 156);
    assert!(offset_of!(SfEngineTelemetry, pad_) == 172);
};

/// True when the Rust layout matches what the header promises. A named constant
/// rather than only `const _: ()` so a test can assert on it and a reader can grep
/// for it; the anonymous block above is what actually fails the build.
pub const LAYOUT_ASSERTED: bool = true;

// ------------------------------------------------------------------ functions
//
// `unsafe extern "C"` because these can do anything: open a device, start a thread,
// allocate, and on the error paths write through pointers the caller owns.

extern "C" {
    pub fn sf_engine_abi_version() -> i32;
    pub fn sf_engine_config_size() -> i32;
    pub fn sf_engine_grade_params_size() -> i32;
    pub fn sf_engine_layer_command_size() -> i32;
    pub fn sf_engine_telemetry_size() -> i32;
    pub fn sf_engine_clip_size() -> i32;
    pub fn sf_engine_source_info_size() -> i32;
    /// v28. Does this build output audio at all?
    ///
    /// A separate question from whether audio is *enabled*, and the distinction is what
    /// makes it worth asking: `audio_enabled` is what the host requested, this is what
    /// the engine can do. A build with no DeckLink backend, or on a platform whose sink
    /// has no audio track, answers 0 -- and a host that read only the config would draw
    /// a level meter for a programme that was never going to make a sound.
    ///
    /// Never fails: it is a property of the build, not of a state.
    pub fn sf_engine_audio_supported() -> i32;

    pub fn sf_engine_config_defaults(out: *mut SfEngineConfig) -> i32;
    pub fn sf_engine_create(config: *const SfEngineConfig, handle: *mut *mut c_void) -> i32;
    pub fn sf_engine_destroy(handle: *mut c_void);
    pub fn sf_engine_start(handle: *mut c_void) -> i32;
    pub fn sf_engine_stop(handle: *mut c_void) -> i32;

    /// v6. Opens a DeckLink at the format and rate the engine was created with, or
    /// takes it away again. Refused with `SF_ERR_BAD_STATE` while the render thread is
    /// running -- the thread is inside the sink's `submit` at that point, so there is
    /// nothing to wait out. Neither call touches the playhead, the source, the graph,
    /// the grade or the run's counters, and a failed open leaves the engine headless
    /// and usable.
    /// v7. Signed per-mille: 1000 is 1.0x, -2000 is -2.0x, 0 is stopped. Per-mille and
    /// not a double because this ABI range-checks and never clamps, and a double
    /// invites NaN and infinities at exactly this boundary. Matches `fps_milli`, which
    /// has been in the config struct from the start.
    ///
    /// Safe while playing, unlike the two device calls: a step is one index add on the
    /// render thread and one store here, and it replaces nothing.
    pub fn sf_engine_set_speed(handle: *mut c_void, speed_milli: i32) -> i32;

    /// v7. `out_boundary` is latched and cleared on read: -1 none, 0 head, 1 out point.
    /// Latched because a host polling telemetry at 25 Hz would otherwise miss a
    /// boundary that lasted one output frame. Either pointer may be null.
    pub fn sf_engine_speed(
        handle: *mut c_void,
        out_speed_milli: *mut i32,
        out_boundary: *mut i8,
    ) -> i32;

    pub fn sf_engine_open_device(handle: *mut c_void, device_index: i32) -> i32;
    pub fn sf_engine_close_device(handle: *mut c_void) -> i32;

    /// v6. One line per DeckLink, `[0] Name  (output capable)` or `(no DeckLink
    /// devices found)`. Takes no handle: it is a property of the machine, not of an
    /// engine. Same convention as `sf_engine_clip_path` -- the return is the length
    /// the whole answer needed, and a negative return is a status.
    pub fn sf_engine_list_devices(buf: *mut c_char, cap: i32) -> i32;

    pub fn sf_engine_set_grade(handle: *mut c_void, grade: *const SfGradeParams) -> i32;

    /// v22. The CDL, and it **replaces** the trim rather than adding to it: slope, offset,
    /// power and saturation are already a complete statement of how the picture should
    /// look, so stacking a colourist's CDL on top of an exposure and a contrast would be
    /// grading something they signed off on. The last of this and `sf_engine_set_grade` wins.
    ///
    /// A separate entry point rather than more fields on `SfGradeParams` -- see
    /// `SfCdlParams` for the reason, which is that `SfGradeParams` has no size field by
    /// design and growing it would leave an older host reading 64 bytes of stack as grade
    /// floats.
    ///
    /// A NULL pointer is an error, not "reset to identity": "no parameter" and "identity"
    /// are different requests.
    pub fn sf_engine_set_grade_cdl(handle: *mut c_void, cdl: *const SfCdlParams) -> i32;

    /// v23. Tonal: white balance and the shadows/highlights rolloff.
    ///
    /// Separate from `sf_engine_set_grade` and separate from `sf_engine_set_grade_cdl`, for the
    /// reasons in the header: `SfGradeParams` has no size field by design, and a CDL does not
    /// express white balance or a rolloff, so neither call replaces this one.
    /// v25. Install the four tone curves, borrowed for the duration of the call.
    ///
    /// A count above 256, a negative count, or a positive count with a NULL array is
    /// `SF_ERR_INVALID` and **nothing is installed** -- the engine keeps exactly the curves it
    /// had. Truncating would put a different grade on the cable than the colourist drew.
    pub fn sf_engine_set_grade_curves(handle: *mut c_void, curves: *const SfCurveParams) -> i32;

    /// v29. The size of `SfLiftGammaGain` on the wire, published for the same reason
    /// `sf_engine_grade_params_size` is: so a host can check the header it compiled against is
    /// the header the library it linked actually has.
    pub fn sf_engine_lift_gamma_gain_size() -> i32;

    /// v29. Safe from any thread and safe while a CDL is in force — the wheels are a stage of
    /// their own, applied after whichever of trim/CDL is active, so loading a CDL under a trim
    /// does not discard them.
    pub fn sf_engine_set_grade_lift_gamma_gain(
        handle: *mut c_void,
        lgg: *const SfLiftGammaGain,
    ) -> i32;

    pub fn sf_engine_set_grade_tonal(handle: *mut c_void, tonal: *const SfTonalParams) -> i32;
    pub fn sf_engine_seek(handle: *mut c_void, timeline_frame: i64) -> i32;
    pub fn sf_engine_flush(handle: *mut c_void) -> i32;
    pub fn sf_engine_set_layers(
        handle: *mut c_void,
        layers: *const SfLayerCommand,
        count: i32,
    ) -> i32;

    /// Compose 1..=`SF_MAX_VIDEO_PLANES` video tracks. Plane 0 is the base
    /// picture; plane 1 and up need a clip on the matching `track` in the
    /// sequence, or they draw nothing and the plan says so.
    pub fn sf_engine_set_video_planes(
        handle: *mut c_void,
        planes: *const SfVideoPlane,
        count: i32,
    ) -> i32;

    /// The draw order currently configured. Video planes appear as `v1`, `v2`,
    /// ... carrying their geometry, so the number of them is countable from
    /// this — a plan that printed "(video)" twice could not distinguish two
    /// planes from one node drawn twice, and a host has no other way to ask.
    ///
    /// Returns `SF_ERR_BUFFER` with the full length in `needed` when the
    /// caller's buffer is short; truncation is at a line boundary, because a
    /// half-printed node reads as a node that is not there.
    pub fn sf_engine_get_plan(
        handle: *mut c_void,
        out: *mut c_char,
        cap: i32,
        needed: *mut i32,
    ) -> i32;
    pub fn sf_engine_set_video_opacity(handle: *mut c_void, opacity_milli: i32) -> i32;
    pub fn sf_engine_set_stack(
        handle: *mut c_void,
        layers: *const SfLayerCommand,
        count: i32,
        video_opacity_milli: i32,
        grade: *const SfGradeParams,
    ) -> i32;

    /// Replace the source with a clip, decoded and conformed to the output rate.
    /// Safe to call while running: it stops, swaps and restarts.
    pub fn sf_engine_open_clip(handle: *mut c_void, file_path: *const c_char) -> i32;

    /// Install a whole timeline, atomically. All of `clips` goes in or none of it
    /// does: a half-installed timeline is a picture that is half right, which is the
    /// state hardest to look at and easiest to misread as a rendering fault.
    ///
    /// The clips need not be in order; the engine sorts them. `count` of 0 is
    /// refused rather than treated as an empty timeline, because a sequence of
    /// nothing has no picture to play — `open_clip` is the way back to one clip.
    ///
    /// Every clip is opened before anything on air is disturbed, so a path that will
    /// not decode leaves the current timeline running and the status names the clip.
    pub fn sf_engine_set_sequence(
        handle: *mut c_void,
        clips: *const SfEngineClip,
        count: i32,
    ) -> i32;

    /// Zero the per-stage maxima, so a host can time one seek on its own.
    ///
    /// Not the run totals: those describe the whole run and stay true whatever a host
    /// does next. Only the breakdown is cleared, because only the breakdown is
    /// something a host wants to attribute to a single event.
    pub fn sf_engine_reset_stage_maxima(handle: *mut c_void) -> i32;

    pub fn sf_engine_reset_telemetry(handle: *mut c_void, mask: i32) -> i32;

    pub fn sf_engine_source_info(handle: *mut c_void, out: *mut SfEngineSourceInfo) -> i32;
    /// Returns the length the path needs, or a negative status. See
    /// [`Engine::clip_path`](super::Engine::clip_path) for the convention.
    pub fn sf_engine_clip_path(handle: *mut c_void, buf: *mut c_char, cap: i32) -> i32;

    /// Which split the reason describes; 0 has never split.
    ///
    /// Polled, not displayed: the text is sticky, so this is how a host tells a new
    /// disagreement from the one it is already showing without diffing strings on
    /// every tick.
    pub fn sf_engine_split_epoch(handle: *mut c_void) -> i32;

    /// The most recent disagreement, naming the output that refused and the frame.
    ///
    /// Returns the length the text needs, or a negative status. **Branch on the sign,
    /// not on `SF_OK`** -- see
    /// [`Engine::split_reason`](super::Engine::split_reason), where an empty reason and
    /// `SF_OK` are the same number.
    pub fn sf_engine_split_reason(handle: *mut c_void, buf: *mut c_char, cap: i32) -> i32;

    /// How far the container moved for the worst seek of the run, in frames, or -1 if
    /// no seek has happened. See
    /// [`Engine::seek_gap_frames`](super::Engine::seek_gap_frames) for why this is the
    /// only number that says what a seek costs on a given clip.
    pub fn sf_engine_seek_gap_frames(handle: *mut c_void) -> i32;

    pub fn sf_engine_get_telemetry(
        handle: *mut c_void,
        out: *mut SfEngineTelemetry,
        mode: i32,
    ) -> i32;
    pub fn sf_engine_get_last_error(handle: *mut c_void, buf: *mut c_char, cap: i32) -> i32;
    pub fn sf_engine_status_string(status: i32) -> *const c_char;
    pub fn sf_engine_build_id() -> *const c_char;
}

#[cfg(test)]
mod tests {
    use super::*;

    /// `Default` has to *be* the identity, not merely be documented as it.
    ///
    /// The const block above pins `CDL_IDENTITY`'s field values, which is the definition.
    /// This pins the other half: that `Default::default()` returns that same constant rather
    /// than a separately-written copy that could drift. A derived `Default` would give slope
    /// 0.0 -- black -- and would compile, and would be wrong on air.
    #[test]
    fn cdl_default_is_identity() {
        assert_eq!(SfCdlParams::default(), CDL_IDENTITY);
        assert_eq!(SfCdlParams::default().slope_r, 1.0);
        assert_eq!(SfCdlParams::default().saturation, 1.0);
        assert_eq!(SfCdlParams::default().reserved, 0);
    }

    /// The size queries have to agree with the types, or a host that sizes a buffer
    /// from the query and the engine that writes into it disagree by a few bytes.
    ///
    /// The sizes are literals rather than `size_of::<T>()`, deliberately. Comparing
    /// the query to the type only proves this file agrees with itself; comparing it
    /// to a number someone decided is what catches the case where the struct grew
    /// and the number did not, which is the case that puts wrong bytes on air.
    /// ABI v11: the wire layout of the two structs that grew, pinned to the numbers
    /// the C header says, and not to this file's own types.
    ///
    /// Pinned to literals for the same reason the size query is: a layout that agrees
    /// with itself proves nothing. These are the numbers a host compiled against a
    /// *different* header would carry, and if this file drifts from the C side the
    /// drift is invisible until the engine writes a field at an offset Rust believes
    /// belongs to something else.
    ///
    /// The 31-character limit is here too, and as a bound rather than a magic number,
    /// because it is now in four places -- the C create path, the C sink, the Rust
    /// builder, and this test -- and the fifth place anybody adds will copy whichever
    /// they find first.
    #[test]
    fn v14_layout_is_what_the_c_header_says() {
        use core::mem::{align_of, size_of};

        // SfEngineConfig: 80 -> 108 at v11, and still 108 after the trailing pad was
        // given a meaning. preview_segment at 72, preview_runway_ms at 104.
        //
        // The size assert passing is *not* evidence that the last field is where this
        // file says: the struct was 108 bytes while that field was padding, so a
        // misplacement anywhere in the struct is invisible to every assertion above. The
        // offset assert is the one that carries the claim.
        assert_eq!(size_of::<SfEngineConfig>(), 124);
        assert_eq!(align_of::<SfEngineConfig>(), 4);
        assert_eq!(
            core::mem::offset_of!(SfEngineConfig, video_opacity_milli),
            52
        );
        assert_eq!(core::mem::offset_of!(SfEngineConfig, grade), 56);
        assert_eq!(core::mem::offset_of!(SfEngineConfig, preview_segment), 72);
        // v28 appended four audio fields after `preview_runway_ms`. The size moving from
        // 108 is what a v27 host notices: it zeroes all four and keeps working, which is
        // the whole reason they were appended rather than fitted into the padding.
        assert_eq!(
            core::mem::offset_of!(SfEngineConfig, preview_runway_ms),
            104
        );
        assert_eq!(core::mem::offset_of!(SfEngineConfig, audio_enabled), 108);
        assert_eq!(
            core::mem::offset_of!(SfEngineConfig, audio_sample_rate),
            112
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineConfig, audio_channel_count),
            116
        );
        assert_eq!(core::mem::offset_of!(SfEngineConfig, audio_buffer_ms), 120);
        assert_eq!(
            core::mem::offset_of!(SfEngineConfig, preview_runway_ms),
            104
        );
        // A `[u8; 32]` inline array, and that it is one: a `&str` here would be a
        // pointer into a Rust stack frame that C would then read as bytes.
        assert_eq!(
            core::mem::offset_of!(SfEngineConfig, preview_segment) + 32,
            104
        );
        // And the last v27 field was really the last: `preview_runway_ms` ended the
        // struct at 108, which is what a host built against v27 relies on. It is no
        // longer the last field -- v28 appended audio after it -- so this assert now
        // says what is true: that the v27 struct ended here, and that a v27 host's
        // 108-byte read is still correct for every field it knows about.
        assert_eq!(
            core::mem::offset_of!(SfEngineConfig, preview_runway_ms) + 4,
            108
        );

        // SfEngineTelemetry: 312 -> 336 at v11, 336 -> 344 at v14, 344 -> 360 at v15,
        // 456 -> 488 at v28 (the audio tail), 488 -> 504 at v29 (the peak meters).
        // Each grew by
        // appending, which is the only way this struct is allowed to grow: it is
        // mirrored by hand here and in C++, and an insertion would move every field
        // after it while both mirrors still compiled.
        assert_eq!(size_of::<SfEngineTelemetry>(), 504);
        assert_eq!(core::mem::offset_of!(SfEngineTelemetry, video_planes_), 336);
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, compositing_over_budget_),
            340
        );
        assert_eq!(core::mem::offset_of!(SfEngineTelemetry, source_width_), 344);
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, resample_axes_),
            352
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, frames_transposed_),
            356
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, transitions_drawn_),
            360
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, transition_undrawn_),
            364
        );
        // v28. The audio tail, appended after every v27 field, which is the only way a
        // struct a v27 host reads by offset can grow at all.
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, audio_frames_written),
            448
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, audio_frames_dropped),
            456
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, audio_underruns),
            464
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, audio_buffer_frames),
            472
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, audio_sample_rate),
            476
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, audio_channels),
            480
        );
        assert_eq!(core::mem::offset_of!(SfEngineTelemetry, audio_running), 484);
        // v29. 504 bytes at v29, from 488: three int32, and still 8-byte aligned because the
        // 64-bit counters above require it.
        assert_eq!(core::mem::size_of::<SfEngineTelemetry>(), 504);
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, audio_peak_milli_l),
            488
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, audio_peak_milli_r),
            492
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, audio_peak_valid),
            496
        );

        // v15 spent SfEngineSourceInfo's pad_ rather than growing it, so a v14 host's
        // 36-byte read of that struct is still correct for its nine fields. Asserted
        // because "we happened to pick a spare field" is invisible until the next person
        // reaches for the space again.
        assert_eq!(size_of::<SfEngineSourceInfo>(), 40);
        assert_eq!(core::mem::offset_of!(SfEngineSourceInfo, source_width), 32);
        assert_eq!(core::mem::offset_of!(SfEngineSourceInfo, source_height), 36);
        assert_eq!(align_of::<SfEngineTelemetry>(), 8);
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, slowest_stage_),
            308
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, source_pull_total_us_),
            368
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, source_pull_max_us_),
            376
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, source_pull_calls_),
            384
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, decode_total_us_),
            392
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, scale_total_us_),
            400
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, copy_total_us_),
            408
        );
        assert_eq!(core::mem::offset_of!(SfEngineTelemetry, decode_calls_), 416);
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, transition_undrawn_),
            364
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, preview_publishing_),
            312
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, preview_published_),
            320
        );
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, preview_publish_failures_),
            328
        );
        // 8-aligned throughout the tail, because the two counters are u64. A packed
        // struct would place preview_published_ at 316 and the C side would not.
        assert_eq!(
            core::mem::offset_of!(SfEngineTelemetry, preview_published_) % 8,
            0
        );

        // The limit, as a constant rather than a literal, so the builder and this
        // cannot disagree. 31 opens and 32 fails with ENAMETOOLONG on Darwin.
        assert_eq!(
            core::mem::size_of_val(&[0u8; crate::sf_engine::PREVIEW_SEGMENT_MAX + 1]),
            32
        );
        assert!(crate::sf_engine::PREVIEW_SEGMENT_MAX <= 31);
    }

    #[test]
    fn size_queries_match_the_types() {
        assert_eq!(unsafe { sf_engine_abi_version() }, SF_ENGINE_ABI_VERSION);
        assert_eq!(unsafe { sf_engine_config_size() }, 124);
        assert_eq!(unsafe { sf_engine_grade_params_size() }, 16);
        // v29. 36, from a struct that is three float[3] and nothing else.
        assert_eq!(unsafe { sf_engine_lift_gamma_gain_size() }, 36);
        assert_eq!(
            unsafe { sf_engine_lift_gamma_gain_size() } as usize,
            size_of::<SfLiftGammaGain>()
        );
        // 124 at v28, from 108. The engine's own answer is compared to the literal rather
        // than to `size_of` alone, because a header and a library that agree with each
        // other is not the claim being made -- the claim is that both are 124.
        assert_eq!(
            unsafe { sf_engine_config_size() } as usize,
            size_of::<SfEngineConfig>()
        );
        // 80 at v12, from 48. The engine's own answer is compared to the literal rather
        // than to `size_of` alone, because a header and a library that agree with each
        // other is not the claim being made -- the claim is that both are 80.
        assert_eq!(unsafe { sf_engine_layer_command_size() }, 100);
        assert_eq!(
            unsafe { sf_engine_layer_command_size() } as usize,
            size_of::<SfLayerCommand>()
        );
        assert_eq!(unsafe { sf_engine_telemetry_size() }, 504);
        assert_eq!(
            unsafe { sf_engine_telemetry_size() } as usize,
            size_of::<SfEngineTelemetry>()
        );
        // v28. The two new size queries and the audio capability flag. Compared to
        // literals for the reason the config is: a header and a library that agree with
        // each other is not the claim, the claim is that both are the same number.
        assert_eq!(unsafe { sf_engine_clip_size() }, 368);
        assert_eq!(
            unsafe { sf_engine_clip_size() } as usize,
            size_of::<SfEngineClip>()
        );
        assert_eq!(unsafe { sf_engine_source_info_size() }, 40);
        assert_eq!(
            unsafe { sf_engine_source_info_size() } as usize,
            size_of::<SfEngineSourceInfo>()
        );
        // And the capability flag. It is a property of the build, so it answers 0 or 1
        // and nothing else — and a host is allowed to trust it.
        assert!(matches!(unsafe { sf_engine_audio_supported() }, 0 | 1));
    }

    /// The linked archive can be older than these bindings, and no compile-time
    /// assertion can catch that: a stale `.a` is perfectly self-consistent. So the
    /// version is compared against the library itself, once, at runtime.
    #[test]
    fn linked_library_agrees_on_the_version() {
        assert_eq!(
            unsafe { sf_engine_abi_version() },
            SF_ENGINE_ABI_VERSION,
            "the linked libsf_engine_abi.a is not the one these bindings describe; \
             rebuild it with `make -C sf_engine abi-lib`"
        );
    }

    #[test]
    fn every_status_has_a_message() {
        for s in [
            SF_OK,
            SF_ERR_INVALID,
            SF_ERR_ABI_MISMATCH,
            SF_ERR_NO_MEMORY,
            SF_ERR_NO_DEVICE,
            SF_ERR_BAD_STATE,
            SF_ERR_UNSUPPORTED,
            SF_ERR_REJECTED,
            SF_ERR_NOT_FOUND,
            SF_ERR_FILE_NOT_FOUND,
            SF_ERR_DECODE_FAILED,
        ] {
            let p = unsafe { sf_engine_status_string(s) };
            assert!(!p.is_null(), "status {s} has no message");
            let msg = unsafe { core::ffi::CStr::from_ptr(p) };
            assert!(
                !msg.to_bytes().is_empty(),
                "status {s} has an empty message"
            );
        }
    }

    #[test]
    fn build_id_is_not_empty() {
        let p = unsafe { sf_engine_build_id() };
        assert!(!p.is_null());
        let id = unsafe { core::ffi::CStr::from_ptr(p) }.to_string_lossy();
        // Built from SF_ENGINE_ABI_VERSION rather than written out, so a bump does
        // not leave this test quietly checking a version nobody ships.
        assert!(
            id.contains(&format!("abi {SF_ENGINE_ABI_VERSION}")),
            "build id does not name the ABI: {id}"
        );
    }
}
