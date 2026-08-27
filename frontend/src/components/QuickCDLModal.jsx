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

// ─── 15-Zone Palette for legend ───
const ZONE_LEGEND = [
  { label: 'Clip White',   hex: '#FFFFFF', ev: '+6' },
  { label: 'Over +4–5',    hex: '#E60000', ev: '+4' },
  { label: 'Skin Hi +2–3', hex: '#FFA500', ev: '+2' },
  { label: 'Upper +1',     hex: '#76D7C4', ev: '+1' },
  { label: 'Mid 0±0.5',    hex: '#808080', ev: ' 0' },
  { label: 'Low −1',       hex: '#3498DB', ev: '−1' },
  { label: 'Shadow −2–3',  hex: '#1F4E79', ev: '−2' },
  { label: 'Deep −4–5',    hex: '#6C3483', ev: '−4' },
  { label: 'Clip Black',   hex: '#000000', ev: '−6' },
];

function CDLSlider({ label, value, min, max, step, onChange, color = 'var(--accent)' }) {
  return (
    <div style={{ marginBottom: '6px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '10px', color: '#94a3b8', marginBottom: '2px' }}>
        <span>{label}</span>
        <span style={{ fontFamily: 'monospace', color: '#f1f5f9' }}>{Number(value).toFixed(3)}</span>
      </div>
      <input
        type="range" min={min} max={max} step={step}
        value={value}
        onChange={e => onChange(parseFloat(e.target.value))}
        style={{
          width: '100%', height: '4px', appearance: 'none',
          background: `linear-gradient(to right, ${color} 0%, ${color} ${((value - min) / (max - min)) * 100}%, #334155 ${((value - min) / (max - min)) * 100}%, #334155 100%)`,
          borderRadius: '2px', cursor: 'pointer', outline: 'none', border: 'none'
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
  const [analysis,  setAnalysis]  = useState(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [analyzeError, setAnalyzeError] = useState(null);

  // ─── Export State ───
  const [exporting,   setExporting]   = useState(null);
  const [exportResult, setExportResult] = useState(null);
  const [saving,      setSaving]      = useState(false);
  const [saveResult,  setSaveResult]  = useState(null);

  // ─── Get still path for this clip ───
  const getStillPath = () => {
    // Priority: lut1_still → ingest_still_path → stills[0]
    if (clip.lut1_still) return clip.lut1_still;
    if (clip.stills && clip.stills.lut1) return clip.stills.lut1;
    if (clip.ingest_still_path) return clip.ingest_still_path;
    return null;
  };

  const getLogStillPath = () => {
    if (clip.log_still) return clip.log_still;
    if (clip.stills && clip.stills.log) return clip.stills.log;
    return getStillPath(); // fallback to lut1
  };

  const getDisplayStillUrl = () => {
    const path = viewMode === 'log' ? getLogStillPath() : getStillPath();
    if (!path) return null;
    return `${API}/api/file?path=${encodeURIComponent(path)}`;
  };

  const clipId = clip.id || clip.name;

  // ─── Load formats and auto-detect log format on mount ───
  useEffect(() => {
    fetch(`${API}/api/color/formats`)
      .then(r => r.json())
      .then(d => { if (d.formats) setFormats(d.formats); })
      .catch(() => {});

    // Auto-detect from file extension / name
    const fileName = (clip.ingested_path || clip.name || '').toLowerCase();
    const ext = fileName.split('.').pop();
    let detected = '';
    if (ext === 'r3d') detected = 'red_log3g10';
    else if (ext === 'braw') detected = 'bmd_gen5';
    else if (['ari', 'arx'].includes(ext)) detected = 'arri_logc3';
    else if (clip.camera_model && clip.camera_model.toUpperCase().includes('ALEXA 35')) detected = 'arri_logc4';
    else if (clip.camera_model && clip.camera_model.toUpperCase().includes('ALEXA')) detected = 'arri_logc3';

    if (detected) {
      setLogFormat(detected);
      setLogFormatDetected(true);
    }

    // Load saved look if exists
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

  // ─── Run EV analysis when false color mode enabled ───
  const runAnalysis = useCallback(async () => {
    const stillPath = getStillPath();
    if (!stillPath || !logFormat) {
      setAnalyzeError(!logFormat ? 'Please select a Log Format to analyze exposure.' : 'No still image found for this clip.');
      return;
    }
    setAnalyzing(true);
    setAnalyzeError(null);
    try {
      const res = await fetch(`${API}/api/color/analyze_still`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ still_path: stillPath, log_format: logFormat, sample_step: 4 })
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
    if (viewMode === 'false_color' && !analysis && !analyzing) {
      runAnalysis();
    }
  }, [viewMode]);

  // ─── Helpers ───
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
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(buildCDLPayload())
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail);
      setSaveResult({ ok: true, msg: 'CDL saved to session.' });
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
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(buildCDLPayload())
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail);
      setExportResult({ ok: true, msg: `.cdl exported to: ${d.path}` });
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
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...buildCDLPayload(), lut_size: size })
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail);
      setExportResult({ ok: true, msg: `.cube ${size}x${size}x${size} exported to: ${d.path}` });
    } catch (err) {
      setExportResult({ ok: false, msg: err.message });
    } finally {
      setExporting(null);
    }
  };

  const stillUrl = getDisplayStillUrl();

  // ─── Styles ───
  const s = {
    overlay: {
      position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.75)',
      zIndex: 10000, display: 'flex', alignItems: 'center', justifyContent: 'center',
      backdropFilter: 'blur(4px)'
    },
    modal: {
      background: 'var(--panel-bg)',
      border: '1px solid var(--border-color)',
      borderRadius: '12px',
      boxShadow: '0 32px 80px rgba(0,0,0,0.8)',
      width: '900px', maxWidth: '96vw',
      maxHeight: '88vh', display: 'flex', flexDirection: 'column',
      overflow: 'hidden'
    },
    header: {
      display: 'flex', alignItems: 'center', gap: '10px',
      padding: '12px 16px',
      borderBottom: '1px solid var(--border-color)',
      background: 'var(--sidebar-bg)'
    },
    body: {
      display: 'flex', flex: 1, overflow: 'hidden', minHeight: 0
    },
    leftPane: {
      flex: '0 0 56%', display: 'flex', flexDirection: 'column',
      borderRight: '1px solid var(--border-color)', overflow: 'hidden'
    },
    rightPane: {
      flex: 1, display: 'flex', flexDirection: 'column',
      padding: '12px', overflowY: 'auto', gap: '6px'
    },
    footer: {
      borderTop: '1px solid var(--border-color)',
      padding: '10px 16px',
      background: 'var(--sidebar-bg)',
      display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center'
    },
    tabBtn: (active) => ({
      padding: '4px 12px', fontSize: '11px', fontWeight: 700,
      border: 'none', cursor: 'pointer', borderRadius: '4px',
      background: active ? 'var(--accent)' : 'var(--card-bg)',
      color: active ? '#fff' : 'var(--text-muted)',
      transition: 'all 0.15s'
    }),
    btn: (variant = 'primary') => ({
      padding: '6px 14px', fontSize: '11px', fontWeight: 700,
      border: '1px solid var(--border-color)', cursor: 'pointer',
      borderRadius: '6px', transition: 'all 0.15s',
      background: variant === 'primary' ? 'var(--accent)' : 'var(--card-bg)',
      color: variant === 'primary' ? '#fff' : 'var(--text-main)',
    }),
    channelLabel: {
      fontSize: '9px', fontWeight: 800, letterSpacing: '0.1em',
      textTransform: 'uppercase', color: 'var(--text-muted)', marginTop: '6px', marginBottom: '2px'
    }
  };

  return (
    <div style={s.overlay} onClick={onClose}>
      <div style={s.modal} onClick={e => e.stopPropagation()}>

        {/* ─── Header ─── */}
        <div style={s.header}>
          <span style={{ fontSize: '16px' }}>🎨</span>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontWeight: 700, fontSize: '13px', color: 'var(--text-main)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              Quick CDL & Exposure Inspector — <span style={{ color: 'var(--accent)' }}>{clip.name}</span>
            </div>
            <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>
              {clip.camera_model || ''}{clip.resolution ? ` · ${clip.resolution}` : ''}{clip.fps_str ? ` · ${clip.fps_str}fps` : ''}
            </div>
          </div>
          <button onClick={onClose} style={{ ...s.btn(), fontSize: '16px', padding: '2px 10px', lineHeight: 1 }}>×</button>
        </div>

        {/* ─── Body ─── */}
        <div style={s.body}>

          {/* ─── Left: Still Preview + View Tabs ─── */}
          <div style={s.leftPane}>
            {/* View Mode Tabs */}
            <div style={{ display: 'flex', gap: '6px', padding: '10px 12px 8px', borderBottom: '1px solid var(--border-color)' }}>
              {[
                { id: 'lut1',        label: '🎬 LUT 1' },
                { id: 'log',         label: '📷 LOG (RAW)' },
                { id: 'false_color', label: '⚡ STOP FALSE COLOR' },
              ].map(tab => (
                <button key={tab.id} style={s.tabBtn(viewMode === tab.id)}
                  onClick={() => setViewMode(tab.id)}>
                  {tab.label}
                </button>
              ))}
            </div>

            {/* Still Image */}
            <div style={{ flex: 1, background: '#000', display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden', position: 'relative' }}>
              {stillUrl ? (
                <img src={stillUrl} alt={clip.name}
                  style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain', display: 'block' }} />
              ) : (
                <div style={{ color: '#4b5563', fontSize: '12px', textAlign: 'center' }}>
                  <div style={{ fontSize: '32px', marginBottom: '8px' }}>🖼️</div>
                  <div>No still available</div>
                  <div style={{ fontSize: '10px', marginTop: '4px', color: '#374151' }}>Transcode proxy first to generate stills</div>
                </div>
              )}
              {viewMode === 'false_color' && (
                <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', pointerEvents: 'none' }}>
                  <div style={{ background: 'rgba(0,0,0,0.65)', padding: '6px 12px', borderRadius: '6px', fontSize: '11px', color: '#fbbf24', textAlign: 'center' }}>
                    {analyzing ? '⏳ Analyzing EV distribution...' : '↓ EV histogram below ↓'}
                  </div>
                </div>
              )}
            </div>

            {/* EV Histogram / False Color Panel */}
            {viewMode === 'false_color' && (
              <div style={{ borderTop: '1px solid var(--border-color)', padding: '10px 12px', background: 'var(--card-bg)' }}>
                {/* Log format selector */}
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '8px' }}>
                  <span style={{ fontSize: '10px', color: 'var(--text-muted)', whiteSpace: 'nowrap' }}>Camera Log:</span>
                  <select
                    value={logFormat}
                    onChange={e => { setLogFormat(e.target.value); setAnalysis(null); setAnalyzeError(null); }}
                    style={{ flex: 1, fontSize: '10px', padding: '3px 6px', background: 'var(--panel-bg)', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '4px' }}
                  >
                    <option value="">— Select Log Format —</option>
                    {formats.map(f => (
                      <option key={f.id} value={f.id}>{f.label}</option>
                    ))}
                  </select>
                  <button
                    onClick={runAnalysis}
                    disabled={!logFormat || analyzing}
                    style={{ ...s.btn(), padding: '3px 10px', fontSize: '10px', opacity: (!logFormat || analyzing) ? 0.5 : 1 }}
                  >
                    {analyzing ? '...' : '▶ Analyze'}
                  </button>
                </div>

                {analyzeError && (
                  <div style={{ fontSize: '10px', color: '#f87171', marginBottom: '6px' }}>⚠ {analyzeError}</div>
                )}

                {analysis && (
                  <>
                    {/* Warnings */}
                    <div style={{ display: 'flex', gap: '6px', marginBottom: '6px' }}>
                      {analysis.warning_overexposed && (
                        <span style={{ fontSize: '10px', background: 'rgba(230,0,0,0.2)', color: '#fca5a5', padding: '2px 6px', borderRadius: '3px' }}>⚠ OVER</span>
                      )}
                      {analysis.warning_underexposed && (
                        <span style={{ fontSize: '10px', background: 'rgba(108,52,131,0.2)', color: '#d8b4fe', padding: '2px 6px', borderRadius: '3px' }}>⚠ UNDER</span>
                      )}
                      <span style={{ fontSize: '10px', color: 'var(--text-muted)', marginLeft: 'auto' }}>
                        avg <strong style={{ color: '#f1f5f9' }}>{analysis.avg_ev > 0 ? '+' : ''}{analysis.avg_ev} EV</strong>
                        {' '}peak <strong style={{ color: '#f1f5f9' }}>{analysis.peak_ev > 0 ? '+' : ''}{analysis.peak_ev} EV</strong>
                      </span>
                    </div>

                    {/* Zone Histogram Bars */}
                    <div style={{ display: 'flex', gap: '2px', alignItems: 'flex-end', height: '36px' }}>
                      {analysis.zone_breakdown.map((zone, i) => (
                        <div key={i} title={`${zone.label}: ${zone.pct}%`}
                          style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', height: '100%', justifyContent: 'flex-end' }}>
                          <div style={{
                            width: '100%',
                            height: `${Math.max(zone.pct * 3, zone.pct > 0 ? 2 : 0)}px`,
                            background: zone.hex,
                            border: zone.hex === '#FFFFFF' ? '1px solid #555' : 'none',
                            borderRadius: '1px'
                          }} />
                        </div>
                      ))}
                    </div>

                    {/* Zone Labels */}
                    <div style={{ display: 'flex', gap: '2px', marginTop: '3px' }}>
                      {analysis.zone_breakdown.map((zone, i) => (
                        <div key={i} style={{ flex: 1, textAlign: 'center' }}>
                          <div style={{ width: '100%', height: '6px', background: zone.hex, border: zone.hex === '#FFFFFF' ? '1px solid #555' : 'none', borderRadius: '1px' }} />
                          <div style={{ fontSize: '8px', color: '#64748b', marginTop: '1px' }}>{zone.pct}%</div>
                        </div>
                      ))}
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: '1px' }}>
                      <span style={{ fontSize: '8px', color: '#475569' }}>−6 EV</span>
                      <span style={{ fontSize: '8px', color: '#64748b' }}>0 EV</span>
                      <span style={{ fontSize: '8px', color: '#475569' }}>+6 EV</span>
                    </div>
                  </>
                )}
              </div>
            )}
          </div>

          {/* ─── Right: CDL Controls ─── */}
          <div style={s.rightPane}>
            <div style={{ fontSize: '11px', fontWeight: 800, color: 'var(--accent)', letterSpacing: '0.1em', textTransform: 'uppercase', marginBottom: '4px' }}>
              ASC CDL MINI GRADING
            </div>

            {/* Log Format (always visible) */}
            {viewMode !== 'false_color' && (
              <div style={{ marginBottom: '8px' }}>
                <div style={s.channelLabel}>Camera Log Format</div>
                <select
                  value={logFormat}
                  onChange={e => { setLogFormat(e.target.value); markDirty(); }}
                  style={{ width: '100%', fontSize: '10px', padding: '4px 6px', background: 'var(--panel-bg)', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '4px' }}
                >
                  <option value="">— Select Log Format —</option>
                  {formats.map(f => (
                    <option key={f.id} value={f.id}>{f.label}</option>
                  ))}
                </select>
                {logFormatDetected && logFormat && (
                  <div style={{ fontSize: '9px', color: '#34d399', marginTop: '2px' }}>✓ Auto-detected</div>
                )}
              </div>
            )}

            {/* ─── SLOPE ─── */}
            <div style={s.channelLabel}>Slope (Gain / Highlights)</div>
            {['R', 'G', 'B'].map((ch, i) => (
              <CDLSlider key={`slope-${ch}`}
                label={`Slope ${ch}`} value={slope[i]}
                min={0.0} max={3.0} step={0.001}
                color={ch === 'R' ? '#f87171' : ch === 'G' ? '#4ade80' : '#60a5fa'}
                onChange={v => { const a = [...slope]; a[i] = v; setSlope(a); markDirty(); }}
              />
            ))}

            {/* ─── OFFSET ─── */}
            <div style={s.channelLabel}>Offset (Lift / Blacks)</div>
            {['R', 'G', 'B'].map((ch, i) => (
              <CDLSlider key={`offset-${ch}`}
                label={`Offset ${ch}`} value={offset[i]}
                min={-0.5} max={0.5} step={0.001}
                color={ch === 'R' ? '#f87171' : ch === 'G' ? '#4ade80' : '#60a5fa'}
                onChange={v => { const a = [...offset]; a[i] = v; setOffset(a); markDirty(); }}
              />
            ))}

            {/* ─── POWER ─── */}
            <div style={s.channelLabel}>Power (Gamma / Midtones)</div>
            {['R', 'G', 'B'].map((ch, i) => (
              <CDLSlider key={`power-${ch}`}
                label={`Power ${ch}`} value={power[i]}
                min={0.1} max={3.0} step={0.001}
                color={ch === 'R' ? '#f87171' : ch === 'G' ? '#4ade80' : '#60a5fa'}
                onChange={v => { const a = [...power]; a[i] = v; setPower(a); markDirty(); }}
              />
            ))}

            {/* ─── SATURATION ─── */}
            <div style={s.channelLabel}>Saturation</div>
            <CDLSlider
              label="Saturation" value={saturation}
              min={0.0} max={2.0} step={0.001}
              color="#c084fc"
              onChange={v => { setSaturation(v); markDirty(); }}
            />

            {/* ─── Notes ─── */}
            <div style={s.channelLabel}>Colorist Notes</div>
            <textarea
              value={notes} rows={2}
              onChange={e => { setNotes(e.target.value); markDirty(); }}
              placeholder="e.g. Ext Day — golden hour look"
              style={{ width: '100%', background: 'var(--card-bg)', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '4px', padding: '4px 6px', fontSize: '10px', resize: 'vertical', fontFamily: 'inherit' }}
            />

            {/* ─── Reset ─── */}
            <button onClick={resetNeutral} style={{ ...s.btn('secondary'), marginTop: '4px', width: '100%', fontSize: '10px' }}>
              ↺ Reset to Neutral
            </button>

            {/* ─── Save result ─── */}
            {saveResult && (
              <div style={{ fontSize: '10px', marginTop: '4px', color: saveResult.ok ? '#34d399' : '#f87171' }}>
                {saveResult.ok ? '✅' : '❌'} {saveResult.msg}
              </div>
            )}
          </div>
        </div>

        {/* ─── Footer: Export Bar ─── */}
        <div style={s.footer}>
          <button
            style={{ ...s.btn('primary'), opacity: saving ? 0.6 : 1 }}
            onClick={handleSave} disabled={saving}
          >
            {saving ? '💾 Saving...' : '💾 Save to Session'}
          </button>
          <div style={{ width: '1px', height: '20px', background: 'var(--border-color)' }} />
          <button
            style={{ ...s.btn('secondary'), opacity: exporting === 'cdl' ? 0.6 : 1 }}
            onClick={handleExportCDL} disabled={!!exporting}
          >
            {exporting === 'cdl' ? '...' : '📄 Export .cdl'}
          </button>
          <button
            style={{ ...s.btn('secondary'), opacity: exporting === 'cube33' ? 0.6 : 1 }}
            onClick={() => handleExportCube(33)} disabled={!!exporting}
          >
            {exporting === 'cube33' ? '...' : '🎞️ Export .cube 33x33'}
          </button>
          <button
            style={{ ...s.btn('secondary'), opacity: exporting === 'cube65' ? 0.6 : 1 }}
            onClick={() => handleExportCube(65)} disabled={!!exporting}
          >
            {exporting === 'cube65' ? '...' : '🎞️ .cube 65x65'}
          </button>
          {exportResult && (
            <div style={{ flex: 1, fontSize: '10px', color: exportResult.ok ? '#34d399' : '#f87171', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {exportResult.ok ? '✅ ' : '❌ '}{exportResult.msg}
            </div>
          )}
        </div>

      </div>
    </div>
  );
}
