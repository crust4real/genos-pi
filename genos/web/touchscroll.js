// Drag to scroll. A Pi touchscreen left in labwc's mouseEmulation sends mouse
// events instead of touch, and Chromium never scrolls on a mouse drag, so lists
// like Settings, the app drawer and Files couldn't be scrolled with a finger.
// This turns a drag on a scrollable area into scrolling, with a little
// momentum. It follows mouse events, not pointer events: on the Pi, Chromium
// reports such a drag's press and release as a mouse but the moves in between
// as a pen with another pointer id. Real touch drags (what Gen OS's installer
// sets up) send no mouse moves, so they are left to Chromium's own scrolling,
// except on a slider: see the touch handlers at the end.
(function () {
  // Places that keep a press for themselves: text boxes, pickers, the keyboard.
  const SKIP = "textarea, select, [contenteditable=''], [contenteditable='true'], .osk, .compare, [data-no-drag]";
  // Inputs that aren't typed in: a drag that starts on one may still scroll.
  const NOT_TEXT = new Set(["checkbox", "radio", "range", "button", "submit", "reset", "color", "file", "image"]);
  const START = 8;          // px a press may wander and still count as a tap
  const FRICTION = 0.94;    // momentum kept per 16 ms frame
  const MAX_SPEED = 3;      // px per ms (a full flick glides about 800 px)
  const THUMB = 22;         // slider thumb width in styles.css
  let drag = null, glide = 0, glideEl = null, swallowClick = false, stopTap = false;
  // Set by a finger that lands on a gliding list (the glide is stopped right
  // there), so that touch's tap only stops the list (see press).
  let touchStoppedGlide = false;

  function canScroll(el, axis) {
    const s = getComputedStyle(el);
    const overflow = axis === "y" ? s.overflowY : s.overflowX;
    if (!/(auto|scroll)/.test(overflow)) return false;
    return axis === "y" ? el.scrollHeight > el.clientHeight + 1 : el.scrollWidth > el.clientWidth + 1;
  }

  function scrollerFor(el) {
    for (; el && el !== document.documentElement; el = el.parentElement) {
      const y = canScroll(el, "y"), x = canScroll(el, "x");
      if (x || y) return { el, x, y };
    }
    return null;
  }

  function skip(el) {
    if (el.closest(SKIP)) return true;
    const input = el.closest("input");
    return !!input && !NOT_TEXT.has(input.type);
  }

  // Text you can select (Terminal output, the reader, file previews).
  function selectable(el, stop) {
    for (; el && el !== stop.parentElement; el = el.parentElement) {
      const u = getComputedStyle(el).userSelect;
      if (u === "text" || u === "all") return true;
      if (u === "none") return false;
    }
    return false;
  }

  // Move a slider to where the finger is, as Chromium's own slider would.
  function setRange(input, clientX) {
    const r = input.getBoundingClientRect();
    const min = input.min === "" ? 0 : +input.min, max = input.max === "" ? 100 : +input.max;
    const f = Math.max(0, Math.min(1, (clientX - r.left - THUMB / 2) / Math.max(1, r.width - THUMB)));
    const before = input.value;
    input.value = String(min + f * (max - min));  // the input rounds it to its step
    if (input.value !== before) input.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function stopGlide() { cancelAnimationFrame(glide); glide = 0; }

  // What the press we cancelled (to keep Gen Keyboard up) would have done on a
  // tap: move focus to what was tapped, or out of the text box, so a tap still
  // puts the keyboard away.
  function focusLikeATap(target) {
    const f = target.closest("input, textarea, select, button, a[href], [tabindex], [contenteditable=''], [contenteditable='true']");
    if (f && !f.matches(":disabled")) f.focus({ preventScroll: true });
    else if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
  }

  function press(e) {
    // A tap on a list that is still gliding only stops it. With real touch the
    // touchstart has already stopped the glide by the time this mousedown comes.
    const fromTouch = !!(e.sourceCapabilities && e.sourceCapabilities.firesTouchEvents);
    stopTap = (fromTouch && touchStoppedGlide) || (glide !== 0 && !!glideEl && glideEl.contains(e.target));
    touchStoppedGlide = false;
    stopGlide();
    end();
    if (e.button !== 0 || skip(e.target)) return;
    const sc = scrollerFor(e.target);
    if (!sc) return;
    // Once a real keyboard has been used there is likely a real mouse: let it select text.
    if (window.GenKeyboard && GenKeyboard.hasRealKeyboard() && selectable(e.target, sc.el)) return;
    const range = e.target.closest("input[type=range]:not(:disabled)");
    const fromPointer = e.type === "pointerdown";
    // With Gen Keyboard up, keep the text box focused so scrolling doesn't close
    // the keyboard (a plain tap still does: see finish).
    const keptFocus = !fromPointer && document.body.classList.contains("kb-open");
    drag = { ...sc, x0: e.clientX, y0: e.clientY, top: sc.el.scrollTop, left: sc.el.scrollLeft,
      moving: false, sliding: false, samples: [], range, rangeStart: range && range.value, fromPointer, keptFocus };
    // A slider waits to see which way the finger goes, so starting a scroll on
    // Volume doesn't change it. (Never on a pointerdown: that would cancel the
    // mouse moves this follows.)
    if (!fromPointer && (range || keptFocus)) e.preventDefault();
  }
  document.addEventListener("mousedown", press, true);
  // Chromium sends no mousedown for a disabled control (Volume on a Pi with no
  // sound card), only the moves after it, so start such a drag from the pointer.
  document.addEventListener("pointerdown", (e) => {
    if (e.pointerType === "mouse" && e.target.matches?.(":disabled")) press(e);
  }, true);
  // ...and no mouseup when a press ends on one, however it started. Finishing on
  // the pointerup covers both; the mouseup that may follow then finds no drag.
  document.addEventListener("pointerup", (e) => {
    if (drag && e.pointerType === "mouse") finish(e);
  }, true);

  document.addEventListener("mousemove", (e) => {
    if (!drag) return;
    if (!(e.buttons & 1)) { end(); return; }  // button released outside the window
    const dx = e.clientX - drag.x0, dy = e.clientY - drag.y0;
    if (!drag.moving) {
      const ax = Math.abs(dx), ay = Math.abs(dy);
      if (drag.range && ax >= START && ax > ay) drag.sliding = true;  // along the slider: move it
      else if ((drag.y ? ay : 0) + (drag.x ? ax : 0) < START) return;
      drag.moving = true;
      document.body.classList.add("drag-scrolling");
      window.getSelection()?.removeAllRanges();
    }
    e.preventDefault();
    if (drag.sliding) { setRange(drag.range, e.clientX); return; }
    if (drag.y) drag.el.scrollTop = drag.top - dy;
    if (drag.x) drag.el.scrollLeft = drag.left - dx;
    drag.samples.push({ t: e.timeStamp, x: e.clientX, y: e.clientY });
    if (drag.samples.length > 6) drag.samples.shift();
  }, true);

  // Pictures and links would otherwise be picked up and dragged instead.
  document.addEventListener("dragstart", (e) => { if (drag) e.preventDefault(); }, true);

  function end() {
    const d = drag;
    drag = null;
    if (d && d.moving) document.body.classList.remove("drag-scrolling");
    return d;
  }

  function finish(e) {
    const d = end();
    const stopped = stopTap;
    stopTap = false;
    if (stopped || (d && d.moving)) {
      swallowClick = true;  // the click that ends a drag or stops a glide is not a tap
      setTimeout(() => { swallowClick = false; }, 0);
    }
    if (!d) return;
    if (d.keptFocus && !d.moving && !stopped) focusLikeATap(e.target);
    if (d.range) {
      if (!d.moving && !stopped) setRange(d.range, e.clientX);  // a tap sets the slider there
      if (d.range.value !== d.rangeStart) d.range.dispatchEvent(new Event("change", { bubbles: true }));
    }
    if (!d.moving || d.sliding) return;
    glideFrom(d, e.timeStamp);
  }

  // Momentum from the last ~100 ms of movement.
  function glideFrom(d, now0) {
    const recent = d.samples.filter((s) => now0 - s.t < 100);
    if (recent.length < 2) return;
    const a = recent[0], b = recent[recent.length - 1], dt = Math.max(1, b.t - a.t);
    // px per ms, capped: touch-to-mouse conversion can report a jump as a huge speed.
    const cap = (v) => Math.max(-MAX_SPEED, Math.min(MAX_SPEED, v));
    let vx = d.x ? cap((b.x - a.x) / dt) : 0, vy = d.y ? cap((b.y - a.y) / dt) : 0;
    let last = performance.now();
    const step = (now) => {
      const ms = Math.min(48, now - last);
      last = now;
      const before = [d.el.scrollLeft, d.el.scrollTop];
      d.el.scrollLeft -= vx * ms;
      d.el.scrollTop -= vy * ms;
      const keep = Math.pow(FRICTION, ms / 16);
      vx *= keep; vy *= keep;
      const stuck = before[0] === d.el.scrollLeft && before[1] === d.el.scrollTop;
      glide = !stuck && Math.abs(vx) + Math.abs(vy) > 0.02 ? requestAnimationFrame(step) : 0;
    };
    if (Math.abs(vx) + Math.abs(vy) > 0.15) { glideEl = d.el; glide = requestAnimationFrame(step); }
  }
  document.addEventListener("mouseup", finish, true);
  window.addEventListener("blur", end);  // a window switch mid-drag never sends the mouseup

  window.addEventListener("click", (e) => {
    if (swallowClick) { e.preventDefault(); e.stopPropagation(); swallowClick = false; }
  }, true);

  // When a list last scrolled (Chromium's own fling, or a glide of ours), so
  // a finger that lands to stop a moving list isn't taken as a tap.
  let lastScroll = { el: null, t: -Infinity }, stopTouch = false;
  document.addEventListener("scroll", (e) => { lastScroll = { el: e.target, t: e.timeStamp }; }, { capture: true, passive: true });
  document.addEventListener("touchstart", (e) => {
    const gliding = glide !== 0 && !!glideEl && glideEl.contains(e.target);
    stopTouch = gliding || (!!lastScroll.el?.contains?.(e.target) && e.timeStamp - lastScroll.t < 100);
    touchStoppedGlide = gliding;  // every touch sets it, so a hold or drag leaves nothing behind
    // A finger on a gliding list catches it. (A tap's mousedown would too, but
    // a hold or a drag sends none.)
    if (gliding) stopGlide();
  }, { capture: true, passive: true });

  // Real touch on a slider. Chromium's own slider jumps to the finger the
  // moment it lands, so starting to scroll Settings on Volume would change the
  // volume. Take the touch instead: along the slider moves it, across scrolls
  // the list, a tap sets it where it was tapped (unless it only stopped a
  // moving list). The listeners sit on the sliders themselves, as a touch's
  // events all go to where it started: on the document they would make every
  // touch in Gen OS wait for this page before Chromium could scroll.
  let slide = null;
  const changed = (d) => { if (d.range.value !== d.rangeStart) d.range.dispatchEvent(new Event("change", { bubbles: true })); };
  for (const range of document.querySelectorAll("input[type=range]")) {
    range.addEventListener("touchstart", (e) => {
      slide = null;
      if (e.touches.length !== 1 || range.disabled) return;
      e.preventDefault();                       // no slider jump, no tap, no long press
      const t = e.touches[0], sc = scrollerFor(range);
      slide = { range, rangeStart: range.value, x0: t.clientX, y0: t.clientY, el: sc && sc.el, stopOnly: stopTouch,
        x: false, y: !!(sc && sc.y), top: sc ? sc.el.scrollTop : 0, moving: false, sliding: false, samples: [] };
    }, { passive: false });
    range.addEventListener("touchmove", (e) => {
      if (!slide) return;
      const t = [...e.touches][0];
      if (!t) return;
      const dx = t.clientX - slide.x0, dy = t.clientY - slide.y0;
      if (!slide.moving) {
        const ax = Math.abs(dx), ay = Math.abs(dy);
        if (ax >= START && ax > ay) slide.sliding = true;
        else if (ay < START) return;
        slide.moving = true;
      }
      e.preventDefault();
      if (slide.sliding) { setRange(slide.range, t.clientX); return; }
      if (!slide.el || !slide.y) return;
      slide.el.scrollTop = slide.top - dy;
      slide.samples.push({ t: e.timeStamp, x: t.clientX, y: t.clientY });
      if (slide.samples.length > 6) slide.samples.shift();
    }, { passive: false });
    range.addEventListener("touchend", (e) => {
      const d = slide;
      if (!d || e.touches.length) return;
      slide = null;
      const t = e.changedTouches[0];
      if (!d.moving && !d.stopOnly && t) setRange(d.range, t.clientX);
      changed(d);
      if (d.moving && !d.sliding && d.el) glideFrom(d, e.timeStamp);
    }, { passive: true });
    range.addEventListener("touchcancel", () => {
      if (slide) changed(slide);
      slide = null;
    }, { passive: true });
  }
})();
