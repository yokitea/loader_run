// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useEffect } from 'react';

export default function useKeyboardNavigation({ destDir }) {
  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.target.tagName === 'INPUT' && e.target.type !== 'range') || e.target.tagName === 'TEXTAREA') {
        return;
      }
      if (e.target.tagName === 'SELECT') {
        if ([' ', 'Space', 'i', 'I', 'o', 'O', 'p', 'P', 'q', 'Q', 'w', 'W', 'Home', 'End', 'ArrowLeft', 'ArrowRight', 'Escape'].includes(e.key) || e.code === 'Space') {
          try { e.target.blur(); } catch (_) {}
        } else {
          return;
        }
      }
      if (e.key === 'Escape') {
        handleClose();
      } else if (e.key === ' ' || e.code === 'Space') {
        e.preventDefault();
        togglePlayPause();
      } else if (
        e.key === 'Home' ||
        e.key === 'h' ||
        e.key === 'H' ||
        ((e.metaKey || e.ctrlKey) && e.key === 'ArrowLeft') ||
        e.key === 'ArrowUp'
      ) {
        e.preventDefault();
        handleFirstFrame();
      } else if (
        e.key === 'End' ||
        ((e.metaKey || e.ctrlKey) && e.key === 'ArrowRight') ||
        e.key === 'ArrowDown'
      ) {
        e.preventDefault();
        handleLastFrame();
      } else if (!e.metaKey && !e.ctrlKey && e.key === 'ArrowLeft') {
        e.preventDefault();
        if (e.shiftKey) stepFrame(-Math.round(clipFps || 24));
        else stepFrame(-1);
      } else if (!e.metaKey && !e.ctrlKey && e.key === 'ArrowRight') {
        e.preventDefault();
        if (e.shiftKey) stepFrame(Math.round(clipFps || 24));
        else stepFrame(1);
      } else if (e.key === '1') {
        handleSwitchViewMode('lut1');
      } else if (e.key === '2') {
        handleSwitchViewMode('log');
      } else if (e.key === '3') {
        handleSwitchViewMode('false_color');
      } else if (e.key === '4') {
        handleSwitchViewMode('zebra');
      } else if (e.key === '5') {
        handleSwitchViewMode('blue_only');
      } else if (e.key === '6') {
        handleSwitchViewMode('mono');
      } else if (e.key === 'b' || e.key === 'B') {
        setBypass(prev => !prev);
      } else if ((e.metaKey || e.ctrlKey) && (e.key === 'c' || e.key === 'C')) {
        e.preventDefault();
        handleCopyGrade();
      } else if ((e.metaKey || e.ctrlKey) && (e.key === 'v' || e.key === 'V')) {
        e.preventDefault();
        handlePasteGrade();
      } else if ((e.metaKey || e.ctrlKey) && e.key === 's') {
        e.preventDefault();
        handleSave();
      } else if (e.key === 'm' || e.key === 'M') {
        setSplitScreenMode(prev => !prev);
      } else if (e.altKey && (e.key === 'x' || e.key === 'X')) {
        e.preventDefault();
        handleClearMarks();
      } else if (e.altKey && (e.key === 'i' || e.key === 'I')) {
        e.preventDefault();
        markInRef.current = null;
        setMarkIn(null);
        persistMarks(null, markOutRef.current);
        setPlaybackToast('⌧ Cleared [ IN Point');
        setTimeout(() => setPlaybackToast(null), 2000);
      } else if (e.altKey && (e.key === 'o' || e.key === 'O')) {
        e.preventDefault();
        markOutRef.current = null;
        setMarkOut(null);
        persistMarks(markInRef.current, null);
        setPlaybackToast('⌧ Cleared OUT ] Point');
        setTimeout(() => setPlaybackToast(null), 2000);
      } else if (e.shiftKey && (e.key === 'i' || e.key === 'I')) {
        e.preventDefault();
        handleJumpToMarkIn();
      } else if (e.shiftKey && (e.key === 'o' || e.key === 'O')) {
        e.preventDefault();
        handleJumpToMarkOut();
      } else if (e.shiftKey && (e.key === 't' || e.key === 'T')) {
        e.preventDefault();
        handleSetThumbnailPoster();
      } else if (e.shiftKey && (e.key === 's' || e.key === 'S')) {
        e.preventDefault();
        handleExtractSpeedFlowStills();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'i' || e.key === 'I')) {
        e.preventDefault();
        handleSetMarkIn();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'o' || e.key === 'O')) {
        e.preventDefault();
        handleSetMarkOut();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'q' || e.key === 'Q')) {
        e.preventDefault();
        handleJumpToMarkIn();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'w' || e.key === 'W')) {
        e.preventDefault();
        handleJumpToMarkOut();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'p' || e.key === 'P')) {
        e.preventDefault();
        handleSetThumbnailPoster();
      } else if (e.key === 'x' || e.key === 'X') {
        if (splitScreenMode) handleMatchShot();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'k' || e.key === 'K')) {
        e.preventDefault();
        // M1: stamp on EVERY press (not only auto-repeats): the first repeat of a
        // new hold must be measured from the real press, not a stale stamp left by
        // the previous hold. The gate still only throttles OS auto-repeat (~4/s).
        const now = performance.now();
        if (e.repeat && now - (lastShuttleKeyRef.current.k || 0) < 250) return;
        lastShuttleKeyRef.current.k = now;
        isKPressedRef.current = true;
        handleShuttlePause();
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && (e.key === 'j' || e.key === 'J')) {
        e.preventDefault();
        // M1: stamp every press, throttle only auto-repeat — see K branch.
        const now = performance.now();
        if (e.repeat && now - (lastShuttleKeyRef.current.j || 0) < 250) return;
        lastShuttleKeyRef.current.j = now;
        if (isKPressedRef.current) {
          stepFrame(-1);
          setPlaybackToast('|◀ Step -1 frame');
          setTimeout(() => setPlaybackToast(null), 1000);
        } else {
          handleShuttleReverse();
        }
      // M3: exclude Shift — with Shift held e.key is 'L', so this branch used to
      // swallow Shift+L and the loop-toggle branch below was unreachable dead code.
      } else if (!e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey && (e.key === 'l' || e.key === 'L')) {
        e.preventDefault();
        // M1: stamp every press, throttle only auto-repeat — see K branch.
        const now = performance.now();
        if (e.repeat && now - (lastShuttleKeyRef.current.l || 0) < 250) return;
        lastShuttleKeyRef.current.l = now;
        if (isKPressedRef.current) {
          stepFrame(1);
          setPlaybackToast('▶| Step +1 frame');
          setTimeout(() => setPlaybackToast(null), 1000);
        } else {
          handleShuttleForward();
        }
      } else if (
        (e.key.toLowerCase() === 'l' && e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey) ||
        ((e.metaKey || e.ctrlKey) && (e.key.toLowerCase() === 'l')) ||
        e.key === '/' || e.key === '\\'
      ) {
        e.preventDefault();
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
      }
    };

    const handleKeyUp = (e) => {
      if (e.key === 'k' || e.key === 'K') {
        isKPressedRef.current = false;
      }
    };

    // M4: a keyup is lost when the window blurs while K is held (alt-tab /
    // click-away mid-shuttle), leaving isKPressedRef stuck true so J/L degenerate
    // into frame-steps forever. Clear the latch on window blur.
    const handleWindowBlur = () => {
      isKPressedRef.current = false;
    };

    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('keyup', handleKeyUp);
    window.addEventListener('blur', handleWindowBlur);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('keyup', handleKeyUp);
      window.removeEventListener('blur', handleWindowBlur);
    };
  }, [exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, notes, logFormat, destDir, clipId, duration, isPlaying, hasVideo, customLutEnabled, customLutMix, splitScreenMode, handleMatchShot, handleSetMarkIn, handleSetMarkOut, handleClearMarks, handleJumpToMarkIn, handleJumpToMarkOut, handleFirstFrame, handleLastFrame, handleSetThumbnailPoster, handleExtractSpeedFlowStills, markIn, markOut, persistMarks, togglePlayPause, handleShuttlePause, handleShuttleForward, handleShuttleReverse, stepFrame, seekTo, clipFps]);
}
