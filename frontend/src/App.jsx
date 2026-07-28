import { useState, useEffect, useRef } from 'react'
import FilePicker from './components/FilePicker'
import Settings from './components/Settings'

function App() {
  const urlParams = new URLSearchParams(window.location.search)
  const isPlayer = urlParams.get('player') === 'true'
  const videoUrl = urlParams.get('videoUrl')

  if (isPlayer) {
    return (
      <div style={{ width: '100vw', height: '100vh', background: '#000', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <video 
          src={videoUrl} 
          autoPlay 
          controls 
          style={{ width: '100%', height: '100%', objectFit: 'contain' }} 
        />
      </div>
    )
  }

  const [settingsOpen, setSettingsOpen] = useState(false)
  const [splashState, setSplashState] = useState('showing')
  const [splashText, setSplashText] = useState('Initializing workspace...')
  const [srcDir, setSrcDir] = useState(localStorage.getItem("srcDir") || "")
  const [destDir, setDestDir] = useState(localStorage.getItem("destDir") || "")
  const [lutDir, setLutDir] = useState('')
  const [lut2Dir, setLut2Dir] = useState('')
  const [engine, setEngine] = useState('ffmpeg')
  const [pickerOpen, setPickerOpen] = useState(false)
  const [pickerTarget, setPickerTarget] = useState('') // 'src', 'dest', 'lut', 'lut2', or 'fcp_export'
  const [cardName, setCardName] = useState("")
  
  const [projectTitle, setProjectTitle] = useState(localStorage.getItem("projectTitle") || "")
  const [projectType, setProjectType] = useState(localStorage.getItem("projectType") || "movie")
  const [episode, setEpisode] = useState(localStorage.getItem("episode") || "")
  
  const getProjectCode = (title) => {
    if (!title) return "XXXX"
    const cleanTitle = title.trim()
    const words = cleanTitle.split(/\s+/)
    let base = ""
    if (words.length >= 3) {
      base = words.slice(0, 3).map(w => w[0].toUpperCase()).join('')
    } else {
      const noSpace = cleanTitle.replace(/\s+/g, '').toUpperCase()
      const consonants = noSpace.replace(/[AEIOU]/g, '')
      base = (consonants.length >= 3 ? consonants : noSpace + "XXX").slice(0, 3)
    }
    
    // Gunakan deterministic hash dari keseluruhan string untuk karakter ke-4
    // Ini menjamin perbedaan walau cuma beda 1 huruf di tengah kalimat
    let hash = 0
    for (let i = 0; i < cleanTitle.length; i++) {
      hash = ((hash << 5) - hash) + cleanTitle.charCodeAt(i)
      hash |= 0 
    }
    const charset = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    const hashChar = charset[Math.abs(hash) % charset.length]
    
    return base + hashChar
  }
  const projectCode = getProjectCode(projectTitle)

  const [director, setDirector] = useState(localStorage.getItem("director") || "")
  const [dop, setDop] = useState(localStorage.getItem("dop") || "")
  const [loader, setLoader] = useState(localStorage.getItem("loader") || "")
  const [shootDate, setShootDate] = useState(new Date().toISOString().split('T')[0])
  const [location, setLocation] = useState(localStorage.getItem("location") || "")
  
  const [jobId, setJobId] = useState(null)
  const [progressState, setProgressState] = useState(null)
  const [isSyncing, setIsSyncing] = useState(false)
  const [availableLuts, setAvailableLuts] = useState([])
  
  const [clips, setClips] = useState([])
  const [loadingClips, setLoadingClips] = useState(false)
  const [additionalDestDirs, setAdditionalDestDirs] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem("additionalDestDirs") || "[]")
    } catch {
      return []
    }
  })
  
  const [activeTab, setActiveTab] = useState(1)
  const [transcodeQuality, setTranscodeQuality] = useState('prores_proxy')
  const [transcodeResolution, setTranscodeResolution] = useState('1080p')
  const [renameProxy, setRenameProxy] = useState(false)
  const [cardLutMap, setCardLutMap] = useState({})
  
  const handleCardLutChange = (card, field, value) => {
    setCardLutMap(prev => ({
      ...prev,
      [card]: {
        ...(prev[card] || { mode: 'none', path: '' }),
        [field]: value
      }
    }));
  };

  const [reportsAvailable, setReportsAvailable] = useState(false)
  const [reportCacheBuster, setReportCacheBuster] = useState(Date.now())
  const [aboutOpen, setAboutOpen] = useState(false)
  const [trialStatus, setTrialStatus] = useState({ days_remaining: 30, expired: false })

  const [showNewProjectModal, setShowNewProjectModal] = useState(false)
  const [newProjectType, setNewProjectType] = useState('movie')
  const [newProjectTitle, setNewProjectTitle] = useState('')
  const [newProjectEpisode, setNewProjectEpisode] = useState('')
  const [newProjectBaseDir, setNewProjectBaseDir] = useState('')
  
  useEffect(() => {
    fetch('/api/trial-status')
      .then(res => res.json())
      .then(data => setTrialStatus(data))
      .catch(err => console.error("Failed to fetch trial status:", err))
  }, [])
  
  // Project type changes handled in transcode validation
  const [projectRoot, setProjectRoot] = useState(localStorage.getItem("projectRoot") || "")
  const [dbClips, setDbClips] = useState([])
  const [dbSearchQuery, setDbSearchQuery] = useState("")
  const [searchProject, setSearchProject] = useState("")
  const [searchLocation, setSearchLocation] = useState("")
  const [searchScene, setSearchScene] = useState("")
  const [scanningDb, setScanningDb] = useState(false)
  const [thermalSafe, setThermalSafe] = useState(true)
  const [proxyStructure, setProxyStructure] = useState(localStorage.getItem("proxyStructure") || "by_card")
  const [playingClip, setPlayingClip] = useState(null)
  const [stillsStructure, setStillsStructure] = useState(localStorage.getItem("stillsStructure") || "by_card")
  const [ingestType, setIngestType] = useState('camera') // 'camera' or 'sound'

  const [recentProjects, setRecentProjects] = useState(() => {
    try {
      const stored = localStorage.getItem("recentProjects")
      return stored ? JSON.parse(stored) : []
    } catch {
      return []
    }
  })

  const [skipExisting, setSkipExisting] = useState(true)
  const [selectedCards, setSelectedCards] = useState([])
  const [availableCards, setAvailableCards] = useState([])
  const [selectedClips, setSelectedClips] = useState([])
  const [showMoveMenu, setShowMoveMenu] = useState(false)
  const [stillsGenerated, setStillsGenerated] = useState(false)

  useEffect(() => {
    const cards = new Set()
    clips.forEach(c => {
      let card = c.card
      if (!card) {
        const parts = (c.ingested_path || "").replace(/\\/g, "/").split("/")
        for (let i = 0; i < parts.length; i++) {
          if ((parts[i] === "ingested_raw" || parts[i] === "ingested_audio") && i + 1 < parts.length) {
            card = parts[i + 1]
            break
          }
        }
        if (!card || card === "PRIVATE") card = "Unknown_Card"
      }
      if (card) cards.add(card)
    })
    const cardsArr = Array.from(cards).sort()
    setAvailableCards(cardsArr)
    // Select all cards by default when a new directory is loaded
    setSelectedCards(cardsArr)
  }, [clips])

  const addToRecentProjects = (dir, title) => {
    setRecentProjects(prev => {
      const existing = prev.filter(p => p.dir !== dir)
      const updated = [{ dir, title, date: new Date().toISOString() }, ...existing].slice(0, 5)
      localStorage.setItem("recentProjects", JSON.stringify(updated))
      return updated
    })
  }

  useEffect(() => {
    const sequence = [
      { t: 500, msg: 'Loading UI components...' },
      { t: 1500, msg: 'Scanning FFmpeg engine...' },
      { t: 2500, msg: 'Verifying DaVinci Resolve APIs...' },
      { t: 3500, msg: 'Ready.' }
    ]
    const timeouts = sequence.map(({ t, msg }) => setTimeout(() => setSplashText(msg), t))
    const flyTimer = setTimeout(() => setSplashState('flying'), 4000)
    const goneTimer = setTimeout(() => setSplashState('gone'), 4800)
    
    return () => {
      timeouts.forEach(clearTimeout)
      clearTimeout(flyTimer)
      clearTimeout(goneTimer)
    }
  }, [])

  useEffect(() => {
    localStorage.setItem("srcDir", srcDir)
    localStorage.setItem("destDir", destDir)
    localStorage.setItem("projectTitle", projectTitle)
    localStorage.setItem("projectType", projectType)
    localStorage.setItem("episode", episode)
    localStorage.setItem("director", director)
    localStorage.setItem("dop", dop)
    localStorage.setItem("loader", loader)
    localStorage.setItem("location", location)
    localStorage.setItem("projectRoot", projectRoot)
    localStorage.setItem("projectType", projectType)
    localStorage.setItem("episode", episode)
    localStorage.setItem("projectCode", projectCode)
    localStorage.setItem("ingestType", ingestType)
    localStorage.setItem("proxyStructure", proxyStructure)
    localStorage.setItem("stillsStructure", stillsStructure)
    localStorage.setItem("additionalDestDirs", JSON.stringify(additionalDestDirs))
  }, [srcDir, destDir, projectTitle, director, dop, loader, location, projectRoot, projectType, episode, projectCode, ingestType, additionalDestDirs])

  // Load initial metadata if destDir exists in localStorage on startup
  useEffect(() => {
    if (destDir) {
      loadMetadata(destDir)
    }
    
    // Fetch available LUTs
    fetch("http://127.0.0.1:8000/api/luts")
      .then(res => res.json())
      .then(data => setAvailableLuts(data.luts || []))
      .catch(err => console.error("Failed to fetch LUTs", err))
  }, [])

  // Check if SDKs are missing on startup and prompt user
  useEffect(() => {
    const checkSDKs = async () => {
      try {
        const res = await fetch("http://127.0.0.1:8000/api/engines")
        const data = await res.json()
        const missing = Object.values(data).some(engine => !engine.installed)
        if (missing) {
          // Wait for splash screen to finish before showing modal
          setTimeout(() => {
            setSettingsOpen(true)
          }, 5000)
        }
      } catch (err) {
        console.error("Failed to check engines:", err)
      }
    }
    checkSDKs()
  }, [])

  const ws = useRef(null)

  // Use refs to avoid stale closures in websocket handlers
  const destDirRef = useRef(destDir)
  useEffect(() => {
    destDirRef.current = destDir
  }, [destDir])
  
  const jobIdRef = useRef(jobId)
  useEffect(() => {
    jobIdRef.current = jobId
  }, [jobId])

  // Setup WebSocket for progress updates
  useEffect(() => {
    ws.current = new WebSocket('ws://127.0.0.1:8000/ws/progress')
    
    ws.current.onopen = () => {
      if (jobIdRef.current) {
        ws.current.send(JSON.stringify({ job_id: jobIdRef.current }))
      }
    }
    
    ws.current.onmessage = (event) => {
      const data = JSON.parse(event.data)
      setProgressState(data)
      if (data.overall_status === 'completed' || data.overall_status === 'error' || data.status === 'completed' || data.status === 'error') {
        if (data.overall_status === 'completed' || data.status === 'completed') {
           // Avoid race condition with destDirRef by checking backend's destinations
           const dests = data.destinations ? Object.keys(data.destinations) : []
           const targetDir = dests.length > 0 ? dests[0] : destDirRef.current
           loadMetadata(targetDir)
           if (data.description === "Stills Preview Extracted!") {
             setActiveTab(6)
           }
        }
      }
    }
    
    return () => {
      if (ws.current) ws.current.close()
    }
  }, []) // Empty deps: only create connection once on mount

  // Subscribe to job_id changes
  useEffect(() => {
    if (jobId && ws.current && ws.current.readyState === WebSocket.OPEN) {
      ws.current.send(JSON.stringify({ job_id: jobId }))
    }
  }, [jobId])

  const openPicker = (target) => {
    setPickerTarget(target)
    setPickerOpen(true)
  }

  const handlePickerSelect = async (path) => {
    if (pickerTarget === 'src') setSrcDir(path)
    if (pickerTarget === 'dest') {
      setDestDir(path)
      setReportsAvailable(false) // reset reports when changing dest
      loadMetadata(path) // Try loading metadata if it already exists
    }
    if (pickerTarget.startsWith('add_dest_')) {
      const idx = parseInt(pickerTarget.split('_')[2], 10);
      setAdditionalDestDirs(prev => {
        const next = [...prev];
        next[idx] = path;
        return next;
      });
    }
    if (pickerTarget === 'lut') setLutDir(path)
    if (pickerTarget === 'lut2') setLut2Dir(path)
    if (pickerTarget.startsWith('lut_card_')) {
      const cardName = pickerTarget.replace('lut_card_', '');
      handleCardLutChange(cardName, 'path', path);
    }
    if (pickerTarget === 'root') setProjectRoot(path)
    if (pickerTarget === 'new_project_base') setNewProjectBaseDir(path)
    if (pickerTarget === 'fcp_export') {
      handleFcpExport(path);
    }
    if (pickerTarget === 'export_reports_dest') {
      await handleCopyReports(path);
    }
    if (pickerTarget === 'move_existing_project') {
      const targetDir = path;
      if (targetDir && targetDir !== destDir) {
        try {
          const moveRes = await fetch("http://127.0.0.1:8000/api/clips/move", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ source_dir: destDir, target_dir: targetDir, clip_names: selectedClips })
          });
          if (moveRes.ok) {
            setSelectedClips([]); 
            loadMetadata(destDir); 
            alert("Clips successfully moved to " + targetDir);
          } else {
            const err = await moveRes.json().catch(() => ({}));
            alert("Failed to move clips: " + (err.detail || moveRes.statusText));
          }
        } catch (e) { alert("Error moving clips."); }
      }
    }
    setPickerOpen(false)
  }
  
  const handleOpenReport = async (reportType) => {
    if (!destDir) return;
    try {
      const res = await fetch('http://127.0.0.1:8000/api/reports/open', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dest_dir: destDir, report_type: reportType })
      });
      if (!res.ok) {
        const data = await res.json();
        alert("Failed to open report: " + (data.detail || "Unknown error"));
      }
    } catch (e) {
      console.error(e);
      alert("Error opening report.");
    }
  }

  const handleCopyReports = async (targetPath) => {
    if (!destDir || !targetPath) return;
    alert("Copying reports to " + targetPath + "...");
    try {
      const res = await fetch('http://127.0.0.1:8000/api/reports/copy', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dest_dir: destDir, target_dir: targetPath })
      });
      if (res.ok) {
        const data = await res.json();
        alert("Reports successfully copied to: " + data.copied_to);
      } else {
        const data = await res.json();
        alert("Copy failed: " + (data.detail || "Unknown error"));
      }
    } catch (e) {
      console.error(e);
      alert("Error copying reports.");
    }
  }

  const handleFcpExport = async (targetPath) => {
    if (!destDir || !targetPath) return;
    alert("Exporting FCPXML to selected folder...");
    try {
      const res = await fetch('http://127.0.0.1:8000/api/export_fcp', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dest_dir: destDir, target_dir: targetPath })
      });
      if (res.ok) {
        alert("FCPXML Exported Successfully to " + targetPath);
      } else {
        alert("Export failed.");
      }
    } catch (e) {
      console.error(e);
      alert("Error exporting XML.");
    }
  }

  const loadMetadata = async (dir) => {
    console.log('[LOAD_META] called with dir:', dir)
    if (!dir) { console.log('[LOAD_META] no dir, returning'); return }
    setLoadingClips(true)
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/metadata?dest_dir=${encodeURIComponent(dir)}`)
      console.log('[LOAD_META] fetch status:', res.status)
      if (res.ok) {
        const data = await res.json()
        console.log('[LOAD_META] clips received:', data.clips?.length)
        setClips(data.clips || [])
        if (data.project_metadata) {
          setProjectTitle(data.project_metadata.project_title || '')
          setProjectType(data.project_metadata.project_type || 'movie')
          setEpisode(data.project_metadata.episode || '')
          setDirector(data.project_metadata.director || '')
          setDop(data.project_metadata.dop || '')
          setLoader(data.project_metadata.loader || '')
          setShootDate(data.project_metadata.shoot_date || new Date().toISOString().split('T')[0])
          setLocation(data.project_metadata.location || '')
          
          if (data.project_metadata.project_title) {
            addToRecentProjects(dir, data.project_metadata.project_title)
          }
        }
        // Check if reports already exist for this project folder
        if (data.has_reports) {
          setReportsAvailable(true)
          setReportCacheBuster(Date.now())
        }
      } else {
        setClips([])
      }
    } catch (e) {
      console.error(e)
    }
    setLoadingClips(false)
  }

  const handleIngest = async () => {
    if (!srcDir || !destDir) return
    if (!projectTitle || projectTitle.trim() === '') {
      alert("Please enter a Project Title (Metadata tab) before starting ingestion.")
      return
    }
    try {
      setProgressState({ overall_status: 'running', status: 'running', progress: 0, description: 'Initializing ingest...' })
      setJobId(null)
      const allDests = Array.from(new Set([destDir, ...additionalDestDirs.filter(d => d.trim() !== '')]))
      
      const res = await fetch('http://127.0.0.1:8000/api/ingest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ 
          src_dir: srcDir, 
          dest_dirs: allDests,
          project_title: projectTitle,
          project_type: projectType,
          episode: projectType === 'series' ? episode : '',
          project_code: projectCode,
          director: director,
          dop: dop,
          loader: loader,
          shoot_date: shootDate || new Date().toISOString().split('T')[0],
          location: location,
          ingest_type: ingestType,
          card_name: cardName
        })
      })
      const data = await res.json()
      if (res.ok) {
        const jobId = data.job_id
        const projectDir = data.project_dir
        setJobId(jobId)
        if (projectDir) {
          setDestDir(projectDir)
          destDirRef.current = projectDir
        }
        
        // Poll /api/status/{job_id} directly — do not rely on WebSocket timing
        // The ingest can finish before WS subscription is set up, causing "completed" to be missed
        const pollStatus = async () => {
          try {
            const statusRes = await fetch(`http://127.0.0.1:8000/api/status/${jobId}`)
            if (statusRes.ok) {
              const state = await statusRes.json()
              console.log('[POLL] state:', state.overall_status, '| projectDir:', projectDir)
              setProgressState(state)
              if (state.overall_status === 'completed' || state.status === 'completed') {
                // Ingest done — load metadata to enable Transcode button
                console.log('[POLL] COMPLETED! Calling loadMetadata with:', projectDir)
                await loadMetadata(projectDir)
                console.log('[POLL] loadMetadata done')
                return // stop polling
              } else if (state.overall_status === 'error' || state.status === 'error') {
                return // stop polling on error too
              }
            }
          } catch (e) {
            console.error('Polling error:', e)
          }
          setTimeout(pollStatus, 600) // retry after 600ms
        }
        setTimeout(pollStatus, 500) // start polling after 500ms
      } else {
        alert("Ingestion Error: " + (data.detail || "Unknown error"))
      }
    } catch (e) {
      console.error(e)
      alert("Network Error starting ingestion.")
    }
  }


  const handleTagUpdate = async (clipId, field, value) => {
    const updatedClips = clips.map(c => 
      c.id === clipId ? { ...c, [field]: value } : c
    )
    setClips(updatedClips)
    
    // Save to backend
    await fetch('http://127.0.0.1:8000/api/tag', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        dest_dir: destDir,
        clip_id: clipId,
        [field]: value
      })
    })
  }

  const handleScanDatabase = async () => {
    if (!projectRoot) return
    setScanningDb(true)
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/database/scan?project_root=${encodeURIComponent(projectRoot)}`)
      if (res.ok) {
        const data = await res.json()
        setDbClips(data.clips || [])
      }
    } catch (e) {
      console.error(e)
    } finally {
      setScanningDb(false)
    }
  }

  const handleCancelTranscode = async () => {
    if (!jobIdRef.current) return;
    try {
      await fetch("http://127.0.0.1:8000/api/transcode/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: jobIdRef.current })
      });
      // The backend will gracefully stop and update progressState
    } catch (e) {
      console.error(e);
    }
  }

  const handleTranscode = async () => {
    if (!destDir) return
    
    if (projectType === 'series') {
      // For Series: each card MUST have an embedded LUT (auto or manual)
      const missingCardLut = selectedCards.some(card => {
        const lut = cardLutMap[card];
        return !lut || lut.mode === 'none' || ((lut.mode === 'custom' || lut.mode === 'selected' || lut.mode === 'manual') && !lut.path);
      });
      if (missingCardLut) {
        alert("FATAL ERROR: Tipe proyek adalah 'Series'. Penggunaan LUT tertanam (Embedded LUT) per card bersifat Wajib. Silakan pilih LUT untuk setiap card (Auto-detect / Browse) sebelum melakukan transcode.");
        return;
      }
      // LUT 1 (stills preview) is OPTIONAL if all cards already have embedded LUT
      // No blocking validation here - stills will just use embedded LUT from proxy
    }

    if (selectedCards.length === 0) {
      alert("Please select at least one card to transcode.");
      return;
    }

    const res = await fetch('http://127.0.0.1:8000/api/transcode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 
        dest_dir: destDir, 
        lut: lutDir || null, 
        lut2: lut2Dir || null, 
        engine: engine,
        project_type: projectType,
        project_title: projectTitle,
        director: director,
        dop: dop,
        loader: loader,
        shoot_date: shootDate,
        location: location,
        thermal_safe: thermalSafe,
        proxy_structure: renameProxy ? proxyStructure : "by_card",
        stills_structure: renameProxy ? stillsStructure : "by_card",
        quality: transcodeQuality,
        resolution: transcodeResolution,
        skip_existing: skipExisting,
        selected_cards: selectedCards,
        card_lut_map: cardLutMap
      })
    })
    let data;
    try {
      data = await res.json();
    } catch (e) {
      alert("Transcode Request Failed! Backend error (500). Cek terminal server.");
      return;
    }
    if (res.ok) {
      setJobId(data.job_id)
    } else {
      alert("Transcode Error: " + (data.detail || "Unknown error"))
    }
  }

  const handlePreviewStills = async () => {
    if (!destDir) return
    
    if (selectedCards.length === 0) {
      alert("Please select at least one card to preview stills.");
      return;
    }

    const res = await fetch('http://127.0.0.1:8000/api/transcode/preview_stills', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 
        dest_dir: destDir, 
        lut: lutDir || null, 
        lut2: lut2Dir || null,
        project_type: projectType,
        stills_structure: renameProxy ? stillsStructure : "by_card",
        selected_cards: selectedCards,
        card_lut_map: cardLutMap,
        skip_existing: skipExisting
      })
    })
    let data;
    try {
      data = await res.json()
    } catch (e) {
      alert("Preview Stills Request Failed! Backend error (500).");
      return;
    }
    if (res.ok) {
      setStillsGenerated(true)
      setJobId(data.job_id) // We'll reuse the job progress UI for this
    } else {
      alert("Preview Stills Error: " + (data.detail || "Unknown error"))
    }
  }

  const handleExport = async () => {
    if (!destDir) return
    const res = await fetch('http://127.0.0.1:8000/api/export_organized', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 
        dest_dir: destDir,
        project_title: projectTitle,
        project_prefix: projectCode,
        director: director,
        dop: dop,
        loader: loader,
        shoot_date: shootDate,
        location: location,
        clips: clips
      })
    })
    const data = await res.json()
    if (data.job_id) {
      setJobId(data.job_id)
      
      const pollProgress = async () => {
        try {
          const pRes = await fetch(`http://127.0.0.1:8000/api/status/${data.job_id}`)
          const pState = await pRes.json()
          if (pState.status === 'completed') {
            setJobId(null)
            alert("Export successful!")
            setReportsAvailable(true)
            setReportCacheBuster(Date.now())
            loadMetadata(destDir) // refresh metadata because paths might have changed
          } else if (pState.status === 'error') {
            setJobId(null)
            alert("Export failed: " + pState.description)
          } else {
            setTimeout(pollProgress, 1000)
          }
        } catch (e) {
          setTimeout(pollProgress, 1000)
        }
      }
      pollProgress()
    } else {
      alert("Export failed to start.")
    }
  }

  const handleAutoSyncAudio = async () => {
    if (!destDir || isSyncing) return;
    setIsSyncing(true);
    try {
      const res = await fetch('http://127.0.0.1:8000/api/sync/auto', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dest_dir: destDir })
      });
      if (!res.ok) {
        const data = await res.json();
        alert("Sync error: " + (data.detail || "Unknown"));
        return;
      }
      const data = await res.json();
      alert(`Auto Sync completed! Synced ${data.synced_count} clips.`);
      
      // Reload clips to show sync metadata
      const fetchRes = await fetch(`http://127.0.0.1:8000/api/clips?dest_dir=${encodeURIComponent(destDir)}`);
      if (fetchRes.ok) {
        const clipsData = await fetchRes.json();
        setClips(clipsData);
      }
    } catch (e) {
      console.error(e);
      alert("Failed to run Auto Sync");
    } finally {
      setIsSyncing(false);
    }
  }

  const handleResolve = async () => {
    if (!destDir) return
    alert("Sending to DaVinci Resolve...")
    const res = await fetch('http://127.0.0.1:8000/api/resolve', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dest_dir: destDir, clips: clips })
    })
    const data = await res.json()
    if (res.ok) {
      alert("Sent to DaVinci Resolve successfully!\n" + (data.output || ''))
    } else {
      alert("Failed to send to Resolve: " + (data.detail || 'Unknown error'))
    }
  }


  const handlePreview = async (clipPath, monitor = 'primary') => {
    if (!clipPath) return;
    
    if (monitor === 'secondary' && window.pywebview && window.pywebview.api) {
      try {
        await window.pywebview.api.open_external_monitor(clipPath);
        return;
      } catch (e) {
        console.error("Failed to open on secondary monitor:", e);
      }
    }

    try {
      const res = await fetch('http://127.0.0.1:8000/api/preview', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ clip_path: clipPath, mode: 'fullscreen' })
      });
      if (!res.ok) {
        const data = await res.json();
        alert("Preview error: " + (data.detail || "Unknown"));
      }
    } catch (e) {
      console.error(e);
    }
  }

  const renderStatus = (rating) => {
    if (rating === 'OK') return <span className="status-indicator status-ok"></span>
    if (rating === 'ALT') return <span className="status-indicator status-alt"></span>
    if (rating === 'NG') return <span className="status-indicator status-ng"></span>
    return null
  }

  const handleQuit = async () => {
    if (confirm("Are you sure you want to quit LoaderFlow?")) {
      if (window.pywebview && window.pywebview.api) {
        window.pywebview.api.quit_app();
      } else {
        try {
          await fetch('http://127.0.0.1:8000/api/exit', { method: 'POST' });
        } catch (e) {
          console.error("Exit failed:", e);
        }
        window.close();
      }
    }
  }

  return (
    <>
      {splashState !== 'gone' && (
        <div className={`splash-screen ${splashState === 'flying' ? 'hide' : ''}`}>
          <img src="/logo.png" alt="LoaderFlow Logo" className="splash-logo" />
          <div className="splash-status">
            <span className="spinner"></span>
            {splashText}
          </div>
        </div>
      )}
      
      {trialStatus?.expired && (
        <div className="trial-expired-overlay">
          <div className="trial-expired-content">
            <div style={{fontSize: '48px', marginBottom: '20px'}}>⚠️</div>
            <h1 style={{color: '#ff4444', marginBottom: '10px'}}>Trial Expired</h1>
            <p style={{color: '#ccc', marginBottom: '30px', fontSize: '16px', lineHeight: '1.5'}}>
              Your 30-day trial for LoaderFlow has expired.<br/>
              Please purchase a license to continue using the application.
            </p>
            <button onClick={handleQuit} className="btn btn-danger" style={{padding: '12px 30px', fontSize: '16px'}}>
              ⏻ Quit App
            </button>
          </div>
        </div>
      )}

      <div className="app-container">      <div className="sidebar">
        <div className="sidebar-header" style={{ padding: '1.5rem', borderBottom: '1px solid var(--border-color)' }}>
          <h1 style={{ color: '#f97316', fontSize: '1.25rem', letterSpacing: '1px', display: 'flex', alignItems: 'center', gap: '0.5rem', margin: 0 }}>
            <img src="/favicon.png" alt="Logo" style={{ height: '1.2em' }} />
            LOADERFLOW
          </h1>
          <div className="subtitle" style={{ color: '#6b7280', fontSize: '0.65rem', letterSpacing: '2px', marginTop: '0.5rem', fontWeight: 600 }}>DATA PROTECTION SUITE</div>
        </div>
        
        <div className="active-project-box" style={{ padding: '1.5rem', borderBottom: '1px solid var(--border-color)' }}>
          <div className="active-project-label" style={{ color: '#f97316', fontSize: '0.7rem', fontWeight: 700, letterSpacing: '1px', marginBottom: '0.5rem' }}>CURRENT PROJECT</div>
          <div className="active-project-title" title={destDir} style={{ fontSize: '1.1rem', fontWeight: 600, color: '#f3f4f6', marginBottom: '1rem' }}>
            {projectTitle ? projectTitle : "No Project Loaded"}
          </div>
          <button 
            className="btn btn-secondary btn-sm" 
            style={{ width: '100%', fontSize: '0.75rem', padding: '0.6rem', background: '#262626', border: 'none', color: '#d1d5db', fontWeight: 600, letterSpacing: '1px' }}
            onClick={() => { setPickerTarget('dest'); setPickerOpen(true); }}
          >
            BROWSE PROJECT...
          </button>
        </div>
        
        {recentProjects.length > 0 && (
          <div className="recent-projects-box" style={{ padding: '1rem 1.5rem', borderBottom: '1px solid var(--border-color)' }}>
            <div className="active-project-label" style={{ color: '#6b7280', fontSize: '0.7rem', fontWeight: 700, letterSpacing: '1px', marginBottom: '0.5rem' }}>RECENT PROJECTS</div>
            {recentProjects.map((p, idx) => (
              <div 
                key={idx} 
                className="recent-project-item" 
                onClick={() => {
                  setDestDir(p.dir)
                  setReportsAvailable(false)
                  loadMetadata(p.dir)
                  setActiveTab(1)
                }}
                title={p.dir}
                style={{ marginBottom: '0.5rem', cursor: 'pointer', padding: '0.5rem', borderRadius: '4px', background: 'rgba(255,255,255,0.02)' }}
              >
                <div className="recent-project-title" style={{ fontSize: '0.85rem', color: '#e5e7eb' }}>{p.title}</div>
                <div className="recent-project-dir" style={{ fontSize: '0.7rem', color: '#6b7280' }}>{p.dir.split('/').pop()}</div>
              </div>
            ))}
          </div>
        )}
        
        <div className="tabs-container" style={{ padding: '1.5rem 0', flex: 1, display: 'flex', flexDirection: 'column' }}>
          <button className={`tab-button ${activeTab === 1 ? 'active' : ''}`} onClick={() => setActiveTab(1)}>📝 PROJECT</button>
          <button className={`tab-button ${activeTab === 2 ? 'active' : ''}`} disabled={!(projectTitle && (projectType !== 'series' || episode))} onClick={() => setActiveTab(2)}>⚙️ INGEST</button>
          <button className={`tab-button ${activeTab === 3 ? 'active' : ''}`} disabled={!(projectTitle && (projectType !== 'series' || episode)) || clips.length === 0} onClick={() => setActiveTab(3)}>🎞️ TRANSCODE</button>
          <button className={`tab-button ${activeTab === 4 ? 'active' : ''}`} disabled={!(projectTitle && (projectType !== 'series' || episode)) || clips.length === 0} onClick={() => setActiveTab(4)}>🔍 PREPARATION</button>
          <button className={`tab-button ${activeTab === 5 ? 'active' : ''}`} disabled={!(projectTitle && (projectType !== 'series' || episode)) || clips.length === 0} onClick={() => setActiveTab(5)}>📊 SHOOT LIST</button>
          <button className={`tab-button ${activeTab === 6 ? 'active' : ''}`} disabled={!(projectTitle && (projectType !== 'series' || episode)) || clips.length === 0} onClick={() => setActiveTab(6)}>🖼️ GALERY</button>
          <button className={`tab-button ${activeTab === 7 ? 'active' : ''}`} disabled={!(projectTitle && (projectType !== 'series' || episode))} onClick={() => setActiveTab(7)}>🔍 SEARCH CLIP</button>
          
          <div style={{ flex: 1 }}></div>
          
          <button id="btn-settings" className="tab-button" onClick={() => setSettingsOpen(true)} style={{ marginTop: 'auto', borderTop: '1px solid var(--border-color)', padding: '1rem 1.5rem', background: 'transparent' }}>
            ⚙️ PREFERENCE
          </button>
        </div>
        
        <div className="sidebar-footer" style={{ padding: '1.5rem', borderTop: '1px solid var(--border-color)', background: '#111' }}>
          <div style={{ textAlign: 'center', marginBottom: '15px', color: '#f97316', fontSize: '11px', fontWeight: '800', letterSpacing: '1px' }}>
            TRIAL: {trialStatus?.days_remaining || 0} DAYS LEFT
          </div>
          <button onClick={handleQuit} className="btn btn-danger" style={{ width: '100%', marginBottom: '15px', background: '#262626', color: '#9ca3af', border: '1px solid #374151', padding: '0.6rem', fontSize: '0.8rem', letterSpacing: '1px' }}>
            ⏻ QUIT APP
          </button>
        </div>
      </div>

      <div className="main-content">
        {activeTab === 1 && (
          <div className="panel">
            <div className="panel-header">
              <span className="panel-header-icon">📝</span>
              <h2>Project Metadata</h2>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
              <div className="form-group" style={{ gridColumn: '1 / -1', display: 'flex', gap: '2rem', padding: '0.5rem 0' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', color: 'var(--text-main)' }}>
                  <input type="radio" name="projectType" value="movie" checked={projectType === 'movie'} onChange={(e) => setProjectType(e.target.value)} />
                  🎬 Feature Film / Movie
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', color: 'var(--text-main)' }}>
                  <input type="radio" name="projectType" value="series" checked={projectType === 'series'} onChange={(e) => setProjectType(e.target.value)} />
                  📺 Series / Miniseries
                </label>
              </div>
              <div className="form-group" style={{ gridColumn: projectType === 'series' ? '1 / 2' : '1 / -1' }}>
                <label>Project Title / Judul Film <span style={{ marginLeft: '0.5rem', color: 'var(--accent)', fontFamily: 'var(--font-mono)', fontSize: '0.875rem' }}>[{projectCode}]</span></label>
                <input type="text" value={projectTitle} onChange={e => setProjectTitle(e.target.value)} placeholder="e.g. Misteri Bakul Nasi" />
              </div>
              {projectType === 'series' && (
                <div className="form-group">
                  <label>Episode</label>
                  <input type="text" value={episode} onChange={e => setEpisode(e.target.value)} placeholder="e.g. 01" />
                </div>
              )}
              <div className="form-group">
                <label>Director / Sutradara</label>
                <input type="text" value={director} onChange={e => setDirector(e.target.value)} placeholder="Director Name" />
              </div>
              <div className="form-group">
                <label>DoP</label>
                <input type="text" value={dop} onChange={e => setDop(e.target.value)} placeholder="DoP Name" />
              </div>
              <div className="form-group">
                <label>Loader / DIT</label>
                <input type="text" value={loader} onChange={e => setLoader(e.target.value)} placeholder="Loader Name" />
              </div>
              <div className="form-group">
                <label>Shoot Date</label>
                <input type="date" value={shootDate} onChange={e => setShootDate(e.target.value)} />
              </div>
              <div className="form-group">
                <label>Location / Lokasi</label>
                <input type="text" value={location} onChange={e => setLocation(e.target.value)} placeholder="Shoot Location" />
              </div>
            </div>
          </div>
        )}

        {activeTab === 2 && (
          <div className="panel">
            <div className="panel-header">
              <span className="panel-header-icon">🛡️</span>
              <h2>Workspace Setup</h2>
            </div>
            <div className="form-group">
              <label>Ingest Type</label>
              <div className="input-row" style={{ gap: '1.5rem', color: 'var(--text-muted)' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  <input type="radio" name="ingestType" value="camera" checked={ingestType === 'camera'} onChange={() => setIngestType('camera')} />
                  📹 Camera Card (Video)
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  <input type="radio" name="ingestType" value="sound" checked={ingestType === 'sound'} onChange={() => setIngestType('sound')} />
                  🎧 Sound Card (Audio WAV)
                </label>
              </div>
            </div>
            <div className="form-group">
              <label>{ingestType === 'camera' ? 'Source Camera Card (src)' : 'Source Sound Card (src)'}</label>
              <div className="input-row">
                <input type="text" value={srcDir} readOnly placeholder="Select source directory..." />
                <button className="btn btn-secondary" onClick={() => openPicker('src')}>Browse</button>
              </div>
            </div>
            <div className="form-group">
              <label>Source Card Name / Number</label>
              <input type="text" value={cardName} onChange={e => setCardName(e.target.value)} placeholder="e.g. Card_A001" />
            </div>
            
            <div className="form-group">
              <label>Primary Ingest Destination (dest 1)</label>
              <div className="input-row">
                <input type="text" value={destDir} readOnly placeholder="Select destination directory..." />
                <button className="btn btn-secondary" onClick={() => openPicker('dest')}>Browse</button>
              </div>
              {destDir && projectTitle && (
                <div style={{ marginTop: '0.75rem', fontSize: '0.85rem', color: 'var(--text-muted)', background: 'var(--bg-main)', padding: '0.5rem 0.75rem', borderRadius: '4px', borderLeft: '3px solid var(--accent)' }}>
                  <div style={{ marginBottom: '0.25rem', fontSize: '0.75rem', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Final Ingest Path Preview:</div>
                  <span style={{ color: 'var(--text-main)', fontFamily: 'var(--font-mono)', wordBreak: 'break-all' }}>
                    {(() => {
                      const safeTitle = projectTitle.replace(/ /g, '_')
                      let p = destDir
                      
                      if (projectType === 'series' && episode) {
                        const safeEpisode = episode.replace(/ /g, '_')
                        const expectedEpisodeName = `${projectCode}_Eps${safeEpisode}`
                        
                        const parts = p.split('/')
                        const lastPart = parts[parts.length - 1]
                        const secondToLast = parts.length > 1 ? parts[parts.length - 2] : ''
                        
                        if (lastPart === expectedEpisodeName && secondToLast === safeTitle) {
                          // Already correct
                        } else {
                          p += `/${safeTitle}/${expectedEpisodeName}`
                        }
                      } else {
                        const parts = p.split('/')
                        const lastPart = parts[parts.length - 1]
                        if (lastPart !== safeTitle) {
                          p += `/${safeTitle}`
                        }
                      }
                      
                      if (cardName) {
                        const safeCardName = cardName.replace(/ /g, '_')
                        p += `/${ingestType === 'sound' ? 'ingested_audio' : 'ingested_raw'}/${safeCardName}`
                      }
                      return p
                    })()}
                  </span>
                </div>
              )}
            </div>

            <div className="form-group">
              <label style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span>Backup Destinations (Paralel Ingest)</span>
                <button 
                  className="btn btn-secondary" 
                  style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                  onClick={() => setAdditionalDestDirs(prev => [...prev, ""])}
                >
                  + Add Backup Drive
                </button>
              </label>
              
              {additionalDestDirs.map((dir, idx) => (
                <div className="input-row" style={{ marginTop: '0.5rem' }} key={idx}>
                  <input type="text" value={dir} readOnly placeholder={`Select backup destination ${idx + 2}...`} />
                  <button className="btn btn-secondary" onClick={() => openPicker(`add_dest_${idx}`)}>Browse</button>
                  <button 
                    className="btn btn-secondary" 
                    style={{ color: 'var(--danger)', borderColor: 'var(--danger)', padding: '0.5rem' }}
                    onClick={() => setAdditionalDestDirs(prev => prev.filter((_, i) => i !== idx))}
                  >
                    X
                  </button>
                </div>
              ))}
            </div>


            
            <button 
              className="btn btn-primary" 
              onClick={handleIngest} 
              disabled={!srcDir || !destDir || (progressState && progressState.status === 'running')}
            >
              🚀 Start Ingestion
            </button>

            {progressState && (progressState.overall_status === 'running' || progressState.overall_status === 'error' || progressState.status === 'running') && (
              <div className="progress-container" style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                {progressState.destinations ? (
                  Object.entries(progressState.destinations).map(([dest, info], idx) => (
                    <div key={idx} style={{ background: 'var(--bg-main)', padding: '0.75rem', borderRadius: '4px' }}>
                      <div className="progress-text" style={{ fontSize: '0.85rem', marginBottom: '0.25rem' }}>
                        <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', maxWidth: '80%' }}>
                          <strong>
                            {(() => {
                              if (dest.startsWith('/Volumes/')) {
                                const p = dest.split('/');
                                return p.length > 2 ? p[2] : dest;
                              }
                              if (dest.match(/^[a-zA-Z]:[\\/]/)) {
                                return dest.substring(0, 2);
                              }
                              const p = dest.split(/[/\\]/);
                              return p[p.length - 1] || dest;
                            })()}:
                          </strong> {info.description}
                        </span>
                        <span>{Math.round(info.progress)}%</span>
                      </div>
                      <div className="progress-bar-bg" style={{ height: '6px' }}>
                        <div 
                          className="progress-bar-fill" 
                          style={{ width: `${info.progress}%`, background: info.status === 'error' ? 'var(--danger)' : 'var(--accent)' }}
                        ></div>
                      </div>
                    </div>
                  ))
                ) : (
                  <div>
                    <div className="progress-text">
                      <span>{progressState.description}</span>
                      <span>{Math.round(progressState.progress || 0)}%</span>
                    </div>
                    <div className="progress-bar-bg">
                      <div 
                        className="progress-bar-fill" 
                        style={{ width: `${progressState.progress || 0}%`, background: progressState.status === 'error' ? 'var(--danger)' : 'var(--accent)' }}
                      ></div>
                    </div>
                  </div>
                )}
              </div>
            )}
            
              </div>

            
            )}


            
            {activeTab === 3 && (

            
              <div className="panel">

            
                <div style={{ paddingTop: '0' }}>

            
                  <div className="panel-header" style={{ marginBottom: '1rem' }}>

            
                    <span className="panel-header-icon">🔄</span>

            
                    <h2>Post-Ingest Transcode</h2>
              </div>
              <div style={{ display: 'flex', gap: '1.5rem', marginBottom: '1.5rem', color: 'var(--text-muted)', fontSize: '0.875rem', flexWrap: 'wrap' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  Proxy Structure:
                  <select value={proxyStructure} onChange={(e) => setProxyStructure(e.target.value)} disabled={!renameProxy} style={{ padding: '0.35rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}>
                    <option value="flat">Flat (1 folder)</option>
                    <option value="by_card">By Card (e.g. Card_A/)</option>
                    <option value="by_scene_take">By Scene & Take (Smart Symlink)</option>
                  </select>
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  Stills Structure:
                  <select value={stillsStructure} onChange={(e) => setStillsStructure(e.target.value)} disabled={!renameProxy} style={{ padding: '0.35rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}>
                    <option value="flat">Flat (1 folder)</option>
                    <option value="by_card">By Card (e.g. Card_A/)</option>
                    <option value="by_scene_take">By Scene & Take</option>
                  </select>
                </label>
              </div>
              <div style={{ display: 'flex', gap: '1.5rem', marginBottom: '1.5rem', color: 'var(--text-muted)', fontSize: '0.875rem', flexWrap: 'wrap' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  <input type="checkbox" checked={renameProxy} onChange={(e) => setRenameProxy(e.target.checked)} />
                  Rename output using metadata (Card_Scene_Shot_Take)
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  <input type="checkbox" checked={thermalSafe} onChange={(e) => setThermalSafe(e.target.checked)} />
                  Thermal Safe Mode (Limit CPU Load)
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  Resolution:
                  <select value={transcodeResolution} onChange={(e) => setTranscodeResolution(e.target.value)} style={{ padding: '0.35rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}>
                    <option value="720p">HD (720p)</option>
                    <option value="1080p">FHD (1080p)</option>
                    <option value="2k">2K</option>
                    <option value="4k">4K</option>
                    <option value="same">Same as Source</option>
                  </select>
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  Codec:
                  <select 
                    value={transcodeQuality} 
                    onChange={(e) => {
                      const val = e.target.value;
                      setTranscodeQuality(val);
                      if (val === 'prores_proxy' || val === 'dnxhr_lb') {
                        setTranscodeResolution('1080p');
                      } else {
                        setTranscodeResolution('same');
                      }
                    }} 
                    style={{ padding: '0.35rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}
                  >
                    <optgroup label="Apple ProRes">
                      <option value="prores_proxy">ProRes Proxy</option>
                      <option value="prores_lt">ProRes 422 LT</option>
                      <option value="prores_sq">ProRes 422</option>
                      <option value="prores_hq">ProRes 422 HQ</option>
                      <option value="prores_4444">ProRes 4444</option>
                    </optgroup>
                    <optgroup label="Avid DNxHR">
                      <option value="dnxhr_lb">DNxHR LB (Proxy)</option>
                      <option value="dnxhr_sq">DNxHR SQ (LT)</option>
                      <option value="dnxhr_hq">DNxHR HQ (SQ)</option>
                      <option value="dnxhr_hqx">DNxHR HQX (HQ)</option>
                      <option value="dnxhr_444">DNxHR 444 (4444)</option>
                    </optgroup>
                  </select>
                </label>
              </div>
            <div className="form-group">
              <label>
                3D LUT 1 (.cube) 
                {projectType === 'series' ? 
                  <span style={{ color: 'var(--text-muted)', marginLeft: '0.5rem' }}>(Untuk Stills Preview — Opsional jika sudah set Embedded LUT per card)</span> : 
                  <span style={{ color: 'var(--text-muted)', marginLeft: '0.5rem' }}>(Optional)</span>
                }
              </label>
              <div className="input-row" style={{ flexDirection: 'column', alignItems: 'stretch' }}>
                <select 
                  className="form-control"
                  value={lutDir && !availableLuts.find(l => l.path === lutDir) ? 'custom_file' : lutDir} 
                  onChange={(e) => {
                    const val = e.target.value;
                    if (val === 'custom_file') openPicker('lut');
                    else setLutDir(val);
                  }}
                  style={{ width: '100%', padding: '0.75rem', background: '#1c1c1e', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '6px' }}
                >
                  <option value="">None (Optional)</option>
                  {availableLuts.map((lut, i) => (
                    <option key={i} value={lut.path}>{lut.name}</option>
                  ))}
                  <option value="custom_file">Custom LUT File...</option>
                </select>
                {lutDir && !availableLuts.find(l => l.path === lutDir) && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '0.5rem' }}>
                    <input type="text" value={lutDir} readOnly style={{ flex: 1, fontSize: '0.8rem', padding: '0.5rem' }} />
                    <button className="btn btn-secondary" onClick={() => openPicker('lut')}>Browse</button>
                    <button className="btn btn-secondary" onClick={() => setLutDir('')}>Clear</button>
                  </div>
                )}
              </div>
            </div>
            <div className="form-group">
              <label>Compare 3D LUT 2 (.cube) (Optional)</label>
              <div className="input-row" style={{ flexDirection: 'column', alignItems: 'stretch' }}>
                <select 
                  className="form-control"
                  value={lut2Dir && !availableLuts.find(l => l.path === lut2Dir) ? 'custom_file' : lut2Dir} 
                  onChange={(e) => {
                    const val = e.target.value;
                    if (val === 'custom_file') openPicker('lut2');
                    else setLut2Dir(val);
                  }}
                  style={{ width: '100%', padding: '0.75rem', background: '#1c1c1e', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '6px' }}
                >
                  <option value="">None (Optional)</option>
                  {availableLuts.map((lut, i) => (
                    <option key={i} value={lut.path}>{lut.name}</option>
                  ))}
                  <option value="custom_file">Custom LUT File...</option>
                </select>
                {lut2Dir && !availableLuts.find(l => l.path === lut2Dir) && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '0.5rem' }}>
                    <input type="text" value={lut2Dir} readOnly style={{ flex: 1, fontSize: '0.8rem', padding: '0.5rem' }} />
                    <button className="btn btn-secondary" onClick={() => openPicker('lut2')}>Browse</button>
                    <button className="btn btn-secondary" onClick={() => setLut2Dir('')}>Clear</button>
                  </div>
                )}
              </div>
            </div>
            
            <div className="form-group" style={{ marginTop: '1rem', marginBottom: '1.5rem' }}>
              <button className="btn btn-secondary" style={{ width: '100%', padding: '0.75rem', fontWeight: 'bold' }} onClick={handlePreviewStills} disabled={progressState?.status === 'running' || isSyncing}>
                👁️ Preview LUT to Stills (Instant)
              </button>
              <p style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '8px', textAlign: 'center' }}>Extracts stills with LUT applied immediately without transcoding the video.</p>
            </div>
            
            <div className="form-group">
              <label>Transcode Engine</label>
              <div className="input-row" style={{ gap: '1.5rem', color: 'var(--text-muted)' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  <input type="radio" name="engine" value="ffmpeg" checked={engine === 'ffmpeg'} onChange={() => setEngine('ffmpeg')} />
                  FFmpeg (Fast, Standard)
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  <input type="radio" name="engine" value="resolve" checked={engine === 'resolve'} onChange={() => setEngine('resolve')} />
                  DaVinci Resolve (All RAW Formats)
                </label>
              </div>
            </div>
              {availableCards.length > 0 && (
                <div className="form-group" style={{ marginTop: '1rem' }}>
                  <label>Cards to Transcode</label>
                  <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
                    <button className="btn btn-secondary" style={{ padding: '0.2rem 0.5rem', fontSize: '0.8rem' }} onClick={() => setSelectedCards(availableCards)}>Select All</button>
                    <button className="btn btn-secondary" style={{ padding: '0.2rem 0.5rem', fontSize: '0.8rem' }} onClick={() => setSelectedCards([])}>Deselect All</button>
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', background: 'rgba(15, 23, 42, 0.5)', padding: '1rem', borderRadius: '4px', border: '1px solid var(--border-color)', maxHeight: '300px', overflowY: 'auto' }}>
                    {availableCards.map(card => {
                      const cardLut = cardLutMap[card] || { mode: 'none', path: '' };
                      return (
                        <div key={card} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '1rem', padding: '0.5rem', background: 'rgba(255,255,255,0.02)', borderRadius: '4px' }}>
                          <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', fontSize: '0.9rem' }}>
                            <input type="checkbox" checked={selectedCards.includes(card)} onChange={(e) => {
                              if (e.target.checked) setSelectedCards([...selectedCards, card]);
                              else setSelectedCards(selectedCards.filter(c => c !== card));
                            }} />
                            <span style={{ fontWeight: 'bold' }}>{card}</span>
                          </label>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.8rem', flex: 1, justifyContent: 'flex-end' }}>
                            <span style={{ color: 'var(--text-muted)' }}>Embedded LUT:</span>
                            <select 
                              value={cardLut.mode === 'selected' ? cardLut.path : cardLut.mode} 
                              onChange={(e) => {
                                const val = e.target.value;
                                if (val === 'none' || val === 'custom') {
                                  setCardLutMap(prev => ({ ...prev, [card]: { ...(prev[card] || {}), mode: val, path: '' } }));
                                } else {
                                  setCardLutMap(prev => ({ ...prev, [card]: { ...(prev[card] || {}), mode: 'selected', path: val } }));
                                }
                              }}
                              style={{ padding: '0.2rem', borderRadius: '4px', background: 'var(--bg-color)', color: 'var(--text-color)', border: '1px solid var(--border-color)', flex: 1, maxWidth: '600px' }}
                            >
                              <option value="none">None (As Source)</option>
                              {availableLuts.map((lut, i) => (
                                <option key={i} value={lut.path}>{lut.name}</option>
                              ))}
                              <option value="custom">Custom LUT File...</option>
                            </select>
                            {cardLut.mode === 'custom' && (
                              <div style={{ display: 'flex', alignItems: 'center', gap: '0.2rem' }}>
                                <input 
                                  type="text" 
                                  value={cardLut.path ? cardLut.path.split('/').pop() : ''} 
                                  title={cardLut.path}
                                  readOnly 
                                  placeholder="Select LUT..." 
                                  style={{ width: '120px', fontSize: '0.75rem', padding: '0.2rem' }} 
                                />
                                <button className="btn btn-secondary" style={{ padding: '0.2rem 0.4rem', fontSize: '0.75rem' }} onClick={() => {
                                  openPicker('lut_card_' + card);
                                }}>Browse</button>
                              </div>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
              
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '1.5rem', marginBottom: '1rem' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', fontWeight: 'bold' }}>
                  <input type="checkbox" checked={skipExisting} onChange={e => setSkipExisting(e.target.checked)} />
                  Skip Already Transcoded Clips (Resume)
                </label>
              </div>

              <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" onClick={handleAutoSyncAudio} disabled={progressState?.status === 'running' || clips.length === 0 || isSyncing} style={{ borderColor: isSyncing ? '#6b7280' : '#3b82f6', color: isSyncing ? '#6b7280' : '#3b82f6', cursor: isSyncing ? 'not-allowed' : 'pointer' }}>
                  {isSyncing ? '⏳ Syncing...' : '🔊 Auto Sync Audio'}
                </button>
                <button className="btn btn-secondary" onClick={handleTranscode} disabled={progressState?.status === 'running' || clips.length === 0}>🔄 {stillsGenerated ? "Transcode Video" : "Transcode & Stills"}</button>
              </div>

            {progressState && (progressState.overall_status === 'running' || progressState.overall_status === 'error' || progressState.status === 'running' || progressState.status === 'error') && progressState.progress !== undefined && (
              <div className="progress-container" style={{ marginTop: '1.5rem' }}>
                <div className="progress-text">
                  <span>{progressState.description}</span>
                  <span>{Math.round(progressState.progress)}%</span>
                </div>
                <div className="progress-bar-bg">
                  <div 
                    className="progress-bar-fill" 
                    style={{ width: `${progressState.progress || 0}%`, background: progressState.status === 'error' || progressState.overall_status === 'error' ? 'var(--danger)' : 'var(--accent)' }}
                  ></div>
                </div>
                {progressState.status === 'running' && (
                  <button className="btn btn-secondary" onClick={handleCancelTranscode} style={{ marginTop: '0.5rem', padding: '0.3rem 0.6rem', fontSize: '0.8rem', borderColor: 'var(--danger)', color: 'var(--danger)' }}>
                    ⏹ Stop Transcode
                  </button>
                )}
              </div>
            )}
            </div>
          </div>
        )}

        {activeTab === 4 && clips.length === 0 && (
          <div className="panel">
            <p className="text-muted font-mono">NO CLIPS AVAILABLE. GO TO WORKSPACE SETUP TO INGEST CARDS.</p>
          </div>
        )}

        {activeTab === 4 && clips.length > 0 && (
          <div className="panel">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '1.5rem', flexWrap: 'wrap', gap: '1rem' }}>
              <div>
                <div className="panel-header" style={{ marginBottom: '0.5rem' }}>
                  <span className="panel-header-icon">🎞️</span>
                  <h2>Clip Transcoded ({clips.length} Clips)</h2>
                </div>
              </div>
              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center' }}>
                {selectedClips.length > 0 && (
                  <div style={{ position: 'relative' }}>
                    <button 
                      className="btn btn-secondary" 
                      style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }} 
                      onClick={() => setShowMoveMenu(!showMoveMenu)}
                    >
                      🚚 MOVE {selectedClips.length} CLIPS TO...
                    </button>
                    {showMoveMenu && (
                      <>
                        <div 
                          style={{ position: 'fixed', top: 0, left: 0, right: 0, bottom: 0, zIndex: 40 }}
                          onClick={() => setShowMoveMenu(false)}
                        ></div>
                        <div style={{
                          position: 'absolute', top: '100%', left: 0, marginTop: '0.25rem',
                          background: 'var(--bg-main)', border: '1px solid var(--border-color)',
                          borderRadius: '4px', boxShadow: '0 4px 6px rgba(0,0,0,0.3)',
                          zIndex: 50, minWidth: '180px', overflow: 'hidden'
                        }}>
                          <div 
                            style={{ padding: '0.75rem 1rem', cursor: 'pointer', borderBottom: '1px solid var(--border-color)', color: 'var(--text-main)', fontSize: '0.85rem' }}
                            onMouseEnter={e => e.target.style.background = 'rgba(255,255,255,0.1)'}
                            onMouseLeave={e => e.target.style.background = 'transparent'}
                            onClick={() => {
                              setShowMoveMenu(false);
                              setNewProjectType('movie');
                              setNewProjectTitle('');
                              setNewProjectEpisode('');
                              setNewProjectBaseDir('');
                              setShowNewProjectModal(true);
                            }}
                          >
                            Create New Project
                          </div>
                          <div 
                            style={{ padding: '0.75rem 1rem', cursor: 'pointer', color: 'var(--text-main)', fontSize: '0.85rem' }}
                            onMouseEnter={e => e.target.style.background = 'rgba(255,255,255,0.1)'}
                            onMouseLeave={e => e.target.style.background = 'transparent'}
                            onClick={() => {
                              setShowMoveMenu(false);
                              openPicker('move_existing_project');
                            }}
                          >
                            Move to Project...
                          </div>
                        </div>
                      </>
                    )}
                  </div>
                )}
                <button className="btn btn-secondary" onClick={handleExport}>📄 Create Report</button>
              </div>
            </div>

            {progressState && (progressState.overall_status === 'running' || progressState.overall_status === 'error' || progressState.status === 'running' || progressState.status === 'error') && progressState.progress !== undefined && (
              <div className="progress-container" style={{ marginBottom: '1.5rem' }}>
                <div className="progress-text">
                  <span>{progressState.description}</span>
                  <span>{Math.round(progressState.progress)}%</span>
                </div>
                <div className="progress-bar-bg">
                  <div 
                    className="progress-bar-fill" 
                    style={{ width: `${progressState.progress || 0}%`, background: progressState.status === 'error' || progressState.overall_status === 'error' ? 'var(--danger)' : '' }}
                  ></div>
                </div>
              </div>
            )}
            
            {(() => {
              const groupedClips = clips.reduce((acc, clip) => {
                const groupKey = clip.card || clip.camera_brand || "Unknown Card";
                if (!acc[groupKey]) acc[groupKey] = [];
                acc[groupKey].push(clip);
                return acc;
              }, {});

              return Object.entries(groupedClips).map(([groupKey, groupClips]) => (
                <div key={groupKey} style={{ marginBottom: '2rem' }}>
                  <h3 style={{ borderBottom: '1px solid var(--border-color)', paddingBottom: '0.5rem', marginBottom: '1rem', color: 'var(--text-main)' }}>{groupKey}</h3>
                  <div className="clip-grid">
                    {groupClips.map(clip => (
                      <div className="clip-card" key={clip.id || clip.name}>
                        {playingClip === (clip.id || clip.name) && (clip.proxy_path || clip.proxy_path_symlink) ? (
                          <div style={{ position: 'relative', background: '#000' }}>
                            <video
                              src={`http://127.0.0.1:8000/api/preview?path=${encodeURIComponent(clip.proxy_path_symlink || clip.proxy_path)}`}
                              className="clip-img"
                              controls
                              autoPlay
                              style={{ width: '100%', display: 'block', maxHeight: '180px', objectFit: 'contain', background: '#000' }}
                              onEnded={() => setPlayingClip(null)}
                            />
                            <button
                              onClick={() => setPlayingClip(null)}
                              style={{ position: 'absolute', top: '4px', right: '4px', background: 'rgba(0,0,0,0.6)', border: 'none', color: 'white', borderRadius: '4px', padding: '2px 6px', cursor: 'pointer', fontSize: '0.7rem' }}
                            >✕</button>
                          </div>
                        ) : clip.still_path ? (
                          <div style={{ position: 'relative', cursor: (clip.proxy_path || clip.proxy_path_symlink) ? 'pointer' : 'default' }}
                            onClick={() => { if (clip.proxy_path || clip.proxy_path_symlink) setPlayingClip(clip.id || clip.name) }}
                          >
                            <img src={`http://127.0.0.1:8000/api/file?path=${encodeURIComponent(clip.still_path)}`} alt={clip.name} className="clip-img" />
                            {(clip.proxy_path || clip.proxy_path_symlink) && (
                              <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'rgba(0,0,0,0.35)', opacity: 0, transition: 'opacity 0.2s' }}
                                onMouseEnter={e => e.currentTarget.style.opacity = 1}
                                onMouseLeave={e => e.currentTarget.style.opacity = 0}
                              >
                                <span style={{ fontSize: '2.5rem' }}>▶</span>
                              </div>
                            )}
                          </div>
                        ) : clip.moved_to ? (
                          <div className="clip-img" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', flexDirection: 'column', color: '#64748b', background: '#0f172a', border: '1px dashed #334155' }}>
                            <span style={{ fontSize: '2rem', marginBottom: '0.5rem' }}>📦</span>
                            <span style={{ fontSize: '0.8rem', fontWeight: 600 }}>MOVED TO:</span>
                            <span style={{ fontSize: '0.9rem', color: '#f59e0b', textAlign: 'center', padding: '0 0.5rem' }}>{clip.moved_to}</span>
                          </div>
                        ) : (
                          <div className="clip-img" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#334155' }}>No Still Available</div>
                        )}
                        
                        <div className="clip-info">
                          <div className="clip-name" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                              <input 
                                type="checkbox" 
                                disabled={!!clip.moved_to}
                                checked={selectedClips.includes(clip.id || clip.name)}
                                onChange={(e) => {
                                  const id = clip.id || clip.name;
                                  if (e.target.checked) setSelectedClips([...selectedClips, id]);
                                  else setSelectedClips(selectedClips.filter(c => c !== id));
                                }}
                                style={{ transform: 'scale(1.2)' }}
                              />
                              {renderStatus(clip.rating)}
                              <div style={{ display: 'flex', flexDirection: 'column' }}>
                                <span>{clip.name}</span>
                                {clip.move_history && clip.move_history.length > 0 && (
                                  <span style={{ fontSize: '0.65rem', color: '#f59e0b', background: 'rgba(245,158,11,0.1)', padding: '0.1rem 0.3rem', borderRadius: '2px', marginTop: '2px' }}>
                                    from: {clip.move_history[clip.move_history.length - 1]}
                                  </span>
                                )}
                              </div>
                            </div>
                            {(clip.proxy_path || clip.proxy_path_symlink) && (
                              <div style={{ display: 'flex', gap: '0.25rem', marginLeft: '0.5rem' }}>
                                <button className="btn btn-secondary" style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }} onClick={() => handlePreview(clip.proxy_path_symlink || clip.proxy_path, 'primary')}>🖥️ Preview</button>
                                <button className="btn btn-secondary" style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem', backgroundColor: '#334155' }} onClick={() => handlePreview(clip.proxy_path_symlink || clip.proxy_path, 'secondary')}>📺 Ext Preview</button>
                              </div>
                            )}
                          </div>
                          <div className="clip-meta">
                            <span className="badge">{clip.resolution}</span>
                            <span className="badge">{clip.fps_str} fps</span>
                            <span className="badge">{clip.start_tc}</span>
                          </div>
                          
                          <div className="tagging-form">
                            <div className="input-row">
                              <input 
                                type="text" 
                                placeholder="Card" 
                                value={clip.card || ''} 
                                onChange={(e) => handleTagUpdate(clip.id, 'card', e.target.value)}
                                disabled={!!clip.moved_to}
                              />
                              <input 
                                type="text" 
                                placeholder="Scene" 
                                value={clip.scene || ''} 
                                onChange={(e) => handleTagUpdate(clip.id, 'scene', e.target.value)}
                                disabled={!!clip.moved_to}
                              />
                            </div>
                            <div className="input-row">
                              <div style={{ display: 'flex', alignItems: 'center', width: '100%', gap: '0.25rem', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', borderRadius: '4px', paddingRight: '0.25rem' }}>
                                <input 
                                  type="text" 
                                  placeholder="Shot" 
                                  value={clip.shot || ''} 
                                  onChange={(e) => handleTagUpdate(clip.id, 'shot', e.target.value)}
                                  disabled={!!clip.moved_to}
                                  style={{ flex: 1, border: 'none', background: 'transparent' }}
                                />
                                <label style={{ display: 'flex', alignItems: 'center', fontSize: '0.7rem', color: 'var(--text-muted)', cursor: 'pointer', whiteSpace: 'nowrap', padding: '0 0.25rem' }} title="Isolate this shot into its own subfolder">
                                  <input 
                                    type="checkbox" 
                                    checked={clip.isolate_shot || false} 
                                    onChange={(e) => handleTagUpdate(clip.id, 'isolate_shot', e.target.checked)}
                                    disabled={!!clip.moved_to}
                                    style={{ margin: 0, marginRight: '0.2rem' }}
                                  />
                                  Isolate
                                </label>
                              </div>
                              <input 
                                type="text" 
                                placeholder="Take" 
                                value={clip.take || ''} 
                                onChange={(e) => handleTagUpdate(clip.id, 'take', e.target.value)}
                                disabled={!!clip.moved_to}
                              />
                            </div>
                            <div className="input-row">
                              <select 
                                value={clip.rating || ''} 
                                onChange={(e) => handleTagUpdate(clip.id, 'rating', e.target.value)}
                                disabled={!!clip.moved_to}
                              >
                                <option value="">Select Rating</option>
                                <option value="OK">OK (Good Take)</option>
                                <option value="NG">NG (No Good)</option>
                                <option value="ALT">ALT (Alternative)</option>
                              </select>
                            </div>
                            <div className="input-row">
                              <textarea 
                                placeholder="Director Notes..." 
                                rows="2"
                                value={clip.notes || ''}
                                onChange={(e) => handleTagUpdate(clip.id, 'notes', e.target.value)}
                                disabled={!!clip.moved_to}
                              ></textarea>
                            </div>
                            <div className="input-row" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                              <input 
                                type="checkbox" 
                                checked={clip.is_ot || false} 
                                onChange={(e) => handleTagUpdate(clip.id, 'is_ot', e.target.checked)}
                                disabled={!!clip.moved_to}
                              />
                              <label style={{ fontSize: '0.75rem', cursor: clip.moved_to ? 'not-allowed' : 'pointer' }}>Over Time (OT)</label>
                            </div>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ));
            })()}
          </div>
        )}

        <div style={{ display: activeTab === 5 ? 'block' : 'none', height: '100%' }}>
          {reportsAvailable ? (
            <div className="tab-pane active" style={{ height: 'calc(100vh - 120px)', display: 'flex', flexDirection: 'column' }}>
              <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', padding: '0.5rem', background: 'var(--panel-bg)', borderRadius: '8px', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('pdf')} style={{ flex: 1 }}>📄 Open PDF Native</button>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('html_shoot')} style={{ flex: 1 }}>🌐 Open External View (Browser)</button>
                <button className="btn btn-success" onClick={() => openPicker('export_reports_dest')} style={{ flex: 1 }}>💾 Copy to Flashdisk/Drive</button>
                <button className="btn btn-success" onClick={() => handleOpenReport('root_folder')} style={{ flex: 1 }}>📂 Buka Folder di Finder</button>
                <button className="btn btn-secondary" onClick={() => openPicker('fcp_export')} style={{ flex: 1, borderColor: '#E86A25', color: '#E86A25' }}>🎥 Send to NLE (XML)</button>
                <button className="btn btn-success" onClick={handleResolve} disabled={clips.length === 0} style={{ flex: 1 }}>🎥 Send to DaVinci Resolve</button>
              </div>
              <iframe 
                src={`http://127.0.0.1:8000/api/workspace/${btoa(destDir).replace(/\+/g, '-').replace(/\//g, '_')}/reports/shoot_list_report.html?t=${reportCacheBuster}`} 
                className="iframe-container" style={{ width: "100%", flex: 1, border: "none" }} 
                title="Shoot List"
              />
            </div>
          ) : (
            <div className="panel">
              <p className="text-muted font-mono">NO REPORT AVAILABLE. GO TO PREPARATION TAB AND CLICK CREATE REPORT FIRST.</p>
            </div>
          )}
        </div>

        <div style={{ display: activeTab === 6 ? 'block' : 'none', height: '100%' }}>
          {reportsAvailable ? (
            <div className="tab-pane active" style={{ height: 'calc(100vh - 120px)', display: 'flex', flexDirection: 'column' }}>
              <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', padding: '0.5rem', background: 'var(--panel-bg)', borderRadius: '8px', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('html_gallery')} style={{ flex: 1 }}>🌐 Preview to Browser</button>
                <button className="btn btn-secondary" onClick={() => alert("Fitur Preview External Monitor sedang dalam pengembangan.")} style={{ flex: 1 }}>🖥️ Preview External Monitor</button>
                <button className="btn btn-secondary" onClick={() => alert("Fitur Preview to Broadcast Monitor (DeckLink) sedang dalam pengembangan.")} style={{ flex: 1 }}>📺 Preview to Broadcast Monitor</button>
              </div>
              <iframe 
                src={`http://127.0.0.1:8000/api/workspace/${btoa(destDir).replace(/\+/g, '-').replace(/\//g, '_')}/reports/gallery_report.html?t=${reportCacheBuster}`} 
                className="iframe-container" style={{ width: "100%", flex: 1, border: "none" }} 
                title="Gallery"
              />
            </div>
          ) : (
            <div className="panel">
              <p className="text-muted font-mono">NO GALLERY AVAILABLE. GO TO PREPARATION TAB AND CLICK CREATE REPORT FIRST.</p>
            </div>
          )}
        </div>

        <div style={{ display: activeTab === 7 ? 'block' : 'none' }}>
          <div className="panel">
            <div className="panel-header">
              <span className="panel-header-icon">🔍</span>
              <h2>Database Search</h2>
            </div>
            <div className="form-group">
              <label>Project Root Directory (e.g. Master Drive)</label>
              <div style={{ display: 'flex', gap: '0.5rem' }}>
                <input type="text" readOnly value={projectRoot} placeholder="Select project root..." />
                <button className="btn btn-secondary" onClick={() => { setPickerTarget('root'); setPickerOpen(true); }}>Browse</button>
              </div>
            </div>
            <button className="btn btn-primary" onClick={handleScanDatabase} disabled={!projectRoot || scanningDb}>
              {scanningDb ? "Scanning Database..." : "Scan Database"}
            </button>
          </div>
          
          {dbClips.length > 0 && (
            <div className="panel" style={{ marginTop: '1rem' }}>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem', marginBottom: '1rem' }}>
                <select 
                  value={searchProject} 
                  onChange={e => setSearchProject(e.target.value)}
                  style={{ width: '100%', padding: '0.75rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)' }}
                >
                  <option value="">All Projects...</option>
                  {Array.from(new Set(dbClips.map(c => c.project_title).filter(Boolean))).sort().map(p => (
                    <option key={p} value={p}>{p}</option>
                  ))}
                </select>

                <select 
                  value={searchLocation} 
                  onChange={e => setSearchLocation(e.target.value)}
                  style={{ width: '100%', padding: '0.75rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)' }}
                >
                  <option value="">All Locations...</option>
                  {Array.from(new Set(dbClips.map(c => c.location).filter(Boolean))).sort().map(l => (
                    <option key={l} value={l}>{l}</option>
                  ))}
                </select>

                <input 
                  type="text" 
                  placeholder="Scene (Prefix)..." 
                  value={searchScene}
                  onChange={e => setSearchScene(e.target.value)}
                  style={{ width: '100%', padding: '0.75rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)' }}
                />

                <input 
                  type="text" 
                  placeholder="Global Search (Card, Date, Take, etc)..." 
                  value={dbSearchQuery}
                  onChange={e => setDbSearchQuery(e.target.value)}
                  style={{ width: '100%', padding: '0.75rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)' }}
                />
              </div>

              <div className="clip-grid">
                {dbClips.filter(c => {
                  const query = dbSearchQuery.toLowerCase();
                  
                  const matchProject = !searchProject || c.project_title === searchProject;
                  const matchLocation = !searchLocation || c.location === searchLocation;
                  const matchScene = !searchScene || (c.scene || '').toLowerCase().startsWith(searchScene.toLowerCase());
                  
                  const matchGlobal = !query || (
                                (c.scene || '').toLowerCase().includes(query) ||
                                (c.shot || '').toLowerCase().includes(query) ||
                                (c.take || '').toLowerCase().includes(query) ||
                                (c.shoot_date || '').toLowerCase().includes(query) ||
                                (c.card || '').toLowerCase().includes(query) ||
                                (c.rating || '').toLowerCase().includes(query) ||
                                (c.name || '').toLowerCase().includes(query)
                  );
                                
                  return matchProject && matchLocation && matchScene && matchGlobal;
                }).map((clip, idx) => (
                  <div className="clip-card" key={idx}>
                    {clip.still_path ? (
                      <img src={`http://127.0.0.1:8000/api/file?path=${encodeURIComponent(clip.still_path)}`} alt={clip.name} className="clip-img" />
                    ) : (
                      <div className="clip-img" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#333' }}>No Still</div>
                    )}
                    <div className="clip-info">
                      <div className="clip-name" title={clip.name}>{clip.name}</div>
                      <div style={{ fontSize: '0.75rem', color: 'var(--primary)', marginBottom: '0.5rem' }}>
                        {clip.shoot_date} • {clip.project_title}
                      </div>
                      
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem', fontSize: '0.8rem', marginBottom: '0.5rem' }}>
                        <div style={{ background: 'var(--bg-color)', padding: '0.25rem', borderRadius: '4px' }}>
                          <div style={{ color: 'var(--text-muted)', fontSize: '0.65rem' }}>SCENE</div>
                          <div>{clip.scene || '-'}</div>
                        </div>
                        <div style={{ background: 'var(--bg-color)', padding: '0.25rem', borderRadius: '4px' }}>
                          <div style={{ color: 'var(--text-muted)', fontSize: '0.65rem' }}>SHOT/TAKE</div>
                          <div>{clip.shot || '-'}/{clip.take || '-'}</div>
                        </div>
                      </div>
                      
                      {clip.location && (
                        <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginBottom: '0.25rem', background: 'var(--bg-color)', padding: '0.25rem', borderRadius: '4px', textAlign: 'center' }}>
                           📍 {clip.location}
                        </div>
                      )}
                      
                      <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)', wordBreak: 'break-all' }}>
                        <strong>Folder:</strong> {clip.folder_location}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      {aboutOpen && (
        <div className="modal-overlay" onClick={() => setAboutOpen(false)}>
          <div className="modal-content" onClick={e => e.stopPropagation()} style={{ maxWidth: '500px' }}>
            <div className="modal-header">
              <h3>About LoaderFlow</h3>
              <button className="close-button" onClick={() => setAboutOpen(false)}>✕</button>
            </div>
            <div className="modal-body" style={{ lineHeight: '1.6', fontSize: '14px', color: '#ccc', padding: '20px' }}>
              <div style={{ textAlign: 'center', marginBottom: '20px' }}>
                <h2 style={{ color: '#ff9900', margin: '0 0 5px 0' }}>LOADERFLOW</h2>
                <div style={{ fontSize: '12px', letterSpacing: '2px' }}>DATA PROTECTION SUITE</div>
                <div style={{ marginTop: '10px', color: '#888' }}>Release BETA 1</div>
              </div>
              <hr style={{ borderColor: '#333', margin: '15px 0' }}/>
              <p style={{ color: '#ff5555', fontWeight: 'bold' }}>DISCLAIMER OF LIABILITY</p>
              <p style={{ marginBottom: '15px' }}>
                LoaderFlow is provided "as is", without warranty of any kind, express or implied. 
                In no event shall the authors or copyright holders be liable for any claim, 
                damages, data loss, or other liability arising from, out of, or in connection 
                with the software or the use or other dealings in the software.
              </p>
              <p>
                Always verify your backups and checksums independently before formatting any camera media.
                The user assumes all responsibility for data integrity during the offload and transcoding process.
              </p>
            </div>
            <div className="modal-footer">
              <button className="btn btn-primary" onClick={() => setAboutOpen(false)}>I Understand</button>
            </div>
          </div>
        </div>
      )}
      {showNewProjectModal && (
        <div className="modal-overlay" onClick={() => setShowNewProjectModal(false)}>
          <div className="modal-content" onClick={e => e.stopPropagation()} style={{ maxWidth: '500px' }}>
            <div className="modal-header">
              <h3>Create New Project</h3>
              <button className="close-button" onClick={() => setShowNewProjectModal(false)}>✕</button>
            </div>
            <div className="modal-body" style={{ padding: '20px' }}>
              <div className="form-group" style={{ display: 'flex', gap: '2rem', padding: '0.5rem 0' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', color: 'var(--text-main)' }}>
                  <input type="radio" name="newProjectType" value="movie" checked={newProjectType === 'movie'} onChange={(e) => setNewProjectType(e.target.value)} />
                  🎬 Feature Film / Movie
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', color: 'var(--text-main)' }}>
                  <input type="radio" name="newProjectType" value="series" checked={newProjectType === 'series'} onChange={(e) => setNewProjectType(e.target.value)} />
                  📺 Series / Miniseries
                </label>
              </div>
              
              <div className="form-group">
                <label>Project Title / Judul Film</label>
                <input type="text" value={newProjectTitle} onChange={e => setNewProjectTitle(e.target.value)} placeholder="e.g. Misteri Bakul Nasi" />
              </div>
              
              {newProjectType === 'series' && (
                <div className="form-group">
                  <label>Episode</label>
                  <input type="text" value={newProjectEpisode} onChange={e => setNewProjectEpisode(e.target.value)} placeholder="e.g. 02" />
                </div>
              )}
              
              <div className="form-group">
                <label>Base Directory (Where to create the project folder)</label>
                <div className="input-row">
                  <input type="text" value={newProjectBaseDir} readOnly placeholder="Select base directory..." />
                  <button className="btn btn-secondary" onClick={() => openPicker('new_project_base')}>Browse</button>
                </div>
              </div>
            </div>
            <div className="modal-footer" style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
              <button className="btn btn-secondary" onClick={() => setShowNewProjectModal(false)}>Cancel</button>
              <button className="btn btn-primary" disabled={!newProjectTitle || !newProjectBaseDir || (newProjectType === 'series' && !newProjectEpisode)} onClick={async () => {
                let safeTitle = newProjectTitle.replace(/ /g, '_');
                let targetDir = newProjectBaseDir;
                let newCode = getProjectCode(newProjectTitle);
                
                if (newProjectType === 'series' && newProjectEpisode) {
                  let safeEpisode = newProjectEpisode.replace(/ /g, '_');
                  let expectedEpisodeName = `${newCode}_Eps${safeEpisode}`;
                  targetDir = `${targetDir}/${safeTitle}/${expectedEpisodeName}`;
                } else {
                  targetDir = `${targetDir}/${safeTitle}`;
                }
                targetDir = targetDir.replace(/\/+/g, '/');
                
                try {
                  const newMeta = {
                    project_type: newProjectType,
                    project_title: newProjectTitle,
                    project_prefix: newCode,
                    episode: newProjectType === 'series' ? newProjectEpisode : '',
                    director: '', dop: '', loader: '', location: '', shoot_date: ''
                  };
                  
                  const initRes = await fetch("http://127.0.0.1:8000/api/project/init", {
                    method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ target_dir: targetDir, project_metadata: newMeta })
                  });
                  if (!initRes.ok) { 
                    const err = await initRes.json().catch(() => ({}));
                    alert("Failed to initialize project: " + (err.detail || initRes.statusText)); 
                    return; 
                  }
                  
                  const moveRes = await fetch("http://127.0.0.1:8000/api/clips/move", {
                    method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ source_dir: destDir, target_dir: targetDir, clip_names: selectedClips })
                  });
                  if (moveRes.ok) {
                    setSelectedClips([]); loadMetadata(destDir); alert("Clips successfully moved to " + targetDir);
                    setShowNewProjectModal(false);
                  } else {
                    const err = await moveRes.json().catch(() => ({}));
                    alert("Failed to move clips: " + (err.detail || moveRes.statusText));
                  }
                } catch (e) {
                  alert("Error creating new project: " + e.message);
                }
              }}>Create & Move Clips</button>
            </div>
          </div>
        </div>
      )}
      {settingsOpen && <Settings onClose={() => setSettingsOpen(false)} />}
      
      <FilePicker 
        isOpen={pickerOpen} 
        onClose={() => setPickerOpen(false)} 
        onSelect={handlePickerSelect}
        pickFile={pickerTarget === 'lut' || pickerTarget === 'lut2' || pickerTarget.startsWith('lut_card_')}
      />
    </div>
    </>
  )
}

export default App
