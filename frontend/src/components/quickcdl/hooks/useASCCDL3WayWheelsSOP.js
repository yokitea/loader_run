// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useState } from 'react';

export default function useASCCDL3WayWheelsSOP() {
  const [slope,  setSlope]  = useState([1.0, 1.0, 1.0]); // Gain
  const [offset, setOffset] = useState([0.0, 0.0, 0.0]); // Lift
  const [power,  setPower]  = useState([1.0, 1.0, 1.0]); // Gamma
  const [notes,  setNotes]  = useState('');
  const [isDirty, setIsDirty] = useState(false);

  return { notes, offset, power, setNotes, setOffset, setPower, setSlope, slope };
}
