# LoaderFlow - Desktop Assistant & NLE Connector

LoaderFlow is now fully functional and successfully tested in a production environment! 

Here is a summary of the key features we built together for the Data Wrangler / DIT / Loader workflow:

## 1. Project Metadata & Workspace Setup
- **Centralized Metadata**: Easily input Project Title, Director, DoP, Loader, Shoot Date, and Location.
- **Auto-Save**: Form inputs and selected directories are automatically saved to your browser's local storage, preventing data loss on accidental refreshes.
- **Source & Target Selection**: Choose the raw card directory and the destination drive.

## 2. Ingest & Transcoding
- **Dual Transcoding Engines**: Choose between a fast, standard FFmpeg pass or DaVinci Resolve's native engine for handling complex RAW formats (like ARRIRAW, RED, BRAW).
- **Proxy Generation**: Automatically creates lightweight proxies (`.mov`) with embedded metadata and optional renaming (e.g., `Card_Scene_Shot_Take`).
- **Still Extraction**: Automatically grabs a frame from the middle of the clip to use as a visual reference.
- **Live Progress Bar**: Monitor transcode progress directly in the UI without switching tabs.

## 3. Clip Gallery & Metadata Tagging
- **Visual Grid**: Browse all transcoded clips alongside their reference stills.
- **On-Set Tagging**: Quickly input Scene, Shot, Take, Rating (OK, ALT, NG), and Notes for every single clip.
- **Auto-Save Tags**: All tags are saved instantly to a `metadata.json` file in the Target directory.

## 4. Automated Reporting
- **Shoot List Report**: A clean, printable HTML report summarizing all ingested clips, their metadata, and technical specs (Resolution, FPS, Timecode).
- **Gallery Report**: A visual HTML report featuring the reference stills, making it easy for the director or continuity team to review the day's work.

## 5. Continuity Database / Search
- **Global Search**: Search across *all* past ingest folders by pointing to a Master Drive.
- **Smart Auto-Complete**: The search bar automatically suggests Scenes, Dates, Cards, and Ratings based on what's actually in your database.
- **Cross-Referencing**: Instantly pull up stills and metadata from previous shooting days to ensure continuity for wardrobe, props, and art direction.

## 6. DaVinci Resolve Integration
- **One-Click Sync**: Send all tagged clips directly to DaVinci Resolve via the Python API.
- **Auto-Binning**: Clips are automatically organized into Bins based on their Scene number, with NG takes sent to a dedicated folder.
- **Rough Cut Assembly**: A "Rough Cut Timeline" is automatically generated on the fly, assembling all the "OK" takes in sequential order so the Offline Editor can hit the ground running!

---

> [!TIP]
> **What's Next?**
> The app is now ready for the field. You can package this into a standalone executable (e.g., using PyInstaller or Electron) if you want to distribute it to other Loaders without requiring them to install Node.js and Python manually!
