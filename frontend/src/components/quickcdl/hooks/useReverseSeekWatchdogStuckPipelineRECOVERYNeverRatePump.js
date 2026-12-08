// Extracted from QuickCDLModal.jsx (frontend split, phase 6).

export default function useReverseSeekWatchdogStuckPipelineRECOVERYNeverRatePump() {
  armReverseSeekWatchdogRef.current = (vid, spd) => {
    if (seekingInFlightTimeoutRef.current) clearTimeout(seekingInFlightTimeoutRef.current);
    seekingInFlightTimeoutRef.current = setTimeout(() => {
      const v = vid || videoRef.current;
      const stillReversing = Boolean(isReversingRef.current || shuttleSpeedRef.current < 0);
      // A flagless timer (the in-flight lock was already released by a stall bail) keeps
      // recovering ONLY on the native / SDI-ON path, where the engine owns SDI output and
      // the <video> element may still report a wedged seek. Without this the rAF drain
      // (gated on !video.seeking) could never issue another seek: the GUI preview freezes
      // for the whole reverse while the SDI monitor keeps rolling.
      if (!isSeekingInFlightRef.current) {
        if (!(isNativeActiveRef.current && stillReversing && v && v.seeking)) return;
      }
      reverseStallCountRef.current += 1;
      if (reverseStallCountRef.current > 8 || !v) {
        reverseStallCountRef.current = 0;
        // Native engine owns the SDI transport — a slow GUI *preview* seek must
        // never be allowed to pause the whole pipeline. Just release the lock, and
        // KEEP the watchdog armed so a wedged preview seek is still kicked.
        if (isNativeActiveRef.current) {
          isSeekingInFlightRef.current = false;
          if (stillReversing) armReverseSeekWatchdogRef.current?.(v, spd);
          return;
        }
        handleShuttlePause();
        setPlaybackToast('⚠️ Reverse decoder macet — paused (K)');
        setTimeout(() => setPlaybackToast(null), 2500);
        return;
      }
      // Kick: re-issue the latest target to abort + restart the wedged decode.
      const kickTarget = (typeof pendingReverseSeekRef.current === 'number')
        ? pendingReverseSeekRef.current
        : (typeof reversePlayheadTimeRef.current === 'number' ? reversePlayheadTimeRef.current : null);
      pendingReverseSeekRef.current = null;
      if (typeof kickTarget !== 'number' || !(kickTarget > 0)) {
        isSeekingInFlightRef.current = false;
        return;
      }
      isSeekingInFlightRef.current = true;
      wedgedSeekRecoveriesRef.current += 1;
      revDbg('watchdog-kick', {
        target: kickTarget,
        spd,
        stall: reverseStallCountRef.current,
        vidT: v.currentTime,
        rs: v.readyState,
        err: v.error ? v.error.code : null,
      });
      armReverseSeekWatchdogRef.current?.(v, spd);
      try {
        if (spd >= 3.5 && typeof v.fastSeek === 'function') v.fastSeek(kickTarget);
        else v.currentTime = kickTarget;
      } catch (_) {}
    }, 800);
  };
}
