import React, { useState, useEffect, useRef } from 'react';
import { apiFetch, isTauri, tauriInvoke } from '../services/tauriBridge';
import FilePicker from './FilePicker';

export default function Settings({ onClose, lang, toggleLanguage, destDir, currentTheme, setCurrentTheme, themesList, isStudio }) {
  const [engines, setEngines] = useState(null);
  const [installing, setInstalling] = useState(null);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);
  const fileInputRef = useRef(null);
  const [activeUploadEngine, setActiveUploadEngine] = useState(null);
  const [showQuickGuide, setShowQuickGuide] = useState(false);
  const [filePickerOpen, setFilePickerOpen] = useState(false);
  const [activePickerEngine, setActivePickerEngine] = useState(null);

  const [lutStatus, setLutStatus] = useState(null);
  
  const [overrideLoaderName, setOverrideLoaderName] = useState(localStorage.getItem("overrideLoaderName") || "");
  const [renameTemplate, setRenameTemplate] = useState(localStorage.getItem("loaderflow_rename_template") || "{basename}_SC{scene}_SH{shot}_TK{take}");

  const [optimizing, setOptimizing] = useState(false);
  const [optimizeResult, setOptimizeResult] = useState(null);

  const handleOptimizeStills = async () => {
    if (!destDir) return;
    setOptimizing(true);
    setOptimizeResult(null);
    try {
      const res = await apiFetch("/api/workspace/optimize-stills", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dest_dir: destDir })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Optimization failed");
      setOptimizeResult({ success: true, message: `Converted ${data.converted} PNGs to JPG.` });
    } catch (err) {
      console.error(err);
      setOptimizeResult({ success: false, message: err.message });
    } finally {
      setOptimizing(false);
    }
  };

  const handleOverrideLoaderChange = (e) => {
    const val = e.target.value;
    setOverrideLoaderName(val);
    localStorage.setItem("overrideLoaderName", val);
    // Dispatch event so App.jsx can listen to it if needed
    window.dispatchEvent(new Event('storage'));
  };

  const handleRenameTemplateChange = (e) => {
    const val = e.target.value;
    setRenameTemplate(val);
    localStorage.setItem("loaderflow_rename_template", val);
  };

  const fetchEngines = async () => {
    try {
      const res = await apiFetch("/api/engines");
      const data = await res.json();
      setEngines(data);
    } catch (err) {
      console.error(err);
      setError("Failed to connect to backend engine service.");
    }
  };

  const [isLutRefreshing, setIsLutRefreshing] = useState(false);

  const fetchLuts = async (showSpin = false) => {
    if (showSpin) setIsLutRefreshing(true);
    try {
      const res = await apiFetch("/api/luts/status");
      const data = await res.json();
      setLutStatus(data);
    } catch (err) {
      console.error("Failed to fetch LUT status", err);
    } finally {
      if (showSpin) setTimeout(() => setIsLutRefreshing(false), 500);
    }
  };

  useEffect(() => {
    fetchEngines();
    fetchLuts();

    const handleFocus = () => {
      fetchLuts();
      fetchEngines();
    };
    window.addEventListener('focus', handleFocus);
    document.addEventListener('visibilitychange', handleFocus);

    return () => {
      window.removeEventListener('focus', handleFocus);
      document.removeEventListener('visibilitychange', handleFocus);
    };
  }, []);

  const handleOpenLutFolder = async () => {
    try {
      await apiFetch("/api/luts/open_folder", { method: "POST" });
      setTimeout(() => fetchLuts(true), 1500);
      setTimeout(fetchLuts, 3500);
      setTimeout(fetchLuts, 6000);
    } catch (err) {
      console.error("Failed to open LUT folder", err);
    }
  };

  const handleRestorePresets = async () => {
    try {
      setIsLutRefreshing(true);
      const res = await apiFetch("/api/luts/restore_factory_presets", { method: "POST" });
      const data = await res.json();
      setLutStatus(data);
    } catch (err) {
      console.error("Failed to restore factory LUT presets", err);
    } finally {
      setTimeout(() => setIsLutRefreshing(false), 500);
    }
  };

  const installEngineFromPath = async (engineName, selectedPath) => {
    if (!selectedPath) return;
    setActiveUploadEngine(engineName);
    setInstalling(engineName);
    setError(null);
    setSuccess(null);
    try {
      const res = await apiFetch(`/api/engines/pick_and_install?engine_name=${engineName}&file_path=${encodeURIComponent(selectedPath)}`, {
        method: 'POST',
        // SDK install extracts a 30-60 MB archive (plus an MSI admin unpack for
        // BRAW). Give the sidecar real room -- a timed-out POST is never retried,
        // so a short budget surfaced a red error even on a successful install.
        timeoutSecs: 300
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Failed to install engine from file");
      }
      if (data.status === 'cancelled') {
        throw new Error(data.message || 'No file selected');
      }
      await fetchEngines();
      setSuccess(`${engineName.toUpperCase()} SDK installed successfully.`);
    } catch (err) {
      console.error(err);
      setError(err.message);
    } finally {
      setInstalling(null);
      setActiveUploadEngine(null);
    }
  };

  const triggerFileUpload = async (engineName) => {
    // 1. In Tauri: open real native OS file dialog directly (Explorer on Windows, Finder on macOS)
    try {
      if (isTauri()) {
        const selected = await tauriInvoke('pick_file_dialog', {
          title: `Select ${engineName.toUpperCase()} SDK Archive (.zip) or Executable`,
          filterName: `${engineName.toUpperCase()} SDK Archive / Binary`,
          extensions: ['zip', 'tar.gz', 'tgz', 'tar', 'exe', 'app', '7z', 'msi']
        });
        if (selected) {
          await installEngineFromPath(engineName, selected);
          return;
        } else {
          // User cancelled native file dialog
          return;
        }
      }
    } catch (err) {
      console.warn("Tauri native file picker failed, falling back to in-app picker:", err);
    }

    // 2. Fallback for non-Tauri / browser mode
    setActivePickerEngine(engineName);
    setFilePickerOpen(true);
  };

  const handleAutoDetect = async (engineName) => {
    setInstalling(engineName + "_auto");
    setError(null);
    setSuccess(null);
    try {
      const res = await apiFetch(`/api/engines/autodetect?engine_name=${engineName}`, {
        method: 'POST',
        timeoutSecs: 120
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || `Failed to auto-detect ${engineName} SDK`);
      }
      await fetchEngines();
      setSuccess(`${engineName.toUpperCase()} SDK detected successfully.`);
    } catch (err) {
      console.error(err);
      setError(err.message);
    } finally {
      setInstalling(null);
    }
  };

  return (
    <div style={styles.overlay}>

      <div style={styles.modal}>
        <div style={styles.header}>
          <h2 style={{margin: 0, color: '#f3f4f6'}}>Preferences</h2>
          <button onClick={onClose} style={styles.closeButton}>&times;</button>
        </div>
        
        <div style={styles.content}>
          <h3 style={{marginTop: 0, color: '#f3f4f6'}}>License & Registration</h3>
          <div style={{...styles.engineCard, marginBottom: '2rem'}}>
            <div style={styles.engineInfo}>
              <div style={styles.engineTitle}>LoaderFlow Pro</div>
              <div style={styles.engineDesc}>
                Upload your .lic file to unlock full features permanently.
              </div>
            </div>
            <div style={styles.engineAction}>
              <button 
                style={styles.btnSecondary}
                onClick={async () => {
                  try {
                    const res = await apiFetch("/api/license/pick_and_activate", {
                      method: "POST"
                    });
                    const result = await res.json();
                    if (res.ok) {
                      if (result.status === "ok") {
                        alert("License activated! Please restart LoaderFlow.");
                      }
                    } else {
                      alert(result.detail || "Invalid license");
                    }
                  } catch (err) {
                    alert("Failed to activate license.");
                  }
                }}
              >
                Upload License
              </button>
            </div>
          </div>

          <h3 style={{marginTop: 0, color: '#f3f4f6'}}>Engine Manager (SDKs)</h3>
          <p style={styles.desc}>
            Due to licensing restrictions, proprietary camera SDKs cannot be bundled with LoaderFlow. 
            You can download them directly from the manufacturer below.
          </p>

          {error && <div style={styles.errorBox}>{error}</div>}
          {success && <div style={styles.successBox}>{success}</div>}

          <div style={styles.engineList}>
            {/* ARRI */}
            <div style={styles.engineCard}>
              <div style={styles.engineInfo}>
                <div style={styles.engineTitle}>ARRI Reference Tool</div>
                <div style={styles.engineDesc}>
                  <a href="https://www.arri.com/en/learn-help/learn-help-camera-system/tools/arri-reference-tool" target="_blank" rel="noreferrer" style={{color: '#60a5fa', textDecoration: 'none'}}>Download ARRI Reference Tool</a> from ARRI.com.<br/>
                  <span style={{opacity: 0.8, fontSize: '0.9em'}}>Required for native Alexa 35 (LogC4) processing.</span>
                </div>
                <div style={styles.engineStatus}>
                  Status: {engines?.arri?.installed ? 
                    <span style={{color: '#4ade80'}}>Installed</span> : 
                    <span style={{color: '#f87171'}}>Not Installed</span>}
                </div>
              </div>
              <div style={{...styles.engineAction, display: 'flex', gap: '8px', flexWrap: 'wrap', justifyContent: 'flex-end'}}>
                {!engines?.arri?.installed ? (
                  <>
                    <button 
                      style={installing === 'arri_auto' ? styles.btnDisabled : styles.btnInstall} 
                      onClick={() => handleAutoDetect('arri')}
                      disabled={installing === 'arri_auto'}
                    >
                      {installing === 'arri_auto' ? 'Detecting...' : 'Auto-Detect'}
                    </button>
                    <button 
                      style={installing === 'arri' ? styles.btnDisabled : styles.btnSecondary} 
                      onClick={() => triggerFileUpload('arri')}
                      disabled={installing === 'arri'}
                    >
                      {installing === 'arri' ? 'Installing...' : 'Locate SDK/App'}
                    </button>
                  </>
                ) : (
                  <>
                    <button style={styles.btnSuccess} disabled>Ready</button>
                    <button 
                      style={installing === 'arri' ? styles.btnDisabled : styles.btnSecondary} 
                      onClick={() => triggerFileUpload('arri')}
                      disabled={installing === 'arri'}
                      title="Re-install or point LoaderFlow at a different ARRI SDK"
                    >
                      {installing === 'arri' ? 'Installing...' : 'Change SDK'}
                    </button>
                  </>
                )}
              </div>
            </div>

            {/* BRAW */}
            <div style={styles.engineCard}>
              <div style={styles.engineInfo}>
                <div style={styles.engineTitle}>Blackmagic RAW SDK</div>
                <div style={styles.engineDesc}>
                  <a href="https://www.blackmagicdesign.com/developer/products/braw/sdk-and-software" target="_blank" rel="noreferrer" style={{color: '#60a5fa', textDecoration: 'none'}}>Download & Install Blackmagic RAW</a> on your system.
                </div>
                <div style={styles.engineStatus}>
                  Status: {engines?.braw?.installed ? 
                    <span style={{color: '#4ade80'}}>Installed</span> : 
                    <span style={{color: '#f87171'}}>Not Installed</span>}
                </div>
              </div>
              <div style={{...styles.engineAction, display: 'flex', gap: '8px', flexWrap: 'wrap', justifyContent: 'flex-end'}}>
                 {!engines?.braw?.installed ? (
                   <>
                    <button 
                      style={installing === 'braw_auto' ? styles.btnDisabled : styles.btnInstall} 
                      onClick={() => handleAutoDetect('braw')}
                      disabled={installing === 'braw_auto'}
                    >
                      {installing === 'braw_auto' ? 'Detecting...' : 'Auto-Detect'}
                    </button>
                    <button 
                      style={installing === 'braw' ? styles.btnDisabled : styles.btnSecondary} 
                      onClick={() => triggerFileUpload('braw')}
                      disabled={installing === 'braw'}
                    >
                      {installing === 'braw' ? 'Installing...' : 'Locate SDK ZIP'}
                    </button>
                   </>
                ) : (
                  <>
                    <button style={styles.btnSuccess} disabled>Ready</button>
                    <button 
                      style={installing === 'braw' ? styles.btnDisabled : styles.btnSecondary} 
                      onClick={() => triggerFileUpload('braw')}
                      disabled={installing === 'braw'}
                      title="Re-install or point LoaderFlow at a different BRAW SDK archive"
                    >
                      {installing === 'braw' ? 'Installing...' : 'Change SDK'}
                    </button>
                  </>
                )}
              </div>
            </div>

             {/* RED */}
             <div style={styles.engineCard}>
              <div style={styles.engineInfo}>
                <div style={styles.engineTitle}>RED R3D SDK</div>
                <div className="engineDesc" style={styles.engineDesc}>
                  <a href="https://www.red.com/downloads" target="_blank" rel="noreferrer" style={{color: '#60a5fa', textDecoration: 'none'}}>Download RED SDK Archive</a> from RED.com (or install system-wide).
                </div>
                <div style={styles.engineStatus}>
                  Status: {engines?.red?.installed ? 
                    <span style={{color: '#4ade80'}}>Installed</span> : 
                    <span style={{color: '#f87171'}}>Not Installed</span>}
                </div>
              </div>
              <div style={{...styles.engineAction, display: 'flex', gap: '8px', flexWrap: 'wrap', justifyContent: 'flex-end'}}>
                {!engines?.red?.installed ? (
                  <>
                    <button 
                      style={installing === 'red_auto' ? styles.btnDisabled : styles.btnInstall} 
                      onClick={() => handleAutoDetect('red')}
                      disabled={installing === 'red_auto'}
                    >
                      {installing === 'red_auto' ? 'Detecting...' : 'Auto-Detect'}
                    </button>
                    <button 
                      style={installing === 'red' ? styles.btnDisabled : styles.btnSecondary} 
                      onClick={() => triggerFileUpload('red')}
                      disabled={installing === 'red'}
                    >
                      {installing === 'red' ? 'Installing...' : 'Locate SDK ZIP'}
                    </button>
                  </>
                ) : (
                  <>
                    <button style={styles.btnSuccess} disabled>Ready</button>
                    <button 
                      style={installing === 'red' ? styles.btnDisabled : styles.btnSecondary} 
                      onClick={() => triggerFileUpload('red')}
                      disabled={installing === 'red'}
                      title="Re-install or point LoaderFlow at a different RED SDK archive"
                    >
                      {installing === 'red' ? 'Installing...' : 'Change SDK'}
                    </button>
                  </>
                )}
              </div>
            </div>

          </div>

          <h3 style={{marginTop: '32px', color: '#f3f4f6'}}>LUT Management (Auto-CST)</h3>
          <p style={styles.desc}>
            Manage standard camera LUTs for Auto Color Space Transform. Drop official .cube files into their respective folders.
          </p>
          <div style={styles.engineCard}>
            <div style={styles.engineInfo}>
              <div style={styles.engineTitle}>LUT Library ({navigator.userAgent.indexOf('Mac') > -1 ? '~/Movies/LoaderFlow_LUTs/' : '~/Videos/LoaderFlow_LUTs/'})</div>
              <div style={styles.engineDesc}>
                {lutStatus?.counts ? Object.entries(lutStatus.counts).map(([brand, count]) => (
                  <span key={brand} style={{marginRight: '12px'}}>{brand}: <strong style={{color: count > 0 ? '#4ade80' : '#f87171'}}>{count}</strong></span>
                )) : 'Loading...'}
              </div>
            </div>
            <div style={{...styles.engineAction, gap: '8px', display: 'flex', flexWrap: 'wrap'}}>
              <button 
                style={styles.btnSecondary} 
                onClick={() => fetchLuts(true)}
                disabled={isLutRefreshing}
                title="Rescan LUT folder immediately"
              >
                <span style={{ display: 'inline-block', transform: isLutRefreshing ? 'rotate(360deg)' : 'none', transition: 'transform 0.5s ease', marginRight: '4px' }}>🔄</span>
                {isLutRefreshing ? 'Rescanning...' : 'Rescan'}
              </button>
              <button 
                style={{...styles.btnSecondary, background: 'rgba(56, 189, 248, 0.12)', border: '1px solid rgba(56, 189, 248, 0.4)', color: '#38bdf8'}} 
                onClick={handleRestorePresets}
                disabled={isLutRefreshing}
                title="Restore or install official mathematical camera IDT presets (ARRI, Sony, BMD, RED, Canon, etc.)"
              >
                ⚡ Re-Seed Factory IDTs
              </button>
              <button style={styles.btnSecondary} onClick={handleOpenLutFolder}>
                📂 Manage LUTs
              </button>
            </div>
          </div>
          
          <h3 style={{marginTop: '32px', color: '#f3f4f6'}}>User Preferences</h3>
          <p style={styles.desc}>
            Customize your application experience.
          </p>
          <div style={styles.engineCard}>
            <div style={styles.engineInfo}>
              <div style={styles.engineTitle}>Override Loader Name</div>
              <div style={styles.engineDesc}>
                By default, LoaderFlow uses your OS username. Enter a name here to override it in all generated reports.
              </div>
            </div>
            <div style={styles.engineAction}>
              <input autoComplete="off" spellCheck="false" 
                type="text" 
                placeholder="Custom Loader Name..." 
                value={overrideLoaderName}
                onChange={handleOverrideLoaderChange}
                style={{ padding: '8px', borderRadius: '4px', border: '1px solid #404040', background: '#1a1a1e', color: '#fff', width: '200px' }}
              />
            </div>
          </div>

          <div style={{...styles.engineCard, marginTop: '16px'}}>
            <div style={styles.engineInfo}>
              <div style={styles.engineTitle}>Proxy Naming Template</div>
              <div style={styles.engineDesc}>
                Customize the output filename for proxies. Available variables:<br/>
                <span style={{color: '#a1a1aa', fontSize: '10px'}}>{'{basename}, {scene}, {shot}, {take}, {card}, {camera}'}</span>
              </div>
            </div>
            <div style={styles.engineAction}>
              <input autoComplete="off" spellCheck="false" 
                type="text" 
                value={renameTemplate}
                onChange={handleRenameTemplateChange}
                style={{ padding: '8px', borderRadius: '4px', border: '1px solid #404040', background: '#1a1a1e', color: '#fff', width: '200px', fontFamily: 'monospace', fontSize: '11px' }}
              />
            </div>
          </div>

          {/* Console Theme & Appearance — Studio Edition only */}
          {isStudio && (
            <>
              <h3 style={{marginTop: '28px', color: '#f3f4f6'}}>Console Theme &amp; Appearance</h3>
              <p style={styles.desc}>
                Pilih tema tampilan console untuk kenyamanan mata di ruang editing gelap maupun di bawah sinar matahari lapangan. (Atau klik Logo di sidebar untuk rotasi instan).
              </p>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px', marginTop: '12px' }}>
                {themesList?.map((t) => (
                  <div 
                    key={t.id}
                    onClick={() => setCurrentTheme && setCurrentTheme(t.id)}
                    style={{
                      background: t.id === currentTheme ? 'rgba(245, 158, 11, 0.15)' : '#181d26',
                      border: t.id === currentTheme ? '2px solid #f59e0b' : '1px solid #2b3342',
                      borderRadius: '8px',
                      padding: '12px',
                      cursor: 'pointer',
                      transition: 'all 0.15s ease',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '10px'
                    }}
                  >
                    <div style={{
                      width: '28px',
                      height: '28px',
                      borderRadius: '6px',
                      background: t.color,
                      border: `2px solid ${t.accent}`,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      fontSize: '14px',
                      flexShrink: 0
                    }}>
                      {t.icon}
                    </div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontSize: '12px', fontWeight: 'bold', color: t.id === currentTheme ? '#fbbf24' : '#fff' }}>
                        {t.name}
                      </div>
                      <div style={{ fontSize: '10px', color: '#9ba7b6', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {t.desc}
                      </div>
                    </div>
                    {t.id === currentTheme && (
                      <span style={{ color: '#f59e0b', fontSize: '14px', fontWeight: 'bold' }}>✓</span>
                    )}
                  </div>
                ))}
              </div>
            </>
          )}

          <div style={{...styles.engineCard, marginTop: '16px'}}>
            <div style={styles.engineInfo}>
              <div style={styles.engineTitle}>Application Language (Tooltips)</div>
              <div style={styles.engineDesc}>
                Switch tooltip language between English (Default) and Bahasa Indonesia.
              </div>
            </div>
            <div style={styles.engineAction}>
              <button style={styles.btnSecondary} onClick={toggleLanguage}>
                {lang === 'id' ? '🇮🇩 Bahasa Indonesia' : '🇺🇸 English'}
              </button>
            </div>
          </div>

          <div style={{...styles.engineCard, marginTop: '16px'}}>
            <div style={styles.engineInfo}>
              <div style={styles.engineTitle}>Storage Optimization</div>
              <div style={styles.engineDesc}>
                Convert legacy PNG stills to JPG in the currently opened project to save disk space.<br/>
                <span style={{color: '#a1a1aa', fontSize: '10px'}}>{destDir ? `Project: ${destDir}` : 'No project opened.'}</span>
              </div>
              {optimizeResult && (
                <div style={{ fontSize: '12px', marginTop: '4px', color: optimizeResult.success ? '#10b981' : '#ef4444' }}>
                  {optimizeResult.message}
                </div>
              )}
            </div>
            <div style={styles.engineAction}>
              <button 
                style={(!destDir || optimizing) ? styles.btnDisabled : styles.btnSecondary} 
                onClick={handleOptimizeStills}
                disabled={!destDir || optimizing}
              >
                {optimizing ? 'Converting...' : 'Convert PNG to JPG'}
              </button>
            </div>
          </div>
          <h3 style={{marginTop: '32px', color: '#f3f4f6'}}>Help & User Guide</h3>
          <p style={styles.desc}>
            Panduan ringkas alur kerja lapangan dan daftar pintasan keyboard.
          </p>
          <div style={{...styles.engineCard, marginTop: '16px'}}>
            <div style={styles.engineInfo}>
              <div style={styles.engineTitle}>Official Operational Manual</div>
              <div style={styles.engineDesc}>
                Akses ringkasan alur kerja lapangan (Ingest ➔ Tagging ➔ Multi-LUT ➔ Transcode ➔ 7 Exporters) dan cheatsheet keyboard.
              </div>
            </div>
            <div style={styles.engineAction}>
              <button 
                style={styles.btnSecondary} 
                onClick={() => setShowQuickGuide(true)}
              >
                View Quick Guide
              </button>
            </div>
          </div>
        </div>
      </div>

      {showQuickGuide && (
        <div style={styles.overlay} onClick={() => setShowQuickGuide(false)}>
          <div 
            style={{
              ...styles.modal, 
              width: '780px', 
              maxHeight: '85vh',
              border: '1px solid #ff7700'
            }} 
            onClick={(e) => e.stopPropagation()}
          >
            <div style={styles.header}>
              <div style={{display: 'flex', alignItems: 'center', gap: '10px'}}>
                <span style={{fontSize: '18px', fontWeight: 'bold', color: '#ff7700'}}>⚡ LOADERFLOW QUICK GUIDE</span>
                <span style={{fontSize: '12px', background: '#333', padding: '2px 8px', borderRadius: '4px', color: '#aaa'}}>v1.1 Pro</span>
              </div>
              <button style={styles.closeButton} onClick={() => setShowQuickGuide(false)}>×</button>
            </div>
            <div style={{...styles.content, fontSize: '13px', lineHeight: '1.6', color: '#ccc'}}>
              <div style={{marginBottom: '20px', padding: '12px', background: 'rgba(255,119,0,0.08)', borderRadius: '8px', borderLeft: '3px solid #ff7700'}}>
                <strong style={{color: '#fff'}}>6 Langkah Alur Kerja Lapangan (Field Workflow):</strong>
                <ol style={{margin: '8px 0 0 18px', padding: 0}}>
                  <li style={{marginBottom: '4px'}}><strong style={{color: '#ffaa44'}}>Setup Project (Tab 1):</strong> Masukkan Project Title, Prefix (cth: BM), tipe Movie/Series, dan info kru.</li>
                  <li style={{marginBottom: '4px'}}><strong style={{color: '#ffaa44'}}>Ingest Media & Audio (Tab 1):</strong> Pilih Source Card, masukkan Label (A001), Camera Label (CAM A), dan Hash Checksum (xxHash64 / MD5).</li>
                  <li style={{marginBottom: '4px'}}><strong style={{color: '#ffaa44'}}>Shoot List (Tab 2):</strong> Beri tag Scene, Shot, Take, Rating (OK, ALT, NG), dan tentukan mode rename (Rename di Metadata / Rename Proxy File).</li>
                  <li style={{marginBottom: '4px'}}><strong style={{color: '#ffaa44'}}>Still Gallery (Tab 3):</strong> Bandingkan 3 slot warna: <strong>LUT 1</strong> (Production Look), <strong>LOG</strong> (Camera RAW), dan <strong>LUT 2</strong> (Alternative Look).</li>
                  <li style={{marginBottom: '4px'}}><strong style={{color: '#ffaa44'}}>Transcode Proxy (Tab 4):</strong> Pilih FFmpeg Pro atau DaVinci Resolve Engine (ProRes / DNxHR / H.264 dengan burn-in timecode).</li>
                  <li style={{marginBottom: '4px'}}><strong style={{color: '#ffaa44'}}>Laporan & Delivery (Tab 5 & 6):</strong> Pilih 3 tipe sorting (Global by Card, Editor by Scene, Daily by Date) untuk diekspor ke HTML, PDF, CSV, dan XML NLE conforming.</li>
                </ol>
              </div>

              <div style={{marginBottom: '16px'}}>
                <strong style={{color: '#fff', fontSize: '14px'}}>⌨️ Cheatsheet Keyboard Shortcuts:</strong>
                <div style={{display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px', marginTop: '8px'}}>
                  <div style={{background: '#222', padding: '8px 12px', borderRadius: '6px', display: 'flex', justifyContent: 'space-between'}}>
                    <span style={{color: '#888'}}>Play / Pause Video</span>
                    <kbd style={{background: '#333', padding: '2px 6px', borderRadius: '3px', color: '#fff'}}>Space</kbd>
                  </div>
                  <div style={{background: '#222', padding: '8px 12px', borderRadius: '6px', display: 'flex', justifyContent: 'space-between'}}>
                    <span style={{color: '#888'}}>Shuttle Playback</span>
                    <kbd style={{background: '#333', padding: '2px 6px', borderRadius: '3px', color: '#fff'}}>J / K / L</kbd>
                  </div>
                  <div style={{background: '#222', padding: '8px 12px', borderRadius: '6px', display: 'flex', justifyContent: 'space-between'}}>
                    <span style={{color: '#888'}}>Step 1 Frame</span>
                    <kbd style={{background: '#333', padding: '2px 6px', borderRadius: '3px', color: '#fff'}}>← / →</kbd>
                  </div>
                  <div style={{background: '#222', padding: '8px 12px', borderRadius: '6px', display: 'flex', justifyContent: 'space-between'}}>
                    <span style={{color: '#888'}}>Ganti Slot Gallery</span>
                    <kbd style={{background: '#333', padding: '2px 6px', borderRadius: '3px', color: '#fff'}}>1 (LUT1) / 2 (LOG) / 3 (LUT2)</kbd>
                  </div>
                  <div style={{background: '#222', padding: '8px 12px', borderRadius: '6px', display: 'flex', justifyContent: 'space-between'}}>
                    <span style={{color: '#888'}}>Navigasi Antar Klip</span>
                    <kbd style={{background: '#333', padding: '2px 6px', borderRadius: '3px', color: '#fff'}}>↑ / ↓</kbd>
                  </div>
                  <div style={{background: '#222', padding: '8px 12px', borderRadius: '6px', display: 'flex', justifyContent: 'space-between'}}>
                    <span style={{color: '#888'}}>Simpan Metadata</span>
                    <kbd style={{background: '#333', padding: '2px 6px', borderRadius: '3px', color: '#fff'}}>Cmd + S / Ctrl + S</kbd>
                  </div>
                </div>
              </div>

              <div style={{textAlign: 'right', marginTop: '16px'}}>
                <button 
                  style={{...styles.btnSecondary, background: '#ff7700', color: '#000', fontWeight: 'bold'}}
                  onClick={() => setShowQuickGuide(false)}
                >
                  Tutup Panduan
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
      {filePickerOpen && (
        <FilePicker
          isOpen={filePickerOpen}
          pickFile={true}
          promptTitle={`Select ${activePickerEngine ? activePickerEngine.toUpperCase() : ''} SDK Archive (.zip, .tar.gz) or Executable`}
          onClose={() => {
            setFilePickerOpen(false);
            setActivePickerEngine(null);
          }}
          onSelect={(selectedPath) => {
            setFilePickerOpen(false);
            if (activePickerEngine) {
              const eng = activePickerEngine;
              setActivePickerEngine(null);
              installEngineFromPath(eng, selectedPath);
            }
          }}
        />
      )}
    </div>
  );
}

const styles = {
  overlay: {
    position: 'fixed', top: 0, left: 0, right: 0, bottom: 0,
    backgroundColor: 'rgba(0,0,0,0.85)',
    display: 'flex', justifyContent: 'center', alignItems: 'center',
    zIndex: 9999, backdropFilter: 'blur(5px)'
  },
  modal: {
    backgroundColor: '#1e1e1e',
    borderRadius: '12px',
    width: '600px',
    maxWidth: '90%',
    boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.5)',
    border: '1px solid #333',
    display: 'flex', flexDirection: 'column',
    maxHeight: '90vh'
  },
  header: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    padding: '20px 24px',
    borderBottom: '1px solid #333'
  },
  closeButton: {
    background: 'transparent', border: 'none', color: '#9ca3af', fontSize: '28px', cursor: 'pointer',
    padding: 0, lineHeight: 1
  },
  content: {
    padding: '24px',
    overflowY: 'auto'
  },
  desc: {
    color: '#9ca3af', fontSize: '14px', marginBottom: '24px', lineHeight: '1.5'
  },
  errorBox: {
    backgroundColor: 'rgba(239, 68, 68, 0.1)', border: '1px solid #ef4444', color: '#ef4444',
    padding: '12px', borderRadius: '8px', marginBottom: '16px', fontSize: '14px'
  },
  successBox: {
    backgroundColor: 'rgba(34, 197, 94, 0.1)', border: '1px solid #22c55e', color: '#4ade80',
    padding: '12px', borderRadius: '8px', marginBottom: '16px', fontSize: '14px'
  },
  engineList: {
    display: 'flex', flexDirection: 'column', gap: '16px'
  },
  engineCard: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    backgroundColor: '#262626', padding: '16px', borderRadius: '8px', border: '1px solid #404040'
  },
  engineInfo: {
    flex: 1, textAlign: 'left'
  },
  engineTitle: {
    fontSize: '16px', fontWeight: 'bold', color: '#f3f4f6', marginBottom: '4px'
  },
  engineDesc: {
    fontSize: '13px', color: '#9ca3af', marginBottom: '8px'
  },
  engineStatus: {
    fontSize: '12px', fontWeight: '500'
  },
  btnInstall: {
    backgroundColor: '#3b82f6', color: 'white', border: 'none', padding: '8px 16px', borderRadius: '6px',
    cursor: 'pointer', fontSize: '14px', fontWeight: '500', transition: 'background 0.2s'
  },
  btnSecondary: {
    backgroundColor: '#4b5563', color: 'white', border: 'none', padding: '8px 16px', borderRadius: '6px',
    cursor: 'pointer', fontSize: '14px', fontWeight: '500', transition: 'background 0.2s'
  },
  btnDisabled: {
    backgroundColor: '#374151', color: '#9ca3af', border: 'none', padding: '8px 16px', borderRadius: '6px',
    cursor: 'not-allowed', fontSize: '14px', fontWeight: '500'
  },
  btnSuccess: {
    backgroundColor: '#059669', color: 'white', border: 'none', padding: '8px 16px', borderRadius: '6px',
    cursor: 'default', fontSize: '14px', fontWeight: '500'
  }
};
