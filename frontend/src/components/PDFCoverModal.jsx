import React, { useState, useMemo, useEffect } from 'react';
import { FileText, Image, Check, X, Shield, Sparkles, Film, Clapperboard, Search, CheckCircle2 } from 'lucide-react';
import { fileUrl, apiFetch } from '../services/tauriBridge';

/**
 * Robust Individual Still Card Component
 * - Guarantees rock-solid 16:9 aspect ratio via padding-top (never collapses into a thin slit)
 * - Multi-stage candidate fallback: if candidate 0 fails, tries candidate 1, 2, etc.
 * - Displays clean fallback icon placeholder if all candidate stills fail or while loading
 * - Shows clip name, scene / shot, and card badge
 */
function StillCard({
  item,
  isSelected,
  isCurrentSaved,
  onSelect,
  resolveStillUrl
}) {
  const [candidateIdx, setCandidateIdx] = useState(0);
  const [failedAll, setFailedAll] = useState(false);
  const [loaded, setLoaded] = useState(false);

  const currentPath = item.candidates?.[candidateIdx] || item.path;
  const currentUrl = resolveStillUrl(currentPath);

  const handleImageError = () => {
    if (item.candidates && candidateIdx + 1 < item.candidates.length) {
      setCandidateIdx(prev => prev + 1);
    } else {
      setFailedAll(true);
    }
  };

  const handleClick = () => {
    onSelect(currentPath || item.path);
  };

  return (
    <div
      onClick={handleClick}
      style={{
        background: isSelected ? '#121d2f' : '#161b22',
        border: isSelected ? '2px solid #38bdf8' : '1px solid #30363d',
        borderRadius: '8px',
        overflow: 'hidden',
        cursor: 'pointer',
        boxShadow: isSelected
          ? '0 0 16px rgba(56, 189, 248, 0.4), 0 4px 12px rgba(0,0,0,0.5)'
          : '0 2px 6px rgba(0,0,0,0.3)',
        transition: 'border-color 0.15s ease, box-shadow 0.15s ease, transform 0.15s ease',
        display: 'flex',
        flexDirection: 'column',
        position: 'relative',
        userSelect: 'none'
      }}
      onMouseEnter={(e) => {
        if (!isSelected) {
          e.currentTarget.style.borderColor = '#475569';
          e.currentTarget.style.transform = 'translateY(-2px)';
        }
      }}
      onMouseLeave={(e) => {
        if (!isSelected) {
          e.currentTarget.style.borderColor = '#30363d';
          e.currentTarget.style.transform = 'none';
        }
      }}
    >
      {/* Rock-solid 16:9 Thumbnail Container */}
      <div style={{
        position: 'relative',
        width: '100%',
        paddingTop: '56.25%', // 16:9 ratio guarantee across all browsers & WebKit
        background: '#090d16',
        overflow: 'hidden',
        flexShrink: 0
      }}>
        {/* Fallback Icon placeholder underneath */}
        <div style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          gap: '4px',
          color: '#334155'
        }}>
          <Film size={22} strokeWidth={1.5} />
          {failedAll && (
            <span style={{ fontSize: '9px', fontWeight: 600, color: '#475569' }}>No Frame</span>
          )}
        </div>

        {/* Thumbnail Image */}
        {!failedAll && currentUrl && (
          <img
            src={currentUrl}
            alt={item.clipName}
            style={{
              position: 'absolute',
              inset: 0,
              width: '100%',
              height: '100%',
              objectFit: 'cover',
              opacity: loaded ? 1 : 0.4,
              transition: 'opacity 0.2s ease',
              display: 'block'
            }}
            onLoad={() => setLoaded(true)}
            onError={handleImageError}
          />
        )}

        {/* Active Selection Checkmark Badge */}
        {isSelected && (
          <div style={{
            position: 'absolute',
            top: '6px',
            right: '6px',
            background: '#38bdf8',
            color: '#040711',
            borderRadius: '50%',
            width: '20px',
            height: '20px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 2px 8px rgba(0,0,0,0.6)',
            zIndex: 3
          }}>
            <Check size={13} strokeWidth={3} />
          </div>
        )}

        {/* Saved Hero Badge */}
        {isCurrentSaved && (
          <div style={{
            position: 'absolute',
            bottom: '6px',
            left: '6px',
            background: 'rgba(15, 23, 42, 0.9)',
            backdropFilter: 'blur(4px)',
            border: '1px solid rgba(56, 189, 248, 0.4)',
            color: '#38bdf8',
            fontSize: '8.5px',
            fontWeight: 800,
            padding: '1px 5px',
            borderRadius: '3px',
            letterSpacing: '0.04em',
            textTransform: 'uppercase',
            zIndex: 2
          }}>
            Saved Cover
          </div>
        )}
      </div>

      {/* Card Info Footer */}
      <div style={{
        padding: '7px 9px',
        display: 'flex',
        flexDirection: 'column',
        gap: '3px',
        background: isSelected ? 'rgba(56, 189, 248, 0.08)' : '#161b22',
        borderTop: isSelected ? '1px solid rgba(56, 189, 248, 0.25)' : '1px solid #21262d'
      }}>
        <div style={{
          fontWeight: 700,
          fontSize: '0.72rem',
          color: isSelected ? '#38bdf8' : '#f0f6fc',
          whiteSpace: 'nowrap',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          fontFamily: 'monospace'
        }} title={item.clipName}>
          {item.clipName}
        </div>

        <div style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          fontSize: '0.64rem',
          color: '#8b949e',
          marginTop: '1px'
        }}>
          <span>
            {item.scene || item.shot
              ? `SC ${item.scene || '-'} / SH ${item.shot || '-'}`
              : (item.episode ? `EPS ${item.episode}` : 'RAW')}
          </span>
          {item.card && (
            <span style={{
              background: 'rgba(56, 189, 248, 0.1)',
              border: '1px solid rgba(56, 189, 248, 0.2)',
              color: '#38bdf8',
              padding: '0 4px',
              borderRadius: '3px',
              fontWeight: 700,
              fontSize: '0.62rem'
            }}>
              {item.card}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

export default function PDFCoverModal({
  isOpen,
  onClose,
  destDir,
  clips = [],
  projectMetadata = {},
  reportType = 'global', // 'global', 'editor', 'daily'
  dailyReportDate = '',
  dailyReportEpisode = '',
  sceneFilter = '',
  cardFilter = '',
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

    // Filter by editor scene if editor mode
    if (reportType === 'editor' && sceneFilter) {
      list = list.filter(c => String(c.scene || '').trim().toLowerCase() === String(sceneFilter).trim().toLowerCase());
    }

    // Filter by card if global mode
    if (reportType === 'global' && cardFilter) {
      list = list.filter(c => String(c.card || '').trim().toLowerCase() === String(cardFilter).trim().toLowerCase());
    }

    // Search query
    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase();
      list = list.filter(c => 
        (c.name || '').toLowerCase().includes(q) ||
        (c.scene || '').toLowerCase().includes(q) ||
        (c.shot || '').toLowerCase().includes(q) ||
        (c.card || '').toLowerCase().includes(q) ||
        (c.take || '').toLowerCase().includes(q)
      );
    }

    return list;
  }, [clips, projectType, dailyReportEpisode, reportType, dailyReportDate, sceneFilter, cardFilter, searchQuery, projectMetadata]);

  // Compute total duration string HH:MM:SS matching exporter standard
  const totalDurationStr = useMemo(() => {
    let totalSec = 0;
    filteredClips.forEach(c => {
      const d = parseFloat(c.duration || c.duration_seconds || 0);
      if (!isNaN(d)) totalSec += d;
    });
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    const s = Math.floor(totalSec % 60);
    return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }, [filteredClips]);

  // Helper to resolve URL for still images with relative destDir support
  // Avoids adding query parameters (?dest_dir=...) which break local asset:// URLs in Tauri WKWebView
  const resolveStillUrl = (rawPath) => {
    if (!rawPath || typeof rawPath !== 'string') return '';
    let clean = rawPath.replace(/\\/g, '/');
    if (destDir && !clean.startsWith('http') && !clean.startsWith('/') && !clean.match(/^[a-zA-Z]:/)) {
      const cleanDest = String(destDir).replace(/\\/g, '/').replace(/\/$/, '');
      clean = `${cleanDest}/${clean.replace(/^\//, '')}`;
    }
    return fileUrl(clean, '', destDir);
  };

  // Extract valid stills from filtered clips with full candidate lists for fallback
  const availableStills = useMemo(() => {
    const items = [];
    const seen = new Set();

    filteredClips.forEach(c => {
      const stills = c.still_paths || c.preview_still_paths || {};
      const rawCandidates = [
        c.still_path,
        stills.lut1,
        c.proxy_still_path,
        c.preview_still_path,
        c.ingest_still_path,
        stills.log,
        c.log_still,
        stills.lut2
      ];

      const validCandidates = rawCandidates.filter(p => p && typeof p === 'string' && p.trim() !== '');

      if (validCandidates.length > 0) {
        const primaryPath = validCandidates[0];
        if (!seen.has(primaryPath)) {
          seen.add(primaryPath);
          items.push({
            path: primaryPath,
            candidates: validCandidates,
            clipName: c.name || 'Untitled Clip',
            scene: c.scene || '',
            shot: c.shot || '',
            take: c.take || '',
            card: c.card || c.card_name || '',
            episode: c.episode || '',
            duration: c.duration || c.duration_seconds || 0
          });
        }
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
      const cardStr = cardFilter ? ` · CARD ${cardFilter}` : '';
      return `DIT DAILY PRODUCTION REPORT${epStr}${cardStr}${dailyReportDate ? ` (${dailyReportDate})` : ''}`;
    }
    if (reportType === 'editor') {
      const scStr = sceneFilter ? (epStr ? ` · SCENE ${sceneFilter}` : ` — SCENE ${sceneFilter}`) : '';
      return `EDITOR SCENE CONTINUITY REPORT${epStr}${scStr}`;
    }
    const cardStr = cardFilter ? (epStr ? ` · CARD ${cardFilter}` : ` — CARD ${cardFilter}`) : '';
    return `DIT PRODUCTION SHOOT REPORT${epStr}${cardStr}`;
  }, [reportType, projectType, dailyReportEpisode, dailyReportDate, sceneFilter, cardFilter]);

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
      
      const res = await apiFetch('/api/reports/set_cover', {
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

  // Rules of Hooks: the early return must stay BELOW every hook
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
        maxWidth: '1150px',
        height: '90vh',
        maxHeight: '780px',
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
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
            <div style={{
              background: 'rgba(56, 189, 248, 0.15)',
              border: '1px solid rgba(56, 189, 248, 0.4)',
              borderRadius: '6px',
              padding: '6px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center'
            }}>
              <FileText size={18} style={{ color: '#38bdf8' }} />
            </div>
            <div>
              <div style={{ fontSize: '0.95rem', fontWeight: 800, color: '#f0f6fc', display: 'flex', alignItems: 'center', gap: '8px' }}>
                Executive PDF Cover Page Settings
                <span style={{
                  fontSize: '0.68rem',
                  fontWeight: 700,
                  background: '#1f6feb',
                  color: '#fff',
                  padding: '2px 7px',
                  borderRadius: '4px',
                  textTransform: 'uppercase',
                  letterSpacing: '0.04em'
                }}>
                  {reportType}
                </span>
              </div>
              <div style={{ fontSize: '0.72rem', color: '#8b949e', marginTop: '1px' }}>
                Choose a hero still thumbnail and configure the executive cover page for PDF export.
              </div>
            </div>
          </div>
          <button
            onClick={onClose}
            style={{
              background: 'transparent',
              border: 'none',
              color: '#8b949e',
              cursor: 'pointer',
              padding: '6px',
              borderRadius: '6px',
              display: 'flex',
              alignItems: 'center',
              transition: 'color 0.15s ease'
            }}
            onMouseEnter={(e) => { e.currentTarget.style.color = '#f0f6fc'; }}
            onMouseLeave={(e) => { e.currentTarget.style.color = '#8b949e'; }}
          >
            <X size={20} />
          </button>
        </div>

        {/* Modal Body: 2-Column (Left: Live Cover Mockup, Right: Still Selector & Options) */}
        <div style={{ flex: 1, display: 'flex', overflow: 'hidden' }}>
          
          {/* LEFT PANEL: Live A4 PDF Mockup */}
          <div style={{
            flex: '0 0 430px',
            background: '#050811',
            borderRight: '1px solid #21262d',
            padding: '1.2rem',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            overflowY: 'auto'
          }}>
            <div style={{
              fontSize: '0.72rem',
              color: '#64748b',
              textTransform: 'uppercase',
              letterSpacing: '0.08em',
              fontWeight: 800,
              marginBottom: '10px',
              display: 'flex',
              alignItems: 'center',
              gap: '6px'
            }}>
              <Sparkles size={13} style={{ color: '#38bdf8' }} /> Live Cover Page Preview (A4 Minimalist)
            </div>

            {/* A4 Document Box */}
            <div style={{
              width: '320px',
              height: '452px',
              background: '#ffffff',
              borderRadius: '3px',
              boxShadow: '0 20px 45px rgba(0,0,0,0.7), 0 0 0 1px rgba(255,255,255,0.08)',
              padding: '20px 18px',
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'space-between',
              color: '#0f172a',
              fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
              position: 'relative',
              overflow: 'hidden'
            }}>
              {/* Top Section */}
              <div>
                {/* Top Accent Line */}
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

                {/* Hero Still Frame (16:9) */}
                <div style={{
                  marginTop: '10px',
                  width: '100%',
                  paddingTop: '56.25%',
                  position: 'relative',
                  background: '#f8fafc',
                  borderRadius: '2px',
                  border: '1px solid #cbd5e1',
                  overflow: 'hidden'
                }}>
                  {selectedStill ? (
                    <img
                      src={resolveStillUrl(selectedStill)}
                      alt="Cover Still"
                      style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover' }}
                      onError={(e) => {
                        e.target.style.opacity = '0.3';
                      }}
                    />
                  ) : (
                    <div style={{
                      position: 'absolute',
                      inset: 0,
                      display: 'flex',
                      flexDirection: 'column',
                      alignItems: 'center',
                      justifyContent: 'center',
                      gap: '4px',
                      color: '#94a3b8'
                    }}>
                      <Image size={24} strokeWidth={1.5} />
                      <span style={{ fontSize: '8px', fontWeight: 700, letterSpacing: '0.03em' }}>[ NO HERO STILL SELECTED ]</span>
                    </div>
                  )}
                </div>

                {/* Production Credits Table */}
                <div style={{ marginTop: '12px', borderTop: '1px solid #e2e8f0', paddingTop: '6px' }}>
                  <div style={{ fontSize: '7px', fontWeight: 800, color: '#334155', letterSpacing: '0.06em', marginBottom: '4px' }}>
                    PRODUCTION CREDITS & METADATA
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '3px 10px', fontSize: '6.5px' }}>
                    <div>
                      <div style={{ color: '#94a3b8', fontWeight: 700, fontSize: '6px' }}>STUDIO / PH</div>
                      <div style={{ color: '#0f172a', fontWeight: 800, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {projectMetadata?.ph_studio || '-'}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: '#94a3b8', fontWeight: 700, fontSize: '6px' }}>LEAD EDITOR</div>
                      <div style={{ color: '#0f172a', fontWeight: 800, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {projectMetadata?.editor || '-'}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: '#94a3b8', fontWeight: 700, fontSize: '6px' }}>DIRECTOR</div>
                      <div style={{ color: '#0f172a', fontWeight: 800, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {projectMetadata?.director || '-'}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: '#94a3b8', fontWeight: 700, fontSize: '6px' }}>DIT / LOADER</div>
                      <div style={{ color: '#0f172a', fontWeight: 800, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {projectMetadata?.loader || '-'}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: '#94a3b8', fontWeight: 700, fontSize: '6px' }}>DIRECTOR OF PHOTOGRAPHY</div>
                      <div style={{ color: '#0f172a', fontWeight: 800, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {projectMetadata?.dop || '-'}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: '#94a3b8', fontWeight: 700, fontSize: '6px' }}>SHOOT / REPORT DATE</div>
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
                borderRadius: '3px',
                padding: '5px 8px',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                fontSize: '6.5px'
              }}>
                <div style={{ textAlign: 'center', flex: 1 }}>
                  <div style={{ color: '#94a3b8', fontWeight: 700, fontSize: '6px' }}>TOTAL CLIPS</div>
                  <div style={{ color: '#0f172a', fontWeight: 800, fontSize: '7.5px' }}>{filteredClips.length} Clips</div>
                </div>
                <div style={{ width: '1px', height: '16px', background: '#e2e8f0' }} />
                <div style={{ textAlign: 'center', flex: 1 }}>
                  <div style={{ color: '#94a3b8', fontWeight: 700, fontSize: '6px' }}>TOTAL RUNTIME</div>
                  <div style={{ color: '#0f172a', fontWeight: 800, fontSize: '7.5px' }}>{totalDurationStr}</div>
                </div>
                <div style={{ width: '1px', height: '16px', background: '#e2e8f0' }} />
                <div style={{ textAlign: 'center', flex: 1 }}>
                  <div style={{ color: '#94a3b8', fontWeight: 700, fontSize: '6px' }}>STATUS</div>
                  <div style={{ color: '#10b981', fontWeight: 800, fontSize: '7.5px' }}>SEALED & VERIFIED</div>
                </div>
              </div>

              {/* Disabled Overlay if cover unchecked */}
              {!localIncludeCover && (
                <div style={{
                  position: 'absolute',
                  inset: 0,
                  background: 'rgba(15, 23, 42, 0.82)',
                  backdropFilter: 'blur(3px)',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: '#ffffff',
                  gap: '8px',
                  padding: '1.5rem',
                  textAlign: 'center'
                }}>
                  <Shield size={32} style={{ color: '#94a3b8' }} />
                  <span style={{ fontSize: '12px', fontWeight: 800, color: '#f8fafc' }}>Cover Page Disabled</span>
                  <span style={{ fontSize: '9px', color: '#94a3b8', lineHeight: 1.4 }}>
                    Check "Include Executive Cover Page in PDF" to attach this cover to the exported report.
                  </span>
                </div>
              )}
            </div>
          </div>

          {/* RIGHT PANEL: Thumbnail Picker & Configuration */}
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', background: '#0d1117', overflow: 'hidden' }}>
            
            {/* Top Toolbar: Toggle Switch & Search */}
            <div style={{
              padding: '0.85rem 1.25rem',
              borderBottom: '1px solid #21262d',
              background: '#161b22',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '1rem'
            }}>
              {/* Custom Styled Cover Toggle Card */}
              <div
                onClick={() => setLocalIncludeCover(prev => !prev)}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '10px',
                  cursor: 'pointer',
                  userSelect: 'none',
                  padding: '6px 12px',
                  borderRadius: '6px',
                  background: localIncludeCover ? 'rgba(56, 189, 248, 0.12)' : 'rgba(255, 255, 255, 0.03)',
                  border: localIncludeCover ? '1px solid rgba(56, 189, 248, 0.4)' : '1px solid #30363d',
                  transition: 'all 0.15s ease'
                }}
              >
                <div style={{
                  width: '18px',
                  height: '18px',
                  borderRadius: '4px',
                  border: localIncludeCover ? 'none' : '1px solid #484f58',
                  background: localIncludeCover ? '#38bdf8' : '#0d1117',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: '#040711',
                  transition: 'all 0.15s ease',
                  flexShrink: 0
                }}>
                  {localIncludeCover && <Check size={13} strokeWidth={3} />}
                </div>
                <div>
                  <div style={{ fontSize: '0.84rem', fontWeight: 800, color: localIncludeCover ? '#38bdf8' : '#f0f6fc' }}>
                    Include Executive Cover Page in PDF
                  </div>
                </div>
              </div>

              {/* Search Bar */}
              <div style={{ position: 'relative', width: '240px' }}>
                <Search size={14} style={{ position: 'absolute', left: '9px', top: '50%', transform: 'translateY(-50%)', color: '#6e7681', pointerEvents: 'none' }} />
                <input
                  type="text"
                  placeholder="Filter stills by name, scene..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  style={{
                    width: '100%',
                    background: '#0d1117',
                    border: '1px solid #30363d',
                    borderRadius: '6px',
                    padding: '5px 26px 5px 28px',
                    fontSize: '0.75rem',
                    color: '#f0f6fc',
                    outline: 'none',
                    transition: 'border-color 0.15s ease'
                  }}
                  onFocus={(e) => { e.target.style.borderColor = '#38bdf8'; }}
                  onBlur={(e) => { e.target.style.borderColor = '#30363d'; }}
                />
                {searchQuery && (
                  <button
                    onClick={() => setSearchQuery('')}
                    style={{
                      position: 'absolute',
                      right: '6px',
                      top: '50%',
                      transform: 'translateY(-50%)',
                      background: 'transparent',
                      border: 'none',
                      color: '#8b949e',
                      cursor: 'pointer',
                      padding: '2px',
                      display: 'flex',
                      alignItems: 'center'
                    }}
                  >
                    <X size={12} />
                  </button>
                )}
              </div>
            </div>

            {/* Filter Mode Notice */}
            <div style={{
              padding: '6px 1.25rem',
              background: '#12171f',
              borderBottom: '1px solid #21262d',
              fontSize: '0.72rem',
              color: '#8b949e',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <Clapperboard size={13} style={{ color: '#38bdf8' }} />
                <span>Available Stills in <strong style={{ color: '#38bdf8' }}>{reportType.toUpperCase()}</strong> Mode ({availableStills.length} frames found):</span>
              </div>
              <span style={{ fontSize: '0.68rem', color: '#6e7681' }}>
                Click any thumbnail to set as hero cover
              </span>
            </div>

            {/* Stills Grid */}
            <div style={{
              flex: 1,
              padding: '1rem 1.25rem',
              overflowY: 'auto',
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))',
              gap: '0.85rem',
              alignContent: 'flex-start'
            }}>
              {availableStills.map((item, idx) => {
                const isSelected = selectedStill === item.path || item.candidates?.includes(selectedStill);
                const isCurrentSaved = currentSavedCover === item.path || item.candidates?.includes(currentSavedCover);

                return (
                  <StillCard
                    key={idx}
                    item={item}
                    isSelected={isSelected}
                    isCurrentSaved={isCurrentSaved}
                    onSelect={(chosenPath) => setSelectedStill(chosenPath)}
                    resolveStillUrl={resolveStillUrl}
                  />
                );
              })}

              {availableStills.length === 0 && (
                <div style={{
                  gridColumn: '1 / -1',
                  padding: '4rem 2rem',
                  textAlign: 'center',
                  color: '#8b949e',
                  fontSize: '0.82rem',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  gap: '8px'
                }}>
                  <Film size={28} style={{ color: '#475569' }} />
                  <span>No still thumbnails found matching this report filter.</span>
                  {searchQuery && (
                    <button
                      onClick={() => setSearchQuery('')}
                      style={{
                        marginTop: '6px',
                        background: '#21262d',
                        border: '1px solid #30363d',
                        color: '#38bdf8',
                        fontSize: '0.72rem',
                        fontWeight: 700,
                        padding: '3px 10px',
                        borderRadius: '4px',
                        cursor: 'pointer'
                      }}
                    >
                      Clear Search Filter
                    </button>
                  )}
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
              justifyContent: 'space-between'
            }}>
              {/* Selection Summary Indicator */}
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.75rem', color: '#8b949e' }}>
                {selectedStill ? (
                  <>
                    <div style={{
                      width: '28px',
                      height: '16px',
                      borderRadius: '2px',
                      overflow: 'hidden',
                      background: '#090d16',
                      border: '1px solid #38bdf8',
                      flexShrink: 0
                    }}>
                      <img
                        src={resolveStillUrl(selectedStill)}
                        alt="Hero Selection"
                        style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                        onError={(e) => { e.target.style.display = 'none'; }}
                      />
                    </div>
                    <span style={{ color: '#f0f6fc', fontWeight: 600, maxWidth: '240px', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                      {selectedStill.split(/[/\\]/).pop()}
                    </span>
                    <span style={{ fontSize: '0.7rem', color: '#38bdf8', fontWeight: 700 }}>
                      [HERO FRAME SET]
                    </span>
                  </>
                ) : (
                  <span>No hero still selected</span>
                )}
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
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
                    gap: '6px',
                    boxShadow: '0 2px 10px rgba(56, 189, 248, 0.3)'
                  }}
                >
                  <Check size={15} strokeWidth={2.5} />
                  {isSaving ? 'Saving...' : 'Confirm & Set Cover'}
                </button>
              </div>
            </div>

          </div>

        </div>
      </div>
    </div>
  );
}
