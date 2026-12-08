// Extracted from QuickCDLModal.jsx (frontend split, phase 3).

export default function TelemetryPanel({ analyzeError, formats, logFormat, logFormatDetected, runAnalysis, setAnalyzeError, setLogFormat, analysis, analyzing, exposure, setAnalysis }) {
  return (
              <div style={{
                background: '#0e1117',
                borderTop: '1px solid var(--border-color)',
                padding: '10px 18px',
                display: 'flex',
                flexDirection: 'column',
                gap: '8px'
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
                        fontSize: '0.78rem',
                        padding: '3px 8px',
                        background: '#161b22',
                        color: '#f8fafc',
                        border: '1px solid #334155',
                        borderRadius: '4px',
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
                      <span style={{ fontSize: '0.68rem', color: '#94a3b8', fontWeight: 600, background: '#161b22', border: '1px solid #334155', padding: '2px 6px', borderRadius: '4px' }}>
                        ✓ Auto-Detected
                      </span>
                    )}
                    <button
                      onClick={() => runAnalysis(logFormat)}
                      disabled={analyzing}
                      title={!logFormat ? "Click to auto-detect Camera Log format & analyze" : "Run EV exposure analysis"}
                      style={{
                        padding: '3px 10px',
                        fontSize: '0.72rem',
                        fontWeight: 600,
                        borderRadius: '4px',
                        border: analyzing ? '1px solid #38bdf8' : '1px solid #334155',
                        background: analyzing ? 'rgba(56, 189, 248, 0.2)' : '#161b22',
                        color: analyzing ? '#38bdf8' : '#e2e8f0',
                        cursor: analyzing ? 'not-allowed' : 'pointer',
                        opacity: analyzing ? 0.5 : 1,
                        transition: 'all 0.15s ease'
                      }}
                    >
                      {analyzing ? '⏳ Analyzing...' : '▶ Re-Analyze'}
                    </button>
                  </div>
    
                  {/* EV Metrics readout */}
                  {analysis && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                      {analysis.warning_overexposed && (
                        <span style={{ fontSize: '0.7rem', background: 'rgba(239, 68, 68, 0.25)', color: '#fca5a5', border: '1px solid #ef4444', padding: '2px 6px', borderRadius: '4px', fontWeight: 800 }}>
                          ⚠️ OVER
                        </span>
                      )}
                      {analysis.warning_underexposed && (
                        <span style={{ fontSize: '0.7rem', background: 'rgba(108, 52, 131, 0.3)', color: '#d8b4fe', border: '1px solid #a855f7', padding: '2px 6px', borderRadius: '4px', fontWeight: 800 }}>
                          ⚠️ CRUSH
                        </span>
                      )}
                      <div style={{ fontSize: '0.75rem', color: '#94a3b8', display: 'flex', gap: '8px' }}>
                        <span>Avg: <strong style={{ color: '#f8fafc', fontFamily: 'monospace' }}>{analysis.avg_ev > 0 ? '+' : ''}{analysis.avg_ev} EV</strong></span>
                        <span>Peak: <strong style={{ color: '#f8fafc', fontFamily: 'monospace' }}>{analysis.peak_ev > 0 ? '+' : ''}{analysis.peak_ev} EV</strong></span>
                        <span>Shadow: <strong style={{ color: '#f8fafc', fontFamily: 'monospace' }}>{analysis.shadow_ev > 0 ? '+' : ''}{analysis.shadow_ev} EV</strong></span>
                      </div>
                    </div>
                  )}
                </div>
    
                {analyzeError && (
                  <div style={{ fontSize: '0.75rem', color: '#f87171', background: 'rgba(239, 68, 68, 0.1)', padding: '4px 8px', borderRadius: '4px', border: '1px solid rgba(239, 68, 68, 0.3)' }}>
                    ⚠️ {analyzeError}
                  </div>
                )}
    
                {/* 15-Zone False Color Bar Chart */}
                {analysis && analysis.zone_breakdown && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '3px' }}>
                    <div style={{ display: 'flex', gap: '3px', alignItems: 'flex-end', height: '36px' }}>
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
                              height: `${Math.max(zone.pct * 3.0, zone.pct > 0 ? 2 : 0)}px`,
                              maxHeight: '36px',
                              background: zone.hex,
                              border: zone.hex === '#FFFFFF' ? '1px solid #666' : 'none',
                              borderRadius: '2px 2px 0 0',
                              transition: 'height 0.3s ease'
                            }}
                          />
                        </div>
                      ))}
                    </div>
    
                    <div style={{ display: 'flex', gap: '3px' }}>
                      {analysis.zone_breakdown.map((zone, i) => (
                        <div key={i} style={{ flex: 1, textAlign: 'center' }}>
                          <div style={{
                            width: '100%',
                            height: '6px',
                            background: zone.hex,
                            border: zone.hex === '#FFFFFF' ? '1px solid #555' : 'none',
                            borderRadius: '2px'
                          }} />
                          <div style={{ fontSize: '0.62rem', color: '#94a3b8', marginTop: '1px', fontWeight: 600 }}>
                            {zone.pct}%
                          </div>
                          <div style={{ fontSize: '0.58rem', color: '#64748b', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                            {zone.label}
                          </div>
                        </div>
                      ))}
                    </div>
    
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.62rem', color: '#64748b', marginTop: '1px', fontWeight: 700 }}>
                      <span>◀ −6 EV (Clip Black)</span>
                      <span style={{ color: '#94a3b8' }}>0 EV (18% Neutral Gray Anchor)</span>
                      <span>+6 EV (Clip White) ▶</span>
                    </div>
                  </div>
                )}
              </div>
  );
}
