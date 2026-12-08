// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { DEFAULT_CURVES } from '../lib/curves';
import { useRef, useState } from 'react';

export default function useColorCurvesMasterRGBCurves() {
  const [curves, setCurves] = useState(DEFAULT_CURVES);
  const curvesRef = useRef(DEFAULT_CURVES);
  curvesRef.current = curves;
  const curveTexDataRef = useRef(new Uint8Array(256 * 4));
  const lastDeckLinkSyncTimeRef = useRef(0);
  const deckLinkSyncPendingTimerRef = useRef(null);

  return { curveTexDataRef, curves, curvesRef, deckLinkSyncPendingTimerRef, lastDeckLinkSyncTimeRef, setCurves };
}
