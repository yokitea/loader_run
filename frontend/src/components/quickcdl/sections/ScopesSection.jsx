// Extracted from QuickCDLModal.jsx (frontend split, phase 3).
import { VideoScopes } from '../widgets/VideoScopes';

export default function ScopesSection({ bypass, canvasRef, clip, deckLinkActive, getTestChartCanvas, hasVideo, ipCamImgRef, isLiveMode, isNativeActive, isPlaying, isScrubbingRef, loadedImageElement, offset, scopeTrigger, selectedInputDeviceId, temperature, testChartCanvasRef, updateScopesRef, videoRef, contrast, exposure, highlights, pivot, power, saturation, shadows, slope, tint }) {
  return (
              <VideoScopes
                renderSource={
                  (String(selectedInputDeviceId).startsWith('ip_camera_dahua')
                      ? (ipCamImgRef.current && ipCamImgRef.current.naturalWidth > 0 ? ipCamImgRef.current : (testChartCanvasRef.current || getTestChartCanvas()))
                      : (canvasRef.current || (hasVideo && videoRef.current && videoRef.current.readyState >= 2 ? videoRef.current : (isLiveMode ? (testChartCanvasRef.current || getTestChartCanvas()) : loadedImageElement))))
                }
                fallbackSource={
                  canvasRef.current || (String(selectedInputDeviceId).startsWith('ip_camera_dahua') ? (testChartCanvasRef.current || getTestChartCanvas()) : (isLiveMode ? (testChartCanvasRef.current || getTestChartCanvas()) : loadedImageElement))
                }
                canvasElement={canvasRef.current}
                videoElement={String(selectedInputDeviceId).startsWith('ip_camera_dahua') ? null : videoRef.current}
                useNativeEngine={isNativeActive}
                isDeckLinkActive={deckLinkActive}
                isLiveMode={isLiveMode}
                exposure={exposure}
                contrast={contrast}
                pivot={pivot}
                temperature={temperature}
                tint={tint}
                highlights={highlights}
                shadows={shadows}
                slope={slope}
                offset={offset}
                power={power}
                saturation={saturation}
                bypass={bypass}
                triggerKey={scopeTrigger}
                clip={clip}
                isPlaying={isPlaying || isLiveMode || Boolean(videoRef.current && !videoRef.current.paused)}
                updateScopesRef={updateScopesRef}
                isScrubbingRef={isScrubbingRef}
              />
  );
}
