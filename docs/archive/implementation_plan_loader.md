# Implementation Plan - LoaderFlow CLI & Resolve Integration

We will build the first prototype of **LoaderFlow** as a Python Command-Line Interface (CLI) tool combined with a DaVinci Resolve Python Script. This prototype will automate:
1. **Card Ingest & Verification**: Scanning a simulated camera card, verifying files with MD5 checksums, and extracting metadata (duration, timecode, resolution, framerate) using `ffprobe`.
2. **Transcoding & Still Grabs**: Transcoding videos to ProRes 422 Proxy using `ffmpeg` with custom color conversions, and grabbing still images from the middle of the clip with burned-in metadata overlay.
3. **Metadata Export**: Exporting metadata to a unified `metadata.json`, FCP7 XML (for Premiere/Resolve compatibility), and a simple EDL.
4. **DaVinci Resolve Integration**: A Python script run within DaVinci Resolve to import the transcoded proxies, create Bins by Scene, move clips into their respective bins, assign metadata, set clip colors (Green/Yellow/Red for OK/ALT/NG), and construct a rough cut timeline.

---

## 1. Directory Structure

We will organize the code in the workspace `e:\loader_run` as follows:

```
e:\loader_run\
├── cli/
│   ├── __init__.py
│   ├── main.py          # Click-based CLI entry point
│   ├── ingest.py        # Card scanner, metadata extraction, checksum copy
│   ├── transcoder.py    # ffmpeg subprocess wrapper (ProRes & Stills)
│   └── exporters.py     # JSON, FCP7 XML, and EDL generation
├── resolve/
│   └── resolve_import.py # Script to execute inside DaVinci Resolve
├── requirements.txt     # venv dependencies (click, rich, etc.)
└── tests/
    └── create_mock_cards.py # Helper script to create fake card structures for testing
```

---

## 2. Proposed Changes & Implementation Details

### Component 1: CLI Backend & Utilities

We will use `click` and `rich` to provide a highly interactive, colored terminal experience suited for on-set DITs.

#### [NEW] [requirements.txt](file:///e:/loader_run/requirements.txt)
Dependencies required for running the CLI:
* `click` (CLI building)
* `rich` (Beautiful terminal outputs and progress bars)
* `xmltodict` or standard library `xml.etree.ElementTree` (XML building)

We will use Python's standard library `xml.etree.ElementTree` to keep dependencies minimal.

#### [NEW] [ingest.py](file:///e:/loader_run/cli/ingest.py)
* **Metadata Extraction**: Spawns `ffprobe` to fetch JSON metadata (streams, format, duration, timecode, framerate).
* **Timecode Parsing**: Reads standard timecode from format tags or stream tags. Fallbacks to `00:00:00:00` if not present.
* **Ingestion with Checksum**: Copies files block-by-block while computing MD5. Writes an MHL-like `.md5` file alongside the copy.

#### [NEW] [transcoder.py](file:///e:/loader_run/cli/transcoder.py)
* **ProRes Transcoding with LUT**: Executes `ffmpeg` to transcode the original camera files to ProRes 422 Proxy (`-vcodec prores_ks -profile:v 0`), applying the Rec.709 color conversion / viewing LUT during this stage so that the proxy is editing-ready with colors already corrected.
* **Still Grabber from ProRes**: Once the ProRes proxy is generated, extracts a still frame from the middle of the ProRes proxy file (which already has the color conversion/LUT applied).
* **Burn-in overlay**: Applies the `drawtext` video filter to burn the metadata overlay onto the grabbed still:
  * Top-Left: Clip Name
  * Top-Right: Timecode
  * Bottom-Left: Scene/Take
  * Bottom-Right: Shot Rating (OK/ALT/NG)

#### [NEW] [exporters.py](file:///e:/loader_run/cli/exporters.py)
* **JSON Export**: Writes the standard `metadata.json` that contains information about all ingested clips.
* **FCP7 XML Export**: Generates an XML tree conforming to FCP7/Premiere/Resolve XML spec. Contains clips with in/out markers, track details, and bins.
* **EDL Export**: Generates a standard CMX 3600 Edit Decision List.

#### [NEW] [main.py](file:///e:/loader_run/cli/main.py)
* Binds the commands:
  * `loaderflow ingest <src> <dest>`
  * `loaderflow tag --clip <name> --scene <scene> --take <take> --rating <OK/ALT/NG> --notes <notes>`
  * `loaderflow transcode <dest>`
  * `loaderflow export <dest>`

---

### Component 2: DaVinci Resolve Integration

#### [NEW] [resolve_import.py](file:///e:/loader_run/resolve/resolve_import.py)
* Uses the Resolve Scripting API to talk to the active DaVinci Resolve instance.
* Steps:
  1. Load `metadata.json` from the output directory.
  2. Locate/Create Bins in the Media Pool:
     * `Scene [Scene_Number]` (for OK/ALT takes of a scene)
     * `NG_Shots` (for No Good takes)
  3. Import proxy clips into the Media Pool.
  4. Move imported clips to their respective Bins.
  5. Assign clip metadata via `SetMetadata`:
     * `Scene`
     * `Take`
     * `Description` (DIT/Loader Notes)
     * `Good Take` (set to `1` if rating is OK)
  6. Color-code clips via `SetClipColor`:
     * OK $\rightarrow$ **Green**
     * ALT $\rightarrow$ **Yellow**
     * NG $\rightarrow$ **Red**
  7. Create a new Timeline named `Rough_Cut_Timeline` and append all "OK" clips sequentially.

---

### Component 3: Testing Infrastructure

#### [NEW] [create_mock_cards.py](file:///e:/loader_run/tests/create_mock_cards.py)
Since we might not have actual camera files on the test environment, we'll write a Python script that:
* Uses ffmpeg to generate 5-second mock `.MOV` or `.MXF` video clips with dummy video patterns (e.g. testsrc or smptebars) and synthetic timecodes.
* Structure them in folder format imitating a Sony FX card: `XDROOT/Clip/` or ARRI card: `A001C001_XXXXXXXX_CANON.MXF`.

---

## 3. Verification Plan

### Automated/Local Tests
* Run `python tests/create_mock_cards.py` to create a fake camera card structure inside `e:\loader_run\test_card`.
* Run `loaderflow ingest e:\loader_run\test_card e:\loader_run\ingested`.
  * Verify MD5 checksum files are created.
  * Verify console outputs look correct.
* Run `loaderflow tag` commands to tag clips with ratings (OK/ALT/NG), scene, take, and notes.
* Run `loaderflow transcode e:\loader_run\ingested`.
  * Verify that ProRes proxies are created.
  * Verify that still frames are generated and have overlays burned in.
* Run `loaderflow export e:\loader_run\ingested`.
  * Verify `metadata.json`, `metadata.xml` (FCP7), and `timeline.edl` are created.

### Manual Verification
* The user will run `python resolve/resolve_import.py` from within DaVinci Resolve (or using Resolve's external scripting environment if configured) to test that media pool bins, proxy imports, clip metadata, clip color codings, and timelines are automatically populated.
