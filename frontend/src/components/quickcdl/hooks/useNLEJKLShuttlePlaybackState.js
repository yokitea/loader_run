// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useRef } from 'react';

export default function useNLEJKLShuttlePlaybackState() {
  const shuttleSpeedRef = useRef(0);
  const isReversingRef = useRef(false);
  const reversePlayheadTimeRef = useRef(0);
  const lastReverseTickTimeRef = useRef(0);
  const pendingReverseSeekRef = useRef(null);
  const lastReqReverseFrameRef = useRef(-1);
  // Timestamp of the last reverse preview seek ISSUED to the DOM <video> — opens the
  // throttle window when the native engine owns frame-accurate SDI output.
  const lastPreviewSeekAtRef = useRef(0);
  const isSeekingInFlightRef = useRef(false);
  const seekingInFlightTimeoutRef = useRef(null);
  // Counts consecutive reverse seeks that never completed (no 'seeked' arrived before
  // the watchdog fired). Used to bail out to pause instead of seek-storming forever.
  const reverseStallCountRef = useRef(0);
  const reverseShuttleTimerRef = useRef(null);
  const reverseStepTimeoutRef = useRef(null);
  const isKPressedRef = useRef(false);
  // Throttles OS key auto-repeat for J/K/L shuttle: holding a key still accelerates
  // (~4 actions/s) but can no longer spam the engine/HTTP/toast timers at ~30/s.
  const lastShuttleKeyRef = useRef({});
  // Guard against blank frame caused by GStreamer pipeline flush on playbackRate change
  const isRateChangingRef = useRef(false);
  // Forward PLL playback drift timing guards
  const forwardPlayStartTimeRef = useRef(0);
  const lastForwardHardRealignTimeRef = useRef(0);
  // Dwell gate for PLL playbackRate writes: rewriting the rate on every 33ms
  // timeupdate tick churned the WebView2 decode pipeline (preview judder).
  const lastPllRateWriteRef = useRef(0);

  return { isReversingRef, isSeekingInFlightRef, lastReqReverseFrameRef, pendingReverseSeekRef, reversePlayheadTimeRef, reverseStallCountRef, seekingInFlightTimeoutRef, shuttleSpeedRef };
}
