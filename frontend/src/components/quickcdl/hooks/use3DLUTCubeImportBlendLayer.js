// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useEffect, useRef, useState } from 'react';

export default function use3DLUTCubeImportBlendLayer() {
  const [availableLuts, setAvailableLuts] = useState([]);
  const [lutLibraryDir, setLutLibraryDir] = useState('');
  const [isLutRefreshing, setIsLutRefreshing] = useState(false);
  const [customLutMode, setCustomLutMode] = useState('none'); // 'none' | 'selected' | 'custom'
  const [customLutName, setCustomLutName] = useState(null);
  const [customLutPath, setCustomLutPath] = useState(null);
  const [customLutSize, setCustomLutSize] = useState(0);
  const [customLutMix,  setCustomLutMix]  = useState(1.0);
  const [customLutEnabled, setCustomLutEnabled] = useState(false);
  const [filePickerOpen, setFilePickerOpen] = useState(false);
  const customLutPathRef = useRef(customLutPath);
  useEffect(() => { customLutPathRef.current = customLutPath; }, [customLutPath]);
  const availableLutsRef = useRef(availableLuts);
  useEffect(() => { availableLutsRef.current = availableLuts; }, [availableLuts]);
  const logFormatRef = useRef(logFormat);
  useEffect(() => { logFormatRef.current = logFormat; }, [logFormat]);
  const savedLookLoadedRef = useRef(false);
  const userExplicitlyUnloadedLutRef = useRef(false);

  return { availableLuts, customLutEnabled, customLutMix, customLutName, customLutPath, customLutSize, filePickerOpen, isLutRefreshing, lutLibraryDir, setCustomLutEnabled, setCustomLutMix, setCustomLutMode, setCustomLutName, setCustomLutPath, setCustomLutSize, setFilePickerOpen, userExplicitlyUnloadedLutRef };
}
