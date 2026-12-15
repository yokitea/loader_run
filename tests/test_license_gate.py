import os
import sys

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.access_policy import decide_access


def _check(path, method, licensed, expired, expected, label):
    allowed, code = decide_access(path, method, licensed=licensed, trial_expired=expired)
    assert allowed is expected, f"{label}: {path} {method} -> {allowed} ({code}), expected {expected}"
    return code


def test_access_policy():
    print("\n========================================================")
    print("🧪 TESTING LICENSE ACCESS POLICY")
    print("========================================================")

    # Demo active: ingest + view + lightweight edits are open.
    assert _check("/api/ingest", "POST", False, False, True, "demo ingest") == "demo"
    _check("/api/ingest/cancel/job-1", "POST", False, False, True, "demo cancel")
    _check("/api/metadata", "GET", False, False, True, "demo view")
    _check("/api/workspace/abc/stills/x.jpg", "GET", False, False, True, "demo stills")
    _check("/api/tag", "POST", False, False, True, "demo tag")
    _check("/api/clip/update_marks", "POST", False, False, True, "demo marks")
    _check("/api/clips/bulk_rating", "POST", False, False, True, "demo rating")
    _check("/api/project/init", "POST", False, False, True, "demo project init")

    # Demo active: paid outputs stay closed.
    assert _check("/api/transcode", "POST", False, False, False, "demo transcode") == "DEMO_RESTRICTED"
    _check("/api/transcode_single", "POST", False, False, False, "demo single transcode")
    _check("/api/transcode/preview_stills", "POST", False, False, False, "demo stills transcode")
    _check("/api/reports/generate_pdf", "POST", False, False, False, "demo pdf")
    _check("/api/reports/generate_html", "POST", False, False, False, "demo html export")
    _check("/api/export_organized", "POST", False, False, False, "demo export")
    _check("/api/speedflow/export", "POST", False, False, False, "demo speedflow")
    _check("/api/project/merge/execute", "POST", False, False, False, "demo merge")
    _check("/api/clip/delete", "POST", False, False, False, "demo delete")
    # The GET allowlist must not leak a POST on the same prefix.
    _check("/api/workspace/optimize-stills", "POST", False, False, False, "demo optimize stills")

    # Demo expired: read-only + activation.
    assert _check("/api/metadata", "GET", False, True, True, "expired view") == "read-only"
    _check("/api/project/tree", "GET", False, True, True, "expired tree")
    _check("/api/ingest", "POST", False, True, False, "expired ingest")
    _check("/api/tag", "POST", False, True, False, "expired tag")
    assert _check("/api/license/activate", "POST", False, True, True, "expired activate") == "license-ui"

    # Licensed: everything in this policy is open.
    assert _check("/api/transcode", "POST", True, True, True, "licensed transcode") == "licensed"
    _check("/api/reports/generate_pdf", "POST", True, True, True, "licensed pdf")

    # WebSocket hubs follow the same policy (they are not under /api).
    assert _check("/ws/scopes", "GET", False, False, True, "demo ws scopes") == "demo"
    _check("/ws/progress", "GET", False, False, True, "demo ws progress")
    assert _check("/ws/scopes", "GET", False, True, True, "expired ws scopes") == "read-only"
    assert _check("/ws/unknown", "GET", False, False, False, "unknown ws demo") == "DEMO_RESTRICTED"
    _check("/ws/unknown", "GET", False, True, False, "unknown ws expired")
    _check("/ws/unknown", "GET", True, False, True, "unknown ws licensed")

    # Infrastructure paths.
    _check("/api/system/edition", "GET", False, True, True, "edition always")
    _check("/api/license/status", "GET", False, True, True, "license status always")
    _check("/assets/index.js", "GET", False, True, True, "static asset")
    _check("/api/ingest", "OPTIONS", False, True, True, "cors preflight")

    print("\n✅ ALL ACCESS POLICY TESTS PASSED 100%!")


if __name__ == "__main__":
    test_access_policy()
