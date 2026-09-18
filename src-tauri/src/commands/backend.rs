//! Native Rust handlers for FastAPI endpoints that are fully ported off the
//! Python sidecar (slice 1 of the A.2 endpoint port). Each command mirrors the
//! exact JSON shape of its HTTP counterpart so the frontend can switch
//! transport without touching any rendering logic.

#[tauri::command]
pub fn color_get_formats() -> Result<serde_json::Value, String> {
    // Mirrors cli/color_engine/stop_exposure.py::get_supported_formats()
    // served by GET /api/color/formats -> { "formats": [ {id, label}, ... ] }
    let formats = [
        ("arri_logc3", "ARRI LogC3 (AWG3 / Alexa Mini, LF, SXT)"),
        ("arri_logc4", "ARRI LogC4 (AWG4 / Alexa 35)"),
        ("red_log3g10", "RED Log3G10 (DSMC2, Komodo, Raptor)"),
        ("sony_slog3", "Sony S-Log3 (Venice, Burano, FX3/FX6/FX9)"),
        (
            "bmd_gen5",
            "Blackmagic Film Gen5 (URSA Mini Pro, Pocket 6K)",
        ),
        ("canon_clog2", "Canon C-Log2 (C300 MkII, C500 MkII)"),
        ("canon_clog3", "Canon C-Log3 (EOS C70, R5C, C300 MkIII)"),
        ("dji_dlog", "DJI D-Log (Ronin 4D, Inspire 3, Mavic 3 Pro, X9)"),
        (
            "dji_dlog_m",
            "DJI D-Log M (Osmo Pocket 3, Action 4/5, Air 3)",
        ),
        (
            "panasonic_vlog",
            "Panasonic V-Log (VariCam, S1H, S5II, GH6/GH7)",
        ),
        ("fuji_flog", "Fujifilm F-Log (X-T4, X-T5, X-H2S, GFX)"),
    ];
    Ok(serde_json::json!({
        "formats": formats
            .iter()
            .map(|(id, label)| serde_json::json!({ "id": id, "label": label }))
            .collect::<Vec<_>>()
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_color_get_formats_shape() {
        let res = color_get_formats().unwrap();
        let arr = res["formats"].as_array().expect("formats array");
        assert_eq!(arr.len(), 11);
        assert_eq!(arr[0]["id"], "arri_logc3");
        assert!(arr[0]["label"].as_str().unwrap().contains("LogC3"));
        // Every entry must carry both keys, matching the Python contract.
        for f in arr {
            assert!(f["id"].as_str().is_some());
            assert!(f["label"].as_str().is_some());
        }
    }
}
