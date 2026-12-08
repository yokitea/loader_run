// Extracted from QuickCDLModal.jsx (frontend split, phase 1). No React, no state.

export const drawCinemaTestPattern = (ctx, width, height, slateInfo = {}) => {
  if (!ctx) return;
  const info = slateInfo || {};
  ctx.fillStyle = '#0a0d14';
  ctx.fillRect(0, 0, width, height);

  // SMPTE 75% Color Bars on top 55%
  const barH = height * 0.55;
  const colors = [
    '#c0c0c0', // 75% White
    '#c0c000', // Yellow
    '#00c0c0', // Cyan
    '#00c000', // Green
    '#c000c0', // Magenta
    '#c00000', // Red
    '#0000c0', // Blue
  ];
  const barW = width / colors.length;
  colors.forEach((col, i) => {
    ctx.fillStyle = col;
    ctx.fillRect(i * barW, 0, barW, barH);
  });

  // Middle Strip (Skin Tone reference & gradient)
  const midY = barH;
  const midH = height * 0.15;
  const grad = ctx.createLinearGradient(0, 0, width, 0);
  grad.addColorStop(0, '#000000');
  grad.addColorStop(0.3, '#332018'); // Shadow
  grad.addColorStop(0.5, '#c58c65'); // Caucasian skin
  grad.addColorStop(0.7, '#8d5524'); // Darker skin
  grad.addColorStop(1, '#ffffff'); // White
  ctx.fillStyle = grad;
  ctx.fillRect(0, midY, width, midH);

  // Bottom Area: Grayscale Steps & Slate Info
  const botY = midY + midH;
  const botH = height - botY;
  ctx.fillStyle = '#12151b';
  ctx.fillRect(0, botY, width, botH);

  // 10-step grayscale ramp
  const stepCount = 10;
  const stepW = (width * 0.5) / stepCount;
  for (let s = 0; s < stepCount; s++) {
    const val = Math.round((s / (stepCount - 1)) * 255);
    ctx.fillStyle = `rgb(${val},${val},${val})`;
    ctx.fillRect(s * stepW, botY, stepW, botH * 0.45);
  }

  // Slate Info & Dynamic Running Timecode
  const now = new Date();
  const tcHours = String(now.getHours()).padStart(2, '0');
  const tcMins = String(now.getMinutes()).padStart(2, '0');
  const tcSecs = String(now.getSeconds()).padStart(2, '0');
  const tcFrames = String(Math.floor((now.getMilliseconds() / 1000) * 25)).padStart(2, '0');
  const timecode = `${tcHours}:${tcMins}:${tcSecs}:${tcFrames}`;

  ctx.fillStyle = '#f8fafc';
  ctx.font = 'bold 34px monospace';
  ctx.textAlign = 'right';
  ctx.fillText(`LIVE ${timecode}`, width - 40, botY + 50);

  ctx.fillStyle = '#f97316';
  ctx.font = 'bold 24px sans-serif';
  ctx.textAlign = 'left';
  ctx.fillText(`LIVE CAM FEED [${info.cam || 'CAM A'}] — SC ${info.scene || '1'} / SH ${info.shot || '1'} / TK ${info.take || '1'}`, 40, botY + 48);

  ctx.fillStyle = '#64748b';
  ctx.font = '18px monospace';
  ctx.fillText(`LOADERFLOW STUDIO ON-SET ENGINE • 1920x1080 60FPS • LIVE LOG/LUT CST`, 40, botY + 82);
};
