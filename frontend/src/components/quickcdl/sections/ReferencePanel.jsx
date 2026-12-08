// Extracted from QuickCDLModal.jsx (frontend split, phase 5).

import { formatDuration, formatTimecode, parseClipDuration, parseClipFps } from '../lib/timecode';

export default function ReferencePanel({ state, refs, actions }) {
  const { allClips, clip, currentTime, duration, effectiveRefDuration, isRefLooping, isRefPlaying, isRefSyncLocked, matchLoading, matchResult, refCandidateIdx, refClip, refClipFps, refCurrentTime, refHasCustomLut, refHasVideo, refSessionLook, refStillUrl, refTimeOffset, refVideoCandidates, refVideoFallbackNotice, refVideoUrl, splitScreenMode } = state;
  const { isNativeActiveRef, isPlayingRef, isRefPlayingRef, isRefSeekingRef, isRefSyncLockedRef, lastUploadedRefTimeRef, nativeCurrentTimeRef, pendingRefSeekTargetRef, refCanvasRef, refDurationRef, refHasTextureRef, refImageElementRef, refPlayheadThumbRef, refProgressBarFillRef, refScrubTrackRef, refTimeOffsetRef, refTimecodeDisplayRef, refVideoRef, renderRefWebGLRef, videoRef } = refs;
  const { handleMatchShot, handleRefScrubPointerDown, setIsRefLooping, setIsRefPlaying, setIsRefSyncLocked, setMatchResult, setRefCandidateIdx, setRefClip, setRefCurrentTime, setRefDuration, setRefTimeOffset, stepRefFrame, syncRefPlayback, updateRefProgressBar } = actions;
  return (
    <>
            {/* ─── Split-Screen Reference Panel (Dual Video WebGL + Session Looks) ─── */}
            {splitScreenMode && (
              <div style={{
                width: '50%',
                height: '100%',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                borderLeft: '1px solid rgba(255, 255, 255, 0.15)',
                background: '#06080c',
                position: 'relative',
                flexShrink: 0
              }}>
                {/* Reference HTML5 Video element for WebGL Realtime Texture Pipeline (Full size in layout for AVPlayerLayer GPU frame decode) */}
                <video
                  key={refVideoUrl || 'ref-video-empty'}
                  ref={(el) => {
                    refVideoRef.current = el;
                    if (el) {
                      el.muted = true;
                      el.volume = 0;
                      el.playsInline = true;
                      el.loop = true;
                    }
                  }}
                  src={refVideoUrl || undefined}
                  crossOrigin="anonymous"
                  playsInline
                  muted
                  loop
                  preload="auto"
                  style={{
                    position: 'absolute',
                    top: 0,
                    left: 0,
                    width: '100%',
                    height: '100%',
                    objectFit: 'contain',
                    pointerEvents: 'none',
                    zIndex: 0,
                    opacity: 0.01
                  }}
                  onLoadedData={() => {
                    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                  }}
                  onCanPlay={() => {
                    isRefSeekingRef.current = false;
                    if (pendingRefSeekTargetRef.current !== null) {
                      const nextTarget = pendingRefSeekTargetRef.current;
                      pendingRefSeekTargetRef.current = null;
                      try {
                        if (refVideoRef.current) refVideoRef.current.currentTime = nextTarget;
                      } catch (_) {}
                    }
                    if (isRefPlayingRef.current && refVideoRef.current && refVideoRef.current.paused) {
                      refVideoRef.current.play().catch(() => {});
                    }
                    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                  }}
                  onLoadedMetadata={(e) => {
                    const dur = e.target.duration;
                    if (dur && isFinite(dur) && dur > 0) {
                      setRefDuration(dur);
                      refDurationRef.current = dur;
                    }
                    isRefSeekingRef.current = false;
                    const targetTime = (pendingRefSeekTargetRef.current !== null)
                      ? pendingRefSeekTargetRef.current
                      : 0;
                    pendingRefSeekTargetRef.current = null;
                    try { e.target.currentTime = targetTime; } catch (_) {}
                    updateRefProgressBar(targetTime);
                    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                  }}
                  onSeeked={() => {
                    isRefSeekingRef.current = false;
                    if (pendingRefSeekTargetRef.current !== null) {
                      const nextTarget = pendingRefSeekTargetRef.current;
                      pendingRefSeekTargetRef.current = null;
                      isRefSeekingRef.current = true;
                      try {
                        if (refVideoRef.current) refVideoRef.current.currentTime = nextTarget;
                      } catch (_) {
                        isRefSeekingRef.current = false;
                      }
                    }
                    if (isRefPlayingRef.current && refVideoRef.current && refVideoRef.current.paused) {
                      refVideoRef.current.play().catch(() => {});
                    }
                    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                  }}
                  onError={(e) => {
                    isRefSeekingRef.current = false;
                    pendingRefSeekTargetRef.current = null;
                    console.warn('[RefVideo] Error loading reference video candidate', refCandidateIdx, ':', e.target.error, refVideoUrl);
                    if (refCandidateIdx < refVideoCandidates.length - 1) {
                      console.log('[RefVideo] Falling back to candidate', refCandidateIdx + 1, refVideoCandidates[refCandidateIdx + 1]?.label);
                      setRefCandidateIdx(prev => prev + 1);
                    }
                    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                  }}
                  onEnded={() => {
                    if (refVideoRef.current) {
                      refVideoRef.current.currentTime = 0;
                      if (isRefPlayingRef.current) {
                        refVideoRef.current.play().catch(() => {});
                      } else {
                        setIsRefPlaying(false);
                        isRefPlayingRef.current = false;
                      }
                      if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                    }
                  }}
                />

                {/* WebGL Canvas for Reference Clip with applied Session Look & 3D LUT */}
                <canvas
                  ref={refCanvasRef}
                  width={1920}
                  height={1080}
                  style={{
                    position: 'relative',
                    width: '100%',
                    height: '100%',
                    objectFit: 'contain',
                    display: refClip ? 'block' : 'none',
                    background: 'transparent',
                    zIndex: 1
                  }}
                />

                {/* Notice when selected reference clip has neither playable video nor still thumbnail */}
                {refClip && !refHasVideo && !refStillUrl && (
                  <div style={{
                    position: 'absolute',
                    top: '50%',
                    left: '50%',
                    transform: 'translate(-50%, -50%)',
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    gap: '10px',
                    color: '#94a3b8',
                    background: 'rgba(15, 18, 23, 0.92)',
                    padding: '18px 24px',
                    borderRadius: '8px',
                    border: '1px solid rgba(255, 255, 255, 0.15)',
                    textAlign: 'center',
                    zIndex: 5,
                    backdropFilter: 'blur(8px)'
                  }}>
                    <span style={{ fontSize: '1.8rem' }}>⚠️</span>
                    <div style={{ fontWeight: 600, color: '#e2e8f0', fontSize: '0.85rem' }}>No Proxy or Still Available</div>
                    <div style={{ fontSize: '0.72rem', color: '#94a3b8', maxWidth: '240px', lineHeight: 1.4 }}>
                      This reference clip does not have an ingested proxy or still frame.
                    </div>
                  </div>
                )}

                {/* Placeholder when no reference clip is selected */}
                {!refClip && (
                  <div style={{
                    display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '10px',
                    color: '#64748b', fontSize: '0.85rem', textAlign: 'center', padding: '2rem'
                  }}>
                    <span style={{ fontSize: '2rem', opacity: 0.7 }}>🔀</span>
                    <div style={{ fontWeight: 600, color: '#e2e8f0', fontSize: '0.9rem' }}>Select a Reference Clip</div>
                    <div style={{ fontSize: '0.75rem', color: '#94a3b8' }}>Compare grades side-by-side with synchronized playback</div>
                  </div>
                )}

                {/* Top Header Badge Overlay */}
                <div style={{
                  position: 'absolute',
                  top: '12px',
                  left: '12px',
                  right: '12px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  pointerEvents: 'none',
                  zIndex: 10
                }}>
                  <div style={{
                    background: 'rgba(15, 18, 23, 0.85)',
                    border: '1px solid rgba(255, 255, 255, 0.12)',
                    borderRadius: '5px',
                    padding: '3px 8px',
                    fontSize: '0.68rem',
                    fontWeight: 700,
                    color: '#e2e8f0',
                    letterSpacing: '0.5px',
                    backdropFilter: 'blur(6px)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '6px'
                  }}>
                    <span>REFERENCE ▶</span>
                    {refClip && (
                      <span style={{ color: '#94a3b8', fontWeight: 500 }}>
                        {refClip.name}
                      </span>
                    )}
                  </div>

                  {refClip && (
                    <div style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '6px'
                    }}>
                      {/* Look indicator badge */}
                      <div style={{
                        background: 'rgba(15, 18, 23, 0.85)',
                        border: '1px solid rgba(255, 255, 255, 0.12)',
                        borderRadius: '5px',
                        padding: '3px 8px',
                        fontSize: '0.65rem',
                        fontWeight: 600,
                        color: refSessionLook?.isGraded ? '#34d399' : '#94a3b8',
                        backdropFilter: 'blur(6px)',
                        display: 'flex',
                        alignItems: 'center',
                        gap: '4px'
                      }}>
                        <span>{refSessionLook?.isGraded ? '🎨' : '⚪'}</span>
                        <span>
                          {refSessionLook?.isGraded
                            ? (refHasCustomLut ? 'Session Look (CDL + LUT)' : 'Session Look (CDL)')
                            : 'Rec.709 Baseline'}
                        </span>
                      </div>

                      {/* Media type badge */}
                      <div style={{
                        background: 'rgba(15, 18, 23, 0.85)',
                        border: '1px solid rgba(255, 255, 255, 0.12)',
                        borderRadius: '5px',
                        padding: '3px 8px',
                        fontSize: '0.65rem',
                        fontWeight: 600,
                        color: '#cbd5e1',
                        backdropFilter: 'blur(6px)'
                      }}>
                        {refHasVideo ? '🎞️ PROXY' : '📷 STILL'}
                      </div>
                    </div>
                  )}
                </div>

                {/* Bottom Reference Controls & Sync Toolbar Overlay */}
                <div style={{
                  position: 'absolute',
                  bottom: '10px',
                  left: '8px',
                  right: '8px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '6px',
                  zIndex: 10
                }}>
                  {/* Sync Transport, Scrubber & Slip Bar (Only when reference has video) */}
                  {refClip && refHasVideo && (
                    <div style={{
                      background: 'rgba(15, 18, 23, 0.94)',
                      border: '1px solid rgba(255, 255, 255, 0.14)',
                      backdropFilter: 'blur(10px)',
                      borderRadius: '6px',
                      padding: '6px 8px 5px 8px',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '5px',
                      boxShadow: '0 4px 16px rgba(0, 0, 0, 0.5)'
                    }}>
                      {/* Row 1: Dedicated Full-Duration Timeline Scrubber Track for Reference Clip */}
                      <div style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: '6px',
                        width: '100%',
                        position: 'relative',
                        userSelect: 'none'
                      }}>
                        {/* Track Label Badge */}
                        <div style={{
                          fontSize: '0.62rem',
                          fontWeight: 700,
                          fontFamily: 'monospace',
                          color: isRefSyncLocked ? '#34d399' : '#fbbf24',
                          background: isRefSyncLocked ? 'rgba(52, 211, 153, 0.15)' : 'rgba(245, 158, 11, 0.15)',
                          padding: '1px 5px',
                          borderRadius: '3px',
                          border: isRefSyncLocked ? '1px solid rgba(52, 211, 153, 0.3)' : '1px solid rgba(245, 158, 11, 0.3)',
                          flexShrink: 0
                        }}>
                          {isRefSyncLocked ? (isRefPlaying ? 'REF DUAL PLAY' : 'REF SYNC') : 'REF PARKED'}
                        </div>

                        {/* Interactive Scrubber Track Bar */}
                        <div
                          style={{
                            position: 'relative',
                            flex: 1,
                            height: '18px',
                            display: 'flex',
                            alignItems: 'center',
                            cursor: 'pointer'
                          }}
                        >
                          {/* Track Background Groove */}
                          <div style={{
                            position: 'absolute',
                            left: 0,
                            right: 0,
                            height: '5px',
                            background: 'rgba(255, 255, 255, 0.12)',
                            borderRadius: '3px',
                            overflow: 'hidden'
                          }}>
                            {/* Progress Fill Bar */}
                            <div
                              ref={refProgressBarFillRef}
                              style={{
                                width: `${(effectiveRefDuration > 0) ? Math.min(100, Math.max(0, (refCurrentTime / effectiveRefDuration) * 100)) : 0}%`,
                                height: '100%',
                                background: 'linear-gradient(90deg, #0284c7, #38bdf8)',
                                borderRadius: '3px',
                                transition: 'none'
                              }}
                            />
                          </div>

                          {/* Playhead Thumb Indicator */}
                          <div
                            ref={refPlayheadThumbRef}
                            style={{
                              position: 'absolute',
                              left: `${(effectiveRefDuration > 0) ? Math.min(100, Math.max(0, (refCurrentTime / effectiveRefDuration) * 100)) : 0}%`,
                              top: '50%',
                              transform: 'translate(-50%, -50%)',
                              width: '11px',
                              height: '11px',
                              borderRadius: '50%',
                              background: '#ffffff',
                              border: '2px solid #38bdf8',
                              boxShadow: '0 0 5px rgba(0,0,0,0.6)',
                              pointerEvents: 'none',
                              zIndex: 2
                            }}
                          />

                          {/* Invisible Drag / Hit Surface */}
                          <div
                            ref={refScrubTrackRef}
                            onPointerDown={handleRefScrubPointerDown}
                            title="Drag or click to scrub Reference Clip freely"
                            style={{
                              position: 'absolute',
                              left: 0,
                              right: 0,
                              top: 0,
                              bottom: 0,
                              zIndex: 5,
                              cursor: 'pointer',
                              touchAction: 'none'
                            }}
                          />
                        </div>
                      </div>

                      {/* Row 2: Controls, Steppers & Timecode Readout */}
                      <div style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: '6px'
                      }}>
                        {/* Left Side: Dual Play Lock, Play/Pause, Loop & Frame Steppers */}
                        <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                          {/* Sync Lock: Dual Play vs Parked */}
                          <button
                            type="button"
                            onClick={() => {
                              setIsRefSyncLocked(prev => {
                                const next = !prev;
                                isRefSyncLockedRef.current = next;
                                if (!next && refVideoRef.current) {
                                  refVideoRef.current.pause();
                                  setIsRefPlaying(false);
                                  isRefPlayingRef.current = false;
                                } else if (next && isPlayingRef.current) {
                                  const mainTime = isNativeActiveRef.current ? (nativeCurrentTimeRef.current || 0) : (videoRef.current?.currentTime || 0);
                                  syncRefPlayback(mainTime, false);
                                }
                                return next;
                              });
                            }}
                            title={isRefSyncLocked
                              ? "Dual Play Active: Reference plays in sync with Main timeline. Click to PARK on current frame."
                              : "Parked: Reference clip is held frozen on this frame. Click to enable Dual Play."}
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              gap: '3px',
                              padding: '2px 7px',
                              borderRadius: '4px',
                              border: isRefSyncLocked ? '1px solid #10b981' : '1px solid #f59e0b',
                              background: isRefSyncLocked ? 'rgba(16, 185, 129, 0.2)' : 'rgba(245, 158, 11, 0.2)',
                              color: isRefSyncLocked ? '#34d399' : '#fbbf24',
                              fontSize: '0.64rem',
                              fontWeight: 700,
                              cursor: 'pointer',
                              transition: 'all 0.15s ease'
                            }}
                          >
                            <span>{isRefSyncLocked ? '▶️ DUAL PLAY' : '⏸️ PARKED'}</span>
                          </button>

                          <button
                            type="button"
                            onClick={() => {
                              if (refVideoRef.current) {
                                if (isRefPlaying) {
                                  refVideoRef.current.pause();
                                  setIsRefPlaying(false);
                                  isRefPlayingRef.current = false;
                                } else {
                                  refVideoRef.current.play().then(() => {
                                    setIsRefPlaying(true);
                                    isRefPlayingRef.current = true;
                                  }).catch(() => {});
                                }
                              }
                            }}
                            title="Play / Pause Reference Video (Shift+Space)"
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              gap: '4px',
                              padding: '2px 7px',
                              borderRadius: '4px',
                              border: isRefPlaying ? '1px solid #38bdf8' : '1px solid #334155',
                              background: isRefPlaying ? '#0284c7' : '#181d26',
                              color: '#ffffff',
                              fontSize: '0.64rem',
                              fontWeight: 700,
                              cursor: 'pointer',
                              transition: 'all 0.15s ease'
                            }}
                          >
                            <span>{isRefPlaying ? '⏸' : '▶'}</span>
                          </button>

                          <button
                            type="button"
                            onClick={() => {
                              setIsRefLooping(prev => {
                                const next = !prev;
                                if (refVideoRef.current) refVideoRef.current.loop = next;
                                return next;
                              });
                            }}
                            title="Toggle Reference Auto-Loop"
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              gap: '3px',
                              padding: '2px 6px',
                              borderRadius: '3px',
                              border: isRefLooping ? '1px solid rgba(52, 211, 153, 0.4)' : '1px solid rgba(255, 255, 255, 0.15)',
                              background: isRefLooping ? 'rgba(52, 211, 153, 0.15)' : 'rgba(255, 255, 255, 0.06)',
                              color: isRefLooping ? '#34d399' : '#94a3b8',
                              fontSize: '0.64rem',
                              fontWeight: 700,
                              cursor: 'pointer',
                              transition: 'all 0.15s ease'
                            }}
                          >
                            <span>🔁 LOOP</span>
                          </button>

                          {/* Reset Slip Offset (if reference has slipped) */}
                          {refTimeOffset !== 0 && (
                            <button
                              type="button"
                              onClick={() => {
                                refTimeOffsetRef.current = 0;
                                setRefTimeOffset(0);
                                const mainTime = isNativeActiveRef.current ? (nativeCurrentTimeRef.current || 0) : (videoRef.current?.currentTime || 0);
                                syncRefPlayback(mainTime, true);
                              }}
                              title={`Reference timeline slipped by ${refTimeOffset > 0 ? `+${refTimeOffset.toFixed(2)}` : refTimeOffset.toFixed(2)}s. Click to re-sync 1:1 with Main.`}
                              style={{
                                display: 'flex',
                                alignItems: 'center',
                                gap: '2px',
                                padding: '2px 5px',
                                borderRadius: '3px',
                                border: '1px solid rgba(168, 85, 247, 0.4)',
                                background: 'rgba(168, 85, 247, 0.15)',
                                color: '#c084fc',
                                fontSize: '0.62rem',
                                fontWeight: 700,
                                cursor: 'pointer'
                              }}
                            >
                              <span>⟲ 0s</span>
                            </button>
                          )}

                          {/* Slip Steppers */}
                          <div style={{ display: 'flex', alignItems: 'center', gap: '2px' }}>
                            {[-5, -1, 1, 5].map((delta) => (
                              <button
                                key={delta}
                                type="button"
                                onClick={() => stepRefFrame(delta)}
                                title={`Slip Reference ${delta > 0 ? `+${delta}` : delta} frame${Math.abs(delta) > 1 ? 's' : ''}`}
                                style={{
                                  background: 'transparent',
                                  border: '1px solid rgba(255, 255, 255, 0.08)',
                                  borderRadius: '3px',
                                  color: '#94a3b8',
                                  padding: '2px 5px',
                                  fontSize: '0.64rem',
                                  cursor: 'pointer',
                                  fontFamily: 'monospace'
                                }}
                                onMouseEnter={e => { e.currentTarget.style.color = '#fff'; e.currentTarget.style.background = 'rgba(255,255,255,0.08)'; }}
                                onMouseLeave={e => { e.currentTarget.style.color = '#94a3b8'; e.currentTarget.style.background = 'transparent'; }}
                              >
                                {delta > 0 ? `+${delta}f` : `${delta}f`}
                              </button>
                            ))}
                          </div>
                        </div>

                        {/* Right Side: Fallback Notice, Timecode / Duration Readout */}
                        <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.67rem', fontFamily: 'monospace' }}>
                          {refVideoFallbackNotice && (
                            <div
                              title={refVideoFallbackNotice}
                              style={{
                                fontSize: '0.58rem',
                                color: '#38bdf8',
                                background: 'rgba(56, 189, 248, 0.12)',
                                border: '1px solid rgba(56, 189, 248, 0.3)',
                                borderRadius: '3px',
                                padding: '1px 5px',
                                cursor: 'help'
                              }}
                            >
                              ⚡ Web Fallback
                            </div>
                          )}
                          <span ref={refTimecodeDisplayRef} style={{ color: '#f1f5f9', fontWeight: 600 }}>
                            {formatTimecode(refCurrentTime, refClip?.start_tc, refClipFps)}
                          </span>
                          <span style={{ color: '#475569' }}>/</span>
                          <span style={{ color: '#94a3b8' }}>
                            {formatDuration(effectiveRefDuration)}
                          </span>
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Match result badge */}
                  {matchResult && (
                    <div style={{
                      background: matchResult.ok ? 'rgba(34,197,94,0.15)' : 'rgba(239,68,68,0.15)',
                      border: `1px solid ${matchResult.ok ? 'rgba(34,197,94,0.4)' : 'rgba(239,68,68,0.4)'}`,
                      borderRadius: '5px', padding: '3px 8px',
                      fontSize: '0.72rem', fontWeight: 700,
                      color: matchResult.ok ? '#4ade80' : '#f87171'
                    }}>{matchResult.msg}</div>
                  )}

                  {/* Selector dropdown & Match button row */}
                  <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
                    <select
                      value={refClip?.id || refClip?.name || ''}
                      onChange={e => {
                        const found = allClips.find(c => (c.id || c.name) === e.target.value);
                        setMatchResult(null);
                        setIsRefPlaying(false);
                        isRefPlayingRef.current = false;
                        if (refVideoRef.current && !refVideoRef.current.paused) {
                          try { refVideoRef.current.pause(); } catch (_) {}
                        }
                        isRefSeekingRef.current = false;
                        pendingRefSeekTargetRef.current = null;
                        lastUploadedRefTimeRef.current = -1;
                        refHasTextureRef.current = false;
                        refImageElementRef.current = null;

                        setRefClip(found || null);
                        if (found) {
                          const fps = parseClipFps(found);
                          const foundDur = parseClipDuration(found, fps) || 0;
                          setRefDuration(foundDur);
                          refDurationRef.current = foundDur;
                          setRefCurrentTime(0);
                          updateRefProgressBar(0);
                          if (refTimecodeDisplayRef.current) {
                            refTimecodeDisplayRef.current.textContent = formatTimecode(0, found.start_tc, fps);
                          }
                          if (refVideoRef.current && refVideoRef.current.readyState >= 1) {
                            try { refVideoRef.current.currentTime = 0; } catch (_) {}
                          }
                        } else {
                          setRefDuration(0);
                          refDurationRef.current = 0;
                          setRefCurrentTime(0);
                          updateRefProgressBar(0);
                        }
                        if (renderRefWebGLRef.current) renderRefWebGLRef.current();
                      }}
                      style={{
                        flex: 1,
                        padding: '5px 8px',
                        fontSize: '0.75rem',
                        background: 'rgba(15, 18, 23, 0.95)',
                        color: '#e2e8f0',
                        border: '1px solid rgba(255, 255, 255, 0.15)',
                        borderRadius: '5px',
                        cursor: 'pointer',
                        outline: 'none'
                      }}
                    >
                      <option value="">— Select Reference Clip —</option>
                      {allClips.map(c => (
                        <option key={c.id || c.name} value={c.id || c.name}>
                          {c.name} {c.camera_model ? `[${c.camera_model}]` : ''} {c.scene ? `Sc${c.scene}` : ''}
                        </option>
                      ))}
                    </select>

                    {refClip && (
                      <button
                        type="button"
                        onClick={handleMatchShot}
                        disabled={matchLoading}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: '4px',
                          padding: '5px 10px',
                          fontSize: '0.72rem',
                          fontWeight: 700,
                          background: 'rgba(255, 255, 255, 0.08)',
                          border: '1px solid rgba(255, 255, 255, 0.2)',
                          borderRadius: '5px',
                          color: '#ffffff',
                          cursor: matchLoading ? 'wait' : 'pointer',
                          whiteSpace: 'nowrap',
                          transition: 'all 0.15s ease'
                        }}
                        onMouseEnter={e => { if (!matchLoading) e.currentTarget.style.background = 'rgba(255,255,255,0.15)'; }}
                        onMouseLeave={e => { if (!matchLoading) e.currentTarget.style.background = 'rgba(255,255,255,0.08)'; }}
                      >
                        <span>{matchLoading ? '⏳' : '⚡'}</span>
                        <span>MATCH [X]</span>
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )}
    </>
  );
}
