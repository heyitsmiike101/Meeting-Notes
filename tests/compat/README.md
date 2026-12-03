# Client compatibility tests

Promise: the server keeps working with the **current recorder and the five
releases before it** (`compat.SUPPORTED_CLIENT_WINDOW = 5` in
`meeting_notes/server/compat.py`). These tests are how that promise is enforced.

## How it works

`clients/vX_Y_Z/` holds a **frozen copy of one released recorder's network
layer**: `wire.py`, `api.py`, `queue.py`, `streamer.py`, `update.py`,
`resample.py`, and (0.7.0 and later) `logs_send.py` (only `send_zip`), plus
`identity.py` and `version_gate.py` (0.7.4 and later, which send the client header). They are
verbatim copies from that release's git commit (commit id in each folder's
`__init__.py`); only the `meeting_notes.*` imports are rewritten to be
package-relative, and each file says so in its header.

`test_compat_contract.py` is parametrized over every folder. It starts the
CURRENT server on a real socket and drives it with each old client's real code:
health, update manifest parse and installer download, live websocket stream
(hello, audio, acks, bad token, bad session id), pipeline PUT, track uploads,
finalize (and its retry), job polling, transcript fetch, the offline queue
worker end to end (including wrong token and server down), the History window's
list/detail/retranscribe/delete-audio/delete calls, the connection check,
import-recording upload, client-log upload (0.7.0+), and the macOS manifest,
package and `mac.sh` installer (0.7.5+, the first macOS client).

`test_compat_policy.py` covers the server side: window arithmetic, the lenient
`X-Meeting-Notes-Client` header, HTTP 426, the client block in session meta (the live recorders registry has its own tests in `tests/test_recorders_server.py`).
`test_compat_release_checklist.py` fails a release that is not registered or has
no fixture.

**If a contract test fails, the server change broke a recorder that is in the
field. Fix the server. Never edit a frozen client to make a test pass.**

## The 426 rule

A recorder reports `X-Meeting-Notes-Client: <version>; <platform>`. Every
release up to 0.7.3 sends nothing, and a missing or unparseable header is a
*legacy* client: **never rejected**. A recorder that reports a version older
than the window gets `426` with `{"detail": ..., "min_client_version": ...}`
only when it tries to **start** a new upload (pipeline PUT or track upload for
an unknown session, `POST /v1/uploads`, or a live stream for an unknown
session). Finalize, job polling, history, logs and any session already on the
server are never refused, and the recording stays on the recorder's disk, so
nothing is lost: it uploads after the update.

## Adding a release (do this in the release change, before tagging)

1. Bump `meeting_notes.__version__` (as usual).
2. Add the new version to `RELEASES` in `meeting_notes/server/compat.py`.
3. Freeze the client. From the release commit `<sha>`, create
   `tests/compat/clients/vX_Y_Z/` with `__init__.py` (`__version__ = "X.Y.Z"`,
   `COMMIT = "<sha>"`) and copy, via `git show <sha>:<path>`:
   `meeting_notes/wire.py` and `meeting_notes/client/{api,queue,streamer,update,resample}.py`,
   rewriting `from meeting_notes import wire|__version__` to `from . import ...`,
   `from meeting_notes.client.api|resample import` to `from .api|.resample import`,
   and `from meeting_notes.wire import` to `from .wire import`. Add
   `identity.py` and `version_gate.py` (0.7.4+; same rewrites), `remote.py` and `control_channel.py` (0.7.6+), and
   `logs_send.py` with `SendResult` and `send_zip` from `client/logs.py`
   (see an existing folder for the exact shape), and (0.8.9+) `scratchpad.py` from
   `meeting_notes/scratchpad.py` plus `scratchpad_files.py` from `client/scratchpad.py` (its
   `meeting_notes.config` import stays live; `queue.py` imports it as `scratchpad_files`). Keep the header comment.
4. Run the compat tests. A failure means the current server no longer serves an
   old recorder (or, for a new release, that the new client needs a new
   scenario in `test_compat_contract.py`).

**Pre-releases on `dev`** (`0.9.0-beta.1`, SemVer form; the client's `update.py` orders it after 0.8.9 and before
0.9.0) follow the same steps: list it in `RELEASES` and freeze it, in a folder whose name spells the version with
underscores (`v0_9_0_beta_1`; `folder_version` reads the real version from the folder's `__init__.py`). When the
final release ships, its entry *replaces* the beta's in `RELEASES` (same `version_key`, so a beta never takes a slot
in the support window) and the beta's folder is renamed to the final version and refrozen from the release commit.
A later beta does the same to the earlier one (0.9.0-beta.2 replaced 0.9.0-beta.1 and took over its folder as
`v0_9_0_beta_2`); the recorder's updater still orders beta.2 after beta.1, so beta.1 recorders update.
0.9.0-beta.3 did the same to beta.2 (folder `v0_9_0_beta_3`). Unlike beta.2 its folder is not byte-identical to
0.8.9's: `queue.py` is a fresh copy of the 0.9.0-beta.3 client (stale upload claims: a claim whose process has exited
is taken over), and it needs `process_alive`, so the folder also holds `ipc.py`, a copy of
`meeting_notes/compute_helper/ipc.py` (stdlib only). Its HTTP calls are unchanged. When a bump changes a fixtured
client module, refresh the fixture from the current source instead of only renaming the folder. 0.9.0-beta.4 took over
the folder as `v0_9_0_beta_4` (0.9.0-beta.5 renamed it to `v0_9_0_beta_5`; no fixtured module changed; 0.9.0-beta.6 renamed it to `v0_9_0_beta_6` and refreshed `control_channel.py` and `remote.py` for the notes co-editing command `set_notes`; 0.9.0 renamed it to `v0_9_0`, no fixtured module changed; 0.9.1-beta.1 is a new folder `v0_9_1_beta_1`, a copy of `v0_9_0` with the optional live `speaker` field in `wire.py` and `streamer.py`, and it takes a slot in the window, so `v0_8_5` left; 0.9.1-beta.2 renamed it to `v0_9_1_beta_2`, no fixtured module changed; 0.9.1-beta.3 renamed it to `v0_9_1_beta_3`, likewise; 0.9.1-beta.4 renamed it to `v0_9_1_beta_4`, likewise; 0.9.1-beta.5 renamed it to `v0_9_1_beta_5` and refreshed `queue.py` for the deleted-meeting handling; 0.9.1 renamed it to `v0_9_1`, no fixtured module changed; 0.9.2-beta.1 is a new folder `v0_9_2_beta_1`, a copy of `v0_9_1` (no fixtured module changed); 0.9.2 renamed it to `v0_9_2`, likewise, and it takes a slot in the window, so `v0_8_6` left) and refreshed `control_channel.py` (a 4409 "replaced" close now waits a minute before
reconnecting).

## Recorder presence (0.7.6+)

Recorders released before remote control never open `/v1/recorders/connect`, so they never appear on the Recorders
page; `test_old_recorder_works_beside_a_control_channel_and_never_appears` proves old recorders keep working while a
control socket is held open. Every fixture from 0.7.6 on also freezes `remote.py` and `control_channel.py`, and
`test_frozen_control_channel_connects_is_listed_gets_a_command_and_acks` connects each frozen channel to the current
server (hello, listed with a friendly OS name, command, ack). The recordings commands (`list_recordings`, `reupload`,
`delete_local`, acks carrying a `result`) and `ServerClient.recordings_status` are in every fixture from 0.7.6 on.
When a release is frozen, copy both files again (`from meeting_notes import ...` rewritten to package-relative). (The
`v0_7_6` folder itself left with 0.7.12, when 0.7.6 fell out of the window.)

## Idle level preview (0.7.7+)

The `v0_7_7` fixture freezes `remote.py` and `control_channel.py` with the `idle_levels` capability.
`test_frozen_control_channel_idle_levels_follow_the_watch_lease_and_older_ones_are_left_alone` runs the frozen channel of
every supported recorder against the current server: 0.7.7 is sent `watch`, streams `levels` to a page and stops when
the page leaves; older recorders never advertise the capability, are never sent a `watch` and stay listed and undisturbed.

## Note type and auto end (0.7.11+)

From 0.7.11 the frozen `remote.py` carries the `note_type` and `auto_end` capabilities and the `set_note_type` /
`disable_auto_end` commands (0.7.12 adds the `call` and `bye` auto end modes). The server only offers those controls to
a recorder that advertises the capability, so older fixtures never receive them.

## How the window rolls

The window is the newest release plus the `SUPPORTED_CLIENT_WINDOW` before it.
Adding a release moves `min_client_version` up by one (published in `/health`
and `/install/client-manifest.json`). The fixture of a recorder that sends the
version header (0.7.4 and later) and falls out of the window **must be deleted**
in the release change: the server now answers it with 426, so its contract tests
fail (0.7.11 removed `v0_7_5`, 0.7.12 removed `v0_7_6`). Fixtures of legacy
recorders (0.7.3 and older, no header) are never refused and stay. Dropping support for a version is a deliberate act: it
means lowering `SUPPORTED_CLIENT_WINDOW` or deleting old entries from
`RELEASES`, in a commit that says so.

## Transcript upload (0.7.8+)

The `v0_7_8` fixture adds `ServerClient.upload_transcript` to the frozen `api.py`.
`test_upload_transcript_from_the_recorder_upload_dialog` posts a transcript with it to the current server and reads
the finished meeting back; older recorders have no such call (skipped) and are unaffected, since the endpoint is new.
