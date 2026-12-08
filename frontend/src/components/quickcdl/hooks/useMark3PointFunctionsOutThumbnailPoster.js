// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { formatTimecode } from '../lib/timecode';
import { useCallback } from 'react';

export default function useMark3PointFunctionsOutThumbnailPoster({ clip, destDir, onLookSaved }) {
  const persistMarks = useCallback(async (newIn, newOut) => {
    try {
      setIsUpdatingMarks(true);
      const inTc = (newIn !== null && newIn !== undefined) ? formatTimecode(newIn, clip?.start_tc, clipFps) : null;
      const outTc = (newOut !== null && newOut !== undefined) ? formatTimecode(newOut, clip?.start_tc, clipFps) : null;
      await apiFetch('/api/clip/update_marks', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dest_dir: destDir,
          clip_id: clipId,
          mark_in: newIn,
          mark_out: newOut,
          mark_in_tc: inTc,
          mark_out_tc: outTc,
        })
      });
      if (clip) {
        clip.mark_in = newIn;
        clip.mark_out = newOut;
        clip.mark_in_tc = inTc;
        clip.mark_out_tc = outTc;
      }
    } catch (err) {
      console.warn('[QuickCDL] Failed persisting marks:', err);
    } finally {
      setIsUpdatingMarks(false);
    }
  }, [destDir, clipId, clip, clipFps]);

  const getPlaybackTime = useCallback(() => {
    if (isReversingRef.current && typeof reversePlayheadTimeRef.current === 'number' && reversePlayheadTimeRef.current >= 0) {
      return reversePlayheadTimeRef.current;
    }
    if (isNativeActiveRef.current) {
      if (typeof nativeCurrentTimeRef.current === 'number' && !isNaN(nativeCurrentTimeRef.current)) {
        return nativeCurrentTimeRef.current;
      }
    }
    if (pendingSeekTargetRef.current !== null && pendingSeekTargetRef.current !== undefined) {
      return pendingSeekTargetRef.current;
    }
    const vid = videoRef.current;
    if (vid) {
      if (!vid.paused && typeof currentMediaTimeRef.current === 'number' && currentMediaTimeRef.current >= 0) {
        return currentMediaTimeRef.current;
      }
      if (typeof vid.currentTime === 'number' && !isNaN(vid.currentTime)) {
        return vid.currentTime;
      }
    }
    if (scrubberInputRef.current && scrubberInputRef.current.value !== undefined) {
      const val = parseFloat(scrubberInputRef.current.value);
      if (!isNaN(val)) return val;
    }
    return currentTime || 0;
  }, [currentTime]);

  // Push updated In/Out to the Rust transport driver while playing. The driver is
  // the sole loop-wrap authority (transport_step_bounds) and only reads marks from
  // play payloads — without this, changing a mark mid-play would keep wrapping at
  // the stale mark until the next shuttle start.
  const pushMarksToTransport = useCallback((newIn, newOut) => {
    if (!isNativeActiveRef.current || !isPlayingRef.current) return;
    const t = getPlaybackTime();
    const speed = shuttleSpeedRef.current || 1.0;
    const loop = isLoopingRef.current;
    sendNativeOnce(
      { cmd: 'play', loop, speed, time: t, mark_in: newIn, mark_out: newOut },
      () => phonePlay({ time: t, speed, video_path: videoPath, loop, mark_in: newIn, mark_out: newOut })
    );
  }, [getPlaybackTime, videoPath]);

  const handleSetMarkIn = useCallback(() => {
    triggerFeedback('in');
    const time = getPlaybackTime();
    const snappedTime = Math.round(time * clipFps) / clipFps;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (clipDuration || 100);
    const safeIn = Math.max(0, Math.min(maxDur, snappedTime));
    
    // Always use latest markOutRef to prevent stale closure overwrite
    const currentOut = markOutRef.current;
    let newOut = currentOut;
    if (newOut !== null && safeIn > newOut) {
      newOut = null; // Only clear if strictly greater
    }
    
    markInRef.current = safeIn;
    setMarkIn(safeIn);
    if (newOut !== currentOut) {
      markOutRef.current = newOut;
      setMarkOut(newOut);
    }
    persistMarks(safeIn, newOut);
    pushMarksToTransport(safeIn, newOut);
    updateProgressBar(time);
    setPlaybackToast(`[ IN Point: ${formatTimecode(safeIn, clip?.start_tc, clipFps)}`);
    setTimeout(() => setPlaybackToast(null), 2500);
  }, [getPlaybackTime, clipFps, duration, clipDuration, clip?.start_tc, persistMarks, pushMarksToTransport, updateProgressBar]);

  const handleSetMarkOut = useCallback(() => {
    triggerFeedback('out');
    const time = getPlaybackTime();
    const snappedTime = Math.round(time * clipFps) / clipFps;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (clipDuration || 100);
    const safeOut = Math.max(0, Math.min(maxDur, snappedTime));
    
    // Always use latest markInRef to prevent stale closure overwrite
    const currentIn = markInRef.current;
    let newIn = currentIn;
    if (newIn !== null && safeOut < newIn) {
      newIn = null; // Only clear if strictly less
    }
    
    markOutRef.current = safeOut;
    setMarkOut(safeOut);
    if (newIn !== currentIn) {
      markInRef.current = newIn;
      setMarkIn(newIn);
    }
    persistMarks(newIn, safeOut);
    pushMarksToTransport(newIn, safeOut);
    updateProgressBar(time);
    setPlaybackToast(`OUT ] Point: ${formatTimecode(safeOut, clip?.start_tc, clipFps)}`);
    setTimeout(() => setPlaybackToast(null), 2500);
  }, [getPlaybackTime, clipFps, duration, clipDuration, clip?.start_tc, persistMarks, pushMarksToTransport, updateProgressBar]);

  const handleClearMarks = useCallback(() => {
    markInRef.current = null;
    markOutRef.current = null;
    setMarkIn(null);
    setMarkOut(null);
    persistMarks(null, null);
    pushMarksToTransport(null, null);
    updateProgressBar(getPlaybackTime());
    setPlaybackToast('⌧ Cleared In/Out Points');
    setTimeout(() => setPlaybackToast(null), 2500);
  }, [persistMarks, pushMarksToTransport, updateProgressBar, getPlaybackTime]);

  const handleJumpToMarkIn = useCallback(() => {
    const activeMarkIn = markInRef.current;
    if (activeMarkIn !== null) {
      seekTo(activeMarkIn);
      setPlaybackToast(`Go to [ IN (${formatTimecode(activeMarkIn, clip?.start_tc, clipFps)})`);
      setTimeout(() => setPlaybackToast(null), 2000);
    } else {
      seekTo(0);
    }
  }, [seekTo, clip?.start_tc, clipFps]);

  const handleJumpToMarkOut = useCallback(() => {
    const activeMarkOut = markOutRef.current;
    if (activeMarkOut !== null) {
      seekTo(activeMarkOut);
      setPlaybackToast(`Go to OUT ] (${formatTimecode(activeMarkOut, clip?.start_tc, clipFps)})`);
      setTimeout(() => setPlaybackToast(null), 2000);
    } else {
      seekTo(duration || 0);
    }
  }, [duration, seekTo, clip?.start_tc, clipFps]);

  const handleFirstFrame = useCallback(() => {
    // 1. Clear any pending seek targets so onSeeked cannot restore old position
    pendingSeekTargetRef.current = null;

    const activeMarkIn = markInRef.current;
    const targetTime = (activeMarkIn !== null && activeMarkIn > 0) ? activeMarkIn : 0;

    // 2. Immediately halt all playback states
    if (isNativeActiveRef.current) {
      nativeStreamRef.current?.sendPause(targetTime);
    }
    const vid = videoRef.current;
    if (vid) {
      try { vid.pause(); } catch (_) {}
      try { vid.currentTime = targetTime; } catch (_) {}
    }
    isPlayingRef.current = false;
    setIsPlaying(false);

    // 3. Update scrubber slider DOM and Timecode display immediately to targetTime
    updateProgressBar(targetTime);
    if (timecodeDisplayRef.current) {
      timecodeDisplayRef.current.textContent = formatTimecode(targetTime, safeClip?.start_tc, clipFps);
    }
    setCurrentTime(targetTime);
    nativeCurrentTimeRef.current = targetTime;

    // 4. Command DeckLink Engine if active
    if (isNativeActiveRef.current) {
      setNativePendingSeek(targetTime);
      const frameIndex = targetTime * (clipFps || 24);
      nativeStreamRef.current?.sendScrub(frameIndex, true);
    } else if (deckLinkActive && deckLinkModeRef.current === 'ffmpeg_native') {
      apiFetch('/api/decklink/seek', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ time: targetTime })
      }).catch(() => {});
    }

    // 5. Force WebGL redraw on seeked or immediately
    const gl = glContextRef.current;
    if (gl && vid && glTextureRef.current) {
      uploadSourceTexture(gl, vid, true);
      renderWebGL();
      setScopeTrigger(prev => prev + 1);
    }

    const label = (activeMarkIn !== null && activeMarkIn > 0)
      ? `⏮ Jump to [ IN (${formatTimecode(targetTime, safeClip?.start_tc, clipFps)})`
      : `⏮ First Frame (${formatTimecode(0, safeClip?.start_tc, clipFps)})`;
    setPlaybackToast(label);
    setTimeout(() => setPlaybackToast(null), 1500);
  }, [clipFps, safeClip?.start_tc, deckLinkActive, renderWebGL, uploadSourceTexture, setNativePendingSeek, updateProgressBar]);

  const handleLastFrame = useCallback(() => {
    // 1. Clear any pending seek targets so onSeeked cannot restore old position
    pendingSeekTargetRef.current = null;

    const activeMarkOut = markOutRef.current;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (clipDuration || 0);
    const targetTime = (activeMarkOut !== null && activeMarkOut > 0)
      ? Math.max(0, activeMarkOut - (1.0 / (clipFps || 24)))
      : Math.max(0, maxDur - (1.0 / (clipFps || 24)));

    // 2. Immediately halt all playback states
    if (isNativeActiveRef.current) {
      nativeStreamRef.current?.sendPause(targetTime);
    }
    const vid = videoRef.current;
    if (vid) {
      try { vid.pause(); } catch (_) {}
      try { vid.currentTime = targetTime; } catch (_) {}
    }
    isPlayingRef.current = false;
    setIsPlaying(false);

    // 3. Update scrubber slider DOM and Timecode display immediately to targetTime
    updateProgressBar(targetTime);
    if (timecodeDisplayRef.current) {
      timecodeDisplayRef.current.textContent = formatTimecode(targetTime, safeClip?.start_tc, clipFps);
    }
    setCurrentTime(targetTime);
    nativeCurrentTimeRef.current = targetTime;

    // 4. Command DeckLink Engine if active
    if (isNativeActiveRef.current) {
      setNativePendingSeek(targetTime);
      const frameIndex = targetTime * (clipFps || 24);
      nativeStreamRef.current?.sendScrub(frameIndex, true);
    } else if (deckLinkActive && deckLinkModeRef.current === 'ffmpeg_native') {
      apiFetch('/api/decklink/seek', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ time: targetTime })
      }).catch(() => {});
    }

    // 5. Force WebGL redraw on seeked or immediately
    const gl = glContextRef.current;
    if (gl && vid && glTextureRef.current) {
      uploadSourceTexture(gl, vid, true);
      renderWebGL();
      setScopeTrigger(prev => prev + 1);
    }

    const label = (activeMarkOut !== null && activeMarkOut > 0)
      ? `⏭ Jump to OUT ] (${formatTimecode(targetTime, safeClip?.start_tc, clipFps)})`
      : `⏭ Last Frame (${formatTimecode(targetTime, safeClip?.start_tc, clipFps)})`;
    setPlaybackToast(label);
    setTimeout(() => setPlaybackToast(null), 1500);
  }, [clipFps, safeClip?.start_tc, deckLinkActive, renderWebGL, uploadSourceTexture, setNativePendingSeek, updateProgressBar, duration, clipDuration]);

  const handleSetThumbnailPoster = useCallback(async () => {
    triggerFeedback('thumb');
    if (isSettingThumb) return;
    setIsSettingThumb(true);
    const time = getPlaybackTime();
    const snappedTime = Math.round(time * clipFps) / clipFps;
    const timeTc = formatTimecode(snappedTime, clip?.start_tc, clipFps);
    
    // Only capture from canvas if NOT in native playback mode (in native mode, canvas is idle/bypassed)
    let imageBase64 = null;
    if (!isNativeViewportActiveRef.current) {
      if (renderWebGL) {
        renderWebGL();
      }
      const canvas = canvasRef.current;
      if (canvas) {
        try {
          imageBase64 = canvas.toDataURL('image/jpeg', 0.95);
        } catch (err) {
          console.warn('[QuickCDL] Failed capturing canvas image:', err);
        }
      }
    }

    try {
      const res = await apiFetch('/api/clip/set_thumbnail_frame', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dest_dir: destDir,
          clip_id: clipId,
          time: snappedTime,
          time_pos: snappedTime,
          timecode: timeTc,
          image_base64: imageBase64
        })
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        setThumbnailTime(snappedTime);
        setPlaybackToast(`📌 Cover Thumbnail set to ${timeTc}!`);
        if (onLookSaved) {
          onLookSaved(clipId, {
            thumbnail_time: snappedTime,
            thumbnail_timecode: timeTc,
            thumbnail_poster_path: data.thumbnail_path || (data.updated_paths && data.updated_paths[0]),
            thumbnail_updated_at: data.thumbnail_updated_at
          });
        }
      } else {
        setPlaybackToast(`❌ Failed setting thumbnail: ${data.detail || 'Error'}`);
      }
    } catch (err) {
      setPlaybackToast(`❌ Error: ${err.message}`);
    } finally {
      setIsSettingThumb(false);
      setTimeout(() => setPlaybackToast(null), 2500);
    }
  }, [isSettingThumb, clipId, destDir, currentTime, clipFps, clip?.start_tc, renderWebGL, onLookSaved, getPlaybackTime]);

  const handleExtractSpeedFlowStills = useCallback(async () => {
    triggerFeedback('sf');
    if (isExtractingSf || !destDir) return;
    setIsExtractingSf(true);
    setPlaybackToast('⚡ Extracting SpeedFlow 3-Frame grab (Clapper, In, Out)...');
    try {
      const res = await apiFetch('/api/speedflow/export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dest_dir: destDir, extract_stills: true })
      });
      const data = await res.json();
      if (res.ok) {
        setPlaybackToast(`⚡ SpeedFlow 3-Frame Stills & Manifest Ready (${data.total_clips || 1} clips)!`);
      } else {
        setPlaybackToast(`❌ Failed extracting SpeedFlow stills: ${data.detail || 'Error'}`);
      }
    } catch (err) {
      setPlaybackToast(`❌ Error: ${err.message}`);
    } finally {
      setIsExtractingSf(false);
      setTimeout(() => setPlaybackToast(null), 3500);
    }
  }, [isExtractingSf, destDir]);

  return { handleClearMarks, handleExtractSpeedFlowStills, handleFirstFrame, handleLastFrame, handleSetMarkIn, handleSetMarkOut, handleSetThumbnailPoster };
}
