import React, { useState, useEffect } from 'react'
import { apiFetch } from '../services/tauriBridge';
import { extractErrorMessage } from '../utils/errors';
import { FolderOpen, Layers, CheckCircle2, AlertTriangle, HardDrive, ArrowRight, ShieldCheck, RefreshCw, X } from 'lucide-react'
import FilePicker from './FilePicker'

export default function ProjectMergeModal({ isOpen, onClose, targetDestDir, onMergeSuccess }) {
  const [sourceDir, setSourceDir] = useState('')
  const [pickerOpen, setPickerOpen] = useState(false)
  const [inspecting, setInspecting] = useState(false)
  const [inspection, setInspection] = useState(null)
  const [errorMsg, setErrorMsg] = useState(null)
  const [merging, setMerging] = useState(false)
  const [mergeResult, setMergeResult] = useState(null)

  // Options
  const [includeRaw, setIncludeRaw] = useState(true)
  const [includeProxies, setIncludeProxies] = useState(true)
  const [includeStills, setIncludeStills] = useState(true)
  const [includeAudio, setIncludeAudio] = useState(true)
  const [copyMode, setCopyMode] = useState('copy') // 'copy' | 'move'

  useEffect(() => {
    if (isOpen) {
      setSourceDir('')
      setInspection(null)
      setErrorMsg(null)
      setMergeResult(null)
      setMerging(false)
    }
  }, [isOpen])

  const handleInspect = async (src) => {
    if (!src || !targetDestDir) return
    setInspecting(true)
    setErrorMsg(null)
    setInspection(null)
    try {
      const res = await apiFetch('/api/project/merge/inspect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          target_dest_dir: targetDestDir,
          source_project_dir: src
        })
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Inspection failed')
      setInspection(data)
    } catch (err) {
      setErrorMsg(extractErrorMessage(err))
    } finally {
      setInspecting(false)
    }
  }

  const handleExecuteMerge = async () => {
    if (!inspection || !targetDestDir || !sourceDir) return
    setMerging(true)
    setErrorMsg(null)
    try {
      const res = await apiFetch('/api/project/merge/execute', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          target_dest_dir: targetDestDir,
          source_project_dir: sourceDir,
          include_raw: includeRaw,
          include_proxies: includeProxies,
          include_stills: includeStills,
          include_audio: includeAudio,
          copy_mode: copyMode
        })
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Consolidation failed')
      setMergeResult(data)
      if (onMergeSuccess) {
        onMergeSuccess(data)
      }
    } catch (err) {
      setErrorMsg(extractErrorMessage(err))
    } finally {
      setMerging(false)
    }
  }

  if (!isOpen) return null

  return (
    <div style={{
      position: 'fixed',
      inset: 0,
      background: 'rgba(0, 0, 0, 0.85)',
      backdropFilter: 'blur(10px)',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      zIndex: 9999,
      padding: '20px'
    }}>
      <div style={{
        background: '#0d1117',
        border: '1px solid #30363d',
        borderRadius: '12px',
        width: '100%',
        maxWidth: '680px',
        maxHeight: '90vh',
        display: 'flex',
        flexDirection: 'column',
        boxShadow: '0 20px 50px rgba(0,0,0,0.8)',
        overflow: 'hidden'
      }}>
        {/* Modal Header */}
        <div style={{
          padding: '16px 20px',
          borderBottom: '1px solid #21262d',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          background: '#161b22'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <div style={{ background: 'rgba(56, 189, 248, 0.15)', padding: '6px', borderRadius: '8px' }}>
              <Layers size={22} style={{ color: '#38bdf8' }} />
            </div>
            <div>
              <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 800, color: '#f0f6fc' }}>
                Consolidate & Merge Project from SSD / Drive
              </h3>
              <p style={{ margin: 0, fontSize: '0.75rem', color: '#8b949e' }}>
                Join footage, cards, proxies, and metadata from a secondary SSD into your active project
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            style={{
              background: 'transparent',
              border: 'none',
              color: '#8b949e',
              cursor: 'pointer',
              padding: '4px',
              borderRadius: '6px',
              display: 'flex'
            }}
          >
            <X size={20} />
          </button>
        </div>

        {/* Modal Body */}
        <div style={{ padding: '20px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '16px' }}>
          
          {/* Target Active Project Box */}
          <div style={{
            background: 'rgba(34, 197, 94, 0.06)',
            border: '1px solid rgba(34, 197, 94, 0.25)',
            borderRadius: '8px',
            padding: '12px 14px',
            display: 'flex',
            alignItems: 'center',
            gap: '12px'
          }}>
            <HardDrive size={22} style={{ color: '#4ade80', flexShrink: 0 }} />
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#4ade80', textTransform: 'uppercase', letterSpacing: '0.08em' }}>
                Target Active Project (Destination)
              </div>
              <div style={{ fontSize: '0.82rem', fontFamily: 'monospace', color: '#f0f6fc', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {targetDestDir || 'No active project directory'}
              </div>
            </div>
          </div>

          {/* Source Project Selection */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
            <label style={{ fontSize: '0.8rem', fontWeight: 700, color: '#c9d1d9' }}>
              Select Source Project Folder (from SSD 2 / External Drive):
            </label>
            <div style={{ display: 'flex', gap: '8px' }}>
              <input
                type="text"
                readOnly
                value={sourceDir}
                placeholder="Click Browse to select project folder on other SSD..."
                style={{
                  flex: 1,
                  background: '#0d1117',
                  border: '1px solid #30363d',
                  borderRadius: '6px',
                  padding: '8px 12px',
                  fontSize: '0.82rem',
                  color: '#f0f6fc',
                  fontFamily: 'monospace'
                }}
              />
              <button
                onClick={() => setPickerOpen(true)}
                style={{
                  background: '#21262d',
                  border: '1px solid #30363d',
                  borderRadius: '6px',
                  padding: '8px 16px',
                  fontSize: '0.82rem',
                  fontWeight: 700,
                  color: '#c9d1d9',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px'
                }}
              >
                <FolderOpen size={16} /> Browse...
              </button>
            </div>
          </div>

          {/* Inspection Loading State */}
          {inspecting && (
            <div style={{ padding: '20px', textAlign: 'center', color: '#38bdf8', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '10px' }}>
              <RefreshCw size={18} className="spin" />
              <span style={{ fontSize: '0.85rem', fontWeight: 700 }}>Inspecting source project structure and cards...</span>
            </div>
          )}

          {/* Error Message */}
          {errorMsg && (
            <div style={{
              background: 'rgba(239, 68, 68, 0.1)',
              border: '1px solid rgba(239, 68, 68, 0.3)',
              borderRadius: '8px',
              padding: '12px 14px',
              display: 'flex',
              alignItems: 'center',
              gap: '10px',
              color: '#f87171',
              fontSize: '0.82rem'
            }}>
              <AlertTriangle size={18} style={{ flexShrink: 0 }} />
              <span>{errorMsg}</span>
            </div>
          )}

          {/* Inspection Results & Options */}
          {inspection && !inspecting && !mergeResult && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              {/* Summary Stats Grid */}
              <div style={{
                display: 'grid',
                gridTemplateColumns: '1fr 1fr 1fr',
                gap: '10px',
                background: '#161b22',
                padding: '12px',
                borderRadius: '8px',
                border: '1px solid #21262d'
              }}>
                <div>
                  <span style={{ fontSize: '0.68rem', color: '#8b949e', textTransform: 'uppercase', display: 'block' }}>New Cards Found</span>
                  <span style={{ fontSize: '1.2rem', fontWeight: 800, color: '#38bdf8' }}>{inspection.new_cards_count} Cards</span>
                </div>
                <div>
                  <span style={{ fontSize: '0.68rem', color: '#8b949e', textTransform: 'uppercase', display: 'block' }}>New Clips</span>
                  <span style={{ fontSize: '1.2rem', fontWeight: 800, color: '#4ade80' }}>{inspection.new_clips_count} Clips</span>
                </div>
                <div>
                  <span style={{ fontSize: '0.68rem', color: '#8b949e', textTransform: 'uppercase', display: 'block' }}>Est. Transfer Size</span>
                  <span style={{ fontSize: '1.2rem', fontWeight: 800, color: '#fbbf24' }}>{inspection.total_estimated_formatted}</span>
                </div>
              </div>

              {/* Cards List Preview */}
              <div>
                <span style={{ fontSize: '0.75rem', fontWeight: 700, color: '#c9d1d9', marginBottom: '6px', display: 'block' }}>
                  Detected Camera Cards to Merge:
                </span>
                <div style={{
                  maxHeight: '120px',
                  overflowY: 'auto',
                  background: '#0d1117',
                  border: '1px solid #21262d',
                  borderRadius: '6px',
                  padding: '8px'
                }}>
                  {inspection.cards && inspection.cards.length > 0 ? (
                    inspection.cards.map((c, i) => (
                      <div key={i} style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        padding: '4px 8px',
                        borderBottom: i < inspection.cards.length - 1 ? '1px solid #161b22' : 'none',
                        fontSize: '0.78rem'
                      }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <span style={{
                            padding: '1px 6px',
                            borderRadius: '3px',
                            fontSize: '0.68rem',
                            fontWeight: 800,
                            background: c.is_new ? 'rgba(56, 189, 248, 0.2)' : 'rgba(100, 116, 139, 0.2)',
                            color: c.is_new ? '#38bdf8' : '#94a3b8'
                          }}>
                            {c.is_new ? 'NEW' : 'EXISTS'}
                          </span>
                          <span style={{ fontWeight: 700, color: '#f0f6fc' }}>{c.card}</span>
                        </div>
                        <span style={{ color: '#8b949e', fontFamily: 'monospace' }}>
                          {c.file_count} files • {c.size_formatted}
                        </span>
                      </div>
                    ))
                  ) : (
                    <div style={{ fontSize: '0.78rem', color: '#8b949e', padding: '6px' }}>
                      No separate card folders detected in ingested_raw.
                    </div>
                  )}
                </div>
              </div>

              {/* Transfer Assets Checkboxes */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                <span style={{ fontSize: '0.75rem', fontWeight: 700, color: '#c9d1d9' }}>Assets to Consolidate:</span>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.78rem', color: '#e6edf3', cursor: 'pointer' }}>
                    <input type="checkbox" checked={includeRaw} onChange={e => setIncludeRaw(e.target.checked)} />
                    📹 RAW Master Footage ({inspection.total_raw_formatted})
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.78rem', color: '#e6edf3', cursor: 'pointer' }}>
                    <input type="checkbox" checked={includeProxies} onChange={e => setIncludeProxies(e.target.checked)} />
                    ⚡ Proxies ({inspection.proxies_formatted})
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.78rem', color: '#e6edf3', cursor: 'pointer' }}>
                    <input type="checkbox" checked={includeStills} onChange={e => setIncludeStills(e.target.checked)} />
                    🖼️ Stills & LUT Grids ({inspection.stills_formatted})
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.78rem', color: '#e6edf3', cursor: 'pointer' }}>
                    <input type="checkbox" checked={includeAudio} onChange={e => setIncludeAudio(e.target.checked)} />
                    🎙️ Synced Audio ({inspection.audio_formatted})
                  </label>
                </div>
              </div>

              {/* Target Disk Space Indicator */}
              <div style={{
                background: inspection.has_enough_space ? 'rgba(34, 197, 94, 0.05)' : 'rgba(239, 68, 68, 0.1)',
                border: inspection.has_enough_space ? '1px solid rgba(34, 197, 94, 0.2)' : '1px solid rgba(239, 68, 68, 0.3)',
                borderRadius: '6px',
                padding: '8px 12px',
                fontSize: '0.75rem',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                color: inspection.has_enough_space ? '#4ade80' : '#f87171'
              }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                  <HardDrive size={14} />
                  <span>Target Drive Free Space: <strong>{inspection.target_disk_free_formatted}</strong></span>
                </div>
                <span>{inspection.has_enough_space ? '✅ Space Available' : '⚠️ Low Disk Space'}</span>
              </div>
            </div>
          )}

          {/* Merge Success Result */}
          {mergeResult && (
            <div style={{
              background: 'rgba(34, 197, 94, 0.1)',
              border: '1px solid rgba(34, 197, 94, 0.3)',
              borderRadius: '8px',
              padding: '16px',
              display: 'flex',
              flexDirection: 'column',
              gap: '10px',
              textAlign: 'center',
              alignItems: 'center'
            }}>
              <CheckCircle2 size={36} style={{ color: '#4ade80' }} />
              <div>
                <h4 style={{ margin: 0, fontSize: '1rem', color: '#4ade80', fontWeight: 800 }}>
                  Project Consolidation Complete!
                </h4>
                <p style={{ margin: '4px 0 0', fontSize: '0.8rem', color: '#e6edf3' }}>
                  {mergeResult.message}
                </p>
              </div>
            </div>
          )}
        </div>

        {/* Modal Footer */}
        <div style={{
          padding: '14px 20px',
          borderTop: '1px solid #21262d',
          display: 'flex',
          justifyContent: 'flex-end',
          gap: '10px',
          background: '#161b22'
        }}>
          {mergeResult ? (
            <button
              onClick={onClose}
              style={{
                background: '#238636',
                color: '#ffffff',
                border: 'none',
                borderRadius: '6px',
                padding: '8px 20px',
                fontSize: '0.85rem',
                fontWeight: 700,
                cursor: 'pointer'
              }}
            >
              Done / Close
            </button>
          ) : (
            <>
              <button
                onClick={onClose}
                disabled={merging}
                style={{
                  background: 'transparent',
                  color: '#8b949e',
                  border: '1px solid #30363d',
                  borderRadius: '6px',
                  padding: '8px 16px',
                  fontSize: '0.82rem',
                  fontWeight: 600,
                  cursor: merging ? 'not-allowed' : 'pointer'
                }}
              >
                Cancel
              </button>
              <button
                onClick={handleExecuteMerge}
                disabled={!inspection || merging || !inspection.has_enough_space}
                style={{
                  background: (!inspection || merging || !inspection.has_enough_space) ? '#21262d' : '#E86A25',
                  color: (!inspection || merging || !inspection.has_enough_space) ? '#8b949e' : '#ffffff',
                  border: 'none',
                  borderRadius: '6px',
                  padding: '8px 20px',
                  fontSize: '0.85rem',
                  fontWeight: 800,
                  cursor: (!inspection || merging || !inspection.has_enough_space) ? 'not-allowed' : 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  boxShadow: inspection && !merging ? '0 4px 12px rgba(232, 106, 37, 0.4)' : 'none'
                }}
              >
                {merging ? (
                  <>
                    <RefreshCw size={16} className="spin" />
                    Consolidating Media & Merging Metadata...
                  </>
                ) : (
                  <>
                    <Layers size={16} />
                    Start Consolidate & Merge
                  </>
                )}
              </button>
            </>
          )}
        </div>
      </div>

      {/* FilePicker for Source Project Folder */}
      {pickerOpen && (
        <FilePicker
          isOpen={pickerOpen}
          onClose={() => setPickerOpen(false)}
          onSelect={(selectedPath) => {
            setPickerOpen(false)
            setSourceDir(selectedPath)
            handleInspect(selectedPath)
          }}
          type="dest"
          title="Select Source Project Folder on SSD / External Drive"
          initialPath={sourceDir || '/Volumes'}
        />
      )}
    </div>
  )
}
