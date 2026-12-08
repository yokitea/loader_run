// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import useRefVideoState from './useRefVideoState';

export default function useRefVideoView() {
  const { allClips, isRefLooping, isRefPlaying, isRefPlayingRef, isRefSeekingRef, isRefSyncLocked,
    isRefSyncLockedRef, lastUploadedRefTimeRef, loadedImageElement, matchLoading, matchResult,
    pendingRefSeekTargetRef, refCanvasRef, refClip, refDurationRef, refHasCustomLut, refHasTextureRef,
    refImageElementRef, refPlayheadThumbRef, refProgressBarFillRef, refScrubTrackRef, refStillUrl,
    refTimeOffset, refTimeOffsetRef, refTimecodeDisplayRef, refVideoRef, setIsRefLooping, setIsRefPlaying,
    setIsRefSyncLocked, setMatchLoading, setMatchResult, setRefClip, setRefTimeOffset, setSplitScreenMode,
    splitScreenMode } = useRefVideoState(
  );

  return { allClips, isRefLooping, isRefPlaying, isRefPlayingRef, isRefSeekingRef, isRefSyncLocked, isRefSyncLockedRef, lastUploadedRefTimeRef, loadedImageElement, matchLoading, matchResult, pendingRefSeekTargetRef, refCanvasRef, refClip, refDurationRef, refHasCustomLut, refHasTextureRef, refImageElementRef, refPlayheadThumbRef, refProgressBarFillRef, refScrubTrackRef, refStillUrl, refTimeOffset, refTimeOffsetRef, refTimecodeDisplayRef, refVideoRef, setIsRefLooping, setIsRefPlaying, setIsRefSyncLocked, setMatchLoading, setMatchResult, setRefClip, setRefTimeOffset, setSplitScreenMode, splitScreenMode };
}
