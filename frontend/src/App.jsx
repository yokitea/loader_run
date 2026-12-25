import React, { useState, useEffect, useRef, useMemo, useCallback } from 'react'
import { FileEdit, ShieldCheck, RefreshCw, Film, Search, FileText, ClipboardList, Clapperboard, Globe, Save, FolderOpen, Video, Calendar, ListVideo, Image, Share2, Activity, HardDrive, Clock } from 'lucide-react'
import FilePicker from './components/FilePicker'
import Settings from './components/Settings'
import { useAppModal } from './components/AppModal'
import { translations } from './i18n'
import QuickCDLModal from './components/QuickCDLModal'
import ProjectMergeModal from './components/ProjectMergeModal'
import PDFCoverModal from './components/PDFCoverModal'
import ObserverPortalModal from './components/ObserverPortalModal'
import { loadMetadata as loadMetadataTauri } from './services/tauriMetadata'
import { isTauri, tauriInvoke, tauriListen, fileUrl, appShell, apiFetch, workspaceApiUrl } from './services/tauriBridge'
import { extractErrorMessage } from './utils/errors'

// ─── Modal Error Boundary Guard (Zero Blank Screen) ───
class ModalErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null, errorInfo: null };
  }
  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }
  componentDidCatch(error, errorInfo) {
    console.error('[ModalErrorBoundary] Error caught:', error, errorInfo);
    this.setState({ error, errorInfo });
  }
  render() {
    if (this.state.hasError) {
      return (
        <div style={{
          position: 'fixed', inset: 0, zIndex: 99999, background: '#0a0a0c', color: '#f87171',
          padding: '2.5rem', display: 'flex', flexDirection: 'column', gap: '1rem', overflow: 'auto',
          boxSizing: 'border-box'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <h2 style={{ color: '#ef4444', margin: 0, fontSize: '1.2rem', fontWeight: 800 }}>
              ⚠️ Live Grade / Color Inspector Render Error
            </h2>
            <button
              onClick={() => { this.setState({ hasError: false, error: null, errorInfo: null }); if (this.props.onClose) this.props.onClose(); }}
              style={{ padding: '0.4rem 0.9rem', background: '#ef4444', color: '#fff', border: 'none', borderRadius: '6px', cursor: 'pointer', fontWeight: 'bold' }}
            >
              ✕ Close Modal
            </button>
          </div>
          <div style={{ background: '#1c1917', padding: '1rem', borderRadius: '8px', border: '1px solid #7f1d1d', color: '#fca5a5', fontFamily: 'monospace', fontSize: '0.9rem' }}>
            <strong>Error:</strong> {this.state.error?.toString()}
          </div>
          <pre style={{ background: '#111827', padding: '1rem', borderRadius: '8px', border: '1px solid #374151', color: '#9ca3af', fontSize: '0.75rem', overflow: 'auto', flex: 1, whiteSpace: 'pre-wrap' }}>
            {this.state.error?.stack}
            {'\n\nComponent Stack:\n'}
            {this.state.errorInfo?.componentStack}
          </pre>
        </div>
      );
    }
    return this.props.children;
  }
}

// ─── macOS-style Floating Preview Window ───
function FloatingPreview({ clip, onClose }) {
  const [pos, setPos] = useState({ x: Math.max(0, window.innerWidth / 2 - 480), y: 80 })
  const [size, setSize] = useState({ w: 960, h: 580 })
  const [minimized, setMinimized] = useState(false)
  const dragging = useRef(false)
  const dragStart = useRef({ mx: 0, my: 0, px: 0, py: 0 })

  const onTitleMouseDown = (e) => {
    if (e.button !== 0) return
    dragging.current = true
    dragStart.current = { mx: e.clientX, my: e.clientY, px: pos.x, py: pos.y }
    e.preventDefault()
  }

  useEffect(() => {
    const onMouseMove = (e) => {
      if (!dragging.current) return
      setPos({
        x: dragStart.current.px + (e.clientX - dragStart.current.mx),
        y: dragStart.current.py + (e.clientY - dragStart.current.my)
      })
    }
    const onMouseUp = () => { dragging.current = false }
    window.addEventListener('mousemove', onMouseMove)
    window.addEventListener('mouseup', onMouseUp)
    return () => {
      window.removeEventListener('mousemove', onMouseMove)
      window.removeEventListener('mouseup', onMouseUp)
    }
  }, [pos])

  const trafficDot = (color, title, onClick) => (
    <div
      onClick={onClick}
      title={title}
      style={{
        width: 13, height: 13, borderRadius: '50%',
        background: color, cursor: 'pointer', flexShrink: 0,
        border: '1px solid rgba(0,0,0,0.25)',
        transition: 'filter 0.15s'
      }}
      onMouseEnter={e => e.currentTarget.style.filter = 'brightness(0.75)'}
      onMouseLeave={e => e.currentTarget.style.filter = 'brightness(1)'}
    />
  )

  return (
    <div style={{
      position: 'fixed',
      left: pos.x, top: pos.y,
      width: size.w, height: minimized ? 34 : size.h,
      background: '#1a1a1e',
      borderRadius: 12,
      boxShadow: '0 32px 80px rgba(0,0,0,0.85), 0 0 0 1px rgba(255,255,255,0.08)',
      zIndex: 9999,
      display: 'flex', flexDirection: 'column',
      overflow: 'hidden',
      userSelect: 'none',
      transition: 'height 0.2s ease'
    }}>
      {/* Title Bar */}
      <div
        onMouseDown={onTitleMouseDown}
        style={{
          height: 34, minHeight: 34,
          background: 'linear-gradient(180deg, #2c2c30 0%, #252528 100%)',
          borderBottom: minimized ? 'none' : '1px solid rgba(255,255,255,0.07)',
          display: 'flex', alignItems: 'center',
          padding: '0 12px', gap: 8, cursor: 'move',
          borderRadius: minimized ? 12 : '12px 12px 0 0'
        }}
      >
        {/* Traffic lights */}
        <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
          {trafficDot('#ff5f57', 'Close', onClose)}
          {trafficDot('#febc2e', minimized ? 'Restore' : 'Minimize', () => setMinimized(m => !m))}
          {trafficDot('#28c840', 'Expand', () => setSize(s => s.w > 1100 ? { w: 960, h: 580 } : { w: 1280, h: 740 }))}
        </div>
        {/* Title */}
        <span style={{
          flex: 1, textAlign: 'center',
          fontSize: 12, color: '#a0a0aa', fontWeight: 500,
          letterSpacing: '0.02em', pointerEvents: 'none',
          whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis'
        }}>
          ▶ {clip.name}
        </span>
        <div style={{ width: 13 * 3 + 6 * 2 }} /> {/* spacer to center title */}
      </div>
      {/* Video */}
      {!minimized && (
        <video
          key={clip.proxy_path_symlink || clip.proxy_path || clip.path}
          src={fileUrl(clip.proxy_path_symlink || clip.proxy_path || clip.path)}
          controls autoPlay
          onLoadedData={(e) => {
            const video = e.target;
            if (clip.mark_in !== undefined && clip.mark_in !== null) {
              video.currentTime = Number(clip.mark_in);
            }
          }}
          onTimeUpdate={(e) => {
            const video = e.target;
            if (clip.mark_out !== undefined && clip.mark_out !== null && video.currentTime >= Number(clip.mark_out)) {
              if (clip.mark_in !== undefined && clip.mark_in !== null) {
                video.currentTime = Number(clip.mark_in);
              } else {
                video.currentTime = 0;
              }
              video.pause();
            }
          }}
          onEnded={(e) => {
            const video = e.target;
            if (clip.mark_in !== undefined && clip.mark_in !== null) {
              video.currentTime = Number(clip.mark_in);
            }
          }}
          style={{ width: '100%', flex: 1, background: '#000', display: 'block', objectFit: 'contain' }}
        />
      )}
    </div>
  )
}

const getClipThumbnailUrl = (clip, effectiveDest = null) => {
  if (!clip) return '';
  const p = clip.proxy_still_path ||
    clip.still_path ||
    (clip.still_paths && (clip.still_paths.lut1 || clip.still_paths.log || clip.still_paths.lut2)) ||
    (clip.preview_still_paths && (clip.preview_still_paths.lut1 || clip.preview_still_paths.log || clip.preview_still_paths.lut2)) ||
    clip.preview_still_path ||
    clip.ingest_still_path;
  if (!p) return '';
  const ts = clip.thumbnail_updated_at ? `_v=${encodeURIComponent(clip.thumbnail_updated_at)}` : '';
  const targetDir = effectiveDest || clip.dest_dir || clip.project_dir || null;
  return fileUrl(p, ts, targetDir);
};

const resolveClipStills = (clip) => {
  if (!clip) return { lut1: null, log: null, lut2: null };
  const stills = clip.still_paths || clip.preview_still_paths || {};
  
  let lut1 = stills.lut1;
  let log = stills.log;
  let lut2 = stills.lut2;

  const isRawFile = (p) => p && typeof p === 'string' && (p.includes('_Log.') || p.includes('_RawThumb.') || p.includes('_raw.'));
  const isLutFile = (p) => p && typeof p === 'string' && (p.includes('_LUT1.') || p.includes('_Thumb.'));

  // Swap check if keys were inverted
  if (isRawFile(lut1) && isLutFile(log)) {
    const tmp = lut1;
    lut1 = log;
    log = tmp;
  } else {
    if (isRawFile(lut1) && !log) {
      log = lut1;
      lut1 = null;
    }
    if (isLutFile(log) && !lut1) {
      lut1 = log;
      log = null;
    }
  }

  // Fallbacks:
  if (!lut1) {
    const cand = clip.proxy_still_path || clip.still_path || clip.preview_still_path;
    if (cand && !isRawFile(cand)) {
      lut1 = cand;
    }
  }
  if (!log) {
    const cand = clip.ingest_still_path || clip.log_still || clip.still_path;
    if (cand && (isRawFile(cand) || !lut1)) {
      log = cand;
    }
  }
  if (!lut2) {
    lut2 = clip.lut2_still;
  }

  return { lut1, log, lut2 };
};

// ─── Project Folder Tree Node Component ───
function FolderTreeNode({ node, isRoot = false, onReveal, onQuarantine, onDeleteFolder, onReindex, onRestoreQuarantine }) {
  // hooks MUST come before any conditional return (React Rules of Hooks)
  const isAutoExpanded = isRoot || (Boolean(node && node.name) && ['ingested_raw', 'proxies', 'stills', 'reports', 'mhl', '_quarantine', '_orphans'].includes(node.name));
  const [expanded, setExpanded] = useState(isAutoExpanded);

  if (!node || typeof node !== 'object') return null;

  const nodeName = node.name || 'Unnamed';
  const nodePath = node.path || '';
  const nodeSize = node.size || '';
  const isOrphan = Boolean(node.is_orphan);
  const isQuarantine = Boolean(node.is_quarantine);
  const isQuarantineRoot = Boolean(node.is_quarantine_root);
  const isQuarantineGrouping = Boolean(node.is_quarantine_grouping); // ingested_raw/proxies/stills inside _quarantine — no action buttons
  const isQuarantineCard = Boolean(node.is_quarantine_card);          // card-level folder inside _quarantine — can re-ingest / delete

  if (node.type === 'directory') {
    const getFolderIcon = (name, isQuar) => {
      if (isQuar || name === '_quarantine' || name === '_orphans') return '📦';
      if (name === 'ingested_raw') return '📦';
      if (name === 'proxies') return '🎞️';
      if (name === 'stills') return '🖼️';
      if (name === 'reports') return '📄';
      if (name === 'mhl') return '🛡️';
      return '📁';
    };

    return (
      <div style={{ marginLeft: isRoot ? 0 : '10px', marginTop: '2px' }}>
        <div 
          onClick={() => setExpanded(!expanded)}
          style={{ 
            display: 'flex', 
            alignItems: 'center', 
            gap: '4px', 
            cursor: 'pointer', 
            padding: '3px 6px',
            borderRadius: '4px',
            background: isOrphan ? 'rgba(234, 88, 12, 0.12)' : isQuarantine ? 'rgba(168, 85, 247, 0.1)' : 'rgba(255,255,255,0.02)',
            border: isOrphan ? '1px dashed rgba(234, 88, 12, 0.4)' : isQuarantine ? '1px dashed rgba(168, 85, 247, 0.3)' : '1px solid transparent',
            color: '#e4e4e7',
            transition: 'background 0.1s'
          }}
          onMouseEnter={e => e.currentTarget.style.background = isOrphan ? 'rgba(234, 88, 12, 0.2)' : isQuarantine ? 'rgba(168, 85, 247, 0.18)' : 'rgba(255,255,255,0.06)'}
          onMouseLeave={e => e.currentTarget.style.background = isOrphan ? 'rgba(234, 88, 12, 0.12)' : isQuarantine ? 'rgba(168, 85, 247, 0.1)' : 'rgba(255,255,255,0.02)'}
          title={nodePath}
        >
          <span style={{ fontSize: '0.62rem', color: '#71717a', width: '10px', textAlign: 'center' }}>{expanded ? '▼' : '▶'}</span>
          <span style={{ fontSize: '0.8rem' }}>{getFolderIcon(nodeName, isQuarantine)}</span>
          <span style={{ fontWeight: isOrphan ? 700 : 600, color: isOrphan ? '#fb923c' : isQuarantine ? '#c084fc' : '#f4f4f5', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', flex: 1, fontSize: '0.72rem' }}>
            {nodeName}
          </span>

          {isOrphan && (
            <span style={{ fontSize: '0.55rem', background: '#ea580c', color: '#fff', padding: '1px 4px', borderRadius: '3px', fontWeight: 800, letterSpacing: '0.5px' }}>
              ORPHAN
            </span>
          )}

          {isQuarantine && !isQuarantineRoot && (
            <span style={{ fontSize: '0.52rem', background: 'rgba(168, 85, 247, 0.25)', border: '1px solid #a855f7', color: '#d8b4fe', padding: '1px 4px', borderRadius: '3px', fontWeight: 700 }}>
              QUARANTINED
            </span>
          )}

          {isQuarantineRoot && (
            <span style={{ fontSize: '0.55rem', background: '#9333ea', color: '#fff', padding: '1px 4px', borderRadius: '3px', fontWeight: 800 }}>
              QUARANTINE
            </span>
          )}

          {nodeSize && <span style={{ fontSize: '0.6rem', color: '#71717a', marginRight: '2px' }}>{nodeSize}</span>}

          <div style={{ display: 'flex', gap: '2px' }} onClick={e => e.stopPropagation()}>
            {isOrphan && onQuarantine && (
              <button
                type="button"
                onClick={() => onQuarantine(node)}
                title="Move folder to _quarantine (Excludes from project & reports)"
                style={{ background: 'none', border: 'none', color: '#a855f7', cursor: 'pointer', fontSize: '0.65rem', padding: '0 2px' }}
                onMouseEnter={e => e.target.style.transform = 'scale(1.2)'}
                onMouseLeave={e => e.target.style.transform = 'scale(1)'}
              >
                📦
              </button>
            )}

            {/* Re-Ingest: only on orphan folders OR quarantine CARD folders (not grouping folders, not root) */}
            {(isOrphan || (isQuarantineCard && !isQuarantineGrouping)) && onReindex && (
              <button
                type="button"
                onClick={() => onReindex(node)}
                title="Re-Ingest clips in this card folder (canonical foldering, probe metadata, grab fresh still from RAW)"
                style={{ background: 'none', border: 'none', color: '#38bdf8', cursor: 'pointer', fontSize: '0.65rem', padding: '0 2px' }}
                onMouseEnter={e => e.target.style.transform = 'scale(1.2)'}
                onMouseLeave={e => e.target.style.transform = 'scale(1)'}
              >
                🔄
              </button>
            )}

            {/* Delete: orphan folders & quarantine CARD folders only — NOT root, NOT grouping folders */}
            {(isOrphan || (isQuarantineCard && !isQuarantineGrouping)) && onDeleteFolder && (
              <button
                type="button"
                onClick={() => onDeleteFolder(node)}
                title="Delete card folder from disk / Move to Trash"
                style={{ background: 'none', border: 'none', color: '#ef4444', cursor: 'pointer', fontSize: '0.65rem', padding: '0 2px' }}
                onMouseEnter={e => e.target.style.transform = 'scale(1.2)'}
                onMouseLeave={e => e.target.style.transform = 'scale(1)'}
              >
                🗑️
              </button>
            )}

            {onReveal && (
              <button
                type="button"
                onClick={() => onReveal(nodePath)}
                title="Open folder in Finder / Explorer"
                style={{ background: 'none', border: 'none', color: '#71717a', cursor: 'pointer', fontSize: '0.65rem', padding: '0 2px' }}
                onMouseEnter={e => e.target.style.color = '#38bdf8'}
                onMouseLeave={e => e.target.style.color = '#71717a'}
              >
                🔍
              </button>
            )}
          </div>
        </div>
        {expanded && Array.isArray(node.children) && node.children.length > 0 && (
          <div style={{ borderLeft: '1px solid rgba(255,255,255,0.08)', marginLeft: '7px', paddingLeft: '3px' }}>
            {node.children.filter(Boolean).map((child, idx) => (
              <FolderTreeNode 
                key={child?.path || idx} 
                node={child} 
                isRoot={false} 
                onReveal={onReveal} 
                onQuarantine={onQuarantine} 
                onDeleteFolder={onDeleteFolder} 
                onReindex={onReindex} 
                onRestoreQuarantine={onRestoreQuarantine}
              />
            ))}
          </div>
        )}
      </div>
    );
  }

  // File node
  const getFileIcon = (ext) => {
    if (!ext) return '📄';
    if (['.braw', '.r3d', '.ari', '.arx', '.crm'].includes(ext)) return '🎥';
    if (['.mov', '.mp4', '.mxf', '.mkv', '.avi'].includes(ext)) return '🎬';
    if (['.jpg', '.jpeg', '.png', '.webp', '.tiff'].includes(ext)) return '🖼️';
    if (['.pdf', '.html', '.csv', '.xml', '.fcpxml'].includes(ext)) return '📄';
    if (ext === '.mhl') return '🛡️';
    if (ext === '.json') return '⚙️';
    if (ext === '.cube') return '🎨';
    return '📄';
  };

  const isVideoFile = ['.mp4', '.mov', '.braw', '.mxf', '.r3d', '.ari', '.arx', '.crm'].includes(node.ext);

  return (
    <div 
      style={{ 
        marginLeft: '12px', 
        padding: '2px 5px', 
        display: 'flex', 
        alignItems: 'center', 
        gap: '5px', 
        color: '#a1a1aa',
        borderRadius: '3px',
        fontSize: '0.68rem',
        cursor: 'default',
        background: isOrphan ? 'rgba(234, 88, 12, 0.08)' : isQuarantine ? 'rgba(168, 85, 247, 0.06)' : 'transparent'
      }}
      onMouseEnter={e => e.currentTarget.style.background = isOrphan ? 'rgba(234, 88, 12, 0.15)' : isQuarantine ? 'rgba(168, 85, 247, 0.12)' : 'rgba(255,255,255,0.04)'}
      onMouseLeave={e => e.currentTarget.style.background = isOrphan ? 'rgba(234, 88, 12, 0.08)' : isQuarantine ? 'rgba(168, 85, 247, 0.06)' : 'transparent'}
      onDoubleClick={() => onReveal && onReveal(nodePath)}
      title={`${nodePath}\nDouble-click to reveal in Finder / Explorer`}
    >
      <span style={{ fontSize: '0.72rem' }}>{getFileIcon(node.ext)}</span>
      <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', flex: 1, color: isOrphan ? '#fb923c' : isQuarantine ? '#c084fc' : node.ext === '.mhl' ? '#34d399' : '#d4d4d8' }}>
        {nodeName}
      </span>
      {isOrphan && (
        <span style={{ fontSize: '0.52rem', background: '#ea580c', color: '#fff', padding: '1px 4px', borderRadius: '3px', fontWeight: 800, letterSpacing: '0.5px' }}>
          ORPHAN
        </span>
      )}
      {nodeSize && <span style={{ fontSize: '0.58rem', color: '#71717a', marginRight: '2px' }}>{nodeSize}</span>}
      <div style={{ display: 'flex', gap: '2px' }} onClick={e => e.stopPropagation()}>
        {/* Move orphan file to quarantine */}
        {isOrphan && isVideoFile && onQuarantine && (
          <button
            type="button"
            onClick={() => onQuarantine(node)}
            title="Move this file to _quarantine"
            style={{ background: 'none', border: 'none', color: '#a855f7', cursor: 'pointer', fontSize: '0.65rem', padding: '0 2px' }}
            onMouseEnter={e => e.target.style.transform = 'scale(1.2)'}
            onMouseLeave={e => e.target.style.transform = 'scale(1)'}
          >
            📦
          </button>
        )}
        {/* Re-Ingest (Normal Ingest logic: foldering, ffprobe, fresh RAW still thumbnail) */}
        {(isOrphan || isQuarantine) && isVideoFile && onReindex && (
          <button
            type="button"
            onClick={() => onReindex(node)}
            title="Re-Ingest this clip (canonical foldering, probe metadata, grab fresh still from RAW)"
            style={{ background: 'none', border: 'none', color: '#38bdf8', cursor: 'pointer', fontSize: '0.65rem', padding: '0 2px' }}
            onMouseEnter={e => e.target.style.transform = 'scale(1.2)'}
            onMouseLeave={e => e.target.style.transform = 'scale(1)'}
          >
            🔄
          </button>
        )}
        {(isOrphan || isQuarantine) && onDeleteFolder && (
          <button
            type="button"
            onClick={() => onDeleteFolder(node)}
            title="Delete file from disk / Move to Trash"
            style={{ background: 'none', border: 'none', color: '#ef4444', cursor: 'pointer', fontSize: '0.65rem', padding: '0 2px' }}
            onMouseEnter={e => e.target.style.transform = 'scale(1.2)'}
            onMouseLeave={e => e.target.style.transform = 'scale(1)'}
          >
            🗑️
          </button>
        )}
        {onReveal && (
          <button
            type="button"
            onClick={() => onReveal(nodePath)}
            title="Reveal file in Finder / Explorer"
            style={{ background: 'none', border: 'none', color: '#71717a', cursor: 'pointer', fontSize: '0.65rem', padding: '0 2px' }}
            onMouseEnter={e => e.target.style.color = '#38bdf8'}
            onMouseLeave={e => e.target.style.color = '#71717a'}
          >
            🔍
          </button>
        )}
      </div>
    </div>
  );
}

function App() {
  /* Window roles (`player`, `live_monitor`) are routed in main.jsx, so this
     component always runs the exact same hooks in the same order. */

  const [settingsOpen, setSettingsOpen] = useState(false)
  const [splashState, setSplashState] = useState('showing')
  const [openingLiveGradeClipId, setOpeningLiveGradeClipId] = useState(null)
  const [licenseStatus, setLicenseStatus] = useState(null)
  const [backendStatus, setBackendStatus] = useState(null)
  // P2-5: poll the native backend health so a dead sidecar surfaces as a banner
  // (root / python / last_error) instead of silently breaking every HTTP-backed
  // feature. get_backend_status is a registered Tauri command; outside Tauri the
  // sidecar is reached over plain HTTP and there is nothing extra to poll.
  useEffect(() => {
    if (!isTauri()) return
    let cancelled = false
    const poll = async () => {
      try {
        const st = await tauriInvoke('get_backend_status', {})
        if (!cancelled) setBackendStatus(st)
      } catch (_) {
        if (!cancelled) setBackendStatus({ running: false, last_error: 'backend status unavailable' })
      }
    }
    poll()
    const id = setInterval(poll, 3000)
    return () => { cancelled = true; clearInterval(id) }
  }, [])
  const [systemEdition, setSystemEdition] = useState(() => ({
    edition: 'STUDIO',
    version: '1.2.0',
    tagline: 'Flagship Production & DIT Suite',
    is_studio: true
  }))
  const { modal: appModal, showAlert, showConfirm } = useAppModal()
  const showNotification = (msg, type = 'info') => {
    setThemeToast(msg);
    setTimeout(() => setThemeToast(null), 3000);
  };
  const pollingTimeoutsRef = useRef({})
  // P1-9: record when each poll loop first started so a poll that never reaches a
  // terminal state (dead sidecar, stuck job) can be stopped instead of retrying
  // forever. The cap is a generous safety net, far beyond any real job, so it only
  // fires on genuinely wedged polls.
  const pollStartedAtRef = useRef({})
  const MAX_POLL_MS = 3 * 60 * 60 * 1000
  const setTrackedTimeout = (key, fn, ms) => {
    const startedAt = pollStartedAtRef.current[key]
    if (startedAt === undefined) {
      pollStartedAtRef.current[key] = Date.now()
    } else if (Date.now() - startedAt > MAX_POLL_MS) {
      // Stop rescheduling: this poll has been running far longer than any job.
      delete pollingTimeoutsRef.current[key]
      delete pollStartedAtRef.current[key]
      return
    }
    if (pollingTimeoutsRef.current[key]) {
      clearTimeout(pollingTimeoutsRef.current[key])
    }
    pollingTimeoutsRef.current[key] = setTimeout(fn, ms)
  }
  const clearTrackedTimeout = (key) => {
    if (pollingTimeoutsRef.current[key]) {
      clearTimeout(pollingTimeoutsRef.current[key])
      delete pollingTimeoutsRef.current[key]
    }
    delete pollStartedAtRef.current[key]
  }
  // P1-9: on unmount, clear every pending poll timer so a late pollStatus never
  // calls setState on an unmounted component and no timer leaks across mounts.
  useEffect(() => () => {
    Object.values(pollingTimeoutsRef.current).forEach(clearTimeout)
    pollingTimeoutsRef.current = {}
    pollStartedAtRef.current = {}
  }, [])
  const [splashText, setSplashText] = useState('Initializing workspace...')
  const [srcDir, setSrcDir] = useState(localStorage.getItem("srcDir") || "")
  const [srcDir2, setSrcDir2] = useState(localStorage.getItem("srcDir2") || "")
  const [destDir, setDestDir] = useState(localStorage.getItem("destDir") || "")
  const [storageTelemetry, setStorageTelemetry] = useState(null)
  const [showMergeModal, setShowMergeModal] = useState(false)
  const [lutDir, setLutDir] = useState('')
  const [lut2Dir, setLut2Dir] = useState('')
  const [engine, setEngine] = useState('ffmpeg')
  const [pickerOpen, setPickerOpen] = useState(false)
  const [pickerTarget, setPickerTarget] = useState('') // 'src', 'dest', 'lut', 'lut2', or 'fcp_export'
  const [projectSelectionOpen, setProjectSelectionOpen] = useState(false)
  const [scannedProjects, setScannedProjects] = useState([])
  const [cardName, setCardName] = useState("")
  const [showDeliveryModal, setShowDeliveryModal] = useState(false)
  const [deliveryDate, setDeliveryDate] = useState('')
  const [deliveryTarget, setDeliveryTarget] = useState('')
  const [deliveryCopyRaw, setDeliveryCopyRaw] = useState(true)
  const [deliveryCopyProxy, setDeliveryCopyProxy] = useState(true)
  const [deliveryCopyStills, setDeliveryCopyStills] = useState(true)
  const [deliveryCopyNle, setDeliveryCopyNle] = useState(true)
  const [deliveryProgress, setDeliveryProgress] = useState(null) // { progress, description }
  const [cardName2, setCardName2] = useState("")
  const [isSingleFileSrc1, setIsSingleFileSrc1] = useState(false)
  const [isSingleFileSrc2, setIsSingleFileSrc2] = useState(false)
  const [isTranscodeStandalone, setIsTranscodeStandalone] = useState(false)
  const [forceOverwrite, setForceOverwrite] = useState(false)
  const [standaloneTranscodeSrc, setStandaloneTranscodeSrc] = useState("")
  const [standaloneTranscodeCard, setStandaloneTranscodeCard] = useState("")
  const [standaloneCardFiles, setStandaloneCardFiles] = useState([])
  const [standaloneLut, setStandaloneLut] = useState("")
  const [isStandaloneFilesLoading, setIsStandaloneFilesLoading] = useState(false)
  const [driveBusMap, setDriveBusMap] = useState({})
  const [activeIngestMode, setActiveIngestMode] = useState(null)

  const fetchDriveBusInfo = async (path) => {
    if (!path || driveBusMap[path]) return
    try {
      const res = await apiFetch(`/api/inspect_drive_bus?path=${encodeURIComponent(path)}`)
      if (res.ok) {
        const data = await res.json()
        setDriveBusMap(prev => ({ ...prev, [path]: data }))
      }
    } catch (e) {
      // Ignore background fetch error
    }
  }

  const renderBusBadge = (path) => {
    if (!path) return null
    const info = driveBusMap[path]
    if (!info || !info.protocol || info.protocol === 'Unknown') return null
    
    let color = '#38bdf8'
    let bg = 'rgba(56, 189, 248, 0.12)'
    let border = 'rgba(56, 189, 248, 0.3)'
    let icon = '⚡'
    let label = info.protocol
    
    if (info.protocol === 'USB' && !info.is_internal) {
      color = '#fbbf24'
      bg = 'rgba(251, 191, 36, 0.12)'
      border = 'rgba(251, 191, 36, 0.3)'
      icon = '🔌'
      label = 'USB'
    } else if (info.is_internal || info.protocol === 'SATA' || info.protocol === 'PCI-Express') {
      color = '#34d399'
      bg = 'rgba(52, 211, 153, 0.12)'
      border = 'rgba(52, 211, 153, 0.3)'
      icon = '💾'
      if (info.protocol === 'SATA') {
        label = info.is_ssd ? 'SATA SSD' : 'SATA'
      } else if (info.protocol === 'PCI-Express') {
        label = 'NVMe PCIe'
      } else {
        label = info.is_internal ? 'INTERNAL' : info.protocol
      }
    } else if (info.protocol === 'Network') {
      color = '#a78bfa'
      bg = 'rgba(167, 139, 250, 0.12)'
      border = 'rgba(167, 139, 250, 0.3)'
      icon = '🌐'
      label = 'Network'
    } else if (info.protocol === 'Thunderbolt') {
      color = '#38bdf8'
      bg = 'rgba(56, 189, 248, 0.12)'
      border = 'rgba(56, 189, 248, 0.3)'
      icon = '⚡'
      label = 'Thunderbolt'
    }
    
    return (
      <span style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: '4px',
        padding: '2px 6px',
        borderRadius: '4px',
        fontSize: '0.72rem',
        fontWeight: 600,
        fontFamily: 'var(--font-mono)',
        color: color,
        background: bg,
        border: `1px solid ${border}`,
        marginLeft: '6px'
      }} title={`${info.media_name || 'Storage'} (${info.protocol}, ${info.is_internal ? 'Internal Bus' : 'External Device'})`}>
        <span>{icon}</span> {label}
      </span>
    )
  }

  const [projectTitle, setProjectTitle] = useState(localStorage.getItem("projectTitle") || "")
  const [projectPrefix, setProjectPrefix] = useState(localStorage.getItem("projectPrefix") || "")
  const [projectType, setProjectType] = useState(localStorage.getItem("projectType") || "movie")
  const [episode, setEpisode] = useState(localStorage.getItem("episode") || "")
  
  const getProjectCode = (title) => {
    if (!title || !title.trim()) return ""
    const cleanTitle = title.trim()
    const words = cleanTitle.split(/[\s_\-]+/).filter(Boolean)
    if (words.length > 1) {
      return words.map(w => w[0].toUpperCase()).join('')
    }
    return cleanTitle.slice(0, 4).toUpperCase()
  }
  const projectCode = (projectPrefix || getProjectCode(projectTitle) || "").toUpperCase()

  const [director, setDirector] = useState(localStorage.getItem("director") || "")
  const [dop, setDop] = useState(localStorage.getItem("dop") || "")
  const [loader, setLoader] = useState("") // Loader/Operator name
  const [phStudio, setPhStudio] = useState(localStorage.getItem("phStudio") || "") // PH/Studio/Produser
  const [editor, setEditor] = useState(localStorage.getItem("editor") || "") // Editor / Post Supervisor
  const [systemLoaderName, setSystemLoaderName] = useState("")
  const [overrideLoaderName, setOverrideLoaderName] = useState(localStorage.getItem("overrideLoaderName") || "")

  const getEffectiveLoaderName = () => overrideLoaderName || systemLoaderName || "Unknown"
  const [shootDate, setShootDate] = useState(new Date().toISOString().split('T')[0])
  const [lastModifiedDate, setLastModifiedDate] = useState('')
  const [location, setLocation] = useState(localStorage.getItem("location") || "")
  
  const formatNiceDate = (dateString) => {
    if (!dateString) return '';
    try {
      // Force interpretation as local time if it's YYYY-MM-DD
      const parts = dateString.split('-');
      let d;
      if (parts.length === 3 && !dateString.includes(':')) {
        d = new Date(parts[0], parts[1] - 1, parts[2]);
      } else {
        d = new Date(dateString);
      }
      
      if (isNaN(d.getTime())) return dateString;
      const days = ['Minggu', 'Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu'];
      const months = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember'];
      const dayName = days[d.getDay()];
      const date = String(d.getDate()).padStart(2, '0');
      const monthName = months[d.getMonth()];
      const year = d.getFullYear();
      
      // If it includes time
      if (dateString.includes(':')) {
        const time = d.toTimeString().split(' ')[0];
        return `${dayName} - ${date} - ${monthName} - ${year} | ${time}`;
      }
      return `${dayName} - ${date} - ${monthName} - ${year}`;
    } catch (e) {
      return dateString;
    }
  }
  
  const [jobId, setJobId] = useState(null)
  const [progressState, setProgressState] = useState(null)
  const [isSyncing, setIsSyncing] = useState(false)
  const [availableLuts, setAvailableLuts] = useState([])
  const [lutLibraryPath, setLutLibraryPath] = useState('')
  const [isLutRefreshing, setIsLutRefreshing] = useState(false)
  
  const [clips, setClips] = useState([])
  const [loadingClips, setLoadingClips] = useState(false)
  const [additionalDestDirs, setAdditionalDestDirs] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem("additionalDestDirs") || "[]")
    } catch {
      return []
    }
  })
  const [cardBackupDirs, setCardBackupDirs] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem("cardBackupDirs") || "[]")
    } catch {
      return []
    }
  })
  
  const [lang, setLang] = useState(() => localStorage.getItem('loaderflow_lang') || 'en')
  const t = (key) => translations[lang]?.[key] || translations['id']?.[key] || key

  const toggleLanguage = () => {
    const nextLang = lang === 'id' ? 'en' : 'id'
    setLang(nextLang)
    localStorage.setItem('loaderflow_lang', nextLang)
  }

  // Multi-Theme Suite & Console Ergonomics
  const themesList = [
    { id: 'theme-slate', name: 'Pro Slate Grey', desc: 'Titanium Slate', icon: '🎛️', color: '#12151b', accent: '#64748b' },
    { id: 'theme-cinema', name: 'Cinema Dark', desc: 'Classic Signature Theme', icon: '🎬', color: '#141416', accent: '#E86A25' },
    { id: 'theme-oled', name: 'OLED Deep Black', desc: 'Zero Light-Spill Grading Suite', icon: '🌑', color: '#000000', accent: '#10b981' },
    { id: 'theme-tactical', name: 'Outdoor Tactical', desc: 'Daylight Soft High-Contrast', icon: '☀️', color: '#2b3340', accent: '#38bdf8' }
  ];

  const [currentTheme, setCurrentTheme] = useState(() => localStorage.getItem('loaderflow_theme') || 'theme-slate');
  const [themeToast, setThemeToast] = useState(null);

  useEffect(() => {
    document.body.className = currentTheme;
    localStorage.setItem('loaderflow_theme', currentTheme);
  }, [currentTheme]);

  // Pro edition is locked to Cinema Dark — set once edition is known
  useEffect(() => {
    if (systemEdition && !systemEdition.is_studio) {
      setCurrentTheme('theme-cinema');
    }
  }, [systemEdition]);

  const cycleTheme = () => {
    const currentIndex = themesList.findIndex(t => t.id === currentTheme);
    const nextTheme = themesList[(currentIndex + 1) % themesList.length];
    setCurrentTheme(nextTheme.id);
    setThemeToast(`${nextTheme.icon} Theme: ${nextTheme.name}`);
    setTimeout(() => setThemeToast(null), 2500);
  };

  const [activeTab, setActiveTab] = useState(1)
  const [workspaceSubTab, setWorkspaceSubTab] = useState('ingest') // 'ingest' | 'shoot_list' | 'transcode'
  const [galleryEpisode, setGalleryEpisode] = useState('')
  const [postIngestCountdown, setPostIngestCountdown] = useState(null)
  const [deliveryRenameProxy, setDeliveryRenameProxy] = useState(false)
  const [hasUnconfirmedChanges, setHasUnconfirmedChanges] = useState(false)

  const [reportPreviewType, setReportPreviewType] = useState('global') // global, editor, daily

  const [burnInMetadata, setBurnInMetadata] = useState(localStorage.getItem('lf_burn_in') === 'true')
  const handleBurnInChange = (val) => {
    setBurnInMetadata(val);
    localStorage.setItem('lf_burn_in', val ? 'true' : 'false');
  }
  const [embedSyncAudio, setEmbedSyncAudio] = useState(false)
  const [userExplicitEmbedSyncAudio, setUserExplicitEmbedSyncAudio] = useState(false)
  const handleEmbedSyncAudioChange = (val) => {
    setEmbedSyncAudio(val);
    setUserExplicitEmbedSyncAudio(true);
    localStorage.setItem('lf_embed_sync_audio', val ? 'true' : 'false');
  }

  const [transcodeQuality, setTranscodeQuality] = useState(() =>
    // Linux/Windows (Chromium/WebKitGTK cannot decode ProRes/DNxHD): default to browser-playable
    // H.264 so proxies play instantly with zero on-open web-cache transcode. macOS keeps ProRes.
    (typeof navigator !== 'undefined' && navigator.platform && String(navigator.platform).toUpperCase().indexOf('MAC') >= 0)
      ? 'prores_proxy'
      : 'h264_proxy')
  const [transcodeResolution, setTranscodeResolution] = useState('1080p')
  const [renameProxy, setRenameProxy] = useState(false)
  const [cardLutMap, setCardLutMap] = useState({})
  const [isShootListConfirmed, setIsShootListConfirmed] = useState(false)
  const [shootListCardFilter, setShootListCardFilter] = useState('ALL')
  const [shootListSearchQuery, setShootListSearchQuery] = useState('')
  const [shootListFilterScene, setShootListFilterScene] = useState('')
  const [shootListFilterShot, setShootListFilterShot] = useState('')
  const [shootListFilterTake, setShootListFilterTake] = useState('')
  const [shootListFilterRating, setShootListFilterRating] = useState('')
  const [shootListFilterLocation, setShootListFilterLocation] = useState('')
  const [shootListFilterIntExt, setShootListFilterIntExt] = useState('')
  const [shootListFilterDate, setShootListFilterDate] = useState('')
  const [shootListProxyFilter, setShootListProxyFilter] = useState('all') // 'all' | 'proxied' | 'unprocessed'
  const [metaClip, setMetaClip] = useState(null)          // clip yg META panel-nya terbuka
  const [metaData, setMetaData] = useState(null)           // raw metadata dari /api/clip/raw_metadata
  const [metaLoading, setMetaLoading] = useState(false)

  useEffect(() => {
    if (standaloneTranscodeCard) {
      // 1. Directly extract matching clips from shoot list state (ensures 100% clip completeness across all scenes/episodes)
      const matchingClips = (clips || []).filter(c => (c.card || c.camera_brand || 'Unknown Card') === standaloneTranscodeCard)
      if (matchingClips.length > 0) {
        const filesFromClips = matchingClips.map(c => ({
          name: c.name || (c.ingested_path ? c.ingested_path.split('/').pop() : 'Unknown Clip'),
          path: c.ingested_path || c.original_path || '',
          rel_path: c.name || ''
        })).filter(f => f.path)
        
        const uniqueFiles = []
        const seen = new Set()
        for (const f of filesFromClips) {
          if (!seen.has(f.path)) {
            seen.add(f.path)
            uniqueFiles.push(f)
          }
        }
        uniqueFiles.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' }))
        setStandaloneCardFiles(uniqueFiles)
        setIsStandaloneFilesLoading(false)
        return
      }

      // 2. Fallback to recursive disk scan if clips state is empty
      if (destDir) {
        const fetchFiles = async () => {
          setIsStandaloneFilesLoading(true)
          try {
            let cardPath = `${destDir}/ingested_raw/${standaloneTranscodeCard}`
            const res = await apiFetch(`/api/fs/list_videos?path=${encodeURIComponent(cardPath)}`)
            const data = await res.json()
            if (data && data.videos) {
              setStandaloneCardFiles(data.videos)
            } else {
              setStandaloneCardFiles([])
            }
          } catch (e) {
            console.error(e)
            setStandaloneCardFiles([])
          } finally {
            setIsStandaloneFilesLoading(false)
          }
        }
        fetchFiles()
      } else {
        setStandaloneCardFiles([])
        setIsStandaloneFilesLoading(false)
      }
    } else {
      setStandaloneCardFiles([])
      setStandaloneTranscodeSrc("")
      setIsStandaloneFilesLoading(false)
    }
  }, [standaloneTranscodeCard, destDir, projectType, clips])

  const handleShowMeta = async (clip) => {
    const filePath = clip.ingested_path || clip.path || clip.original_path || clip.proxy_path || ''
    if (!filePath && !clip.name) return
    setMetaClip(clip)
    setMetaData(null)
    setMetaLoading(true)
    try {
      const queryParams = new URLSearchParams({
        path: filePath,
        dest_dir: destDir || '',
        clip_name: clip.name || ''
      })
      const res = await apiFetch(`/api/clip/raw_metadata?${queryParams.toString()}`)
      if (res.ok) {
        const d = await res.json()
        setMetaData(d)
      } else {
        setMetaData({ error: `Error ${res.status}: ${await res.text()}` })
      }
    } catch (e) {
      setMetaData({ error: String(e) })
    } finally {
      setMetaLoading(false)
    }
  }

  const handleCardLutChange = (card, field, value) => {
    setCardLutMap(prev => ({
      ...prev,
      [card]: {
        ...(prev[card] || { mode: 'none', path: '' }),
        [field]: value
      }
    }));
  };

  const [reportsAvailable, setReportsAvailable] = useState(false)
  const [reportCacheBuster, setReportCacheBuster] = useState(Date.now())
  const [dailyReportDate, setDailyReportDate] = useState(() => new Date().toISOString().split('T')[0])
  const [dailyReportEpisode, setDailyReportEpisode] = useState('')
  const [reportSceneFilter, setReportSceneFilter] = useState('')
  const [reportCardFilter, setReportCardFilter] = useState('')
  const [shuttleDiskUsage, setShuttleDiskUsage] = useState(null)
  const [dailyReportLoading, setDailyReportLoading] = useState(false)
  const [reportIframeLoaded, setReportIframeLoaded] = useState(false)
  const [galleryIframeLoaded, setGalleryIframeLoaded] = useState(false)
  const [showPDFCoverModal, setShowPDFCoverModal] = useState(false)
  const [showObserverModal, setShowObserverModal] = useState(false)
  // Observer portal is deferred in 2.0.0 (backend does not mount the router);
  // hide its entry points until the backend reports it available via /api/system/edition.
  const [observerAvailable, setObserverAvailable] = useState(false)
  const [includeCoverPdf, setIncludeCoverPdf] = useState(true)
  const [selectedCoverStill, setSelectedCoverStill] = useState('')
  const [projectCoverMap, setProjectCoverMap] = useState({})

  const [currentPreviewFile, setCurrentPreviewFile] = useState('shoot_list_report.html')

  const refreshHtmlReport = async () => {
    if (!destDir) return;
    try {
      const res = await apiFetch('/api/reports/generate_html', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ 
          dest_dir: destDir, 
          report_type: reportPreviewType,
          episode_filter: (projectType === 'series' && dailyReportEpisode) ? dailyReportEpisode : null,
          scene_filter: (reportPreviewType === 'editor' && reportSceneFilter) ? reportSceneFilter : null,
          card_filter: (reportPreviewType === 'global' && reportCardFilter) ? reportCardFilter : null,
          report_date: reportPreviewType === 'daily' ? dailyReportDate : null
        })
      });
      const data = await res.json();
      if (data.file) {
        setReportIframeLoaded(false);
        setCurrentPreviewFile(data.file);
        setReportCacheBuster(Date.now());
      }
    } catch (e) {
      console.error('Failed to regenerate report:', e);
    }
  };

  useEffect(() => {
    refreshHtmlReport();
  }, [reportPreviewType, dailyReportEpisode, reportSceneFilter, reportCardFilter, dailyReportDate, destDir, projectType]);

  useEffect(() => {
    if (showDeliveryModal && deliveryTarget) {
      apiFetch(`/api/fs/disk_usage?path=${encodeURIComponent(deliveryTarget)}`)
        .then(r => r.json())
        .then(d => {
          if (d && d.total) setShuttleDiskUsage(d);
          else setShuttleDiskUsage(null);
        })
        .catch(() => setShuttleDiskUsage(null));
    } else {
      setShuttleDiskUsage(null);
    }
  }, [showDeliveryModal, deliveryTarget]);
  const [aboutOpen, setAboutOpen] = useState(false)
  const [aboutTab, setAboutTab] = useState('info')
  const [trialStatus, setTrialStatus] = useState({ days_remaining: 14, expired: false })

  const [fullLicenseText, setFullLicenseText] = useState('')
  const [showFullLicenseModal, setShowFullLicenseModal] = useState(false)
  const [loadingLicenseText, setLoadingLicenseText] = useState(false)

  const openExternalUrl = async (url) => {
    try {
      await apiFetch('/api/system/open_url', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url })
      });
    } catch (e) {
      window.open(url, '_blank');
    }
  };

  const loadFullLicenses = async () => {
    setLoadingLicenseText(true);
    try {
      const res = await apiFetch('/api/system/licenses_text');
      const data = await res.json();
      if (data.success && data.text) {
        setFullLicenseText(data.text);
        setShowFullLicenseModal(true);
      } else {
        alert('Could not load LICENSES.txt: ' + (data.error || 'File not found'));
      }
    } catch (e) {
      alert('Failed to connect to license reader: ' + e.message);
    } finally {
      setLoadingLicenseText(false);
    }
  };

  const openLicensesFileExternally = async () => {
    try {
      const res = await apiFetch('/api/system/open_licenses_file', { method: 'POST' });
      const data = await res.json();
      if (!res.ok) {
        alert('Failed to open LICENSES.txt: ' + (data.detail || 'Error'));
      }
    } catch (e) {
      alert('Failed to open LICENSES.txt: ' + e.message);
    }
  };

  const [showNewProjectModal, setShowNewProjectModal] = useState(false)
  const [newProjectType, setNewProjectType] = useState('movie')
  const [newProjectTitle, setNewProjectTitle] = useState('')
  const [newProjectEpisode, setNewProjectEpisode] = useState('')
  const [newProjectBaseDir, setNewProjectBaseDir] = useState('')
  const [isMovingClips, setIsMovingClips] = useState(false)
  const [folderTree, setFolderTree] = useState(null)
  const [folderTreeOpen, setFolderTreeOpen] = useState(false)
  const [loadingTree, setLoadingTree] = useState(false)
  const [treeSelectedPath, setTreeSelectedPath] = useState("")

  const fetchProjectTree = async (targetDir = null) => {
    const dirToFetch = targetDir || treeSelectedPath || destDir;
    if (!dirToFetch) return;
    setLoadingTree(true);
    try {
      const res = await apiFetch(`/api/project/tree?dest_dir=${encodeURIComponent(dirToFetch)}&max_depth=5`);
      if (res.ok) {
        const data = await res.json();
        if (data && data.status === 'ok' && data.tree) {
          setFolderTree(data.tree);
        } else {
          setFolderTree(null);
        }
      } else {
        setFolderTree(null);
      }
    } catch (err) {
      console.error("Failed to fetch project tree:", err);
      setFolderTree(null);
    } finally {
      setLoadingTree(false);
    }
  };

  // ─── Reveal in Finder / Explorer ───
  const revealInFinder = async (path) => {
    if (!path) return;
    try {
      await apiFetch('/api/system/reveal_in_finder', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path })
      });
    } catch (err) {
      console.error('revealInFinder failed:', err);
    }
  };

  const [orphanModal, setOrphanModal] = useState(null);
  const [restoreCardName, setRestoreCardName] = useState('');
  const [restoreCameraTag, setRestoreCameraTag] = useState('');
  const [restoreEpisode, setRestoreEpisode] = useState('');
  const [reingestHud, setReingestHud] = useState(null);

  const getDefaultCardName = (node) => {
    if (!node) return 'CARD_01';
    if (node.is_dir) {
      if (node.name !== '_quarantine' && node.name !== 'ingested_raw' && node.name !== 'proxies' && node.name !== 'stills') {
        return node.name;
      }
    }
    // If node is a file, parse the parent folder
    const p = (node.path || '').replace(/\\/g, '/');
    for (const anchor of ['/_quarantine/', '/ingested_raw/', '/proxies/', '/stills/']) {
      if (p.includes(anchor)) {
        const sub = p.split(anchor)[1];
        const parts = sub.split('/').filter(Boolean);
        if (parts.length > 1) {
          return parts[0];
        }
      }
    }
    // Default to existing card from clips if available
    if (metadata && metadata.clips && metadata.clips.length > 0) {
      const lastClip = metadata.clips[metadata.clips.length - 1];
      if (lastClip.card_name) return lastClip.card_name;
    }
    if (projectInfo?.project_name) {
      return projectInfo.project_name;
    }
    return 'CARD_01';
  };

  const handleQuarantineFolder = (node) => {
    setOrphanModal({ type: 'quarantine', node });
  };

  const handleRestoreQuarantine = (node) => {
    const defaultCard = getDefaultCardName(node);
    setRestoreCardName(defaultCard || '');
    setRestoreCameraTag('');
    setRestoreEpisode('');
    setOrphanModal({ type: 'restore', node });
  };

  const handleDeleteOrphanFolder = (node) => {
    setOrphanModal({ type: 'delete', node });
  };

  const handleReindexFolder = (node) => {
    const defaultCard = getDefaultCardName(node);
    setRestoreCardName(defaultCard || '');
    setRestoreCameraTag('');
    setRestoreEpisode('');
    setOrphanModal({ type: 'reindex', node });
  };

  const executeOrphanAction = async (permanent = false) => {
    if (!orphanModal || !orphanModal.node) return;
    const { type, node } = orphanModal;
    const targetCard = restoreCardName.trim() || getDefaultCardName(node);
    setOrphanModal(null);

    try {
      if (type === 'quarantine') {
        const fileSizeLabel = node.size || '';
        setReingestHud({
          status: 'running',
          title: 'MOVING TO QUARANTINE...',
          detail: `${node.name}${fileSizeLabel ? ` (${fileSizeLabel})` : ''} — moving all associated assets to _quarantine/`,
          cardName: node.name
        });
        const res = await apiFetch('/api/project/quarantine_folder', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ dest_dir: destDir, folder_path: node.path })
        });
        const data = await res.json();
        if (res.ok) {
          setReingestHud({
            status: 'done',
            title: 'MOVED TO QUARANTINE',
            detail: `"${node.name}" and all associated files are now in _quarantine/`,
            cardName: node.name
          });
          setTimeout(() => setReingestHud(null), 3000);
          fetchProjectTree(destDir);
        } else {
          setReingestHud({
            status: 'error',
            title: 'QUARANTINE FAILED',
            detail: data.detail || 'Unknown error',
            cardName: node.name
          });
          setTimeout(() => setReingestHud(null), 5000);
        }
      } else if (type === 'restore') {
        setReingestHud({
          status: 'running',
          title: 'RE-INGESTING FROM QUARANTINE...',
          detail: `Moving media & generating fresh thumbnails for ${targetCard}`,
          cardName: targetCard
        });
        const res = await apiFetch('/api/project/restore_quarantine', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ 
            dest_dir: destDir, 
            folder_path: node.path,
            target_card_name: restoreCardName.trim() || undefined,
            camera: restoreCameraTag.trim() || undefined,
            episode: restoreEpisode.trim() || undefined
          })
        });
        const data = await res.json();
        if (res.ok) {
          setReingestHud({
            status: 'done',
            title: 'RE-INGEST COMPLETED!',
            detail: `${data.added_clips_count || data.updated_clips_count || 'Clips'} registered into Shoot List (${data.card_name || targetCard})`,
            cardName: data.card_name || targetCard
          });
          setTimeout(() => setReingestHud(null), 3500);
          loadMetadata(destDir);
          fetchProjectTree(destDir);
        } else {
          setReingestHud({
            status: 'error',
            title: 'RE-INGEST FAILED',
            detail: data.detail || 'Unknown error',
            cardName: targetCard
          });
          setTimeout(() => setReingestHud(null), 5000);
        }
      } else if (type === 'delete') {
        const fileSizeLabel = node.size || '';
        const actionLabel = permanent ? 'PERMANENTLY DELETING...' : 'MOVING TO TRASH...';
        setReingestHud({
          status: 'running',
          title: actionLabel,
          detail: `${node.name}${fileSizeLabel ? ` (${fileSizeLabel})` : ''} — removing all associated assets from disk`,
          cardName: node.name
        });
        const res = await apiFetch('/api/project/delete_folder', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ dest_dir: destDir, folder_path: node.path, permanent })
        });
        const data = await res.json();
        if (res.ok) {
          const doneLabel = permanent ? 'DELETED PERMANENTLY' : 'MOVED TO TRASH';
          setReingestHud({
            status: 'done',
            title: doneLabel,
            detail: `"${node.name}" and all associated files removed successfully`,
            cardName: node.name
          });
          setTimeout(() => setReingestHud(null), 3000);
          loadMetadata(destDir);
          fetchProjectTree(destDir);
        } else {
          setReingestHud({
            status: 'error',
            title: 'DELETE FAILED',
            detail: data.detail || 'Unknown error',
            cardName: node.name
          });
          setTimeout(() => setReingestHud(null), 5000);
        }
      } else if (type === 'reindex') {
        setReingestHud({
          status: 'running',
          title: 'RE-INGESTING ORPHAN TO SHOOT LIST...',
          detail: `Scanning files & generating frame thumbnails for ${targetCard}`,
          cardName: targetCard
        });
        const res = await apiFetch('/api/project/reindex_folder', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ 
            dest_dir: destDir, 
            folder_path: node.path,
            target_card_name: restoreCardName.trim() || undefined,
            camera: restoreCameraTag.trim() || undefined,
            episode: restoreEpisode.trim() || undefined
          })
        });
        const data = await res.json();
        if (res.ok) {
          setReingestHud({
            status: 'done',
            title: 'RE-INGEST COMPLETED!',
            detail: `${data.added_clips_count || data.updated_clips_count || 'Clips'} registered into Shoot List (${targetCard})`,
            cardName: targetCard
          });
          setTimeout(() => setReingestHud(null), 3500);
          loadMetadata(destDir);
          fetchProjectTree(destDir);
        } else {
          setReingestHud({
            status: 'error',
            title: 'RE-INGEST FAILED',
            detail: data.detail || 'Unknown error',
            cardName: targetCard
          });
          setTimeout(() => setReingestHud(null), 5000);
        }
      }
    } catch (err) {
      console.error(err);
      setReingestHud({
        status: 'error',
        title: 'RE-INGEST ERROR',
        detail: err.message || 'Network error',
        cardName: targetCard
      });
      setTimeout(() => setReingestHud(null), 5000);
    }
  };

  const handleRegenerateStills = async () => {
    if (!destDir) return;
    setReingestHud({
      status: 'running',
      title: 'SYNCING PROJECT STILLS...',
      detail: 'Checking & extracting missing frame thumbnails across project...',
      cardName: 'All Cards'
    });
    try {
      const res = await apiFetch('/api/project/regenerate_stills', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dest_dir: destDir, folder_path: destDir })
      });
      const data = await res.json();
      if (res.ok) {
        setReingestHud({
          status: 'done',
          title: 'STILLS SYNC COMPLETED!',
          detail: `Recovered ${data?.fixed_stills_count || 0} thumbnails and cleaned duplicates`,
          cardName: 'All Cards'
        });
        setTimeout(() => setReingestHud(null), 3500);
        loadMetadata(destDir);
        fetchProjectTree(destDir);
      } else {
        setReingestHud({
          status: 'error',
          title: 'SYNC STILLS FAILED',
          detail: data?.detail || 'Unknown error',
          cardName: 'All Cards'
        });
        setTimeout(() => setReingestHud(null), 5000);
      }
    } catch (e) {
      console.error(e);
      setReingestHud({
        status: 'error',
        title: 'SYNC STILLS ERROR',
        detail: e.message,
        cardName: 'All Cards'
      });
      setTimeout(() => setReingestHud(null), 5000);
    }
  };

  const [sidebarWidth, setSidebarWidth] = useState(() => {
    try {
      const stored = localStorage.getItem("sidebarWidth");
      return stored ? Math.min(480, Math.max(260, parseInt(stored, 10))) : 280;
    } catch {
      return 280;
    }
  });
  const [isResizingSidebar, setIsResizingSidebar] = useState(false);

  const startSidebarResize = (e) => {
    e.preventDefault();
    setIsResizingSidebar(true);
  };

  useEffect(() => {
    if (!isResizingSidebar) return;

    const handleMouseMove = (e) => {
      const newWidth = Math.min(480, Math.max(260, e.clientX));
      setSidebarWidth(newWidth);
    };

    const handleMouseUp = () => {
      setIsResizingSidebar(false);
      localStorage.setItem("sidebarWidth", sidebarWidth.toString());
    };

    document.addEventListener("mousemove", handleMouseMove);
    document.addEventListener("mouseup", handleMouseUp);
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";

    return () => {
      document.removeEventListener("mousemove", handleMouseMove);
      document.removeEventListener("mouseup", handleMouseUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
  }, [isResizingSidebar, sidebarWidth]);
  
  useEffect(() => {
    apiFetch('/api/trial-status')
      .then(res => res.json())
      .then(data => setTrialStatus(data))
      .catch(err => console.error("Failed to fetch trial status:", err))
      
    apiFetch('/api/get-system-user')
      .then(res => res.json())
      .then(data => setSystemLoaderName(data.username || "Unknown"))
      .catch(() => setSystemLoaderName("Unknown"))

    const handleStorageChange = () => {
      setOverrideLoaderName(localStorage.getItem("overrideLoaderName") || "")
    }
    window.addEventListener('storage', handleStorageChange)

    return () => {
      window.removeEventListener('storage', handleStorageChange)
    }
  }, [])
  
  
  const isGlobalBusy = Boolean(
    (progressState && (progressState.overall_status === 'running' || progressState.status === 'running')) ||
    (deliveryProgress !== null)
  );

  // Project type changes handled in transcode validation

  // Post-ingest countdown: auto-redirect to Shoot List after 2 seconds
  // Only triggers when on Ingest tab (tab 2) to avoid firing on Transcode/Preview completions
  useEffect(() => {
    const isCompleted = progressState && (
      progressState.overall_status === 'completed' || progressState.status === 'completed'
    );
    if (isCompleted && postIngestCountdown === null && activeTab === 2) {
      // Start countdown when ingest just completed (only on Ingest tab)
      setPostIngestCountdown(2);
    }
  }, [progressState]);

  useEffect(() => {
    if (postIngestCountdown === null) return;
    if (postIngestCountdown <= 0) {
      setPostIngestCountdown(null);
      setActiveTab(2); setWorkspaceSubTab('shoot_list'); // Go to Shoot List
      return;
    }
    const timer = setTimeout(() => {
      setPostIngestCountdown(prev => (prev !== null ? prev - 1 : null));
    }, 1000);
    return () => clearTimeout(timer);
  }, [postIngestCountdown]);


  const [projectRoot, setProjectRoot] = useState(localStorage.getItem("projectRoot") || "")
  const [dbClips, setDbClips] = useState([])
  const [dbSearchQuery, setDbSearchQuery] = useState("")
  const [searchProject, setSearchProject] = useState("")
  const [searchLocation, setSearchLocation] = useState("")
  const [searchScene, setSearchScene] = useState("")
  const [searchShot, setSearchShot] = useState("")
  const [searchTake, setSearchTake] = useState("")
  const [searchRating, setSearchRating] = useState("")
  const [searchCard, setSearchCard] = useState("")
  const [scanningDb, setScanningDb] = useState(false)
  const [thermalSafe, setThermalSafe] = useState(false)
  const [proxyStructure, setProxyStructure] = useState(localStorage.getItem("proxyStructure") || "by_card")
  const [playingClip, setPlayingClip] = useState(null)
  const [floatingPreviewClip, setFloatingPreviewClip] = useState(null) // macOS-style floating preview window
  const [colorInspectorClip, setColorInspectorClip] = useState(null)  // Quick CDL & Stop False Color Modal
  const [nativeQuickCdlActive, setNativeQuickCdlActive] = useState(false) // SpeedFlow Native Quick CDL Modal Scrim
  const [sessionLooks, setSessionLooks] = useState({})                 // CDL looks saved for this project
  const [stillsStructure, setStillsStructure] = useState(localStorage.getItem("stillsStructure") || "by_card")
  const [ingestType, setIngestType] = useState('camera') // 'camera' or 'sound'

  // Ensure 2nd monitor scopes window is closed when exiting Live Grade modality,
  // and clear thumbnail opening loading state once modal is active
  useEffect(() => {
    if (!colorInspectorClip) {
      try {
        appShell.close_scopes_external();
      } catch (_) {}
    } else {
      setOpeningLiveGradeClipId(null);
    }
  }, [colorInspectorClip]);

  // Safety auto-clear for thumbnail opening state
  useEffect(() => {
    if (openingLiveGradeClipId) {
      const timer = setTimeout(() => {
        setOpeningLiveGradeClipId(null);
      }, 6000);
      return () => clearTimeout(timer);
    }
  }, [openingLiveGradeClipId]);

  // Synchronize look updates when SpeedFlow Native Quick CDL commits changes
  useEffect(() => {
    if (!isTauri()) return;
    let unlisten;
    tauriListen('quick-cdl://committed', (event) => {
      console.log('[Native Quick CDL] Committed event received:', event.payload);
      const effectiveDir = destDir || (event.payload && event.payload.project_dir);
      if (effectiveDir) {
        loadMetadata(effectiveDir);
        apiFetch(`/api/color/looks?dest_dir=${encodeURIComponent(effectiveDir)}`)
          .then(r => r.json())
          .then(d => { if (d.looks) setSessionLooks(d.looks); })
          .catch(() => {});
      }
    }).then(u => { unlisten = u; });

    return () => {
      if (typeof unlisten === 'function') unlisten();
    };
  }, [destDir]);

  const isClipGraded = useCallback((clip, looks) => {
    if (!clip || !looks) return false;
    const look = looks[clip.id || clip.name] || looks[clip.id] || looks[clip.name] || (clip.name ? looks[clip.name.replace(/\.[^/.]+$/, '')] : null);
    if (!look) return false;
    const isNear = (v, target) => Math.abs((v ?? target) - target) < 0.001;
    const isDefaultArr = (arr, def) => !arr || (isNear(arr[0], def) && isNear(arr[1], def) && isNear(arr[2], def));

    if (!isNear(look.exposure, 0.0)) return true;
    if (!isNear(look.contrast, 1.0)) return true;
    if (!isNear(look.temperature, 0.0)) return true;
    if (!isNear(look.tint, 0.0)) return true;
    if (!isNear(look.highlights, 0.0)) return true;
    if (!isNear(look.shadows, 0.0)) return true;
    if (!isNear(look.saturation, 1.0)) return true;
    if (!isDefaultArr(look.slope, 1.0)) return true;
    if (!isDefaultArr(look.offset, 0.0)) return true;
    if (!isDefaultArr(look.power, 1.0)) return true;
    if (look.custom_lut_path || look.custom_lut_name) return true;
    return false;
  }, []);

  const [recentProjects, setRecentProjects] = useState(() => {
    try {
      const stored = localStorage.getItem("recentProjects")
      return stored ? JSON.parse(stored) : []
    } catch {
      return []
    }
  })

  const [skipExisting, setSkipExisting] = useState(true)
  const [selectedCards, setSelectedCards] = useState([])
  const [availableCards, setAvailableCards] = useState([])
  const [selectedClips, setSelectedClips] = useState([])
  const [showMoveMenu, setShowMoveMenu] = useState(false)
  const [stillsGenerated, setStillsGenerated] = useState(false)
  const [syncReport, setSyncReport] = useState(null)
  const [selectedPreviewCard, setSelectedPreviewCard] = useState("")
  const [selectedPreviewClip, setSelectedPreviewClip] = useState("")
  const [previewStillModalClip, setPreviewStillModalClip] = useState(null)
  const [deckLinkModalActive, setDeckLinkModalActive] = useState(false)
  const [deckLinkModalLoading, setDeckLinkModalLoading] = useState(false)
  const [previewStillSplitActive, setPreviewStillSplitActive] = useState(true)
  const [previewStillActiveViews, setPreviewStillActiveViews] = useState(['lut1', 'log'])
  const [previewStillSplitPos, setPreviewStillSplitPos] = useState(50)
  const [previewStillIsDragging, setPreviewStillIsDragging] = useState(false)
  const [previewStillFullscreen, setPreviewStillFullscreen] = useState(false)
  const [audioCards, setAudioCards] = useState([])  // Cards from ingested_audio/
  const [syncPairs, setSyncPairs] = useState([{ videoCard: '', audioCard: '' }])  // Card pairing config

  // Tag-based Auto Rename Config
  const [tagUsePrefix, setTagUsePrefix] = useState(localStorage.getItem('lf_tag_prefix') !== 'false')
  const [tagUseCard, setTagUseCard] = useState(localStorage.getItem('lf_tag_card') === 'true')
  const [tagUseEpisode, setTagUseEpisode] = useState(localStorage.getItem('lf_tag_ep') !== 'false')
  const [tagEpLabel, setTagEpLabel] = useState(localStorage.getItem('lf_tag_ep_lbl') || 'Eps-')
  const [tagUseScene, setTagUseScene] = useState(localStorage.getItem('lf_tag_sc') !== 'false')
  const [tagScLabel, setTagScLabel] = useState(localStorage.getItem('lf_tag_sc_lbl') || 'Sc-')
  const [tagUseShot, setTagUseShot] = useState(localStorage.getItem('lf_tag_sh') !== 'false')
  const [tagShLabel, setTagShLabel] = useState(localStorage.getItem('lf_tag_sh_lbl') || 'Sh-')
  const [tagUseTake, setTagUseTake] = useState(localStorage.getItem('lf_tag_tk') !== 'false')
  const [tagTkLabel, setTagTkLabel] = useState(localStorage.getItem('lf_tag_tk_lbl') || 'Tk-')
  const [tagUseCamera, setTagUseCamera] = useState(localStorage.getItem('lf_tag_cam') === 'true')
  const [tagCamLabel, setTagCamLabel] = useState(localStorage.getItem('lf_tag_cam_lbl') || 'Cam-')

  const defaultBlockOrder = ['prefix', 'card', 'metadata', 'basename']
  const [renameBlockOrder, setRenameBlockOrder] = useState(() => {
    try {
      const saved = localStorage.getItem('lf_tag_block_order')
      if (saved) {
        const parsed = JSON.parse(saved)
        if (Array.isArray(parsed) && parsed.includes('metadata') && parsed.includes('basename')) {
          ['prefix', 'card', 'metadata', 'basename'].forEach(k => {
            if (!parsed.includes(k)) parsed.push(k)
          })
          return parsed
        }
      }
    } catch (e) {}
    return defaultBlockOrder
  })

  const [draggedBlockIndex, setDraggedBlockIndex] = useState(null)

  const syncedClipsCount = useMemo(() => {
    return (clips || []).filter(c => Boolean(c.sync_audio_path || c.synced_audio_path || c.audio_path)).length;
  }, [clips]);

  const fetchStorageTelemetry = useCallback(async () => {
    if (!destDir) {
      setStorageTelemetry(null);
      return;
    }
    try {
      const res = await apiFetch(`/api/project/storage_telemetry?dest_dir=${encodeURIComponent(destDir)}`);
      if (res.ok) {
        const data = await res.json();
        setStorageTelemetry(data);
      }
    } catch (e) {
      console.warn("Storage telemetry error:", e);
    }
  }, [destDir]);

  useEffect(() => {
    fetchStorageTelemetry();
  }, [destDir, clips, activeTab, fetchStorageTelemetry]);

  const projectTelemetry = useMemo(() => {
    if (!clips || clips.length === 0) {
      return {
        totalCards: 0,
        totalClips: 0,
        totalDurationStr: "00:00:00",
        totalSizeStr: "0.0 GB",
        proxyReadyCount: 0,
        proxyPercent: 0,
        okTakesCount: 0,
        soundSyncCount: 0
      };
    }

    const parseBytes = (val) => {
      if (typeof val === 'number') return val;
      if (!val) return 0;
      const str = String(val).trim().toUpperCase();
      if (str.endsWith('TB')) return (parseFloat(str) || 0) * 1024 * 1024 * 1024 * 1024;
      if (str.endsWith('GB')) return (parseFloat(str) || 0) * 1024 * 1024 * 1024;
      if (str.endsWith('MB')) return (parseFloat(str) || 0) * 1024 * 1024;
      if (str.endsWith('KB')) return (parseFloat(str) || 0) * 1024;
      return parseFloat(str) || 0;
    };

    const uniqueCards = Array.from(new Set(clips.map(c => c.card).filter(Boolean)));
    const totalClips = clips.length;

    let totalSeconds = 0;
    let totalBytes = 0;
    let proxiesReady = 0;
    let okTakes = 0;
    let soundSync = 0;

    clips.forEach(c => {
      const dur = parseFloat(c.duration || c.duration_seconds) || 0;
      totalSeconds += dur;

      let sz = parseBytes(c.size_bytes) || parseBytes(c.size) || ((parseFloat(c.size_mb || c.file_size_mb) || 0) * 1024 * 1024);
      totalBytes += sz;

      if (c.proxy_path || c.proxy_path_symlink) {
        proxiesReady++;
      }

      if (c.rating === 'OK') {
        okTakes++;
      }

      if (c.audio_synced || c.synced_audio_path || c.sync_audio_path || c.audio_path) {
        soundSync++;
      }
    });

    const hours = Math.floor(totalSeconds / 3600);
    const minutes = Math.floor((totalSeconds % 3600) / 60);
    const seconds = Math.floor(totalSeconds % 60);
    const totalDurationStr = `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;

    let totalSizeStr = "0.0 GB";
    if (totalBytes >= 1024 * 1024 * 1024 * 1024) {
      totalSizeStr = `${(totalBytes / (1024 * 1024 * 1024 * 1024)).toFixed(2)} TB`;
    } else {
      totalSizeStr = `${(totalBytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
    }

    const proxyPercent = totalClips > 0 ? Math.round((proxiesReady / totalClips) * 100) : 0;

    return {
      totalCards: uniqueCards.length,
      totalClips,
      totalDurationStr,
      totalSizeStr,
      proxyReadyCount: proxiesReady,
      proxyPercent,
      okTakesCount: okTakes,
      soundSyncCount: soundSync
    };
  }, [clips]);

  useEffect(() => {
    if (!userExplicitEmbedSyncAudio) {
      if (isTranscodeStandalone && standaloneTranscodeSrc) {
        const found = (clips || []).find(c => c.ingested_path === standaloneTranscodeSrc || c.file_name === standaloneTranscodeSrc || c.clip_name === standaloneTranscodeSrc);
        const hasSync = Boolean(found?.sync_audio_path || found?.synced_audio_path || found?.audio_path);
        setEmbedSyncAudio(hasSync);
      } else if (selectedCards && selectedCards.length > 0) {
        const cardClips = (clips || []).filter(c => selectedCards.includes(c.card));
        const hasSync = cardClips.some(c => Boolean(c.sync_audio_path || c.synced_audio_path || c.audio_path));
        setEmbedSyncAudio(hasSync);
      } else {
        const hasSync = (clips || []).some(c => Boolean(c.sync_audio_path || c.synced_audio_path || c.audio_path));
        setEmbedSyncAudio(hasSync);
      }
    }
  }, [clips, selectedCards, isTranscodeStandalone, standaloneTranscodeSrc, userExplicitEmbedSyncAudio]);


  const handleDragStart = (e, index) => {
    setDraggedBlockIndex(index)
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', index)
  }

  const handleDragOver = (e, index) => {
    e.preventDefault()
    e.dataTransfer.dropEffect = 'move'
  }

  const handleDrop = (e, dropIndex) => {
    e.preventDefault()
    if (draggedBlockIndex === null || draggedBlockIndex === dropIndex) return
    const newOrder = [...renameBlockOrder]
    const [moved] = newOrder.splice(draggedBlockIndex, 1)
    newOrder.splice(dropIndex, 0, moved)
    setRenameBlockOrder(newOrder)
    setDraggedBlockIndex(null)
  }

  const moveRenameBlock = (index, direction) => {
    const newIndex = index + direction
    if (newIndex < 0 || newIndex >= renameBlockOrder.length) return
    const newOrder = [...renameBlockOrder]
    const [moved] = newOrder.splice(index, 1)
    newOrder.splice(newIndex, 0, moved)
    setRenameBlockOrder(newOrder)
  }

  const sanitizeFilename = (val, replacement = '-') => {
    if (!val) return '';
    return String(val)
      .replace(/[\\/*?:"<>|\x00-\x1f]/g, replacement)
      .replace(new RegExp(`\\${replacement}+`, 'g'), replacement)
      .trim();
  };

  const getActiveReportClips = () => {
    let list = clips || [];
    if (activeTab === 3 || showDeliveryModal) {
      if (reportPreviewType === 'daily') {
        if (dailyReportDate) {
          list = list.filter(c => {
            const sDate = c.shoot_date || (c.created_at ? c.created_at.split('T')[0] : '');
            return sDate === dailyReportDate;
          });
        }
        if (projectType === 'series' && dailyReportEpisode) {
          list = list.filter(c => String(c.episode) === String(dailyReportEpisode) || String(c.episode_folder) === `Episode_${dailyReportEpisode}`);
        }
        return list;
      } else if (reportPreviewType === 'editor') {
        if (projectType === 'series' && dailyReportEpisode) {
          list = list.filter(c => String(c.episode) === String(dailyReportEpisode) || String(c.episode_folder) === `Episode_${dailyReportEpisode}`);
        }
        if (reportSceneFilter) {
          list = list.filter(c => String(c.scene || '').trim().toLowerCase() === String(reportSceneFilter).trim().toLowerCase());
        }
        return list;
      } else {
        // global
        if (projectType === 'series' && dailyReportEpisode) {
          list = list.filter(c => String(c.episode) === String(dailyReportEpisode) || String(c.episode_folder) === `Episode_${dailyReportEpisode}`);
        }
        if (reportCardFilter) {
          list = list.filter(c => String(c.card || '').trim().toLowerCase() === String(reportCardFilter).trim().toLowerCase());
        }
        return list;
      }
    } else if (activeTab === 2) {
      if (selectedPreviewCard && selectedPreviewCard !== 'All') {
        const cFiltered = list.filter(c => c.card === selectedPreviewCard);
        if (cFiltered.length > 0) return cFiltered;
      } else if (selectedCards && selectedCards.length > 0) {
        const cFiltered = list.filter(c => selectedCards.includes(c.card));
        if (cFiltered.length > 0) return cFiltered;
      }
    }
    if (selectedPreviewCard && selectedPreviewCard !== 'All') {
      const cFiltered = list.filter(c => c.card === selectedPreviewCard);
      if (cFiltered.length > 0) return cFiltered;
    }
    return list;
  };

  const getActiveCardName = () => {
    const activeClips = getActiveReportClips();
    if (activeClips && activeClips.length > 0) {
      for (let i = 0; i < activeClips.length; i++) {
        if (activeClips[i].card) return activeClips[i].card;
      }
    }
    if (selectedPreviewCard && selectedPreviewCard !== 'All') return selectedPreviewCard;
    if (availableCards && availableCards.length > 0) return availableCards[0];
    return 'FX3-001';
  };

  useEffect(() => {
    const parts = [];
    renameBlockOrder.forEach(blockKey => {
      if (blockKey === 'prefix') {
        if (tagUsePrefix) parts.push('{prefix}');
      } else if (blockKey === 'card') {
        if (tagUseCard) parts.push('{card}');
      } else if (blockKey === 'basename') {
        parts.push('{basename}');
      } else if (blockKey === 'metadata') {
        if (tagUseEpisode && projectType === 'series') parts.push(`${sanitizeFilename(tagEpLabel)}{episode}`);
        if (tagUseScene) parts.push(`${sanitizeFilename(tagScLabel)}{scene}`);
        if (tagUseShot) parts.push(`${sanitizeFilename(tagShLabel)}{shot}`);
        if (tagUseTake) parts.push(`${sanitizeFilename(tagTkLabel)}{take}`);
        if (tagUseCamera) parts.push(`${sanitizeFilename(tagCamLabel)}{camera}`);
      }
    });
    const tmpl = parts.join('_') || '{basename}';
    localStorage.setItem('loaderflow_rename_template', tmpl);
    localStorage.setItem('lf_tag_prefix', tagUsePrefix);
    localStorage.setItem('lf_tag_card', tagUseCard);
    localStorage.setItem('lf_tag_ep', tagUseEpisode);
    localStorage.setItem('lf_tag_ep_lbl', tagEpLabel);
    localStorage.setItem('lf_tag_sc', tagUseScene);
    localStorage.setItem('lf_tag_sc_lbl', tagScLabel);
    localStorage.setItem('lf_tag_sh', tagUseShot);
    localStorage.setItem('lf_tag_sh_lbl', tagShLabel);
    localStorage.setItem('lf_tag_tk', tagUseTake);
    localStorage.setItem('lf_tag_tk_lbl', tagTkLabel);
    localStorage.setItem('lf_tag_cam', tagUseCamera);
    localStorage.setItem('lf_tag_cam_lbl', tagCamLabel);
    localStorage.setItem('lf_tag_block_order', JSON.stringify(renameBlockOrder));
  }, [renameBlockOrder, tagUsePrefix, tagUseCard, tagUseEpisode, tagEpLabel, tagUseScene, tagScLabel, tagUseShot, tagShLabel, tagUseTake, tagTkLabel, tagUseCamera, tagCamLabel, projectType])

  const getSampleProxyName = () => {
    const activeClips = getActiveReportClips();
    const sampleClip = (activeClips && activeClips[0]) || (clips && clips[0]) || null;

    const cardVal = sampleClip?.card || getActiveCardName();
    const rawName = sampleClip?.name ? sampleClip.name.replace(/\.[^/.]+$/, '') : 'A001_C001';
    const epVal = sampleClip?.episode || (dailyReportEpisode ? String(dailyReportEpisode) : '01');
    const scVal = sampleClip?.scene || '10';
    const shVal = sampleClip?.shot || 'A';
    const tkVal = sampleClip?.take || '1';
    const camVal = sampleClip?.camera || 'A';

    const prefixClean = sanitizeFilename(projectCode);
    let cardClean = sanitizeFilename(cardVal) || 'FX3-001';
    if (tagUsePrefix && prefixClean && cardClean.startsWith(`${prefixClean}_`)) {
      cardClean = cardClean.substring(prefixClean.length + 1);
    }

    const parts = [];
    renameBlockOrder.forEach(blockKey => {
      if (blockKey === 'prefix') {
        if (tagUsePrefix && prefixClean) parts.push(prefixClean);
      } else if (blockKey === 'card') {
        if (tagUseCard && cardClean) parts.push(cardClean);
      } else if (blockKey === 'basename') {
        parts.push(sanitizeFilename(rawName) || 'A001_C001');
      } else if (blockKey === 'metadata') {
        if (tagUseEpisode && projectType === 'series' && epVal) {
          parts.push(`${sanitizeFilename(tagEpLabel) || 'Eps-'}${epVal}`);
        }
        if (tagUseScene && scVal) {
          parts.push(`${sanitizeFilename(tagScLabel) || 'Sc-'}${scVal}`);
        }
        if (tagUseShot && shVal) {
          parts.push(`${sanitizeFilename(tagShLabel) || 'Sh-'}${shVal}`);
        }
        if (tagUseTake && tkVal) {
          parts.push(`${sanitizeFilename(tagTkLabel) || 'Tk-'}${tkVal}`);
        }
        if (tagUseCamera && camVal) {
          parts.push(`${sanitizeFilename(tagCamLabel) || 'Cam-'}${camVal}`);
        }
      }
    });

    return `${parts.join('_')}_Proxy.mov`;
  };

  const renderTagPatternBuilder = (isCompact = false) => {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '0.15rem' }}>
          <span style={{ fontSize: isCompact ? '0.72rem' : '0.75rem', color: 'var(--text-muted)', fontStyle: 'italic' }}>
            💡 Drag & drop or use arrow buttons ◀ ▶ to reorder proxy naming blocks:
          </span>
        </div>

        {/* Horizontal Drag-and-Drop Tags Sequence */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', flexWrap: 'wrap' }}>
          {renameBlockOrder.map((blockKey, idx) => {
            return (
              <React.Fragment key={blockKey}>
                {idx > 0 && <span style={{ color: '#64748b', fontWeight: 'bold', fontSize: '0.85rem' }}>_</span>}
                
                {/* Block 1: PREFIX */}
                {blockKey === 'prefix' && (
                  <div 
                    draggable
                    onDragStart={(e) => handleDragStart(e, idx)}
                    onDragOver={(e) => handleDragOver(e, idx)}
                    onDrop={(e) => handleDrop(e, idx)}
                    style={{ 
                      display: 'flex', alignItems: 'center', gap: '0.35rem', 
                      background: tagUsePrefix ? 'rgba(234,88,12,0.15)' : 'rgba(255,255,255,0.03)', 
                      border: tagUsePrefix ? '1px solid rgba(234,88,12,0.4)' : '1px solid #3f3f46', 
                      borderRadius: '6px', padding: isCompact ? '0.25rem 0.45rem' : '0.3rem 0.55rem',
                      cursor: 'grab', userSelect: 'none'
                    }}
                    title="Drag or use arrow buttons to move Prefix position"
                  >
                    <div style={{ display: 'flex', gap: '2px', marginRight: '2px' }}>
                      <button type="button" onClick={() => moveRenameBlock(idx, -1)} disabled={idx === 0} style={{ background: 'none', border: 'none', color: idx === 0 ? '#3f3f46' : '#9ca3af', cursor: idx === 0 ? 'default' : 'pointer', fontSize: '0.72rem', padding: 0 }}>◀</button>
                      <button type="button" onClick={() => moveRenameBlock(idx, 1)} disabled={idx === renameBlockOrder.length - 1} style={{ background: 'none', border: 'none', color: idx === renameBlockOrder.length - 1 ? '#3f3f46' : '#9ca3af', cursor: idx === renameBlockOrder.length - 1 ? 'default' : 'pointer', fontSize: '0.72rem', padding: 0 }}>▶</button>
                    </div>
                    <input type="checkbox" checked={tagUsePrefix} onChange={e => setTagUsePrefix(e.target.checked)} style={{ cursor: 'pointer', accentColor: 'var(--accent)' }} />
                    <span style={{ fontSize: isCompact ? '0.75rem' : '0.78rem', color: 'var(--text-muted)', fontWeight: 600 }}>Prefix:</span>
                    <span style={{ fontSize: isCompact ? '0.78rem' : '0.82rem', color: tagUsePrefix ? 'var(--accent)' : 'var(--text-muted)', fontWeight: 'bold', fontFamily: 'monospace' }}>{projectCode || 'PROJECT'}</span>
                  </div>
                )}

                {/* Block 2: CARD */}
                {blockKey === 'card' && (
                  <div 
                    draggable
                    onDragStart={(e) => handleDragStart(e, idx)}
                    onDragOver={(e) => handleDragOver(e, idx)}
                    onDrop={(e) => handleDrop(e, idx)}
                    style={{ 
                      display: 'flex', alignItems: 'center', gap: '0.35rem', 
                      background: tagUseCard ? 'rgba(234,88,12,0.15)' : 'rgba(255,255,255,0.03)', 
                      border: tagUseCard ? '1px solid rgba(234,88,12,0.4)' : '1px solid #3f3f46', 
                      borderRadius: '6px', padding: isCompact ? '0.25rem 0.45rem' : '0.3rem 0.55rem',
                      cursor: 'grab', userSelect: 'none'
                    }} 
                    title="Drag or use arrow buttons to move Card position"
                  >
                    <div style={{ display: 'flex', gap: '2px', marginRight: '2px' }}>
                      <button type="button" onClick={() => moveRenameBlock(idx, -1)} disabled={idx === 0} style={{ background: 'none', border: 'none', color: idx === 0 ? '#3f3f46' : '#9ca3af', cursor: idx === 0 ? 'default' : 'pointer', fontSize: '0.72rem', padding: 0 }}>◀</button>
                      <button type="button" onClick={() => moveRenameBlock(idx, 1)} disabled={idx === renameBlockOrder.length - 1} style={{ background: 'none', border: 'none', color: idx === renameBlockOrder.length - 1 ? '#3f3f46' : '#9ca3af', cursor: idx === renameBlockOrder.length - 1 ? 'default' : 'pointer', fontSize: '0.72rem', padding: 0 }}>▶</button>
                    </div>
                    <input type="checkbox" checked={tagUseCard} onChange={e => setTagUseCard(e.target.checked)} style={{ cursor: 'pointer', accentColor: 'var(--accent)' }} />
                    <span style={{ fontSize: isCompact ? '0.75rem' : '0.78rem', color: 'var(--text-muted)', fontWeight: 600 }}>Card:</span>
                    <span style={{ fontSize: isCompact ? '0.78rem' : '0.82rem', color: tagUseCard ? 'var(--accent)' : 'var(--text-muted)', fontWeight: 'bold', fontFamily: 'monospace' }}>
                      {getActiveCardName()}
                    </span>
                  </div>
                )}

                {/* Block 3: BASENAME (ORIGINAL CLIP NAME) */}
                {blockKey === 'basename' && (
                  <div 
                    draggable
                    onDragStart={(e) => handleDragStart(e, idx)}
                    onDragOver={(e) => handleDragOver(e, idx)}
                    onDrop={(e) => handleDrop(e, idx)}
                    style={{ 
                      display: 'flex', alignItems: 'center', gap: '0.35rem', 
                      background: 'rgba(56,189,248,0.12)', 
                      border: '1px solid rgba(56,189,248,0.35)', 
                      borderRadius: '6px', padding: isCompact ? '0.25rem 0.5rem' : '0.3rem 0.65rem',
                      cursor: 'grab', userSelect: 'none'
                    }}
                    title="Drag or use arrow buttons to move Original Clip Name position"
                  >
                    <div style={{ display: 'flex', gap: '2px', marginRight: '2px' }}>
                      <button type="button" onClick={() => moveRenameBlock(idx, -1)} disabled={idx === 0} style={{ background: 'none', border: 'none', color: idx === 0 ? '#3f3f46' : '#38bdf8', cursor: idx === 0 ? 'default' : 'pointer', fontSize: '0.72rem', padding: 0 }}>◀</button>
                      <button type="button" onClick={() => moveRenameBlock(idx, 1)} disabled={idx === renameBlockOrder.length - 1} style={{ background: 'none', border: 'none', color: idx === renameBlockOrder.length - 1 ? '#3f3f46' : '#38bdf8', cursor: idx === renameBlockOrder.length - 1 ? 'default' : 'pointer', fontSize: '0.72rem', padding: 0 }}>▶</button>
                    </div>
                    <span style={{ fontSize: isCompact ? '0.75rem' : '0.78rem', color: '#38bdf8', fontWeight: 'bold', fontFamily: 'monospace' }}>[ Original Clip Name ]</span>
                  </div>
                )}

                {/* Block 4: METADATA BUNDLE (Episode - Scene - Shot - Take - Camera) */}
                {blockKey === 'metadata' && (
                  <div 
                    draggable
                    onDragStart={(e) => handleDragStart(e, idx)}
                    onDragOver={(e) => handleDragOver(e, idx)}
                    onDrop={(e) => handleDrop(e, idx)}
                    style={{ 
                      display: 'flex', alignItems: 'center', gap: '0.35rem', 
                      background: 'rgba(24, 24, 27, 0.85)', 
                      border: '1px solid rgba(234, 88, 12, 0.35)', 
                      borderRadius: '6px', padding: isCompact ? '0.2rem 0.45rem' : '0.25rem 0.55rem',
                      cursor: 'grab', userSelect: 'none'
                    }}
                    title="Drag or use arrow buttons to move Metadata Pack position"
                  >
                    <div style={{ display: 'flex', gap: '2px', marginRight: '2px' }}>
                      <button type="button" onClick={() => moveRenameBlock(idx, -1)} disabled={idx === 0} style={{ background: 'none', border: 'none', color: idx === 0 ? '#3f3f46' : '#9ca3af', cursor: idx === 0 ? 'default' : 'pointer', fontSize: '0.72rem', padding: 0 }}>◀</button>
                      <button type="button" onClick={() => moveRenameBlock(idx, 1)} disabled={idx === renameBlockOrder.length - 1} style={{ background: 'none', border: 'none', color: idx === renameBlockOrder.length - 1 ? '#3f3f46' : '#9ca3af', cursor: idx === renameBlockOrder.length - 1 ? 'default' : 'pointer', fontSize: '0.72rem', padding: 0 }}>▶</button>
                    </div>

                    {/* Episode (Series only) */}
                    {projectType === 'series' && (
                      <>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.25rem' }}>
                          <input type="checkbox" checked={tagUseEpisode} onChange={e => setTagUseEpisode(e.target.checked)} style={{ cursor: 'pointer', accentColor: '#04d361' }} />
                          <span style={{ fontSize: isCompact ? '0.72rem' : '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>Episode:</span>
                          <input
                            type="text"
                            value={tagEpLabel}
                            onChange={e => setTagEpLabel(e.target.value)}
                            placeholder="Eps-"
                            style={{ width: '42px', padding: '0.1rem 0.25rem', fontSize: '0.78rem', background: '#09090b', border: '1px solid #3f3f46', color: '#04d361', borderRadius: '3px', fontFamily: 'monospace', fontWeight: 'bold' }}
                          />
                          <span style={{ fontSize: '0.72rem', color: '#64748b', fontFamily: 'monospace' }}>01</span>
                        </div>
                        <span style={{ color: '#52525b', fontWeight: 'bold' }}>_</span>
                      </>
                    )}

                    {/* Scene */}
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.25rem' }}>
                      <input type="checkbox" checked={tagUseScene} onChange={e => setTagUseScene(e.target.checked)} style={{ cursor: 'pointer', accentColor: 'var(--accent)' }} />
                      <span style={{ fontSize: isCompact ? '0.72rem' : '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>Scene:</span>
                      <input
                        type="text"
                        value={tagScLabel}
                        onChange={e => setTagScLabel(e.target.value)}
                        placeholder="Sc-"
                        style={{ width: '38px', padding: '0.1rem 0.25rem', fontSize: '0.78rem', background: '#09090b', border: '1px solid #3f3f46', color: '#fba84a', borderRadius: '3px', fontFamily: 'monospace', fontWeight: 'bold' }}
                      />
                      <span style={{ fontSize: '0.72rem', color: '#64748b', fontFamily: 'monospace' }}>10</span>
                    </div>

                    <span style={{ color: '#52525b', fontWeight: 'bold' }}>_</span>

                    {/* Shot */}
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.25rem' }}>
                      <input type="checkbox" checked={tagUseShot} onChange={e => setTagUseShot(e.target.checked)} style={{ cursor: 'pointer', accentColor: 'var(--accent)' }} />
                      <span style={{ fontSize: isCompact ? '0.72rem' : '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>Shot:</span>
                      <input
                        type="text"
                        value={tagShLabel}
                        onChange={e => setTagShLabel(e.target.value)}
                        placeholder="Sh-"
                        style={{ width: '38px', padding: '0.1rem 0.25rem', fontSize: '0.78rem', background: '#09090b', border: '1px solid #3f3f46', color: '#fba84a', borderRadius: '3px', fontFamily: 'monospace', fontWeight: 'bold' }}
                      />
                      <span style={{ fontSize: '0.72rem', color: '#64748b', fontFamily: 'monospace' }}>A</span>
                    </div>

                    <span style={{ color: '#52525b', fontWeight: 'bold' }}>_</span>

                    {/* Take */}
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.25rem' }}>
                      <input type="checkbox" checked={tagUseTake} onChange={e => setTagUseTake(e.target.checked)} style={{ cursor: 'pointer', accentColor: 'var(--accent)' }} />
                      <span style={{ fontSize: isCompact ? '0.72rem' : '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>Take:</span>
                      <input
                        type="text"
                        value={tagTkLabel}
                        onChange={e => setTagTkLabel(e.target.value)}
                        placeholder="Tk-"
                        style={{ width: '38px', padding: '0.1rem 0.25rem', fontSize: '0.78rem', background: '#09090b', border: '1px solid #3f3f46', color: '#fba84a', borderRadius: '3px', fontFamily: 'monospace', fontWeight: 'bold' }}
                      />
                      <span style={{ fontSize: '0.72rem', color: '#64748b', fontFamily: 'monospace' }}>1</span>
                    </div>

                    <span style={{ color: '#52525b', fontWeight: 'bold' }}>_</span>

                    {/* Camera */}
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.25rem' }}>
                      <input type="checkbox" checked={tagUseCamera} onChange={e => setTagUseCamera(e.target.checked)} style={{ cursor: 'pointer', accentColor: 'var(--accent)' }} />
                      <span style={{ fontSize: isCompact ? '0.72rem' : '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>Cam:</span>
                      <input
                        type="text"
                        value={tagCamLabel}
                        onChange={e => setTagCamLabel(e.target.value)}
                        placeholder="Cam-"
                        style={{ width: '42px', padding: '0.1rem 0.25rem', fontSize: '0.78rem', background: '#09090b', border: '1px solid #3f3f46', color: '#38bdf8', borderRadius: '3px', fontFamily: 'monospace', fontWeight: 'bold' }}
                      />
                      <span style={{ fontSize: '0.72rem', color: '#64748b', fontFamily: 'monospace' }}>A</span>
                    </div>

                  </div>
                )}

              </React.Fragment>
            );
          })}
        </div>

        {/* Live Output Preview Bar */}
        <div style={{
          marginTop: '0.35rem',
          padding: '0.45rem 0.75rem',
          background: 'rgba(15, 23, 42, 0.75)',
          border: '1px solid rgba(255, 255, 255, 0.08)',
          borderRadius: '6px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '0.5rem'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
            <span style={{ fontSize: isCompact ? '0.72rem' : '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>🏷️ Live Example:</span>
            <code style={{ fontSize: isCompact ? '0.78rem' : '0.82rem', color: '#38bdf8', fontFamily: 'monospace', fontWeight: 'bold', background: '#09090b', padding: '2px 8px', borderRadius: '4px', border: '1px solid #1e3a5f' }}>
              {getSampleProxyName()}
            </code>
          </div>
          <span style={{ fontSize: isCompact ? '0.68rem' : '0.72rem', color: 'var(--text-muted)', fontStyle: 'italic' }}>
            *Automatically formatted without trailing hyphens
          </span>
        </div>
      </div>
    );
  };

  useEffect(() => {
    const cards = new Set()
    clips.forEach(c => {
      let card = c.card;
      if (!card) {
        const parts = (c.ingested_path || "").replace(/\\/g, "/").split("/");
        for (let i = 0; i < parts.length; i++) {
          if ((parts[i] === "ingested_raw" || parts[i] === "ingested_audio") && i + 1 < parts.length) {
            card = parts[i + 1];
            break;
          }
        }
      }
      if (!card || card === "PRIVATE") card = "Unknown_Card";
      if (card) cards.add(card)
    })
    const cardsArr = Array.from(cards).sort()
    setAvailableCards(cardsArr)
    
    if (cardsArr.length > 0 && !cardsArr.includes(selectedPreviewCard)) {
      setSelectedPreviewCard(cardsArr[0])
    }
    
    // Select all cards by default when a new directory is loaded
    setSelectedCards(cardsArr)
  }, [clips])

  const addToRecentProjects = (dir, title) => {
    setRecentProjects(prev => {
      const existing = prev.filter(p => p.dir !== dir)
      const updated = [{ dir, title, date: new Date().toISOString() }, ...existing].slice(0, 5)
      localStorage.setItem("recentProjects", JSON.stringify(updated))
      return updated
    })
  }

  const removeFromRecentProjects = (dir) => {
    setRecentProjects(prev => {
      const updated = prev.filter(p => p.dir !== dir)
      localStorage.setItem("recentProjects", JSON.stringify(updated))
      return updated
    })
  }

  useEffect(() => {
    const sequence = [
      { t: 500, msg: 'Loading UI components...' },
      { t: 1500, msg: 'Scanning FFmpeg engine...' },
      { t: 2500, msg: 'Verifying DaVinci Resolve APIs...' },
      { t: 3500, msg: 'Ready.' }
    ]
    const timeouts = sequence.map(({ t, msg }) => setTimeout(() => setSplashText(msg), t))
    const flyTimer = setTimeout(() => setSplashState('flying'), 4000)
    const goneTimer = setTimeout(() => setSplashState('gone'), 4850)
    
    return () => {
      timeouts.forEach(clearTimeout)
      clearTimeout(flyTimer)
      clearTimeout(goneTimer)
    }
  }, [])

  useEffect(() => {
    localStorage.setItem("srcDir", srcDir)
    localStorage.setItem("srcDir2", srcDir2)
    localStorage.setItem("destDir", destDir)
    localStorage.setItem("projectTitle", projectTitle)
    localStorage.setItem("projectPrefix", projectPrefix)
    localStorage.setItem("projectType", projectType)
    localStorage.setItem("episode", episode)
    localStorage.setItem("director", director)
    localStorage.setItem("dop", dop)
    localStorage.setItem("phStudio", phStudio)
    localStorage.setItem("editor", editor)
    localStorage.setItem("location", location)
    localStorage.setItem("projectRoot", projectRoot)
    localStorage.setItem("projectCode", projectCode)
    localStorage.setItem("ingestType", ingestType)
    localStorage.setItem("proxyStructure", proxyStructure)
    localStorage.setItem("stillsStructure", stillsStructure)
    localStorage.setItem("additionalDestDirs", JSON.stringify(additionalDestDirs))
    localStorage.setItem("cardBackupDirs", JSON.stringify(cardBackupDirs))
  }, [srcDir, destDir, projectTitle, projectPrefix, director, dop, phStudio, editor, location, projectRoot, projectType, episode, projectCode, ingestType, proxyStructure, stillsStructure, additionalDestDirs, cardBackupDirs])

  // Fetch hardware bus topology info for selected drives
  useEffect(() => {
    if (srcDir) fetchDriveBusInfo(srcDir)
    if (srcDir2) fetchDriveBusInfo(srcDir2)
    if (destDir) fetchDriveBusInfo(destDir)
    if (Array.isArray(additionalDestDirs)) {
      additionalDestDirs.forEach(d => { if (d) fetchDriveBusInfo(d) })
    }
    if (Array.isArray(cardBackupDirs)) {
      cardBackupDirs.forEach(d => { if (d) fetchDriveBusInfo(d) })
    }
  }, [srcDir, srcDir2, destDir, additionalDestDirs, cardBackupDirs])

  const fetchLuts = async (showSpin = false) => {
    if (showSpin) setIsLutRefreshing(true);
    try {
      const res = await apiFetch("/api/luts");
      if (res.ok) {
        const data = await res.json();
        setAvailableLuts(data.luts || []);
        if (data.path) setLutLibraryPath(data.path);
      }
    } catch (err) {
      console.error("Failed to fetch LUTs", err);
    } finally {
      if (showSpin) setTimeout(() => setIsLutRefreshing(false), 500);
    }
  };

  const handleOpenLutFolder = async () => {
    try {
      await apiFetch("/api/luts/open_folder", { method: "POST" });
      setTimeout(() => fetchLuts(true), 1500);
    } catch (err) {
      console.error("Failed to open LUT folder", err);
    }
  };

  // Load initial metadata if destDir exists in localStorage on startup & setup auto-refresh listeners
  useEffect(() => {
    if (destDir) {
      loadMetadata(destDir);
    }
    
    // Fetch available LUTs immediately
    fetchLuts();

    // Auto-refresh LUT list whenever window receives focus or becomes visible
    const onWindowFocus = () => {
      fetchLuts();
    };
    window.addEventListener('focus', onWindowFocus);
    document.addEventListener('visibilitychange', onWindowFocus);

    // Fetch license status
    apiFetch("/api/license/status")
      .then(res => res.json())
      .then(data => {
        setLicenseStatus(data)
        if (!data.is_licensed) {
          setTrialStatus({ days_remaining: data.days_left, expired: data.trial_expired })
        } else {
          setTrialStatus({ days_remaining: 0, expired: false })
        }
      })
      .catch(err => console.error("Failed to fetch license status", err))
    // Fetch system edition (Pro vs Core)
    apiFetch("/api/system/edition")
      .then(res => res.json())
      .then(data => {
        if (data && typeof data === 'object') {
          const isStudio = data.edition === 'STUDIO' || Boolean(data.is_studio);
          setSystemEdition({
            edition: isStudio ? 'STUDIO' : 'PRO',
            version: data.version || '1.2.0',
            tagline: isStudio ? 'Flagship Production & DIT Suite' : 'Professional DIT & Ingest Suite',
            is_studio: isStudio
          });
          setObserverAvailable(Boolean(data.observer));
        }
      })
      .catch(() => {})

    return () => {
      window.removeEventListener('focus', onWindowFocus);
      document.removeEventListener('visibilitychange', onWindowFocus);
    };
  }, [])

  // Auto-refresh LUTs whenever user switches to transcode tab
  useEffect(() => {
    if (activeTab === 'transcode') {
      fetchLuts();
    }
  }, [activeTab])

  // Auto-select LUT based on camera brand of selected card
  useEffect(() => {
    if (!lutDir && availableLuts.length > 0 && selectedPreviewCard) {
      const cardClips = clips.filter(c => c.card === selectedPreviewCard || (!c.card && (c.ingested_path||"").includes(`/${selectedPreviewCard}/`)));
      const brand = cardClips.length > 0 ? cardClips[0].camera_brand : null;
      if (brand) {
        const brandUpper = brand.toUpperCase();
        const matchingLut = availableLuts.find(l => {
          if (l.brand) {
            return l.brand.toUpperCase() === brandUpper || brandUpper.includes(l.brand.toUpperCase());
          }
          return false;
        });
        if (matchingLut) {
          setLutDir(matchingLut.path);
        }
      }
    }
  }, [selectedPreviewCard, availableLuts, clips, lutDir])

  // Check if SDKs are missing on startup and prompt user
  useEffect(() => {
    const checkSDKs = async () => {
      try {
        const res = await apiFetch("/api/engines")
        const data = await res.json()
        const missing = Object.values(data).some(engine => !engine.installed)
        if (missing) {
          // Wait for splash screen to finish before showing modal
          setTimeout(() => {
            setSettingsOpen(true)
          }, 5000)
        }
      } catch (err) {
        console.error("Failed to check engines:", err)
      }
    }
    checkSDKs()
  }, [])

  const ws = useRef(null)

  // Use refs to avoid stale closures in websocket handlers
  const destDirRef = useRef(destDir)
  useEffect(() => {
    destDirRef.current = destDir
  }, [destDir])
  
  const jobIdRef = useRef(jobId)
  useEffect(() => {
    jobIdRef.current = jobId
  }, [jobId])

  // Setup WebSocket for progress updates
  useEffect(() => {
    ws.current = new WebSocket('ws://127.0.0.1:8000/ws/progress')
    
    ws.current.onopen = () => {
      if (jobIdRef.current) {
        ws.current.send(JSON.stringify({ job_id: jobIdRef.current }))
      }
    }
    
    ws.current.onmessage = (event) => {
      const data = JSON.parse(event.data)
      setProgressState(data)
      if (data.overall_status === 'completed' || data.overall_status === 'error' || data.status === 'completed' || data.status === 'error' || data.status === 'success') {
        if (data.overall_status === 'completed' || data.status === 'completed' || data.status === 'success') {
           // Avoid race condition with destDirRef by checking backend's destinations
           const dests = data.destinations ? Object.keys(data.destinations) : []
           const targetDir = dests.length > 0 ? dests[0] : destDirRef.current
           loadMetadata(targetDir)
           if (data.description === "Stills Preview Extracted!") {
              setActiveTab(3) // Go to Report & Gallery tab
              setReportPreviewType('gallery')
           }
           if (jobIdRef.current && jobIdRef.current.startsWith('sync_') && data.result) {
             setSyncReport(data.result)
           }
        }
      }
    }
    
    return () => {
      if (ws.current) ws.current.close()
    }
  }, []) // Empty deps: only create connection once on mount

  // Subscribe to job_id changes
  useEffect(() => {
    if (jobId && ws.current && ws.current.readyState === WebSocket.OPEN) {
      ws.current.send(JSON.stringify({ job_id: jobId }))
    }
  }, [jobId])

  useEffect(() => {
    let titleStr = 'LoaderFlow';
    if (projectTitle) {
      titleStr = `LoaderFlow - ${projectTitle}${episode ? ` Eps ${episode}` : ''}`;
    }
    document.title = titleStr;
    
    const updateTitle = () => {
      appShell.set_title(titleStr);
    };
    
    updateTitle();
  }, [projectTitle, episode]);

  // Keyboard-First navigation for Still Preview Modal (Arrows, 1, 2, 3, S, F, Esc)
  useEffect(() => {
    if (!previewStillModalClip) return;

    const handleKeyDown = (e) => {
      if (['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement?.tagName)) return;

      const { lut1: lut1Src, log: logSrc, lut2: lut2Src } = resolveClipStills(previewStillModalClip);
      const hasLut1 = !!lut1Src;
      const hasLog = !!logSrc;
      const hasLut2 = !!lut2Src;
      const availableKeys = [hasLut1 ? 'lut1' : null, hasLog ? 'log' : null, hasLut2 ? 'lut2' : null].filter(Boolean);

      const clipsList = clips || [];
      const idx = clipsList.findIndex(c => c.name === previewStillModalClip.name);

      if (e.key === 'Escape') {
        e.preventDefault();
        setPreviewStillModalClip(null);
      } else if (e.key === 'ArrowLeft' || e.key === 'a' || e.key === 'A' || e.key === '[') {
        e.preventDefault();
        if (idx > 0) {
          setPreviewStillModalClip(clipsList[idx - 1]);
        } else if (idx === 0 && clipsList.length > 1) {
          setPreviewStillModalClip(clipsList[clipsList.length - 1]);
        }
      } else if (e.key === 'ArrowRight' || e.key === 'd' || e.key === 'D' || e.key === ']') {
        e.preventDefault();
        if (idx !== -1 && idx < clipsList.length - 1) {
          setPreviewStillModalClip(clipsList[idx + 1]);
        } else if (idx === clipsList.length - 1 && clipsList.length > 1) {
          setPreviewStillModalClip(clipsList[0]);
        }
      } else if (e.key === ' ' || e.key === 'Enter') {
        if (systemEdition?.is_studio && (previewStillModalClip.proxy_path || previewStillModalClip.proxy_path_symlink)) {
          e.preventDefault();
          const targetClip = previewStillModalClip;
          setPreviewStillModalClip(null);
          handleLiveGradeClick(targetClip);
        }
      } else if (e.key === '1' && hasLut1) {
        e.preventDefault();
        if (previewStillSplitActive) {
          setPreviewStillActiveViews(prev => prev.includes('lut1') ? prev : [...prev.slice(1), 'lut1']);
        } else {
          setPreviewStillActiveViews(['lut1']);
        }
      } else if (e.key === '2' && hasLog) {
        e.preventDefault();
        if (previewStillSplitActive) {
          setPreviewStillActiveViews(prev => prev.includes('log') ? prev : [...prev.slice(1), 'log']);
        } else {
          setPreviewStillActiveViews(['log']);
        }
      } else if (e.key === '3' && hasLut2) {
        e.preventDefault();
        if (previewStillSplitActive) {
          setPreviewStillActiveViews(prev => prev.includes('lut2') ? prev : [...prev.slice(1), 'lut2']);
        } else {
          setPreviewStillActiveViews(['lut2']);
        }
      } else if (e.key === 's' || e.key === 'S' || e.key === 'c' || e.key === 'C') {
        if (availableKeys.length >= 2) {
          e.preventDefault();
          setPreviewStillSplitActive(prev => !prev);
        }
      } else if (e.key === 'f' || e.key === 'F') {
        e.preventDefault();
        setPreviewStillFullscreen(prev => !prev);
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [previewStillModalClip, clips, previewStillSplitActive]);

  // ─── Global Keyboard-First Shortcut: Live Grade Toggle (Alt+L or Cmd/Ctrl+G) ───
  useEffect(() => {
    const handleGlobalLiveGradeKey = (e) => {
      if (['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement?.tagName)) return;
      if (document.activeElement?.isContentEditable) return;

      const isMac = navigator.platform.toUpperCase().indexOf('MAC') >= 0;
      const isCmdOrCtrl = isMac ? e.metaKey : e.ctrlKey;
      const isAltL = e.altKey && (e.key === 'l' || e.key === 'L' || e.code === 'KeyL');
      const isGradeShortcut = (isCmdOrCtrl && (e.key === 'g' || e.key === 'G')) || isAltL;

      if (isGradeShortcut) {
        e.preventDefault();
        if (colorInspectorClip) {
          setColorInspectorClip(null);
        } else if (systemEdition?.is_studio) {
          const targetClip = (clips && clips.length > 0) ? clips[0] : null;
          if (targetClip) {
            setColorInspectorClip(targetClip);
          } else {
            setColorInspectorClip({
              id: 'live_feed',
              name: 'LIVE CAMERA FEED',
              is_live_feed: true,
              camera_brand: 'LIVE',
              camera_model: 'SDI / USB IN',
              card: 'LIVE',
              scene: '1',
              shot: '1',
              take: '1',
              fps: 25.0,
              duration_seconds: 0
            });
          }
        }
      }
    };

    window.addEventListener('keydown', handleGlobalLiveGradeKey);
    return () => window.removeEventListener('keydown', handleGlobalLiveGradeKey);
  }, [colorInspectorClip, clips, systemEdition]);

  const handleCreateNewProject = () => {
    setNewProjectType('movie');
    setNewProjectTitle('');
    setNewProjectEpisode('');
    setNewProjectBaseDir('');
    setIsMovingClips(false);
    setShowNewProjectModal(true);
  };

  const openPicker = async (target) => {
    if (target.startsWith('lut') || target === 'standalone_lut') {
      try {
        const res = await apiFetch("/api/settings/pick_lut_file", { method: 'POST' });
        const data = await res.json();
        if (data.path) {
          if (target === 'lut') setLutDir(data.path);
          if (target === 'lut2') setLut2Dir(data.path);
          if (target === 'standalone_lut') setStandaloneLut(data.path);
          if (target.startsWith('lut_card_')) {
            const cardName = target.replace('lut_card_', '');
            handleCardLutChange(cardName, 'path', data.path);
          }
        }
      } catch (e) {
        console.error("Native LUT picker failed", e);
      }
      return;
    }

    setPickerTarget(target)
    setPickerOpen(true)
  }

  const handlePickerSelect = async (path) => {
    if (pickerTarget === 'src') setSrcDir(path)
    if (pickerTarget === 'src2') setSrcDir2(path)
    if (pickerTarget === 'dest') {
      setDestDir(path);
      if (!projectTitle || projectTitle.trim() === '') {
        const defaultTitle = path.split(/[/\\]/).filter(Boolean).pop() || '';
        if (defaultTitle) {
          setProjectTitle(defaultTitle);
        }
      }
    }
    if (pickerTarget === 'standalone_transcode') setStandaloneTranscodeSrc(path);
    if (pickerTarget === 'standalone_lut') setStandaloneLut(path);
    if (pickerTarget === 'open_project') {
      try {
        let data = null;
        try {
          const tauriResult = await tauriInvoke('scan_root', { targetDir: path });
          if (tauriResult && Array.isArray(tauriResult.projects)) {
            data = tauriResult;
          }
        } catch (tErr) {
          console.warn('[scan_root] Native scan_root invoke error, trying HTTP fallback:', tErr);
        }

        if (!data) {
          const res = await apiFetch("/api/project/scan_root", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ target_dir: path })
          });
          data = await res.json();
        }

        if (data && data.projects && data.projects.length > 0) {
          if (data.projects.length === 1) {
            const proj = data.projects[0];
            setDestDir(proj.path || proj.dir);
            setReportsAvailable(false);
            loadMetadata(proj.path || proj.dir);
          } else {
            setScannedProjects(data.projects);
            setProjectSelectionOpen(true);
          }
        } else {
          // Direct fallback: if user selected a project directory directly, try loading metadata directly
          const directCheck = await apiFetch(`/api/metadata?dest_dir=${encodeURIComponent(path)}`);
          if (directCheck.ok) {
            const directData = await directCheck.json();
            if (directData && (directData.project_metadata || (directData.clips && directData.clips.length > 0))) {
              setDestDir(path);
              setReportsAvailable(false);
              loadMetadata(path);
              return;
            }
          }
          await showAlert("No LoaderFlow project (metadata.json) found in this folder or its subdirectories.");
        }
      } catch (e) {
        console.error('[scan_root] Error scanning folder:', e);
        await showAlert(`Error scanning folder: ${e.message || e}`);
      }
    }
    if (pickerTarget.startsWith('add_dest_')) {
      const idx = parseInt(pickerTarget.split('_')[2], 10);
      setAdditionalDestDirs(prev => {
        const arr = [...prev]; arr[idx] = path; return arr;
      })
    }
    if (pickerTarget.startsWith('add_card_dest_')) {
      const idx = parseInt(pickerTarget.split('_')[3], 10);
      setCardBackupDirs(prev => {
        const arr = [...prev]; arr[idx] = path; return arr;
      })
    }
    if (pickerTarget === 'lut') setLutDir(path)
    if (pickerTarget === 'lut2') setLut2Dir(path)
    if (pickerTarget.startsWith('lut_card_')) {
      const cardName = pickerTarget.replace('lut_card_', '');
      handleCardLutChange(cardName, 'path', path);
    }
    if (pickerTarget === 'root') setProjectRoot(path)
    if (pickerTarget === 'new_project_base') setNewProjectBaseDir(path)
    if (pickerTarget === 'delivery') {
      setDeliveryTarget(path)
      setShowDeliveryModal(true)
    }
    if (pickerTarget === 'fcp_export') {
      handleFcpExport(path);
    }
    if (pickerTarget === 'export_reports_dest') {
      await handleCopyReports(path);
    }
    if (pickerTarget === 'move_existing_project') {
      const targetDir = path;
      if (targetDir && targetDir !== destDir) {
        try {
          const moveRes = await apiFetch("/api/clips/move", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ source_dir: destDir, target_dir: targetDir, clip_ids: selectedClips })
          });
          if (moveRes.ok) {
            const data = await moveRes.json();
            const movedCount = data.moved_count || selectedClips.length;
            const targetTitle = targetDir.split(/[/\\]/).filter(Boolean).pop();
            setSelectedClips([]); 
            loadMetadata(destDir); 
            fetchProjectTree(destDir);
            await showAlert(`Successfully moved ${movedCount} clip(s) to "${targetTitle}".`);
          } else {
            const err = await moveRes.json().catch(() => ({}));
            await showAlert("Failed to move clips: " + extractErrorMessage(err, moveRes.statusText || `HTTP ${moveRes.status}`));
          }
        } catch (e) { await showAlert("Error moving clips."); }
      }
    }

    setPickerOpen(false)
  }
  
  const handleOpenReport = async (reportType) => {
    if (!destDir) return;
    try {
      const payload = { dest_dir: destDir, report_type: reportType };
      if (reportType === 'html_daily' && dailyReportDate) {
        payload.report_date = dailyReportDate;
      }
      const res = await apiFetch('/api/reports/open', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (!res.ok) {
        const data = await res.json();
        await showAlert("Failed to open report: " + (data.detail || "Unknown error"));
      }
    } catch (e) {
      console.error(e);
      await showAlert("Error opening report.");
    }
  }

  const handleGenerateReportPDF = async () => {
    if (!destDir) return;
    setDailyReportLoading(true);
    try {
      const activeCoverStill = projectCoverMap[reportPreviewType] || selectedCoverStill || null;
      const res = await apiFetch('/api/reports/generate_pdf', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dest_dir: destDir,
          report_type: reportPreviewType,
          report_date: reportPreviewType === 'daily' ? dailyReportDate : null,
          episode_filter: (projectType === 'series' && dailyReportEpisode) ? dailyReportEpisode : null,
          scene_filter: (reportPreviewType === 'editor' && reportSceneFilter) ? reportSceneFilter : null,
          card_filter: (reportPreviewType === 'global' && reportCardFilter) ? reportCardFilter : null,
          include_cover: includeCoverPdf,
          cover_still_path: activeCoverStill
        })
      });
      const data = await res.json();
      if (!res.ok) {
        await showAlert('Failed to generate PDF report: ' + (data.detail || 'Unknown error'));
      }
      // PDF opened automatically by backend
    } catch (e) {
      console.error(e);
      await showAlert('Error generating report PDF.');
    } finally {
      setDailyReportLoading(false);
    }
  }

  const handleCopyReports = async (targetPath) => {

    if (!destDir || !targetPath) return;
    await showAlert("Copying reports to " + targetPath + "...");
    try {
      const res = await apiFetch('/api/reports/copy', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dest_dir: destDir, target_dir: targetPath })
      });
      if (res.ok) {
        const data = await res.json();
        await showAlert("Reports successfully copied to: " + data.copied_to);
      } else {
        const data = await res.json();
        await showAlert("Copy failed: " + (data.detail || "Unknown error"));
      }
    } catch (e) {
      console.error(e);
      await showAlert("Error copying reports.");
    }
  }

  const handleFcpExport = async (targetPath) => {
    if (!destDir || !targetPath) return;
    await showAlert("Exporting Premiere & FCPXML to selected folder...");
    try {
      const res = await apiFetch('/api/export_fcp', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dest_dir: destDir, target_dir: targetPath })
      });
      if (res.ok) {
        await showAlert("Premiere & FCPXML Exported Successfully to " + targetPath);
      } else {
        await showAlert("Export failed.");
      }
    } catch (e) {
      console.error(e);
      await showAlert("Error exporting XML.");
    }
  }

  const loadMetadata = async (dir) => {
    console.log('[LOAD_META] called with dir:', dir)
    if (!dir) { console.log('[LOAD_META] no dir, returning'); return null }
    setLoadingClips(true)
    let resultData = null
    try {
      const data = await loadMetadataTauri(dir)
      console.log('[LOAD_META] data loaded')
      if (data) {
        resultData = data
        console.log('[LOAD_META] clips received:', data.clips?.length)
        setClips(data.clips || [])
        if (data.project_metadata) {
          setProjectTitle(data.project_metadata.project_title || '')
          const loadedPrefix = data.project_metadata.project_prefix || data.project_metadata.project_code || ''
          setProjectPrefix(loadedPrefix)
          localStorage.setItem("projectPrefix", loadedPrefix)
          setProjectType(data.project_metadata.project_type || 'movie')
          setEpisode(data.project_metadata.episode || '')
          setDirector(data.project_metadata.director || '')
          setDop(data.project_metadata.dop || '')
          setPhStudio(data.project_metadata.ph_studio || '')
          setEditor(data.project_metadata.editor || '')
          setLoader(data.project_metadata.loader || '')
          // Only set shoot_date if the backend has one stored; don't override user's existing date with today
          if (data.project_metadata.shoot_date) {
            setShootDate(data.project_metadata.shoot_date)
          }
          if (data.project_metadata.last_modified) {
            setLastModifiedDate(data.project_metadata.last_modified)
          } else {
            setLastModifiedDate('')
          }
          setLocation(data.project_metadata.location || '')
          
          if (data.project_metadata.include_cover !== undefined) {
            setIncludeCoverPdf(Boolean(data.project_metadata.include_cover))
          }
          if (data.project_metadata.cover_still_path) {
            setSelectedCoverStill(data.project_metadata.cover_still_path)
          }
          if (data.project_metadata.report_covers) {
            setProjectCoverMap(data.project_metadata.report_covers)
          }
          
          if (data.project_metadata.project_title) {
            addToRecentProjects(dir, data.project_metadata.project_title)
          }
        }
        // Check if reports already exist for this project folder
        if (data.has_reports) {
          setReportsAvailable(true)
          setReportCacheBuster(Date.now())
          setIsShootListConfirmed(true)
          setHasUnconfirmedChanges(false)
        }
      } else {
        setClips([])
      }
      // Also load audio cards from ingested_audio subfolders
      try {
        const audioRes = await apiFetch(`/api/fs/list?path=${encodeURIComponent(dir + '/ingested_audio')}`)
        if (audioRes.ok) {
          const fsData = await audioRes.json()
          const audioDirs = (fsData.items || []).filter(i => i.is_dir).map(i => i.name)
          setAudioCards(audioDirs)
        }
        fetchProjectTree(dir)
      } catch (e) { /* ingested_audio may not exist yet */ }
    } catch (e) {
      console.error(e)
    }
    setLoadingClips(false)
    return resultData
  }

  const handleIngest = async (isEmergency = false) => {
    if (!srcDir && !srcDir2) {
      await showAlert("Please select at least one Source Directory (src 1) before starting ingestion.")
      return
    }
    if (!destDir) {
      await showAlert("Please select a Primary Ingest Destination directory.")
      return
    }
    if (!cardName || cardName.trim() === '') {
      await showAlert("Please enter a Source Card Name (e.g. A001) for Source 1 before starting ingestion.")
      return
    }
    if (srcDir2 && (!cardName2 || cardName2.trim() === '')) {
      await showAlert("Please enter a Source Card Name (e.g. B001) for Source 2 before starting ingestion.")
      return
    }
    
    let activeTitle = projectTitle
    if (!activeTitle || activeTitle.trim() === '') {
      const fallbackTitle = destDir.split(/[/\\]/).filter(Boolean).pop() || 'Untitled_Project'
      activeTitle = fallbackTitle
      setProjectTitle(fallbackTitle)
    }
    
    const validAdditionalDirs = additionalDestDirs.filter(d => d.trim() !== '')
    const validCardDirs = cardBackupDirs.filter(d => d.trim() !== '')
    
    try {
      setProgressState({ overall_status: 'running', status: 'running', progress: 0, description: 'Initializing ingest...' })
      setActiveIngestMode(isEmergency ? 'quick' : 'standard')
      setJobId(null)
      
      const allDests = [destDir]
      allDests.push(...validAdditionalDirs)
      allDests.push(...validCardDirs)
      
      const res = await apiFetch('/api/ingest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ 
          src_dirs: [srcDir, srcDir2].filter(Boolean), 
          dest_dirs: allDests,
          project_title: projectTitle,
          project_type: projectType,
          episode: projectType === 'series' ? episode : '',
          project_code: projectCode,
          director: director,
          dop: dop,
          ph_studio: phStudio,
          editor: editor,
          loader: getEffectiveLoaderName(),
          shoot_date: shootDate,
          location: location,
          ingest_type: ingestType,
          card_names: [cardName, cardName2].filter(Boolean),
          quick_mode: isEmergency === true,
          force_overwrite: forceOverwrite,
          backup_dirs: validCardDirs,
          copy_card_structure: true // Signal the backend that backup_dirs should be 1:1 card structure
        })
      })
      const data = await res.json()
      if (res.ok) {
        const jobId = data.job_id
        const projectDir = data.project_dir
        setJobId(jobId)
        if (projectDir) {
          setDestDir(projectDir)
          destDirRef.current = projectDir
        }
        
        // Poll /api/status/{job_id} directly — do not rely on WebSocket timing
        // The ingest can finish before WS subscription is set up, causing "completed" to be missed
        const pollKey = `ingest_${jobId}`;
        const pollStatus = async () => {
          try {
            const statusRes = await apiFetch(`/api/status/${jobId}`)
            if (statusRes.ok) {
              const state = await statusRes.json()
              console.log('[POLL] state:', state.overall_status, '| projectDir:', projectDir)
              setProgressState(state)
              if (state.overall_status === 'completed' || state.status === 'completed') {
                // Ingest done — load metadata to enable Transcode button
                console.log('[POLL] COMPLETED! Calling loadMetadata with:', projectDir)
                setActiveIngestMode(null)
                await loadMetadata(projectDir)
                console.log('[POLL] loadMetadata done')
                clearTrackedTimeout(pollKey)
                return // stop polling
              } else if (state.overall_status === 'error' || state.status === 'error') {
                setActiveIngestMode(null)
                clearTrackedTimeout(pollKey)
                return // stop polling on error too
              } else if (state.overall_status === 'cancelled' || state.status === 'cancelled') {
                setActiveIngestMode(null)
                clearTrackedTimeout(pollKey)
                return // stop polling on cancel
              }
            }
          } catch (e) {
            console.error('Polling error:', e)
          }
          setTrackedTimeout(pollKey, pollStatus, 600)
        }
        setTrackedTimeout(pollKey, pollStatus, 500)
      } else {
        setActiveIngestMode(null)
        await showAlert("Ingestion Error: " + (data.detail || "Unknown error"))
      }
    } catch (e) {
      setActiveIngestMode(null)
      console.error(e)
      await showAlert("Network Error starting ingestion.")
    }
  }


  const handleDeleteClip = async (clip, clipName) => {
    if (!await showConfirm(`Are you sure you want to remove the clip "${clipName}" from the Shoot List and Report?\n\nThis action cannot be undone.`)) {
      return;
    }
    const clipId = typeof clip === 'object' ? (clip.id || clip.ingested_path || clip.name) : clip;
    const clipCard = typeof clip === 'object' ? clip.card : undefined;
    
    try {
      const res = await apiFetch('/api/clip/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dest_dir: destDir,
          clip_id: clipId,
          card: clipCard
        })
      });
      if (!res.ok) throw new Error('Failed to delete clip');
      // Update local state to remove specifically this clip
      setClips(prevClips => prevClips.filter(c => {
        if (typeof clip === 'object') {
          if (c.id && clip.id) return c.id !== clip.id;
          if (c.ingested_path && clip.ingested_path) return c.ingested_path !== clip.ingested_path;
          return !(c.name === clipName && c.card === clipCard);
        }
        return (c.id || c.name) !== clipId;
      }));
      if (selectedClips.includes(clipId)) {
        setSelectedClips(prev => prev.filter(id => id !== clipId));
      }
      setIsShootListConfirmed(false);
      setHasUnconfirmedChanges(true);
      fetchProjectTree(destDir);
    } catch (err) {
      await showAlert("Error deleting clip: " + err.message);
    }
  }

  const handleTagUpdate = (clipId, field, value) => {
    if (!clipId) return;
    setClips(prevClips => prevClips.map(c => 
      (c.id === clipId || c.ingested_path === clipId || (!c.id && c.name === clipId)) ? { ...c, [field]: value } : c
    ))
    setIsShootListConfirmed(false) // Mark dirty on any metadata change
    setHasUnconfirmedChanges(true)
  }

  const handleCardDateUpdate = (cardKey, targetClips, newDate) => {
    const targetIdSet = new Set(targetClips.map(c => c.id).filter(Boolean))
    setClips(prevClips => prevClips.map(c => {
      const clipCardKey = c.card || c.camera_brand || "Unknown Card"
      const isSameCard = (clipCardKey === cardKey)
      const isTargetId = c.id && targetIdSet.has(c.id)
      if (isSameCard || isTargetId) {
        return { ...c, shoot_date: newDate }
      }
      return c
    }))
    setIsShootListConfirmed(false)
    setHasUnconfirmedChanges(true)
  }

  const handleCardCameraUpdate = (cardKey, targetClips, newCamera) => {
    const targetIdSet = new Set(targetClips.map(c => c.id).filter(Boolean))
    setClips(prevClips => prevClips.map(c => {
      const clipCardKey = c.card || c.camera_brand || "Unknown Card"
      const isSameCard = (clipCardKey === cardKey)
      const isTargetId = c.id && targetIdSet.has(c.id)
      if (isSameCard || isTargetId) {
        return { ...c, camera: newCamera }
      }
      return c
    }))
    setIsShootListConfirmed(false)
    setHasUnconfirmedChanges(true)
  }

  const handleScanDatabase = async () => {
    if (!projectRoot) return
    setScanningDb(true)
    try {
      const res = await apiFetch(`/api/database/scan?project_root=${encodeURIComponent(projectRoot)}`)
      if (res.ok) {
        const data = await res.json()
        setDbClips(data.clips || [])
      }
    } catch (e) {
      console.error(e)
    } finally {
      setScanningDb(false)
    }
  }

  const launchQuickCdl = async (targetClip) => {
    if (!targetClip) return;
    if (isTauri()) {
      setNativeQuickCdlActive(true);
      try {
        const effectiveDir = destDir || targetClip.dest_dir || targetClip.project_dir || '';
        const clipId = targetClip.id || targetClip.name;
        const res = await tauriInvoke('open_native_quick_cdl', {
          projectDir: effectiveDir,
          clipId: clipId,
          subclipIndex: targetClip.subclip_index || 0,
          inFrame: targetClip.in_frame ?? null,
          outFrame: targetClip.out_frame ?? null,
          decklinkDevice: 0,
        });
        if (res && res.status === 'saved') {
          if (effectiveDir) {
            loadMetadata(effectiveDir);
            apiFetch(`/api/color/looks?dest_dir=${encodeURIComponent(effectiveDir)}`)
              .then(r => r.json())
              .then(d => { if (d.looks) setSessionLooks(d.looks); })
              .catch(() => {});
          }
        }
      } catch (err) {
        console.error('Failed opening Native Quick CDL modal:', err);
        await showAlert('Quick CDL Error: ' + err);
      } finally {
        setNativeQuickCdlActive(false);
      }
    } else {
      const clipKey = targetClip.id || targetClip.name;
      setOpeningLiveGradeClipId(clipKey);
      setTimeout(() => {
        setColorInspectorClip(targetClip);
      }, 40);
    }
  };

  const handleLiveGradeClick = async (clip) => {
    if (!systemEdition?.is_studio) return;
    
    const clipKey = clip.id || clip.name;
    const hasProxy = Boolean(clip.proxy_path || clip.proxy_path_symlink || clip.proxy_video_path);
    const isNativeVideo = clip.ingested_path && ['.mp4', '.mov', '.m4v'].some(ext => clip.ingested_path.toLowerCase().endsWith(ext));
    
    if (!hasProxy && !isNativeVideo) {
      setOpeningLiveGradeClipId(null);
      const confirm = await showConfirm(
        "Proxy Required",
        "Live Grade requires a video proxy. Do you want to generate a flat proxy (without embedded LUT) for this clip now to continue?",
        "Generate Proxy"
      );
      if (confirm) {
        setOpeningLiveGradeClipId(clipKey);
        // Trigger transcode
        const srcFile = clip.ingested_path || clip.path;
        if (!srcFile) {
          setOpeningLiveGradeClipId(null);
          await showAlert("Cannot find source file for this clip.");
          return;
        }
        try {
          const res = await apiFetch('/api/transcode_single', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ 
              src_file: srcFile,
              dest_dir: destDir, 
              lut: null, // explicit no embedded LUT
              engine: engine,
              quality: transcodeQuality,
              resolution: transcodeResolution,
              rename_proxy: renameProxy,
              rename_template: localStorage.getItem('loaderflow_rename_template') || "{prefix}_{basename}_SC{scene}_SH{shot}",
              burn_in_metadata: burnInMetadata,
              embed_sync_audio: embedSyncAudio
            })
          });
          const data = await res.json();
          if (res.ok) {
            const jobId = data.job_id;
            setJobId(jobId);
            setProgressState({ overall_status: 'running', status: 'running', progress: 0, description: 'Generating flat proxy for Live Grade...' });
            
            const pollKey = `livegrade_${jobId}`;
            const pollStatus = async () => {
              try {
                const statusRes = await apiFetch(`/api/status/${jobId}`);
                if (statusRes.ok) {
                  const state = await statusRes.json();
                  setProgressState(state);
                  if (state.overall_status === 'completed' || state.status === 'completed' || state.status === 'success') {
                    // Transcode done, load metadata and auto-open Live Grade
                    const freshMetadata = await loadMetadata(destDir);
                    clearTrackedTimeout(pollKey);
                    
                    // Find the updated clip in freshMetadata
                    if (freshMetadata && freshMetadata.clips) {
                      const updatedClip = freshMetadata.clips.find(c => (c.id === clip.id) || (c.name === clip.name && c.card === clip.card));
                      launchQuickCdl(updatedClip || clip);
                    } else {
                      launchQuickCdl(clip);
                    }
                    return;
                  } else if (state.overall_status === 'error' || state.status === 'error' || state.overall_status === 'cancelled' || state.status === 'cancelled') {
                    clearTrackedTimeout(pollKey);
                    setOpeningLiveGradeClipId(null);
                    await showAlert("Transcode failed or was cancelled.");
                    return;
                  }
                }
              } catch (e) {
                console.error('Polling error:', e);
              }
              setTrackedTimeout(pollKey, pollStatus, 600);
            };
            setTrackedTimeout(pollKey, pollStatus, 500);
          } else {
            setOpeningLiveGradeClipId(null);
            await showAlert("Transcode Error: " + (data.detail || "Unknown error"));
          }
        } catch (e) {
          setOpeningLiveGradeClipId(null);
          await showAlert("Transcode Request Failed! Backend error (500).");
        }
      }
    } else {
      launchQuickCdl(clip);
    }
  };


  const handleCancelTranscode = async () => {
    if (!jobIdRef.current) return;
    try {
      await apiFetch("/api/transcode/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: jobIdRef.current })
      });
      // The backend will gracefully stop and update progressState
    } catch (e) {
      console.error(e);
    }
  }

  const handleTranscodeSingle = async () => {
    if (!standaloneTranscodeSrc) {
      await showAlert("Please select a Source Video File first.");
      return;
    }
    if (!destDir) {
      await showAlert("Please select a Destination Directory.");
      return;
    }

    try {
      const res = await apiFetch('/api/transcode_single', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ 
          src_file: standaloneTranscodeSrc,
          dest_dir: destDir, 
          lut: standaloneLut === 'custom_file' ? null : (standaloneLut || null), 
          engine: engine,
          quality: transcodeQuality,
          resolution: transcodeResolution,
          rename_proxy: renameProxy,
          rename_template: localStorage.getItem('loaderflow_rename_template') || "{prefix}_{basename}_SC{scene}_SH{shot}",
          burn_in_metadata: burnInMetadata,
          embed_sync_audio: embedSyncAudio
        })
      });
      const data = await res.json();
      if (res.ok) {
        const jobId = data.job_id;
        setJobId(jobId);
        setProgressState({ overall_status: 'running', status: 'running', progress: 0, description: 'Initializing standalone transcode...' });
        
        const pollKey = `standalone_${jobId}`;
        const pollStatus = async () => {
          try {
            const statusRes = await apiFetch(`/api/status/${jobId}`)
            if (statusRes.ok) {
              const state = await statusRes.json()
              setProgressState(state)
              if (state.overall_status === 'completed' || state.status === 'completed' || state.status === 'success') {
                await loadMetadata(destDir)
                refreshHtmlReport()
                clearTrackedTimeout(pollKey)
                return
              } else if (state.overall_status === 'error' || state.status === 'error' || state.overall_status === 'cancelled' || state.status === 'cancelled') {
                clearTrackedTimeout(pollKey)
                return
              }
            }
          } catch (e) {
            console.error('Polling error:', e)
          }
          setTrackedTimeout(pollKey, pollStatus, 600)
        }
        setTrackedTimeout(pollKey, pollStatus, 500)
      } else {
        await showAlert("Transcode Error: " + (data.detail || "Unknown error"));
      }
    } catch (e) {
      await showAlert("Transcode Request Failed! Backend error (500).");
    }
  }

  const handleTranscode = async () => {
    if (!destDir) return
    

    if (selectedCards.length === 0) {
      await showAlert("Please select at least one card to transcode.");
      return;
    }

    const res = await apiFetch('/api/transcode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 
        dest_dir: destDir, 
        lut: lutDir || null, 
        lut2: lut2Dir || null, 
        engine: engine,
        project_type: projectType,
        project_title: projectTitle,
        director: director,
        dop: dop,
        ph_studio: phStudio,
        editor: editor,
        loader: getEffectiveLoaderName(),
        shoot_date: shootDate,
        location: location,
        thermal_safe: thermalSafe,
        proxy_structure: proxyStructure,
        stills_structure: stillsStructure,
        quality: transcodeQuality,
        resolution: transcodeResolution,
        rename_proxy: renameProxy,
        rename_template: localStorage.getItem('loaderflow_rename_template') || "{prefix}_{basename}_SC{scene}_SH{shot}",
        skip_existing: skipExisting,
        selected_cards: selectedCards,
        card_lut_map: cardLutMap,
        episode: projectType === 'series' ? episode : '',
        burn_in_metadata: burnInMetadata,
        embed_sync_audio: embedSyncAudio
      })
    })
    let data;
    try {
      data = await res.json();
    } catch (e) {
      await showAlert("Transcode Request Failed! Backend error (500). Please check server terminal.");
      return;
    }
    if (res.ok) {
      const jobId = data.job_id;
      setJobId(jobId)
      
      const pollKey = `transcode_${jobId}`;
      const pollStatus = async () => {
        try {
          const statusRes = await apiFetch(`/api/status/${jobId}`)
          if (statusRes.ok) {
            const state = await statusRes.json()
            setProgressState(state)
            if (state.overall_status === 'completed' || state.status === 'completed' || state.status === 'success') {
              await loadMetadata(destDir)
              refreshHtmlReport()
              clearTrackedTimeout(pollKey)
              return
            } else if (state.overall_status === 'error' || state.status === 'error' || state.overall_status === 'cancelled' || state.status === 'cancelled') {
              clearTrackedTimeout(pollKey)
              return
            }
          }
        } catch (e) {
          console.error('Polling error:', e)
        }
        setTrackedTimeout(pollKey, pollStatus, 600)
      }
      setTrackedTimeout(pollKey, pollStatus, 500)
    } else {
      if (res.status === 403 && data.detail === "TRIAL_EXPIRED") {
        await showAlert("TRIAL EXPIRED: Masa uji coba 30 hari telah habis. Fitur Transcode dikunci. Silakan upload file .lic resmi di menu Settings.");
      } else {
        await showAlert("Transcode Error: " + (data.detail || "Unknown error"));
      }
    }
  }

  const handlePreviewStills = async () => {
    if (!destDir) return
    
    if (!selectedPreviewCard) {
      await showAlert("Please select a sample card to preview stills.");
      return;
    }

    const res = await apiFetch('/api/transcode/preview_stills', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 
        dest_dir: destDir, 
        lut: lutDir || null, 
        lut2: lut2Dir || null,
        project_type: projectType,
        stills_structure: stillsStructure,
        selected_cards: [selectedPreviewCard],
        card_lut_map: cardLutMap,
        skip_existing: skipExisting,
        clip_name: selectedPreviewClip || null
      })
    })
    let data;
    try {
      data = await res.json()
    } catch (e) {
      await showAlert("Preview Stills Request Failed! Backend error (500).");
      return;
    }
    if (res.ok) {
      setStillsGenerated(true)
      const jobId = data.job_id;
      setJobId(jobId) // We'll reuse the job progress UI for this
      
      const pollKey = `stills_${jobId}`;
      const pollStatus = async () => {
        try {
          const statusRes = await apiFetch(`/api/status/${jobId}`)
          if (statusRes.ok) {
            const state = await statusRes.json()
            setProgressState(state)
            if (state.overall_status === 'completed' || state.status === 'completed' || state.status === 'success') {
              const updatedMeta = await loadMetadata(destDir)
              setReportCacheBuster(Date.now())
              setReportIframeLoaded(false)
              setGalleryIframeLoaded(false)
              refreshHtmlReport()
              // If single clip was selected, immediately pop up the Preview Modal!
              if (selectedPreviewClip) {
                let targetClip = null;
                if (state.single_clip) {
                  targetClip = state.single_clip;
                } else if (updatedMeta && updatedMeta.clips) {
                  targetClip = updatedMeta.clips.find(c => c.name === selectedPreviewClip);
                } else {
                  targetClip = clips.find(c => c.name === selectedPreviewClip);
                }
                
                if (targetClip) {
                  const { lut1: hasLut1Src, log: hasLogSrc, lut2: hasLut2Src } = resolveClipStills(targetClip);
                  const hasLut1 = !!hasLut1Src;
                  const hasLog = !!hasLogSrc;
                  const hasLut2 = !!hasLut2Src;
                  
                  if (hasLut1 && (hasLut2 || hasLog)) {
                    setPreviewStillSplitActive(true);
                    setPreviewStillActiveViews(['lut1', hasLut2 ? 'lut2' : 'log']);
                  } else if (hasLut1) {
                    setPreviewStillSplitActive(false);
                    setPreviewStillActiveViews(['lut1']);
                  } else if (hasLog) {
                    setPreviewStillSplitActive(false);
                    setPreviewStillActiveViews(['log']);
                  } else if (hasLut2) {
                    setPreviewStillSplitActive(false);
                    setPreviewStillActiveViews(['lut2']);
                  }
                  setPreviewStillSplitPos(50);
                  setPreviewStillModalClip(targetClip);
                }
              }
              clearTrackedTimeout(pollKey)
              return
            } else if (state.overall_status === 'error' || state.status === 'error' || state.overall_status === 'cancelled' || state.status === 'cancelled') {
              clearTrackedTimeout(pollKey)
              return
            }
          }
        } catch (e) {
          console.error('Polling error:', e)
        }
        setTrackedTimeout(pollKey, pollStatus, 500)
      }
      setTrackedTimeout(pollKey, pollStatus, 300)
    } else {
      await showAlert("Preview Stills Error: " + (data.detail || "Unknown error"))
    }
  }

  // ─── DeckLink SDI Hardware Output for Still Preview Modal ───
  useEffect(() => {
    if (!deckLinkModalActive || !previewStillModalClip) return;

    const { lut1: lut1Src, log: logSrc, lut2: lut2Src } = resolveClipStills(previewStillModalClip);

    const orderMap = { 'lut1': 1, 'log': 2, 'lut2': 3 };
    const validActive = previewStillActiveViews.filter(v => (v === 'lut1' && lut1Src) || (v === 'log' && logSrc) || (v === 'lut2' && lut2Src));
    const sortedViews = [...(validActive.length > 0 ? validActive : ['lut1'])].sort((a, b) => (orderMap[a] || 0) - (orderMap[b] || 0));

    // Resolve saved CDL / Look for this clip
    const look = sessionLooks[previewStillModalClip.id || previewStillModalClip.name] ||
                 sessionLooks[previewStillModalClip.id] ||
                 sessionLooks[previewStillModalClip.name] ||
                 (previewStillModalClip.name ? sessionLooks[previewStillModalClip.name.replace(/\.[^/.]+$/, '')] : null);

    const gradeProps = look ? {
      exposure: look.exposure ?? 0.0,
      contrast: look.contrast ?? 1.0,
      pivot: look.pivot ?? 0.18,
      temperature: look.temperature ?? 0.0,
      tint: look.tint ?? 0.0,
      highlights: look.highlights ?? 0.0,
      shadows: look.shadows ?? 0.0,
      cdl_slope: look.slope || look.cdl_slope || [1.0, 1.0, 1.0],
      cdl_offset: look.offset || look.cdl_offset || [0.0, 0.0, 0.0],
      cdl_power: look.power || look.cdl_power || [1.0, 1.0, 1.0],
      cdl_saturation: look.saturation ?? 1.0,
      lut_path: look.custom_lut_path || null,
      lut_mix: look.custom_lut_mix ?? 1.0,
      curves: look.curves || null,
      log_format: look.log_format || null,
    } : {
      exposure: 0.0,
      contrast: 1.0,
      pivot: 0.18,
      temperature: 0.0,
      tint: 0.0,
      highlights: 0.0,
      shadows: 0.0,
      cdl_slope: [1.0, 1.0, 1.0],
      cdl_offset: [0.0, 0.0, 0.0],
      cdl_power: [1.0, 1.0, 1.0],
      cdl_saturation: 1.0,
      lut_path: null,
      lut_mix: 1.0,
      curves: null,
      log_format: null,
    };

    if (previewStillSplitActive && sortedViews.length >= 2) {
      // Split Screen comparison mode
      const leftKey = sortedViews[0];
      const rightKey = sortedViews[1];
      const leftPath = leftKey === 'lut1' ? lut1Src : (leftKey === 'lut2' ? lut2Src : logSrc);
      const rightPath = rightKey === 'lut1' ? lut1Src : (rightKey === 'lut2' ? lut2Src : logSrc);

      if (leftPath && rightPath) {
        apiFetch('/api/decklink/start', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            still_path: null,
            video_path: null,
            split_mode: true,
            split_left_path: leftPath,
            split_right_path: rightPath,
            split_pos: previewStillSplitPos,
            is_paused: true,
            start_time: 0.0,
            view_mode: 'lut1',
            ...gradeProps
          })
        }).catch(e => console.warn('[DeckLink Modal] Sync split error:', e));
        return;
      }
    }

    const primaryView = sortedViews[0] || 'lut1';
    let activeStill = null;
    if (primaryView === 'lut1') {
      // If clip is graded from RAW/Log, feed logSrc so engine renders the custom CDL faithfully
      activeStill = (look && logSrc) ? logSrc : (lut1Src || logSrc || previewStillModalClip.still_path);
    } else if (primaryView === 'lut2') {
      activeStill = lut2Src || logSrc || previewStillModalClip.still_path;
    } else {
      activeStill = logSrc || lut1Src || previewStillModalClip.still_path;
    }

    if (!activeStill) return;

    apiFetch('/api/decklink/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        still_path: activeStill,
        video_path: null,
        split_mode: false,
        is_paused: true,
        start_time: 0.0,
        view_mode: primaryView === 'log' ? 'log' : 'lut1',
        ...gradeProps
      })
    }).catch(e => console.warn('[DeckLink Modal] Sync error:', e));
  }, [deckLinkModalActive, previewStillModalClip, previewStillActiveViews, previewStillSplitActive, previewStillSplitPos, sessionLooks]);

  useEffect(() => {
    if (!previewStillModalClip && deckLinkModalActive) {
      setDeckLinkModalActive(false);
      apiFetch('/api/decklink/stop', { method: 'POST' }).catch(() => {});
    }
  }, [previewStillModalClip, deckLinkModalActive]);

  const toggleDeckLinkModal = async () => {
    if (deckLinkModalActive) {
      setDeckLinkModalActive(false);
      try {
        await apiFetch('/api/decklink/stop', { method: 'POST' });
      } catch (e) {}
    } else {
      setDeckLinkModalLoading(true);
      try {
        const { lut1: lut1Src, log: logSrc, lut2: lut2Src } = resolveClipStills(previewStillModalClip);

        const orderMap = { 'lut1': 1, 'log': 2, 'lut2': 3 };
        const validActive = previewStillActiveViews.filter(v => (v === 'lut1' && lut1Src) || (v === 'log' && logSrc) || (v === 'lut2' && lut2Src));
        const sortedViews = [...(validActive.length > 0 ? validActive : ['lut1'])].sort((a, b) => (orderMap[a] || 0) - (orderMap[b] || 0));

        const look = sessionLooks[previewStillModalClip.id || previewStillModalClip.name] ||
                     sessionLooks[previewStillModalClip.id] ||
                     sessionLooks[previewStillModalClip.name] ||
                     (previewStillModalClip.name ? sessionLooks[previewStillModalClip.name.replace(/\.[^/.]+$/, '')] : null);

        const gradeProps = look ? {
          exposure: look.exposure ?? 0.0,
          contrast: look.contrast ?? 1.0,
          pivot: look.pivot ?? 0.18,
          temperature: look.temperature ?? 0.0,
          tint: look.tint ?? 0.0,
          highlights: look.highlights ?? 0.0,
          shadows: look.shadows ?? 0.0,
          cdl_slope: look.slope || look.cdl_slope || [1.0, 1.0, 1.0],
          cdl_offset: look.offset || look.cdl_offset || [0.0, 0.0, 0.0],
          cdl_power: look.power || look.cdl_power || [1.0, 1.0, 1.0],
          cdl_saturation: look.saturation ?? 1.0,
          lut_path: look.custom_lut_path || null,
          lut_mix: look.custom_lut_mix ?? 1.0,
          curves: look.curves || null,
          log_format: look.log_format || null,
        } : {
          exposure: 0.0,
          contrast: 1.0,
          pivot: 0.18,
          temperature: 0.0,
          tint: 0.0,
          highlights: 0.0,
          shadows: 0.0,
          cdl_slope: [1.0, 1.0, 1.0],
          cdl_offset: [0.0, 0.0, 0.0],
          cdl_power: [1.0, 1.0, 1.0],
          cdl_saturation: 1.0,
          lut_path: null,
          lut_mix: 1.0,
          curves: null,
          log_format: null,
        };

        if (previewStillSplitActive && sortedViews.length >= 2) {
          const leftKey = sortedViews[0];
          const rightKey = sortedViews[1];
          const leftPath = leftKey === 'lut1' ? lut1Src : (leftKey === 'lut2' ? lut2Src : logSrc);
          const rightPath = rightKey === 'lut1' ? lut1Src : (rightKey === 'lut2' ? lut2Src : logSrc);

          if (leftPath && rightPath) {
            await apiFetch('/api/decklink/start', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                still_path: null,
                video_path: null,
                split_mode: true,
                split_left_path: leftPath,
                split_right_path: rightPath,
                split_pos: previewStillSplitPos,
                is_paused: true,
                start_time: 0.0,
                view_mode: 'lut1',
                ...gradeProps
              })
            });
            setDeckLinkModalActive(true);
            return;
          }
        }

        const primaryView = sortedViews[0] || 'lut1';
        let activeStill = null;
        if (primaryView === 'lut1') {
          activeStill = (look && logSrc) ? logSrc : (lut1Src || logSrc || previewStillModalClip.still_path);
        } else if (primaryView === 'lut2') {
          activeStill = lut2Src || logSrc || previewStillModalClip.still_path;
        } else {
          activeStill = logSrc || lut1Src || previewStillModalClip.still_path;
        }

        if (activeStill) {
          await apiFetch('/api/decklink/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              still_path: activeStill,
              video_path: null,
              split_mode: false,
              is_paused: true,
              start_time: 0.0,
              view_mode: primaryView === 'log' ? 'log' : 'lut1',
              ...gradeProps
            })
          });
          setDeckLinkModalActive(true);
        }
      } catch (e) {
        console.warn('[DeckLink Modal] Failed to start DeckLink:', e);
      } finally {
        setDeckLinkModalLoading(false);
      }
    }
  };

  const handleMetadataUpdate = async () => {
    if (!destDir) return
    const res = await apiFetch('/api/export_organized', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 
        dest_dir: destDir,
        project_title: projectTitle,
        project_prefix: projectCode,
        director: director,
        dop: dop,
        ph_studio: phStudio,
        editor: editor,
        loader: getEffectiveLoaderName(),
        shoot_date: shootDate,
        location: location,
        project_type: projectType,
        clips: clips
      })
    })
    const data = await res.json()
    if (res.ok) {
      const jobId = data.job_id
      setJobId(jobId)
      
      const pollProgress = async () => {
        try {
          const pRes = await apiFetch(`/api/status/${jobId}`)
          const pState = await pRes.json()
          setProgressState(pState)
          if (pState.status === 'completed' || pState.overall_status === 'completed') {
            setJobId(null)
            // Call loadMetadata to get the new moved paths (stills, proxies)
            await loadMetadata(destDir)
            setIsShootListConfirmed(true)
            setHasUnconfirmedChanges(false)
            setReportsAvailable(true)
            // Regenerate Gallery Report to immediately reflect confirmed metadata & moved stills
            try {
              await apiFetch('/api/reports/generate_html', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  dest_dir: destDir,
                  report_type: 'gallery',
                  episode_filter: null
                })
              });
              setReportCacheBuster(Date.now());
            } catch (e) {
              console.error('Failed to regenerate gallery report after confirm:', e);
            }
            clearTrackedTimeout(pollKey)
            return
          } else if (pState.status === 'error' || pState.overall_status === 'error') {
            setJobId(null)
            clearTrackedTimeout(pollKey)
            await showAlert("Metadata Confirm Error: " + pState.description)
            return
          }
        } catch (e) {
          console.error('Polling error:', e)
        }
        setTrackedTimeout(pollKey, pollProgress, 600)
      }
      const pollKey = `meta_update_${data.job_id}`;
      setTrackedTimeout(pollKey, pollProgress, 500)
    } else {
      await showAlert("Metadata Confirm Error: " + (data.detail || "Unknown error"))
    }
  }

  const handleExport = async () => {
    if (!destDir) return
    const res = await apiFetch('/api/export_organized', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 
        dest_dir: destDir,
        project_title: projectTitle,
        project_prefix: projectCode,
        director: director,
        dop: dop,
        ph_studio: phStudio,
        editor: editor,
        loader: getEffectiveLoaderName(),
        shoot_date: shootDate,
        location: location,
        project_type: projectType,
        clips: clips
      })
    })
    const data = await res.json()
    if (data.job_id) {
      setJobId(data.job_id)
      
      const pollKey = `export_${data.job_id}`;
      const pollProgress = async () => {
        try {
          const pRes = await apiFetch(`/api/status/${data.job_id}`)
          const pState = await pRes.json()
          if (pState.status === 'completed') {
            setJobId(null)
            clearTrackedTimeout(pollKey)
            await showAlert("Export successful!")
            setReportsAvailable(true)
            setReportCacheBuster(Date.now())
            loadMetadata(destDir) // refresh metadata because paths might have changed
          } else if (pState.status === 'error') {
            setJobId(null)
            clearTrackedTimeout(pollKey)
            await showAlert("Export failed: " + pState.description)
          } else {
            setTrackedTimeout(pollKey, pollProgress, 1000)
          }
        } catch (e) {
          setTrackedTimeout(pollKey, pollProgress, 1000)
        }
      }
      setTrackedTimeout(pollKey, pollProgress, 500)
    } else {
      await showAlert("Export failed to start: " + JSON.stringify(data))
    }
  }

  const handleDeliveryExport = async () => {
    if (!destDir) return
    if (!deliveryTarget) {
      await showAlert("Please select a destination folder (Shuttle Drive) first!")
      return
    }
    setShowDeliveryModal(false)
    const res = await apiFetch('/api/export_delivery', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 
        dest_dir: destDir,
        target_dir: deliveryTarget,
        report_type: reportPreviewType,
        report_date: reportPreviewType === 'daily' ? dailyReportDate : null,
        episode_filter: (projectType === 'series' && dailyReportEpisode) ? dailyReportEpisode : null,
        scene_filter: (reportPreviewType === 'editor' && reportSceneFilter) ? reportSceneFilter : null,
        card_filter: (reportPreviewType === 'global' && reportCardFilter) ? reportCardFilter : null,
        copy_raw: deliveryCopyRaw,
        copy_proxy: deliveryCopyProxy,
        copy_stills: deliveryCopyStills,
        copy_nle: deliveryCopyNle,
        rename_proxy: deliveryRenameProxy,
        rename_template: localStorage.getItem('loaderflow_rename_template') || '{prefix}_{basename}_SC{scene}_SH{shot}'
      })
    })
    const data = await res.json()
    if (data.job_id) {
      setJobId(data.job_id)
      setDeliveryProgress({ progress: 0, description: 'Initializing Export...' })
      
      const pollKey = `delivery_${data.job_id}`;
      const pollProgress = async () => {
        try {
          const pRes = await apiFetch(`/api/status/${data.job_id}`)
          const pState = await pRes.json()
          if (pState.status === 'completed') {
            setJobId(null)
            setDeliveryProgress(null)
            clearTrackedTimeout(pollKey)
            await showAlert("✅ Delivery Export completed! Files copied to Shuttle Drive successfully.")
          } else if (pState.status === 'error') {
            setJobId(null)
            setDeliveryProgress(null)
            clearTrackedTimeout(pollKey)
            await showAlert("Delivery Export failed: " + pState.description)
          } else {
            setDeliveryProgress({ progress: pState.progress || 0, description: pState.description || 'Copying...' })
            setTrackedTimeout(pollKey, pollProgress, 800)
          }
        } catch (e) {
          setTrackedTimeout(pollKey, pollProgress, 1000)
        }
      }
      setTrackedTimeout(pollKey, pollProgress, 500)
    } else {
      await showAlert("Delivery Export failed to start: " + JSON.stringify(data))
    }
  }

  const handleAutoSyncAudio = async () => {
    if (!destDir) return;
    setSyncReport(null);
    try {
      const validPairs = syncPairs.filter(p => p.videoCard && p.audioCard)
      const res = await apiFetch('/api/sync/auto', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dest_dir: destDir,
          pairs: validPairs.length > 0 ? validPairs.map(p => ({ video_card: p.videoCard, audio_card: p.audioCard })) : null
        })
      });
      if (!res.ok) {
        const data = await res.json();
        await showAlert("Sync error: " + (data.detail || "Unknown"));
        return;
      }
      const data = await res.json();
      setJobId(data.job_id);
    } catch (e) {
      console.error(e);
      await showAlert("Failed to run Sync Audio");
    }
  }

  const handleSendToFcp = async () => {
    if (!destDir) return;
    try {
      const res = await apiFetch('/api/fcp/send', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dest_dir: destDir, ok_only: true })
      });
      const data = await res.json();
      if (res.ok) {
        await showAlert("🎬 Opening Final Cut Pro with Rough Cut Timeline...");
      } else {
        await showAlert("Failed to send to FCP: " + (data.detail || "Unknown error"));
      }
    } catch (e) {
      console.error(e);
      await showAlert("Error sending to Final Cut Pro.");
    }
  };

  const handleResolve = async () => {
    if (!destDir) return
    
    // Pre-flight check
    try {
      const statusRes = await apiFetch('/api/resolve/status')
      const statusData = await statusRes.json()
      if (!statusData.is_running) {
        await showAlert("⚠️ DaVinci Resolve is NOT running!\n\nPlease open DaVinci Resolve first, create or open a project, then try sending again.")
        return
      }
    } catch (e) {
      console.warn("Could not check Resolve status:", e)
    }
    
    await showAlert("Sending to DaVinci Resolve...")
    const res = await apiFetch('/api/resolve', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dest_dir: destDir, clips: clips })
    })
    const data = await res.json()
    if (res.ok) {
      const count = clips ? clips.length : 0;
      await showAlert(`✅ Sent to DaVinci Resolve successfully!\n\n${count} clips organized into Bins with Rough Cut Timeline created.`)
    } else {
      await showAlert("Failed to send to Resolve: " + (data.detail || 'Unknown error'))
    }
  }


  const handlePreview = async (clipPath, monitor = 'primary') => {
    if (!clipPath) return;
    
    if (monitor === 'secondary') {
      try {
        await appShell.open_external_monitor(clipPath);
        return;
      } catch (e) {
        console.error("Failed to open on secondary monitor:", e);
      }
    }

    try {
      const res = await apiFetch('/api/preview', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ clip_path: clipPath, mode: 'fullscreen' })
      });
      if (!res.ok) {
        const data = await res.json();
        await showAlert("Preview error: " + (data.detail || "Unknown"));
      }
    } catch (e) {
      console.error(e);
    }
  }

  const renderStatus = (rating) => {
    if (rating === 'OK') return <span className="status-indicator status-ok"></span>
    if (rating === 'ALT') return <span className="status-indicator status-alt"></span>
    if (rating === 'NG') return <span className="status-indicator status-ng"></span>
    return null
  }

  const handleQuit = async () => {
    if (!await showConfirm("Are you sure you want to quit LoaderFlow?")) return;

    // Tauri owns the process lifecycle: quit_app() ends the app and the Rust side
    // stops the Python sidecar + DeckLink engine on RunEvent::Exit.
    if (isTauri()) {
      await appShell.quit_app();
      return;
    }

    // Plain-browser fallback (vite dev without the Tauri shell).
    try {
      await apiFetch('/api/exit', { method: 'POST' });
    } catch (e) {
      console.error("Exit failed:", e);
    }
    window.close();
  }

  return (
    <>
      {/* ─── macOS-style Floating Preview Window ─── */}
      {floatingPreviewClip && (
        <FloatingPreview
          clip={floatingPreviewClip}
          onClose={() => setFloatingPreviewClip(null)}
        />
      )}

      {/* ─── Theme Switcher Floating HUD ─── */}
      {themeToast && (
        <div style={{
          position: 'fixed',
          top: '24px',
          left: '50%',
          transform: 'translateX(-50%)',
          zIndex: 99999,
          background: 'rgba(18, 21, 27, 0.94)',
          color: '#fbbf24',
          padding: '8px 20px',
          borderRadius: '24px',
          border: '1px solid rgba(245, 158, 11, 0.5)',
          boxShadow: '0 10px 30px rgba(0,0,0,0.8)',
          backdropFilter: 'blur(12px)',
          fontSize: '0.82rem',
          fontWeight: 700,
          letterSpacing: '0.5px',
          pointerEvents: 'none',
          display: 'flex',
          alignItems: 'center',
          gap: '8px'
        }}>
          <span>{themeToast}</span>
        </div>
      )}

      {/* ─── Backend health banner (P2-5): a dead sidecar surfaces here with the
           root / python / last_error instead of silently breaking every HTTP
           feature. Rendered above the splash so it is visible during startup. ─── */}
      {isTauri() && backendStatus && (!backendStatus.running || backendStatus.last_error) && (
        <div style={{
          position: 'fixed',
          top: '16px',
          left: '50%',
          transform: 'translateX(-50%)',
          zIndex: 100000,
          maxWidth: '80vw',
          background: 'rgba(40, 12, 12, 0.96)',
          color: '#fecaca',
          padding: '10px 22px',
          borderRadius: '10px',
          border: '1px solid rgba(239, 68, 68, 0.6)',
          boxShadow: '0 10px 30px rgba(0,0,0,0.8)',
          backdropFilter: 'blur(12px)',
          fontSize: '0.8rem',
          lineHeight: 1.45,
        }}>
          <div style={{ fontWeight: 700, color: '#f87171', marginBottom: '2px' }}>
            ⚠ Backend offline{backendStatus.last_error ? ` — ${backendStatus.last_error}` : ''}
          </div>
          {(backendStatus.python || backendStatus.root) && (
            <div style={{ fontSize: '0.72rem', color: '#fca5a5' }}>
              {backendStatus.python ? `Python: ${backendStatus.python}` : ''}
              {backendStatus.python && backendStatus.root ? ' · ' : ''}
              {backendStatus.root ? `Root: ${backendStatus.root}` : ''}
            </div>
          )}
        </div>
      )}

      {splashState !== 'gone' && (
        <div className={`splash-screen ${splashState === 'flying' ? 'hide' : ''}`}>
          <div className="splash-artwork-wrapper">
            <img 
              src={systemEdition?.is_studio ? '/Splash_Screen_Studio.png' : '/Splash_Screen_Pro.jpg'} 
              alt="LoaderFlow Cinema Splash" 
              className="splash-cinema-img"
              onError={(e) => {
                e.target.src = systemEdition?.is_studio ? '/logo_studio.png' : '/logo.png';
                e.target.className = 'splash-logo';
              }}
            />
            <div className="splash-status">
              <span className="spinner"></span>
              <span>{splashText}</span>
            </div>
          </div>
        </div>
      )}
      


      <div 
        className="app-container"
        style={{
          opacity: splashState === 'showing' ? 0 : 1,
          transition: 'opacity 0.6s cubic-bezier(0.16, 1, 0.3, 1)',
          pointerEvents: splashState === 'showing' ? 'none' : 'auto'
        }}
      >
        <div className="sidebar" style={{ width: `${sidebarWidth}px`, minWidth: `${sidebarWidth}px`, maxWidth: `${sidebarWidth}px`, flexShrink: 0 }}>
        <div 
          className="sidebar-header" 
          onClick={cycleTheme}
          title="Click to cycle Console Theme (Slate Grey / Cinema Dark / OLED / Tactical)"
          style={{ padding: '1.75rem 1.5rem 1.25rem', borderBottom: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: '0.5rem', cursor: 'pointer' }}
        >
          <img src={systemEdition?.is_studio ? '/logo_full_studio.png' : '/logo_full.png'} alt="LoaderFlow" style={{ width: '78px', height: 'auto', pointerEvents: 'none' }} />
          <div className={systemEdition?.is_studio ? 'badge-studio' : 'badge-pro'} title="Click to cycle theme">
            <span className="badge-studio-pulse"></span>
            {systemEdition?.is_studio ? 'LOADERFLOW PRO' : 'LOADERFLOW CORE'}
          </div>
        </div>
        
        <div className="active-project-box" style={{ padding: '1rem', borderBottom: '1px solid var(--border-color)' }}>
          <div className="active-project-label" style={{ color: '#f97316', fontSize: '0.65rem', fontWeight: 700, letterSpacing: '1px', marginBottom: '0.35rem' }}>CURRENT PROJECT</div>
          <div className="active-project-title" title={destDir} style={{ fontSize: '0.9rem', fontWeight: 600, color: '#f3f4f6', marginBottom: '0.75rem', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
            {projectTitle ? projectTitle : "No Project Loaded"}
          </div>
          <div style={{ flex: 1, display: 'flex', gap: '0.5rem' }}>
            <button 
              className="btn btn-secondary btn-sm" 
              style={{ flex: 1, fontSize: '0.75rem', padding: '0.6rem', background: '#262626', border: 'none', color: '#d1d5db', fontWeight: 600, letterSpacing: '1px', opacity: isGlobalBusy ? 0.5 : 1, cursor: isGlobalBusy ? 'not-allowed' : 'pointer' }}
              disabled={isGlobalBusy}
              onClick={() => { if (!isGlobalBusy) { setPickerTarget('open_project'); setPickerOpen(true); } }}
              title={isGlobalBusy ? "Disk sedang sibuk menulis..." : "Open Existing Project"}
            >
              OPEN...
            </button>
            <button 
              className="btn btn-primary btn-sm" 
              style={{ flex: 1, fontSize: '0.75rem', padding: '0.6rem', border: 'none', fontWeight: 600, letterSpacing: '1px', opacity: isGlobalBusy ? 0.5 : 1, cursor: isGlobalBusy ? 'not-allowed' : 'pointer' }}
              disabled={isGlobalBusy}
              onClick={() => { if (!isGlobalBusy) handleCreateNewProject(); }}
              title={isGlobalBusy ? "Disk sedang sibuk menulis..." : "Create New Project"}
            >
              + NEW
            </button>
          </div>
        </div>

        {/* Real-time Hardware DIT Storage Sync Status Widget */}
        <div style={{
          padding: '0.65rem 0.85rem',
          margin: '0.5rem 1rem 0',
          borderRadius: '6px',
          background: isGlobalBusy && (progressState?.description?.toLowerCase().includes('flush') || progressState?.description?.toLowerCase().includes('sync'))
            ? 'rgba(6, 182, 212, 0.12)'
            : isGlobalBusy
              ? 'rgba(232, 106, 37, 0.12)'
              : 'rgba(16, 185, 129, 0.08)',
          border: isGlobalBusy && (progressState?.description?.toLowerCase().includes('flush') || progressState?.description?.toLowerCase().includes('sync'))
            ? '1px solid rgba(6, 182, 212, 0.4)'
            : isGlobalBusy
              ? '1px solid rgba(232, 106, 37, 0.4)'
              : '1px solid rgba(16, 185, 129, 0.25)',
          display: 'flex',
          alignItems: 'center',
          gap: '8px'
        }}>
          <div style={{
            width: '8px',
            height: '8px',
            borderRadius: '50%',
            background: isGlobalBusy && (progressState?.description?.toLowerCase().includes('flush') || progressState?.description?.toLowerCase().includes('sync'))
              ? '#06b6d4'
              : isGlobalBusy
                ? '#f97316'
                : '#10b981',
            boxShadow: isGlobalBusy
              ? '0 0 8px currentColor'
              : 'none'
          }}></div>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{
              fontSize: '0.72rem',
              fontWeight: 800,
              letterSpacing: '0.5px',
              color: isGlobalBusy && (progressState?.description?.toLowerCase().includes('flush') || progressState?.description?.toLowerCase().includes('sync'))
                ? '#22d3ee'
                : isGlobalBusy
                  ? '#fb923c'
                  : '#34d399'
            }}>
              {isGlobalBusy && (progressState?.description?.toLowerCase().includes('flush') || progressState?.description?.toLowerCase().includes('sync'))
                ? '⏳ FLUSHING USB CACHE'
                : isGlobalBusy
                  ? '⚡ DISK I/O ACTIVE'
                  : '🟢 DISK IDLE'}
            </div>
            {isGlobalBusy && (
              <div style={{
                fontSize: '0.62rem',
                color: '#9ca3af',
                whiteSpace: 'nowrap',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                marginTop: '1px'
              }}>
                {progressState?.description || 'Writing to storage...'}
              </div>
            )}
          </div>
        </div>
        
        {recentProjects.length > 0 && (
          <div className="recent-projects-box" style={{ padding: '0.75rem 1rem', borderBottom: '1px solid var(--border-color)', maxHeight: '180px', overflowY: 'auto' }}>
            <div className="active-project-label" style={{ color: '#6b7280', fontSize: '0.65rem', fontWeight: 700, letterSpacing: '1px', marginBottom: '0.5rem' }}>RECENT PROJECTS</div>
            {recentProjects.map((p, idx) => (
              <div 
                key={idx} 
                className="recent-project-item" 
                onClick={() => {
                  if (isGlobalBusy) return;
                  setDestDir(p.dir)
                  setReportsAvailable(false)
                  loadMetadata(p.dir)
                  setActiveTab(1)
                }}
                title={p.dir}
                style={{ 
                  marginBottom: '0.25rem', 
                  cursor: isGlobalBusy ? 'not-allowed' : 'pointer', 
                  opacity: isGlobalBusy ? 0.5 : 1,
                  padding: '0.35rem 0.5rem', 
                  borderRadius: '4px', 
                  background: 'rgba(255,255,255,0.02)',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center'
                }}
              >
                <div style={{ flex: 1, minWidth: 0, marginRight: '8px' }}>
                  <div className="recent-project-title" style={{ fontSize: '0.75rem', color: '#e5e7eb', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{p.title}</div>
                  <div className="recent-project-dir" style={{ fontSize: '0.65rem', color: '#6b7280', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{p.dir.split('/').pop()}</div>
                </div>
                <button 
                  onClick={(e) => {
                    e.stopPropagation();
                    if (!isGlobalBusy) removeFromRecentProjects(p.dir);
                  }}
                  style={{
                    background: 'none',
                    border: 'none',
                    color: '#6b7280',
                    cursor: isGlobalBusy ? 'not-allowed' : 'pointer',
                    padding: '0 4px',
                    fontSize: '0.85rem',
                    lineHeight: 1,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    transition: 'color 0.2s'
                  }}
                  title="Remove from history"
                  onMouseEnter={(e) => e.target.style.color = '#ff6666'}
                  onMouseLeave={(e) => e.target.style.color = '#6b7280'}
                >
                  &times;
                </button>
              </div>
            ))}
          </div>
        )}

        {/* PROJECT FOLDER EXPLORER ACCORDION */}
        {(destDir || (cardBackupDirs && cardBackupDirs.some(d => d && d.trim())) || (additionalDestDirs && additionalDestDirs.some(d => d && d.trim()))) && (() => {
          const validCardDirs = (cardBackupDirs || []).filter(d => d && d.trim());
          const validAddDirs = (additionalDestDirs || []).filter(d => d && d.trim());
          
          const explorerTargets = [
            ...(destDir ? [{ label: '🎯 Main Project', path: destDir, type: 'main' }] : []),
            ...validCardDirs.map((d, i) => ({
              label: `🛡️ 1:1 SD Card ${validCardDirs.length > 1 ? i + 1 : ''}`.trim(),
              path: d,
              type: 'card_backup'
            })),
            ...validAddDirs.map((d, i) => ({
              label: `🗄️ Project Copy ${validAddDirs.length > 1 ? i + 1 : ''}`.trim(),
              path: d,
              type: 'additional_dest'
            }))
          ];

          const activePath = treeSelectedPath || (explorerTargets[0]?.path || destDir);

          return (
            <div className="project-tree-section" style={{ borderBottom: '1px solid var(--border-color)', background: 'rgba(0,0,0,0.15)' }}>
              <div 
                onClick={() => {
                  const nextState = !folderTreeOpen;
                  setFolderTreeOpen(nextState);
                  if (nextState) fetchProjectTree(activePath);
                }}
                style={{
                  padding: '0.6rem 1rem',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  cursor: 'pointer',
                  userSelect: 'none',
                  background: folderTreeOpen ? 'rgba(232, 106, 37, 0.08)' : 'transparent',
                  transition: 'background 0.15s'
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                  <span style={{ fontSize: '0.65rem', color: folderTreeOpen ? '#e86a25' : '#9ca3af' }}>{folderTreeOpen ? '▼' : '▶'}</span>
                  <span style={{ fontSize: '0.68rem', fontWeight: 800, letterSpacing: '1px', color: folderTreeOpen ? '#f4f4f5' : '#9ca3af' }}>PROJECT EXPLORER</span>
                </div>
                <div style={{ display: 'flex', gap: '4px' }} onClick={e => e.stopPropagation()}>
                  <button
                    type="button"
                    onClick={() => fetchProjectTree(activePath)}
                    title="Refresh folder tree"
                    style={{ background: 'none', border: 'none', color: '#9ca3af', cursor: 'pointer', fontSize: '0.75rem', padding: '2px 4px' }}
                    onMouseEnter={e => e.target.style.color = '#fff'}
                    onMouseLeave={e => e.target.style.color = '#9ca3af'}
                  >
                    🔄
                  </button>
                  <button
                    type="button"
                    onClick={() => revealInFinder(activePath)}
                    title="Reveal active folder in Finder / Explorer"
                    style={{ background: 'none', border: 'none', color: '#9ca3af', cursor: 'pointer', fontSize: '0.75rem', padding: '2px 4px' }}
                    onMouseEnter={e => e.target.style.color = '#38bdf8'}
                    onMouseLeave={e => e.target.style.color = '#9ca3af'}
                  >
                    🔍
                  </button>
                </div>
              </div>

              {folderTreeOpen && (
                <div>
                  {/* MULTI-TARGET SELECTOR TABS */}
                  {explorerTargets.length > 1 && (
                    <div style={{ 
                      padding: '4px 8px', 
                      background: '#141416', 
                      borderTop: '1px solid rgba(255,255,255,0.05)',
                      borderBottom: '1px solid rgba(255,255,255,0.05)', 
                      display: 'flex', 
                      gap: '4px', 
                      overflowX: 'auto' 
                    }}>
                      {explorerTargets.map((target, idx) => {
                        const isSelected = activePath === target.path;
                        return (
                          <button
                            key={idx}
                            type="button"
                            onClick={() => {
                              setTreeSelectedPath(target.path);
                              fetchProjectTree(target.path);
                            }}
                            style={{
                              padding: '2px 6px',
                              fontSize: '0.62rem',
                              fontWeight: isSelected ? 800 : 500,
                              borderRadius: '4px',
                              border: isSelected ? '1px solid #e86a25' : '1px solid #3f3f46',
                              background: isSelected ? 'rgba(232, 106, 37, 0.15)' : 'transparent',
                              color: isSelected ? '#fff' : '#a1a1aa',
                              cursor: 'pointer',
                              whiteSpace: 'nowrap'
                            }}
                            title={target.path}
                          >
                            {target.label}
                          </button>
                        );
                      })}
                    </div>
                  )}

                  <div style={{ padding: '0.5rem', maxHeight: '220px', overflowY: 'auto', fontSize: '0.72rem', background: '#121214' }}>
                    {loadingTree ? (
                      <div style={{ color: '#6b7280', padding: '8px', textAlign: 'center', fontStyle: 'italic', fontSize: '0.7rem' }}>Loading folder tree...</div>
                    ) : folderTree ? (
                      <FolderTreeNode 
                        node={folderTree} 
                        isRoot={true} 
                        onReveal={revealInFinder} 
                        onQuarantine={handleQuarantineFolder} 
                        onDeleteFolder={handleDeleteOrphanFolder} 
                        onReindex={handleReindexFolder} 
                        onRestoreQuarantine={handleRestoreQuarantine}
                      />
                    ) : (
                      <div style={{ color: '#6b7280', padding: '8px', textAlign: 'center', fontSize: '0.7rem' }}>No files found in folder</div>
                    )}
                  </div>
                </div>
              )}
            </div>
          );
        })()}
        
        <div className="tabs-container" style={{ padding: '1rem 0', flex: 1, display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
          <button 
            className={`tab-button ${activeTab === 1 ? 'active' : ''}`} 
            disabled={isGlobalBusy}
            style={{ opacity: isGlobalBusy ? 0.5 : 1, cursor: isGlobalBusy ? 'not-allowed' : 'pointer' }}
            onClick={() => !isGlobalBusy && setActiveTab(1)}
            title={isGlobalBusy ? "Disk sedang sibuk menulis..." : ""}
          >
            <svg viewBox="0 0 24 24" fill="none" strokeLinecap="round" strokeLinejoin="round">
              <path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.93a2 2 0 0 1-1.66-.9l-.82-1.2A2 2 0 0 0 9.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2Z" />
              <path d="M14 9V6a1 1 0 0 0-1-1H7a1 1 0 0 0-1 1v4" />
              <path d="M8 9h6" />
            </svg>
            <span>{t('navProject')}</span>
          </button>
          
          <button 
            className={`tab-button ${activeTab === 2 ? 'active' : ''}`} 
            disabled={isGlobalBusy || !projectTitle} 
            style={{ opacity: (isGlobalBusy || !projectTitle) ? 0.5 : 1, cursor: (isGlobalBusy || !projectTitle) ? 'not-allowed' : 'pointer' }}
            onClick={() => !isGlobalBusy && setActiveTab(2)}
            title={isGlobalBusy ? "Disk sedang sibuk menulis..." : ""}
          >
            <svg viewBox="0 0 24 24" fill="none" strokeLinecap="round" strokeLinejoin="round">
              <path d="M23 7l-7 5 7 5V7z" />
              <rect x="1" y="5" width="15" height="14" rx="2" ry="2" />
              <line x1="4" y1="9" x2="12" y2="9" />
              <line x1="4" y1="12" x2="12" y2="12" />
              <line x1="4" y1="15" x2="8" y2="15" />
            </svg>
            <span>WORKSPACE</span>
          </button>
          
          <button 
            className={`tab-button ${activeTab === 3 ? 'active' : ''}`} 
            disabled={isGlobalBusy || !projectTitle || clips.length === 0} 
            style={{ opacity: (isGlobalBusy || !projectTitle || clips.length === 0) ? 0.5 : 1, cursor: (isGlobalBusy || !projectTitle || clips.length === 0) ? 'not-allowed' : 'pointer' }}
            onClick={() => !isGlobalBusy && setActiveTab(3)}
            title={isGlobalBusy ? "Disk sedang sibuk menulis..." : ""}
          >
            <svg viewBox="0 0 24 24" fill="none" strokeLinecap="round" strokeLinejoin="round">
              <path d="M3 3v18h18" />
              <path d="m19 9-5 5-4-4-3 3" />
            </svg>
            <span>REPORT &amp; GALLERY</span>
          </button>
          
          <button 
            className={`tab-button ${activeTab === 4 ? 'active' : ''}`} 
            disabled={isGlobalBusy || !projectTitle} 
            style={{ opacity: (isGlobalBusy || !projectTitle) ? 0.5 : 1, cursor: (isGlobalBusy || !projectTitle) ? 'not-allowed' : 'pointer' }}
            onClick={() => !isGlobalBusy && setActiveTab(4)}
            title={isGlobalBusy ? "Disk sedang sibuk menulis..." : ""}
          >
            <svg viewBox="0 0 24 24" fill="none" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="11" cy="11" r="8" />
              <line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <span>{t('navSearchFootage')}</span>
          </button>
          
          <div style={{ flex: 1 }}></div>
          
          <button id="btn-settings" className="tab-button" onClick={() => setSettingsOpen(true)} style={{ marginTop: 'auto', borderTop: '1px solid var(--border-color)', padding: '1rem 1.5rem', background: 'transparent' }}>
            <svg viewBox="0 0 24 24" fill="none" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z" />
              <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1Z" />
            </svg>
            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start' }}>
              <span>{t('navPreference')}</span>
              <span style={{ fontSize: '0.65rem', color: '#6b7280', textTransform: 'none', marginTop: '2px', letterSpacing: '0px' }}>Application Settings</span>
            </div>
            <svg style={{ marginLeft: 'auto', width: '14px', height: '14px', fill: '#4b5563', stroke: 'none' }} viewBox="0 0 24 24">
              <path d="M12 2l2 6 6 2-6 2-2 6-2-6-6-2 6-2 2-6z" />
            </svg>
          </button>
        </div>
        
        <div className="sidebar-footer" style={{ padding: '1rem', borderTop: '1px solid var(--border-color)', background: '#11151c' }}>
          <div style={{ textAlign: 'center', marginBottom: '10px', color: '#fbbf24', fontSize: '11px', fontWeight: '800', letterSpacing: '1px', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '0.35rem' }}>
            <span className="badge-studio-pulse"></span>
            {systemEdition?.is_studio
              ? (licenseStatus?.is_licensed ? 'LOADERFLOW PRO' : `PRO TRIAL: ${trialStatus?.days_remaining || 0} DAYS LEFT`)
              : (licenseStatus?.is_licensed ? 'LOADERFLOW CORE' : `CORE TRIAL: ${trialStatus?.days_remaining || 0} DAYS LEFT`)}
          </div>
          <button id="btn-about" onClick={() => setAboutOpen(true)} className="btn btn-about-sidebar" style={{ width: '100%', marginBottom: '8px', padding: '0.55rem', fontSize: '0.75rem', letterSpacing: '1px', fontWeight: 'bold' }}>
            {systemEdition?.is_studio ? 'ABOUT LOADERFLOW PRO' : 'ABOUT LOADERFLOW'}
          </button>
          <button onClick={handleQuit} className="btn btn-quit-sidebar" style={{ width: '100%', marginBottom: '0', padding: '0.55rem', fontSize: '0.75rem', letterSpacing: '1px', fontWeight: 'bold' }}>
            ⏻ QUIT APP
          </button>
        </div>
      </div>

      {/* RESIZABLE SIDEBAR SPLITTER */}
      <div
        className="sidebar-resizer"
        onMouseDown={startSidebarResize}
        onDoubleClick={() => {
          setSidebarWidth(280);
          localStorage.setItem("sidebarWidth", "280");
        }}
        title="Drag to resize sidebar (Double-click to reset width)"
        style={{
          width: '5px',
          cursor: 'col-resize',
          background: isResizingSidebar ? '#e86a25' : 'transparent',
          zIndex: 30,
          flexShrink: 0,
          marginRight: '-2px',
          marginLeft: '-3px',
          transition: 'background 0.15s ease',
          position: 'relative'
        }}
        onMouseEnter={e => { if (!isResizingSidebar) e.currentTarget.style.background = 'rgba(232, 106, 37, 0.4)'; }}
        onMouseLeave={e => { if (!isResizingSidebar) e.currentTarget.style.background = 'transparent'; }}
      />

      <div className="main-content" style={activeTab === 2 || activeTab === 3 || activeTab === 4 ? { padding: 0, overflow: 'hidden', display: 'flex', flexDirection: 'column' } : {}}>
        <div style={{ display: activeTab === 1 ? 'block' : 'none' }}>
          <div className="panel">
            <div className="panel-header">
              <FileEdit size={24} className="panel-header-icon" />
              <h2>Project Metadata</h2>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
              <div className="form-group" style={{ gridColumn: '1 / -1', display: 'flex', gap: '1rem', padding: '0.5rem 0', width: '100%' }}>
                <button 
                  className="btn"
                  style={{ 
                    flex: 1, 
                    padding: '0.75rem', 
                    background: projectType === 'movie' ? '#E86A25' : '#262626', 
                    color: projectType === 'movie' ? '#fff' : '#a3a3a3',
                    border: projectType === 'movie' ? '1px solid #E86A25' : '1px solid #404040',
                    fontWeight: 'bold',
                    letterSpacing: '1px',
                    borderRadius: '10px'
                  }}
                  onClick={() => setProjectType('movie')}
                >
                  <><Clapperboard size={16} /> FEATURE FILM / MOVIE</>
                </button>
                <button 
                  className="btn"
                  style={{ 
                    flex: 1, 
                    padding: '0.75rem', 
                    background: projectType === 'series' ? '#E86A25' : '#262626', 
                    color: projectType === 'series' ? '#fff' : '#a3a3a3',
                    border: projectType === 'series' ? '1px solid #E86A25' : '1px solid #404040',
                    fontWeight: 'bold',
                    letterSpacing: '1px',
                    borderRadius: '10px'
                  }}
                  onClick={() => setProjectType('series')}
                >
                  📺 SERIES / MINISERIES
                </button>
              </div>
              <div className="form-group">
                <label>Project Title / Judul Film</label>
                <input type="text" autoComplete="off" spellCheck="false" value={projectTitle} onChange={e => setProjectTitle(e.target.value)} placeholder="e.g. Preman Pulang Kampung" />
              </div>
              <div className="form-group">
                <label>Project Prefix / Code <span style={{ marginLeft: '0.35rem', color: 'var(--text-muted)', fontSize: '0.75rem' }}>(Custom)</span></label>
                <input 
                  type="text" 
                  autoComplete="off" 
                  spellCheck="false" 
                  style={{ fontFamily: 'monospace', fontWeight: 'bold', color: 'var(--accent)', textTransform: 'uppercase' }}
                  value={projectPrefix} 
                  onChange={e => {
                    const val = e.target.value.toUpperCase().replace(/[^A-Z0-9_-]/g, '');
                    setProjectPrefix(val);
                    localStorage.setItem("projectPrefix", val);
                    setHasUnconfirmedChanges(true);
                    setIsShootListConfirmed(false);
                  }} 
                  placeholder={getProjectCode(projectTitle) || "e.g. PPK"} 
                />
              </div>
              {/* Episode field REMOVED from Metadata tab — now managed per-clip in Shoot List for Series */}
              <div className="form-group">
                <label>Director / Sutradara</label>
                <input type="text" autoComplete="off" spellCheck="false" value={director} onChange={e => { setDirector(e.target.value); setHasUnconfirmedChanges(true); setIsShootListConfirmed(false); }} placeholder="Director Name" />
              </div>
              <div className="form-group">
                <label>DoP</label>
                <input type="text" autoComplete="off" spellCheck="false" value={dop} onChange={e => { setDop(e.target.value); setHasUnconfirmedChanges(true); setIsShootListConfirmed(false); }} placeholder="DoP Name" />
              </div>
              <div className="form-group">
                <label>PH / Studio / Produser</label>
                <input type="text" autoComplete="off" spellCheck="false" value={phStudio} onChange={e => { setPhStudio(e.target.value); setHasUnconfirmedChanges(true); setIsShootListConfirmed(false); }} placeholder="Production House or Studio Name" />
              </div>
              <div className="form-group">
                <label>Editor / Supervisor</label>
                <input type="text" autoComplete="off" spellCheck="false" value={editor} onChange={e => { setEditor(e.target.value); setHasUnconfirmedChanges(true); setIsShootListConfirmed(false); }} placeholder="Editor or Post Supervisor Name" />
              </div>
              <div style={{ gridColumn: '1 / -1', display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '1.5rem' }}>
                <div className="form-group" style={{ display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', marginBottom: 0 }}>
                  <label>Loader / Operator <span style={{ marginLeft: '0.5rem', color: 'var(--text-muted)', fontSize: '0.8rem', fontWeight: 'normal' }}>(Auto-detected from OS)</span></label>
                  <div style={{ padding: '0.75rem', background: 'var(--panel-bg)', borderRadius: '8px', border: '1px solid var(--border-color)', color: 'var(--text-main)', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                    👤 {getEffectiveLoaderName()} {overrideLoaderName ? <span style={{fontSize: '0.7rem', color: 'var(--accent-gold)'}}>(Overridden)</span> : ""}
                  </div>
                </div>
                <div className="form-group" style={{ display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', marginBottom: 0 }}>
                  <label>Project Start Date</label>
                  <input 
                    type="date" 
                    autoComplete="off" 
                    spellCheck="false" 
                    value={shootDate || ""} 
                    onClick={(e) => { if(e.target.showPicker) e.target.showPicker(); }}
                    onChange={e => { 
                      setShootDate(e.target.value); 
                      setHasUnconfirmedChanges(true); 
                      setIsShootListConfirmed(false); 
                    }} 
                    style={{ colorScheme: 'dark', cursor: 'pointer' }}
                  />
                </div>
                <div className="form-group" style={{ display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', marginBottom: 0 }}>
                  <label>Project Last Modified</label>
                  <div style={{ padding: '0.75rem', background: 'var(--panel-bg)', borderRadius: '8px', border: '1px solid var(--border-color)', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', minHeight: '38px', fontSize: '0.9rem' }}>
                    🕒 {lastModifiedDate ? formatNiceDate(lastModifiedDate) : "New Project"}
                  </div>
                </div>
              </div>
              </div>
          </div>

          {/* ─── Project Overview & Summary Telemetry ─── */}
          <div className="panel" style={{ marginTop: '1rem', padding: '1rem 1.25rem' }}>
            <div className="panel-header" style={{ marginBottom: '0.75rem', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <Activity size={20} className="panel-header-icon" style={{ color: '#38bdf8' }} />
                <h2 style={{ fontSize: '1rem', letterSpacing: '0.05em' }}>Project Overview & Summary</h2>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                {observerAvailable && (
                <button
                  onClick={() => setShowObserverModal(true)}
                  disabled={!destDir}
                  style={{
                    background: 'rgba(59, 130, 246, 0.15)',
                    border: '1px solid rgba(59, 130, 246, 0.35)',
                    color: '#60a5fa',
                    borderRadius: '6px',
                    padding: '4px 10px',
                    fontSize: '0.72rem',
                    fontWeight: 800,
                    cursor: destDir ? 'pointer' : 'not-allowed',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '5px'
                  }}
                  title="Open Live Observer Village Portal (Wi-Fi / 4G Remote Review for Director, DoP & Script Supervisor)"
                >
                  <span>📡</span>
                  <span>Observer Portal</span>
                </button>
                )}
                <button
                  onClick={() => setShowMergeModal(true)}
                  disabled={!destDir}
                  style={{
                    background: 'rgba(56, 189, 248, 0.15)',
                    border: '1px solid rgba(56, 189, 248, 0.35)',
                    color: '#38bdf8',
                    borderRadius: '6px',
                    padding: '4px 10px',
                    fontSize: '0.72rem',
                    fontWeight: 800,
                    cursor: destDir ? 'pointer' : 'not-allowed',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '5px'
                  }}
                  title="Consolidate & Merge cards, proxies, stills and metadata from a secondary SSD into this active project"
                >
                  <span>⚡ Consolidate / Merge from SSD...</span>
                </button>
                <span style={{ fontSize: '0.75rem', fontWeight: 700, color: destDir ? '#4ade80' : 'var(--text-muted)', background: destDir ? 'rgba(34, 197, 94, 0.15)' : 'transparent', border: destDir ? '1px solid rgba(34, 197, 94, 0.3)' : 'none', padding: '2px 8px', borderRadius: '4px' }}>
                  {destDir ? '🟢 Project Active' : '⚪ No Project Loaded'}
                </span>
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '0.75rem' }}>
              {/* Stat 1: Total Rolls & Clips */}
              <div style={{ background: '#12151b', padding: '0.75rem 1rem', borderRadius: '8px', border: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                <span style={{ fontSize: '0.68rem', color: '#94a3b8', textTransform: 'uppercase', letterSpacing: '0.08em', fontWeight: 700 }}>📦 Cards & Master Clips</span>
                <div style={{ display: 'flex', alignItems: 'baseline', gap: '6px' }}>
                  <span style={{ fontSize: '1.3rem', fontWeight: 900, color: '#f8fafc' }}>{projectTelemetry.totalCards}</span>
                  <span style={{ fontSize: '0.78rem', color: '#94a3b8' }}>Cards</span>
                  <span style={{ fontSize: '0.9rem', color: '#64748b' }}>•</span>
                  <span style={{ fontSize: '1.1rem', fontWeight: 800, color: '#38bdf8' }}>{projectTelemetry.totalClips}</span>
                  <span style={{ fontSize: '0.78rem', color: '#94a3b8' }}>Clips</span>
                </div>
              </div>

              {/* Stat 2: Total Duration */}
              <div style={{ background: '#12151b', padding: '0.75rem 1rem', borderRadius: '8px', border: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                <span style={{ fontSize: '0.68rem', color: '#94a3b8', textTransform: 'uppercase', letterSpacing: '0.08em', fontWeight: 700 }}>⏱️ Total Footage Runtime</span>
                <div style={{ fontSize: '1.3rem', fontWeight: 900, fontFamily: 'monospace', color: '#fbbf24' }}>
                  {projectTelemetry.totalDurationStr}
                </div>
              </div>

              {/* Stat 3: Master Storage & Drive Capacity */}
              <div style={{ background: '#12151b', padding: '0.75rem 1rem', borderRadius: '8px', border: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                <span style={{ fontSize: '0.68rem', color: '#94a3b8', textTransform: 'uppercase', letterSpacing: '0.08em', fontWeight: 700 }}>💾 Ingested Master Storage</span>
                <div style={{ display: 'flex', alignItems: 'baseline', gap: '6px' }}>
                  <span style={{ fontSize: '1.3rem', fontWeight: 900, color: '#a855f7' }}>
                    {storageTelemetry?.raw_master_formatted || storageTelemetry?.project_total_formatted || projectTelemetry.totalSizeStr}
                  </span>
                  {storageTelemetry?.project_total_formatted && storageTelemetry.raw_master_formatted !== storageTelemetry.project_total_formatted && (
                    <span style={{ fontSize: '0.72rem', color: '#64748b' }} title="Total Project Folder Size (RAW + Proxies + Audio + Stills)">
                      (Tot: {storageTelemetry.project_total_formatted})
                    </span>
                  )}
                </div>
                <div style={{ fontSize: '0.68rem', color: '#94a3b8', display: 'flex', alignItems: 'center', gap: '4px' }}>
                  <HardDrive size={11} style={{ color: '#38bdf8' }} />
                  <span>
                    {storageTelemetry?.disk_free_formatted ? `Free: ${storageTelemetry.disk_free_formatted} / ${storageTelemetry.disk_total_formatted}` : "Scanning volume..."}
                  </span>
                </div>
              </div>

              {/* Stat 4: Proxy Completion */}
              <div style={{ background: '#12151b', padding: '0.75rem 1rem', borderRadius: '8px', border: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span style={{ fontSize: '0.68rem', color: '#94a3b8', textTransform: 'uppercase', letterSpacing: '0.08em', fontWeight: 700 }}>⚡ Proxy Readiness</span>
                  <span style={{ fontSize: '0.75rem', fontWeight: 800, color: projectTelemetry.proxyPercent === 100 ? '#4ade80' : '#38bdf8' }}>
                    {projectTelemetry.proxyReadyCount}/{projectTelemetry.totalClips} ({projectTelemetry.proxyPercent}%)
                  </span>
                </div>
                <div style={{ width: '100%', height: '6px', background: '#262626', borderRadius: '3px', overflow: 'hidden' }}>
                  <div style={{ width: `${projectTelemetry.proxyPercent}%`, height: '100%', background: projectTelemetry.proxyPercent === 100 ? '#22c55e' : 'linear-gradient(90deg, #38bdf8, #818cf8)', transition: 'width 0.3s ease' }} />
                </div>
              </div>

              {/* Stat 5: Rating & Sync Status */}
              <div style={{ background: '#12151b', padding: '0.75rem 1rem', borderRadius: '8px', border: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                <span style={{ fontSize: '0.68rem', color: '#94a3b8', textTransform: 'uppercase', letterSpacing: '0.08em', fontWeight: 700 }}>🎯 Editorial Selection</span>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <span style={{ fontSize: '0.82rem', color: '#4ade80', fontWeight: 700 }}>
                    ⭐ {projectTelemetry.okTakesCount} OK Takes
                  </span>
                  <span style={{ fontSize: '0.8rem', color: '#64748b' }}>•</span>
                  <span style={{ fontSize: '0.82rem', color: '#38bdf8', fontWeight: 700 }}>
                    🎙️ {projectTelemetry.soundSyncCount} Synced
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div style={{ display: activeTab === 2 ? 'flex' : 'none', flexDirection: 'column', height: '100%', overflow: 'hidden' }}>
          <div style={{ display: 'flex', flexDirection: 'column', height: '100%', overflow: 'hidden' }}>
            {/* Sticky Workspace Header */}
            <div style={{ flexShrink: 0, background: 'var(--panel-bg)', borderBottom: '1px solid var(--border-color)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0 2.5rem', zIndex: 60 }}>
              <div style={{ display: 'flex', gap: '0.5rem' }}>
                {systemEdition?.is_studio && (
                  <button 
                    onClick={() => {
                      setColorInspectorClip({
                        id: 'live_feed',
                        name: 'LIVE CAMERA FEED',
                        is_live_feed: true,
                        camera_brand: 'LIVE',
                        camera_model: 'SDI / USB IN',
                        card: 'LIVE',
                        scene: '1',
                        shot: '1',
                        take: '1',
                        fps: 25.0,
                        duration_seconds: 0
                      });
                    }} 
                    style={{ 
                      padding: '1rem 1.5rem', 
                      background: 'rgba(239, 68, 68, 0.08)', 
                      border: 'none', 
                      color: '#ef4444', 
                      borderBottom: '2px solid transparent', 
                      cursor: 'pointer', 
                      fontWeight: 800, 
                      fontSize: '0.85rem',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '0.4rem',
                      transition: 'all 0.15s ease'
                    }}
                    title="Open Live Camera Feed & On-Set Look Grading Console"
                  >
                    <span style={{ display: 'inline-block', width: '8px', height: '8px', borderRadius: '50%', background: '#ef4444', boxShadow: '0 0 6px #ef4444' }}></span>
                    LIVE FEED
                  </button>
                )}
                <button onClick={() => setWorkspaceSubTab('ingest')} style={{ padding: '1rem 1.5rem', background: workspaceSubTab === 'ingest' ? 'rgba(255,255,255,0.05)' : 'transparent', border: 'none', color: workspaceSubTab === 'ingest' ? 'var(--text-main)' : 'var(--text-muted)', borderBottom: workspaceSubTab === 'ingest' ? '2px solid var(--accent)' : '2px solid transparent', cursor: 'pointer', fontWeight: 600, fontSize: '0.85rem' }}>≡ INGEST</button>
                <button onClick={() => setWorkspaceSubTab('shoot_list')} style={{ padding: '1rem 1.5rem', background: workspaceSubTab === 'shoot_list' ? 'rgba(255,255,255,0.05)' : 'transparent', border: 'none', color: workspaceSubTab === 'shoot_list' ? 'var(--text-main)' : 'var(--text-muted)', borderBottom: workspaceSubTab === 'shoot_list' ? '2px solid var(--accent)' : '2px solid transparent', cursor: 'pointer', fontWeight: 600, fontSize: '0.85rem' }}>≡ SHOOT LIST</button>
                <button onClick={() => setWorkspaceSubTab('transcode')} style={{ padding: '1rem 1.5rem', background: workspaceSubTab === 'transcode' ? 'rgba(255,255,255,0.05)' : 'transparent', border: 'none', color: workspaceSubTab === 'transcode' ? 'var(--text-main)' : 'var(--text-muted)', borderBottom: workspaceSubTab === 'transcode' ? '2px solid var(--accent)' : '2px solid transparent', cursor: 'pointer', fontWeight: 600, fontSize: '0.85rem' }}>TRANSCODE</button>
              </div>
              <button 
                className={hasUnconfirmedChanges ? "btn" : (isShootListConfirmed ? "btn btn-success" : "btn btn-primary")}
                style={hasUnconfirmedChanges ? { background: 'var(--accent)', color: '#000', fontWeight: 'bold' } : {}}
                onClick={() => { handleMetadataUpdate(); }}
              >
                {isShootListConfirmed && !hasUnconfirmedChanges 
                  ? <><ShieldCheck size={16} style={{marginRight:'0.5rem'}}/> METADATA CONFIRMED</>
                  : <><Save size={16} style={{marginRight:'0.5rem'}}/> CONFIRM METADATA & REPORT</>
                }
              </button>
            </div>
            
            <div style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
              {workspaceSubTab === 'ingest' && (
                <div style={{ flex: 1, overflowY: 'auto', padding: '2rem 2.5rem' }}>
                  <div className="panel" style={{ borderTop: 'none', borderRadius: 0, minHeight: '100%', marginBottom: 0 }}>
                  <div className="panel-header" style={{ marginBottom: '1rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <ShieldCheck size={24} className="panel-header-icon" />
                      <h2 style={{ margin: 0 }}>Ingest Setup</h2>
                    </div>
                    {projectTitle && (
                      <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', background: 'rgba(255,255,255,0.05)', padding: '0.25rem 0.75rem', borderRadius: '4px', border: '1px solid var(--border-color)', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                        <span style={{ color: 'var(--accent)', fontWeight: 600 }}>{projectCode ? `${projectCode}_` : ''}{projectTitle}</span>
                        <span style={{ opacity: 0.6 }}>• {projectType === 'series' ? '📺 Series' : '🎬 Movie'}</span>
                      </div>
                    )}
                  </div>

            <div className="form-group">
              <label>Ingest Type</label>
              <div className="input-row" style={{ gap: '1rem' }}>
                <button 
                  className="btn" 
                  onClick={() => setIngestType('camera')}
                  style={{ 
                    padding: '0.4rem 1rem', 
                    fontWeight: 'bold',
                    fontSize: '0.85rem',
                    background: ingestType === 'camera' ? 'var(--accent)' : 'var(--bg-main)',
                    color: ingestType === 'camera' ? 'black' : 'var(--text-muted)',
                    border: ingestType === 'camera' ? '1px solid var(--accent)' : '1px solid var(--border-color)'
                  }}
                >
                  📹 CAMERA CARD (VIDEO)
                </button>
                <button 
                  className="btn" 
                  onClick={() => setIngestType('sound')}
                  style={{ 
                    padding: '0.4rem 1rem', 
                    fontWeight: 'bold',
                    fontSize: '0.85rem',
                    background: ingestType === 'sound' ? 'var(--accent)' : 'var(--bg-main)',
                    color: ingestType === 'sound' ? 'black' : 'var(--text-muted)',
                    border: ingestType === 'sound' ? '1px solid var(--accent)' : '1px solid var(--border-color)'
                  }}
                >
                  🎧 SOUND CARD (AUDIO WAV)
                </button>
              </div>
            </div>
            <div className="form-group" style={{ display: 'grid', gridTemplateColumns: '1fr 300px', gap: '1rem' }}>
              <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'flex-end' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                  <label style={{ margin: 0, display: 'flex', alignItems: 'center' }}>
                    {ingestType === 'camera' ? 'Source Camera Card 1 (src 1)' : 'Source Sound Card 1 (src 1)'}
                    {renderBusBadge(srcDir)}
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                    <input type="checkbox" checked={isSingleFileSrc1} onChange={(e) => setIsSingleFileSrc1(e.target.checked)} />
                    Select Single File
                  </label>
                </div>
                <div className="input-row">
                  <input type="text" autoComplete="off" spellCheck="false" value={srcDir} readOnly placeholder="Select source directory 1..." />
                  {srcDir && (
                    <button className="btn btn-secondary" onClick={() => setSrcDir('')} style={{ padding: '0.75rem', borderColor: 'rgba(255,100,100,0.3)', color: '#ff8a8a', minWidth: '40px' }} title="Clear Source 1">✕</button>
                  )}
                  <button className="btn btn-secondary" onClick={() => openPicker('src')}>Browse</button>
                </div>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'flex-end' }}>
                <label style={{ marginBottom: '0.5rem', display: 'block' }}>Card 1 Name <span style={{ color: 'var(--text-muted)', fontSize: '0.8rem' }}>(Mandatory)</span></label>
                <div style={{ display: 'flex', alignItems: 'stretch' }}>
                  <div style={{ padding: '0 0.75rem', background: 'rgba(255,255,255,0.05)', border: '1px solid rgba(255,255,255,0.1)', borderRight: 'none', borderRadius: '8px 0 0 8px', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', fontFamily: 'var(--font-mono)' }}>
                    {projectCode}_
                  </div>
                  <input type="text" autoComplete="off" spellCheck="false" style={{ borderRadius: '0 8px 8px 0', flex: 1, minWidth: 0 }} value={cardName} onChange={e => setCardName(e.target.value.replace(/ /g, '_'))} placeholder="e.g. A001" />
                </div>
              </div>
            </div>

            <div className="form-group" style={{ display: 'grid', gridTemplateColumns: '1fr 300px', gap: '1rem' }}>
              <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'flex-end' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                  <label style={{ margin: 0, display: 'flex', alignItems: 'center' }}>
                    {ingestType === 'camera' ? 'Source Camera Card 2 (src 2 - Optional)' : 'Source Sound Card 2 (src 2 - Optional)'}
                    {renderBusBadge(srcDir2)}
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                    <input type="checkbox" checked={isSingleFileSrc2} onChange={(e) => setIsSingleFileSrc2(e.target.checked)} />
                    Select Single File
                  </label>
                </div>
                <div className="input-row">
                  <input type="text" autoComplete="off" spellCheck="false" value={srcDir2} readOnly placeholder="Select source directory 2..." />
                  {srcDir2 && (
                    <button className="btn btn-secondary" onClick={() => setSrcDir2('')} style={{ padding: '0.75rem', borderColor: 'rgba(255,100,100,0.3)', color: '#ff8a8a', minWidth: '40px' }} title="Clear Source 2">✕</button>
                  )}
                  <button className="btn btn-secondary" onClick={() => openPicker('src2')}>Browse</button>
                </div>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'flex-end' }}>
                <label style={{ marginBottom: '0.5rem', display: 'block' }}>Card 2 Name <span style={{ color: 'var(--text-muted)', fontSize: '0.8rem' }}>(If Src 2 used)</span></label>
                <div style={{ display: 'flex', alignItems: 'stretch' }}>
                  <div style={{ padding: '0 0.75rem', background: 'rgba(255,255,255,0.05)', border: '1px solid rgba(255,255,255,0.1)', borderRight: 'none', borderRadius: '8px 0 0 8px', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', fontFamily: 'var(--font-mono)' }}>
                    {projectCode}_
                  </div>
                  <input type="text" autoComplete="off" spellCheck="false" style={{ borderRadius: '0 8px 8px 0', flex: 1, minWidth: 0 }} value={cardName2} onChange={e => setCardName2(e.target.value.replace(/ /g, '_'))} placeholder="e.g. B001" />
                </div>
              </div>
            </div>
            
            <div className="form-group">
              <label style={{ display: 'flex', alignItems: 'center' }}>
                Primary Ingest Destination (dest 1)
                {renderBusBadge(destDir)}
              </label>
              <div className="input-row">
                <input type="text" autoComplete="off" spellCheck="false" value={destDir} readOnly placeholder="Select destination directory..." />
                <button className="btn btn-secondary" onClick={() => openPicker('dest')}>Browse</button>
              </div>
              {destDir && projectTitle && (
                <div style={{ marginTop: '0.75rem', fontSize: '0.85rem', color: 'var(--text-muted)', background: 'var(--bg-main)', padding: '0.5rem 0.75rem', borderRadius: '8px', borderLeft: '3px solid var(--accent)' }}>
                  <div style={{ marginBottom: '0.25rem', fontSize: '0.75rem', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Final Ingest Path Preview:</div>
                  <div style={{ color: 'var(--text-main)', fontFamily: 'var(--font-mono)', wordBreak: 'break-all' }}>
                    {(() => {
                      const safeTitle = projectCode ? `${projectCode}_${projectTitle.replace(/ /g, '_')}` : projectTitle.replace(/ /g, '_')
                      let p = destDir
                      
                      const parts = p.split('/').filter(Boolean)
                      const lastPart = parts[parts.length - 1] || ''
                      const cleanTitle = projectTitle.replace(/ /g, '_')
                      const isAlreadyProjectFolder = (
                        lastPart === safeTitle || 
                        lastPart.toLowerCase().includes(cleanTitle.toLowerCase()) || 
                        (projectCode && lastPart.startsWith(projectCode))
                      )
                      if (!isAlreadyProjectFolder) {
                        p += `/${safeTitle}`
                      }
                      
                      const cards = [cardName, cardName2].filter(Boolean);
                      if (cards.length === 0) return <div>{p}</div>;
                      
                      return cards.map((cName, idx) => {
                        const cleanCard = cName.replace(/ /g, '_');
                        const finalCard = projectCode && !cleanCard.startsWith(projectCode) ? `${projectCode}_${cleanCard}` : cleanCard;
                        const epSuffix = projectType === 'series' && episode ? `/${episode.startsWith('Episode_') ? episode : `Episode_${episode}`}` : '';
                        return (
                          <div key={idx} style={{ marginTop: idx > 0 ? '0.25rem' : '0' }}>
                            {p}/{ingestType === 'sound' ? 'ingested_audio' : 'ingested_raw'}/{finalCard}{epSuffix}
                          </div>
                        );
                      });
                    })()}
                  </div>
                </div>
              )}
            </div>

            <div className="form-group">
              <label style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span>Backup Destinations (Paralel Ingest)</span>
                <div style={{ display: 'flex', gap: '0.5rem' }}>
                  <button 
                    className="btn btn-secondary" 
                    style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                    onClick={() => setAdditionalDestDirs(prev => [...prev, ""])}
                  >
                    + Backup Project
                  </button>
                  <button 
                    className="btn btn-secondary" 
                    style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                    onClick={() => setCardBackupDirs(prev => [...prev, ""])}
                  >
                    + Backup Card
                  </button>
                </div>
              </label>
              
              {additionalDestDirs.map((dir, idx) => (
                <div className="input-row" style={{ marginTop: '0.5rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }} key={`proj_${idx}`}>
                  <span style={{ fontSize: '0.65rem', padding: '4px 8px', background: 'rgba(59, 130, 246, 0.15)', color: '#93c5fd', borderRadius: '4px', fontWeight: 700, whiteSpace: 'nowrap', border: '1px solid rgba(59, 130, 246, 0.3)', display: 'inline-flex', alignItems: 'center' }}>
                    PROJECT BACKUP {renderBusBadge(dir)}
                  </span>
                  <input type="text" autoComplete="off" spellCheck="false" value={dir} readOnly placeholder={`Select project backup destination ${idx + 2}...`} style={{ flex: 1 }} />
                  <button className="btn btn-secondary" onClick={() => openPicker(`add_dest_${idx}`)}>Browse</button>
                  <button 
                    className="btn btn-secondary" 
                    style={{ color: 'var(--danger)', borderColor: 'var(--danger)', padding: '0.5rem' }}
                    onClick={() => setAdditionalDestDirs(prev => prev.filter((_, i) => i !== idx))}
                  >
                    ✕
                  </button>
                </div>
              ))}

              {cardBackupDirs.map((dir, idx) => (
                <div className="input-row" style={{ marginTop: '0.5rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }} key={`card_${idx}`}>
                  <span style={{ fontSize: '0.65rem', padding: '4px 8px', background: 'rgba(234, 179, 8, 0.15)', color: '#fde047', borderRadius: '4px', fontWeight: 700, whiteSpace: 'nowrap', border: '1px solid rgba(234, 179, 8, 0.3)', display: 'inline-flex', alignItems: 'center' }}>
                    1:1 CARD BACKUP {renderBusBadge(dir)}
                  </span>
                  <input type="text" autoComplete="off" spellCheck="false" value={dir} readOnly placeholder={`Select card 1:1 backup destination ${idx + 1}...`} style={{ flex: 1 }} />
                  <button className="btn btn-secondary" onClick={() => openPicker(`add_card_dest_${idx}`)}>Browse</button>
                  <button 
                    className="btn btn-secondary" 
                    style={{ color: 'var(--danger)', borderColor: 'var(--danger)', padding: '0.5rem' }}
                    onClick={() => setCardBackupDirs(prev => prev.filter((_, i) => i !== idx))}
                  >
                    ✕
                  </button>
                </div>
              ))}
            </div>

            <div style={{ display: 'flex', gap: '1rem', marginTop: '1.5rem', marginBottom: '0.5rem' }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: 'var(--text-main)', cursor: 'pointer', userSelect: 'none' }}>
                <input 
                  type="checkbox" 
                  checked={forceOverwrite} 
                  onChange={(e) => setForceOverwrite(e.target.checked)} 
                  style={{ width: '1.2rem', height: '1.2rem' }}
                />
                Force Overwrite Existing Files (Do not resume if cancelled previously)
              </label>
            </div>

            <div style={{ display: 'flex', gap: '1rem', marginTop: '1rem' }}>
              <button 
                className={`btn btn-outline-primary ${progressState && (progressState.overall_status === 'running' || progressState.status === 'running') && activeIngestMode === 'standard' ? 'active' : ''}`}
                onClick={() => handleIngest(false)} 
                disabled={progressState && (progressState.overall_status === 'running' || progressState.status === 'running')}
                style={{ flex: 1, padding: '0.85rem 1.25rem', fontSize: '0.85rem' }}
              >
                🚀 Start Ingestion
              </button>

              <button 
                className={`btn btn-outline-warning ${progressState && (progressState.overall_status === 'running' || progressState.status === 'running') && activeIngestMode === 'quick' ? 'active' : ''}`}
                onClick={async () => {
                    if (await showConfirm("Are you sure you want to perform a QUICK INGEST? No MHL report will be generated and checksums will be skipped.")) {
                        handleIngest(true);
                    }
                }}
                disabled={progressState && (progressState.overall_status === 'running' || progressState.status === 'running')}
                style={{ flex: 1, padding: '0.85rem 1.25rem', fontSize: '0.85rem', fontWeight: 'bold' }}
              >
                ⚡ Quick Ingest (No Hash)
              </button>
            </div>
            {progressState && (progressState.overall_status === 'running' || progressState.overall_status === 'error' || progressState.status === 'running') && (
              <div className="progress-container" style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                {progressState.destinations ? (
                  Object.entries(progressState.destinations).map(([dest, info], idx) => (
                    <div key={idx} style={{ background: 'var(--bg-main)', padding: '0.75rem', borderRadius: '10px' }}>
                      <div className="progress-text" style={{ fontSize: '0.85rem', marginBottom: '0.25rem' }}>
                        <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', maxWidth: '80%' }}>
                          <strong>
                            {(() => {
                              if (dest.startsWith('/Volumes/')) {
                                const p = dest.split('/');
                                return p.length > 2 ? p[2] : dest;
                              }
                              if (dest.match(/^[a-zA-Z]:[\\/]/)) {
                                return dest.substring(0, 2);
                              }
                              const p = dest.split(/[/\\]/);
                              return p[p.length - 1] || dest;
                            })()}:
                          </strong> {info.description}
                        </span>
                        <span>{Math.round(info.progress)}%</span>
                      </div>
                      <div className="progress-bar-bg" style={{ height: '6px' }}>
                        <div 
                          className="progress-bar-fill" 
                          style={{ width: `${info.progress}%`, background: info.status === 'error' ? 'var(--danger)' : 'var(--accent)' }}
                        ></div>
                      </div>
                      
                      {info.ingest_log && info.ingest_log.length > 0 && (
                        <div style={{ marginTop: '15px', padding: '15px', background: '#000000', borderRadius: '10px', border: '1px solid #1f2937', fontFamily: 'monospace', maxHeight: '200px', overflowY: 'auto' }}>
                          <h4 style={{ color: '#00ff00', marginTop: 0, marginBottom: '10px', borderBottom: '1px solid #00ff00', paddingBottom: '5px', fontSize: '13px' }}>[ INGEST LOG: {info.ingest_log.length} FILES VERIFIED ]</h4>
                          {info.ingest_log.map((logItem, lIdx) => (
                            <div key={`log-${lIdx}`} style={{ color: '#88cc88', fontSize: '12px', marginBottom: '4px' }}>
                              <span style={{ color: '#00ff00', fontWeight: 'bold' }}>[OK]</span> {logItem.file} <span style={{ color: '#66aa66', fontSize: '10px' }}>(HASH: {logItem.checksum})</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  ))
                ) : (
                  <div>
                    <div className="progress-text">
                      <span>{progressState.description}</span>
                      <span>{Math.round(progressState.progress || 0)}%</span>
                    </div>
                    <div className="progress-bar-bg">
                      <div 
                        className="progress-bar-fill" 
                        style={{ width: `${progressState.progress || 0}%`, background: progressState.status === 'error' ? 'var(--danger)' : 'var(--accent)' }}
                      ></div>
                    </div>
                  </div>
                )}
                {progressState.overall_status === 'running' && (
                  <div style={{ display: 'flex', justifyContent: 'center', marginTop: '1rem' }}>
                    <button
                      className="btn"
                      style={{ background: 'var(--danger)', color: 'white', padding: '0.5rem 1.5rem', fontWeight: 'bold' }}
                      onClick={async () => {
                        if (await showConfirm("Are you sure you want to CANCEL this ingest? Partial files will be deleted.")) {
                          try {
                            const jId = progressState.job_id || jobId;
                            if (jId) {
                              await apiFetch(`/api/ingest/cancel/${jId}`, { method: 'POST' });
                            }
                          } catch (err) {
                            console.error("Cancel error:", err);
                          }
                        }
                      }}
                    >
                      🛑 Cancel Ingest
                    </button>
                  </div>
                )}
              </div>
            )}
            
            {progressState && progressState.overall_status === 'cancelled' && (
              <div style={{ marginTop: '2rem', padding: '1.5rem', background: 'rgba(239, 68, 68, 0.1)', border: '1px solid var(--danger)', borderRadius: '8px', textAlign: 'center' }}>
                <h3 style={{ color: 'var(--danger)', marginBottom: '1rem' }}>🛑 Ingest Cancelled</h3>
                <p style={{ color: 'var(--text-main)', marginBottom: '1.5rem' }}>The ingest was cancelled by the user. Partially copied files were cleaned up, but fully copied files are saved.</p>
                <div style={{ display: 'flex', gap: '1rem', justifyContent: 'center' }}>
                  <button className="btn btn-secondary" onClick={() => { setProgressState(null); setJobId(null); }}>
                    Dismiss
                  </button>
                </div>
              </div>
            )}
            
            {progressState && (progressState.overall_status === 'completed' || progressState.status === 'completed') && (
              <div style={{ marginTop: '2rem', padding: '1.5rem', background: 'rgba(16, 185, 129, 0.1)', border: '1px solid var(--accent)', borderRadius: '8px', textAlign: 'center' }}>
                <h3 style={{ color: 'var(--accent)', marginBottom: '1rem' }}>🎉 Ingest Completed Successfully!</h3>
                <p style={{ color: 'var(--text-main)', marginBottom: '0.5rem' }}>Footage ingested successfully. Proceed to Shoot List to fill metadata prior to Transcode.</p>
                {postIngestCountdown !== null && (
                  <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '1rem' }}>
                    Menuju Shoot List dalam <strong style={{ color: 'var(--accent)' }}>{postIngestCountdown}</strong> detik...
                  </p>
                )}
                <div style={{ display: 'flex', gap: '1rem', justifyContent: 'center' }}>
                  <button className="btn btn-secondary" onClick={() => {
                    setPostIngestCountdown(null);
                    setProgressState(null);
                    setJobId(null);
                  }}>
                    + Ingest Another Card
                  </button>
                  <button className="btn btn-primary" onClick={() => {
                    setPostIngestCountdown(null);
                    setWorkspaceSubTab('shoot_list');
                  }}>
                    Go to Shoot List →
                  </button>
                </div>
              </div>
            )}
                </div>
              </div>
            )}
            
            {workspaceSubTab === 'transcode' && (
              <div style={{ flex: 1, overflowY: 'auto', padding: '2rem 2.5rem' }}>
                <div className="panel" style={{ borderTop: 'none', borderRadius: 0, minHeight: '100%', marginBottom: 0 }}>
                  <div className="panel-header" style={{ marginBottom: '1rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <RefreshCw size={24} className="panel-header-icon" />
                      <h2>Post-Ingest Transcode</h2>
                    </div>
                  </div>
              {/* Kelompok ATAS: Preview on Gallery */}
              <div style={{ background: 'rgba(0,0,0,0.2)', padding: '1.5rem', borderRadius: '8px', marginBottom: '2rem', border: '1px solid var(--border-color)' }}>
                <h3 style={{ marginBottom: '1rem', color: 'var(--accent)', fontSize: '1.1rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }}><Image size={20} /> Preview on Gallery (Stills & LUT)</h3>
                
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1.5rem', marginBottom: '1.5rem' }}>
                  <div className="form-group" style={{ margin: 0 }}>
                    <label style={{ fontWeight: 'bold' }}>Select Card:</label>
                    <select 
                      value={selectedPreviewCard} 
                      onChange={e => {
                        setSelectedPreviewCard(e.target.value);
                        setSelectedPreviewClip("");
                      }}
                      style={{ width: '100%', padding: '0.75rem', background: '#1c1c1e', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '6px' }}
                    >
                      <option value="">-- Select Card --</option>
                      {availableCards.map(card => (
                        <option key={card} value={card}>{card}</option>
                      ))}
                      {availableCards.length === 0 && <option value="">No Cards Available</option>}
                    </select>
                  </div>

                  <div className="form-group" style={{ margin: 0 }}>
                    <label style={{ fontWeight: 'bold' }}>Select File / Clip (Optional):</label>
                    <select 
                      value={selectedPreviewClip} 
                      onChange={e => setSelectedPreviewClip(e.target.value)}
                      disabled={!selectedPreviewCard}
                      style={{ width: '100%', padding: '0.75rem', background: '#1c1c1e', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '6px', opacity: !selectedPreviewCard ? 0.6 : 1 }}
                    >
                      <option value="">-- All Clips in Card --</option>
                      {clips
                        .filter(c => {
                          const card = c.card || "";
                          const cClean = card.replace(/ /g, '_');
                          const targetClean = (selectedPreviewCard || "").replace(/ /g, '_');
                          return cClean === targetClean || (projectCode && `${projectCode}_${cClean}` === targetClean) || (!c.card && (c.ingested_path || "").includes(`/${selectedPreviewCard}/`));
                        })
                        .map((c, i) => (
                          <option key={i} value={c.name}>{c.name}</option>
                        ))
                      }
                    </select>
                  </div>
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.6rem', borderBottom: '1px solid rgba(255,255,255,0.08)', paddingBottom: '0.4rem' }}>
                  <div style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--text-main)', display: 'flex', alignItems: 'center', gap: '6px' }}>
                    <span>🎨 3D LUT Library</span>
                    <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)', fontWeight: 500 }}>
                      ({availableLuts.length} .cube files loaded)
                    </span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={handleOpenLutFolder}
                      style={{ padding: '0.25rem 0.6rem', fontSize: '0.72rem', display: 'flex', alignItems: 'center', gap: '4px' }}
                      title={`Open default LUT folder (${lutLibraryPath || (navigator.userAgent.indexOf('Mac') > -1 ? '~/Movies/LoaderFlow_LUTs' : '~/Videos/LoaderFlow_LUTs')})`}
                    >
                      📁 Open LUT Folder
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => fetchLuts(true)}
                      disabled={isLutRefreshing}
                      style={{ padding: '0.25rem 0.6rem', fontSize: '0.72rem', display: 'flex', alignItems: 'center', gap: '4px' }}
                      title="Rescan LUT folder immediately"
                    >
                      <span style={{ display: 'inline-block', transform: isLutRefreshing ? 'rotate(360deg)' : 'none', transition: 'transform 0.5s ease' }}>🔄</span>
                      {isLutRefreshing ? 'Rescanning...' : 'Rescan'}
                    </button>
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1.5rem' }}>
                  <div className="form-group">
                    <label>
                      3D LUT 1 (.cube) <span style={{ color: 'var(--text-muted)', marginLeft: '0.5rem' }}>(For Stills Preview)</span>
                    </label>
                    <div className="input-row" style={{ flexDirection: 'column', alignItems: 'stretch' }}>
                      <select 
                        className="form-control"
                        onFocus={() => fetchLuts()}
                        onMouseDown={() => fetchLuts()}
                        value={lutDir && !availableLuts.find(l => l.path === lutDir) ? 'custom_file' : lutDir} 
                        onChange={(e) => {
                          const val = e.target.value;
                          if (val === 'custom_file') openPicker('lut');
                          else setLutDir(val);
                        }}
                        style={{ width: '100%', padding: '0.75rem', background: '#1c1c1e', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '6px' }}
                      >
                        <option value="">None (Optional)</option>
                        {availableLuts.map((lut, i) => (
                          <option key={i} value={lut.path}>{lut.name}</option>
                        ))}
                        <option value="custom_file">Custom LUT File...</option>
                      </select>
                      {lutDir && !availableLuts.find(l => l.path === lutDir) && (
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '0.5rem' }}>
                          <input type="text" autoComplete="off" spellCheck="false" value={lutDir} readOnly style={{ flex: 1, fontSize: '0.8rem', padding: '0.5rem' }} />
                          <button className="btn btn-secondary" onClick={() => openPicker('lut')}>Browse</button>
                          <button className="btn btn-secondary" onClick={() => setLutDir('')}>Clear</button>
                        </div>
                      )}
                    </div>
                  </div>
                  <div className="form-group">
                    <label>Compare 3D LUT 2 (.cube) (Optional)</label>
                    <div className="input-row" style={{ flexDirection: 'column', alignItems: 'stretch' }}>
                      <select 
                        className="form-control"
                        onFocus={() => fetchLuts()}
                        onMouseDown={() => fetchLuts()}
                        value={lut2Dir && !availableLuts.find(l => l.path === lut2Dir) ? 'custom_file' : lut2Dir} 
                        onChange={(e) => {
                          const val = e.target.value;
                          if (val === 'custom_file') openPicker('lut2');
                          else setLut2Dir(val);
                        }}
                        style={{ width: '100%', padding: '0.75rem', background: '#1c1c1e', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '6px' }}
                      >
                        <option value="">None (Optional)</option>
                        {availableLuts.map((lut, i) => (
                          <option key={i} value={lut.path}>{lut.name}</option>
                        ))}
                        <option value="custom_file">Custom LUT File...</option>
                      </select>
                      {lut2Dir && !availableLuts.find(l => l.path === lut2Dir) && (
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '0.5rem' }}>
                          <input type="text" autoComplete="off" spellCheck="false" value={lut2Dir} readOnly style={{ flex: 1, fontSize: '0.8rem', padding: '0.5rem' }} />
                          <button className="btn btn-secondary" onClick={() => openPicker('lut2')}>Browse</button>
                          <button className="btn btn-secondary" onClick={() => setLut2Dir('')}>Clear</button>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
                
                <div className="form-group" style={{ marginTop: '1.5rem', display: 'flex', flexDirection: 'column', alignItems: 'flex-start' }}>
                  <button 
                    className="btn btn-secondary" 
                    style={{ padding: '0.75rem 1.5rem', fontWeight: 'bold', display: 'inline-block' }} 
                    onClick={handlePreviewStills} 
                    disabled={progressState?.status === 'running' || isSyncing || !selectedPreviewCard}
                  >
                    👁️ {selectedPreviewClip ? `Preview Still (${selectedPreviewClip})` : 'Create Preview Still (All Clips)'}
                  </button>
                  <p style={{ fontSize: '12px', color: 'var(--text-muted)', marginTop: '8px' }}>
                    {selectedPreviewClip 
                      ? 'Extracts still for this single clip and opens split-screen viewer instantly.' 
                      : 'Extracts stills with LUT applied immediately without transcoding the video.'}
                  </p>
                </div>
              </div>

              {/* Kelompok BAWAH: Render Transcode */}
              <div style={{ background: 'rgba(0,0,0,0.2)', padding: '1.5rem', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
                  <h3 style={{ color: 'var(--accent)', fontSize: '1.1rem', margin: 0 }}>⚙️ Render Transcode</h3>
                </div>
                
              {isTranscodeStandalone ? (
                <div style={{ background: 'rgba(255, 193, 7, 0.05)', padding: '1.5rem', borderRadius: '8px', border: '1px solid var(--warning)', marginBottom: '2rem' }}>
                  <h3 style={{ marginBottom: '1rem', color: 'var(--warning)', fontSize: '1.1rem' }}>⚡ Standalone Transcode (Single File)</h3>
                  <div className="form-group" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '1rem' }}>
                    <div>
                      <label>Select Card</label>
                      <select 
                        value={standaloneTranscodeCard}
                        onChange={(e) => setStandaloneTranscodeCard(e.target.value)}
                        style={{ width: '100%', padding: '0.75rem', background: '#1c1c1e', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '6px' }}
                      >
                        <option value="">-- Select Card --</option>
                        {availableCards.map(card => (
                          <option key={card} value={card}>{card}</option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label>Source Video File</label>
                      <select 
                        value={standaloneTranscodeSrc}
                        onChange={(e) => setStandaloneTranscodeSrc(e.target.value)}
                        disabled={!standaloneTranscodeCard}
                        style={{ width: '100%', padding: '0.75rem', background: '#1c1c1e', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '6px' }}
                      >
                        <option value="">{isStandaloneFilesLoading ? "Loading..." : (standaloneCardFiles.length > 0 ? "-- Select a single video file --" : (standaloneTranscodeCard ? "No video files found" : "Select card first"))}</option>
                        {standaloneCardFiles.map((file, i) => (
                          <option key={i} value={file.path} title={file.rel_path}>{file.name}</option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label>Embedded LUT</label>
                      <select 
                        onFocus={() => fetchLuts()}
                        onMouseDown={() => fetchLuts()}
                        value={standaloneLut === 'custom_file' ? 'custom_file' : standaloneLut}
                        onChange={(e) => {
                          const val = e.target.value;
                          if (val === 'custom_file') openPicker('standalone_lut');
                          else setStandaloneLut(val);
                        }}
                        style={{ width: '100%', padding: '0.75rem', background: '#1c1c1e', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '6px' }}
                      >
                        <option value="">None (As Source)</option>
                        {availableLuts.map((lut, i) => (
                          <option key={i} value={lut.path}>{lut.name}</option>
                        ))}
                        <option value="custom_file">Custom LUT File...</option>
                      </select>
                      {standaloneLut && !availableLuts.find(l => l.path === standaloneLut) && (
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '0.5rem' }}>
                          <input type="text" autoComplete="off" spellCheck="false" value={standaloneLut} readOnly style={{ flex: 1, fontSize: '0.75rem', padding: '0.3rem' }} />
                          <button className="btn btn-secondary" style={{ padding: '0.3rem', fontSize: '0.75rem' }} onClick={() => openPicker('standalone_lut')}>Browse</button>
                          <button className="btn btn-secondary" style={{ padding: '0.3rem', fontSize: '0.75rem' }} onClick={() => setStandaloneLut('')}>Clear</button>
                        </div>
                      )}
                    </div>
                  </div>
                  
                  <div style={{ display: 'flex', gap: '1.5rem', marginTop: '1.5rem', marginBottom: '1.5rem', color: 'var(--text-muted)', fontSize: '0.875rem', flexWrap: 'wrap', alignItems: 'center' }}>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                      Resolution:
                      <select value={transcodeResolution} onChange={(e) => setTranscodeResolution(e.target.value)} style={{ padding: '0.35rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}>
                        <option value="720p">HD (720p)</option>
                        <option value="1080p">FHD (1080p)</option>
                        <option value="2k">2K</option>
                        <option value="4k">4K</option>
                        <option value="same">Same as Source</option>
                      </select>
                    </label>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                      Codec:
                      <select 
                        value={transcodeQuality} 
                        onChange={(e) => {
                          const val = e.target.value;
                          setTranscodeQuality(val);
                          if (val === 'prores_proxy' || val === 'dnxhr_lb') {
                            setTranscodeResolution('1080p');
                          } else {
                            setTranscodeResolution('same');
                          }
                        }} 
                        style={{ padding: '0.35rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}
                      >
                        <optgroup label="Offline Editing (Proxy)">
                          <option value="prores_proxy">ProRes Proxy</option>
                          <option value="dnxhr_lb">DNxHR LB</option>
                          <option value="h264_proxy">H.264 (Low Bitrate)</option>
                        </optgroup>
                        <optgroup label="Online/Delivery (High Quality)">
                          <option value="prores_422">ProRes 422</option>
                          <option value="prores_422hq">ProRes 422 HQ</option>
                          <option value="dnxhr_sq">DNxHR SQ</option>
                          <option value="dnxhr_hqx">DNxHR HQX (10-bit)</option>
                          <option value="h265_hq">H.265 (High Bitrate)</option>
                        </optgroup>
                      </select>
                    </label>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', color: burnInMetadata ? '#fba84a' : 'inherit' }} title="Burn-in Clip Name & Timecode overlay onto Proxy Video">
                      <input 
                        type="checkbox" 
                        checked={burnInMetadata} 
                        onChange={(e) => handleBurnInChange(e.target.checked)} 
                      />
                      <span>🔥 Burn-in Metadata</span>
                    </label>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', color: embedSyncAudio ? '#10b981' : 'inherit' }} title="Embed Synchronized Audio directly into Proxy Video (Automatically active when synced audio is detected)">
                      <input 
                        type="checkbox" 
                        checked={embedSyncAudio} 
                        onChange={(e) => handleEmbedSyncAudioChange(e.target.checked)} 
                      />
                      <span style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                        🎙️ Embed Sync Audio
                        {syncedClipsCount > 0 ? (
                          <span style={{ fontSize: '0.68rem', padding: '1px 6px', borderRadius: '4px', background: 'rgba(16, 185, 129, 0.15)', color: '#10b981', border: '1px solid rgba(16, 185, 129, 0.3)', fontWeight: 600 }}>
                            {syncedClipsCount} Synced
                          </span>
                        ) : (
                          <span style={{ fontSize: '0.68rem', padding: '1px 6px', borderRadius: '4px', background: 'rgba(148, 163, 184, 0.1)', color: '#94a3b8', border: '1px solid rgba(148, 163, 184, 0.2)', fontWeight: 500 }}>
                            No Sync Audio
                          </span>
                        )}
                      </span>
                    </label>
                  </div>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', alignItems: 'flex-end', marginTop: '1.5rem' }}>
                    <button className="btn btn-primary" onClick={handleTranscodeSingle} disabled={progressState?.status === 'running' || !standaloneTranscodeSrc || !destDir} style={{ fontWeight: 'bold', minWidth: '220px' }}>
                      <span style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                        <Clapperboard size={16} /> TRANSCODE
                      </span>
                    </button>
                    <button className="btn" onClick={() => setIsTranscodeStandalone(false)} style={{ background: 'var(--warning)', color: 'black', fontWeight: 'bold', minWidth: '220px' }}>
                      <span style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                        <Clapperboard size={16} /> SINGLE TRANSCODE
                      </span>
                    </button>
                  </div>
                </div>
              ) : (
                <>
                <div style={{ display: 'flex', gap: '1.5rem', marginBottom: '1.5rem', color: 'var(--text-muted)', fontSize: '0.875rem', flexWrap: 'wrap', alignItems: 'center' }}>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                    Resolution:
                    <select value={transcodeResolution} onChange={(e) => setTranscodeResolution(e.target.value)} style={{ padding: '0.35rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}>
                      <option value="720p">HD (720p)</option>
                      <option value="1080p">FHD (1080p)</option>
                      <option value="2k">2K</option>
                      <option value="4k">4K</option>
                      <option value="same">Same as Source</option>
                    </select>
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                    Codec:
                    <select 
                      value={transcodeQuality} 
                      onChange={(e) => {
                        const val = e.target.value;
                        setTranscodeQuality(val);
                        if (val === 'prores_proxy' || val === 'dnxhr_lb') {
                          setTranscodeResolution('1080p');
                        } else {
                          setTranscodeResolution('same');
                        }
                      }} 
                      style={{ padding: '0.35rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}
                    >
                      <optgroup label="Apple ProRes">
                        <option value="prores_proxy">ProRes Proxy</option>
                        <option value="prores_lt">ProRes 422 LT</option>
                        <option value="prores_sq">ProRes 422</option>
                        <option value="prores_hq">ProRes 422 HQ</option>
                        <option value="prores_4444">ProRes 4444</option>
                      </optgroup>
                      <optgroup label="Avid DNxHR">
                        <option value="dnxhr_lb">DNxHR LB (Proxy)</option>
                        <option value="dnxhr_sq">DNxHR SQ (LT)</option>
                        <option value="dnxhr_hq">DNxHR HQ (SQ)</option>
                        <option value="dnxhr_hqx">DNxHR HQX (HQ)</option>
                        <option value="dnxhr_444">DNxHR 444 (4444)</option>
                      </optgroup>
                    </select>
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                    Proxy Structure:
                    <select value={proxyStructure} onChange={(e) => setProxyStructure(e.target.value)} style={{ padding: '0.35rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}>
                      <option value="flat">Flat (1 folder)</option>
                      <option value="by_card">By Card (e.g. Card_A/)</option>
                      <option value="by_scene_take">By Scene & Take (Smart Symlink)</option>
                    </select>
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                    Stills Structure:
                    <select value={stillsStructure} onChange={(e) => setStillsStructure(e.target.value)} style={{ padding: '0.35rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}>
                      <option value="flat">Flat (1 folder)</option>
                      <option value="by_card">By Card (e.g. Card_A/)</option>
                      <option value="by_scene_take">By Scene & Take</option>
                    </select>
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }} data-tooltip={t('tooltips').thermalSafe}>
                    <input type="checkbox" checked={thermalSafe} onChange={(e) => setThermalSafe(e.target.checked)} />
                    {t('thermalSafeLabel')}
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', color: burnInMetadata ? '#fba84a' : 'inherit' }} title="Burn-in Clip Name & Timecode overlay onto Proxy Video">
                    <input 
                      type="checkbox" 
                      checked={burnInMetadata} 
                      onChange={(e) => handleBurnInChange(e.target.checked)} 
                    />
                    <span>🔥 Burn-in Metadata</span>
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', color: embedSyncAudio ? '#10b981' : 'inherit' }} title="Embed Synchronized Audio directly into Proxy Video (Automatically active when synced audio is detected)">
                    <input 
                      type="checkbox" 
                      checked={embedSyncAudio} 
                      onChange={(e) => handleEmbedSyncAudioChange(e.target.checked)} 
                    />
                    <span style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                      🎙️ Embed Sync Audio
                      {syncedClipsCount > 0 ? (
                        <span style={{ fontSize: '0.68rem', padding: '1px 6px', borderRadius: '4px', background: 'rgba(16, 185, 129, 0.15)', color: '#10b981', border: '1px solid rgba(16, 185, 129, 0.3)', fontWeight: 600 }}>
                          {syncedClipsCount} Synced
                        </span>
                      ) : (
                        <span style={{ fontSize: '0.68rem', padding: '1px 6px', borderRadius: '4px', background: 'rgba(148, 163, 184, 0.1)', color: '#94a3b8', border: '1px solid rgba(148, 163, 184, 0.2)', fontWeight: 500 }}>
                          No Sync Audio
                        </span>
                      )}
                    </span>
                  </label>
                </div>

                {/* Dedicated Unified Auto-Rename Box with Visual Tag Builder */}
                <div style={{
                  background: renameProxy ? 'rgba(234, 88, 12, 0.08)' : 'rgba(255, 255, 255, 0.02)',
                  border: renameProxy ? '1px solid rgba(234, 88, 12, 0.35)' : '1px solid var(--border-color)',
                  borderRadius: '8px',
                  padding: '0.9rem 1.1rem',
                  marginBottom: '1.25rem',
                  transition: 'all 0.2s ease'
                }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.75rem' }}>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', cursor: 'pointer', margin: 0 }}>
                      <input 
                        type="checkbox" 
                        checked={renameProxy} 
                        onChange={(e) => setRenameProxy(e.target.checked)} 
                        style={{ accentColor: 'var(--accent)', cursor: 'pointer', width: '16px', height: '16px' }}
                      />
                      <span style={{ fontWeight: 'bold', color: renameProxy ? 'var(--accent)' : 'var(--text-main)', fontSize: '0.9rem' }}>
                        Auto-Rename Proxy (Tag Pattern)
                      </span>
                    </label>
                    <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                      Tag order from left to right. Empty tags in Shoot List are automatically skipped.
                    </span>
                  </div>

                  {renameProxy && (
                    <div style={{ marginTop: '0.85rem', paddingTop: '0.85rem', borderTop: '1px solid rgba(234, 88, 12, 0.2)' }}>
                      {renderTagPatternBuilder(false)}
                    </div>
                  )}
                </div>

                <div className="form-group">
                  <label>Transcode Engine</label>
                  <div className="input-row" style={{ gap: '1.5rem', color: 'var(--text-muted)' }}>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                      <input type="checkbox" name="engine" value="ffmpeg" checked={engine === 'ffmpeg'} onChange={() => setEngine('ffmpeg')} />
                      FFmpeg (Fast, Standard)
                    </label>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                      <input type="checkbox" name="engine" value="resolve" checked={engine === 'resolve'} onChange={() => setEngine('resolve')} />
                      DaVinci Resolve (All RAW Formats)
                    </label>
                  </div>
                </div>

                {availableCards.length > 0 && (
                  <div className="form-group" style={{ marginTop: '1rem' }}>
                    <label>Cards to Transcode</label>
                    <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
                      <button className="btn btn-secondary" style={{ padding: '0.2rem 0.5rem', fontSize: '0.8rem' }} onClick={() => setSelectedCards(availableCards)}>Select All</button>
                      <button className="btn btn-secondary" style={{ padding: '0.2rem 0.5rem', fontSize: '0.8rem' }} onClick={() => setSelectedCards([])}>Deselect All</button>
                    </div>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', background: 'rgba(15, 23, 42, 0.5)', padding: '1rem', borderRadius: '10px', border: '1px solid var(--border-color)', maxHeight: '300px', overflowY: 'auto' }}>
                      {availableCards.map(card => {
                        const cardLut = cardLutMap[card] || { mode: 'none', path: '' };
                        return (
                          <div key={card} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '1rem', padding: '0.5rem', background: 'rgba(255,255,255,0.02)', borderRadius: '8px' }}>
                            <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', fontSize: '0.9rem' }}>
                              <input type="checkbox" checked={selectedCards.includes(card)} onChange={(e) => {
                                if (e.target.checked) setSelectedCards([...selectedCards, card]);
                                else setSelectedCards(selectedCards.filter(c => c !== card));
                              }} />
                              <span style={{ fontWeight: 'bold' }}>{card}</span>
                            </label>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.8rem', flex: 1, justifyContent: 'flex-end' }}>
                              <span style={{ color: 'var(--text-muted)' }}>Embedded LUT:</span>
                              <select 
                                onFocus={() => fetchLuts()}
                                onMouseDown={() => fetchLuts()}
                                value={cardLut.mode === 'selected' ? cardLut.path : cardLut.mode} 
                                onChange={(e) => {
                                  const val = e.target.value;
                                  if (val === 'none' || val === 'custom') {
                                    setCardLutMap(prev => ({ ...prev, [card]: { ...(prev[card] || {}), mode: val, path: '' } }));
                                  } else {
                                    setCardLutMap(prev => ({ ...prev, [card]: { ...(prev[card] || {}), mode: 'selected', path: val } }));
                                  }
                                }}
                                style={{ padding: '0.2rem', borderRadius: '6px', background: 'var(--bg-color)', color: 'var(--text-color)', border: '1px solid var(--border-color)', flex: 1, maxWidth: '600px' }}
                              >
                                <option value="none">None (As Source)</option>
                                {availableLuts.map((lut, i) => (
                                  <option key={i} value={lut.path}>{lut.name}</option>
                                ))}
                                <option value="custom">Custom LUT File...</option>
                              </select>
                              {cardLut.mode === 'custom' && (
                                <div style={{ display: 'flex', alignItems: 'center', gap: '0.2rem' }}>
                                  <input autoComplete="off" spellCheck="false" 
                                    type="text" 
                                    value={cardLut.path ? cardLut.path.split('/').pop() : ''} 
                                    title={cardLut.path}
                                    readOnly 
                                    placeholder="Select LUT..." 
                                    style={{ width: '120px', fontSize: '0.75rem', padding: '0.2rem', borderRadius: '6px' }} 
                                  />
                                  <button className="btn btn-secondary" style={{ padding: '0.2rem 0.4rem', fontSize: '0.75rem', borderRadius: '6px' }} onClick={() => {
                                    openPicker('lut_card_' + card);
                                  }}>Browse</button>
                                </div>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '1.5rem', marginBottom: '1rem' }}>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', fontWeight: 'bold' }} data-tooltip={t('tooltips').skipTranscoded}>
                    <input type="checkbox" checked={skipExisting} onChange={e => setSkipExisting(e.target.checked)} />
                    {t('skipAlreadyTranscodedLabel')}
                  </label>
                </div>

                <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', alignItems: 'flex-start' }}>
                  {/* Card Pairing UI */}
                  <div style={{ flex: 1, minWidth: '300px', background: 'rgba(0,0,0,0.2)', padding: '1rem', borderRadius: '10px', border: '1px solid var(--border-color)' }}>
                    <div style={{ fontSize: '0.85rem', fontWeight: 'bold', marginBottom: '0.75rem', color: 'var(--accent)' }}>🎙️ Sync Audio — Card Pairing</div>
                    <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '0.75rem' }}>Pair Video Card with Audio Card. Sync is executed strictly within designated pairs.</div>
                    {syncPairs.map((pair, idx) => (
                      <div key={idx} style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', marginBottom: '0.5rem' }}>
                        <select
                          value={pair.videoCard}
                          onChange={e => setSyncPairs(prev => prev.map((p, i) => i === idx ? {...p, videoCard: e.target.value} : p))}
                          style={{ flex: 1, padding: '0.35rem', background: '#1c1c1e', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '6px', fontSize: '0.8rem' }}
                        >
                          <option value="">-- Video Card --</option>
                          {availableCards.map(c => <option key={c} value={c}>{c}</option>)}
                        </select>
                        <span style={{ color: 'var(--text-muted)', fontWeight: 'bold' }}>↔</span>
                        <select
                          value={pair.audioCard}
                          onChange={e => setSyncPairs(prev => prev.map((p, i) => i === idx ? {...p, audioCard: e.target.value} : p))}
                          style={{ flex: 1, padding: '0.35rem', background: '#1c1c1e', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '6px', fontSize: '0.8rem' }}
                        >
                          <option value="">-- Audio Card --</option>
                          {audioCards.map(c => <option key={c} value={c}>{c}</option>)}
                        </select>
                        <button
                          className="btn btn-secondary"
                          style={{ padding: '0.25rem 0.5rem', fontSize: '0.75rem', color: 'var(--danger)', borderColor: 'var(--danger)' }}
                          onClick={() => setSyncPairs(prev => prev.filter((_, i) => i !== idx))}
                          disabled={syncPairs.length <= 1}
                        >✕</button>
                      </div>
                    ))}
                    <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.5rem' }}>
                      <button className="btn btn-secondary" style={{ fontSize: '0.78rem', padding: '0.3rem 0.6rem' }} onClick={() => setSyncPairs(prev => [...prev, { videoCard: '', audioCard: '' }])}>+ Add Pair</button>
                      <button className="btn btn-secondary" onClick={handleAutoSyncAudio} disabled={progressState?.status === 'running' || clips.length === 0} style={{ borderColor: '#3b82f6', color: '#3b82f6', fontWeight: 'bold', fontSize: '0.85rem' }}>
                        🔊 Sync Audio
                      </button>
                    </div>
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', alignItems: 'flex-end', marginTop: '1.5rem' }}>
                    <button className="btn btn-primary" onClick={handleTranscode} disabled={progressState?.status === 'running' || clips.length === 0} style={{ fontWeight: 'bold', minWidth: '220px' }}>
                      <span style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                        <div style={{ display: 'flex' }}>
                          <Clapperboard size={16} /><Clapperboard size={16} style={{ marginLeft: '-8px' }} />
                        </div>
                        BATCH TRANSCODE
                      </span>
                    </button>
                    <button className="btn btn-secondary" onClick={() => setIsTranscodeStandalone(true)} style={{ fontWeight: 'bold', minWidth: '220px', background: 'transparent', borderColor: '#333' }}>
                      <span style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                        <Clapperboard size={16} /> SINGLE TRANSCODE
                      </span>
                    </button>
                  </div>
                </div>
                
                {syncReport && (syncReport.unmatched_clips?.length > 0 || syncReport.error_clips?.length > 0 || syncReport.synced_clips?.length > 0) && (
                  <div style={{ marginTop: '20px', padding: '15px', background: '#000000', borderRadius: '6px', border: '1px solid #1f2937', fontFamily: 'monospace' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid #00ff00', paddingBottom: '6px', marginBottom: '10px' }}>
                      <h3 style={{ color: '#00ff00', margin: 0, fontSize: '14px', textTransform: 'uppercase' }}>[ SYSTEM LOG: Sync Result ]</h3>
                      <button 
                        type="button"
                        onClick={() => setSyncReport(null)}
                        style={{ 
                          background: '#111827', 
                          border: '1px solid #374151', 
                          color: '#9ca3af', 
                          fontSize: '11px', 
                          padding: '2px 8px', 
                          borderRadius: '4px', 
                          cursor: 'pointer',
                          fontWeight: 'bold',
                          transition: 'all 0.15s ease'
                        }}
                        onMouseEnter={e => { e.currentTarget.style.color = '#fff'; e.currentTarget.style.borderColor = '#00ff00'; }}
                        onMouseLeave={e => { e.currentTarget.style.color = '#9ca3af'; e.currentTarget.style.borderColor = '#374151'; }}
                        title="Dismiss Sync Result Log"
                      >
                        ✕ DISMISS LOG
                      </button>
                    </div>
                    
                    <div style={{ maxHeight: '240px', overflowY: 'auto', paddingRight: '4px' }}>
                      {syncReport.synced_clips?.length > 0 && (
                        <div style={{ marginTop: '5px' }}>
                          <div style={{ color: '#00ff00', fontWeight: 'bold', marginBottom: '8px' }}>&gt; STATUS: MATCHED ({syncReport.synced_clips.length} Synced OK)</div>
                          {syncReport.synced_clips.map((item, idx) => (
                            <div key={`s-${idx}`} style={{ color: '#88cc88', marginLeft: '10px', fontSize: '13px' }}>
                              - [OK] {item.clip} ↔ {item.wav}
                            </div>
                          ))}
                        </div>
                      )}
                      
                      {syncReport.unmatched_clips?.length > 0 && (
                        <div style={{ marginTop: '15px' }}>
                          <div style={{ color: '#00ff00', fontWeight: 'bold', marginBottom: '8px' }}>&gt; STATUS: JOMBLO ({syncReport.unmatched_clips.length} No Matching WAV Found)</div>
                          {syncReport.unmatched_clips.map((item, idx) => (
                            <div key={`u-${idx}`} style={{ color: '#88cc88', marginLeft: '10px', fontSize: '13px' }}>
                              - {item.clip}
                            </div>
                          ))}
                        </div>
                      )}

                      {syncReport.error_clips?.length > 0 && (
                        <div style={{ marginTop: '15px' }}>
                          <div style={{ color: '#ff0000', fontWeight: 'bold', marginBottom: '8px' }}>&gt; STATUS: CRITICAL ERROR ({syncReport.error_clips.length} Corrupt/Failed)</div>
                          {syncReport.error_clips.map((item, idx) => (
                            <div key={`e-${idx}`} style={{ color: '#ff6666', marginLeft: '10px', fontSize: '13px' }}>
                              - [FATAL] {item.clip}: {item.reason}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                )}
                </>
              )}
              </div>
            {progressState && (progressState.overall_status === 'running' || progressState.overall_status === 'error' || progressState.status === 'running' || progressState.status === 'error') && progressState.progress !== undefined && (
              <div className="progress-container" style={{ marginTop: '1.5rem' }}>
                <div className="progress-text">
                  <span>
                    {progressState.description}
                    {progressState.eta && <span style={{ marginLeft: '10px', color: '#ffb86c', fontWeight: 'bold' }}>| ETA: {progressState.eta}</span>}
                  </span>
                  <span>{Math.round(progressState.progress)}%</span>
                </div>
                <div className="progress-bar-bg">
                  <div 
                    className="progress-bar-fill" 
                    style={{ width: `${progressState.progress || 0}%`, background: progressState.status === 'error' || progressState.overall_status === 'error' ? 'var(--danger)' : 'var(--accent)' }}
                  ></div>
                </div>
                
                {progressState.transcode_log && progressState.transcode_log.length > 0 && (
                  <div style={{ marginTop: '15px', padding: '15px', background: '#000000', borderRadius: '6px', border: '1px solid #1f2937', fontFamily: 'monospace', maxHeight: '200px', overflowY: 'auto' }}>
                    <h4 style={{ color: '#00ff00', marginTop: 0, marginBottom: '10px', borderBottom: '1px solid #00ff00', paddingBottom: '5px', fontSize: '13px' }}>[ TRANSCODE LOG: {progressState.transcode_log.length} CLIPS PROCESSED ]</h4>
                    {progressState.transcode_log.map((logItem, lIdx) => (
                      <div key={`tlog-${lIdx}`} style={{ color: logItem.status === 'success' ? '#88cc88' : logItem.status === 'skipped' ? '#cccccc' : '#ff6666', fontSize: '12px', marginBottom: '4px' }}>
                        <span style={{ color: logItem.status === 'success' ? '#00ff00' : logItem.status === 'skipped' ? '#ffffff' : '#ff0000', fontWeight: 'bold' }}>
                          [{logItem.status.toUpperCase()}]
                        </span> {logItem.clip}
                      </div>
                    ))}
                  </div>
                )}
                {progressState.status === 'running' && (
                  <button className="btn btn-secondary" onClick={handleCancelTranscode} style={{ marginTop: '0.5rem', padding: '0.3rem 0.6rem', fontSize: '0.8rem', borderColor: 'var(--danger)', color: 'var(--danger)' }}>
                    ⏹ Stop Transcode
                  </button>
                )}
                {(progressState.status === 'error' || progressState.status === 'completed') && (
                  <button className="btn btn-secondary" onClick={() => { setProgressState(null); setJobId(null); }} style={{ marginTop: '0.5rem', padding: '0.3rem 0.6rem', fontSize: '0.8rem', borderColor: '#4b5563', color: 'var(--text-main)' }}>
                    ✕ Dismiss
                  </button>
                )}
              </div>
            )}
              </div>
              </div>
            )}
            {workspaceSubTab === 'shoot_list' && clips.length === 0 && (
              <div style={{ flex: 1, overflowY: 'auto', padding: '2rem 2.5rem' }}>
                <div className="panel" style={{ borderTop: 'none', borderRadius: 0, minHeight: '100%', marginBottom: 0 }}>
                  <p className="text-muted font-mono">NO CLIPS AVAILABLE. GO TO WORKSPACE SETUP TO INGEST CARDS.</p>
                </div>
              </div>
            )}

            {workspaceSubTab === 'shoot_list' && clips.length > 0 && (
              <div style={{ flex: 1, display: 'flex', flexDirection: 'column', height: '100%', overflow: 'hidden' }}>
            {(() => {
              // Extract all unique card names and locations for filtering
              const getClipDate = (c) => c.shoot_date || shootDate || 'Unknown Date';
              const allDates = Array.from(new Set(clips.map(c => getClipDate(c)))).sort();

              const filteredClipsByDate = shootListFilterDate 
                ? clips.filter(c => getClipDate(c) === shootListFilterDate)
                : clips;

              const allCardNames = Array.from(new Set(filteredClipsByDate.map(c => c.card || c.camera_brand || "Unknown Card")));
              const allLocations = Array.from(new Set(filteredClipsByDate.map(c => c.location).filter(Boolean))).sort();

              // Filter clips by structured discrete fields + card filter
              const query = shootListSearchQuery.toLowerCase().trim();
              const filteredClips = filteredClipsByDate.filter(clip => {
                const cardName = clip.card || clip.camera_brand || "Unknown Card";
                const matchesCard = shootListCardFilter === 'ALL' || cardName === shootListCardFilter;
                if (!matchesCard) return false;

                if (shootListFilterLocation && clip.location !== shootListFilterLocation) return false;
                if (shootListFilterScene && (!clip.scene || !String(clip.scene).toLowerCase().startsWith(shootListFilterScene.toLowerCase().trim()))) return false;
                if (shootListFilterShot && (!clip.shot || !String(clip.shot).toLowerCase().includes(shootListFilterShot.toLowerCase().trim()))) return false;
                if (shootListFilterTake && (!clip.take || !String(clip.take).toLowerCase().includes(shootListFilterTake.toLowerCase().trim()))) return false;
                if (shootListFilterRating && clip.rating !== shootListFilterRating) return false;
                if (shootListFilterIntExt && clip.int_ext !== shootListFilterIntExt) return false;
                if (shootListProxyFilter === 'proxied' && !(clip.proxy_path || clip.proxy_path_symlink)) return false;
                if (shootListProxyFilter === 'unprocessed' && (clip.proxy_path || clip.proxy_path_symlink)) return false;

                if (query) {
                  const matchName = clip.name && clip.name.toLowerCase().includes(query);
                  const matchNotes = clip.notes && clip.notes.toLowerCase().includes(query);
                  const matchCard = cardName.toLowerCase().includes(query);
                  const matchLoc = clip.location && clip.location.toLowerCase().includes(query);
                  if (!matchName && !matchNotes && !matchCard && !matchLoc) return false;
                }

                return true;
              });

              // Check if any filter is active for reset button
              const isAnyFilterActive = shootListFilterDate || shootListCardFilter !== 'ALL' || shootListSearchQuery || shootListFilterScene || shootListFilterShot || shootListFilterTake || shootListFilterRating || shootListFilterLocation || shootListFilterIntExt || shootListProxyFilter !== 'all';

              const resetAllFilters = () => {
                setShootListFilterDate('');
                setShootListCardFilter('ALL');
                setShootListSearchQuery('');
                setShootListFilterScene('');
                setShootListFilterShot('');
                setShootListFilterTake('');
                setShootListFilterRating('');
                setShootListFilterLocation('');
                setShootListFilterIntExt('');
                setShootListProxyFilter('all');
              };

              // Group filtered clips by Card
              const groupedClips = filteredClips.reduce((acc, clip) => {
                const groupKey = clip.card || clip.camera_brand || "Unknown Card";
                if (!acc[groupKey]) acc[groupKey] = [];
                acc[groupKey].push(clip);
                return acc;
              }, {});

              return (
                <>
                  {/* ─── LOCKED SHOOT LIST HEADER (HEATER SHOOT LIST) ─── */}
                  <div style={{ 
                    flexShrink: 0, 
                    background: 'var(--panel-bg)', 
                    padding: '1.25rem 2.5rem 1rem 2.5rem', 
                    borderBottom: '1px solid var(--border-color)',
                    boxShadow: '0 8px 24px rgba(0,0,0,0.6)',
                    zIndex: 40
                  }}>
<div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '1rem', flexWrap: 'wrap', gap: '1rem' }}>
              <div>
                <div className="panel-header" style={{ marginBottom: '0.5rem' }}>
                  <ListVideo size={24} className="panel-header-icon" />
                  <h2>SHOOT LIST ({clips.length} Clips)</h2>
                </div>
                {/* ── MINI READINESS CHIPS ── */}
                {clips.length > 0 && (() => {
                  const n = clips.length;
                  const wEp     = projectType === 'series' ? clips.filter(c => c.episode && c.episode.trim()).length : n;
                  const wSc     = clips.filter(c => c.scene  && String(c.scene).trim()).length;
                  const wSh     = clips.filter(c => c.shot   && String(c.shot).trim()).length;
                  const wRat    = clips.filter(c => c.rating && ['OK','NG','ALT'].includes(c.rating)).length;
                  const wProxy  = clips.filter(c => Boolean(c.proxy_path || c.proxy_path_symlink)).length;
                  const wMissing = n - wProxy;
                  const allOk   = wSc === n && wRat === n && (projectType !== 'series' || wEp === n);
                  const green   = '#04d361';
                  const amber   = 'var(--accent)';
                  const chip = (label, count) => {
                    const ok = count === n;
                    return (
                      <span key={label} style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', fontSize: '11px', fontWeight: 700, padding: '2px 8px', borderRadius: '20px', background: ok ? 'rgba(4,211,97,0.1)' : 'rgba(251,168,74,0.1)', border: `1px solid ${ok ? 'rgba(4,211,97,0.3)' : 'rgba(251,168,74,0.35)'}`, color: ok ? green : amber }}>
                        {ok ? '✅' : '⚠️'} {label} {count}/{n}
                      </span>
                    );
                  };
                  return (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', marginTop: '4px' }}>
                      <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                        {projectType === 'series' && chip('Ep', wEp)}
                        {chip('Scene', wSc)}
                        {chip('Shot', wSh)}
                        {chip('Rating', wRat)}
                        {allOk && <span style={{ fontSize: '11px', fontWeight: 700, color: green, padding: '2px 0' }}>— Complete Data ✅</span>}
                      </div>
                      
                      {/* ── PROXY READINESS FILTER PILLS ── */}
                      <div style={{ display: 'flex', gap: '6px', marginTop: '2px', alignItems: 'center', flexWrap: 'wrap' }}>
                        <span style={{ fontSize: '11px', color: '#9ca3af', fontWeight: 600 }}>Filter Proxy:</span>
                        <button
                          type="button"
                          onClick={() => setShootListProxyFilter('all')}
                          style={{
                            padding: '2px 8px', fontSize: '11px', fontWeight: 700, borderRadius: '4px', cursor: 'pointer',
                            background: shootListProxyFilter === 'all' ? 'var(--accent)' : '#27272a',
                            color: shootListProxyFilter === 'all' ? '#fff' : '#a1a1aa',
                            border: '1px solid #3f3f46'
                          }}
                        >
                          ALL ({n})
                        </button>
                        <button
                          type="button"
                          onClick={() => setShootListProxyFilter('proxied')}
                          style={{
                            padding: '2px 8px', fontSize: '11px', fontWeight: 700, borderRadius: '4px', cursor: 'pointer',
                            background: shootListProxyFilter === 'proxied' ? 'rgba(16, 185, 129, 0.25)' : '#27272a',
                            color: shootListProxyFilter === 'proxied' ? '#34d399' : '#a1a1aa',
                            border: shootListProxyFilter === 'proxied' ? '1px solid #10b981' : '1px solid #3f3f46'
                          }}
                        >
                          🟢 PROXIED ({wProxy})
                        </button>
                        <button
                          type="button"
                          onClick={() => setShootListProxyFilter('unprocessed')}
                          style={{
                            padding: '2px 8px', fontSize: '11px', fontWeight: 700, borderRadius: '4px', cursor: 'pointer',
                            background: shootListProxyFilter === 'unprocessed' ? 'rgba(239, 68, 68, 0.25)' : '#27272a',
                            color: shootListProxyFilter === 'unprocessed' ? '#f87171' : (wMissing > 0 ? '#f87171' : '#a1a1aa'),
                            border: shootListProxyFilter === 'unprocessed' ? '1px solid #ef4444' : '1px solid #3f3f46'
                          }}
                        >
                          {wMissing > 0 ? '⚠️' : '⚪'} UNPROCESSED ({wMissing})
                        </button>

                        {wMissing > 0 && (
                          <button
                            type="button"
                            onClick={() => {
                              setActiveTab(2);
                              setWorkspaceSubTab('transcode');
                            }}
                            className="btn btn-primary btn-sm"
                            style={{
                              padding: '2px 10px', fontSize: '11px', fontWeight: 800, letterSpacing: '0.5px', marginLeft: '6px',
                              boxShadow: '0 0 10px rgba(249, 115, 22, 0.4)'
                            }}
                            title="Open Transcode tab to process remaining clips"
                          >
                            ⚡ BATCH TRANSCODE SISA ({wMissing}) →
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })()}
              </div>
              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center' }}>
                {selectedClips.length > 0 && (
                  <div style={{ position: 'relative' }}>
                    <button 
                      className="btn btn-secondary" 
                      style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }} 
                      onClick={() => setShowMoveMenu(!showMoveMenu)}
                    >
                      🚚 TRANSFER {selectedClips.length} CLIPS...
                    </button>
                    {showMoveMenu && (
                      <>
                        <div 
                          style={{ position: 'fixed', top: 0, left: 0, right: 0, bottom: 0, zIndex: 40 }}
                          onClick={() => setShowMoveMenu(false)}
                        ></div>
                        <div style={{
                          position: 'absolute', top: '100%', left: 0, marginTop: '0.25rem',
                          background: 'var(--bg-main)', border: '1px solid var(--border-color)',
                          borderRadius: '4px', boxShadow: '0 4px 6px rgba(0,0,0,0.3)',
                          zIndex: 50, minWidth: '180px', overflow: 'hidden'
                        }}>
                          <div 
                            style={{ padding: '0.75rem 1rem', cursor: 'pointer', borderBottom: '1px solid var(--border-color)', color: 'var(--text-main)', fontSize: '0.85rem' }}
                            onMouseEnter={e => e.target.style.background = 'rgba(255,255,255,0.1)'}
                            onMouseLeave={e => e.target.style.background = 'transparent'}
                            onClick={() => {
                              setShowMoveMenu(false);
                              setNewProjectType('movie');
                              setNewProjectTitle('');
                              setNewProjectEpisode('');
                              setNewProjectBaseDir('');
                              setIsMovingClips(true);
                              setShowNewProjectModal(true);
                            }}
                          >
                            Create New Project
                          </div>
                          <div 
                            style={{ padding: '0.75rem 1rem', cursor: 'pointer', borderBottom: '1px solid var(--border-color)', color: 'var(--text-main)', fontSize: '0.85rem' }}
                            onMouseEnter={e => e.target.style.background = 'rgba(255,255,255,0.1)'}
                            onMouseLeave={e => e.target.style.background = 'transparent'}
                            onClick={() => {
                              setShowMoveMenu(false);
                              openPicker('move_existing_project');
                            }}
                          >
                            Move to Project...
                          </div>
                        </div>
                      </>
                    )}
                  </div>
                )}
              </div>
            </div>

            {progressState && (progressState.overall_status === 'running' || progressState.overall_status === 'error' || progressState.status === 'running' || progressState.status === 'error') && progressState.progress !== undefined && (
              <div className="progress-container" style={{ marginBottom: '1.5rem' }}>
                <div className="progress-text">
                  <span>{progressState.description}</span>
                  <span>{Math.round(progressState.progress)}%</span>
                </div>
                <div className="progress-bar-bg">
                  <div 
                    className="progress-bar-fill" 
                    style={{ width: `${progressState.progress || 0}%`, background: progressState.status === 'error' || progressState.overall_status === 'error' ? 'var(--danger)' : '' }}
                  ></div>
                </div>
              </div>
            )}

                  {/* ─── STRUCTURED DISCRETE TAG FILTER BAR ─── */}
                  <div style={{ 
                    background: '#18181b', 
                    border: '1px solid #27272a', 
                    borderRadius: '8px', 
                    padding: '14px 16px', 
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '12px'
                  }}>
                    {/* Top Row: Structured Filter Inputs Grid (Matching Search Footage UI) */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))', gap: '8px', alignItems: 'center' }}>
                      {/* Date Filter */}
                      <select 
                        value={shootListFilterDate} 
                        onChange={e => {
                           setShootListFilterDate(e.target.value);
                           setShootListCardFilter('ALL');
                        }}
                        className="input-field"
                        style={{ background: '#09090b', borderColor: '#3f3f46', fontSize: '0.8rem', height: '36px', padding: '0 8px' }}
                      >
                        <option value="">All Dates...</option>
                        {allDates.map(d => (
                          <option key={d} value={d}>{d}</option>
                        ))}
                      </select>

                      {/* Location Filter */}
                      <select 
                        value={shootListFilterLocation} 
                        onChange={e => setShootListFilterLocation(e.target.value)}
                        className="input-field"
                        style={{ background: '#09090b', borderColor: '#3f3f46', fontSize: '0.8rem', height: '36px', padding: '0 8px' }}
                      >
                        <option value="">All Locations...</option>
                        {allLocations.map(loc => (
                          <option key={loc} value={loc}>{loc}</option>
                        ))}
                      </select>

                      {/* Scene Filter */}
                      <input 
                        type="text" 
                        placeholder="Scene (Prefix)..." 
                        value={shootListFilterScene}
                        onChange={e => setShootListFilterScene(e.target.value)}
                        className="input-field"
                        style={{ background: '#09090b', borderColor: '#3f3f46', fontSize: '0.8rem', height: '36px', padding: '0 8px' }}
                      />

                      {/* Shot Filter */}
                      <input 
                        type="text" 
                        placeholder="Shot..." 
                        value={shootListFilterShot}
                        onChange={e => setShootListFilterShot(e.target.value)}
                        className="input-field"
                        style={{ background: '#09090b', borderColor: '#3f3f46', fontSize: '0.8rem', height: '36px', padding: '0 8px' }}
                      />

                      {/* Take Filter */}
                      <input 
                        type="text" 
                        placeholder="Take..." 
                        value={shootListFilterTake}
                        onChange={e => setShootListFilterTake(e.target.value)}
                        className="input-field"
                        style={{ background: '#09090b', borderColor: '#3f3f46', fontSize: '0.8rem', height: '36px', padding: '0 8px' }}
                      />

                      {/* Rating Filter */}
                      <select 
                        value={shootListFilterRating} 
                        onChange={e => setShootListFilterRating(e.target.value)}
                        className="input-field"
                        style={{ background: '#09090b', borderColor: '#3f3f46', fontSize: '0.8rem', height: '36px', padding: '0 8px' }}
                      >
                        <option value="">All Ratings...</option>
                        <option value="OK">⭐ OK (Good Take)</option>
                        <option value="NG">❌ NG (No Good)</option>
                        <option value="ALT">🔄 ALT (Alternative)</option>
                      </select>

                      {/* INT / EXT Filter */}
                      <select 
                        value={shootListFilterIntExt} 
                        onChange={e => setShootListFilterIntExt(e.target.value)}
                        className="input-field"
                        style={{ background: '#09090b', borderColor: '#3f3f46', fontSize: '0.8rem', height: '36px', padding: '0 8px' }}
                      >
                        <option value="">All INT/EXT...</option>
                        <option value="INT">INT</option>
                        <option value="EXT">EXT</option>
                      </select>

                      {/* Global Search Input */}
                      <div style={{ position: 'relative', gridColumn: 'span 2', minWidth: '200px' }}>
                        <Search size={14} style={{ position: 'absolute', left: '10px', top: '50%', transform: 'translateY(-50%)', color: '#71717a' }} />
                        <input 
                          type="text"
                          value={shootListSearchQuery}
                          onChange={(e) => setShootListSearchQuery(e.target.value)}
                          placeholder="Global Search (Name, Notes...)"
                          className="input-field"
                          style={{ 
                            paddingLeft: '30px', 
                            paddingRight: '28px',
                            background: '#09090b', 
                            borderColor: '#3f3f46',
                            fontSize: '0.8rem',
                            height: '36px',
                            width: '100%'
                          }}
                        />
                        {shootListSearchQuery && (
                          <button 
                            onClick={() => setShootListSearchQuery('')}
                            style={{ 
                              position: 'absolute', right: '8px', top: '50%', transform: 'translateY(-50%)',
                              background: 'transparent', border: 'none', color: '#a1a1aa', cursor: 'pointer' 
                            }}
                          >✕</button>
                        )}
                      </div>

                      {/* Reset Button */}
                      {isAnyFilterActive && (
                        <button
                          type="button"
                          onClick={resetAllFilters}
                          className="btn btn-secondary"
                          style={{ height: '36px', fontSize: '0.75rem', padding: '0 12px', background: '#3f3f46', color: '#fff', border: 'none' }}
                        >
                          ✕ Reset
                        </button>
                      )}

                      {/* Sync Stills & Deduplicate Button */}
                      <button
                        type="button"
                        onClick={handleRegenerateStills}
                        className="btn btn-secondary"
                        title="Re-extract missing thumbnails and clean up duplicate clip entries across the project"
                        style={{ height: '36px', fontSize: '0.75rem', padding: '0 12px', background: '#1e293b', color: '#38bdf8', border: '1px solid #0284c7' }}
                        onMouseEnter={e => { e.currentTarget.style.background = '#0284c7'; e.currentTarget.style.color = '#fff'; }}
                        onMouseLeave={e => { e.currentTarget.style.background = '#1e293b'; e.currentTarget.style.color = '#38bdf8'; }}
                      >
                        🔄 Sync Stills
                      </button>
                    </div>

                    {/* Bottom Row: Card Pills */}
                    <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center', borderTop: '1px solid #27272a', paddingTop: '10px' }}>
                      <span style={{ fontSize: '0.75rem', color: '#a1a1aa', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', marginRight: '4px' }}>
                        CARDS ({allCardNames.length}):
                      </span>
                      
                      {/* ALL CLIPS Pill */}
                      <button
                        type="button"
                        onClick={() => setShootListCardFilter('ALL')}
                        style={{
                          padding: '4px 12px',
                          borderRadius: '20px',
                          fontSize: '0.75rem',
                          fontWeight: 'bold',
                          cursor: 'pointer',
                          background: shootListCardFilter === 'ALL' ? 'var(--accent)' : '#27272a',
                          color: shootListCardFilter === 'ALL' ? '#ffffff' : '#a1a1aa',
                          border: shootListCardFilter === 'ALL' ? '1px solid var(--accent)' : '1px solid #3f3f46',
                          transition: 'all 0.15s ease'
                        }}
                      >
                        ALL CLIPS ({clips.length})
                      </button>

                      {/* Card-specific Pills */}
                      {allCardNames.map(card => {
                        const cardClips = clips.filter(c => (c.card || c.camera_brand || "Unknown Card") === card);
                        const count = cardClips.length;
                        const camLabel = cardClips[0]?.camera ? ` - CAM ${cardClips[0].camera.replace(/^CAM\s*/i, "")}` : "";
                        const isActive = shootListCardFilter === card;
                        return (
                          <button
                            key={card}
                            type="button"
                            onClick={() => setShootListCardFilter(card)}
                            style={{
                              padding: '4px 12px',
                              borderRadius: '20px',
                              fontSize: '0.75rem',
                              fontWeight: 'bold',
                              cursor: 'pointer',
                              background: isActive ? 'var(--accent)' : '#27272a',
                              color: isActive ? '#ffffff' : '#e4e4e7',
                              border: isActive ? '1px solid var(--accent)' : '1px solid #3f3f46',
                              transition: 'all 0.15s ease'
                            }}
                          >
                            📂 {card}{camLabel} ({count} Clips)
                          </button>
                        );
                      })}
                    </div>
                  </div>
                  </div>
                  {/* ─── END LOCKED SHOOT LIST HEADER ─── */}

                  {/* ─── SCROLLABLE CLIPS CONTAINER ─── */}
                  <div style={{ flex: 1, overflowY: 'auto', padding: '1.5rem 2.5rem 4rem 2.5rem' }}>

                  {/* Empty Filtered State */}
                  {Object.keys(groupedClips).length === 0 && (
                    <div style={{ textAlign: 'center', padding: '3rem', color: '#71717a', background: '#18181b', borderRadius: '8px', border: '1px dashed #3f3f46' }}>
                      <Search size={32} style={{ marginBottom: '0.5rem', opacity: 0.5 }} />
                      <p style={{ margin: 0, fontWeight: 600 }}>No clips found matching your search or card filter.</p>
                      <button 
                        className="btn btn-secondary" 
                        style={{ marginTop: '1rem', fontSize: '0.8rem' }}
                        onClick={() => { setShootListCardFilter('ALL'); setShootListSearchQuery(''); }}
                      >
                        Reset Filter
                      </button>
                    </div>
                  )}

                  {/* Render Grouped Cards */}
                  {Object.entries(groupedClips).map(([groupKey, groupClips]) => (
                    <div key={groupKey} style={{ marginBottom: '2rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.85rem', borderBottom: '1px solid var(--border-color)', paddingBottom: '0.5rem', marginBottom: '1rem', flexWrap: 'wrap' }}>
                    <h3 style={{ margin: 0, color: 'var(--text-main)' }}>
                      {groupKey}{groupClips[0]?.camera ? ` - CAM ${groupClips[0].camera.replace(/^CAM\s*/i, "")}` : ""}
                    </h3>
                    
                    {/* Camera Tag Input */}
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', background: '#18181b', border: '1px solid #3f3f46', borderRadius: '4px', padding: '0.15rem 0.45rem' }}>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>📹 Camera:</span>
                      <input 
                        type="text"
                        placeholder="e.g. CAM A / A"
                        style={{ width: '85px', padding: '0.12rem 0.35rem', fontSize: '0.82rem', background: '#09090b', border: '1px solid #27272a', color: '#38bdf8', borderRadius: '3px', fontFamily: 'monospace', fontWeight: 'bold' }}
                        value={groupClips[0]?.camera || ""}
                        onChange={(e) => {
                          handleCardCameraUpdate(groupKey, groupClips, e.target.value);
                        }}
                      />
                    </div>

                    <input autoComplete="off" spellCheck="false" 
                      type="date" 
                      className="input-field" 
                      style={{ width: 'auto', padding: '0.2rem 0.5rem', fontSize: '0.9rem', cursor: 'pointer', colorScheme: 'dark' }} 
                      value={groupClips[0]?.shoot_date || shootDate || ""}
                      onClick={(e) => { if(e.target.showPicker) e.target.showPicker(); }}
                      onChange={(e) => {
                        handleCardDateUpdate(groupKey, groupClips, e.target.value);
                      }}
                    />
                    <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                      {groupClips.some(c => c.proxy_path || c.proxy_path_symlink) ? 'Post-Transcode Still' : 'Raw Ingest Thumbnail'}
                    </span>
                    <span style={{ fontSize: '0.75rem', color: '#4b5563', marginLeft: 'auto', fontFamily: 'monospace' }}>
                      {groupClips[0]?.ingested_path ? groupClips[0].ingested_path.replace(/\\/g, '/').substring(0, groupClips[0].ingested_path.replace(/\\/g, '/').lastIndexOf('/')) : ''}
                    </span>
                  </div>
                  <div className="clip-grid">
                    {groupClips.map(clip => (
                      <div className="clip-card" key={clip.id || `${clip.card}_${clip.name}_${clip.ingested_path || ""}`}>
                        {/* ─── THUMBNAIL AREA ─── */}
                        {playingClip === (clip.id || clip.name) && (clip.proxy_path || clip.proxy_path_symlink) ? (
                          <div style={{ position: 'relative', background: 'var(--panel-bg)' }}>
                            <video
                              src={fileUrl(clip.proxy_path_symlink || clip.proxy_path)}
                              className="clip-img"
                              controls
                              autoPlay
                              onLoadedData={(e) => {
                                const video = e.target;
                                if (clip.mark_in !== undefined && clip.mark_in !== null) {
                                  video.currentTime = Number(clip.mark_in);
                                }
                              }}
                              onTimeUpdate={(e) => {
                                const video = e.target;
                                if (clip.mark_out !== undefined && clip.mark_out !== null && video.currentTime >= Number(clip.mark_out)) {
                                  if (clip.mark_in !== undefined && clip.mark_in !== null) {
                                    video.currentTime = Number(clip.mark_in);
                                  } else {
                                    video.currentTime = 0;
                                  }
                                  video.pause();
                                  setPlayingClip(null);
                                }
                              }}
                              style={{ width: '100%', display: 'block', maxHeight: '180px', objectFit: 'contain', background: 'var(--panel-bg)' }}
                              onEnded={() => setPlayingClip(null)}
                            />
                            <button
                              onClick={() => setPlayingClip(null)}
                              style={{ position: 'absolute', top: '4px', right: '4px', background: 'rgba(0,0,0,0.7)', border: 'none', color: 'white', borderRadius: '4px', padding: '2px 8px', cursor: 'pointer', fontSize: '0.75rem', lineHeight: 1.5 }}
                            >✕ Close</button>
                          </div>
                        ) : getClipThumbnailUrl(clip, destDir) ? (() => {
                          const isOpeningThisClip = openingLiveGradeClipId === (clip.id || clip.name);
                          return (
                          <div 
                            style={{ 
                              position: 'relative', 
                              cursor: systemEdition?.is_studio ? (isOpeningThisClip ? 'wait' : 'pointer') : 'default', 
                              overflow: 'hidden', 
                              borderRadius: '4px',
                              transition: 'box-shadow 0.2s ease, outline 0.2s ease',
                              ...(isOpeningThisClip ? {
                                outline: '2px solid #38bdf8',
                                boxShadow: '0 0 16px rgba(56, 189, 248, 0.6)'
                              } : {})
                            }}
                            onClick={systemEdition?.is_studio && !isOpeningThisClip ? () => handleLiveGradeClick(clip) : undefined}
                            title={systemEdition?.is_studio ? (isOpeningThisClip ? 'Opening Live Grade Inspector...' : 'Click thumbnail to open Exposure, Scopes & CDL Inspector') : 'Live Grade Inspector — LoaderFlow Pro feature'}
                          >
                            <img 
                              src={getClipThumbnailUrl(clip, destDir)} 
                              alt={clip.name} 
                              className="clip-img" 
                              style={{ 
                                transition: 'transform 0.2s ease, filter 0.2s ease', 
                                display: 'block',
                                filter: isOpeningThisClip ? 'brightness(0.55) blur(1px)' : 'none'
                              }}
                              onMouseEnter={e => { if (!isOpeningThisClip) e.currentTarget.style.transform = 'scale(1.03)'; }}
                              onMouseLeave={e => { e.currentTarget.style.transform = 'scale(1.0)'; }}
                              onError={(e) => {
                                if (clip.ingest_still_path && !e.target.src.includes(encodeURIComponent(clip.ingest_still_path))) {
                                  e.target.src = fileUrl(clip.ingest_still_path, '', destDir);
                                }
                              }}
                            />
                            {isOpeningThisClip ? (
                              <div style={{
                                position: 'absolute',
                                inset: 0,
                                background: 'rgba(8, 10, 16, 0.82)',
                                backdropFilter: 'blur(3px)',
                                display: 'flex',
                                flexDirection: 'column',
                                alignItems: 'center',
                                justifyContent: 'center',
                                gap: '6px',
                                zIndex: 10,
                                pointerEvents: 'none'
                              }}>
                                <span 
                                  className="spinner" 
                                  style={{ 
                                    width: '22px', 
                                    height: '22px', 
                                    borderWidth: '2.5px', 
                                    borderTopColor: '#38bdf8',
                                    boxShadow: '0 0 10px rgba(56, 189, 248, 0.5)'
                                  }}
                                />
                                <span style={{
                                  color: '#38bdf8',
                                  fontSize: '0.66rem',
                                  fontWeight: 700,
                                  letterSpacing: '0.04em',
                                  textTransform: 'uppercase',
                                  textShadow: '0 0 8px rgba(56, 189, 248, 0.7)'
                                }}>
                                  Opening...
                                </span>
                              </div>
                            ) : (
                              <div style={{
                                position: 'absolute',
                                bottom: '6px',
                                left: '6px',
                                background: 'rgba(8, 10, 14, 0.85)',
                                backdropFilter: 'blur(4px)',
                                border: '1px solid rgba(255,255,255,0.15)',
                                color: '#38bdf8',
                                fontSize: '0.68rem',
                                fontWeight: 700,
                                padding: '2px 6px',
                                borderRadius: '4px',
                                display: 'flex',
                                alignItems: 'center',
                                gap: '4px',
                                pointerEvents: 'none'
                              }}>
                                <span>🎨 Live Grade</span>
                              </div>
                            )}
                            {(clip.mark_in !== undefined && clip.mark_in !== null || clip.mark_out !== undefined && clip.mark_out !== null) && (
                              <div style={{
                                position: 'absolute',
                                top: '6px',
                                left: '6px',
                                background: 'rgba(56, 189, 248, 0.9)',
                                color: '#040711',
                                fontSize: '0.62rem',
                                fontWeight: 800,
                                padding: '1px 5px',
                                borderRadius: '3px',
                                boxShadow: '0 2px 6px rgba(0,0,0,0.5)',
                                pointerEvents: 'none'
                              }}
                              title={`Marked Range: ${clip.mark_in_tc || 'START'} - ${clip.mark_out_tc || 'END'}`}
                              >
                                [IN/OUT]
                              </div>
                            )}
                            {isClipGraded(clip, sessionLooks) && (
                              <div style={{
                                position: 'absolute',
                                top: '6px',
                                right: '6px',
                                background: 'rgba(168, 85, 247, 0.9)',
                                color: '#ffffff',
                                fontSize: '0.65rem',
                                fontWeight: 800,
                                padding: '1px 6px',
                                borderRadius: '3px',
                                boxShadow: '0 2px 6px rgba(0,0,0,0.5)',
                                pointerEvents: 'none'
                              }}>
                                ● CDL GRADED
                              </div>
                            )}
                          </div>
                          );
                        })() : clip.moved_to ? (
                          <div className="clip-img" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', flexDirection: 'column', color: '#64748b', background: '#0f172a', border: '1px dashed #334155' }}>
                            <span style={{ fontSize: '2rem', marginBottom: '0.5rem' }}>📦</span>
                            <span style={{ fontSize: '0.8rem', fontWeight: 600 }}>MOVED TO:</span>
                            <span style={{ fontSize: '0.9rem', color: '#f59e0b', textAlign: 'center', padding: '0 0.5rem' }}>{clip.moved_to}</span>
                          </div>
                        ) : (
                          <div className="clip-img" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#334155' }}>No Still Available</div>
                        )}
                        
                        <div className="clip-info">
                          <div className="clip-name" style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem', alignItems: 'stretch', width: '100%' }}>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', width: '100%' }}>
                              <input 
                                type="checkbox" 
                                disabled={!!clip.moved_to}
                                checked={selectedClips.includes(clip.id || clip.name)}
                                onChange={(e) => {
                                  const id = clip.id || clip.name;
                                  if (e.target.checked) setSelectedClips([...selectedClips, id]);
                                  else setSelectedClips(selectedClips.filter(c => c !== id));
                                }}
                                style={{ transform: 'scale(1.2)' }}
                              />
                              {renderStatus(clip.rating)}
                              <div style={{ display: 'flex', flexDirection: 'column', gap: '2px', flex: 1, minWidth: 0 }}>
                                <span style={{ wordBreak: 'break-all', fontWeight: 600, fontSize: '0.85rem' }}>{clip.name}</span>
                                {clip.move_history && clip.move_history.length > 0 && (
                                  <span style={{ fontSize: '0.65rem', color: '#f59e0b', background: 'rgba(245,158,11,0.1)', padding: '0.1rem 0.3rem', borderRadius: '2px', alignSelf: 'flex-start' }}>
                                    from: {clip.move_history[clip.move_history.length - 1]}
                                  </span>
                                )}
                              </div>
                            </div>

                            {/* ─── STICKY PROXY STATUS & ACTION BUTTONS ─── */}
                            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', gap: '0.5rem', marginTop: '0.15rem' }}>
                              {/* Left: Sticky Proxied Status Badge */}
                              <div>
                                {clip.proxy_path || clip.proxy_path_symlink ? (
                                  <span style={{ 
                                    padding: '2px 6px', fontSize: '0.65rem', fontWeight: 800, 
                                    background: 'rgba(160, 185, 129, 0.15)', color: '#34d399', 
                                    border: '1px solid rgba(16, 185, 129, 0.35)', borderRadius: '3px',
                                    display: 'inline-flex', alignItems: 'center', gap: '4px',
                                    whiteSpace: 'nowrap'
                                  }}>
                                    🟢 PROXIED
                                  </span>
                                ) : (
                                  <span style={{ 
                                    padding: '2px 6px', fontSize: '0.65rem', fontWeight: 800, 
                                    background: 'rgba(239, 68, 68, 0.15)', color: '#f87171', 
                                    border: '1px solid rgba(239, 68, 68, 0.35)', borderRadius: '3px',
                                    display: 'inline-flex', alignItems: 'center', gap: '4px',
                                    whiteSpace: 'nowrap'
                                  }}>
                                    ⚪ NO PROXY
                                  </span>
                                )}
                              </div>

                              {/* Right: Action Buttons (Preview, Float, Delete) */}
                              <div style={{ display: 'flex', gap: '0.25rem', alignItems: 'center' }}>
                                <button
                                  className="btn btn-secondary"
                                  style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem', opacity: (clip.proxy_path || clip.proxy_path_symlink) ? 1 : 0.35, cursor: (clip.proxy_path || clip.proxy_path_symlink) ? 'pointer' : 'not-allowed' }}
                                  disabled={!(clip.proxy_path || clip.proxy_path_symlink)}
                                  title={(clip.proxy_path || clip.proxy_path_symlink) ? 'Preview proxy inline' : 'No proxy — transcode first'}
                                  onClick={() => {
                                    if (!(clip.proxy_path || clip.proxy_path_symlink)) return;
                                    if (playingClip === (clip.id || clip.name)) setPlayingClip(null);
                                    else setPlayingClip(clip.id || clip.name);
                                  }}
                                >▶ Preview</button>
                                <button
                                  className="btn btn-secondary"
                                  style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem', backgroundColor: '#1e293b', opacity: (clip.proxy_path || clip.proxy_path_symlink) ? 1 : 0.35, cursor: (clip.proxy_path || clip.proxy_path_symlink) ? 'pointer' : 'not-allowed' }}
                                  disabled={!(clip.proxy_path || clip.proxy_path_symlink)}
                                  title={(clip.proxy_path || clip.proxy_path_symlink) ? 'Open floating preview window' : 'No proxy — transcode first'}
                                  onClick={() => {
                                    if (!(clip.proxy_path || clip.proxy_path_symlink)) return;
                                    setFloatingPreviewClip(clip);
                                  }}
                                >🪟 Float</button>
                                <button
                                  className="btn btn-danger"
                                  style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem', backgroundColor: '#7f1d1d', color: '#fca5a5' }}
                                  title="Remove clip from Shoot List & Report"
                                  onClick={() => handleDeleteClip(clip, clip.name)}
                                >🗑️</button>
                              </div>
                            </div>
                          </div>
                          <div className="clip-meta">
                            <span className="badge">{clip.resolution}</span>
                            <span className="badge">{clip.fps_str} fps</span>
                            <span className="badge">{clip.start_tc}</span>
                          </div>
                          
                          <div className="tagging-form">
                            <div className="input-row">
                              <input autoComplete="off" spellCheck="false" 
                                type="text" 
                                placeholder="Card" 
                                value={clip.card || ''} 
                                onChange={(e) => handleTagUpdate(clip.id, 'card', e.target.value)}
                                disabled={!!clip.moved_to}
                              />
                              <input autoComplete="off" spellCheck="false" 
                                type="text" 
                                placeholder="Scene" 
                                value={clip.scene || ''} 
                                onChange={(e) => handleTagUpdate(clip.id, 'scene', e.target.value)}
                                disabled={!!clip.moved_to}
                              />
                            </div>
                            <div className="input-row">
                              <input autoComplete="off" spellCheck="false" 
                                type="text" 
                                placeholder="Shot" 
                                value={clip.shot || ''} 
                                onChange={(e) => handleTagUpdate(clip.id, 'shot', e.target.value)}
                                disabled={!!clip.moved_to}
                              />
                              <input autoComplete="off" spellCheck="false" 
                                type="text" 
                                placeholder="Take" 
                                value={clip.take || ''} 
                                onChange={(e) => handleTagUpdate(clip.id, 'take', e.target.value)}
                                disabled={!!clip.moved_to}
                              />
                            </div>
                            <div className="input-row">
                              <select 
                                value={clip.int_ext || ''} 
                                onChange={(e) => handleTagUpdate(clip.id, 'int_ext', e.target.value)}
                                disabled={!!clip.moved_to}
                                style={{ flex: 1, minWidth: '80px' }}
                              >
                                <option value="">INT/EXT</option>
                                <option value="INT">INT</option>
                                <option value="EXT">EXT</option>
                              </select>
                              <input autoComplete="off" spellCheck="false" 
                                type="text" 
                                placeholder="Location (e.g. Rumah Anta)" 
                                value={clip.location || ''} 
                                onChange={(e) => handleTagUpdate(clip.id, 'location', e.target.value)}
                                disabled={!!clip.moved_to}
                                style={{ flex: 3 }}
                              />
                            </div>
                            <div className="input-row" style={{ display: 'flex', gap: '0.5rem' }}>
                              <select 
                                value={clip.rating || ''} 
                                onChange={(e) => handleTagUpdate(clip.id, 'rating', e.target.value)}
                                disabled={!!clip.moved_to}
                                style={{ flex: 1 }}
                              >
                                <option value="">RATING</option>
                                <option value="OK">OK (Good Take)</option>
                                <option value="NG">NG (No Good)</option>
                                <option value="ALT">ALT (Alternative)</option>
                              </select>
                              {/* META: show built-in footage metadata */}
                              <button
                                className="btn btn-secondary"
                                style={{ flex: 1, padding: '0.2rem 0.5rem', fontSize: '0.75rem', background: 'linear-gradient(135deg,#0c1a2e,#0f2d4a)', color: '#38bdf8', border: '1px solid #1e4d7a', fontWeight: 600, letterSpacing: '0.03em' }}
                                title="View built-in footage metadata (camera, codec, color space, tags)"
                                onClick={() => handleShowMeta(clip)}
                              >📋 META</button>
                            </div>
                            <div className="input-row" style={{ width: '100%', display: 'flex' }}>
                              <textarea 
                                placeholder="Director Notes..." 
                                rows="2"
                                value={clip.notes || ''}
                                onChange={(e) => handleTagUpdate(clip.id, 'notes', e.target.value)}
                                disabled={!!clip.moved_to}
                                style={{ flex: 1, width: '100%', boxSizing: 'border-box' }}
                              ></textarea>
                            </div>
                            <div className="input-row" style={{ display: 'flex', alignItems: 'center', gap: '1rem', marginTop: '0.25rem' }}>
                              <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                                <input 
                                  type="checkbox" 
                                  checked={clip.is_ot || false} 
                                  onChange={(e) => handleTagUpdate(clip.id, 'is_ot', e.target.checked)}
                                  disabled={!!clip.moved_to}
                                />
                                <span>Over Time</span>
                              </label>
                              <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }} title="Isolate this shot into its own subfolder">
                                <input 
                                  type="checkbox" 
                                  checked={clip.isolate_shot || false} 
                                  onChange={(e) => handleTagUpdate(clip.id, 'isolate_shot', e.target.checked)}
                                  disabled={!!clip.moved_to}
                                />
                                <span>Isolate</span>
                              </label>
                            </div>
                            {/* ─── EPISODE TAG (Series Only) ─── */}
                            {projectType === 'series' && (
                              <div className="input-row" style={{ marginTop: '0.25rem' }}>
                                <input
                                  autoComplete="off" spellCheck="false"
                                  type="text"
                                  placeholder="Episode (e.g. 01)"
                                  value={clip.episode || ''}
                                  onChange={(e) => {
                                    const val = e.target.value.replace(/ /g, '');
                                    handleTagUpdate(clip.id, 'episode', val);
                                  }}
                                  disabled={!!clip.moved_to}
                                  style={{ flex: 1, borderColor: clip.episode ? 'var(--accent)' : 'rgba(232,106,37,0.3)', color: clip.episode ? 'var(--accent)' : 'var(--text-muted)', fontWeight: clip.episode ? 700 : 400 }}
                                />
                              </div>
                            )}
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                  ))}
                  </div>
            </>
          );
        })()}
              </div>
            )}
            </div>
          </div>
        </div>

        <div style={{ display: activeTab === 3 ? 'flex' : 'none', flexDirection: 'column', height: '100%', overflow: 'hidden', background: '#121214' }}>
            {/* Sub-tab selection for Report vs Gallery */}
            <div style={{ flexShrink: 0, background: 'var(--panel-bg)', borderBottom: '1px solid var(--border-color)', display: 'flex', gap: '0.5rem', padding: '0 24px' }}>
              <button onClick={() => { setReportIframeLoaded(false); setGalleryIframeLoaded(false); setReportPreviewType('global'); }} style={{ padding: '0.75rem 1.5rem', background: reportPreviewType !== 'gallery' ? 'rgba(255,255,255,0.05)' : 'transparent', border: 'none', color: reportPreviewType !== 'gallery' ? 'var(--text-main)' : 'var(--text-muted)', borderBottom: reportPreviewType !== 'gallery' ? '2px solid var(--accent)' : '2px solid transparent', cursor: 'pointer', fontWeight: 600, fontSize: '0.85rem' }}>REPORT TABLE</button>
              <button onClick={() => { setGalleryIframeLoaded(false); setReportIframeLoaded(false); setReportPreviewType('gallery'); }} style={{ padding: '0.75rem 1.5rem', background: reportPreviewType === 'gallery' ? 'rgba(255,255,255,0.05)' : 'transparent', border: 'none', color: reportPreviewType === 'gallery' ? 'var(--text-main)' : 'var(--text-muted)', borderBottom: reportPreviewType === 'gallery' ? '2px solid var(--accent)' : '2px solid transparent', cursor: 'pointer', fontWeight: 600, fontSize: '0.85rem' }}>GALLERY VIEW</button>
            </div>
            
            <div style={{ flex: 1, minHeight: 0, overflow: reportPreviewType === 'gallery' ? 'hidden' : 'auto', display: 'flex', flexDirection: 'column', background: '#121214' }}>
            
            <div style={{ display: reportPreviewType !== 'gallery' ? 'block' : 'none', height: '100%', background: '#121214' }}>
          {reportsAvailable ? (
            <div className="tab-pane active" style={{ height: 'calc(100vh - 120px)', display: 'flex', flexDirection: 'column', background: '#121214', padding: '16px 24px 0 24px', boxSizing: 'border-box' }}>
              {/* ── REPORT READINESS SCORECARD ── */}
              {(() => {
                const total = clips.length;
                if (total === 0) return null;
                
                // Filter clips to match current report preview state
                const scopedClips = getActiveReportClips();
                const n = scopedClips.length;
                if (n === 0) return null;
                
                // Count completeness per field
                const withEpisode   = projectType === 'series' ? scopedClips.filter(c => c.episode && c.episode.trim()).length : n;
                const withScene     = scopedClips.filter(c => c.scene && String(c.scene).trim()).length;
                const withShot      = scopedClips.filter(c => c.shot  && String(c.shot).trim()).length;
                const withRating    = scopedClips.filter(c => c.rating && ['OK','NG','ALT'].includes(c.rating)).length;
                const withThumb     = scopedClips.filter(c =>
                  (c.still_paths && Object.keys(c.still_paths).length > 0) ||
                  c.still_path || c.ingest_still_path || c.preview_still_path
                ).length;
                
                const allOk = (withScene === n && withShot === n && withRating === n &&
                  (projectType !== 'series' || withEpisode === n));
                
                const accent = 'var(--accent)';
                const green  = '#04d361';
                const muted  = 'var(--text-muted)';
                
                const Chip = ({ label, count, total: t, required }) => {
                  const ok = count === t;
                  const color = ok ? green : required ? accent : muted;
                  const bg = ok ? 'rgba(4,211,97,0.08)' : required ? 'rgba(251,168,74,0.1)' : 'rgba(168,168,179,0.05)';
                  const border = ok ? 'rgba(4,211,97,0.3)' : required ? 'rgba(251,168,74,0.35)' : 'rgba(168,168,179,0.15)';
                  return (
                    <div style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem', padding: '0.25rem 0.6rem', borderRadius: '4px', background: bg, border: `1px solid ${border}`, fontSize: '0.75rem', fontWeight: 600, color }}>
                      <span>{label}:</span>
                      <span>{count}/{t}</span>
                      {ok ? '✓' : ''}
                    </div>
                  );
                };
                
                return (
                  <div style={{ margin: '0 0 0.75rem 0', padding: '0.75rem 1rem', background: '#1c1c1e', border: `1px solid ${allOk ? 'rgba(4,211,97,0.35)' : 'var(--border-color)'}`, borderRadius: '6px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.75rem' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', flexWrap: 'wrap' }}>
                      <span style={{ fontSize: '0.75rem', fontWeight: 700, letterSpacing: '0.5px', color: allOk ? green : accent, textTransform: 'uppercase' }}>
                        {allOk ? '✓ Metadata Complete' : '⚠️ Pending Metadata'}
                      </span>
                      {projectType === 'series' && (
                        <Chip label="Episode" count={withEpisode} total={n} required />
                      )}
                      <Chip label="Scene" count={withScene} total={n} required />
                      <Chip label="Shot" count={withShot} total={n} required />
                      <Chip label="Rating" count={withRating} total={n} />
                      <Chip label="Thumb" count={withThumb} total={n} />
                    </div>
                    <span style={{ fontSize: '0.75rem', color: muted, fontFamily: 'monospace', textAlign: 'right', whiteSpace: 'nowrap' }}>
                      {scopedClips.length} clips in scope
                    </span>
                  </div>
                );
              })()}

              {/* Sleek Single-Line Preview Report Control Bar */}
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem', padding: '0.5rem 1rem', background: 'var(--panel-bg)', borderRadius: '8px', border: '1px solid var(--border-color)', flexWrap: 'nowrap', gap: '0.75rem', overflowX: 'auto' }}>
                
                {/* Left: Preview Selector & Quick Filters */}
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', flexShrink: 0 }}>
                  <select 
                    value={reportPreviewType} 
                    onChange={(e) => {
                      setReportIframeLoaded(false);
                      setReportPreviewType(e.target.value);
                    }}
                    style={{ minWidth: '185px', padding: '0.38rem 0.75rem', borderRadius: '4px', background: '#1c1c1e', border: '1px solid var(--border-color)', color: 'var(--text-main)', fontSize: '0.82rem', fontWeight: 600 }}
                  >
                    <option value="global">Global Report by Card</option>
                    <option value="editor">Editor Report by Scene</option>
                    <option value="daily">Daily Report by Date</option>
                  </select>

                  {/* Date Picker for Daily Report */}
                  {reportPreviewType === 'daily' && (
                    <input
                      type="date"
                      value={dailyReportDate}
                      onClick={(e) => { if (e.target.showPicker) e.target.showPicker(); }}
                      onChange={e => {
                        setReportIframeLoaded(false);
                        setDailyReportDate(e.target.value);
                      }}
                      style={{ background: '#1c1c1e', color: 'var(--text-main)', border: '1px solid var(--border-color)', borderRadius: '4px', padding: '0.38rem 0.6rem', fontSize: '0.82rem', colorScheme: 'dark' }}
                    />
                  )}

                  {/* Filter Per-Episode (Series Mode) */}
                  {projectType === 'series' && (
                    <select
                      value={dailyReportEpisode}
                      onChange={e => {
                        const ep = e.target.value;
                        setReportIframeLoaded(false);
                        setDailyReportEpisode(ep);
                        handleEpisodeReportFilter(ep);
                      }}
                      style={{ background: '#1c1c1e', color: dailyReportEpisode ? 'var(--accent)' : 'var(--text-muted)', border: `1px solid ${dailyReportEpisode ? 'var(--accent)' : 'var(--border-color)'}`, borderRadius: '4px', padding: '0.38rem 0.65rem', fontWeight: dailyReportEpisode ? 700 : 400, minWidth: '140px', fontSize: '12px' }}
                    >
                      <option value="">🎬 All Episodes</option>
                      {Array.from(new Set(clips.map(c => c.episode).filter(Boolean))).sort().map(ep => (
                        <option key={ep} value={ep}>📺 Episode {ep}</option>
                      ))}
                    </select>
                  )}

                  {/* Scene Selector for Editor Report */}
                  {reportPreviewType === 'editor' && (
                    <select
                      value={reportSceneFilter}
                      onChange={e => {
                        setReportIframeLoaded(false);
                        setReportSceneFilter(e.target.value);
                      }}
                      style={{ background: '#1c1c1e', color: reportSceneFilter ? 'var(--accent)' : 'var(--text-muted)', border: `1px solid ${reportSceneFilter ? 'var(--accent)' : 'var(--border-color)'}`, borderRadius: '4px', padding: '0.38rem 0.65rem', fontWeight: reportSceneFilter ? 700 : 400, minWidth: '135px', fontSize: '12px' }}
                    >
                      <option value="">🎬 All Scenes</option>
                      {Array.from(new Set(
                        (projectType === 'series' && dailyReportEpisode
                          ? clips.filter(c => String(c.episode) === String(dailyReportEpisode))
                          : clips
                        ).map(c => c.scene).filter(Boolean)
                      )).sort((a, b) => String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: 'base' })).map(sc => (
                        <option key={sc} value={sc}>🎬 Scene {sc}</option>
                      ))}
                    </select>
                  )}

                  {/* Card Selector for Global Report */}
                  {reportPreviewType === 'global' && (
                    <select
                      value={reportCardFilter}
                      onChange={e => {
                        setReportIframeLoaded(false);
                        setReportCardFilter(e.target.value);
                      }}
                      style={{ background: '#1c1c1e', color: reportCardFilter ? 'var(--accent)' : 'var(--text-muted)', border: `1px solid ${reportCardFilter ? 'var(--accent)' : 'var(--border-color)'}`, borderRadius: '4px', padding: '0.38rem 0.65rem', fontWeight: reportCardFilter ? 700 : 400, minWidth: '135px', fontSize: '12px' }}
                    >
                      <option value="">💳 All Cards</option>
                      {Array.from(new Set(
                        (projectType === 'series' && dailyReportEpisode
                          ? clips.filter(c => String(c.episode) === String(dailyReportEpisode))
                          : clips
                        ).map(c => c.card).filter(Boolean)
                      )).sort().map(cd => (
                        <option key={cd} value={cd}>💳 {cd}</option>
                      ))}
                    </select>
                  )}

                  {/* Cover Checkbox & Cover Page Modal Trigger */}
                  <label style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '6px',
                    cursor: 'pointer',
                    background: '#1c1c1e',
                    border: `1px solid ${includeCoverPdf ? 'rgba(56, 189, 248, 0.4)' : 'var(--border-color)'}`,
                    borderRadius: '4px',
                    padding: '0.38rem 0.65rem',
                    userSelect: 'none'
                  }} title="Toggle Executive Cover Page inclusion for PDF export">
                    <input
                      type="checkbox"
                      checked={includeCoverPdf}
                      onChange={(e) => {
                        const val = e.target.checked;
                        setIncludeCoverPdf(val);
                        if (destDir) {
                          apiFetch('/api/reports/set_cover', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({
                              dest_dir: destDir,
                              include_cover: val,
                              report_type: reportPreviewType,
                              cover_still_path: projectCoverMap[reportPreviewType] || selectedCoverStill || null
                            })
                          }).catch(() => {});
                        }
                      }}
                      style={{ width: '14px', height: '14px', accentColor: '#38bdf8', cursor: 'pointer' }}
                    />
                    <span style={{ fontSize: '12px', fontWeight: 700, color: includeCoverPdf ? '#38bdf8' : 'var(--text-muted)' }}>
                      Cover
                    </span>
                  </label>

                  <button
                    className="btn btn-secondary"
                    onClick={() => setShowPDFCoverModal(true)}
                    disabled={!destDir}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '0.4rem',
                      fontSize: '12px',
                      padding: '0.38rem 0.75rem',
                      background: '#1c1c1e',
                      border: '1px solid var(--border-color)',
                      color: '#f0f6fc',
                      whiteSpace: 'nowrap'
                    }}
                    title="Customize Executive Cover Page & Select Hero Still"
                  >
                    <Image size={14} style={{ color: '#38bdf8' }} />
                    <span>Cover Page...</span>
                  </button>

                  <button 
                    className="btn btn-primary"
                    onClick={handleGenerateReportPDF}
                    disabled={dailyReportLoading || (reportPreviewType === 'daily' && !dailyReportDate)}
                    style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontWeight: 700, padding: '0.38rem 1rem', background: 'var(--accent)', color: '#000', fontSize: '0.82rem', whiteSpace: 'nowrap' }}
                  >
                    <FileText size={15} />
                    {dailyReportLoading ? 'Generating...' : 'CREATE PDF'}
                  </button>
                </div>

                {/* Right: Actions */}
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: '0.5rem', flexShrink: 0 }}>
                  <select 
                    onChange={(e) => {
                      const val = e.target.value;
                      if (!val) return;
                      if (val === 'delivery' || val === 'flashdisk') setShowDeliveryModal(true);
                      else if (val === 'speedflow') handleOpenReport('speedflow');
                      else if (val === 'otio') handleOpenReport('otio');
                      else if (val === 'observer') setShowObserverModal(true);
                      else if (val === 'folder') handleOpenReport('root_folder');
                      else if (val === 'fcp_send') handleSendToFcp();
                      else if (val === 'davinci') handleResolve();
                      else if (val === 'fcp') handleOpenReport('fcpxml');
                      else if (val === 'ale') handleOpenReport('ale');
                      else if (val === 'edl') handleOpenReport('edl');
                      e.target.value = '';
                    }}
                    style={{ minWidth: '210px', padding: '0.38rem 0.75rem', borderRadius: '4px', background: '#1c1c1e', border: '1px solid var(--border-color)', color: 'var(--text-main)', fontSize: '0.82rem' }}
                  >
                    <option value="">⚙️ Export Metadata...</option>
                    <option value="delivery">📦 Export Media & Report...</option>
                    <option value="speedflow">⚡ Send to SpeedFlow Rough-Cut</option>
                    <option value="otio">📋 Export OpenTimelineIO (.otio)</option>
                    {observerAvailable && <option value="observer">📡 Open Observer Village Portal</option>}
                    <option value="fcp_send">🎬 Send to Final Cut Pro</option>
                    <option value="davinci">🎨 Send to DaVinci Resolve</option>
                    <option value="fcp">📄 Export XML / FCPXML Folder</option>
                    <option value="ale">📋 Export Avid Log Exchange (.ale)</option>
                    <option value="edl">🎞️ Export CMX 3600 EDL (.edl)</option>
                    <option value="folder">📁 Open Project in Finder</option>
                  </select>
                </div>


              </div>

              {/* Delivery Export Progress Bar */}
              {deliveryProgress && (
                <div style={{ margin: '0 0 0.75rem 0', padding: '0.85rem 1rem', background: 'rgba(249,115,22,0.08)', border: '1px solid rgba(249,115,22,0.35)', borderRadius: '6px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                    <span style={{ fontSize: '0.8rem', color: '#f97316', fontWeight: 600, display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                      <Share2 size={14} /> {deliveryProgress.description}
                    </span>
                    <span style={{ fontSize: '0.8rem', color: '#f97316', fontWeight: 700 }}>{Math.round(deliveryProgress.progress)}%</span>
                  </div>
                  <div style={{ background: '#1e293b', borderRadius: '4px', height: '6px', overflow: 'hidden' }}>
                    <div style={{ height: '100%', background: 'linear-gradient(90deg, #f97316, #ea580c)', borderRadius: '4px', width: `${deliveryProgress.progress}%`, transition: 'width 0.4s ease' }} />
                  </div>
                </div>
              )}

              <div style={{ position: 'relative', width: '100%', flex: 1, display: 'flex', flexDirection: 'column', background: '#121214', overflow: 'hidden', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
                {!reportIframeLoaded && (
                  <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#121214', zIndex: 2, color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
                      <span className="spinner" style={{ width: '16px', height: '16px' }} />
                      <span>Loading report preview...</span>
                    </div>
                  </div>
                )}
                <iframe
                  src={workspaceApiUrl(destDir, currentPreviewFile.includes('/') ? currentPreviewFile : (currentPreviewFile.endsWith('.html') ? 'reports/HTML/' + currentPreviewFile : 'reports/' + currentPreviewFile), `t=${reportCacheBuster}`)}
                  className="iframe-container"
                  allowTransparency="true"
                  onLoad={() => setReportIframeLoaded(true)}
                  style={{ width: "100%", flex: 1, border: "none", background: "#121214", colorScheme: "dark", opacity: reportIframeLoaded ? 1 : 0, transition: "opacity 0.25s ease-in-out" }}
                  title="Shoot List"
                />
              </div>

            </div>
          ) : (
            <div className="panel" style={{ background: '#121214' }}>
              <p className="text-muted font-mono">NO REPORT AVAILABLE. PLEASE CONFIRM METADATA IN SHOOT LIST FIRST.</p>
            </div>
          )}
        </div>

        <div style={{ display: reportPreviewType === 'gallery' ? 'flex' : 'none', flexDirection: 'column', flex: 1, minHeight: 0, height: '100%', overflow: 'hidden', background: '#121214' }}>
          {reportsAvailable ? (() => {
            const allEpisodes = projectType === 'series'
              ? Array.from(new Set(clips.map(c => c.episode).filter(Boolean))).sort()
              : [];

            const galleryRelPath = 'reports/HTML/gallery_report.html';
            
            const handleGalleryEpisodeChange = (newEp) => {
              setGalleryEpisode(newEp);
              const iframe = document.querySelector('iframe[title="Gallery"]');
              if (iframe && iframe.contentWindow) {
                iframe.contentWindow.postMessage({ type: 'SET_GALLERY_EPISODE', episode: newEp || 'ALL' }, '*');
              }
            };

            return (
              <div className="tab-pane active" style={{ flex: 1, minHeight: 0, height: '100%', display: 'flex', flexDirection: 'column', overflow: 'hidden', padding: 0, background: '#121214' }}>
                
                {/* Toolbar: episode filter + controls */}
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.75rem', padding: '0.35rem 1.5rem', flexShrink: 0, flexWrap: 'wrap', background: 'var(--panel-bg)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                    {allEpisodes.length > 0 && (
                      <select
                        value={galleryEpisode}
                        onChange={e => handleGalleryEpisodeChange(e.target.value)}
                        style={{ background: '#1c1c1e', color: galleryEpisode ? 'var(--accent)' : 'var(--text-muted)', border: `1px solid ${galleryEpisode ? 'var(--accent)' : 'var(--border-color)'}`, borderRadius: '4px', padding: '0.35rem 0.6rem', fontWeight: galleryEpisode ? 700 : 400, minWidth: '160px', fontSize: '12px' }}
                      >
                        <option value="">🎬 All Episodes (Global)</option>
                        {allEpisodes.map(ep => (
                          <option key={ep} value={ep}>📺 Episode {ep}</option>
                        ))}
                      </select>
                    )}
                  </div>
                  <button id="btn-ext-monitor" className="btn btn-secondary" onClick={(e) => {
                    const btn = e.currentTarget;
                    if (btn.classList.contains('active-ext')) {
                      appShell.close_gallery_external();
                      btn.classList.remove('active-ext');
                      btn.innerHTML = '🖥️ External Monitor';
                      btn.style.backgroundColor = '';
                      btn.style.color = '';
                    } else {
                      const url = workspaceApiUrl(destDir, galleryRelPath, `t=${reportCacheBuster}${galleryEpisode ? '&ep=' + galleryEpisode : ''}`);
                      appShell.open_gallery_external(url);
                      btn.classList.add('active-ext');
                      btn.innerHTML = '🖥️ External Monitor';
                      btn.style.backgroundColor = '#fba84a';
                      btn.style.color = '#000000';
                    }
                  }} style={{ fontSize: '11px', padding: '3px 8px' }}>🖥️ External Monitor</button>
                </div>

                <div style={{ position: 'relative', width: '100%', height: '100%', flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column', background: '#121214', overflow: 'hidden' }}>
                  {!galleryIframeLoaded && (
                    <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#121214', zIndex: 2, color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
                        <span className="spinner" style={{ width: '16px', height: '16px' }} />
                        <span>Loading gallery preview...</span>
                      </div>
                    </div>
                  )}
                  <iframe 
                    src={workspaceApiUrl(destDir, galleryRelPath, `t=${reportCacheBuster}${galleryEpisode ? '&ep=' + galleryEpisode : ''}`)}
                    className="iframe-container"
                    allowTransparency="true"
                    onLoad={() => setGalleryIframeLoaded(true)}
                    style={{ width: "100%", height: "100%", flex: 1, minHeight: 0, border: "none", display: "block", background: "#121214", colorScheme: "dark", opacity: galleryIframeLoaded ? 1 : 0, transition: "opacity 0.25s ease-in-out" }} 
                    title="Gallery"
                  />
                </div>
              </div>
            )
          })() : (
            <div className="panel">
              <p className="text-muted font-mono">NO GALLERY AVAILABLE. PLEASE CONFIRM METADATA IN SHOOT LIST FIRST.</p>
            </div>
          )}
        </div>

            </div>
        </div>

        <div style={{ display: activeTab === 4 ? 'flex' : 'none', flexDirection: 'column', height: '100%', overflow: 'hidden' }}>
          {/* ── Fixed/Locked Top Header & Search Controls ── */}
          <div style={{ padding: '1.25rem 1.5rem 0.5rem 1.5rem', flexShrink: 0, overflowY: 'auto', maxHeight: '45vh' }}>
            <div className="panel" style={{ margin: 0 }}>
              <div className="panel-header">
                <Search size={24} className="panel-header-icon" />
                <h2>Database Search</h2>
              </div>
              <div className="form-group">
                <label>Project Root Directory (e.g. Master Drive)</label>
                <div style={{ display: 'flex', gap: '0.5rem' }}>
                  <input type="text" autoComplete="off" spellCheck="false" readOnly value={projectRoot} placeholder="Select project root..." />
                  <button className="btn btn-secondary" onClick={() => { setPickerTarget('root'); setPickerOpen(true); }}>Browse</button>
                </div>
              </div>
              <button className="btn btn-primary" onClick={handleScanDatabase} disabled={!projectRoot || scanningDb}>
                {scanningDb ? "Scanning Database..." : "Scan Database"}
              </button>
            </div>
            
            {dbClips.length > 0 && (
              <div className="panel" style={{ marginTop: '0.75rem', marginBottom: 0, padding: '0.85rem 1rem' }}>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '0.75rem' }}>
                  <select 
                    value={searchProject} 
                    onChange={e => setSearchProject(e.target.value)}
                    style={{ width: '100%', padding: '0.6rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)' }}
                  >
                    <option value="">All Projects...</option>
                    {Array.from(new Set(dbClips.map(c => c.project_title).filter(Boolean))).sort().map(p => (
                      <option key={p} value={p}>{p}</option>
                    ))}
                  </select>

                  <select 
                    value={searchLocation} 
                    onChange={e => setSearchLocation(e.target.value)}
                    style={{ width: '100%', padding: '0.6rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)' }}
                  >
                    <option value="">All Locations...</option>
                    {Array.from(new Set(dbClips.map(c => c.location).filter(Boolean))).sort().map(l => (
                      <option key={l} value={l}>{l}</option>
                    ))}
                  </select>

                  <input autoComplete="off" spellCheck="false" 
                    type="text" 
                    placeholder="Scene (Prefix)..." 
                    value={searchScene}
                    onChange={e => setSearchScene(e.target.value)}
                    style={{ width: '100%', padding: '0.6rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)' }}
                  />

                  <input autoComplete="off" spellCheck="false" 
                    type="text" 
                    placeholder="Shot..." 
                    value={searchShot}
                    onChange={e => setSearchShot(e.target.value)}
                    style={{ width: '100%', padding: '0.6rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)' }}
                  />

                  <input autoComplete="off" spellCheck="false" 
                    type="text" 
                    placeholder="Take..." 
                    value={searchTake}
                    onChange={e => setSearchTake(e.target.value)}
                    style={{ width: '100%', padding: '0.6rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)' }}
                  />

                  <select 
                    value={searchRating} 
                    onChange={e => setSearchRating(e.target.value)}
                    style={{ width: '100%', padding: '0.6rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)' }}
                  >
                    <option value="">All Ratings...</option>
                    <option value="OK">OK</option>
                    <option value="NG">NG</option>
                    <option value="ALT">ALT</option>
                  </select>

                  <input autoComplete="off" spellCheck="false" 
                    type="text" 
                    placeholder="Card Name..." 
                    value={searchCard}
                    onChange={e => setSearchCard(e.target.value)}
                    style={{ width: '100%', padding: '0.6rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)' }}
                  />

                  <input autoComplete="off" spellCheck="false" 
                    type="text" 
                    placeholder="Global Search (Any field)..." 
                    value={dbSearchQuery}
                    onChange={e => setDbSearchQuery(e.target.value)}
                    style={{ width: '100%', padding: '0.6rem', borderRadius: '4px', border: '1px solid var(--border-color)', background: 'var(--panel-bg)', color: 'var(--text-color)' }}
                  />
                </div>
              </div>
            )}
          </div>
          
          {/* ── Scrollable Results Grid ── */}
          {dbClips.length > 0 && (
            <div style={{ flex: 1, overflowY: 'auto', padding: '0.5rem 1.5rem 1.5rem 1.5rem' }}>
              <div className="clip-grid">
                {dbClips.filter(c => {
                  const query = dbSearchQuery.toLowerCase();
                  
                  const matchProject = !searchProject || c.project_title === searchProject;
                  const matchLocation = !searchLocation || c.location === searchLocation;
                  const matchScene = !searchScene || String(c.scene || '').toLowerCase().includes(searchScene.toLowerCase());
                  const matchShot = !searchShot || String(c.shot || '').toLowerCase().includes(searchShot.toLowerCase());
                  const matchTake = !searchTake || String(c.take || '').toLowerCase().includes(searchTake.toLowerCase());
                  const matchRating = !searchRating || String(c.rating || '') === String(searchRating);
                  const matchCard = !searchCard || String(c.card || '').toLowerCase().includes(searchCard.toLowerCase());
                  
                  const matchGlobal = !query || (
                                String(c.scene || '').toLowerCase().includes(query) ||
                                String(c.shot || '').toLowerCase().includes(query) ||
                                String(c.take || '').toLowerCase().includes(query) ||
                                String(c.shoot_date || '').toLowerCase().includes(query) ||
                                String(c.card || '').toLowerCase().includes(query) ||
                                String(c.rating || '').toLowerCase().includes(query) ||
                                String(c.name || '').toLowerCase().includes(query) ||
                                String(c.notes || '').toLowerCase().includes(query)
                  );
                                
                  return matchProject && matchLocation && matchScene && matchShot && matchTake && matchRating && matchCard && matchGlobal;
                }).map((clip, idx) => (
                  <div className="clip-card" key={idx}>
                    {playingClip === (clip.id || clip.name) && (clip.proxy_path || clip.proxy_path_symlink) ? (
                      <div style={{ position: 'relative', background: 'var(--panel-bg)' }}>
                        <video
                          src={fileUrl(clip.proxy_path_symlink || clip.proxy_path)}
                          className="clip-img"
                          controls
                          autoPlay
                          onLoadedData={(e) => {
                            const video = e.target;
                            if (clip.mark_in !== undefined && clip.mark_in !== null) {
                              video.currentTime = Number(clip.mark_in);
                            }
                          }}
                          onTimeUpdate={(e) => {
                            const video = e.target;
                            if (clip.mark_out !== undefined && clip.mark_out !== null && video.currentTime >= Number(clip.mark_out)) {
                              if (clip.mark_in !== undefined && clip.mark_in !== null) {
                                video.currentTime = Number(clip.mark_in);
                              } else {
                                video.currentTime = 0;
                              }
                              video.pause();
                              setPlayingClip(null);
                            }
                          }}
                          style={{ width: '100%', display: 'block', maxHeight: '180px', objectFit: 'contain', background: 'var(--panel-bg)' }}
                          onEnded={() => setPlayingClip(null)}
                        />
                        <button
                          onClick={() => setPlayingClip(null)}
                          style={{ position: 'absolute', top: '4px', right: '4px', background: 'rgba(0,0,0,0.7)', border: 'none', color: 'white', borderRadius: '4px', padding: '2px 8px', cursor: 'pointer', fontSize: '0.75rem', lineHeight: 1.5 }}
                        >✕ Close</button>
                      </div>
                    ) : getClipThumbnailUrl(clip, destDir) ? (() => {
                      const isOpeningThisClip = openingLiveGradeClipId === (clip.id || clip.name);
                      return (
                      <div 
                        style={{ 
                          position: 'relative', 
                          cursor: systemEdition?.is_studio ? (isOpeningThisClip ? 'wait' : 'pointer') : 'default', 
                          overflow: 'hidden', 
                          borderRadius: '4px',
                          transition: 'box-shadow 0.2s ease, outline 0.2s ease',
                          ...(isOpeningThisClip ? {
                            outline: '2px solid #38bdf8',
                            boxShadow: '0 0 16px rgba(56, 189, 248, 0.6)'
                          } : {})
                        }}
                        onClick={systemEdition?.is_studio && !isOpeningThisClip ? () => handleLiveGradeClick(clip) : undefined}
                        title={systemEdition?.is_studio ? (isOpeningThisClip ? 'Opening Live Grade Inspector...' : 'Click thumbnail to open Exposure, Scopes & CDL Inspector') : 'Live Grade Inspector — LoaderFlow Pro feature'}
                      >
                        <img 
                          src={getClipThumbnailUrl(clip, destDir)} 
                          alt={clip.name} 
                          className="clip-img" 
                          style={{ 
                            transition: 'transform 0.2s ease, filter 0.2s ease', 
                            display: 'block',
                            filter: isOpeningThisClip ? 'brightness(0.55) blur(1px)' : 'none'
                          }}
                          onMouseEnter={e => { if (!isOpeningThisClip) e.currentTarget.style.transform = 'scale(1.03)'; }}
                          onMouseLeave={e => { e.currentTarget.style.transform = 'scale(1.0)'; }}
                          onError={(e) => {
                            if (clip.ingest_still_path && !e.target.src.includes(encodeURIComponent(clip.ingest_still_path))) {
                              e.target.src = fileUrl(clip.ingest_still_path, '', destDir);
                            }
                          }}
                        />
                        {isOpeningThisClip ? (
                          <div style={{
                            position: 'absolute',
                            inset: 0,
                            background: 'rgba(8, 10, 16, 0.82)',
                            backdropFilter: 'blur(3px)',
                            display: 'flex',
                            flexDirection: 'column',
                            alignItems: 'center',
                            justifyContent: 'center',
                            gap: '6px',
                            zIndex: 10,
                            pointerEvents: 'none'
                          }}>
                            <span 
                              className="spinner" 
                              style={{ 
                                width: '22px', 
                                height: '22px', 
                                borderWidth: '2.5px', 
                                borderTopColor: '#38bdf8',
                                boxShadow: '0 0 10px rgba(56, 189, 248, 0.5)'
                              }}
                            />
                            <span style={{
                              color: '#38bdf8',
                              fontSize: '0.66rem',
                              fontWeight: 700,
                              letterSpacing: '0.04em',
                              textTransform: 'uppercase',
                              textShadow: '0 0 8px rgba(56, 189, 248, 0.7)'
                            }}>
                              Opening...
                            </span>
                          </div>
                        ) : (
                          <div style={{
                            position: 'absolute',
                            bottom: '6px',
                            left: '6px',
                            background: 'rgba(8, 10, 14, 0.85)',
                            backdropFilter: 'blur(4px)',
                            border: '1px solid rgba(255,255,255,0.15)',
                            color: '#38bdf8',
                            fontSize: '0.65rem',
                            fontWeight: 700,
                            padding: '2px 5px',
                            borderRadius: '4px',
                            display: 'flex',
                            alignItems: 'center',
                            gap: '3px',
                            pointerEvents: 'none'
                          }}>
                            <span>🎨 Live Grade</span>
                          </div>
                        )}
                        {(clip.mark_in !== undefined && clip.mark_in !== null || clip.mark_out !== undefined && clip.mark_out !== null) && (
                          <div style={{
                            position: 'absolute',
                            top: '6px',
                            left: '6px',
                            background: 'rgba(56, 189, 248, 0.9)',
                            color: '#040711',
                            fontSize: '0.62rem',
                            fontWeight: 800,
                            padding: '1px 5px',
                            borderRadius: '3px',
                            boxShadow: '0 2px 6px rgba(0,0,0,0.5)',
                            pointerEvents: 'none'
                          }}
                          title={`Marked Range: ${clip.mark_in_tc || 'START'} - ${clip.mark_out_tc || 'END'}`}
                          >
                            [IN/OUT]
                          </div>
                        )}
                        {isClipGraded(clip, sessionLooks) && (
                          <div style={{
                            position: 'absolute',
                            top: '6px',
                            right: '6px',
                            background: 'rgba(168, 85, 247, 0.9)',
                            color: '#ffffff',
                            fontSize: '0.62rem',
                            fontWeight: 800,
                            padding: '1px 5px',
                            borderRadius: '3px',
                            boxShadow: '0 2px 6px rgba(0,0,0,0.5)',
                            pointerEvents: 'none'
                          }}>
                            ● CDL
                          </div>
                        )}
                      </div>
                      );
                    })() : (
                      <div className="clip-img" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#333' }}>No Still</div>
                    )}
                    <div className="clip-info">
                      <div className="clip-name" title={clip.name} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
                        <span style={{ wordBreak: 'break-all', paddingRight: '0.5rem' }}>{clip.name}</span>
                        <div style={{ display: 'flex', gap: '0.25rem', alignSelf: 'flex-start', flexShrink: 0 }}>
                          <button
                            className="btn btn-secondary"
                            style={{ padding: '0.15rem 0.4rem', fontSize: '0.65rem', display: 'flex', alignItems: 'center', gap: '0.2rem' }}
                            onClick={() => {
                              apiFetch("/api/system/open_in_finder", {
                                method: "POST",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ path: clip.ingested_path || clip.folder_location })
                              });
                            }}
                            title="Reveal Original File in Finder"
                          >
                            📂
                          </button>
                          <button
                            className="btn btn-secondary"
                            style={{ padding: '0.15rem 0.4rem', fontSize: '0.65rem', display: 'flex', alignItems: 'center', gap: '0.2rem' }}
                            disabled={!(clip.proxy_path || clip.proxy_path_symlink)}
                            onClick={() => setPlayingClip(playingClip === (clip.id || clip.name) ? null : (clip.id || clip.name))}
                            title={!(clip.proxy_path || clip.proxy_path_symlink) ? "No proxy available" : "Preview inline"}
                          >
                            ▶
                          </button>
                        </div>
                      </div>
                      <div style={{ fontSize: '0.75rem', color: 'var(--primary)', marginBottom: '0.5rem', marginTop: '0.25rem' }}>
                        {clip.shoot_date} • {clip.project_title}
                      </div>
                      
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem', fontSize: '0.8rem', marginBottom: '0.5rem' }}>
                        <div style={{ background: 'var(--bg-color)', padding: '0.25rem', borderRadius: '4px' }}>
                          <div style={{ color: 'var(--text-muted)', fontSize: '0.65rem' }}>SCENE</div>
                          <div>{clip.scene || '-'}</div>
                        </div>
                        <div style={{ background: 'var(--bg-color)', padding: '0.25rem', borderRadius: '4px' }}>
                          <div style={{ color: 'var(--text-muted)', fontSize: '0.65rem' }}>SHOT/TAKE</div>
                          <div>{clip.shot || '-'}/{clip.take || '-'}</div>
                        </div>
                      </div>
                      
                      {clip.location && (
                        <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginBottom: '0.25rem', background: 'var(--bg-color)', padding: '0.25rem', borderRadius: '4px', textAlign: 'center' }}>
                           📍 {clip.location}
                        </div>
                      )}
                      
                      <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)', wordBreak: 'break-all' }}>
                        <strong>Folder:</strong> {clip.folder_location}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      <button id="btn-about" style={{ display: 'none' }} onClick={() => setAboutOpen(true)} />

      {aboutOpen && (
        <div className="modal-overlay" onClick={() => setAboutOpen(false)}>
          <div className="modal-content" onClick={e => e.stopPropagation()} style={{ maxWidth: '640px', background: '#18181b', border: '1px solid #3f3f46', borderRadius: '12px', boxShadow: '0 20px 40px rgba(0,0,0,0.6)' }}>
            <div className="modal-header" style={{ padding: '0.85rem 1.25rem', borderBottom: '1px solid #27272a', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <img src="/logo.png" alt="LoaderFlow" style={{ width: '24px', height: '24px' }} />
                <h3 style={{ margin: 0, fontSize: '1rem', color: '#f4f4f5', fontWeight: 600 }}>About {systemEdition?.is_studio ? 'LoaderFlow Pro' : 'LoaderFlow'}</h3>
                {systemEdition?.is_studio && <span className="badge-studio" style={{ marginLeft: '4px' }}>PRO</span>}
              </div>
              <button className="close-button" onClick={() => setAboutOpen(false)} style={{ background: 'none', border: 'none', color: '#a1a1aa', cursor: 'pointer', fontSize: '1.1rem', padding: 0 }}>✕</button>
            </div>

            {/* TAB SELECTOR */}
            <div style={{ display: 'flex', background: '#121215', padding: '6px 1.25rem', gap: '8px', borderBottom: '1px solid #27272a' }}>
              <button
                type="button"
                onClick={() => setAboutTab('info')}
                style={{
                  flex: 1,
                  padding: '7px 10px',
                  borderRadius: '6px',
                  border: 'none',
                  background: aboutTab === 'info' ? '#e86a25' : 'transparent',
                  color: aboutTab === 'info' ? '#fff' : '#a1a1aa',
                  fontWeight: 700,
                  fontSize: '0.75rem',
                  cursor: 'pointer',
                  transition: 'all 0.15s ease'
                }}
              >
                🚀 Product & Team
              </button>
              <button
                type="button"
                onClick={() => setAboutTab('licenses')}
                style={{
                  flex: 1,
                  padding: '7px 10px',
                  borderRadius: '6px',
                  border: 'none',
                  background: aboutTab === 'licenses' ? '#e86a25' : 'transparent',
                  color: aboutTab === 'licenses' ? '#fff' : '#a1a1aa',
                  fontWeight: 700,
                  fontSize: '0.75rem',
                  cursor: 'pointer',
                  transition: 'all 0.15s ease'
                }}
              >
                📜 Open Source & SDKs
              </button>
              <button
                type="button"
                onClick={() => setAboutTab('legal')}
                style={{
                  flex: 1,
                  padding: '7px 10px',
                  borderRadius: '6px',
                  border: 'none',
                  background: aboutTab === 'legal' ? '#e86a25' : 'transparent',
                  color: aboutTab === 'legal' ? '#fff' : '#a1a1aa',
                  fontWeight: 700,
                  fontSize: '0.75rem',
                  cursor: 'pointer',
                  transition: 'all 0.15s ease'
                }}
              >
                ⚖️ Legal & Trademarks
              </button>
            </div>

            {/* TAB 1: PRODUCT & TEAM */}
            {aboutTab === 'info' && (
              <div className="modal-body" style={{ padding: '1.25rem', overflowY: 'auto', maxHeight: '420px' }}>
                <div style={{
                  position: 'relative',
                  borderRadius: '8px',
                  overflow: 'hidden',
                  marginBottom: '1rem',
                  border: '1px solid #3f3f46',
                  minHeight: '165px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  backgroundColor: '#09090b'
                }}>
                  <img
                    src="/Pic_About_Box.png"
                    alt="LoaderFlow Banner"
                    onError={(e) => {
                      if (!e.target.src.includes('Splash_Screen.png')) {
                        e.target.src = '/Splash_Screen.png';
                      }
                    }}
                    style={{
                      position: 'absolute',
                      inset: 0,
                      width: '100%',
                      height: '100%',
                      objectFit: 'cover',
                      opacity: 0.55
                    }}
                  />
                  <div style={{
                    position: 'absolute',
                    inset: 0,
                    background: 'linear-gradient(to top, rgba(9,9,11,0.92) 0%, rgba(9,9,11,0.45) 50%, rgba(9,9,11,0.25) 100%)'
                  }} />
                  <div style={{
                    position: 'relative',
                    zIndex: 1,
                    textAlign: 'center',
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    justifyContent: 'center',
                    padding: '12px 16px',
                    textShadow: '0 3px 12px rgba(0,0,0,0.95), 0 1px 4px rgba(0,0,0,1)'
                  }}>
                    <img src="/logo_full.png" alt="LoaderFlow Suite" style={{ maxWidth: '85px', height: 'auto', marginBottom: '4px', filter: 'drop-shadow(0px 4px 10px rgba(0,0,0,0.8))' }} />
                    <div style={{ fontSize: '0.68rem', letterSpacing: '2px', color: '#fbbf24', fontWeight: 800 }}>{systemEdition?.tagline?.toUpperCase() || 'PROFESSIONAL DIT & INGEST SUITE'}</div>
                    <div style={{ marginTop: '2px', color: '#f4f4f5', fontWeight: 700, fontSize: '0.82rem' }}>Version {systemEdition?.version || '2.0.0'} ({systemEdition?.is_studio ? 'Pro Edition' : 'Core Edition'})</div>
                    <div style={{ fontSize: '0.66rem', color: '#38bdf8', marginTop: '4px', fontWeight: 600 }}>
                      {systemEdition?.is_studio
                        ? '⚡ Look Lab • Broadcast DeckLink • SpeedFlow Bridge • SDI Ingest'
                        : '⚡ Multi-Camera Ingest • Proxy Transcode • NLE Conform • DIT Reports'}
                    </div>
                  </div>
                </div>

                  <div style={{ background: '#27272a', padding: '0.85rem 1rem', borderRadius: '8px', marginBottom: '0.75rem', fontSize: '0.72rem', border: '1px solid #3f3f46' }}>
                    <div style={{ color: '#a1a1aa', fontWeight: 700, letterSpacing: '0.5px', fontSize: '0.66rem', textTransform: 'uppercase', marginBottom: '8px' }}>
                      CBUS MULTIMEDIA TEAM:
                    </div>
                    
                    {/* 2-Column Balanced Team Grid */}
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px 24px' }}>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                        <div style={{ display: 'flex', alignItems: 'baseline', gap: '6px' }}>
                          <strong style={{ color: '#f4f4f5', minWidth: '80px' }}>yokitea</strong>
                          <span style={{ color: '#52525b' }}>—</span>
                          <span style={{ color: '#a1a1aa' }}>Design &amp; Programming</span>
                        </div>
                        <div style={{ display: 'flex', alignItems: 'baseline', gap: '6px' }}>
                          <strong style={{ color: '#f4f4f5', minWidth: '80px' }}>ismoyo</strong>
                          <span style={{ color: '#52525b' }}>—</span>
                          <span style={{ color: '#a1a1aa' }}>Technical Consultant</span>
                        </div>
                        <div style={{ display: 'flex', alignItems: 'baseline', gap: '6px' }}>
                          <strong style={{ color: '#f4f4f5', minWidth: '80px' }}>antigravity</strong>
                          <span style={{ color: '#52525b' }}>—</span>
                          <span style={{ color: '#a1a1aa' }}>AI Coding Assistant</span>
                        </div>
                      </div>

                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                        <div style={{ display: 'flex', alignItems: 'baseline', gap: '6px' }}>
                          <strong style={{ color: '#f4f4f5', minWidth: '55px' }}>farid</strong>
                          <span style={{ color: '#52525b' }}>—</span>
                          <span style={{ color: '#a1a1aa' }}>QC Field (Stress Test)</span>
                        </div>
                        <div style={{ display: 'flex', alignItems: 'baseline', gap: '6px' }}>
                          <strong style={{ color: '#f4f4f5', minWidth: '55px' }}>sigit</strong>
                          <span style={{ color: '#52525b' }}>—</span>
                          <span style={{ color: '#a1a1aa' }}>Operasional &amp; Logistic</span>
                        </div>
                      </div>
                    </div>

                    <div style={{ height: '1px', background: '#3f3f46', margin: '10px 0' }}></div>

                    {/* Lower Specs Grid */}
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px 24px' }}>
                      <div>
                        <span style={{ color: '#a1a1aa', fontSize: '0.66rem', textTransform: 'uppercase', letterSpacing: '0.5px' }}>License Tier:</span><br/>
                        <strong style={{ color: '#e86a25', fontSize: '0.74rem', display: 'inline-block', marginTop: '2px' }}>CBUS Studio Commercial License</strong>
                      </div>
                      <div>
                        <span style={{ color: '#a1a1aa', fontSize: '0.66rem', textTransform: 'uppercase', letterSpacing: '0.5px' }}>Verification Standard:</span><br/>
                        <span style={{ color: '#d4d4d8', fontSize: '0.72rem', fontWeight: 600, display: 'inline-block', marginTop: '2px' }}>ASC MHL XML / xxHash64 / MD5 / SHA1</span>
                      </div>
                      <div style={{ gridColumn: '1 / -1', marginTop: '2px' }}>
                        <span style={{ color: '#a1a1aa', fontSize: '0.66rem', textTransform: 'uppercase', letterSpacing: '0.5px' }}>Supported Camera Systems:</span><br/>
                        <span style={{ color: '#d4d4d8', fontSize: '0.70rem', lineHeight: '1.4', display: 'inline-block', marginTop: '2px' }}>
                          ARRI (LogC3/LogC4), RED (R3D IPP2), Blackmagic (BRAW Gen5), Sony (S-Log3), Canon (C-Log2/3), ProRes, DNxHR
                        </span>
                      </div>
                    </div>
                  </div>

                  <div style={{ fontSize: '0.68rem', color: '#a1a1aa', background: 'rgba(0,0,0,0.3)', padding: '0.60rem 0.85rem', borderRadius: '6px', borderLeft: '3px solid #e86a25', lineHeight: '1.4' }}>
                    <strong style={{ color: '#f4f4f5', display: 'inline', marginRight: '4px' }}>🛡️ Official MHL Standard Verification:</strong>
                    Includes real-time multi-threaded xxHash64, MD5, and SHA1 checksum verification, producing official ASC Media Hash List (.mhl) reports for cinema insurance, post-production conforming &amp; laboratory handoff.
                  </div>
                </div>
              )}

              {/* TAB 2: OPEN SOURCE & THIRD-PARTY SDK LICENSES */}
              {aboutTab === 'licenses' && (
                <div className="modal-body" style={{ padding: '1.25rem', overflowY: 'auto', maxHeight: '420px' }}>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', fontSize: '0.73rem' }}>
                    <div style={{ background: '#27272a', padding: '8px 10px', borderRadius: '6px', borderLeft: '3px solid #10b981' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <strong style={{ color: '#f4f4f5', fontSize: '0.80rem' }}>FFmpeg &amp; FFprobe Media Engine</strong>
                        <span style={{ fontSize: '0.65rem', color: '#10b981', background: 'rgba(16,185,129,0.15)', padding: '2px 6px', borderRadius: '4px', border: '1px solid rgba(16,185,129,0.3)' }}>LGPL v2.1+ / GPL v3.0+</span>
                      </div>
                      <div style={{ color: '#a1a1aa', marginTop: '3px', lineHeight: '1.35' }}>
                        LoaderFlow uses FFmpeg and FFprobe binaries exclusively via standalone CLI subprocess execution (no static/dynamic linking). Source code is available at <a href="https://ffmpeg.org" onClick={(e) => { e.preventDefault(); openExternalUrl('https://ffmpeg.org'); }} style={{ color: '#38bdf8', textDecoration: 'underline', cursor: 'pointer' }}>https://ffmpeg.org</a>.
                      </div>
                    </div>

                    <div style={{ background: '#27272a', padding: '8px 10px', borderRadius: '6px', borderLeft: '3px solid #10b981' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <strong style={{ color: '#f4f4f5', fontSize: '0.80rem' }}>Blackmagic Design RAW SDK</strong>
                        <span style={{ fontSize: '0.65rem', color: '#10b981', background: 'rgba(16,185,129,0.15)', padding: '2px 6px', borderRadius: '4px', border: '1px solid rgba(16,185,129,0.3)' }}>Developer SDK License</span>
                      </div>
                      <div style={{ color: '#a1a1aa', marginTop: '3px', lineHeight: '1.35' }}>
                        Native Blackmagic RAW integration under Developer SDK License. Blackmagic RAW™ &amp; libBlackmagicRawAPI are property of Blackmagic Design Pty. Ltd. (<a href="https://www.blackmagicdesign.com/developer" onClick={(e) => { e.preventDefault(); openExternalUrl('https://www.blackmagicdesign.com/developer'); }} style={{ color: '#38bdf8', textDecoration: 'underline', cursor: 'pointer' }}>blackmagicdesign.com</a>).
                      </div>
                    </div>

                    <div style={{ background: '#27272a', padding: '8px 10px', borderRadius: '6px', borderLeft: '3px solid #10b981' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <strong style={{ color: '#f4f4f5', fontSize: '0.80rem' }}>RED Digital Cinema R3D SDK</strong>
                        <span style={{ fontSize: '0.65rem', color: '#10b981', background: 'rgba(16,185,129,0.15)', padding: '2px 6px', borderRadius: '4px', border: '1px solid rgba(16,185,129,0.3)' }}>RED SDK License Agreement</span>
                      </div>
                      <div style={{ color: '#a1a1aa', marginTop: '3px', lineHeight: '1.35' }}>
                        Native REDCODE decoding under RED R3D SDK License Agreement. REDCODE®, R3D®, and IPP2® are property of RED Digital Cinema, LLC (<a href="https://www.red.com" onClick={(e) => { e.preventDefault(); openExternalUrl('https://www.red.com'); }} style={{ color: '#38bdf8', textDecoration: 'underline', cursor: 'pointer' }}>red.com</a>).
                      </div>
                    </div>

                    <div style={{ background: '#27272a', padding: '8px 10px', borderRadius: '6px', borderLeft: '3px solid #10b981' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <strong style={{ color: '#f4f4f5', fontSize: '0.80rem' }}>ARRI Reference Tool (art-cmd) &amp; SDK</strong>
                        <span style={{ fontSize: '0.65rem', color: '#10b981', background: 'rgba(16,185,129,0.15)', padding: '2px 6px', borderRadius: '4px', border: '1px solid rgba(16,185,129,0.3)' }}>ARRI Software License</span>
                      </div>
                      <div style={{ color: '#a1a1aa', marginTop: '3px', lineHeight: '1.35' }}>
                        ARRIRAW decoding and LogC Look Management under ARRI license terms. ARRI®, ALEXA®, and LogC® are property of Arnold &amp; Richter Cine Technik GmbH &amp; Co. Betriebs KG (<a href="https://www.arri.com" onClick={(e) => { e.preventDefault(); openExternalUrl('https://www.arri.com'); }} style={{ color: '#38bdf8', textDecoration: 'underline', cursor: 'pointer' }}>arri.com</a>).
                      </div>
                    </div>

                    <div style={{ background: '#27272a', padding: '8px 10px', borderRadius: '6px', borderLeft: '3px solid #10b981' }}>
                      <strong style={{ color: '#f4f4f5', fontSize: '0.80rem' }}>Core Application Libraries (MIT, BSD, Apache 2.0)</strong>
                      <div style={{ color: '#a1a1aa', marginTop: '3px', lineHeight: '1.35' }}>
                        &bull; <strong>FastAPI / Pydantic / Uvicorn:</strong> MIT &amp; BSD-3-Clause.<br/>
                        &bull; <strong>python-xxhash:</strong> BSD-2-Clause (xxHash &copy; Yann Collet).<br/>
                        &bull; <strong>pywebview:</strong> BSD-3-Clause (&copy; Roman Sirokov).<br/>
                        &bull; <strong>React &amp; Vite:</strong> MIT License (Meta &amp; Evan You).<br/>
                        &bull; <strong>ReportLab &amp; fpdf2:</strong> BSD &amp; LGPL Licenses.<br/>
                        &bull; <strong>NumPy &amp; SciPy:</strong> BSD-3-Clause.
                      </div>
                    </div>

                    {/* OFFLINE LEGAL & LICENSE ACCESS */}
                    <div style={{ background: 'rgba(232, 106, 37, 0.1)', border: '1px solid rgba(232, 106, 37, 0.3)', padding: '8px 12px', borderRadius: '6px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px' }}>
                      <div>
                        <div style={{ color: '#f4f4f5', fontWeight: 600, fontSize: '0.76rem' }}>Complete Offline License Document (LICENSES.txt)</div>
                        <div style={{ color: '#a1a1aa', fontSize: '0.66rem', marginTop: '2px' }}>Bundled in application resources for full offline compliance.</div>
                      </div>
                      <div style={{ display: 'flex', gap: '8px', flexShrink: 0 }}>
                        <button 
                          onClick={loadFullLicenses}
                          disabled={loadingLicenseText}
                          style={{ background: '#e86a25', color: '#fff', border: 'none', padding: '5px 10px', borderRadius: '4px', fontSize: '0.70rem', fontWeight: 600, cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '4px' }}>
                          📄 {loadingLicenseText ? 'Loading...' : 'View Full Document'}
                        </button>
                        <button 
                          onClick={openLicensesFileExternally}
                          style={{ background: '#27272a', color: '#e4e4e7', border: '1px solid #3f3f46', padding: '5px 10px', borderRadius: '4px', fontSize: '0.70rem', fontWeight: 600, cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '4px' }}>
                          📂 Open in Editor
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* TAB 3: LEGAL & TRADEMARKS */}
              {aboutTab === 'legal' && (
                <div className="modal-body" style={{ padding: '1.25rem', overflowY: 'auto', maxHeight: '420px' }}>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', fontSize: '0.73rem', color: '#a1a1aa' }}>
                    <div style={{ background: 'rgba(239, 68, 68, 0.1)', border: '1px solid rgba(239, 68, 68, 0.3)', padding: '10px', borderRadius: '6px' }}>
                      <strong style={{ color: '#ef4444', display: 'block', marginBottom: '4px', fontSize: '0.8rem' }}>DISCLAIMER OF WARRANTY &amp; LIMITATION OF LIABILITY:</strong>
                      LoaderFlow is provided "AS IS" without warranty of any kind, either express or implied, including but not limited to the implied warranties of merchantability and fitness for a particular purpose. In no event shall the authors, developers, or copyright holders be liable for any claim, damages, data loss, card corruption, or other liability arising from, out of, or in connection with the software or the use or other dealings in the software. Users must independently verify checksum hashes before re-formatting camera media.
                    </div>

                    <div style={{ background: '#27272a', padding: '10px', borderRadius: '6px' }}>
                      <strong style={{ color: '#f4f4f5', display: 'block', marginBottom: '4px', fontSize: '0.8rem' }}>TRADEMARKS &amp; BRAND ACKNOWLEDGEMENTS:</strong>
                      All trademarks, service marks, trade names, trade dress, product names, and logos appearing in LoaderFlow are the property of their respective owners:
                      <ul style={{ margin: '6px 0 0 16px', padding: 0 }}>
                        <li><strong>ARRI®, ALEXA®, AMIRA®, and LogC®</strong> are registered trademarks of Arnold &amp; Richter Cine Technik GmbH &amp; Co. Betriebs KG.</li>
                        <li><strong>RED®, REDCODE®, R3D®, and IPP2®</strong> are registered trademarks of RED Digital Cinema, LLC.</li>
                        <li><strong>Blackmagic Design®, Blackmagic RAW™, URSA®, and DaVinci Resolve®</strong> are registered trademarks of Blackmagic Design Pty. Ltd.</li>
                        <li><strong>Sony®, CineAlta™, Venice™, and S-Log3®</strong> are registered trademarks of Sony Group Corporation.</li>
                        <li><strong>Canon®, EOS®, and Cinema EOS®</strong> are registered trademarks of Canon Inc.</li>
                        <li><strong>Apple®, macOS®, ProRes®, Final Cut Pro®, and QuickTime®</strong> are registered trademarks of Apple Inc.</li>
                        <li><strong>Adobe® and Premiere Pro®</strong> are registered trademarks of Adobe Inc.</li>
                        <li><strong>Avid® and Media Composer®</strong> are registered trademarks of Avid Technology, Inc.</li>
                        <li><strong>ASC® and ASC Media Hash List (ASC MHL)</strong> are trademarks of the American Society of Cinematographers.</li>
                      </ul>
                      <div style={{ marginTop: '8px', fontStyle: 'italic', color: '#71717a' }}>
                        Reference to these trademarks is strictly for descriptive, identification, and technical compatibility purposes and does not imply endorsement, sponsorship, or affiliation with LoaderFlow.
                      </div>
                    </div>
                  </div>
                </div>
              )}

            <div className="modal-footer" style={{ padding: '0.85rem 1.25rem', borderTop: '1px solid #27272a', display: 'flex', justifyContent: 'flex-end' }}>
              <button className="btn btn-primary" onClick={() => setAboutOpen(false)} style={{ padding: '0.5rem 1.5rem', fontSize: '0.85rem', fontWeight: 600 }}>Close</button>
            </div>
          </div>
        </div>
      )}

      {/* FULL OFFLINE LICENSES VIEWER MODAL */}
      {showFullLicenseModal && (
        <div className="modal-overlay" onClick={() => setShowFullLicenseModal(false)} style={{ zIndex: 1100 }}>
          <div className="modal-content" onClick={e => e.stopPropagation()} style={{ maxWidth: '820px', width: '92%', height: '80vh', display: 'flex', flexDirection: 'column', background: '#18181b', border: '1px solid #3f3f46', borderRadius: '12px', boxShadow: '0 25px 60px rgba(0,0,0,0.85)' }}>
            <div className="modal-header" style={{ padding: '1.1rem 1.5rem', borderBottom: '1px solid #27272a', display: 'flex', justifyContent: 'space-between', alignItems: 'center', background: '#121214', borderTopLeftRadius: '12px', borderTopRightRadius: '12px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <span style={{ fontSize: '1.25rem' }}>📄</span>
                <div>
                  <h3 style={{ margin: 0, fontSize: '1.05rem', color: '#f4f4f5', fontWeight: 700 }}>Open Source &amp; SDK Licenses (LICENSES.txt)</h3>
                  <p style={{ margin: '2px 0 0', fontSize: '0.72rem', color: '#a1a1aa' }}>Full bundled legal texts for offline compliance &amp; third-party attribution</p>
                </div>
              </div>
              <button 
                onClick={() => setShowFullLicenseModal(false)} 
                style={{ background: 'transparent', border: 'none', color: '#a1a1aa', fontSize: '1.4rem', cursor: 'pointer', lineHeight: 1 }}>
                &times;
              </button>
            </div>

            <div className="modal-body" style={{ flex: 1, padding: '1.25rem 1.5rem', overflowY: 'auto', background: '#09090b' }}>
              <pre style={{ 
                margin: 0, 
                fontFamily: 'SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace', 
                fontSize: '0.74rem', 
                lineHeight: '1.5', 
                color: '#d4d4d8', 
                whiteSpace: 'pre-wrap', 
                wordBreak: 'break-word',
                userSelect: 'text'
              }}>
                {fullLicenseText || 'Loading license document...'}
              </pre>
            </div>

            <div className="modal-footer" style={{ padding: '0.9rem 1.5rem', borderTop: '1px solid #27272a', display: 'flex', justifyContent: 'space-between', alignItems: 'center', background: '#121214', borderBottomLeftRadius: '12px', borderBottomRightRadius: '12px' }}>
              <button 
                onClick={openLicensesFileExternally}
                style={{ background: '#27272a', color: '#e4e4e7', border: '1px solid #3f3f46', padding: '0.45rem 1rem', borderRadius: '6px', fontSize: '0.78rem', fontWeight: 600, cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '6px' }}>
                📂 Open in System Editor
              </button>
              <button 
                className="btn btn-primary" 
                onClick={() => setShowFullLicenseModal(false)} 
                style={{ padding: '0.45rem 1.4rem', fontSize: '0.82rem', fontWeight: 600 }}>
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ORPHAN / QUARANTINE ACTION MODAL */}
      {orphanModal && (
        <div className="modal-overlay" onClick={() => setOrphanModal(null)}>
          <div className="modal-content" onClick={e => e.stopPropagation()} style={{ maxWidth: '520px', background: '#18181b', border: '1px solid #3f3f46', borderRadius: '12px', boxShadow: '0 20px 40px rgba(0,0,0,0.7)' }}>
            <div className="modal-header" style={{ padding: '1.25rem 1.5rem', borderBottom: '1px solid #27272a', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <span style={{ fontSize: '1.2rem' }}>
                  {orphanModal.type === 'quarantine' ? '📦' : orphanModal.type === 'restore' ? '↩️' : orphanModal.type === 'delete' ? '🗑️' : '🔄'}
                </span>
                <h3 style={{ margin: 0, fontSize: '1.05rem', color: '#f4f4f5', fontWeight: 700 }}>
                  {orphanModal.type === 'quarantine' && 'Move to Quarantine Vault'}
                  {orphanModal.type === 'restore' && 'Restore to Project & Re-Ingest'}
                  {orphanModal.type === 'delete' && 'Confirm Deletion'}
                  {orphanModal.type === 'reindex' && 'Re-Ingest Clips to Shoot List'}
                </h3>
              </div>
              <button className="close-button" onClick={() => setOrphanModal(null)} style={{ background: 'none', border: 'none', color: '#a1a1aa', cursor: 'pointer', fontSize: '1.2rem' }}>✕</button>
            </div>

            <div className="modal-body" style={{ padding: '1.25rem 1.5rem', color: '#d4d4d8', fontSize: '0.82rem', lineHeight: '1.5' }}>
              <div style={{ padding: '10px 12px', background: '#121214', borderRadius: '6px', border: '1px solid #27272a', marginBottom: '1rem' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '4px' }}>
                  <span style={{ color: '#9ca3af', fontSize: '0.75rem', fontWeight: 600 }}>TARGET:</span>
                  <span style={{ color: '#e86a25', fontWeight: 700, fontSize: '0.75rem' }}>{orphanModal.node?.size || 'N/A'}</span>
                </div>
                <div style={{ fontWeight: 700, color: '#fff', fontSize: '0.88rem', wordBreak: 'break-all' }}>
                  {orphanModal.node?.name}
                </div>
                <div style={{ fontSize: '0.68rem', color: '#6b7280', marginTop: '2px', wordBreak: 'break-all' }}>
                  {orphanModal.node?.path}
                </div>
              </div>

              {orphanModal.type === 'quarantine' && (
                <div>
                  <p style={{ margin: '0 0 8px' }}>
                    This folder will be moved to <code>_quarantine/</code> inside your project directory.
                  </p>
                  <ul style={{ margin: 0, paddingLeft: '1.2rem', color: '#a1a1aa', fontSize: '0.78rem' }}>
                    <li>The raw media files will remain safely preserved on your disk.</li>
                    <li>The folder will be completely excluded from all 7 export reports and Shoot List.</li>
                    <li>You can restore or delete it at any time.</li>
                  </ul>
                </div>
              )}

              {orphanModal.type === 'restore' && (
                <div>
                  <p style={{ margin: '0 0 10px', color: '#34d399', fontWeight: 600 }}>
                    ↩️ Ingest & Restore from Quarantine:
                  </p>
                  
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', background: '#141416', padding: '12px', borderRadius: '8px', border: '1px solid #27272a', marginBottom: '10px' }}>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.72rem', color: '#9ca3af', fontWeight: 700, marginBottom: '4px' }}>
                        DESTINATION CARD NAME:
                      </label>
                      <input 
                        type="text" 
                        value={restoreCardName} 
                        onChange={e => setRestoreCardName(e.target.value)}
                        placeholder="e.g. PKM_Card_18"
                        style={{ width: '100%', padding: '0.4rem 0.6rem', fontSize: '0.85rem', background: '#09090b', border: '1px solid #3f3f46', borderRadius: '4px', color: '#fff', fontWeight: 'bold' }}
                      />
                      <span style={{ fontSize: '0.68rem', color: '#71717a', marginTop: '2px', display: 'block' }}>
                        Will be restored into: <code>ingested_raw/{restoreCardName || 'CardName'}</code>
                      </span>
                    </div>

                    <div style={{ display: 'grid', gridTemplateColumns: projectType === 'series' ? '1fr 1fr' : '1fr', gap: '8px' }}>
                      <div>
                        <label style={{ display: 'block', fontSize: '0.72rem', color: '#9ca3af', fontWeight: 700, marginBottom: '4px' }}>
                          CAMERA TAG (OPTIONAL):
                        </label>
                        <input 
                          type="text" 
                          value={restoreCameraTag} 
                          onChange={e => setRestoreCameraTag(e.target.value)}
                          placeholder="e.g. CAM A / A"
                          style={{ width: '100%', padding: '0.4rem 0.6rem', fontSize: '0.82rem', background: '#09090b', border: '1px solid #3f3f46', borderRadius: '4px', color: '#38bdf8', fontFamily: 'monospace', fontWeight: 'bold' }}
                        />
                      </div>

                      {projectType === 'series' && (
                        <div>
                          <label style={{ display: 'block', fontSize: '0.72rem', color: '#9ca3af', fontWeight: 700, marginBottom: '4px' }}>
                            EPISODE (OPTIONAL):
                          </label>
                          <input 
                            type="text" 
                            value={restoreEpisode} 
                            onChange={e => setRestoreEpisode(e.target.value)}
                            placeholder="e.g. 01 / Episode 01"
                            style={{ width: '100%', padding: '0.4rem 0.6rem', fontSize: '0.82rem', background: '#09090b', border: '1px solid #3f3f46', borderRadius: '4px', color: '#e86a25', fontWeight: 'bold' }}
                          />
                        </div>
                      )}
                    </div>
                  </div>

                  <p style={{ margin: '0 0 4px', fontSize: '0.75rem', color: '#a1a1aa' }}>
                    Clips will be automatically re-ingested into canonical folders, frame thumbnails grabbed directly from RAW, and registered into Shoot List.
                  </p>
                </div>
              )}

              {orphanModal.type === 'delete' && (
                <div>
                  <p style={{ margin: '0 0 8px', color: '#ef4444', fontWeight: 600 }}>
                    ⚠️ Warning: You are about to delete this item and all its contents ({orphanModal.node?.size}) from disk.
                  </p>
                  <p style={{ margin: 0, color: '#a1a1aa', fontSize: '0.78rem' }}>
                    Choose <strong>"Move to OS Trash"</strong> to allow recovery from macOS Trash, or <strong>"Permanent Delete"</strong> to immediately reclaim disk space.
                  </p>
                </div>
              )}

              {orphanModal.type === 'reindex' && (
                <div>
                  <p style={{ margin: '0 0 10px', color: '#38bdf8', fontWeight: 600 }}>
                    🔄 Re-Ingest to Shoot List:
                  </p>
                  
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', background: '#141416', padding: '12px', borderRadius: '8px', border: '1px solid #27272a', marginBottom: '10px' }}>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.72rem', color: '#9ca3af', fontWeight: 700, marginBottom: '4px' }}>
                        CARD NAME:
                      </label>
                      <input 
                        type="text" 
                        value={restoreCardName} 
                        onChange={e => setRestoreCardName(e.target.value)}
                        placeholder="e.g. PKM_Card_18"
                        style={{ width: '100%', padding: '0.4rem 0.6rem', fontSize: '0.85rem', background: '#09090b', border: '1px solid #3f3f46', borderRadius: '4px', color: '#fff', fontWeight: 'bold' }}
                      />
                      <span style={{ fontSize: '0.68rem', color: '#71717a', marginTop: '2px', display: 'block' }}>
                        Clips will be assigned to Card: <code>{restoreCardName || 'CardName'}</code>
                      </span>
                    </div>

                    <div style={{ display: 'grid', gridTemplateColumns: projectType === 'series' ? '1fr 1fr' : '1fr', gap: '8px' }}>
                      <div>
                        <label style={{ display: 'block', fontSize: '0.72rem', color: '#9ca3af', fontWeight: 700, marginBottom: '4px' }}>
                          CAMERA TAG (OPTIONAL):
                        </label>
                        <input 
                          type="text" 
                          value={restoreCameraTag} 
                          onChange={e => setRestoreCameraTag(e.target.value)}
                          placeholder="e.g. CAM A / A"
                          style={{ width: '100%', padding: '0.4rem 0.6rem', fontSize: '0.82rem', background: '#09090b', border: '1px solid #3f3f46', borderRadius: '4px', color: '#38bdf8', fontFamily: 'monospace', fontWeight: 'bold' }}
                        />
                      </div>

                      {projectType === 'series' && (
                        <div>
                          <label style={{ display: 'block', fontSize: '0.72rem', color: '#9ca3af', fontWeight: 700, marginBottom: '4px' }}>
                            EPISODE (OPTIONAL):
                          </label>
                          <input 
                            type="text" 
                            value={restoreEpisode} 
                            onChange={e => setRestoreEpisode(e.target.value)}
                            placeholder="e.g. 01 / Episode 01"
                            style={{ width: '100%', padding: '0.4rem 0.6rem', fontSize: '0.82rem', background: '#09090b', border: '1px solid #3f3f46', borderRadius: '4px', color: '#e86a25', fontWeight: 'bold' }}
                          />
                        </div>
                      )}
                    </div>
                  </div>

                  <p style={{ margin: '0 0 4px', fontSize: '0.75rem', color: '#a1a1aa' }}>
                    Clips will be structured into canonical foldering, frame thumbnails grabbed directly from RAW, and registered in Shoot List.
                  </p>
                </div>
              )}
            </div>

            <div className="modal-footer" style={{ padding: '1rem 1.5rem', borderTop: '1px solid #27272a', display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
              <button 
                type="button" 
                className="btn btn-secondary" 
                onClick={() => setOrphanModal(null)} 
                style={{ padding: '0.5rem 1rem', fontSize: '0.8rem', background: '#27272a', color: '#d4d4d8', border: '1px solid #3f3f46' }}
              >
                Cancel
              </button>

              {orphanModal.type === 'quarantine' && (
                <button 
                  type="button" 
                  className="btn btn-primary" 
                  onClick={() => executeOrphanAction(false)} 
                  style={{ padding: '0.5rem 1.25rem', fontSize: '0.8rem', fontWeight: 700, background: '#9333ea', borderColor: '#9333ea' }}
                >
                  📦 Move to _quarantine
                </button>
              )}

              {orphanModal.type === 'restore' && (
                <button 
                  type="button" 
                  className="btn btn-primary" 
                  onClick={() => executeOrphanAction(false)} 
                  style={{ padding: '0.5rem 1.25rem', fontSize: '0.8rem', fontWeight: 700, background: '#059669', borderColor: '#059669' }}
                >
                  ↩️ Restore & Re-Ingest
                </button>
              )}

              {orphanModal.type === 'reindex' && (
                <button 
                  type="button" 
                  className="btn btn-primary" 
                  onClick={() => executeOrphanAction(false)} 
                  style={{ padding: '0.5rem 1.25rem', fontSize: '0.8rem', fontWeight: 700, background: '#0284c7', borderColor: '#0284c7' }}
                >
                  🔄 Re-Ingest to Shoot List
                </button>
              )}

              {orphanModal.type === 'delete' && (
                <>
                  <button 
                    type="button" 
                    className="btn" 
                    onClick={() => executeOrphanAction(false)} 
                    style={{ padding: '0.5rem 1rem', fontSize: '0.8rem', fontWeight: 600, background: '#374151', color: '#fff', border: '1px solid #4b5563' }}
                  >
                    🗑️ Move to OS Trash
                  </button>
                  <button 
                    type="button" 
                    className="btn btn-danger" 
                    onClick={() => executeOrphanAction(true)} 
                    style={{ padding: '0.5rem 1rem', fontSize: '0.8rem', fontWeight: 700, background: '#dc2626', borderColor: '#b91c1c' }}
                  >
                    💥 Permanent Delete
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {showNewProjectModal && (
        <div className="modal-overlay" onClick={() => setShowNewProjectModal(false)}>
          <div className="modal-content" onClick={e => e.stopPropagation()} style={{ maxWidth: '500px' }}>
            <div className="modal-header">
              <h3>Create New Project</h3>
              <button className="close-button" onClick={() => setShowNewProjectModal(false)}>✕</button>
            </div>
            <div className="modal-body" style={{ padding: '20px' }}>
              <div className="form-group" style={{ padding: '0.25rem 0 0.75rem 0' }}>
                <label style={{ display: 'block', marginBottom: '8px', fontSize: '11px', color: '#9ca3af', letterSpacing: '0.05em' }}>PROJECT TYPE</label>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                  <button 
                    type="button"
                    onClick={() => setNewProjectType('movie')}
                    style={{
                      display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '8px',
                      padding: '10px 14px', borderRadius: '6px', cursor: 'pointer', fontWeight: 'bold', fontSize: '13px',
                      background: newProjectType === 'movie' ? 'var(--accent)' : '#262626',
                      color: newProjectType === 'movie' ? '#ffffff' : '#9ca3af',
                      border: newProjectType === 'movie' ? '1px solid var(--accent)' : '1px solid #374151',
                      boxShadow: newProjectType === 'movie' ? '0 0 12px rgba(249, 115, 22, 0.4)' : 'none',
                      transition: 'all 0.15s ease'
                    }}
                  >
                    <Clapperboard size={16} /> Feature Film / Movie
                  </button>
                  <button 
                    type="button"
                    onClick={() => setNewProjectType('series')}
                    style={{
                      display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '8px',
                      padding: '10px 14px', borderRadius: '6px', cursor: 'pointer', fontWeight: 'bold', fontSize: '13px',
                      background: newProjectType === 'series' ? 'var(--accent)' : '#262626',
                      color: newProjectType === 'series' ? '#ffffff' : '#9ca3af',
                      border: newProjectType === 'series' ? '1px solid var(--accent)' : '1px solid #374151',
                      boxShadow: newProjectType === 'series' ? '0 0 12px rgba(249, 115, 22, 0.4)' : 'none',
                      transition: 'all 0.15s ease'
                    }}
                  >
                    📺 Series / Miniseries
                  </button>
                </div>
              </div>
              
              <div className="form-group">
                <label>Project Title / Judul Film</label>
                <input type="text" autoComplete="off" spellCheck="false" value={newProjectTitle} onChange={e => setNewProjectTitle(e.target.value)} placeholder="e.g. Misteri Bakul Nasi" />
              </div>
              
              <div className="form-group">
                <label>Base Directory (Where to create the project folder)</label>
                <div className="input-row">
                  <input type="text" autoComplete="off" spellCheck="false" value={newProjectBaseDir} readOnly placeholder="Select base directory..." />
                  <button className="btn btn-secondary" onClick={() => openPicker('new_project_base')}>Browse</button>
                </div>
              </div>
            </div>
            <div className="modal-footer" style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
              <button className="btn btn-secondary" onClick={() => setShowNewProjectModal(false)}>Cancel</button>
              <button className="btn btn-primary" disabled={!newProjectTitle || !newProjectBaseDir} onClick={async () => {
                let newCode = getProjectCode(newProjectTitle);
                let safeTitle = newCode ? `${newCode}_${newProjectTitle.replace(/ /g, '_')}` : newProjectTitle.replace(/ /g, '_');
                let targetDir = `${newProjectBaseDir}/${safeTitle}`;
                targetDir = targetDir.replace(/\/+/g, '/');
                
                try {
                  const newMeta = {
                    project_type: newProjectType,
                    project_title: newProjectTitle,
                    project_prefix: newCode,
                    episode: '',
                    director: '', dop: '', ph_studio: '', editor: '', loader: '', location: '', shoot_date: ''
                  };
                  
                  const initRes = await apiFetch("/api/project/init", {
                    method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ target_dir: targetDir, project_metadata: newMeta })
                  });
                  if (!initRes.ok) { 
                    const err = await initRes.json().catch(() => ({}));
                    await showAlert("Failed to initialize project: " + extractErrorMessage(err, initRes.statusText || `HTTP ${initRes.status}`)); 
                    return; 
                  }
                  
                  if (isMovingClips) {
                    const moveRes = await apiFetch("/api/clips/move", {
                      method: "POST", headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({ source_dir: destDir, target_dir: targetDir, clip_ids: selectedClips })
                    });
                    if (moveRes.ok) {
                      const data = await moveRes.json();
                      const movedCount = data.moved_count || selectedClips.length;
                      setSelectedClips([]);
                      setDestDir(targetDir);
                      loadMetadata(targetDir);
                      fetchProjectTree(targetDir);
                      setShowNewProjectModal(false);
                      await showAlert(`Project "${newProjectTitle}" created and ${movedCount} clip(s) moved successfully!`);
                    } else {
                      const err = await moveRes.json().catch(() => ({}));
                      await showAlert("Failed to move clips: " + extractErrorMessage(err, moveRes.statusText || `HTTP ${moveRes.status}`));
                    }
                  } else {
                    // Normal project creation
                    setDestDir(targetDir);
                    loadMetadata(targetDir);
                    setShowNewProjectModal(false);
                  }
                } catch (e) {
                  await showAlert("Error creating new project: " + ((e && e.message) || e));
                }
              }}>{isMovingClips ? "Create & Move Clips" : "Create Project"}</button>
            </div>
          </div>
        </div>
      )}
      {settingsOpen && <Settings onClose={() => setSettingsOpen(false)} lang={lang} toggleLanguage={toggleLanguage} destDir={destDir} currentTheme={currentTheme} setCurrentTheme={setCurrentTheme} themesList={themesList} />}

      {/* ─── Quick CDL & Live Feed Color Inspector Modal (LoaderFlow Pro only) ─── */}
      {colorInspectorClip && (systemEdition?.is_studio !== false) && (
        <ModalErrorBoundary onClose={() => setColorInspectorClip(null)}>
          <QuickCDLModal
            clip={colorInspectorClip}
            isLiveFeed={Boolean(colorInspectorClip?.is_live_feed)}
            destDir={destDir || colorInspectorClip?.dest_dir || colorInspectorClip?.project_dir || ''}
            onClose={() => setColorInspectorClip(null)}
            onLookSaved={(clipId, updatedLooks) => {
              if (updatedLooks && typeof updatedLooks === 'object' && !updatedLooks.thumbnail_time) {
                setSessionLooks(updatedLooks);
              }
              const effectiveDir = destDir || colorInspectorClip?.dest_dir || colorInspectorClip?.project_dir;
              if (effectiveDir) {
                // Reload session looks so badge updates immediately
                apiFetch(`/api/color/looks?dest_dir=${encodeURIComponent(effectiveDir)}`)
                  .then(r => r.json())
                  .then(d => { if (d.looks) setSessionLooks(d.looks); })
                  .catch(() => {});
                loadMetadata(effectiveDir);
              }
            }}
          />
        </ModalErrorBoundary>
      )}

      {/* ─── SpeedFlow Native Quick CDL Modal Scrim ─── */}
      {nativeQuickCdlActive && (
        <div className="fixed inset-0 z-[9999] bg-black/80 backdrop-blur-sm flex flex-col items-center justify-center select-none animate-fadeIn">
          <div className="bg-[#121417] border border-[#2a2e37] rounded-lg p-6 shadow-2xl flex flex-col items-center max-w-md text-center">
            <div className="w-8 h-8 border-2 border-amber-500 border-t-transparent rounded-full animate-spin mb-4" />
            <div className="text-amber-400 font-mono text-sm tracking-wider uppercase mb-1">SpeedFlow Native Quick CDL Active</div>
            <div className="text-zinc-400 text-xs">DeckLink SDI Playout & Hardware Grading Cockpit Engaged</div>
            <div className="text-zinc-600 text-[11px] mt-3">Press Esc in SpeedFlow or click Done to return</div>
          </div>
        </div>
      )}

      {/* ─── Project Consolidate & Merge Modal (Multi-SSD) ─── */}
      {showMergeModal && destDir && (
        <ProjectMergeModal
          isOpen={showMergeModal}
          onClose={() => setShowMergeModal(false)}
          targetDestDir={destDir}
          onMergeSuccess={(data) => {
            if (destDir) {
              loadMetadata(destDir);
              fetchStorageTelemetry();
            }
          }}
        />
      )}

      {/* ─── Live Observer Village Portal Modal ─── */}
      <ObserverPortalModal
        isOpen={showObserverModal}
        onClose={() => setShowObserverModal(false)}
      />

      {/* ─── Executive PDF Cover Settings Modal ─── */}
      {showPDFCoverModal && destDir && (
        <PDFCoverModal
          isOpen={showPDFCoverModal}
          onClose={() => setShowPDFCoverModal(false)}
          destDir={destDir}
          clips={clips}
          projectMetadata={{
            project_title: projectTitle,
            title: projectTitle,
            project_prefix: projectPrefix,
            project_code: projectPrefix,
            project_type: projectType,
            episode: episode,
            director: director,
            dop: dop,
            ph_studio: phStudio,
            editor: editor,
            loader: loader,
            shoot_date: shootDate,
            location: location,
            include_cover: includeCoverPdf,
            cover_still_path: selectedCoverStill,
            report_covers: projectCoverMap
          }}
          reportType={reportPreviewType}
          dailyReportDate={dailyReportDate}
          dailyReportEpisode={dailyReportEpisode}
          sceneFilter={reportSceneFilter}
          cardFilter={reportCardFilter}
          projectType={projectType}
          includeCover={includeCoverPdf}
          setIncludeCover={setIncludeCoverPdf}
          onCoverSaved={(stillPath, isInc) => {
            setSelectedCoverStill(stillPath);
            setIncludeCoverPdf(isInc);
            setProjectCoverMap(prev => ({ ...prev, [reportPreviewType]: stillPath }));
            loadMetadata(destDir);
          }}
        />
      )}

      <FilePicker 
        isOpen={pickerOpen} 
        onClose={() => setPickerOpen(false)} 
        onSelect={handlePickerSelect}
        pickFile={pickerTarget === 'lut' || pickerTarget === 'lut2' || pickerTarget.startsWith('lut_card_') || (pickerTarget === 'src' && isSingleFileSrc1) || (pickerTarget === 'src2' && isSingleFileSrc2) || pickerTarget === 'standalone_transcode'}
      />

      {projectSelectionOpen && (
        <div className="modal-overlay">
          <div className="modal-content" style={{ maxWidth: '500px', maxHeight: '80vh', overflowY: 'auto' }}>
            <h2 style={{ marginBottom: '1rem', color: '#f97316' }}>SELECT PROJECT TO OPEN</h2>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
              {scannedProjects.map((proj, idx) => (
                <button 
                  key={idx} 
                  className="btn btn-secondary" 
                  style={{ textAlign: 'left', padding: '1rem', background: '#262626', border: '1px solid #404040' }}
                  onClick={() => {
                    setProjectSelectionOpen(false);
                    setDestDir(proj.path);
                    setReportsAvailable(false);
                    loadMetadata(proj.path);
                  }}
                >
                  <div style={{ fontWeight: 700, fontSize: '1.1rem', color: '#e5e5e5' }}>{proj.title}</div>
                  <div style={{ fontSize: '0.8rem', color: '#a3a3a3', marginTop: '0.2rem', wordBreak: 'break-all', whiteSpace: 'normal' }}>
                    {proj.type.toUpperCase()} • {proj.path || proj.dir}
                  </div>
                </button>
              ))}
            </div>
            <div style={{ marginTop: '1.5rem', textAlign: 'right' }}>
              <button className="btn btn-secondary" onClick={() => setProjectSelectionOpen(false)}>Cancel</button>
            </div>
          </div>
        </div>
      )}
    </div>
    {appModal}

    {/* ─── CLIP META MODAL ─── */}
    {metaClip && (
      <div
        onClick={() => { setMetaClip(null); setMetaData(null); }}
        style={{
          position: 'fixed', inset: 0, zIndex: 9999,
          background: 'rgba(0,0,0,0.72)', backdropFilter: 'blur(6px)',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          padding: '1rem'
        }}
      >
        <div
          onClick={e => e.stopPropagation()}
          style={{
            background: 'linear-gradient(160deg, #0a0f1e 0%, #0d1829 60%, #0a1520 100%)',
            border: '1px solid #1e3a5f',
            borderRadius: '12px',
            boxShadow: '0 24px 60px rgba(0,0,0,0.9), 0 0 0 1px rgba(56,189,248,0.08)',
            width: '100%',
            maxWidth: '640px',
            maxHeight: '85vh',
            overflow: 'hidden',
            display: 'flex',
            flexDirection: 'column',
          }}
        >
          {/* Header */}
          <div style={{
            display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            padding: '0.9rem 1.2rem 0.8rem',
            borderBottom: '1px solid #1e3a5f',
            background: 'rgba(56,189,248,0.04)',
          }}>
            <div>
              <div style={{ fontSize: '0.65rem', color: '#64748b', textTransform: 'uppercase', letterSpacing: '0.1em', marginBottom: '0.2rem' }}>Built-in Footage Metadata</div>
              <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#e2e8f0', fontFamily: 'monospace' }}>
                {metaClip.name || metaClip.file_name || '—'}
              </div>
            </div>
            <button
              onClick={() => { setMetaClip(null); setMetaData(null); }}
              style={{ background: 'none', border: '1px solid #334155', color: '#94a3b8', borderRadius: '6px', width: '28px', height: '28px', cursor: 'pointer', fontSize: '0.85rem', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
            >✕</button>
          </div>

          {/* Body */}
          <div style={{ overflowY: 'auto', padding: '1rem 1.2rem', flex: 1 }}>
            {metaLoading && (
              <div style={{ textAlign: 'center', color: '#38bdf8', padding: '2rem 0', fontSize: '0.85rem' }}>
                ⏳ Reading metadata…
              </div>
            )}
            {!metaLoading && metaData && metaData.error && (
              <div style={{ color: '#f87171', fontSize: '0.8rem', padding: '1rem 0' }}>
                ⚠️ {metaData.error}
              </div>
            )}
            {!metaLoading && metaData && !metaData.error && (() => {
              const Section = ({ title, children }) => (
                <div style={{ marginBottom: '1rem' }}>
                  <div style={{ fontSize: '0.6rem', textTransform: 'uppercase', letterSpacing: '0.12em', color: '#38bdf8', borderBottom: '1px solid #1e3a5f', paddingBottom: '0.3rem', marginBottom: '0.5rem' }}>{title}</div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.2rem 0.5rem' }}>{children}</div>
                </div>
              );
              const Row = ({ label, value }) => value ? (
                <>
                  <div style={{ fontSize: '0.7rem', color: '#64748b', alignSelf: 'center' }}>{label}</div>
                  <div style={{ fontSize: '0.72rem', color: '#cbd5e1', fontFamily: 'monospace', wordBreak: 'break-all' }}>{value}</div>
                </>
              ) : null;

              const durMin = Math.floor(metaData.duration_seconds / 60);
              const durSec = (metaData.duration_seconds % 60).toFixed(2);
              const durationFmt = `${String(durMin).padStart(2,'0')}:${String(durSec).padStart(5,'0')}`;

              return (
                <>
                  <Section title="📷 Camera">
                    <Row label="Brand" value={metaData.camera_brand} />
                    <Row label="Model" value={metaData.camera_model} />
                    <Row label="Company" value={metaData.camera_company} />
                    <Row label="Log Profile" value={metaData.log_profile} />
                    <Row label="Color Science" value={metaData.color_science} />
                    <Row label="Timecode" value={metaData.timecode} />
                    <Row label="ISO" value={metaData.iso} />
                    <Row label="Shutter" value={metaData.shutter} />
                    <Row label="Aperture" value={metaData.aperture} />
                    <Row label="White Balance" value={metaData.white_balance} />
                    <Row label="Lens" value={metaData.lens} />
                  </Section>

                  <Section title="📦 Format">
                    <Row label="Container" value={metaData.container} />
                    <Row label="File Size" value={`${metaData.file_size_mb} MB`} />
                    <Row label="Total Bitrate" value={`${metaData.bitrate_mbps} Mbps`} />
                    <Row label="Duration" value={durationFmt} />
                  </Section>

                  {(metaData.video_codec || metaData.resolution) && (
                    <Section title="🎬 Video Stream">
                      <Row label="Codec" value={metaData.video_codec} />
                      <Row label="Resolution" value={metaData.resolution} />
                      <Row label="Frame Rate" value={metaData.fps ? `${metaData.fps} fps` : ''} />
                      <Row label="Pixel Format" value={metaData.pixel_format} />
                      <Row label="Color Space" value={metaData.color_space} />
                      <Row label="Color Primaries" value={metaData.color_primaries} />
                      <Row label="Transfer" value={metaData.color_transfer} />
                      <Row label="Video Bitrate" value={metaData.video_bitrate} />
                    </Section>
                  )}

                  {metaData.audio_codec && (
                    <Section title="🔊 Audio Stream">
                      <Row label="Codec" value={metaData.audio_codec} />
                      <Row label="Sample Rate" value={metaData.sample_rate ? `${metaData.sample_rate} Hz` : ''} />
                      <Row label="Channels" value={metaData.channels} />
                    </Section>
                  )}

                  {metaData.raw_format_tags && Object.keys(metaData.raw_format_tags).length > 0 && (
                    <div style={{ marginBottom: '0.5rem' }}>
                      <div style={{ fontSize: '0.6rem', textTransform: 'uppercase', letterSpacing: '0.12em', color: '#38bdf8', borderBottom: '1px solid #1e3a5f', paddingBottom: '0.3rem', marginBottom: '0.5rem' }}>🏷️ Raw Container Tags</div>
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.2rem 0.5rem' }}>
                        {Object.entries(metaData.raw_format_tags).map(([k, v]) => (
                          <React.Fragment key={k}>
                            <div style={{ fontSize: '0.65rem', color: '#475569', alignSelf: 'center', padding: '0.15rem 0' }}>{k}</div>
                            <div style={{ fontSize: '0.68rem', color: '#94a3b8', fontFamily: 'monospace', wordBreak: 'break-all', padding: '0.15rem 0' }}>{String(v)}</div>
                          </React.Fragment>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              );
            })()}
          </div>

          {/* Footer */}
          <div style={{ padding: '0.6rem 1.2rem', borderTop: '1px solid #1e3a5f', display: 'flex', justifyContent: 'flex-end', gap: '0.5rem', background: 'rgba(0,0,0,0.2)' }}>
            <button
              className="btn btn-secondary"
              style={{ fontSize: '0.75rem', padding: '0.3rem 0.8rem' }}
              onClick={() => {
                if (!metaData) return;
                const text = JSON.stringify(metaData, null, 2);
                navigator.clipboard.writeText(text).then(() => showAlert('Metadata copied to clipboard!'));
              }}
            >📋 Copy JSON</button>
            <button
              className="btn btn-secondary"
              style={{ fontSize: '0.75rem', padding: '0.3rem 0.8rem' }}
              onClick={() => { setMetaClip(null); setMetaData(null); }}
            >Close</button>
          </div>
        </div>
      </div>
    )}

    {showDeliveryModal && (
      <div className="modal-overlay" style={{ zIndex: 1050, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <div className="modal-content" style={{ maxWidth: '980px', width: '94vw', maxHeight: '90vh', display: 'flex', flexDirection: 'column', padding: 0, overflow: 'hidden', border: '1px solid #1e3a5f', borderRadius: '12px', boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.85)' }}>
          {/* Header */}
          <div style={{ padding: '1rem 1.5rem', background: 'linear-gradient(135deg, #0f172a 0%, #1e293b 100%)', borderBottom: '1px solid #1e3a5f', display: 'flex', alignItems: 'center', gap: '0.75rem', flexShrink: 0 }}>
            <Share2 size={22} style={{ color: '#f97316' }} />
            <div>
              <div style={{ fontWeight: 700, fontSize: '1.05rem', color: '#f8fafc' }}>Export Media & Report</div>
              <div style={{ fontSize: '0.72rem', color: '#64748b', letterSpacing: 1, textTransform: 'uppercase' }}>Delivery Handoff · Follows Current Report State</div>
            </div>
          </div>

          {/* Scrollable Body */}
          <div style={{ padding: '1.25rem 1.5rem', overflowY: 'auto', flex: 1, display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            {/* Active Filter info box */}
            <div style={{ padding: '0.75rem 1rem', background: 'rgba(249,115,22,0.08)', border: '1px solid rgba(249,115,22,0.3)', borderRadius: '6px', display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
              <div style={{ width: 8, height: 8, borderRadius: '50%', background: '#f97316', flexShrink: 0, boxShadow: '0 0 6px #f97316' }} />
              <div>
                <div style={{ fontSize: '0.68rem', color: '#94a3b8', textTransform: 'uppercase', letterSpacing: 1, marginBottom: '0.15rem' }}>Active Filter</div>
                <div style={{ fontWeight: 700, color: '#f97316', fontSize: '0.95rem' }}>
                  {reportPreviewType === 'daily' ? `Daily Report — ${dailyReportDate || 'No Date Selected'}` : 
                   reportPreviewType === 'editor' ? (reportSceneFilter ? `Editor Scene Report — Scene ${reportSceneFilter}` : 'Editor Scene Report (All Scenes)') : 
                   (reportCardFilter ? `Global Report — Card ${reportCardFilter}` : 'Global Card Report (All Cards)')}
                  {projectType === 'series' && dailyReportEpisode ? <span style={{ color: '#94a3b8', fontWeight: 400 }}> · Eps {dailyReportEpisode}</span> : ''}
                </div>
              </div>
            </div>

            {/* Destination */}
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.4rem' }}>
                <label style={{ fontSize: '0.75rem', fontWeight: 600, color: '#64748b', textTransform: 'uppercase', letterSpacing: 1 }}>Folder Tujuan (Shuttle Drive)</label>
                {shuttleDiskUsage && (
                  <span style={{ fontSize: '0.72rem', color: shuttleDiskUsage.free < 5 * 1024 * 1024 * 1024 ? '#f87171' : '#10b981', fontWeight: 600 }}>
                    💾 {(shuttleDiskUsage.free / (1024 * 1024 * 1024)).toFixed(1)} GB free of {(shuttleDiskUsage.total / (1024 * 1024 * 1024)).toFixed(1)} GB ({shuttleDiskUsage.percent}% used)
                    {shuttleDiskUsage.free < 2 * 1024 * 1024 * 1024 && ' ⚠️ LOW SPACE'}
                  </span>
                )}
              </div>
              <div style={{ display: 'flex', gap: '0.5rem' }}>
                <input 
                  type="text" 
                  readOnly
                  value={deliveryTarget} 
                  placeholder="Click Browse to select folder..."
                  style={{ flex: 1, padding: '0.6rem 0.85rem', background: '#0f172a', border: '1px solid #334155', color: deliveryTarget ? '#f8fafc' : '#475569', borderRadius: '6px', fontSize: '0.85rem' }}
                />
                <button 
                  style={{ padding: '0.6rem 1rem', background: '#1e293b', border: '1px solid #334155', color: '#94a3b8', borderRadius: '6px', cursor: 'pointer', fontWeight: 600, fontSize: '0.8rem', whiteSpace: 'nowrap' }}
                  onClick={() => { setShowDeliveryModal(false); setPickerTarget('delivery'); setPickerOpen(true); }}
                >📂 Browse</button>
              </div>
            </div>

            {/* Copy options */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', padding: '0.5rem 0.85rem', background: deliveryCopyRaw ? 'rgba(249,115,22,0.12)' : '#1e293b', border: `1px solid ${deliveryCopyRaw ? 'rgba(249,115,22,0.4)' : '#334155'}`, borderRadius: '6px', fontSize: '0.82rem', color: deliveryCopyRaw ? '#f97316' : '#94a3b8', fontWeight: deliveryCopyRaw ? 700 : 400, transition: 'all 0.2s' }}>
                  <input type="checkbox" checked={deliveryCopyRaw} onChange={e => setDeliveryCopyRaw(e.target.checked)} style={{ accentColor: '#f97316' }} />
                  🎞️ Copy RAW
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', padding: '0.5rem 0.85rem', background: deliveryCopyProxy ? 'rgba(59,130,246,0.12)' : '#1e293b', border: `1px solid ${deliveryCopyProxy ? 'rgba(59,130,246,0.4)' : '#334155'}`, borderRadius: '6px', fontSize: '0.82rem', color: deliveryCopyProxy ? '#60a5fa' : '#94a3b8', fontWeight: deliveryCopyProxy ? 700 : 400, transition: 'all 0.2s' }}>
                  <input type="checkbox" checked={deliveryCopyProxy} onChange={e => setDeliveryCopyProxy(e.target.checked)} style={{ accentColor: '#3b82f6' }} />
                  🎬 Copy Proxy
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', padding: '0.5rem 0.85rem', background: deliveryCopyStills ? 'rgba(16,185,129,0.12)' : '#1e293b', border: `1px solid ${deliveryCopyStills ? 'rgba(16,185,129,0.4)' : '#334155'}`, borderRadius: '6px', fontSize: '0.82rem', color: deliveryCopyStills ? '#10b981' : '#94a3b8', fontWeight: deliveryCopyStills ? 700 : 400, transition: 'all 0.2s' }}>
                  <input type="checkbox" checked={deliveryCopyStills} onChange={e => setDeliveryCopyStills(e.target.checked)} style={{ accentColor: '#10b981' }} />
                  🖼️ Copy Stills
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', padding: '0.5rem 0.85rem', background: deliveryCopyNle ? 'rgba(139,92,246,0.12)' : '#1e293b', border: `1px solid ${deliveryCopyNle ? 'rgba(139,92,246,0.4)' : '#334155'}`, borderRadius: '6px', fontSize: '0.82rem', color: deliveryCopyNle ? '#a78bfa' : '#94a3b8', fontWeight: deliveryCopyNle ? 700 : 400, transition: 'all 0.2s' }}>
                  <input type="checkbox" checked={deliveryCopyNle} onChange={e => setDeliveryCopyNle(e.target.checked)} style={{ accentColor: '#8b5cf6' }} />
                  ⚡ NLE XMLs
                </label>
                {deliveryCopyProxy && (
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer', padding: '0.5rem 0.85rem', background: deliveryRenameProxy ? 'rgba(234, 88, 12, 0.12)' : '#1e293b', border: `1px solid ${deliveryRenameProxy ? 'rgba(234, 88, 12, 0.4)' : '#334155'}`, borderRadius: '6px', fontSize: '0.82rem', color: deliveryRenameProxy ? '#ea580c' : '#94a3b8', fontWeight: deliveryRenameProxy ? 700 : 400, transition: 'all 0.2s' }}>
                    <input type="checkbox" checked={deliveryRenameProxy} onChange={e => setDeliveryRenameProxy(e.target.checked)} style={{ accentColor: '#ea580c' }} />
                    ✨ Auto-Rename
                  </label>
                )}
              </div>
              
              {deliveryCopyProxy && deliveryRenameProxy && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem', background: 'rgba(234, 88, 12, 0.05)', border: '1px solid rgba(234, 88, 12, 0.25)', borderRadius: '6px', padding: '0.85rem 1rem' }}>
                  {renderTagPatternBuilder(true)}
                </div>
              )}
            </div>

            {/* Folder structure preview */}
            <div style={{ padding: '0.75rem 1rem', background: '#0f172a', border: '1px solid #1e293b', borderRadius: '6px', fontFamily: 'monospace', fontSize: '0.72rem', color: '#64748b', lineHeight: 1.8 }}>
              <div style={{ color: '#f97316', fontWeight: 700, marginBottom: '0.25rem' }}>📁 Preview Struktur Folder Delivery Handoff:</div>
              {reportPreviewType === 'editor' ? (
                <>
                  <div>└─ 📁 Editor_Scene_Report/</div>
                  <div>&nbsp;&nbsp;&nbsp;├─ 📁 Card_Name/</div>
                  <div>&nbsp;&nbsp;&nbsp;│&nbsp;&nbsp;└─ 📁 {projectType === 'series' ? 'Episode_XX / ' : ''}Scene_XX/</div>
                  {deliveryCopyRaw && <div>&nbsp;&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;├─ 📁 <span style={{ color: '#f97316' }}>RAW/</span> ← file master media</div>}
                  {deliveryCopyProxy && <div>&nbsp;&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;├─ 📁 <span style={{ color: '#60a5fa' }}>PROXY/</span> ← file proxy edit</div>}
                  {deliveryCopyStills && <div>&nbsp;&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;└─ 📁 <span style={{ color: '#10b981' }}>STILLS/</span> ← file preview stills / LUTs</div>}
                  {deliveryCopyNle && <div>&nbsp;&nbsp;&nbsp;├─ 📁 <span style={{ color: '#a78bfa' }}>NLE_Timeline/</span> ← file .fcpxml & .xml</div>}
                  <div style={{ marginTop: '0.25rem', color: '#475569' }}>&nbsp;&nbsp;&nbsp;└─ 📄 Editor_Scene_Report.pdf</div>
                </>
              ) : reportPreviewType === 'daily' ? (
                <>
                  <div>└─ 📁 DIT_Daily_Report_YYYY-MM-DD/</div>
                  <div>&nbsp;&nbsp;&nbsp;├─ 📁 Card_Name/</div>
                  <div>&nbsp;&nbsp;&nbsp;│&nbsp;&nbsp;└─ 📁 {projectType === 'series' ? 'Episode_XX / ' : ''}Scene_XX/</div>
                  {deliveryCopyRaw && <div>&nbsp;&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;├─ 📁 <span style={{ color: '#f97316' }}>RAW/</span> ← file master media</div>}
                  {deliveryCopyProxy && <div>&nbsp;&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;├─ 📁 <span style={{ color: '#60a5fa' }}>PROXY/</span> ← file proxy edit</div>}
                  {deliveryCopyStills && <div>&nbsp;&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;└─ 📁 <span style={{ color: '#10b981' }}>STILLS/</span> ← file preview stills / LUTs</div>}
                  {deliveryCopyNle && <div>&nbsp;&nbsp;&nbsp;├─ 📁 <span style={{ color: '#a78bfa' }}>NLE_Timeline/</span> ← file .fcpxml & .xml</div>}
                  <div style={{ marginTop: '0.25rem', color: '#475569' }}>&nbsp;&nbsp;&nbsp;└─ 📄 DIT_Daily_Report_YYYY-MM-DD.pdf</div>
                </>
              ) : (
                <>
                  <div>└─ 📁 DIT_Report_Global/</div>
                  <div>&nbsp;&nbsp;&nbsp;├─ 📁 Card_Name/</div>
                  <div>&nbsp;&nbsp;&nbsp;│&nbsp;&nbsp;└─ 📁 {projectType === 'series' ? 'Episode_XX / ' : ''}Scene_XX/</div>
                  {deliveryCopyRaw && <div>&nbsp;&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;├─ 📁 <span style={{ color: '#f97316' }}>RAW/</span> ← file master media</div>}
                  {deliveryCopyProxy && <div>&nbsp;&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;├─ 📁 <span style={{ color: '#60a5fa' }}>PROXY/</span> ← file proxy edit</div>}
                  {deliveryCopyStills && <div>&nbsp;&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;└─ 📁 <span style={{ color: '#10b981' }}>STILLS/</span> ← file preview stills / LUTs</div>}
                  {deliveryCopyNle && <div>&nbsp;&nbsp;&nbsp;├─ 📁 <span style={{ color: '#a78bfa' }}>NLE_Timeline/</span> ← file .fcpxml & .xml</div>}
                  <div style={{ marginTop: '0.25rem', color: '#475569' }}>&nbsp;&nbsp;&nbsp;└─ 📄 DIT_Report_Global.pdf</div>
                </>
              )}
            </div>
          </div>

          {/* Sticky Fixed Footer */}
          <div style={{ padding: '0.85rem 1.5rem', background: '#0f172a', borderTop: '1px solid #1e293b', display: 'flex', gap: '0.75rem', justifyContent: 'flex-end', alignItems: 'center', flexShrink: 0 }}>
            <button style={{ padding: '0.6rem 1.25rem', background: 'transparent', border: '1px solid #334155', color: '#94a3b8', borderRadius: '6px', cursor: 'pointer', fontWeight: 600 }} onClick={() => setShowDeliveryModal(false)}>Cancel</button>
            <button 
              style={{ padding: '0.65rem 1.6rem', background: deliveryTarget ? 'linear-gradient(135deg, #f97316, #ea580c)' : '#374151', border: 'none', color: deliveryTarget ? '#fff' : '#9ca3af', borderRadius: '6px', cursor: deliveryTarget ? 'pointer' : 'not-allowed', fontWeight: 700, fontSize: '0.9rem', display: 'flex', alignItems: 'center', gap: '0.5rem', boxShadow: deliveryTarget ? '0 4px 12px rgba(249,115,22,0.3)' : 'none' }}
              onClick={handleDeliveryExport}
              disabled={!deliveryTarget}
            >
              <Share2 size={16} /> Export & Copy Data
            </button>
          </div>
        </div>
      </div>
    )}

    {/* Single Clip Still Preview Modal with Split Screen */}
    {previewStillModalClip && (
      <div 
        style={{
          position: 'fixed',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          zIndex: 99999,
          background: 'rgba(5, 5, 8, 0.95)',
          backdropFilter: 'blur(8px)',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'stretch',
          justifyContent: 'space-between',
          userSelect: 'none'
        }}
        onKeyDown={(e) => {
          if (e.key === 'Escape') setPreviewStillModalClip(null);
        }}
        tabIndex={0}
      >
        {/* Top Control Bar */}
        <div style={{
          padding: '0.75rem 1.5rem',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          background: 'rgba(18, 18, 20, 0.8)',
          borderBottom: '1px solid rgba(255,255,255,0.08)',
          zIndex: 10
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
            <span style={{ fontSize: '0.9rem', fontWeight: 'bold', color: 'var(--text-muted)', marginRight: '0.25rem' }}>
              STILL PREVIEW:
            </span>

            {/* Prev / Next Clip Navigation */}
            {(() => {
              const clipsList = clips || [];
              const curIdx = clipsList.findIndex(c => c.name === previewStillModalClip.name);
              const totalCount = clipsList.length;

              const goToPrev = () => {
                if (curIdx > 0) setPreviewStillModalClip(clipsList[curIdx - 1]);
                else if (curIdx === 0 && totalCount > 1) setPreviewStillModalClip(clipsList[totalCount - 1]);
              };

              const goToNext = () => {
                if (curIdx !== -1 && curIdx < totalCount - 1) setPreviewStillModalClip(clipsList[curIdx + 1]);
                else if (curIdx === totalCount - 1 && totalCount > 1) setPreviewStillModalClip(clipsList[0]);
              };

              return (
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.25rem', marginRight: '0.75rem' }}>
                  <button
                    onClick={goToPrev}
                    title="Previous Clip [← / A]"
                    style={{
                      padding: '0.4rem 0.65rem',
                      fontSize: '0.85rem',
                      fontWeight: 'bold',
                      borderRadius: '4px',
                      border: '1px solid #3f3f46',
                      background: '#202024',
                      color: 'var(--text-main)',
                      cursor: 'pointer'
                    }}
                  >
                    ◀
                  </button>
                  <span style={{ fontSize: '0.8rem', color: 'var(--accent)', fontWeight: 'bold', padding: '0 0.35rem' }}>
                    {curIdx !== -1 ? `${curIdx + 1} / ${totalCount}` : ''}
                  </span>
                  <button
                    onClick={goToNext}
                    title="Next Clip [→ / D]"
                    style={{
                      padding: '0.4rem 0.65rem',
                      fontSize: '0.85rem',
                      fontWeight: 'bold',
                      borderRadius: '4px',
                      border: '1px solid #3f3f46',
                      background: '#202024',
                      color: 'var(--text-main)',
                      cursor: 'pointer'
                    }}
                  >
                    ▶
                  </button>
                </div>
              );
            })()}

            {/* View Selector Buttons */}
            {(() => {
              const { lut1: lut1Src, log: logSrc, lut2: lut2Src } = resolveClipStills(previewStillModalClip);
              const hasLut1 = !!lut1Src;
              const hasLog = !!logSrc;
              const hasLut2 = !!lut2Src;
              const availableKeys = [hasLut1 ? 'lut1' : null, hasLog ? 'log' : null, hasLut2 ? 'lut2' : null].filter(Boolean);
              const numStills = availableKeys.length;

              const handleViewToggle = (viewKey) => {
                if (viewKey === 'split') {
                  if (previewStillSplitActive) {
                    setPreviewStillSplitActive(false);
                    setPreviewStillActiveViews(prev => [prev[0] || availableKeys[0] || 'log']);
                  } else {
                    setPreviewStillSplitActive(true);
                    let next = [...previewStillActiveViews];
                    if (next.length < 2) {
                      for (const a of availableKeys) {
                        if (!next.includes(a)) next.push(a);
                        if (next.length === 2) break;
                      }
                    }
                    if (next.length < 2 && availableKeys.length >= 2) {
                      next = [availableKeys[0], availableKeys[1]];
                    }
                    setPreviewStillActiveViews(next.slice(0, 2));
                  }
                } else {
                  if (previewStillSplitActive) {
                    setPreviewStillActiveViews(prev => {
                      if (prev.includes(viewKey)) {
                        return prev;
                      }
                      const updated = [...prev, viewKey];
                      if (updated.length > 2) updated.shift();
                      return updated;
                    });
                  } else {
                    setPreviewStillActiveViews([viewKey]);
                  }
                }
              };

              const isBtnActive = (v) => {
                if (v === 'split') return previewStillSplitActive;
                return previewStillActiveViews.includes(v);
              };

              return (
                <>
                  {hasLut1 && (
                    <button
                      onClick={() => handleViewToggle('lut1')}
                      title={`LUT 1 [1]: ${previewStillModalClip.lut1_name || 'LUT 1'}`}
                      style={{
                        padding: '0.4rem 0.9rem',
                        fontSize: '0.85rem',
                        fontWeight: 'bold',
                        borderRadius: '4px',
                        border: isBtnActive('lut1') ? '1px solid #E86A25' : '1px solid #3f3f46',
                        background: isBtnActive('lut1') ? '#E86A25' : '#202024',
                        color: isBtnActive('lut1') ? '#ffffff' : 'var(--text-main)',
                        cursor: 'pointer',
                        transition: 'all 0.15s ease'
                      }}
                    >
                      LUT 1 <span style={{ opacity: 0.7, fontSize: '0.75rem' }}>[1]</span>
                    </button>
                  )}

                  {hasLog && (
                    <button
                      onClick={() => handleViewToggle('log')}
                      title={(() => {
                        const brand = (previewStillModalClip.camera_brand || previewStillModalClip.camera || '').toLowerCase();
                        const card = (previewStillModalClip.card || '').toLowerCase();
                        const clipName = (previewStillModalClip.name || '').toLowerCase();
                        if (brand.includes('red') || card.includes('r3d') || clipName.endsWith('.r3d'))
                          return 'Log [2]: RWG / Log3G10 — Pure RAW Log, No Color Compensation';
                        if (brand.includes('arri') || brand.includes('alexa') || card.includes('arri') || clipName.includes('arri') || clipName.includes('alexa'))
                          return 'Log [2]: LogC4 / LogC3 — Pure RAW Log, No Color Compensation';
                        if (brand.includes('blackmagic') || brand.includes('braw') || card.includes('braw') || clipName.endsWith('.braw'))
                          return 'Log [2]: BMDFilm / BRAW Log — Pure RAW Log, No Color Compensation';
                        if (brand.includes('sony') || card.includes('sony'))
                          return 'Log [2]: S-Log3 / S-Log — Pure Camera Log, No Color Compensation';
                        if (brand.includes('canon') || card.includes('canon'))
                          return 'Log [2]: C-Log / C-Log3 — Pure Camera Log, No Color Compensation';
                        if (brand.includes('panasonic') || card.includes('lumix') || card.includes('panasonic'))
                          return 'Log [2]: V-Log — Pure Camera Log, No Color Compensation';
                        if (brand.includes('dji') || card.includes('dji') || clipName.startsWith('dji_'))
                          return 'Log [2]: D-Log / D-Log M — Pure Camera Log, No Color Compensation';
                        if (brand.includes('fuji') || card.includes('fuji'))
                          return 'Log [2]: F-Log / F-Log2 — Pure Camera Log, No Color Compensation';
                        if (brand.includes('nikon') || card.includes('nikon'))
                          return 'Log [2]: N-Log — Pure Camera Log, No Color Compensation';
                        return 'Log [2]: Pure RAW Log — No Color Compensation';
                      })()}
                      style={{
                        padding: '0.4rem 0.9rem',
                        fontSize: '0.85rem',
                        fontWeight: 'bold',
                        borderRadius: '4px',
                        border: isBtnActive('log') ? '1px solid #E86A25' : '1px solid #3f3f46',
                        background: isBtnActive('log') ? '#E86A25' : '#202024',
                        color: isBtnActive('log') ? '#ffffff' : 'var(--text-main)',
                        cursor: 'pointer',
                        transition: 'all 0.15s ease'
                      }}
                    >
                      Log <span style={{ opacity: 0.7, fontSize: '0.75rem' }}>[2]</span>
                    </button>
                  )}

                  {hasLut2 && (
                    <button
                      onClick={() => handleViewToggle('lut2')}
                      title={`LUT 2 [3]: ${previewStillModalClip.lut2_name || 'LUT 2'}`}
                      style={{
                        padding: '0.4rem 0.9rem',
                        fontSize: '0.85rem',
                        fontWeight: 'bold',
                        borderRadius: '4px',
                        border: isBtnActive('lut2') ? '1px solid #E86A25' : '1px solid #3f3f46',
                        background: isBtnActive('lut2') ? '#E86A25' : '#202024',
                        color: isBtnActive('lut2') ? '#ffffff' : 'var(--text-main)',
                        cursor: 'pointer',
                        transition: 'all 0.15s ease'
                      }}
                    >
                      LUT 2 <span style={{ opacity: 0.7, fontSize: '0.75rem' }}>[3]</span>
                    </button>
                  )}

                  {numStills >= 2 && (
                    <button
                      onClick={() => handleViewToggle('split')}
                      title="Compare (Split) [S]"
                      style={{
                        padding: '0.4rem 0.9rem',
                        fontSize: '0.85rem',
                        fontWeight: 'bold',
                        borderRadius: '4px',
                        border: isBtnActive('split') ? '1px solid #E86A25' : '1px solid #3f3f46',
                        background: isBtnActive('split') ? '#E86A25' : '#202024',
                        color: isBtnActive('split') ? '#ffffff' : 'var(--text-main)',
                        cursor: 'pointer',
                        transition: 'all 0.15s ease',
                        marginLeft: '0.5rem'
                      }}
                    >
                      Compare (Split) <span style={{ opacity: 0.7, fontSize: '0.75rem' }}>[S]</span>
                    </button>
                  )}

                  {previewStillSplitActive && numStills >= 2 && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: '3px', marginLeft: '0.35rem' }}>
                      {[25, 50, 75].map(pct => (
                        <button
                          key={pct}
                          onClick={(e) => {
                            e.preventDefault();
                            e.stopPropagation();
                            setPreviewStillSplitPos(pct);
                          }}
                          title={`Set split point to ${pct}%`}
                          style={{
                            padding: '0.3rem 0.55rem',
                            fontSize: '0.75rem',
                            fontWeight: 'bold',
                            borderRadius: '3px',
                            border: Math.round(previewStillSplitPos) === pct ? '1px solid #E86A25' : '1px solid #3f3f46',
                            background: Math.round(previewStillSplitPos) === pct ? '#E86A25' : '#202024',
                            color: Math.round(previewStillSplitPos) === pct ? '#ffffff' : 'var(--text-muted)',
                            cursor: 'pointer',
                            transition: 'all 0.15s ease'
                          }}
                        >
                          {pct}%
                        </button>
                      ))}
                    </div>
                  )}
                </>
              );
            })()}

            <button
              onClick={() => setPreviewStillFullscreen(!previewStillFullscreen)}
              title="Fullscreen [F]"
              style={{
                padding: '0.4rem 0.9rem',
                fontSize: '0.85rem',
                fontWeight: 'bold',
                borderRadius: '4px',
                border: '1px solid #3f3f46',
                background: previewStillFullscreen ? '#3f3f46' : '#202024',
                color: 'var(--text-main)',
                cursor: 'pointer',
                marginLeft: '0.5rem'
              }}
            >
              ⛶ Fullscreen <span style={{ opacity: 0.7, fontSize: '0.75rem' }}>[F]</span>
            </button>

            {systemEdition?.is_studio && (
              <button
                onClick={toggleDeckLinkModal}
                disabled={deckLinkModalLoading}
                title="Toggle Hardware SDI Output (Blackmagic DeckLink / UltraStudio)"
                style={{
                  padding: '0.4rem 0.9rem',
                  fontSize: '0.85rem',
                  fontWeight: 'bold',
                  borderRadius: '4px',
                  border: deckLinkModalActive ? '1px solid #10b981' : '1px solid #3f3f46',
                  background: deckLinkModalActive ? '#065f46' : '#202024',
                  color: deckLinkModalActive ? '#34d399' : 'var(--text-main)',
                  cursor: 'pointer',
                  marginLeft: '0.5rem',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.4rem',
                  transition: 'all 0.15s ease'
                }}
              >
                <span style={{ fontSize: '0.9rem' }}>🎬</span>
                <span>{deckLinkModalActive ? 'DeckLink SDI (Live)' : 'DeckLink SDI'}</span>
              </button>
            )}
          </div>

          <button
            onClick={() => setPreviewStillModalClip(null)}
            style={{
              padding: '0.35rem 0.75rem',
              fontSize: '1rem',
              fontWeight: 'bold',
              borderRadius: '6px',
              border: '1px solid rgba(255,255,255,0.15)',
              background: 'transparent',
              color: '#94a3b8',
              cursor: 'pointer'
            }}
            title="Close (Esc)"
          >
            ✕
          </button>
        </div>

        {/* Main Center Stage */}
        <div 
          style={{
            flex: 1,
            position: 'relative',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            overflow: 'hidden',
            background: '#09090b',
            padding: previewStillFullscreen ? 0 : '1rem'
          }}
        >
          {(() => {
            const { lut1: lut1Src, log: logSrc, lut2: lut2Src } = resolveClipStills(previewStillModalClip);

            const getImgUrl = (p) => p ? fileUrl(p) : '';

            const orderMap = { 'lut1': 1, 'log': 2, 'lut2': 3 };
            const validActive = previewStillActiveViews.filter(v => (v === 'lut1' && lut1Src) || (v === 'log' && logSrc) || (v === 'lut2' && lut2Src));
            const sortedViews = [...(validActive.length > 0 ? validActive : ['lut1'])].sort((a, b) => (orderMap[a] || 0) - (orderMap[b] || 0));

            const sanitizeLutDisplay = (name, fallback) => {
              if (!name) return fallback;
              let s = name;
              if (s.includes('_cleaned_')) s = s.split('_cleaned_')[0];
              if (s.toLowerCase().startsWith('temp_lut_')) {
                // If it's a generic hex UUID like temp_lut_c8f7913d, fallback to clean name
                return fallback;
              }
              return s || fallback;
            };

            const getName = (v) => {
              if (v === 'lut1') {
                const fallback = (lutDir ? lutDir.split(/[\\/]/).pop().replace(/\.[^/.]+$/, '') : '') || 'LUT 1';
                const candidate = previewStillModalClip.lut1_name ||
                       (previewStillModalClip.lut ? previewStillModalClip.lut.split(/[\\/]/).pop().replace(/\.[^/.]+$/, '') : '') ||
                       fallback;
                return sanitizeLutDisplay(candidate, fallback);
              }
              if (v === 'lut2') {
                const fallback = (lut2Dir ? lut2Dir.split(/[\\/]/).pop().replace(/\.[^/.]+$/, '') : '') || 'LUT 2';
                const candidate = previewStillModalClip.lut2_name ||
                       (previewStillModalClip.lut2 ? previewStillModalClip.lut2.split(/[\\/]/).pop().replace(/\.[^/.]+$/, '') : '') ||
                       fallback;
                return sanitizeLutDisplay(candidate, fallback);
              }
              // LOG: derive color space label from camera brand / clip name
              const brand = (previewStillModalClip.camera_brand || previewStillModalClip.camera || '').toLowerCase();
              const card = (previewStillModalClip.card || '').toLowerCase();
              const clipName = (previewStillModalClip.name || '').toLowerCase();
              if (brand.includes('red') || card.includes('r3d') || clipName.endsWith('.r3d'))
                return 'RWG/Log3G10 \u2013 No Color Comp';
              if (brand.includes('arri') || brand.includes('alexa') || card.includes('arri') || clipName.includes('arri') || clipName.includes('alexa'))
                return 'LogC4/LogC3 \u2013 No Color Comp';
              if (brand.includes('blackmagic') || brand.includes('braw') || card.includes('braw') || clipName.endsWith('.braw'))
                return 'BMDFilm / Log \u2013 No Color Comp';
              if (brand.includes('sony') || card.includes('sony'))
                return 'S-Log3 / S-Log \u2013 No Color Comp';
              if (brand.includes('canon') || card.includes('canon'))
                return 'C-Log / C-Log3 \u2013 No Color Comp';
              if (brand.includes('panasonic') || card.includes('lumix') || card.includes('panasonic'))
                return 'V-Log \u2013 No Color Comp';
              if (brand.includes('dji') || card.includes('dji') || clipName.startsWith('dji_'))
                return 'D-Log / D-Log M \u2013 No Color Comp';
              if (brand.includes('fuji') || card.includes('fuji'))
                return 'F-Log / F-Log2 \u2013 No Color Comp';
              if (brand.includes('nikon') || card.includes('nikon'))
                return 'N-Log \u2013 No Color Comp';
              return 'LOG \u2013 No Color Comp';
            };

            if (!previewStillSplitActive || sortedViews.length < 2) {
              const singleKey = sortedViews[0] || 'log';
              const activeSingleSrc = 
                singleKey === 'lut1' ? getImgUrl(lut1Src || logSrc) :
                singleKey === 'lut2' ? getImgUrl(lut2Src || logSrc) :
                getImgUrl(logSrc || lut1Src);

              return (
                <div style={{ position: 'relative', width: '100%', height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                  <img
                    src={activeSingleSrc}
                    alt="Still Preview"
                    style={{
                      maxWidth: '100%',
                      maxHeight: '100%',
                      width: 'auto',
                      height: 'auto',
                      objectFit: 'contain'
                    }}
                  />
                  <div
                    style={{
                      position: 'absolute',
                      left: '20px',
                      bottom: '20px',
                      padding: '6px 14px',
                      background: singleKey === 'log' ? 'rgba(0,40,40,0.85)' : 'rgba(0,0,0,0.75)',
                      border: singleKey === 'log' ? '1px solid rgba(0,220,180,0.45)' : '1px solid rgba(255,255,255,0.1)',
                      color: singleKey === 'log' ? '#00e5c0' : '#ffffff',
                      fontSize: '12px',
                      fontWeight: 'bold',
                      borderRadius: '4px',
                      zIndex: 25,
                      pointerEvents: 'none',
                      letterSpacing: '0.05em'
                    }}
                  >
                    {getName(singleKey)}
                  </div>
                </div>
              );
            }

            // SPLIT VIEW
            const leftKey = sortedViews[0];
            const rightKey = sortedViews[1];
            const leftSrc = getImgUrl(leftKey === 'lut1' ? lut1Src : leftKey === 'lut2' ? lut2Src : logSrc);
            const rightSrc = getImgUrl(rightKey === 'lut1' ? lut1Src : rightKey === 'lut2' ? lut2Src : logSrc);

            const leftLabel = getName(leftKey);
            const rightLabel = getName(rightKey);

            return (
              <div
                style={{
                  position: 'relative',
                  width: '100%',
                  height: '100%',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  cursor: 'ew-resize',
                  touchAction: 'none',
                  userSelect: 'none'
                }}
                onPointerDown={(e) => {
                  setPreviewStillIsDragging(true);
                  try { e.currentTarget.setPointerCapture(e.pointerId); } catch (_) {}
                  const rect = e.currentTarget.getBoundingClientRect();
                  const x = e.clientX - rect.left;
                  const pct = Math.max(5, Math.min(95, (x / rect.width) * 100));
                  setPreviewStillSplitPos(pct);
                }}
                onPointerMove={(e) => {
                  if (!previewStillIsDragging) return;
                  const rect = e.currentTarget.getBoundingClientRect();
                  const x = e.clientX - rect.left;
                  const pct = Math.max(5, Math.min(95, (x / rect.width) * 100));
                  setPreviewStillSplitPos(pct);
                }}
                onPointerUp={(e) => {
                  setPreviewStillIsDragging(false);
                  try { e.currentTarget.releasePointerCapture(e.pointerId); } catch (_) {}
                }}
                onPointerCancel={() => {
                  setPreviewStillIsDragging(false);
                }}
              >
                {/* Background Image (Right View) */}
                <img
                  src={rightSrc}
                  alt="Right View"
                  style={{
                    position: 'absolute',
                    top: 0,
                    left: 0,
                    width: '100%',
                    height: '100%',
                    objectFit: 'contain',
                    pointerEvents: 'none'
                  }}
                />

                {/* Foreground Image (Left View clipped by percentage) */}
                <img
                  src={leftSrc}
                  alt="Left View"
                  style={{
                    position: 'absolute',
                    top: 0,
                    left: 0,
                    width: '100%',
                    height: '100%',
                    objectFit: 'contain',
                    clipPath: `inset(0 ${100 - previewStillSplitPos}% 0 0)`,
                    pointerEvents: 'none'
                  }}
                />

                {/* Vertical Slider Handle Line */}
                <div
                  style={{
                    position: 'absolute',
                    top: 0,
                    bottom: 0,
                    left: `${previewStillSplitPos}%`,
                    width: '3px',
                    background: '#E86A25',
                    boxShadow: '0 0 8px rgba(232, 106, 37, 0.6)',
                    transform: 'translateX(-50%)',
                    zIndex: 20,
                    pointerEvents: 'none'
                  }}
                >
                  <div
                    style={{
                      position: 'absolute',
                      top: '50%',
                      left: '50%',
                      transform: 'translate(-50%, -50%)',
                      width: '30px',
                      height: '30px',
                      borderRadius: '50%',
                      background: '#E86A25',
                      color: '#09090b',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      fontWeight: 'bold',
                      fontSize: '14px',
                      boxShadow: '0 2px 8px rgba(0,0,0,0.6)'
                    }}
                  >
                    ↔
                  </div>
                </div>

                {/* Left Label */}
                <div
                  style={{
                    position: 'absolute',
                    left: '20px',
                    bottom: '20px',
                    padding: '6px 14px',
                    background: leftKey === 'log' ? 'rgba(0,40,40,0.85)' : 'rgba(0,0,0,0.75)',
                    border: leftKey === 'log' ? '1px solid rgba(0,220,180,0.45)' : '1px solid rgba(255,255,255,0.1)',
                    color: leftKey === 'log' ? '#00e5c0' : '#ffffff',
                    fontSize: '12px',
                    fontWeight: 'bold',
                    borderRadius: '4px',
                    zIndex: 25,
                    pointerEvents: 'none',
                    letterSpacing: '0.05em'
                  }}
                >
                  {leftLabel}
                </div>

                {/* Right Label */}
                <div
                  style={{
                    position: 'absolute',
                    right: '20px',
                    bottom: '20px',
                    padding: '6px 14px',
                    background: rightKey === 'log' ? 'rgba(0,40,40,0.85)' : 'rgba(0,0,0,0.75)',
                    border: rightKey === 'log' ? '1px solid rgba(0,220,180,0.45)' : '1px solid rgba(255,255,255,0.1)',
                    color: rightKey === 'log' ? '#00e5c0' : '#ffffff',
                    fontSize: '12px',
                    fontWeight: 'bold',
                    borderRadius: '4px',
                    zIndex: 25,
                    pointerEvents: 'none',
                    letterSpacing: '0.05em'
                  }}
                >
                  {rightLabel}
                </div>
              </div>
            );
          })()}
        </div>

        {/* Bottom Info Bar */}
        <div style={{
          padding: '0.65rem 1.5rem',
          background: 'rgba(18, 18, 20, 0.85)',
          borderTop: '1px solid rgba(255,255,255,0.08)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          gap: '1.5rem',
          fontSize: '0.85rem',
          color: 'var(--text-muted)',
          flexWrap: 'wrap'
        }}>
          <span>Card: <strong style={{ color: 'var(--accent)' }}>{previewStillModalClip.card || '-'}</strong></span>
          <span>Clip: <strong style={{ color: '#ffffff' }}>{previewStillModalClip.name || '-'}</strong></span>
          <span>
            SCENE: <strong style={{ color: 'var(--accent)' }}>{previewStillModalClip.scene || '-'}</strong> | 
            SHOT: <strong style={{ color: 'var(--accent)' }}>{previewStillModalClip.shot || '-'}</strong> | 
            TAKE: <strong style={{ color: 'var(--accent)' }}>{previewStillModalClip.take || '-'}</strong>
          </span>
          <span>
            Source Res: <strong style={{ color: 'var(--accent)' }}>{previewStillModalClip.resolution || '3840x2160'} ({previewStillModalClip.fps || 25} fps)</strong>
          </span>
        </div>
      </div>
    )}

    {/* Floating Global Operations Lock Modal / Cinema Hardware Data Guard HUD */}
    {isGlobalBusy && (
      <div style={{
        position: 'fixed',
        bottom: '24px',
        right: '24px',
        zIndex: 99999,
        background: 'rgba(15, 15, 18, 0.95)',
        backdropFilter: 'blur(20px)',
        border: (progressState?.description?.toLowerCase().includes('flush') || progressState?.description?.toLowerCase().includes('sync'))
          ? '1px solid rgba(6, 182, 212, 0.5)'
          : '1px solid rgba(249, 115, 22, 0.5)',
        boxShadow: (progressState?.description?.toLowerCase().includes('flush') || progressState?.description?.toLowerCase().includes('sync'))
          ? '0 20px 40px rgba(0,0,0,0.8), 0 0 25px rgba(6, 182, 212, 0.2)'
          : '0 20px 40px rgba(0,0,0,0.8), 0 0 25px rgba(249, 115, 22, 0.2)',
        borderRadius: '12px',
        padding: '1.25rem 1.5rem',
        maxWidth: '430px',
        width: 'calc(100vw - 48px)',
        display: 'flex',
        flexDirection: 'column',
        gap: '0.75rem',
        animation: 'fadeIn 0.2s ease-out'
      }}>
        {(() => {
          let curProgress = 0;
          let curDesc = 'Synchronizing master storage safely...';

          if (deliveryProgress) {
            curProgress = Math.round(deliveryProgress.progress || 0);
            curDesc = deliveryProgress.description || 'Exporting...';
          } else if (progressState) {
            if (progressState.progress !== undefined && progressState.progress !== null) {
              curProgress = Math.round(progressState.progress);
            } else if (progressState.destinations) {
              const dests = Object.values(progressState.destinations);
              if (dests.length > 0) {
                const avg = dests.reduce((acc, d) => acc + (d.progress || 0), 0) / dests.length;
                curProgress = Math.round(avg);
              }
            }
            if (progressState.description) {
              curDesc = progressState.description;
            } else if (progressState.destinations) {
              const dests = Object.values(progressState.destinations);
              const active = dests.find(d => d.status === 'running') || dests[0];
              if (active && active.description) curDesc = active.description;
            }
          }

          const isFlushing = curDesc.toLowerCase().includes('flush') || curDesc.toLowerCase().includes('sync');

          return (
            <>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                  <span style={{ fontSize: '1.3rem' }}>
                    {isFlushing ? '⏳' : '🛡️'}
                  </span>
                  <div>
                    <div style={{
                      fontWeight: 800,
                      fontSize: '0.85rem',
                      letterSpacing: '0.8px',
                      color: isFlushing ? '#22d3ee' : '#fb923c'
                    }}>
                      {isFlushing
                        ? 'FLUSHING HARDWARE CACHE...'
                        : 'HARDWARE WRITE PROTECTION ACTIVE'}
                    </div>
                    <div style={{ fontSize: '0.68rem', color: '#94a3b8', fontWeight: 500 }}>
                      LoaderFlow Cinema Master Guard
                    </div>
                  </div>
                </div>
                <span style={{
                  fontSize: '0.9rem',
                  fontWeight: 800,
                  color: '#f8fafc',
                  background: 'rgba(255,255,255,0.08)',
                  padding: '3px 10px',
                  borderRadius: '6px',
                  fontFamily: 'monospace',
                  border: '1px solid rgba(255,255,255,0.1)'
                }}>
                  {curProgress}%
                </span>
              </div>
              
              <div style={{
                fontSize: '0.78rem',
                color: '#e2e8f0',
                lineHeight: 1.4,
                fontWeight: 500
              }}>
                {curDesc}
              </div>

              <div style={{
                width: '100%',
                height: '6px',
                background: 'rgba(255,255,255,0.08)',
                borderRadius: '3px',
                overflow: 'hidden'
              }}>
                <div style={{
                  width: `${curProgress}%`,
                  height: '100%',
                  background: isFlushing
                    ? 'linear-gradient(90deg, #06b6d4, #3b82f6)'
                    : 'linear-gradient(90deg, #f97316, #fbbf24)',
                  transition: 'width 0.3s ease'
                }}></div>
              </div>
            </>
          );
        })()}

        <div style={{
          fontSize: '0.7rem',
          color: '#cbd5e1',
          background: 'rgba(15, 23, 42, 0.6)',
          padding: '8px 12px',
          borderRadius: '6px',
          border: '1px solid rgba(148, 163, 184, 0.15)',
          borderLeft: (progressState?.description?.toLowerCase().includes('flush') || progressState?.description?.toLowerCase().includes('sync'))
            ? '3px solid #06b6d4'
            : '3px solid #f97316',
          lineHeight: 1.45,
          display: 'flex',
          alignItems: 'center',
          gap: '8px'
        }}>
          <span style={{ fontSize: '1rem', flexShrink: 0 }}>🔒</span>
          <span>
            <strong>Data Integrity Lock:</strong> Storage volumes are protected for safe bit-for-bit transfer. Please keep external drives connected until operation completes.
          </span>
        </div>
      </div>
    )}

    {/* ─── FLOATING RE-INGEST & SYNC HUD NOTIFICATION ─── */}
    {reingestHud && (
      <div style={{
        position: 'fixed',
        bottom: '24px',
        right: '24px',
        zIndex: 99999,
        background: 'rgba(15, 15, 20, 0.95)',
        backdropFilter: 'blur(16px)',
        border: reingestHud.status === 'done' 
          ? '1px solid rgba(52, 211, 153, 0.4)' 
          : reingestHud.status === 'error' 
            ? '1px solid rgba(239, 68, 68, 0.4)' 
            : '1px solid rgba(56, 189, 248, 0.4)',
        boxShadow: reingestHud.status === 'done'
          ? '0 12px 36px rgba(0,0,0,0.8), 0 0 20px rgba(52, 211, 153, 0.2)'
          : reingestHud.status === 'error'
            ? '0 12px 36px rgba(0,0,0,0.8), 0 0 20px rgba(239, 68, 68, 0.2)'
            : '0 12px 36px rgba(0,0,0,0.8), 0 0 20px rgba(56, 189, 248, 0.25)',
        borderRadius: '10px',
        padding: '14px 18px',
        minWidth: '320px',
        maxWidth: '420px',
        display: 'flex',
        flexDirection: 'column',
        gap: '8px',
        animation: 'slideInUp 0.25s cubic-bezier(0.16, 1, 0.3, 1)'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            {reingestHud.status === 'running' ? (
              <span style={{ display: 'inline-block', animation: 'spin 1s linear infinite', fontSize: '1.1rem' }}>🔄</span>
            ) : reingestHud.status === 'done' ? (
              <span style={{ fontSize: '1.1rem' }}>✅</span>
            ) : (
              <span style={{ fontSize: '1.1rem' }}>⚠️</span>
            )}
            <span style={{
              fontSize: '0.78rem',
              fontWeight: 800,
              letterSpacing: '1px',
              color: reingestHud.status === 'done' ? '#34d399' : reingestHud.status === 'error' ? '#ef4444' : '#38bdf8'
            }}>
              {reingestHud.title}
            </span>
          </div>
          <button 
            type="button" 
            onClick={() => setReingestHud(null)}
            style={{ background: 'none', border: 'none', color: '#6b7280', cursor: 'pointer', fontSize: '0.9rem', padding: '0 4px' }}
          >✕</button>
        </div>

        <div style={{ fontSize: '0.75rem', color: '#cbd5e1', lineHeight: '1.4' }}>
          {reingestHud.detail}
        </div>

        {reingestHud.status === 'running' && (
          <div style={{ width: '100%', height: '3px', background: 'rgba(255,255,255,0.1)', borderRadius: '2px', overflow: 'hidden', marginTop: '2px' }}>
            <div style={{
              height: '100%',
              width: '40%',
              background: 'linear-gradient(90deg, #38bdf8, #818cf8)',
              borderRadius: '2px',
              animation: 'shimmerBar 1.2s infinite ease-in-out'
            }} />
          </div>
        )}
      </div>
    )}
    </>
  )
}

export default App


