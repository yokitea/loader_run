// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useMemo } from 'react';

export default function useSafeClip({ clip }) {
  const safeClip = useMemo(() => {
    return clip || {
      id: 'live_feed',
      name: 'LIVE CAMERA FEED',
      scene: '1',
      shot: '1',
      take: '1',
      camera_brand: 'LIVE',
      camera_model: 'SDI / USB IN',
      card: 'LIVE',
      is_live_feed: true,
      fps: 25.0,
      duration_seconds: 0
    };
  }, [clip]);
}
