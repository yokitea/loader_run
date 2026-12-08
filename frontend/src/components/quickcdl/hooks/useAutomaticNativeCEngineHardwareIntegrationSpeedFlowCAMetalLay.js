// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useDeckLinkCanvasStream } from '../../../hooks/useDeckLinkCanvasStream';
import { isTauri } from '../../../services/tauriBridge';
import { useRef, useState } from 'react';

export default function useAutomaticNativeCEngineHardwareIntegrationSpeedFlowCAMetalLay() {
  const isMac = typeof navigator !== 'undefined' && (navigator.platform?.toUpperCase().includes('MAC') || navigator.userAgent?.includes('Mac'));
  const isLinux = typeof navigator !== 'undefined' && (navigator.platform?.toUpperCase().includes('LINUX') || navigator.userAgent?.includes('Linux'));
  const [nativeEngineRunning, setNativeEngineRunning] = useState(false);
  // Native CAMetalLayer hardware viewport overlay is macOS-exclusive
  // isNativeActive: true when the C++ DeckLink engine (port 8765) is driving playback.
  // This works on BOTH macOS (Tauri + IOSurface) and Linux (pywebview + DeckLink Quad).
  // isTauri() is NOT required here — the engine communicates via plain WebSocket/HTTP
  // which works identically in pywebview. Removing the isTauri() gate enables the
  // Linux DeckLink path and eliminates HTML5 video as the primary decoder.
  const isDeckLinkNativeMode = Boolean(deckLinkActive && deckLinkMode === 'ffmpeg_native');
  const isNativeActive = Boolean(nativeEngineRunning || isDeckLinkNativeMode);
  // isNativeViewportActive: ONLY macOS — native Metal viewport overlay via IOSurface/CAMetalLayer.
  // Linux uses WebGL canvas directly (no native overlay needed).
  const isNativeViewportActive = Boolean(isMac && isTauri() && (nativeEngineRunning || isDeckLinkNativeMode));
  const nativeStream = useDeckLinkCanvasStream(null, isNativeActive);
  const nativeCurrentTimeRef = useRef(initialPos);
  const isNativeActiveRef = useRef(isNativeActive);
  isNativeActiveRef.current = isNativeActive;
  const isNativeViewportActiveRef = useRef(isNativeViewportActive);
  isNativeViewportActiveRef.current = isNativeViewportActive;
  const nativeStreamRef = useRef(nativeStream);
  nativeStreamRef.current = nativeStream;

  return { isLinux, isMac, isNativeActive, isNativeActiveRef, isNativeViewportActive, isNativeViewportActiveRef, nativeCurrentTimeRef, nativeEngineRunning, nativeStreamRef };
}
