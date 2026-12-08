// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { findFactoryLutMatch } from '../lib/lut';
import { getBestDeckLinkMode } from '../lib/media';
import { parseClipFps } from '../lib/timecode';
import { useEffect } from 'react';

export default function useModalLifecycleCleanlyReleaseSDIPortBackgroundStreamsModalUnm({ clip, destDir }) {
  useEffect(() => {
    return () => {
      apiFetch('/api/decklink/stop', { method: 'POST' }).catch(() => {});
    };
  }, []);

  useEffect(() => {
    userExplicitlyUnloadedLutRef.current = false;
    // 1. First priority: restore saved CDL / Look from clip if available in metadata
    let hasCustomLut = false;
    const savedLook = clip?.cdl || {};
    if (savedLook.slope) setSlope(savedLook.slope);
    if (savedLook.offset) setOffset(savedLook.offset);
    if (savedLook.power) setPower(savedLook.power);
    if (savedLook.saturation !== undefined) setSaturation(savedLook.saturation);
    if (savedLook.exposure !== undefined) setExposure(savedLook.exposure);
    if (savedLook.contrast !== undefined) setContrast(savedLook.contrast);
    if (savedLook.pivot !== undefined) setPivot(savedLook.pivot);
    if (savedLook.temperature !== undefined) setTemperature(savedLook.temperature);
    if (savedLook.tint !== undefined) setTint(savedLook.tint);
    if (savedLook.highlights !== undefined) setHighlights(savedLook.highlights);
    if (savedLook.shadows !== undefined) setShadows(savedLook.shadows);
    if (savedLook.curves) {
      setCurves(savedLook.curves);
      curvesRef.current = savedLook.curves;
      if (glContextRef.current) {
        uploadCurveTexture(glContextRef.current, savedLook.curves);
      }
    }
    if (savedLook.notes) setNotes(savedLook.notes);
    if (savedLook.custom_lut_path) {
      hasCustomLut = true;
      savedLookLoadedRef.current = true;
      handleSelectLutPath(savedLook.custom_lut_path);
    } else {
      savedLookLoadedRef.current = false;
    }
    if (savedLook.custom_lut_mix !== undefined) {
      setCustomLutMix(savedLook.custom_lut_mix);
    }

    // 2. Camera log format auto-detection
    const fileName = (clip?.ingested_path || clip?.original_path || clip?.name || '').toLowerCase();
    const clipBaseName = (clip?.name || fileName.split('/').pop() || '').toUpperCase();
    const ext = fileName.split('.').pop();
    const camStr = `${clip?.camera_brand || ''} ${clip?.camera_model || ''} ${clip?.camera || ''} ${clip?.log_profile || ''} ${clip?.card || ''} ${clip?.name || ''} ${clip?.original_path || ''} ${clip?.ingested_path || ''} ${clip?.lut1_name || ''} ${clip?.lut2_name || ''} ${savedLook.custom_lut_name || ''} ${savedLook.custom_lut_path || ''}`.toUpperCase();

    let detected = savedLook.log_format || '';
    if (!detected) {
      if (ext === 'r3d' || camStr.includes('RED') || camStr.includes('KOMODO') || camStr.includes('RAPTOR') || camStr.includes('LOG3G10')) detected = 'red_log3g10';
      else if (ext === 'braw' || camStr.includes('BLACKMAGIC') || camStr.includes('BMD') || camStr.includes('BRAW') || camStr.includes('URSA') || camStr.includes('BMPCC') || camStr.includes('POCKET') || camStr.includes('FILMLOG') || camStr.includes('BMDFILM')) detected = 'bmd_gen5';
      else if (['ari', 'arx'].includes(ext) || camStr.includes('ALEXA 35') || camStr.includes('LOGC4')) detected = 'arri_logc4';
      else if (camStr.includes('ALEXA') || camStr.includes('ARRI') || camStr.includes('LOGC3') || camStr.includes('LOGC')) detected = 'arri_logc3';
      else if (
        camStr.includes('SONY') || camStr.includes('FX3') || camStr.includes('FX6') || camStr.includes('FX9') ||
        camStr.includes('FX30') || camStr.includes('A7S') || camStr.includes('VENICE') || camStr.includes('BURANO') ||
        camStr.includes('SLOG') || camStr.includes('S-LOG') || camStr.includes('XAVC') ||
        /^C\d{4,}\.(MP4|MXF)$/i.test(clipBaseName) || /^[A-Z]\d{3}C\d{3}_/i.test(clipBaseName) ||
        /(?:m4root|xdroot|xavc|ilme|ilce)/i.test(fileName)
      ) detected = 'sony_slog3';
      else if (camStr.includes('CANON') || camStr.includes('C300') || camStr.includes('C70') || camStr.includes('C500') || camStr.includes('R5C') || camStr.includes('CLOG') || camStr.includes('C-LOG')) detected = 'canon_clog3';
      else if (camStr.includes('DJI') || camStr.includes('RONIN') || camStr.includes('INSPIRE') || camStr.includes('MAVIC') || camStr.includes('OSMO') || camStr.includes('DLOG') || camStr.includes('D-LOG')) detected = (camStr.includes('D-LOG M') || camStr.includes('DLOG M') || camStr.includes('DLOGM') || camStr.includes('ACTION') || camStr.includes('POCKET') || camStr.includes('AIR')) ? 'dji_dlog_m' : 'dji_dlog';
      else if (camStr.includes('PANASONIC') || camStr.includes('LUMIX') || camStr.includes('GH6') || camStr.includes('GH7') || camStr.includes('S5') || camStr.includes('S1H') || camStr.includes('VLOG') || camStr.includes('V-LOG')) detected = 'panasonic_vlog';
      else if (camStr.includes('FUJI') || camStr.includes('X-T') || camStr.includes('X-H') || camStr.includes('GFX') || camStr.includes('FLOG') || camStr.includes('F-LOG')) detected = 'fuji_flog';
    }

    if (detected) {
      setLogFormat(detected);
      setLogFormatDetected(true);
    } else {
      setLogFormat('');
      setLogFormatDetected(false);
      // Fallback: Query backend /api/color/detect_format asynchronously
      const filePath = clip?.ingested_path || clip?.original_path || clip?.path || '';
      if (filePath || clip?.name) {
        apiFetch('/api/color/detect_format', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            file_path: filePath,
            clip_name: clip?.name || '',
            dest_dir: destDir || '',
            clip_id: clipId || ''
          })
        })
        .then(r => r.json())
        .then(data => {
          if (data.ok && data.log_format) {
            setLogFormat(data.log_format);
            setLogFormatDetected(true);
            if (viewMode === 'false_color') {
              runAnalysis(data.log_format);
            }
          }
        })
        .catch(() => {});
      }
    }

    // Auto-bind factory Rec.709 IDT LUT ONLY if:
    // 1. Clip does NOT already have a proxy (all proxies in LoaderFlow are already developed to Rec.709 baseline)
    // 2. No saved custom look exists and user hasn't explicitly unloaded
    const curLuts = availableLutsRef.current || availableLuts;
    const isAlreadyRec709 = Boolean(safeClip?.proxy_path || safeClip?.proxy_video_path || safeClip?.lut1_name || safeClip?.has_baked_lut || safeClip?.proxy_lut);
    if (!isAlreadyRec709 && !hasCustomLut && !userExplicitlyUnloadedLutRef.current && detected && curLuts && curLuts.length > 0) {
      const match = findFactoryLutMatch(detected, curLuts, camStr);
      if (match) {
        handleSelectLutPath(match.path);
      }
    }

    const detectedFps = parseClipFps(clip);
    if (detectedFps) {
      setSelectedDeckLinkMode(getBestDeckLinkMode(detectedFps));
    }

    // 3. Restore session looks from destDir (if user has active session grades)
    if (destDir) {
      apiFetch(`/api/color/looks?dest_dir=${encodeURIComponent(destDir)}`)
        .then(r => r.json())
        .then(d => {
          const look = d.looks?.[clipId] || d.looks?.[clip?.name] || d.looks?.[clip?.name?.replace(/\.[^/.]+$/, '')];
          if (look) {
            if (look.slope) setSlope(look.slope);
            if (look.offset) setOffset(look.offset);
            if (look.power) setPower(look.power);
            if (look.saturation !== undefined) setSaturation(look.saturation);
            if (look.exposure !== undefined) setExposure(look.exposure);
            if (look.contrast !== undefined) setContrast(look.contrast);
            if (look.pivot !== undefined) setPivot(look.pivot);
            if (look.temperature !== undefined) setTemperature(look.temperature);
            if (look.tint !== undefined) setTint(look.tint);
            if (look.highlights !== undefined) setHighlights(look.highlights);
            if (look.shadows !== undefined) setShadows(look.shadows);
            if (look.notes) setNotes(look.notes);
            if (look.log_format) setLogFormat(look.log_format);
            if (look.custom_lut_path) {
              savedLookLoadedRef.current = true;
              handleSelectLutPath(look.custom_lut_path);
            }
            if (look.custom_lut_mix !== undefined) {
              setCustomLutMix(look.custom_lut_mix);
            }
          }
        })
        .catch(() => {});
    }
  }, [clipId, destDir]);
}
