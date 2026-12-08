// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import useRefVideoView from './useRefVideoView';

export default function useRefVideoView2() {
  const { allClips, isRefLooping, isRefPlaying, isRefPlayingRef, isRefSeekingRef, isRefSyncLocked,
    isRefSyncLockedRef, lastUploadedRefTimeRef, loadedImageElement, matchLoading, matchResult,
    pendingRefSeekTargetRef, refCanvasRef, refClip, refDurationRef, refHasCustomLut, refHasTextureRef,
    refImageElementRef, refPlayheadThumbRef, refProgressBarFillRef, refScrubTrackRef, refStillUrl,
    refTimeOffset, refTimeOffsetRef, refTimecodeDisplayRef, refVideoRef, setIsRefLooping, setIsRefPlaying,
    setIsRefSyncLocked, setMatchLoading, setMatchResult, setRefClip, setRefTimeOffset, setSplitScreenMode,
    splitScreenMode } = useRefVideoView(
  );

  return { allClips, isRefLooping, isRefPlaying, isRefPlayingRef, isRefSeekingRef, isRefSyncLocked, isRefSyncLockedRef, lastUploadedRefTimeRef, loadedImageElement, matchLoading, matchResult, pendingRefSeekTargetRef, refCanvasRef, refClip, refDurationRef, refHasCustomLut, refHasTextureRef, refImageElementRef, refPlayheadThumbRef, refProgressBarFillRef, refScrubTrackRef, refStillUrl, refTimeOffset, refTimeOffsetRef, refTimecodeDisplayRef, refVideoRef, setIsRefLooping, setIsRefPlaying, setIsRefSyncLocked, setMatchLoading, setMatchResult, setRefClip, setRefTimeOffset, setSplitScreenMode, splitScreenMode };
}
