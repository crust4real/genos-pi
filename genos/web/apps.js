// Built-in apps: Gen Browser (start page), Gen Files, Gen Terminal.
(function () {
  $$(".back-home").forEach((b) => b.addEventListener("click", () => Gen.show("home")));

  /* ================= Browser ================= */
  // Search results and pages are fetched by Gen OS's server and shown here as
  // clean text, links and pictures. Sites that need their own scripts (video,
  // maps, sign-ins) open in the full browser with the ↗ button.
  const TILES = [
    ["YouTube", "https://www.youtube.com", "#FF3B30", true],
    ["Wikipedia", "https://en.wikipedia.org/wiki/Main_Page", "#9A9CA8", false],
    ["BBC News", "https://www.bbc.com/news", "#BB1919", false],
    ["GitHub", "https://github.com/explore", "#6E5BFF", false],
    ["Pi Docs", "https://www.raspberrypi.com/documentation/", "#C51A4A", true],
    ["Maps", "https://www.openstreetmap.org", "#2BB673", true],
  ];
  const recentKey = "genos.recent";
  const recent = () => JSON.parse(localStorage.getItem(recentKey) || "[]");
  const page = $("#br-page"), addr = $("#br-addr");
  let navHistory = [], hIndex = -1, current = null, loadToken = 0;

  function parseInput(text) {
    const t = text.trim();
    if (!t) return null;
    if (/^https?:\/\//i.test(t)) return { type: "read", url: t };
    if (/^[\w-]+(\.[\w-]+)+(:\d+)?(\/\S*)?$/.test(t) && !/\s/.test(t)) return { type: "read", url: "https://" + t };
    return { type: "search", q: t };
  }

  function remember(entry, label) {
    const key = entry.type === "search" ? "q:" + entry.q : entry.url;
    const list = [{ key, entry, label }, ...recent().filter((x) => x.key !== key)].slice(0, 8);
    localStorage.setItem(recentKey, JSON.stringify(list));
  }

  function navigate(entry, push = true) {
    if (push) { navHistory = navHistory.slice(0, hIndex + 1); navHistory.push(entry); hIndex = navHistory.length - 1; }
    current = entry;
    $("#br-start").hidden = true;
    page.hidden = false;
    $("#browser").classList.add("browsing");
    addr.value = entry.type === "search" ? entry.q : entry.url;
    GenKeyboard.hide();
    document.activeElement?.blur?.();
    page.scrollTop = 0;
    if (entry.type === "search") runSearch(entry); else readPage(entry);
  }

  function showStart() {
    current = null; navHistory = []; hIndex = -1;
    $("#br-start").hidden = false;
    page.hidden = true;
    page.innerHTML = "";
    $("#browser").classList.remove("browsing");
    addr.value = "";
    renderRecent();
  }

  function status(text) {
    page.innerHTML = "";
    const d = document.createElement("div");
    d.className = "br-status";
    d.innerHTML = '<span class="spinner"></span><span></span>';
    d.lastChild.textContent = text;
    page.appendChild(d);
  }

  function failure(msg, url) {
    page.innerHTML = "";
    const card = document.createElement("div");
    card.className = "glass br-card br-error";
    card.innerHTML = "<b>Couldn't show this here</b><p></p>";
    card.querySelector("p").textContent = msg;
    if (url) card.appendChild(extButton(url, "Open in the full browser"));
    page.appendChild(card);
    GenGlass.scan(page);
  }

  function extButton(url, label) {
    const b = document.createElement("button");
    b.className = "pill-btn press";
    b.textContent = label;
    b.addEventListener("click", () => openExternal(url));
    return b;
  }

  async function openExternal(url) {
    try { await Gen.api("/api/browse", { url }); Gen.toast("Opening in the full browser…"); }
    catch (err) { Gen.toast(`Couldn't open the browser: ${err.message}`); }
  }

  async function runSearch(entry) {
    const token = ++loadToken;
    status(`Searching for “${entry.q}”…`);
    let data;
    try { data = await Gen.api(`/api/search?q=${encodeURIComponent(entry.q)}`); }
    catch (err) { if (token === loadToken) failure(err.message); return; }
    if (token !== loadToken) return;
    remember(entry, entry.q);
    page.innerHTML = "";
    const head = document.createElement("div");
    head.className = "br-results-head";
    head.textContent = data.results.length ? `Results from ${data.source}` : `No results for “${entry.q}”`;
    page.appendChild(head);
    data.results.forEach((r, i) => {
      const card = document.createElement("div");
      card.className = "glass br-card br-result";
      card.style.setProperty("--i", Math.min(i, 12));
      card.innerHTML = `<button class="br-result-main"><span class="br-host"></span><b></b><p></p></button>
        <button class="br-result-ext press" aria-label="Open in the full browser"><svg viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg></button>`;
      card.querySelector(".br-host").textContent = r.host;
      card.querySelector("b").textContent = r.title;
      card.querySelector("p").textContent = r.snippet;
      card.querySelector(".br-result-main").addEventListener("click", () => navigate({ type: "read", url: r.url }));
      card.querySelector(".br-result-ext").addEventListener("click", () => openExternal(r.url));
      page.appendChild(card);
    });
    GenGlass.scan(page);
  }

  function runsTo(el, runs) {
    runs.forEach((r) => {
      if (r.href) {
        const a = document.createElement("a");
        a.textContent = r.t;
        a.href = "#";
        a.addEventListener("click", (e) => { e.preventDefault(); navigate({ type: "read", url: r.href }); });
        el.appendChild(a);
      } else el.appendChild(document.createTextNode(r.t));
    });
  }

  async function readPage(entry) {
    const token = ++loadToken;
    status("Loading the page…");
    let d;
    try { d = await Gen.api(`/api/read?url=${encodeURIComponent(entry.url)}`); }
    catch (err) { if (token === loadToken) failure(err.message, entry.url); return; }
    if (token !== loadToken) return;
    entry.url = d.url;
    addr.value = d.url;
    remember(entry, d.title);
    page.innerHTML = "";
    const art = document.createElement("article");
    art.className = "glass br-card br-article";
    const top = document.createElement("div");
    top.className = "br-article-top";
    top.innerHTML = '<span class="br-host"></span>';
    top.firstChild.textContent = d.host;
    art.appendChild(top);
    if (!d.blocks.some((b) => b.type === "h1")) {
      const h = document.createElement("h1");
      h.textContent = d.title;
      art.appendChild(h);
    }
    if (d.notice) {
      const n = document.createElement("div");
      n.className = "br-notice";
      n.textContent = d.notice;
      n.appendChild(extButton(d.url, "Open in the full browser"));
      art.appendChild(n);
    }
    let list = null;
    d.blocks.forEach((b) => {
      if (b.type !== "li") list = null;
      if (b.type === "img") {
        const img = new Image();
        img.src = b.src; img.alt = b.alt; img.loading = "lazy"; img.referrerPolicy = "no-referrer";
        img.onerror = () => img.remove();
        art.appendChild(img);
        return;
      }
      let el;
      if (b.type === "li") {
        if (!list) { list = document.createElement("ul"); art.appendChild(list); }
        el = document.createElement("li");
        list.appendChild(el);
      } else {
        el = document.createElement({ h1: "h1", h2: "h2", h3: "h3", pre: "pre", quote: "blockquote" }[b.type] || "p");
        art.appendChild(el);
      }
      runsTo(el, b.runs);
    });
    page.appendChild(art);
    GenGlass.scan(page);
  }

  function renderRecent() {
    const box = $("#br-recent");
    box.innerHTML = "";
    const list = recent().filter((r) => r.entry);
    $(".br-recent-wrap").style.display = list.length ? "" : "none";
    list.forEach((r) => {
      const b = document.createElement("button");
      b.className = "br-chip press";
      b.textContent = (r.entry.type === "search" ? "🔍 " : "") + String(r.label).replace(/^https?:\/\/(www\.)?/, "").slice(0, 40);
      b.addEventListener("click", () => navigate(r.entry));
      box.appendChild(b);
    });
  }

  TILES.forEach(([name, url, color, external]) => {
    const b = document.createElement("button");
    b.className = "br-tile press";
    b.innerHTML = `<span class="br-tile-icon" style="background:${color}">${name[0]}</span><span>${name}${external ? " ↗" : ""}</span>`;
    b.addEventListener("click", () => external ? openExternal(url) : navigate({ type: "read", url }));
    $("#br-tiles").appendChild(b);
  });
  $("#br-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const entry = parseInput($("#br-input").value);
    if (entry) { $("#br-input").value = ""; navigate(entry); }
  });
  $("#br-bar").addEventListener("submit", (e) => {
    e.preventDefault();
    const entry = parseInput(addr.value);
    if (entry) navigate(entry);
  });
  $("#br-back").addEventListener("click", () => {
    if (hIndex > 0) { hIndex--; navigate(navHistory[hIndex], false); } else showStart();
  });
  $("#br-ext").addEventListener("click", () => {
    if (!current) return Gen.toast("Search or open a page first");
    openExternal(current.type === "read" ? current.url : "https://duckduckgo.com/?q=" + encodeURIComponent(current.q));
  });
  renderRecent();

  /* ================= Files ================= */
  let cwd = "", hidden = false, menuItem = null;
  const ICONS = {
    folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    image: '<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="2"/><path d="m21 16-5-5-9 9"/>',
    text: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h6"/>',
    video: '<rect x="3" y="5" width="14" height="14" rx="3"/><path d="m17 10 4-2v8l-4-2"/>',
    audio: '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
    archive: '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M12 4v4M12 10v2M12 14v2"/>',
    file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>',
  };
  const join = (a, b) => (a ? a + "/" + b : b);
  const size = (n) => n < 1024 ? n + " B" : n < 1048576 ? (n / 1024).toFixed(0) + " KB" : n < 1073741824 ? (n / 1048576).toFixed(1) + " MB" : (n / 1073741824).toFixed(1) + " GB";

  async function load(path) {
    try {
      const data = await Gen.api(`/api/files?path=${encodeURIComponent(path)}&hidden=${hidden ? 1 : 0}`);
      cwd = data.path;
      render(data);
    } catch (err) {
      Gen.toast(err.message === "Not found" ? "That folder doesn't exist yet" : `Files: ${err.message}`);
      if (path !== "") load("");
    }
  }

  function render(data) {
    const crumbs = $("#fx-crumbs");
    crumbs.innerHTML = "";
    const parts = cwd ? cwd.split("/") : [];
    [["Home", ""], ...parts.map((p, i) => [p, parts.slice(0, i + 1).join("/")])].forEach(([name, path], i, arr) => {
      const b = document.createElement("button");
      b.className = "crumb press" + (i === arr.length - 1 ? " here" : "");
      b.textContent = name;
      b.addEventListener("click", () => load(path));
      crumbs.appendChild(b);
    });
    crumbs.scrollLeft = crumbs.scrollWidth;
    $$(".fx-place").forEach((b) => b.classList.toggle("on", b.dataset.place === cwd));

    const list = $("#fx-list");
    list.innerHTML = "";
    if (!data.items.length) list.innerHTML = '<div class="empty">This folder is empty</div>';
    data.items.forEach((it, i) => {
      const row = document.createElement("div");
      row.className = "fx-row";
      row.style.setProperty("--i", Math.min(i, 20));
      row.innerHTML = `<button class="fx-main press"><span class="fx-icon k-${it.kind}"><svg viewBox="0 0 24 24">${ICONS[it.kind]}</svg></span>
        <span class="fx-name"></span><span class="fx-meta">${it.kind === "folder" ? "" : size(it.size)}</span></button>
        <button class="fx-more press" aria-label="More"><svg viewBox="0 0 24 24"><circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/></svg></button>`;
      row.querySelector(".fx-name").textContent = it.name;
      row.querySelector(".fx-main").addEventListener("click", () => activate(it));
      row.querySelector(".fx-more").addEventListener("click", () => openMenu(it));
      list.appendChild(row);
    });
    $("#fx-status").textContent = `${data.items.length} item${data.items.length === 1 ? "" : "s"} · ${size(data.free)} free`;
  }

  async function activate(it) {
    const path = join(cwd, it.name);
    if (it.kind === "folder") return load(path);
    if (it.kind === "image" || it.kind === "text") return preview(it, path);
    openWithApp(path, it.name);
  }

  async function openWithApp(path, name) {
    try {
      await Gen.api("/api/open", { path });
      Gen.toast(`Opening ${name}…`);
    } catch (err) { Gen.toast(`Couldn't open ${name}: ${err.message}`); }
  }

  async function preview(it, path) {
    const res = await fetch(`/api/file?path=${encodeURIComponent(path)}`, { headers: { "X-GenOS": "1" } });
    if (!res.ok) return openWithApp(path, it.name);
    const body = $("#fx-preview-body");
    body.innerHTML = "";
    if (it.kind === "image") {
      const img = new Image();
      img.src = URL.createObjectURL(await res.blob());
      body.appendChild(img);
    } else {
      const pre = document.createElement("pre");
      pre.textContent = (await res.text()).slice(0, 200000);
      body.appendChild(pre);
    }
    $("#fx-preview-name").textContent = it.name;
    $("#fx-preview").hidden = false;
    GenGlass.scan($("#fx-preview"));
  }
  $("#fx-preview-close").addEventListener("click", () => { $("#fx-preview").hidden = true; });
  $("#fx-preview").addEventListener("click", (e) => { if (e.target === e.currentTarget) e.currentTarget.hidden = true; });

  function openMenu(it) {
    menuItem = it;
    $("#fx-menu-name").textContent = it.name;
    $("#fx-menu").hidden = false;
    GenGlass.scan($("#fx-menu"));
  }
  $("#fx-menu").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-fx]");
    if (!btn && e.target !== e.currentTarget) return;
    $("#fx-menu").hidden = true;
    const it = menuItem, act = btn?.dataset.fx;
    if (!it || !act || act === "cancel") return;
    const path = join(cwd, it.name);
    if (act === "open") return activate(it);
    if (act === "rename") {
      const name = await ask("Rename", it.name);
      if (!name || name === it.name) return;
      try { await Gen.api("/api/files/rename", { path, name }); load(cwd); } catch (err) { Gen.toast(err.message); }
    }
    if (act === "trash") {
      try { await Gen.api("/api/files/trash", { path }); Gen.toast(`Moved ${it.name} to Trash`); load(cwd); }
      catch (err) { Gen.toast(err.message); }
    }
  });

  function ask(title, value = "") {
    return new Promise((resolve) => {
      const sheet = $("#fx-ask"), input = $("#fx-ask-input");
      $("#fx-ask-title").textContent = title;
      input.value = value;
      sheet.hidden = false;
      GenGlass.scan(sheet);
      setTimeout(() => { input.focus(); input.select(); }, 50);
      const done = (v) => { sheet.hidden = true; $("#fx-ask-form").onsubmit = null; $("#fx-ask-cancel").onclick = null; resolve(v); };
      $("#fx-ask-form").onsubmit = (e) => { e.preventDefault(); done(input.value.trim()); };
      $("#fx-ask-cancel").onclick = () => done(null);
    });
  }

  $("#fx-up").addEventListener("click", () => load(cwd.includes("/") ? cwd.slice(0, cwd.lastIndexOf("/")) : ""));
  $("#fx-new").addEventListener("click", async () => {
    const name = await ask("New folder", "New folder");
    if (!name) return;
    try { await Gen.api("/api/files/mkdir", { path: cwd, name }); load(cwd); } catch (err) { Gen.toast(err.message); }
  });
  $("#fx-hidden").addEventListener("click", (e) => {
    hidden = !hidden;
    e.currentTarget.classList.toggle("on", hidden);
    e.currentTarget.setAttribute("aria-pressed", hidden);
    load(cwd);
  });
  $$(".fx-place").forEach((b) => b.addEventListener("click", () => load(b.dataset.place)));

  /* ================= Terminal ================= */
  let sid = null, offset = 0, gen = 0;
  let lines = [""], col = 0;
  const out = $("#tm-out"), input = $("#tm-input");
  const history = [];
  let histPos = 0;

  // A small text terminal: handles \r, \n, backspace and drops colour and
  // cursor escape codes. Enough for a shell; full-screen apps need a desktop terminal.
  function feed(text) {
    text = text.replace(/\x1b\][^\x07\x1b]*(\x07|\x1b\\)/g, "").replace(/\x1b\[[0-9;?]*[ -/]*[@-~]/g, "").replace(/\x1b[()][A-Za-z0-9]|\x1b[=>78]/g, "");
    for (const ch of text) {
      if (ch === "\n") { lines.push(""); col = 0; }
      else if (ch === "\r") col = 0;
      else if (ch === "\b") col = Math.max(0, col - 1);
      else if (ch === "\x07" || ch < " " && ch !== "\t") continue;
      else {
        const l = lines[lines.length - 1];
        lines[lines.length - 1] = l.slice(0, col) + ch + l.slice(col + 1);
        col++;
      }
    }
    if (lines.length > 2000) lines = lines.slice(-2000);
    const atBottom = out.scrollTop + out.clientHeight >= out.scrollHeight - 30;
    out.textContent = lines.join("\n");
    if (atBottom) out.scrollTop = out.scrollHeight;
    // Hide what you type when the shell asks for a password (sudo, ssh).
    input.type = /pass(word|phrase)[^\n]*:\s*$/i.test(lines[lines.length - 1]) ? "password" : "text";
  }

  async function poll(myGen) {
    while (myGen === gen && sid) {
      try {
        const r = await Gen.api(`/api/term/read?id=${sid}&offset=${offset}`);
        if (myGen !== gen) return;
        if (r.data) feed(r.data);
        offset = r.offset;
        if (!r.alive) { feed("\n[session ended — tap New]\n"); sid = null; return; }
      } catch {
        if (myGen !== gen) return;
        feed("\n[session ended — tap New]\n");
        sid = null;
        return;
      }
    }
  }

  async function startTerm() {
    if (sid) Gen.api("/api/term/close", { id: sid }).catch(() => {});
    gen++; sid = null; offset = 0; lines = [""]; col = 0; out.textContent = "";
    try {
      const r = await Gen.api("/api/term/start", {});
      sid = r.id;
      poll(gen);
    } catch (err) { feed(`Couldn't start a shell: ${err.message}\n`); }
  }

  async function send(data) {
    if (!sid) await startTerm();
    try { await Gen.api("/api/term/write", { id: sid, data }); } catch { /* poll reports it */ }
  }

  $("#tm-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const cmd = input.value;
    if (cmd.trim()) { history.push(cmd); }
    histPos = history.length;
    input.value = "";
    send(cmd + "\n");
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      e.preventDefault();
      histPos = Math.min(history.length, Math.max(0, histPos + (e.key === "ArrowUp" ? -1 : 1)));
      input.value = history[histPos] || "";
    } else if (e.key === "c" && e.ctrlKey && !input.selectionEnd) { e.preventDefault(); send("\x03"); }
  });
  $$(".tm-key").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.key === "ctrlc") send("\x03");
    if (b.dataset.key === "up" && history.length) { histPos = Math.max(0, histPos - 1); input.value = history[histPos]; }
    input.focus();
  }));
  $("#tm-new").addEventListener("click", startTerm);

  /* ================= wiring ================= */
  Gen.openBrowser = () => { Gen.show("browser"); if (!current) showStart(); };
  Gen.openFiles = () => { Gen.show("files"); load(cwd); };
  Gen.openTerminal = () => {
    Gen.show("terminal");
    if (!sid) startTerm();
    setTimeout(() => input.focus(), 300);
  };
})();
