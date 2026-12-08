// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { useState } from 'react';

export default function usePrimaryStandardColorCorrectionControls() {
  const [exposure,    setExposure]    = useState(0.0);   // EV Stops (-4.0 to +4.0)
  const [contrast,    setContrast]    = useState(1.0);   // Contrast (0.0 to 2.0)
  const [pivot,       setPivot]       = useState(0.18);  // Pivot (0.0 to 1.0)
  const [temperature, setTemperature] = useState(0.0);   // Kelvin (-1.0 to 1.0)
  const [tint,        setTint]        = useState(0.0);   // Tint (-1.0 to 1.0)
  const [highlights,  setHighlights]  = useState(0.0);   // Highlights (-1.0 to 1.0)
  const [shadows,     setShadows]     = useState(0.0);   // Shadows (-1.0 to 1.0)
  const [saturation,  setSaturation]  = useState(1.0);   // Saturation (0.0 to 2.0)

  return { contrast, exposure, highlights, pivot, saturation, setContrast, setExposure, setHighlights, setPivot, setSaturation, setShadows, setTemperature, setTint, shadows, temperature, tint };
}
