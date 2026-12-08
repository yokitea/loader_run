// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import useRefVideo from './useRefVideo';
import { useRef, useState } from 'react';

export default function useRefVideoState() {
  const [splitScreenMode, setSplitScreenMode] = useState(false);
  const splitScreenModeRef = useRef(false);
  const { allClips, isRefLooping, isRefPlaying, isRefPlayingRef, isRefScrubbingRef, isRefSeekingRef,
    isRefSyncLocked, isRefSyncLockedRef, lastUploadedRefTimeRef, loadedImageElement, matchLoading,
    matchResult, pendingRefSeekTargetRef, refCanvasRef, refClip, refDurationRef, refGlContextRef,
    refGlCurveTextureRef, refGlLutTextureRef, refGlProgramRef, refGlTextureRef, refHasTextureRef,
    refImageElementRef, refPlayheadThumbRef, refProgressBarFillRef, refScrubTrackRectRef, refScrubTrackRef,
    refStillUrl, refTimeOffset, refTimeOffsetRef, refTimecodeDisplayRef, refUniformLocsRef, refVideoRef,
    setIsRefLooping, setIsRefPlaying, setIsRefSyncLocked, setMatchLoading, setMatchResult, setRefClip,
    setRefTimeOffset } = useRefVideo(
  );
  const refSourceIsVideoRef = useRef(false);
  const [refHasCustomLut, setRefHasCustomLut] = useState(false);
  const [refLutSize, setRefLutSize] = useState(33);
  const [allSessionLooks, setAllSessionLooks] = useState({});

  return { allClips, isRefLooping, isRefPlaying, isRefPlayingRef, isRefSeekingRef, isRefSyncLocked, isRefSyncLockedRef, lastUploadedRefTimeRef, loadedImageElement, matchLoading, matchResult, pendingRefSeekTargetRef, refCanvasRef, refClip, refDurationRef, refHasCustomLut, refHasTextureRef, refImageElementRef, refPlayheadThumbRef, refProgressBarFillRef, refScrubTrackRef, refStillUrl, refTimeOffset, refTimeOffsetRef, refTimecodeDisplayRef, refVideoRef, setIsRefLooping, setIsRefPlaying, setIsRefSyncLocked, setMatchLoading, setMatchResult, setRefClip, setRefTimeOffset, setSplitScreenMode, splitScreenMode };
}
