// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { DEBUG_REVERSE, ENABLE_ENGINE_PREVIEW, ENGINE_PUSHES_PREVIEW, REVERSE_STUCK_SEEK_MS } from '../lib/constants';
import { formatTimecode } from '../lib/timecode';
import { useCallback, useEffect, useRef } from 'react';

export default function useSpeedFlowSingleMasterWebGLRenderLoopArchitecture({ clip }) {
  useEffect(() => {
    renderWebGLRef.current = renderWebGL;
  }, [renderWebGL]);

  // Persistent refs for render loop — eliminates tearing down rAF loop on state changes
  const vDirtyRef = useRef(true);
  const lastUploadedVideoTimeRef = useRef(-1);
  const lastUploadedVideoSrcRef = useRef('');
  const hasUploadedVideoRef = useRef(false);
  const lastRvfcVideoElementRef = useRef(null);

  const refVDirtyRef = useRef(true);
  const lastUploadedRefVideoTimeRef = useRef(-1);
  const lastUploadedRefVideoSrcRef = useRef('');
  const hasUploadedRefVideoRef = useRef(false);
  const lastRvfcRefVideoElementRef = useRef(null);

  const clipFpsRef = useRef(clipFps);
  clipFpsRef.current = clipFps;
  const safeClipRef = useRef(safeClip || clip);
  safeClipRef.current = safeClip || clip;
  const durationRef = useRef(duration);
  durationRef.current = duration;
  const isLiveModeRef = useRef(isLiveMode);
  isLiveModeRef.current = isLiveMode;
  const selectedInputDeviceIdRef = useRef(selectedInputDeviceId);
  selectedInputDeviceIdRef.current = selectedInputDeviceId;
  const deckLinkActiveRef = useRef(deckLinkActive);
  deckLinkActiveRef.current = deckLinkActive;
  splitScreenModeRef.current = splitScreenMode;
  const refClipRef = useRef(refClip);
  refClipRef.current = refClip;
  const refClipFpsRef = useRef(refClipFps);
  refClipFpsRef.current = refClipFps;
  isRefSyncLockedRef.current = isRefSyncLocked;

  useEffect(() => {
    hasUploadedVideoRef.current = false;
    lastUploadedVideoTimeRef.current = -1;
    lastUploadedVideoSrcRef.current = '';
    vDirtyRef.current = true;
    lastRvfcVideoElementRef.current = null;
  }, [videoUrl, videoPath]);

  useEffect(() => {
    hasUploadedRefVideoRef.current = false;
    lastUploadedRefVideoTimeRef.current = -1;
    lastUploadedRefVideoSrcRef.current = '';
    refVDirtyRef.current = true;
    lastRvfcRefVideoElementRef.current = null;
  }, [refVideoUrl]);

  const updateScopesRef = useRef(null);

  const updateScopesImmediate = useCallback(() => {
    const vid = videoRef.current;
    if (vid && glContextRef.current && glTextureRef.current) {
      uploadSourceTexture(glContextRef.current, vid, false);
      if (renderWebGLRef.current) renderWebGLRef.current(true);
    }
    if (scrubberInputRef.current && vid) {
      scrubberInputRef.current.value = vid.currentTime;
    }
    if (vid) {
      updateProgressBar(vid.currentTime);
      if (timecodeDisplayRef.current) {
        timecodeDisplayRef.current.textContent = formatTimecode(vid.currentTime, safeClip?.start_tc, clipFps);
      }
    }
    setScopeTrigger(prev => prev + 1);
    if (updateScopesRef.current) {
      try { updateScopesRef.current(); } catch (e) {}
    }
  }, [uploadSourceTexture, duration, updateProgressBar, safeClip?.start_tc, clipFps]);

  // Explicit repaint kick when video pauses, stops, seeks, or reaches end
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    const handleStopOrSeek = (e) => {
      const isRevOrScrub = isReversingRef.current || shuttleSpeedRef.current < 0 || isScrubbingRef.current;
      if (e?.type === 'seeked' && isRevOrScrub) {
        return;
      }
      vDirtyRef.current = true;
      requestAnimationFrame(() => {
        if (typeof updateScopesImmediate === 'function') {
          updateScopesImmediate();
        }
      });
    };

    video.addEventListener('pause', handleStopOrSeek);
    video.addEventListener('seeked', handleStopOrSeek);
    video.addEventListener('ended', handleStopOrSeek);

    return () => {
      video.removeEventListener('pause', handleStopOrSeek);
      video.removeEventListener('seeked', handleStopOrSeek);
      video.removeEventListener('ended', handleStopOrSeek);
    };
  }, [hasVideo, videoUrl, updateScopesImmediate]);

  useEffect(() => {
    let isRunning = true;
    let animId = null;
    let lastTimecodeUpdate = 0;
    let lastRefTimecodeUpdate = 0;

    const hookVideoRVFC = (video) => {
      if (!video || typeof video.requestVideoFrameCallback !== 'function') return;
      if (lastRvfcVideoElementRef.current === video) return;
      lastRvfcVideoElementRef.current = video;

      const onFrame = () => {
        vDirtyRef.current = true;
        if (lastRvfcVideoElementRef.current === video && typeof video.requestVideoFrameCallback === 'function') {
          video.requestVideoFrameCallback(onFrame);
        }
      };
      video.requestVideoFrameCallback(onFrame);
    };

    const hookRefVideoRVFC = (refVid) => {
      if (!refVid || typeof refVid.requestVideoFrameCallback !== 'function') return;
      if (lastRvfcRefVideoElementRef.current === refVid) return;
      lastRvfcRefVideoElementRef.current = refVid;

      const onRefFrame = () => {
        refVDirtyRef.current = true;
        if (lastRvfcRefVideoElementRef.current === refVid && typeof refVid.requestVideoFrameCallback === 'function') {
          refVid.requestVideoFrameCallback(onRefFrame);
        }
      };
      refVid.requestVideoFrameCallback(onRefFrame);
    };

    const render = () => {
      if (!isRunning) return;
      try {
        let gl = glContextRef.current;
        if (!gl) {
          initWebGL();
          gl = glContextRef.current;
        }

        const video = videoRef.current;
        const refVid = refVideoRef.current;
        const isLive = isLiveModeRef.current;
        const curFps = clipFpsRef.current || 24.0;
        const curClip = safeClipRef.current;

        if (video && typeof video.requestVideoFrameCallback === 'function') {
          hookVideoRVFC(video);
        }
        if (refVid && typeof refVid.requestVideoFrameCallback === 'function' && splitScreenModeRef.current) {
          hookRefVideoRVFC(refVid);
        }

        // ─── Primary Video Texture Upload (SpeedFlow Zero-Copy texImage2D Pattern) ───
        const currentSrc = (video?.src || video?.currentSrc || '');
        const hasMedia = Boolean(video && (video.videoWidth > 0 || video.readyState >= 1) && currentSrc);
        const isSrcChanged = currentSrc !== lastUploadedVideoSrcRef.current;
        const isSeekingWedged = Boolean(
          (seekingSinceRef.current && (performance.now() - seekingSinceRef.current) > REVERSE_STUCK_SEEK_MS) ||
          (isSeekingInFlightRef.current && seekingInFlightTimeoutRef.current === null)
        );
        const isSeeking = !isSeekingWedged && Boolean(video?.seeking || isSeekingRef.current || (isReversingRef.current && isSeekingInFlightRef.current));
        const canUpload = hasMedia && (!isSeeking || isSeekingWedged) && (video.readyState >= 2 || (video.readyState >= 1 && video.videoWidth > 0));
        const isPausedOrSeeking = Boolean(video?.paused || isSeeking || isReversingRef.current);
        const isTimeChanged = video ? (
          (isPausedOrSeeking && Math.abs(video.currentTime - lastUploadedVideoTimeRef.current) > 0.001) ||
          (Math.abs(video.currentTime - lastUploadedVideoTimeRef.current) >= (0.15 / curFps))
        ) : false;
        // Skip upload during the brief GStreamer pipeline flush that follows a playbackRate change or while seeking.
        // This prevents the blank black frame that appears during pipeline flushes and backward seeks.
        const shouldUpload = canUpload && !isRateChangingRef.current && (vDirtyRef.current || isTimeChanged || isSrcChanged || !hasUploadedVideoRef.current);

        // Native (DeckLink) mode: prefer engine-pushed preview frames (LFPV). The Windows
        // engine does not push preview frames, so whenever no new engine frame is available
        // we fall through to the HTML5 video texture path and keep the WebGL GUI alive.
        const engineFrame = (ENABLE_ENGINE_PREVIEW && ENGINE_PUSHES_PREVIEW && isNativeActiveRef.current)
          ? (nativeStreamRef.current?.getLatestFrame?.() || null)
          : null;
        const hasNewEngineFrame = Boolean(gl && glTextureRef.current && engineFrame && engineFrame.seq !== lastNativeFrameSeqRef.current);
        if (hasNewEngineFrame) {
          lastNativeFrameSeqRef.current = engineFrame.seq;
          if (uploadNativeFrameTexture(gl, engineFrame)) {
            if (renderWebGLRef.current) renderWebGLRef.current(true);
          }
        } else if (gl && glTextureRef.current) {
          if (shouldUpload) {
            uploadSourceTexture(gl, video, true);
            lastUploadedVideoSrcRef.current = currentSrc;
            lastUploadedVideoTimeRef.current = video.currentTime;
            hasUploadedVideoRef.current = true;
            vDirtyRef.current = false;
            initialVideoFramePaintedRef.current = true;
            lastRenderedVideoTimeRef.current = video.currentTime;
            if (!isReversingRef.current && shuttleSpeedRef.current >= 0) {
              nativeCurrentTimeRef.current = video.currentTime;
              currentMediaTimeRef.current = video.currentTime;
            }

            if (renderWebGLRef.current) renderWebGLRef.current(true);

            if (isRefSyncLockedRef.current && splitScreenModeRef.current && refClipRef.current) {
              syncRefPlayback(video.currentTime, false);
            }
          } else if (isLive) {
            try {
              const devId = selectedInputDeviceIdRef.current;
              if (String(devId).startsWith('ip_camera_dahua') && ipCamImgRef.current && (ipCamImgRef.current.naturalWidth > 0 || ipCamImgRef.current.width > 0)) {
                uploadSourceTexture(gl, ipCamImgRef.current);
                if (renderWebGLRef.current) renderWebGLRef.current(true);
                if (deckLinkActiveRef.current && deckLinkModeRef.current !== 'ffmpeg_native') {
                  pushFrameToDeckLink();
                }
              } else {
                const tcCanvas = getTestChartCanvas();
                if (tcCanvas) {
                  gl.activeTexture(gl.TEXTURE0);
                  gl.bindTexture(gl.TEXTURE_2D, glTextureRef.current);
                  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, tcCanvas);
                  if (renderWebGLRef.current) renderWebGLRef.current(true);
                  if (deckLinkActiveRef.current && deckLinkModeRef.current !== 'ffmpeg_native') {
                    pushFrameToDeckLink();
                  }
                }
              }
            } catch (_) {}
          }
        }

        // ─── Reference Video Texture Upload (Split Screen) ───
        if (splitScreenModeRef.current && refVid && refGlTextureRef.current) {
          const curRefSrc = (refVid?.src || refVid?.currentSrc || '');
          const hasRefMedia = Boolean(refVid && (refVid.videoWidth > 0 || refVid.readyState >= 1) && curRefSrc);
          const isRefSrcChanged = curRefSrc !== lastUploadedRefVideoSrcRef.current;
          const canUploadRef = hasRefMedia && (refVid.readyState >= 2 || (refVid.readyState >= 1 && refVid.videoWidth > 0));
          const isRefPausedOrSeeking = Boolean(refVid?.paused || refVid?.seeking);
          const refFps = refClipFpsRef.current || 24.0;
          const isRefTimeChanged = refVid ? (
            (isRefPausedOrSeeking && Math.abs(refVid.currentTime - lastUploadedRefVideoTimeRef.current) > 0.001) ||
            (Math.abs(refVid.currentTime - lastUploadedRefVideoTimeRef.current) >= (0.15 / refFps))
          ) : false;
          const shouldUploadRef = canUploadRef && (refVDirtyRef.current || isRefTimeChanged || isRefSrcChanged || !hasUploadedRefVideoRef.current);

          if (shouldUploadRef) {
            uploadSourceTexture(refGlContextRef.current || gl, refVid, true, refGlTextureRef.current);
            lastUploadedRefVideoSrcRef.current = curRefSrc;
            lastUploadedRefVideoTimeRef.current = refVid.currentTime;
            hasUploadedRefVideoRef.current = true;
            refVDirtyRef.current = false;
            if (renderRefWebGLRef.current) renderRefWebGLRef.current();
          }

          if (refVid && !refVid.paused && isPlayingRef.current) {
            const nowMs = performance.now();
            if (nowMs - lastRefTimecodeUpdate > 30) {
              lastRefTimecodeUpdate = nowMs;
              if (refTimecodeDisplayRef.current) {
                refTimecodeDisplayRef.current.textContent = formatTimecode(refVid.currentTime, refClipRef.current?.start_tc, refFps);
              }
              updateRefProgressBar(refVid.currentTime);
            }
          }
        }

        // ─── Direct High-Performance DOM Playhead / Scrubber Updates ───
        const isVideoActive = Boolean(video && !video.paused && !video.ended && isPlayingRef.current && shuttleSpeedRef.current >= 0 && !isReversingRef.current);
        const nowMs = performance.now();
        if (isVideoActive && video) {
          const mediaTime = video.currentTime;
          if (nowMs - lastTimecodeUpdate > 30) {
            lastTimecodeUpdate = nowMs;
            if (timecodeDisplayRef.current) {
              timecodeDisplayRef.current.textContent = formatTimecode(mediaTime, curClip?.start_tc, curFps);
            }
            updateProgressBar(mediaTime);
          }

          // Mark In/Out & End-of-Media Loop / Stop Boundary Check
          const activeMarkOut = markOutRef.current;
          const activeMarkIn = markInRef.current;
          const maxDur = (typeof durationRef.current === 'number' && isFinite(durationRef.current) && durationRef.current > 0)
            ? durationRef.current
            : (clipDuration || 100);
          const effectiveIn = (activeMarkIn !== null) ? activeMarkIn : 0;
          const effectiveOut = (activeMarkOut !== null) ? activeMarkOut : maxDur;

          // Forward Loop / Stop Boundary: trigger only when reaching effectiveOut
          if (mediaTime >= (effectiveOut - 0.04)) {
            if (isLoopingRef.current) {
              video.currentTime = effectiveIn;
              vDirtyRef.current = true;
              if (video.paused && shuttleSpeedRef.current >= 0) {
                video.play().catch(() => {});
              }
              if (isRefSyncLockedRef.current && splitScreenModeRef.current && refClipRef.current) {
                syncRefPlayback(effectiveIn, true);
                if (refVid && refVid.paused) {
                  refVid.play().catch(() => {});
                }
              }
              // Engine wrap is owned by the Rust transport driver (it re-issues play
              // at mark_in from its own clock) — a second 'play' from here raced that
              // wrap and double-restarted the SDI output every loop. The GUI only
              // wraps its mirror + UI at the boundary.
              updateProgressBar(effectiveIn);
              if (timecodeDisplayRef.current) {
                timecodeDisplayRef.current.textContent = formatTimecode(effectiveIn, curClip?.start_tc, curFps);
              }
            } else {
              handleShuttlePause();
              video.currentTime = effectiveOut;
              seekTo(effectiveOut, false);
            }
          }
        }

        // ─── Reverse Playback Clock (SpeedFlow Monotonic High-Precision Transport) ───
        // When native Metal viewport is active (macOS) OR the engine streams native
        // preview frames (mac/Linux Option B), the native side owns reverse decode
        // and the preview. On WebGL GUI (DeckLink OFF, or Windows where the minimal
        // engine does NOT push preview frames), monotonic rAF drives frame-accurate
        // reverse seeking — the HTML5 reverse seek mirror is the smooth path there.
        const hasNativePreview = Boolean(
          isNativeViewportActiveRef.current ||
          (isNativeActiveRef.current && ENABLE_ENGINE_PREVIEW && ENGINE_PUSHES_PREVIEW)
        );
        const isReversingActive = Boolean(
          !hasNativePreview
          && isPlayingRef.current
          && (isReversingRef.current || shuttleSpeedRef.current < 0)
        );
        if (isReversingActive) {
          const deltaSec = lastReverseTickTimeRef.current > 0
            ? Math.min(0.1, Math.max(0.001, (nowMs - lastReverseTickTimeRef.current) / 1000.0))
            : 0.016;
          lastReverseTickTimeRef.current = nowMs;

          const absSpd = Math.abs(shuttleSpeedRef.current || 1.0);
          reversePlayheadTimeRef.current -= deltaSec * absSpd;

          const activeMarkOut = markOutRef.current;
          const activeMarkIn = markInRef.current;
          const maxDur = (typeof durationRef.current === 'number' && isFinite(durationRef.current) && durationRef.current > 0)
            ? durationRef.current
            : (clipDuration || 100);
          const effectiveIn = (activeMarkIn !== null) ? activeMarkIn : 0;
          const effectiveOut = (activeMarkOut !== null) ? activeMarkOut : maxDur;

          if (reversePlayheadTimeRef.current <= (effectiveIn + 0.02)) {
            if (isLoopingRef.current) {
              // Engine-side reverse wrap is owned by the Rust transport driver
              // (transport_step_bounds re-issues play at mark_out); the GUI only
              // wraps its monotonic reverse clock here — a second 'play' from rAF
              // raced the driver and double-restarted the SDI output every loop.
              reversePlayheadTimeRef.current = effectiveOut - 0.04;
            } else {
              reversePlayheadTimeRef.current = effectiveIn;
              handleShuttlePause();
              seekTo(effectiveIn, false);
            }
          }

          const curRevTime = Math.max(effectiveIn, Math.min(effectiveOut, reversePlayheadTimeRef.current));
          nativeCurrentTimeRef.current = curRevTime;
          currentMediaTimeRef.current = curRevTime;

          const revFps = (typeof clipFps === 'number' && clipFps > 0) ? clipFps : (curFps || 25);
          if (nowMs - lastTimecodeUpdate > 30) {
            lastTimecodeUpdate = nowMs;
            if (timecodeDisplayRef.current) {
              timecodeDisplayRef.current.textContent = formatTimecode(curRevTime, curClip?.start_tc, revFps);
            }
            updateProgressBar(curRevTime);
          }

          // Frame-quantized single in-flight leaky-bucket seek to video element (SpeedFlow Standard).
          // Backpressure is the REAL pipeline state (video.seeking): a new seek is only
          // issued when the previous decode actually completed.
          const targetFrame = Math.round(curRevTime * revFps);
          const targetSec = Math.max(0.001, targetFrame / revFps);

          // ── Wedged backward-seek detection (Windows + SDI ON) ──
          // The DeckLink engine decodes the same proxy on its own thread, so a burst of
          // WebView2 backward seeks can leave video.seeking stuck true. That ONE flag gates
          // both the texture upload (isSeeking) and the next seek (drain needs !video.seeking),
          // which freezes the GUI picture on the last presented frame while SDI keeps rolling.
          // Treat a seek streak longer than REVERSE_STUCK_SEEK_MS as wedged and re-issue the
          // target anyway (assigning currentTime aborts + restarts the stuck decode).
          if (video) {
            if (video.seeking) {
              if (!seekingSinceRef.current) seekingSinceRef.current = nowMs;
            } else {
              seekingSinceRef.current = 0;
            }
          }
          const seekingStuckMs = (video && video.seeking && seekingSinceRef.current) ? (nowMs - seekingSinceRef.current) : 0;
          const isSeekWedged = Boolean(
            video && video.seeking && isNativeActiveRef.current && seekingStuckMs > REVERSE_STUCK_SEEK_MS
          );

          // Preview-mirror throttle: with the native engine driving frame-accurate
          // SDI, the DOM <video> only mirrors — the rAF clock mints a new target
          // frame 25/50/100/200 times per second at -1x/-2x/-4x/-8x, and a backward
          // seek per target churned the WebView2 pipeline (whole-GUI jank). Issue at
          // most one preview seek per 50ms while native owns the output; the frame
          // check is left untouched while throttled so the NEWEST target is picked
          // up when the window opens (coalesced catch-up, never a stale backlog).
          const previewThrottleOk = !isNativeActiveRef.current
            || (nowMs - (lastPreviewSeekAtRef.current || 0)) >= 50;
          if (video && previewThrottleOk && targetFrame !== lastReqReverseFrameRef.current) {
            lastPreviewSeekAtRef.current = nowMs;
            lastReqReverseFrameRef.current = targetFrame;
            if ((isSeekingInFlightRef.current || video.seeking) && !isSeekWedged) {
              pendingReverseSeekRef.current = targetSec;
            } else if (Math.abs(video.currentTime - targetSec) > 0.01 || isSeekWedged) {
              // Never arm a no-op seek (target == current position): WebKit fires no
              // 'seeked' for it, which would wedge isSeekingInFlightRef forever.
              pendingReverseSeekRef.current = null;
              isSeekingInFlightRef.current = true;
              if (isSeekWedged) {
                // Restart the wedge window so the next rescue is at least one full
                // REVERSE_STUCK_SEEK_MS away (bounded, never a seek storm).
                seekingSinceRef.current = nowMs;
                wedgedSeekRecoveriesRef.current += 1;
                revDbg('wedged-seek-restart', {
                  target: targetSec,
                  vidT: video.currentTime,
                  stuckMs: Math.round(seekingStuckMs),
                  rs: video.readyState,
                  ns: video.networkState,
                  err: video.error ? video.error.code : null,
                  lastErr: lastVideoErrorRef.current,
                  recoveries: wedgedSeekRecoveriesRef.current,
                });
              }
              armReverseSeekWatchdogRef.current?.(video, absSpd);
              try {
                // fastSeek = jump to the nearest keyframe (no full-GOP decode walk).
                // Under native/SDI the engine owns frame accuracy, so the mirror may
                // use it at ANY rate — the precise backward currentTime assignment
                // below 3.5x walks the proxy GOP on the WebView pipeline and is the
                // GUI hitch seen on J-press and slow reverse.
                if ((absSpd >= 3.5 || isNativeActiveRef.current)
                    && typeof video.fastSeek === 'function') {
                  video.fastSeek(targetSec);
                } else {
                  video.currentTime = targetSec;
                }
              } catch (_) {}
            }
          } else if (
            // rAF-owned drain: if pipeline has gone idle but a seek is still queued, fire it now.
            video &&
            pendingReverseSeekRef.current !== null &&
            !isSeekingInFlightRef.current &&
            (!video.seeking || isSeekWedged)
          ) {
            const drainTarget = pendingReverseSeekRef.current;
            pendingReverseSeekRef.current = null;
            isSeekingInFlightRef.current = true;
            armReverseSeekWatchdogRef.current?.(video, absSpd);
            try {
              // Same mirror policy as the direct issue path above: keyframe-granular
              // fastSeek whenever native owns the accurate output.
              if ((absSpd >= 3.5 || isNativeActiveRef.current)
                  && typeof video.fastSeek === 'function') {
                video.fastSeek(drainTarget);
              } else {
                video.currentTime = drainTarget;
              }
            } catch (_) {}
          }

          // ── Field diagnostics (opt-in via localStorage.loaderflow_debug_reverse) ──
          // Sampled ~2x/second so the console stays readable during a 24fps reverse.
          revTickRef.current += 1;
          if (DEBUG_REVERSE && revTickRef.current % 30 === 0) {
            revDbg('reverse-tick', {
              spd: shuttleSpeedRef.current,
              rev: Number(curRevTime.toFixed(3)),
              target: Number(targetSec.toFixed(3)),
              vidT: video ? Number(video.currentTime.toFixed(3)) : null,
              seeking: video ? video.seeking : null,
              stuckMs: Math.round(seekingStuckMs),
              rs: video ? video.readyState : null,
              ns: video ? video.networkState : null,
              err: video && video.error ? video.error.code : null,
              inFlight: isSeekingInFlightRef.current,
              pend: pendingReverseSeekRef.current,
              uploaded: hasUploadedVideoRef.current,
              lastUpT: Number((lastUploadedVideoTimeRef.current ?? -1).toFixed(3)),
              native: isNativeActiveRef.current,
              recoveries: wedgedSeekRecoveriesRef.current,
            });
          }
        }
      } catch (err) {
        console.error('[QuickCDL] Render loop error:', err);
      } finally {
        if (isRunning) {
          animId = requestAnimationFrame(render);
        }
      }
    };

    animId = requestAnimationFrame(render);

    return () => {
      isRunning = false;
      if (animId) cancelAnimationFrame(animId);
      lastRvfcVideoElementRef.current = null;
      lastRvfcRefVideoElementRef.current = null;
    };
  }, []); // Run continuously on mount without re-mounting on every tick

  useEffect(() => {
    uniformsDirtyRef.current = true;
    if (glContextRef.current) {
      uploadCurveTexture(glContextRef.current, curvesRef.current || curves);
    }
    renderWebGL();
    setScopeTrigger(prev => prev + 1);
    if (updateScopesRef.current) {
      try { updateScopesRef.current(); } catch (e) {}
    }
    if (deckLinkActive && deckLinkModeRef.current !== 'ffmpeg_native') {
      pushFrameToDeckLink(true);
    }
  }, [exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, curves, viewMode, zebraMode, logFormat, bypass, customLutEnabled, customLutSize, customLutMix, customLutPath, renderWebGL, deckLinkActive, pushFrameToDeckLink, uploadCurveTexture]);

  // ── Instant WebSocket DeckLink Grade Sync (Throttled to 30fps to avoid UI/network stalls during drag) ──
  useEffect(() => {
    if (!deckLinkActive && !isNativeActiveRef.current) return;
    const absLut = (customLutEnabled && customLutPath) ? (resolveAbsPath(customLutPath) || customLutPath) : null;
    const activeStill = (isRawOrLog ? (logStillPath || stillPath) : stillPath) || null;
    const video = videoRef.current;
    const currTime = isNativeActiveRef.current ? (nativeCurrentTimeRef.current || 0) : (video ? video.currentTime : 0);
    const currFrame = Math.round(currTime * (clipFps || 24));

    const payload = {
      time: currTime,
      frame: currFrame,
      view_mode: viewMode,
      bypass: bypass,
      zebra_mode: zebraMode,
      log_format: logFormat,
      exposure: exposure,
      contrast: contrast,
      pivot: pivot,
      temperature: temperature,
      tint: tint,
      highlights: highlights,
      shadows: shadows,
      cdl_slope: slope,
      cdl_offset: offset,
      cdl_power: power,
      cdl_saturation: saturation,
      lut_path: absLut,
      lut_mix: customLutMix,
      curves: curvesRef.current || curves,
      still_path: (activeStill ? (resolveAbsPath(activeStill) || activeStill) : null),
      video_path: (videoPath ? (resolveAbsPath(videoPath) || videoPath) : null),
      sync_offset_frames: sdiSyncOffset,
      loop: isLooping,
    };

    const now = performance.now();
    const elapsed = now - lastDeckLinkSyncTimeRef.current;

    const doSync = () => {
      lastDeckLinkSyncTimeRef.current = performance.now();
      if (deckLinkSyncPendingTimerRef.current) {
        clearTimeout(deckLinkSyncPendingTimerRef.current);
        deckLinkSyncPendingTimerRef.current = null;
      }
      apiFetch('/api/decklink/update_grade', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).catch(() => {});
    };

    if (elapsed >= 33) {
      doSync();
    } else {
      if (deckLinkSyncPendingTimerRef.current) clearTimeout(deckLinkSyncPendingTimerRef.current);
      deckLinkSyncPendingTimerRef.current = setTimeout(doSync, 33 - elapsed);
    }
  }, [viewMode, zebraMode, logFormat, bypass, exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, curves, customLutEnabled, customLutPath, customLutMix, deckLinkActive, isNativeActive, videoPath, hasVideo, stillPath, logStillPath, isRawOrLog, resolveAbsPath, clipFps, sdiSyncOffset, isLooping]);

  return { hasUploadedVideoRef, updateScopesRef, vDirtyRef };
}
