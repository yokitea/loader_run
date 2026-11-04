//! CMX 3600 EDL Generator and Parser for broadcast and finishing interchange.
//! Compatible with DaVinci Resolve, Avid Media Composer, Adobe Premiere Pro, and Autodesk Flame.

use crate::schema::TimelineClip;
use crate::timecode::Timecode;

pub struct EdlExportOptions {
    pub title: String,
    pub fps: f64,
    pub start_record_tc: String,
    pub drop_frame: bool,
}

impl Default for EdlExportOptions {
    fn default() -> Self {
        Self {
            title: "FLOW_SEQUENCE".to_string(),
            fps: 25.0,
            start_record_tc: "01:00:00:00".to_string(),
            drop_frame: false,
        }
    }
}

pub fn generate_cmx3600_edl(clips: &[TimelineClip], opts: &EdlExportOptions) -> String {
    let mut out = String::new();
    let safe_fps = if opts.fps > 0.0 { opts.fps } else { 25.0 };
    let is_df = opts.drop_frame || Timecode::is_drop_frame_rate(safe_fps);

    out.push_str(&format!("TITLE: {}\n", opts.title.to_uppercase()));
    out.push_str(&format!(
        "FCM: {}\n\n",
        if is_df {
            "DROP FRAME"
        } else {
            "NON-DROP FRAME"
        }
    ));

    let start_rec = Timecode::parse(&opts.start_record_tc, safe_fps)
        .unwrap_or_else(|_| Timecode::from_frames(safe_fps.round() as i64 * 3600, safe_fps));
    let mut current_record_frames = start_rec.to_frames();

    // Filter to video tracks (V1, V2)
    let mut v_clips: Vec<&TimelineClip> = clips
        .iter()
        .filter(|c| c.track == "V1" || c.track == "V2" || c.track.is_empty())
        .collect();
    v_clips.sort_by(|a, b| {
        a.timelineStart
            .partial_cmp(&b.timelineStart)
            .unwrap_or(std::cmp::Ordering::Equal)
    });

    for (event_num, clip) in (1..).zip(v_clips) {
        let src_in_frames = ((clip.sourceIn / 1000.0) * safe_fps).round() as i64;
        let src_out_frames = ((clip.sourceOut / 1000.0) * safe_fps).round() as i64;
        let dur_frames = (src_out_frames - src_in_frames).max(1);

        let tc_src_in = Timecode::from_frames(src_in_frames, safe_fps);
        let tc_src_out = Timecode::from_frames(src_out_frames, safe_fps);

        let tc_rec_in = Timecode::from_frames(current_record_frames, safe_fps);
        let tc_rec_out = Timecode::from_frames(current_record_frames + dur_frames, safe_fps);

        let reel = extract_reel_name(&clip.name);

        // Line: 001  REELNAME V     C        00:00:00:00 00:00:05:00 01:00:00:00 01:00:05:00
        out.push_str(&format!(
            "{:03}  {:<8} V     C        {} {} {} {}\n",
            event_num, reel, tc_src_in, tc_src_out, tc_rec_in, tc_rec_out
        ));
        out.push_str(&format!("* FROM CLIP NAME: {}\n", clip.name));

        // Export ASC CDL comments if graded
        let cdl = &clip.cdl;
        let is_custom_cdl = cdl.slope != [1.0, 1.0, 1.0]
            || cdl.offset != [0.0, 0.0, 0.0]
            || cdl.power != [1.0, 1.0, 1.0]
            || cdl.saturation != 1.0;
        if is_custom_cdl {
            out.push_str(&format!(
                "* ASC_SOP ({:.4} {:.4} {:.4}) ({:.4} {:.4} {:.4}) ({:.4} {:.4} {:.4})\n",
                cdl.slope[0],
                cdl.slope[1],
                cdl.slope[2],
                cdl.offset[0],
                cdl.offset[1],
                cdl.offset[2],
                cdl.power[0],
                cdl.power[1],
                cdl.power[2]
            ));
            out.push_str(&format!("* ASC_SAT {:.4}\n", cdl.saturation));
        }

        out.push('\n');
        current_record_frames += dur_frames;
    }

    out
}

fn extract_reel_name(name: &str) -> String {
    let clean = name.trim();
    if clean.is_empty() {
        return "AX".to_string();
    }
    let base = clean.split('.').next().unwrap_or(clean);
    let reel: String = base.chars().take(8).collect();
    reel.to_uppercase()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_edl_generation() {
        let clips = vec![TimelineClip {
            name: "A001_C001_0904_RAW.mov".to_string(),
            sourceIn: 0.0,
            sourceOut: 5000.0, // 5 seconds = 125 frames at 25fps
            timelineStart: 0.0,
            timelineEnd: 5000.0,
            track: "V1".to_string(),
            ..Default::default()
        }];

        let opts = EdlExportOptions {
            title: "TEST_REEL".to_string(),
            fps: 25.0,
            start_record_tc: "01:00:00:00".to_string(),
            drop_frame: false,
        };

        let edl = generate_cmx3600_edl(&clips, &opts);
        assert!(edl.contains("TITLE: TEST_REEL"));
        assert!(edl.contains(
            "001  A001_C00 V     C        00:00:00:00 00:00:05:00 01:00:00:00 01:00:05:00"
        ));
        assert!(edl.contains("* FROM CLIP NAME: A001_C001_0904_RAW.mov"));
    }
}
