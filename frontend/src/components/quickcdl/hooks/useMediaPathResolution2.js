// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { videoFileUrl } from '../../../services/tauriBridge';
import useMediaPathResolution from './useMediaPathResolution';
import { isHighResMaster } from '../lib/media';
import { useCallback, useMemo, useState } from 'react';

export default function useMediaPathResolution2({ destDir }) {
  const [mainCandidateIdx, setMainCandidateIdx] = useState(0);
  const [mainPlayableOverrideUrl, setMainPlayableOverrideUrl] = useState(null);

  const getVideoPath = useCallback(() => {
    if (isLiveMode) return null;
    if (proxyGenerated) return resolveAbsPath(proxyGenerated);
    if (safeClip.proxy_path_symlink) return resolveAbsPath(safeClip.proxy_path_symlink);
    if (safeClip.proxy_path) return resolveAbsPath(safeClip.proxy_path);
    const master = safeClip.ingested_path || safeClip.path || '';
    const absMaster = resolveAbsPath(master);
    if (absMaster && ['.mov', '.mp4', '.m4v', '.mxf', '.mkv', '.avi', '.ts', '.webm'].some(e => absMaster.toLowerCase().endsWith(e))) {
      return absMaster;
    }
    return null;
  }, [proxyGenerated, safeClip, resolveAbsPath, isLiveMode]);

  const mainVideoCandidates = useMemo(() => {
    if (isLiveMode || !safeClip) return [];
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
        const destParam = destDir ? `&dest_dir=${encodeURIComponent(destDir)}` : '';
        url = `http://127.0.0.1:8000/api/file/web_video?path=${encodeURIComponent(abs)}${destParam}`;
      } else {
        url = videoFileUrl(abs, '', destDir);
      }
      list.push({ path: abs, url, isWeb, label });
    };

    const primaryProxy = proxyGenerated || safeClip.proxy_path || safeClip.proxy_video_path || safeClip.proxy_path_symlink;

    // On Windows/Linux, Chromium cannot decode ProRes/DNxHD .mov files natively.
    // Prioritize the ultrafast H.264 Web Proxy candidate so playback works out-of-the-box!
    if (!isMac && primaryProxy && (primaryProxy.toLowerCase().endsWith('.mov') || primaryProxy.toLowerCase().endsWith('.mxf'))) {
      pushCand(primaryProxy, true, 'Web Proxy (H.264)');
    }

    if (proxyGenerated) pushCand(proxyGenerated, false, 'Generated Proxy');
    if (safeClip.proxy_path_symlink) pushCand(safeClip.proxy_path_symlink, false, 'Proxy Symlink');
    if (safeClip.proxy_path) pushCand(safeClip.proxy_path, false, 'Proxy Video');
    if (safeClip.proxy_video_path) pushCand(safeClip.proxy_video_path, false, 'Proxy Video Path');

    const master = safeClip.ingested_path || safeClip.path || '';
    if (master) {
      const lower = master.toLowerCase();
      // Only push master if it is a standard natively-decodable web container
      if (['.mp4', '.m4v', '.mov', '.webm'].some(ext => lower.endsWith(ext))) {
        // On Windows/Linux a high-res master loads *without* error (no onError) but only runs
        // at 1–2 fps, so it used to win this race silently and hide a broken proxy. Keeping it
        // out of the list lets the video's onError chain reach handleAutoProxyFallback(), which
        // builds a real 720p H.264 proxy. The RAW only comes back once generation has failed.
        // macOS decodes 4K/ProRes natively (AVFoundation HW), so it keeps the previous order.
        if (isMac) {
          pushCand(master, false, 'Master Video');
          pushCand(master, true, 'Web Master (H.264)');
        } else if (!isHighResMaster(safeClip) || proxyGenFailed) {
          pushCand(master, true, 'Web Master (H.264)');
          pushCand(master, false, 'Master Video');
        }
      }
    }

    if (primaryProxy) {
      pushCand(primaryProxy, true, 'Web Proxy (H.264)');
    }
    return list;
  }, [proxyGenerated, safeClip, resolveAbsPath, isLiveMode, isMac, destDir, proxyGenFailed]);

  // Reset candidate index strictly when clip identity changes
  const { activeMainCandidate, clipId, hasVideo, isBraw, isRawOrLog, logStillPath, preparingProxyToastRef,
    stillPath, videoPath, videoUrl } = useMediaPathResolution(
    { destDir }
  );

  return { activeMainCandidate, hasVideo, isBraw, isRawOrLog, logStillPath, mainCandidateIdx, mainVideoCandidates, preparingProxyToastRef, setMainCandidateIdx, stillPath, videoPath, videoUrl };
}
