// Gen Settings: display, sound, Wi-Fi, keyboard, system, about, diagnostics.
(function () {
  const GB = 1024 ** 3;
  let info = null;

  /* ---------- display ---------- */
  const perf = $("#st-perf"), h24 = $("#st-24h");
  perf.addEventListener("change", () => Gen.setPerf(perf.checked));
  h24.addEventListener("change", () => { localStorage.setItem("genos.clock24", h24.checked ? "1" : "0"); Gen.refreshClock(); });

  const accents = $("#st-accents");
  Object.entries(Gen.ACCENTS).forEach(([name, a]) => {
    const b = document.createElement("button");
    b.className = "swatch press";
    b.style.background = `linear-gradient(180deg, ${a[2]}, ${a[3]})`;
    b.setAttribute("aria-label", name);
    b.addEventListener("click", () => { Gen.setAccent(name); markAccent(); });
    accents.appendChild(b);
  });
  function markAccent() {
    const cur = localStorage.getItem("genos.accent") || "blue";
    $$(".swatch", accents).forEach((b) => b.classList.toggle("on", b.getAttribute("aria-label") === cur));
  }

  let brightTimer = null;
  $("#st-bright").addEventListener("input", (e) => {
    clearTimeout(brightTimer);
    brightTimer = setTimeout(() => Gen.api("/api/settings/brightness", { level: +e.target.value }).catch((err) => Gen.toast(err.message)), 120);
  });

  /* ---------- sound ---------- */
  let volTimer = null;
  const sendVolume = () => Gen.api("/api/settings/volume", { level: +$("#st-vol").value, muted: $("#st-mute").checked }).catch((err) => Gen.toast(err.message));
  $("#st-vol").addEventListener("input", () => { clearTimeout(volTimer); volTimer = setTimeout(sendVolume, 120); });
  $("#st-mute").addEventListener("change", sendVolume);

  /* ---------- Wi-Fi ---------- */
  const bars = (s) => s > 75 ? "▂▄▆█" : s > 50 ? "▂▄▆" : s > 25 ? "▂▄" : "▂";
  async function loadWifi() {
    const box = $("#st-wifi");
    box.innerHTML = '<div class="st-row st-muted">Looking for networks…</div>';
    try {
      const r = await Gen.api("/api/wifi");
      if (!r.available) { box.innerHTML = '<div class="st-row st-muted">Wi-Fi control isn\'t available on this device.</div>'; return; }
      if (r.off) {
        box.innerHTML = '<div class="st-row"><span>Wi-Fi is turned off</span><button class="pill-btn press" id="st-wifi-on" type="button">Turn on</button></div>';
        $("#st-wifi-on").addEventListener("click", async () => {
          box.innerHTML = '<div class="st-row st-muted">Turning Wi-Fi on…</div>';
          try { const t = await Gen.api("/api/wifi/radio", { on: true }); if (t.ok === false) Gen.toast(t.message || "Couldn't turn Wi-Fi on"); }
          catch (err) { Gen.toast(err.message); }
          setTimeout(loadWifi, 2500);  // give the radio a moment to find networks
        });
        return;
      }
      if (!r.networks.length) { box.innerHTML = `<div class="st-row st-muted">${r.message || "No networks found."}</div>`; return; }
      box.innerHTML = "";
      r.networks.forEach((n) => {
        const row = document.createElement("button");
        row.className = "st-row st-btn press" + (n.active ? " active" : "");
        row.innerHTML = `<span class="st-net"></span><span class="st-meta">${n.active ? "Connected · " : ""}${n.secure ? "🔒 " : ""}<span class="bars">${bars(n.signal)}</span></span>`;
        row.querySelector(".st-net").textContent = n.ssid;
        row.addEventListener("click", () => !n.active && connect(n));
        box.appendChild(row);
      });
    } catch (err) { box.innerHTML = `<div class="st-row st-muted">Couldn't list networks: ${err.message}</div>`; }
  }
  function askPassword(ssid) {
    return new Promise((resolve) => {
      const sheet = $("#st-ask"), input = $("#st-ask-input");
      $("#st-ask-title").textContent = `Password for ${ssid}`;
      input.value = "";
      sheet.hidden = false;
      GenGlass.scan(sheet);
      setTimeout(() => input.focus(), 60);
      const done = (v) => { sheet.hidden = true; resolve(v); };
      $("#st-ask-form").onsubmit = (e) => { e.preventDefault(); done(input.value); };
      $("#st-ask-cancel").onclick = () => done(null);
    });
  }
  async function connect(n) {
    let password = "";
    if (n.secure) { password = await askPassword(n.ssid); if (password === null) return; }
    Gen.toast(`Connecting to ${n.ssid}…`);
    try { const r = await Gen.api("/api/wifi/connect", { ssid: n.ssid, password }); Gen.toast(r.message || "Connected"); loadWifi(); }
    catch (err) { Gen.toast(err.message); }
  }
  $("#st-wifi-refresh").addEventListener("click", loadWifi);

  /* ---------- keyboard ---------- */
  function markKb() { $$("#st-kb button").forEach((b) => b.classList.toggle("on", b.dataset.v === GenKeyboard.mode())); }
  $$("#st-kb button").forEach((b) => b.addEventListener("click", () => { GenKeyboard.setMode(b.dataset.v); markKb(); }));

  /* ---------- touch ---------- */
  $("#st-touch").addEventListener("change", async (e) => {
    const sw = e.target, real = sw.checked;
    sw.disabled = true;                      // one change at a time
    try {
      const r = await Gen.api("/api/settings/touch", { real });
      if (r.ok === false) { sw.checked = !real; Gen.toast(r.message || "Couldn't change touch"); }
      else Gen.toast(r.message || (real ? "Real touch on" : "Touch works like a mouse"));
    } catch (err) { sw.checked = !real; Gen.toast(err.message); }
    finally { sw.disabled = false; }
  });

  /* ---------- system ---------- */
  $("#st-autostart").addEventListener("change", async (e) => {
    try { await Gen.api("/api/settings/autostart", { on: e.target.checked }); Gen.toast(e.target.checked ? "Gen OS will open at login" : "Gen OS won't open at login"); }
    catch (err) { e.target.checked = !e.target.checked; Gen.toast(err.message); }
  });
  $$("#settings [data-power]").forEach((b) => b.addEventListener("click", async () => {
    const action = b.dataset.power;
    if (action !== "exit" && !confirmTap(b)) return;
    try { const r = await Gen.api("/api/power", { action }); if (!r.ok) Gen.toast("That only works on the Pi"); }
    catch (err) { Gen.toast(err.message); }
  }));
  // Restart and Shut down need a second tap within 3 seconds.
  function confirmTap(b) {
    if (b.dataset.armed) { delete b.dataset.armed; b.textContent = b.dataset.label; return true; }
    b.dataset.label = b.textContent;
    b.dataset.armed = "1";
    b.textContent = `Tap again to ${b.dataset.label.toLowerCase()}`;
    setTimeout(() => { if (b.dataset.armed) { delete b.dataset.armed; b.textContent = b.dataset.label; } }, 3000);
    return false;
  }

  /* ---------- software update ---------- */
  function renderUpdate(u) {
    const sub = $("#st-upd-sub"), btn = $("#st-upd-install");
    $("#st-upd-text").firstChild.textContent = `Gen OS ${u.current}`;
    btn.hidden = !(u.available && u.canInstall) || ["downloading", "installing"].includes(u.status);
    if (["downloading", "installing"].includes(u.status)) sub.textContent = u.message;
    else if (u.status === "failed") sub.textContent = u.message;
    else if (u.available) sub.textContent = u.canInstall ? `Version ${u.latest} is available` : `Version ${u.latest} is available (installs on the Pi only)`;
    else if (u.latest) sub.textContent = "Up to date";
    else sub.textContent = u.message || "Couldn't check yet";
  }
  async function checkUpdate(force) {
    $("#st-upd-sub").textContent = "Checking…";
    try { renderUpdate(await Gen.api(`/api/update${force ? "?force=1" : ""}`)); }
    catch (err) { $("#st-upd-sub").textContent = err.message; }
  }
  $("#st-upd-check").addEventListener("click", () => checkUpdate(true));
  $("#st-upd-install").addEventListener("click", () => Gen.installUpdate());
  $("#st-upd-auto").addEventListener("change", (e) => localStorage.setItem("genos.autoupdate", e.target.checked ? "1" : "0"));
  Gen.renderUpdate = renderUpdate;

  /* ---------- about ---------- */
  function renderAbout() {
    const s = info.stats, up = info.uptime;
    const rows = [
      ["Gen OS", `${Gen.version}${info.version !== Gen.version ? ` (service ${info.version})` : ""}`],
      ["Device", s.model || "Unknown"],
      ["System", info.os],
      ["Up for", up == null ? "—" : up > 86400 ? `${Math.floor(up / 86400)} d ${Math.floor(up % 86400 / 3600)} h` : `${Math.floor(up / 3600)} h ${Math.floor(up % 3600 / 60)} min`],
      ["Memory", `${(s.ramUsed / GB).toFixed(1)} of ${(s.ramTotal / GB).toFixed(1)} GB used`],
      ["Storage", `${(s.diskFree / GB).toFixed(0)} of ${(s.diskTotal / GB).toFixed(0)} GB free`],
      ["Temperature", s.temperature == null ? "—" : `${s.temperature} °C`],
    ];
    const box = $("#st-about");
    box.innerHTML = "";
    rows.forEach(([k, v]) => {
      const r = document.createElement("div");
      r.className = "st-row";
      r.innerHTML = "<span></span><span class=\"st-meta\"></span>";
      r.children[0].textContent = k; r.children[1].textContent = v;
      box.appendChild(r);
    });
  }

  /* ---------- diagnostics ---------- */
  $("#st-diag-run").addEventListener("click", async () => {
    const box = $("#st-diag");
    box.innerHTML = '<div class="st-row st-muted">Checking…</div>';
    try {
      const r = await Gen.api("/api/diagnostics");
      box.innerHTML = "";
      r.checks.forEach((c) => {
        const row = document.createElement("div");
        row.className = "st-row";
        row.innerHTML = `<span><b class="${c.ok ? "ok" : "bad"}">${c.ok ? "✓" : "✕"}</b> <i></i><small></small></span>`;
        row.querySelector("i").textContent = c.name;
        row.querySelector("small").textContent = c.detail;
        box.appendChild(row);
      });
    } catch (err) {
      box.innerHTML = `<div class="st-row"><span><b class="bad">✕</b> Gen OS service<small>${err.message}</small></span></div>`;
    }
  });

  /* ---------- open ---------- */
  Gen.openSettings = async () => {
    Gen.show("settings");
    perf.checked = document.body.classList.contains("perf");
    h24.checked = localStorage.getItem("genos.clock24") === "1";
    markAccent(); markKb();
    $("#st-upd-auto").checked = localStorage.getItem("genos.autoupdate") !== "0";
    checkUpdate(false);
    try {
      info = await Gen.api("/api/settings");
      $("#st-autostart").checked = info.autostart;
      const t = info.touch || {};
      $("#st-touch-row").hidden = !t.available;
      $("#st-touch").checked = !!t.real;
      const v = info.volume;
      $("#st-sound").hidden = false;
      if (v.available) { $("#st-vol").value = v.level; $("#st-mute").checked = v.muted; $("#st-vol").disabled = $("#st-mute").disabled = false; }
      else { $("#st-vol").disabled = $("#st-mute").disabled = true; }
      const b = info.brightness;
      $("#st-bright-row").hidden = !(b.available && b.writable);
      if (b.available) $("#st-bright").value = b.level;
      renderAbout();
      loadWifi();
    } catch (err) { Gen.toast(`Settings: ${err.message}`); }
  };
  $("#settings-btn").addEventListener("click", () => Gen.openSettings());
})();
