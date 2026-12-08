// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import useGradeActions from './useGradeActions';
import { useEffect } from 'react';

export default function useMaxTrackDuration({ clip, destDir, onLookSaved }) {
  useEffect(() => {
    if (viewMode === 'false_color' && logFormat && !analysis && !analyzing) {
      runAnalysis(logFormat);
    }
  }, [viewMode, logFormat]);

  const { handleBatchApply, handleCopyGrade, handleExportCDL, handleExportCube, handleExportSidecar,
    handlePasteGrade, handleSave, openExportModal, resetAllNeutral } = useGradeActions(
    { clip, destDir, onLookSaved }
  );

  const maxTrackDur = (typeof duration === 'number' && isFinite(duration) && duration > 0) ? duration : (clipDuration || 100);

  return { handleBatchApply, handleCopyGrade, handleExportCDL, handleExportCube, handleExportSidecar, handlePasteGrade, handleSave, maxTrackDur, openExportModal, resetAllNeutral };
}
