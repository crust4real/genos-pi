// Gen Camera: any webcam Chromium can see (USB webcams work out of the box;
// the ribbon-cable Pi camera module is not a normal webcam to Chromium), a shutter with a flash, and the sample-photo route.
(function () {
  const cam = $("#camera"), video = $("#preview");
  let stream = null, devices = [], index = 0;

  async function listCameras() {
    const all = await navigator.mediaDevices.enumerateDevices();
    return all.filter((d) => d.kind === "videoinput");
  }

  function stop() {
    stream?.getTracks().forEach((t) => t.stop());
    stream = null;
    video.srcObject = null;
  }

  function noFeed(title, text) {
    cam.classList.add("no-feed");
    $("#no-camera-title").textContent = title;
    if (text) $("#no-camera-text").textContent = text;
    $("#cam-name").textContent = "No camera";
    $("#shutter").disabled = true;
    $("#cam-switch").disabled = true;
  }

  async function start() {
    stop();
    noFeed("Looking for cameras…");
    if (!navigator.mediaDevices?.getUserMedia) {
      return noFeed("Camera not available", "This browser can't reach cameras. You can still try the editor with a photo.");
    }
    try {
      const constraints = { video: { width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false };
      if (devices[index]?.deviceId) constraints.video.deviceId = { exact: devices[index].deviceId };
      stream = await navigator.mediaDevices.getUserMedia(constraints);
      devices = await listCameras(); // labels are only filled in after permission
      video.srcObject = stream;
      await video.play().catch(() => {});
      const track = stream.getVideoTracks()[0];
      cam.classList.remove("no-feed");
      $("#cam-name").textContent = (track.label || "Camera").replace(/\s*\(.*\)$/, "").slice(0, 28);
      $("#shutter").disabled = false;
      $("#cam-switch").disabled = devices.length < 2;
    } catch (err) {
      if (err.name === "NotAllowedError") noFeed("Camera blocked", "Allow camera access for Gen OS, or try the editor with a photo.");
      else noFeed("No camera connected", "Plug in a USB webcam. You can still try the editor with a photo.");
    }
  }

  Gen.openCamera = () => { Gen.show("camera"); start(); };

  $("#cam-back").addEventListener("click", () => { stop(); Gen.show("home"); });
  $("#cam-switch").addEventListener("click", () => {
    if (devices.length < 2) return;
    index = (index + 1) % devices.length;
    start();
  });

  $("#shutter").addEventListener("click", () => {
    if (!stream || !video.videoWidth) return;
    const c = document.createElement("canvas");
    c.width = video.videoWidth; c.height = video.videoHeight;
    c.getContext("2d").drawImage(video, 0, 0);
    if (Gen.animate) {
      const f = $("#flash");
      f.classList.remove("go"); void f.offsetWidth; f.classList.add("go");
    }
    setTimeout(() => { stop(); Gen.openEditor(c); }, Gen.animate ? 260 : 0);
  });

  const input = $("#sample-input");
  $$('[data-action="sample"]').forEach((b) => b.addEventListener("click", () => input.click()));
  input.addEventListener("change", async () => {
    const file = input.files[0];
    input.value = "";
    if (!file) return;
    try {
      const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
      stop();
      Gen.openEditor(bmp);
    } catch {
      Gen.toast("That file isn't a photo Gen Camera can open");
    }
  });
})();
