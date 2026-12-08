// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useEffect } from 'react';

export default function useAttachLiveCameraStreamVideoRef({  }) {
  useEffect(() => {
    if (!isLiveMode) return;
    let isDisposed = false;
    let stream = null;

    const startCamera = async () => {
      if (!selectedInputDeviceId || selectedInputDeviceId === 'default_dummy') {
        if (ipCamImgRef.current) {
          try { ipCamImgRef.current.src = ''; } catch (_) {}
        }
        liveStreamRef.current = null;
        if (videoRef.current) videoRef.current.srcObject = null;
        const tcCanvas = getTestChartCanvas();
        const gl = glContextRef.current;
        if (gl && tcCanvas && glTextureRef.current) {
          uploadSourceTexture(gl, tcCanvas);
        }
        if (renderWebGLRef.current) renderWebGLRef.current();
        setScopeTrigger(prev => prev + 1);
        return;
      }

      // Handle IP Camera / CCTV Stream (Low Latency Sub-Stream & HD Main Stream)
      if (String(selectedInputDeviceId).startsWith('ip_camera_dahua')) {
        const found = inputDevices.find(d => d.deviceId === selectedInputDeviceId);
        const rtspParam = found?.rtsp_url ? `&rtsp_url=${encodeURIComponent(found.rtsp_url)}` : '';
        liveStreamRef.current = null;
        if (videoRef.current) videoRef.current.srcObject = null;
        if (ipCamImgRef.current) {
          ipCamImgRef.current.src = `/api/decklink/live/ip_camera_mjpeg?t=${Date.now()}${rtspParam}`;
        }
        setIsPlaying(true);
        setDuration(0);
        return;
      }

      if (ipCamImgRef.current) {
        try { ipCamImgRef.current.src = ''; } catch (_) {}
      }

      let targetDeviceId = selectedInputDeviceId;

      // If user selected a synthetic decklink_X ID, map to the AVFoundation videoinput device
      if (String(selectedInputDeviceId).startsWith('decklink_')) {
        const dIdx = parseInt(selectedInputDeviceId.replace('decklink_', ''), 10);
        const channelNum = dIdx + 1;
        try {
          const devs = await navigator.mediaDevices.enumerateDevices();
          const vInputs = devs.filter(d => d.kind === 'videoinput');
          const match = vInputs.find(d => d.label && (d.label.includes(`(${channelNum})`) || d.label.includes(`Quad ${channelNum}`)));
          if (match && match.deviceId) {
            targetDeviceId = match.deviceId;
          }
        } catch (e) {}
      }

      if (typeof navigator === 'undefined' || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        console.warn('[LiveFeed] navigator.mediaDevices.getUserMedia not supported in this environment');
        const tcCanvas = getTestChartCanvas();
        const gl = glContextRef.current;
        if (gl && tcCanvas && glTextureRef.current) {
          uploadSourceTexture(gl, tcCanvas);
        }
        if (renderWebGLRef.current) renderWebGLRef.current();
        setScopeTrigger(prev => prev + 1);
        return;
      }

      try {
        const isRealDeviceId = targetDeviceId && !targetDeviceId.startsWith('cam_') && !targetDeviceId.startsWith('decklink_');
        console.log('[LiveFeed] Requesting camera stream for targetDeviceId:', targetDeviceId, 'isRealDeviceId:', isRealDeviceId);
        const constraints = {
          video: isRealDeviceId
            ? { deviceId: { ideal: targetDeviceId }, width: { ideal: 1920 }, height: { ideal: 1080 } }
            : { width: { ideal: 1920 }, height: { ideal: 1080 } },
          audio: false
        };

        try {
          stream = await navigator.mediaDevices.getUserMedia(constraints);
        } catch (e1) {
          console.warn('[LiveFeed] Specific constraint failed, falling back to generic video: true', e1);
          stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
        }

        if (isDisposed) {
          if (stream) stream.getTracks().forEach(t => t.stop());
          return;
        }
        liveStreamRef.current = stream;

        const vTracks = stream.getVideoTracks();
        console.log('[LiveFeed] Live stream acquired! Active tracks:', vTracks.map(t => ({ label: t.label, readyState: t.readyState })));

        // Monitor if WebKit unexpectedly kills the track (capture failure)
        vTracks.forEach(track => {
          track.onended = () => {
            console.warn('[LiveFeed] Track ended. readyState:', track.readyState);
          };
        });

        // With stream actively granted, refresh device labels so hardware names show up accurately in dropdown
        if (!isDisposed) {
          try {
            const devs = await navigator.mediaDevices.enumerateDevices();
            const vInputs = devs.filter(d => d.kind === 'videoinput');
            if (!isDisposed && vInputs.some(d => d.label)) {
              setInputDevices(prev => {
                return prev.map(item => {
                  const isDeckLink = item.is_decklink || (item.name && item.name.toLowerCase().includes('decklink'));
                  const match = vInputs.find(v => v.deviceId === item.deviceId) || vInputs[0];
                  if (match && match.label && (item.is_webcam || isDeckLink)) {
                    return {
                      ...item,
                      deviceId: match.deviceId || item.deviceId,
                      name: match.label.toLowerCase().includes('decklink')
                        ? `🎬 ${match.label} (SDI In)`
                        : `📷 ${match.label}`
                    };
                  }
                  return item;
                });
              });
            }
          } catch (errLabels) {}
        }

        if (isDisposed) return;

        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          videoRef.current.onloadedmetadata = async () => {
            console.log('[LiveFeed] Video metadata loaded! Size:', videoRef.current.videoWidth, 'x', videoRef.current.videoHeight);
            try { await videoRef.current.play(); } catch (e) {}
            if (renderWebGLRef.current) renderWebGLRef.current();
            setScopeTrigger(prev => prev + 1);
          };
          videoRef.current.oncanplay = () => {
            if (renderWebGLRef.current) renderWebGLRef.current();
          };
          videoRef.current.onplaying = () => {
            if (renderWebGLRef.current) renderWebGLRef.current();
          };
          try {
            await videoRef.current.play();
          } catch (e) {}
        }
        setIsPlaying(true);
        setDuration(0);
      } catch (err) {
        console.warn('[LiveFeed] Camera access error:', err);
        setPlaybackToast(`⚠️ Live Camera: ${err.message || 'Displaying Cinema Test Pattern'}`);
        const tcCanvas = getTestChartCanvas();
        const gl = glContextRef.current;
        if (gl && tcCanvas && glTextureRef.current) {
          uploadSourceTexture(gl, tcCanvas);
        }
        if (renderWebGLRef.current) renderWebGLRef.current();
        setScopeTrigger(prev => prev + 1);
      }
    };

    startCamera();

    return () => {
      isDisposed = true;
      // Only stop the stream captured in THIS effect closure.
      // Do NOT stop liveStreamRef.current — it may already point to a newer stream
      // opened by the next effect run (when selectedInputDeviceId changes).
      if (stream) {
        try { stream.getTracks().forEach(t => t.stop()); } catch (e) {}
      }
      if (videoRef.current && videoRef.current.srcObject === stream) {
        videoRef.current.srcObject = null;
      }
    };
  }, [isLiveMode, selectedInputDeviceId]);
}
