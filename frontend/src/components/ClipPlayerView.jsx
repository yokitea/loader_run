import React from 'react';

/**
 * ClipPlayerView - bare full-window clip player.
 *
 * Rendered when a webview is opened with `?player=true&videoUrl=<url>`
 * (external monitor webview / secondary display playback).
 *
 * This role used to live as a conditional early-return inside App(), which
 * violated the Rules of Hooks: App() bailed out before ~220 hooks in the player
 * render and called them in the console render, so React would throw
 * "Rendered more hooks than during the previous render" the moment the route
 * changed. Routing now lives in main.jsx.
 */
export default function ClipPlayerView({ videoUrl }) {
  /**
   * Pad playback to the clip's timecode offset when the source carries a
   * burnt-in timecode (`tc=HH:MM:SS:FF`) and the media is long enough.
   */
  const applyTimecodePadding = (video) => {
    if (!video) return;
    const tc = new URLSearchParams(window.location.search).get('tc');
    let padding = 0;
    if (tc) {
      const p = tc.split(':').map(Number);
      if (p.length >= 3) padding = p[0] * 3600 + p[1] * 60 + p[2];
    }
    if (padding > 0 && video.duration > padding + 1) {
      if (video.currentTime < padding) {
        video.currentTime = padding;
      }
    }
  };

  return (
    <div style={{ width: '100vw', height: '100vh', background: '#000', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
      <video
        src={videoUrl}
        autoPlay
        controls
        onLoadedData={(e) => applyTimecodePadding(e.target)}
        onTimeUpdate={(e) => applyTimecodePadding(e.target)}
        style={{ width: '100%', height: '100%', objectFit: 'contain' }}
      />
    </div>
  );
}