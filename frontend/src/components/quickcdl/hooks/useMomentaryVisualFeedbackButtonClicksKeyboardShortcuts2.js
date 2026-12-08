// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import useMomentaryVisualFeedbackButtonClicksKeyboardShortcuts from './useMomentaryVisualFeedbackButtonClicksKeyboardShortcuts';
import { useCallback, useRef, useState } from 'react';

export default function useMomentaryVisualFeedbackButtonClicksKeyboardShortcuts2() {
  const [activeFeedbackBtn, setActiveFeedbackBtn] = useState(null); // 'in' | 'out' | 'thumb' | 'sf' | 'loop' | 'play'
  const feedbackTimerRef = useRef(null);

  const triggerFeedback = useCallback((key) => {
    setActiveFeedbackBtn(key);
    if (feedbackTimerRef.current) clearTimeout(feedbackTimerRef.current);
    feedbackTimerRef.current = setTimeout(() => {
      setActiveFeedbackBtn(null);
    }, 450);
  }, []);

  const markInRef = useRef(markIn);
  const { isLoopingRef, isPlayingRef, markOutRef } = useMomentaryVisualFeedbackButtonClicksKeyboardShortcuts(
  );
  const isScrubbingRef = useRef(false);
  const scrubTrackRectRef = useRef(null);
  const lastScrubberPctRef = useRef(-1);
  const isLoopResettingRef = useRef(false);
  const lastReportedTimeRef = useRef(0);
  const startRVFCRef = useRef(null);

  return { activeFeedbackBtn, isLoopingRef, isPlayingRef, isScrubbingRef, markInRef, startRVFCRef, triggerFeedback };
}
