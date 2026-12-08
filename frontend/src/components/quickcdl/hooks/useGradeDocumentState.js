// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { formatDisplayFps, parseClipDuration, parseClipFps } from '../lib/timecode';
import { useCallback, useMemo, useRef, useState } from 'react';

export default function useGradeDocumentState() {
  const [analysis,     setAnalysis]     = useState(null);
  const [analyzing,    setAnalyzing]    = useState(false);
  const [analyzeError, setAnalyzeError] = useState(null);

  const [exporting,    setExporting]    = useState(null);
  const [exportResult, setExportResult] = useState(null);
  const [lastExported, setLastExported] = useState(null);
  const [saving,       setSaving]       = useState(false);
  const [saveResult,   setSaveResult]   = useState(null);

  const uniformsDirtyRef = useRef(true);
  const currentMediaTimeRef = useRef(0);

  const markDirty = useCallback(() => {
    setIsDirty(true);
    uniformsDirtyRef.current = true;
    setSaveResult(null);
    setExportResult(null);
  }, []);

  const clipFps = useMemo(() => parseClipFps(safeClip), [safeClip]);
  const displayFps = useMemo(() => formatDisplayFps(clipFps), [clipFps]);
  const clipDuration = useMemo(() => parseClipDuration(safeClip, clipFps), [safeClip, clipFps]);
  const clipMarkIn = safeClip?.mark_in !== undefined && safeClip?.mark_in !== null ? Number(safeClip.mark_in) : null;
  const clipMarkOut = safeClip?.mark_out !== undefined && safeClip?.mark_out !== null ? Number(safeClip.mark_out) : null;
  const initialPos = useMemo(() => (clipMarkIn !== null && clipMarkIn > 0 && isFinite(clipMarkIn)) ? clipMarkIn : 0, [clipMarkIn]);

  return { analysis, analyzeError, analyzing, clipDuration, clipFps, clipMarkIn, clipMarkOut, currentMediaTimeRef, displayFps, exportResult, exporting, lastExported, markDirty, saveResult, saving, setAnalysis, setAnalyzeError, uniformsDirtyRef };
}
