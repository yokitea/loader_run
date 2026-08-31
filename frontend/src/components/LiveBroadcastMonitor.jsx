import React, { useState, useEffect } from 'react';

export default function LiveBroadcastMonitor() {
  const [frameSrc, setFrameSrc] = useState(null);
  const [hudData, setHudData] = useState({
    camera: 'CAM A',
    scene: '1',
    shot: '1',
    take: '1',
    look: 'CLEAN REC.709',
    cst: 'LOG'
  });
  const [showOsd, setShowOsd] = useState(true);

  useEffect(() => {
    let bc = null;
    try {
      bc = new BroadcastChannel('loaderflow_live_feed_ext');
      bc.onmessage = (event) => {
        if (!event.data) return;
        if (event.data.type === 'LIVE_FRAME') {
          if (event.data.image) setFrameSrc(event.data.image);
          if (event.data.hud) setHudData(event.data.hud);
        } else if (event.data.type === 'HUD_UPDATE') {
          if (event.data.hud) setHudData(prev => ({ ...prev, ...event.data.hud }));
        }
      };
    } catch (e) {
      console.error('[LiveBroadcastMonitor] BroadcastChannel error:', e);
    }

    const handleKeyDown = (e) => {
      if (e.key === 'o' || e.key === 'O') {
        setShowOsd(prev => !prev);
      }
    };
    window.addEventListener('keydown', handleKeyDown);

    return () => {
      if (bc) bc.close();
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, []);

  return (
    <div 
      style={{ 
        width: '100vw', 
        height: '100vh', 
        background: '#000000', 
        display: 'flex', 
        alignItems: 'center', 
        justifyContent: 'center', 
        position: 'relative', 
        overflow: 'hidden',
        cursor: 'none'
      }}
      onDoubleClick={() => setShowOsd(prev => !prev)}
    >
      {frameSrc ? (
        <img 
          src={frameSrc} 
          alt="Live Broadcast" 
          style={{ 
            maxWidth: '100vw', 
            maxHeight: '100vh', 
            width: '100%', 
            height: '100%', 
            objectFit: 'contain' 
          }} 
        />
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '0.75rem', color: '#4b5563' }}>
          <div style={{ width: '12px', height: '12px', borderRadius: '50%', background: '#ef4444', animation: 'pulse 1.5s infinite' }} />
          <span style={{ fontSize: '1rem', fontFamily: 'Inter, sans-serif', fontWeight: 600, letterSpacing: '1px' }}>
            WAITING FOR LIVE BROADCAST SIGNAL...
          </span>
          <span style={{ fontSize: '0.75rem', opacity: 0.6 }}>
            Press "START LIVE FEED" on the main LoaderFlow Studio console
          </span>
        </div>
      )}

      {/* Broadcast OSD Overlay */}
      {showOsd && (
        <>
          <div style={{
            position: 'absolute',
            top: '24px',
            left: '28px',
            background: 'rgba(0, 0, 0, 0.65)',
            backdropFilter: 'blur(8px)',
            border: '1px solid rgba(255, 255, 255, 0.1)',
            borderRadius: '6px',
            padding: '6px 14px',
            display: 'flex',
            alignItems: 'center',
            gap: '10px'
          }}>
            <span style={{ display: 'inline-block', width: '8px', height: '8px', borderRadius: '50%', background: '#22c55e' }} />
            <span style={{ color: '#fff', fontSize: '0.85rem', fontWeight: 800, fontFamily: '"JetBrains Mono", monospace' }}>
              LIVE BROADCAST • {hudData.camera}
            </span>
            <span style={{ color: '#9ca3af', fontSize: '0.8rem', fontFamily: '"JetBrains Mono", monospace' }}>
              SC {hudData.scene} | SH {hudData.shot} | TK {hudData.take}
            </span>
          </div>

          <div style={{
            position: 'absolute',
            top: '24px',
            right: '28px',
            background: 'rgba(0, 0, 0, 0.65)',
            backdropFilter: 'blur(8px)',
            border: '1px solid rgba(255, 255, 255, 0.1)',
            borderRadius: '6px',
            padding: '6px 14px',
            display: 'flex',
            alignItems: 'center',
            gap: '10px'
          }}>
            <span style={{ color: 'var(--accent, #e86a25)', fontSize: '0.8rem', fontWeight: 800 }}>
              {hudData.look}
            </span>
            <span style={{ color: '#6b7280', fontSize: '0.75rem' }}>
              {hudData.cst}
            </span>
          </div>

          <div style={{
            position: 'absolute',
            bottom: '16px',
            left: '50%',
            transform: 'translateX(-50%)',
            color: 'rgba(255, 255, 255, 0.3)',
            fontSize: '0.7rem',
            fontFamily: 'sans-serif'
          }}>
            Press 'O' or double click to toggle OSD
          </div>
        </>
      )}
    </div>
  );
}
