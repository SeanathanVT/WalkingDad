import csv
import io
import json
import os
import pathlib
import re
import sqlite3
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import app
import config
import storage


@pytest.fixture
def client(app_state):
    return app.app.test_client()


@pytest.fixture
def no_loop(monkeypatch, app_state):
    def fail(coro, loop):
        coro.close()
        raise RuntimeError("no BLE loop")

    monkeypatch.setattr(app.asyncio, "run_coroutine_threadsafe", fail)


@pytest.fixture
def running(monkeypatch, app_state):
    monkeypatch.setattr(app, "session_active", True)
    monkeypatch.setattr(app, "belt_running", True)


@pytest.fixture
def paused(monkeypatch, app_state):
    monkeypatch.setattr(app, "session_active", True)
    monkeypatch.setattr(app, "belt_running", False)


def names(scheduled):
    return [c.__name__ for c in scheduled]


def redirects_root(resp):
    return resp.status_code == 302 and resp.headers["Location"].endswith("/")


def raw_pauses(session_id):
    conn = sqlite3.connect(storage._db_path)
    try:
        return conn.execute("SELECT reason, end_time FROM pauses WHERE session_id = ?", (session_id,)).fetchall()
    finally:
        conn.close()


def completed_session(start, steps=100):
    sid = storage.create_session(start.astimezone().isoformat(timespec="seconds"), "pad", None)
    storage.complete_session(sid, {
        "end_time": (start + timedelta(minutes=10)).astimezone().isoformat(timespec="seconds"),
        "elapsed_s": 600, "moving_s": 600, "distance_m": 1000, "steps": steps,
        "calories_kcal": 50, "avg_speed_mps": 1.0,
    })
    return sid


def pending_state(session_id=None, steps=1234):
    return {
        "session_active": True,
        "session_id": session_id,
        "session_start_time": (datetime.now() - timedelta(minutes=5)).isoformat(),
        "current_distance_km": 1.5,
        "current_steps": steps,
        "current_calories": 80.0,
        "current_session_active_seconds": 300,
        "resume_speed_kmh": 3.5,
        "last_dev_dist": 150,
        "last_dev_steps": steps,
    }


# ── GET / ──

def test_root_disconnected(client, monkeypatch):
    monkeypatch.setattr(app, "connected", False)
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"WalkingPad disconnected" in resp.data


def test_connecting_shows_device_panel(client, monkeypatch):
    monkeypatch.setattr(app, "connected", False)
    monkeypatch.setattr(app, "BLE_DEVICE_NAME", "KS-TEST")
    completed_session(datetime.fromisoformat("2026-10-20T14:05"))
    html = client.get("/").get_data(as_text=True)
    assert "KS-TEST" in html
    assert re.search(r'<a [^>]*href="/settings"[^>]*>Change device</a>', html)
    assert "Tuesday, Oct 20, 2:05 PM, Unassigned" in html


def test_connecting_without_history_says_none_yet(client, monkeypatch):
    monkeypatch.setattr(app, "connected", False)
    assert "None yet" in client.get("/").get_data(as_text=True)


def test_connection_titles(client, monkeypatch):
    monkeypatch.setattr(app, "connected", False)
    monkeypatch.setattr(app, "connecting", True)
    assert "Looking for your WalkingPad" in client.get("/").get_data(as_text=True)
    monkeypatch.setattr(app, "connecting", False)
    monkeypatch.setattr(app, "connection_failed", True)
    html = client.get("/").get_data(as_text=True)
    assert "Couldn&#39;t find your WalkingPad" in html or "Couldn't find your WalkingPad" in html
    assert re.search(r'<form method="post" action="/reconnect"', html)


def test_base_links_self_hosted_styles(client):
    html = client.get("/").get_data(as_text=True)
    assert 'href="/static/ledger.css"' in html
    assert 'href="/static/themes.css"' in html
    assert "bootstrap.min.css" not in html


def test_shell_rail_has_named_controls(client):
    html = client.get("/").get_data(as_text=True)
    for name in ("Settings", "Color theme", "Keyboard shortcuts", "Shut down WalkingDad"):
        assert f'aria-label="{name}"' in html
    assert '<dialog id="shortcuts-dialog"' in html
    assert '<dialog id="shutdown-dialog"' in html
    assert 'id="color-theme-menu" popover' in html


def test_shell_has_no_bootstrap(client):
    html = client.get("/").get_data(as_text=True)
    assert "bootstrap.bundle" not in html
    assert "bootstrap-icons" in html
    assert 'src="/static/ledger.js"' in html


def test_color_themes_use_renamed_seasons(client):
    html = client.get("/").get_data(as_text=True)
    assert "id: 'holly', label: 'Holly'" in html
    assert "id: 'pumpkin', label: 'Pumpkin'" in html
    assert "id: 'frost'" not in html and "id: 'harvest'" not in html


def test_saved_old_theme_ids_migrate(client):
    assert "{ frost: 'holly', harvest: 'pumpkin' }" in client.get("/").get_data(as_text=True)


def test_themes_css_drops_old_season_ids():
    css = (pathlib.Path(app.__file__).parent / "static" / "themes.css").read_text()
    assert "frost" not in css and "harvest" not in css


def test_root_idle(client):
    assert b"Ready when you are" in client.get("/").data


def test_root_active(client, running):
    assert b"Walking</h1>" in client.get("/").data


def test_root_paused(client, paused):
    assert b"Paused</h1>" in client.get("/").data


def test_active_controls_post_to_existing_routes(client, running):
    html = client.get("/").get_data(as_text=True)
    for route, keys in [("decrease_speed", "ArrowDown S"), ("increase_speed", "ArrowUp W"), ("min_speed", "L"),
                        ("slow_speed", "K"), ("max_speed", "M"), ("pause_session", "Space")]:
        assert re.search(rf'<form method="post" action="/{route}"[^>]*>\s*<button [^>]*aria-keyshortcuts="{keys}"', html), route
    assert '<form method="post" action="/end_session"' in html


def test_active_belt_ladder_is_a_slider(client, running, monkeypatch):
    monkeypatch.setattr(app, "MIN_SPEED_KMH", 1.0)
    monkeypatch.setattr(app, "MAX_SPEED_KMH", 6.0)
    monkeypatch.setattr(app, "current_speed_kmh", 4.5)
    html = client.get("/").get_data(as_text=True)
    ladder = re.search(r'<div id="belt-ladder"[^>]*>', html).group(0)
    assert 'role="slider"' in ladder and 'tabindex="0"' in ladder
    assert 'aria-valuemin="0.6"' in ladder and 'aria-valuemax="3.7"' in ladder
    assert 'aria-valuenow="2.8"' in ladder and 'aria-valuetext="2.8 mph"' in ladder


def test_selected_preset_is_current_not_pressed(client, running, monkeypatch):
    monkeypatch.setattr(app, "SLOW_WALK_SPEED_KMH", 4.5)
    monkeypatch.setattr(app, "current_speed_kmh", 4.5)
    html = client.get("/").get_data(as_text=True)
    stops = re.findall(r'<button [^>]*class="stop"[^>]*>', html)
    assert len(stops) == 3 and not any("aria-pressed" in b for b in stops)
    assert [("Moderate" in b, 'aria-current="true"' in b) for b in stops] == [(False, False), (True, True), (False, False)]


def test_theme_menu_button_announces_a_menu(client):
    html = client.get("/").get_data(as_text=True)
    assert re.search(r'<button [^>]*id="color-theme-toggle"[^>]*aria-haspopup="menu"', html)


def test_active_controls_start_disabled_while_transitioning(client, running, monkeypatch):
    monkeypatch.setattr(app, "_belt_transitioning", True)
    html = client.get("/").get_data(as_text=True).split('<main ')[1]  # the rail's unit toggle stays usable
    for b in re.findall(r'<button [^>]*type="submit"[^>]*>', html):
        assert " disabled" in b, b
    assert 'aria-disabled="true"' in re.search(r'<div id="belt-ladder"[^>]*>', html).group(0)


def test_paused_parks_the_ladder(client, paused):
    html = client.get("/").get_data(as_text=True)
    assert 'class="panel s8 speed-block is-parked"' in html
    ladder = re.search(r'<div id="belt-ladder"[^>]*>', html).group(0)
    assert 'aria-disabled="true"' in ladder


@pytest.mark.parametrize("state", ["running", "paused"])
def test_transitioning_page_refreshes_without_js(client, monkeypatch, state):
    # Controls render disabled during a belt sequence; with JS off nothing else would re-enable them.
    monkeypatch.setattr(app, "session_active", True)
    monkeypatch.setattr(app, "belt_running", state == "running")
    refresh = '<noscript><meta http-equiv="refresh" content="2"></noscript>'
    assert refresh not in client.get("/").get_data(as_text=True)
    monkeypatch.setattr(app, "_belt_transitioning", True)
    assert refresh in client.get("/").get_data(as_text=True)


def test_key_hints_stay_out_of_accessible_names(client, running, monkeypatch):
    monkeypatch.setattr(app, "MIN_SPEED_KMH", 1.0)
    html = client.get("/").get_data(as_text=True)
    kbds = re.findall(r"<kbd[^>]*>", html)
    assert kbds and all('aria-hidden="true"' in k for k in kbds)
    assert re.search(r'<button [^>]*class="stop"[^>]*aria-label="Slow, 0.6 mph"', html)


@pytest.mark.parametrize("connecting", [True, False])
def test_root_paused_disconnected(client, paused, monkeypatch, connecting):
    # The pad turns itself off after sitting paused; the session must stay
    # reachable (End Session, Reconnect) rather than hide behind CONNECTING.
    monkeypatch.setattr(app, "connected", False)
    monkeypatch.setattr(app, "connecting", connecting)
    monkeypatch.setattr(app, "connection_failed", not connecting)
    html = client.get("/").get_data(as_text=True)
    assert "Paused</h1>" in html
    assert 'id="btn-end"' in html
    assert 'id="btn-resume"' not in html
    assert ('id="btn-reconnect"' in html) is not connecting


def test_phone_viewport_and_manifest(client):
    html = client.get("/").get_data(as_text=True)
    assert 'name="viewport" content="width=device-width' in html
    assert 'rel="manifest"' in html
    with client.get("/static/manifest.json") as resp:
        assert resp.get_json()["display"] == "standalone"


def test_root_pending_restore(client, monkeypatch):
    monkeypatch.setattr(app, "_pending_restore", pending_state())
    data = client.get("/").data
    assert b"was interrupted" in data
    assert b"1,234 steps" in data


def test_active_shortcuts(client, running):
    html = client.get("/").get_data(as_text=True)
    for keys in ("ArrowUp W", "ArrowDown S", "L", "K", "M", "Space"):
        assert f'aria-keyshortcuts="{keys}"' in html
    assert '<dialog id="shortcuts-dialog"' in html


def test_shortcuts_disabled(client, running, monkeypatch):
    monkeypatch.setattr(config, "KEYBOARD_SHORTCUTS_ENABLED", False)
    html = client.get("/").get_data(as_text=True)
    assert "aria-keyshortcuts" not in html
    assert "shortcuts-dialog" not in html
    assert 'aria-label="Keyboard shortcuts"' not in html


def test_paused_shortcut(client, paused):
    html = client.get("/").get_data(as_text=True)
    assert re.search(r'<button id="btn-resume"[^>]*aria-keyshortcuts="Space"', html)
    assert html.count('aria-keyshortcuts="') == 1


@pytest.mark.parametrize("enabled", [True, False])
def test_settings_shortcuts_switch_reflects_config(client, monkeypatch, enabled):
    monkeypatch.setattr(config, "KEYBOARD_SHORTCUTS_ENABLED", enabled)
    html = client.get("/settings").get_data(as_text=True)
    assert ('id="keyboard_shortcuts_enabled" checked>' in html) is enabled


def test_start_has_no_shortcut(client):
    html = client.get("/").get_data(as_text=True)
    assert 'aria-keyshortcuts="' not in html
    assert '<dialog id="shortcuts-dialog"' in html


def test_start_not_connected(client, app_state, monkeypatch):
    monkeypatch.setattr(app, "connected", False)
    assert redirects_root(client.post("/start"))
    assert not app.session_active
    assert not storage.list_active_sessions()
    assert app_state == []


def test_start(client, app_state, monkeypatch):
    monkeypatch.setattr(app, "current_steps", 99)
    monkeypatch.setattr(app, "current_distance_km", 3.0)
    monkeypatch.setattr(app, "_pending_restore", pending_state())
    app.speed_history.append(4.0)
    assert redirects_root(client.post("/start"))
    assert app.session_active and app.belt_running
    assert (app.current_steps, app.current_distance_km, list(app.speed_history)) == (0, 0.0, [])
    assert app._pending_restore is None
    assert [s["id"] for s in storage.list_active_sessions()] == [app._session_id]
    assert os.path.exists(app.SESSION_STATE_FILE)
    assert names(app_state) == ["_start_belt_sequence"]


def test_start_already_active(client, app_state, running):
    assert redirects_root(client.post("/start"))
    assert app_state == []
    assert not storage.list_active_sessions()


def test_start_schedule_failure(client, no_loop):
    assert redirects_root(client.post("/start"))
    assert app.session_active
    assert not app.belt_running
    assert not app._belt_transitioning


# ── /pause, /pause_session ──

@pytest.mark.parametrize("path", ["/pause", "/pause_session"])
def test_pause(client, app_state, path):
    client.post("/start")
    app.speed_history.extend([2.5, 4.2])
    assert redirects_root(client.post(path))
    assert not app.belt_running
    assert app.resume_speed_kmh == 4.2
    assert raw_pauses(app._session_id) == [("manual", None)]
    with open(app.SESSION_STATE_FILE) as f:
        assert json.load(f)["resume_speed_kmh"] == 4.2
    assert names(app_state) == ["_start_belt_sequence", "_pause_belt_sequence"]


def test_pause_not_running(client, app_state, paused):
    assert redirects_root(client.post("/pause"))
    assert app_state == []


def test_pause_schedule_failure(client, running, no_loop):
    assert redirects_root(client.post("/pause"))
    assert not app.belt_running
    assert not app._belt_transitioning


# ── /resume, /resume_session ──

@pytest.mark.parametrize("path", ["/resume", "/resume_session"])
def test_resume(client, app_state, path):
    client.post("/start")
    client.post("/pause")
    assert redirects_root(client.post(path))
    assert app.belt_running
    assert raw_pauses(app._session_id)[0][1] is not None
    assert names(app_state)[-1] == "_resume_belt_sequence"


def test_resume_no_session(client, app_state):
    assert redirects_root(client.post("/resume"))
    assert not app.belt_running
    assert app_state == []


def test_resume_not_connected(client, app_state, paused, monkeypatch):
    monkeypatch.setattr(app, "connected", False)
    assert redirects_root(client.post("/resume"))
    assert not app.belt_running
    assert app_state == []


def test_resume_already_running(client, app_state, running):
    assert redirects_root(client.post("/resume"))
    assert app_state == []


def test_resume_schedule_failure(client, paused, no_loop):
    assert redirects_root(client.post("/resume"))
    assert not app.belt_running
    assert not app._belt_transitioning


def test_belt_routes_render_next_screen_disabled(client, app_state, monkeypatch):
    # The flag is set by the route, not when the sequence first runs on ble_loop,
    # so a quick second press can't hit an enabled Resume/Pause/Start.
    monkeypatch.setattr(app, "ble_loop", SimpleNamespace(is_closed=lambda: False))
    for path, buttons in [("/start", "actionButtons"), ("/pause", "pausedButtons"),
                          ("/resume", "actionButtons"), ("/end_session", "startButtons")]:
        monkeypatch.setattr(app, "_belt_transitioning", False)
        client.post(path)
        assert app._belt_transitioning, path
        assert f"initTransitioning('transitioning-hint', {buttons}, true)" in client.get("/").get_data(as_text=True)


# ── speed ──

@pytest.fixture
def speeds(monkeypatch):
    monkeypatch.setattr(app, "MIN_SPEED_KMH", 1.0)
    monkeypatch.setattr(app, "MAX_SPEED_KMH", 6.0)
    monkeypatch.setattr(app, "SPEED_STEP", 0.5)
    monkeypatch.setattr(app, "SLOW_WALK_SPEED_KMH", 2.0)


@pytest.mark.parametrize(("path", "current", "expected"), [
    ("/increase_speed", 3.0, 35),
    ("/increase_speed", 6.0, 60),
    ("/decrease_speed", 3.0, 25),
    ("/decrease_speed", 1.0, 10),
    ("/min_speed", 3.0, 10),
    ("/slow_speed", 3.0, 20),
    ("/max_speed", 3.0, 60),
])
def test_speed(client, app_state, running, speeds, monkeypatch, path, current, expected):
    monkeypatch.setattr(app, "current_speed_kmh", current)
    assert redirects_root(client.post(path))
    assert names(app_state) == ["_locked_change_speed"]
    assert app_state[0].cr_frame.f_locals["dev_speed"] == expected


@pytest.mark.parametrize(("path", "current", "commanded", "expected"), [
    ("/increase_speed", 3.0, 6.0, 60),  # ramping up to Max: step from what was asked for
    ("/decrease_speed", 3.0, 6.0, 55),
    ("/decrease_speed", 4.0, 2.0, 15),  # ramping down
    ("/increase_speed", 3.0, None, 35),  # nothing asked for (Start, or the remote was used last)
])
def test_speed_step_from_commanded_speed(client, app_state, running, speeds, monkeypatch,
                                         path, current, commanded, expected):
    monkeypatch.setattr(app, "current_speed_kmh", current)
    monkeypatch.setattr(app, "_commanded_speed_kmh", commanded)
    client.post(path)
    assert app_state[0].cr_frame.f_locals["dev_speed"] == expected


def test_rapid_speed_steps_accumulate(client, app_state, running, speeds, monkeypatch):
    monkeypatch.setattr(app, "current_speed_kmh", 3.0)
    client.post("/increase_speed")
    client.post("/increase_speed")  # before any status packet reflects the first
    assert [c.cr_frame.f_locals["dev_speed"] for c in app_state] == [35, 40]


@pytest.mark.parametrize("button", [2, 4])  # the remote's + and -
def test_remote_press_hands_stepping_back_to_the_reported_speed(client, app_state, running, speeds, monkeypatch, button):
    monkeypatch.setattr(app, "_commanded_speed_kmh", 3.0)
    app.process_status_packet(0, 0, 45, button=button)
    client.post("/increase_speed")
    assert app_state[0].cr_frame.f_locals["dev_speed"] == 50


def test_speed_change_queued_under_session_lock(client, app_state, running, monkeypatch):
    held = []

    def record(coro, loop):
        held.append(app._session_state_lock.locked())
        coro.close()

    monkeypatch.setattr(app.asyncio, "run_coroutine_threadsafe", record)
    client.post("/increase_speed")
    assert held == [True]


def test_speed_ignored_while_belt_transitioning(client, app_state, running, monkeypatch):
    monkeypatch.setattr(app, "_belt_transitioning", True)
    for path in ("/increase_speed", "/decrease_speed", "/min_speed", "/slow_speed", "/max_speed", "/set_speed"):
        assert redirects_root(client.post(path, data={"kmh": "3"}))
    assert app_state == []


@pytest.mark.parametrize(("path", "current", "expected"), [
    ("/increase_speed", 3.8, 44),
    ("/decrease_speed", 1.9, 13),
])
def test_speed_step_rounds_not_truncates(client, app_state, running, speeds, monkeypatch, path, current, expected):
    monkeypatch.setattr(app, "SPEED_STEP", 0.6)
    monkeypatch.setattr(app, "current_speed_kmh", current)
    client.post(path)
    assert app_state[0].cr_frame.f_locals["dev_speed"] == expected


@pytest.mark.parametrize("path", ["/increase_speed", "/decrease_speed", "/min_speed", "/slow_speed", "/max_speed",
                                  "/set_speed"])
def test_speed_not_running(client, app_state, paused, path):
    assert redirects_root(client.post(path, data={"kmh": "3"}))
    assert app_state == []


@pytest.mark.parametrize(("kmh", "step", "moderate", "expected"), [
    ("3.3", 0.5, 2.0, 35),  # nearest step from the floor
    ("0.2", 0.5, 2.0, 10),  # below the floor
    ("9", 0.5, 2.0, 60),  # above Max
    ("5.95", 0.6, 4.5, 60),  # Max is off the 0.6 grid (5.8) but nearer
    ("4.52", 0.6, 4.5, 45),  # Moderate is off the grid (4.6) but nearer
    ("4.58", 0.6, 4.5, 46),
    ("3.33", 0, 2.0, 33),  # a zero step doesn't divide by zero
])
def test_set_speed(client, app_state, running, speeds, monkeypatch, kmh, step, moderate, expected):
    monkeypatch.setattr(app, "SPEED_STEP", step)
    monkeypatch.setattr(app, "SLOW_WALK_SPEED_KMH", moderate)
    assert redirects_root(client.post("/set_speed", data={"kmh": kmh}))
    assert names(app_state) == ["_locked_change_speed"]
    assert app_state[0].cr_frame.f_locals["dev_speed"] == expected
    assert app._commanded_speed_kmh == expected / 10


@pytest.mark.parametrize("data", [{}, {"kmh": ""}, {"kmh": "fast"}, {"kmh": "nan"}, {"kmh": "inf"}])
def test_set_speed_rejects_non_numbers(client, app_state, running, data):
    assert client.post("/set_speed", data=data).status_code == 400
    assert app_state == []


def test_speed_schedule_failure(client, running, no_loop):
    assert redirects_root(client.post("/max_speed"))


# ── /end_session ──

def test_end_session(client, app_state, monkeypatch):
    client.post("/start")
    monkeypatch.setattr(app, "current_steps", 500)
    monkeypatch.setattr(app, "current_distance_km", 0.4)
    monkeypatch.setattr(app, "current_session_active_seconds", 300)
    assert redirects_root(client.post("/end_session"))
    history = storage.list_sessions()
    assert [(s["status"], s["steps"]) for s in history] == [("completed", 500)]
    assert not app.session_active and not app.belt_running
    assert (app.current_steps, app.current_distance_km, app.current_session_active_seconds) == (0, 0.0, 0)
    assert app._session_id is None
    assert not os.path.exists(app.SESSION_STATE_FILE)


def test_end_session_schedule_failure(client, no_loop, monkeypatch):
    monkeypatch.setattr(app, "ble_loop", SimpleNamespace(is_closed=lambda: False))
    client.post("/start")
    assert redirects_root(client.post("/end_session"))
    assert [s["status"] for s in storage.list_sessions()] == ["completed"]
    assert not app.session_active
    assert not app._belt_transitioning


def test_end_session_stale_while_running_is_noop(app_state, running):
    app._end_session(stale=True)
    assert app.session_active and app.belt_running
    assert app_state == []
    assert storage.list_sessions() == []


# ── /restore_session, /discard_session ──

def test_restore_session(client, monkeypatch):
    sid = storage.create_session(datetime.now().astimezone().isoformat(timespec="seconds"), "pad", None)
    monkeypatch.setattr(app, "_pending_restore", pending_state(sid))
    assert redirects_root(client.post("/restore_session"))
    assert app.session_active and not app.belt_running
    assert app._pending_restore is None
    assert app._session_id == sid
    assert (app.current_steps, app.current_distance_km, app.resume_speed_kmh) == (1234, 1.5, 3.5)
    assert (app._last_dev_dist, app._last_dev_steps) == (150, 1234)
    assert raw_pauses(sid) == [("shutdown", None)]
    assert os.path.exists(app.SESSION_STATE_FILE)


def test_restore_session_not_connected(client, monkeypatch):
    monkeypatch.setattr(app, "connected", False)
    monkeypatch.setattr(app, "_pending_restore", pending_state())
    assert redirects_root(client.post("/restore_session"))
    assert not app.session_active
    assert app._pending_restore is not None


def test_restore_session_already_active(client, running, monkeypatch):
    monkeypatch.setattr(app, "_pending_restore", pending_state())
    assert redirects_root(client.post("/restore_session"))
    assert app._pending_restore is not None
    assert app.current_steps == 0


def test_restore_session_nothing_pending(client):
    assert redirects_root(client.post("/restore_session"))
    assert not app.session_active


def test_discard_session(client, monkeypatch):
    sid = storage.create_session(datetime.now().astimezone().isoformat(timespec="seconds"), "pad", None)
    monkeypatch.setattr(app, "_pending_restore", pending_state(sid))
    with open(app.SESSION_STATE_FILE, "w") as f:
        json.dump(pending_state(sid), f)
    assert redirects_root(client.post("/discard_session"))
    assert app._pending_restore is None
    assert storage.get_session(sid) is None
    assert not os.path.exists(app.SESSION_STATE_FILE)


def test_discard_session_delete_fails(client, monkeypatch):
    def boom(_):
        raise RuntimeError

    monkeypatch.setattr(storage, "delete_session", boom)
    monkeypatch.setattr(app, "_pending_restore", pending_state("sid"))
    with open(app.SESSION_STATE_FILE, "w") as f:
        f.write("{}")
    assert redirects_root(client.post("/discard_session"))
    assert app._pending_restore is None
    assert not os.path.exists(app.SESSION_STATE_FILE)


def test_discard_session_with_nothing_pending(client, monkeypatch):
    deleted = []
    monkeypatch.setattr(storage, "delete_session", deleted.append)
    assert redirects_root(client.post("/discard_session"))
    assert deleted == []


def test_discard_session_while_active(client, running, monkeypatch):
    monkeypatch.setattr(app, "_pending_restore", pending_state())
    with open(app.SESSION_STATE_FILE, "w") as f:
        f.write("{}")
    assert redirects_root(client.post("/discard_session"))
    assert app._pending_restore is not None
    assert os.path.exists(app.SESSION_STATE_FILE)


# ── history / export ──

def test_export_csv(client, monkeypatch):
    client.post("/start")
    monkeypatch.setattr(app, "current_steps", 777)
    client.post("/end_session")
    resp = client.get("/export_csv")
    assert resp.status_code == 200
    assert resp.headers["Content-Type"].startswith("text/csv")
    assert resp.headers["Content-Disposition"] == "attachment; filename=walkingdad_history.csv"
    header, row = resp.data.decode().splitlines()
    assert header.startswith("date,start_time,end_time,duration_seconds")
    assert row.split(",")[6] == "777"


def test_clear_history(client):
    completed_session(datetime.now())
    resp = client.post("/clear_history")
    assert resp.get_json() == {"status": "cleared"}
    assert storage.list_sessions() == []


def test_dismiss_health_export(client):
    sid = completed_session(datetime.now())
    resp = client.post("/dismiss_health_export")
    assert resp.get_json() == {"status": "dismissed"}
    assert storage.get_session(sid)["health_logged"] == storage.HEALTH_DISMISSED


def test_dismiss_keeps_logged_session_logged(client):
    sid = completed_session(datetime.now())
    storage.set_health_status(sid, storage.HEALTH_LOGGED)
    client.post("/dismiss_health_export", json={"session_id": sid})
    assert storage.get_session(sid)["health_logged"] == storage.HEALTH_LOGGED


def test_health_logged_callback(client, monkeypatch):
    monkeypatch.setattr(app, "APPLE_HEALTH_EXPORT_ENABLED", True)
    sid = completed_session(datetime.now())
    html = client.get("/").get_data(as_text=True)
    assert "x-success=" in html and f'data-session-id="{sid}"' in html

    assert redirects_root(client.get(f"/health_logged/{sid}"))
    assert storage.get_session(sid)["health_logged"] == storage.HEALTH_LOGGED
    assert app._build_stats_payload()["health_status_changed"] == {"id": sid, "status": storage.HEALTH_LOGGED}
    assert 'id="health-export-banner"' not in client.get("/").get_data(as_text=True)


@pytest.mark.parametrize("enabled", [True, False])
def test_history_log_buttons_only_for_unlogged(client, monkeypatch, enabled):
    monkeypatch.setattr(app, "APPLE_HEALTH_EXPORT_ENABLED", enabled)
    logged = completed_session(datetime.now() - timedelta(days=1))
    dismissed = completed_session(datetime.now())
    storage.set_health_status(logged, storage.HEALTH_LOGGED)
    storage.set_health_status(dismissed, storage.HEALTH_DISMISSED)
    html = client.get("/").get_data(as_text=True)
    assert ("health_logged%2F" + dismissed in html) is enabled
    assert "health_logged%2F" + logged not in html
    assert ('class="bi bi-heart-fill health-icon"' in html) is enabled


def test_delete_session(client):
    sid = completed_session(datetime.now())
    storage.append_samples(sid, [(0, 1.0, 1.0, 1, 1, None)])
    resp = client.post(f"/delete_session/{sid}")
    assert resp.get_json() == {"status": "deleted"}
    assert storage.get_session(sid) is None
    assert storage.get_samples(sid) == []


def test_delete_session_refuses_in_progress(client):
    sid = storage.create_session(datetime.now().astimezone().isoformat(timespec="seconds"), "pad", None)
    assert client.post(f"/delete_session/{sid}").status_code == 404
    assert client.post("/delete_session/no-such-id").status_code == 404
    assert storage.get_session(sid) is not None


def test_dismiss_targets_banner_session(client):
    shown = completed_session(datetime.now() - timedelta(hours=1))
    newer = completed_session(datetime.now())  # Ended on another device while the banner was open.
    client.post("/dismiss_health_export", data={"session_id": shown})
    assert storage.get_session(shown)["health_logged"] == storage.HEALTH_DISMISSED
    assert storage.get_session(newer)["health_logged"] == storage.HEALTH_PENDING


def test_health_logged_rejects_unknown_and_in_progress(client):
    active = storage.create_session(datetime.now().astimezone().isoformat(timespec="seconds"), "pad", None)
    assert client.get(f"/health_logged/{active}").status_code == 404
    assert client.get("/health_logged/no-such-id").status_code == 404
    assert storage.get_session(active)["health_logged"] == storage.HEALTH_PENDING
    assert app._build_stats_payload()["health_status_changed"] is None


def test_dismissed_session_does_not_reprompt(client, monkeypatch):
    monkeypatch.setattr(app, "APPLE_HEALTH_EXPORT_ENABLED", True)
    completed_session(datetime.now())
    client.post("/dismiss_health_export")
    assert 'id="health-export-banner"' not in client.get("/").get_data(as_text=True)


# ── /settings ──

def test_settings_get(client):
    resp = client.get("/settings")
    assert resp.status_code == 200
    assert b"Settings" in resp.data


def test_settings_post(client, monkeypatch):
    monkeypatch.setattr(config, "DISPLAY_UNITS", "metric")
    monkeypatch.setattr(app, "APPLE_HEALTH_EXPORT_ENABLED", True)
    new_max = config.MAX_SPEED_KMH - 0.5
    resp = client.post("/settings", data={
        "max_speed_kmh": str(new_max),
        "port": str(config.PORT + 1),
    })
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/?saved=1")
    with open(app._CONFIG_FILE) as f:
        written = json.load(f)
    assert written["max_speed_kmh"] == new_max
    assert written["apple_health_export_enabled"] is False
    assert config.MAX_SPEED_KMH == app.MAX_SPEED_KMH == new_max
    assert config.PORT == written["port"]
    assert config.APPLE_HEALTH_EXPORT_ENABLED is False
    assert app.APPLE_HEALTH_EXPORT_ENABLED is False
    assert written["keyboard_shortcuts_enabled"] is False
    assert config.KEYBOARD_SHORTCUTS_ENABLED is False
    client.post("/settings", data={"keyboard_shortcuts_enabled": "on"})
    assert config.KEYBOARD_SHORTCUTS_ENABLED is True


def test_settings_post_invalid_saves_nothing(client, monkeypatch):
    monkeypatch.setattr(app, "APPLE_HEALTH_EXPORT_ENABLED", False)
    old_max, old_kcal = config.MAX_SPEED_KMH, config.KCAL_PER_MILE
    resp = client.post("/settings", data={
        "max_speed_kmh": str(old_max - 0.5),
        "kcal_per_mile": "",
        "port": "abc",
        "apple_health_export_enabled": "on",
    })
    html = resp.get_data(as_text=True)
    assert resp.status_code == 400
    assert not os.path.exists(app._CONFIG_FILE)
    assert config.MAX_SPEED_KMH == app.MAX_SPEED_KMH == old_max and config.KCAL_PER_MILE == old_kcal
    assert app.APPLE_HEALTH_EXPORT_ENABLED is False
    assert "Nothing was saved. Enter a number for kcal_per_mile, port." in html
    assert re.search(r'id="port"[^>]*value="abc"[^>]*aria-invalid="true"', html)
    assert re.search(r'id="max_speed_kmh"[^>]*value="%s"' % (old_max - 0.5), html)
    assert not re.search(r'id="max_speed_kmh"[^>]*aria-invalid', html)
    assert re.search(r'id="apple_health_export_enabled"[^>]*checked', html)


def test_settings_post_invalid_keeps_the_unsaved_shortcuts_switch_off_the_page(client, monkeypatch):
    monkeypatch.setattr(config, "KEYBOARD_SHORTCUTS_ENABLED", False)
    html = client.post("/settings", data={"port": "abc", "keyboard_shortcuts_enabled": "on"}).get_data(as_text=True)
    assert 'id="keyboard_shortcuts_enabled" checked>' in html  # the form keeps what was ticked
    assert 'id="shortcuts-dialog"' not in html  # but shortcuts stay off until saved


@pytest.mark.parametrize(("days_ago", "dismissed"), [(0, False), (2, True)])
def test_settings_enable_health_export_predismiss(client, monkeypatch, days_ago, dismissed):
    monkeypatch.setattr(app, "APPLE_HEALTH_EXPORT_ENABLED", False)
    sid = completed_session(datetime.now() - timedelta(days=days_ago))
    client.post("/settings", data={"apple_health_export_enabled": "on"})
    assert app.APPLE_HEALTH_EXPORT_ENABLED is True
    assert bool(storage.get_session(sid)["health_logged"]) is dismissed


def test_settings_already_enabled_no_predismiss(client, monkeypatch):
    monkeypatch.setattr(app, "APPLE_HEALTH_EXPORT_ENABLED", True)
    sid = completed_session(datetime.now() - timedelta(days=2))
    client.post("/settings", data={"apple_health_export_enabled": "on"})
    assert not storage.get_session(sid)["health_logged"]


# ── /reconnect ──

@pytest.mark.parametrize(("connected", "connecting", "called"), [
    (False, False, True), (True, False, False), (False, True, False),
])
def test_reconnect(client, monkeypatch, connected, connecting, called):
    calls = []
    monkeypatch.setattr(app, "_start_ble_thread", lambda: calls.append(1))
    monkeypatch.setattr(app, "connected", connected)
    monkeypatch.setattr(app, "connecting", connecting)
    assert redirects_root(client.post("/reconnect"))
    assert bool(calls) is called


def test_reconnect_rejects_get(client, monkeypatch):
    calls = []
    monkeypatch.setattr(app, "_start_ble_thread", lambda: calls.append(1))
    monkeypatch.setattr(app, "connected", False)
    assert client.get("/reconnect").status_code == 405
    assert calls == []


@pytest.mark.parametrize("connection_failed", [True, False])
def test_connecting_page_reconnects_by_post(client, monkeypatch, connection_failed):
    monkeypatch.setattr(app, "connected", False)
    monkeypatch.setattr(app, "connection_failed", connection_failed)
    html = client.get("/").get_data(as_text=True)
    assert '<form method="post" action="/reconnect"' in html
    assert 'href="/reconnect"' not in html


# ── /stats, /stats_stream ──

def test_stats(client, running, monkeypatch):
    monkeypatch.setattr(app, "current_steps", 42)
    resp = client.get("/stats")
    assert resp.headers["Cache-Control"] == "no-store"
    body = resp.get_json()
    assert body["is_connected"] and body["session_active"] and body["is_running"]
    assert body["steps"] == 42


def test_stats_stream(client):
    resp = client.get("/stats_stream", buffered=False)
    assert resp.mimetype == "text/event-stream"
    first = next(iter(resp.response))
    first = first.decode() if isinstance(first, bytes) else first
    assert first.startswith("data: ")
    assert json.loads(first[len("data: "):])["is_connected"] is True
    assert len(app._sse_subscribers) == 1
    resp.close()
    assert app._sse_subscribers == []


def test_stats_stream_close_after_subscriber_already_removed(client):
    resp = client.get("/stats_stream", buffered=False)
    next(iter(resp.response))
    app._sse_subscribers.clear()
    resp.close()
    assert app._sse_subscribers == []


def test_stats_stream_keepalive_and_frames(client, monkeypatch):
    monkeypatch.setattr(app, "_SSE_KEEPALIVE_TIMEOUT_SECONDS", 0.01)
    resp = client.get("/stats_stream", buffered=False)
    chunks = (c.decode() if isinstance(c, bytes) else c for c in resp.response)
    next(chunks)
    assert next(chunks) == ": keepalive\n\n"
    app._sse_subscribers[0].put("data: {}\n\n")
    assert next(chunks) == "data: {}\n\n"
    resp.close()


# ── /shutdown ──

def test_shutdown(client, monkeypatch):
    threads, exits = [], []

    class FakeThread:
        def __init__(self, target, daemon):
            threads.append(target)

        def start(self):
            pass

    monkeypatch.setattr(app.threading, "Thread", FakeThread)
    monkeypatch.setattr(app.os, "_exit", exits.append)
    resp = client.post("/shutdown")
    assert resp.get_json() == {"status": "shutting_down"}
    assert app._shutting_down and app._server_stopping
    assert len(threads) == 1
    assert client.post("/shutdown").get_json() == {"status": "shutting_down"}
    assert len(threads) == 1
    assert exits == []


class _BleLoop:
    def __init__(self):
        self.calls = []

    def is_closed(self):
        return False

    def is_running(self):
        return True

    def stop(self):
        pass

    def call_soon_threadsafe(self, fn):
        self.calls.append(fn)


@pytest.mark.parametrize("fails", [False, True])
def test_shutdown_stops_ble_loop(client, monkeypatch, fails):
    loop, scheduled, timeouts = _BleLoop(), [], []

    class Future:
        def result(self, timeout):
            timeouts.append(timeout)
            if fails:
                raise TimeoutError

    def schedule(coro, ble_loop):
        assert ble_loop is loop
        scheduled.append(coro.__name__)
        coro.close()
        return Future()

    class FakeThread:
        def __init__(self, target, daemon):
            pass

        def start(self):
            pass

    monkeypatch.setattr(app.asyncio, "run_coroutine_threadsafe", schedule)
    monkeypatch.setattr(app.threading, "Thread", FakeThread)
    monkeypatch.setattr(app, "ble_loop", loop)
    assert client.post("/shutdown").get_json() == {"status": "shutting_down"}
    assert scheduled == ["_graceful_shutdown"]
    assert timeouts == [10]
    assert loop.calls == [loop.stop]


class _IdleLoop(_BleLoop):
    def is_running(self):
        return False


class _StuckLoop(_BleLoop):
    def call_soon_threadsafe(self, fn):
        self.calls.append(fn)
        raise RuntimeError("loop closed")


@pytest.mark.parametrize(("loop_cls", "stop_requested"), [(_IdleLoop, False), (_StuckLoop, True)])
def test_shutdown_loop_stop_edge_cases(client, monkeypatch, loop_cls, stop_requested):
    loop = loop_cls()

    def schedule(coro, ble_loop):
        coro.close()
        return SimpleNamespace(result=lambda timeout: None)

    monkeypatch.setattr(app.asyncio, "run_coroutine_threadsafe", schedule)
    monkeypatch.setattr(app.threading, "Thread", lambda target, daemon: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(app, "ble_loop", loop)
    assert client.post("/shutdown").get_json() == {"status": "shutting_down"}
    assert loop.calls == ([loop.stop] if stop_requested else [])


# ── profiles ──

def profile_form(name="Sean", ft="5", inch="10", lb="180"):
    return {"name": name, "height_ft": ft, "height_in": inch, "weight_lb": lb}


def test_create_profile_stores_si_units(client):
    resp = client.post("/profiles", data=profile_form())
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/settings#profiles")
    (p,) = storage.list_profiles()
    assert p["name"] == "Sean"
    assert p["height_m"] == pytest.approx(70 * 0.0254)
    assert p["weight_kg"] == pytest.approx(180 * 0.45359237)


def test_create_profile_blank_stats(client):
    client.post("/profiles", data=profile_form(ft="", inch="", lb=""))
    (p,) = storage.list_profiles()
    assert p["height_m"] is None and p["weight_kg"] is None


@pytest.mark.parametrize("fields, message", [
    ({"name": "  "}, "Name is required."),
    ({"name": "x" * 41}, "Name must be 40 characters or fewer."),
    ({"ft": "2", "inch": "11"}, "Height must be between 3 ft 0 in and 8 ft 0 in."),
    ({"ft": "8", "inch": "1"}, "Height must be between 3 ft 0 in and 8 ft 0 in."),
    ({"inch": "12"}, "Inches must be from 0 to under 12."),
    ({"inch": "-1"}, "Inches must be from 0 to under 12."),
    ({"ft": "tall"}, "Height must be whole feet and inches."),
    ({"inch": "10.5"}, "Height must be whole feet and inches."),
    ({"ft": "2.5", "inch": "6"}, "Height must be whole feet and inches."),
    ({"lb": "49"}, "Weight must be between 50 and 700 lb."),
    ({"lb": "nan"}, "Weight must be between 50 and 700 lb."),
    ({"lb": "heavy"}, "Weight must be a number."),
])
def test_create_profile_rejects_invalid(client, fields, message):
    resp = client.post("/profiles", data=profile_form(**fields))
    assert resp.status_code == 400
    assert message in resp.get_data(as_text=True)
    assert storage.list_profiles() == []


def test_create_profile_keeps_entered_values_on_error(client):
    html = client.post("/profiles", data=profile_form(lb="49")).get_data(as_text=True)
    assert 'name="name" value="Sean"' in html


def test_create_profile_duplicate_name(client):
    storage.create_profile("Sean")
    resp = client.post("/profiles", data=profile_form(name="sean"))
    assert resp.status_code == 400
    assert "already exists" in resp.get_data(as_text=True)


def test_create_profile_offers_unassigned_sessions(client):
    completed_session(datetime.now() - timedelta(days=1))
    resp = client.post("/profiles", data=profile_form())
    (p,) = storage.list_profiles()
    assert f"claim={p['id']}" in resp.headers["Location"]
    html = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert "Assign 1 existing session to Sean?" in html


def test_create_profile_no_offer_without_unassigned(client):
    resp = client.post("/profiles", data=profile_form())
    assert "claim=" not in resp.headers["Location"]


def test_claim_assigns_unassigned_sessions(client):
    sid = completed_session(datetime.now() - timedelta(days=1))
    pid = storage.create_profile("Sean")
    assert client.post(f"/profiles/{pid}/claim").status_code == 302
    assert storage.get_session(sid)["profile"] == pid


def test_claim_unknown_profile_assigns_nothing(client):
    sid = completed_session(datetime.now() - timedelta(days=1))
    client.post("/profiles/nope/claim")
    assert storage.get_session(sid)["profile"] == storage.UNASSIGNED


def test_update_profile(client):
    pid = storage.create_profile("Sean")
    assert client.post(f"/profiles/{pid}", data=profile_form(name="Sean H", lb="175")).status_code == 302
    p = storage.get_profile(pid)
    assert p["name"] == "Sean H"
    assert p["weight_kg"] == pytest.approx(175 * 0.45359237)


def test_update_profile_errors(client):
    storage.create_profile("Kim")
    pid = storage.create_profile("Sean")
    assert client.post(f"/profiles/{pid}", data=profile_form(name="kim")).status_code == 400
    assert client.post(f"/profiles/{pid}", data=profile_form(lb="1")).status_code == 400
    assert client.post("/profiles/nope", data=profile_form(name="New")).status_code == 404
    assert storage.get_profile(pid)["name"] == "Sean"


def test_delete_profile_keeps_sessions(client):
    pid = storage.create_profile("Sean")
    sid = completed_session(datetime.now() - timedelta(days=1))
    storage.assign_unassigned(pid)
    assert client.post(f"/profiles/{pid}/delete").status_code == 302
    assert storage.list_profiles() == []
    assert storage.get_session(sid)["profile"] == storage.UNASSIGNED


def disk_error(*a, **k):
    raise sqlite3.OperationalError("disk I/O error")


@pytest.mark.parametrize(("path", "attr", "data", "status", "expected"), [
    ("/profiles", "create_profile", profile_form(name="Kim"), 500, "save the profile."),
    ("/profiles/{pid}", "update_profile", profile_form(), 500, "save the profile."),
    ("/profiles/{pid}/delete", "delete_profile", None, 500, "delete the profile."),
    ("/profiles/{pid}/claim", "assign_unassigned", None, 302, "/settings#profiles"),
    ("/delete_session/{sid}", "get_session", None, 500, {"status": "error"}),
    ("/session/{sid}/walker", "set_session_profile", {"walker": "unassigned"}, 500, {"status": "error"}),
])
def test_storage_failure_in_route_is_reported(client, caplog, monkeypatch, path, attr, data, status, expected):
    pid, sid = storage.create_profile("Sean"), completed_session(datetime.now())
    monkeypatch.setattr(storage, attr, disk_error)
    resp = client.post(path.format(pid=pid, sid=sid), data=data)
    assert resp.status_code == status
    if isinstance(expected, dict):
        assert resp.get_json() == expected
    elif status == 302:
        assert resp.headers["Location"].endswith(expected)
    else:
        assert expected in resp.get_data(as_text=True)
    assert any(r.levelname == "ERROR" for r in caplog.records)


def test_unassigned_count_failure_skips_the_claim_offer(client, monkeypatch):
    completed_session(datetime.now() - timedelta(days=1))
    monkeypatch.setattr(storage, "count_unassigned", disk_error)
    resp = client.post("/profiles", data=profile_form())
    assert resp.headers["Location"].endswith("/settings#profiles")
    (p,) = storage.list_profiles()
    resp = client.get(f"/settings?claim={p['id']}")
    assert resp.status_code == 200
    assert "Assign 1 existing session" not in resp.get_data(as_text=True)


def test_profile_round_trip_does_not_drift(client):
    client.post("/profiles", data=profile_form())
    (p,) = storage.list_profiles()
    html = client.get("/settings").get_data(as_text=True)
    assert f'action="/profiles/{p["id"]}"' in html
    assert 'name="height_ft" value="5"' in html
    assert 'name="height_in" value="10"' in html
    assert 'name="weight_lb" value="180.0"' in html
    client.post(f"/profiles/{p['id']}", data=profile_form(lb="180.0"))
    saved = storage.get_profile(p["id"])
    assert saved["height_m"] == pytest.approx(p["height_m"])
    assert saved["weight_kg"] == pytest.approx(p["weight_kg"])


# ── walker at Start ──

def test_start_requires_walker_when_profiles_exist(client, app_state):
    storage.create_profile("Sean")
    storage.create_profile("Kim")
    resp = client.post("/start")
    assert resp.status_code == 302 and "walker_error=1" in resp.headers["Location"]
    assert not app.session_active
    assert app_state == []


def test_start_rejects_unknown_walker(client, app_state):
    storage.create_profile("Sean")
    resp = client.post("/start", data={"profile_id": "deleted-in-another-tab"})
    assert "walker_error=1" in resp.headers["Location"]
    assert not app.session_active


def test_start_tags_session_with_walker(client, app_state):
    pid = storage.create_profile("Sean")
    storage.create_profile("Kim")
    client.post("/start", data={"profile_id": pid})
    assert storage.get_session(app._session_id)["profile"] == pid


def test_start_without_profiles_is_unassigned(client, app_state):
    client.post("/start", data={"profile_id": "ignored"})
    assert storage.get_session(app._session_id)["profile"] == storage.UNASSIGNED


def test_start_when_profiles_unreadable_is_unassigned(client, app_state, monkeypatch):
    storage.create_profile("Sean")

    def boom():
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(storage, "list_profiles", boom)
    client.post("/start")
    assert app.session_active
    assert storage.get_session(app._session_id)["profile"] == storage.UNASSIGNED


def test_start_screen_titles_the_walker(client):
    assert "Ready when you are</h1>" in client.get("/").get_data(as_text=True)
    storage.create_profile("Sean")
    assert "Ready when you are, Sean</h1>" in client.get("/").get_data(as_text=True)
    storage.create_profile("Kim")
    assert "Who's walking?</h1>" in client.get("/").get_data(as_text=True)


def test_start_uses_themed_dialogs_not_bootstrap(client, monkeypatch):
    monkeypatch.setattr(config, "APPLE_HEALTH_EXPORT_ENABLED", True)
    monkeypatch.setattr(app, "APPLE_HEALTH_EXPORT_ENABLED", True)
    completed_session(datetime.now())
    html = client.get("/").get_data(as_text=True)
    assert '<dialog id="confirm-dialog"' in html
    assert '<dialog id="health-export-dialog"' in html
    assert "confirm(" not in html
    assert "data-bs-" not in html
    assert "bootstrap." not in html


def test_health_icon_is_focusable(client, monkeypatch):
    monkeypatch.setattr(config, "APPLE_HEALTH_EXPORT_ENABLED", True)
    monkeypatch.setattr(app, "APPLE_HEALTH_EXPORT_ENABLED", True)
    monkeypatch.setattr(app, "HISTORY_DISPLAY_LIMIT", 10)
    completed_session(datetime.now() - timedelta(days=1))
    html = client.get("/").get_data(as_text=True)
    icon = re.search(r'<i class="bi bi-heart health-icon"[^>]*>', html).group(0)
    assert 'tabindex="0"' in icon
    assert 'aria-label="Not logged to Apple Health. Use Edit, then Log, to log it."' in icon
    assert 'data-tip="Not logged to Apple Health. Use Edit, then Log, to log it."' in icon


def test_start_screen_walker_picker(client):
    assert 'id="walker-select"' not in client.get("/").get_data(as_text=True)
    pid = storage.create_profile("Sean")
    html = client.get("/").get_data(as_text=True)
    assert '<label for="walker-select" class="wd-vh">Walker</label>' in html
    assert f'<option value="{pid}" selected>' in html
    assert "Choose a walker" not in html


def test_start_screen_needs_choice_without_previous_walker(client):
    pid = storage.create_profile("Sean")
    storage.create_profile("Kim")
    html = client.get("/").get_data(as_text=True)
    assert '<select id="walker-select" name="profile_id" class="wd-select" required' in html
    assert '<option value="" selected disabled>Choose a walker</option>' in html
    assert f'<option value="{pid}">' in html


def test_start_screen_defaults_to_last_sessions_walker(client):
    storage.create_profile("Sean")
    kim = storage.create_profile("Kim")
    completed_session(datetime.now() - timedelta(hours=1))
    storage.assign_unassigned(kim)
    html = client.get("/").get_data(as_text=True)
    assert f'<option value="{kim}" selected>' in html
    assert "Choose a walker" not in html


def test_start_screen_shows_walker_error(client):
    storage.create_profile("Sean")
    storage.create_profile("Kim")
    assert "Choose who's walking, then press Start walking." in client.get("/?walker_error=1").get_data(as_text=True)


def test_session_screen_shows_walker(client, app_state):
    pid = storage.create_profile("Sean")
    client.post("/start", data={"profile_id": pid})
    html = client.get("/").get_data(as_text=True)
    assert 'id="walker-name"' in html and "Sean" in html


def test_health_banner_names_walker_escaped(client, monkeypatch):
    monkeypatch.setattr(app, "APPLE_HEALTH_EXPORT_ENABLED", True)
    pid = storage.create_profile("<b>Sean</b>")
    completed_session(datetime.now() - timedelta(hours=1))
    storage.assign_unassigned(pid)
    html = client.get("/").get_data(as_text=True)
    assert "&lt;b&gt;Sean&lt;/b&gt;&#39;s session complete." in html


# ── history by walker ──

@pytest.fixture
def walkers(app_state, monkeypatch):
    monkeypatch.setattr(app, "HISTORY_DISPLAY_LIMIT", 10)
    sean, kim = storage.create_profile("Sean"), storage.create_profile("Kim")
    s1 = completed_session(datetime.now() - timedelta(days=3))
    storage.assign_unassigned(sean)
    s2 = completed_session(datetime.now() - timedelta(days=2))
    storage.assign_unassigned(kim)
    s3 = completed_session(datetime.now() - timedelta(days=1))
    return sean, kim, (s1, s2, s3)


def history_ids(html):
    return re.findall(r'<tr data-session-id="([^"]+)"', html)


def test_history_filters_by_walker(client, walkers):
    sean, _kim, (s1, s2, s3) = walkers
    assert history_ids(client.get("/").get_data(as_text=True)) == [s3, s2, s1]
    assert history_ids(client.get(f"/?walker={sean}").get_data(as_text=True)) == [s1]
    assert history_ids(client.get("/?walker=unassigned").get_data(as_text=True)) == [s3]
    assert history_ids(client.get("/?walker=nope").get_data(as_text=True)) == [s3, s2, s1]


def test_history_walker_column(client, walkers):
    html = client.get("/").get_data(as_text=True)
    assert '<td data-walker-cell>Unassigned</td>' in html
    assert '<td data-walker-cell>Sean</td>' in html


def test_history_no_walker_column_without_profiles(client, monkeypatch):
    monkeypatch.setattr(app, "HISTORY_DISPLAY_LIMIT", 10)
    completed_session(datetime.now() - timedelta(days=1))
    html = client.get("/").get_data(as_text=True)
    assert "<td data-walker-cell>" not in html
    assert 'id="history-scope"' not in html
    assert '<h2 id="history-heading">Recent Sessions</h2>' in html


def test_history_empty_filter_keeps_filter_visible(client, monkeypatch):
    monkeypatch.setattr(app, "HISTORY_DISPLAY_LIMIT", 10)
    pid = storage.create_profile("Sean")
    completed_session(datetime.now() - timedelta(days=1))
    html = client.get(f"/?walker={pid}").get_data(as_text=True)
    assert "No sessions for this walker yet." in html
    assert 'id="history-scope"' in html
    assert f'<option value="{pid}" selected>Sean</option>' in html


def test_export_csv_filters_and_names_walker(client, walkers):
    _sean, kim, (_s1, s2, _s3) = walkers
    rows = list(csv.reader(io.StringIO(client.get(f"/export_csv?walker={kim}").get_data(as_text=True))))
    assert rows[0][-1] == "walker"
    assert [(r[10], r[-1]) for r in rows[1:]] == [(s2, "Kim")]


def test_clear_history_scoped_to_walker(client, walkers):
    sean, _kim, (_s1, s2, s3) = walkers
    client.post("/clear_history", data={"walker": sean})
    assert [s["id"] for s in storage.list_sessions()] == [s3, s2]
    client.post("/clear_history", data={"walker": "unassigned"})
    assert [s["id"] for s in storage.list_sessions()] == [s2]


def test_clear_confirm_names_walker_safely(client, walkers):
    sean = walkers[0]
    storage.update_profile(sean, "O'Brien", None, None)
    html = client.get(f"/?walker={sean}").get_data(as_text=True)
    assert 'data-clear-confirm="Clear all of O&#39;Brien&#39;s sessions? This cannot be undone."' in html


def test_profile_weight_round_trip_keeps_hundredths(client):
    client.post("/profiles", data=profile_form(lb="180.25"))
    assert 'name="weight_lb" value="180.25"' in client.get("/settings").get_data(as_text=True)


def test_profile_error_takes_focus(client):
    storage.create_profile("Sean")
    html = client.post("/profiles", data=profile_form(name="sean")).get_data(as_text=True)
    assert 'id="profile-error" class="notice" role="alert" tabindex="-1"' in html
    assert "getElementById('profile-error').focus()" in html


def test_clear_history_with_stale_walker_clears_nothing(client, walkers):
    sean = walkers[0]
    storage.delete_profile(sean)
    resp = client.post("/clear_history", data={"walker": sean})
    assert resp.status_code == 409
    assert len(storage.list_sessions()) == 3


def test_clear_history_when_profiles_unreadable_clears_nothing(client, walkers, monkeypatch):
    def boom():
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(storage, "list_profiles", boom)
    assert client.post("/clear_history", data={"walker": walkers[0]}).status_code == 409
    assert len(storage.list_sessions()) == 3


def test_export_csv_has_no_walker_column_without_profiles(client):
    completed_session(datetime.now() - timedelta(days=1))
    header = client.get("/export_csv").get_data(as_text=True).splitlines()[0]
    assert header == "date,start_time,end_time,duration_seconds,distance_km,distance_mi,steps,calories,avg_speed_kmh,avg_speed_mph,id,has_samples"


def test_add_profile_reachable_without_js(client):
    # The form renders open, so it works with JavaScript off; ledger.js folds it behind the button on load.
    html = client.get("/settings").get_data(as_text=True)
    assert '<div id="add-profile" data-open="false">' in html
    assert re.search(r'<button [^>]*id="add-profile-btn"[^>]*aria-controls="add-profile"[^>]*hidden>', html)
    assert re.search(r'<button [^>]*id="add-profile-cancel"[^>]*hidden>', html)
    assert "data-bs-" not in html
    assert "confirm(" not in html


@pytest.mark.parametrize("enabled", [True, False])
def test_apple_health_section_follows_switch(client, monkeypatch, enabled):
    monkeypatch.setattr(config, "APPLE_HEALTH_EXPORT_ENABLED", enabled)
    monkeypatch.setattr(app, "APPLE_HEALTH_EXPORT_ENABLED", enabled)
    html = client.get("/settings").get_data(as_text=True)
    assert ('<div id="apple-health-collapse" hidden>' in html) is not enabled
    assert 'aria-controls="apple-health-collapse"' in html


def test_settings_labels_name_their_inputs(client):
    html = client.get("/settings").get_data(as_text=True)
    for name in ("ble_device_name", "max_speed_kmh", "min_speed_kmh", "speed_step", "slow_walk_speed_kmh", "kcal_per_mile",
                 "resume_grace_period_seconds", "history_display_limit", "stale_pause_timeout_minutes", "host", "port", "waitress_threads",
                 "apple_health_shortcut_name"):
        assert re.search(rf'<label for="{name}"', html), name
        assert re.search(rf'<input [^>]*id="{name}"[^>]*name="{name}"', html), name


def test_add_profile_form_open_after_create_error(client):
    html = client.post("/profiles", data=profile_form(lb="49")).get_data(as_text=True)
    assert '<div id="add-profile" data-open="true">' in html


# ── history follows the walker; reassigning in Edit ──

def test_history_fragment_for_walker(client, walkers):
    sean, _kim, (s1, _s2, _s3) = walkers
    html = client.get(f"/history?walker={sean}").get_data(as_text=True)
    assert history_ids(html) == [s1]
    assert 'data-heading="Sean&#39;s Sessions"' in html
    assert f'data-walker="{sean}"' in html
    assert "<td data-walker-cell>" not in html
    assert "<html" not in html


def test_history_fragment_scopes(client, walkers):
    _sean, _kim, (s1, s2, s3) = walkers
    unassigned = client.get("/history?walker=unassigned").get_data(as_text=True)
    assert history_ids(unassigned) == [s3]
    assert 'data-heading="Unassigned Sessions"' in unassigned
    everyone = client.get("/history?walker=all").get_data(as_text=True)
    assert history_ids(everyone) == [s3, s2, s1]
    assert "<td data-walker-cell>" in everyone
    assert history_ids(client.get("/history?walker=nope").get_data(as_text=True)) == [s3, s2, s1]


def test_start_screen_history_follows_last_walker(client, walkers, monkeypatch):
    _sean, _kim, (_s1, s2, s3) = walkers
    storage.delete_session(s3)  # Kim's s2 is now the most recent session
    html = client.get("/").get_data(as_text=True)
    assert history_ids(html) == [s2]
    assert "Kim&#39;s Sessions" in html


def test_history_rows_offer_walker_reassignment(client, walkers):
    sean, _kim, (s1, _s2, _s3) = walkers
    html = client.get("/history?walker=all").get_data(as_text=True)
    assert f'<select id="walker-{s1}" class="wd-select wd-select-sm history-walker" data-session-id="{s1}">' in html
    assert f'<option value="{sean}" selected>Sean</option>' in html
    assert '<option value="unassigned" selected>Unassigned</option>' in html


def test_set_session_walker(client, walkers):
    _sean, kim, (_s1, _s2, s3) = walkers
    resp = client.post(f"/session/{s3}/walker", data={"walker": kim})
    assert resp.get_json() == {"status": "ok", "walker": "Kim"}
    assert storage.get_session(s3)["profile"] == kim
    resp = client.post(f"/session/{s3}/walker", data={"walker": "unassigned"})
    assert resp.get_json() == {"status": "ok", "walker": "Unassigned"}
    assert storage.get_session(s3)["profile"] == storage.UNASSIGNED


def test_set_session_walker_rejects_bad_input(client, walkers, app_state):
    sean, kim, (s1, _s2, _s3) = walkers
    assert client.post(f"/session/{s1}/walker", data={"walker": "nope"}).status_code == 400
    assert client.post(f"/session/{s1}/walker", data={"walker": "all"}).status_code == 400
    assert client.post("/session/nope/walker", data={"walker": kim}).status_code == 404
    active = storage.create_session("2026-01-01T08:00:00", None, None)
    assert client.post(f"/session/{active}/walker", data={"walker": kim}).status_code == 404
    assert storage.get_session(s1)["profile"] == sean


# ── display units ──

@pytest.fixture
def unit_settings(monkeypatch):
    for name, value in [("MIN_SPEED_KMH", 1.0), ("MAX_SPEED_KMH", 6.0), ("SLOW_WALK_SPEED_KMH", 4.5), ("SPEED_STEP", 0.6)]:
        monkeypatch.setattr(app, name, value)
        monkeypatch.setattr(config, name, value)
    monkeypatch.setattr(config, "KCAL_PER_MILE", 95)


def test_toggle_units_saves_and_returns(client):
    resp = client.post("/toggle_units")
    assert redirects_root(resp) and config.DISPLAY_UNITS == "metric"
    with open(app._CONFIG_FILE) as f:
        assert json.load(f)["display_units"] == "metric"
    resp = client.post("/toggle_units", data={"next": "settings"})
    assert resp.headers["Location"].endswith("/settings") and config.DISPLAY_UNITS == "imperial"


@pytest.mark.parametrize(("page", "units", "label"), [("/", "imperial", "mph"), ("/settings", "metric", "km/h")])
def test_rail_unit_toggle_names_the_current_unit(client, monkeypatch, page, units, label):
    monkeypatch.setattr(config, "DISPLAY_UNITS", units)
    html = client.get(page).get_data(as_text=True)
    form = re.search(r'<form method="post" action="/toggle_units".*?</form>', html, re.DOTALL).group(0)
    assert f'aria-label="Units: {label}"' in form
    assert ('name="next" value="settings"' in form) is (page == "/settings")


@pytest.mark.parametrize(("units", "speed", "distance", "slow", "per_km"), [
    ("imperial", "2.8 mph", "0.93", "0.6 mph", "0.621371"),
    ("metric", "4.5 km/h", "1.50", "1.0 km/h", "1"),
])
def test_walking_follows_units(client, running, unit_settings, monkeypatch, units, speed, distance, slow, per_km):
    monkeypatch.setattr(config, "DISPLAY_UNITS", units)
    monkeypatch.setattr(app, "current_speed_kmh", 4.5)
    monkeypatch.setattr(app, "current_distance_km", 1.5)
    html = client.get("/").get_data(as_text=True)
    value, unit = speed.split()
    assert f'<span id="speed">{value}</span><span class="unit">{unit}</span>' in html
    assert f'<span id="distance">{distance}</span><span class="unit">{unit.replace("mph", "mi").replace("km/h", "km")}</span>' in html
    assert f'aria-valuetext="{speed}"' in re.search(r'<div id="belt-ladder"[^>]*>', html).group(0)
    assert re.search(rf'<button [^>]*class="stop"[^>]*aria-label="Slow, {slow}"', html)
    assert f'perKm = {per_km}' in html and f'speedUnit = "{unit}"' in html


def test_paused_follows_units(client, paused, unit_settings, monkeypatch):
    monkeypatch.setattr(config, "DISPLAY_UNITS", "metric")
    html = client.get("/").get_data(as_text=True)
    assert "Resume picks it up at 2.0 km/h." in html
    assert 'aria-valuetext="2.0 km/h"' in html and '<span class="unit">km</span>' in html


@pytest.mark.parametrize(("units", "row", "restore"), [
    ("imperial", ("0.62</span> mi", "3.7 mph"), "0.93 mi,"),
    ("metric", ("1.00</span> km", "6.0 km/h"), "1.50 km,"),
])
def test_history_and_restore_follow_units(client, monkeypatch, units, row, restore):
    monkeypatch.setattr(config, "DISPLAY_UNITS", units)
    completed_session(datetime.now())
    monkeypatch.setattr(app, "_pending_restore", pending_state())
    html = client.get("/").get_data(as_text=True)
    assert all(cell in html for cell in row)
    assert restore in html


def test_stats_follow_units(app_state, monkeypatch):
    monkeypatch.setattr(config, "DISPLAY_UNITS", "metric")
    monkeypatch.setattr(app, "current_speed_kmh", 4.5)
    monkeypatch.setattr(app, "current_distance_km", 1.234)
    payload = app._build_stats_payload()
    assert (payload["speed"], payload["distance"], payload["units"]) == (4.5, 1.23, "metric")
    assert (payload["speed_kmh"], payload["distance_km"]) == (4.5, 1.23)


def test_health_export_and_csv_ignore_units(client, monkeypatch):
    monkeypatch.setattr(app, "APPLE_HEALTH_EXPORT_ENABLED", True)
    completed_session(datetime.now())

    def exports():
        html = client.get("/").get_data(as_text=True)
        return re.findall(r"shortcuts://x-callback-url/run-shortcut[^\"']+", html), client.get("/export_csv").data

    imperial = exports()
    monkeypatch.setattr(config, "DISPLAY_UNITS", "metric")
    assert imperial[0] and exports() == imperial


@pytest.mark.parametrize(("units", "shown"), [
    ("imperial", {"max_speed_kmh": "3.7", "min_speed_kmh": "0.6", "speed_step": "0.37", "slow_walk_speed_kmh": "2.8",
                  "kcal_per_mile": "95"}),
    ("metric", {"max_speed_kmh": "6.0", "min_speed_kmh": "1.0", "speed_step": "0.6", "slow_walk_speed_kmh": "4.5",
                "kcal_per_mile": "59"}),
])
def test_settings_fields_follow_units(client, unit_settings, monkeypatch, units, shown):
    monkeypatch.setattr(config, "DISPLAY_UNITS", units)
    html = client.get("/settings").get_data(as_text=True)
    assert ("Max speed (mph)" in html, "Calories per mile" in html) == ((units == "imperial"),) * 2
    for key, value in shown.items():
        assert re.search(rf'id="{key}"[^>]*value="{value}"', html), key


@pytest.mark.parametrize(("units", "form", "stored"), [
    # Unchanged fields keep their stored values instead of drifting through the conversion.
    ("imperial", {"max_speed_kmh": "3.7", "speed_step": "0.37", "kcal_per_mile": "95"},
     {"max_speed_kmh": 6.0, "speed_step": 0.6, "kcal_per_mile": 95}),
    # Changed speeds land on the pad's 0.1 km/h.
    ("imperial", {"max_speed_kmh": "4.0", "speed_step": "0.25"}, {"max_speed_kmh": 6.4, "speed_step": 0.4}),
    ("metric", {"max_speed_kmh": "5.5", "kcal_per_mile": "59"}, {"max_speed_kmh": 5.5, "kcal_per_mile": 95}),
    ("metric", {"kcal_per_mile": "60"}, {"kcal_per_mile": 97}),
])
def test_settings_save_converts_to_stored_units(client, unit_settings, monkeypatch, units, form, stored):
    monkeypatch.setattr(config, "DISPLAY_UNITS", units)
    assert client.post("/settings", data=form).status_code == 302
    with open(app._CONFIG_FILE) as f:
        written = json.load(f)
    assert {k: written[k] for k in stored} == stored
    assert app.MAX_SPEED_KMH == written["max_speed_kmh"]


def test_settings_invalid_shows_values_in_the_display_unit(client, unit_settings):
    html = client.post("/settings", data={"max_speed_kmh": "4.0", "port": "abc"}).get_data(as_text=True)
    assert re.search(r'id="max_speed_kmh"[^>]*value="4.0"', html)
    assert re.search(r'id="speed_step"[^>]*value="0.37"', html)


def test_metric_settings_show_and_save_exact_values(client, unit_settings, monkeypatch):
    monkeypatch.setattr(config, "DISPLAY_UNITS", "metric")
    monkeypatch.setattr(config, "MAX_SPEED_KMH", 5.55)
    assert re.search(r'id="max_speed_kmh"[^>]*value="5.55"', client.get("/settings").get_data(as_text=True))
    client.post("/settings", data={"max_speed_kmh": "5.5"})
    assert config.MAX_SPEED_KMH == 5.5
