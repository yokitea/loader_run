// Extracted from QuickCDLModal.jsx (frontend split, phase 3).
import FilePicker from '../../FilePicker';
import { findFactoryLutMatch } from '../lib/lut';
import PrimarySlider from '../widgets/PrimarySlider';
import GradeConsole from './GradeConsole';

export default function RightConsoleArea({ availableLuts, bypass, canvasRef, clip, contrast, curves, curvesRef, customLutEnabled, customLutMix, customLutPath, customLutSize, deckLinkActive, exposure, fetchLuts, getTestChartCanvas, glContextRef, gradeTab, handleOpenLutFolder, handleSelectLutPath, handleUnloadCube, hasVideo, highlights, ipCamImgRef, isLiveMode, isLutRefreshing, isNativeActive, isPlaying, isScrubbingRef, loadedImageElement, logFormat, lutLibraryDir, markDirty, notes, offset, pivot, power, renderWebGL, resetAllNeutral, saturation, scopeTrigger, selectedInputDeviceId, setContrast, setCurves, setCustomLutMix, setCustomLutMode, setExposure, setFilePickerOpen, setGradeTab, setHighlights, setNotes, setOffset, setPivot, setPower, setSaturation, setShadows, setSlope, setTemperature, setTint, shadows, slope, temperature, testChartCanvasRef, tint, updateScopesRef, uploadCurveTexture, videoRef }) {
  return (
            <div style={{
              flex: '0 0 430px',
              width: '430px',
              background: 'var(--panel-bg)',
              display: 'flex',
              flexDirection: 'column',
              padding: '1.2rem',
              overflowY: 'auto',
              gap: '10px'
            }}>
              {/* Header & Mode Tabs */}
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', borderBottom: '1px solid var(--border-color)', paddingBottom: '0.5rem' }}>
                <div style={{ display: 'flex', gap: '4px', background: '#12151b', padding: '2px', borderRadius: '6px', border: '1px solid var(--border-color)' }}>
                  <button
                    onClick={() => setGradeTab('wheels')}
                    style={{
                      padding: '4px 10px',
                      fontSize: '0.72rem',
                      fontWeight: 700,
                      borderRadius: '4px',
                      border: 'none',
                      cursor: 'pointer',
                      background: gradeTab === 'wheels' ? 'var(--accent)' : 'transparent',
                      color: gradeTab === 'wheels' ? '#fff' : 'var(--text-muted)'
                    }}
                  >
                    🎛️ Color Wheels
                  </button>
                  <button
                    onClick={() => setGradeTab('primaries')}
                    style={{
                      padding: '4px 10px',
                      fontSize: '0.72rem',
                      fontWeight: 700,
                      borderRadius: '4px',
                      border: 'none',
                      cursor: 'pointer',
                      background: gradeTab === 'primaries' ? 'var(--accent)' : 'transparent',
                      color: gradeTab === 'primaries' ? '#fff' : 'var(--text-muted)'
                    }}
                  >
                    🎚️ Primaries
                  </button>
                  <button
                    onClick={() => setGradeTab('numbers')}
                    style={{
                      padding: '4px 10px',
                      fontSize: '0.72rem',
                      fontWeight: 700,
                      borderRadius: '4px',
                      border: 'none',
                      cursor: 'pointer',
                      background: gradeTab === 'numbers' ? 'var(--accent)' : 'transparent',
                      color: gradeTab === 'numbers' ? '#fff' : 'var(--text-muted)'
                    }}
                  >
                    📊 RGB Numbers
                  </button>
                  <button
                    onClick={() => setGradeTab('curves')}
                    style={{
                      padding: '4px 10px',
                      fontSize: '0.72rem',
                      fontWeight: 700,
                      borderRadius: '4px',
                      border: 'none',
                      cursor: 'pointer',
                      background: gradeTab === 'curves' ? 'var(--accent)' : 'transparent',
                      color: gradeTab === 'curves' ? '#fff' : 'var(--text-muted)'
                    }}
                  >
                    📈 Curves
                  </button>
                </div>
    
                <button
                  onClick={resetAllNeutral}
                  style={{
                    fontSize: '0.72rem',
                    padding: '4px 8px',
                    background: '#1e2430',
                    border: '1px solid var(--border-color)',
                    borderRadius: '4px',
                    color: 'var(--text-muted)',
                    cursor: 'pointer'
                  }}
                  title="Reset all grading adjustments & loaded LUT to default"
                >
                  ↺ Reset All
                </button>
              </div>
    
              {/* ─── SECTION 1: PRIMARY EXPOSURE & WHITE BALANCE (Always accessible) ─── */}
              <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#fbbf24', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '2px' }}>
                  EXPOSURE &amp; WHITE BALANCE
                </div>
    
                <PrimarySlider
                  label="☀️ Exposure"
                  value={exposure}
                  min={-4.0}
                  max={4.0}
                  step={0.01}
                  defaultValue={0.0}
                  unit="EV"
                  color="#fbbf24"
                  onChange={v => { setExposure(v); markDirty(); }}
                  onReset={() => { setExposure(0.0); markDirty(); }}
                />
    
                <PrimarySlider
                  label="🌡️ Temperature"
                  value={temperature}
                  min={-1.0}
                  max={1.0}
                  step={0.01}
                  defaultValue={0.0}
                  unit="K"
                  displayValue={Math.round(5600 + temperature * 3000)}
                  onDisplayChange={k => {
                    const newT = Math.max(-1.0, Math.min(1.0, (k - 5600) / 3000));
                    setTemperature(newT);
                    markDirty();
                  }}
                  trackGradient="linear-gradient(to right, #38bdf8 0%, #cbd5e1 50%, #f97316 100%)"
                  onChange={v => { setTemperature(v); markDirty(); }}
                  onReset={() => { setTemperature(0.0); markDirty(); }}
                />
    
                <PrimarySlider
                  label="🎨 Tint"
                  value={tint}
                  min={-1.0}
                  max={1.0}
                  step={0.01}
                  defaultValue={0.0}
                  unit="CC"
                  displayValue={Math.round(tint * 100)}
                  onDisplayChange={cc => {
                    const newTint = Math.max(-1.0, Math.min(1.0, cc / 100));
                    setTint(newTint);
                    markDirty();
                  }}
                  trackGradient="linear-gradient(to right, #22c55e 0%, #cbd5e1 50%, #ec4899 100%)"
                  onChange={v => { setTint(v); markDirty(); }}
                  onReset={() => { setTint(0.0); markDirty(); }}
                />
    
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px', marginTop: '2px' }}>
                  <PrimarySlider
                    label="🌓 Contrast"
                    value={contrast}
                    min={0.0}
                    max={2.0}
                    step={0.01}
                    defaultValue={1.0}
                    color="#38bdf8"
                    onChange={v => { setContrast(v); markDirty(); }}
                    onReset={() => { setContrast(1.0); markDirty(); }}
                  />
    
                  <PrimarySlider
                    label="⚖️ Pivot"
                    value={pivot}
                    min={0.0}
                    max={1.0}
                    step={0.01}
                    defaultValue={0.18}
                    color="#94a3b8"
                    onChange={v => { setPivot(v); markDirty(); }}
                    onReset={() => { setPivot(0.18); markDirty(); }}
                  />
                </div>
              </div>
    
              <GradeConsole grade={{ curves, curvesRef, glContextRef, gradeTab, highlights, markDirty, offset, power, renderWebGL, saturation, setCurves, setHighlights, setOffset, setPower, setSaturation, setShadows, setSlope, shadows, slope, uploadCurveTexture }} />
    
              {/* ─── SECTION: 3D LUT (SAME AS TRANSCODE: LIBRARY SELECTOR + BROWSE .CUBE + UNLOAD) ─── */}
              <div style={{
                background: 'var(--card-bg)',
                padding: '10px 12px',
                borderRadius: '8px',
                border: customLutEnabled ? '1px solid rgba(56, 189, 248, 0.4)' : '1px solid var(--border-color)',
                boxShadow: customLutEnabled ? '0 0 14px rgba(56, 189, 248, 0.15)' : 'none',
                display: 'flex',
                flexDirection: 'column',
                gap: '8px'
              }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '4px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                    <span style={{ fontSize: '0.7rem', fontWeight: 800, color: customLutEnabled ? '#38bdf8' : '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase' }}>
                      🎞️ 3D LUT LOOK (.CUBE)
                    </span>
                    {customLutEnabled && (
                      <span style={{ fontSize: '0.62rem', background: 'rgba(52, 211, 153, 0.2)', color: '#34d399', border: '1px solid rgba(52, 211, 153, 0.4)', padding: '1px 5px', borderRadius: '3px', fontWeight: 800 }}>
                        ACTIVE ({customLutSize}pt)
                      </span>
                    )}
                  </div>
    
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                    <button
                      type="button"
                      onClick={handleOpenLutFolder}
                      style={{
                        fontSize: '0.62rem',
                        padding: '2px 6px',
                        background: 'rgba(56, 189, 248, 0.1)',
                        border: '1px solid rgba(56, 189, 248, 0.3)',
                        borderRadius: '4px',
                        color: '#38bdf8',
                        cursor: 'pointer',
                        fontWeight: 600,
                        display: 'flex',
                        alignItems: 'center',
                        gap: '3px'
                      }}
                      title={`Open default LUT folder (${lutLibraryDir || (navigator.userAgent.indexOf('Mac') > -1 ? '~/Movies/LoaderFlow_LUTs' : '~/Videos/LoaderFlow_LUTs')})`}
                    >
                      📁 Open Folder
                    </button>
                    <button
                      type="button"
                      onClick={() => fetchLuts(true)}
                      disabled={isLutRefreshing}
                      style={{
                        fontSize: '0.62rem',
                        padding: '2px 6px',
                        background: 'rgba(255, 255, 255, 0.06)',
                        border: '1px solid #334155',
                        borderRadius: '4px',
                        color: '#cbd5e1',
                        cursor: 'pointer',
                        fontWeight: 600,
                        display: 'flex',
                        alignItems: 'center',
                        gap: '3px'
                      }}
                      title="Rescan LUT folder immediately"
                    >
                      <span style={{ display: 'inline-block', transform: isLutRefreshing ? 'rotate(360deg)' : 'none', transition: 'transform 0.5s ease' }}>🔄</span>
                      {isLutRefreshing ? 'Rescanning...' : 'Rescan'}
                    </button>
                    {customLutEnabled && (
                      <button
                        onClick={handleUnloadCube}
                        style={{
                          fontSize: '0.62rem',
                          padding: '2px 6px',
                          background: 'rgba(239, 68, 68, 0.15)',
                          border: '1px solid rgba(239, 68, 68, 0.4)',
                          borderRadius: '4px',
                          color: '#f87171',
                          cursor: 'pointer',
                          fontWeight: 700,
                          transition: 'all 0.15s'
                        }}
                        title="Unload / remove active 3D LUT"
                      >
                        ✕ Unload
                      </button>
                    )}
                  </div>
                </div>
    
                {/* LUT Dropdown & FilePicker Controls (Identical to Stills / Transcode template) */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                  {/* 1-Click Auto Camera Technical IDT Shortcut */}
                  {(() => {
                    if (!availableLuts || availableLuts.length === 0) return null;
                    const fmt = logFormat || '';
                    const clipCam = `${clip?.camera_brand || ''} ${clip?.camera_model || ''} ${clip?.camera || ''} ${clip?.name || ''} ${clip?.card || ''} ${clip?.original_path || ''}`.toUpperCase();
                    const match = findFactoryLutMatch(fmt, availableLuts, clipCam);
                    if (!match) return null;
                    const isCurrentMatch = customLutEnabled && customLutPath === match.path;
                    return (
                      <button
                        type="button"
                        onClick={() => handleSelectLutPath(match.path)}
                        style={{
                          padding: '4px 8px',
                          fontSize: '0.68rem',
                          fontWeight: 700,
                          borderRadius: '5px',
                          border: isCurrentMatch ? '1px solid #10b981' : '1px solid rgba(56, 189, 248, 0.4)',
                          background: isCurrentMatch ? 'rgba(16, 185, 129, 0.15)' : 'rgba(56, 189, 248, 0.12)',
                          color: isCurrentMatch ? '#34d399' : '#38bdf8',
                          cursor: 'pointer',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          transition: 'all 0.15s ease'
                        }}
                        title={`1-Click auto-detect and apply official Rec.709 IDT for ${fmt.toUpperCase()}`}
                      >
                        <span>⚡ Auto IDT ({fmt.toUpperCase()} ➔ Rec.709)</span>
                        <span style={{ fontSize: '0.6rem', opacity: 0.85 }}>{isCurrentMatch ? '✓ ACTIVE' : 'Apply'}</span>
                      </button>
                    );
                  })()}
    
                  <select
                    value={customLutPath && !availableLuts.find(l => l.path === customLutPath) ? 'custom_file' : (customLutEnabled ? (customLutPath || 'none') : 'none')}
                    onChange={e => {
                      const val = e.target.value;
                      if (val === 'none' || val === '') {
                        handleUnloadCube();
                      } else if (val === 'custom_file' || val === 'custom') {
                        setCustomLutMode('custom');
                        setFilePickerOpen(true);
                      } else {
                        handleSelectLutPath(val);
                      }
                    }}
                    style={{
                      width: '100%',
                      padding: '0.45rem 0.65rem',
                      borderRadius: '8px',
                      background: '#12151b',
                      color: customLutEnabled ? '#38bdf8' : '#f8fafc',
                      border: '1px solid #334155',
                      fontSize: '0.78rem',
                      fontWeight: customLutEnabled ? 700 : 500,
                      outline: 'none'
                    }}
                  >
                    <option value="none">None (Optional)</option>
                    {(() => {
                      const groups = {};
                      availableLuts.forEach(l => {
                        const b = l.brand || 'Custom';
                        if (!groups[b]) groups[b] = [];
                        groups[b].push(l);
                      });
                      return Object.entries(groups).map(([groupName, luts]) => (
                        <optgroup key={groupName} label={groupName.toUpperCase() === 'CUSTOM' ? '📁 CUSTOM / SHOW LOOKS' : `🎬 ${groupName.toUpperCase()} TECHNICAL IDTs`}>
                          {luts.map((l, i) => (
                            <option key={i} value={l.path}>{l.name.includes('/') ? l.name.split('/').slice(1).join('/') : l.name}</option>
                          ))}
                        </optgroup>
                      ));
                    })()}
                    <option value="custom_file">Custom LUT File...</option>
                  </select>
    
    
                  {customLutPath && !availableLuts.find(l => l.path === customLutPath) && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '0.25rem' }}>
                      <input 
                        type="text" 
                        autoComplete="off" 
                        spellCheck="false" 
                        value={customLutPath} 
                        readOnly 
                        style={{ flex: 1, fontSize: '0.75rem', padding: '0.35rem 0.5rem', borderRadius: '6px', background: '#09090b', border: '1px solid #334155', color: '#cbd5e1' }} 
                      />
                      <button 
                        type="button"
                        className="btn btn-secondary" 
                        style={{ padding: '0.35rem 0.65rem', fontSize: '0.72rem', borderRadius: '6px' }} 
                        onClick={() => setFilePickerOpen(true)}
                      >
                        Browse
                      </button>
                      <button 
                        type="button"
                        className="btn btn-secondary" 
                        style={{ padding: '0.35rem 0.65rem', fontSize: '0.72rem', borderRadius: '6px', color: '#f87171' }} 
                        onClick={handleUnloadCube}
                      >
                        Clear
                      </button>
                    </div>
                  )}
    
                  {customLutEnabled && (
                    <div style={{ marginTop: '4px' }}>
                      <PrimarySlider
                        label="🎚️ LUT Mix / Opacity"
                        value={customLutMix}
                        min={0.0}
                        max={1.0}
                        step={0.01}
                        defaultValue={1.0}
                        unit="%"
                        color="#38bdf8"
                        onChange={v => { setCustomLutMix(v); markDirty(); }}
                        onReset={() => { setCustomLutMix(1.0); markDirty(); }}
                      />
                    </div>
                  )}
                </div>
              </div>
    
              {/* ─── SECTION 2: REAL-TIME VIDEO SCOPES (Waveform / RGB Parade / Vectorscope / Histogram) ─── */}
    <ScopesSection bypass={bypass} canvasRef={canvasRef} clip={clip} deckLinkActive={deckLinkActive} getTestChartCanvas={getTestChartCanvas} hasVideo={hasVideo} ipCamImgRef={ipCamImgRef} isLiveMode={isLiveMode} isNativeActive={isNativeActive} isPlaying={isPlaying} isScrubbingRef={isScrubbingRef} loadedImageElement={loadedImageElement} offset={offset} scopeTrigger={scopeTrigger} selectedInputDeviceId={selectedInputDeviceId} temperature={temperature} testChartCanvasRef={testChartCanvasRef} updateScopesRef={updateScopesRef} videoRef={videoRef} contrast={contrast} exposure={exposure} highlights={highlights} pivot={pivot} power={power} saturation={saturation} shadows={shadows} slope={slope} tint={tint} />
    
              {/* ─── SECTION 3: COLORIST / DIT NOTES (Positioned at bottom) ─── */}
    <NotesSection markDirty={markDirty} notes={notes} setNotes={setNotes} slope={slope} />
                </div>
  );
}
