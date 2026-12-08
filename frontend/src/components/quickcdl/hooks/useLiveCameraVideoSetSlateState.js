// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useState } from 'react';

export default function useLiveCameraVideoSetSlateState() {
  const [inputDevices, setInputDevices] = useState([]);
  const [selectedInputDeviceId, setSelectedInputDeviceId] = useState('');
  const [slateCam, setSlateCam] = useState(safeClip.camera_label || 'CAM A');
  const [slateScene, setSlateScene] = useState(safeClip.scene || '1');
  const [slateShot, setSlateShot] = useState(safeClip.shot || '1');
  const [slateTake, setSlateTake] = useState(safeClip.take || '1');
  const [slateNotes, setSlateNotes] = useState(safeClip.notes || '');
  const [sessionLooks, setSessionLooks] = useState([]);
  const [isGrabbingStill, setIsGrabbingStill] = useState(false);

  return { inputDevices, isGrabbingStill, selectedInputDeviceId, sessionLooks, setSelectedInputDeviceId, setSlateCam, setSlateScene, setSlateShot, setSlateTake, slateCam, slateScene, slateShot, slateTake };
}
