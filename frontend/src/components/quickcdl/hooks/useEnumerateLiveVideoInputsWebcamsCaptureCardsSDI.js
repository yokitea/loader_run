// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch, decklinkListDevices } from '../../../services/tauriBridge';
import { useEffect } from 'react';

export default function useEnumerateLiveVideoInputsWebcamsCaptureCardsSDI({  }) {
  useEffect(() => {
    if (!isLiveMode) return;
    let isDisposed = false;

    const enumerateInputs = async () => {
      let allInputs = [];

      // 1. One-time AVFoundation device label unlock in WebKit
      if (typeof navigator !== 'undefined' && navigator.mediaDevices) {
        try {
          const initialDevs = await navigator.mediaDevices.enumerateDevices();
          const hasHiddenLabels = initialDevs.some(d => d.kind === 'videoinput' && !d.label);
          if (hasHiddenLabels && navigator.mediaDevices.getUserMedia) {
            try {
              const probeStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
              probeStream.getTracks().forEach(t => t.stop());
            } catch (err) {
              console.warn('[LiveFeed] Initial camera permission unlock:', err);
            }
          }
        } catch (e) {
          console.warn('[LiveFeed] Device label unlock check:', e);
        }
      }

      // 2. Discover AVFoundation video devices
      let videoDevs = [];
      if (typeof navigator !== 'undefined' && navigator.mediaDevices && navigator.mediaDevices.enumerateDevices) {
        try {
          const devices = await navigator.mediaDevices.enumerateDevices();
          videoDevs = devices.filter(d => d.kind === 'videoinput');
        } catch (e) {
          console.error('[LiveFeed] enumerateDevices error', e);
        }
      }

      // 3. Query native DeckLink hardware devices
      let dlDevices = [];
      try {
        const nativeDevs = await decklinkListDevices();
        if (Array.isArray(nativeDevs)) dlDevices = nativeDevs;
      } catch (e) {}

      if (dlDevices.length === 0) {
        try {
          const res = await apiFetch('/api/decklink/devices');
          const data = await res.json();
          if (data.ok && Array.isArray(data.devices)) dlDevices = data.devices;
        } catch (e) {}
      }

      // 4. Map DeckLink channels (0 to 7) to AVFoundation video inputs
      const matchedDeviceIds = new Set();
      if (dlDevices.length > 0) {
        dlDevices.filter(d => d.can_input !== false).forEach(d => {
          const channelNum = d.index + 1;
          const avMatch = videoDevs.find(vd =>
            vd.label && (
              vd.label.includes(`(${channelNum})`) ||
              vd.label.includes(`Quad ${channelNum}`) ||
              vd.label.toLowerCase().includes(d.name.toLowerCase())
            )
          );

          if (avMatch) {
            matchedDeviceIds.add(avMatch.deviceId);
            allInputs.push({
              deviceId: avMatch.deviceId,
              index: d.index,
              name: `🎬 ${d.name} (SDI In)`,
              is_decklink: true
            });
          } else {
            allInputs.push({
              deviceId: `decklink_${d.index}`,
              index: d.index,
              name: `🎬 ${d.name} (SDI In)`,
              is_decklink: true
            });
          }
        });
      }

      // 5. Add any remaining non-DeckLink webcams/virtual cameras
      videoDevs.forEach((d, idx) => {
        if (!matchedDeviceIds.has(d.deviceId)) {
          const isDeckLinkDev = d.label && d.label.toLowerCase().includes('decklink');
          if (isDeckLinkDev) {
            allInputs.push({
              deviceId: d.deviceId || `cam_${idx}`,
              name: `🎬 ${d.label} (SDI In)`,
              is_decklink: true
            });
          } else {
            allInputs.push({
              deviceId: d.deviceId || `cam_${idx}`,
              name: d.label ? `📷 ${d.label}` : `📷 Video Input ${idx + 1}`,
              is_webcam: true
            });
          }
        }
      });

      allInputs.push({
        deviceId: 'default_dummy',
        name: '📺 Cinema SMPTE Color Bars (Test Generator)',
        is_dummy: true
      });

      allInputs.push({
        deviceId: 'ip_camera_dahua_sub',
        name: '📹 Dahua CCTV (Low-Latency Sub Stream 704x576)',
        is_ip_camera: true,
        rtsp_url: 'rtsp://admin:Bond0707@192.168.1.108:554/cam/realmonitor?channel=1&subtype=1'
      });

      allInputs.push({
        deviceId: 'ip_camera_dahua_main',
        name: '📹 Dahua CCTV (HD Main Stream 1080p)',
        is_ip_camera: true,
        rtsp_url: 'rtsp://admin:Bond0707@192.168.1.108:554/cam/realmonitor?channel=1&subtype=0'
      });

      if (!isDisposed) {
        setInputDevices(allInputs);
        setSelectedInputDeviceId(prev => {
          const exists = allInputs.some(d => d.deviceId === prev);
          if (exists && prev) return prev;
          const firstDeckLink = allInputs.find(d => d.is_decklink);
          if (firstDeckLink) return firstDeckLink.deviceId;
          const firstRealWebcam = allInputs.find(d => d.is_webcam && !d.is_ip_camera && !d.is_dummy);
          if (firstRealWebcam) return firstRealWebcam.deviceId;
          return 'default_dummy';
        });
      }
    };

    enumerateInputs();

    return () => {
      isDisposed = true;
    };
  }, [isLiveMode]);
}
