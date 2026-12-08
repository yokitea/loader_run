// Extracted from QuickCDLModal.jsx (frontend split, phase 3).
import { apiFetch } from '../../../services/tauriBridge';

export default function TopControlBar({ batchApplying, bypass, clip, deckLinkActive, deckLinkDevices, deckLinkLoading, handleBatchApply, handleClose, handleCopyGrade, handleGrabLiveLook, handleMatchShot, handlePasteGrade, handleSwitchViewMode, handleToggleDeckLink, inputDevices, isGrabbingStill, isLiveMode, matchLoading, offset, probeDeckLink, refClip, sdiSyncOffset, selectedDeckLinkIndex, selectedDeckLinkMode, selectedInputDeviceId, setBypass, setSdiSyncOffset, setSelectedDeckLinkIndex, setSelectedDeckLinkMode, setSelectedInputDeviceId, setSlateCam, setSlateScene, setSlateShot, setSlateTake, setSplitScreenMode, slateCam, slateScene, slateShot, slateTake, splitScreenMode, viewMode }) {
  return (
          <div
            style={{
              padding: '0.45rem 1.25rem',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              background: '#0d1015',
              borderBottom: '1px solid rgba(255, 255, 255, 0.08)',
              zIndex: 10,
              gap: '0.75rem',
              flexWrap: 'nowrap',
              boxSizing: 'border-box',
              minHeight: '44px'
            }}
          >
            {/* Left: Inspector Brand Badge / Live Feed Controls */}
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', minWidth: 0, flexWrap: 'nowrap' }}>
              {isLiveMode ? (
                <div style={{
                  display: 'inline-flex', alignItems: 'center', gap: '6px',
                  height: '26px', padding: '0 8px', borderRadius: '4px',
                  background: 'rgba(239, 68, 68, 0.15)',
                  border: '1px solid rgba(239, 68, 68, 0.4)',
                  color: '#ef4444', fontSize: '0.7rem', fontWeight: 800, letterSpacing: '0.4px',
                  boxSizing: 'border-box', flexShrink: 0
                }}>
                  <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: '#ef4444', display: 'inline-block', boxShadow: '0 0 6px #ef4444' }}></span>
                  <span>LIVE GRADE</span>
                </div>
              ) : (
                <div style={{
                  display: 'inline-flex', alignItems: 'center', gap: '5px',
                  height: '26px', padding: '0 8px', borderRadius: '4px',
                  background: 'rgba(232, 106, 37, 0.12)',
                  border: '1px solid rgba(232, 106, 37, 0.3)',
                  color: '#f97316', fontSize: '0.7rem', fontWeight: 700, letterSpacing: '0.4px',
                  boxSizing: 'border-box'
                }}>
                  <span>🎨</span>
                  <span>COLOR GRADE</span>
                </div>
              )}
    
              {/* Video In Source Switcher (Live Mode Only) */}
              {isLiveMode && inputDevices.length > 0 && (
                <select
                  value={selectedInputDeviceId}
                  onChange={e => setSelectedInputDeviceId(e.target.value)}
                  style={{
                    height: '24px',
                    maxWidth: '170px',
                    fontSize: '0.68rem',
                    padding: '0 6px',
                    background: '#14171d',
                    color: '#cbd5e1',
                    border: '1px solid rgba(255, 255, 255, 0.15)',
                    borderRadius: '3px',
                    outline: 'none',
                    cursor: 'pointer'
                  }}
                  title="Select Live Video Input (Webcam / USB Capture Card / SDI In)"
                >
                  {inputDevices.map(d => (
                    <option key={d.deviceId || d.index} value={d.deviceId || d.index}>
                      {d.name}
                    </option>
                  ))}
                </select>
              )}
    
              {/* On-Set Slate Inputs (Live Mode Only) */}
              {isLiveMode && (
                <div style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', background: '#07090c', padding: '2px 6px', borderRadius: '4px', border: '1px solid rgba(255, 255, 255, 0.08)' }}>
                  <input
                    type="text"
                    value={slateCam}
                    onChange={e => setSlateCam(e.target.value)}
                    placeholder="CAM"
                    style={{ width: '46px', height: '20px', fontSize: '0.65rem', background: '#14171d', border: '1px solid #334155', borderRadius: '2px', color: 'var(--accent)', fontWeight: 800, padding: '0 3px', textAlign: 'center' }}
                    title="Camera Label (e.g. CAM A)"
                  />
                  <span style={{ fontSize: '0.62rem', color: '#64748b' }}>SC</span>
                  <input
                    type="text"
                    value={slateScene}
                    onChange={e => setSlateScene(e.target.value)}
                    placeholder="1"
                    style={{ width: '28px', height: '20px', fontSize: '0.65rem', background: '#14171d', border: '1px solid #334155', borderRadius: '2px', color: '#f8fafc', fontWeight: 700, padding: '0 2px', textAlign: 'center' }}
                    title="Scene Number"
                  />
                  <span style={{ fontSize: '0.62rem', color: '#64748b' }}>SH</span>
                  <input
                    type="text"
                    value={slateShot}
                    onChange={e => setSlateShot(e.target.value)}
                    placeholder="1"
                    style={{ width: '28px', height: '20px', fontSize: '0.65rem', background: '#14171d', border: '1px solid #334155', borderRadius: '2px', color: '#f8fafc', fontWeight: 700, padding: '0 2px', textAlign: 'center' }}
                    title="Shot Number"
                  />
                  <span style={{ fontSize: '0.62rem', color: '#64748b' }}>TK</span>
                  <input
                    type="text"
                    value={slateTake}
                    onChange={e => setSlateTake(e.target.value)}
                    placeholder="1"
                    style={{ width: '28px', height: '20px', fontSize: '0.65rem', background: '#14171d', border: '1px solid #334155', borderRadius: '2px', color: '#f8fafc', fontWeight: 700, padding: '0 2px', textAlign: 'center' }}
                    title="Take Number"
                  />
                </div>
              )}
    
              {/* 📸 Grab Look Still Action (Live Mode Only) */}
              {isLiveMode && (
                <button
                  onClick={handleGrabLiveLook}
                  disabled={isGrabbingStill}
                  style={{
                    height: '24px',
                    padding: '0 8px',
                    borderRadius: '4px',
                    fontWeight: 800,
                    fontSize: '0.68rem',
                    cursor: isGrabbingStill ? 'not-allowed' : 'pointer',
                    background: 'var(--accent)',
                    color: '#000',
                    border: 'none',
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '3px',
                    boxShadow: '0 0 8px rgba(232, 106, 37, 0.4)',
                    flexShrink: 0
                  }}
                  title="Capture Live Still JPG + ASC CDL XML + Staged JSON metadata"
                >
                  <span>📸</span>
                  <span>{isGrabbingStill ? 'CAPTURING...' : 'GRAB LOOK STILL'}</span>
                </button>
              )}
            </div>
    
            {/* Center: View Switcher Tabs (Segmented Monitor Controller) */}
            <div style={{
              display: 'inline-flex',
              background: '#07090c',
              padding: '2px',
              borderRadius: '6px',
              border: '1px solid rgba(255, 255, 255, 0.1)',
              gap: '2px',
              alignItems: 'center',
              height: '28px',
              boxSizing: 'border-box'
            }}>
              {[
                { id: 'lut1', label: 'LUT 1', key: '1' },
                { id: 'log', label: 'LOG', key: '2' },
                { id: 'false_color', label: 'FALSE COLOR', key: '3' },
                { id: 'zebra', label: 'ZEBRA', key: '4' },
                { id: 'blue_only', label: 'BLUE ONLY', key: '5' },
                { id: 'mono', label: 'MONO', key: '6' }
              ].map(tab => {
                const isActive = viewMode === tab.id;
                return (
                  <button
                    key={tab.id}
                    onClick={() => handleSwitchViewMode(tab.id)}
                    style={{
                      height: '24px',
                      padding: '0 8px',
                      fontSize: '0.7rem',
                      fontWeight: isActive ? 700 : 500,
                      borderRadius: '4px',
                      border: 'none',
                      cursor: 'pointer',
                      background: isActive ? 'rgba(255, 255, 255, 0.12)' : 'transparent',
                      color: isActive ? '#ffffff' : '#64748b',
                      boxShadow: isActive ? '0 1px 2px rgba(0, 0, 0, 0.4)' : 'none',
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '3px',
                      transition: 'all 0.12s ease',
                      boxSizing: 'border-box'
                    }}
                    onMouseEnter={e => { if (!isActive) e.currentTarget.style.color = '#cbd5e1'; }}
                    onMouseLeave={e => { if (!isActive) e.currentTarget.style.color = '#64748b'; }}
                  >
                    <span>{tab.label}</span>
                    <span style={{ fontSize: '0.6rem', opacity: isActive ? 0.8 : 0.4 }}>[{tab.key}]</span>
                  </button>
                );
              })}
            </div>
    
            {/* Right: DeckLink SDI Broadcast Output, Grade Tools, Bypass & Close */}
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
    
              {deckLinkDevices.length > 0 ? (
                <div style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  height: '28px',
                  gap: '4px',
                  background: '#07090c',
                  padding: '2px 4px',
                  borderRadius: '6px',
                  border: deckLinkActive ? '1px solid rgba(34, 197, 94, 0.4)' : '1px solid rgba(255, 255, 255, 0.08)',
                  boxSizing: 'border-box'
                }}>
                  <select
                    value={typeof selectedDeckLinkIndex === 'number' && selectedDeckLinkIndex >= 0 ? selectedDeckLinkIndex : (deckLinkDevices[0]?.index ?? 0)}
                    onChange={e => {
                      const val = parseInt(e.target.value, 10);
                      if (!isNaN(val) && val >= 0) {
                        setSelectedDeckLinkIndex(val);
                        try { localStorage.setItem('loaderflow_selected_decklink_index', String(val)); } catch (_) {}
                      }
                    }}
                    disabled={deckLinkActive}
                    style={{
                      height: '22px',
                      minWidth: '140px',
                      fontSize: '0.68rem',
                      padding: '0 6px',
                      background: '#14171d',
                      color: '#cbd5e1',
                      border: '1px solid rgba(255, 255, 255, 0.1)',
                      borderRadius: '3px',
                      cursor: deckLinkActive ? 'not-allowed' : 'pointer',
                      boxSizing: 'border-box'
                    }}
                    title="Select Blackmagic DeckLink SDI Port"
                  >
                    {deckLinkDevices.map(d => (
                      <option key={d.index} value={d.index}>
                        {d.name}
                      </option>
                    ))}
                  </select>
    
                  <select
                    value={selectedDeckLinkMode}
                    onChange={e => setSelectedDeckLinkMode(e.target.value)}
                    disabled={deckLinkActive}
                    style={{
                      height: '22px',
                      minWidth: '88px',
                      fontSize: '0.68rem',
                      padding: '0 6px',
                      background: '#14171d',
                      color: '#cbd5e1',
                      border: '1px solid rgba(255, 255, 255, 0.1)',
                      borderRadius: '3px',
                      cursor: deckLinkActive ? 'not-allowed' : 'pointer',
                      boxSizing: 'border-box'
                    }}
                    title="Select SDI Broadcast Resolution & Framerate (Auto-matches Clip FPS)"
                  >
                    <optgroup label="HD 1080p (Progressive)">
                      <option value="1080p2398">1080p 23.98</option>
                      <option value="1080p24">1080p 24</option>
                      <option value="1080p25">1080p 25</option>
                      <option value="1080p2997">1080p 29.97</option>
                      <option value="1080p30">1080p 30</option>
                      <option value="1080p50">1080p 50</option>
                      <option value="1080p5994">1080p 59.94</option>
                      <option value="1080p60">1080p 60</option>
                    </optgroup>
                    <optgroup label="HD 1080i (Interlaced)">
                      <option value="1080i50">1080i 50</option>
                      <option value="1080i5994">1080i 59.94</option>
                      <option value="1080i60">1080i 60</option>
                    </optgroup>
                    <optgroup label="HD 720p">
                      <option value="720p50">720p 50</option>
                      <option value="720p5994">720p 59.94</option>
                      <option value="720p60">720p 60</option>
                    </optgroup>
                  </select>
    
                  {/* SDI Frame Sync Calibration Slider */}
                  <div style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '5px',
                    background: 'rgba(255, 255, 255, 0.04)',
                    border: '1px solid rgba(255, 255, 255, 0.08)',
                    borderRadius: '3px',
                    padding: '1px 6px',
                    height: '22px',
                    boxSizing: 'border-box',
                    flexShrink: 0
                  }} title="SDI Frame Sync Calibration (-30 to +30 frames offset to lock computer display and SDI broadcast monitor)">
                    <span style={{ fontSize: '0.6rem', fontWeight: 700, color: '#64748b', flexShrink: 0 }}>SYNC</span>
                    <input
                      type="range"
                      min="-30"
                      max="30"
                      step="0.5"
                      value={sdiSyncOffset}
                      onChange={(e) => {
                        const val = parseFloat(e.target.value);
                        setSdiSyncOffset(val);
                        try { localStorage.setItem('loaderflow_sdi_sync_offset', String(val)); } catch (_) {}
                        if (deckLinkActive) {
                          apiFetch('/api/decklink/update_grade', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ sync_offset_frames: val })
                          }).catch(() => {});
                        }
                      }}
                      style={{
                        width: '56px',
                        height: '4px',
                        cursor: 'pointer',
                        accentColor: '#38bdf8',
                        flexShrink: 0
                      }}
                    />
                    <span style={{
                      width: '40px',
                      minWidth: '40px',
                      textAlign: 'right',
                      fontWeight: 700,
                      color: '#38bdf8',
                      fontSize: '0.62rem',
                      fontVariantNumeric: 'tabular-nums',
                      fontFamily: 'monospace',
                      display: 'inline-block',
                      flexShrink: 0
                    }}>
                      {sdiSyncOffset > 0 ? `+${sdiSyncOffset}` : sdiSyncOffset}f
                    </span>
                  </div>
    
                  <button
                    onClick={handleToggleDeckLink}
                    disabled={deckLinkLoading}
                    style={{
                      height: '22px',
                      padding: '0 6px',
                      fontSize: '0.68rem',
                      fontWeight: 700,
                      borderRadius: '3px',
                      border: deckLinkActive ? '1px solid #16a34a' : '1px solid rgba(255, 255, 255, 0.1)',
                      background: deckLinkActive ? 'rgba(22, 163, 74, 0.2)' : 'transparent',
                      color: deckLinkActive ? '#4ade80' : '#64748b',
                      cursor: 'pointer',
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '4px',
                      transition: 'all 0.15s',
                      boxSizing: 'border-box'
                    }}
                    title="Toggle Live Broadcast SDI Output via Blackmagic DeckLink"
                  >
                    <span style={{ fontSize: '6px', color: deckLinkActive ? '#22c55e' : '#475569' }}>●</span>
                    <span>{deckLinkActive ? 'SDI LIVE' : 'SDI'}</span>
                  </button>
                </div>
              ) : (
                <div
                  onClick={probeDeckLink}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    height: '28px',
                    gap: '4px',
                    background: '#07090c',
                    padding: '0 8px',
                    borderRadius: '6px',
                    border: '1px solid rgba(255, 255, 255, 0.08)',
                    cursor: 'pointer',
                    fontSize: '0.68rem',
                    color: '#64748b',
                    transition: 'all 0.15s',
                    boxSizing: 'border-box'
                  }}
                  title="Running in GPU WebGL Mode • Click to scan for connected Blackmagic DeckLink cards"
                >
                  <span style={{ fontSize: '6px', color: '#38bdf8' }}>●</span>
                  <span>GPU MODE (NO SDI ↻)</span>
                </div>
              )}
    
              {/* Grade Clipboard (Copy / Paste / Batch) */}
              <div style={{
                display: 'inline-flex',
                alignItems: 'center',
                height: '28px',
                gap: '2px',
                background: '#07090c',
                padding: '2px',
                borderRadius: '6px',
                border: '1px solid rgba(255, 255, 255, 0.08)',
                boxSizing: 'border-box'
              }}>
                <button
                  onClick={handleCopyGrade}
                  style={{
                    height: '24px',
                    padding: '0 7px',
                    fontSize: '0.68rem',
                    fontWeight: 600,
                    borderRadius: '4px',
                    border: 'none',
                    background: 'transparent',
                    color: '#94a3b8',
                    cursor: 'pointer',
                    transition: 'all 0.12s',
                    display: 'inline-flex', alignItems: 'center', gap: '3px',
                    boxSizing: 'border-box'
                  }}
                  onMouseEnter={e => { e.currentTarget.style.background = 'rgba(255,255,255,0.06)'; e.currentTarget.style.color = '#fff'; }}
                  onMouseLeave={e => { e.currentTarget.style.background = 'transparent'; e.currentTarget.style.color = '#94a3b8'; }}
                  title="Copy Grade (ASC CDL & 3D LUT) to Clipboard [⌘C / Ctrl+C]"
                >
                  <span>📋</span> Copy
                </button>
                <button
                  onClick={handlePasteGrade}
                  style={{
                    height: '24px',
                    padding: '0 7px',
                    fontSize: '0.68rem',
                    fontWeight: 600,
                    borderRadius: '4px',
                    border: 'none',
                    background: 'transparent',
                    color: '#94a3b8',
                    cursor: 'pointer',
                    transition: 'all 0.12s',
                    display: 'inline-flex', alignItems: 'center', gap: '3px',
                    boxSizing: 'border-box'
                  }}
                  onMouseEnter={e => { e.currentTarget.style.background = 'rgba(255,255,255,0.06)'; e.currentTarget.style.color = '#fff'; }}
                  onMouseLeave={e => { e.currentTarget.style.background = 'transparent'; e.currentTarget.style.color = '#94a3b8'; }}
                  title="Paste Grade from Clipboard [⌘V / Ctrl+V]"
                >
                  <span>📥</span> Paste
                </button>
                {!isLiveMode && clip.scene && (
                  <button
                    onClick={() => handleBatchApply('scene')}
                    disabled={batchApplying !== null}
                    style={{
                      height: '24px',
                      padding: '0 8px',
                      fontSize: '0.68rem',
                      fontWeight: 600,
                      borderRadius: '4px',
                      border: batchApplying === 'scene' ? '1px solid #6366f1' : '1px solid rgba(255, 255, 255, 0.12)',
                      background: batchApplying === 'scene' ? 'rgba(99, 102, 241, 0.25)' : 'rgba(255, 255, 255, 0.04)',
                      color: batchApplying === 'scene' ? '#818cf8' : '#cbd5e1',
                      cursor: batchApplying !== null ? 'wait' : 'pointer',
                      transition: 'all 0.15s',
                      display: 'inline-flex', alignItems: 'center', gap: '3px',
                      boxSizing: 'border-box'
                    }}
                    onMouseEnter={e => {
                      if (batchApplying !== 'scene') {
                        e.currentTarget.style.background = 'rgba(255, 255, 255, 0.08)';
                        e.currentTarget.style.borderColor = 'rgba(255, 255, 255, 0.25)';
                        e.currentTarget.style.color = '#fff';
                      }
                    }}
                    onMouseLeave={e => {
                      if (batchApplying !== 'scene') {
                        e.currentTarget.style.background = 'rgba(255, 255, 255, 0.04)';
                        e.currentTarget.style.borderColor = 'rgba(255, 255, 255, 0.12)';
                        e.currentTarget.style.color = '#cbd5e1';
                      }
                    }}
                    title={`Apply current Look to all clips in Scene ${clip.scene}`}
                  >
                    {batchApplying === 'scene' ? '⏳' : null} Scene {clip.scene}
                  </button>
                )}
                {!isLiveMode && clip.card && (
                  <button
                    onClick={() => handleBatchApply('card')}
                    disabled={batchApplying !== null}
                    style={{
                      height: '24px',
                      padding: '0 8px',
                      fontSize: '0.68rem',
                      fontWeight: 600,
                      borderRadius: '4px',
                      border: batchApplying === 'card' ? '1px solid #6366f1' : '1px solid rgba(255, 255, 255, 0.12)',
                      background: batchApplying === 'card' ? 'rgba(99, 102, 241, 0.25)' : 'rgba(255, 255, 255, 0.04)',
                      color: batchApplying === 'card' ? '#818cf8' : '#cbd5e1',
                      cursor: batchApplying !== null ? 'wait' : 'pointer',
                      transition: 'all 0.15s',
                      display: 'inline-flex', alignItems: 'center', gap: '3px',
                      boxSizing: 'border-box'
                    }}
                    onMouseEnter={e => {
                      if (batchApplying !== 'card') {
                        e.currentTarget.style.background = 'rgba(255, 255, 255, 0.08)';
                        e.currentTarget.style.borderColor = 'rgba(255, 255, 255, 0.25)';
                        e.currentTarget.style.color = '#fff';
                      }
                    }}
                    onMouseLeave={e => {
                      if (batchApplying !== 'card') {
                        e.currentTarget.style.background = 'rgba(255, 255, 255, 0.04)';
                        e.currentTarget.style.borderColor = 'rgba(255, 255, 255, 0.12)';
                        e.currentTarget.style.color = '#cbd5e1';
                      }
                    }}
                    title={`Apply current Look to all clips in Card ${clip.card}`}
                  >
                    {batchApplying === 'card' ? '⏳' : null} Card {clip.card}
                  </button>
                )}
              </div>
    
              {/* Split Screen / Color Match Button */}
              <button
                onClick={() => setSplitScreenMode(prev => !prev)}
                style={{
                  height: '28px',
                  padding: '0 8px',
                  fontSize: '0.7rem',
                  fontWeight: 600,
                  borderRadius: '6px',
                  border: splitScreenMode ? '1px solid rgba(255, 255, 255, 0.3)' : '1px solid rgba(255, 255, 255, 0.1)',
                  background: splitScreenMode ? 'rgba(255, 255, 255, 0.12)' : 'transparent',
                  color: splitScreenMode ? '#ffffff' : '#94a3b8',
                  cursor: 'pointer',
                  transition: 'all 0.12s',
                  display: 'inline-flex', alignItems: 'center', gap: '4px',
                  boxSizing: 'border-box'
                }}
                onMouseEnter={e => { if (!splitScreenMode) { e.currentTarget.style.background = 'rgba(255,255,255,0.06)'; e.currentTarget.style.color = '#fff'; } }}
                onMouseLeave={e => { if (!splitScreenMode) { e.currentTarget.style.background = 'transparent'; e.currentTarget.style.color = '#94a3b8'; } }}
                title="Toggle Multi-Cam Split Screen Inspector [M]"
              >
                <span>🔀</span> {splitScreenMode ? 'EXIT SPLIT' : 'SPLIT [M]'}
              </button>
    
              {splitScreenMode && refClip && (
                <button
                  onClick={handleMatchShot}
                  disabled={matchLoading}
                  style={{
                    height: '28px',
                    padding: '0 8px',
                    fontSize: '0.7rem',
                    fontWeight: 600,
                    borderRadius: '6px',
                    border: '1px solid rgba(245, 158, 11, 0.3)',
                    background: matchLoading ? 'rgba(245,158,11,0.05)' : 'rgba(245,158,11,0.12)',
                    color: matchLoading ? '#78350f' : '#fbbf24',
                    cursor: matchLoading ? 'not-allowed' : 'pointer',
                    transition: 'all 0.12s',
                    display: 'inline-flex', alignItems: 'center', gap: '4px',
                    boxSizing: 'border-box'
                  }}
                  title="Auto Color Match: Match current clip to reference clip [X]"
                >
                  <span>🎯</span> {matchLoading ? 'Matching...' : 'MATCH [X]'}
                </button>
              )}
    
              <button
                onClick={() => setBypass(prev => !prev)}
                style={{
                  height: '28px',
                  padding: '0 8px',
                  fontSize: '0.7rem',
                  fontWeight: 600,
                  borderRadius: '6px',
                  border: bypass ? '1px solid #d97706' : '1px solid rgba(255, 255, 255, 0.1)',
                  background: bypass ? 'rgba(217, 119, 6, 0.15)' : 'transparent',
                  color: bypass ? '#fbbf24' : '#94a3b8',
                  cursor: 'pointer',
                  display: 'inline-flex', alignItems: 'center', gap: '4px',
                  transition: 'all 0.12s',
                  boxSizing: 'border-box'
                }}
                onMouseEnter={e => { if (!bypass) { e.currentTarget.style.background = 'rgba(255,255,255,0.06)'; e.currentTarget.style.color = '#fff'; } }}
                onMouseLeave={e => { if (!bypass) { e.currentTarget.style.background = 'transparent'; e.currentTarget.style.color = '#94a3b8'; } }}
                title="Toggle Bypass Grading [B]"
              >
                <span>{bypass ? '👁️' : '🚫'}</span> {bypass ? 'BYPASSED' : 'BYPASS [B]'}
              </button>
    
              <button
                onClick={handleClose}
                style={{
                  height: '28px',
                  padding: '0 10px',
                  fontSize: '0.75rem',
                  fontWeight: 600,
                  borderRadius: '6px',
                  border: '1px solid rgba(239, 68, 68, 0.3)',
                  background: 'rgba(239, 68, 68, 0.08)',
                  color: '#f87171',
                  cursor: 'pointer',
                  display: 'inline-flex', alignItems: 'center', gap: '4px',
                  transition: 'all 0.15s',
                  boxSizing: 'border-box'
                }}
                onMouseEnter={e => { e.currentTarget.style.background = '#dc2626'; e.currentTarget.style.color = '#fff'; e.currentTarget.style.borderColor = '#dc2626'; }}
                onMouseLeave={e => { e.currentTarget.style.background = 'rgba(239, 68, 68, 0.08)'; e.currentTarget.style.color = '#f87171'; e.currentTarget.style.borderColor = 'rgba(239, 68, 68, 0.3)'; }}
                title="Close Live Grade [ESC]"
              >
                <span>✕</span> Close
              </button>
            </div>
          </div>
  );
}
