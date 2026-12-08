// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useCallback, useEffect, useRef, useState } from 'react';

export default function useVideoPlaybackEngineSilverstackStyleLive60fpsGrading() {
  const [isPlaying, setIsPlaying] = useState(isLiveMode);
  const [currentTime, setCurrentTime] = useState(initialPos);
  const scrubberInputRef = useRef(null);
  const progressBarFillRef = useRef(null);
  const playheadThumbRef = useRef(null);
  const scrubTrackRef = useRef(null);
  const timecodeDisplayRef = useRef(null);
  const uniformLocsRef = useRef(null);
  const [deckLinkMode, setDeckLinkMode] = useState(null);
  const deckLinkModeRef = useRef(null);
  const playVideoRef = useRef(null);
  useEffect(() => { deckLinkModeRef.current = deckLinkMode; }, [deckLinkMode]);
  const pendingSeekTargetRef = useRef(null);
  const isSeekingRef = useRef(false);
  const seekingTimeoutRef = useRef(null);
  const currentScrubTimeRef = useRef(0);
  const lastDeckLinkScrubSeekRef = useRef(0);
  const [duration, setDuration] = useState(isLiveMode ? 0 : clipDuration);
  const updateProgressBar = useCallback((time) => {
    const vid = videoRef.current;
    const maxDur = (typeof duration === 'number' && isFinite(duration) && duration > 0)
      ? duration
      : ((vid && isFinite(vid.duration) && vid.duration > 0) ? vid.duration : (clipDuration || 100));
    if (maxDur > 0) {
      const activeMarkIn = markInRef.current;
      const activeMarkOut = markOutRef.current;

      // When mark in/out are defined, the blue fill represents position within
      // that range only — starting from effectiveIn and spanning to effectiveOut.
      if (activeMarkIn !== null || activeMarkOut !== null) {
        const effectiveIn = activeMarkIn !== null ? activeMarkIn : 0;
        const effectiveOut = activeMarkOut !== null ? activeMarkOut : maxDur;
        const rangeLen = effectiveOut - effectiveIn;
        if (rangeLen > 0) {
          const leftPct = (effectiveIn / maxDur) * 100;
          const rangePct = (rangeLen / maxDur) * 100;
          const posInRange = Math.min(1, Math.max(0, (time - effectiveIn) / rangeLen));
          const fillWidth = posInRange * rangePct;
          if (progressBarFillRef.current) {
            progressBarFillRef.current.style.left = `${leftPct}%`;
            progressBarFillRef.current.style.width = `${fillWidth}%`;
          }
        }
      } else {
        // No mark in/out — full-clip fill starting from 0
        const pct = Math.min(100, Math.max(0, (time / maxDur) * 100));
        if (progressBarFillRef.current) {
          progressBarFillRef.current.style.left = '0%';
          progressBarFillRef.current.style.width = `${pct}%`;
        }
      }
      // True global playhead thumb across entire track (never clamped to In/Out)
      const globalPct = Math.min(100, Math.max(0, (time / maxDur) * 100));
      if (playheadThumbRef.current) {
        playheadThumbRef.current.style.left = `${globalPct}%`;
      }
      // Only update native <input type=range> value when user is NOT dragging,
      // to prevent WebKit from snapping the thumb back to the programmatic value
      if (!isScrubbingRef.current && scrubberInputRef.current) {
        scrubberInputRef.current.value = time;
      }
    }
  }, [duration, clipDuration]);
  const [isLooping, setIsLooping] = useState(!isLiveMode);
  const [scopeTrigger, setScopeTrigger] = useState(0);
  const [transcodingProxy, setTranscodingProxy] = useState(false);
  const [transcodeProgress, setTranscodeProgress] = useState({ pct: 0, desc: '' });
  const [proxyGenerated, setProxyGenerated] = useState(null);
  // Set when the last-resort proxy generation fails: a high-res RAW master is then allowed
  // back into the candidate list (a slow picture beats no picture). See mainVideoCandidates.
  const [proxyGenFailed, setProxyGenFailed] = useState(false);
  const generatingProxyRef = useRef(false);
  const [playbackToast, setPlaybackToast] = useState(null);
  const animFrameRef = useRef(null);

  return { currentTime, deckLinkMode, deckLinkModeRef, duration, isLooping, isPlaying, isSeekingRef, lastDeckLinkScrubSeekRef, pendingSeekTargetRef, playbackToast, playheadThumbRef, progressBarFillRef, scopeTrigger, scrubTrackRef, scrubberInputRef, seekingTimeoutRef, setCurrentTime, setDuration, setIsLooping, setIsPlaying, setPlaybackToast, setScopeTrigger, timecodeDisplayRef, transcodeProgress, transcodingProxy, uniformLocsRef, updateProgressBar };
}
