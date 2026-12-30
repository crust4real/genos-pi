// Gen Camera processing pipeline, run off the UI thread.
// Order: AI Night Boost -> Auto HDR -> Pro Color (contrast, color, warmth).
// Pixels are RGBA bytes; all math is in 0..1 floats.

self.onmessage = (e) => {
  const { id, width, height, pixels, settings } = e.data;
  const out = process(new Uint8ClampedArray(pixels), width, height, settings);
  self.postMessage({ id, width, height, pixels: out.buffer }, [out.buffer]);
};

const lum = (r, g, b) => 0.2126 * r + 0.7152 * g + 0.0722 * b;

function process(px, w, h, s) {
  const n = w * h;
  const r = new Float32Array(n), g = new Float32Array(n), b = new Float32Array(n);
  for (let i = 0, j = 0; i < n; i++, j += 4) { r[i] = px[j] / 255; g[i] = px[j + 1] / 255; b[i] = px[j + 2] / 255; }
  if (s.night) nightBoost(r, g, b, w, h);
  if (s.hdr) autoHdr(r, g, b, w, h);
  proColor(r, g, b, s);
  for (let i = 0, j = 0; i < n; i++, j += 4) { px[j] = r[i] * 255; px[j + 1] = g[i] * 255; px[j + 2] = b[i] * 255; }
  return px;
}

// Brighten with an extended-Reinhard curve sized to the scene, then an
// edge-aware 3x3 denoise that only averages neighbours of similar brightness.
function nightBoost(r, g, b, w, h) {
  const n = w * h;
  let logSum = 0;
  for (let i = 0; i < n; i += 4) logSum += Math.log(1e-4 + lum(r[i], g[i], b[i]));
  const avg = Math.exp(logSum / Math.ceil(n / 4));
  const gain = Math.min(Math.max(0.36 / avg, 1), 6);
  const white = 1.6 * gain, w2 = white * white;
  for (let i = 0; i < n; i++) {
    const L = lum(r[i], g[i], b[i]);
    if (L <= 0) continue;
    const Lg = L * gain;
    const k = (Lg * (1 + Lg / w2)) / (1 + Lg) / L;
    r[i] = Math.min(1, r[i] * k); g[i] = Math.min(1, g[i] * k); b[i] = Math.min(1, b[i] * k);
  }
  const R = r.slice(), G = g.slice(), B = b.slice();
  const T = 0.09;
  for (let y = 1; y < h - 1; y++) {
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x, Lc = lum(R[i], G[i], B[i]);
      let sr = 0, sg = 0, sb = 0, c = 0;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const k = i + dy * w + dx;
        if (Math.abs(lum(R[k], G[k], B[k]) - Lc) < T) { sr += R[k]; sg += G[k]; sb += B[k]; c++; }
      }
      r[i] = sr / c; g[i] = sg / c; b[i] = sb / c;
    }
  }
}

// Local tone map: an 8x8 grid of average brightness, smoothly interpolated,
// lifts dark regions and calms bright ones; then a gentle S-curve and clarity.
function autoHdr(r, g, b, w, h) {
  const G = 8, bw = w / G, bh = h / G;
  const grid = new Float32Array(G * G), cnt = new Float32Array(G * G);
  for (let y = 0; y < h; y += 2) for (let x = 0; x < w; x += 2) {
    const i = y * w + x, c = Math.min(G - 1, (y / bh) | 0) * G + Math.min(G - 1, (x / bw) | 0);
    grid[c] += lum(r[i], g[i], b[i]); cnt[c]++;
  }
  for (let c = 0; c < G * G; c++) grid[c] = grid[c] / Math.max(1, cnt[c]);
  const curve = new Float32Array(256);
  for (let k = 0; k < 256; k++) { const v = k / 255; curve[k] = v * 0.7 + v * v * (3 - 2 * v) * 0.3; } // gentle S-curve
  for (let y = 0; y < h; y++) {
    const gy = Math.min(Math.max(y / bh - 0.5, 0), G - 1), y0 = gy | 0, y1 = Math.min(G - 1, y0 + 1), fy = gy - y0;
    for (let x = 0; x < w; x++) {
      const gx = Math.min(Math.max(x / bw - 0.5, 0), G - 1), x0 = gx | 0, x1 = Math.min(G - 1, x0 + 1), fx = gx - x0;
      const local = (grid[y0 * G + x0] * (1 - fx) + grid[y0 * G + x1] * fx) * (1 - fy) + (grid[y1 * G + x0] * (1 - fx) + grid[y1 * G + x1] * fx) * fy;
      const i = y * w + x, L = lum(r[i], g[i], b[i]);
      if (L <= 0) continue;
      const localGain = Math.min(2.2, Math.max(0.65, Math.pow(0.45 / Math.max(local, 0.02), 0.45)));
      let Ln = Math.min(1, L * localGain);
      Ln = curve[(Ln * 255) | 0];
      Ln = Math.min(1, Math.max(0, Ln + (L - local) * 0.25)); // clarity
      const k = Ln / L;
      r[i] = Math.min(1, r[i] * k); g[i] = Math.min(1, g[i] * k); b[i] = Math.min(1, b[i] * k);
    }
  }
}

// Contrast around mid-grey, saturation around luminance, warmth as an
// amber/blue balance. Sliders are -100..100.
function proColor(r, g, b, s) {
  const c = 1 + s.contrast / 100 * 0.6, sat = 1 + s.saturation / 100, warm = s.warmth / 100 * 0.08;
  if (c === 1 && sat === 1 && warm === 0) return;
  for (let i = 0; i < r.length; i++) {
    let R = (r[i] - 0.5) * c + 0.5, Gc = (g[i] - 0.5) * c + 0.5, B = (b[i] - 0.5) * c + 0.5;
    const L = lum(R, Gc, B);
    R = L + (R - L) * sat; Gc = L + (Gc - L) * sat; B = L + (B - L) * sat;
    R += warm; B -= warm;
    r[i] = R < 0 ? 0 : R > 1 ? 1 : R; g[i] = Gc < 0 ? 0 : Gc > 1 ? 1 : Gc; b[i] = B < 0 ? 0 : B > 1 ? 1 : B;
  }
}
