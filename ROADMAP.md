# Roadmap

Organized by theme (Area), not build order. Work has never moved through these top to bottom, so grouping by "priority phase" stopped meaning anything. Each item carries its own **Priority** (High/Medium/Low) independent of which Area it's filed under.

## Reliability & Safety

### ✅ 1.1 macOS / Cross-Platform BLE Reliability Fixes
- **Status:** ✅ Complete
- **Changelog:** `[1.0.0]`
- **Priority:** High
- **Files Modified:** `app.py`

A comprehensive set of reliability improvements for Bluetooth Low Energy communication across all platforms (macOS, Windows, Linux). Implemented before the ROADMAP existed.

| Fix | Description |
|---|---|
| **Context Manager Scanning** | Replaced unreliable `BleakScanner.find_device_*()` static methods with `async with BleakScanner()` context manager, more stable on macOS CoreBluetooth and consistent across all platforms |
| **Retry with Exponential Backoff** | 3-retry mechanism (up to 10s wait) handles transient Bluetooth connectivity issues; searches by cached MAC address and device name |
| **Event Loop Cleanup** | Proper task cancellation before loop close prevents resource leaks and crashes on all platforms |
| **Stats Monitor Robustness** | `asyncio.wait_for()` with 2s timeout, proper cancellation handling, no event-loop crashes on errors |
| **Async Sequence Error Handling** | `start_belt()`, `resume_session()` now have try-catch; failures update app state and trigger disconnect handling |
| **Thread-Safe Coroutine Execution** | Error handling on `run_coroutine_threadsafe()` calls; proper state management if queueing fails |
| **Configurable Device Name** | Device name configurable without touching scanner logic; initially a constant in `app.py`, now via `config.json` / Settings page (2.1) |
| **Bleak API Version Compatibility** | Supports both `set_disconn_callback()` (newer) and `set_disconnected_callback()` (older), working across Bleak versions |
| **Stats Monitor Lifecycle Fix** | Global `_stats_monitor_task` tracks active monitor; old tasks cancelled before new ones on resume; cleaned up on disconnect. Fixes metrics-not-updating-after-pause/resume bug |

**Compatibility:** macOS 12+, Windows, Linux · Bleak 0.19+ · Python 3.10+

---

### ✅ 1.2 Graceful Shutdown
- **Status:** ✅ Complete
- **Changelog:** `[1.1.0]`
- **Priority:** High
- **Files Modified:** `app.py`, `run.py`, `templates/*.html`

Multi-layer graceful shutdown ensuring the treadmill belt always stops and BLE disconnects cleanly, regardless of how the process exits. Includes a web UI notification so the user knows shutdown is in progress.

| Layer | Trigger | Description |
|---|---|---|
| **HTTP `/shutdown` route** | User clicks "Close" in the UI, or `run.py` calls it on Ctrl+C | Sets `_server_stopping = True`, awaits `_graceful_shutdown()` via `fut.result(timeout=10)`, stops the BLE event loop, returns HTTP response, then a background thread sleeps 5s and exits via `os._exit(0)` (Waitress suppresses `sys.exit()`) |
| **Signal handlers (`SIGTERM`, `SIGINT`)** | Direct Ctrl+C on Waitress process (rare) | Same cleanup: sets `_server_stopping = True`, stops belt, standby mode, cancels monitor, disconnects BLE, stops event loop, then 2s delay + `os._exit(0)` |
| **`atexit` safety net** | Any process exit not caught by the above layers | Last-resort cleanup that calls `_graceful_shutdown()` with a 5-second timeout to ensure the belt is stopped even on unexpected exits |

Shutdown coroutine (`_graceful_shutdown()`) steps:
1. **Stop Belt**: If `belt_running`, call `controller.stop_belt()` and wait 0.5s
2. **Cancel Monitors**: Cancel `_stats_monitor_task` and `_idle_watchdog_task`, awaiting each `CancelledError`
3. **Standby Mode**: Switch device to `WalkingPad.MODE_STANDBY`
4. **BLE Disconnect**: Call `controller.client.disconnect()` to close the connection cleanly

Additional fixes:
- Duplicate shutdown requests are ignored via thread-safe `_shutting_down` flag protected by `threading.Lock()`
- Uses `os._exit(0)` (not `sys.exit(0)`) for reliable Waitress termination; Waitress catches and suppresses `SystemExit` from `sys.exit()`
- **UI shutdown notification**: all session templates watch the `/stats_stream` SSE connection for `stopping: true` and display "Server is shutting down" message
- **Process-isolated subprocess**: `run.py` launches Waitress via `os.setsid()` so Ctrl+C only hits the wrapper, not Waitress directly; gives the HTTP shutdown path time to complete
- Edge case handling when `ble_loop` or `controller` is None (skip BLE cleanup, exit directly)

---

### ✅ 1.3 Session State Persistence
- **Status:** ✅ Complete
- **Changelog:** `[1.5.0]`
- **Priority:** High
- **Files Modified:** `app.py`, `templates/start_session.html`, `.gitignore`

Cumulative session stats now survive a server crash or restart. In-progress session state is written to `session_state.json` and offered back to the user on next launch instead of being silently lost.

| Feature | Description |
|---|---|
| **Periodic Save** | `_save_session_state()` writes distance/steps/calories/active-time/resume-speed/raw-device-counters to `session_state.json` every 5 seconds while the stats monitor is running |
| **State-Change Saves** | Also saved immediately on `/start`, `/pause`, and `/resume` so a crash right after a transition doesn't lose it |
| **Startup Detection** | On launch, `_load_session_state()` checks for a leftover file from an unclean exit; if found, it's held as a pending restore rather than auto-resumed (no BLE connection to trust yet) |
| **Restore Banner** | Start screen shows a summary (distance, steps, calories, time) of the interrupted session with **Restore Session** / **Discard** actions |
| **Restore Session** | `/restore_session` reinstates the session in **paused** state (belt physically stopped); user hits Resume to reconnect and continue, matching the existing pause/resume flow |
| **Clean-Exit Cleanup** | `session_state.json` is removed once a session is finalized normally: on `/end_session` (after saving to history) and during graceful shutdown (Ctrl+C / signal / `/shutdown`). A clean exit never triggers a restore prompt |
| **Fault Tolerant** | Corrupted or missing `session_state.json` is ignored gracefully |
| **Database Link** | The state file carries the session's database `session_id`, so Restore continues the same record and Discard deletes it; see 2.9 |

---

### ✅ 1.4 Automatic Reconnect on Disconnection
- **Status:** ✅ Complete
- **Changelog:** `[1.8.0]`
- **Priority:** High
- **Files Modified:** `app.py`

An unexpected Bluetooth drop no longer goes straight to the manual "Try Again" screen. The app retries on its own, so walking briefly out of range or a transient glitch heals itself.

| Feature | Description |
|---|---|
| **Bounded Retry** | `_auto_reconnect()` retries `_connect_to_pad()` up to 8 times (`_MAX_RECONNECT_ATTEMPTS`): first attempt immediately, then waits of 5, 10, 20, then 30 s (capped). With each attempt's own scan, about 7-8 minutes in total before falling back to **Connection Failed / Try Again**. Bounded because a powered-off pad and one temporarily out of range look identical |
| **Same Event Loop** | Runs on the existing `ble_loop`, which `_ble_thread()` leaves idling after a disconnect; no new thread, loop, or lock |
| **UI State** | Reuses the existing `connecting` flag, so the console shows the connecting state during retries. With a session open, the paused screen stays up instead (End Session still works), showing a reconnecting note and, once retries give up, a Reconnect button |
| **Session Survives** | The drop pauses a walking session (recorded as an `auto` pause, see 2.9); after reconnecting, Resume continues it |
| **Race Safety** | In-flight belt sequences, speed changes, and reconnect attempts are cancelled before shutdown or before a new connection replaces `controller`, so a stale coroutine can't send commands to the wrong client |

Not configurable: retry counts and delays are module constants in `app.py`.

---

### ✅ 1.5 Auto-End Stale Paused Session
- **Status:** ✅ Complete
- **Changelog:** `[1.8.0]`
- **Priority:** Medium
- **Files Modified:** `app.py`, `config.py`, `config.json.example`, `templates/paused_session.html`, `templates/settings.html`, `README.md`, `tests/test_stale_pause.py`

A session left paused (manual, auto, Bluetooth drop, or restored after a crash) longer than `stale_pause_timeout_minutes` (default 30, `0` disables) is ended exactly as if End Session were pressed: saved to history, state file cleared, back to the start screen.

| Feature | Description |
|---|---|
| **No New Timer** | `_end_session_if_stale_pause()` runs on the existing 1 s SSE broadcaster tick, so it covers every pause path without hooking each one. Timed on the wall clock, since `time.monotonic()` stops during system sleep and a laptop closed overnight is the main case |
| **Shared End Path** | `/end_session` and the auto-end both call `_end_session()`; the auto-end re-checks `belt_running` under the session lock so a Resume racing the timeout wins |
| **UI** | The stats payload now carries `session_active`; the paused screen reloads to the start screen when it flips false |

---

### ✅ 1.6 Port-in-Use Check on Startup
- **Status:** ✅ Complete
- **Changelog:** `[1.8.0]`
- **Priority:** Medium
- **Files Modified:** `run.py`, `start_app.bat`, `README.md`, `tests/test_port_check.py`

`run.py` checks `host`/`port` before spawning Waitress (or opening the browser), exiting with the OS error and the fix on failure.

| Feature | Description |
|---|---|
| **Mirrors Waitress** | `_listen_addrs()` resolves `host` the way Waitress does (`getaddrinfo` with `AF_UNSPEC`/`AI_PASSIVE`, `[...]` stripped, `*` as wildcard, zone-index dedupe) and test-binds every result, so `*`, `localhost`, and IPv6 hosts are probed on each address Waitress will bind, not just the first |
| **Bind, Not Connect** | A `bind()` probe rather than `connect_ex()`, so it also catches Windows-reserved ports and listeners on other interfaces. `create_server()` omits `SO_REUSEADDR` on Windows (Waitress sets it, which would let a second WalkingDad bind over a live listener) and sets it on POSIX, so a TIME_WAIT port from the last run counts as free |
| **Specific Messages** | Separate messages for a port in use (likely a second WalkingDad), a port the OS won't allow (below 1024 on Linux without root, or Windows-reserved), a `host` that doesn't resolve, and a `port` outside 1-65535 (checked up front, since `getaddrinfo` silently wraps 70000 to 4464) |
| **Readable on Windows** | `start_app.bat` pauses on a non-zero exit so the message stays open |

---

### ✅ 1.7 Bluetooth Disconnect Callback Never Registered
- **Status:** ✅ Complete
- **Changelog:** `[Unreleased]`
- **Priority:** High
- **Files Modified:** `app.py`, `tests/test_ble_async.py`

Bleak 3.x takes the disconnect callback only as a `BleakClient` constructor argument, and `ph4-walkingpad`'s `Controller.connect()` passes none, so a drop was only noticed by the staleness watchdogs (~15 s active, ~45 s idle/paused). `app.Controller` subclasses the library's and overrides `connect()` to pass `disconnected_callback=_handle_disconnect`; the dead `set_disconn_callback`/`set_disconnected_callback` branches are gone. The test binds the arguments against the real `BleakClient` signature. Graceful shutdown clears `connected` before its own disconnect so the callback doesn't treat it as a drop.

---

### ✅ 1.8 Commands Ignored After the Physical Remote, and Speed Steps During a Ramp
- **Status:** ✅ Complete
- **Changelog:** `[Unreleased]`
- **Priority:** High
- **Files Modified:** `app.py`, `tests/conftest.py`, `tests/test_app_helpers.py`, `tests/test_ble_async.py`, `tests/test_routes.py`, `tests/test_status_packet.py`
- **Problem:** Seen on a C2 (firmware 6.1.2, software 6.3.0) in a status-packet log:
    - After a press on the physical remote, status byte 16 changed from 3 to 2, and a Pause's `stop_belt()` (speed 0) had no effect until Resume's `start_belt()` about 4 s later. Resume's light-wake probe then took the slowing belt for a running one, and the session auto-paused.
    - A `change_speed()` sent ~0.3 s after another was silently not applied.
    - `+`/`-` step from the reported speed, which lags the target while the belt ramps (Max from 2.2 km/h took ~7 s). The status packet's `app_speed` byte carries the app-set target immediately, in km/h × 10 (`ph4-walkingpad`'s `/30` is wrong for the C2); the remote doesn't update it.
- **Solution:** Reproduce each on the treadmill, then: find what byte 16 means and what makes app commands take effect again after the remote; have the light-wake probe require a rising speed; space or coalesce back-to-back speed commands; step from the speed the app last asked for while the belt ramps toward it.
- **Implementation:** Checked on the C2.
    - **Built:** the light-wake probe requires a fresh speed above the lowest reading since Resume, so a belt slowing to a stop never confirms. Speed commands are at least `_SPEED_COMMAND_SPACING_SECONDS` (1.0 s, unmeasured) apart, and a newer step cancels one still waiting. `+`/`-` step from the speed the app last asked for, so quick presses add up; after a remote speed press (byte 16 = 2 for `+`, 4 for `-`) they step from the reported speed instead. `app_speed` is km/h × 10 on the C2 (byte 14 `0x36` with speed 5.4) but isn't used. Byte 16 (`controller_button`) changes are logged at INFO.
    - **Not reproduced:** byte 16 tracks the last remote button (values below), but the app's `start_belt()` also sets it to 3, so it doesn't mark which side sent the last command. The original Pause ignored after a remote press never came back: a Pause right after a remote press took effect (`app_speed` 0 within 0.5 s). If it shows up again, open a new item with the status-packet log.
    - **Byte 16 values on the C2's remote:** 2 after `+`, 4 after `-`, 3 after the center button stops the belt; restarting with the center button leaves it at 3.

---

### 1.9 Firmware Version Check and Update
- **Status:** Declined: the check requires a KS Fit account, which WalkingDad won't use. Findings kept below in case this is revisited.
- **Priority:** Low
- **Problem:** Updating the pad's firmware takes KingSmith's KS Fit app and an account. The pad reports its versions over the standard Device Information service (a C2 here: firmware 6.1.2, software 6.3.0, Beken BK-BLE-1.0 module) and exposes TI-style over-the-air update characteristics (`f000ffc1`/`f000ffc2`, "Img Identify"/"Img Block"), so WalkingDad could check and update without the app. Firmware behavior also affects 1.8.
- **Solution:** Replicate KS Fit's check and update. On a button press (opt-in, nothing automatic), ask KingSmith's server for the latest firmware for the connected model and compare it with the pad's versions; if newer, download the image from KingSmith and flash it. No firmware is bundled or redistributed.
- **Spike findings (KS Fit 6.6.0, static analysis only, unverified against the live server or a pad):** KS Fit is a Flutter app; the logic is in the Dart AOT snapshot (`libapp.so`, Dart 3.11.1, read with blutter), not Java.
    - **Check needs an account.** `POST {host}/V0.1/index.php` (`xj.kingsmith.com.cn` CN, `eu.api.ks.fit` EU) with form `service=user.firmware`, `xjid`, `token`, `model`, `firmware_ver`, `app_ver`, `type=1`, `product_detail_id`, `uuid`, `wifi_ver`; headers `Authorization` (the same session token), `language`, `appver`, `country`, `timeZoneName`, `timeZoneOffset`. No request signing. `xjid`/`token` come from `service=user.login` (email or phone, `pwd` = MD5 of the password). Response fields: `version`, `url`, `content`, `isLatest`, `model`, `status`. The check means storing the user's KS Fit credentials or token.
    - **Image:** downloaded from the response `url` and sent as raw bytes; the app neither decrypts it nor checks a hash. Whether the pad verifies a signature is unknown.
    - **Procedure:** for Bluetooth-only treadmills (`SingleBleDevice` → `BlueMcuFirmwareManager` → `SingleBlueOta`), the update runs over `fe02`, the normal command characteristic, not the Beken `f000ffc1`/`f000ffc2` OAD service (unused by KS Fit). Framed like normal commands (`0xF7` … `0xFD`): `hand_shake` (2 s reply timeout), then `ing` frames of 15 image bytes each with a reply per frame (1.2 s timeout), then `end`, then reset. Exact frame bytes not yet decoded.
- **Implementation:** Not built. If revisited, build the check only: an update over a 15-byte-per-frame custom protocol on the command characteristic, with no image verification on the app side, risks bricking the controller (recoverable at best over a serial connection). First confirm the parameters and the `model`/`product_detail_id` values for a C2 with one live `user.firmware` request. Decompiled output (jadx, blutter) is kept locally, untracked, in `tmp/ksfit-6.6.0/`.

---

### ✅ 1.10 Resume from the Remote Isn't Detected
- **Status:** ✅ Complete
- **Changelog:** `[Unreleased]`
- **Priority:** High
- **Files Modified:** `app.py`, `templates/paused_session.html`, `README.md`, `tests/conftest.py`, `tests/test_ble_async.py`, `tests/test_status_packet.py`
- **Problem:** Pausing with the physical remote works (auto-pause sees speed 0), but resuming with it doesn't: the session stays paused in the app while the belt runs. Seen on a C2, after both a remote and an app Pause:
    - Status arrives only every 10 s while paused (the idle watchdog's `ask_stats()`; the stats monitor stops on Pause), so the restart showed up up to 10 s late.
    - The remote restarts the belt at 1.6 km/h, not the speed before the pause.
    - Distance and steps from the pad keep accumulating while the app is paused, but active time doesn't, so the session's pace comes out wrong.
    - Byte 16 went 4 to 3 on a remote stop, so 3 doesn't mean "the app sent the last command" as 1.8 assumed; only 2 and 4 (after a remote speed press) are relied on.
- **Solution:** While a session is paused and no belt sequence is running, treat a fresh status showing the belt moving as a Resume: mark the belt running, close the pause, restart the stats monitor, and forget the app's last commanded speed so `+`/`-` step from the reported one. Poll faster while paused (about every 2 s) so the page catches up quickly.
- **Implementation:** `_watch_for_remote_resume()` counts a moving reading as a Resume only after the paused belt has reported 0, so a belt still slowing after an app Pause doesn't resume the session. The idle watchdog pings every 2 s during a paused session (10 s with no session) and starts the stats monitor once the belt runs again; the paused page reloads into the walking view when the stream reports the belt running. Checked on the C2: remote Pause then remote Resume, and app Pause then remote Resume.

---

## Security & Code Quality

### ✅ 2.1 External Configuration File
- **Status:** ✅ Complete
- **Changelog:** `[1.4.0]`
- **Priority:** High
- **Files Modified:** `config.py`, `config.json.example`, `app.py`, `run.py`, `.gitignore`, `README.md`, `templates/base.html`, `templates/settings.html`

All user-tunable settings are now loaded from an optional `config.json` file, with `config.py` providing defaults. A Settings page (gear icon in the header) allows changing any setting from the browser without editing files. Most settings take effect immediately; host, port, and waitress_threads require a restart.

---

### ✅ 2.2 Route Security
- **Status:** ✅ Complete
- **Changelog:** `[1.9.0]`
- **Priority:** High
- **Files Modified:** `app.py`, `templates/connecting.html`, `tests/test_csrf.py`, `tests/test_routes.py`

Routes like `/start`, `/pause`, `/increase_speed` had no CSRF protection, so any website open in a browser on the network could control the treadmill. A `before_request` guard (`_block_cross_site_posts()`) now rejects any non-GET request whose `Origin` isn't the app's own origin (scheme, host, and port), or whose `Sec-Fetch-Site` is `cross-site` or `same-site` (catches it when an extension or proxy strips `Origin`). Requests without either header (curl, `run.py`'s `/shutdown`) pass. `/reconnect` became POST-only (the Connect / Try Again links on the connecting screen are now form buttons), so every state-changing route goes through the guard.

- **Not done, deliberately:** a per-device token. The app is LAN-only and devices on the LAN are trusted by design; the treadmill is only reachable over Bluetooth from home, and anyone at home can press its buttons anyway. A token would add a sign-in step for every phone, break scripts, and add a credential to manage, guarding against a threat that doesn't apply. Revisit only if the app is ever exposed beyond the LAN (tunnel, Tailscale).
- **Known limit:** a deliberate DNS-rebinding attack makes `Origin` match the app's origin and gets through; that takes an attack targeted at this app specifically, so it's accepted. The fix would be a `Host` allowlist (IP literals, `localhost`, the machine's own name), at the cost of breaking access through custom DNS names (`.lan`, Tailscale).

---

### 2.3 Configurable Logging Level
- **Status:** Planned
- **Priority:** Low
- **Problem:** `logging.basicConfig(level=logging.INFO)` is hardcoded. Users cannot enable verbose DEBUG output without editing code.
- **Solution:** Allow setting log level via environment variable (`LOG_LEVEL=DEBUG`) or command-line argument.
- **Implementation:** Read `LOG_LEVEL` from `os.environ` with a default of `INFO`, pass to `logging.basicConfig(level=...)`.

---

### 2.4 Self-Hosted Static Assets
- **Status:** Planned
- **Priority:** Medium
- **Problem:** Bootstrap, Bootstrap Icons, and Google Fonts all load from CDNs in `base.html`, so the UI visibly breaks without internet access (already called out in the README's "Icons missing" troubleshooting entry), at odds with the "runs locally, no cloud" pitch.
- **Solution:** Vendor Bootstrap CSS/JS, Bootstrap Icons, and the always-loaded Google Fonts (Noto Sans, IBM Plex Sans Condensed, JetBrains Mono) into a local `static/` directory and reference them relatively instead of via CDN. The per-special-theme fonts (Rubik/Crimson Text, Quicksand, Pacifico, Rye/Creepster, Mountains of Christmas), fetched only when that theme is selected, can stay CDN-loaded since they're already conditional, or get vendored too as a follow-on.
- **Implementation:** Download and pin the exact versions currently used, serve via Flask's default `static` route, update `base.html`'s `<link>`/`<script>` tags. Pure dependency removal, no functional change.

---

### ✅ 2.5 Unit Tests
- **Status:** ✅ Complete
- **Changelog:** `[1.8.0]`, `[1.9.0]`
- **Priority:** Medium
- **Files Modified:** `app.py`, `run.py`, `requirements-dev.txt`, `pytest.ini`, `ruff.toml`, `.coveragerc`, `.gitignore`, `README.md`, `tests/`

A `pytest` suite covering every module without a treadmill. How to run it: the README's **Running tests** line.

| Area | Coverage |
|---|---|
| **Pure helpers** | Time formatting, calorie estimate, status-field extraction, settings casts and clamps, Apple Health shortcut URLs, stats payload and SSE framing |
| **Status packets** | Distance/step accumulation across device counter resets, calories, speed history filtering and cap, resume speed chosen on auto-pause, liveness stamping (plus the existing active-time and auto-pause tests) |
| **Routes** | Every Flask route through the test client: start/pause/resume/end, speed controls and clamping, restore/discard, CSV export, settings save, `/stats`, `/stats_stream`, `/shutdown` |
| **BLE and async** | A fake controller drives the wake/start/stop sequences, light wake, lock timeouts, the stats monitor, the idle watchdog, disconnect handling, auto-reconnect backoff, scanning, connecting, the BLE thread lifecycle, and signal/HTTP shutdown |
| **Persistence** | Session-state file save/load/clear (including corrupt files), `config.json` writes, and every database helper against a temp SQLite DB, including "log and continue" behavior when storage fails |
| **`run.py`** | Port check, browser launch, the HTTP shutdown call, and `main()`'s Waitress subprocess and Ctrl+C handling |

**Implementation:** `tests/conftest.py` sets `WALKINGDAD_NO_STARTUP=1` before importing `app.py`, so the import skips opening `walkingdad.db`, the JSON migration, the orphan sweep, the BLE thread, the SSE broadcaster, and installing the signal/`atexit` handlers. Its `app_state` fixture resets every module global, points the state file, `config.json`, and the database at `tmp_path`, and records BLE coroutines instead of scheduling them, so tests can run a captured sequence against a fake controller.

**Not covered:** template JavaScript beyond 2.12's smoke test; code that only runs at import (`app.py`'s startup block); the background-thread entry points (SSE broadcaster start, `/shutdown`'s delayed exit); `_ble_thread`'s handlers for errors escaping asyncio's own `run_forever()` and task cleanup; and `run.py`'s Windows branch and `__main__` guard.

---

### ✅ 2.6 Pin Dependency Versions
- **Status:** ✅ Complete
- **Changelog:** `[2.0.0]`
- **Priority:** Medium
- **Files Modified:** `requirements.txt`

Each direct dependency in `requirements.txt` (including `markupsafe`, imported by `app.py`) has a floor at its tested version and a cap below the next major (e.g. `bleak>=3.0.2,<4`), so patch releases still arrive but a breaking major can't. `requirements.txt` is the one record of the tested versions.

---

### ✅ 2.7 Continuous Integration
- **Status:** ✅ Complete
- **Changelog:** `[1.9.0]`
- **Priority:** Medium
- **Files Modified:** `.github/workflows/ci.yml`, `.gitlab-ci.yml`, `requirements-dev.txt`, `ruff.toml`

Pull/merge requests and pushes to `main`/`development` run the lint and test suite on both GitHub Actions and GitLab CI.

| Feature | Description |
|---|---|
| **GitHub Actions** | `.github/workflows/ci.yml` on `ubuntu-latest`, Python 3.10 (the supported floor) and 3.13. Pushes run only on `main`/`development`, so a PR branch isn't tested twice |
| **GitLab CI** | `.gitlab-ci.yml` on the `python:3.10` and `python:3.13` images. Runs a merge-request pipeline when an MR is open, otherwise a branch pipeline, and shows the coverage percentage and a Cobertura report in the MR |
| **Steps** | `pip install -r requirements.txt -r requirements-dev.txt`, `python -m playwright install --with-deps chromium-headless-shell`, `ruff check .`, `python -m pytest --cov=.`. CI reports coverage but never fails on it. A separate `audit` job runs `pip-audit` (2.11) |
| **Lint** | `ruff` pinned in `requirements-dev.txt`, since its default rule set changes between releases. `pyproject.toml` ignores only rules that flag deliberate project style (root logger, catch-all excepts around BLE I/O, naive local datetimes, a `ValueError` raised to share an `except` clause) |
| **Linux only** | BLE is fully mocked, so no Bluetooth hardware or OS-specific stack is needed. `tests/test_run.py` assumes POSIX (macOS/Linux) |

---

### 2.8 Packaged Executable
- **Status:** Planned
- **Priority:** Low
- **Problem:** Running WalkingDad requires cloning the repo, creating a venv, and using a terminal, a barrier for a non-technical household member who just wants to double-click something.
- **Solution:** A packaged, double-clickable build (PyInstaller for Windows/Linux, py2app for macOS) that bundles the Python runtime and dependencies.
- **Implementation:** A build script producing a platform-specific bundle from `run.py`, published as a release asset. `start_app.bat` stays as the source-checkout path for anyone who prefers it.

---

### ✅ 2.9 SQLite Session Storage
- **Status:** ✅ Complete
- **Changelog:** `[1.8.0]`
- **Priority:** Medium
- **Files Modified:** `app.py`, `storage.py`, `units.py`, `samples.py`, `config.py`, `config.json.example`, `.gitignore`, `tests/`

Session data lives in a local SQLite database (`walkingdad.db`, configurable via `database_path`) instead of a JSON file that was fully rewritten on every session end. The schema stores SI units and timezone-aware timestamps and maps onto FIT/TCX concepts, so it doubles as the groundwork for 3.10, 4.2-4.5, 5.2, and 5.3.

| Feature | Description |
|---|---|
| **Storage Module** | `storage.py` (stdlib `sqlite3`, no ORM) is the only place SQL lives. Short-lived connection per call, WAL mode, a module lock for writes |
| **Schema** | `sessions` (UUID `id`, `status` active/completed, `profile`, SI totals, moving vs. elapsed time, `health_logged`, `has_samples`), `pauses` (start/end, reason `manual`/`auto`/`shutdown`), `samples` (per-second `t_ms`, speed, cumulative distance/steps, belt state, reserved `hr_bpm`), `meta` (`schema_version`, migration marker) |
| **Live Lifecycle** | Row created at Start; pauses recorded at manual pause, step-off auto-pause, and Bluetooth drop; completed at End, stale-pause auto-end (1.5), or graceful shutdown |
| **Samples** | ~1/s while walking, at most 1 per 5 s while paused (in practice every third idle-watchdog ping, ~6 s), plus one at the moment of each manual or auto pause, buffered in memory and flushed on the existing 5 s `_save_session_state()` cadence, so a crash loses at most ~5 s. Storage failures are logged, never allowed to stop the belt or block BLE handling |
| **Crash Recovery Link** | `session_state.json` carries the `session_id`: Restore continues the same row (downtime recorded as a `shutdown` pause), Discard deletes it. Unreferenced `active` rows are swept at startup: completed from their last sample, or deleted if they have none |
| **JSON Migration** | One-time, automatic, single transaction: backup to `session_history.json.bak-<timestamp>`, then rename to `.migrated` (both in `data/backups/`). Unparseable records are logged and skipped; an unreadable file is left untouched for a later retry |
| **Unchanged Surface** | `units.legacy_record()` rebuilds the pre-SQLite record shape, so the history table, Apple Health export, and CSV columns are identical (CSV gains trailing `id`, `has_samples`) |

---

### ✅ 2.10 Stored Data Schema Versioning
- **Status:** ✅ Complete
- **Changelog:** `[2.0.0]`
- **Priority:** Medium
- **Files Modified:** `storage.py`, `config.py`, `app.py`, `run.py`, `config.json.example`, `README.md`, `tests/test_storage.py`, `tests/test_config.py`, `tests/test_app_helpers.py`, `tests/test_run.py`

The database, `config.json`, and `session_state.json` each carry a `schema_version`. At startup (`config.prepare_data()`, run by `run.py` after the port check and again by `app.py`):

| Store | Older | Newer than the code |
|---|---|---|
| `walkingdad.db` (`meta.schema_version`) | Backed up to `data/backups/walkingdad.db.v<old>-<timestamp>`, then upgraded one step at a time (`storage._MIGRATIONS`), each in its own transaction | Refuses to start |
| `config.json` | Missing = 1; upgraded in memory (`config._CONFIG_MIGRATIONS`), saved by the next Settings save | Refuses to start |
| `session_state.json` | Missing = 1; upgraded in memory on restore (`app._SESSION_STATE_MIGRATIONS`) | Refuses to start |

Every past `config.json` and `session_state.json` change was additive, so all existing files are version 1. Unknown `config.json` keys log a warning. `sessions.schema_version` records the version a row was created under and never drives migrations.

A newer `session_state.json` is refused even when it says no walk is active: that field can't be trusted in a format this code doesn't know, and misreading it would let the startup sweep close a walk the newer version could recover.

Read-only mode for an older checkout pointed at newer data was considered and deferred: it's only safe for additive changes, which older code can't detect, and it would mean gating every write path.

---

### ✅ 2.11 Dependency Vulnerability Scanning
- **Status:** ✅ Complete
- **Changelog:** `[Unreleased]`
- **Priority:** Medium
- **Files Modified:** `.github/workflows/ci.yml`, `.gitlab-ci.yml`, `.github/dependabot.yml`, `README.md`
- **Problem:** Pinning versions (2.6) fixes what's installed but doesn't catch a known CVE in whatever gets pinned, or a new one disclosed later against an already-pinned version.
- **Solution:** Run `pip-audit` on every pipeline in both CI configs (2.7), and have Dependabot open monthly version-update PRs.
- **Implementation:** An `audit` job in both CI configs, on Python 3.10 and 3.13, runs `pip-audit -r requirements.txt -r requirements-dev.txt`. It resolves the files the way `pip install` would, so it checks every package CI installs, transitive ones included, and 3.10's backports differ from 3.13's. Because the ranges from 2.6 install the newest allowed release, every pipeline checks current advisories against current releases, with no scheduled run. Any known vulnerability fails the job; one with no fixed release yet is skipped with `--ignore-vuln <ID>` and a comment saying why, removed once a fix ships. `.github/dependabot.yml` opens one grouped PR a month each for `pip` and `github-actions`, against `development`. GitHub's Dependabot alerts (a repo setting) cover `main` between pipelines. Dependabot security updates stay off in the repo settings: their PRs always target the default branch, which would bypass `development`; GitLab has only the `audit` job, since its built-in Dependency Scanning needs the Ultimate tier.

---

### ✅ 2.12 Integration Smoke Test
- **Status:** ✅ Complete
- **Changelog:** `[Unreleased]`
- **Priority:** Medium
- **Files Modified:** `tests/test_browser_smoke.py`, `requirements-dev.txt`, `.github/workflows/ci.yml`, `.gitlab-ci.yml`, `README.md`
- **Problem:** 2.5's tests drive each route through Flask's test client, but nothing loads the rendered pages in a real browser and clicks through Start → Pause → Resume → End, so a template JavaScript or front-end wiring regression could still slip through.
- **Solution:** One browser-driven smoke test that boots the app against a mocked BLE device/controller and clicks through the full session lifecycle, asserting each screen renders and each transition lands where expected.
- **Implementation:** `tests/test_browser_smoke.py` drives headless Chromium through Playwright against the app served by Waitress on a free port, with the real SSE broadcaster and belt sequences running on an asyncio loop against `FakeController`. One test clicks Start, Pause, Resume, Pause, End. The others change state on the server side, with no click, and expect the open page to follow on its own: the remote resuming the belt (1.10), the belt stopping while walking (auto-pause), the connection dropping, and a paused session ending (the stale-pause timer). Without Chromium the tests are skipped locally but fail in CI (`CI` set). Both CI configs install Chromium with `playwright install --with-deps`; the browser tests take about 41 s.

---

### 2.13 CONTRIBUTING.md
- **Status:** Planned
- **Priority:** Low
- **Problem:** There's no documented contribution process or versioning policy, which matters more now that 2.7 (CI) and 2.5 (Unit Tests) make outside PRs realistically reviewable.
- **Solution:** A `CONTRIBUTING.md` covering local setup, how to run tests/lint, commit/PR expectations, and the project's versioning policy (semver against `CHANGELOG.md`).
- **Implementation:** Plain markdown doc, no tooling.

---

## User Experience

### ✅ 3.1 Dark Mode
- **Status:** ✅ Complete
- **Changelog:** `[1.0.0]`
- **Priority:** Medium
- **Files Modified:** `templates/base.html`

Three-state theme toggle (Light → Dark → System) with `localStorage` persistence and automatic OS preference following. Cycles: Light (sun) → Dark (moon) → System (display icon). Auto-follows OS theme changes in system mode.

---

### ✅ 3.2 Server-Sent Events for Real-Time Updates
- **Status:** ✅ Complete
- **Changelog:** `[1.6.0]`
- **Priority:** Medium
- **Files Modified:** `app.py`, `run.py`, `config.py`, `config.json.example`, `templates/base.html`, `templates/active_session.html`, `templates/paused_session.html`, `templates/start_session.html`, `templates/settings.html`

Replaced the three templates' `setInterval(fetch('/stats'))` polling loops (1.5s / 3s cadences) with a single `/stats_stream` Server-Sent Events endpoint. A daemon thread broadcasts a stats snapshot to all subscribers once a second via thread-safe per-client queues, independent of whether the belt is running, so active, paused, and start screens all get uniform live updates. `/stats` is kept unchanged for compatibility; both routes now share one `_build_stats_payload()` helper.

Shipping this surfaced a real gap it needed to close first: a dead BLE connection while paused or idle went undetected entirely, since nothing was polling for liveness outside an active session. That's now covered by a dedicated idle/paused connection watchdog with its own staleness threshold, serialized against belt commands, the active stats poll, and speed changes via a lock recreated per connection attempt.

---

### ✅ 3.3 Keyboard Shortcuts
- **Status:** ✅ Complete
- **Changelog:** `[2.0.0]`
- **Priority:** Medium
- **Files Modified:** `app.py`, `config.py`, `config.json.example`, `templates/base.html`, `templates/active_session.html`, `templates/paused_session.html`, `templates/settings.html`, `requirements.txt`, `README.md`, `tests/`

`Space` pauses or resumes; `↑`/`W` and `↓`/`S` step the speed; `L`, `K`, and `M` pick the Slow, Moderate, and Max presets; `?` lists them all. Start and End Session have no key, so a stray press can't start the belt with nobody on it or end a walk.

| Feature | Description |
|---|---|
| **Clicks the Button** | `hotkey()` in `app.py` tags each button with the native `aria-keyshortcuts` attribute (also read by screen readers), from which `base.html` adds a `title` tooltip; one listener in `base.html` clicks the matching enabled button, so a shortcut takes the same form-submit path, double-tap guard, and cross-site check as a click |
| **Stays Out of the Way** | Ignored while typing in a field, with Ctrl/Alt/Cmd held, while a dialog, the color-theme popover, or the phone menu is open, and for `Space` on a button or link focused from the keyboard (Tab), not by a mouse click. A key bound to a disabled button (belt transitioning) is still swallowed, so `Space` doesn't scroll the page. Held keys don't repeat, deliberately unlike e.g. YouTube's volume keys: each press is a locked Bluetooth command |
| **Help Fits the Screen** | `?` builds its list from the current screen's tagged buttons, so it shows only what works there and can't drift from the real bindings. Only `?` needs Bootstrap; the shortcuts keep working if its CDN fails to load |
| **Can Be Turned Off** | `keyboard_shortcuts_enabled` (Settings page, default on), as WCAG 2.1.4 requires for single-character shortcuts. Off removes the attributes and the listener entirely |

---

### ✅ 3.4 Dual-Unit Display (Imperial / Metric Toggle)
- **Status:** ✅ Complete
- **Changelog:** `[Unreleased]`
- **Priority:** Medium
- **Files Modified:** `app.py`, `config.py`, `config.json.example`, `templates/base.html`, `templates/_belt_ladder.html`, `templates/_history_table.html`, `templates/active_session.html`, `templates/paused_session.html`, `templates/start_session.html`, `templates/settings.html`, `static/ledger.css`, `tests/conftest.py`, `tests/test_app_helpers.py`, `tests/test_routes.py`, `tests/test_browser_smoke.py`, `README.md`
- **Problem:** The app always displays imperial units (mph, miles). Users who prefer metric must mentally convert or edit code constants.
- **Solution:** A unit toggle in the side rail switches every displayed speed and distance between mph/mi and km/h/km, Settings included. The choice is a server-side setting, so every device agrees, server-rendered pages never flash the other unit, and the toggle works without JavaScript. The pad, `config.json`, and the database stay metric; CSV export and the Apple Health Shortcut input keep both units, unchanged by the toggle.
- **Implementation:** `display_units` (`"imperial"` or `"metric"`) in config; the rail button posts to `/toggle_units`, which saves it and redirects back (to Settings when sent from there). `_shown()` in `app.py` is the one conversion from km or km/h, used by the page context and `_build_stats_payload()`, whose `speed` and `distance` follow the setting; its new `units` field makes any open page reload when another tab or device switches, and `speed_kmh` and `distance_km` stay metric for scripts reading `/stats`. The context processor gives templates `speed_unit`, `dist_unit`, and `metric`, which name the unit in the speed figure, distance, belt ladder (stop labels, `aria-valuetext`, the drag preview), the live tab title (3.13), Paused's resume speed, the pending-restore card, and the history table (from `legacy_record()`'s existing km and mi fields). `POST /set_speed` and the ladder's snapping stay in km/h. Settings shows the speed fields in the display unit (the step with two decimals in mph, since 0.6 km/h is 0.37 mph) and the calorie constant as Calories per km in metric. A field left unchanged keeps its stored value, so saving can't drift it (6.0 km/h shows as 3.7 mph, which is 5.95 km/h); a changed speed is converted and rounded to the pad's 0.1 km/h, a changed calorie value to a whole kcal per mile. On phones the bottom bar's items share its width, so its six items fit at 320 px (WCAG 1.4.10). `tests/test_routes.py` covers both units on Walking, Paused, the start screen, Settings display and save, and the toggle route, and checks that the Apple Health links and CSV are identical in both units; `tests/test_browser_smoke.py` switches units on Walking and checks a second open tab follows, the tab title, and the ladder's drag preview (about 4 s).

---

### ✅ 3.5 Session History Log
- **Status:** ✅ Complete
- **Changelog:** `[1.2.0]`
- **Priority:** Medium
- **Files Modified:** `app.py`, `templates/start_session.html`, `templates/active_session.html`, `templates/paused_session.html`, `templates/base.html`, `.gitignore`

Stores completed sessions and displays a summary table on the start screen. Includes CSV export and history clearing. Storage is SQLite (see 2.9); it began as a JSON file, `session_history.json`, which is imported automatically.

| Feature | Description |
|---|---|
| **Session Persistence** | On session end (explicit "End Session" button or graceful shutdown), the session's database record is completed with its final stats |
| **Session Record** | The UI and CSV see: date, start_time, end_time, duration_seconds, distance_km, distance_mi, steps, calories, avg_speed_kmh, avg_speed_mph, rebuilt from SI columns by `units.legacy_record()` |
| **Recent Sessions Table** | Start screen displays last 10 sessions (configurable via `HISTORY_DISPLAY_LIMIT`) in a responsive table with date, time, duration, distance, steps, calories, and avg speed |
| **End Session Button** | Red "End Session" button on Active and Paused screens: stops belt, cancels monitor, saves session to history, resets all counters, returns to start screen |
| **CSV Export** | `/export_csv` route generates a downloadable CSV with all historical sessions (full history, no limit) |
| **Clear History** | "Clear" button on start screen with confirmation dialog, calls `/clear_history` POST endpoint to delete completed sessions (never an in-progress one) |
| **Graceful Shutdown Hook** | `_save_session()` called at the start of `_graceful_shutdown()` so in-progress sessions are captured even on Ctrl+C or server Close |
| **Fault Tolerant** | A storage error is logged and shows an empty history rather than breaking the start screen |

---

### 3.6 QR Code for LAN Access
- **Status:** Planned
- **Priority:** Medium
- **Problem:** The app's pitch is controlling the treadmill "from any browser on your network," but there's no way to get from the desktop console to a phone except typing the LAN IP by hand.
- **Solution:** Render a QR code pointing at `http://<lan-ip>:<port>` so a phone can scan-and-go instead.
- **Implementation:** Resolve the LAN IP at startup (`socket`), generate a QR code, show it in `run.py`'s console output and/or a corner of `connecting.html`. 5.1's Apple Health export already added client-side QR rendering (`qrcodejs` via CDN) that this can reuse directly instead of picking a library from scratch.

---

### 3.7 Touch / Swipe Gesture Speed Controls
- **Status:** Planned
- **Priority:** Low
- **Problem:** The primary interaction is a desktop/laptop browser at the desk the WalkingPad sits under, which 3.3 (Keyboard Shortcuts) is meant to serve. On the occasions the control page is pulled up on a phone or tablet as a secondary device, though, every speed change is still a full button tap.
- **Solution:** Add swipe-up/swipe-down gestures over the speed readout on `active_session.html` as a touch-friendly alternative to button taps whenever a touchscreen is in use.
- **Implementation:** `touchstart`/`touchend` delta listeners on the console hero, calling the same `/increase_speed` and `/decrease_speed` routes as the buttons.

---

### ✅ 3.8 Selectable Color Themes
- **Status:** ✅ Complete
- **Changelog:** `[1.7.0]`
- **Priority:** Medium
- **Files Modified:** `templates/base.html`

10 standard color themes (Slate default, plus 9 hues run in even 40° spectral steps: Red, Amber, Lime, Forest, Teal, Cyan, Blue, Violet, Pink) and 5 "special" themes (Virginia Tech, Bloom, Tide, Pumpkin, Holly), selectable independently of the Light/Dark/System toggle via a palette icon in the side rail. Each theme tints the whole surface (backgrounds, cards, browser chrome) through CSS custom properties, not just accent buttons. Special themes add a two-tone swatch, a heading font (fetched only if selected), and, except Virginia Tech, a non-interactive ambient effect (falling petals/snow/leaves, scuttling crabs, glowing eyes) that respects `prefers-reduced-motion`.

---

### ✅ 3.9 Console-Style Interface Redesign
- **Status:** ✅ Complete
- **Changelog:** `[1.7.0]`
- **Priority:** Medium
- **Files Modified:** `templates/base.html`, `templates/active_session.html`, `templates/paused_session.html`, `templates/start_session.html`, `templates/connecting.html`, `static/favicon.ico`, `static/apple-touch-icon.png`

Active, Paused, and Start screens redesigned to read like the WalkingPad's own onboard display: one large tabular-digit instrument-face reading (Speed while walking, elapsed time while paused, a Start control when idle) plus a compact Time/Distance/Steps/Calories readout strip below, with a brief mechanical tick animation on value changes and a colored connection status LED next to the logo. Also added a favicon and "Add to Home Screen" icon using the app's own logo mark instead of the browser default.

---

### 3.10 Heart Rate Display
- **Status:** Planned
- **Priority:** Low
- **Problem:** Heart rate isn't shown during a walk, and calories are a flat `kcal_per_mile` that ignores the walker, their pace, and their effort.
- **Pad as a source:** Ruled out. `ph4-walkingpad`'s status packet (`WalkingPadCurStatus`) carries no heart rate field.
- **Solution:** Connect any device that speaks the standard BLE Heart Rate Service (0x180D / 0x2A37) alongside the pad: chest straps, watches with an HR broadcast mode (Garmin, Polar, Coros), WHOOP broadcast, or an Apple Watch through a bridge app such as HeartCast. Show bpm in the instrument strip and record it to `samples.hr_bpm` (2.9, always NULL today, so no schema change). Heart rate comes in through a source seam, so non-standard devices can be added as adapters.
- **Calorie model:** Ludlow & Weyand 2016 (*J Appl Physiol* 120:481) level-walking equation, `VO2 = 7.15 + 5.97·V²/Ht` mL/kg/min, integrated over per-second belt speed with the walker's height and weight (from 4.5, which ships first); active energy drops the 3.3 resting term. Falls back to `kcal_per_mile` when height or weight is missing. Heart rate isn't used for calories: Keytel 2005, the standard HR equation, was calibrated on running and cycling in fit adults and its error exceeds slow walking's whole burn, while ACSM's walking equation underpredicts level walking (Ludlow & Weyand). The pad sends no calorie value.
- **Soundcore Liberty 4 (later):** The earbuds' HR sensor is proprietary (Soundcore's app must be open; no HRS broadcast) and speaks Soundcore's protocol over Classic Bluetooth RFCOMM, which `bleak` can't reach. Planned as a separate reverse-engineering spike using the decompiled-app plus hardware-capture approach behind OpenSCQ30's Liberty 4 support, then an adapter for the source seam, natively or through OpenSCQ30.
- **Order:** 4.5 profiles and body stats, then the BLE HR source, then the calorie model, then the Liberty 4 adapter.

---

### 3.11 Interval / Programmed Speed Sequences
- **Status:** Planned
- **Priority:** Low
- **Problem:** Speed changes are entirely manual (buttons/presets); there's no way to set up a warm-up → intervals → cool-down pattern and have the belt drive itself.
- **Solution:** Let the user define a sequence of (speed, duration) steps before starting; the app advances through the sequence automatically, calling `controller.change_speed()` at each transition.
- **Implementation:** A small program list (stored client-side or as a new config block); a `_program_task` coroutine running alongside `_stats_monitor` that fires speed changes on schedule; UI to build/save/select a program on the start screen.

---

### ✅ 3.12 Screen Wake Lock During Active Session
- **Status:** ✅ Complete
- **Changelog:** `[1.9.0]`
- **Priority:** Medium
- **Files Modified:** `templates/active_session.html`

The Active screen requests a native screen wake lock (`navigator.wakeLock`) and re-requests it when the tab becomes visible again; leaving the page (Pause/End) releases it. The API only exists in a secure context, so it works on `localhost` and HTTPS but not on a phone loading the app over LAN HTTP.

---

### ✅ 3.13 Live Stats in Browser Tab Title
- **Status:** ✅ Complete
- **Changelog:** `[2.0.0]`
- **Priority:** Low
- **Files Modified:** `templates/active_session.html`

While walking, the tab reads `3.2 mph · 1.40 mi - WalkingDad`: live content first, app name last, the convention most sites follow (tabs truncate from the right). Built from the page's own speed and distance readouts, on load and on each `/stats_stream` tick, so there's one format to change. Pause and End load a new page, which restores the plain title.

---

### 3.14 Update Check
- **Status:** Planned
- **Priority:** Low
- **Problem:** There's no way to know a newer version of WalkingDad exists short of manually checking the repository.
- **Solution:** A manual "Check for updates" button (Settings page) comparing the running version against the latest GitHub release tag. Read-only and opt-in, consistent with the project's zero-telemetry pitch: nothing is sent, one GitHub API request is made only when the button is clicked.
- **Implementation:** A version constant in `app.py`, a route that fetches the latest release tag from the GitHub API on demand, a Settings-page comparison and a link to the release if newer.

---

### ✅ 3.15 Replace Native `confirm()` Dialogs with Themed Modals
- **Status:** ✅ Complete, delivered by 3.21 (one shared themed `<dialog>` for Shut down, Delete, Clear, and profile Delete)
- **Changelog:** `[2.0.0]`
- **Priority:** Medium
- **Problem:** `Close` (`templates/base.html`) and `Clear History` (`templates/start_session.html`) both use the browser's native `confirm()` popup, unlike every other confirmable action in the app (Restore/Discard, Apple Health setup), which uses a styled Bootstrap modal matching dark mode and the active color theme. The native dialog can't be themed and is inconsistent for two fairly consequential actions.
- **Solution:** Replace both `confirm()` calls with a shared themed confirmation modal (title, message, Confirm/Cancel), matching the existing modal pattern already used elsewhere.
- **Implementation:** One reusable modal in `base.html` (title/body/confirm-callback populated per use), wired into the `shutdown-button` and `clear-history-btn` click handlers in place of `confirm()`.

---

### ✅ 3.16 Settings Validation Feedback
- **Status:** ✅ Complete
- **Changelog:** `[Unreleased]`
- **Priority:** Medium
- **Files Modified:** `app.py`, `templates/settings.html`, `static/ledger.css`, `tests/test_routes.py`
- **Problem:** `settings_page()` (`app.py`) silently discards an invalid field value (e.g. typing "abc" into Max Speed), logs a server-side warning, and keeps the old value, but the redirect always shows the same "Settings saved" toast regardless. A user gets a false-positive success message with no indication that specific value didn't take.
- **Solution:** If any field fails validation, save nothing and show the form again with what was typed, a notice naming the fields, and those fields marked invalid, as the profile form does.
- **Implementation:** `_parse_settings_form()` collects the rejected `form_key`s and `settings_page()` re-renders through `_render_settings()` with status 400. The template marks those inputs `aria-invalid` and points them at the focused `role="alert"` notice.

---

### ✅ 3.17 Tablet-Width Responsive Breakpoint
- **Status:** ✅ Complete, delivered by 3.21 (panels stack below 900px; the history table reflows by container width)
- **Changelog:** `[2.0.0]`
- **Priority:** Low
- **Problem:** `base.html` has exactly one `@media (max-width: 480px)` rule, tuned for phone-width screens. Desktop is the primary use case, but the app's own pitch covers "any browser on your network," and 3.7 (Touch/Swipe Gesture Controls) already anticipates a phone/tablet as a secondary device, so there's nothing tuned for the tablet width range in between.
- **Solution:** Add an intermediate breakpoint (e.g. `max-width: 900px`) tuned for tablet-class screens (iPad-size), rather than jumping straight from desktop layout to the 480px phone rules.
- **Implementation:** Audit `console-hero`/`console-strip`/history table layout at common tablet widths (768-1024px) and add a second `@media` block alongside the existing 480px one.

---

### ✅ 3.18 Transition Hint Shows on Every Button Press
- **Status:** ✅ Complete
- **Changelog:** `[1.9.0]`
- **Priority:** Medium
- **Files Modified:** `templates/base.html`, `templates/active_session.html`, `templates/paused_session.html`, `templates/start_session.html`

Submitting a form only disables and dims the buttons now; each page's `#transitioning-hint` follows the SSE `belt_transitioning` flag alone, so it shows only during a real start/pause/resume/end belt sequence, with matching text. A `submitting` flag in `base.html` also keeps the buttons disabled through SSE ticks until the page navigates away (a back/forward-cache restore reloads the page instead, since its belt state is stale), closing a double-tap window. The routes also set `belt_transitioning` before scheduling the sequence, so the next screen renders its buttons already disabled; if no stats update ever arrives, they re-enable after 15 s rather than staying dead. The hint still toggles `display`, so the legitimate post-Start/Resume hint shifts the layout briefly; reserving its space was skipped to avoid a permanent gap on the phone layout.

---

### ✅ 3.19 Phone Layout
- **Status:** ✅ Complete
- **Changelog:** `[1.9.0]`
- **Priority:** Medium
- **Files Modified:** `templates/base.html`, `templates/active_session.html`, `templates/paused_session.html`, `templates/start_session.html`, `static/manifest.json`

Added the missing viewport meta, so phones get a real phone layout instead of a scaled-down desktop page. Under 480px: the reading fills the screen with preset and Pause/End rows docked at the bottom in thumb reach, 44px+ tap targets, a single menu button for the header controls, and session history as stacked cards. A web app manifest lets Add to Home Screen launch full-screen. Desktop layout is unchanged.

---

### 3.20 Settings Sub-Pages
- **Status:** Planned
- **Priority:** Medium
- **Problem:** Settings is one long page whose sections are in the order features shipped (Device first, Server mid-page). Profiles (4.5) sits below Save with its own save model. Labels aren't associated with their inputs (WCAG 1.3.1, 4.1.2), and hints show raw `config.json` keys, which can contradict their label since 3.4 (`kcal_per_mile` under Calories per km, `max_speed_kmh` under a mph field).
- **Solution:** GitLab/GitHub-style sub-pages with a left nav, in conventional order: Walking, Profiles, Calories, History, Keyboard, Apple Health (setup QR at the end of its page), Advanced (Bluetooth name, host/port/threads). Each page has its own Save, which changes only that page's settings. Profiles become opt-in via a `profiles_enabled` switch, off by default; turning it off hides the picker, walker names, and history column/filter/CSV column but keeps profiles and session tags.
- **Implementation:** `/settings/<section>` routes (`/settings` redirects to Walking); `_SETTINGS_SCHEMA` entries gain a section, and the switches join it as booleans; `settings_base.html` plus one template per section; `_active_profiles()` gates the profile UI on the switch. Per-section saving also makes 3.16's per-field feedback simpler.

---

### ✅ 3.21 Ledger Interface Redesign
- **Status:** ✅ Complete
- **Changelog:** `[2.0.0]`
- **Priority:** Medium
- **Files Modified:** `static/ledger.css`, `static/ledger.js`, `static/themes.css`, `templates/base.html`, `templates/start_session.html`, `templates/_history_table.html`, `templates/active_session.html`, `templates/paused_session.html`, `templates/_belt_ladder.html`, `templates/connecting.html`, `templates/settings.html`, `app.py`, `tests/test_routes.py`, `README.md`, `images/screenshots/`
- **Problem:** The 3.9 console look is a Bootstrap page with one inline stylesheet in `base.html`; it has no tablet layout (3.17), two unthemed `confirm()` popups (3.15), and modals, toasts, tooltips and collapses that all depend on Bootstrap's JS.
- **Solution:** Design "Ledger": an icon rail (a labelled bottom bar on phones), one title row per screen with its actions, and quiet panels with tabular numbers. Walking shows a large speed figure with steppers and a belt-ladder slider of the presets; Paused leads with the time and parks the ladder. Every current feature, shortcut and no-JS form POST keeps working. The 15 colour themes keep their current palettes; Virginia Tech follows brand.vt.edu (maroon and burnt orange shaded only, VT neutrals, 2px detail lines, square dots), and the seasonal themes keep their season, font and ambient effect, with Frost renamed Holly and Harvest renamed Pumpkin (saved choices migrate). Delivers 3.15 and 3.17.
- **Deviation:** The live speed figure is about 128px, far above usual app-figure sizes, because it's read from the treadmill.
- **Implementation:** Self-hosted `static/ledger.css` and `static/themes.css` replace the inline styles, and Bootstrap's CSS and JS are gone: native `<dialog>` (Esc or a backdrop click closes, focus returns to the opener), the Popover API for the theme menu, and `hidden` for reveals. The Bootstrap Icons font stays. Same routes and form POSTs, so everything still works without JavaScript. The walker picker sits in Start's title row beside **Start walking**. The belt ladder is a slider over the existing speed commands: a click steps one notch toward it, the arrow and Page keys step, Home and End jump to Slow and Max. Dragging to an arbitrary speed is 3.23. The connection screens show the device and the last walk. Settings labels now name their inputs (part of 3.20). Ambient effects travel relative to their own layer, so they reach the bottom of any page height. Needs Safari 17.5, Chrome 123, or Firefox 125 (the floor for `light-dark()`).

---

### 3.22 Live Speed Chart
- **Status:** Planned
- **Priority:** Low
- **Problem:** Walking and Paused show only the current speed; there's no view of how speed changed over the session.
- **Solution:** A "Speed this session" line chart on Walking and Paused, with a dashed reference at the walker's usual speed.
- **Implementation:** `GET /session/speed` returns 30-second means of the current session's walking samples (`storage.get_samples()`) and the walker's usual speed (total miles over total hours); the page polls it every 30 s and draws a small SVG line. SSE stays the source for live figures. Builds on 3.21.

---

### ✅ 3.23 Click or Drag the Belt Ladder to Any Speed
- **Status:** ✅ Complete
- **Changelog:** `[Unreleased]`
- **Priority:** Low
- **Files Modified:** `app.py`, `templates/_belt_ladder.html`, `templates/active_session.html`, `static/ledger.css`, `tests/test_routes.py`, `tests/test_browser_smoke.py`, `README.md`
- **Problem:** The belt ladder (3.21) only steps one notch per click or key, or jumps to a preset; it can't be clicked or dragged to a speed.
- **Solution:** Clicking or dragging the Walking ladder (mouse or touch) shows the speed under the pointer and sets it on release, snapped to the speed step and kept within min/max.
- **Implementation:** `POST /set_speed` takes `kmh` (the unit of the config, the step, and the pad, so 3.4's display toggle won't touch it), returns 400 unless it's a finite number, clamps it to min/max, and snaps it to the nearest of: a step from the floor (`min_speed_kmh + n × speed_step`), Moderate, or Max. Max and Moderate are usually off that grid (6.0 and 4.5 vs. 5.8 and 4.6 with the defaults), so a drag near them lands on them. It goes through `_set_preset_speed()`, so it shares the presets' session lock, the running/transitioning check, and 1.8's command spacing; a min-to-max jump sends the same single `change_speed()` as **Max**. The page snaps the same way for its preview. Pointer Events with pointer capture: press shows the value in a label above the fill, moves update it, release submits a hidden form (a full POST and redirect like the other buttons). Esc, or the browser cancelling the pointer (a vertical swipe on a phone, `touch-action: pan-y`), puts the ladder back and sends nothing; leaving the ladder mid-drag keeps tracking, as a native range input does. While dragging, SSE still updates the speed figure but not the ladder; a belt transition starting mid-drag cancels it, and a Pause from another device in between makes the server ignore the release. The track's hit area is 28 px tall (the bar stays 12 px). Click-to-set is the single-pointer alternative WCAG 2.5.7 asks for; the arrow, Page, Home, and End keys and the stepper and preset forms are unchanged and work without JavaScript. The Paused ladder stays parked. `tests/test_routes.py` covers the snapping, clamping, and rejected input; `tests/test_browser_smoke.py` adds a click, a drag, an Esc-cancelled drag, and a click on the shown speed while the belt ramps elsewhere (about 14 s).

---

### ✅ 3.24 Ledger Accessibility Follow-ups
- **Status:** ✅ Complete
- **Changelog:** `[2.0.0]`
- **Priority:** Low
- **Files Modified:** `static/ledger.js`, `static/ledger.css`, `static/themes.css`, `templates/base.html`, `templates/_belt_ladder.html`, `templates/active_session.html`, `templates/start_session.html`, `templates/settings.html`, `tests/test_routes.py`, `tests/test_theme_contrast.py`

Four small gaps from 3.21's final review, closed before release:
- **Theme menu:** its group labels are `role="presentation"`, since a menu may hold only groups and items, and its rail button has `aria-haspopup="menu"`.
- **Preset stops:** the selected stop is marked `aria-current="true"` instead of `aria-pressed`, so screen readers announce the current preset rather than a toggle.
- **History:** after a row is deleted, focus moves to the neighbouring row's Delete, or to Edit when none is left, instead of falling to the page (WCAG 2.4.3).
- **Settings:** Add profile renders open, so it works without JavaScript; the page's script folds it behind its button on load.

---

## Stats & Motivation

### 4.1 Estimated Time to Distance Goal
- **Status:** Planned
- **Priority:** Medium
- **Problem:** Users cannot set a target distance and see how long it will take to reach it.
- **Solution:** Add an optional "Target Distance" input on the start screen, then display estimated time remaining during active sessions based on current speed.
- **Implementation:** Simple calculation: `remaining_distance / current_speed`, displayed as MM:SS.

---

### 4.2 Personal Records
- **Status:** Planned
- **Priority:** Medium
- **Problem:** Session history already has everything needed to highlight records, but nothing surfaces them. Every session looks the same as the last.
- **Solution:** Compute and display "bests" on the start screen: longest session, farthest distance, most steps in a day, fastest avg speed (or `max_speed_mps` for top speed, recorded since 2.9).
- **Implementation:** SQL aggregates over completed `sessions` rows in `storage.py` (`MAX(distance_m)`, per-day `SUM(steps)` grouped on the date part of `start_time`), rendered as a small stat row near the history table.

---

### 4.3 Daily / Weekly Goals with Progress Bar
- **Status:** Planned
- **Priority:** Medium
- **Problem:** There's no way to set a target and see progress toward it beyond a single session. Unlike 4.1's live per-session ETA, this tracks progress across multiple sessions over time.
- **Solution:** Let the user set a daily or weekly step/distance goal in Settings; show a progress bar on the start screen summing today's/this week's sessions from history.
- **Implementation:** New config keys (`goal_type`, `goal_target`, `goal_period`); a date-range `SUM` over completed `sessions` rows in `storage.py` (`idx_sessions_start` already indexes `start_time`); progress bar on `start_session.html`.

---

### 4.4 Weekly / Monthly Trend Summary
- **Status:** Planned
- **Priority:** Low
- **Problem:** History is a flat list of individual sessions. There's no sense of trend (more or less active than last week/month).
- **Solution:** Add a compact summary comparing this week's/month's totals (distance, steps, sessions) against the previous period.
- **Implementation:** Aggregate completed `sessions` rows by ISO week/month in `storage.py`; render as text deltas or a minimal inline sparkline. No new charting dependency needed for a first pass.

---

### ✅ 4.5 Per-User Profiles
- **Status:** ✅ Complete
- **Changelog:** `[2.0.0]`
- **Priority:** Low
- **Files Modified:** `storage.py`, `app.py`, `units.py`, `templates/settings.html`, `templates/start_session.html`, `templates/active_session.html`, `templates/paused_session.html`, `templates/base.html`, `tests/`

WalkingDad is shared by a household, but history mixed everyone's sessions together. Profiles (no accounts/auth) attribute each session to a person and hold optional height and weight for 3.10's calorie model.

| Feature | Description |
|---|---|
| **Storage** | A `profiles` table (schema version 3) and profile CRUD in `storage.py`; `sessions.profile` holds the profile id, `'default'` meaning Unassigned. Builds on 2.9's `(profile, start_time)` index and `profile=` filters |
| **Settings** | A Profiles section to add, rename, set height (ft/in) and weight (lb), and delete. Stored in m and kg |
| **Picking the walker** | "Start as Sean ⌄" under the Start button: a native dropdown styled as an inline link, so it scales to many names and keeps keyboard, screen-reader, and phone pickers native. Defaults to the most recent session's walker (or the only profile); with 2+ profiles and no such walker it reads "choose a walker" and is `required`, so Start without a choice shows the browser's validation message. Not a disabled Start button: base.html re-enables Start on every SSE tick, and a disabled button can't be focused or explain itself. `/start` rejects a missing or unknown walker server-side |
| **History** | Follows the walker picked for Start ("Sean's Sessions"); switching walker swaps the table in place via `GET /history?walker=` (no reload, announced to screen readers). Edit mode adds a Show scope (walker / All / Unassigned / names; Walker column only for All) and a per-row Walker dropdown that reassigns the session immediately (`POST /session/<id>/walker`, completed sessions only). CSV export (with a trailing `walker` column once profiles exist) and Clear follow what's shown. Both dropdowns' open lists use the active color theme where customizable selects are supported (Chrome/Edge 135+, Safari 27); elsewhere the native list, dark in dark mode via `color-scheme`. 4.2/4.3 should filter the same way when built |
| **Existing history** | Creating a profile while completed Unassigned sessions exist asks whether to assign them, and asks again on later creations until they're claimed. Deleting a profile moves its sessions back to Unassigned |
| **Elsewhere** | The active and paused screens show the walker; the Apple Health banner names them |

---

### 4.6 Week Summary on Start
- **Status:** Planned
- **Priority:** Medium
- **Problem:** The start screen lists sessions but doesn't say how today or this week went, or how the household's walking compares.
- **Solution:** A KPI strip (today and the last 7 days: miles, sessions, minutes, days walked, average speed) and one lane per profile with a bar per day, the selected walker in ink and today highlighted. Zero states print zeros.
- **Implementation:** A `week_summary()` helper in `app.py` over completed sessions from `storage.list_sessions()`, summing per-session miles as displayed so the totals match the table. Builds on 3.21; 4.4 can reuse it for period deltas.

---

## Data Export & Integrations

### ✅ 5.1 Apple Health Export via Shortcuts
- **Status:** ✅ Complete
- **Changelog:** `[1.8.0]`, `[1.9.0]`
- **Priority:** Low
- **Files Modified:** `app.py`, `config.py`, `config.json.example`, `templates/base.html`, `templates/start_session.html`, `templates/settings.html`, `README.md`

Verified against current Apple documentation before building (the original plan below, kept for history, assumed a network-fetch design that turned out to need correcting): no Apple Developer Program membership is needed (a personal Shortcut is never distributed), and critically, the Health app does not exist on macOS as of Tahoe 26. This can only run on the iPhone, not the Mac WalkingDad itself runs on.

Two QR codes, both self-contained (no fetch back to WalkingDad's server): a **setup QR** (a plain iCloud share link, `Share → Copy iCloud Link` in the Shortcuts app) installs the Shortcut once per phone, and a **per-session QR** (`shortcuts://run-shortcut?name=...&input=text&text=<session JSON>`) runs it with that session's data embedded directly in the URL. Hosting the `.shortcut` file on GitHub and using `shortcuts://import-shortcut?url=...` was tried first and abandoned. It reliably failed with "shortcut URL provided was invalid" across every URL encoding/ordering tried by hand, a known, documented unreliability of GitHub-hosted `.shortcut` files with that scheme, not an encoding bug on WalkingDad's end. An iCloud link is Apple's actual supported distribution path. The Shortcut itself (`Get Dictionary from Input` → `Log Workout`, Type Walking, Date/Duration/Calories/Distance bound via Magic Variable, then `Log Health Sample` for Steps) was hand-built in the Shortcuts app and shared from there, since there's no official API to generate a `.shortcut` file programmatically. When rebuilding it, `Log Health Sample`'s Value row for Steps only appears after granting Shortcuts write access to Steps.

**Off by default.** An `apple_health_export_enabled` setting (Settings page, styled as a pill/slide toggle) gates the whole feature; when off, neither QR nor the start-screen prompt appears. Turning it on doesn't retroactively surface an old, unrelated session that happened to be most recent before the feature existed: the currently-most-recent session is pre-marked as handled on that specific off→on transition, unless it's from today, in which case it's left showing (plausibly the reason someone would enable the feature mid-session in the first place).

The start screen shows a persistent "Log to Apple Health" banner after a session ends, driven by a `health_logged` flag stored on the session record itself (not a one-shot flash). It survives navigation and reloads, and clears once the Shortcut reports success (an `x-success` callback to `/health_logged/<id>`), on an explicit Dismiss (stored as dismissed, not logged), or once a newer session supersedes it. This check is independent of the unrelated `history_display_limit` setting (querying the single most recent session directly rather than reusing the display-limited history list), so setting that to `0` doesn't silently disable Apple Health export too. Tapping the banner opens an in-page modal (no navigation) with the per-session QR, with a link inside to swap to the setup QR for anyone who hasn't installed the Shortcut yet. The Settings page also keeps a permanent copy of the setup QR (inside the same collapsing toggle section) for reinstalling later. QR rendering is client-side (`qrcodejs` via CDN, matching how `base.html` already pulls Bootstrap/Icons/Fonts), no new Python dependency.

This also gave 3.6 (QR Code for LAN Access) a proven client-side QR-rendering approach to reuse rather than starting from scratch.

<details>
<summary>Original plan (superseded by the design above)</summary>

- **Problem:** Completed sessions have nowhere to go besides `session_history.json`/CSV. A native HealthKit integration would require an Apple Developer Program membership and an actual iOS app, which is out of scope.
- **Solution:** Expose a small JSON export endpoint for a session's stats, and document an Apple Shortcuts recipe (`Get Contents of URL` → `Log Workout`) that reads it and logs the session to Apple Health. No app, no developer account: the Shortcut runs entirely on the user's own device.
- **Implementation:** A route returning duration/distance/steps/calories for the most recently completed session (no id needed; reads the last entry in `session_history.json`); a documented Shortcuts recipe in the README. Exporting an arbitrary past session by id is a follow-on, gated on the identifier prerequisite noted in 5.2.

</details>

---

### 5.2 Generic GPX/TCX Export
- **Status:** Planned
- **Priority:** Low
- **Problem:** CSV covers spreadsheets, but most fitness platforms and importers (Strava, RunGap, Health Connect-integrated apps) expect a GPX or TCX file.
- **Solution:** Add a per-session GPX/TCX export alongside the existing CSV export, so users on any platform can hand the file to whatever importer they already use. No direct API integration on WalkingDad's side.
- **Implementation:** The prerequisites exist since 2.9: a stable UUID `sessions.id` (already a CSV column) and per-second `samples`. An `/export/<session_id>.tcx`-style route built from `storage.get_session()` + `get_samples()`: sport Walking (treadmill), distance-only trackpoints from the samples (no GPS since the treadmill doesn't produce one), total time from `elapsed_s` and timer time from `moving_s`. Sessions imported from the old JSON have no samples (`has_samples = 0`), so they'd export as a single summary lap.

---

### 5.3 Session History Import
- **Status:** Planned
- **Priority:** Medium
- **Problem:** `/export_csv` gets history out, but there's no way back in. Migrating to a new machine currently means copying `walkingdad.db` by hand; restoring from a backup CSV isn't possible at all.
- **Solution:** An import action on the Settings or start-screen "Recent Sessions" area that accepts a previously-exported CSV and merges it into the database.
- **Implementation:** An `/import_history` route parsing the uploaded CSV (mirroring `export_csv()`'s column order), validating required fields, and inserting through `storage.py`. The row-to-SI mapping is the same one `storage.migrate_json()` already does for legacy records, so reuse it. Exported CSVs carry each session's `id`, which makes duplicate detection exact; fall back to date/start_time matching for CSVs exported before 2.9.

---

### 5.4 Native HealthKit Companion App
- **Status:** Planned
- **Priority:** Low
- **Problem:** Shortcuts can't log what KS Fit (the WalkingPad's own app) does. As of iOS 27, `Log Workout` takes only type, date, duration, calories and distance: "Walking" has no indoor variant and there's no metadata field, so every session shows as an outdoor walk. `Log Health Sample` has no End Date, so steps are stamped at the session start, and no Shortcuts action (built-in, or third-party such as Actions or Toolbox Pro) can attach samples to a workout.
- **Solution:** A small iOS app whose only job is one Shortcuts action, "Log Treadmill Walk", that takes the same JSON WalkingDad already sends. The installed Shortcut swaps `Log Workout` + `Log Health Sample` for that one action; WalkingDad and the `x-success` callback don't change.
- **Implementation:** An App Intent using `HKWorkoutBuilder`: `.walking` with `HKMetadataKeyIndoorWorkout = true`, energy and distance samples, and a step-count sample spanning start to end, added to the builder so they're attached to the workout. HealthKit is available to a free Apple ID (Personal Team in Xcode; Apple's "Supported capabilities" table lists it for free accounts), so no $99 membership is needed. The catch is that free provisioning expires every 7 days and has to be reinstalled from Xcode on a Mac, and it can't be distributed to anyone else. Prototype first: KS Fit's own workouts don't attach steps either, and Fitness may not show workout steps even when attached, so check that the Indoor Walk label and steps actually appear before committing to the 7-day reinstalls.

---

### 5.5 Apple Health Queue on Start
- **Status:** Planned
- **Priority:** Low
- **Problem:** The start-screen banner (5.1) offers only the most recent session; an older unlogged one can only be logged from the history table.
- **Solution:** An Apple Health card on Start listing the walker's last four sessions, unlogged first, each with Log (opens its QR) or "Logged", and a link to the rest. With export off, it says so and links to Settings.
- **Implementation:** Built from the history records' existing `log_shortcut_url` and `health_logged`; the SSE `health_status_changed` handler updates it as it does the table. Builds on 3.21.

---

## Notes

- Items are grouped by theme (Area), not by execution order; each item's own **Priority** is what signals urgency, not its Area or position in the list.
- New features or bug fixes discovered during development may be added to this roadmap.
- **Google Fit / Health Connect native sync was considered and declined**: the only free path requires a native companion app using the platform SDK (Health Connect has no web/API route in), which is out of scope while WalkingDad stays a pure web app. Revisit only if that constraint changes; 5.2 (GPX/TCX export) is the current cross-platform fallback.
- For questions or feature requests, open an issue on the project repository.
