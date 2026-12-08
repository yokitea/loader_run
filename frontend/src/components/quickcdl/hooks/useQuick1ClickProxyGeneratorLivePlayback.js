// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';

export default function useQuick1ClickProxyGeneratorLivePlayback({ clip, destDir }) {
  const handleQuickTranscode = async () => {
    const masterSrc = resolveAbsPath(clip.ingested_path || clip.path);
    if (!masterSrc) {
      setPlaybackToast('❌ Master RAW file path could not be resolved');
      return;
    }

    setTranscodingProxy(true);
    setTranscodeProgress({ pct: 5, desc: 'Initializing camera RAW transcode pipeline...' });
    setPlaybackToast(null);

    try {
      const res = await apiFetch('/api/transcode_single', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          src_file: masterSrc,
          dest_dir: destDir,
          quality: 'proxy',
          resolution: '1080p',
          embed_sync_audio: true
        })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Transcode failed to start');

      const jobId = data.job_id;
      if (proxyPollIntervalRef.current) clearInterval(proxyPollIntervalRef.current);
      proxyPollIntervalRef.current = setInterval(async () => {
        try {
          const progRes = await apiFetch(`/api/status/${jobId}`);
          const prog = await progRes.json();

          if (prog.status === 'success' || prog.status === 'completed' || prog.progress >= 100) {
            stopProxyPoll();
            setTranscodeProgress({ pct: 100, desc: 'Complete! Linking 60fps live player...' });

            // Authoritative proxy path: run_transcode_single registers the finished proxy in
            // metadata.json, so read it back instead of guessing a file name.
            const metaRes = await apiFetch(`/api/metadata?dest_dir=${encodeURIComponent(destDir)}`);
            const metaData = metaRes.ok ? await metaRes.json() : null;
            const updated = metaData?.clips?.find(c => c.name === clip.name || c.id === clip.id);
            if (updated?.proxy_path) {
              setProxyGenerated(updated.proxy_path);
            }

            if (proxyToastTimeoutRef.current) clearTimeout(proxyToastTimeoutRef.current);
            proxyToastTimeoutRef.current = setTimeout(() => {
              setTranscodingProxy(false);
              setPlaybackToast('✅ Live 60fps Playback Active! Hit Spacebar to Play.');
              proxyToastTimeoutRef.current = setTimeout(() => setPlaybackToast(null), 4000);
            }, 800);
          } else if (prog.status === 'failed' || prog.status === 'error' || prog.status === 'cancelled') {
            stopProxyPoll();
            setTranscodingProxy(false);
            setPlaybackToast(`❌ Transcode error: ${prog.error || prog.description || 'Failed'}`);
          } else {
            setTranscodeProgress({
              pct: Math.max(5, Math.min(99, Math.round(prog.progress || 0))),
              desc: prog.description || 'Decoding RAW bitstream to playback proxy...'
            });
          }
        } catch (e) {
          stopProxyPoll();
          setTranscodingProxy(false);
          // Surface the failure: a swallowed error here is what hid a dead status endpoint.
          setPlaybackToast(`❌ Proxy status check failed: ${e.message}`);
        }
      }, 500);
    } catch (err) {
      setTranscodingProxy(false);
      setPlaybackToast(`❌ ${err.message}`);
    }
  };

  return { handleQuickTranscode };
}
