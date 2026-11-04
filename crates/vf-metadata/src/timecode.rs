//! SMPTE 12M Timecode calculations supporting standard broadcast framerates.
//! Handles drop-frame (;) and non-drop-frame (:) formats.

use serde::{Deserialize, Serialize};
use std::fmt;

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct Timecode {
    pub hours: u32,
    pub minutes: u32,
    pub seconds: u32,
    pub frames: u32,
    pub fps: f64,
    pub is_drop_frame: bool,
}

impl Timecode {
    /// Checks if a framerate requires drop-frame timecode (e.g. 29.97 or 59.94 fps)
    pub fn is_drop_frame_rate(fps: f64) -> bool {
        (fps - 29.97).abs() < 0.01 || (fps - 59.94).abs() < 0.02
    }

    /// Creates a Timecode from total frames at a given framerate
    pub fn from_frames(total_frames: i64, fps: f64) -> Self {
        let safe_fps = if fps > 0.0 { fps } else { 25.0 };
        let is_df = Self::is_drop_frame_rate(safe_fps);
        let frames_non_neg = total_frames.max(0);

        if is_df {
            Self::from_frames_drop_frame(frames_non_neg, safe_fps)
        } else {
            Self::from_frames_non_drop(frames_non_neg, safe_fps)
        }
    }

    fn from_frames_non_drop(total_frames: i64, fps: f64) -> Self {
        let nominal_fps = fps.round() as i64;
        let nominal_fps = if nominal_fps > 0 { nominal_fps } else { 25 };

        let f = (total_frames % nominal_fps) as u32;
        let total_seconds = total_frames / nominal_fps;
        let s = (total_seconds % 60) as u32;
        let m = ((total_seconds / 60) % 60) as u32;
        let h = (total_seconds / 3600) as u32;

        Self {
            hours: h,
            minutes: m,
            seconds: s,
            frames: f,
            fps,
            is_drop_frame: false,
        }
    }

    fn from_frames_drop_frame(total_frames: i64, fps: f64) -> Self {
        let is_5994 = (fps - 59.94).abs() < 0.02;
        let drop_frames = if is_5994 { 4 } else { 2 };
        let frames_per_10min = if is_5994 { 35964 } else { 17982 };
        let frames_per_min = if is_5994 { 3596 } else { 1798 };
        let nominal_fps = if is_5994 { 60 } else { 30 };

        let d = total_frames / frames_per_10min;
        let m = total_frames % frames_per_10min;

        let adjusted_frames = if m > drop_frames {
            total_frames
                + (drop_frames * 9 * d)
                + drop_frames * ((m - drop_frames) / frames_per_min)
        } else {
            total_frames + (drop_frames * 9 * d)
        };

        let f = (adjusted_frames % nominal_fps) as u32;
        let total_seconds = adjusted_frames / nominal_fps;
        let s = (total_seconds % 60) as u32;
        let mins = ((total_seconds / 60) % 60) as u32;
        let h = (total_seconds / 3600) as u32;

        Self {
            hours: h,
            minutes: mins,
            seconds: s,
            frames: f,
            fps,
            is_drop_frame: true,
        }
    }

    /// Converts milliseconds to a Timecode instance
    pub fn from_ms(time_ms: f64, fps: f64) -> Self {
        let safe_fps = if fps > 0.0 { fps } else { 25.0 };
        let total_frames = ((time_ms / 1000.0) * safe_fps).round() as i64;
        Self::from_frames(total_frames, safe_fps)
    }

    /// Converts Timecode to total frames
    pub fn to_frames(&self) -> i64 {
        let nominal_fps = self.fps.round() as i64;
        let nominal_fps = if nominal_fps > 0 { nominal_fps } else { 25 };

        if self.is_drop_frame {
            let is_5994 = (self.fps - 59.94).abs() < 0.02;
            let drop_frames = if is_5994 { 4 } else { 2 };
            let total_minutes = (self.hours as i64 * 60) + self.minutes as i64;
            let total_frames =
                ((self.hours as i64 * 3600) + (self.minutes as i64 * 60) + self.seconds as i64)
                    * nominal_fps
                    + self.frames as i64;
            total_frames - (drop_frames * (total_minutes - (total_minutes / 10)))
        } else {
            ((self.hours as i64 * 3600) + (self.minutes as i64 * 60) + self.seconds as i64)
                * nominal_fps
                + self.frames as i64
        }
    }

    /// Converts Timecode to milliseconds
    pub fn to_ms(&self) -> f64 {
        let safe_fps = if self.fps > 0.0 { self.fps } else { 25.0 };
        (self.to_frames() as f64 / safe_fps) * 1000.0
    }

    /// Parses a standard string such as "01:00:00:00" or "01:00:00;00"
    pub fn parse(s: &str, fps: f64) -> Result<Self, String> {
        let is_df = s.contains(';');
        let parts: Vec<&str> = s.split([':', ';']).collect();
        if parts.len() != 4 {
            return Err(format!(
                "Invalid timecode format (expected HH:MM:SS:FF or HH:MM:SS;FF): {}",
                s
            ));
        }

        let h: u32 = parts[0]
            .parse()
            .map_err(|e| format!("Invalid hours: {}", e))?;
        let m: u32 = parts[1]
            .parse()
            .map_err(|e| format!("Invalid minutes: {}", e))?;
        let sec: u32 = parts[2]
            .parse()
            .map_err(|e| format!("Invalid seconds: {}", e))?;
        let f: u32 = parts[3]
            .parse()
            .map_err(|e| format!("Invalid frames: {}", e))?;

        Ok(Self {
            hours: h,
            minutes: m,
            seconds: sec,
            frames: f,
            fps,
            is_drop_frame: is_df,
        })
    }
}

impl fmt::Display for Timecode {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let sep = if self.is_drop_frame { ';' } else { ':' };
        write!(
            f,
            "{:02}:{:02}:{:02}{}{:02}",
            self.hours, self.minutes, self.seconds, sep, self.frames
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_non_drop_frame_25fps() {
        let tc = Timecode::from_frames(25, 25.0);
        assert_eq!(tc.to_string(), "00:00:01:00");
        assert_eq!(tc.to_frames(), 25);

        let tc2 = Timecode::from_frames(25 * 3600 + 25 * 60 + 25 + 12, 25.0);
        assert_eq!(tc2.to_string(), "01:01:01:12");
        assert_eq!(tc2.to_frames(), 25 * 3600 + 25 * 60 + 25 + 12);
    }

    #[test]
    fn test_parse_roundtrip() {
        let tc_str = "01:23:45:18";
        let parsed = Timecode::parse(tc_str, 25.0).expect("Should parse");
        assert_eq!(parsed.to_string(), tc_str);
        assert_eq!(parsed.hours, 1);
        assert_eq!(parsed.minutes, 23);
        assert_eq!(parsed.seconds, 45);
        assert_eq!(parsed.frames, 18);
        assert!(!parsed.is_drop_frame);
    }

    #[test]
    fn test_drop_frame_2997() {
        let tc = Timecode::parse("01:00:00;00", 29.97).expect("Should parse drop frame");
        assert!(tc.is_drop_frame);
        assert_eq!(tc.to_string(), "01:00:00;00");
    }
}
