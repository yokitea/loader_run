// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useEffect, useRef, useState } from 'react';

export default function useBlackmagicDeckLinkSDIBroadcastOutputState() {
  const [deckLinkDevices, setDeckLinkDevices] = useState([]);
  const [deckLinkActive, setDeckLinkActive] = useState(false);
  const deckLinkWsRef = useRef(null);
  const deckLinkInFlightRef = useRef(0);
  const lastDeckLinkPushTimeRef = useRef(0);
  const [selectedDeckLinkIndex, setSelectedDeckLinkIndex] = useState(() => {
    try {
      const saved = localStorage.getItem('loaderflow_selected_decklink_index');
      if (saved !== null) {
        const parsed = parseInt(saved, 10);
        if (!isNaN(parsed) && parsed >= 0) return parsed;
      }
    } catch (_) {}
    return 0;
  });
  const [selectedDeckLinkMode, setSelectedDeckLinkMode] = useState('1080p25');
  const [deckLinkLoading, setDeckLinkLoading] = useState(false);
  const deckLinkLoadingRef = useRef(false);
  useEffect(() => { deckLinkLoadingRef.current = deckLinkLoading; }, [deckLinkLoading]);
  const [sdiSyncOffset, setSdiSyncOffset] = useState(() => {
    try {
      const saved = localStorage.getItem('loaderflow_sdi_sync_offset');
      const parsed = saved !== null ? parseFloat(saved) : 0.0;
      return (isNaN(parsed) || Math.abs(parsed) > 30.0) ? 0.0 : parsed;
    } catch (_) { return 0.0; }
  });
  const deckLinkBufferRef = useRef(null);
  // Track (videoPath|deviceIndex) keys we already started via toggle/probe,
  // so the auto-start effect doesn't re-fire and clobber with is_paused:true@0.
  const sdiStartedKeyRef = useRef(null);
  const deckLinkPboBuf0Ref = useRef(null);
  const deckLinkPboBuf1Ref = useRef(null);
  const pbo0Ref = useRef(null);
  const pbo1Ref = useRef(null);
  const pboFlipRef = useRef(false);
  const pboReadyRef = useRef(false);
  const gradeDebounceRef = useRef(null);
  const ipCamImgRef = useRef(null);
  // Proxy transcode polling is owned by refs so it can be torn down on unmount.
  const proxyPollIntervalRef = useRef(null);
  const proxyToastTimeoutRef = useRef(null);

  return { deckLinkActive, deckLinkBufferRef, deckLinkDevices, deckLinkInFlightRef, deckLinkLoading, deckLinkPboBuf0Ref, deckLinkPboBuf1Ref, deckLinkWsRef, ipCamImgRef, lastDeckLinkPushTimeRef, pbo0Ref, pbo1Ref, pboFlipRef, pboReadyRef, proxyPollIntervalRef, proxyToastTimeoutRef, sdiSyncOffset, selectedDeckLinkIndex, selectedDeckLinkMode, setSdiSyncOffset, setSelectedDeckLinkIndex, setSelectedDeckLinkMode };
}
