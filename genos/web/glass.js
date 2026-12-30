// Liquid glass refraction for Chromium.
// Every .glass element gets an SVG displacement map shaped like its rounded
// rectangle: the backdrop bends inward near the edges, like thick glass.
// CSS alone gives the blur, tint, sheen and rim; this adds the bend.
// Performance Mode (body.perf) turns it off and leaves the plain blur.
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("width", "0");
  svg.setAttribute("height", "0");
  svg.style.position = "absolute";
  document.body.appendChild(svg);

  const state = new WeakMap();
  let counter = 0;
  let enabled = true;

  function supported() {
    try { return CSS.supports("backdrop-filter", "url(#a)"); } catch { return false; }
  }

  // Encode inward displacement in R (x) and G (y); 128 = no shift.
  function makeMap(w, h, radius, edge) {
    const k = 0.5; // map at half resolution; the filter scales it up
    const mw = Math.max(8, Math.round(w * k)), mh = Math.max(8, Math.round(h * k));
    const c = document.createElement("canvas");
    c.width = mw; c.height = mh;
    const ctx = c.getContext("2d");
    const img = ctx.createImageData(mw, mh);
    const r = Math.min(radius * k, mw / 2, mh / 2), e = Math.max(2, edge * k);
    const hx = mw / 2, hy = mh / 2;
    for (let y = 0; y < mh; y++) {
      for (let x = 0; x < mw; x++) {
        const px = x + 0.5 - hx, py = y + 0.5 - hy;
        // signed distance to the rounded rectangle (negative inside)
        const qx = Math.abs(px) - (hx - r), qy = Math.abs(py) - (hy - r);
        const ox = Math.max(qx, 0), oy = Math.max(qy, 0);
        const d = Math.hypot(ox, oy) + Math.min(Math.max(qx, qy), 0) - r;
        const t = Math.min(Math.max(1 + d / e, 0), 1); // 1 at the rim, 0 inside
        const bend = t * t;
        // outward normal
        let nx, ny;
        if (qx > 0 && qy > 0) { const l = Math.hypot(ox, oy) || 1; nx = ox / l; ny = oy / l; }
        else if (qx > qy) { nx = 1; ny = 0; } else { nx = 0; ny = 1; }
        nx *= Math.sign(px) || 1; ny *= Math.sign(py) || 1;
        const i = (y * mw + x) * 4;
        img.data[i] = 128 - nx * bend * 127;
        img.data[i + 1] = 128 - ny * bend * 127;
        img.data[i + 2] = 128;
        img.data[i + 3] = 255;
      }
    }
    ctx.putImageData(img, 0, 0);
    return c.toDataURL();
  }

  function apply(el) {
    const rect = el.getBoundingClientRect();
    const w = Math.round(rect.width), h = Math.round(rect.height);
    if (!enabled || w < 20 || h < 20) { clear(el); return; }
    let s = state.get(el);
    if (s && s.w === w && s.h === h) { el.style.backdropFilter = s.css; return; }
    const radius = parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0;
    const depth = Math.min(22, Math.max(8, Math.min(w, h) * 0.16));
    const edge = Math.min(Math.min(w, h) / 2, depth * 2.2);
    const id = s ? s.id : "lg" + (++counter);
    let f = document.getElementById(id);
    if (!f) {
      f = document.createElementNS(NS, "filter");
      f.id = id;
      f.setAttribute("color-interpolation-filters", "sRGB");
      f.setAttribute("filterUnits", "userSpaceOnUse");
      f.setAttribute("primitiveUnits", "userSpaceOnUse");
      f.innerHTML = '<feImage result="map" preserveAspectRatio="none"/>' +
        '<feDisplacementMap in="SourceGraphic" in2="map" xChannelSelector="R" yChannelSelector="G"/>';
      svg.appendChild(f);
    }
    for (const n of [f]) { n.setAttribute("x", 0); n.setAttribute("y", 0); n.setAttribute("width", w); n.setAttribute("height", h); }
    const image = f.querySelector("feImage");
    image.setAttribute("x", 0); image.setAttribute("y", 0);
    image.setAttribute("width", w); image.setAttribute("height", h);
    image.setAttribute("href", makeMap(w, h, radius, edge));
    f.querySelector("feDisplacementMap").setAttribute("scale", depth * 2);
    const blur = el.classList.contains("drawer-panel") ? 36 : 20;
    const css = `url(#${id}) blur(${blur}px) saturate(170%)`;
    state.set(el, { id, w, h, css });
    el.style.backdropFilter = css;
  }

  function clear(el) { el.style.backdropFilter = ""; }

  const ro = new ResizeObserver((entries) => entries.forEach((e) => apply(e.target)));

  function scan(root = document) {
    root.querySelectorAll(".glass").forEach((el) => {
      if (!el.dataset.glass) { el.dataset.glass = "1"; ro.observe(el); }
      apply(el);
    });
  }

  window.GenGlass = {
    scan,
    setEnabled(on) {
      enabled = on && supported();
      document.querySelectorAll(".glass").forEach((el) => (enabled ? apply(el) : clear(el)));
    },
  };
  enabled = supported();
  scan();
})();
