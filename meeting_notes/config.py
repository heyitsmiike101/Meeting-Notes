"""Persisted device preferences, so you do not re-pick devices every meeting."""

from __future__ import annotations

import json
import os
import re
import socket
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_CONFIG_PATH = Path.home() / ".meeting-notes" / "config.json"

# Where recordings go by default. A visible folder in the home directory, not a
# hidden app-support path: these are the user's meetings, and they will want to
# find, play and delete them without us.
DEFAULT_SAVE_DIR = Path.home() / "Meeting Notes"


def config_path(path: Optional[Path] = None) -> Path:
    """Resolve the config location at call time, not at import time.

    A default argument of ``DEFAULT_CONFIG_PATH`` would be captured when the
    module is first imported, so nothing could redirect it afterwards -- not a
    test, and not the MEETING_NOTES_CONFIG override that lets one machine keep
    separate profiles.
    """
    if path is not None:
        return Path(path)
    override = os.environ.get("MEETING_NOTES_CONFIG")
    return Path(override) if override else DEFAULT_CONFIG_PATH


def load_config(path: Optional[Path] = None) -> Dict[str, Any]:
    path = config_path(path)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        # A corrupt config should never stop a meeting from being recorded.
        return {}


def save_config(data: Dict[str, Any], path: Optional[Path] = None) -> Path:
    path = config_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def ui_state(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Small remembered window state (not a user setting): e.g. ``compact`` and the top bar's ``bar_state`` / ``bar_screen`` / ``bar_x``."""
    data = load_config() if data is None else data
    state = (data or {}).get("ui_state")
    return dict(state) if isinstance(state, dict) else {}


def update_ui_state(**changes: Any) -> None:
    """Merge ``changes`` into the saved UI state, leaving every other config key alone."""
    data = load_config()
    state = ui_state(data)
    state.update(changes)
    data["ui_state"] = state
    save_config(data)


def recorder_instance_id(path: Optional[Path] = None) -> str:
    """This recorder's id on the server's Recorders page: random, made once and kept, so a restart or an update
    stays the same recorder there instead of a new one. It is tied to this computer's name, so a config copied to
    another computer gets its own id (two recorders sharing one would keep replacing each other's connection)."""
    data = load_config(path)
    saved = data.get("recorder_id")
    host = socket.gethostname()
    if (
        isinstance(saved, dict)
        and isinstance(saved.get("id"), str)
        and re.fullmatch(r"[0-9a-f]{32}", saved["id"])
        and saved.get("host") == host
    ):
        return saved["id"]
    value = uuid.uuid4().hex
    data["recorder_id"] = {"id": value, "host": host}
    try:
        save_config(data, path)
    except OSError:  # an unwritable config: this launch still gets an id, the next one a new one
        pass
    return value


def save_dir(data: Optional[Dict[str, Any]] = None) -> Path:
    """The folder recordings are written to, expanded and created on demand."""
    data = load_config() if data is None else data
    raw = data.get("save_dir") or str(DEFAULT_SAVE_DIR)
    return Path(raw).expanduser()


def server_settings(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Connection details for the transcription server on the LAN."""
    data = load_config() if data is None else data
    server = dict(data.get("server") or {})
    server.setdefault("url", "")
    server.setdefault("token", "")
    # Live preview is a convenience; the authoritative transcript always comes
    # from uploading the complete local recording afterwards.
    server.setdefault("live_preview", True)
    server.setdefault("auto_upload", True)
    # Update checks are harmless read-only requests and are enabled by
    # default. Applying an update can restart the desktop process, so that is
    # an explicit opt-in and remains disabled for existing installations.
    server.setdefault("check_updates", True)
    # Client updates are never applied without a click. Configs written by older
    # versions may still carry "auto_update": true; it is ignored.
    server.pop("auto_update", None)
    return server


# The "Also end" rule of an auto-recorded call, on top of "Stop when the meeting closes" (``auto_stop``): when
# people say goodbye and then go quiet, at the end of the hour the call is in, after 30 seconds without any
# audio, or nothing else ("manual"). "call" is the old "When the call ends" choice: still accepted as input,
# but it loads as ``auto_end: "manual"`` with ``auto_stop: True``.
AUTO_END_CHOICES = ("call", "bye", "hour", "silence", "manual")
DEFAULT_AUTO_END = "hour"


def meeting_detection_settings(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Settings for spotting Teams/Zoom/Meet calls and offering to record them."""
    data = load_config() if data is None else data
    raw = data.get("meeting_detection")
    settings = dict(raw) if isinstance(raw, dict) else {}
    settings.setdefault("enabled", True)
    settings.setdefault("auto_stop", True)
    # A "seems over -- stop?" card for every recording (call ended, or no audio
    # for a while). Only ever a suggestion; never stops anything on its own.
    settings.setdefault("suggest_stop", True)
    settings.setdefault("end_grace_sec", 60)
    # Start recording a detected call without asking, and how that recording ends.
    settings.setdefault("auto_record", False)
    settings.setdefault("auto_end", DEFAULT_AUTO_END)
    try:
        grace = float(settings["end_grace_sec"])
    except (TypeError, ValueError):
        grace = 60.0
    grace = min(300.0, max(5.0, grace))
    settings["end_grace_sec"] = int(grace) if grace == int(grace) else grace
    settings["enabled"] = bool(settings["enabled"])
    settings["auto_stop"] = bool(settings["auto_stop"])
    settings["suggest_stop"] = bool(settings["suggest_stop"])
    settings["auto_record"] = settings["auto_record"] is True
    if settings["auto_end"] == "call":
        settings["auto_end"] = "manual"
        settings["auto_stop"] = True
    elif settings["auto_end"] not in AUTO_END_CHOICES:
        settings["auto_end"] = DEFAULT_AUTO_END
    return settings


AUDIO_DEVICE_KINDS = ("mic", "system")
MAX_DEVICE_NAME = 200


def audio_device_settings(data: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """Which audio device each side records from: ``{"mic": name, "system": name}``; ``""`` = Automatic.

    Automatic follows the OS default (the microphone Windows/macOS currently uses, the speakers' loopback).
    A device is stored by name, since ids are not guaranteed stable across reboots. Strict: anything that is
    not a plain, reasonably short, single-line string (a typo, a number, null, a nested value) is Automatic,
    so a bad edit never pins recording to something odd.
    """
    data = load_config() if data is None else data
    raw = (data or {}).get("audio_devices")
    raw = raw if isinstance(raw, dict) else {}
    out: Dict[str, str] = {}
    for kind in AUDIO_DEVICE_KINDS:
        value = raw.get(kind)
        if isinstance(value, str):
            value = value.strip()
            if value and len(value) <= MAX_DEVICE_NAME and value.isprintable():
                out[kind] = value
                continue
        out[kind] = ""
    return out


def requested_audio_device(kind: str, data: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """The device to ask ``resolve_source`` for, or ``None`` (the OS default).

    The Settings choice wins; the older top-level ``mic`` / ``system`` keys (also used by the command-line
    ``record``) still apply when Settings says Automatic.
    """
    data = load_config() if data is None else data
    chosen = audio_device_settings(data).get(kind, "")
    if chosen:
        return chosen
    legacy = (data or {}).get(kind)
    return legacy.strip() if isinstance(legacy, str) and legacy.strip() else None


def remote_control_allowed(data: Optional[Dict[str, Any]] = None) -> bool:
    """Whether the server's Recorders page may control this app (default yes).

    Strictly boolean: anything but a real ``false`` in the config (a typo, a
    string, null) keeps the default, so a bad edit never silently changes it.
    """
    data = load_config() if data is None else data
    value = (data or {}).get("remote_control_allowed")
    return value if isinstance(value, bool) else True


def default_note_type_setting(data: Optional[Dict[str, Any]] = None) -> str:
    """The note type id new meetings recorded here are tagged with, or ``""`` for the server's default.

    Strict: only a string that looks like a note type id counts (a typo, a number, null or a path keeps ``""``),
    so a bad edit never changes which notes a meeting gets. Whether the id still exists is the server's call.
    """
    from meeting_notes import remote  # light, shared with the server; kept out of config's import time

    data = load_config() if data is None else data
    value = (data or {}).get("default_note_type")
    return value.strip() if remote.valid_note_type(value) else ""


def idle_levels_enabled(data: Optional[Dict[str, Any]] = None) -> bool:
    """Whether the window may show live input levels before recording starts (default yes).

    Metering before recording opens the microphone (and, on Windows, the speaker loopback) without
    recording anything; turning this off keeps every device closed until Start. Strictly boolean, like
    ``remote_control_allowed``: anything but a real ``false`` keeps the default.
    """
    data = load_config() if data is None else data
    value = (data or {}).get("show_audio_levels")
    return value if isinstance(value, bool) else True


APPEARANCES = ("system", "light", "dark")


def appearance_setting(data: Optional[Dict[str, Any]] = None) -> str:
    """The Windows client's theme: ``system`` (default), ``light`` or ``dark``.

    Anything else in the config (a typo, a stale value) falls back to ``system``.
    """
    data = load_config() if data is None else data
    value = str((data or {}).get("appearance") or "").strip().lower()
    return value if value in APPEARANCES else "system"


# How long a recording stays on this computer once the server has it safely.
# 0 means forever (the default): a local copy is the only backup a meeting
# has if the server ever loses it, so deleting is always an explicit opt-in.
RETENTION_CHOICES = (0, 7, 30, 90)


def local_retention_days(data: Optional[Dict[str, Any]] = None) -> int:
    """Days to keep local recordings after upload; 0 (or anything invalid) = forever.

    Only the offered choices are honoured, so a hand-edited or stale value can
    never silently turn into an aggressive delete policy.
    """
    data = load_config() if data is None else data
    raw = (data or {}).get("local_retention_days")
    if isinstance(raw, bool):
        return 0
    try:
        days = int(raw)
    except (TypeError, ValueError):
        return 0
    return days if days in RETENTION_CHOICES else 0


def delete_after_upload(data: Optional[Dict[str, Any]] = None) -> bool:
    """Whether a recording is removed from this computer once the server confirms it has the audio.

    Off by default and strictly boolean: only a real ``true`` in the config turns it on, so a typo, a string
    or null can never start deleting recordings.
    """
    data = load_config() if data is None else data
    return (data or {}).get("delete_after_upload") is True


def compress_recordings(data: Optional[Dict[str, Any]] = None) -> bool:
    """Whether finished recordings are compressed to Opus on this computer (on by default).

    Only a real ``false`` in the config turns it off, so a typo or null keeps the default.
    """
    data = load_config() if data is None else data
    return (data or {}).get("compress_recordings") is not False


# The GPU helper (Windows, NVIDIA): this PC does transcription work for the server. Off by default. ``key`` is the
# helper key the server issued (a secret; it only authorizes /v1/compute/* and never leaves this computer except
# to the server). ``instance_id`` is a stable random id so registering again replaces the old key.
GPU_HELPER_DEFAULTS: Dict[str, Any] = {
    "enabled": False,
    "start_at_login": True,
    "pause_while_recording": False,
    "helper_id": None,
    "key": None,
    "installed_pack_version": None,
}


def gpu_helper_settings(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The ``gpu_helper`` group with defaults filled in and every value strictly typed: only a real ``true``
    turns ``enabled`` and ``pause_while_recording`` on (a typo or string keeps them off), ``start_at_login`` is on
    unless a real ``false``."""
    data = load_config() if data is None else data
    raw = (data or {}).get("gpu_helper")
    raw = raw if isinstance(raw, dict) else {}
    out = dict(raw)
    out["enabled"] = raw.get("enabled") is True
    out["start_at_login"] = raw.get("start_at_login") is not False
    out["pause_while_recording"] = raw.get("pause_while_recording") is True
    for name in ("helper_id", "key", "installed_pack_version", "instance_id"):
        value = raw.get(name)
        out[name] = value.strip() if isinstance(value, str) and value.strip() else None
    return out
