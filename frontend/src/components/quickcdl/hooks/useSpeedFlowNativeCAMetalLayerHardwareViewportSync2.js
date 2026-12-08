// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import useSpeedFlowNativeCAMetalLayerHardwareViewportSync from './useSpeedFlowNativeCAMetalLayerHardwareViewportSync';
import { ENABLE_ENGINE_PREVIEW, ENGINE_PUSHES_PREVIEW, REVERSE_STUCK_SEEK_MS } from '../lib/constants';
import { formatTimecode } from '../lib/timecode';
import React from 'react';
import { useEffect, useRef } from 'react';

export default function useSpeedFlowNativeCAMetalLayerHardwareViewportSync2() {
  useSpeedFlowNativeCAMetalLayerHardwareViewportSync(
  );

  // M7: latest-closure bridge for the timeupdate/seek_ack/ended listeners below.
  // hasVideo/syncRefPlayback/handleShuttlePause/seekTo are declared LATER in this
  // component body, so naming them in that effect's deps array would throw a
  // temporal-dead-zone error at render time. This dep-less effect refills the ref
  // after every render; the listeners read the current closures through it — no
  // stale handlers and no listener re-subscription churn.
  const deckLinkLatestRef = useRef(null);
  useEffect(() => {
    deckLinkLatestRef.current = { hasVideo, syncRefPlayback, handleShuttlePause, seekTo };
  });

  // Direct 60fps DOM Sync for Native DeckLink Stream (Zero HTML Video Seek Thrashing)
  useEffect(() => {
    if (!isNativeActive) return;
    let dbgCount = 0;
    const dbgPing = (o) => {
      try { nativeStreamRef.current?.sendCommand({ cmd: '_dbg', ts: Math.round(performance.now()), ...o }); } catch (_) {}
    };
    const handleDeckLinkTime = (e) => {
      const vid = videoRef.current;
      dbgCount += 1;
      if (dbgCount % 10 === 1) {
        dbgPing({ k: 'evt', t: e.detail, dt: typeof e.detail, scr: isScrubbingRef.current, spd: shuttleSpeedRef.current, rev: isReversingRef.current, nat: isNativeActiveRef.current });
      }
      // If user is actively holding and dragging the slider, do NOT override with incoming frame position!
      if (isScrubbingRef.current) return;

      // Reverse playback: the transport owner depends on the backend.
      // - Native Metal Viewport (macOS Tauri): the engine owns backward decode + SDI output
      //   and CAMetalLayer renders directly. The GUI only mirrors timecode + progress bar.
      // - WebGL GUI (Linux pywebview or fallback): the monotonic rAF clock owns GUI reverse
      //   seeking — ignore delayed WebSocket packets so they don't fight the GUI seek.
      if (shuttleSpeedRef.current < 0 || isReversingRef.current) {
        if (isNativeActiveRef.current && !isScrubbingRef.current) {
          const revTime = e.detail;
          dbgPing({ k: 'revHIT', t: revTime, dt: typeof e.detail });
          nativeCurrentTimeRef.current = revTime;
          currentMediaTimeRef.current = revTime;
          const hasNativePreview = Boolean(
            isNativeViewportActiveRef.current ||
            (isNativeActiveRef.current && ENABLE_ENGINE_PREVIEW && ENGINE_PUSHES_PREVIEW)
          );

          if (hasNativePreview) {
            if (scrubberInputRef.current) {
              scrubberInputRef.current.value = revTime;
            }
            updateProgressBar(revTime);
            if (timecodeDisplayRef.current) {
              timecodeDisplayRef.current.textContent = formatTimecode(revTime, safeClip?.start_tc, clipFps);
            }
          } else {
            // WebGL GUI with monotonic rAF clock: keep rAF clock aligned to DeckLink SDI time if drift > 200ms
            if (typeof reversePlayheadTimeRef.current === 'number' && Math.abs(reversePlayheadTimeRef.current - revTime) > 0.2) {
              revDbg('engine-reanchor', {
                from: Number((reversePlayheadTimeRef.current ?? -1).toFixed(3)),
                to: Number((revTime ?? -1).toFixed(3)),
                vidT: vid ? Number(vid.currentTime.toFixed(3)) : null,
              });
              reversePlayheadTimeRef.current = revTime;
            }
          }
        }
        return;
      }

      const newTime = e.detail;

      // Discard lingering in-flight playback frames if a seek (Home, End, jump) is pending!
      if (nativePendingSeekTimeRef.current !== null) {
        if (Math.abs(newTime - nativePendingSeekTimeRef.current) > 0.08) {
          return;
        }
        nativePendingSeekTimeRef.current = null;
        if (nativeSeekTimeoutRef.current) clearTimeout(nativeSeekTimeoutRef.current);
      }

      const activeMarkOut = markOutRef.current;
      const activeMarkIn = markInRef.current;
      const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (clipDuration || 100);
      const effectiveIn = activeMarkIn !== null ? activeMarkIn : 0;
      const effectiveOut = activeMarkOut !== null ? activeMarkOut : maxDur;

      // Native C++ engine now manages mark_in and mark_out looping internally
      // without requiring React to forcefully hijack and abort playback.
      nativeCurrentTimeRef.current = newTime;

      // Update GUI progress bar from DeckLink time when paused/stopped, or on macOS Metal viewport.
      // During active playback on Linux/WebGL, the master render loop keeps the progress bar in
      // perfect sync with the video frames being rendered.
      if (!isPlayingRef.current || !deckLinkLatestRef.current.hasVideo || isNativeViewportActiveRef.current) {
        if (scrubberInputRef.current && !isScrubbingRef.current) {
          scrubberInputRef.current.value = newTime;
        }
        updateProgressBar(newTime);
        if (timecodeDisplayRef.current) {
          timecodeDisplayRef.current.textContent = formatTimecode(newTime, safeClip?.start_tc, clipFps);
        }
      }

      if (vid && isPlayingRef.current && !isNativeViewportActiveRef.current) {
        const now = performance.now();

        // ── Forward wedged-seek recovery (mirror of the reverse watchdog) ──
        // A seek on the WebView2 pipeline can stay `seeking` indefinitely while the C++
        // engine keeps playing SDI. With the play() guard below (and the PLL's
        // !vid.seeking checks) such a wedge would freeze the GUI picture permanently in
        // FORWARD playback too. Release it with a throttled restart seek (max 1 per 3s,
        // never a storm) so the picture always recovers instead of freezing.
        if (vid.seeking) {
          if (!seekingSinceRef.current) seekingSinceRef.current = now;
        } else {
          seekingSinceRef.current = 0;
        }
        const forwardSeekStuckMs = (vid.seeking && seekingSinceRef.current) ? (now - seekingSinceRef.current) : 0;
        const isForwardSeekWedged = forwardSeekStuckMs > REVERSE_STUCK_SEEK_MS;
        const forwardRealignThrottleOk = (now - (lastForwardHardRealignTimeRef.current || 0)) > 3000;
        if (isForwardSeekWedged && forwardRealignThrottleOk) {
          const rescueFps = (typeof clipFps === 'number' && clipFps > 0) ? clipFps : 24;
          const rescueTarget = (typeof newTime === 'number' && isFinite(newTime))
            ? Math.max(0.001, newTime + (1 / rescueFps))
            : null;
          lastForwardHardRealignTimeRef.current = now;
          seekingSinceRef.current = now;
          wedgedSeekRecoveriesRef.current += 1;
          revDbg('forward-wedged-seek-restart', {
            stuckMs: Math.round(forwardSeekStuckMs),
            target: rescueTarget,
            newTime,
            vidT: vid.currentTime,
            rs: vid.readyState,
            ns: vid.networkState,
            err: vid.error ? vid.error.code : null,
          });
          if (rescueTarget !== null) {
            // A different target guarantees a real new decode; assigning the same value
            // would be a no-op and leave the pipeline wedged.
            try { vid.currentTime = rescueTarget; } catch (_) {}
          }
        }

        // Forward playback: Both engines run freely at native speed with zero pipeline flushes.
        // Throttle vid.play() so an unplayable or loading video doesn't flood the main UI thread with 60fps Promise rejections.
        if (vid.paused && shuttleSpeedRef.current >= 0 && (!vid.seeking || isForwardSeekWedged)) {
          if (now - (lastDeckLinkPlayAttemptRef.current || 0) > 1200) {
            lastDeckLinkPlayAttemptRef.current = now;
            vid.play().catch(() => {});
          }
        }
        // Phase-Locked Loop (PLL) drift sync locks HTML5 video to DeckLink SDI frame-for-frame
        const curSpd = shuttleSpeedRef.current > 0 ? shuttleSpeedRef.current : 1.0;
        const diff = newTime - vid.currentTime; // positive: DeckLink ahead, GUI behind
        const absDiff = Math.abs(diff);
        const elapsedSincePlayStart = now - (forwardPlayStartTimeRef.current || 0);
        const elapsedSinceLastRealign = now - (lastForwardHardRealignTimeRef.current || 0);

        if (absDiff > 1.5 && !vid.seeking && elapsedSincePlayStart > 2000 && elapsedSinceLastRealign > 3000) {
          // Significant desync outside startup buffering grace window: hard realign throttled to at most once per 3s
          lastForwardHardRealignTimeRef.current = now;
          vid.currentTime = newTime;
          vid.playbackRate = curSpd;
          lastPllRateWriteRef.current = now;
        } else if (absDiff > 0.04) {
          // Subtle drift: micro-adjust playbackRate smoothly so they glide into identical
          // phase without seeking. Mid-size offsets steer harder (12% vs 6%) so a
          // startup-buffering or skipped-frame desync converges in a few seconds instead
          // of tens of seconds — still ZERO seeks (no seek storm, no pipeline flush).
          // Dwell: at most ONE rate write per ~120ms — writing on every 33ms tick
          // churned the WebView2 pipeline.
          if (now - (lastPllRateWriteRef.current || 0) >= 120) {
            lastPllRateWriteRef.current = now;
            const steerGain = absDiff > 0.3 ? 0.12 : 0.06;
            if (diff > 0) {
              vid.playbackRate = curSpd * (1 + steerGain);
            } else {
              vid.playbackRate = curSpd * (1 - steerGain);
            }
          }
        } else if (absDiff <= 0.02) {
          // In phase within half a frame (<= 20ms): restore nominal speed (same
          // dwell gate). Between 20 and 40ms the deadband holds the last rate so
          // steer/nominal cannot oscillate on consecutive ticks (hysteresis).
          if (Math.abs(vid.playbackRate - curSpd) > 0.005
              && now - (lastPllRateWriteRef.current || 0) >= 120) {
            lastPllRateWriteRef.current = now;
            vid.playbackRate = curSpd;
          }
        }
      }

      // Dual Playback Reference Clip Sync
      if (isRefSyncLockedRef.current && splitScreenMode && refClip) {
        deckLinkLatestRef.current.syncRefPlayback(newTime, false);
      }

      // Forward Loop / Stop Boundary: trigger only when reaching effectiveOut
      if (isPlayingRef.current && shuttleSpeedRef.current >= 0 && newTime >= (effectiveOut - 0.03)) {
        if (isLoopingRef.current) {
          // Engine-side wrap is owned solely by the Rust transport driver
          // (transport_step_bounds re-issues play at mark_out -> mark_in from its own
          // clock). Sending sendScrub/sendPlay here raced that wrap and double-
          // restarted the SDI output every loop — the GUI only wraps its mirror
          // and reference clip below.
          if (vid) {
            vid.currentTime = effectiveIn;
            forwardPlayStartTimeRef.current = performance.now();
            lastForwardHardRealignTimeRef.current = performance.now();
          }
          if (isRefSyncLockedRef.current && splitScreenMode && refClip) {
            deckLinkLatestRef.current.syncRefPlayback(effectiveIn, true);
            if (refVideoRef.current && refVideoRef.current.paused) {
              refVideoRef.current.play().catch(() => {});
            }
          }
        } else {
          deckLinkLatestRef.current.handleShuttlePause();
          deckLinkLatestRef.current.seekTo(effectiveOut, false);
        }
      }

      // Reverse loop/stop boundary is intentionally NOT handled here: the reverse
      // branch of this handler returns early (the monotonic rAF clock owns the
      // reverse playhead on WebGL/Windows), so the old block below was unreachable
      // dead code that could still double-send engine 'play' commands.
    };

    const handleDeckLinkSeekAck = (e) => {
      // If user is actively dragging the scrubber, ignore delayed seek acks so playhead never jerks backwards!
      if (isScrubbingRef.current) return;
      const ackTime = e.detail;
      if (isReversingRef.current || shuttleSpeedRef.current < 0) {
        revDbg('evt-seek_ack', {
          t: ackTime,
          vidT: videoRef.current ? Number(videoRef.current.currentTime.toFixed(3)) : null,
          rp: Number((reversePlayheadTimeRef.current ?? -1).toFixed(3)),
        });
      }
      nativePendingSeekTimeRef.current = null;
      nativeCurrentTimeRef.current = ackTime;
      if (scrubberInputRef.current && !isScrubbingRef.current) {
        scrubberInputRef.current.value = ackTime;
      }
      updateProgressBar(ackTime);
      if (timecodeDisplayRef.current) {
        timecodeDisplayRef.current.textContent = formatTimecode(ackTime, safeClip?.start_tc, clipFps);
      }
    };

    const handleDeckLinkEnded = () => {
      // Windows/WEBGL: the engine preview is NOT pushed by the engine, so the
      // GUI's monotonic rAF clock owns the reverse transport.
      const hasNativePreview = Boolean(
        isNativeViewportActiveRef.current ||
        (isNativeActiveRef.current && ENABLE_ENGINE_PREVIEW && ENGINE_PUSHES_PREVIEW)
      );
      if (isReversingRef.current || shuttleSpeedRef.current < 0) {
        revDbg('evt-ended', {
          spd: shuttleSpeedRef.current,
          rev: isReversingRef.current,
          nativeT: nativeCurrentTimeRef.current,
          rp: Number((reversePlayheadTimeRef.current ?? -1).toFixed(3)),
          vidT: videoRef.current ? Number(videoRef.current.currentTime.toFixed(3)) : null,
        });
        // 'decklink_playback_ended' fires for BOTH 'ended' and 'paused' WS events.
        // While the GUI still owns reverse transport, an engine boundary event must
        // NOT kill isPlayingRef — it gates the reverse rAF clock; the rAF boundary
        // handler stops the shuttle cleanly by itself.
        if (isPlayingRef.current && !hasNativePreview) {
          return;
        }
      }
      // Forward/idle stop (or reverse under engine-owned preview): fully reset the
      // shuttle so the next L starts at 1x instead of resuming a stale speed, and
      // pause the mirror so the GUI picture does not keep running after SDI stops.
      stopReverseShuttle();
      shuttleSpeedRef.current = 0;
      isPlayingRef.current = false;
      setIsPlaying(false);
      const vid = videoRef.current;
      if (vid && !vid.paused) {
        try { vid.pause(); } catch (_) {}
      }
    };

    window.addEventListener('decklink_timeupdate', handleDeckLinkTime);
    window.addEventListener('decklink_seek_ack', handleDeckLinkSeekAck);
    window.addEventListener('decklink_playback_ended', handleDeckLinkEnded);
    return () => {
      window.removeEventListener('decklink_timeupdate', handleDeckLinkTime);
      window.removeEventListener('decklink_seek_ack', handleDeckLinkSeekAck);
      window.removeEventListener('decklink_playback_ended', handleDeckLinkEnded);
    };
    // M7: complete the dep set with every non-ref value these handlers read that
    // is declared ABOVE this effect. The four later-declared values (hasVideo,
    // syncRefPlayback, handleShuttlePause, seekTo) cannot appear here — they would
    // hit the temporal dead zone at render time — so they flow through
    // deckLinkLatestRef instead. Before this, the listeners held stale closures:
    // e.g. toggling split-screen mid-playback was invisible to the ref-sync block
    // until some unrelated dep changed. formatTimecode is module-scope (stable);
    // refs and setState setters are exempt.
  }, [isNativeActive, clipFps, duration, clipDuration, safeClip?.start_tc,
    splitScreenMode, refClip, updateProgressBar, revDbg, stopReverseShuttle]);

  // Request current held frame from Native Engine when activated
  useEffect(() => {
    if (isNativeActive) {
      nativeStreamRef.current?.sendCommand({ cmd: 'request_frame' });
    }
  }, [isNativeActive]);
}
