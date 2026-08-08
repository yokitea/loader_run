#!/usr/bin/env python3
"""
LoaderFlow Pre-Build Test Suite
================================
Run this BEFORE building DMG to catch regressions.

Usage:
    python test_ingest.py          # run all tests
    python test_ingest.py --quick  # quick tests only
    python test_ingest.py --clean  # cleanup test output dirs after run

Output: PASS / FAIL per test case with summary.
"""

import sys
import os
import json
import shutil
import time
import argparse
import requests

# ─── CONFIG ───────────────────────────────────────────────────────────────────
SRC_FX3   = "/Volumes/krupuk/Source_Sample/Sony FX 3"
SRC_FX6   = "/Volumes/krupuk/Source_Sample/Sony FX 6"
SRC_ARRI  = "/Volumes/krupuk/Source_Sample/Sample_ARRI"
SRC_BRAW  = "/Volumes/krupuk/Source_Sample/sampel_BRAW/Outdoor BRAW"
SRC_RED   = "/Volumes/krupuk/Source_Sample/sampel_RED"

TARGET_1  = "/Volumes/krupuk/Target"
TARGET_2  = "/Volumes/krupuk/Target_Baru"
BACKUP_1  = "/Volumes/GUDANG/TEST_BACKUP_LF_1"
BACKUP_2  = "/Volumes/GUDANG/TEST_BACKUP_LF_2"

API_BASE  = "http://127.0.0.1:8000"
POLL_INTERVAL = 2
MAX_WAIT  = 300

BASE_META = {
    "project_title": "TEST_LoaderFlow",
    "project_type":  "series",
    "episode":       "01",
    "project_code":  "TST",
    "director":      "Test Director",
    "dop":           "Test DOP",
    "loader":        "AutoTest",
    "shoot_date":    "2026-08-08",
    "location":      "Test Lab",
    "ingest_type":   "camera",
}

# ─── ANSI COLORS ──────────────────────────────────────────────────────────────
GREEN  = "\033[92m"; RED = "\033[91m"; YELLOW = "\033[93m"
CYAN   = "\033[96m"; BOLD = "\033[1m"; RESET  = "\033[0m"

def ok(msg):   print(f"  {GREEN}OK  {msg}{RESET}")
def fail(msg): print(f"  {RED}FAIL {msg}{RESET}")
def info(msg): print(f"  {CYAN}... {msg}{RESET}")
def warn(msg): print(f"  {YELLOW}WARN {msg}{RESET}")

results = []

# ─── HELPERS ──────────────────────────────────────────────────────────────────

def check_api():
    try:
        requests.get(f"{API_BASE}/", timeout=3)
        return True
    except Exception:
        return False

def cleanup_project(target_dirs):
    for base in target_dirs:
        proj = os.path.join(base, "TEST_LoaderFlow")
        if os.path.exists(proj):
            shutil.rmtree(proj, ignore_errors=True)

def wait_for_job(job_id, timeout=MAX_WAIT):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = requests.get(f"{API_BASE}/api/status/{job_id}", timeout=5)
            if r.ok:
                state = r.json()
                if state.get("overall_status") in ("completed", "error", "cancelled"):
                    return state
        except Exception:
            pass
        time.sleep(POLL_INTERVAL)
    return {"overall_status": "timeout"}

def run_ingest(payload):
    try:
        r = requests.post(f"{API_BASE}/api/ingest", json=payload, timeout=10)
        if not r.ok:
            fail(f"API error {r.status_code}: {r.text[:200]}")
            return False, {}
        job_id = r.json().get("job_id")
        if not job_id:
            fail("No job_id returned")
            return False, {}
        info(f"Job {job_id[:8]}... waiting")
        state = wait_for_job(job_id)
        return state.get("overall_status") == "completed", state
    except Exception as e:
        fail(f"Exception: {e}")
        return False, {}

def assert_structure(base_dir, check_thumbnails=True):
    proj = os.path.join(base_dir, "TEST_LoaderFlow", "TST_Eps01")
    passed = True
    for folder in ["ingested_raw", "stills", "proxies", "export_xml", "reports", "davinci_project"]:
        if os.path.isdir(os.path.join(proj, folder)):
            ok(f"    {folder}/ exists")
        else:
            fail(f"    {folder}/ MISSING in {proj}")
            passed = False

    meta_path = os.path.join(proj, "metadata.json")
    if os.path.exists(meta_path):
        try:
            with open(meta_path) as f:
                meta = json.load(f)
            ok(f"    metadata.json OK — {len(meta.get('clips', []))} clips")
        except Exception as e:
            fail(f"    metadata.json parse error: {e}")
            passed = False
    else:
        fail(f"    metadata.json MISSING")
        passed = False

    if check_thumbnails:
        stills_dir = os.path.join(proj, "stills")
        thumbs = []
        if os.path.isdir(stills_dir):
            for root, _, files in os.walk(stills_dir):
                thumbs += [f for f in files if f.endswith((".png", ".jpg"))]
        if thumbs:
            ok(f"    Thumbnails: {len(thumbs)} file(s)")
        else:
            fail(f"    No thumbnails in stills/")
            passed = False

    return passed

def run_test(name, payload, target_dirs, backup_dirs=None, check_thumbnails=True):
    all_dirs = list(target_dirs) + (list(backup_dirs) if backup_dirs else [])
    print(f"\n{BOLD}{CYAN}{'─'*60}{RESET}")
    print(f"{BOLD}TEST: {name}{RESET}")
    print(f"{'─'*60}")

    cleanup_project(all_dirs)
    passed, state = run_ingest(payload)

    if state.get("overall_status") == "timeout":
        fail("Job timed out!")
        results.append((name, False, "Timeout"))
        return

    if not passed:
        errs = [f"{os.path.basename(d)}: {i.get('description')}"
                for d, i in state.get("destinations", {}).items()
                if i.get("status") == "error"]
        fail(f"Status: {state.get('overall_status')} — {'; '.join(errs) or 'unknown'}")
        results.append((name, False, state.get("overall_status")))
        return

    ok("Job completed!")
    all_passed = True
    for t in target_dirs:
        info(f"  Checking {t}")
        if not assert_structure(t, check_thumbnails=check_thumbnails):
            all_passed = False

    if backup_dirs:
        for b in backup_dirs:
            proj = os.path.join(b, "TEST_LoaderFlow")
            if os.path.isdir(proj):
                ok(f"    Backup folder exists: {b}")
            else:
                warn(f"    Backup folder not found (drive mounted?): {b}")

    results.append((name, all_passed, "OK" if all_passed else "Structure mismatch"))


# ─── TEST CASES ───────────────────────────────────────────────────────────────

def test_normal_1src_1target(args):
    run_test(
        name="Normal Ingest — 1 Source FX3 + 1 Target",
        payload={**BASE_META, "src_dirs": [SRC_FX3], "dest_dirs": [TARGET_1],
                 "card_names": ["FX3_001"], "quick_mode": False, "backup_dirs": [], "force_overwrite": True},
        target_dirs=[TARGET_1],
    )

def test_quick_thumbnail(args):
    run_test(
        name="Quick Ingest — Thumbnail check (FX6)",
        payload={**BASE_META, "src_dirs": [SRC_FX6], "dest_dirs": [TARGET_1],
                 "card_names": ["FX6_THUMB"], "quick_mode": True, "backup_dirs": [], "force_overwrite": True},
        target_dirs=[TARGET_1],
        check_thumbnails=True,
    )

def test_normal_2src_1target_2backup(args):
    if os.path.exists(BACKUP_1) and os.path.exists(BACKUP_2):
        pname = "TEST_LoaderFlow"
        dest_dirs = [TARGET_1,
                     os.path.join(BACKUP_1, pname, "TST_Eps01"),
                     os.path.join(BACKUP_2, pname, "TST_Eps01")]
        backup_dirs = [BACKUP_1, BACKUP_2]
    else:
        warn("Backup drives not mounted — running without backup")
        dest_dirs = [TARGET_1]; backup_dirs = None

    run_test(
        name="Normal Ingest — 2 Source FX3+FX6 + 1 Target + 2 Backup",
        payload={**BASE_META, "src_dirs": [SRC_FX3, SRC_FX6], "dest_dirs": dest_dirs,
                 "card_names": ["FX3_001", "FX6_001"], "quick_mode": False, "backup_dirs": [], "force_overwrite": True},
        target_dirs=[TARGET_1],
        backup_dirs=backup_dirs,
    )

def test_quick_2src_1target_2backup(args):
    if not (os.path.exists(BACKUP_1) and os.path.exists(BACKUP_2)):
        warn("Backup drives not mounted — skipping Quick 2 backup test")
        results.append(("Quick Ingest — 2 Source + 2 Backup", None, "SKIPPED (no backup drive)"))
        return

    run_test(
        name="Quick Ingest — 2 Source FX3+FX6 + 1 Target + 2 Backup",
        payload={**BASE_META, "src_dirs": [SRC_FX3, SRC_FX6],
                 "dest_dirs": [TARGET_1, BACKUP_1, BACKUP_2],
                 "card_names": ["FX3_001", "FX6_001"],
                 "quick_mode": True, "backup_dirs": [BACKUP_1, BACKUP_2], "force_overwrite": True},
        target_dirs=[TARGET_1],
        backup_dirs=[BACKUP_1, BACKUP_2],
        check_thumbnails=True,
    )

def test_normal_2target(args):
    if not os.path.exists(TARGET_2):
        warn(f"TARGET_2 not found ({TARGET_2}) — skipping")
        results.append(("Normal Ingest — 2 Target", None, "SKIPPED (TARGET_2 missing)"))
        return

    run_test(
        name="Normal Ingest — 1 Source FX6 + 2 Target",
        payload={**BASE_META, "src_dirs": [SRC_FX6], "dest_dirs": [TARGET_1, TARGET_2],
                 "card_names": ["FX6_001"], "quick_mode": False, "backup_dirs": [], "force_overwrite": True},
        target_dirs=[TARGET_1, TARGET_2],
    )

def test_resume(args):
    payload = {**BASE_META, "src_dirs": [SRC_FX3], "dest_dirs": [TARGET_1],
               "card_names": ["FX3_RESUME"], "quick_mode": True, "backup_dirs": [], "force_overwrite": False}
    print(f"\n{BOLD}{CYAN}{'─'*60}{RESET}")
    print(f"{BOLD}TEST: Quick Ingest Resume (run twice, 2nd should be faster){RESET}")
    print(f"{'─'*60}")
    cleanup_project([TARGET_1])

    info("Run 1 (fresh)...")
    p1, _ = run_ingest(payload)
    if not p1:
        fail("Run 1 failed"); results.append(("Quick Ingest Resume", False, "Run 1 failed")); return

    info("Run 2 (resume — should skip existing)...")
    t0 = time.time(); p2, _ = run_ingest(payload); elapsed = time.time() - t0
    if p2:
        ok(f"Resume completed in {elapsed:.1f}s")
        results.append(("Quick Ingest Resume", True, "OK"))
    else:
        fail("Run 2 failed"); results.append(("Quick Ingest Resume", False, "Run 2 failed"))


# ─── MAIN ─────────────────────────────────────────────────────────────────────

ALL_TESTS   = [test_normal_1src_1target, test_quick_thumbnail,
               test_normal_2src_1target_2backup, test_quick_2src_1target_2backup,
               test_normal_2target, test_resume]
QUICK_TESTS = [test_normal_1src_1target, test_quick_thumbnail]

def main():
    parser = argparse.ArgumentParser(description="LoaderFlow Pre-Build Test Suite")
    parser.add_argument("--quick", action="store_true", help="Run quick tests only")
    parser.add_argument("--clean", action="store_true", help="Cleanup test dirs after run")
    args = parser.parse_args()

    print(f"\n{BOLD}{'='*60}\n  LoaderFlow Pre-Build Test Suite\n{'='*60}{RESET}")

    info("Checking API server...")
    if not check_api():
        print(f"\n{RED}{BOLD}ERROR: LoaderFlow API not reachable at {API_BASE}{RESET}")
        print(f"  Start LoaderFlow.app first, then run this script.")
        sys.exit(1)
    ok("API reachable!")

    tests = QUICK_TESTS if args.quick else ALL_TESTS
    print(f"\n{BOLD}Running {len(tests)} test(s)...{RESET}")

    for fn in tests:
        try:
            fn(args)
        except Exception as e:
            fail(f"Unexpected error: {e}")
            results.append((fn.__name__, False, str(e)))

    if args.clean:
        print(f"\n{CYAN}Cleaning up...{RESET}")
        cleanup_project([TARGET_1, TARGET_2, BACKUP_1, BACKUP_2])
        ok("Done")

    # Summary
    print(f"\n{BOLD}{'='*60}\n  SUMMARY\n{'='*60}{RESET}")
    total   = len(results)
    passed  = sum(1 for _, p, _ in results if p is True)
    skipped = sum(1 for _, p, _ in results if p is None)
    failed  = total - passed - skipped

    for name, p, note in results:
        if p is True:   badge = f"{GREEN}PASS{RESET}"
        elif p is None: badge = f"{YELLOW}SKIP{RESET}"
        else:           badge = f"{RED}FAIL{RESET}"
        print(f"  [{badge}] {name}  ({note})")

    print(f"\n{BOLD}Result: {passed}/{total - skipped} passed", end="")
    if skipped: print(f", {skipped} skipped", end="")
    if failed:  print(f", {RED}{failed} FAILED{RESET}", end="")
    print(f"{RESET}\n")

    if failed > 0:
        print(f"{RED}{BOLD}DO NOT BUILD DMG — fix failing tests first!{RESET}\n")
        sys.exit(1)
    else:
        print(f"{GREEN}{BOLD}All tests passed — safe to build DMG!{RESET}\n")
        sys.exit(0)

if __name__ == "__main__":
    main()
