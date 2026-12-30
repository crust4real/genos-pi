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

To remove it, run `bash uninstall.sh`. Photos stay in `~/Pictures/GenOS`.

## What's in it

| Part | Where |
|---|---|
| Home: clock, greeting, CPU/RAM/storage rings, dock, Performance Mode | `genos/web/app.js` |
| Liquid glass refraction (SVG displacement, Chromium only) | `genos/web/glass.js` |
| Gen Camera (any USB webcam) and sample photo | `genos/web/camera.js` |
| Editor: Before/After, Auto HDR, AI Night Boost, Pro Color | `genos/web/editor.js`, `worker.js` |
| Gen Browser, Gen Files, Gen Terminal | `genos/web/apps.js` |
| Local API: apps, launch, stats, photos, power, files, terminal | `genos/server.py`, `files_api.py`, `terminal.py` |

The dock has four built-in Gen apps. A Pi has no phone or SMS, so Phone and Messages
are gone.

- **Gen Browser:** a start page with search (DuckDuckGo), shortcuts and recent sites.
  Pages open in a separate Chromium window, because most sites refuse to load inside
  another page.
- **Gen Files:** browse your home folder, preview photos and text, make folders,
  rename, and Move to Trash (recoverable). Other files open in the Pi's own app.
- **Gen Terminal:** a real shell on the Pi, including sudo with a hidden password.
  Full-screen programs such as nano or htop need the desktop terminal from the
  app drawer.

The app drawer also lists every app installed on the Pi.

**Performance Mode** turns off animations and the glass refraction, keeping only
a plain blur. Turn it on if the Pi feels slow.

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
