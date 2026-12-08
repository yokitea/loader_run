// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import useRunEVAnalysis2 from './useRunEVAnalysis2';

export default function useRunEVAnalysis3({ clip, destDir, onLookSaved }) {
  const { handleBatchApply, handleCopyGrade, handleExportCDL, handleExportCube, handleExportSidecar,
    handlePasteGrade, handleSave, maxTrackDur, openExportModal, resetAllNeutral, runAnalysis } = useRunEVAnalysis2(
    { clip, destDir, onLookSaved }
  );

  return { handleBatchApply, handleCopyGrade, handleExportCDL, handleExportCube, handleExportSidecar, handlePasteGrade, handleSave, maxTrackDur, openExportModal, resetAllNeutral, runAnalysis };
}
