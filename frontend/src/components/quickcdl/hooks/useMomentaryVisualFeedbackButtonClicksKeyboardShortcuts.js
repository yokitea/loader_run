// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useEffect, useRef } from 'react';

export default function useMomentaryVisualFeedbackButtonClicksKeyboardShortcuts() {
  markInRef.current = markIn;
  const markOutRef = useRef(markOut);
  markOutRef.current = markOut;
  const isLoopingRef = useRef(isLooping);
  isLoopingRef.current = isLooping;
  const isPlayingRef = useRef(isPlaying);
  isPlayingRef.current = isPlaying;

  useEffect(() => {
    const newIn = safeClip?.mark_in !== undefined && safeClip?.mark_in !== null ? Number(safeClip.mark_in) : null;
    const newOut = safeClip?.mark_out !== undefined && safeClip?.mark_out !== null ? Number(safeClip.mark_out) : null;
    markInRef.current = newIn;
    markOutRef.current = newOut;
    setMarkIn(newIn);
    setMarkOut(newOut);
    const initPos = (newIn !== null && newIn > 0 && isFinite(newIn)) ? newIn : 0;
    nativeCurrentTimeRef.current = initPos;
    setCurrentTime(initPos);
    updateProgressBar(initPos);
  }, [safeClip?.id, updateProgressBar]);

  return { isLoopingRef, isPlayingRef, markOutRef };
}
