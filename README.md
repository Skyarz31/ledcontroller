# LED Controller (Robobloq / DX Light)

A Windows app that drives a Robobloq / "PC SYNC Backlight" LED strip directly over USB, as a replacement for
DX Light. It bundles the lighting modes (screen Ambilight, music, colours, effects), the hardware setup, start with
Windows, a tray icon, global hotkeys and GitHub updates in one small program.

> The interface speaks **12 languages** (the same as Quai): English, Français, Español, Português (Brasil), Deutsch,
> Italiano, Русский, Polski, Türkçe, 한국어, 简体中文 and 繁體中文. By default it follows the Windows display language
> (English when Windows uses another language). Below, some buttons are also given with their French name, in italics.

**Contents:** [Requirements](#requirements) · [Install (step by step)](#install-step-by-step) ·
[First start](#first-start-step-by-step) · [Modes](#modes) · [Pages](#pages) · [Language and theme](#language-and-theme) ·
[Updates](#updates) ·
[Troubleshooting](#troubleshooting) · [Run from source](#run-from-source) · [Publishing a release](#publishing-a-release) ·
[Technical notes](#technical-notes)

## Requirements

- Windows 10 or 11 (64-bit).
- A Robobloq / DX Light USB LED controller (USB id `1A86:FE07`, "PC SYNC Backlight" or similar).
- DX Light must be **closed** while this app runs: it takes over the controller.

## Install (step by step)

You do not need Python or an installer. The app is a single `.exe`.

1. **Download.** Open the [latest release](https://github.com/Skyarz31/ledcontroller/releases/latest) and download
   `LedController.exe`.
2. **(Optional) Check the file.** Download `SHA256SUMS.txt` from the same page, then in PowerShell:

   ```powershell
   Get-FileHash .\LedController.exe -Algorithm SHA256
   ```

   The hash must match the line in `SHA256SUMS.txt`.
3. **Put it in a folder you own**, for example `C:\Users\<you>\Apps\LedController\`.
   Do not use `Program Files`: the app replaces its own `.exe` when you update, and it never asks for administrator
   rights.
4. **Close DX Light** (including its icon in the system tray), and make sure the controller is plugged in.
5. **Start `LedController.exe`** with a double click. Windows SmartScreen may say "Windows protected your PC" because
   the file is not code-signed: click **More info**, then **Run anyway**.
6. The window opens and a tray icon appears near the clock. Continue with [First start](#first-start-step-by-step).

To uninstall: quit from the tray icon (right click, *Quitter*), turn off *Lancer avec Windows* in the *Système* page, and
delete the `.exe` and the folder `%LocalAppData%\LedController` (settings and log).

## First start (step by step)

1. **Let the app detect your strip.** On the first connection it asks the controller for its LED count and sets the
   strip up by itself: sides that have LEDs, starting corner, direction and colour order (imported from DX Light's
   settings if DX Light is installed; nothing is written to DX Light). A message at the bottom of the window says what
   was set. The **Détecter et appliquer** (detect and apply) button in *Matériel* does it again at any time.
2. **Check the strip.** Open *Matériel* (hardware) → *Tester* (test). Tests stay on **until you click again** (or pick a
   mode), so you have time to look behind the screen:
   - *Couleur fixe* (fixed colour): Red / Green / Blue / White. If red lights up green, change *Ordre des couleurs*
     (colour order) to `GRB`.
   - *Repérer une LED* (locate an LED): lights LED number N only (LED 1 stays red). Useful to count LEDs and to check the
     direction of the strip.
   - *Parcours* (chase): a white dot travels along the strip from LED 1.
3. **Fix the layout if needed.** In *Matériel*, set the number of LEDs per side, the starting corner (where LED 1 is) and
   the direction (clockwise or not) until the test matches what you see.
4. **Calibrate (recommended).** *Matériel* → **Lancer la calibration**. See [Calibration](#calibration) below: about two
   minutes, and it is the best way to get colours that match your screen.
5. **Pick a mode** in the *Modes* page. **Ambilight** follows your screen.
6. **Start with Windows (optional).** *Système* (system) → *Lancer avec Windows*. The app then starts minimised in the
   tray.

The app stays active near the clock when you close the window (option). Starting it a second time only wakes the first
instance.

## Calibration

Like the HDR calibration in Windows: test patterns fill the captured screen, the LEDs reproduce them through the **real
Ambilight pipeline** (capture, saturation, white balance, smoothing…), and you adjust until the LEDs match the screen.
What you tune is exactly what you get afterwards.

Start it from *Matériel* → **Lancer la calibration**, or from the **Calibrer** button at the end of the Ambilight settings.
It covers the screen you capture (set in *Matériel* → *Écran capturé*) and shows a small panel in the middle.

1. **Look at the strip behind the screen and compare** it with what is displayed.
2. **Move the sliders** in the panel; the LEDs change immediately.
3. **Next** (or `Space`) goes on, **Previous** (or `Backspace`) goes back, `Esc` cancels everything.

| Step | What you check | What it sets |
|---|---|---|
| 1. Ordre des couleurs | Red, green, blue and white on the screen light the same colours on the LEDs | Colour order (RGB, GRB…) |
| 2. Départ et sens | A white dot runs along the strip (LED 1 stays red); the dot drawn on screen must move with it | Starting corner, direction |
| 3. Côtés et nombre de LED | Each side lights up in blue and must cover exactly the edge shown on screen | LEDs per side |
| 4. Noir | Black is really black; dark greys stay as dim as on the screen | *Noir en dessous de*, *Scènes sombres*, *Stabilité* |
| 5. Blanc et gris neutres | White and greys are neither yellow, blue nor pink | White balance (R, G, B) |
| 6. Couleurs | Reds, greens, skin tones, pastels are neither washed out nor garish | *Saturation*, *Couleurs franches* |
| 7. Gris et luminosité | Grey steps rise evenly | Gamma, brightness |
| 8. Vitesse de réaction | Black ↔ white flashes are followed without lag or trembling | *Lissage*, *Réaction aux changements* |
| 9. Mesure automatique | Compares what the capture reads with what is displayed; checks the controller, LED count, capture and send speed | Nothing: it reports (HDR, Windows night light, wrong screen…) |
| 10. Terminé | A rainbow across the screen; the summary lists every setting that changed | **Garder** saves, **Annuler tout** restores exactly the previous settings |

The calibration runs the real Ambilight, so the mode and power are put back as they were when you finish.

## Modes

| Mode | What it does |
|---|---|
| Ambilight | Extends the screen edges onto the strip. Styles Cinema / Balanced / Game, saturation, edge precision, strong colours, black bars ignored, reaction to scene changes, dark scenes, warm glow on protected videos (Netflix…) |
| Musique (music) | Reacts to the sound played by the PC (spectrum or pulse) |
| Couleur (colour) | One solid colour, including a warm night-light white |
| Arc-en-ciel (rainbow) | Scrolling hues |
| Respiration (breathing) | A colour that rises and falls, or changes at each breath |
| Dégradé (gradient) | Two colours, fixed or moving |
| Comète (comet) | A bright dot with a tail, looping or bouncing |
| Feu (fire) | Flames, stronger towards the bottom of the screen |

Every setting is saved automatically.

## Pages

- **Modes**: live preview of the strip, power switch, global brightness, mode choice and its settings.
- **Hardware** (*Matériel*): controller detection, LEDs per side, starting corner and direction, colour order, captured
  screen, frames per second, tests. **Expert mode**: USB link, send format, packet pause, capture depth.
- **System** (*Système*): start with Windows, light up at launch, close to tray, turn off on exit, **turn off when the PC
  is locked**, global hotkeys, updates, theme, language.
- **Checks** (*Vérifications*): controller, DX Light, autostart, LED count, screen, hotkeys, each with a **Fix**
  (*Corriger*) button.

Global hotkeys: `Ctrl+Alt+L` on/off · `Ctrl+Alt+M` next mode · `Ctrl+Alt+↑/↓` brightness.

## Language and theme

Both are in **System** → **Appearance**.

1. **Theme** — the same four as Quai, applied at once:
   - **Vice City** (default): the blue and pink of the GTA VI logo, with a blue side bar.
   - **System**: follows the Windows light/dark mode.
   - **Light** and **Dark**.
2. **Language** — **System** follows the Windows display language; or pick one of the 12 languages. The app then asks
   whether to **Restart now** (it closes and opens again by itself, in the new language) or **Later** (the language
   applies at the next start).

The release notes shown in the **Versions** window are in French or English (English for the other languages).

## Updates

The version badge (bottom left, or *Système* → *Voir les versions*) opens the **Versions** window: one card per release
published on GitHub, with its date, size and notes. One button per card: *Mettre à jour* (update) for a newer version,
*Installer* (install) for an older one (**rollback**), *Réinstaller* for the current one. Your settings live in
`%LocalAppData%` and are kept. After an update, a **Nouveautés** (what's new) window appears once; the notes are inside the
`.exe`, so no network is needed. A first install stays silent.

**How you know a new version is out.** The app checks GitHub at start and then every few hours while it runs (it often
stays in the tray for days). When a newer version is published:

1. A Windows **notification** says so, once per version. Click it to open the Versions window.
2. The tray icon menu gets an **Installer la version X…** entry, and its tooltip names the version.
3. In the window, a **banner** at the top of every page shows the new version, with *Voir et installer* (see the notes,
   then install) and *Plus tard* (hide it until the next version or the next start).
4. The badge at the bottom left reads **↑ X disponible**.

- **Nothing is installed without your click.** No automatic update, never administrator rights (if the app folder is not
  writable the app says so and asks you to move it), nothing is written to the registry.
- **No telemetry.** The only traffic is the release list (`api.github.com`, anonymous, at most **once every 4 hours**,
  can be turned off in *Système*) and the download. The `User-Agent` is `LedController/<version>`; nothing identifies the
  PC or the person.
- **Checks before replacing anything:** stable releases of this project's repository only; every URL must be `https` on a
  GitHub host (also after redirects); the size and SHA-256 must match the published ones (GitHub's `digest` field, else
  `SHA256SUMS.txt`; a release with no checksum is refused); the file must be a Windows program that reports the expected
  version. Otherwise the temporary file is deleted and nothing is touched.
- **Swap:** the running `.exe` is renamed `LedController.exe.old` (Windows allows it), the new one takes its name, then the
  app restarts and waits for the old process to end (`--wait-pid`). The `.old` file is deleted at the next start.
- **Headless:** `LedController.exe --install-version 1.1.0 [--no-restart] [--out result.txt]`. If the app is already
  running, quit it first: a new launch hands over to the existing instance (single instance).

The repository must be **public** (the API is queried without authentication); otherwise GitHub answers 404, which the
app explains. The repository is set by `REPO` in `ambilight/updater.py`.

## Troubleshooting

| Symptom | What to do |
|---|---|
| "Contrôleur absent" / nothing lights up | Close DX Light (check the tray). Unplug and replug the USB cable. Open *Vérifications*. |
| "Le contrôleur USB ne répond plus…" | Windows can no longer talk to the controller. Quit the app, **unplug and replug the USB cable**, start the app again. |
| LEDs frozen on one colour | Same as above: the controller stopped accepting data. If it happens again, set *Matériel* → *Mode expert* → *Format d'envoi* to *Par sections*. |
| Wrong colours (red shows as green…) | *Matériel* → *Ordre des couleurs*: try `GRB`. |
| Wrong number of LEDs, or the strip starts in the wrong place | *Matériel* → **Détecter et appliquer**, then fix the starting corner and direction with the *Repérer une LED* test. |
| Colours look dull or wrong | Run the [calibration](#calibration), or *Modes* → Ambilight → raise *Saturation* or *Couleurs franches*. |
| Calibration says "La capture ne lit pas la couleur affichée" | Turn off HDR and the night light / blue-light filter in Windows, and check *Matériel* → *Écran capturé* is the screen the pattern appears on. |
| LEDs flicker or move when almost nothing changes on screen | Ambilight expert settings: raise *Stabilité* and *Noir en dessous de*. |
| LEDs too bright in dark scenes (night scenes, horror films) | *Modes* → Ambilight → raise *Scènes sombres* (default 0.6). Lower it if dark scenes go completely off. |
| Films have dark or dim LEDs at the top and bottom | Make sure *Ignorer les bandes noires* is on (it is by default). |
| Netflix, Disney+, Prime Video… : LEDs off or in a warm glow | These services protect their videos against copying (DRM): Windows hands every screen capture a black picture instead of the video, so no Ambilight program can see it. The app recognises this and switches to a warm glow (or off: *Vidéo protégée* setting). In a browser, turning off hardware acceleration often makes the picture capturable again, because the service then plays it in software, sometimes at a lower resolution: Chrome/Edge → *Settings* → *System* → *Use graphics acceleration* off, Firefox → *Settings* → *Performance*. The Netflix and Disney+ Windows apps always stay black. |
| Update says "GitHub répond 404" | The repository is private or does not exist. It must be public. |
| Update says it cannot write to its folder | Move `LedController.exe` to a folder you own (not `Program Files`). |

The log is in `%LocalAppData%\LedController\log.txt`.

## Run from source

Requirements: Python 3.13 (the version it is developed and tested with) on Windows.

1. Get the code:

   ```powershell
   git clone https://github.com/Skyarz31/ledcontroller.git
   cd ledcontroller
   ```
2. Create a virtual environment and install the dependencies:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements-dev.txt
   ```
3. Start the app:

   ```powershell
   python -m ambilight --gui
   ```
4. Run the tests:

   ```powershell
   python -m unittest discover -s tests -t .
   ```
5. Build the single `.exe` (written to `dist\LedController.exe`, or `dist\LedController.new.exe` if the old one is running):

   ```powershell
   python tools/build.py
   ```

Command line (no window):

```powershell
python -m ambilight --list           # screens and USB devices found
python -m ambilight --test           # red, green, blue, white
python -m ambilight --mode rainbow   # one mode; Ctrl+C turns the LEDs off
```

`LEDCONTROLLER_NO_DEVICE=1` runs everything without touching any hardware (preview only). `LEDCONTROLLER_HOME=<folder>`
moves the settings folder (useful for tests).

## Publishing a release

1. Raise `VERSION` in `ambilight/paths.py` and write `release-notes/<version>/en.md` and `fr.md` (headings `###`,
   bullets `- `, `**bold**`).
2. Run the tests: `python -m unittest discover -s tests -t .` — everything must pass.
3. `python tools/build.py`, then `python tools/release.py`: it prepares `dist/release/` (`LedController.exe`,
   `SHA256SUMS.txt`, `release-notes.json`) and **prints** the `gh` commands without sending anything. Always create the
   release as a draft, upload the files, then publish:

   ```powershell
   gh release create v1.1.0 --repo Skyarz31/ledcontroller --draft --target main --title "LED Controller 1.1.0" --notes-file release-notes/1.1.0/en.md
   gh release upload v1.1.0 --repo Skyarz31/ledcontroller dist/release/LedController.exe dist/release/SHA256SUMS.txt dist/release/release-notes.json --clobber
   gh release edit v1.1.0 --repo Skyarz31/ledcontroller --draft=false --latest
   ```
   Without a Windows PC: pushing a new `VERSION` to `main` runs `.github/workflows/release.yml`, which tests, builds and
   creates the same release as a draft; only the last command (publishing) is left to run.
4. Test with the **published** executable (not the one in `dist/`): start an older version, see the badge, update from
   the Versions window, see *Nouveautés* once, then roll back.

## Where the settings are

`%LocalAppData%\LedController`: `app.json` (mode, mode settings, options), `config.json` (hardware and capture) and
`log.txt`. No telemetry. The only network access is the search for new versions on GitHub (see [Updates](#updates)).

## Technical notes

- **Protocol:** `"RB" | length | id (1-254) | command | data | checksum`; `setSectionLED` is command 134, with sections
  `[start, R, G, B, end]`. Reference frame, tested: `524210018601ff0000010200ff00022f`. Over HID: 64-byte reports
  prefixed with a 0; the controller's keyboard interface is ignored.
- **Grouped frame** (as DX Light does from firmware 1.0.3): the whole image in one frame
  `"SC" | length (2 bytes) | id | 128 | sections | checksum`, cut into consecutive HID reports with no pause. All LEDs
  change together, a lost packet is fixed by the next image, and there is no wipe from one end of the strip to the
  other. Neighbouring LEDs with the same colour share a section. Selectable (*Matériel* → expert → *Format d'envoi*):
  *Auto*, *Groupée* (grouped) or *Par sections*.
- **Reading the controller** (command 130, read-only, what DX Light does at every connection): LED count, firmware
  version, screen size. The LED count is used to switch off extra LEDs instead of leaving them frozen. DX Light's
  settings (`%AppData%\quiklight-desktop\config.json`) are only read to import the sides, direction and colour order;
  nothing is written there.
- **Sending** runs in its own thread: the next image is captured while the previous one is sent, and only the most
  recent image is sent if the link falls behind. A write or an open that never returns (stuck USB) is detected and
  reported instead of leaving the LEDs frozen silently.
- **Ambilight colours:** zones are averaged in real (linear) light, with a weight that favours the strip of pixels at the
  screen edge and strong colours over dull ones; black bars of films are detected and ignored; changes are smoothed less
  the bigger they are, so a scene cut is followed at once while noise stays calm. Saturation (default 1.6) leaves
  near-neutral tones alone, so a slightly tinted white does not turn yellow. An LED gives off light in proportion to the
  value it gets, while a screen renders dark values far darker (gamma ~2.2): without care, a dark scene lights the room
  several times more than the picture does. The *Scènes sombres* curve fixes that on the intensity only: its exponent
  goes from 1 + 1.5 × strength on black to 1 on white, so dark tones fall back to screen-like levels while light tones,
  full colours and hues are untouched. There is no global gamma or white balance by default (they darkened and dulled
  the colours). A deadband and a black threshold (*Stabilité*, *Noir en dessous de*), both read on the screen level
  before any correction, stop the LEDs from trembling. Smoothing lasts the same time at any frame rate.
- **Calibration:** the patterns are shown on the captured screen and go through the real capture, so the sliders tune the
  real pipeline. Steps that need an exact image on the strip (colour order, start and direction, sides) use the
  controller's own tests instead (`solid`, `chase`, `range`). The automatic measurement samples the screen with its own
  plain sampler (no edge weighting, no black-bar detection) and compares the median colour of the strip with the
  pattern (fine under 10/255, warning under 24, error above). Nothing is kept until you press *Garder*.
- **Languages:** the French text in the code is its own key (`tr("Lancer la calibration")`); translations live in
  `ambilight/locales/<language>.json` and are bundled in the exe. A missing translation falls back to French, never to
  an empty label. `python tools/i18n_keys.py --missing` lists the texts a language lacks, and the tests fail if any
  language misses a text or breaks a `{}` value.
- The link is watched: unplugging, sleep or DX Light reopened → automatic reconnection.
- The lighting controller runs in its own thread; an error in one mode (secure screen, UAC…) does not stop the others.
