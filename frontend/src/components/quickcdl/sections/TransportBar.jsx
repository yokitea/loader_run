// Extracted from QuickCDLModal.jsx (frontend split, phase 5).

import { formatDuration, formatTimecode } from '../lib/timecode';

export default function TransportBar({ state, refs, actions }) {
  const { activeFeedbackBtn, clip, clipFps, currentTime, duration, hasVideo, isExtractingSf, isLiveMode, isLooping, isPlaying, isSettingThumb, markIn, markOut, maxTrackDur, thumbnailTime, transcodingProxy } = state;
  const { isNativeActiveRef, isPlayingRef, nativeCurrentTimeRef, nativeStreamRef, playheadThumbRef, progressBarFillRef, scrubTrackRef, scrubberInputRef, shuttleSpeedRef, timecodeDisplayRef, videoRef } = refs;
  const { handleClearMarks, handleExtractSpeedFlowStills, handleFirstFrame, handleLastFrame, handleQuickTranscode, handleScrubPointerDown, handleSetMarkIn, handleSetMarkOut, handleSetThumbnailPoster, seekTo, setIsLooping, setPlaybackToast, stepFrame, togglePlayPause, triggerFeedback } = actions;
  return (
    <>
          {/* ─── Silverstack Transport Scrubber Bar / Live Hardware Status Strip ─── */}
          <div style={{
            background: '#0b0e14',
            borderTop: '1px solid var(--border-color)',
            padding: '6px 16px',
            display: 'flex',
            alignItems: 'center',
            gap: '12px'
          }}>
            {isLiveMode ? (
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', padding: '2px 0' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                  <div style={{
                    display: 'inline-flex', alignItems: 'center', gap: '6px',
                    background: 'rgba(239, 68, 68, 0.15)', border: '1px solid rgba(239, 68, 68, 0.4)',
                    padding: '3px 8px', borderRadius: '4px', color: '#ef4444', fontSize: '0.72rem', fontWeight: 800
                  }}>
                    <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#ef4444', boxShadow: '0 0 6px #ef4444' }}></span>
                    <span>LIVE HARDWARE IN</span>
                  </div>
                  <span style={{ fontSize: '0.72rem', color: '#94a3b8' }}>
                    Resolution: <strong style={{ color: '#f8fafc' }}>1920x1080 Full-HD</strong> · Shading: <strong style={{ color: '#4ade80' }}>WebGL2 GPU 60 FPS</strong>
                  </span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <span style={{ fontSize: '0.72rem', color: '#64748b' }}>
                    Click <strong style={{ color: 'var(--accent)' }}>📸 GRAB LOOK STILL</strong> in top bar to save look & snapshot to session
                  </span>
                </div>
              </div>
            ) : hasVideo ? (
              <>
                {/* Transport & 3-Point Marking Buttons */}
                <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                  <button
                    onClick={handleFirstFrame}
                    style={{ background: '#181d26', border: '1px solid #334155', color: '#cbd5e1', borderRadius: '4px', padding: '4px 8px', cursor: 'pointer', fontSize: '11px' }}
                    title="First Frame [Home / H / ⌘← / ↑]"
                  >
                    ⏮
                  </button>
                  <button
                    onClick={() => stepFrame(-1)}
                    style={{ background: '#181d26', border: '1px solid #334155', color: '#cbd5e1', borderRadius: '4px', padding: '4px 8px', cursor: 'pointer', fontSize: '11px' }}
                    title="Step 1 Frame Back [Left Arrow / K+J] · Hold J for Reverse Shuttle"
                  >
                    ◀
                  </button>
                  <button
                    onClick={(e) => { e.currentTarget?.blur(); triggerFeedback('play'); togglePlayPause(); }}
                    style={{
                      background: isPlaying ? '#2563eb' : (activeFeedbackBtn === 'play' ? '#0284c7' : '#222b38'),
                      border: activeFeedbackBtn === 'play' ? '1px solid #38bdf8' : (isPlaying ? '1px solid #3b82f6' : '1px solid #334155'),
                      color: '#ffffff',
                      borderRadius: '4px',
                      padding: '4px 14px',
                      cursor: 'pointer',
                      fontSize: '12px',
                      fontWeight: 700,
                      boxShadow: (isPlaying || activeFeedbackBtn === 'play') ? '0 0 10px rgba(37, 99, 235, 0.4)' : 'none',
                      transition: 'all 0.15s ease'
                    }}
                    title="Play / Pause [Spacebar] · Shuttle Playback [J - K - L]"
                  >
                    {isPlaying ? '⏸ PAUSE' : '▶ PLAY'}
                  </button>
                  <button
                    onClick={(e) => { e.currentTarget?.blur(); stepFrame(1); }}
                    style={{ background: '#181d26', border: '1px solid #334155', color: '#cbd5e1', borderRadius: '4px', padding: '4px 8px', cursor: 'pointer', fontSize: '11px' }}
                    title="Step 1 Frame Forward [Right Arrow / K+L] · Press L for Forward Shuttle (1x-8x)"
                  >
                    ▶
                  </button>
                  <button
                    onClick={(e) => { e.currentTarget?.blur(); handleLastFrame(); }}
                    style={{ background: '#181d26', border: '1px solid #334155', color: '#cbd5e1', borderRadius: '4px', padding: '4px 8px', cursor: 'pointer', fontSize: '11px' }}
                    title="Last Frame [End / ⌘→ / ↓]"
                  >
                    ⏭
                  </button>
                  <button
                    onClick={(e) => {
                      e.currentTarget?.blur();
                      setIsLooping(prev => {
                        const next = !prev;
                        setPlaybackToast(next ? '🔁 Loop: ON' : '➡️ Loop: OFF');
                        setTimeout(() => setPlaybackToast(null), 1200);
                        if (nativeStreamRef.current && isPlayingRef.current) {
                          const curTime = isNativeActiveRef.current ? (nativeCurrentTimeRef.current || 0) : (videoRef.current?.currentTime || 0);
                          nativeStreamRef.current.sendPlay(next, curTime, shuttleSpeedRef.current || 1.0);
                        }
                        return next;
                      });
                    }}
                    style={{
                      background: isLooping ? 'rgba(52, 211, 153, 0.2)' : '#181d26',
                      border: isLooping ? '1px solid #34d399' : '1px solid #334155',
                      color: isLooping ? '#34d399' : '#94a3b8',
                      boxShadow: isLooping ? '0 0 10px rgba(52, 211, 153, 0.4)' : 'none',
                      borderRadius: '4px',
                      padding: '4px 8px',
                      cursor: 'pointer',
                      fontSize: '11px',
                      fontWeight: 700,
                      transition: 'all 0.15s ease'
                    }}
                    title="Toggle Playback Loop [Ctrl+L / /]"
                  >
                    🔁 LOOP
                  </button>

                  <div style={{ width: '1px', height: '16px', background: '#334155', margin: '0 2px' }} />

                  {/* ─── Mark In Button ─── */}
                  <button
                    onClick={(e) => { e.currentTarget?.blur(); handleSetMarkIn(); }}
                    style={{
                      background: activeFeedbackBtn === 'in' ? 'rgba(56, 189, 248, 0.25)' : (markIn !== null ? '#222b38' : '#181d26'),
                      border: activeFeedbackBtn === 'in' ? '1px solid #38bdf8' : (markIn !== null ? '1px solid #475569' : '1px solid #334155'),
                      color: activeFeedbackBtn === 'in' ? '#38bdf8' : (markIn !== null ? '#f8fafc' : '#cbd5e1'),
                      boxShadow: activeFeedbackBtn === 'in' ? '0 0 10px rgba(56, 189, 248, 0.5)' : 'none',
                      borderRadius: '4px',
                      padding: '4px 8px',
                      cursor: 'pointer',
                      fontSize: '11px',
                      fontWeight: 700,
                      transition: 'all 0.15s ease'
                    }}
                    title="Mark In-point at Current Frame [I] · Alt+I to Clear · Q to Jump"
                  >
                    [ IN
                  </button>

                  {/* ─── Mark Out Button ─── */}
                  <button
                    onClick={(e) => { e.currentTarget?.blur(); handleSetMarkOut(); }}
                    style={{
                      background: activeFeedbackBtn === 'out' ? 'rgba(56, 189, 248, 0.25)' : (markOut !== null ? '#222b38' : '#181d26'),
                      border: activeFeedbackBtn === 'out' ? '1px solid #38bdf8' : (markOut !== null ? '1px solid #475569' : '1px solid #334155'),
                      color: activeFeedbackBtn === 'out' ? '#38bdf8' : (markOut !== null ? '#f8fafc' : '#cbd5e1'),
                      boxShadow: activeFeedbackBtn === 'out' ? '0 0 10px rgba(56, 189, 248, 0.5)' : 'none',
                      borderRadius: '4px',
                      padding: '4px 8px',
                      cursor: 'pointer',
                      fontSize: '11px',
                      fontWeight: 700,
                      transition: 'all 0.15s ease'
                    }}
                    title="Mark Out-point at Current Frame [O] · Alt+O to Clear · W to Jump"
                  >
                    OUT ]
                  </button>

                  {/* ─── Clear In/Out Button ─── */}
                  {(markIn !== null || markOut !== null) && (
                    <button
                      onClick={(e) => { e.currentTarget?.blur(); handleClearMarks(); }}
                      style={{
                        background: '#181d26',
                        border: '1px solid #334155',
                        color: '#94a3b8',
                        borderRadius: '4px',
                        padding: '4px 6px',
                        cursor: 'pointer',
                        fontSize: '11px',
                        fontWeight: 700,
                        transition: 'all 0.15s ease'
                      }}
                      title="Clear Both In & Out Points [Alt+X]"
                    >
                      ⌧
                    </button>
                  )}

                  <div style={{ width: '1px', height: '16px', background: '#334155', margin: '0 2px' }} />

                  {/* ─── Set Poster / Thumbnail Button ─── */}
                  <button
                    onClick={(e) => { e.currentTarget?.blur(); handleSetThumbnailPoster(); }}
                    disabled={isSettingThumb}
                    style={{
                      background: (activeFeedbackBtn === 'thumb' || isSettingThumb) ? 'rgba(234, 179, 8, 0.25)' : '#181d26',
                      border: (activeFeedbackBtn === 'thumb' || isSettingThumb) ? '1px solid #eab308' : '1px solid #334155',
                      color: (activeFeedbackBtn === 'thumb' || isSettingThumb) ? '#facc15' : '#e2e8f0',
                      borderRadius: '4px',
                      padding: '4px 9px',
                      cursor: isSettingThumb ? 'not-allowed' : 'pointer',
                      fontSize: '11px',
                      fontWeight: 700,
                      display: 'flex',
                      alignItems: 'center',
                      gap: '4px',
                      boxShadow: (activeFeedbackBtn === 'thumb' || isSettingThumb) ? '0 0 10px rgba(234, 179, 8, 0.4)' : 'none',
                      transition: 'all 0.15s ease'
                    }}
                    title="Set Current Frame as Clip Poster / Thumbnail for Shoot List, Gallery & Reports [P / Shift+T]"
                  >
                    <span>📌</span>
                    <span>{isSettingThumb ? 'Updating...' : 'Set Thumb'}</span>
                  </button>

                  {/* ─── SpeedFlow 3-Frame Grab Button ─── */}
                  <button
                    onClick={handleExtractSpeedFlowStills}
                    disabled={isExtractingSf}
                    style={{
                      background: (activeFeedbackBtn === 'sf' || isExtractingSf) ? 'rgba(168, 85, 247, 0.25)' : '#181d26',
                      border: (activeFeedbackBtn === 'sf' || isExtractingSf) ? '1px solid #a855f7' : '1px solid #334155',
                      color: (activeFeedbackBtn === 'sf' || isExtractingSf) ? '#c084fc' : '#e2e8f0',
                      borderRadius: '4px',
                      padding: '4px 9px',
                      cursor: isExtractingSf ? 'not-allowed' : 'pointer',
                      fontSize: '11px',
                      fontWeight: 700,
                      display: 'flex',
                      alignItems: 'center',
                      gap: '4px',
                      boxShadow: (activeFeedbackBtn === 'sf' || isExtractingSf) ? '0 0 10px rgba(168, 85, 247, 0.4)' : 'none',
                      transition: 'all 0.15s ease'
                    }}
                    title="Extract SpeedFlow 3-Point Rough Cut Reference Stills (Clapper, In, Out) [Shift+S]"
                  >
                    <span>⚡</span>
                    <span>{isExtractingSf ? 'Grabbing...' : 'SF Grab'}</span>
                  </button>
                </div>

                {/* Scrubber Progress Track with Visual In-to-Out Region & Thumbnail Marker */}
                <div style={{ flex: 1, position: 'relative', display: 'flex', alignItems: 'center', height: '32px' }}>
                  {/* Visual Base Track & Playback Progress */}
                  {maxTrackDur > 0 && (
                    <div style={{
                      position: 'absolute',
                      left: 0,
                      right: 0,
                      top: '50%',
                      transform: 'translateY(-50%)',
                      height: '8px',
                      borderRadius: '4px',
                      background: '#1a202c',
                      overflow: 'hidden',
                      pointerEvents: 'none'
                    }}>
                      {/* True Playback Progress Bar (100% synchronized with playhead / current time) */}
                      <div
                        ref={progressBarFillRef}
                        style={{
                          position: 'absolute',
                          left: `${(markIn !== null && maxTrackDur > 0) ? (markIn / maxTrackDur) * 100 : 0}%`,
                          top: 0,
                          bottom: 0,
                          width: `${(() => {
                            if (maxTrackDur <= 0) return 0;
                            if (markIn !== null || markOut !== null) {
                              const effIn = markIn !== null ? markIn : 0;
                              const effOut = markOut !== null ? markOut : maxTrackDur;
                              const rangeLen = Math.max(0, effOut - effIn);
                              if (rangeLen <= 0) return 0;
                              const posInRange = Math.min(1, Math.max(0, (currentTime - effIn) / rangeLen));
                              return posInRange * (rangeLen / maxTrackDur) * 100;
                            }
                            return Math.min(100, Math.max(0, (currentTime / maxTrackDur) * 100));
                          })()}%`,
                          background: 'linear-gradient(to right, #0284c7, #38bdf8)',
                          borderRadius: '4px',
                          pointerEvents: 'none'
                        }}
                      />

                      {/* Highlighted In-to-Out Range */}
                      {markIn !== null && maxTrackDur > 0 && (
                        <div style={{
                          position: 'absolute',
                          left: `${(markIn / maxTrackDur) * 100}%`,
                          width: `${Math.max(0, (((markOut !== null ? markOut : maxTrackDur) - markIn) / maxTrackDur) * 100)}%`,
                          height: '100%',
                          background: 'rgba(148, 163, 184, 0.22)',
                          borderLeft: '2px solid #94a3b8',
                          borderRight: markOut !== null ? '2px solid #94a3b8' : 'none',
                          pointerEvents: 'none'
                        }} />
                      )}
                    </div>
                  )}

                  {/* Visual In Point Marker '[' on Track (interactive jump) */}
                  {maxTrackDur > 0 && markIn !== null && markIn >= 0 && markIn <= maxTrackDur && (
                    <div
                      style={{
                        position: 'absolute',
                        left: `${(markIn / maxTrackDur) * 100}%`,
                        top: '-13px',
                        transform: 'translateX(-50%)',
                        zIndex: 15,
                        cursor: 'pointer',
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center'
                      }}
                      onClick={(e) => {
                        e.stopPropagation();
                        seekTo(markIn, false);
                        setPlaybackToast(`Go to [ IN (${formatTimecode(markIn, clip?.start_tc, clipFps)})`);
                        setTimeout(() => setPlaybackToast(null), 2000);
                      }}
                      title={`[ IN Point at ${formatTimecode(markIn, clip?.start_tc, clipFps)} (Click to jump)`}
                    >
                      <span style={{ fontSize: '11px', fontWeight: 800, color: '#e2e8f0' }}>[</span>
                      <div style={{ width: '2px', height: '14px', background: '#94a3b8', borderRadius: '1px' }} />
                    </div>
                  )}

                  {/* Visual Out Point Marker ']' on Track (interactive jump) */}
                  {maxTrackDur > 0 && markOut !== null && markOut >= 0 && markOut <= maxTrackDur && (
                    <div
                      style={{
                        position: 'absolute',
                        left: `${(markOut / maxTrackDur) * 100}%`,
                        top: '-13px',
                        transform: 'translateX(-50%)',
                        zIndex: 15,
                        cursor: 'pointer',
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center'
                      }}
                      onClick={(e) => {
                        e.stopPropagation();
                        seekTo(markOut, false);
                        setPlaybackToast(`Go to OUT ] (${formatTimecode(markOut, clip?.start_tc, clipFps)})`);
                        setTimeout(() => setPlaybackToast(null), 2000);
                      }}
                      title={`OUT ] Point at ${formatTimecode(markOut, clip?.start_tc, clipFps)} (Click to jump)`}
                    >
                      <span style={{ fontSize: '11px', fontWeight: 800, color: '#e2e8f0' }}>]</span>
                      <div style={{ width: '2px', height: '14px', background: '#94a3b8', borderRadius: '1px' }} />
                    </div>
                  )}

                  {/* Visual Thumbnail Pin Marker on Track (interactive) */}
                  {maxTrackDur > 0 && thumbnailTime !== null && thumbnailTime >= 0 && thumbnailTime <= maxTrackDur && (
                    <div 
                      style={{
                        position: 'absolute',
                        left: `${(thumbnailTime / maxTrackDur) * 100}%`,
                        top: '-12px',
                        transform: 'translateX(-50%)',
                        zIndex: 15,
                        cursor: 'pointer',
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center'
                      }}
                      onClick={(e) => {
                        e.stopPropagation();
                        seekTo(thumbnailTime, false);
                        setPlaybackToast(`Go to 📌 Poster Thumbnail (${formatTimecode(thumbnailTime, clip?.start_tc, clipFps)})`);
                        setTimeout(() => setPlaybackToast(null), 2000);
                      }}
                      title={`📌 Poster Thumbnail at ${formatTimecode(thumbnailTime, clip?.start_tc, clipFps)} (Click to jump)`}
                    >
                      <span style={{ fontSize: '10px', filter: 'drop-shadow(0 0 4px rgba(234, 179, 8, 0.9))' }}>📌</span>
                      <div style={{ width: '2px', height: '14px', background: '#eab308', borderRadius: '1px' }} />
                    </div>
                  )}

                  {/* Custom Playhead Thumb — moved via playheadThumbRef.style.left, immune to WebKit snap */}
                  <div
                    ref={playheadThumbRef}
                    style={{
                      position: 'absolute',
                      left: `${maxTrackDur > 0 ? Math.min(100, Math.max(0, (currentTime / maxTrackDur) * 100)) : 0}%`,
                      top: '50%',
                      transform: 'translate(-50%, -50%)',
                      width: '14px',
                      height: '14px',
                      borderRadius: '50%',
                      background: '#e2e8f0',
                      border: '2px solid #94a3b8',
                      boxShadow: '0 0 6px rgba(0,0,0,0.4)',
                      zIndex: 5,
                      pointerEvents: 'none',
                    }}
                  />

                  {/* ── Custom Scrub Zone (100% native-input-free, zero WebKit side-effects) ── */}
                  <div
                    ref={scrubTrackRef}
                    style={{
                      position: 'absolute',
                      left: 0,
                      right: 0,
                      top: 0,
                      bottom: 0,
                      height: '32px',
                      zIndex: 10,
                      cursor: 'pointer',
                      touchAction: 'none'
                    }}
                    onPointerDown={handleScrubPointerDown}
                    onKeyDown={e => {
                      if (
                        e.key === 'Home' || e.key === 'h' || e.key === 'H' ||
                        ((e.metaKey || e.ctrlKey) && e.key === 'ArrowLeft') ||
                        e.key === 'ArrowUp'
                      ) {
                        e.preventDefault(); e.stopPropagation(); handleFirstFrame();
                      } else if (
                        e.key === 'End' ||
                        ((e.metaKey || e.ctrlKey) && e.key === 'ArrowRight') ||
                        e.key === 'ArrowDown'
                      ) {
                        e.preventDefault(); e.stopPropagation(); handleLastFrame();
                      } else if (e.key === ' ' || e.code === 'Space') {
                        e.preventDefault(); e.stopPropagation(); togglePlayPause();
                      }
                    }}
                    tabIndex={0}
                  />
                  {/* Legacy hidden input kept only for keyboard focus compatibility (no onChange) */}
                  <input
                    ref={scrubberInputRef}
                    type="range"
                    min={0}
                    max={duration || 100}
                    step={1 / clipFps}
                    readOnly
                    style={{ position: 'absolute', opacity: 0, pointerEvents: 'none', width: '100%', height: '1px', zIndex: -1 }}
                    tabIndex={-1}
                  />

                </div>

                {/* Timecode & In/Out Readout */}
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontFamily: 'monospace', fontSize: '11px' }}>
                  <span ref={timecodeDisplayRef} style={{ color: '#f8fafc', fontWeight: 700, background: '#12151b', padding: '3px 8px', borderRadius: '4px', border: '1px solid #334155' }}>
                    {formatTimecode(currentTime, clip?.start_tc, clipFps)}
                  </span>
                  <span style={{ color: '#64748b' }}>/</span>
                  <span style={{ color: '#94a3b8' }}>
                    {formatDuration(duration)}
                  </span>

                  {/* In-to-Out Duration Badge */}
                  {(markIn !== null || markOut !== null) && (
                    <span style={{
                      color: '#e2e8f0',
                      fontWeight: 600,
                      background: '#181d26',
                      border: '1px solid #334155',
                      padding: '2px 6px',
                      borderRadius: '4px',
                      fontSize: '10px',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '4px'
                    }}>
                      <span>[IN/OUT]</span>
                      <span>{formatDuration(Math.max(0, (markOut !== null ? markOut : duration) - (markIn !== null ? markIn : 0)))}</span>
                    </span>
                  )}
                </div>
              </>
            ) : (
              <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '2px 0' }}>
                <span style={{ fontSize: '0.75rem', color: '#94a3b8', display: 'flex', alignItems: 'center', gap: '6px' }}>
                  <span>📷</span>
                  <span><strong>RAW Still Mode</strong> (Klip master ini belum di-transcode ke proxy video)</span>
                </span>

                <button
                  onClick={handleQuickTranscode}
                  disabled={transcodingProxy}
                  style={{
                    padding: '4px 14px',
                    fontSize: '0.75rem',
                    fontWeight: 800,
                    borderRadius: '5px',
                    border: '1px solid #38bdf8',
                    background: 'rgba(56, 189, 248, 0.2)',
                    color: '#38bdf8',
                    cursor: transcodingProxy ? 'not-allowed' : 'pointer',
                    boxShadow: '0 0 10px rgba(56, 189, 248, 0.3)',
                    transition: 'all 0.15s'
                  }}
                >
                  {transcodingProxy ? '⏳ Generating Preview Proxy...' : '⚡ Generate Proxy for Live Playback'}
                </button>
              </div>
            )}
          </div>

    </>
  );
}
