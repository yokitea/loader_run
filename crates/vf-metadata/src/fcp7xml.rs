//! Final Cut Pro 7 XML (xmeml v4/v5) Generator.
//! Industry standard conform interchange for DaVinci Resolve, Adobe Premiere Pro, and Autodesk Flame.

use crate::schema::TimelineClip;
use crate::timecode::Timecode;

pub struct Fcp7XmlOptions {
    pub sequence_name: String,
    pub fps: f64,
    pub width: u32,
    pub height: u32,
    pub start_record_tc: String,
}

impl Default for Fcp7XmlOptions {
    fn default() -> Self {
        Self {
            sequence_name: "SpeedFlow_Sequence".to_string(),
            fps: 25.0,
            width: 1920,
            height: 1080,
            start_record_tc: "01:00:00:00".to_string(),
        }
    }
}

pub fn generate_fcp7_xml(clips: &[TimelineClip], opts: &Fcp7XmlOptions) -> String {
    let safe_fps = if opts.fps > 0.0 { opts.fps } else { 25.0 };
    let rounded_fps = safe_fps.round() as i64;
    let is_ntsc = (safe_fps - 23.976).abs() < 0.05
        || (safe_fps - 29.97).abs() < 0.05
        || (safe_fps - 59.94).abs() < 0.05;

    let start_tc = Timecode::parse(&opts.start_record_tc, safe_fps)
        .unwrap_or_else(|_| Timecode::from_frames(rounded_fps * 3600, safe_fps));
    let start_offset_frames = start_tc.to_frames();

    let mut total_duration_frames: i64 = 0;
    for c in clips {
        let end_f = ((c.timelineEnd / 1000.0) * safe_fps).round() as i64;
        if end_f > total_duration_frames {
            total_duration_frames = end_f;
        }
    }

    let mut xml = String::new();
    xml.push_str("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n");
    xml.push_str("<!DOCTYPE xmeml>\n");
    xml.push_str("<xmeml version=\"4\">\n");
    xml.push_str("  <sequence id=\"sequence-1\">\n");
    xml.push_str(&format!(
        "    <name>{}</name>\n",
        escape_xml(&opts.sequence_name)
    ));
    xml.push_str(&format!(
        "    <duration>{}</duration>\n",
        total_duration_frames
    ));
    xml.push_str("    <rate>\n");
    xml.push_str(&format!("      <timebase>{}</timebase>\n", rounded_fps));
    xml.push_str(&format!(
        "      <ntsc>{}</ntsc>\n",
        if is_ntsc { "TRUE" } else { "FALSE" }
    ));
    xml.push_str("    </rate>\n");
    xml.push_str("    <media>\n");
    xml.push_str("      <video>\n");
    xml.push_str("        <format>\n");
    xml.push_str("          <samplecharacteristics>\n");
    xml.push_str(&format!("            <width>{}</width>\n", opts.width));
    xml.push_str(&format!("            <height>{}</height>\n", opts.height));
    xml.push_str("            <pixelaspectratio>square</pixelaspectratio>\n");
    xml.push_str("          </samplecharacteristics>\n");
    xml.push_str("        </format>\n");

    // V1 Track
    xml.push_str("        <track>\n");
    for (clip_idx, clip) in (1..).zip(
        clips
            .iter()
            .filter(|c| c.track == "V1" || c.track.is_empty()),
    ) {
        let src_in = ((clip.sourceIn / 1000.0) * safe_fps).round() as i64;
        let src_out = ((clip.sourceOut / 1000.0) * safe_fps).round() as i64;
        let rec_start = ((clip.timelineStart / 1000.0) * safe_fps).round() as i64;
        let rec_end = ((clip.timelineEnd / 1000.0) * safe_fps).round() as i64;

        xml.push_str(&format!(
            "          <clipitem id=\"clipitem-{}\">\n",
            clip_idx
        ));
        xml.push_str(&format!(
            "            <name>{}</name>\n",
            escape_xml(&clip.name)
        ));
        xml.push_str(&format!(
            "            <duration>{}</duration>\n",
            (src_out - src_in).max(1)
        ));
        xml.push_str("            <rate>\n");
        xml.push_str(&format!(
            "              <timebase>{}</timebase>\n",
            rounded_fps
        ));
        xml.push_str(&format!(
            "              <ntsc>{}</ntsc>\n",
            if is_ntsc { "TRUE" } else { "FALSE" }
        ));
        xml.push_str("            </rate>\n");
        xml.push_str(&format!(
            "            <start>{}</start>\n",
            start_offset_frames + rec_start
        ));
        xml.push_str(&format!(
            "            <end>{}</end>\n",
            start_offset_frames + rec_end
        ));
        xml.push_str(&format!("            <in>{}</in>\n", src_in));
        xml.push_str(&format!("            <out>{}</out>\n", src_out));
        xml.push_str("            <file id=\"file-1\">\n");
        xml.push_str(&format!(
            "              <name>{}</name>\n",
            escape_xml(&clip.name)
        ));
        xml.push_str(&format!(
            "              <pathurl>{}</pathurl>\n",
            escape_xml(&clip.videoPath)
        ));
        xml.push_str("            </file>\n");
        xml.push_str("          </clipitem>\n");
    }
    xml.push_str("        </track>\n");

    xml.push_str("      </video>\n");
    xml.push_str("    </media>\n");
    xml.push_str("  </sequence>\n");
    xml.push_str("</xmeml>\n");

    xml
}

fn escape_xml(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&apos;")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_fcp7_xml_generation() {
        let clips = vec![TimelineClip {
            name: "A001_C001.mov".to_string(),
            videoPath: "/Volumes/Media/A001_C001.mov".to_string(),
            sourceIn: 0.0,
            sourceOut: 5000.0,
            timelineStart: 0.0,
            timelineEnd: 5000.0,
            track: "V1".to_string(),
            ..Default::default()
        }];

        let opts = Fcp7XmlOptions::default();
        let xml = generate_fcp7_xml(&clips, &opts);
        assert!(xml.contains("<xmeml version=\"4\">"));
        assert!(xml.contains("<name>SpeedFlow_Sequence</name>"));
        assert!(xml.contains("<pathurl>/Volumes/Media/A001_C001.mov</pathurl>"));
    }
}
