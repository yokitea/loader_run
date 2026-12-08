// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch, decklinkListDevices } from '../../../services/tauriBridge';
import useAutoMatchDeckLinkOutputFramerateSyncDurationActiveClip from './useAutoMatchDeckLinkOutputFramerateSyncDurationActiveClip';
import { useCallback, useEffect } from 'react';

export default function useAutoMatchDeckLinkOutputFramerateSyncDurationActiveClip2({ clip }) {
  useAutoMatchDeckLinkOutputFramerateSyncDurationActiveClip(
    { clip }
  );

  // Probe available DeckLink devices on modal mount
  const probeDeckLink = useCallback(async () => {
    try {
      // 1. Query native Rust IPC for instant hardware listing
      const nativeDevs = await decklinkListDevices();
      if (Array.isArray(nativeDevs) && nativeDevs.length > 0) {
        setDeckLinkDevices(nativeDevs);
      }

      // 2. Query FastAPI for active session telemetry
      const r = await apiFetch('/api/decklink/devices');
      const d = await r.json();
      if (d.ok && Array.isArray(d.devices)) {
        setDeckLinkDevices(d.devices);
        if (d.active_session && d.active_session.is_streaming && typeof d.active_session.device_index === 'number' && d.active_session.device_index >= 0) {
          setDeckLinkActive(true);
          const mode = d.active_session.mode || (d.active_session.video_path ? 'ffmpeg_native' : 'websocket_push');
          setDeckLinkMode(mode);
          setSelectedDeckLinkIndex(d.active_session.device_index);
          try { localStorage.setItem('loaderflow_selected_decklink_index', String(d.active_session.device_index)); } catch (_) {}
          if (d.active_session.display_mode) {
            setSelectedDeckLinkMode(d.active_session.display_mode);
          }
        } else {
          setDeckLinkActive(false);
        }
      }
    } catch (e) {
      console.log('DeckLink probe:', e);
    }
  }, []);

  useEffect(() => {
    probeDeckLink();
  }, [probeDeckLink]);

  return { probeDeckLink };
}
