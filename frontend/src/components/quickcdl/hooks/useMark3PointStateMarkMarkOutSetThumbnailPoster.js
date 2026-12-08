// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useState } from 'react';

export default function useMark3PointStateMarkMarkOutSetThumbnailPoster() {
  const [markIn, setMarkIn] = useState(clipMarkIn);
  const [markOut, setMarkOut] = useState(clipMarkOut);
  const [thumbnailTime, setThumbnailTime] = useState(safeClip?.thumbnail_time !== undefined && safeClip?.thumbnail_time !== null ? Number(safeClip.thumbnail_time) : null);
  const [isUpdatingMarks, setIsUpdatingMarks] = useState(false);
  const [isSettingThumb, setIsSettingThumb] = useState(false);
  const [isExtractingSf, setIsExtractingSf] = useState(false);

  return { isExtractingSf, isSettingThumb, markIn, markOut, thumbnailTime };
}
