// Photo editor: Before/After split, Auto HDR, AI Night Boost, Pro Color sliders,
// and Save Processed Photo (to ~/Pictures/GenOS on the Pi, or a download).
(function () {
  const PREVIEW_MAX = 1280, SAVE_MAX = 3072;
  const worker = new Worker("worker.js");
  const pending = new Map();
  let jobId = 0;
  worker.onmessage = (e) => { pending.get(e.data.id)?.(e.data); pending.delete(e.data.id); };

  const beforeC = $("#before"), afterC = $("#after");
  let source = null;        // full-size canvas of the original
  let previewData = null;   // ImageData of the downscaled original
  let latest = 0;

  const controls = { hdr: $("#hdr"), night: $("#night"), contrast: $("#contrast"), saturation: $("#saturation"), warmth: $("#warmth") };
  const settings = () => ({
    hdr: controls.hdr.checked, night: controls.night.checked,
    contrast: +controls.contrast.value, saturation: +controls.saturation.value, warmth: +controls.warmth.value,
  });

  function scaled(img, max) {
    const w = img.width, h = img.height, k = Math.min(1, max / Math.max(w, h));
    const c = document.createElement("canvas");
    c.width = Math.round(w * k); c.height = Math.round(h * k);
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    return c;
  }

  function run(imageData, s) {
    return new Promise((resolve) => {
      const id = ++jobId;
      pending.set(id, resolve);
      const copy = new Uint8ClampedArray(imageData.data);
      worker.postMessage({ id, width: imageData.width, height: imageData.height, pixels: copy.buffer, settings: s }, [copy.buffer]);
    });
  }

  let timer = null;
  function schedule() { clearTimeout(timer); timer = setTimeout(render, 60); }

  async function render() {
    if (!previewData) return;
    const mine = ++latest;
    $("#ed-busy").textContent = "Processing…";
    const res = await run(previewData, settings());
    if (mine !== latest) return; // a newer slider value already started
    afterC.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(res.pixels), res.width, res.height), 0, 0);
    $("#ed-busy").textContent = "Ready";
  }

  Gen.openEditor = (img) => {
    source = scaled(img, SAVE_MAX);
    const prev = scaled(source, PREVIEW_MAX);
    previewData = prev.getContext("2d").getImageData(0, 0, prev.width, prev.height);
    for (const c of [beforeC, afterC]) { c.width = prev.width; c.height = prev.height; }
    beforeC.getContext("2d").drawImage(prev, 0, 0);
    afterC.getContext("2d").drawImage(prev, 0, 0);
    setSplit(50);
    Gen.show("editor");
    render();
  };

  // Before/After split
  const compare = $("#compare");
  function setSplit(pct) { compare.style.setProperty("--split", Math.min(100, Math.max(0, pct)) + "%"); }
  function fromPointer(e) {
    // The canvases are letterboxed (object-fit: contain): track the image area.
    const r = compare.getBoundingClientRect();
    setSplit(((e.clientX - r.left) / r.width) * 100);
  }
  // Tracked on the document by button state, not pointer capture: on the Pi a
  // mouse-emulated touch reports its moves under a different pointer id.
  let splitting = false;
  compare.addEventListener("pointerdown", (e) => { splitting = true; fromPointer(e); });
  document.addEventListener("pointermove", (e) => { if (splitting && (e.buttons & 1)) fromPointer(e); });
  document.addEventListener("pointerup", () => { splitting = false; });
  document.addEventListener("pointercancel", () => { splitting = false; });

  Object.values(controls).forEach((el) => el.addEventListener("input", () => {
    if (el.type === "range") el.nextElementSibling.textContent = el.value;
    schedule();
  }));

  $("#ed-reset").addEventListener("click", () => {
    controls.hdr.checked = controls.night.checked = false;
    for (const k of ["contrast", "saturation", "warmth"]) { controls[k].value = 0; controls[k].nextElementSibling.textContent = "0"; }
    render();
  });

  $("#ed-back").addEventListener("click", () => Gen.openCamera());

  $("#ed-save").addEventListener("click", async () => {
    if (!source) return;
    const btn = $("#ed-save");
    btn.disabled = true;
    $("#ed-busy").textContent = "Saving…";
    try {
      const full = source.getContext("2d").getImageData(0, 0, source.width, source.height);
      const res = await run(full, settings());
      const c = document.createElement("canvas");
      c.width = res.width; c.height = res.height;
      c.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(res.pixels), res.width, res.height), 0, 0);
      const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.92));
      try {
        const out = await Gen.api("/api/photo", blob);
        Gen.toast(`Saved to ${out.file}`);
      } catch {
        const a = document.createElement("a"); // no server: fall back to a download
        a.href = URL.createObjectURL(blob);
        a.download = `GenOS_${Date.now()}.jpg`;
        a.click();
        Gen.toast("Saved as a download");
      }
    } finally {
      btn.disabled = false;
      $("#ed-busy").textContent = "Ready";
    }
  });
})();
