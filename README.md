<p align="center"><img src="images/logo.png" width="250" alt="WalkingDad Logo"></p>

# WalkingDad

> Your WalkingPad's original app is trash. This isn't.

A desktop web controller for KingSmith WalkingPad treadmills. Runs locally, connects over Bluetooth, and doesn't ask you to create an account before it lets you walk. Because you shouldn't need an account to walk.

## Why

The official WalkingPad experience is a bloated mobile app that wants your email, your personal data, and probably a blood sample. WalkingDad runs on whatever machine has Python and Bluetooth, serves a clean web UI to any browser on your network, and ships with zero accounts, zero telemetry, and zero opinions about how far you should walk.

## Features

- **Web UI**: Control your treadmill from any browser on your local network
- **Real-time stats**: Speed, distance, steps, calories, and active time, updated live
- **Smart pause & resume**: Auto-detects when you step off; remembers your speed; configurable grace period prevents re-triggering on restart; a session left paused too long (default 30 min) is ended and saved automatically
- **Speed presets**: Slow (speed floor), Moderate, and Max stops on a belt-speed ladder, plus incremental increase/decrease steppers. Click or drag the ladder to pick any speed; it's set when you let go
- **Keyboard shortcuts**: `Space` pause/resume, `↑`/`W` and `↓`/`S` speed, `L`/`K`/`M` presets; press `?` for the list. Can be turned off in Settings
- **Live tab title**: While walking, the browser tab shows speed and distance
- **Imperial or metric**: The units button in the side rail switches every screen between mph/miles and km/h/km, Settings included, and every device uses the same choice. The treadmill, settings file, and history stay metric underneath, and CSV export and the Apple Health export are unchanged
- **Ledger interface**: A side rail (a labelled bottom bar on phones), one title row per screen with its actions, and quiet panels of tabular numbers. Walking shows the belt speed large enough to read from the treadmill; Paused leads with the elapsed time. Confirmations use themed dialogs, and the layout adapts to laptop, tablet, and phone widths
- **Session history**: Sessions saved to a local SQLite database (`data/walkingdad.db`) with full stats, pauses, and per-second speed/distance/steps samples; last 10 shown on the start screen. Includes CSV export, history clearing, and an **Edit** mode for deleting individual sessions. An existing `session_history.json` from an older version is imported automatically on first launch (the original is kept as `data/backups/session_history.json.bak-<timestamp>`).
- **Profiles**: Each household member gets a profile (Settings); pick who's walking at Start; history, CSV export, and Clear follow that walker, and Edit can show everyone or reassign a session. Optional height and weight are stored for calorie estimates
- **Crash recovery**: If the server crashes or restarts mid-session, your stats aren't lost. The start screen offers to restore the interrupted session (paused, ready to resume) or discard it.
- **Settings page**: The gear in the side rail lets you change settings (device name, speed limits, port, and more) from the browser without editing files
- **Dark mode**: Three-state toggle (Light → Dark → System) with localStorage persistence
- **Color themes**: Independent of the Light/Dark/System toggle, via the palette in the side rail. Each theme tints the whole surface, not just buttons, and follows into the browser's own chrome (tab color, etc).
    - Standard palette: Slate is the default; the rest run in spectral order:
      ![Slate](https://img.shields.io/badge/Slate-404040)
      ![Red](https://img.shields.io/badge/Red-850c0c)
      ![Amber](https://img.shields.io/badge/Amber-855d0c)
      ![Lime](https://img.shields.io/badge/Lime-557a0b)
      ![Forest](https://img.shields.io/badge/Forest-0c850c)
      ![Teal](https://img.shields.io/badge/Teal-0c855d)
      ![Cyan](https://img.shields.io/badge/Cyan-0c5d85)
      ![Blue](https://img.shields.io/badge/Blue-0c0c85)
      ![Violet](https://img.shields.io/badge/Violet-5d0c85)
      ![Pink](https://img.shields.io/badge/Pink-850c5d)
    - Special (two-tone swatches, festive fonts, and, except Virginia Tech, an ambient effect that respects reduced-motion settings):
    - ![Virginia Tech](https://img.shields.io/badge/Virginia_Tech-861f41) the university's own brand colors and typography (Chicago Maroon, Impact Orange, Rubik, Crimson Text, verified against VT's official guidelines), plus a maroon/orange square-dot-and-rule accent motif
    - ![Bloom](https://img.shields.io/badge/Bloom-118721) spring, green/pink, Quicksand headings, drifting cherry blossom petals
    - ![Tide](https://img.shields.io/badge/Tide-11818c) summer, turquoise/sand, Pacifico headings, crabs scuttling along the bottom
    - ![Pumpkin](https://img.shields.io/badge/Pumpkin-c2410c) fall, mode-aware: cozy autumn (Rye headings, falling leaves) in Light, spooky Halloween (Creepster headings, glowing eyes) in Dark
    - ![Holly](https://img.shields.io/badge/Holly-b91c1c) Christmas, berry red/evergreen, Mountains of Christmas headings, falling snow
- **Apple Health export**: After a session ends, scan a QR code (or, on an iPhone/iPad running WalkingDad, tap a button) to log it as a Workout on your iPhone, no manual re-entry. Runs entirely through a Shortcut on your own device; no Apple Developer account, no cloud service. See [Apple Health Export](#apple-health-export) below.
- **Cross-platform BLE**: Tested on Windows, macOS, and Linux with retry logic and event loop cleanup
- **Graceful shutdown**: Stops the belt, switches to standby, and disconnects BLE whether you click Shut down in the UI (it asks first), press Ctrl+C, or kill the process. The web UI shows "WalkingDad is shutting down" so you know what happened. Includes an `atexit` safety net as a last resort.
- **No account. No cloud. No phone required.**

## Screenshots

**Start**
![Start Session](images/screenshots/start.png)

**Active**
![Active Session](images/screenshots/active.png)

**Paused**
![Paused Session](images/screenshots/paused.png)

## Quick Start

**Requirements:** Python 3.10+, Bluetooth adapter, compatible WalkingPad (confirmed: C2 / `KS-BLC2`), and Safari 17.5, Chrome 123, Firefox 125, or newer on each device you control it from.

```bash
# Clone and enter the project
git clone git@github.com:SeanathanVT/WalkingDad.git
cd WalkingDad

# Set up a virtual environment
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Power on your WalkingPad, then run
python run.py
```

The app opens your browser automatically at `http://127.0.0.1:5001`. A console window streams timestamped logs; keep it open while the app runs.

**Windows shortcut:** Double-click `start_app.bat` instead of running the commands manually.

**Running tests:** `pip install -r requirements-dev.txt` and `python -m playwright install chromium-headless-shell` (the browser smoke test is skipped without it; on Linux, add `--with-deps` on Debian/Ubuntu, and on Fedora run `sudo dnf install atk at-spi2-core libXcomposite libXdamage libXfixes libXrandr mesa-libgbm libatomic`), then `python -m pytest` (add `--cov=.` for a coverage report) and `ruff check .`. Any warning during the test run fails it (`filterwarnings` in `pyproject.toml`). No treadmill needed. Tests that import `app.py` run with `WALKINGDAD_NO_STARTUP=1` (set in `tests/conftest.py`), which skips its import-time startup: opening the real database, migrating `session_history.json`, the Bluetooth scan, and installing the Ctrl+C/exit handlers. CI runs the same lint and tests on pull/merge requests and on pushes to `main`/`development`, via GitHub Actions (`.github/workflows/ci.yml`) and GitLab CI (`.gitlab-ci.yml`), on Python 3.10 and 3.13, plus a `pip-audit` job that fails on any dependency with a known vulnerability (run it locally with `pip install pip-audit` and `pip-audit -r requirements.txt -r requirements-dev.txt`). Both also check that PR/MR titles follow [Conventional Commits](https://www.conventionalcommits.org/) (`ci/check_pr_title.py`), since squash merges make the title the commit subject.

## Usage

1. Power on your WalkingPad. The app connects automatically on startup (up to 3 attempts with exponential backoff).
2. Click **Start** to begin a session. Stats update in real time.
3. Adjust speed with the control buttons, or click **Pause** to stop the belt.
4. If you step off the pad, the app auto-pauses. Click **Resume** to pick back up. Pausing or resuming with the treadmill's remote is picked up too.
5. Toggle themes or adjust settings with the icons in the side rail. Close the app with **Shut down** at the bottom of the rail.

## Apple Health Export

Logs a completed session to Apple Health as a Workout, without typing anything in by hand. This only works on an iPhone (or iPad/Apple Watch). The Health app doesn't exist on macOS, so the Mac running WalkingDad can hand off the data but can't write it itself. No Apple Developer account is needed; this is a personal Shortcut on your own device, never distributed through the App Store.

**Off by default.** Turn it on first: Settings page (gear icon) → **Apple Health** → the **Enable Apple Health export** toggle. The rest of the section (Shortcut Name field, setup QR or, on an iPhone/iPad, an **Install Shortcut** button) only appears once it's on.

**One-time setup:**

1. With the toggle on, scan the QR code shown there with your iPhone's Camera app, or tap **Install Shortcut** if you're on the iPhone/iPad itself. Either opens Apple's own "Get Shortcut" page for a Shortcut that reads the workout data WalkingDad hands it and logs it via the built-in **Log Workout** action.
2. Tap **Add Shortcut**. That's it. This only needs to happen once per phone.

If you'd rather build the Shortcut by hand (e.g. you're maintaining a fork and want your own copy rather than relying on a link tied to someone else's iCloud account), it's four steps:

1. `Get Dictionary from Input` (reads the JSON handed to the Shortcut).
2. `Log Workout`, with **Type** set to **Walking**, and **Date** / **Duration** / **Calories** / **Distance** each bound via Magic Variable to the matching key from the dictionary above (`start_time`+`date`, `duration_seconds`, `calories`, `distance_km` or `distance_mi`).
3. `Log Health Sample`, with **Type** set to **Steps**, **Value** bound to `steps`, and **Date** to the same start date. The Value field only appears once Shortcuts is allowed to write Steps to Health.
4. Name the Shortcut to match the **Shortcut Name** setting on the Settings page (default `Log WalkingDad Workout`) exactly. This is how WalkingDad's QR code knows which Shortcut to run.

Then Share → Copy iCloud Link in the Shortcuts app, and swap `_APPLE_HEALTH_SHORTCUT_ICLOUD_LINK` in `app.py` for your own link.

**Every session after that:** when a session ends, the start screen shows a **Log to Apple Health** prompt. On a computer, tap it and scan the QR with your iPhone. On an iPhone/iPad, it's a button that runs the Shortcut directly. Once the Shortcut finishes, the phone switches back to WalkingDad in Safari and the prompt clears on every open WalkingDad page, including the computer's. Until then it sticks around (across reloads, navigating elsewhere, closing the browser), or until you tap **Dismiss**. It isn't a one-shot toast you can miss.

**Missed one?** With export on, each session in **Recent Sessions** shows a filled heart once it's been logged and an outline heart if it hasn't (including dismissed ones). Tap **Edit** to get a **Log** button on each unlogged session, which works the same as the prompt (QR on a computer, button on iPhone/iPad), plus a delete button on every session. Only the sessions shown there can be logged this way; raise `history_display_limit` to reach older ones.

The phone reaches WalkingDad at the computer's network address, so this needs WalkingDad listening on the network (`host` `0.0.0.0`, the default), even if the computer itself uses `localhost`. If the phone can't reach it, the workout is still logged; only the prompt stays until you **Dismiss** it.

**Known issue:** older reports describe a Shortcuts bug where the `Log Workout` action's Duration field doesn't bind correctly to a variable. It bound correctly (raw seconds, no conversion needed) in hands-on testing while building this feature, but if your logged workouts ever show the wrong duration, check the Shortcut's Duration field is still wired to the dictionary value rather than a hardcoded default before assuming it's a WalkingDad-side bug.

## Configuration

Every setting except `database_path` and `display_units` (the rail's units button) can be changed from the **Settings page** (gear in the side rail); all of them can be set by editing `data/config.json` directly. Copy `config.json.example` to `data/config.json` to get started; running without the file uses the built-in defaults shown below. Everything WalkingDad writes (settings, database, crash-recovery state, backups) lives in `data/`; files that older versions kept in the app folder are moved there automatically on first start.

| Key | Default | Description |
|---|---|---|
| `ble_device_name` | `"KS-BLC2"` | Your treadmill's Bluetooth name |
| `max_speed_kmh` | `6.0` | Max speed button (~3.7 mph) |
| `min_speed_kmh` | `1.0` | Speed floor; also the Slow preset button |
| `speed_step` | `0.6` | Increment per button press |
| `slow_walk_speed_kmh` | `4.5` | Moderate preset button (~2.8 mph) |
| `kcal_per_mile` | `95` | Calorie estimate constant |
| `resume_grace_period_seconds` | `7` | Seconds before auto-pause can trigger after start/resume (minimum 3) |
| `history_display_limit` | `10` | Sessions shown on the start screen |
| `stale_pause_timeout_minutes` | `30` | A session paused this long is ended and saved automatically; `0` disables |
| `host` | `"0.0.0.0"` | Network interface to bind. Any device that can reach it can control the treadmill (other websites can't); use `"127.0.0.1"` to allow only this computer |
| `port` | `5001` | Server port |
| `waitress_threads` | `16` | Server worker thread count (4-128) |
| `keyboard_shortcuts_enabled` | `true` | Single-key shortcuts (`?` lists them) |
| `apple_health_export_enabled` | `false` | Shows the Log to Apple Health prompt after each session; see [Apple Health Export](#apple-health-export) |
| `apple_health_shortcut_name` | `"Log WalkingDad Workout"` | Must match the installed Shortcut's name exactly; see [Apple Health Export](#apple-health-export) |
| `display_units` | `"imperial"` | `"imperial"` (mph, miles) or `"metric"` (km/h, km); set with the units button in the side rail. Display only: the keys above stay in km/h and per mile |
| `database_path` | `"walkingdad.db"` | SQLite database file (relative to `data/`) |

Changes to most settings take effect immediately via the Settings page. `host`, `port`, `waitress_threads`, and `database_path` require restarting the app.

### Data format versions

The database, `config.json`, and the crash-recovery file `session_state.json` each record a format version (an existing `config.json` gets one on its next Settings save). When a new WalkingDad changes the database format, it first saves a copy as `data/backups/<database file>.v<old>-<timestamp>` (e.g. `walkingdad.db.v2-20261021-090000`). An older WalkingDad won't start on data a newer one has written; the message names the file. To go back to the older version anyway: stop WalkingDad, replace the database file with the backup, and delete any `-wal` / `-shm` files next to it (sessions recorded since the upgrade are lost). Quit any running WalkingDad before starting a newer one: the startup check only notices one running on the same port, and another copy could have its database upgraded underneath it. The CSV export and the Apple Health Shortcut input are not versioned.

## Troubleshooting

- **Won't connect:** Make sure your WalkingPad is powered on and not paired to another device (like your phone). Check the console for log details.
- **"Can't start: ..." in the console:** The message says what's wrong and how to fix it. Most often another program, usually a second WalkingDad, is using the port: close it, or set a different `port` in `config.json` and restart. It also catches a `port` outside 1-65535, a `host` that doesn't resolve, and ports the OS won't allow.
- **Icons missing:** Bootstrap Icons load from a CDN. Make sure your browser has internet access.
- **Stats stop updating:** The app detects a dead BLE connection automatically (during an active session and while paused/idle) and reconnects on its own, retrying for about 7-8 minutes. Only if every attempt fails does it show a **Connection Failed** screen with a **Try Again** button, instead of freezing silently. A paused session stays on its screen instead, with **Reconnect** and **End Session**; the WalkingPad turns itself off after sitting paused for a while, so turn it on before reconnecting. If stats stay stuck without that screen appearing, check the console for `ask_stats` errors and restart the app.
- **macOS BLE quirks:** See [ROADMAP.md](ROADMAP.md) 1.1 (Reliability & Safety) for the full list of cross-platform reliability fixes.

## Credits

Forked and expanded from the original [walkingpad](https://github.com/CodeJawn/walkingpad) app by **[CodeJawn](https://github.com/CodeJawn)**. Solid foundation, good on you, dude. Built on the excellent [`ph4-walkingpad`](https://pypi.org/project/ph4-walkingpad/) library by ph4x, which handles all Bluetooth protocol communication with the treadmill. None of this would work without that reverse engineering effort.

## Roadmap

See [ROADMAP.md](ROADMAP.md) for completed features and planned improvements, organized by theme rather than build order.

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for a history of changes.

## License

See [LICENSE](LICENSE).
