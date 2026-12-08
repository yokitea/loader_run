// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import useMaxTrackDuration from './useMaxTrackDuration';
import { useCallback } from 'react';

export default function useRunEVAnalysis({ clip, destDir, onLookSaved }) {
  const runAnalysis = useCallback(async (forcedLogFormat) => {
    const srcStill = logStillPath || stillPath;
    let targetFormat = forcedLogFormat || logFormat;

    // If format is missing, try auto-detecting via backend first
    if (!targetFormat) {
      setAnalyzing(true);
      try {
        const filePath = clip?.ingested_path || clip?.original_path || clip?.path || '';
        const res = await apiFetch('/api/color/detect_format', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            file_path: filePath,
            clip_name: clip?.name || '',
            dest_dir: destDir || '',
            clip_id: clipId || ''
          })
        });
        const data = await res.json();
        if (data.ok && data.log_format) {
          targetFormat = data.log_format;
          setLogFormat(targetFormat);
          setLogFormatDetected(true);
        }
      } catch (_) {}
    }

    if (!srcStill || !targetFormat) {
      setAnalyzeError(!targetFormat ? 'Please select a Camera Log format.' : 'No still image available for analysis.');
      setAnalyzing(false);
      return;
    }
    setAnalyzing(true);
    setAnalyzeError(null);
    try {
      const res = await apiFetch('/api/color/analyze_still', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ still_path: srcStill, log_format: targetFormat, sample_step: 4 })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Analysis failed');
      setAnalysis(data.analysis);
    } catch (err) {
      setAnalyzeError(err.message);
    } finally {
      setAnalyzing(false);
    }
  }, [logFormat, clip, logStillPath, stillPath, destDir, clipId]);

  const { handleBatchApply, handleCopyGrade, handleExportCDL, handleExportCube, handleExportSidecar,
    handlePasteGrade, handleSave, maxTrackDur, openExportModal, resetAllNeutral } = useMaxTrackDuration(
    { clip, destDir, onLookSaved }
  );

  return { handleBatchApply, handleCopyGrade, handleExportCDL, handleExportCube, handleExportSidecar, handlePasteGrade, handleSave, maxTrackDur, openExportModal, resetAllNeutral, runAnalysis };
}
