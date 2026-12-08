// Extracted from QuickCDLModal.jsx (frontend split, phase 3).

export default function FooterBar({ exportResult, handleExportSidecar, handleGrabLiveLook, handleSave, isBraw, isGrabbingStill, isLiveMode, lastExported, openExportModal, playbackToast, exporting, saveResult, saving }) {
  return (
          <div
            style={{
              padding: '0.75rem 1.5rem',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              background: 'rgba(18, 21, 27, 0.95)',
              borderTop: '1px solid var(--border-color)',
              zIndex: 10,
              gap: '1rem'
            }}
          >
            {/* Left: Status / Toast notification */}
            <div style={{ flex: 1, minWidth: 0 }}>
              {playbackToast && (
                <span style={{ fontSize: '0.8rem', fontWeight: 700, color: '#38bdf8' }}>
                  {playbackToast}
                </span>
              )}
              {saveResult && !playbackToast && (
                <span style={{ fontSize: '0.8rem', fontWeight: 700, color: saveResult.ok ? '#34d399' : '#f87171' }}>
                  {saveResult.ok ? '✅ ' : '❌ '}{saveResult.msg}
                </span>
              )}
              {exportResult && !playbackToast && !saveResult && (
                <span style={{ fontSize: '0.8rem', fontWeight: 700, color: exportResult.ok ? '#34d399' : '#f87171' }}>
                  {exportResult.ok ? '✅ ' : '❌ '}{exportResult.msg}
                </span>
              )}
              {!saveResult && !exportResult && !playbackToast && (
                <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                  {isLiveMode ? (
                    <span>🔴 Live Video In Mode · Press <strong>📸 GRAB LOOK STILL</strong> to stage on-set snapshot · CDL XML & session looks sync with Ingest</span>
                  ) : (
                    <span>Shortcuts: <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>Space</kbd> Play/Pause · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>←</kbd><kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>→</kbd> Step Frame · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>I</kbd><kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>O</kbd> In/Out · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>P</kbd> Set Thumb · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>1..6</kbd> Assists · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>B</kbd> Bypass</span>
                  )}
                </span>
              )}
            </div>
    
            {/* Right: Export & Save Buttons */}
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              {isLiveMode && (
                <button
                  onClick={handleGrabLiveLook}
                  disabled={isGrabbingStill}
                  style={{
                    padding: '0.5rem 1rem',
                    fontSize: '0.8rem',
                    fontWeight: 800,
                    borderRadius: '6px',
                    border: 'none',
                    background: 'var(--accent)',
                    color: '#000',
                    cursor: isGrabbingStill ? 'not-allowed' : 'pointer',
                    boxShadow: '0 0 14px rgba(232, 106, 37, 0.4)',
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '4px'
                  }}
                >
                  <span>📸</span>
                  <span>{isGrabbingStill ? 'CAPTURING...' : 'GRAB LOOK STILL'}</span>
                </button>
              )}
    
              {isBraw && (
                <button
                  onClick={handleExportSidecar}
                  disabled={!!exporting}
                  style={{
                    padding: '0.5rem 1rem',
                    fontSize: '0.8rem',
                    fontWeight: 700,
                    borderRadius: '6px',
                    border: lastExported === 'sidecar' ? '1px solid #34d399' : (exporting === 'sidecar' ? '1px solid #f97316' : '1px solid #334155'),
                    background: lastExported === 'sidecar' ? 'rgba(52, 211, 153, 0.25)' : (exporting === 'sidecar' ? 'rgba(249, 115, 22, 0.25)' : '#1e2430'),
                    color: lastExported === 'sidecar' ? '#34d399' : (exporting === 'sidecar' ? '#fb923c' : '#f8fafc'),
                    cursor: exporting ? 'not-allowed' : 'pointer',
                    opacity: exporting === 'sidecar' ? 0.6 : 1,
                    transition: 'all 0.15s ease',
                    boxShadow: lastExported === 'sidecar' ? '0 0 14px rgba(52, 211, 153, 0.4)' : 'none'
                  }}
                  title="Generate Blackmagic RAW .sidecar metadata file beside RAW master for DaVinci Resolve auto-conforming"
                >
                  {exporting === 'sidecar' ? '⏳ Exporting...' : (lastExported === 'sidecar' ? '✅ Exported .sidecar!' : '🎥 Export .sidecar')}
                </button>
              )}
    
              <button
                onClick={() => openExportModal('cdl')}
                disabled={!!exporting}
                style={{
                  padding: '0.5rem 1rem',
                  fontSize: '0.8rem',
                  fontWeight: 700,
                  borderRadius: '6px',
                  border: lastExported === 'cdl' ? '1px solid #34d399' : '1px solid #334155',
                  background: lastExported === 'cdl' ? 'rgba(52, 211, 153, 0.25)' : '#1e2430',
                  color: lastExported === 'cdl' ? '#34d399' : '#f8fafc',
                  cursor: exporting ? 'not-allowed' : 'pointer',
                  opacity: exporting === 'cdl' ? 0.6 : 1,
                  boxShadow: lastExported === 'cdl' ? '0 0 14px rgba(52, 211, 153, 0.4)' : 'none',
                  transition: 'all 0.15s ease'
                }}
              >
                {exporting === 'cdl' ? '⏳ Exporting...' : (lastExported === 'cdl' ? '✅ Exported .cdl!' : '📄 Export .cdl')}
              </button>
    
              <button
                onClick={() => openExportModal('cube33')}
                disabled={!!exporting}
                style={{
                  padding: '0.5rem 1rem',
                  fontSize: '0.8rem',
                  fontWeight: 700,
                  borderRadius: '6px',
                  border: lastExported === 'cube33' ? '1px solid #34d399' : '1px solid #334155',
                  background: lastExported === 'cube33' ? 'rgba(52, 211, 153, 0.25)' : '#1e2430',
                  color: lastExported === 'cube33' ? '#34d399' : '#f8fafc',
                  cursor: exporting ? 'not-allowed' : 'pointer',
                  opacity: exporting === 'cube33' ? 0.6 : 1,
                  boxShadow: lastExported === 'cube33' ? '0 0 14px rgba(52, 211, 153, 0.4)' : 'none',
                  transition: 'all 0.15s ease'
                }}
              >
                {exporting === 'cube33' ? '⏳ Exporting...' : (lastExported === 'cube33' ? '✅ Exported 33x33!' : '🎞️ Export .cube 33x33')}
              </button>
    
              <button
                onClick={() => openExportModal('cube65')}
                disabled={!!exporting}
                style={{
                  padding: '0.5rem 1rem',
                  fontSize: '0.8rem',
                  fontWeight: 700,
                  borderRadius: '6px',
                  border: lastExported === 'cube65' ? '1px solid #34d399' : '1px solid #334155',
                  background: lastExported === 'cube65' ? 'rgba(52, 211, 153, 0.25)' : '#1e2430',
                  color: lastExported === 'cube65' ? '#34d399' : '#f8fafc',
                  cursor: exporting ? 'not-allowed' : 'pointer',
                  opacity: exporting === 'cube65' ? 0.6 : 1,
                  boxShadow: lastExported === 'cube65' ? '0 0 14px rgba(52, 211, 153, 0.4)' : 'none',
                  transition: 'all 0.15s ease'
                }}
              >
                {exporting === 'cube65' ? '⏳ Exporting...' : (lastExported === 'cube65' ? '✅ Exported 65x65!' : '🎞️ .cube 65x65')}
              </button>
    
              <button
                onClick={handleSave}
                disabled={saving}
                style={{
                  padding: '0.5rem 1.25rem',
                  fontSize: '0.85rem',
                  fontWeight: 800,
                  borderRadius: '6px',
                  border: 'none',
                  background: 'var(--accent)',
                  color: '#fff',
                  cursor: saving ? 'not-allowed' : 'pointer',
                  opacity: saving ? 0.6 : 1,
                  boxShadow: '0 0 16px var(--studio-glow)',
                  transition: 'all 0.15s'
                }}
              >
                {saving ? '⏳ Saving...' : '💾 Save to Session'}
              </button>
            </div>
          </div>
  );
}
