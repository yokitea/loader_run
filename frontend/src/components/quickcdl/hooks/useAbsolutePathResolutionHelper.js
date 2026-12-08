// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch, resolvePlayableMedia, videoFileUrl } from '../../../services/tauriBridge';
import { formatTimecode, parseClipDuration, parseClipFps } from '../lib/timecode';
import { useCallback, useEffect, useMemo, useState } from 'react';

export default function useAbsolutePathResolutionHelper({ destDir }) {
  useEffect(() => {
    if (destDir) {
      apiFetch(`/api/color/looks?dest_dir=${encodeURIComponent(destDir)}`)
        .then(r => r.json())
        .then(d => {
          if (d.ok && d.looks) {
            setAllSessionLooks(d.looks);
          }
        })
        .catch(() => {});
    }
  }, [destDir]);

  // Multi-tier candidate resolution for Reference Clip playback in WebKit / AVPlayer
  const [refCandidateIdx, setRefCandidateIdx] = useState(0);

  const refVideoCandidates = useMemo(() => {
    if (!refClip) return [];
    const list = [];
    const seen = new Set();

    const pushCand = (rawPath, isWeb = false, label = '') => {
      if (!rawPath) return;
      const abs = resolveAbsPath(rawPath);
      if (!abs) return;
      const key = `${isWeb ? 'web:' : 'raw:'}${abs}`;
      if (seen.has(key)) return;
      seen.add(key);

      let url;
      if (isWeb) {
        url = `http://127.0.0.1:8000/api/file/web_video?path=${encodeURIComponent(abs)}`;
      } else {
        url = videoFileUrl(abs);
      }
      list.push({ path: abs, url, isWeb, label });
    };

    // Candidate 1: Standard proxy paths
    if (refClip.proxy_path_symlink) pushCand(refClip.proxy_path_symlink, false, 'Proxy Symlink');
    if (refClip.proxy_path) pushCand(refClip.proxy_path, false, 'Proxy Video');
    if (refClip.proxy_video_path) pushCand(refClip.proxy_video_path, false, 'Proxy Video Path');

    // Candidate 2: Ingested master file if browser-friendly video format (.mp4, .mov, .m4v, .webm)
    const master = refClip.ingested_path || refClip.path || '';
    if (master) {
      const lower = master.toLowerCase();
      if (['.mp4', '.m4v', '.mov', '.webm'].some(ext => lower.endsWith(ext))) {
        pushCand(master, false, 'Master Video');
      }
    }

    // Candidate 3: Backend web-compatible stream for proxy (fast on-the-fly H.264 MP4 if DNxHD/MXF)
    const primaryProxy = refClip.proxy_path || refClip.proxy_video_path || refClip.proxy_path_symlink;
    if (primaryProxy) {
      pushCand(primaryProxy, true, 'Web Proxy (H.264)');
    }

    // Candidate 4: Backend web-compatible stream for master if any
    if (master) {
      pushCand(master, true, 'Web Master (H.264)');
    }

    return list;
  }, [refClip, resolveAbsPath]);

  const [refPlayableOverrideUrl, setRefPlayableOverrideUrl] = useState(null);

  useEffect(() => {
    setRefCandidateIdx(0);
    setRefPlayableOverrideUrl(null);
    if (!refClip) return;
    const target = refClip.proxy_path || refClip.proxy_video_path || refClip.proxy_path_symlink || refClip.ingested_path;
    if (!target) return;
    const abs = resolveAbsPath(target);
    if (!abs) return;
    let cancelled = false;
    resolvePlayableMedia(abs, destDir).then(res => {
      if (cancelled) return;
      if (res.isFallback && res.url) {
        setRefPlayableOverrideUrl(res.url);
      }
    }).catch(() => {});
    return () => { cancelled = true; };
  }, [refClip?.id, refClip?.name, refClip?.proxy_path, resolveAbsPath, destDir]);

  const activeRefCandidate = refVideoCandidates[refCandidateIdx] || null;
  const refVideoPath = activeRefCandidate?.path || null;
  const refVideoUrl = refPlayableOverrideUrl || activeRefCandidate?.url || null;
  const refHasVideo = Boolean(refVideoUrl);
  const refVideoFallbackNotice = useMemo(() => {
    if (refPlayableOverrideUrl) return 'Using hardware-accelerated web video';
    if (!activeRefCandidate) return null;
    if (refCandidateIdx > 0 || activeRefCandidate.isWeb) {
      return `Using fallback source: ${activeRefCandidate.label || 'Web Compatible Video'}`;
    }
    return null;
  }, [refPlayableOverrideUrl, activeRefCandidate, refCandidateIdx]);

  const refClipFps = useMemo(() => parseClipFps(refClip || {}), [refClip]);
  const refClipDuration = useMemo(() => parseClipDuration(refClip || {}, refClipFps), [refClip, refClipFps]);
  const [refDuration, setRefDuration] = useState(refClipDuration || 0);
  const effectiveRefDuration = (refDuration && refDuration > 0) ? refDuration : (refClipDuration || 0);
  const [refCurrentTime, setRefCurrentTime] = useState(0);

  useEffect(() => {
    refDurationRef.current = refDuration;
  }, [refDuration]);

  useEffect(() => {
    if (refClipDuration && isFinite(refClipDuration) && refClipDuration > 0) {
      setRefDuration(refClipDuration);
      refDurationRef.current = refClipDuration;
    }
  }, [refClipDuration]);

  // Zero-lag 60fps direct DOM updater for reference clip scrubber & thumb
  const updateRefProgressBar = useCallback((time) => {
    const dur = (typeof refDurationRef.current === 'number' && isFinite(refDurationRef.current) && refDurationRef.current > 0)
      ? refDurationRef.current
      : ((refVideoRef.current && isFinite(refVideoRef.current.duration) && refVideoRef.current.duration > 0)
        ? refVideoRef.current.duration
        : (refClipDuration || 100));

    if (dur > 0) {
      const pct = Math.min(100, Math.max(0, (time / dur) * 100));
      if (refProgressBarFillRef.current) {
        refProgressBarFillRef.current.style.width = `${pct}%`;
      }
      if (refPlayheadThumbRef.current) {
        refPlayheadThumbRef.current.style.left = `${pct}%`;
      }
    }
  }, [refClipDuration]);

  // Safe reference target calculation with positive modulo wrap-around for seamless looping
  const getSafeRefTargetTime = useCallback((targetTime, dur, fps = 24) => {
    const effectiveDur = (dur && isFinite(dur) && dur > 0)
      ? dur
      : ((refDurationRef.current && isFinite(refDurationRef.current) && refDurationRef.current > 0)
        ? refDurationRef.current
        : ((refVideoRef.current && isFinite(refVideoRef.current.duration) && refVideoRef.current.duration > 0)
          ? refVideoRef.current.duration
          : 100));
    if (effectiveDur <= 0) return 0;
    const safeMax = Math.max(0, effectiveDur - (0.5 / (fps || 24)));
    // Mathematical positive modulo: seamlessly loops short reference clips & handles negative offsets
    const modTime = ((targetTime % effectiveDur) + effectiveDur) % effectiveDur;
    return Math.min(modTime, safeMax);
  }, []);

  // Synchronize Reference Clip playback with Primary Clip (handling loop wrap-around & offset)
  const syncRefPlayback = useCallback((primaryTime, forceSeek = false) => {
    if (!isRefSyncLockedRef.current || !splitScreenMode || !refClip) return;
    const refVid = refVideoRef.current;
    const refDur = (typeof refDurationRef.current === 'number' && isFinite(refDurationRef.current) && refDurationRef.current > 0)
      ? refDurationRef.current
      : (refDuration || 100);
    if (refDur <= 0) return;

    const fps = refClipFps || 24;
    const targetRefTime = getSafeRefTargetTime(primaryTime + refTimeOffsetRef.current, refDur, fps);

    // Update scrubber & timecode
    updateRefProgressBar(targetRefTime);
    if (refTimecodeDisplayRef.current) {
      refTimecodeDisplayRef.current.textContent = formatTimecode(targetRefTime, refClip?.start_tc, fps);
    }
    setRefCurrentTime(targetRefTime);

    if (!refVid) return;

    const curRefVidTime = (typeof refVid.currentTime === 'number' && isFinite(refVid.currentTime)) ? refVid.currentTime : 0;
    const diff = Math.abs(curRefVidTime - targetRefTime);

    if (forceSeek || diff > 0.08) {
      if (refVid.seeking || isRefSeekingRef.current) {
        pendingRefSeekTargetRef.current = targetRefTime;
      } else {
        isRefSeekingRef.current = true;
        try {
          refVid.currentTime = targetRefTime;
        } catch (_) {
          isRefSeekingRef.current = false;
        }
      }
    }

    if (renderRefWebGLRef.current) renderRefWebGLRef.current();
  }, [splitScreenMode, refClip, refDuration, refClipFps, getSafeRefTargetTime, updateRefProgressBar]);

  // Initialize reference clip playback state when refClip changes
  useEffect(() => {
    setIsRefPlaying(false);
    isRefPlayingRef.current = false;
    if (refVideoRef.current && !refVideoRef.current.paused) {
      try { refVideoRef.current.pause(); } catch (_) {}
    }

    setRefCandidateIdx(0);
    setRefTimeOffset(0);
    refTimeOffsetRef.current = 0;
    refSourceIsVideoRef.current = false;

    if (refClip) {
      const fps = refClipFps || 24;
      const computedDur = parseClipDuration(refClip, fps) || 0;
      setRefDuration(computedDur);
      refDurationRef.current = computedDur;

      isRefSeekingRef.current = false;
      pendingRefSeekTargetRef.current = null;
      lastUploadedRefTimeRef.current = -1;
      refHasTextureRef.current = false;
      refImageElementRef.current = null;

      const initialTime = 0;
      setRefCurrentTime(initialTime);
      updateRefProgressBar(initialTime);
      if (refTimecodeDisplayRef.current) {
        refTimecodeDisplayRef.current.textContent = formatTimecode(initialTime, refClip?.start_tc, fps);
      }

      if (refVideoRef.current && refVideoRef.current.readyState >= 1) {
        try { refVideoRef.current.currentTime = initialTime; } catch (_) {}
      }

      if (renderRefWebGLRef.current) renderRefWebGLRef.current();
    } else {
      setRefDuration(0);
      refDurationRef.current = 0;
      setRefCurrentTime(0);
      updateRefProgressBar(0);
      isRefSeekingRef.current = false;
      pendingRefSeekTargetRef.current = null;
      lastUploadedRefTimeRef.current = -1;
      refHasTextureRef.current = false;
      refImageElementRef.current = null;
    }
  }, [refClip, refClipFps, updateRefProgressBar]);

  return { effectiveRefDuration, getSafeRefTargetTime, refCandidateIdx, refClipFps, refCurrentTime, refDuration, refHasVideo, refVideoCandidates, refVideoFallbackNotice, refVideoUrl, setRefCandidateIdx, setRefCurrentTime, setRefDuration, syncRefPlayback, updateRefProgressBar };
}
