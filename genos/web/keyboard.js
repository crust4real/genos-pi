// Gen Keyboard: an on-screen keyboard for touchscreens with no keyboard attached.
// Mode (Settings > Keyboard & touch): "auto" shows it for text boxes until a real key is
// pressed, "always" for any focus, "off" never (use a real keyboard or the Pi's own).
// Auto can't wait for a finger: a touchscreen left in labwc's mouseEmulation
// sends mouse events, so a tap there looks exactly like a mouse click.
// With real touch (what Gen OS's installer sets up), a key is typed on
// pointerdown and the touch is consumed, so lifting the finger after ⌄ or ⏎
// (which hide the keyboard) can't tap whatever was underneath.
(function () {
  const LAYOUTS = {
    abc: [
      [..."qwertyuiop"],
      [..."asdfghjkl"],
      ["⇧", ..."zxcvbnm", "⌫"],
      ["123", ",", "space", ".", "⏎", "⌄"],
    ],
    sym: [
      [..."1234567890"],
      [..."-/:;()$&@\""],
      ["#+=", ..."._,?!'", "⌫"],
      ["abc", "~", "space", "|", "⏎", "⌄"],
    ],
    more: [
      [..."[]{}#%^*+="],
      [..."_\\|~<>€£¥•"],
      ["123", ..."`.,?!'", "⌫"],
      ["abc", "/", "space", ":", "⏎", "⌄"],
    ],
  };
  const TEXT_TYPES = new Set(["text", "search", "password", "url", "email", "tel", ""]);

  const kb = document.createElement("div");
  kb.id = "osk";
  kb.className = "glass osk";
  kb.hidden = true;
  document.body.appendChild(kb);

  let layout = "abc", shift = false, target = null, realKeyboard = false;
  const mode = () => localStorage.getItem("genos.kb") || "auto";

  function render() {
    kb.innerHTML = "";
    LAYOUTS[layout].forEach((row) => {
      const r = document.createElement("div");
      r.className = "osk-row";
      row.forEach((k) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "osk-key";
        b.dataset.k = k;
        const special = { "⇧": "shift", "⌫": "back", "123": "mode", "abc": "mode", "#+=": "mode", "space": "space", "⏎": "enter", "⌄": "hide" }[k];
        if (special) b.classList.add("k-" + special);
        if (k === "⇧" && shift) b.classList.add("on");
        b.textContent = k === "space" ? "space" : (shift && k.length === 1 ? k.toUpperCase() : k);
        r.appendChild(b);
      });
      kb.appendChild(r);
    });
  }

  function isText(el) {
    return el && ((el.tagName === "INPUT" && TEXT_TYPES.has(el.type)) || el.tagName === "TEXTAREA") && !el.readOnly && !el.disabled;
  }

  function show(el) {
    target = el;
    el.inputMode = "none"; // keep the system keyboard from also popping up
    if (!kb.hidden) return;
    layout = "abc"; shift = false;
    render();
    kb.hidden = false;
    document.body.classList.add("kb-open");
    document.documentElement.style.setProperty("--kb-h", kb.offsetHeight + "px");
    requestAnimationFrame(() => { GenGlass.scan(kb); el.scrollIntoView({ block: "nearest" }); });
  }

  function hide() {
    if (kb.hidden) return;
    kb.hidden = true;
    document.body.classList.remove("kb-open");
    document.documentElement.style.setProperty("--kb-h", "0px");
  }

  document.addEventListener("focusin", (e) => {
    const el = e.target;
    if (!isText(el)) return;
    const m = mode();
    if (m === "always" || (m === "auto" && !realKeyboard)) show(el);
    else if (el.inputMode === "none") el.inputMode = "";
  });
  document.addEventListener("focusout", () => {
    setTimeout(() => { if (!isText(document.activeElement)) hide(); }, 120);
  });
  // A real key press means a keyboard is plugged in: step aside in auto mode.
  document.addEventListener("keydown", (e) => {
    if (e.isTrusted && e.key.length === 1 && mode() === "auto") { realKeyboard = true; hide(); }
  });

  function insert(text) {
    const el = target;
    if (!el) return;
    const s = el.selectionStart ?? el.value.length, end = el.selectionEnd ?? s;
    el.setRangeText(text, s, end, "end");
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function backspace() {
    const el = target;
    if (!el) return;
    const s = el.selectionStart ?? el.value.length, end = el.selectionEnd ?? s;
    if (s === end && s > 0) el.setRangeText("", s - 1, s, "end");
    else if (s !== end) el.setRangeText("", s, end, "end");
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }

  let repeat = null;
  // Real touch: no click, long press or two-finger tap may come out of a key
  // press (each would land on the page once the keyboard hides, or open
  // Chromium's menu while ⌫ repeats). Pointer events still come, and type.
  kb.addEventListener("touchstart", (e) => e.preventDefault(), { passive: false });
  kb.addEventListener("contextmenu", (e) => e.preventDefault());
  kb.addEventListener("pointerdown", (e) => {
    e.preventDefault(); // keep focus in the text box
    // A finger is held by the key it landed on; let it go, so sliding off the
    // keyboard ends a ⌫ repeat as it does with a mouse.
    if (e.pointerType === "touch" && e.target.hasPointerCapture?.(e.pointerId)) e.target.releasePointerCapture(e.pointerId);
    const key = e.target.closest(".osk-key");
    if (!key || !target) return;
    key.classList.add("down");
    const k = key.dataset.k;
    if (k === "⌫") {
      backspace();
      clearInterval(repeat);
      const start = Date.now();
      repeat = setInterval(() => { if (Date.now() - start > 400) backspace(); }, 60);
      return;
    }
    if (k === "⇧") { shift = !shift; render(); return; }
    if (k === "123" || k === "abc" || k === "#+=") { layout = k === "123" ? "sym" : k === "#+=" ? "more" : "abc"; render(); return; }
    if (k === "⌄") { target.blur(); hide(); return; }
    if (k === "⏎") {
      if (target.form) target.form.requestSubmit();
      else target.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      return;
    }
    insert(k === "space" ? " " : shift ? k.toUpperCase() : k);
    if (shift) { shift = false; render(); }
  });
  const release = () => { clearInterval(repeat); kb.querySelectorAll(".down").forEach((b) => b.classList.remove("down")); };
  kb.addEventListener("pointerup", release);
  kb.addEventListener("pointerleave", release);
  kb.addEventListener("pointercancel", release);

  window.GenKeyboard = { hide, mode, hasRealKeyboard: () => realKeyboard, setMode(m) { localStorage.setItem("genos.kb", m); realKeyboard = false; if (m === "off") hide(); } };
})();
