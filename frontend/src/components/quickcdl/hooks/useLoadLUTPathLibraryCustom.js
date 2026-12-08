// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { parseCubeFile } from '../lib/media';
import { useCallback } from 'react';

export default function useLoadLUTPathLibraryCustom() {
  const handleSelectLutPath = useCallback(async (lutPath) => {
    if (!lutPath) {
      handleUnloadCube();
      return;
    }
    userExplicitlyUnloadedLutRef.current = false;
    try {
      const res = await apiFetch(`/api/file?path=${encodeURIComponent(lutPath)}`);
      if (!res.ok) throw new Error(`Could not read LUT file: ${res.statusText}`);
      const text = await res.text();
      const parsed = parseCubeFile(text, lutPath);
      const gl = glContextRef.current;
      if (gl) {
        uploadLutTexture(gl, parsed);
      }
      cachedLutDataRef.current = parsed;
      const baseName = lutPath.replace(/\\/g, '/').split('/').pop();
      setCustomLutName(baseName);
      setCustomLutPath(lutPath);
      setCustomLutSize(parsed.size);
      setCustomLutEnabled(true);
      setCustomLutMode('selected');
      markDirty();
      setScopeTrigger(prev => prev + 1);
    } catch (err) {
      setPlaybackToast(`❌ Error loading LUT: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 4000);
    }
  }, [handleUnloadCube, markDirty, uploadLutTexture]);

  return { handleSelectLutPath };
}
