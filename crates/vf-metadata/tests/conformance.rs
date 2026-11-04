//! The sister-app contract, checked against a document LoaderFlow actually writes.
//!
//! **A schema that only reads the schema's own fixtures is a schema that proves nothing.**
//! The fixture here is a trimmed copy of a real project (`metadata.json`, four clips and four
//! timeline entries) chosen for the fields that have broken a reader before:
//!
//! * `rating` is a number on some records and a string on others, and `null` on graphics;
//! * a 60 fps clip sits in a 25 fps timeline;
//! * a graphics entry has no `videoPath` at all;
//! * `timeline_sequence` is the key, not `timeline`.
//!
//! The same fixture and the same assertions live in LoaderFlow's copy of this crate. If the
//! two copies ever disagree about the file they share, one of these tests goes red.

use vf_metadata::schema::{FlowProject, Rating};

fn fixture_text() -> String {
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join("fixtures")
        .join("loaderflow_metadata.json");
    std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("read {}: {e}", path.display()))
}

fn fixture() -> FlowProject {
    FlowProject::from_json_str(&fixture_text())
        .unwrap_or_else(|e| panic!("the schema cannot read the loader's document: {e}"))
}

#[test]
fn the_shared_schema_reads_a_loaderflow_project() {
    let project = fixture();

    assert_eq!(project.title, "LoaderFlow Project");
    assert_eq!(project.last_edited_by, "SpeedFlow NLE");
    assert_eq!(project.project_metadata.project_title, "Percobaan Linux");
    assert_eq!(project.project_metadata.project_prefix, "PL");
    assert!(project.project_metadata.include_cover);
    assert_eq!(
        project.project_metadata.report_covers.daily,
        "/Volumes/transit/TEst/PL_Percobaan_Linux/stills/PL_JAYAPURA/PL_Scene_2/DJI_0526_Proxy_Thumb.jpg"
    );

    assert_eq!(project.clips.len(), 4, "four clips were written");
    assert_eq!(
        project.clips[0].rating.as_number(),
        Some(5.0),
        "a numeric rating is a rating, not a parse error"
    );
    assert_eq!(project.clips[0].rating.as_text().as_deref(), Some("5"));
    assert_eq!(project.clips[1].rating, "OK");
    assert_eq!(project.clips[3].rating, "NG");
    assert_eq!(project.clips[3].fps, 24.0);
    assert_eq!(project.clips[1].resolution, "AUDIO");

    assert_eq!(project.timeline_sequence.len(), 4);
    let leader = &project.timeline_sequence[0];
    assert_eq!(leader.track, "V1");
    assert_eq!(leader.sourceIn, 0.0);
    assert_eq!(leader.sourceOut, 18000.0);
    assert_eq!(leader.fps, 25.0);
    assert_eq!(leader.rating.as_number(), Some(5.0));

    // A graphics entry: no media path, no rating, and a source range that is a duration.
    let graphics = &project.timeline_sequence[1];
    assert_eq!(graphics.track, "G1");
    assert_eq!(graphics.videoPath, "");
    assert!(graphics.rating.is_null());
    assert_eq!(graphics.sourceOut, 73_691.682_310_646_72);

    // A 24 fps source in a 25 fps timeline.
    let arri = &project.timeline_sequence[2];
    assert_eq!(arri.track, "A3");
    assert_eq!(arri.fps, 24.0);
    assert!(arri.rating.is_null());

    // And the mixed-rate case that put one clip at 2.4x its position when read at its own
    // rate: the schema carries the clip's rate and the millisecond positions as written.
    let sixty = &project.timeline_sequence[3];
    assert_eq!(sixty.fps, 60.0);
    assert_eq!(sixty.sourceIn, 6917.0);
    assert_eq!(sixty.sourceOut, 17200.0);
    assert_eq!(sixty.timelineStart, 297_337.559_710_372_7);
    assert_eq!(sixty.rating, "OK");
    assert_eq!(sixty.transform.scale, 1.0);
    assert_eq!(sixty.transform.opacity, 1.0);
    assert!(sixty.id.is_number(), "the timeline's id is a number");
}

#[test]
fn the_timeline_key_is_the_one_loaderflow_writes() {
    let raw: serde_json::Value = serde_json::from_str(&fixture_text()).unwrap();
    assert!(
        raw.get("timeline_sequence").is_some(),
        "the fixture has to be the shape the loader writes"
    );
    assert!(
        raw.get("timeline").is_none(),
        "the fixture must not hide a stale key behind the alias"
    );

    let written = fixture().to_json_string_pretty().unwrap();
    assert!(
        written.contains("\"timeline_sequence\""),
        "a document written from the schema uses the current key"
    );

    // The loader's older fixture used `timeline`; the alias is how it still reads.
    let legacy = r#"{"project_metadata":{"project_title":"old"},"clips":[],"timeline":[]}"#;
    let old = FlowProject::from_json_str(legacy).expect("the alias still reads the old key");
    assert!(old.timeline_sequence.is_empty());
    assert_eq!(old.project_metadata.project_title, "old");
}

#[test]
fn a_rating_is_a_number_or_a_label_and_both_are_honest() {
    assert_eq!(Rating::Number(5.0).as_text().as_deref(), Some("5"));
    assert_eq!(Rating::Number(4.5).as_text().as_deref(), Some("4.5"));
    assert_eq!(Rating::Number(5.0).as_number(), Some(5.0));
    assert_eq!(Rating::Text("OK".into()).as_text().as_deref(), Some("OK"));
    assert_eq!(Rating::Text("OK".into()), "OK");
    assert!(Rating::Null.is_null(), "null is null");
    assert_eq!(Rating::Null.as_text(), None);
    assert_eq!(Rating::Null.as_number(), None);
    assert_eq!(Rating::default(), Rating::Null);
}

/// **Serializing this struct is not how you save a LoaderFlow project.**
///
/// Serde ignores the keys the struct does not name, so a parse/serialize round trip deletes
/// them. This test states the limitation rather than leaving it to be discovered by an
/// operator whose project lost its notes. If the day comes that one app must write the other's
/// document, this test is the one that has to change first -- together with a merge policy,
/// not just a wider struct.
#[test]
fn the_read_view_is_not_a_lossless_save() {
    let project = fixture();
    let written = project.to_json_string_pretty().unwrap();
    let back: serde_json::Value = serde_json::from_str(&written).unwrap();

    assert!(
        back["clips"][0].get("metadata").is_none(),
        "unknown clip keys are dropped, which is why this is a read view"
    );
    assert!(
        back["clips"][0].get("_episode").is_none(),
        "underscore-prefixed loader keys are dropped too"
    );
    assert!(
        back["timeline_sequence"][3].get("mediaId").is_none(),
        "timeline keys the schema does not model are dropped"
    );

    // What the schema does model survives, including the numeric rating.
    assert_eq!(back["timeline_sequence"][3]["fps"], 60.0);
    assert_eq!(back["timeline_sequence"][3]["rating"], "OK");
    assert_eq!(back["clips"][0]["rating"], 5.0);
}
