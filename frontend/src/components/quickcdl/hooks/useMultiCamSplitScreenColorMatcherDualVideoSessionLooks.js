// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useEffect, useRef, useState } from 'react';

export default function useMultiCamSplitScreenColorMatcherDualVideoSessionLooks() {
  useEffect(() => { splitScreenModeRef.current = splitScreenMode; }, [splitScreenMode]);
  const [refClip, setRefClip] = useState(null);
  const [refStillUrl, setRefStillUrl] = useState(null);
  const [matchLoading, setMatchLoading] = useState(false);
  const [matchResult, setMatchResult] = useState(null);
  const [allClips, setAllClips] = useState([]);
  const [splitPickerOpen, setSplitPickerOpen] = useState(false);
  const [loadedImageElement, setLoadedImageElement] = useState(null);
  const isImageLoadedRef = useRef(false);

  // Dual-Video Playback & Looks for Reference Panel
  const refCanvasRef = useRef(null);
  const refVideoRef = useRef(null);
  const refGlContextRef = useRef(null);
  const refGlProgramRef = useRef(null);
  const refGlTextureRef = useRef(null);
  const refGlLutTextureRef = useRef(null);
  const refGlCurveTextureRef = useRef(null);
  const refHasTextureRef = useRef(false);
  const ref2DCanvasRef = useRef(null);
  const refUniformLocsRef = useRef(null);
  const refImageElementRef = useRef(null);
  const refTimecodeDisplayRef = useRef(null);
  const refProgressBarFillRef = useRef(null);
  const refPlayheadThumbRef = useRef(null);
  const refScrubTrackRef = useRef(null);
  const refScrubTrackRectRef = useRef(null);
  const isRefScrubbingRef = useRef(false);
  const isRefSeekingRef = useRef(false);
  const pendingRefSeekTargetRef = useRef(null);
  const refDurationRef = useRef(0);
  const lastRefHardSeekTimeRef = useRef(0);
  const lastUploadedRefTimeRef = useRef(-1);
  const [isRefPlaying, setIsRefPlaying] = useState(false);
  const isRefPlayingRef = useRef(false);
  useEffect(() => { isRefPlayingRef.current = isRefPlaying; }, [isRefPlaying]);
  const [isRefLooping, setIsRefLooping] = useState(true);
  const isRefLoopingRef = useRef(true);
  useEffect(() => { isRefLoopingRef.current = isRefLooping; }, [isRefLooping]);
  const [isRefSyncLocked, setIsRefSyncLocked] = useState(true);
  const isRefSyncLockedRef = useRef(true);
  useEffect(() => { isRefSyncLockedRef.current = isRefSyncLocked; }, [isRefSyncLocked]);
  const [refTimeOffset, setRefTimeOffset] = useState(0);
  const refTimeOffsetRef = useRef(0);
  useEffect(() => { refTimeOffsetRef.current = refTimeOffset; }, [refTimeOffset]);

  return { allClips, isRefLooping, isRefPlaying, isRefPlayingRef, isRefScrubbingRef, isRefSeekingRef, isRefSyncLocked, isRefSyncLockedRef, lastUploadedRefTimeRef, loadedImageElement, matchLoading, matchResult, pendingRefSeekTargetRef, refCanvasRef, refClip, refDurationRef, refGlContextRef, refGlCurveTextureRef, refGlLutTextureRef, refGlProgramRef, refGlTextureRef, refHasTextureRef, refImageElementRef, refPlayheadThumbRef, refProgressBarFillRef, refScrubTrackRectRef, refScrubTrackRef, refStillUrl, refTimeOffset, refTimeOffsetRef, refTimecodeDisplayRef, refUniformLocsRef, refVideoRef, setIsRefLooping, setIsRefPlaying, setIsRefSyncLocked, setMatchLoading, setMatchResult, setRefClip, setRefTimeOffset };
}
