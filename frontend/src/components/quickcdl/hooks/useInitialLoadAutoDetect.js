// Extracted from QuickCDLModal.jsx (frontend split, phase 6).
import { apiFetch } from '../../../services/tauriBridge';
import { useEffect } from 'react';

export default function useInitialLoadAutoDetect({  }) {
  useEffect(() => {
    apiFetch('/api/color/formats')
      .then(r => r.json())
      .then(d => { if (d.formats) setFormats(d.formats); })
      .catch(() => {});

    // Fetch LUT Library & setup window focus listener
    fetchLuts();

    const handleFocus = () => {
      fetchLuts();
    };
    window.addEventListener('focus', handleFocus);
    document.addEventListener('visibilitychange', handleFocus);

    return () => {
      window.removeEventListener('focus', handleFocus);
      document.removeEventListener('visibilitychange', handleFocus);
    };
  }, []);
}
