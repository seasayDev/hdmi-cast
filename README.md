# HDMI Cast

**Turn an inexpensive HDMI → USB capture dongle and a Fire Stick (or any HDMI source) into a full-screen TV experience on your Linux desktop — with live framing, audio and recording.**

![HDMI Cast](docs/captures/01-source.png)

HDMI Cast is a GTK 4 + GStreamer application built on lessons learned from OBS Studio's low-latency capture pipeline, stripped down to a single purpose: watching and projecting an HDMI source with the lowest possible latency, plus just enough tooling — framing, monitoring, recording — to make match nights and movie nights great.

[![Linux](https://img.shields.io/badge/platform-Linux-blue)](https://www.kernel.org/)
[![GTK 4](https://img.shields.io/badge/UI-GTK%204-ea4c89)](https://gtk.org/)
[![GStreamer](https://img.shields.io/badge/pipeline-GStreamer%201.22%2B-6f4e9c)](https://gstreamer.freedesktop.org/)
[![Tests](https://img.shields.io/badge/tests-167%20passing-brightgreen)](#testing)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)

## Highlights

- **Plug & play capture**: automatic detection of V4L2 capture dongles (including hot-plug), format/resolution/framerate enumeration with a smart fallback for quirky dongles (MACROSILICON MS210x family), and the best mode picked for your USB link — MJPEG on USB 2.0 for stable 1080p, raw video on USB 3.0 for minimal latency.
- **Instant framing** (live, no pipeline restart): fit/fill/stretch, 25–800 % zoom, offset, 90/180/270° rotation, H/V mirrors, pixel-accurate cropping with mouse handles, target aspect ratios (16:9, 4:3, 21:9, 1:1, 9:16), composition guides — all shared in real time between the preview and the projector screen.
- **Audio done right**: the dongle's HDMI audio is auto-detected, with OBS-style monitoring (mute, listen, delay compensation ±2000 ms), a stereo RMS + peak VU meter in dBFS, and a **gain optimizer** that measures the input level and sets the loudest clean gain (targets −3 dBFS, up to 600 %).
- **Projector mode**: a decoration-free fullscreen window on the monitor of your choice (`--projector` for set-top-box style use), with an auto-hiding info bar (reappears on click, key or real pointer movement) and automatic screensaver/idle inhibition while playing.
- **Record while casting**: the **● Record** button writes a Matroska file (`~/Videos/hdmi-cast-….mkv`, JPEG video + Vorbis audio) **without interrupting the display or the stream** — record several files back to back, stop anytime; the file is finalized cleanly even if the app is killed.
- **Live diagnostics**: pipeline state, measured frame rate, negotiated format, recovery status and dynamic advice — everything OBS shows you about the capture path, in plain text.
- **Bilingual interface (French/English)**: the language follows your system by default (`fr_*` locales get French, everyone else English), and a menu in the header switches **instantly** — no restart. The choice is saved with the configuration.

## Screenshots

| Source | Framing | Projector |
|---|---|---|
| ![Source tab](docs/captures/01-source.png) | ![Framing tab](docs/captures/02-cadrage.png) | ![Projector](docs/captures/05-projecteur.png) |

*(Taken in demo mode with `./hdmi-cast --demo --snapshot <dir>/`.)*

## Requirements

- Linux with GTK ≥ 4.10, GStreamer ≥ 1.22, Python ≥ 3.10, Wayland or X11.
- The AppImage needs a distribution with **glibc ≥ 2.41** (Debian 13, Fedora 42+, Ubuntu 25.04+). Nothing else to install.

## Installation

### 1. AppImage (recommended — no installation)

Download `HDMI_Cast-1.0.0-x86_64.AppImage` from the [**Releases**](https://github.com/seasayDev/hdmi-cast/releases) page, then:

```bash
chmod +x HDMI_Cast-1.0.0-x86_64.AppImage
./HDMI_Cast-1.0.0-x86_64.AppImage          # FUSE mount, or:
./HDMI_Cast-1.0.0-x86_64.AppImage --appimage-extract-and-run   # no FUSE needed
```

The AppImage is fully self-contained: Python, PyGObject, GTK 4, GStreamer plugins (including `gtk4paintablesink`, the Matroska muxer and `pactl`), icon themes and fonts loaders. Your system only provides glibc, fonts and the graphics stack. Run it from GNOME's Activities by adding it to your applications, or just double-click it.

### 2. From source (no compilation)

```bash
git clone https://github.com/seasayDev/hdmi-cast.git
cd hdmi-cast

# Fedora
sudo dnf install python3-gobject-base gtk4 \
    gstreamer1 gstreamer1-plugins-base gstreamer1-plugins-good \
    gstreamer1-plugin-gtk4 pulseaudio-utils

# Debian / Ubuntu (13 / 25.04+)
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0 \
    gstreamer1.0-gtk4 gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
    gstreamer1.0-pulseaudio pulseaudio-utils

./hdmi-cast --diagnose   # verifies the 14 required elements + optional recorder
./install.sh             # optional: GNOME launcher + icon (make install)
```

### 3. Build your own AppImage

```bash
make appimage    # needs podman or docker; builds in a Debian 13 container
```

## Interface language

French (the development language) or English — three modes in the header menu:
**Auto** (system locale), **Français**, **English**. Switching is instant and the
choice persists in the configuration file. New installs default to Auto:
`fr_*` systems show French, everything else English.

## Quick start

**With a Fire Stick and a dongle** — connect Fire Stick → HDMI dongle → USB 3 port, then:

1. Launch HDMI Cast. The dongle appears in the **Source** tab, its best mode is preselected (MJPEG 1920×1080 for a USB 2.0 dongle).
2. Press **Start**. The preview shows the HDMI signal with the lowest latency settings (unbuffered 2-frame queue, source timestamps — the equivalent of OBS's *Use Buffering: off*).
3. Press **Écran de diffusion** (or `F11`) to send the picture fullscreen to your TV/projector monitor.
4. Optional: hit **● Enregistrer** to keep a copy of the match — the broadcast continues undisturbed.

**Without hardware** — `./hdmi-cast --demo` plays an SMPTE test pattern with a 330 Hz tone: everything (framing, audio, recording, projector) can be exercised end to end.

## The framing toolbox

- **Fit / Fill / Stretch** inside a fixed 16:9 canvas
- Zoom 25–800 %, horizontal/vertical offset ±200 %, drag to reposition, double-click to recenter, scroll wheel to zoom
- Rotation 0/90/180/270° (the canvas stays 16:9, the image rotates inside it), H/V mirrors
- Cropping by source pixels or by dragging edges with the mouse; centered presets for 16:9, 4:3, 21:9, 1:1, 9:16
- Composition guides: rule of thirds, title/action safe areas, center cross
- Everything applies identically to the preview and the projector, live, without restarting the stream

## Audio

- The dongle's HDMI audio input is guessed automatically (USB ALSA source) and can be overridden
- Monitoring volume **0–600 %** shown in % and dB. Above 100 % the signal is digitally amplified — handy for quiet dongles; the **Optimize gain** button measures the input peak for 2 s and applies the loudest gain that keeps peaks under −3 dBFS (if it tops out at 600 % with a still-weak signal, raise the HDMI source volume instead of amplifying USB noise)
- A/V delay compensation ±2000 ms (positive delays the audio), 10 ms steps
- Stereo VU meter (RMS + peak, dBFS) measured on the capture input

## Recording

The **● Record** toggle in the transport bar starts an MKV recording (`~/Videos/hdmi-cast-<date>-<time>.mkv`) while the display keeps running:

- video: JPEG (quality 90, full chroma) at the source resolution — the recording captures the **full source**, framing is a display-only setting
- audio: Vorbis, captured from the incoming audio before monitoring gain and delay
- status shows `● REC mm:ss` in the main window and on the projector bar
- stopping (or closing the app) finalizes the file cleanly — the Matroska index is written even on a hard kill
- requires `matroskamux` + `vorbisenc` (auto-detected, present in the AppImage and in `gstreamer1-plugins-base/good`)

## Command line

```
hdmi-cast [options]
```

| Option | Effect |
|---|---|
| `--demo` | start with the demo source (SMPTE pattern + 330 Hz tone) |
| `--device PATH\|KEY` | pick the dongle (`/dev/video0`, or USB key `usb:534d:2109:S123`) |
| `--fullscreen` | open the main window fullscreen |
| `--projector` | open the projector window directly |
| `--autostart` | start the stream on launch |
| `--tab TAB` | initial tab: `source`, `cadrage`, `audio`, `diagnostic` (or 0–3) |
| `--config FILE` | alternate configuration file |
| `--diagnose` | full text diagnostic (GTK, GStreamer, V4L2, audio, recorder) and exit |
| `--list-devices` | list detected dongles with formats, optimal mode, likely audio source |
| `--version` | show version |
| `--snapshot PATH` | capture a PNG then exit: a `.png` file (window or projector) or a **directory** for the 6-shot QA series |

Examples:

```bash
./hdmi-cast --demo                          # try it without hardware
./hdmi-cast --projector --autostart          # set-top-box mode: fullscreen + play
./hdmi-cast --list-devices                   # check what the dongle advertises
```

## Keyboard shortcuts

| Key | Action |
|---|---|
| `F5` | start / stop the stream |
| `F11` | open / close the projector (Esc closes it too) |
| `F1` | about + shortcut list |
| `Ctrl+P` | PNG snapshot to `~/Pictures/` |
| `Ctrl+S` | save configuration |
| `Ctrl+M` | mute / unmute monitoring |
| `Ctrl+G` | toggle framing guides |
| `Ctrl+0` | recenter zoom (100 %, no offset) |
| `Ctrl++` / `Ctrl+-` | zoom in / out |
| `Ctrl+R` | reset the whole framing |

## Troubleshooting

| Symptom | Fix |
|---|---|
| **No dongle detected** | check `ls -l /dev/video*`, `lsusb`, `dmesg \| tail`; try a motherboard USB port; press ↻ to rescan; run `./hdmi-cast --diagnose`. |
| **Dongle detected but "no supported format", no picture** | some dongles (MACROSILICON MS210x) don't implement `VIDIOC_ENUM_FRAMESIZES`; HDMI Cast then probes sizes directly via `S_FMT`/`G_FMT` and framerates via `S_PARM` (the same strategy as GStreamer). If the list stays empty, rescan with ↻ and check `--list-devices`. |
| **Black screen on the Fire Stick but it works on a TV** | usually **HDCP** (protected app) or an unsupported mode → set the Fire Stick to 1080p 60 Hz, test its home screen or YouTube. |
| **Stutter / growing latency** | use MJPEG 1080p30 on USB 2.0 (or raw video on USB 3.0), check the measured rate in the Diagnostic tab, avoid USB hubs. |
| **The GNOME “microphone” indicator is on while playing** | This is normal: the HDMI dongle is an audio **input**, and the app must capture its signal to send it to your speakers. The indicator means “HDMI Cast is recording the dongle's HDMI audio”, not that your laptop's microphone is listening (the built-in mic stays suspended). It turns off when you stop the stream; uncheck “Enable HDMI capture audio” to drop audio capture entirely. |
| **No sound** | enable "Activer le son de la capture HDMI", pick the dongle's USB source, watch the VU meter, check the monitor output; `pactl list sources short` lists inputs. |
| **Sound too quiet** | use **Optimize gain** in the Audio tab (measures the input and targets −3 dBFS). If gain tops out at 600 %, raise the HDMI source's own volume — beyond that you are amplifying USB noise. |
| **A/V out of sync** | adjust the **A/V delay** in 10 ms steps. |
| **Screen locks / blanks while watching** | HDMI Cast inhibits the session idle while playing (freedesktop ScreenSaver / GNOME SessionManager). If it still happens, check `gnome-control-center` power settings. |
| **Projector info bar stays visible** | it hides after ~3 s of inactivity; it reappears on click, key press or a real pointer move — sub-pixel jitter (a resting mouse, a palm on the touchpad) is deliberately ignored. |
| **Recording unavailable** | install `gstreamer1-plugins-base` (vorbis) and `gstreamer1-plugins-good` (matroska); the button is hidden while any element is missing. |
| **`gi` import error** | run via `./hdmi-cast` (system Python with PyGObject), not a Homebrew/conda Python. |

## Testing

```bash
make test     # 167 unit + integration tests (unittest)
make qa       # 6-screenshot visual QA series in /tmp (demo mode)
```

The suite covers the framing model (affine matrices, crops, rotations, mirrors, serialization), the V4L2/USB layer (FOURCC handling, sysfs parsing, optimal-mode selection, the S_FMT fallback for dongles without frame-size enumeration), GStreamer pipelines (caps, video/audio chains, `parse_launch` for MJPEG, raw, PulseAudio and demo sources, real demo playback, the recording branch), configuration, audio endpoint discovery, diagnostics advice and UI helpers. Video integration tests are skipped automatically without a graphical session.

## Architecture

```
dongle ──V4L2──► v4l2src → [jpegdec] → videoconvert → tee ─ queue (leaky,2) → gtk4paintablesink
                                                              └─ queue → valve → videoconvert
                                                                → jpegenc ──┐
HDMI audio ─► pulsesrc → audioconvert → audio/x-raw → tee ─ level → delay → volume → pulsesink
                                                            └─ queue → valve → vorbisenc ─┴→ matroskamux
                                                                                            → filesink
```

- `hdmicast/engine.py` — GStreamer pipelines, live stats, VU metering, valve-based recorder, screensaver inhibition
- `hdmicast/devices.py` — V4L2 probing via ctypes ioctls, sysfs USB info, quirky-dongle fallbacks, optimal mode
- `hdmicast/audio.py` — PulseAudio/PipeWire enumeration via `pactl`, dongle audio guessing
- `hdmicast/framing.py` — the whole framing model (affines, crops, presets, clamping)
- `hdmicast/video_widget.py`, `projector.py`, `mainwindow.py` — GTK rendering with GSK (with a GTK 4.18 compatibility shim), fullscreen projector, main UI
- `packaging/appimage/` — Debian-13-based reproducible AppImage build (podman)
- `docs/ETUDE-OBS.md` — the OBS Studio study this project's capture settings derive from (French)

## Known limitations

- **HDCP** protected content cannot be captured (hardware limitation of these dongles, same as OBS).
- No HDR (dongles output SDR 8-bit).
- One stream and one projector window at a time; no scenes, no network streaming, no overlays beyond the demo pattern.
- Advanced V4L2 controls (exposure, gain, white balance) are not exposed.
- The AppImage does not bundle glibc: it runs on distributions with **glibc ≥ 2.41**.

## License

[MIT](LICENSE) — with gratitude to the OBS Studio, GStreamer and GTK teams for the ideas and the plumbing.
