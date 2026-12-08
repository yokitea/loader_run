// Extracted from QuickCDLModal.jsx (frontend split, phase 1). No React, no state.

export const DEFAULT_CURVES = {
  master: [{ x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }],
  red:    [{ x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }],
  green:  [{ x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }],
  blue:   [{ x: 0.0, y: 0.0 }, { x: 0.25, y: 0.25 }, { x: 0.50, y: 0.50 }, { x: 0.75, y: 0.75 }, { x: 1.0, y: 1.0 }],
};

export function evaluateCurveSpline(val, points) {
  if (!points || points.length < 2) return Math.max(0, Math.min(1, val));
  const pts = [...points].sort((a, b) => a.x - b.x);
  if (val <= pts[0].x) return Math.max(0, Math.min(1, pts[0].y));
  if (val >= pts[pts.length - 1].x) return Math.max(0, Math.min(1, pts[pts.length - 1].y));

  const n = pts.length;
  if (n === 2) {
    const dx = pts[1].x - pts[0].x;
    if (dx <= 1e-6) return pts[0].y;
    const t = (val - pts[0].x) / dx;
    return Math.max(0, Math.min(1, pts[0].y + t * (pts[1].y - pts[0].y)));
  }

  // 1. Calculate step sizes (h) and chord slopes (d)
  const h = [];
  const d = [];
  for (let i = 0; i < n - 1; i++) {
    const dx = pts[i + 1].x - pts[i].x;
    h.push(dx);
    d.push(dx > 1e-6 ? (pts[i + 1].y - pts[i].y) / dx : 0.0);
  }

  // 2. Shape-preserving weighted harmonic tangents (Fritsch-Butland / PCHIP)
  const m = new Array(n).fill(0.0);
  m[0] = d[0];
  m[n - 1] = d[n - 2];

  for (let i = 1; i < n - 1; i++) {
    if (d[i - 1] * d[i] <= 0) {
      m[i] = 0.0;
    } else {
      const w1 = 2.0 * h[i] + h[i - 1];
      const w2 = h[i] + 2.0 * h[i - 1];
      m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i]);
    }
  }

  // 3. Fritsch-Carlson condition to eliminate any overshoot, loops, or spikes
  for (let i = 0; i < n - 1; i++) {
    if (Math.abs(d[i]) < 1e-6) {
      m[i] = 0.0;
      m[i + 1] = 0.0;
    } else {
      let alpha = m[i] / d[i];
      let beta = m[i + 1] / d[i];
      if (alpha < 0) { m[i] = 0.0; alpha = 0.0; }
      if (beta < 0) { m[i + 1] = 0.0; beta = 0.0; }
      const sumSq = alpha * alpha + beta * beta;
      if (sumSq > 9.0) {
        const tau = 3.0 / Math.sqrt(sumSq);
        m[i] = tau * alpha * d[i];
        m[i + 1] = tau * beta * d[i];
      }
    }
  }

  // 4. Find active segment
  let idx = 0;
  for (let i = 0; i < n - 1; i++) {
    if (pts[i].x <= val && val <= pts[i + 1].x) {
      idx = i;
      break;
    }
  }

  const x0 = pts[idx].x, y0 = pts[idx].y;
  const x1 = pts[idx + 1].x, y1 = pts[idx + 1].y;
  const dx = h[idx];
  if (dx <= 1e-6) return Math.max(0, Math.min(1, y0));

  const t = (val - x0) / dx;
  const t2 = t * t;
  const t3 = t2 * t;

  const h00 = 2.0 * t3 - 3.0 * t2 + 1.0;
  const h10 = t3 - 2.0 * t2 + t;
  const h01 = -2.0 * t3 + 3.0 * t2;
  const h11 = t3 - t2;

  const outY = h00 * y0 + h10 * dx * m[idx] + h01 * y1 + h11 * dx * m[idx + 1];
  return Math.max(0, Math.min(1, outY));
}

export function hasActiveCurves(curves) {
  if (!curves) return false;
  for (const ch of ['master', 'red', 'green', 'blue']) {
    const pts = curves[ch];
    if (pts && pts.length >= 2) {
      for (const p of pts) {
        if (Math.abs(p.x - p.y) > 1e-3) return true;
      }
    }
  }
  return false;
}

export function buildSplineLUT(points) {
  const lut = new Float32Array(256);
  if (!points || points.length < 2) {
    for (let i = 0; i < 256; i++) lut[i] = i / 255.0;
    return lut;
  }
  const pts = [...points].sort((a, b) => a.x - b.x);
  const n = pts.length;
  if (n === 2) {
    const dx = pts[1].x - pts[0].x;
    const dy = pts[1].y - pts[0].y;
    for (let i = 0; i < 256; i++) {
      const x = i / 255.0;
      if (x <= pts[0].x) lut[i] = Math.max(0, Math.min(1, pts[0].y));
      else if (x >= pts[1].x) lut[i] = Math.max(0, Math.min(1, pts[1].y));
      else lut[i] = Math.max(0, Math.min(1, pts[0].y + ((x - pts[0].x) / dx) * dy));
    }
    return lut;
  }

  const h = new Float32Array(n - 1);
  const d = new Float32Array(n - 1);
  for (let i = 0; i < n - 1; i++) {
    const dx = pts[i + 1].x - pts[i].x;
    h[i] = dx;
    d[i] = dx > 1e-6 ? (pts[i + 1].y - pts[i].y) / dx : 0.0;
  }

  const m = new Float32Array(n);
  m[0] = d[0];
  m[n - 1] = d[n - 2];

  for (let i = 1; i < n - 1; i++) {
    if (d[i - 1] * d[i] <= 0) {
      m[i] = 0.0;
    } else {
      const w1 = 2.0 * h[i] + h[i - 1];
      const w2 = h[i] + 2.0 * h[i - 1];
      m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i]);
    }
  }

  for (let i = 0; i < n - 1; i++) {
    if (Math.abs(d[i]) < 1e-6) {
      m[i] = 0.0;
      m[i + 1] = 0.0;
    } else {
      let alpha = m[i] / d[i];
      let beta = m[i + 1] / d[i];
      if (alpha < 0) { m[i] = 0.0; alpha = 0.0; }
      if (beta < 0) { m[i + 1] = 0.0; beta = 0.0; }
      const sumSq = alpha * alpha + beta * beta;
      if (sumSq > 9.0) {
        const tau = 3.0 / Math.sqrt(sumSq);
        m[i] = tau * alpha * d[i];
        m[i + 1] = tau * beta * d[i];
      }
    }
  }

  let seg = 0;
  for (let i = 0; i < 256; i++) {
    const x = i / 255.0;
    if (x <= pts[0].x) {
      lut[i] = Math.max(0, Math.min(1, pts[0].y));
      continue;
    }
    if (x >= pts[n - 1].x) {
      lut[i] = Math.max(0, Math.min(1, pts[n - 1].y));
      continue;
    }
    while (seg < n - 2 && x > pts[seg + 1].x) {
      seg++;
    }
    const x0 = pts[seg].x;
    const y0 = pts[seg].y;
    const y1 = pts[seg + 1].y;
    const dx = h[seg];
    if (dx <= 1e-6) {
      lut[i] = Math.max(0, Math.min(1, y0));
      continue;
    }
    const t = (x - x0) / dx;
    const t2 = t * t;
    const t3 = t2 * t;
    const h00 = 2.0 * t3 - 3.0 * t2 + 1.0;
    const h10 = t3 - 2.0 * t2 + t;
    const h01 = -2.0 * t3 + 3.0 * t2;
    const h11 = t3 - t2;
    lut[i] = Math.max(0, Math.min(1, h00 * y0 + h10 * dx * m[seg] + h01 * y1 + h11 * dx * m[seg + 1]));
  }
  return lut;
}
