// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { DEBUG_REVERSE } from '../lib/constants';
import { useCallback, useRef } from 'react';

export default function useReverseMirrorHealthSDI() {
  const seekingSinceRef = useRef(0);
  const wedgedSeekRecoveriesRef = useRef(0);
  const lastVideoErrorRef = useRef(null);
  const revTickRef = useRef(0);
  const revSeekedTickRef = useRef(0);
  const revDbg = useCallback((tag, data) => {
    if (!DEBUG_REVERSE) return;
    try { console.log(`[REVDBG ${Math.round(performance.now())}] ${tag}`, data); } catch (_) {}
  }, []);

  const stopReverseShuttle = useCallback(() => {
    isReversingRef.current = false;
    pendingReverseSeekRef.current = null;
    lastReqReverseFrameRef.current = -1;
    isSeekingInFlightRef.current = false;
    reverseStallCountRef.current = 0;
    reversePlayheadTimeRef.current = null;
    if (seekingInFlightTimeoutRef.current) {
      clearTimeout(seekingInFlightTimeoutRef.current);
      seekingInFlightTimeoutRef.current = null;
    }
    // Always clear rate-change guard so a stale flag can't block texture uploads.
    isRateChangingRef.current = false;
    if (reverseShuttleTimerRef.current) {
      clearInterval(reverseShuttleTimerRef.current);
      reverseShuttleTimerRef.current = null;
    }
    if (reverseStepTimeoutRef.current) {
      clearTimeout(reverseStepTimeoutRef.current);
      reverseStepTimeoutRef.current = null;
    }
    pendingSeekTargetRef.current = null;
    isSeekingRef.current = false;
    seekingSinceRef.current = 0;
    if (seekingTimeoutRef.current) {
      clearTimeout(seekingTimeoutRef.current);
      seekingTimeoutRef.current = null;
    }
  }, []);

  const stopProxyPoll = () => {
    if (proxyPollIntervalRef.current) {
      clearInterval(proxyPollIntervalRef.current);
      proxyPollIntervalRef.current = null;
    }
  };

  return { lastVideoErrorRef, revDbg, revSeekedTickRef, seekingSinceRef, stopReverseShuttle, wedgedSeekRecoveriesRef };
}
