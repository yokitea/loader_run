// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch, fileUrl, isTauri } from '../../../services/tauriBridge';
import { useEffect } from 'react';

export default function useSingleSourceTruthReconciliationGetStatus({ clip, destDir }) {
  useEffect(() => {
    if (!isTauri()) return;
    let disposed = false;
    let inFlight = false;

    const reconcile = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const res = await apiFetch('/api/decklink/status');
        const d = await res.json();
        if (disposed || !d || !d.ok) return;
        const streaming = Boolean(d.is_streaming);
        const sdiActive = Boolean(d.is_sdi_active);
        const mode = (d.mode && d.mode !== 'idle') ? d.mode : null;

        if (streaming) {
          // Engine is genuinely running → never let a stale false gate block transports.
          setNativeEngineRunning(true);
          // "wantsActive": a start was requested this session (auto-start key) or the user
          // already chose the SDI output. If the user deliberately toggled OFF (key nulled +
          // deckLinkActiveRef false) we must NOT yank the switch back on while the
          // fire-and-forget stop is still tearing the engine down.
          const wantsActive = (sdiStartedKeyRef.current !== null) || Boolean(deckLinkActiveRef.current);
          if (sdiActive && typeof d.device_index === 'number' && d.device_index >= 0) {
            if (wantsActive) {
              setDeckLinkActive(true);
              setSelectedDeckLinkIndex(d.device_index);
              try { localStorage.setItem('loaderflow_selected_decklink_index', String(d.device_index)); } catch (_) {}
            }
          } else {
            // Virtual viewport (macOS, device<0): SDI card is NOT active, but the engine runs.
            setDeckLinkActive(false);
          }
          if (mode) setDeckLinkMode(mode);
        } else if (!deckLinkLoadingRef.current) {
          // Engine stopped (or process reaped) and no start is in flight → converge down.
          setNativeEngineRunning(false);
          setDeckLinkActive(false);
          setDeckLinkMode(null);
        }
      } catch (_) { /* status unavailable → keep last known flags */ } finally {
        inFlight = false;
      }
    };

    reconcile();
    const timer = setInterval(reconcile, 1000);
    return () => { disposed = true; clearInterval(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Load all clips list when split mode opens (filtered strictly to video clips)
  useEffect(() => {
    const AUDIO_EXTS = ['.flac', '.wav', '.mp3', '.m4a', '.aac', '.aiff', '.ogg', '.wma'];
    const isAudioClip = (c) => {
      if (!c) return false;
      if (c.isAudio || c.is_audio || c.media_type === 'audio' || c.audioCategory) return true;
      const n = (c.name || c.file_name || '').toLowerCase();
      return AUDIO_EXTS.some(ext => n.endsWith(ext));
    };

    if (splitScreenMode && allClips.length === 0 && destDir) {
      import('../../../services/tauriMetadata').then(({ loadMetadata }) =>
        loadMetadata(destDir)
      ).then(d => {
          const all = d?.clips || [];
          // Strict audio exclusion: Split Screen requires video or visual frames
          const videoClips = all.filter(c => !isAudioClip(c));
          const others = videoClips.filter(c => !(c.id === clip?.id && c.name === clip?.name));
          const list = others.length > 0 ? others : videoClips;
          setAllClips(list);
          if (!refClip && list.length > 0) {
            // Pick most relevant adjacent clip in the same scene/sequence
            const curIdx = videoClips.findIndex(c => (c.id === clip?.id && c.name === clip?.name));
            let defaultChoice = list[0];
            if (curIdx > 0 && videoClips[curIdx - 1]) {
              defaultChoice = videoClips[curIdx - 1];
            } else if (curIdx >= 0 && curIdx < videoClips.length - 1 && videoClips[curIdx + 1]) {
              defaultChoice = videoClips[curIdx + 1];
            }
            setRefClip(defaultChoice);
          }
        })
        .catch(() => {});
    }
  }, [splitScreenMode, destDir, clip, refClip]);

  useEffect(() => {
    const AUDIO_EXTS = ['.flac', '.wav', '.mp3', '.m4a', '.aac', '.aiff', '.ogg', '.wma'];
    const isAudioClip = (c) => {
      if (!c) return false;
      if (c.isAudio || c.is_audio || c.media_type === 'audio' || c.audioCategory) return true;
      const n = (c.name || c.file_name || '').toLowerCase();
      return AUDIO_EXTS.some(ext => n.endsWith(ext));
    };
    if (splitScreenMode && !refClip && allClips.length > 0) {
      const validClips = allClips.filter(c => !isAudioClip(c));
      if (validClips.length > 0) {
        const curIdx = validClips.findIndex(c => (c.id === clip?.id && c.name === clip?.name));
        let defaultChoice = validClips[0];
        if (curIdx > 0 && validClips[curIdx - 1]) {
          defaultChoice = validClips[curIdx - 1];
        } else if (curIdx >= 0 && curIdx < validClips.length - 1 && validClips[curIdx + 1]) {
          defaultChoice = validClips[curIdx + 1];
        }
        setRefClip(defaultChoice);
      }
    }
  }, [splitScreenMode, refClip, allClips, clip]);

  // Resolve ref still URL whenever refClip changes
  useEffect(() => {
    refHasTextureRef.current = false;
    if (!refClip) { setRefStillUrl(null); return; }
    const rawCandidate =
      refClip.preview_still_paths?.lut1 ||
      refClip.still_paths?.lut1 ||
      refClip.preview_still_path ||
      refClip.still_path ||
      refClip.proxy_still_path ||
      refClip.stills?.lut1 ||
      refClip.lut1_still ||
      refClip.ingest_still_path ||
      null;
    if (!rawCandidate) { setRefStillUrl(null); return; }
    let s = String(rawCandidate).replace(/\\/g, '/');
    if (s.includes(':/')) {
      const parts = s.split(':/');
      s = '/' + parts[parts.length - 1].replace(/^\/+/, '');
    }
    const absPath = s.startsWith('/') ? s : (destDir ? `${destDir}/${s}` : s);
    setRefStillUrl(fileUrl(absPath, `dest_dir=${encodeURIComponent(destDir || '')}`));
  }, [refClip, destDir]);
}
