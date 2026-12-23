# LoaderFlow: Brainstorming & Architecture Proposal

LoaderFlow is an on-set desktop assistant designed specifically for Digital Imaging Technicians (DITs) and Loaders to streamline card ingestion, metadata tagging, preview generation (stills), and NLE integration. It bridges the gap between production sound/camera data and post-production editorial suites.

---

## 1. System Architecture

The following diagram illustrates how the **LoaderFlow Desktop App** ingests camera cards, processes metadata, transcodes footage, and exports unified data that is then consumed by NLEs (DaVinci Resolve, Premiere Pro, Final Cut Pro) via custom plugins.

```mermaid
graph TD
    %% Input Sources
    subgraph Camera Cards
        Sony[Sony FX MXF / RAW]
        ARRI[ARRI MXF / ARRIRAW]
        RED[RED R3D RAW]
    end

    %% LoaderFlow Desktop App
    subgraph LoaderFlow Desktop App [LoaderFlow App - Electron + React + Python]
        Ingest[Card Ingestion & Verification]
        MetaTag[Metadata Tagging UI: OK / ALT / NG, Scene, Take, Notes]
        Transcode[Transcoding Engine: FFmpeg / REDLINE / ARRI SDK]
        StillGrab[Still Grabber: LUT / CDL + Timecode Burn-in]
        LocalDB[(SQLite Local DB)]
    end

    %% Process Flow
    Sony & ARRI & RED --> Ingest
    Ingest --> LocalDB
    MetaTag --> LocalDB
    Transcode --> ProRes[ProRes Transcoded Proxies]
    StillGrab --> Stills[Still Grabs JPEG/PNG]

    %% Exports
    LocalDB --> ExportJSON[Unified Metadata JSON]
    LocalDB --> ExportXML[FCPXML / FCP7 XML]
    LocalDB --> ExportEDL[EDL / ALE / PDF Reports]

    %% Host NLEs & Integration
    subgraph NLE Suites
        ResolvePlugin[Resolve Scripting / Workflow Integration Panel]
        PremierePlugin[Premiere Pro UXP/CEP Panel]
        FCPPlugin[FCP Native FCPXML Import]
    end

    ProRes & ExportJSON & ExportXML --> ResolvePlugin & PremierePlugin & FCPPlugin
    
    ResolvePlugin --> ResolvePool[Resolve Media Pool: Auto-Bins & Rough Cut Timeline]
    PremierePlugin --> PremiereBin[Premiere Bins, Metadata & Sequence]
    FCPPlugin --> FCPBin[FCP Keyword Collections & Ratings]
```

---

## 2. Key Features & Workflow

### Phase A: Card Ingestion & Verification
1. **Source Detection**: Automatically detect plugged-in cards (Sony, ARRI, RED structure).
2. **Checksum Copy**: Perform secure offloading using xxHash or MD5 (creating MHL - Media Hash List files) to target storage.
3. **Scan Metadata**: Extract embedded camera metadata: Reel/Card, Camera ID, File Name, Timecode (TC Start/End), Framerate, Resolution, Lens Info, and ISO/Color Space.

### Phase B: Metadata Tagging & Organization (Manual)
* **Tagging Interface**: A dark-themed, keyboard-friendly UI designed for speed.
  * **Shot Ratings**: Quick hotkeys:
    * `1` $\rightarrow$ **OK** (Good take, green highlight)
    * `2` $\rightarrow$ **Alternative** (Backup take, yellow highlight)
    * `3` $\rightarrow$ **NG** (No Good, red highlight)
  * **Scene & Take Entry**: Quick tab-based entry. Smart auto-increment for Take numbers.
  * **Scene Grouping**: Select multiple clips and group them into a specific scene/setup with one click.
  * **Notes/Circle Takes**: Flag circle takes directly.

### Phase C: Transcoding & Still Grabs
1. **Transcode to Apple ProRes**:
   - Transcode original camera files (Sony FX XAVC-I, ARRI ProRes/ARRIRAW, RED R3D) into editing-friendly ProRes (ProRes 422 Proxy or ProRes 422 LT) at custom resolutions (e.g., HD or 4K).
   - Apply a standard view Lut (e.g., S-Log3 to LC-709A for Sony, LogC3/LogC4 to Rec.709 for ARRI, IPP2 for RED) during transcode.
2. **Still Grabs**:
   - Automatically grab a frame from the middle of the clip or manually capture a playhead frame.
   - Burn-in option: Timecode, Clip Name, Scene/Take, and rating status (OK/ALT/NG) burned into the bottom overlay of the image.
3. **Shoot List Report**:
   - Generate a PDF or CSV report for the production showing thumbnails of still grabs, TC ranges, camera roll, ratings, and DIT/Loader notes.

### Phase D: Host NLE Plugins
Instead of loaders manually organizing files in the NLE, the plugins automate the process:
* **DaVinci Resolve**:
  * An **HTML Workflow Integration Panel** or a **Python Script** that loads the unified metadata JSON.
  * Recreates the bin structure in the Media Pool (e.g., Bins for `Scene 01`, `Scene 02`, `NG_Shots`, `Alt_Shots`).
  * Applies the tags (OK/ALT/NG) directly to the clip's metadata fields in Resolve (like `Description`, `Take`, `Scene`, `Good Take` boolean).
  * Automatically creates a "Rough Cut" timeline in Resolve, assembling all "OK" clips for each scene sequentially.
* **Premiere Pro**:
  * A **UXP (Unified Extensibility Platform) panel** that reads the JSON.
  * Imports transcoded proxies, organizes them into folders (bins) by Scene and rating.
  * Assigns metadata and label colors (e.g., Green for OK, Red for NG).
* **Final Cut Pro**:
  * Generates an **FCPXML** file that embeds the metadata. FCPX native import parses FCPXML and maps "OK" to Favorites, "NG" to Rejects, and Scenes to Keyword Collections automatically.

---

## 3. Technology Stack & Integration Details

### A. Desktop Application (LoaderFlow)
* **Frontend**: **React** with a dark, high-contrast UI (Tailwind CSS or customized Vanilla CSS) for visibility in high-glare or dark environment settings.
* **App Wrapper**: **Electron** or **Tauri** (Tauri yields a lighter build footprint and native Rust performance for file operations).
* **Transcoding Backend**:
  * **Python Subprocess Wrapper** running:
    * `FFmpeg` (with hardware acceleration: NVENC for NVIDIA, VideoToolbox for macOS).
    * `REDLINE` (RED's official CLI tool) to handle `.R3D` RAW formats directly.
    * `ARRIRAW Converter CLI` (or FFmpeg MXF/ARRIRAW wrappers) for ARRI RAW files.
  * Alternatively, run a lightweight **Node.js/C++ addon** to wrap the camera SDKs directly.

### B. DaVinci Resolve Scripting API (Python)
DaVinci Resolve exposes a powerful Python API (`fusionscript` / `lualink`). A script running within Resolve can execute:

```python
# Conceptual script executing inside DaVinci Resolve
import DaVinciResolveScript as dvr_script

resolve = dvr_script.scriptapp("Resolve")
project_manager = resolve.GetProjectManager()
project = project_manager.GetCurrentProject()
media_pool = project.GetMediaPool()
root_folder = media_pool.GetRootFolder()

# 1. Create structure
scene_bins = {}
for clip_data in metadata_json["clips"]:
    scene = clip_data["scene"]
    status = clip_data["status"] # OK, ALT, NG
    
    # Organize into Bins
    if scene not in scene_bins:
        scene_bins[scene] = media_pool.AddSubFolder(root_folder, f"Scene {scene}")
        
    target_bin = scene_bins[scene]
    
    # Import clip
    imported_clips = media_pool.ImportMedia([clip_data["proxy_path"]])
    for clip in imported_clips:
        # Move to target scene bin
        media_pool.MoveClips([clip], target_bin)
        
        # Set Metadata
        clip.SetMetadata("Scene", scene)
        clip.SetMetadata("Take", clip_data["take"])
        clip.SetMetadata("Description", clip_data["notes"])
        if status == "OK":
            clip.SetMetadata("Good Take", "1")
            # Set clip color to green
            clip.SetClipColor("Green")
        elif status == "ALT":
            clip.SetClipColor("Yellow")
        elif status == "NG":
            clip.SetClipColor("Red")
```

### C. XML / EDL Formats
* **FCP7 XML**: Contains `<bin>`, `<clip>`, `<sequence>`, and `<marker>` definitions. It is supported by Premiere Pro and Resolve for bulk import of assets with spatial/temporal metadata.
* **FCPXML (FCPX)**: XML schema utilizing `<asset>`, `<keyword>`, and `<rating>` tags.
* **EDL (Edit Decision List - CMX3600)**: A simple text file detailing edits chronologically. Good for a basic sequentially generated timeline of "OK" shots.

---

## 4. Camera Format Challenges & Solutions

| Camera Line | Format / Extension | Resolution/Chroma | Transcoding Solution | Still Grab Solution |
| :--- | :--- | :--- | :--- | :--- |
| **Sony FX6 / FX9 / Burano** | `.MXF` (XAVC-I / XAVC-L) | up to 4K/6K, 10-bit 4:2:2 | FFmpeg (Native support for XAVC). | FFmpeg extract frame + apply Sony S-Log3 Rec.709 LUT. |
| **Sony Venice 1/2** | `.MXF` (X-OCN RAW or XAVC) | up to 8K OpenGate | Raw requires Sony RAW SDK / Resolve API or specialized decoder. Standard Venice ProRes/XAVC handled via FFmpeg. | FFmpeg for XAVC. Sony RAW Viewer CLI for X-OCN. |
| **ARRI Alexa Mini / Amira** | `.MXF` (ProRes) | up to 4K, 10-bit/12-bit | FFmpeg (Native ProRes read/write). Very fast. | FFmpeg extract frame + apply ARRI LogC3 3D LUT. |
| **ARRI Alexa 35 / LF** | `.MXF` (ARRIRAW or ProRes) | up to 4.6K / 8K OpenGate | ARRIRAW requires ARRI SDK or ARRIRAW Converter CLI. ProRes files handled via FFmpeg. | ARRI Command Line Tool or ARRIRAW SDK helper. |
| **RED V-Raptor / Komodo** | `.R3D` (REDCODE RAW) | up to 8K OpenGate | **REDLINE CLI** (Official RED utility) to transcode to ProRes 422. | **REDLINE CLI** to extract frame as JPEG/TIFF with IPP2 Rec709 color science. |

---

## 5. UI Design Inspiration

A sleek, on-set optimized dashboard:
1. **Left Sidebar**: Ingested card tree list (e.g., `A001_07122026`, `B002_07122026`) with status indicators (Verify, Copying, Transcoding, Done).
2. **Center Panel**: Video preview player (scrubbable timeline, play/pause, timecode indicator, LUT toggle, "Grab Still" button).
3. **Right Panel**: Metadata Editor:
   - Big toggle buttons for **[ OK ]** (Green), **[ ALT ]** (Yellow), **[ NG ]** (Red).
   - Fields: Scene, Take, Camera Angle, Camera Roll, Lens, F-Stop, Notes.
4. **Bottom Panel**: Thumbnail grid of clips in the currently selected card, with badges showing their rating status and timecode.

---

## 6. Feedback & Design Decisions Required

Before we proceed with writing prototype code or configuring folders, let's align on a few engineering decisions:

1. **Host NLE Priority**: Which editing suite (DaVinci Resolve, Premiere Pro, or FCP) is the primary target for the first prototype plugin? Resolve is generally the easiest to write scripting integration for.
2. **OS Platform**: Loaders/DITs in the field predominantly use macOS (M1/M2/M3 MacBook Pros or Mac Studios on carts) or sometimes Windows. Should our transcoder focus first on macOS (using hardware-accelerated VideoToolbox ProRes) or Windows/Cross-platform?
3. **Desktop App Architecture**: Should we build a simplified Python script/CLI backend first that outputs the XML/EDL files, or do we want to design the Electron/React UI mockup immediately?
4. **Transcoding Logic**: Are RAW formats (like `.R3D` and ARRIRAW `.MXF`) absolutely required for transcoding in the prototype, or can we start by supporting standard camera containers (Sony MXF, ARRI ProRes MXF) which are easily transcoded via native FFmpeg?
