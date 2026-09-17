import React, { useState, useMemo, useEffect } from 'react';
import { FileText, Image, Check, X, Shield, Sparkles, Film, Calendar, Clapperboard, Layers } from 'lucide-react';
import { fileUrl } from '../services/tauriBridge';

export default function PDFCoverModal({
  isOpen,
  onClose,
  destDir,
  clips = [],
  projectMetadata = {},
  reportType = 'global', // 'global', 'editor', 'daily'
  dailyReportDate = '',
  dailyReportEpisode = '',
  projectType = 'movie',
  includeCover = false,
  setIncludeCover,
  onCoverSaved
}) {
  const currentSavedCover = projectMetadata?.report_covers?.[reportType] || projectMetadata?.cover_still_path || '';
  const [selectedStill, setSelectedStill] = useState(currentSavedCover);
  const [localIncludeCover, setLocalIncludeCover] = useState(includeCover);
  const [isSaving, setIsSaving] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');

  // Determine available stills filtered according to current active report mode
  const filteredClips = useMemo(() => {
    let list = [...clips];

    // Filter by episode if series
    if (projectType === 'series' && dailyReportEpisode) {
      list = list.filter(c => String(c.episode) === String(dailyReportEpisode) || String(c.episode_folder) === `Episode_${dailyReportEpisode}`);
    }

    // Filter by mode
    if (reportType === 'daily' && dailyReportDate) {
      list = list.filter(c => {
        const sd = c.shoot_date || projectMetadata?.shoot_date || '';
        return sd.includes(dailyReportDate) || sd === dailyReportDate;
      });
    }

    // Search query
    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase();
      list = list.filter(c => 
        (c.name || '').toLowerCase().includes(q) ||
        (c.scene || '').toLowerCase().includes(q) ||
        (c.shot || '').toLowerCase().includes(q) ||
        (c.card || '').toLowerCase().includes(q)
      );
    }

    return list;
  }, [clips, projectType, dailyReportEpisode, reportType, dailyReportDate, searchQuery, projectMetadata]);

  // Helper to resolve URL for still images with relative destDir support
  const resolveStillUrl = (rawPath) => {
    if (!rawPath) return '';
    let target = rawPath;
    if (destDir && !rawPath.startsWith('http') && !rawPath.startsWith('/') && !rawPath.match(/^[a-zA-Z]:/)) {
      target = `${destDir.replace(/\\/g, '/').replace(/\/$/, '')}/${rawPath.replace(/\\/g, '/').replace(/^\//, '')}`;
    }
    const destParam = destDir ? `&dest_dir=${encodeURIComponent(destDir)}` : '';
    return fileUrl(target, destDir ? `dest_dir=${encodeURIComponent(destDir)}` : '');
  };

  // Extract valid stills from filtered clips
  const availableStills = useMemo(() => {
    const items = [];
    const seen = new Set();

    filteredClips.forEach(c => {
      const stills = c.still_paths || c.preview_still_paths || {};
      const candidates = [
        c.proxy_still_path,
        c.still_path,
        stills.lut1,
        stills.log,
        c.preview_still_path,
        c.ingest_still_path,
        c.log_still,
        stills.lut2
      ];

      const stillP = candidates.find(p => p && typeof p === 'string' && p.trim() !== '');
      if (stillP && !seen.has(stillP)) {
        seen.add(stillP);
        items.push({
          path: stillP,
          clipName: c.name,
          scene: c.scene,
          shot: c.shot,
          take: c.take,
          card: c.card,
          episode: c.episode
        });
      }
    });

    return items;
  }, [filteredClips]);

  // Initialize selected still when modal opens or when stills are first loaded
  useEffect(() => {
    if (isOpen) {
      const saved = projectMetadata?.report_covers?.[reportType] || projectMetadata?.cover_still_path || '';
      if (saved) {
        setSelectedStill(saved);
      } else if (availableStills.length > 0) {
        setSelectedStill(availableStills[0].path);
      }
    }
  }, [isOpen, reportType]);

  useEffect(() => {
    if (!selectedStill && availableStills.length > 0) {
      const saved = projectMetadata?.report_covers?.[reportType] || projectMetadata?.cover_still_path || '';
      setSelectedStill(saved || availableStills[0].path);
    }
  }, [availableStills]);

  // Compute subtitle according to report type
  const reportSubtitle = useMemo(() => {
    const epStr = (projectType === 'series' && dailyReportEpisode) ? ` — EPISODE ${dailyReportEpisode}` : '';
    if (reportType === 'daily') {
      return `DIT DAILY PRODUCTION REPORT${epStr}${dailyReportDate ? ` (${dailyReportDate})` : ''}`;
    }
    if (reportType === 'editor') {
      return `EDITOR SCENE CONTINUITY REPORT${epStr}`;
    }
    return `DIT PRODUCTION SHOOT REPORT${epStr}`;
  }, [reportType, projectType, dailyReportEpisode, dailyReportDate]);

  const projectTitle = String(
    projectMetadata?.project_title || 
    projectMetadata?.title || 
    projectMetadata?.project_code || 
    'LOADERFLOW PRODUCTION'
  ).toUpperCase();

  // Save Cover action
  const handleConfirmSave = async () => {
    setIsSaving(true);
    try {
      if (setIncludeCover) setIncludeCover(localIncludeCover);
      
      const res = await fetch('http://127.0.0.1:8000/api/reports/set_cover', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dest_dir: destDir,
          cover_still_path: selectedStill,
          include_cover: localIncludeCover,
          report_type: reportType
        })
      });
      const data = await res.json();
      if (onCoverSaved) onCoverSaved(selectedStill, localIncludeCover);
      onClose();
    } catch (err) {
      console.error('Failed saving cover:', err);
    } finally {
      setIsSaving(false);
    }
  };

  // Rules of Hooks: the early return must stay BELOW every hook, otherwise the
  // hook count changes between the closed and the open render and React throws
  // "Rendered more hooks than during the previous render".
  if (!isOpen) return null;

  return (
    <div style={{
      position: 'fixed',
      inset: 0,
      background: 'rgba(0, 0, 0, 0.85)',
      backdropFilter: 'blur(8px)',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      zIndex: 99999,
      padding: '1rem',
      userSelect: 'none'
    }}>
      <div style={{
        background: '#0d1117',
        border: '1px solid #30363d',
        borderRadius: '12px',
        width: '95vw',
        maxWidth: '1100px',
        height: '88vh',
        maxHeight: '760px',
        display: 'flex',
        flexDirection: 'column',
        boxShadow: '0 25px 60px rgba(0,0,0,0.9), 0 0 0 1px rgba(56, 189, 248, 0.2)',
        overflow: 'hidden'
      }}>
        {/* Modal Header */}
        <div style={{
          padding: '0.85rem 1.25rem',
          background: 'linear-gradient(180deg, #161b22 0%, #0d1117 100%)',
          borderBottom: '1px solid #30363d',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
            <div style={{ background: 'rgba(56, 189, 248, 0.15)', border: '1px solid rgba(56, 189, 248, 0.4)', borderRadius: '6px', padding: '5px', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <FileText size={18} style={{ color: '#38bdf8' }} />
            </div>
            <div>
              <div style={{ fontSize: '0.95rem', fontWeight: 800, color: '#f0f6fc', display: 'flex', alignItems: 'center', gap: '6px' }}>
                Executive PDF Cover Page Settings
                <span style={{ fontSize: '0.68rem', fontWeight: 700, background: '#1f6feb', color: '#fff', padding: '1px 6px', borderRadius: '4px', textTransform: 'uppercase' }}>
                  {reportType}
                </span>
              </div>
              <div style={{ fontSize: '0.72rem', color: '#8b949e' }}>
                Choose a hero still thumbnail and configure the executive cover page for PDF export.
              </div>
            </div>
          </div>
          <button
            onClick={onClose}
            style={{ background: 'transparent', border: 'none', color: '#8b949e', cursor: 'pointer', padding: '4px', borderRadius: '4px', display: 'flex', alignItems: 'center' }}
          >
            <X size={20} />
          </button>
        </div>

        {/* Modal Body: 2-Column (Left: Live Cover Mockup, Right: Still Selector & Options) */}
        <div style={{ flex: 1, display: 'flex', overflow: 'hidden' }}>
          
          {/* LEFT PANEL: Live A4 PDF Mockup */}
          <div style={{
            flex: '0 0 460px',
            background: '#040711',
            borderRight: '1px solid #30363d',
            padding: '1.2rem',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            overflowY: 'auto'
          }}>
            <div style={{ fontSize: '0.7rem', color: '#64748b', textTransform: 'uppercase', letterSpacing: '0.08em', fontWeight: 800, marginBottom: '8px', display: 'flex', alignItems: 'center', gap: '5px' }}>
              <Sparkles size={12} style={{ color: '#38bdf8' }} /> Live Cover Page Preview (A4 Minimalist)
            </div>

            {/* A4 Document Box */}
            <div style={{
              width: '320px',
              height: '450px',
              background: '#ffffff',
              borderRadius: '3px',
              boxShadow: '0 15px 35px rgba(0,0,0,0.6), 0 0 0 1px rgba(255,255,255,0.1)',
              padding: '18px 18px',
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'space-between',
              color: '#0f172a',
              fontFamily: 'system-ui, -apple-system, sans-serif',
              transform: 'scale(1.0)',
              transition: 'all 0.2s ease',
              position: 'relative'
            }}>
              {/* Top Accent Line */}
              <div>
                <div style={{ height: '3px', background: '#0f172a', width: '100%', marginBottom: '10px' }} />
                
                {/* Title & Subtitle */}
                <div style={{ textAlign: 'center' }}>
                  <div style={{ fontSize: '13px', fontWeight: 900, letterSpacing: '0.02em', color: '#0f172a', lineHeight: 1.2 }}>
                    {projectTitle}
                  </div>
                  <div style={{ fontSize: '7.5px', fontWeight: 800, color: '#64748b', letterSpacing: '0.05em', marginTop: '3px', textTransform: 'uppercase' }}>
                    {reportSubtitle}
                  </div>
                </div>

                {/* Hero Still Frame */}
                <div style={{
                  marginTop: '10px',
                  width: '100%',
                  height: '145px',
                  background: '#f1f5f9',
                  borderRadius: '2px',
                  border: '1px solid #cbd5e1',
                  overflow: 'hidden',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  position: 'relative'
                }}>
                  {selectedStill ? (
                    <img
                      src={resolveStillUrl(selectedStill)}
                      alt="Cover Still"
                      style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                      onError={(e) => {
                        e.target.style.opacity = '0.3';
                      }}
                    />
                  ) : (
                    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '4px', color: '#94a3b8' }}>
                      <Image size={24} />
                      <span style={{ fontSize: '8px', fontWeight: 700 }}>[ NO HERO STILL SELECTED ]</span>
                    </div>
                  )}
                </div>

                {/* Production Credits Table */}
                <div style={{ marginTop: '10px', borderTop: '1px solid #e2e8f0', paddingTop: '6px' }}>
                  <div style={{ fontSize: '7px', fontWeight: 800, color: '#334155', letterSpacing: '0.06em', marginBottom: '4px' }}>
                    PRODUCTION CREDITS & METADATA
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '3px 8px', fontSize: '6.5px' }}>
                    <div>
                      <div style={{ color: '#94a3b8', fontWeight: 700 }}>STUDIO / PH</div>
                      <div style={{ color: '#0f172a', fontWeight: 800, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {projectMetadata?.ph_studio || '-'}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: '#94a3b8', fontWeight: 700 }}>LEAD EDITOR</div>
                      <div style={{ color: '#0f172a', fontWeight: 800, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {projectMetadata?.editor || '-'}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: '#94a3b8', fontWeight: 700 }}>DIRECTOR</div>
                      <div style={{ color: '#0f172a', fontWeight: 800, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {projectMetadata?.director || '-'}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: '#94a3b8', fontWeight: 700 }}>DIT / LOADER</div>
                      <div style={{ color: '#0f172a', fontWeight: 800, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {projectMetadata?.loader || '-'}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: '#94a3b8', fontWeight: 700 }}>DOP</div>
                      <div style={{ color: '#0f172a', fontWeight: 800, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {projectMetadata?.dop || '-'}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: '#94a3b8', fontWeight: 700 }}>DATE</div>
                      <div style={{ color: '#0f172a', fontWeight: 800, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {dailyReportDate || projectMetadata?.shoot_date || '-'}
                      </div>
                    </div>
                  </div>
                </div>
              </div>

              {/* Bottom Telemetry Seal Banner */}
              <div style={{
                background: '#f8fafc',
                border: '1px solid #e2e8f0',
                borderRadius: '2px',
                padding: '4px 6px',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                fontSize: '6.5px'
              }}>
                <div style={{ textAlign: 'center' }}>
                  <div style={{ color: '#94a3b8', fontWeight: 700 }}>TOTAL CLIPS</div>
                  <div style={{ color: '#0f172a', fontWeight: 800 }}>{filteredClips.length} Clips</div>
                </div>
                <div style={{ textAlign: 'center' }}>
                  <div style={{ color: '#94a3b8', fontWeight: 700 }}>REPORT MODE</div>
                  <div style={{ color: '#0f172a', fontWeight: 800, textTransform: 'capitalize' }}>{reportType}</div>
                </div>
                <div style={{ textAlign: 'center' }}>
                  <div style={{ color: '#94a3b8', fontWeight: 700 }}>STATUS</div>
                  <div style={{ color: '#10b981', fontWeight: 800 }}>VERIFIED SEAL</div>
                </div>
              </div>

              {/* Disabled Overlay if cover unchecked */}
              {!localIncludeCover && (
                <div style={{
                  position: 'absolute',
                  inset: 0,
                  background: 'rgba(15, 23, 42, 0.75)',
                  backdropFilter: 'blur(2px)',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: '#ffffff',
                  gap: '6px',
                  padding: '1rem',
                  textAlign: 'center'
                }}>
                  <Shield size={28} style={{ color: '#94a3b8' }} />
                  <span style={{ fontSize: '11px', fontWeight: 800 }}>Cover Page Disabled</span>
                  <span style={{ fontSize: '8.5px', color: '#cbd5e1' }}>Check "Include Cover Page" on the right to attach this cover to the exported PDF.</span>
                </div>
              )}
            </div>
          </div>

          {/* RIGHT PANEL: Thumbnail Picker & Configuration */}
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', background: '#0d1117', overflow: 'hidden' }}>
            
            {/* Top Toolbar: Toggle Checkbox & Search */}
            <div style={{ padding: '0.85rem 1.25rem', borderBottom: '1px solid #21262d', background: '#161b22', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '1rem' }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', userSelect: 'none' }}>
                <input
                  type="checkbox"
                  checked={localIncludeCover}
                  onChange={(e) => setLocalIncludeCover(e.target.checked)}
                  style={{ width: '16px', height: '16px', accentColor: '#38bdf8', cursor: 'pointer' }}
                />
                <span style={{ fontSize: '0.84rem', fontWeight: 800, color: localIncludeCover ? '#38bdf8' : '#f0f6fc' }}>
                  Include Executive Cover Page in PDF
                </span>
              </label>

              <div style={{ position: 'relative', width: '220px' }}>
                <input
                  type="text"
                  placeholder="Filter stills..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  style={{
                    width: '100%',
                    background: '#0d1117',
                    border: '1px solid #30363d',
                    borderRadius: '6px',
                    padding: '4px 8px',
                    fontSize: '0.75rem',
                    color: '#f0f6fc'
                  }}
                />
              </div>
            </div>

            {/* Filter Mode Notice */}
            <div style={{ padding: '6px 1.25rem', background: '#12171f', borderBottom: '1px solid #21262d', fontSize: '0.72rem', color: '#8b949e', display: 'flex', alignItems: 'center', gap: '6px' }}>
              <Clapperboard size={13} style={{ color: '#38bdf8' }} />
              <span>Available Stills in <strong>{reportType.toUpperCase()}</strong> Mode ({availableStills.length} frames found):</span>
            </div>

            {/* Stills Grid */}
            <div style={{
              flex: 1,
              padding: '1rem 1.25rem',
              overflowY: 'auto',
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fill, minmax(140px, 1fr))',
              gap: '0.75rem',
              alignContent: 'flex-start'
            }}>
              {availableStills.map((item, idx) => {
                const isSelected = selectedStill === item.path;
                return (
                  <div
                    key={idx}
                    onClick={() => setSelectedStill(item.path)}
                    style={{
                      background: '#161b22',
                      border: isSelected ? '2px solid #38bdf8' : '1px solid #30363d',
                      borderRadius: '6px',
                      overflow: 'hidden',
                      cursor: 'pointer',
                      boxShadow: isSelected ? '0 0 12px rgba(56, 189, 248, 0.4)' : 'none',
                      transition: 'all 0.15s ease',
                      position: 'relative',
                      display: 'flex',
                      flexDirection: 'column'
                    }}
                  >
                    <div style={{ position: 'relative', width: '100%', aspectRatio: '16/9', background: '#0a0d14', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                      <img
                        src={resolveStillUrl(item.path)}
                        alt={item.clipName}
                        style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                        onError={(e) => { e.target.style.display = 'none'; }}
                      />
                      {isSelected && (
                        <div style={{
                          position: 'absolute',
                          top: '4px',
                          right: '4px',
                          background: '#38bdf8',
                          color: '#000',
                          borderRadius: '50%',
                          width: '18px',
                          height: '18px',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          boxShadow: '0 2px 5px rgba(0,0,0,0.5)',
                          zIndex: 2
                        }}>
                          <Check size={12} strokeWidth={3} />
                        </div>
                      )}
                    </div>
                    <div style={{ padding: '5px 6px', fontSize: '0.65rem' }}>
                      <div style={{ fontWeight: 700, color: '#f0f6fc', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {item.clipName}
                      </div>
                      <div style={{ color: '#8b949e', display: 'flex', justifyContent: 'space-between', marginTop: '2px', fontSize: '0.6rem' }}>
                        <span>SC {item.scene || '-'} / SH {item.shot || '-'}</span>
                        <span style={{ color: '#38bdf8', fontWeight: 600 }}>{item.card}</span>
                      </div>
                    </div>
                  </div>
                );
              })}

              {availableStills.length === 0 && (
                <div style={{ gridColumn: '1 / -1', padding: '3rem', textAlign: 'center', color: '#8b949e', fontSize: '0.8rem' }}>
                  No still thumbnails found matching this report filter.
                </div>
              )}
            </div>

            {/* Bottom Footer Actions */}
            <div style={{
              padding: '0.85rem 1.25rem',
              background: '#161b22',
              borderTop: '1px solid #30363d',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'flex-end',
              gap: '0.75rem'
            }}>
              <button
                onClick={onClose}
                className="btn btn-secondary"
                style={{ padding: '0.4rem 1rem', fontSize: '0.8rem' }}
              >
                Cancel
              </button>
              <button
                onClick={handleConfirmSave}
                disabled={isSaving}
                className="btn btn-primary"
                style={{
                  padding: '0.4rem 1.25rem',
                  fontSize: '0.8rem',
                  fontWeight: 800,
                  background: '#38bdf8',
                  color: '#040711',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px'
                }}
              >
                <Check size={15} />
                {isSaving ? 'Saving...' : 'Confirm & Set Cover'}
              </button>
            </div>

          </div>

        </div>
      </div>
    </div>
  );
}
