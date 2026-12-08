// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { useCallback, useEffect } from 'react';

export default function useSessionLookBankManagementLoadRecallDelete({ destDir, onLookSaved }) {
  const fetchSessionBank = useCallback(async () => {
    if (!destDir) return;
    try {
      const res = await apiFetch(`/api/decklink/live/session_bank?project_path=${encodeURIComponent(destDir)}`);
      const data = await res.json();
      if (data.ok && Array.isArray(data.looks)) {
        setSessionLooks(data.looks);
      }
    } catch (e) {}
  }, [destDir]);

  useEffect(() => {
    fetchSessionBank();
  }, [fetchSessionBank]);

  const handleRecallLook = useCallback((look) => {
    if (!look) return;
    if (look.exposure !== undefined) setExposure(Number(look.exposure));
    if (look.contrast !== undefined) setContrast(Number(look.contrast));
    if (look.pivot !== undefined) setPivot(Number(look.pivot));
    if (look.temperature !== undefined) setTemperature(Number(look.temperature));
    if (look.tint !== undefined) setTint(Number(look.tint));
    if (look.highlights !== undefined) setHighlights(Number(look.highlights));
    if (look.shadows !== undefined) setShadows(Number(look.shadows));
    if (look.saturation !== undefined) setSaturation(Number(look.saturation));

    if (look.slope_r !== undefined || look.slope) {
      const r = look.slope_r !== undefined ? Number(look.slope_r) : (Array.isArray(look.slope) ? look.slope[0] : 1.0);
      const g = look.slope_g !== undefined ? Number(look.slope_g) : (Array.isArray(look.slope) ? look.slope[1] : 1.0);
      const b = look.slope_b !== undefined ? Number(look.slope_b) : (Array.isArray(look.slope) ? look.slope[2] : 1.0);
      setSlope([r, g, b]);
    }
    if (look.offset_r !== undefined || look.offset) {
      const r = look.offset_r !== undefined ? Number(look.offset_r) : (Array.isArray(look.offset) ? look.offset[0] : 0.0);
      const g = look.offset_g !== undefined ? Number(look.offset_g) : (Array.isArray(look.offset) ? look.offset[1] : 0.0);
      const b = look.offset_b !== undefined ? Number(look.offset_b) : (Array.isArray(look.offset) ? look.offset[2] : 0.0);
      setOffset([r, g, b]);
    }
    if (look.power_r !== undefined || look.power) {
      const r = look.power_r !== undefined ? Number(look.power_r) : (Array.isArray(look.power) ? look.power[0] : 1.0);
      const g = look.power_g !== undefined ? Number(look.power_g) : (Array.isArray(look.power) ? look.power[1] : 1.0);
      const b = look.power_b !== undefined ? Number(look.power_b) : (Array.isArray(look.power) ? look.power[2] : 1.0);
      setPower([r, g, b]);
    }

    if (look.lut_path) {
      handleSelectLutPath(look.lut_path);
      if (look.lut_mix !== undefined) setCustomLutMix(Number(look.lut_mix));
    } else {
      handleUnloadCube();
    }

    if (look.log_format) setLogFormat(look.log_format);
    setBypass(false);
    markDirty();
    setPlaybackToast(`🔄 Recalled Look: SC ${look.scene || '-'} / SH ${look.shot || '-'} / TK ${look.take || '-'}`);
    setTimeout(() => setPlaybackToast(null), 3500);
  }, [handleSelectLutPath, handleUnloadCube, markDirty]);

  const handleDeleteLook = useCallback(async (lookId) => {
    if (!destDir || !lookId) return;
    try {
      await apiFetch(`/api/decklink/live/session_bank/${encodeURIComponent(lookId)}?project_path=${encodeURIComponent(destDir)}`, {
        method: 'DELETE'
      });
      fetchSessionBank();
    } catch (e) {}
  }, [destDir, fetchSessionBank]);

  const handleGrabLiveLook = useCallback(async () => {
    setIsGrabbingStill(true);
    try {
      const canvas = canvasRef.current;
      if (!canvas) throw new Error('Canvas not ready');
      const imageBase64 = canvas.toDataURL('image/jpeg', 0.95);

      const res = await apiFetch('/api/decklink/live/grab_still', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_path: destDir,
          scene: slateScene || '1',
          shot: slateShot || '1',
          take: slateTake || '1',
          camera_label: slateCam || 'CAM_A',
          notes: slateNotes || '',
          exposure,
          contrast,
          pivot,
          temperature,
          tint,
          highlights,
          shadows,
          slope_r: slope[0],
          slope_g: slope[1],
          slope_b: slope[2],
          offset_r: offset[0],
          offset_g: offset[1],
          offset_b: offset[2],
          power_r: power[0],
          power_g: power[1],
          power_b: power[2],
          saturation,
          lut_name: customLutName || (customLutPath ? customLutPath.split(/[\\/]/).pop() : null),
          lut_path: customLutPath || null,
          lut_mix: customLutMix,
          log_format: logFormat || 'sony_slog3',
          image_base64: imageBase64
        })
      });
      const data = await res.json();
      if (data.ok) {
        setPlaybackToast(`📸 Look Saved! SC ${slateScene} / SH ${slateShot} (CDL & Still staged)`);
        setTimeout(() => setPlaybackToast(null), 4000);
        fetchSessionBank();
        if (onLookSaved) onLookSaved('live_feed', data.session_bank);
        // Auto-increment take number
        const currentTk = parseInt(slateTake, 10);
        if (!isNaN(currentTk)) {
          setSlateTake(String(currentTk + 1));
        }
      } else {
        setPlaybackToast(`⚠️ Failed to save look: ${data.error || 'Unknown error'}`);
        setTimeout(() => setPlaybackToast(null), 4000);
      }
    } catch (err) {
      setPlaybackToast(`⚠️ Capture error: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 4000);
    } finally {
      setIsGrabbingStill(false);
    }
  }, [destDir, slateScene, slateShot, slateTake, slateCam, slateNotes, exposure, contrast, pivot, temperature, tint, highlights, shadows, slope, offset, power, saturation, customLutName, customLutPath, customLutMix, logFormat, fetchSessionBank, onLookSaved]);

  return { handleDeleteLook, handleGrabLiveLook, handleRecallLook };
}
