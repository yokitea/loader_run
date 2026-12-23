//! A safe Rust wrapper over the sf_engine C ABI.
//!
//! The C side is already thread-safe and already documents what each call does. This
//! module's whole job is to make that usable without the caller touching a raw
//! pointer, and there are exactly three things it has to get right for that to be
//! worth anything:
//!
//! 1. **The error channel collapses into `Result`.** The C ABI returns a status code
//!    *and* keeps a per-engine message. A wrapper that only forwards the code throws
//!    away the half that says why, and every caller ends up calling
//!    `get_last_error` by hand and getting it subtly wrong. Here a failure is an
//!    [`Error`] carrying both.
//!
//! 2. **The one call with a side effect says so in its name.**
//!    [`Engine::telemetry_and_stop`] stops the engine before reading, so the counters
//!    describe one moment instead of straddling several. That is worth having and it
//!    is not worth hiding behind a method called `telemetry` with a mode flag.
//!
//! 3. **`Send` and `Sync` are justified, not assumed.** See the safety note on the
//!    impls.
//!
//! What this cannot do yet, and it is worth knowing before wiring a UI to it:
//!
//! - **There is no completion callback.** Telemetry is poll-only, so a Tauri app
//!   emits updates by asking.
//! - **Counters are cumulative for the life of the handle, not per clip.** A dropped
//!   frame during a clip swap is a dropped frame, which is the right answer for a
//!   health check and the wrong one for "how did this clip play".
//! - **`device_index` is honoured but not exercised from here.** The integration
//!   tests are headless; the hardware test is `#[ignore]`d and has to be asked for.

use std::ffi::{c_char, c_void, CStr, CString};
use std::fmt;
use std::marker::PhantomData;
use std::path::{Path, PathBuf};
use std::ptr::NonNull;

use super::sys;

/// A failure from the engine: the status, and whatever the engine said about it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Error {
    pub status: i32,
    pub detail: String,
}

impl Error {
    fn from_status(status: i32, detail: String) -> Self {
        Self { status, detail }
    }

    /// A refusal this side made before the engine was asked, with a reason a person can
    /// act on. Used for the argument checks that are cheaper to make here than to make
    /// the engine do them — but **only** ones the engine also refuses, never ones only
    /// this side knows about. A host-side validator that disagrees with the engine's is a
    /// second source of truth, which is the shape of the bug this boundary has produced
    /// twice already.
    pub fn invalid(detail: impl Into<String>) -> Self {
        Self {
            status: sys::SF_ERR_INVALID,
            detail: detail.into(),
        }
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        // The message and the detail are both shown, and the detail is allowed to
        // be empty -- a NULL handle has no engine to ask.
        if self.detail.is_empty() {
            write!(f, "{}", status_message(self.status))
        } else {
            write!(f, "{}: {}", status_message(self.status), self.detail)
        }
    }
}

impl std::error::Error for Error {}

pub type Result<T> = std::result::Result<T, Error>;

/// The engine's own message for a status code. Never allocates on the C side and
/// never returns null, so this is total.
pub fn status_message(status: i32) -> String {
    let p = unsafe { sys::sf_engine_status_string(status) };
    if p.is_null() {
        return format!("unknown status {status}");
    }
    unsafe { CStr::from_ptr(p) }.to_string_lossy().into_owned()
}

/// Which arithmetic the grade is actually using. Reported in the telemetry, because
/// a measured number whose provenance cannot be named is a number nobody can check.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum GradePath {
    Scalar,
    Sse41,
}

impl GradePath {
    fn from_raw(v: i32) -> Option<Self> {
        match v {
            sys::SF_GRADE_PATH_SCALAR => Some(GradePath::Scalar),
            sys::SF_GRADE_PATH_SSE41 => Some(GradePath::Sse41),
            _ => None,
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            GradePath::Scalar => "scalar",
            GradePath::Sse41 => "sse4.1",
        }
    }
}

/// Where a layer sits in the graph. The role *is* the position; there is no second
/// field that can disagree with it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(i32)]
pub enum LayerRole {
    Background = sys::SF_LAYER_BACKGROUND,
    Video = sys::SF_LAYER_VIDEO,
    Foreground = sys::SF_LAYER_FOREGROUND,
    Overlay = sys::SF_LAYER_OVERLAY,
}

impl LayerRole {
    fn raw(self) -> i32 {
        self as i32
    }

    /// Whether the grade corrects this layer. Background and the video stage are
    /// corrected; anything above the video is not. Derived from the role, so it
    /// cannot drift from the graph.
    pub fn is_graded(self) -> bool {
        matches!(self, LayerRole::Background | LayerRole::Video)
    }
}

/// How a layer's pixels are combined with what is under it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(i32)]
pub enum BlendMode {
    Normal = sys::SF_BLEND_NORMAL,
    Screen = sys::SF_BLEND_SCREEN,
    Multiply = sys::SF_BLEND_MULTIPLY,
    Add = sys::SF_BLEND_ADD,
    Overlay = sys::SF_BLEND_OVERLAY,
}

impl BlendMode {
    fn raw(self) -> i32 {
        self as i32
    }
}

/// How the layer's art is generated. The ABI carries a description and the engine
/// synthesises the pixels, which is what keeps an allocator and a texture off the
/// wire in both directions.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(i32)]
pub enum ArtStyle {
    Solid = sys::SF_LAYER_FLAG_SOLID,
    Gradient = sys::SF_LAYER_FLAG_GRADIENT,
    Box_ = sys::SF_LAYER_FLAG_BOX,
}

impl ArtStyle {
    fn flag(self) -> i32 {
        self as i32
    }
}

/// A grade. All three components default to no change.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Grade {
    /// Gain in stops. The engine refuses anything beyond +/-8.
    pub exposure_stops: f32,
    /// 1.0 is a no-op. Below 1 legitimately pulls the ends of the range in.
    pub contrast: f32,
    /// 1.0 is a no-op, 0.0 is luma.
    pub saturation: f32,
}

impl Default for Grade {
    fn default() -> Self {
        Self {
            exposure_stops: 0.0,
            contrast: 1.0,
            saturation: 1.0,
        }
    }
}

impl Grade {
    fn to_raw(self) -> sys::SfGradeParams {
        sys::SfGradeParams {
            exposure_stops: self.exposure_stops,
            contrast: self.contrast,
            saturation: self.saturation,
            reserved: 0,
        }
    }
}

/// An ASC CDL. All four components default to no change.
///
/// **A separate type from [`Grade`], not a variant of it.** The two are different pictures
/// of the same decision: a CDL is a colourist's signed-off statement of how the image should
/// look, and a trim is an operator's exposure and contrast. Whichever was offered last is
/// what the render thread is using, so keeping them apart is what makes "the last one wins"
/// a fact rather than a convention.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Cdl {
    /// Gain per channel. 1.0 is a no-op. Indexed B, G, R to match the frame layout.
    pub slope: [f32; 3],
    /// Lift per channel. 0.0 is a no-op.
    pub offset: [f32; 3],
    /// Gamma per channel. 1.0 is a no-op.
    pub power: [f32; 3],
    /// 1.0 is a no-op, 0.0 is luma.
    pub saturation: f32,
}

impl Default for Cdl {
    fn default() -> Self {
        Self {
            slope: [1.0, 1.0, 1.0],
            offset: [0.0, 0.0, 0.0],
            power: [1.0, 1.0, 1.0],
            saturation: 1.0,
        }
    }
}

impl Cdl {
    /// True when this CDL would leave the picture alone.
    ///
    /// Read by the host to decide whether a CDL that has not been touched should be sent at
    /// all. Sending identity on every timeline load would be harmless in effect and noise in
    /// the engine's counters, so it is worth being able to ask.
    pub fn is_identity(&self) -> bool {
        *self == Cdl::default()
    }

    /// Exposed for the DTO test in `tests/cdl_dto_test.rs`, which has to check the channel
    /// mapping and cannot do it by reimplementing it: a copy that agrees with a broken
    /// `to_raw` is the failure mode the test exists to prevent.
    ///
    /// `#[doc(hidden)]` rather than `pub`, because a caller has no business building this
    /// struct directly -- it goes through `sf_engine_set_grade_cdl`, which is where the
    /// validation lives.
    #[doc(hidden)]
    pub fn to_raw_for_test(self) -> sys::SfCdlParams {
        self.to_raw()
    }

    fn to_raw(self) -> sys::SfCdlParams {
        // Both halves of this were backwards when it was first written, which is why the
        // arrays are `[r, g, b]` here *and* here: this type's arrays are RGB because that is
        // how the wire and the UI spell them, and the engine's struct is BGR because it
        // reads BGRA frames. So index 0 here is R and lands in `*_b`.
        //
        // The swap was found by `channel_order_survives_the_conversion` in
        // `tests/cdl_dto_test.rs`, which asserts the *struct fields* rather than the arrays:
        // a test comparing `raw.slope` to `dto.slope` would have agreed with the bug, because
        // the arrays are both RGB regardless of which struct field each index reaches.
        sys::SfCdlParams {
            slope_r: self.slope[0],
            slope_g: self.slope[1],
            slope_b: self.slope[2],
            offset_r: self.offset[0],
            offset_g: self.offset[1],
            offset_b: self.offset[2],
            power_r: self.power[0],
            power_g: self.power[1],
            power_b: self.power[2],
            saturation: self.saturation,
            reserved: 0,
        }
    }
}

/// Tonal: white balance, the shadows/highlights rolloff, and the contrast pivot.
///
/// **A third type, and unlike [`Cdl`] it does not compete with either of the other two.** A CDL
/// replaces the trim because it can express what the trim expresses -- slope is a gain, power is
/// a gamma -- so whichever was offered last is what the render thread is using. This is the
/// opposite: a stage that runs *inside* whichever of them is live. The colourist dials a
/// temperature with a CDL loaded and the CDL stays loaded.
///
/// That asymmetry is the whole reason this is a separate call rather than four more floats on
/// `Grade`. Putting them there would have made the last setter win for them too, and a white
/// balance that a slider cancels is not a white balance.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Tonal {
    /// -1..=1, 0 is neutral. Widens R and narrows B.
    pub temperature: f32,
    /// -1..=1, 0 is neutral. Lifts R and B together and narrows G.
    pub tint: f32,
    /// 0..=1, where contrast pivots. **0 means "unset"**, and the engine substitutes its own
    /// 128 rather than treating it as a pivot at black.
    ///
    /// Not a sentinel invented for convenience: a host that zero-fills this struct has to get a
    /// correct picture, and contrast about zero is a crushed, wrong one. Making 128/255 the
    /// neutral instead would have zero-filling silently produce contrast about zero, which is
    /// the same class of bug as the stack reads this project has hit twice.
    pub pivot: f32,
    /// -1..=1, 0 is off. Lifts the toe.
    pub shadows: f32,
    /// -1..=1, 0 is off. Pulls the shoulder.
    pub highlights: f32,
}

impl Default for Tonal {
    fn default() -> Self {
        Self {
            temperature: 0.0,
            tint: 0.0,
            pivot: 0.0,
            shadows: 0.0,
            highlights: 0.0,
        }
    }
}

impl Tonal {
    /// True when this tonal would leave the picture alone.
    ///
    /// The same question [`Cdl::is_identity`] answers, and `pivot` is deliberately **not** part
    /// of it: a pivot on its own says only where contrast pivots, and at contrast 1.0 nothing
    /// moves. Treating a pivot-only tonal as identity is what lets the host skip the call.
    pub fn is_identity(&self) -> bool {
        *self
            == Tonal {
                pivot: 0.0,
                ..Tonal::default()
            }
    }

    /// Exposed for the DTO test, for the reason [`Cdl::to_raw_for_test`] gives.
    #[doc(hidden)]
    pub fn to_raw_for_test(self) -> sys::SfTonalParams {
        self.to_raw()
    }

    fn to_raw(self) -> sys::SfTonalParams {
        // Straight field for field. There is no channel array here, so there is no BGR/RGB swap
        // to get wrong -- which is the one thing this type has over `Cdl`, and worth saying, so
        // that somebody reading `Cdl::to_raw` for the same trap and finding none here knows they
        // read the whole function rather than that the trap was handled silently.
        sys::SfTonalParams {
            temperature: self.temperature,
            tint: self.tint,
            pivot: self.pivot,
            shadows: self.shadows,
            highlights: self.highlights,
            reserved: 0,
        }
    }
}

/// A layer, as the host describes it.
///
/// **No longer `Copy`**, which it was until v12. `art_segment` is an `Option<String>`
/// rather than a fixed array, because a host passes a segment name the way it passes a
/// preview segment name -- as a `&str` it bounds and this code copies. A `[u8; 32]`
/// here would have kept `Copy` at the cost of every call site doing its own
/// bounds-checking, and the bounds check is the part that must not be skippable.
///
/// So this is the one type on the safe boundary that is `Clone` rather than `Copy`,
/// and `offer_layers` takes a slice, so the cost is one clone per publish rather than
/// one per field.
#[derive(Debug, Clone, PartialEq)]
pub struct Layer {
    pub role: LayerRole,
    pub blend: BlendMode,
    /// 0..1.
    pub opacity: f32,
    /// Normalised to the output frame, half-width and half-height from centre.
    /// +pos_x is right, +pos_y is up.
    pub pos_x: f32,
    pub pos_y: f32,
    /// Must be positive. Zero is refused, not clamped: a layer with no area draws
    /// nothing and looks identical to a layer that was never there.
    pub scale_x: f32,
    pub scale_y: f32,
    /// Packed 0xRRGGBB.
    pub colour: u32,
    pub style: ArtStyle,
    /// Fade up over this many frames.
    pub in_frames: i32,
    /// On air this long. 0 means to the end of the programme.
    pub hold_frames: i32,
    /// Fade down over this many frames.
    pub out_frames: i32,
    /// Rotation in degrees, clockwise, about the layer's centre. 0 is identity and every
    /// layer that predates this field is 0, so the identity path is unchanged.
    pub rot_deg: f32,
    /// Crop as a fraction of the **source**, 0..1, applied after the flip.
    ///
    /// Crop and scale look identical on a monitor and are not: a crop moves the source's
    /// edges inward and therefore moves what is *inside* them, while a scale shrinks the
    /// whole layer toward its centre. `crop_l + crop_r` below 1 or there is no image left,
    /// and that is refused by the engine rather than clamped here — a layer one pixel wide
    /// and stretched is a plausible picture and the wrong one.
    pub crop_l: f32,
    /// See [`crop_l`](Self::crop_l).
    pub crop_r: f32,
    /// See [`crop_l`](Self::crop_l).
    pub crop_t: f32,
    /// See [`crop_l`](Self::crop_l).
    pub crop_b: f32,
    /// Mirror about the layer's vertical axis. A bool and not a sign, because there are
    /// two states and a number would need a convention about which sign means what.
    pub flip_h: bool,
    /// Mirror about the layer's horizontal axis. See [`flip_h`](Self::flip_h).
    pub flip_v: bool,
    /// The host's own pixels for this layer, in a shared-memory segment, or `None`
    /// for procedural art from [`style`](Self::style).
    ///
    /// Set with [`Layer::with_art`], which bounds the name. `Some` wins over `style`:
    /// a host switching a layer from a solid colour to a drawn graphic will leave
    /// `style` set, and refusing that would make the two ways of saying the same thing
    /// mutually exclusive for no benefit.
    pub art_segment: Option<String>,
}

impl Default for Layer {
    fn default() -> Self {
        Self {
            role: LayerRole::Foreground,
            blend: BlendMode::Normal,
            opacity: 1.0,
            pos_x: 0.0,
            pos_y: 0.0,
            scale_x: 1.0,
            scale_y: 1.0,
            colour: 0x00ff_ffff,
            style: ArtStyle::Solid,
            in_frames: 0,
            hold_frames: 0,
            out_frames: 0,
            // The DVE identity, spelled out. Every one of these is a default the
            // compositor's direct path depends on, so "unset means untransformed" is a
            // claim worth being explicit about rather than leaving to the zeros.
            rot_deg: 0.0,
            crop_l: 0.0,
            crop_r: 0.0,
            crop_t: 0.0,
            crop_b: 0.0,
            flip_h: false,
            flip_v: false,
            art_segment: None,
        }
    }
}

/// One video track's geometry.
///
/// A separate type from [`Layer`] rather than a role on it, and the reason is the
/// mistake this boundary already made once: a `role = VIDEO` layer looks exactly like a
/// way to ask for a second video, and it is not — it draws a rectangle of *graphic
/// art* at the video's position in the draw order. Two videos configured, one on air,
/// no error anywhere. Naming the thing separately is what stops that from looking like
/// it works.
///
/// What is *not* here is pixels. A track's picture is a decoded frame the engine owns
/// for one tick; what a host configures about a track is where it sits and how opaque
/// it is.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct VideoPlane {
    /// -0.5..0.5, positive is right.
    pub pos_x: f32,
    /// -0.5..0.5, positive is up.
    pub pos_y: f32,
    /// **A fraction of the whole frame**, so 0.5 is half the frame's width *centred* —
    /// which is not the left half. To fill the left half it is 0.5 *and* `pos_x` -0.25.
    /// That distinction cost a test its first version.
    pub scale_x: f32,
    /// A fraction of the whole frame. See [`Self::scale_x`].
    pub scale_y: f32,
    /// 0..1. Multiplied with `video_opacity` for plane 0.
    pub opacity: f32,
    /// Degrees clockwise. Any angle is accepted, including odd negatives; a
    /// non-finite one is refused. **Refused outright above half the frame** — see
    /// [`Engine::set_video_planes`].
    pub rot_deg: f32,
    /// Fraction of the source, 0..1, after any flip. Not checked here: the engine
    /// refuses these with a message naming the field, and a second validator is a second
    /// opinion to disagree with the first.
    pub crop_l: f32,
    /// See [`Self::crop_l`].
    pub crop_r: f32,
    /// See [`Self::crop_l`].
    pub crop_t: f32,
    /// See [`Self::crop_l`].
    pub crop_b: f32,
}

impl Default for VideoPlane {
    /// The identity, spelled out. Every field is a default the compositor's fast path
    /// depends on, so "unset means untransformed" is worth being explicit about.
    fn default() -> Self {
        Self {
            pos_x: 0.0,
            pos_y: 0.0,
            scale_x: 1.0,
            scale_y: 1.0,
            opacity: 1.0,
            rot_deg: 0.0,
            crop_l: 0.0,
            crop_r: 0.0,
            crop_t: 0.0,
            crop_b: 0.0,
        }
    }
}

impl VideoPlane {
    fn to_raw(self) -> sys::SfVideoPlane {
        sys::SfVideoPlane {
            pos_x: self.pos_x,
            pos_y: self.pos_y,
            scale_x: self.scale_x,
            scale_y: self.scale_y,
            opacity: self.opacity,
            rot_deg: self.rot_deg,
            crop_l: self.crop_l,
            crop_r: self.crop_r,
            crop_t: self.crop_t,
            crop_b: self.crop_b,
        }
    }

    /// The right half of the frame. The canonical second video, and the shape whose
    /// budget was measured: two decoders plus a full-height half costs about 35 ms of a
    /// 40 ms frame.
    pub fn right_half() -> Self {
        Self {
            pos_x: 0.25,
            scale_x: 0.5,
            ..Self::default()
        }
    }

    /// The left half. Needs `pos_x` as well as the scale — see [`Self::scale_x`].
    pub fn left_half() -> Self {
        Self {
            pos_x: -0.25,
            scale_x: 0.5,
            ..Self::default()
        }
    }
}

impl Layer {
    /// Rotate clockwise about the layer's centre, in degrees.
    ///
    /// No range check, on purpose: any angle is a legal composition and a rule about
    /// which ones are taste belongs to a person. A non-finite angle is refused by the
    /// engine, because that is arithmetic that has gone wrong rather than a choice.
    pub fn rotated(mut self, degrees: f32) -> Self {
        self.rot_deg = degrees;
        self
    }

    /// Crop the source, as fractions of it, after any flip.
    ///
    /// The four values are **not** checked here. They are the engine's to refuse, with a
    /// message that names the field, and a host-side check would be a second validator to
    /// disagree with the first — which is the shape of the bug this boundary has already
    /// produced twice.
    pub fn cropped(mut self, left: f32, right: f32, top: f32, bottom: f32) -> Self {
        self.crop_l = left;
        self.crop_r = right;
        self.crop_t = top;
        self.crop_b = bottom;
        self
    }

    /// Mirror about the layer's vertical axis.
    pub fn flipped_h(mut self, yes: bool) -> Self {
        self.flip_h = yes;
        self
    }

    /// Mirror about the layer's horizontal axis.
    pub fn flipped_v(mut self, yes: bool) -> Self {
        self.flip_v = yes;
        self
    }
}

impl Layer {
    /// Draw this layer from the host's pixels rather than from [`style`](Self::style).
    ///
    /// The segment holds a 32-byte header and then BGRA8 pixels at the output size --
    /// see `sf_engine/src/layer_art.h` for the layout, which a host cannot include, so
    /// the two copies are asserted against each other in `abi_test.c`.
    ///
    /// The name is bounds-checked here for the same reason `with_preview` is: over 31
    /// characters the engine refuses the layer at `set_stack` time, and discovering that
    /// later means a graphic that never appears, with every counter healthy.
    pub fn with_art(mut self, segment: &str) -> Result<Self> {
        const MAX: usize = 31;
        if segment.len() > MAX {
            return Err(Error::from_status(
                crate::sf_engine::SF_ERR_INVALID,
                format!(
                    "art segment {segment:?} is {} characters; at most {MAX} can exist \
                     on this platform, and a longer name is refused here rather than \
                     failing later as a graphic that is configured and never drawn",
                    segment.len()
                ),
            ));
        }
        if !segment.starts_with('/') {
            return Err(Error::from_status(
                crate::sf_engine::SF_ERR_INVALID,
                format!(
                    "art segment {segment:?} does not start with '/', which a POSIX \
                     shared-memory name must"
                ),
            ));
        }
        self.art_segment = Some(segment.to_string());
        Ok(self)
    }
}

impl Layer {
    fn to_raw(&self) -> sys::SfLayerCommand {
        sys::SfLayerCommand {
            role: self.role.raw(),
            blend: self.blend.raw(),
            opacity: self.opacity,
            pos_x: self.pos_x,
            pos_y: self.pos_y,
            scale_x: self.scale_x,
            scale_y: self.scale_y,
            colour: self.colour as i32,
            in_frames: self.in_frames,
            hold_frames: self.hold_frames,
            out_frames: self.out_frames,
            flags: self.style.flag()
                | if self.flip_h {
                    crate::sf_engine::sys::SF_LAYER_FLAG_FLIP_H
                } else {
                    0
                }
                | if self.flip_v {
                    crate::sf_engine::sys::SF_LAYER_FLAG_FLIP_V
                } else {
                    0
                },
            rot_deg: self.rot_deg,
            crop_l: self.crop_l,
            crop_r: self.crop_r,
            crop_t: self.crop_t,
            crop_b: self.crop_b,
            // Copied whole, and left unterminated if it does not fit. `with_art` has
            // already refused a name that could not, so this cannot be reached from the
            // builder -- but the field is public, and a host that sets it directly must
            // get the engine's own refusal rather than a name this code quietly
            // shortened. A truncated segment name is a legal name for a segment nobody
            // asked for.
            art_segment: {
                let mut raw = [0u8; 32];
                if let Some(seg) = &self.art_segment {
                    let bytes = seg.as_bytes();
                    let n = bytes.len().min(raw.len());
                    raw[..n].copy_from_slice(&bytes[..n]);
                }
                raw
            },
        }
    }
}

/// How to bring the engine up.
#[derive(Debug, Clone, PartialEq)]
pub struct Config {
    /// Open a DeckLink. False means headless: a real render thread, a real clock, a
    /// real pacing loop, and no device. That is what makes the tests in
    /// `tests/engine_abi_test.rs` possible, and it is the same mode the C harness
    /// uses.
    pub open_device: bool,
    /// -1 for the first device found.
    pub device_index: i32,
    pub width: i32,
    pub height: i32,
    /// Milli-fps. 29970 is 29.970 exactly.
    pub fps_milli: i32,
    pub start_timecode: (i32, i32, i32, i32),
    /// Wall-clock runway in milliseconds, not frames. 20..2000.
    ///
    /// The margin between the DeckLink playhead and the next scheduled frame. It is
    /// a product setting rather than a tuning constant: a deeper margin survives
    /// scheduler jitter and a slow keyframe hunt, and costs exactly as much output
    /// latency.
    ///
    /// Defaults to **200**, and 120 was measured running out: a real DeckLink under
    /// sustained reconfiguration reached a low-water mark of zero against a 3-frame
    /// target, dropping nothing, which is the dangerous shape of failure -- the
    /// dropped-frame counter stays green while the margin it would have absorbed a
    /// hiccup with is gone. 400 is legal and buys roughly twice the stall tolerance
    /// at twice the latency. 120 is legal on purpose, for a preview the operator is
    /// watching, and is a preview setting rather than a default.
    pub runway_ms: i32,
    /// Output pool depth, or 0 to let the engine choose. 8..128, and 0 is not
    /// clamped: the engine sizes the pool so it can hold [`runway_ms`](Self::runway_ms)
    /// at this rate, because the margin it delivers is capped by the pool.
    ///
    /// This existed in the wire struct from the start and had no binding here at
    /// all, so a Rust host could only ever send 0. That is not a neutral omission:
    /// the engine's choice is derived from the runway, and the Rust path was the one
    /// where the two disagreed.
    pub pool_size: i32,
    /// 1000 is an opaque picture. Below that the video is mixed over whatever is
    /// under it, which is the only way a background layer is ever visible.
    pub video_opacity_milli: i32,
    pub grade: Grade,
    /// The shared-memory segment to publish a preview into, or `None` for no preview.
    ///
    /// `None` and `Some("")` are the same thing on the wire, and that is deliberate
    /// rather than lazy: the wire field is a C string in a fixed 32 bytes, so the only
    /// way to say "no name" is an empty one, and a type that could represent both
    /// would be a type whose two values meant one thing.
    pub preview_segment: Option<String>,

    /// The preview's own margin in milliseconds, or 0 for the programme's.
    ///
    /// Separate from [`runway_ms`](Self::runway_ms) on purpose, in both directions:
    /// smaller because an operator watching a window sees lag that a cable does not,
    /// and separate because it is the only way to make a preview *able* to fall behind,
    /// which is the only way the engine's own reporting of a preview lagging gets
    /// exercised against a real output rather than a scripted double.
    ///
    /// 0 rather than a preview-specific default, and that is not an oversight: on the
    /// wire this field is the struct's old trailing padding, so a host built against the
    /// previous header already sends 0 here. Making 0 mean "a preview default" would
    /// silently change every existing host's preview on upgrade. Out of range is
    /// refused by the engine, not clamped -- see [`runway_ms`](Self::runway_ms) for why
    /// that distinction is enforced rather than documented.
    pub preview_runway_ms: i32,

    // ─── ABI v28: audio ─────────────────────────────────────────────────────
    //
    // **Off unless a host asks for it, and the default is the whole reason this is
    // safe.** A host built before v28 leaves these at zero and gets exactly the
    // behaviour it had: no audio output, no audio thread, and nothing in the 40 ms
    // frame budget spent on sound nobody hears. Audio is opt-in because enabling it by
    // default would put a thread on every machine that happened to load the library.
    /// Turn the audio track on. Requires an open [`open_device`](Self::open_device) —
    /// a DeckLink is the only sink with an audio output — and an installed timeline,
    /// because the audio comes from the same clips the picture does.
    ///
    /// **Enabling it without a device is not an error here.** It is refused at create,
    /// where the host can still do something about it, and the telemetry's
    /// [`audio_running`](Telemetry::audio_running) is the field that says whether sound
    /// is actually reaching the card. A host that reads `audio_running` can tell "asked
    /// for and got it" from "asked for and there is nowhere to put it", and one that
    /// reads only this field cannot — which is why both exist.
    pub audio_enabled: bool,
    /// Output sample rate. **48000 and nothing else**, because `bmdAudioSampleRate48kHz`
    /// is the only value in `_BMDAudioSampleRate`. A source at 44.1 kHz is resampled
    /// by the engine, which is what the libswresample on its link line is for; asking
    /// the *device* to resample instead is refused at create, because that hands the
    /// clock to the host and a host-owned clock is where a programme drifts.
    pub audio_sample_rate: i32,
    /// 2 for a programme, 1 for mono landed in the left of the device's pair. Wider is
    /// refused: a 5.1 fold-down is coefficients, and coefficients are a creative
    /// decision this engine does not make on an editor's behalf.
    pub audio_channel_count: i32,
    /// Output buffer depth in milliseconds, or 0 for the engine's own.
    ///
    /// 0 is the default and means **three frame periods at the timeline rate**, not a
    /// number typed here — so a timeline that changes rate does not have to be told a
    /// new buffer depth to keep the same latency. 20..2000 otherwise.
    pub audio_buffer_ms: i32,
}

impl Default for Config {
    /// The engine's own defaults, mirrored. The C side is still asked for them at
    /// create time and its answer wins, so a change there does not silently
    /// disagree with this.
    fn default() -> Self {
        Self {
            open_device: false,
            device_index: -1,
            width: 1920,
            height: 1080,
            fps_milli: 25000,
            start_timecode: (1, 0, 0, 0),
            runway_ms: 200,
            pool_size: 0,
            video_opacity_milli: 1000,
            grade: Grade::default(),
            // No preview by default. A host that has not asked for one must not get
            // one: publishing to a segment nothing is reading is a write per frame
            // that buys nothing and shows up as a green run.
            preview_segment: None,
            // 0 = the preview gets the programme's margin, which is what this did before
            // the preview had one. Not a preview default: this field is old padding on
            // the wire, so every existing host already sends zero here.
            preview_runway_ms: 0,
            // v28. Audio off, at the rate and layout a DeckLink takes, and the
            // engine's own buffer depth. The rate and the layout are set even though
            // audio is off because those are the values the engine would use; a host
            // that flips `audio_enabled` should not also have to remember them.
            audio_enabled: false,
            audio_sample_rate: 48_000,
            audio_channel_count: 2,
            audio_buffer_ms: 0,
        }
    }
}

impl Config {
    /// Headless: a real render thread against no device. This is the preset the
    /// tests use and the one to develop a UI against, because it needs no hardware
    /// and cannot be blocked by one.
    pub fn headless() -> Self {
        Self {
            open_device: false,
            ..Self::default()
        }
    }

    /// Publish a preview to a shared-memory segment, alongside the device.
    ///
    /// Not *instead of* it. An engine with a deck open sends to both, through a tee
    /// that refuses to hand the preview a frame the deck turned away -- a picture on
    /// screen that is not the programme is worse than no picture, and it is the one
    /// thing a preview exists to rule out. An engine with no deck sends to the segment
    /// alone, since the viewport paces itself on a real clock.
    ///
    /// The name is bounds-checked here and the check is not a convenience: over 31
    /// characters the engine refuses to create rather than publishing to a name that
    /// does not exist. Returning the error is the only way a host learns that, and
    /// discovering it later means a window that never shows anything with a healthy
    /// run behind it.
    pub fn with_preview(mut self, segment: &str) -> Result<Self> {
        // 31 is what the platform allows excluding the terminator, and the wire field
        // is 32 bytes. Measured: 31 opens and 32 fails with ENAMETOOLONG. It is not
        // taken from a header because the header is the thing being second-guessed.
        const MAX: usize = 31;
        if segment.len() > MAX {
            return Err(Error::from_status(
                crate::sf_engine::SF_ERR_INVALID,
                format!(
                    "preview segment {segment:?} is {} characters; at most {MAX} can \
                     exist on this platform, and a longer name is refused here rather \
                     than failing later as a segment that cannot be opened",
                    segment.len()
                ),
            ));
        }
        if !segment.starts_with('/') {
            return Err(Error::from_status(
                crate::sf_engine::SF_ERR_INVALID,
                format!(
                    "preview segment {segment:?} does not start with '/', which a POSIX \
                     shared-memory name must"
                ),
            ));
        }
        self.preview_segment = Some(segment.to_string());
        Ok(self)
    }

    /// Give the preview its own margin, in milliseconds.
    ///
    /// Smaller than the programme's is the intended use: 80 ms of extra lag is visible to
    /// someone watching the window and invisible on a cable. It also has a second effect
    /// worth knowing about, because it is what makes the preview testable — a pool sized
    /// from the programme's margin cannot be filled, so a preview can never refuse a
    /// frame, so nothing has ever run the path that reports a preview falling behind.
    ///
    /// Taken at create, like the segment name and the device index. Changing it on a
    /// running engine would mean swapping the output of a loop that is inside `submit()`,
    /// which is a use-after-free rather than a feature.
    pub fn with_preview_margin(mut self, ms: i32) -> Result<Self> {
        if ms != 0 && !(20..=2000).contains(&ms) {
            return Err(Error::from_status(
                crate::sf_engine::SF_ERR_INVALID,
                format!(
                    "preview margin {ms} ms is outside 20..=2000, or 0 for the same \
                     margin as the programme's. Refused here rather than clamped: the \
                     alternative is a margin nobody asked for, and a smaller one is a \
                     legal value that looks like it was chosen"
                ),
            ));
        }
        self.preview_runway_ms = ms;
        Ok(self)
    }

    fn to_raw(&self) -> sys::SfEngineConfig {
        let mut raw: sys::SfEngineConfig = unsafe { std::mem::zeroed() };
        // Ask the engine for its own defaults first, then override. Two sources of
        // truth for a default is a default that eventually disagrees with itself.
        unsafe { sys::sf_engine_config_defaults(&mut raw) };
        raw.open_device = i32::from(self.open_device);
        raw.device_index = self.device_index;
        raw.width = self.width;
        raw.height = self.height;
        raw.fps_milli = self.fps_milli;
        (
            raw.start_tc_h,
            raw.start_tc_m,
            raw.start_tc_s,
            raw.start_tc_f,
        ) = self.start_timecode;
        raw.runway_ms = self.runway_ms;
        raw.pool_size = self.pool_size;
        raw.video_opacity_milli = self.video_opacity_milli;
        raw.grade = self.grade.to_raw();
        // Copied in whole, and left unterminated if it does not fit. `with_preview`
        // has already refused a name that could not, so this cannot be reached from
        // the builder -- but the field is public, and a host that sets it directly
        // must get the engine's own refusal rather than a name this code quietly
        // shortened. A truncated segment name is a legal name for a segment nobody
        // asked for.
        if let Some(seg) = &self.preview_segment {
            let bytes = seg.as_bytes();
            let n = bytes.len().min(raw.preview_segment.len());
            raw.preview_segment[..n].copy_from_slice(&bytes[..n]);
        }
        // Copied verbatim, including 0 and including a value outside the range. The
        // engine refuses the bad ones by name, and this code must not pre-empt that: a
        // margin silently folded into a legal one is output latency nobody chose, which
        // is the shape of the bug this field's neighbour already has a scar from.
        raw.preview_runway_ms = self.preview_runway_ms;
        // v28. Verbatim, including a rate or a layout that is out of range and including
        // a buffer depth outside 20..2000 — for exactly the reason the line above gives.
        // A value folded into a legal one here would be a host that asked for 44100 and
        // silently got a resample it did not know about, which is precisely the
        // host-owned-clock failure the 48000 constant exists to prevent.
        //
        // The `bool` narrows to the ABI's `int32` 0-or-1 the same way `open_device`
        // does, rather than being passed through as a Rust `bool`'s byte pattern. A
        // `bool` is one byte and its only invalid values are 2..=255, so this could go
        // wrong quietly; the conversion cannot.
        raw.audio_enabled = i32::from(self.audio_enabled);
        raw.audio_sample_rate = self.audio_sample_rate;
        raw.audio_channel_count = self.audio_channel_count;
        raw.audio_buffer_ms = self.audio_buffer_ms;
        raw
    }
}

/// A snapshot of what the engine is doing. Mirrors `SfEngineTelemetry` and adds the
/// two things that are awkward as raw fields: a parsed timecode and a named grade
/// path.
#[derive(Debug, Clone, PartialEq)]
pub struct Telemetry {
    pub timeline_frame: i64,
    pub rendered_frames: i64,
    pub submitted_frames: i64,
    pub dropped_frames: i64,
    pub late_frames: i64,
    pub first_late_index: i64,
    pub source_misses: i64,
    /// The clip's length in **timeline** frames, or 0 when the source is open ended
    /// (the test pattern). Updates when `open_clip` replaces the source.
    ///
    /// This is the only safe way for a host to learn a clip's duration while the
    /// engine is running. [`Engine::source_info`] has the richer answer -- the
    /// source's own frame count, whether the conform changed the length, and the
    /// tail it could not place -- but it reads the live source without a lock and is
    /// documented for a stopped engine only. A UI drawing a timeline scrubber needs
    /// a duration on every tick, and the alternative would be stopping the engine to
    /// ask, which is not a thing a UI may do.
    ///
    /// It was on the wire struct from the start and never reached the safe wrapper,
    /// so the host that most needs it had no way to get it. Timeline frames, not
    /// source frames, and the difference is the whole reason the field exists: a 24
    /// fps file on a 25 fps timeline is 466 frames out of 447, and a duration read
    /// from the file's own count is out by four percent in a way nobody notices
    /// until an edit lands past the out point.
    pub total_source_frames: i64,
    pub compositing_us: i64,
    pub max_compositing_us: i64,
    // ── ABI v20: the other half of the frame, and what things usually cost ──────────
    //
    // `compositing_us` times `Compositor::process` and nothing else. Decode is in the
    // source chain, ahead of it, so before these a host held a **part** of the frame's
    // cost with no way to read the rest — and the part it held was the one that looked
    // survivable. Two planes measured 31-38 ms of compositing against a 40 ms frame,
    // which reads as "nearly fits" until the other number turns out to be unreadable.
    //
    // [`SourcePull`] is measured by the render loop rather than reconstructed from a
    // decoder, so it is the same number on a clip and on a timeline. That matters more
    // than it looks: a timeline has one decoder per clip, so every per-decoder counter
    // below reads **zero** there — including on the two-plane shape that most needs
    // measuring.
    pub source_pull: SourcePull,
    /// Per-stage sums, plus the call count to divide them by.
    ///
    /// **Zero on a timeline, and that is the truth rather than a missing read.** One
    /// decoder per clip and no single pointer to name, so a per-decoder total cannot be
    /// attributed to a frame. Use [`Telemetry::source_pull`] for that shape.
    ///
    /// These sums have existed inside the decoder since the stage timer landed with no
    /// reader at all; only the maxima were ever published, which made the typical cost of
    /// decoding unavailable rather than merely unmeasured.
    pub decode: StageTotals,
    pub video_planes: i32,
    /// Frames whose compositing alone exceeded one frame period.
    ///
    /// **Reported, not enforced.** Two planes plus a grade measures about 45 ms of a
    /// 40 ms frame, and refusing that at configuration time would mean the engine
    /// judging what a stack is *for* — which it cannot, having one compositor and no way
    /// to tell a preview window from the programme feed. The same two planes are right
    /// on a review screen and wrong for the wire, so the engine measures and the host
    /// decides.
    ///
    /// Decode is not in here; it happens in the source. The honest total for two planes
    /// is this plus the `decode_*` figures.
    pub compositing_over_budget: i32,

    /// The clip under the playhead, and how many axes the conform rescales it on.
    ///
    /// This is the half of the budget story a host can act on *before* air.
    /// `slowest_scale_us` reports what scaling cost once it has been paid; a 1080x1920
    /// source in a 1920x1080 timeline measured 17.80 ms against 12.62 ms for 1:1, and
    /// nearly all of that is the scale step resampling both axes at once. `resample_axes`
    /// is the prediction, and it is why this is a count of axes rather than a bool.
    ///
    /// **Zero for the dimensions means not known, not 1:1.** A sequence has several
    /// decoders, and the engine reports 0 rather than one clip's size, which would be a
    /// plausible number that is wrong for whatever is on screen.
    pub source_width: i32,
    pub source_height: i32,
    pub resample_axes: i32,
    /// Portrait timeline turned a quarter for a 16:9 wire.
    ///
    /// Non-zero means the operator is looking at a picture the engine rotated for SDI,
    /// and it is the answer to "why is this sideways". It is also a 4.02 ms per-frame
    /// cost that would otherwise be invisible, against the 23.60 ms a general rotation
    /// of the same picture costs and is refused.
    pub frames_transposed: i64,
    /// Frames where a transition was actually blended.
    ///
    /// **Zero on a timeline that has a transition in it means the transition never ran**,
    /// and that is not a state a host should have to distinguish by inference. The
    /// two ways to get it are worth telling apart: no compositor in the chain at all
    /// (so the base picture went straight to the sink and the dissolve was a plain
    /// cut), and a window the playhead never reached.
    pub transitions_drawn: i64,
    /// Frames where a transition was scheduled and drew nothing.
    ///
    /// **Non-zero means part of a transition window went out as a plain cut**, and
    /// nothing else on the wire says so. Measured on a 24-position window: the correct
    /// handle reads 23 drawn / 0 undrawn, a half-length handle 17 / 6 — and both runs
    /// report `dropped 0, late 0`. So `transitions_drawn` cannot be bounded either (the
    /// number moves with how the sink paced the playhead, not with compositing), which
    /// is why this field exists rather than a threshold.
    ///
    /// A fact about the media rather than a fault in the engine: a clip trimmed to the
    /// head of its take has no frames before its in point. Reported so the host can see
    /// it, which is ADR-0002's line — the engine measures, the host decides.
    pub transition_undrawn: i64,
    pub nodes_drawn: i64,
    pub runway_frames: i32,
    pub fps_milli: i32,
    pub width: i32,
    pub height: i32,
    pub node_count: i32,
    /// Layers in the graph that have never drawn. Non-zero is a fault, and it is
    /// the one that would have caught `isBg` on the day.
    pub undrawn_nodes: i32,
    /// The configuration ring's health. Zero is the invariant the whole ring exists
    /// to hold, and it is visible here rather than only in the engine's own log,
    /// because a host that mutates configuration while playing needs to read it the
    /// same way it reads dropped frames.
    ///
    /// This counts graphs that failed their integrity check, not configurations that
    /// arrived out of order. Two threads publishing at once can hand the ring
    /// id 5 and id 6 the wrong way round; both graphs are whole and both are things
    /// the host asked for, so that is the host racing itself and not a fault worth
    /// counting.
    pub graph_corruptions: i32,
    /// Distinct configurations that reached the wire. Compare against what the host
    /// published: that difference is "sent" versus "on air", and confusing the two
    /// is how a live-mutation check passes without anything happening.
    pub configs_on_air: i32,
    /// Configurations superseded before a frame was drawn. Non-zero when the host
    /// outruns the frame rate, which is normal and not an error.
    pub configs_coalesced: i32,
    /// Output frame index of the first frame the output dropped, of any kind, or
    /// -1.
    ///
    /// This is what makes [`Telemetry::dropped_frames`] worth reading. A drop at
    /// frame 2 is a device that was not ready; one at frame 300 is a pool that is
    /// too small or a host outrunning the output rate. Both report "3 dropped",
    /// and they have opposite fixes.
    pub first_dropped_index: i64,
    /// The device refused the frame, or called it late.
    pub first_device_dropped_index: i64,
    /// There was no free slot in the pool: DeckLink had not retired anything yet.
    /// Host-side, and the one a bigger pool or slower pacing fixes.
    pub first_no_slot_index: i64,
    /// The smallest margin between the DeckLink playhead and the next scheduled
    /// frame, at any point in the run. The low-water mark, where
    /// [`runway_frames`](Self::runway_frames) is a snapshot.
    ///
    /// This is the number that turns "it did not fail" into a measurement: a run
    /// that dropped nothing but bottomed out at 0 was not fine, and only this says
    /// so. The target is 3 frames, so anything near 0 means the next hiccup is a
    /// drop.
    pub min_runway_frames: i32,
    /// The frame the minimum was seen on, or -1.
    pub min_runway_index: i32,
    /// The margin the engine is aiming for, in frames, and the pool it has to aim
    /// into.
    ///
    /// Together these answer the question [`min_runway_frames`](Self::min_runway_frames)
    /// cannot: not just "how close did it come" but "of how much". A low-water mark
    /// of 3 is comfortable against a target of 6 and alarming against a target of 3,
    /// and the same number means both. `runway_ms` is capped by `pool_size - 2`
    /// because the engine cannot hold more runway than the output has slots, so a
    /// target sitting exactly at `pool_size - 2` means the pool decided, not the
    /// request -- and that is the case where a host asked for more margin than it
    /// got, with nothing in the run reporting an error.
    pub runway_target_frames: i32,
    pub pool_size: i32,
    /// Keyframe hunts the decoder performed since the clip was opened.
    pub decode_seeks: i32,
    /// Calls that had to walk more than one frame forward. Zero in normal playback;
    /// expected when a conform is deliberately speeding the clip up.
    pub decode_catchups: i32,
    /// Longest single `frame_at` call, microseconds.
    ///
    /// **This is the cost of a seek**, and the only decoder number with a magnitude,
    /// so the only one that can be compared against the frame period. `decode_seeks` is
    /// a count and says a seek happened; this says what it cost. Measured on a cold
    /// ARRI proxy at 1080p25, a full-length GOP jump is 8-16 ms against a 40 ms budget.
    pub decode_max_us: i32,
    /// The frame that slowest call was for, or -1.
    pub decode_slowest_index: i32,
    /// Calls over 20 ms, which is half a frame period at 25 -- already past the point
    /// where one call can be absorbed by the margin.
    pub decode_over_budget: i32,
    /// v7 transport. 1000 is 1.0x, -2000 is -2.0x, 0 is stopped.
    pub speed_milli: i32,
    /// -1 none, 0 the head, 1 the out point. Latched, and a boundary forces the speed
    /// to 0 -- so a host that does not read this desyncs its own J-K-L state machine
    /// from the engine and finds out much later as "why doesn't K work".
    pub boundary_hit: i32,
    /// What the host last asked for, which survives a boundary.
    ///
    /// Separate from `speed_milli` because that one is the rate **in effect** and the
    /// engine forces it to 0 at the head and the out point. A host that keeps its J-K-L
    /// state from the rate in effect loses the operator's lever position every time a
    /// shuttle ends at an edge, and only finds out when K stops working.
    pub target_speed_milli: i32,
    /// What the playhead actually did, per output frame, over the last 16. -1 until
    /// the window is full.
    ///
    /// This is the number that answers "is the engine keeping up with what I asked",
    /// and it exists because the answer is routinely no: reverse -8x on the ARRI proxy
    /// reports -8000 and travels the distance of -4x. See the handoff at 1t.
    pub achieved_speed_milli: i32,
    /// Clips in the installed timeline, 0 on the single-clip path.
    ///
    /// Zero rather than one is the "no timeline" answer. That distinction is not
    /// cosmetic: a host can install a *one-clip* sequence, so the count alone cannot
    /// say which path is live, and a host that read a clip length as a timeline
    /// length would report a duration it could not seek within.
    pub sequence_clip_count: i32,
    /// Transitions from one clip to another. An overlap is **not** one of these:
    /// two tracks over each other is layering, not time.
    pub sequence_cuts: i32,
    /// Timeline positions inside the length that no clip covers.
    ///
    /// These are drawn opaque black, which is a picture rather than a miss. A miss
    /// would make the render loop hold the previous clip's last frame, putting shot A
    /// on the monitor under shot B's timecode — a visible splice, and no counter.
    pub sequence_gap_frames: i32,
    /// Which clip covers the playhead, or **-1** in a gap.
    ///
    /// -1 and not 0, because 0 is a legitimate clip and a sentinel that collides with
    /// real data is a field a host cannot use. Read at `timeline_frame`, so after a
    /// seek it names where the playhead was sent rather than what is on screen;
    /// `timecode_text` is the field for the latter.
    pub sequence_clip_at_frame: i32,
    /// The timeline's length in timeline frames, and 0 on the single-clip path.
    pub sequence_length: i64,
    /// The slowest single `frame_at` call in the run, and where its time went.
    ///
    /// `decode_max_us` is the total. This is the breakdown, and the reason it
    /// exists: the total was measured at 273-343 ms on a DeckLink with real drops
    /// behind it, and one number cannot say whether that was a codec or a queue.
    ///
    /// They have opposite fixes. Slow decode is a GOP, a codec or a scaling
    /// decision. A long [`slowest_lock_us`] is contention -- something else was in
    /// the decoder -- and no amount of decode work touches it.
    pub slowest: SlowestCall,
    pub grade_path: Option<GradePath>,
    /// Whether anything is reaching a screen, and whether every frame got there.
    ///
    /// Separate from `device_open` on purpose and not derived from it. A device is
    /// about the cable, a preview is about the monitor, and during the cutover one is
    /// routinely open while the other is the thing being looked at. A host that
    /// inferred "there is a picture" from `device_open` would be right about the cable
    /// and wrong about the window.
    pub preview: Preview,
    pub drop_frame: bool,
    pub running: bool,
    pub device_open: bool,
    /// The card's own position, as a `BMDTimeValue` at the output's `time_scale_`.
    /// -1 when no card can say. Left raw deliberately: converting it needs the rate,
    /// and this is the one struct where the unconverted wire values live.
    pub deck_stream_time: i64,
    /// Output frame index the card last confirmed retiring, or -1 if none has.
    ///
    /// **This advances only when DeckLink acknowledges a frame**, so a device that has
    /// gone stops it on its own, with no timeout to expire and no flag to clear.
    /// Every other playhead in this struct is arithmetic on the host clock, and that
    /// arithmetic keeps counting straight through an unplugged cable.
    pub deck_last_frame: i64,
    /// Whether the output holds a reference lock.
    ///
    /// `false` on every DeckLink Quad and every Mini Monitor, because none of them has
    /// a reference input -- and `false` here is the normal answer, not a missing one.
    /// It is reported because it changes what the gap above *means*: referenced, a gap
    /// is a fault; unreferenced, two free-running oscillators are diverging slowly and
    /// the gap is arithmetic.
    pub deck_referenced: bool,
    /// Frames counted since the start timecode, and the same value formatted.
    /// Both come from one read, so they cannot disagree.
    pub timecode: (i32, i32, i32, i32),
    pub timecode_text: String,

    // ─── ABI v28: audio ─────────────────────────────────────────────────────
    //
    // **The only fields in this struct that describe a path with no picture on it.**
    // A dropped frame is visible; a dropped second of audio is not, and before these
    // existed the only symptom of a broken audio path was "there is no sound" — which
    // is also exactly what a timeline gap looks like. That indistinguishability is the
    // reason the counters exist at all.
    /// Sample frames the engine handed to the device, since the engine was created.
    ///
    /// A count and not a position: "is audio reaching the cable" is answered by a
    /// number that moves. At 48 kHz it moves by 48000 a second, so a stalled path is
    /// obvious within one sample.
    pub audio_frames_written: i64,
    /// Sample frames the device refused.
    ///
    /// Beside [`audio_frames_written`](Self::audio_frames_written) and not folded into
    /// it, for the reason the video pair is kept apart: a frame the deck turned away is
    /// a frame nobody saw, and a sample it turned away is a click nobody can locate.
    pub audio_frames_dropped: i64,
    /// Times the audio path ran dry — the loop asked for samples and had none.
    ///
    /// **The counter that makes silent audio diagnosable**, and the one to read first.
    /// A non-zero value here with a healthy `audio_frames_written` means samples are
    /// reaching the card and the *source* is not keeping up, which is a different fault
    /// with a different fix from a device that is not taking them.
    pub audio_underruns: i64,
    /// Sample frames currently in the device's output buffer, or **-1** when audio is
    /// not running.
    ///
    /// -1 rather than 0, because 0 is a real answer — a device that has accepted
    /// nothing — and conflating it with "not measuring" makes a stalled path look like
    /// an empty one. This is the audio analogue of `deck_stream_time`'s -1, and the
    /// reason `deck_stream_time` uses -1 in the first place.
    pub audio_buffer_frames: i32,
    /// The rate actually in use, or 0 when audio is off.
    ///
    /// Read back rather than assumed, like `fps_milli`: a host asked for 48000 and a
    /// level meter drawn against a different rate shows a wrong duration.
    pub audio_sample_rate: i32,
    /// Channels actually in use, or 0 when off. 1 or 2.
    pub audio_channels: i32,
    /// Whether samples are reaching the device right now.
    ///
    /// **Separate from "a device is open", and the distinction is the point.** A deck
    /// can be open with its audio track stopped, and a host that answered "is there
    /// sound?" by reading `device_open` would report a healthy programme on a silent
    /// one — the same mistake `running` was split out to prevent on the video side.
    pub audio_running: bool,
    /// **The programme's peak level, left and right, in per-mille of full scale.**
    ///
    /// Measured inside the mixer from the buffer it just produced — the same samples that go
    /// to a monitor when there is one — and published nowhere else. A peak and not a mean: a
    /// full-scale sine averages to 0.707 of full scale, which is -3 dBFS on a meter whose job
    /// is to say whether a programme is near 0.
    ///
    /// **Both are 0, permanently, when no output device is open.** Nothing is being pulled, so
    /// there is no level, and `None` from [`Self::peak_dbfs`] is the answer — not a fabricated
    /// level computed from the file, which would have produced a moving meter saying nothing
    /// about what is on air.
    pub peak_milli: [i32; 2],
    /// True once at least one block has been measured.
    ///
    /// This is what makes a 0 readable: peak 0 with `false` is "nothing has been measured",
    /// and peak 0 with `true` is a programme that is genuinely quiet. Without it the host has
    /// to guess, and a guess is what the hardcoded meters this replaced were.
    pub peak_valid: bool,
    /// Clips in the timeline whose length and rate the host stated.
    ///
    /// **The declaration, counted.** A timeline that is all declared and none measured is
    /// a timeline that was built without touching the media, which is what makes a long
    /// programme open at all.
    pub clips_declared: i32,
    /// Clips whose media the engine actually opened.
    pub clips_measured: i32,
    /// Clips whose measurement disagreed with the host's declaration.
    ///
    /// **A report, not a verdict.** The file's numbers are the ones that play; this is how
    /// an operator finds out that the metadata they are working from is stale.
    pub declaration_mismatches: i32,
}

/// One DeckLink, as the machine reports it.
///
/// `output_capable` is kept separate from `name` rather than being folded into the
/// name string, so a UI can grey out a capture-only card without string-matching a
/// driver message, and so a driver that words it differently still parses.
#[derive(Debug, Clone, PartialEq, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct DeckLinkDevice {
    pub index: i32,
    pub name: String,
    pub output_capable: bool,
}

impl DeckLinkDevice {
    pub fn all() -> Vec<Self> {
        // Size it first, which is what the zero-capacity call is for.
        let needed = unsafe { sys::sf_engine_list_devices(std::ptr::null_mut(), 0) };
        if needed <= 0 {
            return Vec::new();
        }
        let mut buf = vec![0u8; needed as usize + 1];
        let got = unsafe {
            sys::sf_engine_list_devices(buf.as_mut_ptr() as *mut c_char, buf.len() as i32)
        };
        if got < 0 {
            return Vec::new();
        }
        let text = String::from_utf8_lossy(&buf[..(got as usize).min(buf.len() - 1)]);

        let mut out = Vec::new();
        for line in text.lines() {
            let line = line.trim();
            // "[0] DeckLink Quad  (output capable)"
            let Some(rest) = line.strip_prefix('[') else {
                continue;
            };
            let Some((index, after)) = rest.split_once(']') else {
                continue;
            };
            let Ok(index) = index.trim().parse::<i32>() else {
                continue;
            };
            let body = after.trim();
            let (name, output_capable) = match body.strip_suffix("(output capable)") {
                Some(n) => (n.trim().to_string(), true),
                None => match body.strip_suffix("(no video output)") {
                    Some(n) => (n.trim().to_string(), false),
                    // An unrecognised suffix must not be read as "no video output".
                    // Guessing false there would hide a card the driver is happy with.
                    None => (body.to_string(), true),
                },
            };
            out.push(Self {
                index,
                name,
                output_capable,
            });
        }
        out
    }
}

impl Telemetry {
    fn from_raw(raw: sys::SfEngineTelemetry) -> Self {
        let mut text = [0u8; 16];
        for (i, c) in raw.timecode_text.iter().enumerate() {
            // c_char is signed on x86_64; the bytes are still bytes.
            text[i] = *c as u8;
        }
        let end = text.iter().position(|&b| b == 0).unwrap_or(text.len());
        Self {
            timeline_frame: raw.timeline_frame,
            rendered_frames: raw.rendered_frames,
            submitted_frames: raw.submitted_frames,
            dropped_frames: raw.dropped_frames,
            late_frames: raw.late_frames,
            first_late_index: raw.first_late_index,
            source_misses: raw.source_misses,
            total_source_frames: raw.total_source_frames,
            compositing_us: raw.compositing_us,
            max_compositing_us: raw.max_compositing_us,
            video_planes: raw.video_planes_,
            compositing_over_budget: raw.compositing_over_budget_,
            source_width: raw.source_width_,
            source_height: raw.source_height_,
            resample_axes: raw.resample_axes_,
            frames_transposed: raw.frames_transposed_ as i64,
            transitions_drawn: i64::from(raw.transitions_drawn_),
            transition_undrawn: i64::from(raw.transition_undrawn_),
            nodes_drawn: raw.nodes_drawn,
            runway_frames: raw.runway_frames,
            fps_milli: raw.fps_milli,
            width: raw.width,
            height: raw.height,
            node_count: raw.node_count,
            undrawn_nodes: raw.undrawn_nodes,
            graph_corruptions: raw.graph_corruptions,
            configs_on_air: raw.configs_on_air,
            configs_coalesced: raw.configs_coalesced,
            first_dropped_index: raw.first_dropped_index,
            first_device_dropped_index: raw.first_device_dropped_index,
            first_no_slot_index: raw.first_no_slot_index,
            min_runway_frames: raw.min_runway_frames_,
            min_runway_index: raw.min_runway_index_,
            runway_target_frames: raw.runway_target_frames_,
            pool_size: raw.pool_size_,
            decode_seeks: raw.decode_seeks_,
            decode_catchups: raw.decode_catchups_,
            decode_max_us: raw.decode_max_us_,
            decode_slowest_index: raw.decode_slowest_index_,
            decode_over_budget: raw.decode_over_budget_,
            speed_milli: raw.speed_milli_,
            boundary_hit: raw.boundary_hit_,
            target_speed_milli: raw.target_speed_milli_,
            achieved_speed_milli: raw.achieved_speed_milli_,
            sequence_clip_count: raw.sequence_clip_count_,
            sequence_cuts: raw.sequence_cuts_,
            sequence_gap_frames: raw.sequence_gap_frames_,
            sequence_clip_at_frame: raw.sequence_clip_at_frame_,
            sequence_length: raw.sequence_length_,
            slowest: SlowestCall {
                total_us: raw.decode_max_us_.max(0) as u32,
                at_frame: raw.decode_slowest_index_ as i64,
                lock_us: raw.slowest_lock_us_.max(0) as u32,
                decode_us: raw.slowest_decode_us_.max(0) as u32,
                scale_us: raw.slowest_scale_us_.max(0) as u32,
                copy_us: raw.slowest_copy_us_.max(0) as u32,
                unaccounted_us: raw.slowest_unaccounted_us_.max(0) as u32,
                decodes: raw.slowest_decodes_.max(0) as u32,
                skip_loop: raw.slowest_skip_loop_.max(0) as u32,
                stage: Stage::from_raw(raw.slowest_stage_),
            },
            source_pull: SourcePull {
                total_us: raw.source_pull_total_us_,
                max_us: raw.source_pull_max_us_,
                calls: raw.source_pull_calls_,
            },
            decode: StageTotals {
                decode_us: raw.decode_total_us_,
                scale_us: raw.scale_total_us_,
                copy_us: raw.copy_total_us_,
                calls: raw.decode_calls_,
            },
            grade_path: GradePath::from_raw(raw.grade_path),
            // ABI v11. `publishing` is a bool because "is there anything on the
            // screen" is a yes/no question, and `failures` is a count because
            // "publishing but not landing" is not -- a window that is stale looks
            // exactly like a window that is being refreshed slowly, and the number is
            // the only thing that tells them apart.
            preview: Preview {
                publishing: raw.preview_publishing_ != 0,
                published: raw.preview_published_,
                failures: raw.preview_publish_failures_,
            },
            drop_frame: raw.drop_frame != 0,
            running: raw.running != 0,
            device_open: raw.device_open != 0,
            deck_stream_time: raw.deck_stream_time_,
            deck_last_frame: raw.deck_last_frame_,
            // -1 is "cannot say" and becomes `None` at the DTO boundary, where a
            // language with a way to express absence exists. Passing -1 through here
            // would make every caller rediscover the convention for itself.
            deck_referenced: raw.deck_referenced_ == 1,
            timecode: (raw.tc_h, raw.tc_m, raw.tc_s, raw.tc_f),
            timecode_text: String::from_utf8_lossy(&text[..end]).into_owned(),

            // v28. Copied as the engine reports them, including the `-1` for
            // `audio_buffer_frames` — which is **not** turned into an `Option` the way
            // `deck_stream_time`'s absence is, and the difference is deliberate.
            //
            // `deck_stream_time` asks "can this sink say where the device is?", and -1
            // is the honest answer to a *question*. `audio_buffer_frames` asks "how deep
            // is it right now?", and for a machine with no deck the answer is 0 samples
            // because there is no buffer — a real answer, not an absence. Keeping -1 as
            // a number rather than a `None` is what lets a UI tell "no device, so the
            // question does not apply" from "a device is here and its buffer is empty",
            // and those two need opposite handling: the first means draw no meter, the
            // second means draw a red one.
            audio_frames_written: raw.audio_frames_written,
            audio_frames_dropped: raw.audio_frames_dropped,
            audio_underruns: raw.audio_underruns,
            audio_buffer_frames: raw.audio_buffer_frames,
            audio_sample_rate: raw.audio_sample_rate,
            audio_channels: raw.audio_channels,
            audio_running: raw.audio_running == 1,
            // **Straight copy, with no clamping and no substituting a default.** A reading the
            // engine did not take has to reach the host as one it did not take; the panel is
            // where -inf dBFS gets decided, and it cannot be decided here because only the
            // panel knows whether a still meter means an unmonitored programme or a quiet one.
            peak_milli: [raw.audio_peak_milli_l, raw.audio_peak_milli_r],
            peak_valid: raw.audio_peak_valid == 1,
            // **Straight copies, like the rest of the telemetry.** The three declaration
            // counters are the engine's own account of what it did with what the host
            // said, and a host that reads them has to read what the engine measured.
            clips_declared: raw.clips_declared,
            clips_measured: raw.clips_measured,
            declaration_mismatches: raw.declaration_mismatches,
        }
    }
}

/// What the engine decided to play, as opposed to what it was asked to play.
///
/// A 24 fps clip on a 25 fps timeline is 466 timeline frames out of 447 source ones.
/// A duration shown from the file's own frame count is wrong by four percent, and it
/// stays wrong until an edit lands past the out point -- which is the kind of bug
/// that gets reported as "the timeline feels off" and takes a day to place.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SourceInfo {
    /// True when a decoded clip is playing, false for the test pattern.
    pub is_clip: bool,
    pub source_fps_milli: i32,
    pub timeline_fps_milli: i32,
    /// True when the conform changed the length, which is most of the time.
    pub retiming: bool,
    pub source_frames: i32,
    pub timeline_frames: i32,
    /// Source frames the conform could not place. Non-zero is a fact about the
    /// arithmetic, not a fault; the selftest pins why.
    pub tail_uncovered: i32,
    /// The clip's own pixel dimensions, 0 for the test pattern.
    ///
    /// This is the answer to "what is actually in this file", as opposed to
    /// [`Telemetry::source_width`], which is whatever is under the playhead right now.
    /// They are the same number for a single clip and differ for a sequence.
    pub source_width: i32,
    pub source_height: i32,
}

/// A running engine.
///
/// Owns the opaque handle. Dropping it stops the render thread and releases
/// everything, in that order, on whichever thread drops the last reference.
pub struct Engine {
    handle: NonNull<c_void>,
    // Not read. Makes the struct invariant-carrying: if a field ever grows an owned
    // non-Send type, this Engine stops being Send rather than lying about it.
    _marker: PhantomData<*mut ()>,
}

// SAFETY: Send. Every entry point in sf_engine_abi.h is documented as callable from
// any thread, and the C side enforces it rather than the Rust side hoping:
//   - create/destroy/start/stop hold an internal mutex or join the render thread.
//   - the setters build a whole immutable graph on the calling thread and publish
//     it through a three-slot ring whose transitions are single-word atomics.
//   - the engine handle is an opaque pointer with no thread affinity, and the render
//     thread is the only thread that ever dereferences its internals.
// The one thing the caller must not do is drop the last reference while another
// thread is inside a method, and Rust's type system already forbids that: methods
// take &self, drop needs ownership, and with an Arc the last drop happens only after
// every other holder is gone.
//
// SAFETY: Sync. Same reasoning, one step further: &Engine is enough to call any of
// those methods, so &Engine must be shareable across threads, and the C side
// serialises the two places that are not read-only (the desired-config mutex and the
// slot ring). Concurrent setters from several threads are therefore safe, and they
// coalesce rather than queue -- which is the documented and intended behaviour.
unsafe impl Send for Engine {}
unsafe impl Sync for Engine {}

impl Engine {
    /// Create an engine from a configuration.
    ///
    /// Headless by default: see [`Config::headless`]. To use a DeckLink, set
    /// `open_device` and expect a device to be taken, which is not something a test
    /// should do twice.
    pub fn new(config: Config) -> Result<Self> {
        let raw = config.to_raw();
        let mut handle: *mut c_void = std::ptr::null_mut();
        let rc = unsafe { sys::sf_engine_create(&raw, &mut handle) };
        if rc != sys::SF_OK {
            // A null handle, on purpose. There is no engine to ask about a create
            // that failed -- the one that was built is already gone -- so the
            // engine keeps the reason in a per-thread slot that a null handle reads.
            //
            // This comment used to say that create() "keeps the object alive long
            // enough to read the reason and then releases it", which was not true
            // and read as though it were. Every refusal at create time arrived with
            // an empty detail: an unsupported rate, a timecode invalid at that rate,
            // a grade out of range. The status code said "invalid argument" and
            // nothing said which argument.
            let detail = read_error(std::ptr::null_mut());
            return Err(Error::from_status(rc, detail));
        }
        let handle = NonNull::new(handle).ok_or_else(|| {
            Error::from_status(
                sys::SF_ERR_NO_MEMORY,
                "create reported success and returned a null handle".into(),
            )
        })?;
        Ok(Self {
            handle,
            _marker: PhantomData,
        })
    }

    /// Start the render thread. In headless mode this is still a real thread
    /// producing real frames at the real rate against a real clock.
    pub fn start(&self) -> Result<()> {
        self.check(unsafe { sys::sf_engine_start(self.handle.as_ptr()) })
    }

    /// Stop the render thread. Idempotent, because a host that stops on window close
    /// and again on shutdown must not get an error for the second one.
    pub fn stop(&self) -> Result<()> {
        self.check(unsafe { sys::sf_engine_stop(self.handle.as_ptr()) })
    }

    /// Set the transport speed. Per-mille, signed: 1000 is 1.0x, -2000 is -2.0x, 0 is
    /// stopped.
    ///
    /// Safe while playing, unlike [`Engine::open_device`] and for a reason worth
    /// stating: a step is one index add on the render thread plus one store here. It
    /// never seeks, never blocks, and replaces nothing -- the sink is untouched and the
    /// loop is simply asked for a different index next tick. So a shuttle cannot make
    /// the render thread miss a deadline by the act of asking for one.
    ///
    /// Out of range is refused with a reason, not clamped. A clamped speed is a speed
    /// nobody asked for and only the picture would show it. The limit is published as
    /// `SF_ENGINE_MAX_SPEED_MILLI` so a UI can grey a control out rather than
    /// discover the limit by being refused.
    pub fn set_speed(&self, speed_milli: i32) -> Result<()> {
        self.check(unsafe { sys::sf_engine_set_speed(self.handle.as_ptr(), speed_milli) })
    }

    /// The transport speed and, if one has been hit, which edge.
    ///
    /// Reading the boundary clears the latch, so a host that asks once gets the answer
    /// and a host that polls in a loop gets each event exactly once. That is the
    /// behaviour a 25 Hz poller needs, and the opposite of what a momentary flag gives
    /// it: a boundary that lasts one output frame would simply be missed.
    pub fn transport(&self) -> (i32, i32) {
        let mut speed = 0i32;
        let mut boundary = -1i8;
        unsafe {
            sys::sf_engine_speed(self.handle.as_ptr(), &mut speed, &mut boundary);
        }
        (speed, boundary as i32)
    }

    /// Put a DeckLink behind the engine, at the format and rate it was created with.
    ///
    /// Refused while playing, and deliberately not deferred: the render thread is
    /// inside the sink's `submit` at that point, so there is nothing to wait out. A
    /// caller wanting to go to air mid-playback stops, opens, and starts again, and
    /// the reason from `last_error` says exactly that rather than something vaguer.
    ///
    /// `None` is the first device found, matching the C ABI. Use `DeckLinkDevice::all` to
    /// show the person what is actually there before asking for one of them.
    ///
    /// A failure leaves the engine exactly as it was: still headless, still counting,
    /// still able to play.
    pub fn open_device(&self, device_index: Option<i32>) -> Result<()> {
        let idx = device_index.unwrap_or(-1);
        self.check(unsafe { sys::sf_engine_open_device(self.handle.as_ptr(), idx) })
    }

    /// Take the device away again, back to the headless sink. Same refusal while
    /// playing, and the same requirement to re-point the loop before releasing the
    /// device, which the C side owns.
    pub fn close_device(&self) -> Result<()> {
        self.check(unsafe { sys::sf_engine_close_device(self.handle.as_ptr()) })
    }

    /// Load a clip from disk, decoded and conformed to the output rate.
    ///
    /// Replaces whatever is playing, including the test pattern, so loading a
    /// different clip is this call with a different path and nothing else. Safe to
    /// call while the engine is running: the C side stops the render thread, swaps
    /// the source and starts it again, because the render thread holds a pointer to
    /// the source and replacing it underneath is a data race that shows up as a
    /// picture from two clips at once. A host therefore does not need to know
    /// whether the engine was running.
    ///
    /// The clip is always conformed. `24 -> 25` becomes 466 frames out of 447 and the
    /// out point lands correctly; not conforming is the old engine's behaviour and
    /// it is wrong in a way that only shows up if you measure the out point.
    ///
    /// The first frame is decoded before this returns, so a caller knows the file is
    /// really decodable instead of finding out when playback starts.
    ///
    /// A failed load leaves the current clip playing. A load that takes out what was
    /// already on air is a much worse bug than a load that fails.
    ///
    /// Takes `&Path` rather than `&str` because a path is not text: on Unix a file
    /// name is bytes and need not be valid UTF-8, and taking `&str` would either
    /// reject a file that exists or silently mangle it.
    pub fn open_clip(&self, path: &Path) -> Result<()> {
        // NUL-terminated by definition, and an interior NUL would truncate the path
        // rather than fail -- so this is checked rather than trusted.
        let c_path = CString::new(path.as_os_str().as_encoded_bytes()).map_err(|_| {
            Error::from_status(
                sys::SF_ERR_INVALID,
                "the path contains a NUL byte, so it cannot be passed to C".into(),
            )
        })?;
        self.check(unsafe { sys::sf_engine_open_clip(self.handle.as_ptr(), c_path.as_ptr()) })
    }
}

/// The three colour wheels, as the host thinks in them.
///
/// The unit vectors are (1, 0, 0) and (0, 1, 0) and so on in **B, G, R** order, matching the
/// pixel order. A host that thinks in RGB and sends RGB gets a picture whose colours are swapped
/// and no error, which is the failure a document comment cannot prevent and a type cannot catch
/// either — it is the reason the channel order is repeated in every one of these.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct LiftGammaGain {
    /// Additive offset, normalised. 0 is a no-op.
    pub lift: [f32; 3],
    /// Exponent. 1.0 is a no-op. Clamped at 0.01 by the engine rather than refused, so a dragged
    /// wheel saturates instead of sticking.
    pub gamma: [f32; 3],
    /// Multiplier. 1.0 is a no-op.
    pub gain: [f32; 3],
}

impl Default for LiftGammaGain {
    fn default() -> Self {
        LiftGammaGain {
            lift: [0.0; 3],
            gamma: [1.0; 3],
            gain: [1.0; 3],
        }
    }
}

impl LiftGammaGain {
    /// True when no wheel is doing anything, so the pass can be skipped entirely rather than
    /// walking two million pixels to reproduce them exactly.
    pub fn identity(&self) -> bool {
        self.lift == [0.0; 3] && self.gamma == [1.0; 3] && self.gain == [1.0; 3]
    }

    /// **Three wheels to one struct: the mapping a colour wheel actually implies.**
    ///
    /// A wheel has two numbers, a *direction* and a *radius*. The direction is a hue and the
    /// radius is how far:
    ///
    /// ```text
    ///   x > 0 warm      x < 0 cool
    ///   y > 0 magenta   y < 0 green
    ///
    ///   R = +x + y/2    G = -y    B = -x + y/2
    /// ```
    ///
    /// Magenta is half red and half blue, which is where the `y/2` on both of them comes from: a
    /// wheel has no magenta channel, so the two channels it does have share that axis.
    ///
    /// Each wheel writes a **different parameter** — the lift wheel writes `lift`, the gamma
    /// wheel writes `gamma`, the gain wheel writes `gain`. That is not a convenience. A
    /// lift/gamma/gain set has three independent offsets precisely because they sit at three
    /// different points of the transfer, and writing all three into one of them would collapse
    /// them into one control wearing three names.
    ///
    /// `strength` scales the wheels, so a panel can make them coarse or fine without this
    /// function knowing anything about panels.
    pub fn from_wheels(
        lift: &WheelVector,
        gamma: &WheelVector,
        gain: &WheelVector,
        strength: f32,
    ) -> LiftGammaGain {
        let mut out = LiftGammaGain::default();
        for (w, which) in [(lift, 0usize), (gamma, 1), (gain, 2)] {
            if w.x == 0.0 && w.y == 0.0 {
                continue;
            }
            let k = w.radius * strength;
            // B, G, R — the pixel order, like everything else on this wire.
            let bgr = [-w.x + w.y * 0.5, -w.y, w.x + w.y * 0.5];
            match which {
                0 => {
                    for (c, &v) in bgr.iter().enumerate() {
                        out.lift[c] = v * k * 0.5;
                    }
                }
                1 => {
                    for (c, &v) in bgr.iter().enumerate() {
                        // Gamma moves symmetrically about 1 and cannot reach 0, where the engine
                        // clamps. It is clamped here too, so the number the operator is shown is
                        // the number the engine will use rather than one that gets clamped behind
                        // their back.
                        out.gamma[c] = (1.0 + v * k * 0.5).max(0.05);
                    }
                }
                _ => {
                    for (c, &v) in bgr.iter().enumerate() {
                        out.gain[c] = (1.0 + v * k).max(0.0);
                    }
                }
            }
        }
        out
    }
}

/// A wheel's position, reduced to the two numbers a wheel has.
#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct WheelVector {
    /// -1 cool .. +1 warm
    pub x: f32,
    /// -1 green .. +1 magenta
    pub y: f32,
    /// 0..1, how far from the centre.
    pub radius: f32,
}

impl WheelVector {
    /// From the panel's own wheel state.
    ///
    /// The panel stores a **unit direction plus a radius**, and this reads the radius out of the
    /// stored `gain`, because that is what the wheel's radius means there. A second field storing
    /// the same number would be two places to keep in step for no gain.
    pub fn from_panel(x: f32, y: f32, radius: f32) -> WheelVector {
        WheelVector {
            x,
            y,
            radius: radius.clamp(0.0, 1.0),
        }
    }

    /// The neutral wheel, for a reset.
    pub fn neutral() -> WheelVector {
        WheelVector {
            x: 0.0,
            y: 0.0,
            radius: 0.0,
        }
    }
}

impl Telemetry {
    /// **The programme's peak in dBFS, or `None` when there is nothing to report.**
    ///
    /// `None` covers three honest cases and they are worth telling apart in the panel:
    ///
    ///   - **no output device** — nothing is pulled, so there is no level. This is the state
    ///     a host with no DeckLink is permanently in, and it is worth knowing: it means audio
    ///     is not being monitored, not that the programme is quiet;
    ///   - **silent** — measured, and the programme really is at zero;
    ///   - **nothing measured yet**, which looks like the first two and is separated by
    ///     [`Self::peak_valid`].
    ///
    /// The conversion is per-mille to decibels over full scale, where full scale is
    /// `20*log10(1.0) = 0 dBFS` and silence has no value at all — which is the whole reason
    /// `None` exists here rather than a sentinel of -200.
    pub fn peak_dbfs(&self, channel: usize) -> Option<f64> {
        if !self.peak_valid {
            return None;
        }
        let milli = *self.peak_milli.get(channel)?;
        if milli <= 0 {
            return None;
        }
        // 20*log10(milli/1000). Guarded against a milli above 1000, which the engine does not
        // produce, rather than trusting it: a host that displayed +2 dBFS off a corrupted
        // reading would be the last wrong thing in this path.
        let ratio = (milli.min(1000) as f64) / 1000.0;
        Some(20.0 * ratio.log10())
    }

    /// The louder of the two channels, for a meter that shows one number.
    pub fn peak_dbfs_max(&self) -> Option<f64> {
        let l = self.peak_dbfs(0);
        let r = self.peak_dbfs(1);
        // `(None, b) => b` was already the whole "right only" and "neither" case, and the
        // compiler said so by rejecting the arm that spelled it out. Written as a filter over
        // what is present instead, because that is what it does: the loudest of the readings
        // that exist, and none if there are none.
        [l, r].into_iter().flatten().reduce(f64::max)
    }
}

/// Where the slowest `frame_at` call in a run spent its time.
///
/// The four stages plus what none of them names, and they are all from **one call** --
/// kept together because a per-stage maximum is not attributable: the slowest decode
/// and the slowest copy may belong to different calls, and adding them would describe
/// a call that never ran.
/// What the preview sink is doing, as of the last telemetry read.
///
/// Three fields rather than one, because the three conditions look identical on screen
/// and have opposite causes. A window showing a current picture, a window showing a
/// stale one, and a window showing nothing at all are three states, and a single
/// "healthy" boolean reports all three as the same thing -- which is the exact
/// confusion this exists to remove.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub struct Preview {
    /// A surface exists and accepts frames.
    ///
    /// False in three cases that a host tells apart using the segment name it already
    /// holds: no preview configured, a platform with no IOSurface, and a name the
    /// engine refused. The alternative is a tri-state, and a tri-state on the wire is
    /// an int that reads as a bool in half the languages that touch it.
    pub publishing: bool,
    /// The last frame index published.
    ///
    /// A position rather than a count, deliberately: this is what a host compares
    /// against a playhead to answer "is the window where the engine is", and a
    /// monotonic counter could only be compared against another count.
    pub published: u64,
    /// Accepted frames that reached no surface.
    ///
    /// Non-zero with `publishing` true is the one combination that is a fault, and the
    /// one that used to be invisible: a healthy run rendering perfectly into a segment
    /// nobody is mapped to reads green in every other counter.
    pub failures: u64,
}

/// What pulling the picture cost, summed over the run — the part of a frame that is
/// not compositing.
///
/// **Reported as a total beside the call count so a mean is available.** The maximum is
/// here too, because a maximum is what this telemetry used to offer and a maximum cannot
/// answer "what does this normally cost", which is the question a budget is about.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct SourcePull {
    /// Summed over every tick that pulled. Divide by [`SourcePull::calls`] for a mean.
    pub total_us: i64,
    /// The worst such tick.
    pub max_us: i64,
    /// Ticks counted. **Not** the frame count: a pull that found nothing still spent
    /// time finding that out, and a mean built only from the successful ones is a mean
    /// of the easy frames.
    pub calls: i64,
}

impl SourcePull {
    /// Mean microseconds per pull, or 0 when nothing was pulled.
    ///
    /// Rounded **down**, and the reason is a bug this codebase already paid for: rounding
    /// a 16.5 ms cost to 16 ms rejects work that fits inside a 16.68 ms frame
    /// (§1z.28.2). `floor` it is.
    pub fn mean_us(&self) -> i64 {
        if self.calls > 0 {
            self.total_us / self.calls
        } else {
            0
        }
    }
}

/// Per-stage running sums, and the call count that divides them.
///
/// Sums rather than maxima because "what does decoding cost" is a question about the
/// typical case, and the only number on the wire for months was the worst one.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct StageTotals {
    pub decode_us: i64,
    pub scale_us: i64,
    pub copy_us: i64,
    /// Decoder calls these three cover.
    pub calls: i64,
}

impl StageTotals {
    /// True when there is nothing here to divide.
    ///
    /// **Zero on a timeline is expected, not a fault.** One decoder per clip and no
    /// single pointer to name, so a per-decoder total cannot be attributed to a frame;
    /// [`Telemetry::source_pull`] is the aggregate for that shape.
    pub fn is_empty(&self) -> bool {
        self.calls == 0
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct SlowestCall {
    /// The whole call, which is `telemetry.decode_max_us`.
    pub total_us: u32,
    /// The output frame index it was for, or -1.
    pub at_frame: i64,
    /// Waiting for the decoder's mutex. Microseconds on a cache hit; hundreds of
    /// milliseconds means a queue, not a codec.
    pub lock_us: u32,
    /// Every `avcodec` call in that one call, summed. A seek decodes many frames, so
    /// this is legitimately large and is **not** the largest single decode.
    pub decode_us: u32,
    pub scale_us: u32,
    pub copy_us: u32,
    /// The total minus the four above.
    ///
    /// Read this first when it is large: it is the instrument saying something is
    /// happening here that it is not naming, and folding it into a plausible stage
    /// would hide the one thing worth knowing.
    pub unaccounted_us: u32,
    /// Frames decoded to produce that call, and how many came from the catch-up loop.
    /// Forty is a catch-up and two is a GOP jump, and those want opposite responses.
    pub decodes: u32,
    pub skip_loop: u32,
    pub stage: Stage,
}

impl SlowestCall {
    /// The breakdown, as a line worth reading in a report.
    ///
    /// The stage is named first and bolded, because "which of the four" is the
    /// question a 273 ms number raises and the other three numbers only answer once
    /// it is settled.
    pub fn describe(&self) -> String {
        format!(
            "{} {}us total — lock {}us, decode {}us ({} frames, {} from the catch-up), \
             scale {}us, copy {}us, unaccounted {}us",
            self.stage.as_str(),
            self.total_us,
            self.lock_us,
            self.decode_us,
            self.decodes,
            self.skip_loop,
            self.scale_us,
            self.copy_us,
            self.unaccounted_us
        )
    }
}

/// Which stage dominated the slowest call.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Stage {
    None,
    /// Waiting for the decoder's mutex — something else was running.
    Lock,
    Decode,
    Scale,
    Copy,
    /// Not one of the four, which is itself the finding.
    Other,
}

impl Stage {
    fn from_raw(v: i32) -> Stage {
        match v {
            sys::SF_STAGE_LOCK => Stage::Lock,
            sys::SF_STAGE_DECODE => Stage::Decode,
            sys::SF_STAGE_SCALE => Stage::Scale,
            sys::SF_STAGE_COPY => Stage::Copy,
            sys::SF_STAGE_OTHER => Stage::Other,
            _ => Stage::None,
        }
    }
    pub fn as_str(self) -> &'static str {
        match self {
            Stage::None => "no cost",
            Stage::Lock => "LOCK",
            Stage::Decode => "DECODE",
            Stage::Scale => "SCALE",
            Stage::Copy => "COPY",
            Stage::Other => "UNACCOUNTED",
        }
    }
}

/// One clip's place on a timeline. All coordinates are **frames**: `start` on the
/// timeline, `source_in`/`source_out` in the clip's own source frames.
///
/// Milliseconds are not accepted and cannot be, which is the point. A retimed clip
/// is the reason a position computed from a file's own duration walks away from the
/// playhead: 447 source frames on a 25 fps timeline is 466 timeline frames, so a
/// millisecond position is 4% wrong by the end of the second clip and every out
/// point after it lands early. See [`Engine::set_sequence`].
#[derive(Clone, Debug, PartialEq)]
pub struct Clip {
    pub path: PathBuf,
    /// First timeline frame, inclusive.
    pub start: i64,
    /// First source frame, inclusive. A trim, not a decoration.
    pub source_in: i64,
    /// Last source frame, inclusive. Equal to `source_in` is a one-frame clip,
    /// which is legal.
    pub source_out: i64,
    /// 0 = the base video track; higher sits over it.
    pub track: i32,
    /// Extra source frames readable before `source_in`, for a transition that needs
    /// media the edit does not own.
    ///
    /// A permission to read, not an extension of the edit: the clip still occupies
    /// the same timeline frames and `length()` still comes from its two source
    /// points. Clamped to the source's real length by the engine, because a read that
    /// runs past it walks into the next clip's frames.
    ///
    /// Default 0, which is "no handle" -- and the default matters, because a clip
    /// built before this field existed has no handle and must keep behaving as if it
    /// cannot be asked a question outside its own range.
    pub handle_in: i64,
    /// The same, after `source_out`.
    pub handle_out: i64,
    /// The transition **out of** this clip, centred on the cut. `SF_TRANSITION_*`.
    pub transition_type: i32,
    /// Half-length either side of the cut, in frames.
    pub transition_frames: i32,

    // ─── ABI v27 ───
    /// This clip's length **on the timeline**, in frames.
    ///
    /// 0 means "same as the source span", which is what a clip that is not retimed
    /// should send. It is a separate field because a ramp makes the two lengths
    /// different -- see `ramp`.
    pub duration_frames: i64,
    /// Ramp up from nothing over this many timeline frames.
    pub fade_in_frames: i32,
    /// And down again over this many.
    pub fade_out_frames: i32,
    /// `fade::NONE`, `fade::BLACK` or `fade::WHITE`.
    pub fade_kind: i32,
    /// The speed ramp as a cumulative table, in order of the clip's own timeline.
    ///
    /// **Copied into the buffer the engine reads during the call**, so this slice does
    /// not have to outlive `set_sequence` -- but the `Vec` it comes from does have to be
    /// alive at the call. A `Vec` that is dropped in the same expression as the call
    /// leaves the engine reading freed memory, which shows up as a ramp that works for a
    /// while and then produces garbage.
    pub ramp: Vec<f32>,

    // ─── ABI v28 ───
    /// This clip's gain in thousandths. 1000 is unity.
    ///
    /// **Zero means unity, not silence**, and that is deliberate: a host built against
    /// v27 sends zero, and a clip must not go silent the day audio ships. The engine
    /// translates the wire's "0 means unity" into a normalised value on its own side, so
    /// everything downstream reads a number that is already what it says.
    ///
    /// Refused rather than clamped by the engine, with the value and the bound named:
    /// a clamped gain is a level nobody asked for, on the one axis that has no picture
    /// and no counter.
    pub audio_gain_milli: i32,
    /// Linear pan, -1000 (hard left) to +1000 (hard right).
    ///
    /// Linear and not constant-power, so it agrees with the slider the host draws.
    pub audio_pan_milli: i32,
    /// The clip's own rate, declared by the host.
    ///
    /// **A declaration, and not an authority.** The engine measures the clip when it plays
    /// and counts a disagreement rather than swallowing it, so a stale LoaderFlow metadata
    /// is visible instead of silently wrong.
    ///
    /// Zero means "not declared", and a host that does not declare is not wrong, only
    /// absent: the engine measures that clip as it always did.
    pub source_rate_num: i32,
    /// The clip's own rate, denominator.
    pub source_rate_den: i32,
}

/// A clip's own head or tail fade. Mirrors the `SF_FADE_*` constants in the C header,
/// which are the actual contract.
///
/// **A separate axis from `transition`, and the reason is that the two are not the same
/// kind of thing.** A transition is two pictures meeting at a cut; a fade is one picture
/// and a gain. `WHITE` is also not a brighter `BLACK`: it ramps *toward white*, so a
/// head fade opens on a flash and a tail fade closes on one.
#[allow(dead_code)]
pub mod fade {
    /// No fade. Zero frames is no fade whatever this says.
    pub const NONE: i32 = 0;
    /// The ordinary dissolve to and from black.
    pub const BLACK: i32 = 1;
    /// Through white: a flash.
    pub const WHITE: i32 = 2;
}

/// How the two pictures of a transition meet. Mirrors the `SF_TRANSITION_*` constants
/// in the C header, which are the actual contract; the abi_test pins that they agree.
///
/// Safe constants rather than `sys::` on purpose: a host chooses a transition the way
/// it chooses anything else, and reaching into the raw ABI for it would make the safe
/// wrapper a lie in the one field a caller is most likely to get wrong.
pub mod transition {
    /// A plain cut, and what every clip that does not ask for anything else means.
    pub const NONE: i32 = 0;
    /// A cross-fade: the ordinary A/B roll.
    pub const DISSOLVE: i32 = 1;
    /// The incoming picture arrives from the left.
    pub const WIPE_L: i32 = 2;
    pub const WIPE_R: i32 = 3;
    pub const WIPE_U: i32 = 4;
    pub const WIPE_D: i32 = 5;
    /// Dip to black: out through black and back in.
    ///
    /// **Named `DipBlack` and numbered 6 while the app's id for it is `fade_black`.**
    /// The two vocabularies meet in `timelineToSequence.js`, which is also where the
    /// mismatch is deliberate and explained: renaming the app's id would orphan every
    /// project already saved with it, and an id a build does not know is reported rather
    /// than drawn.
    pub const DIP_BLACK: i32 = 6;
    /// Dip to white: the same curve, a different fill.
    ///
    /// A separate number rather than a flag on `Clip`, because a transition is a
    /// property of the timeline and a flag is a property of the request -- a clip whose
    /// kind says dip and whose flag says white is a state with no meaning.
    pub const DIP_WHITE: i32 = 7;
    /// Push: the incoming picture pushes the outgoing one off the other side.
    ///
    /// **The only kind where both pictures move**, which is why it cannot be drawn like
    /// the wipes. The render loop hands the compositor the roles the other way round for
    /// these four: the incoming picture becomes the canvas and the outgoing one becomes
    /// the moving layer. Both buffers are already decoded at that point.
    ///
    /// Named by where the incoming picture comes from, same as the wipes.
    pub const PUSH_L: i32 = 8;
    pub const PUSH_R: i32 = 9;
    pub const PUSH_U: i32 = 10;
    pub const PUSH_D: i32 = 11;
}

impl Default for Clip {
    /// Every appended field defaults to "off", which is exactly what a clip that existed
    /// before it was expressible meant.
    ///
    /// A derived default rather than none at all, so the fields a host does not care
    /// about do not become fields it has to name. Every `Clip { .. }` literal in the repo
    /// had to be given the new fields explicitly when they were added, and the compiler
    /// found all of them — which is the good outcome and still a cost, and a cost paid
    /// again for the next field. A field a host must remember to zero is a field that
    /// gets forgotten somewhere that is not compiled as often.
    fn default() -> Self {
        Clip {
            path: PathBuf::new(),
            start: 0,
            source_in: 0,
            source_out: 0,
            track: 0,
            handle_in: 0,
            handle_out: 0,
            transition_type: 0,
            transition_frames: 0,
            // v27. Zero duration means "my timeline length is my source span", and an
            // empty ramp means no ramp -- so a default clip is an ordinary 1x clip with
            // no fade, which is what every clip was before these fields existed.
            duration_frames: 0,
            fade_in_frames: 0,
            fade_out_frames: 0,
            fade_kind: fade::NONE,
            ramp: Vec::new(),
            // v28. Unity gain and centre pan, which is what a clip with no audio
            // decisions made yet means. Neither is 0-means-unity here: this is the host
            // side, and the wire translation happens in `to_raw`.
            audio_gain_milli: 1000,
            audio_pan_milli: 0,
            // **Not declared.** A host that says nothing is absent, not wrong, and the
            // engine measures that clip as it always did.
            source_rate_num: 0,
            source_rate_den: 0,
        }
    }
}

impl Clip {
    /// How many frames this clip occupies **on the timeline**.
    ///
    /// **Not always `source_out - source_in + 1` any more, and that is the point of
    /// `duration_frames`.** A clip at a constant 2x for 100 timeline frames consumes 200
    /// source frames, so deriving the timeline length from the source span would put the
    /// clip's end at 199 instead of 100 — the timeline twice as long as the edit, with
    /// every following clip shifted. Zero duration keeps the old derivation, which is
    /// what every clip that is not retimed means.
    pub fn length(&self) -> i64 {
        if self.duration_frames > 0 {
            self.duration_frames
        } else {
            self.source_out - self.source_in + 1
        }
    }

    /// How much media this clip consumes, which `length` used to be and still is for
    /// every clip that is not retimed.
    pub fn source_length(&self) -> i64 {
        self.source_out - self.source_in + 1
    }
}

impl Engine {
    /// Install a whole timeline, atomically.
    ///
    /// This is what makes the engine able to be pointed at a *timeline* rather than
    /// at a clip, and it is the prerequisite for the frontend's Timeline being driven
    /// by this engine instead of by the legacy sidecar — which today means the app
    /// shows two playheads and two timecodes and cannot say which is on the wire.
    ///
    /// All of `clips` is installed or none of it is. Every clip is opened before
    /// anything on air is disturbed, so a path that will not decode leaves the
    /// timeline that is already playing alone and the error names the clip — a
    /// half-installed timeline is a picture that is half right.
    ///
    /// Order does not matter; the engine sorts. A gap between clips is drawn opaque
    /// black rather than held, because a held frame would put the previous clip's
    /// last picture under this clip's timecode, which is a visible splice.
    ///
    /// # Errors
    ///
    /// Refused, with a reason, for: an empty list, a path that will not decode, an
    /// out point past the end of the file, a clip that starts before the head, an
    /// out point before its in point, a path with no room for a terminator, and a
    /// clip whose `struct_bytes` is not this build's — the last one being a host
    /// built against a different header, which is an `SF_ERR_ABI_MISMATCH` and not a
    /// decode fault.
    pub fn set_sequence(&self, clips: &[Clip]) -> Result<()> {
        if clips.is_empty() {
            return Err(Error::from_status(
                sys::SF_ERR_INVALID,
                "a timeline needs at least one clip. To play a single clip without a \
                 timeline, use open_clip"
                    .into(),
            ));
        }

        // The ramp tables have to outlive the call that reads them.
        //
        // `sf_engine_set_sequence` copies each table before it returns, so the buffer only
        // has to be alive *during* the call -- but `raw` holds pointers into the caller's
        // `Vec`s, and those are borrowed from `clips`, which lives for the whole
        // function. Collecting them here rather than pointing straight at `c.ramp` makes
        // that guarantee explicit and keeps the borrow checker honest about it: if
        // someone later moves the FFI call out of this scope, the tables are still
        // somewhere they can see.
        let ramp_buffers: Vec<&[f32]> = clips.iter().map(|c| c.ramp.as_slice()).collect();

        let mut raw: Vec<sys::SfEngineClip> = Vec::with_capacity(clips.len());
        for (i, c) in clips.iter().enumerate() {
            let bytes = c.path.as_os_str().as_encoded_bytes();
            if bytes.len() >= sys::SF_ENGINE_PATH_MAX {
                return Err(Error::from_status(
                    sys::SF_ERR_INVALID,
                    format!(
                        "clip {i}: the path is {} bytes and the field holds {}. It is \
                         refused rather than truncated, because a truncated path opens \
                         the wrong file or no file and both look like a decode fault",
                        bytes.len(),
                        sys::SF_ENGINE_PATH_MAX - 1
                    ),
                ));
            }
            let mut path = [0 as c_char; sys::SF_ENGINE_PATH_MAX];
            // `from_bytes_until_nul` would read past the end; the length is checked
            // above and every byte is a valid `c_char`, so a copy is the honest form.
            for (dst, src) in path.iter_mut().zip(bytes.iter()) {
                *dst = *src as c_char;
            }
            raw.push(sys::SfEngineClip {
                struct_bytes: std::mem::size_of::<sys::SfEngineClip>() as i32,
                track: c.track,
                start: c.start,
                source_in: c.source_in,
                source_out: c.source_out,
                pad_: 0,
                path,
                handle_in: c.handle_in,
                handle_out: c.handle_out,
                transition_type: c.transition_type,
                transition_frames: c.transition_frames,
                duration_frames: c.duration_frames,
                fade_in_frames: c.fade_in_frames,
                fade_out_frames: c.fade_out_frames,
                fade_kind: c.fade_kind,
                // **An empty slice is a null pointer, and a null pointer with a count of
                // 0 is exactly "no ramp".** An empty `Vec` gives `as_ptr()` a
                // non-null dangling address, which is harmless *only* because the count
                // beside it is 0 and the engine refuses to read the table -- so this is
                // safe by construction rather than by the pointer being null, and the
                // count is what makes it so.
                ramp_samples: ramp_buffers[i].as_ptr(),
                ramp_count: c.ramp.len() as i32,
                reserved_: 0,
                audio_gain_milli: c.audio_gain_milli,
                audio_pan_milli: c.audio_pan_milli,
                source_rate_num: c.source_rate_num,
                source_rate_den: c.source_rate_den,
            });
        }

        self.check(unsafe {
            sys::sf_engine_set_sequence(self.handle.as_ptr(), raw.as_ptr(), raw.len() as i32)
        })
    }

    /// What is playing right now: the clip the engine decided on after conforming,
    /// not the file that was handed to it.
    ///
    /// Only meaningful while the engine is stopped or before it has started, because
    /// the source belongs to the render thread. The C side reads the live source
    /// without a lock, so ask for this from a stopped engine -- a telemetry read
    /// with `SF_TELEMETRY_STOP_FIRST` is the usual way to get there.
    pub fn source_info(&self) -> Result<SourceInfo> {
        let mut raw: sys::SfEngineSourceInfo = unsafe { std::mem::zeroed() };
        self.check(unsafe { sys::sf_engine_source_info(self.handle.as_ptr(), &mut raw) })?;
        Ok(SourceInfo {
            is_clip: raw.kind == 1,
            source_fps_milli: raw.source_fps_milli,
            timeline_fps_milli: raw.timeline_fps_milli,
            retiming: raw.retiming != 0,
            source_frames: raw.source_frames,
            timeline_frames: raw.timeline_frames,
            tail_uncovered: raw.tail_uncovered,
            source_width: raw.source_width,
            source_height: raw.source_height,
        })
    }

    /// The path of the clip most recently opened, or an empty string for the test
    /// pattern. For a host that wants to show a title.
    ///
    /// Returns the length the full path needs, truncating to fit: a path is longer
    /// than some buffers and a title that loses its tail is better than a title that
    /// refuses to appear. The same convention as [`Error`] -- see the header.
    pub fn clip_path(&self) -> String {
        let mut buf = [0i8; 1024];
        let rc = unsafe {
            sys::sf_engine_clip_path(self.handle.as_ptr(), buf.as_mut_ptr(), buf.len() as i32)
        };
        if rc < 0 {
            return String::new();
        }
        let bytes: Vec<u8> = buf
            .iter()
            .map(|&c| c as u8)
            .take_while(|&b| b != 0)
            .collect();
        String::from_utf8_lossy(&bytes).into_owned()
    }

    /// Which split [`split_reason`](Self::split_reason) describes, or 0 if the two
    /// outputs have never disagreed.
    ///
    /// Safe while running, and cheap: it is one atomic load, with no lock and no
    /// allocation, because it is meant to be called on every telemetry poll and the
    /// text beside it is not.
    ///
    /// Zero does not mean "the preview is fine right now" -- it means nothing has
    /// disagreed *yet*, and a disagreement stays in the reason and the epoch until the
    /// engine is destroyed. A host showing a warning wants this to know whether it is a
    /// new warning.
    pub fn split_epoch(&self) -> u64 {
        let rc = unsafe { sys::sf_engine_split_epoch(self.handle.as_ptr()) };
        if rc < 0 {
            return 0;
        }
        rc as u64
    }

    /// The most recent disagreement between the programme output and the preview, in a
    /// sentence: which of the two refused, and which frame it refused.
    ///
    /// Empty when there has never been one. **Sticky** -- it survives every later frame
    /// both outputs took -- so a preview that fell behind once and then agreed for an
    /// hour still reads here, which is the point: a fault that stops being reported the
    /// moment it stops being current is a fault nobody reads.
    ///
    /// Telemetry cannot answer this. `no_slot` and `dropped_frames` both move when the
    /// two disagree and neither says *which one refused*, so a host reading telemetry
    /// alone gets a number it cannot act on -- and an operator who then goes and looks
    /// at the wrong monitor. The direction is the whole content of the report:
    ///
    ///   - the programme refused: the frame is not going out, and the window was not
    ///     shown a picture that never reached the cable.
    ///   - the preview refused: the frame **is** on air and the window has fallen
    ///     behind, which looks like a dropped frame in the engine and is not one.
    ///
    /// The call only says something when a deck and a preview segment are both live,
    /// since those are the only two outputs that can disagree; every other
    /// configuration answers "never", which is true of all of them.
    ///
    /// # Errors
    ///
    /// Only if the engine is gone, which cannot happen while `&self` is held. A caller
    /// that wants a plain string can use [`split_reason_or_empty`](Self::split_reason_or_empty).
    pub fn split_reason(&self) -> Result<String> {
        let mut buf = [0i8; 256];
        let rc = unsafe {
            sys::sf_engine_split_reason(self.handle.as_ptr(), buf.as_mut_ptr(), buf.len() as i32)
        };
        if rc < 0 {
            return Err(Error::from_status(rc, read_error(std::ptr::null_mut())));
        }
        let bytes: Vec<u8> = buf
            .iter()
            .map(|&c| c as u8)
            .take_while(|&b| b != 0)
            .collect();
        Ok(String::from_utf8_lossy(&bytes).into_owned())
    }

    /// How far the container had to move to satisfy the worst seek of the run, in
    /// frames -- or `None` if no seek has happened yet.
    ///
    /// `None` rather than `Some(0)`, and the difference is the whole point of the
    /// function. Zero is a claim about the media ("every seek landed on the frame it
    /// asked for", which is what an all-intra clip does and a GOP clip does not), and
    /// `None` is a claim about the run ("nothing has been seeked"). A host that cannot
    /// tell those apart reads 0 as "seeking is free here" on a clip where it is not.
    ///
    /// It is also the only number that can tell a legitimate keyframe walk from a
    /// decoder that has lost track of its own position: a `frame_at` decoding 25
    /// frames is ordinary on a 25-frame GOP and a bug on an all-intra clip, and the
    /// counters around it look identical either way.
    pub fn seek_gap_frames(&self) -> Option<i64> {
        let rc = unsafe { sys::sf_engine_seek_gap_frames(self.handle.as_ptr()) };
        if rc < 0 {
            None
        } else {
            Some(rc as i64)
        }
    }

    /// [`split_reason`](Self::split_reason), with "never split" as an empty string.
    ///
    /// Because an empty reason is length 0 and `SF_OK` is 0, the two are the same
    /// number on this call -- the one place in this ABI where the length convention
    /// collides with a status code. So branch on the sign, which is what the wrapper
    /// does, rather than on equality with `SF_OK`.
    pub fn split_reason_or_empty(&self) -> String {
        self.split_reason().unwrap_or_default()
    }

    /// Move the playhead to a timeline frame.
    ///
    /// **Asynchronous, and `Ok(())` does not mean the frame is on the wire.** This
    /// records where the playhead should be; the picture arrives a frame or two later,
    /// because the decoder has to find the keyframe and decode forward from there. A
    /// host that needs to know when it arrived polls [`Telemetry::source_misses`],
    /// which only moves when the source was asked for something and could not produce
    /// it yet.
    ///
    /// Polling [`Telemetry::timeline_frame`] for arrival does **not** work, and the
    /// reason is worth stating because it looks like it should: a seek moves
    /// `timeline_frame` immediately, so it reaches the target before a single frame has
    /// been decoded there. A scrubber reading it shows the playhead teleporting one
    /// frame ahead of the picture, and a test waiting on it passes without having
    /// observed a seek at all.
    ///
    /// `timeline_frame` is in timeline frames -- the same coordinate space as
    /// [`Telemetry::total_source_frames`], and the one a clip length read from the
    /// telemetry is already in. Seeking in any other units lands in the wrong place
    /// for a reason nobody can see: a 24 fps clip on a 25 fps timeline is 466 frames
    /// out of 447, so source frame 400 is timeline frame 417, and the gap grows
    /// through the clip.
    ///
    /// Blocking here would mean the caller waits on a decode it cannot cancel, which
    /// is the failure the configuration ring exists to avoid, and it would stop the
    /// render thread -- dropping the frames in flight and leaving the deck holding
    /// whatever it had. That is a visible event every time an editor scrubs.
    ///
    /// While the seek is in flight the output **holds**: the last frame is repeated
    /// rather than dropped, because a repeat is invisible on a monitor and a drop is
    /// not. The hold is counted in [`Telemetry::source_misses`] and the cost of the
    /// seek itself in [`Telemetry::decode_seeks`] and
    /// [`Telemetry::decode_max_us`].
    ///
    /// Safe from any thread, including while the render thread is drawing. A negative
    /// frame is refused: it is not a position, and treating it as frame 0 would turn a
    /// caller's bug into a jump to the head of the clip. Seeking past the end is
    /// accepted and the playhead runs to the out point and holds, which is what an
    /// editor expects from a drag that overshot.
    pub fn seek(&self, timeline_frame: i64) -> Result<()> {
        // Refused here rather than left to the engine, so the message names the
        // caller's mistake instead of arriving as a bare status from across an FFI.
        if timeline_frame < 0 {
            return Err(Error {
                status: sys::SF_ERR_INVALID,
                detail: format!(
                    "seek frame {timeline_frame} is not a position. Frames are timeline \\
                     frames, counted from 0"
                ),
            });
        }
        self.check(unsafe { sys::sf_engine_seek(self.handle.as_ptr(), timeline_frame) })
    }

    /// Discard everything the DeckLink still holds in its queue and restart the
    /// schedule from a clean pre-roll.
    ///
    /// For a severe seek -- a jump of seconds, a scrub across the timeline -- a
    /// plain seek leaves up to a runway of pre-seek frames draining on the cable
    /// before the new position reaches it. `flush` makes that bounded: the clock
    /// stops, the in-flight frames retire, the pre-roll is laid again and the
    /// deck restarts from it, so nothing the operator already moved past ever
    /// appears. The render loop paces on runway frames and never notices.
    ///
    /// Idempotent when no device is open (nothing to flush). Refused when the
    /// card is stopped with frames still queued, and when the device itself
    /// refuses the flush -- the engine error carries the reason either way.
    /// Safe from any thread; serialised with the render thread's submits.
    pub fn flush(&self) -> Result<()> {
        self.check(unsafe { sys::sf_engine_flush(self.handle.as_ptr()) })
    }

    /// Publish a new grade.
    ///
    /// Takes `&self` and is safe to call from any thread, including while the render
    /// thread is drawing. The change lands on a frame boundary. This cannot block the
    /// render thread and is never refused for being too frequent: a host that
    /// outruns the frame rate has its intermediate grades coalesced away, which is
    /// the right answer for a control and not a stall.
    pub fn offer_grade(&self, grade: Grade) -> Result<()> {
        let raw = grade.to_raw();
        self.check(unsafe { sys::sf_engine_set_grade(self.handle.as_ptr(), &raw) })
    }

    /// Publish a CDL.
    ///
    /// **This replaces the trim rather than adding to it**, and that is a property of the
    /// engine's stage rather than a rule this wrapper imposes: `sf_engine_set_grade_cdl` and
    /// `sf_engine_set_grade` write the same stage, so whichever ran most recently is what the
    /// render thread is reading. Stated here because "I sent a CDL and the contrast went back
    /// to default" is the obvious way to misread that.
    ///
    /// Same threading contract as [`Engine::offer_grade`]: `&self`, callable from any thread,
    /// lands on a frame boundary, and intermediate values coalesce rather than stalling.
    pub fn offer_cdl(&self, cdl: Cdl) -> Result<()> {
        let raw = cdl.to_raw();
        self.check(unsafe { sys::sf_engine_set_grade_cdl(self.handle.as_ptr(), &raw) })
    }

    /// Publish a tonal stage.
    ///
    /// **Neither replaces nor is replaced.** [`Engine::offer_grade`] and [`Engine::offer_cdl`]
    /// write the same stage and the last of them wins; this writes a different stage that runs
    /// inside whichever of them is in force. So the call order does not matter, and a colourist
    /// who nudges the temperature with a CDL loaded does not lose the CDL.
    ///
    /// `pivot` is the exception in the other direction, and it is the engine's exception rather
    /// than this wrapper's: it only means anything about where contrast pivots, and contrast is
    /// trimmed, so the engine honours it while the trim is in force. It is still read and sent
    /// either way, so a host can set it before a CDL arrives and have it take effect when the
    /// trim comes back.
    ///
    /// Same threading contract as the other two: `&self`, callable from any thread, lands on a
    /// frame boundary, and intermediate values coalesce rather than stalling.
    /// Install the master tone curve.
    ///
    /// **The shape is a point list, not a formula.** Four numbers would have been enough to
    /// store an S-curve, and an S-curve is not what a colourist draws: they pull one part of
    /// the range down and leave the rest, or they lift the blacks only. The panel editor and
    /// the engine bake are the same list, so what is drawn is what is applied.
    ///
    /// A curve is **clamped after evaluation**, not when it is set -- a point at 1.5 is a
    /// legitimate way to say "push this part of the range hard".
    ///
    /// The default is identity: two points at (0,0) and (1,1), which is exactly what a host
    /// that never calls this has, and the reason a curve-less picture is a correct one.
    pub fn set_curve(&self, points: &[(f32, f32)]) -> Result<()> {
        let mut baked: Vec<sys::SfCurvePoint> = points
            .iter()
            .map(|(x, y)| sys::SfCurvePoint { x: *x, y: *y })
            .collect();
        let (master, mcount) = if baked.is_empty() {
            (std::ptr::null(), 0)
        } else {
            // Above 256 points is refused by the engine rather than truncated. Refused here
            // too, with the same limit, so the host never sees a table silently cut down.
            if baked.len() > 256 {
                return Err(Error::invalid(format!(
                    "{} curve points; the engine accepts at most 256",
                    baked.len()
                )));
            }
            (baked.as_ptr(), baked.len() as i32)
        };
        let raw = sys::SfCurveParams {
            master_count: mcount,
            red_count: 0,
            green_count: 0,
            blue_count: 0,
            master,
            red: std::ptr::null(),
            green: std::ptr::null(),
            blue: std::ptr::null(),
        };
        self.check(unsafe { sys::sf_engine_set_grade_curves(self.handle.as_ptr(), &raw) })?;
        // `baked` is dropped here, which is safe because the engine copies the points into its
        // own LUT before `sf_engine_set_grade_curves` returns -- the borrow is for the call and
        // not retained, as the ABI says.
        baked.clear();
        Ok(())
    }

    /// Install the three colour wheels.
    ///
    /// **A stage of its own, applied after the trim and after a CDL.** The CDL's
    /// slope/offset/power have the same shape as gain/lift/gamma, which is exactly why they are
    /// not the same control: a CDL replaces the trim wholesale, and a colourist loading one
    /// would otherwise lose the wheels they were holding.
    ///
    /// Order is gain, then gamma, then lift:
    ///
    /// ```text
    /// out = gain * ( (in + lift) ^ (1/gamma) )
    /// ```
    ///
    /// so lift offsets before the exponent and gain scales after it. Reversing any two changes
    /// the result, which is why it is stated here and asserted by the end-to-end pixel test
    /// rather than left to whoever reads it next.
    ///
    /// Channels are **B, G, R**, the pixel order. Every channel-ordered struct in this engine is
    /// BGR because the pixels are.
    pub fn set_lift_gamma_gain(&self, lgg: LiftGammaGain) -> Result<()> {
        let raw = sys::SfLiftGammaGain {
            lift: lgg.lift,
            gamma: lgg.gamma,
            gain: lgg.gain,
        };
        self.check(unsafe { sys::sf_engine_set_grade_lift_gamma_gain(self.handle.as_ptr(), &raw) })
    }

    pub fn offer_tonal(&self, tonal: Tonal) -> Result<()> {
        let raw = tonal.to_raw();
        self.check(unsafe { sys::sf_engine_set_grade_tonal(self.handle.as_ptr(), &raw) })
    }

    /// Publish a whole new layer list, replacing whatever was there. An empty slice
    /// removes every layer.
    pub fn offer_layers(&self, layers: &[Layer]) -> Result<()> {
        self.publish(layers, None, None)
    }

    /// Publish layers, the video opacity and the grade as one change.
    ///
    /// Atomic across all three. A role change observed half-applied would be a
    /// picture that is half right, which is the hardest state to look at and the
    /// easiest to ship, so the ABI has a call that cannot do it.
    pub fn offer_stack(
        &self,
        layers: &[Layer],
        video_opacity_milli: i32,
        grade: Grade,
    ) -> Result<()> {
        self.publish(layers, Some(video_opacity_milli), Some(grade))
    }

    /// Compose `planes` video tracks. One is every engine that predates this call.
    ///
    /// The engine **refuses** several things here rather than drawing them, and the
    /// reasons are worth carrying rather than rediscovering:
    ///
    /// * `planes.len() == 0` is an error, not a way of saying one. A host that computed
    ///   zero by mistake and a host that meant one picture would be indistinguishable
    ///   from the engine, and the mistake shows up as "the second video did not appear".
    /// * A track scaled to zero or less, or cropped away entirely, is an error rather
    ///   than a transparent rectangle — a track with no area looks exactly like a track
    ///   that was never there.
    /// * **A rotation above half the frame is an error.** A full-frame rotated track
    ///   measures 23.6 ms of compositing on its own against a 40 ms budget that also
    ///   carries the picture underneath; on the Quad that measured 206 dropped frames and
    ///   the margin at −21. It is refused *with the number in the message* so the reader
    ///   goes looking at the arithmetic instead of at the device.
    ///
    /// Zero the fault counters named by `mask`, so the next telemetry read starts a window.
    ///
    /// ## Why this exists
    ///
    /// `transition_undrawn == 0` is the assertion a clean run is proved with, and until now
    /// there was no way to say "start counting from here". A host could only report the
    /// fault count since the engine was opened -- a number that grows for the life of the
    /// process, and therefore one that says nothing about the edit that was just loaded.
    ///
    /// ## What "a clean window" means, precisely
    ///
    /// Zeroing is a `store(0)` and every one of these counters is a `fetch_add` on the
    /// render thread. Both are atomic read-modify-writes on the same object, so **no
    /// increment is lost** -- one happens first, and if the increment wins then the store
    /// erases it on purpose. What remains is that a fault within one frame of this call
    /// falls on whichever side of it it occurred, which is inherent to "start from here".
    ///
    /// ## The two refusals, checked here as well as in C
    ///
    /// * `mask == 0` is not "everything". Every engine before this call behaves as though
    ///   nothing had been reset, so a host that computed zero by mistake and a host that
    ///   meant all are indistinguishable from here.
    /// * An unknown bit is refused with the offending mask quoted. A host built against a
    ///   later ABI must be **told**, not handed a window that looks clean while the counter
    ///   it asked about still carries the fault.
    ///
    /// Checked on both sides because **a boundary enforced on only one side is not a
    /// boundary**: this one can be forgotten, and the C one cannot be edited away by a
    /// caller who only touches Rust.
    ///
    /// ## Why the decode bits are refused while running
    ///
    /// Those two bits count decodes, and a decode already in flight records into them after
    /// this call returns -- so clearing them now moves the start of the window earlier
    /// instead of opening one where you asked. C refuses them with `running` set, and says
    /// so in the message rather than clearing the rest and reporting success.
    ///
    /// **This replaced a false reason, and the old one was in this doc comment too.** It
    /// said writing them is a use-after-free because the decoder sits behind a non-owning
    /// pointer the render loop can destroy. Measured, that is not what happens: the render
    /// thread reads that decoder and never destroys it, every counter behind the pointer is
    /// an atomic, and all three teardown paths repoint or null the pointer before the loop
    /// frees the chain. The real hazard was a *second host thread* -- a telemetry poll
    /// against a clip install -- and a lock closes that, not a refusal.
    ///
    /// `reset_stage_maxima` clears the same decoder mid-flight and is allowed to, because
    /// its caller measures the window afterwards. Do not read the two as inconsistent: the
    /// difference is what the number is for.
    pub fn reset_telemetry(&self, mask: i32) -> Result<()> {
        if mask == 0 {
            return Err(Error::invalid(
                "telemetry reset mask is 0, which is not a way of saying everything: pass \
                 TelemetryReset::ALL. Zero means this engine resets nothing, and a host that \
                 meant all and a host that computed none would be indistinguishable",
            ));
        }
        let unknown = mask & !crate::sf_engine::sys::telemetry_reset::KNOWN;
        if unknown != 0 {
            return Err(Error::invalid(format!(
                "telemetry reset mask {mask} names bits this build does not know \
                 (0x{unknown:x}). Refused rather than partly honoured: clearing the rest \
                 and reporting success would give back a window that looks clean while the \
                 counter being asked about still carries the fault"
            )));
        }
        self.check(unsafe {
            crate::sf_engine::sys::sf_engine_reset_telemetry(self.handle.as_ptr(), mask)
        })
    }

    pub fn set_video_planes(&self, planes: &[VideoPlane]) -> Result<()> {
        if planes.is_empty() {
            return Err(Error::invalid(
                "zero video planes is not a way of saying one: a host that computed \
                 zero by mistake and a host that meant one picture are indistinguishable \
                 from here, and the mistake shows up as 'the second video did not appear'",
            ));
        }
        if planes.len() as i32 > crate::sf_engine::sys::SF_MAX_VIDEO_PLANES {
            return Err(Error::invalid(format!(
                "{} video planes is over the ceiling of {}: every plane is a decoder \
                 running inside a 40 ms frame, and two already measure 16 ms of it",
                planes.len(),
                sys::SF_MAX_VIDEO_PLANES
            )));
        }
        let raw: Vec<crate::sf_engine::sys::SfVideoPlane> =
            planes.iter().map(|p| p.to_raw()).collect();
        let rc = unsafe {
            crate::sf_engine::sys::sf_engine_set_video_planes(
                self.handle.as_ptr(),
                raw.as_ptr(),
                raw.len() as i32,
            )
        };
        self.check(rc)
    }

    /// The draw order currently configured, one node per line.
    ///
    /// Video planes appear as `v1`, `v2`, ... with their geometry, which is the point:
    /// a host can set a track's position and read back what the engine made of it, and
    /// two planes are countable rather than both labelled `(video)`.
    ///
    /// Sizes the buffer from the engine's own answer rather than guessing, so a plan
    /// that grows does not silently truncate — truncation happens at a line boundary
    /// precisely so that a half-printed node cannot read as a node that is missing.
    pub fn plan(&self) -> Result<String> {
        let mut needed: i32 = 0;
        // First call: `out` is non-null but `cap` is 0, which the engine treats as "tell
        // me the size". Passing a real pointer matters only because the engine checks
        // for null before it writes, and a null here would be indistinguishable from a
        // bug in this function.
        let mut probe = [0u8; 1];
        unsafe {
            crate::sf_engine::sys::sf_engine_get_plan(
                self.handle.as_ptr(),
                probe.as_mut_ptr() as *mut core::ffi::c_char,
                0,
                &mut needed,
            )
        };
        if needed <= 1 {
            return Ok(String::new());
        }
        let mut buf = vec![0u8; needed as usize];
        let rc = unsafe {
            crate::sf_engine::sys::sf_engine_get_plan(
                self.handle.as_ptr(),
                buf.as_mut_ptr() as *mut core::ffi::c_char,
                needed,
                core::ptr::null_mut(),
            )
        };
        if rc != crate::sf_engine::sys::SF_OK {
            return Err(Error {
                status: rc,
                detail: self.last_error(),
            });
        }
        let end = buf.iter().position(|&b| b == 0).unwrap_or(buf.len());
        buf.truncate(end);
        // Lossy rather than `from_utf8` and an error: a plan is diagnostic text, and a
        // host that cannot show the node names is the case where it matters least.
        Ok(String::from_utf8_lossy(&buf).into_owned())
    }

    fn publish(
        &self,
        layers: &[Layer],
        video_opacity_milli: Option<i32>,
        grade: Option<Grade>,
    ) -> Result<()> {
        // One clone per layer, and `Layer` lost its `Copy` at v12 because `art_segment` is an
        // `Option<String>`. That is a copy of a name, not of pixels: the pixels stay in
        // the segment they were already in, which is the entire reason this field is a
        // name.
        let raw: Vec<sys::SfLayerCommand> = layers.iter().map(|l| l.to_raw()).collect();
        let ptr = if raw.is_empty() {
            std::ptr::null()
        } else {
            raw.as_ptr()
        };
        let rc = match (video_opacity_milli, grade) {
            (Some(op), Some(g)) => {
                let g = g.to_raw();
                unsafe {
                    sys::sf_engine_set_stack(self.handle.as_ptr(), ptr, raw.len() as i32, op, &g)
                }
            }
            _ => unsafe { sys::sf_engine_set_layers(self.handle.as_ptr(), ptr, raw.len() as i32) },
        };
        self.check(rc)
    }

    /// Read telemetry while the engine keeps running.
    ///
    /// The counters may straddle two moments -- a frame can be counted as submitted
    /// before it is counted as rendered, so `submitted == rendered` is not
    /// guaranteed here. For a consistent snapshot use [`Engine::telemetry_and_stop`],
    /// which stops first.
    pub fn telemetry(&self) -> Result<Telemetry> {
        self.read_telemetry(sys::SF_TELEMETRY_LIVE)
    }

    /// Read telemetry, **stopping the engine first** so every counter describes one
    /// moment.
    ///
    /// This is what to use before showing a summary, a report, or anything else that
    /// will be read by a person. It leaves the engine stopped; call
    /// [`Engine::start`] to resume. The side effect is in the name because a
    /// function called `telemetry` that quietly stops a running engine is a trap
    /// waiting for the second caller.
    pub fn telemetry_and_stop(&self) -> Result<Telemetry> {
        self.read_telemetry(sys::SF_TELEMETRY_STOP_FIRST)
    }

    /// Zero the per-stage maxima, so one event's cost can be attributed to that event.
    ///
    /// This is what turns "the slowest call in the run was 273 ms" into "the slowest
    /// call since I pressed Play was 273 ms, and it was in this stage". Without it the
    /// pre-roll and the codec spin-up sit in the same window as the seek being
    /// measured, and a 16 ms seek gets reported as 110 ms -- a number that is true of
    /// the run and useless for the question.
    ///
    /// Only the breakdown is cleared. The run totals describe the whole run and stay
    /// true whatever the host does next, so a report read at the end of a show is
    /// unaffected by anything done during it.
    pub fn reset_stage_maxima(&self) -> Result<()> {
        self.check(unsafe { sys::sf_engine_reset_stage_maxima(self.handle.as_ptr()) })
    }

    fn read_telemetry(&self, mode: i32) -> Result<Telemetry> {
        let mut raw: sys::SfEngineTelemetry = unsafe { std::mem::zeroed() };
        self.check(unsafe { sys::sf_engine_get_telemetry(self.handle.as_ptr(), &mut raw, mode) })?;
        Ok(Telemetry::from_raw(raw))
    }

    /// The engine's explanation of the last failure, if it has one.
    pub fn last_error(&self) -> String {
        read_error(self.handle.as_ptr())
    }

    /// The linked library's build identity. Worth showing in a bug report, because
    /// "it looked wrong" is not reproducible without knowing which build produced it.
    pub fn build_id() -> String {
        let p = unsafe { sys::sf_engine_build_id() };
        if p.is_null() {
            return "unknown".into();
        }
        unsafe { CStr::from_ptr(p) }.to_string_lossy().into_owned()
    }

    fn check(&self, rc: i32) -> Result<()> {
        if rc == sys::SF_OK {
            Ok(())
        } else {
            Err(Error::from_status(rc, self.last_error()))
        }
    }
}

impl Drop for Engine {
    /// Stop, then release. In that order, and with no error handling, because a
    /// destructor cannot report one and because the C side already treats stopping a
    /// stopped engine as success.
    ///
    /// Destroying a running engine is a legal call and this is the proof: the
    /// render thread is stopped and joined before anything it points at is
    /// released.
    fn drop(&mut self) {
        unsafe {
            sys::sf_engine_stop(self.handle.as_ptr());
            sys::sf_engine_destroy(self.handle.as_ptr());
        }
    }
}

/// Pull the message out of the engine's fixed buffer. The whole buffer comes back
/// defined, so a caller can print or hash it without wondering about the bytes past
/// the terminator.
fn read_error(handle: *mut c_void) -> String {
    // No null check. A null handle is meaningful to the engine -- it means "the
    // reason the last create on this thread failed" -- and returning early here is
    // what silently dropped the explanation for every create-time refusal.
    //
    // Sized from the ABI's published constant rather than a number of its own. It was
    // 256 here against an engine slot of 192, which looked careful and was not: the
    // DeckLink-open refusal is longer than both, so the Rust host cut it off at 192
    // while believing it had 64 bytes of headroom, and the message ended at "a card
    // has" -- losing the frame count, the size and the runway, which are the three
    // things in it that answer the question.
    let mut buf = [0i8; sys::SF_ENGINE_ERROR_BYTES];
    let needed =
        unsafe { sys::sf_engine_get_last_error(handle, buf.as_mut_ptr(), buf.len() as i32) };
    let bytes: Vec<u8> = buf
        .iter()
        .map(|&c| c as u8)
        .take_while(|&b| b != 0)
        .collect();
    let text = String::from_utf8_lossy(&bytes).into_owned();
    if needed as usize > buf.len() && !text.is_empty() {
        // Say so rather than letting a caller believe it read the whole thing.
        return format!("{text} (truncated, {needed} bytes)");
    }
    text
}

#[cfg(test)]
mod tests {
    use super::{LiftGammaGain, WheelVector};

    /// **A wheel is not decoration: its position becomes the struct the engine applies.**
    ///
    /// # Why this test exists
    ///
    /// The chain from the panel to the picture has three links, and the end-to-end pixel test
    /// only ever proves the last one. This covers the middle: that a wheel at a given position
    /// produces the per-channel values the ABI is about to be sent.
    ///
    /// Nothing in the type system says a mapping is correct. `LiftGammaGain::default()` for a
    /// wheel somebody has dragged to the rim, wired to a real engine, produces a picture that is
    /// correct and completely ungraded — and every test short of this one passes.
    ///
    /// The claims checked, in order:
    ///
    ///   - a wheel nobody touched is identity, so the default costs nothing;
    ///   - each wheel writes **its own parameter** and no other, which is the reason there are
    ///     three wheels rather than one;
    ///   - the hue direction is the right way round — warm raises R and lowers B;
    ///   - magenta is half red and half blue, because that is what it is;
    ///   - gamma can never reach zero, where the engine would clamp it behind the operator's
    ///     back.
    #[test]
    fn a_wheel_becomes_the_values_the_engine_will_apply() {
        // ── A wheel nobody touched is identity. ──
        let neutral = LiftGammaGain::from_wheels(
            &WheelVector::neutral(),
            &WheelVector::neutral(),
            &WheelVector::neutral(),
            1.0,
        );
        assert_eq!(neutral, LiftGammaGain::default());
        assert!(
            neutral.identity(),
            "an untouched panel must cost the engine nothing"
        );

        // ── The gain wheel, pushed to the warm rim. ──
        let warm = WheelVector {
            x: 1.0,
            y: 0.0,
            radius: 1.0,
        };
        let lgg = LiftGammaGain::from_wheels(
            &WheelVector::neutral(),
            &WheelVector::neutral(),
            &warm,
            1.0,
        );
        // B, G, R. Warm is +x, so R up and B down and G untouched.
        assert!(
            lgg.gain[2] > 1.0,
            "a warm gain wheel must raise red, got {:#?}",
            lgg.gain
        );
        assert!(
            lgg.gain[0] < 1.0,
            "a warm gain wheel must lower blue, got {:#?}",
            lgg.gain
        );
        assert_eq!(
            lgg.gain[1], 1.0,
            "a pure hue push must leave the third channel alone"
        );

        // ── Each wheel writes its own parameter, and only its own. ──
        // This is the claim that keeps three wheels worth having. If the lift wheel also wrote
        // gain, the two would collapse into one control wearing three names.
        let lift_only = LiftGammaGain::from_wheels(
            &WheelVector {
                x: 0.5,
                y: 0.0,
                radius: 0.8,
            },
            &WheelVector::neutral(),
            &WheelVector::neutral(),
            1.0,
        );
        assert!(
            lift_only.lift.iter().any(|v| *v != 0.0),
            "the lift wheel must write lift"
        );
        assert_eq!(
            lift_only.gamma, [1.0; 3],
            "the lift wheel must not write gamma"
        );
        assert_eq!(
            lift_only.gain, [1.0; 3],
            "the lift wheel must not write gain"
        );

        let gamma_only = LiftGammaGain::from_wheels(
            &WheelVector::neutral(),
            &WheelVector {
                x: 0.5,
                y: 0.0,
                radius: 0.8,
            },
            &WheelVector::neutral(),
            1.0,
        );
        assert_eq!(
            gamma_only.lift, [0.0; 3],
            "the gamma wheel must not write lift"
        );
        assert!(
            gamma_only.gamma.iter().any(|v| *v != 1.0),
            "the gamma wheel must write gamma"
        );
        assert_eq!(
            gamma_only.gain, [1.0; 3],
            "the gamma wheel must not write gain"
        );

        // ── Magenta is half red and half blue, because there is no magenta channel. ──
        // A wheel has three spokes it can push: warm, cool, and the line between green and
        // magenta. If magenta were sent to green the operator's green/magenta axis would move
        // the opposite way, which is the kind of thing nobody reports and everybody notices.
        let magenta = LiftGammaGain::from_wheels(
            &WheelVector::neutral(),
            &WheelVector::neutral(),
            &WheelVector {
                x: 0.0,
                y: 1.0,
                radius: 1.0,
            },
            1.0,
        );
        assert!(
            magenta.gain[0] > 1.0 && magenta.gain[2] > 1.0,
            "magenta must raise both red and blue, got {:#?}",
            magenta.gain
        );
        assert!(
            magenta.gain[1] < 1.0,
            "magenta must lower green, got {:#?}",
            magenta.gain
        );

        // ── Gamma cannot reach zero. ──
        // The engine clamps gamma at 0.01 and this clamps at 0.05, so the value the operator is
        // shown is the value the engine will use. Without the clamp here the panel would display
        // a number the engine silently ignores.
        for r in [0.0f32, 0.25, 0.5, 0.75, 1.0] {
            for angle in 0..8 {
                let (x, y) = (
                    (angle as f32 / 8.0 * std::f32::consts::TAU).cos(),
                    (angle as f32 / 8.0 * std::f32::consts::TAU).sin(),
                );
                let lgg = LiftGammaGain::from_wheels(
                    &WheelVector::neutral(),
                    &WheelVector { x, y, radius: r },
                    &WheelVector::neutral(),
                    1.0,
                );
                for (c, g) in lgg.gamma.iter().enumerate() {
                    assert!(
                        *g >= 0.05 && g.is_finite(),
                        "gamma[{c}] = {g} at radius {r}, angle {angle}: the wheel must not be able \
                         to produce a gamma the engine will clamp"
                    );
                }
                for v in lgg.lift.iter().chain(lgg.gain.iter()) {
                    assert!(
                        v.is_finite(),
                        "a wheel at radius {r}, angle {angle} produced {v}"
                    );
                }
            }
        }
    }

    /// Every wheel position a panel can produce maps to a struct the engine will accept.
    ///
    /// The assertion above checks the *interesting* positions. This one walks the whole unit disc
    /// at a resolution finer than any pointer, because the failure it is looking for is not a
    /// wrong answer at a named angle — it is a NaN at some angle nobody happened to test, which
    /// reaches the engine as a NaN and comes back as a black picture.
    #[test]
    fn no_wheel_position_produces_a_value_the_engine_would_refuse() {
        for iy in -40i32..=40 {
            for ix in -40i32..=40 {
                let (x, y) = (ix as f32 / 40.0, iy as f32 / 40.0);
                let radius = (x * x + y * y).sqrt();
                if radius > 1.0 {
                    continue;
                }
                for &(lx, ly, lr) in &[(x, y, radius)] {
                    let lgg = LiftGammaGain::from_wheels(
                        &WheelVector {
                            x: lx,
                            y: ly,
                            radius: lr,
                        },
                        &WheelVector {
                            x: -lx,
                            y: -ly,
                            radius: lr,
                        },
                        &WheelVector {
                            x: ly,
                            y: -lx,
                            radius: lr,
                        },
                        1.0,
                    );
                    for v in lgg
                        .lift
                        .iter()
                        .chain(lgg.gamma.iter())
                        .chain(lgg.gain.iter())
                    {
                        assert!(v.is_finite(), "NaN or inf from a wheel at ({lx}, {ly})");
                    }
                }
            }
        }
    }
}
