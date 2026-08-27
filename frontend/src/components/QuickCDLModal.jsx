import React, { useState, useEffect, useRef, useCallback } from 'react';

const API = 'http://127.0.0.1:8000';

// ─── Supported log formats (fetched from /api/color/formats) ───
const FALLBACK_FORMATS = [
  { id: 'arri_logc3',  label: 'ARRI LogC3 (AWG3 / Alexa Mini, LF, SXT)' },
  { id: 'arri_logc4',  label: 'ARRI LogC4 (AWG4 / Alexa 35)' },
  { id: 'red_log3g10', label: 'RED Log3G10 (DSMC2, Komodo, Raptor)' },
  { id: 'sony_slog3',  label: 'Sony S-Log3 (Venice, Burano, FX3/FX6/FX9)' },
  { id: 'bmd_gen5',    label: 'Blackmagic Film Gen5 (URSA Mini Pro, Pocket 6K)' },
  { id: 'canon_clog2', label: 'Canon C-Log2 (C300 MkII, C500 MkII)' },
  { id: 'canon_clog3', label: 'Canon C-Log3 (EOS C70, R5C, C300 MkIII)' },
];

function CDLSlider({ label, value, min, max, step, onChange, color = 'var(--accent)' }) {
  return (
    <div style={{ marginBottom: '8px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '11px', color: '#94a3b8', marginBottom: '3px' }}>
        <span style={{ fontWeight: 600 }}>{label}</span>
        <input
          type="number"
          min={min}
          max={max}
          step={step}
          value={value}
          onChange={e => {
            const v = parseFloat(e.target.value);
            if (!isNaN(v)) onChange(v);
          }}
          style={{
            width: '64px',
            padding: '2px 4px',
            fontSize: '11px',
            fontFamily: 'monospace',
            textAlign: 'right',
            background: '#12151b',
            border: '1px solid #334155',
            borderRadius: '3px',
            color: '#f8fafc',
            outline: 'none'
          }}
        />
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={e => onChange(parseFloat(e.target.value))}
        style={{
          width: '100%',
          height: '5px',
          appearance: 'none',
          background: `linear-gradient(to right, ${color} 0%, ${color} ${Math.max(0, Math.min(100, ((value - min) / (max - min)) * 100))}%, #2b3342 ${Math.max(0, Math.min(100, ((value - min) / (max - min)) * 100))}%, #2b3342 100%)`,
          borderRadius: '3px',
          cursor: 'pointer',
          outline: 'none',
          border: 'none'
        }}
      />
    </div>
  );
}

export default function QuickCDLModal({ clip, destDir, onClose, onLookSaved }) {
  // ─── View mode: 'lut1' | 'log' | 'false_color' ───
  const [viewMode, setViewMode] = useState('lut1');

  // ─── Log Format ───
  const [formats, setFormats] = useState(FALLBACK_FORMATS);
  const [logFormat, setLogFormat] = useState('');
  const [logFormatDetected, setLogFormatDetected] = useState(false);

  // ─── CDL Params ───
  const [slope,      setSlope]      = useState([1.0, 1.0, 1.0]);
  const [offset,     setOffset]     = useState([0.0, 0.0, 0.0]);
  const [power,      setPower]      = useState([1.0, 1.0, 1.0]);
  const [saturation, setSaturation] = useState(1.0);
  const [notes,      setNotes]      = useState('');
  const [isDirty,    setIsDirty]    = useState(false);

  // ─── EV Analysis ───
  const [analysis,     setAnalysis]     = useState(null);
  const [analyzing,    setAnalyzing]    = useState(false);
  const [analyzeError, setAnalyzeError] = useState(null);

  // ─── Export State ───
  const [exporting,    setExporting]    = useState(null);
  const [exportResult, setExportResult] = useState(null);
  const [saving,       setSaving]       = useState(false);
  const [saveResult,   setSaveResult]   = useState(null);

  // ─── Still path resolution ───
  const getStillPath = () => {
    if (clip.lut1_still) return clip.lut1_still;
    if (clip.stills && clip.stills.lut1) return clip.stills.lut1;
    if (clip.ingest_still_path) return clip.ingest_still_path;
    return null;
  };

  const getLogStillPath = () => {
    if (clip.log_still) return clip.log_still;
    if (clip.stills && clip.stills.log) return clip.stills.log;
    return getStillPath();
  };

  const getDisplayStillUrl = () => {
    const path = viewMode === 'log' ? getLogStillPath() : getStillPath();
    if (!path) return null;
    return `${API}/api/file?path=${encodeURIComponent(path)}`;
  };

  const clipId = clip.id || clip.name;

  // ─── Initial Load & Auto-Detect ───
  useEffect(() => {
    fetch(`${API}/api/color/formats`)
      .then(r => r.json())
      .then(d => { if (d.formats) setFormats(d.formats); })
      .catch(() => {});

    const fileName = (clip.ingested_path || clip.name || '').toLowerCase();
    const ext = fileName.split('.').pop();
    let detected = '';
    if (ext === 'r3d') detected = 'red_log3g10';
    else if (ext === 'braw') detected = 'bmd_gen5';
    else if (['ari', 'arx'].includes(ext)) detected = 'arri_logc3';
    else if (clip.camera_model && clip.camera_model.toUpperCase().includes('ALEXA 35')) detected = 'arri_logc4';
    else if (clip.camera_model && clip.camera_model.toUpperCase().includes('ALEXA')) detected = 'arri_logc3';
    else if (clip.camera_model && clip.camera_model.toUpperCase().includes('SONY')) detected = 'sony_slog3';
    else if (clip.camera_model && clip.camera_model.toUpperCase().includes('CANON')) detected = 'canon_clog3';

    if (detected) {
      setLogFormat(detected);
      setLogFormatDetected(true);
    } else {
      setLogFormat('red_log3g10'); // sensible default for cinema raw
    }

    if (destDir) {
      fetch(`${API}/api/color/looks?dest_dir=${encodeURIComponent(destDir)}`)
        .then(r => r.json())
        .then(d => {
          const look = d.looks?.[clipId];
          if (look) {
            setSlope(look.slope || [1.0, 1.0, 1.0]);
            setOffset(look.offset || [0.0, 0.0, 0.0]);
            setPower(look.power || [1.0, 1.0, 1.0]);
            setSaturation(look.saturation ?? 1.0);
            setNotes(look.notes || '');
            if (look.log_format) setLogFormat(look.log_format);
          }
        })
        .catch(() => {});
    }
  }, []);

  // ─── Keyboard Navigation ───
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA' || e.target.tagName === 'SELECT') {
        return;
      }
      if (e.key === 'Escape') {
        onClose();
      } else if (e.key === '1') {
        setViewMode('lut1');
      } else if (e.key === '2') {
        setViewMode('log');
      } else if (e.key === '3') {
        setViewMode('false_color');
      } else if ((e.metaKey || e.ctrlKey) && e.key === 's') {
        e.preventDefault();
        handleSave();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [slope, offset, power, saturation, notes, logFormat, destDir, clipId]);

  // ─── Run EV analysis ───
  const runAnalysis = useCallback(async (forcedLogFormat) => {
    const stillPath = getLogStillPath() || getStillPath();
    const targetFormat = forcedLogFormat || logFormat;
    if (!stillPath || !targetFormat) {
      setAnalyzeError(!targetFormat ? 'Please select a Camera Log format.' : 'No still image available for analysis.');
      return;
    }
    setAnalyzing(true);
    setAnalyzeError(null);
    try {
      const res = await fetch(`${API}/api/color/analyze_still`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ still_path: stillPath, log_format: targetFormat, sample_step: 4 })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Analysis failed');
      setAnalysis(data.analysis);
    } catch (err) {
      setAnalyzeError(err.message);
    } finally {
      setAnalyzing(false);
    }
  }, [logFormat, clip]);

  useEffect(() => {
    if (viewMode === 'false_color' && logFormat && !analysis && !analyzing) {
      runAnalysis(logFormat);
    }
  }, [viewMode, logFormat]);

  const markDirty = () => { setIsDirty(true); setSaveResult(null); setExportResult(null); };

  const resetNeutral = () => {
    setSlope([1.0, 1.0, 1.0]);
    setOffset([0.0, 0.0, 0.0]);
    setPower([1.0, 1.0, 1.0]);
    setSaturation(1.0);
    markDirty();
  };

  const buildCDLPayload = () => ({
    dest_dir:   destDir,
    clip_id:    clipId,
    clip_name:  clip.name,
    slope,
    offset,
    power,
    saturation,
    log_format: logFormat,
    notes,
  });

  const handleSave = async () => {
    setSaving(true);
    setSaveResult(null);
    try {
      const res = await fetch(`${API}/api/color/cdl/save`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(buildCDLPayload())
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail);
      setSaveResult({ ok: true, msg: 'CDL saved to session_looks.json' });
      setIsDirty(false);
      if (onLookSaved) onLookSaved(clipId);
    } catch (err) {
      setSaveResult({ ok: false, msg: err.message });
    } finally {
      setSaving(false);
    }
  };

  const handleExportCDL = async () => {
    setExporting('cdl');
    setExportResult(null);
    try {
      const res = await fetch(`${API}/api/color/cdl/export`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(buildCDLPayload())
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail);
      setExportResult({ ok: true, msg: `CDL Exported: ${d.path}` });
    } catch (err) {
      setExportResult({ ok: false, msg: err.message });
    } finally {
      setExporting(null);
    }
  };

  const handleExportCube = async (size = 33) => {
    setExporting(`cube${size}`);
    setExportResult(null);
    try {
      const res = await fetch(`${API}/api/color/lut/export_cube`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...buildCDLPayload(), lut_size: size })
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail);
      setExportResult({ ok: true, msg: `3D LUT (${size}pt) Exported: ${d.path}` });
    } catch (err) {
      setExportResult({ ok: false, msg: err.message });
    } finally {
      setExporting(null);
    }
  };

  const stillUrl = getDisplayStillUrl();

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 99999,
        background: 'rgba(8, 10, 14, 0.97)',
        backdropFilter: 'blur(12px)',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'stretch',
        justifyContent: 'space-between',
        userSelect: 'none'
      }}
    >
      {/* ─── Top Control Bar ─── */}
      <div
        style={{
          padding: '0.75rem 1.5rem',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          background: 'rgba(18, 21, 27, 0.95)',
          borderBottom: '1px solid var(--border-color)',
          zIndex: 10,
          gap: '1rem',
          flexWrap: 'nowrap'
        }}
      >
        {/* Left: Title & Clip Meta */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', minWidth: 0 }}>
          <div style={{
            display: 'flex', alignItems: 'center', gap: '6px',
            padding: '4px 10px', borderRadius: '6px',
            background: 'rgba(245, 158, 11, 0.15)',
            border: '1px solid rgba(245, 158, 11, 0.4)',
            color: '#fbbf24', fontSize: '0.75rem', fontWeight: 800, letterSpacing: '0.5px'
          }}>
            <span>🎨</span>
            <span>EXPOSURE &amp; CDL INSPECTOR</span>
          </div>

          <span style={{
            fontSize: '0.95rem',
            fontWeight: 700,
            color: '#f8fafc',
            whiteSpace: 'nowrap',
            overflow: 'hidden',
            textOverflow: 'ellipsis'
          }}>
            {clip.name}
          </span>

          <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
            {clip.camera_model && (
              <span style={{ fontSize: '0.7rem', padding: '2px 6px', borderRadius: '4px', background: '#1e2430', border: '1px solid #334155', color: '#94a3b8' }}>
                {clip.camera_model}
              </span>
            )}
            {clip.resolution && (
              <span style={{ fontSize: '0.7rem', padding: '2px 6px', borderRadius: '4px', background: '#1e2430', border: '1px solid #334155', color: '#94a3b8' }}>
                {clip.resolution}
              </span>
            )}
            {clip.fps_str && (
              <span style={{ fontSize: '0.7rem', padding: '2px 6px', borderRadius: '4px', background: '#1e2430', border: '1px solid #334155', color: '#94a3b8' }}>
                {clip.fps_str} fps
              </span>
            )}
            {clip.card && (
              <span style={{ fontSize: '0.7rem', padding: '2px 6px', borderRadius: '4px', background: 'rgba(56, 189, 248, 0.15)', border: '1px solid rgba(56, 189, 248, 0.4)', color: '#38bdf8', fontWeight: 700 }}>
                {clip.card}
              </span>
            )}
          </div>
        </div>

        {/* Center: View Switcher Tabs */}
        <div style={{
          display: 'flex',
          background: '#12151b',
          padding: '3px',
          borderRadius: '8px',
          border: '1px solid var(--border-color)',
          gap: '4px'
        }}>
          <button
            onClick={() => setViewMode('lut1')}
            style={{
              padding: '6px 16px',
              fontSize: '0.8rem',
              fontWeight: 700,
              borderRadius: '6px',
              border: 'none',
              cursor: 'pointer',
              background: viewMode === 'lut1' ? 'var(--accent)' : 'transparent',
              color: viewMode === 'lut1' ? '#fff' : 'var(--text-muted)',
              transition: 'all 0.15s'
            }}
          >
            🎬 LUT 1 <span style={{ opacity: 0.6, fontSize: '0.7rem' }}>[1]</span>
          </button>
          <button
            onClick={() => setViewMode('log')}
            style={{
              padding: '6px 16px',
              fontSize: '0.8rem',
              fontWeight: 700,
              borderRadius: '6px',
              border: 'none',
              cursor: 'pointer',
              background: viewMode === 'log' ? 'var(--accent)' : 'transparent',
              color: viewMode === 'log' ? '#fff' : 'var(--text-muted)',
              transition: 'all 0.15s'
            }}
          >
            📷 LOG RAW <span style={{ opacity: 0.6, fontSize: '0.7rem' }}>[2]</span>
          </button>
          <button
            onClick={() => setViewMode('false_color')}
            style={{
              padding: '6px 16px',
              fontSize: '0.8rem',
              fontWeight: 800,
              borderRadius: '6px',
              border: 'none',
              cursor: 'pointer',
              background: viewMode === 'false_color' ? 'linear-gradient(135deg, #f59e0b, #d97706)' : 'transparent',
              color: viewMode === 'false_color' ? '#000' : 'var(--text-muted)',
              boxShadow: viewMode === 'false_color' ? '0 0 14px rgba(245, 158, 11, 0.4)' : 'none',
              transition: 'all 0.15s'
            }}
          >
            ⚡ STOP FALSE COLOR <span style={{ opacity: 0.7, fontSize: '0.7rem' }}>[3]</span>
          </button>
        </div>

        {/* Right: Close Button */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginRight: '4px' }}>
            Esc to exit
          </span>
          <button
            onClick={onClose}
            style={{
              padding: '0.4rem 0.8rem',
              fontSize: '0.9rem',
              fontWeight: 'bold',
              borderRadius: '6px',
              border: '1px solid #ef4444',
              background: 'rgba(239, 68, 68, 0.15)',
              color: '#f87171',
              cursor: 'pointer',
              transition: 'all 0.15s'
            }}
            onMouseEnter={e => { e.currentTarget.style.background = '#ef4444'; e.currentTarget.style.color = '#fff'; }}
            onMouseLeave={e => { e.currentTarget.style.background = 'rgba(239, 68, 68, 0.15)'; e.currentTarget.style.color = '#f87171'; }}
          >
            ✕ Close
          </button>
        </div>
      </div>

      {/* ─── Main Content Split (Full Height) ─── */}
      <div style={{ display: 'flex', flex: 1, overflow: 'hidden', minHeight: 0 }}>

        {/* ─── Left Canvas Area (~70% Width) ─── */}
        <div style={{
          flex: '1 1 70%',
          display: 'flex',
          flexDirection: 'column',
          background: '#040507',
          borderRight: '1px solid var(--border-color)',
          overflow: 'hidden',
          position: 'relative'
        }}>
          {/* Main Image Canvas Viewport */}
          <div style={{
            flex: 1,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '1.5rem',
            overflow: 'hidden',
            position: 'relative'
          }}>
            {stillUrl ? (
              <img
                src={stillUrl}
                alt={clip.name}
                style={{
                  maxWidth: '100%',
                  maxHeight: '100%',
                  objectFit: 'contain',
                  display: 'block',
                  boxShadow: '0 12px 40px rgba(0,0,0,0.9)',
                  borderRadius: '4px'
                }}
              />
            ) : (
              <div style={{ color: '#4b5563', textAlign: 'center' }}>
                <div style={{ fontSize: '48px', marginBottom: '12px' }}>🖼️</div>
                <div style={{ fontSize: '1rem', fontWeight: 600, color: '#94a3b8' }}>No still image available</div>
                <div style={{ fontSize: '0.8rem', marginTop: '6px', color: '#64748b' }}>Transcode proxy first to generate still frames</div>
              </div>
            )}

            {/* In-Canvas HUD Badge */}
            <div style={{
              position: 'absolute',
              top: '1.5rem',
              left: '1.5rem',
              background: 'rgba(18, 21, 27, 0.85)',
              border: '1px solid rgba(255,255,255,0.1)',
              backdropFilter: 'blur(8px)',
              borderRadius: '6px',
              padding: '6px 12px',
              fontSize: '0.75rem',
              color: '#cbd5e1',
              display: 'flex',
              alignItems: 'center',
              gap: '8px',
              boxShadow: '0 4px 16px rgba(0,0,0,0.6)'
            }}>
              <span style={{ fontWeight: 700, color: viewMode === 'false_color' ? '#fbbf24' : '#38bdf8' }}>
                {viewMode === 'lut1' ? '🎬 Production Look (LUT 1)' : viewMode === 'log' ? '📷 Camera Log RAW Frame' : '⚡ 15-Zone Stop False Color'}
              </span>
            </div>
          </div>

          {/* ─── Bottom EV Telemetry Panel (When in False Color or Log mode) ─── */}
          <div style={{
            background: '#0e1117',
            borderTop: '1px solid var(--border-color)',
            padding: '12px 20px',
            display: 'flex',
            flexDirection: 'column',
            gap: '10px'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '1rem' }}>
              {/* Camera Log Format Selector */}
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <span style={{ fontSize: '0.75rem', fontWeight: 700, color: '#94a3b8' }}>Camera Log Curve:</span>
                <select
                  value={logFormat}
                  onChange={e => {
                    setLogFormat(e.target.value);
                    setAnalysis(null);
                    setAnalyzeError(null);
                    runAnalysis(e.target.value);
                  }}
                  style={{
                    fontSize: '0.8rem',
                    padding: '4px 10px',
                    background: '#161b22',
                    color: '#f8fafc',
                    border: '1px solid #334155',
                    borderRadius: '6px',
                    outline: 'none',
                    fontWeight: 600
                  }}
                >
                  <option value="">— Select Log Format —</option>
                  {formats.map(f => (
                    <option key={f.id} value={f.id}>{f.label}</option>
                  ))}
                </select>
                {logFormatDetected && (
                  <span style={{ fontSize: '0.7rem', color: '#34d399', fontWeight: 700, background: 'rgba(52, 211, 153, 0.15)', padding: '2px 8px', borderRadius: '4px' }}>
                    ✓ Auto-Detected
                  </span>
                )}
                <button
                  onClick={() => runAnalysis(logFormat)}
                  disabled={!logFormat || analyzing}
                  style={{
                    padding: '4px 12px',
                    fontSize: '0.75rem',
                    fontWeight: 700,
                    borderRadius: '4px',
                    border: '1px solid #38bdf8',
                    background: 'rgba(56, 189, 248, 0.15)',
                    color: '#38bdf8',
                    cursor: (!logFormat || analyzing) ? 'not-allowed' : 'pointer',
                    opacity: (!logFormat || analyzing) ? 0.5 : 1
                  }}
                >
                  {analyzing ? '⏳ Analyzing...' : '▶ Re-Analyze'}
                </button>
              </div>

              {/* EV Metrics readout */}
              {analysis && (
                <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                  {analysis.warning_overexposed && (
                    <span style={{ fontSize: '0.75rem', background: 'rgba(239, 68, 68, 0.25)', color: '#fca5a5', border: '1px solid #ef4444', padding: '3px 8px', borderRadius: '4px', fontWeight: 800 }}>
                      ⚠️ HIGHLIGHT CLIPPING
                    </span>
                  )}
                  {analysis.warning_underexposed && (
                    <span style={{ fontSize: '0.75rem', background: 'rgba(108, 52, 131, 0.3)', color: '#d8b4fe', border: '1px solid #a855f7', padding: '3px 8px', borderRadius: '4px', fontWeight: 800 }}>
                      ⚠️ CRUSHED BLACKS
                    </span>
                  )}
                  <div style={{ fontSize: '0.78rem', color: '#94a3b8', display: 'flex', gap: '10px' }}>
                    <span>Avg: <strong style={{ color: '#f8fafc', fontFamily: 'monospace' }}>{analysis.avg_ev > 0 ? '+' : ''}{analysis.avg_ev} EV</strong></span>
                    <span>Peak: <strong style={{ color: '#f8fafc', fontFamily: 'monospace' }}>{analysis.peak_ev > 0 ? '+' : ''}{analysis.peak_ev} EV</strong></span>
                    <span>Shadow: <strong style={{ color: '#f8fafc', fontFamily: 'monospace' }}>{analysis.shadow_ev > 0 ? '+' : ''}{analysis.shadow_ev} EV</strong></span>
                  </div>
                </div>
              )}
            </div>

            {analyzeError && (
              <div style={{ fontSize: '0.75rem', color: '#f87171', background: 'rgba(239, 68, 68, 0.1)', padding: '6px 10px', borderRadius: '4px', border: '1px solid rgba(239, 68, 68, 0.3)' }}>
                ⚠️ {analyzeError}
              </div>
            )}

            {/* 15-Zone False Color Bar Chart */}
            {analysis && analysis.zone_breakdown && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                <div style={{ display: 'flex', gap: '3px', alignItems: 'flex-end', height: '42px' }}>
                  {analysis.zone_breakdown.map((zone, i) => (
                    <div
                      key={i}
                      title={`${zone.label}: ${zone.pct}%`}
                      style={{
                        flex: 1,
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                        height: '100%',
                        justifyContent: 'flex-end'
                      }}
                    >
                      <div
                        style={{
                          width: '100%',
                          height: `${Math.max(zone.pct * 3.5, zone.pct > 0 ? 3 : 0)}px`,
                          maxHeight: '42px',
                          background: zone.hex,
                          border: zone.hex === '#FFFFFF' ? '1px solid #666' : 'none',
                          borderRadius: '2px 2px 0 0',
                          transition: 'height 0.3s ease'
                        }}
                      />
                    </div>
                  ))}
                </div>

                {/* Zone Color Strips + Labels */}
                <div style={{ display: 'flex', gap: '3px' }}>
                  {analysis.zone_breakdown.map((zone, i) => (
                    <div key={i} style={{ flex: 1, textAlign: 'center' }}>
                      <div style={{
                        width: '100%',
                        height: '7px',
                        background: zone.hex,
                        border: zone.hex === '#FFFFFF' ? '1px solid #555' : 'none',
                        borderRadius: '2px'
                      }} />
                      <div style={{ fontSize: '0.65rem', color: '#94a3b8', marginTop: '2px', fontWeight: 600 }}>
                        {zone.pct}%
                      </div>
                      <div style={{ fontSize: '0.6rem', color: '#64748b', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {zone.label}
                      </div>
                    </div>
                  ))}
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.65rem', color: '#64748b', marginTop: '2px', fontWeight: 700 }}>
                  <span>◀ −6 EV (Clip Black)</span>
                  <span style={{ color: '#94a3b8' }}>0 EV (18% Neutral Gray Anchor)</span>
                  <span>+6 EV (Clip White) ▶</span>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* ─── Right Console Area (~30% Width, Min 360px) ─── */}
        <div style={{
          flex: '0 0 380px',
          width: '380px',
          background: 'var(--panel-bg)',
          display: 'flex',
          flexDirection: 'column',
          padding: '1.25rem',
          overflowY: 'auto',
          gap: '12px'
        }}>
          {/* Header */}
          <div style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            borderBottom: '1px solid var(--border-color)',
            paddingBottom: '0.6rem'
          }}>
            <span style={{ fontSize: '0.85rem', fontWeight: 800, color: 'var(--accent)', letterSpacing: '0.08em', textTransform: 'uppercase' }}>
              ASC CDL MINI GRADING
            </span>
            <button
              onClick={resetNeutral}
              style={{
                fontSize: '0.72rem',
                padding: '3px 8px',
                background: '#1e2430',
                border: '1px solid var(--border-color)',
                borderRadius: '4px',
                color: 'var(--text-muted)',
                cursor: 'pointer'
              }}
              title="Reset all parameters to default neutral"
            >
              ↺ Reset
            </button>
          </div>

          {/* ─── SLOPE ─── */}
          <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
            <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
              SLOPE (Gain / Highlights)
            </div>
            {['R', 'G', 'B'].map((ch, i) => (
              <CDLSlider
                key={`slope-${ch}`}
                label={`Slope ${ch}`}
                value={slope[i]}
                min={0.0} max={3.0} step={0.001}
                color={ch === 'R' ? '#f87171' : ch === 'G' ? '#4ade80' : '#60a5fa'}
                onChange={v => { const a = [...slope]; a[i] = v; setSlope(a); markDirty(); }}
              />
            ))}
          </div>

          {/* ─── OFFSET ─── */}
          <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
            <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
              OFFSET (Lift / Blacks)
            </div>
            {['R', 'G', 'B'].map((ch, i) => (
              <CDLSlider
                key={`offset-${ch}`}
                label={`Offset ${ch}`}
                value={offset[i]}
                min={-0.5} max={0.5} step={0.001}
                color={ch === 'R' ? '#f87171' : ch === 'G' ? '#4ade80' : '#60a5fa'}
                onChange={v => { const a = [...offset]; a[i] = v; setOffset(a); markDirty(); }}
              />
            ))}
          </div>

          {/* ─── POWER ─── */}
          <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
            <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
              POWER (Gamma / Midtones)
            </div>
            {['R', 'G', 'B'].map((ch, i) => (
              <CDLSlider
                key={`power-${ch}`}
                label={`Power ${ch}`}
                value={power[i]}
                min={0.1} max={3.0} step={0.001}
                color={ch === 'R' ? '#f87171' : ch === 'G' ? '#4ade80' : '#60a5fa'}
                onChange={v => { const a = [...power]; a[i] = v; setPower(a); markDirty(); }}
              />
            ))}
          </div>

          {/* ─── SATURATION ─── */}
          <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
            <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
              SATURATION (Color Depth)
            </div>
            <CDLSlider
              label="Saturation"
              value={saturation}
              min={0.0} max={2.0} step={0.001}
              color="#c084fc"
              onChange={v => { setSaturation(v); markDirty(); }}
            />
          </div>

          {/* ─── Colorist Notes ─── */}
          <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
            <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
              COLORIST / DIT NOTES
            </div>
            <textarea
              value={notes}
              rows={2}
              onChange={e => { setNotes(e.target.value); markDirty(); }}
              placeholder="e.g. Day ext sunny, warmed up skin tone +0.02 slope red"
              style={{
                width: '100%',
                background: '#12151b',
                color: '#f8fafc',
                border: '1px solid #334155',
                borderRadius: '4px',
                padding: '6px 8px',
                fontSize: '0.75rem',
                resize: 'vertical',
                outline: 'none',
                fontFamily: 'inherit'
              }}
            />
          </div>
        </div>
      </div>

      {/* ─── Bottom Action Bar / Footer ─── */}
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
          {saveResult && (
            <span style={{ fontSize: '0.8rem', fontWeight: 700, color: saveResult.ok ? '#34d399' : '#f87171' }}>
              {saveResult.ok ? '✅ ' : '❌ '}{saveResult.msg}
            </span>
          )}
          {exportResult && (
            <span style={{ fontSize: '0.8rem', fontWeight: 700, color: exportResult.ok ? '#34d399' : '#f87171' }}>
              {exportResult.ok ? '✅ ' : '❌ '}{exportResult.msg}
            </span>
          )}
          {!saveResult && !exportResult && (
            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
              Keyboard shortcuts: <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>1</kbd> LUT1 · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>2</kbd> LOG · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>3</kbd> False Color · <kbd style={{ background: '#1e2430', padding: '2px 5px', borderRadius: '3px', color: '#f8fafc' }}>Esc</kbd> Close
            </span>
          )}
        </div>

        {/* Right: Export & Save Buttons */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <button
            onClick={handleExportCDL}
            disabled={!!exporting}
            style={{
              padding: '0.5rem 1rem',
              fontSize: '0.8rem',
              fontWeight: 700,
              borderRadius: '6px',
              border: '1px solid #334155',
              background: '#1e2430',
              color: '#f8fafc',
              cursor: exporting ? 'not-allowed' : 'pointer',
              opacity: exporting === 'cdl' ? 0.6 : 1,
              transition: 'all 0.15s'
            }}
          >
            {exporting === 'cdl' ? '⏳ Exporting...' : '📄 Export .cdl'}
          </button>

          <button
            onClick={() => handleExportCube(33)}
            disabled={!!exporting}
            style={{
              padding: '0.5rem 1rem',
              fontSize: '0.8rem',
              fontWeight: 700,
              borderRadius: '6px',
              border: '1px solid #334155',
              background: '#1e2430',
              color: '#f8fafc',
              cursor: exporting ? 'not-allowed' : 'pointer',
              opacity: exporting === 'cube33' ? 0.6 : 1,
              transition: 'all 0.15s'
            }}
          >
            {exporting === 'cube33' ? '⏳ Exporting...' : '🎞️ Export .cube 33x33'}
          </button>

          <button
            onClick={() => handleExportCube(65)}
            disabled={!!exporting}
            style={{
              padding: '0.5rem 1rem',
              fontSize: '0.8rem',
              fontWeight: 700,
              borderRadius: '6px',
              border: '1px solid #334155',
              background: '#1e2430',
              color: '#f8fafc',
              cursor: exporting ? 'not-allowed' : 'pointer',
              opacity: exporting === 'cube65' ? 0.6 : 1,
              transition: 'all 0.15s'
            }}
          >
            {exporting === 'cube65' ? '⏳ Exporting...' : '🎞️ .cube 65x65'}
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
            {saving ? '💾 Saving...' : '💾 Save to Session'}
          </button>
        </div>
      </div>
    </div>
  );
}
