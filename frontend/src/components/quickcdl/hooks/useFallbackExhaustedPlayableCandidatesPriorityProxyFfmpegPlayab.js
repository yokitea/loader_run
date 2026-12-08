// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { findFactoryLutMatch } from '../lib/lut';

export default function useFallbackExhaustedPlayableCandidatesPriorityProxyFfmpegPlayab({ clip, destDir }) {
  const handleAutoProxyFallback = async () => {
    // Terminal gate: once auto-generation has failed for this clip, never auto-retry —
    // otherwise a broken RAW decoder (e.g. RED red_transcoder missing/unrunnable on
    // Linux) spins the <video> onError -> fallback -> transcode -> fail loop every ~2s
    // ("GUI keeps forcing proxy rendering"). Reset happens on clip change, and the user
    // can always retry deliberately via the ⚡ Generate Proxy button.
    if (isLiveMode || generatingProxyRef.current || proxyGenFailed) return;
    const masterSrc = resolveAbsPath(safeClip.ingested_path || safeClip.path);
    if (!masterSrc) {
      setPlaybackToast('❌ No playable source found. Open the full Transcode panel to build a proxy.');
      return;
    }
    generatingProxyRef.current = true;
    setPlaybackToast('⚙️ No playable proxy: generating H.264 proxy…');
    try {
      const res = await apiFetch('/api/transcode_single', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          src_file: masterSrc,
          dest_dir: destDir,
          lut: null,
          engine: 'ffmpeg',
          quality: 'h264_proxy',
          resolution: '720p',
          rename_proxy: false,
          burn_in_metadata: false,
          embed_sync_audio: true
        })
      });
      const data = await res.json();
      if (!res.ok || !data.job_id) {
        generatingProxyRef.current = false;
        setProxyGenFailed(true);
        setPlaybackToast(`❌ Proxy generation failed: ${data.detail || 'unknown error'}`);
        return;
      }
      const jobId = data.job_id;
      setTranscodingProxy(true);
      setTranscodeProgress({ pct: 5, desc: 'Generating H.264 proxy for playback...' });
      if (proxyPollIntervalRef.current) clearInterval(proxyPollIntervalRef.current);
      proxyPollIntervalRef.current = setInterval(async () => {
        try {
          const progRes = await apiFetch(`/api/status/${jobId}`);
          const prog = await progRes.json();
          if (prog.status === 'success' || prog.status === 'completed' || prog.progress >= 100) {
            stopProxyPoll();
            setTranscodingProxy(false);
            // The backend registers the finished proxy as the clip's proxy_path in
            // metadata.json and keeps that clip's own extension (.mov for most camera
            // proxies), so a derived ".mp4" path usually would not exist on disk.
            let genProxy = null;
            try {
              const metaRes = await apiFetch(`/api/metadata?dest_dir=${encodeURIComponent(destDir)}`);
              if (metaRes.ok) {
                const metaData = await metaRes.json();
                const updated = metaData.clips?.find(c => c.name === safeClip.name || c.id === safeClip.id || c.ingested_path === masterSrc);
                if (updated?.proxy_path) genProxy = updated.proxy_path;
              }
            } catch (metaErr) {
              console.warn('[AutoProxyFallback] Could not read metadata for the proxy path:', metaErr);
            }
            if (!genProxy) {
              // Last-ditch guess for projects with no readable metadata: mirror the backend's
              // LFS layout (ingested_raw → proxies). The h264_proxy profile always writes .mp4.
              genProxy = masterSrc.replace('ingested_raw', 'proxies').replace(/\.[^/.]+$/, '') + '.mp4';
            }
            generatingProxyRef.current = false;
            setProxyGenFailed(false);
            setProxyGenerated(genProxy);
            setMainCandidateIdx(0);
            setMainPlayableOverrideUrl(null);
            setPlaybackToast('✅ H.264 proxy ready');
            setTimeout(() => setPlaybackToast(null), 3500);
          } else if (prog.status === 'failed' || prog.status === 'error' || prog.status === 'cancelled') {
            stopProxyPoll();
            setTranscodingProxy(false);
            generatingProxyRef.current = false;
            setProxyGenFailed(true);
            setPlaybackToast(`❌ Proxy generation failed: ${prog.error || prog.description || prog.status}`);
          } else {
            setTranscodeProgress({
              pct: Math.max(5, Math.min(99, Math.round(prog.progress || 0))),
              desc: prog.description || 'Transcoding to H.264 web proxy...'
            });
          }
        } catch (e) {
          stopProxyPoll();
          setTranscodingProxy(false);
          generatingProxyRef.current = false;
          setProxyGenFailed(true);
          setPlaybackToast(`❌ Proxy generation error: ${e.message}`);
        }
      }, 1000);
    } catch (e) {
      generatingProxyRef.current = false;
      setTranscodingProxy(false);
      setProxyGenFailed(true);
      setPlaybackToast(`❌ Proxy generation error: ${e.message}`);
    }
  };

  const fetchLuts = async (showSpin = false) => {
    if (showSpin) setIsLutRefreshing(true);
    try {
      const r = await apiFetch('/api/luts');
      if (r.ok) {
        const d = await r.json();
        if (d.luts) {
          setAvailableLuts(d.luts);
          // If no custom LUT loaded yet and not saved in look, auto-apply matching IDT LUT (unless proxy already has baked LUT)
          const hasBakedProxy = Boolean(safeClip?.proxy_path && (safeClip?.lut1_name || safeClip?.has_baked_lut || safeClip?.proxy_lut));
          if (!hasBakedProxy && !customLutPathRef.current && !savedLookLoadedRef.current && !userExplicitlyUnloadedLutRef.current) {
            const curFmt = logFormatRef.current;
            const camStr = `${clip?.camera_brand || ''} ${clip?.camera_model || ''} ${clip?.camera || ''} ${clip?.log_profile || ''} ${clip?.card || ''} ${clip?.name || ''} ${clip?.original_path || ''}`.toUpperCase();
            if (curFmt) {
              const match = findFactoryLutMatch(curFmt, d.luts, camStr);
              if (match) {
                handleSelectLutPath(match.path);
              }
            }
          }
        }
        if (d.path) setLutLibraryDir(d.path);
      }
    } catch (err) {
      console.error("Failed to refresh LUTs in QuickCDLModal", err);
    } finally {
      if (showSpin) setTimeout(() => setIsLutRefreshing(false), 500);
    }
  };

  const handleOpenLutFolder = async () => {
    try {
      await apiFetch('/api/luts/open_folder', { method: "POST" });
      setTimeout(() => fetchLuts(true), 1500);
    } catch (err) {
      console.error("Failed to open LUT folder", err);
    }
  };

  return { fetchLuts, handleAutoProxyFallback, handleOpenLutFolder };
}
