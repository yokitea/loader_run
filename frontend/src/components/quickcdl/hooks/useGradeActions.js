// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { DEFAULT_CURVES } from '../lib/curves';

export default function useGradeActions({ clip, destDir, onLookSaved }) {
  const resetAllNeutral = () => {
    setExposure(0.0);
    setContrast(1.0);
    setPivot(0.18);
    setTemperature(0.0);
    setTint(0.0);
    setHighlights(0.0);
    setShadows(0.0);
    setSaturation(1.0);
    setSlope([1.0, 1.0, 1.0]);
    setOffset([0.0, 0.0, 0.0]);
    setPower([1.0, 1.0, 1.0]);
    setCurves(DEFAULT_CURVES);
    curvesRef.current = DEFAULT_CURVES;
    if (glContextRef.current) {
      uploadCurveTexture(glContextRef.current, DEFAULT_CURVES);
    }
    setBypass(false);
    setViewMode('log');
    handleUnloadCube();
    markDirty();

    // Instant zero-delay sync to DeckLink SDI output
    if (deckLinkActive) {
      const activeStill = (isRawOrLog ? (logStillPath || stillPath) : stillPath) || null;
      apiFetch('/api/decklink/update_grade', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          view_mode: 'log',
          bypass: false,
          zebra_mode: zebraMode,
          log_format: logFormat,
          exposure: 0.0,
          contrast: 1.0,
          pivot: 0.18,
          temperature: 0.0,
          tint: 0.0,
          highlights: 0.0,
          shadows: 0.0,
          cdl_slope: [1.0, 1.0, 1.0],
          cdl_offset: [0.0, 0.0, 0.0],
          cdl_power: [1.0, 1.0, 1.0],
          cdl_saturation: 1.0,
          curves: DEFAULT_CURVES,
          lut_path: "",
          lut_mix: 1.0,
          still_path: hasVideo ? null : activeStill,
          video_path: videoPath,
          refresh_frame: true,
          time: videoRef.current ? videoRef.current.currentTime : 0,
        })
      }).catch(() => {});
    }
  };

  const buildCDLPayload = () => ({
    dest_dir:        destDir,
    clip_id:         clipId,
    clip_name:       clip.name,
    exposure,
    contrast,
    pivot,
    temperature,
    tint,
    highlights,
    shadows,
    slope,
    offset,
    power,
    saturation,
    curves,
    log_format:      logFormat,
    custom_lut_name: customLutName,
    custom_lut_path: customLutPath,
    custom_lut_mix:  customLutMix,
    notes,
  });

  const handleSave = async () => {
    setSaving(true);
    setSaveResult(null);
    try {
      const res = await apiFetch('/api/color/cdl/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(buildCDLPayload())
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail);
      setSaveResult({ ok: true, msg: d.is_neutral ? 'Grade reset & removed from session looks' : 'Grade & CDL saved to session_looks.json' });
      setIsDirty(false);
      if (onLookSaved) onLookSaved(clipId, d.looks);
    } catch (err) {
      setSaveResult({ ok: false, msg: err.message });
    } finally {
      setSaving(false);
    }
  };

  const handleExportCDL = async (customName = null) => {
    setExporting('cdl');
    setExportResult(null);
    try {
      const payload = {
        ...buildCDLPayload(),
        custom_export_name: (typeof customName === 'string' && customName.trim()) ? customName.trim() : undefined
      };
      const res = await apiFetch('/api/color/cdl/export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || 'Export failed');
      const fileName = d.filename || (d.path ? d.path.split('/').pop() : 'grade.cdl');
      setExportResult({ ok: true, msg: `CDL XML Exported: ${fileName}` });
      setPlaybackToast(`✅ CDL Exported: ${fileName}`);
      setTimeout(() => setPlaybackToast(null), 5000);
      setLastExported('cdl');
      setTimeout(() => setLastExported(null), 3000);
    } catch (err) {
      setExportResult({ ok: false, msg: err.message });
      setPlaybackToast(`❌ Export failed: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 5000);
    } finally {
      setExporting(null);
      setExportModal(prev => ({ ...prev, open: false }));
    }
  };

  const handleExportCube = async (size = 33, customName = null) => {
    setExporting(`cube${size}`);
    setExportResult(null);
    try {
      const payload = {
        ...buildCDLPayload(),
        lut_size: size,
        custom_export_name: (typeof customName === 'string' && customName.trim()) ? customName.trim() : undefined
      };
      const res = await apiFetch('/api/color/lut/export_cube', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || 'Export failed');
      const targetName = d.filename || d.library_name || (d.path ? d.path.split('/').pop() : `LUT_${size}pt.cube`);
      setExportResult({ ok: true, msg: `3D LUT (${size}pt) Exported: ${targetName}` });
      setPlaybackToast(`✅ 3D LUT (${size}pt) Saved to ${targetName}!`);
      setTimeout(() => setPlaybackToast(null), 5000);
      setLastExported(`cube${size}`);
      setTimeout(() => setLastExported(null), 3000);
      try {
        const lutsRes = await apiFetch('/api/luts');
        const lutsData = await lutsRes.json();
        if (lutsData.luts) setAvailableLuts(lutsData.luts);
      } catch (e) {}
    } catch (err) {
      setExportResult({ ok: false, msg: err.message });
      setPlaybackToast(`❌ Export failed: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 5000);
    } finally {
      setExporting(null);
      setExportModal(prev => ({ ...prev, open: false }));
    }
  };

  const openExportModal = (type) => {
    const cleanNotes = notes ? notes.trim().replace(/[^a-zA-Z0-9_\-]/g, '_') : '';
    const safeClipName = (clip.name || clipId || 'Clip').replace(/\.[^/.]+$/, '').replace(/[^a-zA-Z0-9_\-]/g, '_');
    const initialName = cleanNotes ? `${safeClipName}_${cleanNotes}` : `${safeClipName}_Grade`;
    setExportModal({ open: true, type, initialName });
  };

  const handleExportSidecar = async () => {
    setExporting('sidecar');
    setExportResult(null);
    try {
      const res = await apiFetch('/api/color/braw/export_sidecar', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...buildCDLPayload(),
          ingested_path: resolveAbsPath(clip.ingested_path || clip.path) || '',
          iso: clip.iso || 800,
          kelvin: clip.kelvin || 5600
        })
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || 'Export failed');
      const fileName = d.path ? d.path.split('/').pop() : '.sidecar';
      setExportResult({ ok: true, msg: `BRAW .sidecar Exported: ${fileName}` });
      setPlaybackToast(`✅ BRAW .sidecar Exported: ${fileName}!`);
      setTimeout(() => setPlaybackToast(null), 5000);
      setLastExported('sidecar');
      setTimeout(() => setLastExported(null), 3000);
    } catch (err) {
      setExportResult({ ok: false, msg: err.message });
      setPlaybackToast(`❌ Export failed: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 5000);
    } finally {
      setExporting(null);
    }
  };

  // ─── Copy / Paste Grade & Batch Propagation ───
  const handleCopyGrade = () => {
    try {
      const gradeData = buildCDLPayload();
      localStorage.setItem('loaderflow_grade_clipboard', JSON.stringify(gradeData));
      setPlaybackToast('📋 Grade Copied! Press ⌘V / Ctrl+V to paste onto any clip.');
      setTimeout(() => setPlaybackToast(null), 4000);
    } catch (e) {
      setPlaybackToast(`❌ Copy error: ${e.message}`);
      setTimeout(() => setPlaybackToast(null), 4000);
    }
  };

  const handlePasteGrade = () => {
    try {
      const raw = localStorage.getItem('loaderflow_grade_clipboard');
      if (!raw) {
        setPlaybackToast('⚠️ Clipboard is empty! Copy a grade first (⌘C).');
        setTimeout(() => setPlaybackToast(null), 3000);
        return;
      }
      const g = JSON.parse(raw);
      if (g.exposure !== undefined) setExposure(g.exposure);
      if (g.contrast !== undefined) setContrast(g.contrast);
      if (g.pivot !== undefined) setPivot(g.pivot);
      if (g.temperature !== undefined) setTemperature(g.temperature);
      if (g.tint !== undefined) setTint(g.tint);
      if (g.highlights !== undefined) setHighlights(g.highlights);
      if (g.shadows !== undefined) setShadows(g.shadows);
      if (g.slope) setSlope(g.slope);
      if (g.offset) setOffset(g.offset);
      if (g.power) setPower(g.power);
      if (g.saturation !== undefined) setSaturation(g.saturation);
      if (g.curves) {
        setCurves(g.curves);
        curvesRef.current = g.curves;
        if (glContextRef.current) uploadCurveTexture(glContextRef.current, g.curves);
      }
      if (g.notes !== undefined) setNotes(g.notes);
      if (g.custom_lut_path) {
        handleSelectLutPath(g.custom_lut_path);
      } else if (g.custom_lut_path === null || g.custom_lut_name === null) {
        handleUnloadCube();
      }
      if (g.custom_lut_mix !== undefined) setCustomLutMix(g.custom_lut_mix);
      markDirty();
      setPlaybackToast('📥 Grade Pasted from Clipboard (⌘V)!');
      setTimeout(() => setPlaybackToast(null), 4000);
    } catch (err) {
      setPlaybackToast(`❌ Could not paste grade: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 4000);
    }
  };

  const handleBatchApply = async (targetType) => {
    try {
      setBatchApplying(targetType);
      const label = targetType === 'scene' ? `Scene ${clip.scene || '-'}` : (targetType === 'card' ? `Card ${clip.card || '-'}` : 'All Clips');
      setPlaybackToast(`⚡ Applying Look to entire ${label}...`);
      const payload = {
        ...buildCDLPayload(),
        target_type: targetType,
        scene: clip.scene || '',
        card: clip.card || '',
      };
      const res = await apiFetch('/api/color/batch_apply', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || 'Batch apply failed');
      setPlaybackToast(`🎉 Look Applied to ${d.applied_count} clips in ${label}!`);
      setTimeout(() => setPlaybackToast(null), 5000);
      if (onLookSaved) onLookSaved(clipId);
    } catch (err) {
      setPlaybackToast(`❌ Batch apply error: ${err.message}`);
      setTimeout(() => setPlaybackToast(null), 4000);
    } finally {
      setTimeout(() => setBatchApplying(null), 1200);
    }
  };

  return { handleBatchApply, handleCopyGrade, handleExportCDL, handleExportCube, handleExportSidecar, handlePasteGrade, handleSave, openExportModal, resetAllNeutral };
}
