// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import useRunEVAnalysis from './useRunEVAnalysis';

export default function useGradeExportActions({ clip, destDir, onLookSaved }) {
  const { handleBatchApply, handleCopyGrade, handleExportCDL, handleExportCube, handleExportSidecar,
    handlePasteGrade, handleSave, maxTrackDur, openExportModal, resetAllNeutral, runAnalysis } = useRunEVAnalysis(
    { clip, destDir, onLookSaved }
  );

  return { handleBatchApply, handleCopyGrade, handleExportCDL, handleExportCube, handleExportSidecar, handlePasteGrade, handleSave, maxTrackDur, openExportModal, resetAllNeutral, runAnalysis };
}
