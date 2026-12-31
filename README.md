# Gen OS for Raspberry Pi

A full-screen shell for Raspberry Pi OS, made for a Pi 5 with a touchscreen. It has a
liquid-glass home screen, an app drawer that lists the Pi's apps, and Gen Camera with
an HDR, Night Boost and color editor.

It runs on top of Raspberry Pi OS. It doesn't replace it: a small Python server
(standard library only) runs alongside Chromium in kiosk mode.

## Install on the Pi

You need Raspberry Pi OS **desktop** (Bookworm or later). In a terminal on the Pi:

```bash
curl -fsSL https://github.com/crust4real/genos-pi/releases/latest/download/GenOS-Pi.tar.gz | tar xz
cd GenOS-Pi && bash install.sh --autostart
```

Leave off `--autostart` if you don't want Gen OS to open full screen at every login.
You can also download `GenOS-Pi.tar.gz` from the
[Releases page](https://github.com/crust4real/genos-pi/releases) and copy it over.

Open it from the app menu, or run `genos`. To leave it, press the power button
(top right) and choose **Exit Gen OS**.

**Updates:** from version 1.4.0, Gen OS checks GitHub for a newer release when it
starts and every 6 hours. It installs the update while the home screen is showing,
then reloads. Turn this off in **Settings → Software update**, which also has
**Check now**. Only this project's own GitHub release is downloaded.

To remove it, run `bash uninstall.sh`. Photos stay in `~/Pictures/GenOS`.

## What's in it

| Part | Where |
|---|---|
| Home: clock, greeting, CPU/RAM/storage rings, dock, Performance Mode | `genos/web/app.js` |
| Liquid glass refraction (SVG displacement, Chromium only) | `genos/web/glass.js` |
| Gen Camera (any USB webcam) and sample photo | `genos/web/camera.js` |
| Editor: Before/After, Auto HDR, AI Night Boost, Pro Color | `genos/web/editor.js`, `worker.js` |
| Gen Browser, Gen Files, Gen Terminal | `genos/web/apps.js` |
| Settings, on-screen keyboard | `genos/web/settings.js`, `keyboard.js`, `genos/settings_api.py` |
| Drag to scroll on touchscreens that send mouse events | `genos/web/touchscroll.js` |
| Real touch instead of mouse emulation (installer, Settings switch) | `genos/labwc_setup.py` |
| Touchscreen guard: brings a USB touchscreen back when it stops answering (optional system service) | `genos/touch_guard.py` |
| Web search and reader view | `genos/web_api.py` |
| Automatic updates from GitHub | `genos/update_api.py` |
| Bring Android windows to the front, touch-sized title bars | `genos/windows.py`, `labwc_setup.py` |
| Local API: apps, launch, stats, photos, power, files, terminal | `genos/server.py`, `files_api.py`, `terminal.py` |

The dock has four built-in Gen apps. A Pi has no phone or SMS, so Phone and Messages
are gone.

- **Gen Browser:** search the web and read pages right inside Gen OS. Results come
  from DuckDuckGo (Wikipedia if DuckDuckGo can't be reached), and pages open in a
  clean reader view with text, pictures and working links. Sites that need their own
  scripts (YouTube, maps, sign-ins) or that refuse automated visits get an
  **Open in the full browser** button (↗), which opens Chromium as its own window.
- **Gen Files:** browse your home folder, preview photos and text, make folders,
  rename, and Move to Trash (recoverable). Other files open in the Pi's own app.
- **Gen Terminal:** a real shell on the Pi, including sudo with a hidden password.
  Full-screen programs such as nano or htop need the desktop terminal from the
  app drawer.

- **Settings** (gear, top right): Performance Mode, 24-hour clock, accent colour,
  brightness (where the screen allows it), volume, Wi-Fi, the on-screen keyboard and
  touch mode, open at login, restart and shut down, About, and **Diagnostics**.
- **Gen Keyboard:** an on-screen keyboard that appears whenever a text box is active,
  until you type on a real keyboard (it comes back each time Gen OS opens). Set it to
  Always or Off in Settings.
- **Touch:** Raspberry Pi OS sets many touchscreens up to act like a mouse
  (`mouseEmulation="yes"` in `~/.config/labwc/rc.xml`), so a swipe selects text in
  apps instead of scrolling. The installer switches each touchscreen's line to `"no"`
  the first time it sees it, so every app gets real touch: swipe to scroll in Chromium
  and Android apps, pinch to zoom web pages. Gen OS says so once the next time it opens.
  Settings → Keyboard & touch → **Swipe to scroll in every app** switches it back and
  forth. Once you turn it off, or set a screen back to mouse mode another way, updates
  leave it that way. `uninstall.sh` puts back what each screen had before Gen OS
  changed it, unless you've changed it since. Gen OS's own lists scroll by drag in
  either mode.
  - What real touch can't do on labwc 0.20.2: drag a window by an app's own title
    bar or tab strip (window title bars drawn by the desktop still drag), drag and
    drop with a finger, or double-tap to open files in the Pi's file manager.
    Windows partly off the left or top edge of the screen can get touches in the
    wrong place there (fixed in labwc 0.20.3).
  - Only a touchscreen with a line in `~/.config/labwc/rc.xml` is switched. Raspberry
    Pi OS's autotouch writes one when there is one screen and one touchscreen, and
    Screen Configuration → Touchscreen writes one when you pick a screen there. A
    screen set up only in `/etc/xdg/labwc/rc.xml` isn't switched and gets no Settings
    switch: pick it in Screen Configuration, then use the switch in Settings. Picking
    a touchscreen there again sets it back to mouse mode, and updates leave that too.
- **If touch stops working altogether:** some USB touch panels stop answering on USB
  now and then. The kernel log (`dmesg`) shows `error -71` and `unable to enumerate USB
  device`, and touch stays dead until the panel is unplugged. Unplug its USB cable for a
  few seconds and plug it back in; Diagnostics shows **Touchscreen on USB: not found**
  while it's gone. To have the Pi bring it back by itself, install the touchscreen guard
  once, while the touchscreen works (it needs sudo, so an update never installs it):

  ```
  sudo python3 ~/.local/share/genos/touch_guard.py install
  ```

  It's a small system service (Linux 6.5 or later) that watches the USB port of each
  touchscreen it has seen working. When one is gone but its port says it is still
  plugged in, it switches that port off and on and resets the panel, 10 seconds after
  the panel goes. On a Raspberry Pi 5, if that doesn't bring it back, the second try
  half a minute later cuts power to every USB socket for 3 seconds instead (a hung
  panel sometimes needs that), since the Pi 5's four sockets share one power switch;
  never while any USB disk is plugged in, and once per outage if it doesn't help. So
  touch is usually back within a minute. Later tries back off to once an hour. A panel you
  unplug, or a port you switch off, is left alone. Diagnostics shows whether it's on,
  what it last did and when an update brings a newer guard; `journalctl -u
  genos-touch-guard` shows everything. To remove it:
  `sudo python3 /usr/local/lib/genos/touch_guard.py uninstall`.

The app drawer also lists every app installed on the Pi.

**Android apps** (if you've installed [Waydroid](https://docs.waydro.id/)): they show up
in the app drawer too, and open as their own windows over Gen OS.

- To get back to Gen OS, tap **×** on the window's title bar, or press Android's back
  button until the app closes. If part of Gen OS still shows around the window,
  tapping it brings Gen OS forward too; the app keeps running behind it.
- Tap the app in Gen OS again and its window comes back to the front, even if it was
  behind Gen OS or minimized.
- On labwc (Raspberry Pi OS's desktop) the installer gives Android windows that title
  bar and makes all title bar buttons finger-sized, by adding a block marked
  `genos:begin` / `genos:end` to `~/.config/labwc/rc.xml` and
  `~/.config/labwc/themerc-override`. `uninstall.sh` takes those blocks out again.
  - The marked blocks belong to Gen OS and are rewritten on every update: make your
    own changes outside them.
  - If rc.xml has a window rule of your own for Waydroid, Gen OS's block is taken out
    and stays out. Button sizes count as yours when they're set in
    themerc-override (outside the block); the theme's own files aren't checked.
  - Delete a block and updates won't add it back. To get the blocks back, delete
    `~/.config/genos/labwc-setup.json` and run `install.sh` again. The touch setting,
    kept apart in `~/.config/genos/touch.json`, stays as it is.
  - On other desktops this step is skipped.

## If something doesn't work

Open **Settings → Diagnostics → Run check**. It tests the browser, files, terminal,
Trash, sound and Wi-Fi on your Pi and says what's missing. It also
shows the last app or file Gen OS couldn't open and why. That note clears when the same
app opens fine, when you close Gen OS, or when the Pi restarts or Gen OS updates. The output
of the 30 newest launches is kept in `~/.cache/genos-apps/`. If a red banner says the
background service is out of date, tap **Close Gen OS** and open it again from the
app menu.

**Performance Mode** turns off animations and the glass refraction, keeping only
a plain blur. Turn it on if the Pi feels slow. Even without it, the home screen
only redraws when something on it changes (the clock each minute, the numbers when
they change, the wallpaper a small step a second), so Gen OS sitting idle uses a
few percent of one CPU core and keeps the Pi cool.

## Notes

- The server listens on `localhost` only. API calls need a custom header and a
  localhost Host header, so other websites and other machines can't launch apps.
- The kiosk uses its own Chromium profile, where camera access is granted
  automatically. Your normal Chromium profile is not affected.
- The ribbon-cable Pi Camera Module is not a standard webcam to Chromium, so it may
  not appear. USB webcams work.
- There's no weather. It would need an online service and an API key, and this
  project contains no keys.
- To preview it on a PC, run `python genos/server.py` and open http://localhost:8765/.
