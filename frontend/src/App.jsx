import { useState, useEffect, useRef } from 'react'
import FilePicker from './components/FilePicker'

function App() {
  const [srcDir, setSrcDir] = useState(localStorage.getItem("srcDir") || "")
  const [destDir, setDestDir] = useState(localStorage.getItem("destDir") || "")
  const [lutDir, setLutDir] = useState('')
  const [lut2Dir, setLut2Dir] = useState('')
  const [engine, setEngine] = useState('ffmpeg')
  const [pickerOpen, setPickerOpen] = useState(false)
  const [pickerTarget, setPickerTarget] = useState('') // 'src', 'dest', 'lut', or 'lut2'
  
  const [projectTitle, setProjectTitle] = useState(localStorage.getItem("projectTitle") || "")
  const [director, setDirector] = useState(localStorage.getItem("director") || "")
  const [dop, setDop] = useState(localStorage.getItem("dop") || "")
  const [loader, setLoader] = useState(localStorage.getItem("loader") || "")
  const [shootDate, setShootDate] = useState(new Date().toISOString().split('T')[0])
  const [location, setLocation] = useState(localStorage.getItem("location") || "")
  
  const [jobId, setJobId] = useState(null)
  const [progressState, setProgressState] = useState(null)
  
  const [clips, setClips] = useState([])
  const [loadingClips, setLoadingClips] = useState(false)
  
  const [activeTab, setActiveTab] = useState(1)
  const [transcodeQuality, setTranscodeQuality] = useState('proxy')
  const [renameProxy, setRenameProxy] = useState(false)
  const [reportsAvailable, setReportsAvailable] = useState(false)
  const [projectRoot, setProjectRoot] = useState(localStorage.getItem("projectRoot") || "")
  const [dbClips, setDbClips] = useState([])
  const [dbSearchQuery, setDbSearchQuery] = useState("")
  const [scanningDb, setScanningDb] = useState(false)

  useEffect(() => {
    localStorage.setItem("srcDir", srcDir)
    localStorage.setItem("destDir", destDir)
    localStorage.setItem("projectTitle", projectTitle)
    localStorage.setItem("director", director)
    localStorage.setItem("dop", dop)
    localStorage.setItem("loader", loader)
    localStorage.setItem("location", location)
    localStorage.setItem("projectRoot", projectRoot)
  }, [srcDir, destDir, projectTitle, director, dop, loader, location, projectRoot])

  // Load initial metadata if destDir exists in localStorage on startup
  useEffect(() => {
    if (destDir) {
      loadMetadata(destDir)
    }
  }, [])

  const ws = useRef(null)

  // Setup WebSocket for progress updates
  useEffect(() => {
    ws.current = new WebSocket('ws://127.0.0.1:8000/ws/progress')
    ws.current.onmessage = (event) => {
      const data = JSON.parse(event.data)
      setProgressState(data)
      if (data.status === 'completed' || data.status === 'error') {
        if (data.status === 'completed') {
          loadMetadata(destDir)
        }
      }
    }
    return () => {
      if (ws.current) ws.current.close()
    }
  }, [destDir])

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

  const handlePickerSelect = (path) => {
    if (pickerTarget === 'src') setSrcDir(path)
    if (pickerTarget === 'dest') {
      setDestDir(path)
      setReportsAvailable(false) // reset reports when changing dest
      loadMetadata(path) // Try loading metadata if it already exists
    }
    if (pickerTarget === 'lut') setLutDir(path)
    if (pickerTarget === 'lut2') setLut2Dir(path)
    if (pickerTarget === 'root') setProjectRoot(path)
    setPickerOpen(false)
  }

  const handleIngest = async () => {
    if (!srcDir || !destDir) return
    setProgressState(null)
    const res = await fetch('http://127.0.0.1:8000/api/ingest', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 
        src_dir: srcDir, 
        dest_dir: destDir,
        project_title: projectTitle,
        director: director,
        dop: dop,
        loader: loader,
        shoot_date: shootDate,
        location: location
      })
    })
    const data = await res.json()
    setJobId(data.job_id)
  }

  const loadMetadata = async (dir) => {
    if (!dir) return
    setLoadingClips(true)
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/metadata?dest_dir=${encodeURIComponent(dir)}`)
      if (res.ok) {
        const data = await res.json()
        setClips(data.clips || [])
        if (data.project_metadata) {
          setProjectTitle(data.project_metadata.project_title || '')
          setDirector(data.project_metadata.director || '')
          setDop(data.project_metadata.dop || '')
          setLoader(data.project_metadata.loader || '')
          setShootDate(data.project_metadata.shoot_date || new Date().toISOString().split('T')[0])
          setLocation(data.project_metadata.location || '')
        }
      } else {
        setClips([])
      }
    } catch (e) {
      console.error(e)
    }
    setLoadingClips(false)
  }

  const handleTagUpdate = async (clipName, field, value) => {
    const updatedClips = clips.map(c => c.name === clipName ? { ...c, [field]: value } : c)
    setClips(updatedClips)
    
    // Save to backend
    await fetch('http://127.0.0.1:8000/api/tag', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        dest_dir: destDir,
        clip: clipName,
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

  const handleTranscode = async () => {
    if (!destDir) return
    const res = await fetch('http://127.0.0.1:8000/api/transcode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 
        dest_dir: destDir, 
        lut: lutDir || null, 
        lut2: lut2Dir || null, 
        engine: engine,
        project_title: projectTitle,
        director: director,
        dop: dop,
        loader: loader,
        shoot_date: shootDate,
        location: location
      })
    })
    const data = await res.json()
    setJobId(data.job_id)
  }

  const handleExport = async () => {
    if (!destDir) return
    alert("Starting Export...")
    const res = await fetch('http://127.0.0.1:8000/api/export', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dest_dir: destDir })
    })
    if (res.ok) {
      alert("Export successful!")
      setReportsAvailable(true)
    } else {
      alert("Export failed.")
    }
  }

  const handleResolve = async () => {
    if (!destDir) return
    alert("Sending to DaVinci Resolve...")
    const res = await fetch('http://127.0.0.1:8000/api/resolve', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dest_dir: destDir })
    })
    const data = await res.json()
    if (res.ok) {
      alert("Sent to DaVinci Resolve successfully!\n" + (data.output || ''))
    } else {
      alert("Failed to send to Resolve: " + (data.detail || 'Unknown error'))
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
      try {
        await fetch('http://127.0.0.1:8000/api/exit', { method: 'POST' });
      } catch (e) {
        console.error("Exit failed:", e);
      }
      window.close();
    }
  }

  return (
    <div className="app-container">
      <header style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h1>🎬 LoaderFlow <span style={{fontSize: '0.45em', color: 'var(--primary)', verticalAlign: 'middle', border: '1px solid var(--primary)', padding: '2px 8px', borderRadius: '12px', marginLeft: '10px', textTransform: 'uppercase', letterSpacing: '1px'}}>Beta 1</span></h1>
          <div style={{ color: 'var(--text-muted)' }}>Desktop Assistant & NLE Connector</div>
        </div>
        <button onClick={handleQuit} style={{ backgroundColor: '#ff4444', color: 'white', border: 'none', padding: '8px 16px', borderRadius: '4px', cursor: 'pointer', fontWeight: 'bold' }}>
          ⏻ Quit
        </button>
      </header>

      <div className="tabs-header">
        <button className={`tab-button ${activeTab === 1 ? 'active' : ''}`} onClick={() => setActiveTab(1)}>Project Metadata</button>
        <button className={`tab-button ${activeTab === 2 ? 'active' : ''}`} onClick={() => setActiveTab(2)}>Workspace Setup</button>
        <button className={`tab-button ${activeTab === 3 ? 'active' : ''}`} onClick={() => setActiveTab(3)}>Clip Gallery</button>
        {reportsAvailable && <button className={`tab-button ${activeTab === 4 ? 'active' : ''}`} onClick={() => setActiveTab(4)}>Shoot List Report</button>}
        {reportsAvailable && <button className={`tab-button ${activeTab === 5 ? 'active' : ''}`} onClick={() => setActiveTab(5)}>Gallery Report</button>}
        <button className={`tab-button ${activeTab === 6 ? "active" : ""}`} onClick={() => setActiveTab(6)}>Database Search</button>
      </div>

      <div className="tab-content">
        {activeTab === 1 && (
          <div className="panel">
            <h2>Project Metadata (Optional)</h2>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
              <div className="form-group">
                <label>Project Title / Judul Film</label>
                <input type="text" value={projectTitle} onChange={e => setProjectTitle(e.target.value)} placeholder="e.g. My Awesome Film" />
              </div>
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
            <h2>Workspace Setup</h2>
            <div className="form-group">
              <label>Source Camera Card (src)</label>
              <div className="input-row">
                <input type="text" value={srcDir} readOnly placeholder="Select source directory..." />
                <button className="btn btn-secondary" onClick={() => openPicker('src')}>Browse</button>
              </div>
            </div>
            <div className="form-group">
              <label>Ingest Destination (dest)</label>
              <div className="input-row">
                <input type="text" value={destDir} readOnly placeholder="Select destination directory..." />
                <button className="btn btn-secondary" onClick={() => openPicker('dest')}>Browse</button>
              </div>
            </div>
            <div className="form-group">
              <label>3D LUT 1 (.cube) (Optional)</label>
              <div className="input-row">
                <input type="text" value={lutDir} onChange={(e) => setLutDir(e.target.value)} placeholder="Select or type LUT path..." />
                <button className="btn btn-secondary" onClick={() => openPicker('lut')}>Browse</button>
              </div>
            </div>
            <div className="form-group">
              <label>Compare 3D LUT 2 (.cube) (Optional)</label>
              <div className="input-row">
                <input type="text" value={lut2Dir} onChange={(e) => setLut2Dir(e.target.value)} placeholder="Select secondary LUT for comparison..." />
                <button className="btn btn-secondary" onClick={() => openPicker('lut2')}>Browse</button>
              </div>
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
            
            <button 
              className="btn btn-primary" 
              onClick={handleIngest} 
              disabled={!srcDir || !destDir || (progressState && progressState.status === 'running')}
            >
              🚀 Start Ingestion
            </button>

            {progressState && (
              <div className="progress-container">
                <div className="progress-text">
                  <span>{progressState.description}</span>
                  <span>{Math.round(progressState.progress)}%</span>
                </div>
                <div className="progress-bar-bg">
                  <div 
                    className="progress-bar-fill" 
                    style={{ width: `${progressState.progress}%`, background: progressState.status === 'error' ? 'var(--danger)' : '' }}
                  ></div>
                </div>
              </div>
            )}
          </div>
        )}

        {activeTab === 3 && clips.length === 0 && (
          <div className="panel">
            <p style={{ color: 'var(--text-muted)' }}>No clips available. Go to Workspace Setup to ingest cards, or select an existing ingest destination.</p>
          </div>
        )}

        {activeTab === 3 && clips.length > 0 && (
          <div className="panel">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '1rem', flexWrap: 'wrap', gap: '1rem' }}>
              <div>
                <h2>Clip Gallery & Tagging ({clips.length} Clips)</h2>
                <div style={{ display: 'flex', gap: '1rem', marginTop: '0.5rem', color: 'var(--text-muted)', fontSize: '0.875rem' }}>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                    <input type="checkbox" checked={renameProxy} onChange={(e) => setRenameProxy(e.target.checked)} />
                    Rename output using metadata (Card_Scene_Shot_Take)
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                    Quality:
                    <select value={transcodeQuality} onChange={(e) => setTranscodeQuality(e.target.value)} style={{ padding: '0.25rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}>
                      <option value="proxy">Proxy (ProRes Proxy / DNxHR SQ)</option>
                      <option value="final">Final (ProRes 422 HQ / DNxHR HQX)</option>
                    </select>
                  </label>
                </div>
              </div>
              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" onClick={handleTranscode} disabled={progressState?.status === 'running'}>🔄 Transcode & Stills</button>
                <button className="btn btn-secondary" onClick={handleExport}>📄 Export Reports</button>
                <button className="btn btn-success" onClick={handleResolve}>🎥 Send to DaVinci Resolve</button>
              </div>
            </div>

            {progressState && (
              <div className="progress-container" style={{ marginBottom: '1.5rem' }}>
                <div className="progress-text">
                  <span>{progressState.description}</span>
                  <span>{Math.round(progressState.progress)}%</span>
                </div>
                <div className="progress-bar-bg">
                  <div 
                    className="progress-bar-fill" 
                    style={{ width: `${progressState.progress}%`, background: progressState.status === 'error' ? 'var(--danger)' : '' }}
                  ></div>
                </div>
              </div>
            )}
            
            <div className="clip-grid">
              {clips.map(clip => (
                <div className="clip-card" key={clip.name}>
                  {clip.still_path ? (
                    <img src={`http://127.0.0.1:8000/api/file?path=${encodeURIComponent(clip.still_path)}`} alt={clip.name} className="clip-img" />
                  ) : (
                    <div className="clip-img" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#334155' }}>No Still Available</div>
                  )}
                  
                  <div className="clip-info">
                    <div className="clip-name">
                      {renderStatus(clip.rating)}
                      {clip.name}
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
                          onChange={(e) => handleTagUpdate(clip.name, 'card', e.target.value)}
                        />
                        <input 
                          type="text" 
                          placeholder="Scene" 
                          value={clip.scene || ''} 
                          onChange={(e) => handleTagUpdate(clip.name, 'scene', e.target.value)}
                        />
                      </div>
                      <div className="input-row">
                        <input 
                          type="text" 
                          placeholder="Shot" 
                          value={clip.shot || ''} 
                          onChange={(e) => handleTagUpdate(clip.name, 'shot', e.target.value)}
                        />
                        <input 
                          type="text" 
                          placeholder="Take" 
                          value={clip.take || ''} 
                          onChange={(e) => handleTagUpdate(clip.name, 'take', e.target.value)}
                        />
                      </div>
                      <select 
                        value={clip.rating || ''} 
                        onChange={(e) => handleTagUpdate(clip.name, 'rating', e.target.value)}
                      >
                        <option value="">Unrated</option>
                        <option value="OK">OK (Good Take)</option>
                        <option value="ALT">ALT (Alternative)</option>
                        <option value="NG">NG (No Good)</option>
                      </select>
                      <textarea 
                        placeholder="Notes..." 
                        rows="2"
                        value={clip.notes || ''}
                        onChange={(e) => handleTagUpdate(clip.name, 'notes', e.target.value)}
                      ></textarea>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        <div style={{ display: activeTab === 4 ? 'block' : 'none', height: '100%' }}>
          {reportsAvailable && (
            <div className="tab-pane active" style={{ height: 'calc(100vh - 120px)' }}>
              <iframe 
                src={`http://127.0.0.1:8000/api/workspace/${btoa(destDir)}/shoot_list_report.html`} 
                className="iframe-container" style={{ width: "100%", height: "100%", border: "none" }} 
                title="Shoot List"
              />
            </div>
          )}
        </div>

        <div style={{ display: activeTab === 5 ? 'block' : 'none', height: '100%' }}>
          {reportsAvailable && (
            <div className="tab-pane active" style={{ height: 'calc(100vh - 120px)' }}>
              <iframe 
                src={`http://127.0.0.1:8000/api/workspace/${btoa(destDir)}/gallery_report.html`} 
                className="iframe-container" style={{ width: "100%", height: "100%", border: "none" }} 
                title="Gallery"
              />
            </div>
          )}
        </div>

        <div style={{ display: activeTab === 6 ? 'block' : 'none' }}>
          <div className="panel">
            <h2>Database / Continuity Search</h2>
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
              <datalist id="db-search-suggestions">
                {Array.from(new Set(dbClips.flatMap(c => [
                  c.scene, c.shoot_date, c.card, c.rating, c.project_title
                ].filter(Boolean)))).sort().map(s => <option key={s} value={s} />)}
              </datalist>
              <input 
                type="text" 
                placeholder="Search by Scene, Shot, Take, Date, Card, or Rating..." 
                className="search-bar"
                list="db-search-suggestions"
                value={dbSearchQuery}
                onChange={e => setDbSearchQuery(e.target.value)}
                style={{ width: '100%', padding: '0.75rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)', marginBottom: '1rem' }}
              />
              <div className="clip-grid">
                {dbClips.filter(c => {
                  const query = dbSearchQuery.toLowerCase();
                  const match = (c.scene || '').toLowerCase().includes(query) ||
                                (c.shot || '').toLowerCase().includes(query) ||
                                (c.take || '').toLowerCase().includes(query) ||
                                (c.shoot_date || '').toLowerCase().includes(query) ||
                                (c.card || '').toLowerCase().includes(query) ||
                                (c.rating || '').toLowerCase().includes(query) ||
                                (c.name || '').toLowerCase().includes(query);
                  return match;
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

      <FilePicker 
        isOpen={pickerOpen} 
        onClose={() => setPickerOpen(false)} 
        onSelect={handlePickerSelect}
        pickFile={pickerTarget === 'lut' || pickerTarget === 'lut2'}
      />
    </div>
  )
}

export default App
