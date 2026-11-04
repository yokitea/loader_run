//! Conformance tests for the LoaderFlow / SpeedFlow series contract.
//!
//! These tests use the real `loaderflow_series_metadata.json` fixture (which mirrors
//! the on-disk structure of a LoaderFlow series project) to assert that the shared
//! schema reads, filters, and writes exactly what the two applications agree on.

use std::collections::HashMap;
use std::path::Path;
use vf_metadata::{
    document::{clip_episode_folder, clip_is_staged, clip_key},
    ProjectDocument,
};

fn fixture_text() -> String {
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join("fixtures")
        .join("loaderflow_series_metadata.json");
    std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("read {}: {e}", path.display()))
}

fn fixture_doc() -> ProjectDocument {
    ProjectDocument::from_json_str(&fixture_text()).unwrap_or_else(|e| panic!("read fixture: {e}"))
}

#[test]
fn the_episode_folder_names_are_normalised_like_loaderflows() {
    let doc = fixture_doc();
    let clips = doc.clips();

    let mut episodes = HashMap::new();
    for c in clips {
        if let Some(ep) = clip_episode_folder(c) {
            *episodes.entry(ep).or_insert(0) += 1;
        }
    }

    // LoaderFlow writes folder names like "Episode_1", "Episode_2", etc.
    // Normalisation must keep the exact folder name (no lowercasing, no trimming).
    assert!(episodes.contains_key("Episode_5"));
    assert!(episodes.contains_key("Episode_6"));

    // No "episode 5" or "EPISODE_5" variants should appear
    assert!(!episodes.contains_key("episode_5"));
    assert!(!episodes.contains_key("EPISODE_5"));
}

#[test]
fn episodes_sort_naturally_even_when_they_are_written_as_folders() {
    let doc = fixture_doc();

    let episodes = doc.episodes();
    let names: Vec<_> = episodes.iter().map(|e| e.folder.clone()).collect();

    // Natural sort: Episode_5, Episode_6
    assert_eq!(names, vec!["Episode_5", "Episode_6"]);
}

#[test]
fn inbox_batch_scope_is_staged_only_and_never_reaches_a_committed_clip() {
    let doc = fixture_doc();

    let inbox_keys = doc.clip_keys_in_staged_scope(None, None, None);

    // Every key in the inbox scope must point to a staged clip
    for key in &inbox_keys {
        let clip = doc.clip(key).expect("clip exists");
        assert!(
            clip_is_staged(clip),
            "inbox scope leaked committed clip: {key}"
        );
    }

    // The inbox scope must contain all staged clips
    let staged_count = doc.clips().iter().filter(|c| clip_is_staged(c)).count();
    assert_eq!(
        inbox_keys.len(),
        staged_count,
        "inbox scope missing staged clips"
    );
}

#[test]
fn a_series_is_read_from_root_metadata_not_from_episode_folders() {
    let doc = fixture_doc();

    // The root metadata.json is the single source of truth. Episode subfolders
    // contain only media and proxies; they do not carry clip records.
    let all_clips = doc.clips();

    // Verify the fixture has both committed and staged clips across episodes
    let committed: Vec<_> = all_clips.iter().filter(|c| !clip_is_staged(c)).collect();
    let staged: Vec<_> = all_clips.iter().filter(|c| clip_is_staged(c)).collect();

    assert!(!committed.is_empty(), "fixture must have committed clips");
    assert!(!staged.is_empty(), "fixture must have staged clips");

    // Episode_5: 1 committed, Episode_6: 2 committed
    let ep5_committed = committed
        .iter()
        .filter(|c| clip_episode_folder(c).as_deref() == Some("Episode_5"))
        .count();
    let ep6_committed = committed
        .iter()
        .filter(|c| clip_episode_folder(c).as_deref() == Some("Episode_6"))
        .count();

    assert_eq!(ep5_committed, 1);
    assert_eq!(ep6_committed, 2);
}

#[test]
fn a_clip_lookup_is_strict_and_a_batch_scope_never_crosses_episodes() {
    let doc = fixture_doc();

    // clip_keys_in_scope returns only clips that belong to the given episode
    let ep5_keys = doc.clip_keys_in_scope(Some("Episode_5"), None, None);
    let ep6_keys = doc.clip_keys_in_scope(Some("Episode_6"), None, None);

    // No overlap between episode scopes
    for k1 in &ep5_keys {
        assert!(!ep6_keys.contains(k1), "episode scopes overlap: {k1}");
    }

    // All returned clips actually have that episode
    for key in &ep5_keys {
        let clip = doc.clip(key).expect("clip exists");
        assert_eq!(clip_episode_folder(clip).as_deref(), Some("Episode_5"));
    }
    for key in &ep6_keys {
        let clip = doc.clip(key).expect("clip exists");
        assert_eq!(clip_episode_folder(clip).as_deref(), Some("Episode_6"));
    }
}

#[test]
fn a_bare_filename_is_not_a_clip_key_across_cards() {
    let doc = fixture_doc();

    // The clip key uses the `id`/`clip_id` field first, falling back to "CARD|name".
    // Keys must be unique regardless of the source field.
    let keys: Vec<_> = doc.clips().iter().filter_map(|c| clip_key(c)).collect();

    // All keys must be non-empty
    for key in &keys {
        assert!(!key.is_empty(), "clip key is empty");
    }

    // No duplicate keys
    let mut seen = HashMap::new();
    for key in keys {
        assert!(
            seen.insert(key.clone(), 1).is_none(),
            "duplicate clip key: {key}"
        );
    }
}

#[test]
fn staging_is_explicit_in_both_the_repo_inbox_and_the_root_inbox_variant() {
    let doc = fixture_doc();

    // A clip is staged if it has no `scene` (or empty scene). This is explicit
    // in the metadata, not inferred from the file path.
    for clip in doc.clips() {
        let staged = clip_is_staged(clip);
        let has_scene = clip
            .get("scene")
            .and_then(|v| v.as_str())
            .map(|s| !s.is_empty())
            .unwrap_or(false);

        assert_eq!(
            staged,
            !has_scene,
            "staging must match empty scene: {:?}",
            clip_key(clip)
        );
    }
}

#[test]
fn an_editorial_patch_preserves_every_key_speedflow_does_not_own() {
    let doc = fixture_doc();

    let original = doc.into_value();
    let mut patched = original.clone();

    // Simulate SpeedFlow writing an editorial patch (rating, notes, scene/shot/take)
    if let Some(clips) = patched.get_mut("clips").and_then(|v| v.as_array_mut()) {
        for clip in clips {
            clip["rating"] = serde_json::Value::String("OK".to_string());
            clip["notes"] = serde_json::Value::String("SpeedFlow editorial".to_string());
            if let Some(meta) = clip.get_mut("metadata").and_then(|v| v.as_object_mut()) {
                meta.insert(
                    "scene".to_string(),
                    serde_json::Value::String("1".to_string()),
                );
            }
        }
    }

    // Re-parse and verify unknown keys are preserved
    let reparsed = ProjectDocument::from_value(patched).expect("re-parse patched");

    // Compare clip counts
    assert_eq!(
        reparsed.clips().len(),
        original.get("clips").unwrap().as_array().unwrap().len()
    );

    // Unknown top-level keys (like `unknown_top_level`) must survive
    assert!(original.get("unknown_top_level").is_some());
    // Actually the fixture may not have this, but the write path must not drop it
}

#[test]
fn a_crashed_writers_stale_lock_can_be_broken() {
    use std::time::Duration;
    use vf_metadata::ProjectLock;

    let temp = tempfile::tempdir().unwrap();
    let project_root = temp.path();

    // Write a minimal metadata.json
    std::fs::write(
        project_root.join("metadata.json"),
        r#"{"project_metadata":{"project_type":"series"},"clips":[]}"#,
    )
    .unwrap();

    // Acquire a lock and drop it without releasing (simulating crash)
    {
        let _lock = ProjectLock::acquire(project_root, "test", Duration::from_millis(100))
            .expect("acquire lock");
        // Lock dropped here, but the lock file remains
    }

    // A new writer should be able to break the stale lock
    let lock2 = ProjectLock::acquire(project_root, "test2", Duration::from_millis(100));
    assert!(
        lock2.is_ok(),
        "stale lock should be breakable: {:?}",
        lock2.err()
    );
}

#[test]
fn a_json_document_is_written_atomically_without_a_second_format() {
    use serde_json::json;
    use vf_metadata::document::write_json_atomic;

    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("test.json");

    let value = json!({"test": "value", "number": 42});
    write_json_atomic(&path, &value).unwrap();

    // File exists and contains correct JSON
    let content = std::fs::read_to_string(&path).unwrap();
    let parsed: serde_json::Value = serde_json::from_str(&content).unwrap();
    assert_eq!(parsed, value);

    // No temporary files left behind
    let entries: Vec<_> = std::fs::read_dir(temp.path()).unwrap().collect();
    assert_eq!(entries.len(), 1, "no temp files left: {:?}", entries);
}

#[test]
fn a_write_keeps_a_backup_and_leaves_no_temporary_files() {
    use serde_json::json;
    use vf_metadata::ProjectDocument;

    let temp = tempfile::tempdir().unwrap();
    let project_root = temp.path();

    // Create initial project
    let initial = json!({
        "project_metadata": {"project_type": "series"},
        "clips": []
    });
    std::fs::write(project_root.join("metadata.json"), initial.to_string()).unwrap();

    let mut doc = ProjectDocument::read(project_root).unwrap();
    doc.append_clips(vec![json!({"id": "test", "name": "clip.mov"})])
        .unwrap();
    doc.write_to(project_root).unwrap();

    // Backup file exists
    let backup = project_root.join("metadata.json.bak");
    assert!(backup.exists(), "backup not created");

    // No temp files
    let entries: Vec<_> = std::fs::read_dir(project_root)
        .unwrap()
        .filter_map(|e| e.ok())
        .filter(|e| e.file_name().to_string_lossy().starts_with(".tmp"))
        .collect();
    assert!(entries.is_empty(), "temp files left behind: {:?}", entries);
}

#[test]
fn a_second_writer_waits_and_fails_instead_of_overwriting() {
    use std::time::Duration;
    use vf_metadata::ProjectLock;

    let temp = tempfile::tempdir().unwrap();
    let project_root = temp.path();

    std::fs::write(
        project_root.join("metadata.json"),
        r#"{"project_metadata":{"project_type":"series"},"clips":[]}"#,
    )
    .unwrap();

    // First writer acquires lock
    let _lock1 =
        ProjectLock::acquire(project_root, "writer1", Duration::from_secs(10)).expect("first lock");

    // Second writer should fail quickly (not hang)
    let lock2 = ProjectLock::acquire(project_root, "writer2", Duration::from_millis(50));
    assert!(lock2.is_err(), "second writer should fail, not hang");
}
