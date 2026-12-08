// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { hideNativeViewport, isTauri, syncNativeViewportRect } from '../../../services/tauriBridge';
import FilePicker from '../../FilePicker';
import { useEffect } from 'react';

export default function useSpeedFlowNativeCAMetalLayerHardwareViewportSync() {
  useEffect(() => {
    if (!isTauri() || !isMac) return;

    if (!isNativeViewportActive) {
      hideNativeViewport();
      return;
    }

    const el = viewportContainerRef.current;
    if (!el) return;

    const updateRect = () => {
      if (!el) return;
      if (!isNativeViewportActiveRef.current) {
        hideNativeViewport();
        return;
      }
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        syncNativeViewportRect(rect);
      }
    };

    updateRect();
    const raf1 = requestAnimationFrame(updateRect);
    const t1 = setTimeout(updateRect, 80);
    const t2 = setTimeout(updateRect, 300);

    const ro = new ResizeObserver(() => {
      updateRect();
    });
    ro.observe(el);

    window.addEventListener('resize', updateRect);
    return () => {
      cancelAnimationFrame(raf1);
      clearTimeout(t1);
      clearTimeout(t2);
      ro.disconnect();
      window.removeEventListener('resize', updateRect);
      if (!isNativeViewportActiveRef.current) {
        hideNativeViewport();
      }
    };
  }, [isNativeViewportActive, splitScreenMode, isMac]);

  // Hide native Metal viewport when child modal dialogs (such as FilePicker) are open
  useEffect(() => {
    if (!isMac) return;
    if (filePickerOpen) {
      hideNativeViewport();
    } else if (isNativeViewportActiveRef.current && viewportContainerRef.current) {
      const rect = viewportContainerRef.current.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        syncNativeViewportRect(rect);
      }
    }
  }, [filePickerOpen, isMac]);
}
