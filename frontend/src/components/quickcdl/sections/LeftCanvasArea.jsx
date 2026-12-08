// Extracted from QuickCDLModal.jsx (frontend split, phase 3).
import ReferencePanel from './ReferencePanel';
import TransportBar from './TransportBar';

export default function LeftCanvasArea({ activeFeedbackBtn, allClips, analysis, analyzeError, analyzing, bypass, canvasRef, clip, clipFps, currentTime, customLutEnabled, customLutName, displayFps, duration, effectiveRefDuration, exposure, formats, handleClearMarks, handleExtractSpeedFlowStills, handleFirstFrame, handleLastFrame, handleMatchShot, handleQuickTranscode, handleRefScrubPointerDown, handleScrubPointerDown, handleSetMarkIn, handleSetMarkOut, handleSetThumbnailPoster, hasVideo, highlights, isExtractingSf, isLiveMode, isLooping, isNativeActiveRef, isPlaying, isPlayingRef, isRefLooping, isRefPlaying, isRefPlayingRef, isRefSeekingRef, isRefSyncLocked, isRefSyncLockedRef, isSettingThumb, lastUploadedRefTimeRef, logFormat, logFormatDetected, markIn, markOut, matchLoading, matchResult, maxTrackDur, nativeCurrentTimeRef, nativeStreamRef, pendingRefSeekTargetRef, playheadThumbRef, progressBarFillRef, refCandidateIdx, refCanvasRef, refClip, refClipFps, refCurrentTime, refDurationRef, refHasCustomLut, refHasTextureRef, refHasVideo, refImageElementRef, refPlayheadThumbRef, refProgressBarFillRef, refScrubTrackRef, refSessionLook, refStillUrl, refTimeOffset, refTimeOffsetRef, refTimecodeDisplayRef, refVideoCandidates, refVideoFallbackNotice, refVideoRef, refVideoUrl, renderRefWebGLRef, runAnalysis, scrubTrackRef, scrubberInputRef, seekTo, setAnalysis, setAnalyzeError, setIsLooping, setIsRefLooping, setIsRefPlaying, setIsRefSyncLocked, setLogFormat, setMatchResult, setPlaybackToast, setRefCandidateIdx, setRefClip, setRefCurrentTime, setRefDuration, setRefTimeOffset, setZebraMode, shuttleSpeedRef, slateCam, slateScene, slateShot, slateTake, splitScreenMode, stepFrame, stepRefFrame, syncRefPlayback, thumbnailTime, timecodeDisplayRef, togglePlayPause, transcodeProgress, transcodingProxy, triggerFeedback, updateRefProgressBar, videoRef, viewMode, viewportContainerRef, zebraMode }) {
  return (
            <div style={{
              flex: '1 1 64%',
              display: 'flex',
              flexDirection: 'column',
              background: '#000000',
              borderRight: '1px solid var(--border-color)',
              overflow: 'hidden',
              position: 'relative'
            }}>
              {/* Main Viewport Row (Holds Primary Viewport and Split Reference Panel) */}
              <div
                style={{
                  flex: 1,
                  display: 'flex',
                  flexDirection: 'row',
                  alignItems: 'stretch',
                  justifyContent: 'flex-start',
                  padding: 0,
                  overflow: 'hidden',
                  position: 'relative',
                  background: '#000000'
                }}
              >
                {/* Primary Viewport (WebGL Canvas or Native Metal Layer) */}
                <div
                  ref={viewportContainerRef}
                  style={{
                    width: splitScreenMode ? '50%' : '100%',
                    height: '100%',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    padding: 0,
                    overflow: 'hidden',
                    position: 'relative',
                    background: '#000000',
                    flexShrink: 0
                  }}
                >
                  <canvas
                    ref={canvasRef}
                    width={1920}
                    height={1080}
                    style={{
                      width: '100%',
                      height: '100%',
                      maxWidth: '100%',
                      maxHeight: '100%',
                      objectFit: 'contain',
                      display: 'block',
                      background: '#000000',
                      boxShadow: 'none',
                      borderRadius: 0,
                      willChange: 'transform',
                      transform: 'translateZ(0)'
                    }}
                  />
    
                  {/* In-Canvas HUD Badge */}
                  <div style={{
                    position: 'absolute',
                    top: '1.25rem',
                    left: '1.25rem',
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
                    <span style={{
                      fontWeight: 700,
                      color: viewMode === 'false_color' ? '#fbbf24' :
                             viewMode === 'zebra' ? '#f472b6' :
                             viewMode === 'blue_only' ? '#60a5fa' :
                             viewMode === 'mono' ? '#e2e8f0' : '#38bdf8'
                    }}>
                      {viewMode === 'lut1' ? `🎬 Production Look (${customLutEnabled ? customLutName : 'LUT 1'} + Live Grade)` :
                       viewMode === 'log' ? '📷 Camera Log RAW Frame' :
                       viewMode === 'false_color' ? '⚡ 15-Zone Stop False Color (Live EV)' :
                       viewMode === 'zebra' ? `🦓 Zebra Stripes (${zebraMode === 'highlights' ? '≥ 95% Highlights' : zebraMode === 'skin' ? '68-76% Skin Tone' : '38-44% 18% Gray'})` :
                       viewMode === 'blue_only' ? '💙 Blue Only Broadcast Chroma Mode' :
                       '⬛ Monochrome / Grayscale Luma Value Mode'}
                    </span>
                    {bypass && (
                      <span style={{ color: '#f59e0b', fontWeight: 800, fontSize: '0.7rem', background: 'rgba(245, 158, 11, 0.2)', padding: '1px 6px', borderRadius: '3px' }}>
                        BYPASSED
                      </span>
                    )}
                  </div>
    
                  {/* Bottom-Left: Video Canvas Metadata Info HUD */}
                  <div style={{
                    position: 'absolute',
                    bottom: '1.25rem',
                    left: '1.25rem',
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
                    boxShadow: '0 4px 16px rgba(0,0,0,0.6)',
                    zIndex: 10,
                    maxWidth: '65%'
                  }}>
                    {isLiveMode ? (
                      <>
                        <span style={{ fontWeight: 800, color: 'var(--accent)' }}>🔴 LIVE CAMERA FEED</span>
                        <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                        <span style={{ color: '#38bdf8', fontWeight: 700, fontSize: '0.72rem' }}>{slateCam}</span>
                        <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                        <span style={{ color: '#e2e8f0', fontWeight: 600, fontSize: '0.72rem' }}>SC {slateScene} / SH {slateShot} / TK {slateTake}</span>
                        <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                        <span style={{ color: '#4ade80', fontSize: '0.7rem', fontWeight: 700 }}>HARDWARE STREAM</span>
                      </>
                    ) : (
                      <>
                        <span style={{ fontWeight: 700, color: '#f8fafc', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }} title={clip?.name || ''}>
                          {clip?.name || ''}
                        </span>
                        {clip?.card && (
                          <>
                            <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                            <span style={{ color: '#38bdf8', fontWeight: 700, fontSize: '0.72rem', whiteSpace: 'nowrap' }}>
                              {clip.card}
                            </span>
                          </>
                        )}
                        {clip?.scene && (
                          <>
                            <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                            <span style={{ color: '#e2e8f0', fontWeight: 600, fontSize: '0.72rem', whiteSpace: 'nowrap' }}>
                              SC {clip.scene}{clip?.take ? ` / TK ${clip.take}` : ''}
                            </span>
                          </>
                        )}
                        {clip?.resolution && (
                          <>
                            <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                            <span style={{ color: '#94a3b8', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>
                              {clip.resolution}
                            </span>
                          </>
                        )}
                        {clip?.camera_model && (
                          <>
                            <span style={{ width: '1px', height: '12px', background: 'rgba(255, 255, 255, 0.15)' }} />
                            <span style={{ color: '#94a3b8', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>
                              {clip.camera_model}
                            </span>
                          </>
                        )}
                      </>
                    )}
                  </div>
    
                  {/* Bottom-Right: Video Canvas FPS Indicator (non-overlapping) */}
                  <div style={{
                    position: 'absolute',
                    bottom: '1.25rem',
                    right: '1.25rem',
                    background: 'rgba(18, 21, 27, 0.85)',
                    border: '1px solid rgba(255,255,255,0.1)',
                    backdropFilter: 'blur(8px)',
                    borderRadius: '6px',
                    padding: '6px 12px',
                    fontSize: '0.75rem',
                    fontWeight: 800,
                    color: isPlaying ? '#4ade80' : '#cbd5e1',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '6px',
                    boxShadow: '0 4px 16px rgba(0,0,0,0.6)',
                    zIndex: 10
                  }}>
                    <span style={{
                      display: 'inline-block',
                      width: '7px',
                      height: '7px',
                      borderRadius: '50%',
                      background: isPlaying ? '#22c55e' : '#64748b',
                      boxShadow: isPlaying ? '0 0 8px #22c55e' : 'none'
                    }} />
                    <span>{displayFps.toUpperCase()}</span>
                    {isPlaying && (
                      <span style={{ fontSize: '0.65rem', background: 'rgba(34, 197, 94, 0.2)', color: '#4ade80', padding: '1px 5px', borderRadius: '3px', fontWeight: 900 }}>
                        LIVE
                      </span>
                    )}
                  </div>
    
                  {/* Transcode Progress HUD Overlay (Studio Edition) */}
                  {transcodingProxy && (
                    <div style={{
                      position: 'absolute',
                      inset: 0,
                      background: 'rgba(4, 5, 7, 0.78)',
                      backdropFilter: 'blur(8px)',
                      display: 'flex',
                      flexDirection: 'column',
                      alignItems: 'center',
                      justifyContent: 'center',
                      zIndex: 50,
                      gap: '16px'
                    }}>
                      <div style={{
                        background: 'rgba(18, 21, 27, 0.95)',
                        border: '1px solid rgba(56, 189, 248, 0.4)',
                        boxShadow: '0 0 32px rgba(56, 189, 248, 0.25), 0 20px 40px rgba(0,0,0,0.8)',
                        borderRadius: '12px',
                        padding: '24px 32px',
                        width: '420px',
                        maxWidth: '90%',
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                        gap: '12px'
                      }}>
                        <div style={{
                          width: '40px',
                          height: '40px',
                          borderRadius: '50%',
                          border: '3px solid rgba(56, 189, 248, 0.2)',
                          borderTopColor: '#38bdf8',
                          animation: 'spin 0.8s linear infinite'
                        }} />
    
                        <div style={{ fontSize: '0.9rem', fontWeight: 800, color: '#f8fafc', letterSpacing: '0.05em', textTransform: 'uppercase' }}>
                          GENERATING PREVIEW PROXY
                        </div>
    
                        <div style={{ fontSize: '0.75rem', color: '#94a3b8', textAlign: 'center', minHeight: '18px' }}>
                          {transcodeProgress.desc || 'Decoding RAW frames to Apple ProRes...'}
                        </div>
    
                        <div style={{
                          width: '100%',
                          height: '8px',
                          background: '#12151b',
                          borderRadius: '4px',
                          overflow: 'hidden',
                          border: '1px solid #334155',
                          marginTop: '4px'
                        }}>
                          <div style={{
                            width: `${transcodeProgress.pct}%`,
                            height: '100%',
                            background: 'linear-gradient(90deg, #38bdf8, #3b82f6)',
                            boxShadow: '0 0 12px rgba(56, 189, 248, 0.6)',
                            transition: 'width 0.3s ease'
                          }} />
                        </div>
    
                        <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%', fontSize: '0.72rem', color: '#64748b' }}>
                          <span>1080p ProRes Proxy</span>
                          <strong style={{ color: '#38bdf8', fontFamily: 'monospace' }}>{transcodeProgress.pct}%</strong>
                        </div>
                      </div>
                    </div>
                  )}
    
                  {/* In-Canvas Zebra Mode Switcher when Zebra is active */}
                  {viewMode === 'zebra' && (
                    <div style={{
                      position: 'absolute',
                      top: '1.25rem',
                      right: '1.25rem',
                      background: 'rgba(18, 21, 27, 0.9)',
                      border: '1px solid rgba(236, 72, 153, 0.4)',
                      backdropFilter: 'blur(8px)',
                      borderRadius: '6px',
                      padding: '4px',
                      display: 'flex',
                      gap: '4px',
                      boxShadow: '0 4px 16px rgba(0,0,0,0.6)'
                    }}>
                      {[
                        { id: 'highlights', label: '≥95% Clipping' },
                        { id: 'skin',       label: '70% Skin Tone' },
                        { id: 'gray',       label: '40% Gray Card' },
                      ].map(z => (
                        <button
                          key={z.id}
                          onClick={() => setZebraMode(z.id)}
                          style={{
                            padding: '3px 8px',
                            fontSize: '0.7rem',
                            fontWeight: 700,
                            borderRadius: '4px',
                            border: 'none',
                            cursor: 'pointer',
                            background: zebraMode === z.id ? '#ec4899' : 'transparent',
                            color: zebraMode === z.id ? '#fff' : '#94a3b8'
                          }}
                        >
                          {z.label}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
    
                <ReferencePanel
                  state={{ allClips, clip, currentTime, duration, effectiveRefDuration, isRefLooping, isRefPlaying, isRefSyncLocked, matchLoading, matchResult, refCandidateIdx, refClip, refClipFps, refCurrentTime, refHasCustomLut, refHasVideo, refSessionLook, refStillUrl, refTimeOffset, refVideoCandidates, refVideoFallbackNotice, refVideoUrl, splitScreenMode }}
                  refs={{ isNativeActiveRef, isPlayingRef, isRefPlayingRef, isRefSeekingRef, isRefSyncLockedRef, lastUploadedRefTimeRef, nativeCurrentTimeRef, pendingRefSeekTargetRef, refCanvasRef, refDurationRef, refHasTextureRef, refImageElementRef, refPlayheadThumbRef, refProgressBarFillRef, refScrubTrackRef, refTimeOffsetRef, refTimecodeDisplayRef, refVideoRef, renderRefWebGLRef, videoRef }}
                  actions={{ handleMatchShot, handleRefScrubPointerDown, setIsRefLooping, setIsRefPlaying, setIsRefSyncLocked, setMatchResult, setRefCandidateIdx, setRefClip, setRefCurrentTime, setRefDuration, setRefTimeOffset, stepRefFrame, syncRefPlayback, updateRefProgressBar }}
                />
              </div>
    
              <TransportBar
                state={{ activeFeedbackBtn, clip, clipFps, currentTime, duration, hasVideo, isExtractingSf, isLiveMode, isLooping, isPlaying, isSettingThumb, markIn, markOut, maxTrackDur, thumbnailTime, transcodingProxy }}
                refs={{ isNativeActiveRef, isPlayingRef, nativeCurrentTimeRef, nativeStreamRef, playheadThumbRef, progressBarFillRef, scrubTrackRef, scrubberInputRef, shuttleSpeedRef, timecodeDisplayRef, videoRef }}
                actions={{ handleClearMarks, handleExtractSpeedFlowStills, handleFirstFrame, handleLastFrame, handleQuickTranscode, handleScrubPointerDown, handleSetMarkIn, handleSetMarkOut, handleSetThumbnailPoster, seekTo, setIsLooping, setPlaybackToast, stepFrame, togglePlayPause, triggerFeedback }}
              />
    
              {/* ─── Bottom EV Telemetry Panel ─── */}
    <TelemetryPanel analyzeError={analyzeError} formats={formats} logFormat={logFormat} logFormatDetected={logFormatDetected} runAnalysis={runAnalysis} setAnalyzeError={setAnalyzeError} setLogFormat={setLogFormat} analysis={analysis} analyzing={analyzing} exposure={exposure} setAnalysis={setAnalysis} />
            </div>
  );
}
