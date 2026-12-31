// Gen OS home: clock, status rings, dock, app drawer, Performance Mode, power menu.
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

const Gen = (window.Gen = {
  async api(path, body) {
    const opts = { headers: { "X-GenOS": "1" } };
    if (body !== undefined) {
      opts.method = "POST";
      if (body instanceof Blob) { opts.body = body; opts.headers["Content-Type"] = body.type; }
      else { opts.body = JSON.stringify(body); opts.headers["Content-Type"] = "application/json"; }
    }
    let res;
    try { res = await fetch(path, opts); }
    catch { Gen.serviceDown(); throw new Error("the Gen OS service isn't running"); }
    Gen.serviceUp();
    const data = await res.json().catch(() => ({}));
    if (res.status === 404 && !data.message) { Gen.serviceDown(true); throw new Error("the Gen OS service is out of date"); }
    if (!res.ok) throw new Error(data.message || data.error || res.statusText);
    return data;
  },
  toast(msg, ms = 2600) {
    const t = $("#toast");
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(t._h);
    t._h = setTimeout(() => t.classList.remove("show"), ms);
  },
  show(viewId) {
    $$(".view").forEach((v) => v.classList.toggle("active", v.id === viewId));
    document.dispatchEvent(new CustomEvent("genview", { detail: viewId }));
    requestAnimationFrame(() => GenGlass.scan());
  },
  get animate() { return !document.body.classList.contains("perf"); },
  version: document.querySelector('meta[name="genos-version"]').content,
  serviceDown(outdated) {
    const b = $("#service-banner");
    b.querySelector("span").textContent = outdated
      ? "Gen OS was updated but its background service is still the old version."
      : "Gen OS's background service isn't running.";
    b.dataset.why = outdated ? "outdated" : "down";
    b.hidden = false;
  },
  // The service answered again (it restarts for a moment when Gen OS is
  // reinstalled): a "not running" banner is out of date. An "old version" one stays.
  serviceUp() {
    const b = $("#service-banner");
    if (!b.hidden && b.dataset.why === "down") b.hidden = true;
  },
});

// The page and the server must be the same version (an old server can
// survive an update and doesn't know the newer apps).
Gen.api("/api/ping").then((r) => { if (r.version !== Gen.version) Gen.serviceDown(true); }).catch(() => {});
$("#service-fix").addEventListener("click", async () => {
  try { await Gen.api("/api/power", { action: "exit" }); } catch { /* fall through */ }
  Gen.toast("Open Gen OS again from the app menu");
});

/* ---------------- updates ---------------- */
// Checks GitHub for a newer Gen OS at start and every 6 hours. With automatic
// updates on (the default), it installs while the home screen is showing,
// waits for the new server, then reloads into the new version.
Gen.installUpdate = async () => {
  try {
    const r = await Gen.api("/api/update/install", {});
    Gen.toast(r.message);
  } catch (err) { Gen.toast(err.message); return; }
  const until = Date.now() + 5 * 60 * 1000;
  const poll = setInterval(async () => {
    let v = null;
    try { v = (await Gen.api("/api/ping")).version; } catch { /* restarting */ }
    try { const u = await Gen.api("/api/update"); Gen.renderUpdate?.(u); if (u.status === "failed") { clearInterval(poll); Gen.toast(u.message); } } catch { /* restarting */ }
    if (v && v !== Gen.version) { clearInterval(poll); Gen.toast(`Updated to Gen OS ${v}`); setTimeout(() => location.reload(), 800); }
    if (Date.now() > until) clearInterval(poll);
  }, 2000);
};
async function autoUpdate() {
  try {
    const u = await Gen.api("/api/update");
    if (!u.available || !u.canInstall) return;
    if (localStorage.getItem("genos.autoupdate") === "0") { Gen.toast(`Gen OS ${u.latest} is available: Settings → Software update`); return; }
    if (!$("#home").classList.contains("active")) return; // don't interrupt an open app
    Gen.toast(`Updating to Gen OS ${u.latest}…`);
    Gen.installUpdate();
  } catch { /* offline: try later */ }
}
setTimeout(autoUpdate, 15000);
setInterval(autoUpdate, 6 * 60 * 60 * 1000);

// Once the installer (a new install or an update) has switched the touchscreen
// to real touch, say so once, and where to switch it back.
setTimeout(async () => {
  try {
    if (!(await Gen.api("/api/settings/touch")).notice) return;
    Gen.toast("Touch now scrolls in every app. To switch back: Settings → Keyboard & touch", 8000);
    await Gen.api("/api/settings/touch-notice", {});
  } catch { /* older service or offline: nothing to say */ }
}, 3000);

/* ---------------- Performance Mode ---------------- */
function setPerf(on) {
  document.body.classList.toggle("perf", on);
  $("#perf-toggle").classList.toggle("on", on);
  $("#perf-toggle").setAttribute("aria-pressed", on);
  $("#perf-label").textContent = on ? "Performance" : "Balanced";
  localStorage.setItem("genos.perf", on ? "1" : "0");
  GenGlass.setEnabled(!on);
}
$("#perf-toggle").addEventListener("click", () => {
  const on = !document.body.classList.contains("perf");
  setPerf(on);
  Gen.toast(on ? "Performance Mode on: animations off" : "Animations on");
});
setPerf(localStorage.getItem("genos.perf") === "1");
Gen.setPerf = setPerf;

/* ---------------- accent colour ---------------- */
Gen.ACCENTS = {
  blue: ["#1A4BFF", "26, 75, 255", "#4A78FF", "#1236D0"],
  violet: ["#7A3DFF", "122, 61, 255", "#9A6BFF", "#5420D6"],
  teal: ["#00A79D", "0, 167, 157", "#2FC9BE", "#007F77"],
  orange: ["#FF6A1A", "255, 106, 26", "#FF8C4A", "#D24E06"],
  pink: ["#FF2E7E", "255, 46, 126", "#FF5E9C", "#D10F5C"],
};
Gen.setAccent = (name) => {
  const a = Gen.ACCENTS[name] || Gen.ACCENTS.blue;
  const s = document.documentElement.style;
  s.setProperty("--blue", a[0]); s.setProperty("--accent-rgb", a[1]);
  s.setProperty("--accent-hi", a[2]); s.setProperty("--accent-lo", a[3]);
  localStorage.setItem("genos.accent", name);
};
Gen.setAccent(localStorage.getItem("genos.accent") || "blue");

/* ---------------- clock ---------------- */
// Text is only written when it changes: every write repaints the glass around
// it, and on a Raspberry Pi that costs far more than the check.
function setText(el, text) {
  if (el && el.textContent !== String(text)) el.textContent = text;
}
const clockEl = $("#clock");
let shownTime = "";
function renderClock() {
  const now = new Date();
  const h24 = localStorage.getItem("genos.clock24") === "1";
  const time = now.toLocaleTimeString([], { hour: h24 ? "2-digit" : "numeric", minute: "2-digit", hourCycle: h24 ? "h23" : "h12" }).replace(/\s?[AP]M/i, "");
  setText($("#top-time"), time);
  setText($("#date"), now.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" }));
  const h = now.getHours();
  setText($("#greeting"), h >= 5 && h < 12 ? "Good morning" : h < 17 && h >= 12 ? "Good afternoon" : h >= 17 && h < 22 ? "Good evening" : "Good night");
  if (time === shownTime) return;
  // Each digit that changed rolls up into place.
  const old = shownTime.padStart(time.length);
  clockEl.innerHTML = "";
  [...time].forEach((c, i) => {
    const ch = document.createElement("span");
    ch.className = "ch" + (shownTime && c !== old[i] ? " roll" : "");
    ch.innerHTML = `<span>${c}</span>`;
    clockEl.appendChild(ch);
  });
  shownTime = time;
}
renderClock();
setInterval(renderClock, 1000);
Gen.refreshClock = () => { shownTime = ""; renderClock(); };

/* ---------------- status rings ---------------- */
const CIRC = 2 * Math.PI * 28;
const GB = 1024 ** 3;
let lastStats = null;
const shownStep = {};
function setRing(key, fraction, value, label) {
  const ring = $(`[data-ring="${key}"]`);
  // The ring shows 5% steps and only moves once the value is well inside
  // another step, so CPU use wobbling around a step edge doesn't redraw it
  // every few seconds (each redraw re-blurs the glass); the number is exact.
  const raw = Math.min(Math.max(fraction || 0, 0), 1);
  if (shownStep[key] == null || Math.abs(raw - shownStep[key]) >= 0.0375) shownStep[key] = Math.round(raw * 20) / 20;
  const f = shownStep[key];
  const arc = ring.querySelector(".arc");
  const offset = CIRC * (1 - f), opacity = f > 0.005 ? "1" : "0";
  // (The style reads back as "123.4px", or "" before the first write: NaN, so written.)
  if (!(Math.abs(parseFloat(arc.style.strokeDashoffset) - offset) < 0.01)) arc.style.strokeDashoffset = offset;
  if (arc.style.opacity !== opacity) arc.style.opacity = opacity;
  setText(ring.querySelector("b"), value);
  setText(ring.querySelector("small"), label);
}
function renderStats(s) {
  if (s.battery) setRing("a", s.battery.percent / 100, s.battery.percent, s.battery.charging ? "Charging" : "Battery");
  else setRing("a", (s.cpu ?? 0) / 100, s.cpu == null ? "--" : s.cpu + "%", "CPU");
  setRing("b", s.ramTotal ? s.ramUsed / s.ramTotal : 0, (s.ramUsed / GB).toFixed(1), "RAM GB");
  setRing("c", s.diskTotal ? s.diskFree / s.diskTotal : 0, Math.round(s.diskFree / GB), "GB free");
  setText($("#top-meter"), s.battery ? `${s.battery.percent}%` : s.temperature != null ? `${Math.round(s.temperature)}°C` : "");
}
let sweepDone = 0;
function replayRings() {
  // Rings sweep up from empty each time home comes back. Only then: a later
  // update jumps to its new step in one frame instead of animating 1.4 s.
  $$(".ring .arc").forEach((a) => { a.style.transition = "none"; a.style.strokeDashoffset = CIRC; });
  requestAnimationFrame(() => requestAnimationFrame(() => {
    $$(".ring .arc").forEach((a) => (a.style.transition = ""));
    $$(".ring").forEach((r) => r.classList.add("sweep"));
    if (lastStats) renderStats(lastStats);
    clearTimeout(sweepDone);
    sweepDone = setTimeout(() => $$(".ring").forEach((r) => r.classList.remove("sweep")), 1600);
  }));
}
async function pollStats() {
  try {
    lastStats = await Gen.api("/api/stats");
    renderStats(lastStats);
  } catch { /* server not up yet */ }
}
pollStats().then(replayRings);
// Not while the app drawer covers home: its full-screen glass would redraw.
setInterval(() => { if ($("#home").classList.contains("active") && $("#drawer").hidden) pollStats(); }, 5000);

function replayHome() {
  const home = $("#home");
  home.classList.remove("replay", "active");
  void home.offsetWidth;
  home.classList.add("active");
  replayRings();
}
window.addEventListener("focus", () => { if ($("#home").classList.contains("active")) replayHome(); });
document.addEventListener("genview", (e) => { if (e.detail === "home") replayRings(); });

/* ---------------- apps ---------------- */
let apps = [], dock = {};
async function loadApps() {
  try {
    const data = await Gen.api("/api/apps");
    apps = data.apps; dock = data.dock;
  } catch { apps = []; dock = {}; }
}
async function launch(id, name) {
  try {
    await Gen.api("/api/launch", { id });
    Gen.toast(`Opening ${name}…`);
  } catch (err) {
    Gen.toast(`Couldn't open ${name}: ${err.message}`);
  }
}
loadApps();

$$(".dock-icon").forEach((btn) => btn.addEventListener("click", () => {
  const open = { camera: Gen.openCamera, browser: Gen.openBrowser, files: Gen.openFiles, terminal: Gen.openTerminal }[btn.dataset.slot];
  open?.();
}));

/* ---------------- drawer ---------------- */
const drawer = $("#drawer"), grid = $("#app-grid"), search = $("#search");
function renderGrid() {
  const q = search.value.trim().toLowerCase();
  const builtins = [
    { name: "Gen Browser", slot: "browser", open: () => Gen.openBrowser() },
    { name: "Gen Camera", slot: "camera", open: () => Gen.openCamera() },
    { name: "Gen Files", slot: "files", open: () => Gen.openFiles() },
    { name: "Gen Terminal", slot: "terminal", open: () => Gen.openTerminal() },
    { name: "Settings", slot: "settings", open: () => Gen.openSettings() },
  ].map((b) => ({ ...b, builtin: true }));
  const list = [...builtins, ...apps].filter((a) => a.name.toLowerCase().includes(q));
  grid.innerHTML = "";
  if (!list.length) { grid.innerHTML = `<div class="empty">No apps match “${search.value}”</div>`; return; }
  list.forEach((a, i) => {
    const b = document.createElement("button");
    b.className = "app press";
    b.style.setProperty("--i", Math.min(i, 24));
    const icon = document.createElement("div");
    icon.className = "icon";
    if (a.builtin) { icon.classList.add("builtin"); icon.innerHTML = $(`[data-slot="${a.slot}"]`).innerHTML; }
    else if (a.icon) { const img = new Image(); img.src = `/api/icon/${encodeURIComponent(a.id)}`; img.alt = ""; img.onerror = () => { icon.textContent = a.name[0]; }; icon.appendChild(img); }
    else icon.textContent = a.name[0];
    const label = document.createElement("span");
    label.textContent = a.name;
    b.append(icon, label);
    b.addEventListener("click", () => {
      closeDrawer();
      if (a.builtin) a.open(); else launch(a.id, a.name);
    });
    grid.appendChild(b);
  });
}
function openDrawer() {
  if (!drawer.hidden) return;
  drawer.hidden = false;
  drawer.classList.remove("closing");
  search.value = "";
  renderGrid();
  loadApps().then(renderGrid);
  requestAnimationFrame(() => GenGlass.scan(drawer));
}
function closeDrawer() {
  if (drawer.hidden) return;
  if (!Gen.animate) { drawer.hidden = true; return; }
  drawer.classList.add("closing");
  setTimeout(() => { drawer.hidden = true; drawer.classList.remove("closing"); }, 260);
}
search.addEventListener("input", renderGrid);
$("#drawer-hint").addEventListener("click", openDrawer);
$("#drawer-close").addEventListener("click", closeDrawer);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { closeDrawer(); $("#power-menu").hidden = true; }
});

// Swipe up on home opens the drawer; swipe down at the top of the grid closes it.
// The grid's position is taken when the finger lands, so scrolling back up to the
// top in one drag doesn't also close the drawer.
// A real touch is followed with touch events: once Chromium starts scrolling
// for the finger it cancels the pointer, so no pointerup would come.
let startY = null, startTarget = null, startGridTop = 0;
function swipeStart(y, target) { startY = y; startTarget = target; startGridTop = grid.scrollTop; }
function swipeEnd(y) {
  if (startY == null) return;
  const dy = y - startY;
  if ($("#home").classList.contains("active")) {
    if (drawer.hidden && dy < -90 && !startTarget.closest("button")) openDrawer();
    else if (!drawer.hidden && dy > 110 && startGridTop <= 0) closeDrawer();
  }
  startY = null;
}
document.addEventListener("pointerdown", (e) => { if (e.pointerType !== "touch") swipeStart(e.clientY, e.target); });
document.addEventListener("pointerup", (e) => { if (e.pointerType !== "touch") swipeEnd(e.clientY); });
document.addEventListener("touchstart", (e) => {
  if (e.touches.length === 1) swipeStart(e.touches[0].clientY, e.target);
  else startY = null;                    // two fingers: not a swipe
}, { passive: true });
document.addEventListener("touchend", (e) => {
  if (e.touches.length === 0 && e.changedTouches.length) swipeEnd(e.changedTouches[0].clientY);
}, { passive: true });
document.addEventListener("touchcancel", () => { startY = null; }, { passive: true });

// A long press (or a two-finger tap) asks for Chromium's page menu, which has
// nothing for Gen OS; keep it only for text boxes and selectable text. Links
// and pictures in the reader would offer to open a second Gen OS window.
const NO_TEXT = /^(checkbox|radio|range|button|submit|reset|color|file|image)$/;
document.addEventListener("contextmenu", (e) => {
  const t = e.target;
  const typed = t.matches?.("textarea") || (t.matches?.("input") && !NO_TEXT.test(t.type));
  const text = t.closest?.(".tm-out, .br-article, .fx-preview-body") && !t.closest("a, img");
  if (!typed && !text) e.preventDefault();
});

/* ---------------- power ---------------- */
$("#power-btn").addEventListener("click", () => { $("#power-menu").hidden = false; GenGlass.scan($("#power-menu")); });
$("#power-menu").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-power]");
  if (!btn && e.target !== e.currentTarget) return;
  $("#power-menu").hidden = true;
  const action = btn?.dataset.power;
  if (!action || action === "cancel") return;
  try {
    const r = await Gen.api("/api/power", { action });
    if (!r.ok) Gen.toast("That only works on the Pi");
  } catch (err) { Gen.toast(err.message); }
});
