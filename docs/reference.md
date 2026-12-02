# Reference

Detailed material that does not fit in the [README](../README.md): per-platform
notes, the web UI in depth, the command-line tools, transcription models, the
optional diarization feature, build details and limitations. For how the pieces
talk to each other see [architecture.md](architecture.md).

Meeting Notes records a meeting as **two separate audio tracks** (your
microphone and your system audio) and transcribes them into one transcript with
exact "You" / "Them" labels:

```
**[00:04:12] You:**  Can we push the launch to the 30th?
**[00:04:19] Them:** That works, I'll update the tracker.
```

Runs on Windows and macOS. On Windows it needs **no driver and no admin**; on
macOS 13+ the packaged app captures system audio through ScreenCaptureKit, also
with **no driver and no admin** (one permission click instead).

## Meeting detection (Windows and macOS clients)

The Windows client can notice when a Teams, Zoom or Google Meet (Chrome, Brave,
Edge) call starts and ask whether to record it. Every couple of seconds it checks
which apps are using the microphone (current user, no admin), from two sources:
Windows' per-app microphone-use record in the registry, and the audio system's
live capture sessions (WASAPI). An app counts as using the mic if either says so.
The second source was added because some Windows 11 PCs stopped updating the
registry record, which left detection blind. While a recording holds the mic, the
client checks that it can see its own capture; if it can't for a minute, the log
says "meeting detection is blind". It only works while the client is running;
the window can be minimized.

- When a call has held the microphone for a few seconds, a small always-on-top
  card appears in the bottom-right corner: "Teams call detected", an editable
  meeting name (taken from the call window's title, or e.g. "Zoom call 2:30 PM"),
  and **Record** / **Not now**. It goes away by itself after a minute.
- **Record** starts a normal recording with that name. Manual Start/Stop still
  works exactly as before.
- When the call ends (after a 20-second grace so brief drops do not count), a
  recording that was started from the prompt is stopped and queued automatically.
  A recording you started by hand is never stopped automatically.
- **Auto record** ("Start recording automatically when a call starts", off by
  default, needs detection on). The prompt is skipped: the call is recorded at
  once under its suggested name, and a card in the bottom-right says "Recording
  Teams call", the meeting name and how it will end. It never takes focus and
  goes away by itself after 20 seconds. An auto-recorded call ends in two ways
  (both read when the recording starts):
  - **Stop when the meeting closes** (on by default, also for prompted recordings):
    stops when the call is over, the same way a prompted recording does: the call
    window is gone and the mic is released, the system audio has been quiet for the
    grace time, then a short "call ending" countdown (**Keep recording** turns only
    this close rule off for that recording; **Stop now** stops at once). Audio
    coming back cancels the countdown. With it off, the end of the meeting only
    shows the usual "meeting seems to have ended" suggestion.
  The **Also end** choice below the auto record checkbox adds a second rule on top
  (whichever fires first stops it; two countdowns never show at once). A saved
  `auto_end: "call"` (the old "When the call ends") loads as "Nothing else" with the close rule on:
  - **On the hour** (default): stops at the end of the hour the call is in, so a
    call joined at 2:03 PM stops at 3:00 PM. A call joined in the last 10 minutes
    before the hour (1:57 PM, 2:52 PM) runs to the next hour instead. A
    "Meeting time is up" card counts down the last minute with **Keep recording**
    (the hour is then over for that recording; it is never stopped automatically
    afterwards) and **Stop now**.
  - **When people say goodbye**: listens to the live preview (Settings > Server > Live
    preview must be on, and the server reachable; with no live transcript it never ends the
    recording). When either track's live text contains a goodbye -- bye, goodbye, see you
    (later/soon/next week/...), talk to you later, take care, have a good one/day/night/weekend,
    catch you later, later everyone, cheers, or thanks everyone / thank you all (only as the
    closing words of a short sentence) -- and then both tracks stay quiet for 20 seconds, the
    recording stops. A 10-second "Meeting seems to be over" countdown appears after 10 quiet
    seconds (**Keep recording** clears the goodbye and waits for a new one; **Stop now** stops
    at once). Audio coming back closes the countdown but keeps the goodbye armed, so the next 20
    quiet seconds still end it; a goodbye not followed by that quiet within 5 minutes is
    forgotten, and a new goodbye arms it again. Matching is whole-word and ignores
    everyday phrases ("by the way", "take care of the deploy", "I see you have..."); in a long
    sentence (over 15 words) the phrase must be in its last 6 words (`client/farewell.py`). The
    client log names the matched phrase, never the transcript.
  - **After 30 seconds of silence**: once sound has been heard on a track that is not
    muted (a silent lobby never ends a call), 15 seconds of silence on both tracks
    brings up a 15-second "No audio for a while" countdown, so the stop lands after
    30 seconds of silence. Audio coming back cancels it. **Keep recording** skips it
    until audio has resumed and gone quiet again. A muted track never counts as silence.
  - **Nothing else**: only the close rule above (or you) stops it.
  The recorder shows "Auto end at 3:00 PM" (or "after 30 seconds of silence", "when the call ends", or "after goodbyes and 20 s of silence") under
  the name field (joined with "when the meeting closes or ..." while the close rule is on) with a **Disable auto end** button, also on the card, which turns
  the auto end off for that recording ("Auto end off for this recording"). With auto
  record on, the call-end auto-stop checkbox is hidden (no prompts appear) and an
  auto-recorded call follows its Auto end choice instead; the stop suggestions below
  still apply. Turning detection off never touches a recording that is running.
- **Stop suggestions (every recording, never automatic).** When the same
  end-of-call evidence is met (mic released, no call window, system audio quiet for
  the grace) during a recording that has no auto-stop countdown -- one you started
  by hand, or a prompted one with auto-stop off -- a small always-on-top card asks
  "Meeting seems to have ended -- stop recording?" with **Stop recording** and
  **Keep recording**. Nothing is stopped unless you press Stop. Keep suppresses
  further suggestions for that call (a new call in the same recording brings them
  back), and the card goes away by itself if the audio or the call comes back.
- **Silence fallback** for meetings that are not recognised as calls (in person, an
  unknown app): if both tracks stay quiet for 5 minutes during any recording, the
  same card asks "No audio for 5 minutes -- stop recording?". It does not repeat
  until audio has resumed and gone quiet again.
- Auto-recorded calls are tagged with your **default note type** (see Note types below), so their notes are
  written and saved without any further step.
- Settings has checkboxes for the prompt, auto record (with its Auto end choice),
  the auto-stop, and "Suggest stopping when a meeting seems over"
  (`meeting_detection` in `config.json`: `enabled`, `auto_record`, `auto_end`
  (`bye`, `hour`, `silence` or `manual`; the old `call` loads as `manual`), `auto_stop` (stop when the meeting closes; applies to prompted and auto-recorded calls), `suggest_stop`; `end_grace_sec` (browser calls use 20 s at most) is
  clamped to 5-300). Each suggestion and your choice are written to the client log.

## Client updates (Windows client)

Updates are never installed by themselves. With "Check the server for client
updates" on (the default), the client asks the server for a newer version at start
and every few hours; when one exists a persistent bar reads "Update available:
0.7.4" with an **Update now** button (and a **What's new** link when the server's
manifest carries `notes` or `notes_url`). Settings -> About has a **Check for
updates** button that checks right away and says the result in words (up to date,
update available, or why the check failed). Clicking the bar's button downloads, verifies (size and
SHA-256) and runs the installer; while a recording is running it refuses and waits
until you stop. The old "install automatically when idle" setting is gone, and
`auto_update` in an old `config.json` is ignored.

Every request to the server (uploads, the token check, the updater and the live
stream's handshake) carries `X-Meeting-Notes-Client: <version>; <platform>`. If the
server answers HTTP 426 (`{"detail": ..., "min_client_version": "x.y.z"}`), or the
manifest's `min_client_version` is newer than the client, a red banner says "This
version is no longer supported by the server -- update to keep uploading" with the
same Update now button. Queued recordings wait and upload after the update.

**On macOS** the same prompt and end-of-call rules apply, with macOS probes
(`client/meeting_detect_mac.py`): CoreAudio's per-process "is running input"
flag says which app holds the microphone (macOS 14.2+; older versions fall back
to "a mic is live" attributed to the running meeting apps), Meeting Notes' own
capture is ignored, and window titles come from `CGWindowListCopyWindowInfo`.
Titles need the Screen & System Audio Recording permission; without it the
prompt still appears, named after the app ("Zoom call 2:30 PM"). A call ends when
the mic is released, no call window remains, and the system audio has been
silent for the grace period, then the usual 60-second stop countdown runs.

## Two pieces

The laptop in the meeting does as little as possible; a box on your LAN does the
compute.

- **Recorder** (`meeting-notes-ui`) — a small Qt app on your Mac/Windows
  machine. Start/stop, live waveform for both tracks, a save-folder setting. It
  records to disk and streams a copy to the server. **No Whisper, no models, no
  ML dependencies on the laptop.**
- **Server** (Docker, another machine on the same network) — receives audio and
  does all the transcription.

There are deliberately two transcription passes: a **live** one over the stream
for a rough preview while you talk, and a **final** one over the complete
uploaded recording, which is the transcript you keep. The local recording is
always the source of truth, so a dropped connection cannot lose audio — and if
the server is down entirely, recording continues and the session is queued and
uploaded later.

See [architecture.md](architecture.md) for the protocol and the reasoning.

## Why not a virtual microphone?

The obvious design is a virtual mic and speaker that the meeting app connects
to, passing audio through and recording it in the middle. That was the original
plan here, and it was rejected. Two reasons:

1. **You cannot create a virtual audio device from Python.** They are
   driver/kernel objects — a signed driver on Windows, an AudioServer HAL
   plug-in on macOS. Both need admin, neither is scriptable. Only Linux
   (PipeWire/PulseAudio null sinks) can do it unprivileged.
2. **It destroys the information you actually want.** Passing everything
   through one virtual device mixes your voice and theirs into a single stream,
   so the transcript cannot tell you who said what. It also inserts latency into
   your own monitor path and interferes with the meeting app's echo
   cancellation.

Capturing two tracks instead sidesteps all of that. Your microphone is opened in
shared mode *alongside* the meeting app (both can hold it at once), and system
audio is captured separately. Nothing about your existing audio routing changes,
and speaker attribution comes for free.

## Install

### Windows client from the server UI

For a normal Windows installation, sign in to the Meeting Notes web UI and
select **Install client agent** in the lower-right. The installation page walks
through downloading and running `Install-MeetingNotes.ps1` without administrator
access. The installer:

- downloads the self-contained Windows release;
- installs it under `%LOCALAPPDATA%\MeetingNotes`;
- includes Python, Qt, NumPy, SoundCard, HTTP/WebSocket libraries, and their
  native runtime files -- Python and pip are not required on the meeting PC;
- preserves the existing server token, recording folder, and client preferences
  during upgrades;
- creates Start Menu and desktop shortcuts;
- writes `How to run Meeting Notes.txt`, checks server reachability, and launches
  the client.

On first run, Settings opens by itself on **Server password**: enter the same
password used for the server web UI and confirm the preconfigured server address.
Until a password is saved the window shows a red "Enter the server password" strip. Windows 10 or 11 64-bit and
PowerShell 5.1 or newer are required. No audio driver or compiler is required.

The install page (`/install`) has one tab per device across the top, **Windows**, **Mac** and **Phone** (the phone
recorder at `/record/`), and shows only that device's instructions. It opens on the tab for the visitor's own device,
or the one a link names (`/install#macos`, `#macos-install`, `#phone`...); arrow keys move between tabs. The Windows tab
provides a one-step command that downloads the server-hosted installer and runs it directly in PowerShell:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "irm 'http://meeting.lan/install/client-agent.ps1' | iex"
```

Use the server address shown by your own install page in place of
`http://meeting.lan`.

This one-liner embeds the saved **Server address**. The in-app updater instead runs
`/install/update/client-agent.ps1` (named in the manifest's `installer.url`), which is
rendered for the address the recorder used to reach the server, so a recorder that
connects by IP keeps working. Every run appends its steps and any error to
`%USERPROFILE%\.meeting-notes\logs\update.log` (also included in the Logs bundle).

### Development install

**On the machine that runs the meetings** (the recorder):

```bash
python -m venv .venv
.venv/bin/pip install -e '.[client]'   # Windows: .venv\Scripts\pip install -e .[client]
meeting-notes-ui
```

That pulls `numpy`, `soundcard`, PySide6 and an HTTP client. No compiler, no
admin rights, and no ML stack.

**On the machine that does the transcription** (the server):

```bash
cd docker && docker compose up -d
```

Point the recorder at it under Settings → Server URL.

The desktop recorder also has **Upload** for adding an existing meeting. It
opens one dialog with three choices. **Audio recording** accepts WAV, MP3,
M4A/MP4, FLAC, OGG/OGA, Opus, AAC, and WebM; the upload runs in the background
and the server performs decoding and STT. **Transcript file** (`.txt`, `.vtt`,
`.srt`) and **Paste a transcript** add a transcript you already have, for
example from Teams or Zoom, without transcribing anything again
(`POST /v1/sessions/transcript`; the web Home page has the same under
**Add a meeting**). Times and speaker names are kept when the text has them
(`[00:12:34] Jane: ...`, WebVTT/SRT cues, Teams copy-paste); otherwise the
timeline is estimated and marked approximate. Transcripts can be up to 2 MB.
Notes are generated automatically unless the AI provider is Disabled. During
a live recording, the mic and speaker icons beside the audio lanes (**Mute you** and **Mute them** in the
menu-bar icon and on the Recorders page) independently silence one source while keeping the recorder, timeline, and
other source running. Both sides can be muted for the whole recording: a side whose device is missing or still
opening keeps the setting and starts muted when it attaches.

**Re-upload a saved recording** (the "..." menu) puts recordings that are still
in your save folder back on the upload queue, for example after a meeting was
deleted on the server. It lists the folders it finds (newest first, with length,
size and whether each is already queued), lets you tick several or browse to a
folder elsewhere, and rejects folders that are not real recordings. Each one is
re-sent in full under its original session id and transcribed again; its
per-track "already uploaded" record is cleared so nothing is skipped. Each row also shows what the server
knows about it (Uploaded, transcript ready / transcribing / failed, Uploading 40%, Waiting to upload, Upload failed,
Not on server, In server trash), checked with the server in the background and cached for 30 seconds, and the
window can **Delete from this computer** (to the Recycle Bin or Trash; refused for the recording in progress and
for one that is uploading right now). When the server has no copy, the confirmation says in red that this
permanently removes the only copy.

**Settings → Local recordings** can remove old recordings from this computer
after they are safely on the server: Forever (the default), 7, 30 or 90 days.
A recording is removed only when it is off the upload queue, older than the
chosen age, and the server (reached with a valid token at that moment) returns
the meeting, does not mark it deleted or trashed, and shows both the upload and
the transcription as complete. Anything else keeps it, and every skip or
deletion is written to the client log. Removed folders go to the Windows
Recycle Bin. The policy runs a couple of minutes after start-up and every six
hours while the app is idle, or on demand with **Clean up now** (which shows what
will be freed and asks first).

**Delete from this computer after the server confirms the upload** (Settings →
Recordings → Local recordings; `delete_after_upload` in `config.json`, a boolean,
off by default; anything but a real `true` means off) removes a recording's folder
(same Recycle Bin / Trash move and client-log lines as above) right after its
upload, without waiting for the transcript, and it overrides **Keep recordings**
for those recordings. "Confirmed" means the finalize succeeded **and** the server's
own record of the meeting (`GET /v1/sessions/{id}`) shows the upload `complete`,
`has_audio` true, the right session id and no deleted/trashed marker. A failed or
partial upload, an unreachable server, a rejected password, a 404, a trashed
meeting, the recording in progress or one re-queued for upload is never deleted.
When the server cannot confirm, the recording is kept and marked
(`<id>.delete-pending` in `.upload-queue`) and retried by the background pass
(start-up + every six hours), which only ever touches marked recordings. The
transcript and notes stay on the server and are not saved locally for a removed
recording. It can also be changed from the Recorders page's Settings panel.

**The recorder window.** One layout: the recording card (meeting name, People, note type, Start/Stop; under them
the elapsed time and one row per side: a mic or speaker icon that lights up while that side is heard and mutes it when
clicked, a short audio lane, and the device's name on one line, which scrolls on hover when it is too long), then
**Your notes** (no title row: the formatting bar starts the card, and the save status sits at the right end of the
links hint under the editor), then the live preview folded to its last two lines (**Show all** opens it out; the
choice is remembered). In the live preview your lines are in the accent colour and theirs in the text colour, as on
the server's live previews. The header bar is slim (the buttons' own padding, nothing more).

**Compact view (the top bar).** The Compact button replaces the window with a slim always-on-top bar docked to the
top edge of a screen (about 62 % of the screen's width, 820 to 1200 px). One line, left to right: the meeting name,
the people count, the note type (the same choices as the window), Start / Stop, the microphone and meeting-audio
icons (click to mute) with their level meters, a dot and the elapsed time (a grey dot and "Idle" when not
recording), a Notes button, and the latest live-transcript line (speaker and words; it hides when the bar is too
narrow for it). A grip at the bottom edge, shown while the pointer is over the bar, drags the bar taller; on release
it snaps to the nearest of three heights: the single line; a medium bar with a row of meeting info (started time,
speakers heard, live-preview link and how far behind it is, queue, note type) and about six transcript lines; or a
full bar, about 65 % of the screen high, with the scrolling transcript (it follows the newest line until you scroll
up). Dragging up snaps back. Drag the bar's body to slide it along the top edge, and onto the top edge of any other
monitor; it always stays docked to the top of the screen it is on. Double-click it, press Escape, or choose "Open the
full window" from its right-click menu to bring the window back. The height, the screen and the position are
remembered across restarts (a screen that is gone means the primary screen, centred). The Notes button opens the notes
as a separate window below the bar, which you can move anywhere; the button shows as on while it is open.

**Your notes (notes scratchpad).** The window always shows "Your notes" under the recording card, taking the free
height; in compact view the bar's Notes button opens it in a small window below the bar. Resize that
window like any other; its size is remembered for the next time. Type links and notes during the meeting: the text is saved after every pause in typing to
`scratchpad.md` in the recording's folder (before you press Start, to `~/.meeting-notes/scratchpad-draft.md`, which
the next recording takes over), and Ctrl+click (Cmd+click on macOS) opens a link while editing. The pane is a
native port of Life Dash's notes editor: what you see is the rendered note (headings, lists and to-do lists, code,
tables, quotes, links), a formatting bar sits above it (bold, italic, strikethrough, headings 1 to 3, paragraph,
bulleted, numbered and to-do lists, quote, code block, inline code, link), and typing `/` at the start of a line or
after a space opens the same block menu (arrows move, Enter picks, Escape closes). Markdown is what is stored, never
what is shown: `**bold**`, `*italic*`, `` `code` `` and `~~strike~~` format as you type, Enter on an empty list item
leaves the list, Tab and Shift+Tab nest items, Shift+Enter is a line break within a block, Backspace at the start of a
heading or list item turns it back into text, Ctrl+K adds a link (http(s) only), and Ctrl+Shift+0 to 8 turn the line
into text, headings 1 to 3, to-do, bullet, numbered and code block. While you record, the recorder also sends the text to the server
as you type, so the web UI's Recorders page and the live meeting view show it rendered during the meeting (a draft
typed before Start shows as a draft). Every recorder card on the Recorders page has the Your notes section: it says
"Nothing typed yet" when the pane is empty, and asks to update a recorder too old to send its notes. On a recorder that
advertises `notes_edit` the section has **Edit**: the notes open as their Markdown text in a text box, and the page and
the app co-edit them, as Life Dash's notes do. Every 300 ms pause in typing on the page sends its text to that computer
(`set_notes`, with `base`, the app's text the page last saw); the app merges what the page changed into what is typed
there now, line by line (`meeting_notes/notes_merge.py`), saves it as if typed there and keeps its caret on its line.
The app sends its own typing to the server after a 250 ms pause, and the page merges it into the text box the same way
(the same algorithm in its script), keeping the caret and scroll. Where both changed the same line, the page's edit
wins that line; lines both added at the same spot are both kept. **Done** shows the notes rendered again. Editing is
not possible while a recording is finishing, or with remote control turned off. A draft saved
before the recorder restarted (or updated) is sent once the recorder reconnects, without typing. When the recording stops the
text goes into `session.json` as `scratchpad` and travels with the upload (re-uploads too); the pane then starts
empty for the next meeting. The server keeps the text exactly as typed (up to 200,000 characters) and shows it
rendered on the meeting page under **Your notes** (always open), sends it to the AI in the same request as the
transcript as context written by you (links kept under a "Links" heading in the notes), adds
`<name> - your notes.md` to Export all, and returns it as `scratchpad` from `GET /api/v1/meetings/{id}` and MCP
`meeting_notes_get_meeting`. Combining meetings joins every part's notes in order.

### Server web UI

Open the server address in a browser to manage recordings. Home shows connected
live transcription sessions and recent history, and accepts uploaded meeting
recordings. Upload progress is visible while the file is sent; the server then
uses ffmpeg to normalize supported formats and runs the configured STT model.

**Search syntax.** The Meetings and sidebar search boxes, `GET /v1/sessions?q=`, the agent API (`GET /api/v1/meetings?q=`, `GET /api/v1/search?q=`) and the MCP tools `meeting_notes_list_meetings` / `meeting_notes_search` share one query language. Terms are separated by spaces and every term must match (AND); `"quoted phrases"` are one term; matching is case-insensitive.

**Sorting the list.** Click a column name on the Meetings page to sort by it, and again to flip it (the browser remembers
your choice; phones keep the day-grouped list). `GET /v1/sessions` takes `sort` (`name`, `time`, `transcript`, `type`,
`notion`, `notes`) and `direction` (`asc`, `desc`); without them the list is newest first.

| Term | Matches |
|---|---|
| `word` or `"a phrase"` | the meeting name, the computer it was recorded on, its board number (`M-0142`), the transcript, the newest notes (text, title) or the attendees |
| `title:word` / `title:"a phrase"` | the meeting name or the title of its newest notes (substring) |
| `attendee:word` (aliases `attendees:`, `person:`) | people on the newest notes' attendee list (substring), e.g. `attendee:"Tess Stone"` |
| `notes:word` | the text of the newest finished notes: summary, notes, key points, decisions, action items and owners, questions, risks, next steps |
| `transcript:word` | the transcript text (whole words / phrase) |

Filters AND together, e.g. `title:tess notes:budget`. An unknown `foo:bar` is searched as plain text, and an empty filter (`title:`) is ignored. Notes and attendees are indexed from the newest finished notes, so they follow edits to the participants, regeneration (a regenerating meeting has no notes to search until they finish) and deletion. The web search box has a "?" with the filter names (click one to insert it), and a meeting opened from a search with words, `notes:` or `transcript:` opens with `?find=` so the match is highlighted (the in-meeting find also opens with Ctrl/Cmd+F or `/`).

Meetings (`/meetings`, also reachable at `/transcriptions`) provides a searchable list (names, transcripts, notes, attendees, or a meeting number like `M-0142`; see **Search syntax** below) with upload/transcription
pipeline status and percentages. It is one continuous list, newest meeting start first (ties by id), with a gap and a day heading (Today, Yesterday, then "Monday, Sep 28", plus the year when not this year; the browser's timezone) above each day's meetings. The server and the page use the same order, so Load more never repeats or skips a row. Tick several rows (the checkbox appears on hover) for **Build Meeting Notes**,
retranscription, audio-only deletion, or deletion. Meetings with finished notes open on the notes; the transcript is one click away. On hover, a meeting without notes shows a **Generate** button. Selecting a row opens the audio players,
transcript, and matching status checklist in a document view with Notes and
Transcript tabs and a speaker timeline (one lane per speaker label or recognised person, never folded together). The
same view shows meeting notes after
**Build Meeting Notes**; meeting names and generated summary titles can be edited
independently (click the title, or use the ... menu). Press Escape or use Back to
close it. The Install client agent link opens the installation guide.
**Recently deleted.** Deleting a meeting (from the row checkboxes or the meeting's ... menu) asks in a dialog that
lists each meeting, then moves it to **Recently deleted** (`/meetings/trash`, linked from the Meetings header) instead of
removing it; a toast offers **Undo**. Recordings, transcripts, notes and jobs are all kept for 30 days, during which you
can **Restore** a meeting exactly as it was, **Delete permanently**, or **Empty trash**; after 30 days the server purges
it (the retention worker logs each purge). Deleted meetings disappear from the list, search, Home, the agent API/MCP and
audio retention. If the Windows client re-uploads a meeting that is in Recently deleted, the server restores it first.
JSON: `GET /v1/trash`, `POST /v1/trash/{id}/restore`, `DELETE /v1/trash/{id}`, `POST /v1/trash/empty` (web token only).
**Delete audio** is separate and stays permanent.
**Split and combine.** A meeting's ... menu has **Split meeting...**: a dialog shows the You/Them timeline with
recommended split points (marked, with the reason on hover or tap) for silence on every track lasting two minutes or
more, stretches where a device dropped out, and, with an AI provider on, **Suggest with AI** topic changes (an async
job for the bridge; older bridges never receive it). Click the timeline or a transcript line, or type a time, to add your
own points; name each part, then **Split into N meetings**. Each part gets its own audio slice, timing log and the
matching part of the finished transcript (nothing is retranscribed), is named "<name> (part N)" unless you rename it, and
appears as complete; the original moves to Recently deleted, and the toast offers **Undo**. Ticking two or more rows
enables **Combine** in the bulk bar (disabled, with the reason, if more than 20 are ticked or one is still transcribing or has no audio): the dialog lists them in time order with the gap between each pair, and joins
the audio per track with the real gap filled with silence (at most 10 minutes; a longer gap is shortened to exactly
10 minutes) and shown as an audio-lost gap in the transcript. Combining needs every meeting's audio (a meeting whose
audio was deleted is refused with a clear message). A meeting that started within five minutes of another meeting from the
same device ending (for example a recording that was cut off and restarted) shows a dismissible "Looks like a continuation
of ... Combine?" banner. The menu also always offers **Combine with another meeting...** (disabled, with the
reason, while this meeting is still transcribing or has no audio): a searchable picker lists the other meetings,
those close in time and the suggested continuation first, then newest first, and hands the choice to the combine
dialog. Both dialogs can regenerate notes for the new meetings. JSON (web token only, never agent keys):
`GET /v1/sessions/{id}/split-suggestions`, `POST /v1/sessions/{id}/split-suggestions/ai`,
`POST /v1/sessions/{id}/split` `{points, names?, regenerate_notes?}`, `POST /v1/sessions/{id}/unsplit`,
`POST /v1/sessions/combine` `{ids, name?, regenerate_notes?}`, `POST /v1/sessions/{id}/uncombine`,
`GET /v1/sessions/{id}/continuations`.
Settings has a list of pages on the left (the same look as the recorder's Settings): **General** (appearance,
search index); **Ingestion**; **GPU helpers** (**Use GPU helpers**, the wait for a helper, **Never transcribe on this
server** and its warning, the helper download and the connected helpers; see
[GPU helpers and speaker labels](#gpu-helpers-and-speaker-labels)); **Notion & AI access**; **Recorders & install**
(server and client installation, recorders, client logs).

**Ingestion** follows the pipeline every recording goes through: Audio, Transcribe, Identify speakers, Label
speakers, Name from introductions, Generate notes. At the top is a left-to-right chart of those six steps (vertical on a phone; the chart
calls the fifth "Name from intros"). Each step is a link with an **On** / **Off** chip in its top right corner (green dot when on)
and, where there is more to say, a detail line ("Echo removal on", "GPU helper: small.en", "Voice profiles", "Before the
notes", "ChatGPT, automatic for 3 of 3 note types"); it scrolls to and highlights its group below and sets the URL hash
(`#ingestion/speakers`). Identify speakers is greyed out (chip "Off") while Speaker labels is off, Label speakers while Voice profiles or
Speaker labels is off, Generate notes while the AI provider is Disabled, Name from introductions while its switch, Voice profiles or the AI provider is off; the chart follows the form live, before
saving, and greyed steps stay clickable. The groups: **Audio** (Echo removal, Audio retention); **Transcribe**
(transcript models for this server and the GPU helper, beam size, Live transcription); **Identify speakers** (Speaker
labels, model, fewest/most speakers, Speaker labels without a helper, in-person meetings); **Label speakers** (Voice
profiles, with a link to the People page, where names and spellings are managed); **Name from introductions** (the
`intro_naming` switch, see below); **Generate notes** (Meeting notes AI, Note types).

`/settings#<page-id>` (`general`, `ingestion`, `gpu`, `access`, `recorders`) opens a page, `#ingestion/<step>`
(`audio`, `transcribe`, `speakers`, `label`, `notes`) a group, and the old `#transcription` and `#notes` open the
matching Ingestion groups; any section id (`#settings-speaker-labels-heading`, `#gpu-helpers-heading`) still scrolls
to its section. Each browser remembers the last page. There is one form and one **Save**; every page is submitted
together. The Recorders page has an **Install a recorder** link to the Install page.

**Model names.** Wherever a Whisper model is chosen it is shown as **Good** (`base.en`), **Better** (`small.en`)
or **Best** (`large-v3-turbo`); live lists add **Fastest** (`tiny.en`) and "Same as the transcript model".
Stored values and the API stay the model ids; a configured model that is not in the list shows its id.
`GET /v1/settings` returns the table as `model_labels`.

**Settings keys added in 0.8.1** (`GET`/`PUT /v1/settings`):

| Key | Default | Meaning |
|---|---|---|
| `gpu_model` | `large-v3-turbo` | Transcript model when a GPU helper does the job. `model` stays the model this server uses. |
| `gpu_live_model` | `small.en` | Live model when a GPU helper serves live. `live_model` stays this server's live model. |
| `live_on_helper` | `true` | Send live sentences to a connected helper. Only matters while `compute_offload_enabled` is on. |
| `claude_effort` | `""` (the CLI's default) | Reasoning effort for the Claude provider: `low`, `medium`, `high`, `xhigh`, `max`. Passed as `--effort`. |
| `codex_effort` | `""` (the CLI's default) | Reasoning effort for the ChatGPT (Codex) provider: `minimal`, `low`, `medium`, `high`, `xhigh`. Passed as `model_reasoning_effort`. |
| `revision` | `0` | Whole number that goes up by one on every save. The settings form sends it back; a save made from an older copy is refused with "Settings were changed somewhere else; nothing was saved. Reload to see them." `PUT /v1/settings` accepts an optional `revision` and answers `409` when it is stale; leave it out to skip the check. |

**Participants and voice profiles.** With voice profiles on, the Participants rail beside the notes starts from the
people recognised by voice in that meeting (`GET /v1/meeting-notes/{id}` returns them as `people`: profile name, company,
labels, talking time): each row shows the profile's avatar and name linking to the person, the company, "Heard by voice"
with the talking time ("Your voice" for the recorder; "Not named yet" for a voice that has no name, so it can be named
from there). The names the AI wrote merge into those rows when they match a profile name or an "also heard as"
spelling; a known name that was not heard keeps its own row, and a name People does not know shows "Not in People".
The list has two groups, **Heard in this meeting** (voices) and **Mentioned in the notes** (names only the AI wrote, not
tied to a voice); with only one kind it is a plain list. Linking a "Not in People" name to somebody corrects it in that
meeting only. A voice with no name has a play button for its profile's main sample (`sample_url` on that row of the notes API's
`people`) and offers **Link to a person…**; a voice-less name offers **Same person as…**; either combines
that entry into the person chosen (`POST /v1/people/{id}/merge`), so the voice, or the name as an "also heard as"
spelling, belongs to them from then on. Every "which person?" question (these two, "Not in People" in the notes,
**Add a person** on the People page, **Move to another person** and **Combine with...** on a person's page) uses one
popup: a search box over the list of people (type to filter, or pick from the list; arrow keys and Enter work). Except
for Combine with..., a name that matches nobody offers **Add "name" as a new person**, which creates them
(`POST /v1/people`) and opens the new profile; "Not in People" starts with the name already typed. A participant name
also joins a voice on its own when the match is clear, in that meeting's list only: without whatever the notes write
after it in brackets ("Tess (Acme)" is "Tess"), it matches a voice heard in that meeting by its full name, or
as a short name that fits exactly one named voice ("Grant" when the only "Grant …" heard is Grant Bell). The detail
response gives these per voice as `people[].written_as`. Nothing is saved and nobody is combined; a short name that
fits two voices, or is somebody else in People, is left alone. Voice profiles off: the names as written.

**Editing participants and remembered names.** In a finished summary, **Edit** next to Participants renames, removes
and adds people (`PUT /v1/meeting-notes/{id}/participants`, body `{"participants": [{"name": "John Smith", "was": "Jon Smit"}]}`;
strings are accepted too). A rename also replaces the old spelling in that summary's notes and action-item owners
(whole word, case-sensitive, never the transcript or title); the original AI output stays in the review record as
`ai_payload`, and **Regenerate notes** discards the edit. Regenerate notes always rebuilds from the meeting's newest transcript.
A meeting whose notes are finished gets them regenerated by itself when a Retranscribe or Find speakers again ends
(same note type, the old notes are replaced; with a speakers step after the retranscribe, once after it; a failed
re-run leaves them alone; a meeting without notes gets none, and nothing is rebuilt while the AI provider is
disabled). Until then, or if the rebuild could not start, the notes panel says the transcript changed
(`transcript_outdated` on `GET /v1/meeting-notes/{id}`, plus `rebuild_pending` while a rebuild is waiting for the
speaker labels). Saved names and renames go into `names.json` in the data
folder (`known_names`, and `name_corrections` as `{wrong, right}`; 500 each, oldest dropped; removing a person adds
nothing; a rename whose old name is already a known name, or differs only by case, is not recorded as a correction).
The glossary is appended (newest first, up to 200 names and 200 corrections) to every review's prompt at
`/v1/bridge/review/{id}/workflow.md`, for every note type, without editing stored prompts. Right after it comes
an **Identified speakers** section (`people.prompt_section`) whenever voice profiles are on and a named person was
heard in that meeting: the names with their companies, a line that these transcript labels are voice matches and
not guesses, and who the recorder is when the "You" profile has a name. The transcript the AI reads
(`/v1/bridge/review/{id}/transcript`) carries those names as speaker labels but keeps the recorder as "You"
(`apply_names_markdown(..., keep_self=True)`); the export zip and the web pages show the recorder's name. With
voice profiles off, both are the plain You / Them N transcript and prompt. The newest ~50 names
(about 200 characters, never the wrong spellings) also bias transcription: faster-whisper `hotwords`, or an
initial-prompt sentence if unsupported, and the call is retried without it if rejected; with no names nothing is
passed. The glossary (shown under Settings > **People and names** before 0.9.0-beta.3, now on the People pages) (`GET /v1/names`) with Remove and Clear all
(`POST /v1/names/remove` with `{name}`, `{wrong, right}` or `{all: true}`), and **Add a person** / **Add a correction**
(`POST /v1/names/add` with `{name}` or `{wrong, right}`; `400` with a message when empty, identical or over 120
characters). A hand-made correction is kept even when the wrong spelling is a known name (it stops being one) or
differs only by case; its correct spelling becomes a known name, and it replaces an older correction for the same
wrong spelling. **Edit** changes an entry in place (`POST /v1/names/edit` with `{name, new_name}` or `{wrong, right,
new_wrong, new_right}`; `404` when the entry changed meanwhile, `409` when a renamed person clashes with another);
renaming a person also updates corrections that point to it. All of these act immediately, without Save settings.

**Note types (prompt templates).** A note type decides two things: the kind of summary the AI writes (its prompt, shown as **Summary instructions**) and where the notes are saved in Notion (its **Save to Notion** parent page). Meeting notes can be generated with different note types.
**In the desktop client.** A note type is also chosen where the meeting is recorded, so notes come out right without
opening the web UI:

- **Settings > General > Notes > Default note type** (`default_note_type` in `config.json`, an id; empty = **Server
  default**, which shows the server's default type in brackets). Meetings recorded on this computer get notes of this
  type automatically (when that type's **Generate notes automatically** is on), saved where that type sends them (for example its Notion page).
- A **Note type** select sits between the meeting name and **Start recording** (hidden until the server has told the
  app about two or more types; the list is fetched in the background at start-up, after Settings are saved and
  whenever the connection check succeeds, and the last good list is kept if the server cannot be reached). It starts
  at the default, can be changed before or during a recording (it is read when you press Stop) and returns to the
  default when the recording ends, so each meeting starts from the default. Auto-recorded calls use whatever is selected (the default unless you picked another beforehand).
- The choice is saved with the recording (`note_type` in `session.json`, also sent when a saved recording is uploaded
  again) and sent to the server with the finished recording. **The meeting gets notes of the tagged note type
  when it has one, if that type generates notes automatically and an AI provider is selected**; an untagged meeting (an older app, or one that could not
  learn the list and has no default) is handled as the server's default type. The notes are then copied to Notion according to that note type
  (**Copy notes to Notion automatically** is still per note type).
- On the **Recorders** page the same select appears next to the meeting name of each recorder that supports it (an
  updated app; shown when the server has 2+ types) and changes the note type on that computer, before or during a
  recording. While an auto-recorded call has an automatic end the page shows "Auto end at ..." with a **Disable
  auto end** button, like the app.

Built in: **Standard** (the original `ai_workflow` prompt; the `ai_workflow` setting *is*
Standard's prompt, so existing servers behave identically), **Quick notes** and **Detailed
webinar**. Add your own in Settings, pick a **Default note type** (used for untagged meetings and
the meetings-list Generate button), and choose a note type per meeting from the **Note type** select in the
meeting view (it shows where that type saves to Notion, e.g. "Saves to Notion → Webinars"; a Regenerate button appears when it differs from the
notes' type). Settings JSON: `note_templates` (list of `{id, name, prompt}` for everything
except Standard), `default_template_id`, `auto_notes_types` (ids of the types that generate notes automatically; each type
has a **Generate notes automatically** switch in Settings > Note types, on by default, and a save that omits the key keeps
the stored list); `GET /v1/note-templates` lists the note types with an `auto_notes` flag;
`POST /v1/sessions/{id}/review?template=<id or name>` and
`POST /v1/meeting-notes/{id}/retry` (JSON body `{"template": ...}`) choose one. The claim
response's `workflow_url` is per review (`/v1/bridge/review/{id}/workflow.md`), so bridges
need no change. The agent API takes `template` on notes generation and lists note types at
`GET /api/v1/note-templates` (MCP: `meeting_notes_list_note_templates`).
**Copy notes to Notion.** Finished notes can be copied into Notion (server only; no client
change). In Settings, create an internal integration at notion.so/profile/integrations, paste
its token under **Notion** (or set `NOTION_TOKEN` on the server; the environment wins), and for
each parent page you use open it in Notion, then the ••• menu, **Connections**, and add the
integration. Each note type (Standard included) gets an optional **Save to Notion** parent page, chosen from a tree of the shared pages (a page
link or id can still be pasted) in its editor; empty means that note type is not copied (`GET /v1/notion/pages` lists the pages, `GET /v1/notion/parents` resolves the chosen pages' titles). Under the parent the server
keeps one page per month, titled `<Month>-<YYYY> <note type name>` (for example
`September-2026 Detailed webinar`, month in the server's time zone: set `TZ`), and each meeting is one
toggleable Heading 1 titled `Sep 30 · <meeting name>` (the start time is added when two meetings share a
name and date) holding the notes, newest meeting first by start time whatever order notes
finish in. Each note type has its own **Copy notes to Notion automatically** switch (stored as
`notion_auto_types`, the list of type ids; the older single `notion_auto_copy` flag is still accepted and
reported). It only governs a meeting's *first* copy. A meeting
that is already in Notion is always kept in step when its notes are regenerated, whatever that switch says:
the same note type updates the existing toggle in place, another note type moves it to the other type's page
(insert, then delete the old block), and a note type with no Notion page removes the old toggle and marks the
meeting not in Notion with a note. Renaming the meeting renames the heading. Deleting a meeting
(or purging it from Recently deleted) never touches Notion. **Combine and split follow in Notion:** the
original meetings' toggles are removed (in the background; a Notion problem never fails the combine/split),
and each new meeting is copied when its notes finish if any original was in Notion (and not removed by the
owner), or if its note type copies automatically (the new meetings get the default note type, like any
meeting made without a tag). Restoring an original from Recently deleted does not put it back in Notion
(it follows the normal rules from then on; **Send to Notion** adds it); undoing a combine or split removes
the new meetings' toggles and sends the restored originals again when the new meetings were in Notion.
**Remove this note from Notion** (see below) deletes a meeting's toggle and stops it being copied
automatically, including the "always resync" rule, until it is sent again by hand. The
meeting view shows the Notion destination at the top, beside the note type picker, as a path
(`Notion: Webinars › September-2026 Detailed webinar`, each part a link; where the selected note type *would*
save before the first copy) with the state (In Notion with **Open**, Sending…, or Failed with the reason and
**Retry**) and a **Send to Notion** button. Once a meeting is in Notion the button becomes a **...** menu
(**Notion options**) holding **Send again** and **Remove this note from Notion** (confirmed in the app's own
dialog; a failed send that left a toggle behind also gets the menu with Remove). Removal runs in the
background (the bar shows Removing…); a toggle already gone in Notion counts as removed, a refusal (for
example no permission) is reported on the meeting and leaves it in step. A parent page's title is looked up once and kept in the Notion state
file (shown as "Parent page" if unknown). The meetings list shows a small **In Notion** (links to the toggle),
**Sending…** or **Notion failed** chip beside each row's notes badge, read from local state with no Notion calls;
it can also send a selection, and
each note type's **Copy existing notes** button copies that type's meetings that are missing from its current Notion
page: never copied, copied under a previous page (moved; the old copy is removed, best effort), or whose copy was
deleted in Notion (copied again; checked with one request per month page and per meeting). `GET /v1/notion/backfill`
returns `count` plus `new`, `moved` and `gone` (`?quick=1` skips the Notion check, so `gone` is 0). After a note
type's page is changed, its card shows "N meetings' notes are still on the previous Notion page" with **Move them
here**. The token is stored
in `<data>/notion/token` (mode 0600), never in `settings.json`, and is never returned by any API. API:
`GET /v1/notion`, `GET /v1/notion/parents`, `GET /v1/notion/pages` (web only; the page picker), `PUT|DELETE /v1/notion/token`, `POST /v1/notion/test`, `GET|POST /v1/notion/backfill`,
`GET|POST|DELETE /v1/sessions/{id}/notion` (DELETE = Remove, web token only; the status carries `state`
`removing` while it runs and `opted_out`); settings keys `notion_auto_copy` and `notion_parents`. The agent API
shows `notion: {state, url, error}` on a meeting and its notes and has `POST /api/v1/meetings/{id}/notion`
(MCP: `meeting_notes_send_to_notion`, write scope). A send by an agent clears a Remove like a manual one; agents
cannot remove (the agent API never deletes).

**Appearance** is System (follows the browser), Light or Dark; the choice applies
immediately, is stored on the server (`appearance` in `settings.json`), and can also be
switched from the sidebar. The UI uses self-hosted Inter (SIL OFL, `server/static/fonts/`).

Settings also controls the optional meeting-notes review provider. Choose
**Disabled**, **Codex / ChatGPT**, **Claude (subscription)**, or **Ollama
(local)**. While a provider is selected, notes are built automatically for each newly
transcribed meeting whose note type is set to generate notes automatically (never for a re-transcription); **Disabled** turns
that off. A type with the switch off still builds notes with the Generate button. Open a meeting and
select **Build Meeting Notes** to redo them. The notes view is a single Markdown-oriented
document with populated sections first and empty sections at the bottom; use
**Download .md** to save the complete document.
For Codex, use **Connect ChatGPT** in Settings to complete the one-time device
sign-in; credentials stay in the bridge volume. The model picker shows the
models available to the connected ChatGPT account (or can use the account
default). For Claude, start the bridge with `--profile ai`, click **Connect
Claude**, open the sign-in link it shows, approve access, then paste the code
you're given back into Settings. The login persists in the
`meeting-notes-claude` volume, so recreating the bridge does not require
signing in again; generation runs against your Claude Pro/Max subscription
limits rather than API billing. Choose Sonnet, Opus, Haiku, or the account
default model. For Ollama, enter the base URL and load the models currently
installed on the reachable server.

On Home, click a live meeting to open its full-screen transcript. The transcript
pane is scrollable and preserves your position while new text arrives. A
meeting name can be changed while that meeting is still recording, but not
after it ends.

Multiple recorder clients may connect at the same time. Their live audio and
saved files remain isolated by globally unique session IDs; CPU transcription
work is serialized and queued so accepting several streams does not require
loading several copies of the model.

For a server whose application data is covered by host backups, set
`MEETING_NOTES_DATA_MOUNT` and `MEETING_NOTES_MODELS_MOUNT` in `docker/.env` to
absolute host paths. Recordings are separate: set
`MEETING_NOTES_MEDIA_MOUNT` to the host path where audio should live. The
container uses `/data` for settings, metadata, the index, jobs, and reviews,
and `/media` for session audio. `MEETING_NOTES_SERVER_ADDRESS` seeds the public
address embedded in client installers on the first start.

If `MEETING_NOTES_MEDIA` is not set, the server keeps the legacy single-root
layout for backwards compatibility. When an existing deployment is moved to a
separate media root, startup migrates only audio artifacts (`.wav`, `.raw`,
range sidecars, imported source files, and upload scratch files); session
metadata, timing logs, transcripts, settings, jobs, reviews, and the index stay
on the application-data volume. Back up both volumes before changing mounts,
and verify the migration before removing the old volume.

**Update check.** The server compares its own version with `__version__` on the `main` branch of the public GitHub repo
(`raw.githubusercontent.com/.../meeting_notes/__init__.py`, no auth), once in the background at startup and then every
6 hours. When `main` is newer it shows "Update available" next to the version in the sidebar and a banner on Settings;
`GET /v1/update-status` returns `{current, latest, update_available, checked_at, repo_url}` from the cached result. Pages
never wait on the network, and a failed check just means "unknown". It only reports: nothing is downloaded or updated.
Set `MEETING_NOTES_UPDATE_CHECK=0` to disable it (for example on a server with no internet access).

### Agent access (REST + MCP)

Agents such as Claude Code read meetings, notes, transcripts, action items and
decisions through per-agent API keys, separate from `MEETING_NOTES_TOKEN`
(a key never opens the website or the recorder API, and the shared token never
opens the agent API). Every data endpoint needs a key, and keys can read and,
if you allow it, build notes and rename meetings; nothing can delete.

Create a key in **Settings → AI access** (shown once, revocable there). The
page also gives you the ready-to-paste Claude Code command:

```
claude mcp add --transport http meeting-notes http://meeting.lan/mcp --header "Authorization: Bearer mnk_..."
```

To use curl instead: `curl -X POST http://meeting.lan/v1/agent-keys -H "Authorization: Bearer $MEETING_NOTES_TOKEN" -H "Content-Type: application/json" -d '{"name":"Claude Code","scopes":["read"]}'`
(add `"write"` to `scopes` to allow writes and `"control"` to allow starting and stopping recordings), then call `/api/v1/...` with
`Authorization: Bearer mnk_...`. Discovery needs no key: `/api/v1/manifest`,
`/llms.txt` and `/api-docs.md`. The MCP endpoint needs the `mcp` package (part
of the server extra); without it the REST API still works.

**Recorder control** is a third scope, `control`, off by default (tick **Allow recorder control** in Settings →
AI access; it implies `read`). `GET /api/v1/recorders` (read) lists the connected recorders as `items` of
`{id, device, status, name}` (`status` idle, recording or finishing; `name` is the current meeting name or null).
`POST /api/v1/recorders/{id}/commands` (control) takes `{"command": "start", "args": {"name": "..."}}` or
`{"command": "stop"}` and returns the recorder's ack; any other command is a 400 `command_not_allowed`. The recorder's
own **Allow control from the server** setting still applies. The MCP tools `meeting_notes_list_recorders` (read) and
`meeting_notes_recorder_command` (control; `recorder_id`, `command` = `start` or `stop`, optional `name`) mirror the two
routes and return the same errors (`recorder_not_connected` 404, `recorder_busy` 429, `recorder_timeout` 504,
`recorder_gone` 409, `command_not_allowed` 400).

With **Voice profiles** on, four more read-only tools answer questions about people: `meeting_notes_list_people`
(`GET /api/v1/people`), `meeting_notes_get_person` (`GET /api/v1/people/{id}`, an id or a display name),
`meeting_notes_person_quotes` (`GET /api/v1/people/{id}/quotes`) and `meeting_notes_who_said`
(`GET /api/v1/who-said?q=...`). They never return voiceprints or clips, and answer `409 voice_profiles_off`
while the feature is off. See [Voice profiles (People)](#voice-profiles-people).

### Recorders page (live presence and remote control)

Every running recorder keeps one authenticated websocket open to the server. **Recorders** in the web UI lists
the ones open right now, each drawn like the app's own window: device, version, status (Idle / Recording with a live
clock / Finishing), a mic and a speaker icon (lit while that side is heard) beside a short audio lane and the device
name (one line; it scrolls on hover when it is too long), Your notes, the live preview folded to its last two lines
(**Show all** opens it out, remembered in that browser), warnings and the upload queue, updating live. From there you can start (with a name) and stop a
recording, rename it, pick its note type, turn off an automatic end, mute or unmute either side, refresh devices, retry uploads, check for or install an update
(never while recording) and answer a detected-call prompt or a "meeting seems over" suggestion. It is not a client
manager: a recorder leaves the live list the moment its app closes and returns when it reopens. Live recorders are
always at the top (the ones recording first, then by name). The server also remembers who has connected before
(`recorders/seen.json` in the data folder: device, platform, version, first and last seen; never the address,
at most 500, written on connect and disconnect and refreshed at most every 10 minutes while connected). A
recorder that connected in the last 30 days but is offline now shows greyed under **Not connected** with "Last seen
3 days ago"; one gone longer is under a collapsed **Inactive** group. **Forget** removes an offline entry (it comes
back the next time that recorder connects).

Server API: `GET /v1/recorders` returns `items` (connected) and `seen` (offline, newest first, each with
`days_ago` and `inactive` = more than 30 days). The events websocket `/v1/recorders/events` sends `snapshot`
(`items` + `seen`), `upsert`, `remove`, `levels`, and `seen` (a recorder went offline; `item` is its entry) and
`unseen` (`instance_id`: it reconnected or was forgotten). `DELETE /v1/recorders/seen/{instance_id}` forgets an
offline recorder (web login; 404 unknown, 409 connected right now).

The recorder's Settings has **Allow control from the server** (on by default); when off, the recorder still
shows up but refuses every command. The recorder shows a brief notice ("Stopped from the server") and logs each
command. Only the web login can send every command; an agent key with the `control` scope can only start and stop (see Agent access). Older recorders do not appear.

**Recordings** on each recorder card opens a panel listing every recording in that computer's save folder, newest
first, with length, size and one status: Uploaded · transcript ready (green), Uploaded · transcribing or queued,
Uploading 40% and Waiting to upload (accent green), Upload failed: reason and Can't upload (red), Not on server, In server
trash, Partly uploaded and Uploaded · transcription failed (amber). A summary line counts them ("42 recordings · 2
not on server · 1 failed"), and you can search, filter by status, select several, **Re-upload** them (the same queue
path as the recorder's own Re-upload window), **Delete from this computer** (Recycle Bin / Trash, with a red warning
when the server has no copy, never the recording in progress or one that is uploading) or **Open on server**. If the
recorder goes offline the panel says so; if the same computer comes back (a restarted app has a new instance id),
the panel follows it by device name and OS and reloads, unless two same-named computers make that a guess.
The recorder shows a notice and logs each request, and "Allow control from
the server" covers these commands too.

**Settings** on a recorder card (apps 0.7.15 and later, capability `settings`) opens a panel that shows and changes the
app's own Settings. The panel has no settings of its own: it draws the page list, section titles, field labels, help
texts, choices, order and show/enable rules from the schema the app sends (`client/settings_schema.py`, the same one the
app's Settings dialog is built from; a test walks the dialog and fails when a field exists in one and not the other).
It shows every page of the dialog except Logs (the panel's footer links to Client logs and to the server's recorder
settings). What differs: the **save folder** is a text box (no Browse); the **server password** is only "Set" / "Not set"
and cannot be changed or read from the server; **Test connection** and **Clean up now** are not mirrored (they are
actions on that computer, not settings); the device lists are the ones that computer reports. **Save** sends every changed
field at once and the app saves all of them or none (the same validation and the same follow-up as its own **Save**: new
detection settings, uploader restart, theme, device refresh), with a problem shown beside its field. Changing the server
address, or turning **Allow control from the server** off, asks for a confirmation first. The panel is read-only while
the recorder is offline, remote control is turned off on it, or a save is running; a recorder that is recording can still
be changed (the app's own dialog allows it too: a recording keeps its devices). An app without the capability keeps the old
note. If its app is restarted the panel follows it by device name and loads the settings again.

### Queue page

`/queue` (web login; left nav, between Meetings and Recorders) shows the server's work. Its data is `GET /v1/queue`
(token), polled every 3 s while the page is visible, built by `server/queue_view.py` from the SQLite index (jobs by
state, each meeting's newest review by status), so it never scans job files. `running` lists transcriptions,
speakers-only jobs (`Find speakers`, `Speaker labels (in person)`) and running notes, each with `where` ("This server" or
"GPU helper <name>" from the job's `compute` lease), `step`, `percent` and `elapsed_seconds` (a local job's start is
`started_at` on its record). Every row also has `pipeline_step` (the ingestion chart's wording: `Transcribe`,
`Identify speakers`, `Generate notes`), `status` / `status_label` (`running` / `waiting` / `failed`), `since` (start,
creation or failure time) and `notes_follow` (a speakers job whose meeting's notes are held back until it ends). `waiting` lists offered jobs (including `wait_forever` speakers jobs and `wait_for_helper`
offers), jobs queued for this server's worker, speakers jobs waiting on its speaker-label worker and queued notes, each
with `reason`, `waited_seconds`, `lane` (`helper`, `server`, `notes`) and `position` in its lane. The lanes run side by
side: a helper claims transcriptions before speakers-only jobs, oldest offer first; this server's worker and the notes
worker are first in first out; between lanes the list is only ordered by what is likely to start first (`order_hint`).
`helpers` is the same data as `GET /settings/gpu-helpers`, `failures` the jobs in error in the last 24 hours (not
superseded), `history` the finished work of the last 7 days, newest first, at most 50 rows (`history_more` is true
when there are more), and `settings` a summary. Each `history` row has the usual `id`, `session_id`, `title`, `board`,
`kind_label`, `pipeline_step` and `where` (with the helper's name when a GPU helper ran it), plus `type` (`job` or
`notes`), `finished_at`, `duration_seconds` (start to finish, null when unknown), `status` (`done`, `failed`,
`cancelled`, or the job's own end state) with `status_label`, and for `failed` the trimmed `error`. It covers
transcription, speakers-only and notes work (a meeting's newest notes only); superseded jobs and meetings in Recently
deleted are left out. `GET /v1/queue/history?before=<unix time>&limit=50` (token; `limit` 1 to 200) returns
`{"history": [...], "more": bool}` for work that finished before `before`, with no 7-day limit: the page's **Show
more**. The page shows three tables: the jobs (running first, then waiting in lane
order; columns Meeting, Step, Status, Where, Progress, Time), History directly below them (columns Meeting, Step,
Result, Where, Finished, Took; a failed row shows its error under the red Failed pill; today's rows show the time
only; it replaced the old Recent failures table) and the GPU helpers (Name, GPU, State, Current job). It has no settings form: one line links to Settings > GPU helpers, where the wait for a helper,
**Never transcribe on this server**, Speaker labels without a helper and the in-person wait live (they save with the
Settings form, or through `PUT /v1/settings`: wait for a helper 5 s or more, in-person wait 0 to 60 min).

### Phone recorder (`/record/`)

For in-person meetings: open `https://<server>/record/` on an iPhone (Safari) or Android phone (Chrome) and tap
**Record**. The microphone only works over HTTPS. On a laptop or desktop the page points to the desktop recorder.
Contract: `docs/mobile-recorder-design.md`.

- **Install:** Share > **Add to Home Screen** (iPhone) or the browser menu > **Install app** (Android). After it has
  been opened online once, it opens and records with no connection (e.g. VPN off) and uploads later.
- **Recording:** audio is saved on the phone every few seconds and uploaded while recording. The page keeps the
  screen awake; on iPhone, locking the screen or switching apps pauses it (it restarts when the page is back, or shows
  **Resume recording**), and the gap is kept on the timeline. Recordings not yet finished are listed under **On this
  phone** with **Upload**/**Retry** and **Delete from this phone**; the phone's copy is deleted once the server has the
  meeting.
- **Live transcript** (off by default): shows the words on the page and on the Meetings page while recording; the
  transcript that is kept always comes from the recording.
- **The meeting:** one track (`source: "mobile"`, `in_person: true`), speakers labelled **Speaker 1, Speaker 2...**.
  It waits up to **Wait for a GPU helper (minutes)** (`in_person_helper_wait_minutes`, default 5) for a GPU helper,
  then is transcribed here and speaker labels run on a separate low-priority worker (`in_person_diarization`:
  `wait_then_cpu` or `off`; Settings > Transcription & speakers > **In-person meetings**). Notes start after the labels.
  The notes prompt gets a line saying it was an in-person meeting with software-assigned speaker labels.
- **Sign-in:** the page uses the web sign-in (`/login?next=/record/` brings you back). Its signed-in changes (the `/v1/mobile/...`
  routes) must come from an allowed origin: `server_address`, plus `MEETING_NOTES_ALLOWED_ORIGINS` (comma separated;
  set it to the https name when `server_address` is the http LAN name). Bearer-token callers are not affected. The
  sign-in cookie is `Secure` when signing in on an https `server_address`.

API (cookie or bearer auth; cookie writes need an allowed `Origin`):

| route | |
|---|---|
| `POST /v1/mobile/sessions` | `{session_id, name, note_type, device, platform, started_wall, live}`; `201`, same id again `200` |
| `PUT /v1/mobile/sessions/{id}/runs/{n}/chunks/{seq}` | raw `audio/webm` or `audio/mp4` blob; `204`; identical again `204`, different `409`; 8 MB per chunk (`413`), 2 GB staging and 5 unfinished sessions server-wide (`507`) |
| `GET /v1/mobile/sessions/{id}` | `{state, runs: {n: [[from, to], ...]}, job_id, error}`; states `open`, `preparing`, `finalized`, `failed` |
| `POST /v1/mobile/sessions/{id}/finish` | manifest `{runs: [{index, mime, state, chunk_count, started_ms}], name, note_type}`; `202`, missing chunks `409 {missing}` |
| `POST /v1/mobile/sessions/{id}/retry` | a `failed` session is prepared again |
| `DELETE /v1/mobile/sessions/{id}` | only while `open` or `failed` |
| `POST /v1/mobile/sessions/{id}/stream-ticket` | `{ticket, generation, expires_in: 60}` for the live transcript: single use, sent as the WebSocket subprotocol `mn-ticket.<ticket>` on `/v1/stream` with an allowed `Origin` |

Unfinished uploads untouched for 14 days are deleted. Limits: `MEETING_NOTES_MOBILE_MAX_OPEN` (5),
`MEETING_NOTES_MOBILE_MAX_STAGING_BYTES` (2 GB).

### Client log uploads

The Windows client's **Logs** window can **Send to server**: a redacted zip is
posted to `/v1/client-logs` with the client's token and stored under
`<data>/client-logs/<computer>/` (newest 20 per computer, 25 MB max each). `GET /v1/client-logs` lists them; `DELETE /v1/client-logs/<computer>/<name>`
removes one and `DELETE /v1/client-logs` removes all (Settings > Client logs has Delete and Delete all).
Settings → Client logs lists them with download links.

### Optional Codex/Claude review bridge

The Compose file also defines an isolated `meeting-notes-bridge` worker. It
polls the server's review queue and runs the locally authenticated Codex CLI
or Claude Code CLI, depending on the provider chosen in Settings; the web
server never receives either CLI's credentials, and the bridge has no
published port. The bridge only gets `MEETING_NOTES_TOKEN` so it can call the
internal server URL (`http://meeting-notes-server:8000`).

After creating `docker/.env` with the same `MEETING_NOTES_TOKEN` used by the
server, build the worker:

```bash
cd docker
docker compose --profile ai build meeting-notes-bridge
docker compose --profile ai up -d meeting-notes-bridge
```

For Codex, perform the one-time ChatGPT subscription login inside its
persistent volume:

```bash
docker compose --profile ai run --rm --no-deps meeting-notes-bridge codex login --device-auth
```

Follow the device-auth URL and code printed by `codex login`. The login is
stored in the `meeting-notes-codex` volume, so recreating the worker does not
require logging in again. Do not put `OPENAI_API_KEY` or other Codex
credentials in `docker/.env`; this deployment is intended to use the ChatGPT
subscription login.

For Claude, select **Claude (subscription)** in Settings, click **Connect
Claude**, open the link it shows in your own browser, approve access, and
paste the resulting authorization code back into the Settings page (there is
no separate CLI command -- the login runs entirely through the bridge's
control API). The login is stored in the `meeting-notes-claude` volume, so
recreating the worker does not require signing in again. Do not put
`ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN` in `docker/.env`; this
deployment is intended to use the Claude Pro/Max subscription login, and
usage is subject to that subscription's limits rather than API billing.

Queue a review from the Meeting Notes UI, then inspect the worker with
`docker compose logs -f meeting-notes-bridge`.

**AI login check.** A subscription login can expire (an OAuth session that can no longer be refreshed), and the
CLIs' own status commands still report "logged in" when it has. So the server watches for it
(`meeting_notes/server/ai_health.py`): a notes job that fails the way an expired login does is put back in the
queue rather than failed, no job is handed out while the login is broken, and every page shows a banner linking to
Settings → AI. Every six hours (every five minutes while broken) the server asks the bridge for one tiny real request
(`POST /v1/bridge/control/verify`; Haiku for Claude, a one-line `codex exec` for Codex). The queue continues on its
own once that request goes through, once a re-login in Settings finishes and passes the same test, or when a job
completes. Settings → AI shows the last check and has **Check now** (`GET /v1/ai/login`,
`POST /v1/ai/login/check`); `/health` carries `ai_login` (`provider`, `expired`). The state is kept in
`ai_health.json` in the data folder. Ollama and Disabled have no login and are never held.

### Running it all on one machine

The server split is optional. Everything still works standalone through the CLI,
which transcribes locally:

```bash
pip install -e '.[whisper]'
meeting-notes record --name standup
meeting-notes transcribe recordings/<session>
```

## Standalone command-line quick start

```bash
meeting-notes doctor                  # verify capture will actually work
meeting-notes devices                 # list microphones and system-audio sources
meeting-notes models --download base.en  # one-time, before your first meeting
meeting-notes record --name standup   # Ctrl+C to stop
meeting-notes transcribe recordings/2026-09-20_14-30-00_standup
```

**Run `doctor` before your first real meeting.** It catches the failure modes
that are otherwise invisible until afterwards.

### macOS client from the server UI

For Apple silicon Macs on macOS 13 or newer, open **Install client agent** in the
web UI (or just run this in Terminal; no password, no `sudo`):

```bash
curl -fsSL http://meeting.lan/install/mac.sh | bash
```

The script downloads `MeetingNotes-macOS.zip` from the server, verifies its size
and SHA-256 against `/install/client-manifest-macos.json`, swaps
`~/Applications/Meeting Notes.app` in safely (the old copy is restored if
anything fails), keeps your settings, token and recordings, writes the server
address into `~/.meeting-notes/config.json`, and opens the app. Running it again
updates the app, and the in-app **Update available** button does the same.
The operator publishes the app by copying the build (see
[Desktop builds and releases](#desktop-builds-and-releases)) to
`<data>/client/MeetingNotes-macOS.zip` on the server (the Windows build goes
next to it as `MeetingNotes-Windows.zip`).

**Download only.** The `/install` page (sections **Windows** and **macOS**, with the
same Install / Download only / Update / Uninstall / Troubleshooting layout) has a
**Download the Mac app (.zip)** button for `/install/MeetingNotes-macOS.zip`
(disabled with a note when the zip is not published on the server). Manual
steps: unzip, move `Meeting Notes.app` to `~/Applications`, open it the first time
with right-click > Open (ad-hoc signed; or
`xattr -dr com.apple.quarantine "$HOME/Applications/Meeting Notes.app"`), allow
Microphone and Screen Recording, enter the server address in Settings.

**Uninstall.** `curl -fsSL http://meeting.lan/install/uninstall-mac.sh | bash`
(public like `mac.sh`; no token or address inside; add `-s -- --keep-settings` after
`bash` to keep settings). It quits the app, removes `~/Applications/Meeting Notes.app`
and `/Applications/Meeting Notes.app` only when their bundle id is `lan.meeting.notes`,
removes `~/.meeting-notes` (config, token, logs), and resets the app's Microphone and
Screen Recording permission entries with `tccutil`. The app has no LaunchAgent or
login item, so none is removed. It never deletes recordings (`save_dir` or
`~/Meeting Notes`) and refuses, changing nothing, if the recordings folder is
inside anything it would delete. Safe to run twice.

## Platform setup

### Windows — nothing to install

Windows can loop back any output device through WASAPI. `record` finds it
automatically. No driver, no admin, no rerouting.

### macOS 13+ — no driver, one permission

macOS has no loopback *device*, but ScreenCaptureKit can hand an app the mix of
everything the Mac is playing. The packaged **Meeting Notes.app** uses it for the
system-audio ("Them") track: no BlackHole, no Multi-Output Device, no admin, and
your speakers and headphones are left alone. Meeting Notes' own sounds are
excluded, and only audio is used (the tiny video stream ScreenCaptureKit
requires is thrown away).

When any of these is missing, a **Meeting Notes needs a few permissions** panel
overlays the recorder card with each permission's status, the steps, and an
**Open System Settings** button that jumps to the right pane; **Check again**
re-reads them (it also does when the window regains focus) and **Not now** leaves a
"Permissions needed - Fix" strip. Two one-time permissions, both under **System
Settings → Privacy & Security** (plus Local Network, below):

1. **Microphone** — macOS asks the first time you record.
2. **Screen & System Audio Recording** — start a recording once; macOS shows
   its prompt (or open the pane and switch **Meeting Notes** on), then **quit
   and reopen** the app. macOS calls it "screen" recording, but Meeting Notes
   never looks at the screen.

3. **Local Network** (macOS 15 and newer) — the first time the app talks to a
   server on your LAN, macOS asks to let Meeting Notes use the local network. Until
   it is switched on (Privacy & Security → Local Network) the server answers "No
   route to host". macOS has no way to ask whether it is on, so the panel shows it
   as needed when that error appears for a LAN address.

If system audio is not allowed, the app says so ("Allow Screen & System Audio
Recording in System Settings → Privacy & Security") and records your microphone
only. `meeting-notes doctor` reports the permission state.

macOS ties each grant to the *specific executable*: the packaged app
(`lan.meeting.notes`), a venv `python` and a pyenv shim are separate identities,
so granting one does not grant the others. The app is signed ad-hoc with an
identifier-based requirement so grants survive updates.

**Older macOS, or permission denied and no way to grant it:** install
[BlackHole 2ch](https://existential.audio/blackhole/) (a `.pkg`, admin once),
create a Multi-Output Device with BlackHole plus your speakers in Audio MIDI
Setup, and set that as the system output. Meeting Notes still finds BlackHole
and uses it whenever ScreenCaptureKit is unavailable or not allowed. Setting
output to BlackHole *alone* records fine but you will not hear the meeting;
`doctor` warns about that state.

## How it works

Two threads, one per track, each writing mono 16-bit PCM straight to disk.

**Files are crash-safe.** Audio is appended to a headerless `.raw` file while
recording and wrapped into a `.wav` only at the end. A standard WAV writer
patches its length fields in `close()`, so a process killed mid-meeting leaves
an unreadable file — a real risk over a two-hour call. If a session does die,
`meeting-notes repair <dir>` rebuilds the WAVs from the raw data.

**Finished recordings are compressed.** Once a recording has stopped (and its
WAVs exist), the desktop client (`client/compress.py`, PyAV) encodes each track
to `mic.opus` / `system.opus` (Ogg Opus, 16 kHz mono, 24 kbps, voip tuning;
about 2 MB per 20 minutes), decodes the result to check its length, and only
then deletes the WAV. It runs just before the upload and in the idle
local-recordings pass, never for a session that still has a `.raw` file, and can
be turned off (`compress_recordings`, default on; Settings > Recordings). If
PyAV or libopus is unavailable nothing changes (WAV stays, PCM upload).
Recordings, re-upload, clean-up and `transcribe` accept either `.wav` or `.opus`.

**Track upload.** `POST /v1/sessions/{id}/tracks/{track}` takes either the raw
16 kHz mono int16 body (`X-Frames`; every server) or an Ogg Opus body
(`Content-Type: audio/ogg` / `X-Track-Format: opus`) that the server decodes
with ffmpeg into the track's `.raw` (limit `MEETING_NOTES_MAX_UPLOAD_BYTES`; 422
when undecodable). `GET /health` returns `track_formats` (`["pcm16", "opus"]`);
the client sends Opus only when it is listed, else decodes its `.opus` copy to
PCM.

**Clocks are tracked, not assumed.** Two capture devices run off two different
crystals, so "48000 frames" means slightly different durations on each, drifting
apart over a long meeting. Each track logs `(frames, monotonic_time)` pairs once
a second, and the transcript merge maps frame positions onto real time by
interpolating that log. Measured drift is reported in `session.json` as ppm.

**A dead device does not end the session.** If a track stops delivering audio
for 30 seconds — a Bluetooth headset dropping, a USB mic unplugged — a watchdog
restarts it and pads the lost stretch with silence, so frame positions keep
matching wall-clock time and every timestamp after the gap stays correct. The
other track is unaffected. Gaps are recorded in `session.json` and marked in the
transcript rather than silently looking like nobody spoke.

That last part is deliberately not "kill the thread and retry": a thread blocked
inside a native `record()` call cannot be interrupted from Python at all, so
recovery abandons it and starts a fresh one instead of waiting.

**Devices are picked up automatically.** The desktop client re-scans for
microphones and speakers every few seconds (and immediately when Windows reports
a device change), so a headset switched on after the app opened just appears in
the window; unless you picked a device, it also follows the system default.
"Refresh audio devices" still exists but is no longer needed.

**Choosing devices (Settings > Audio).** **Microphone** and **Speakers (what you hear)** default to
**Automatic (system default)**; the lists hold the connected devices by name, listed off
the window thread (`audio_devices` in `config.json`, `""` = Automatic; the name is stored, since device
ids can change across reboots, and matched like the command line's `--mic`/`--system`). The choice
applies to the next recording, the idle level meter and the device names in the main window; a
recording in progress keeps its devices (and a chosen device that unplugs mid-recording is re-attached
when it returns, not swapped for another). A chosen device that is not connected stays listed as
"<name> (not connected)", and recording uses the automatic device instead (logged once; the main
window shows "<device> (automatic; <name> is not connected)"), so a missing device never stops a
recording. On macOS "what you hear" is ScreenCaptureKit, which is not a selectable device: the
speakers list shows only Automatic (and is disabled) unless a virtual loopback driver such as
BlackHole is installed, and Settings never asks for a macOS permission.

- **Start without a microphone (or without system audio).** Recording begins with
  what is there and a red banner says so ("No microphone found -- you are not
  being recorded. Connect one and it will be added automatically.").
- **A device that appears mid-recording is attached on the spot.** The track's
  file opens with silence from the meeting start up to that moment (logged as a
  `late-attach` gap in `session.json` and the timing log), so it is full length
  and lines up with the other track; the transcript shows the silent stretch as
  lost audio, not as nobody speaking. The banner turns green ("Microphone
  connected at 00:03:12 -- recording you from now on") and fades.
- **A device that vanishes mid-recording does not stop the session.** The gap is
  marked, the red banner returns, and the track re-attaches when the same device
  (or else the current default) is available again. A healthy device is never
  swapped just because the system default changed.

## Output

```
recordings/2026-09-20_14-30-00_standup/
  mic.wav              your voice (becomes mic.opus once compressed)
  system.wav           everyone else (becomes system.opus once compressed)
  mic.timing.jsonl     frame -> wall-clock log
  system.timing.jsonl
  session.json         devices, rates, gaps, drift, errors
  transcript.md        after `transcribe`
  transcript.json
```

At 48 kHz this is roughly 345 MB per hour per track. `--rate 16000` cuts that to
about 115 MB per hour with no real loss for transcription, since Whisper
resamples to 16 kHz internally anyway.

## Commands

| Command | What it does |
|---|---|
| `devices` | List microphones and system-audio sources |
| `doctor` | Check capture works; probe levels; catch the macOS output trap |
| `record` | Record until Ctrl+C |
| `transcribe <dir>` | Produce a merged, speaker-labeled transcript |
| `models` | List or pre-download transcription models |
| `upload` | Drain the upload queue headlessly (`--list`, `--once`) |
| `repair <dir>` | Rebuild WAVs from `.raw` after an unclean exit |

Useful `record` flags: `--name`, `--mic`, `--system`, `--rate`, `--save-config`,
`--mic-only`, `--system-only`, `--stall-timeout`.

By default, if only one of the two tracks can be opened, `record` refuses to
start — recording half a conversation and discovering it afterwards is an
expensive mistake. Pass `--mic-only` or `--system-only` to do it deliberately.

## Turning the audio into text

The server (and the standalone `transcribe` command) transcribes **locally** with [faster-whisper](https://github.com/SYSTRAN/faster-whisper).
No audio goes to a third-party service, there is no API key, and it works
offline once a model is cached.

```bash
pip install -e '.[whisper]'
meeting-notes models --download base.en     # one-time, do this before a meeting
meeting-notes transcribe recordings/2026-09-20_14-30-00_standup
```

### Choosing a model

Whisper is not a large language model; even the biggest option here is under
2B parameters, and the default is 74M. Install pulls ctranslate2, not PyTorch,
so it is about 250MB of dependencies rather than several gigabytes.

| Model | Params | Download | CPU speed¹ | RAM |
|---|---|---|---|---|
| `base.en` (default) | 74M | ~145 MB | ~8-15x realtime | ~0.7 GB |
| `small.en` | 244M | ~480 MB | ~3-6x realtime | ~1.2 GB |
| `large-v3-turbo` | 809M | ~1.6 GB | ~1-2x realtime | ~2.5 GB |

¹Rough, for an 8-core laptop CPU at int8. "8x realtime" means an hour of speech
takes about seven minutes. Any other faster-whisper model name also works
(`tiny.en`, `medium.en`, `large-v3`, `distil-large-v3`); these three are just
the ones worth defaulting to on a CPU.

```bash
meeting-notes transcribe <dir> --model small.en
meeting-notes transcribe <dir> --model small.en --save-config   # remember it
```

`large-v3-turbo` is a good accuracy/speed compromise and the only one of the
three that handles non-English audio — `base.en` and `small.en` are
English-only and will decode other languages *as English*, confidently and
wrongly, rather than failing. Note it is also hosted by a third party
(`mobiuslabsgmbh`) rather than by Systran like the others.

### Why it is faster than you would expect

Voice activity detection strips silence before anything reaches the model. Each
of your tracks is mostly silence — your mic while they talk, their audio while
you talk — so a one-hour meeting is nowhere near two hours of decoding. It also
means Whisper never sees dead air, which is where it is most prone to inventing
text.

VAD reports timestamps in **original** audio time, not silence-compressed time,
so the two-track merge stays correct. That is verified empirically in
`tests/test_vad_alignment.py` against real speech, not just assumed.

### Practical notes

- **Apple Silicon has no GPU acceleration here.** CTranslate2 has no Metal
  backend, so a Mac runs on CPU regardless of the chip. NVIDIA cards work in two
  ways: the server can run on one (Docker GPU file), or a Windows PC with one can
  act as a GPU helper for the server. See [gpu-helper.md](gpu-helper.md). A Mac
  cannot be a helper.
- **Interrupting is safe.** Ctrl+C keeps whatever tracks already finished, and
  the transcript is rewritten after each track completes.
- **It is offline-first.** A cached model is used without contacting Hugging
  Face, so transcribing on a plane works.
- **Memory** peaks around 1GB for a 2-hour track: the audio is decoded in full
  before chunking, roughly 460MB per hour.
- Transcription is CPU-heavy. `record --transcribe` chains it immediately after
  a meeting, which is convenient but will make the machine sluggish for minutes;
  `--threads N` limits it.

Useful `transcribe` flags: `--model`, `--compute-type`, `--device`,
`--beam-size`, `--language`, `--threads`, `--no-vad`, `--force`,
`--save-config`.

### When the server is unreachable

Recording never depends on the server. A finished meeting is queued in
`<save folder>/.upload-queue` and uploaded by a background worker that runs
whenever the recorder app is open — so a meeting recorded offline uploads the
next time you open the app, with no action from you. Pending and failed uploads
are shown in the app's status line.

`meeting-notes doctor` reports whether the server is reachable, whether its
protocol version matches, whether your token is accepted, and how many sessions
are waiting.

### Adding another backend

The registry takes any object with `transcribe(wav_path, track) -> list[Segment]`;
call `register("name", Factory)`. A cloud backend could drop in without touching
anything else.

## Tests

```bash
.venv/bin/python -m pytest
```

The whole suite runs with no audio hardware, because `soundcard` sits behind the
`AudioSource` protocol and tests drive a fake. That is what makes it possible to
test the things that actually matter — a device wedging forever, a device
vanishing mid-meeting, a clock running fast — which are nearly impossible to
trigger on purpose with real hardware.

Hardware behavior that genuinely cannot be faked is listed in
[manual-testing.md](manual-testing.md).

### Client compatibility

The server keeps working with the current Windows app and the five releases
before it. Apps report their version to the server (Recorders page, while they are open); an app older than that window is asked to update before it can
start a new upload, and never loses a recording. The promise is enforced by the
contract tests in `tests/compat/` (see its README, including how to add a
release).

## Limitations

- Not real-time. Record first, transcribe after.
- `base.en` and `small.en` are English-only; use `large-v3-turbo` otherwise.
- Remote participants are all labeled `Them` by default. Optional pyannote
  speaker labels can label them `Them 1`, `Them 2`, and so on (see below).
- macOS system audio on 13+ uses ScreenCaptureKit and needs the Screen & System
  Audio Recording permission; on older macOS it needs BlackHole. The macOS build
  is Apple silicon only and signed ad-hoc (not notarized by Apple), so it is
  installed with the script above rather than opened from a browser download.

## GPU helpers and speaker labels

Full setup guide: [gpu-helper.md](gpu-helper.md). Design contract: [gpu-helper-design.md](gpu-helper-design.md).

**Speaker labels.** The server can tell remote speakers apart inside the system track with the open-source
pyannote Community-1 pipeline (`Them 1`, `Them 2`). It adds a large PyTorch dependency and needs the model's
Hugging Face terms accepted, so it is opt-in:

1. Accept the terms for `pyannote/speaker-diarization-community-1` and create a Hugging Face **Read** token.
2. Put these in `docker/.env`:

   ```text
   INSTALL_DIARIZATION=true
   HUGGINGFACE_TOKEN=hf_...
   ```

3. Rebuild (`docker compose -p meeting-notes up -d --build`), then turn on **Speaker labels** in
   Settings > Transcription & speakers. The model name and speaker limits are there too.
   (`MEETING_NOTES_DIARIZATION=true` sets the starting value; the saved setting wins.)

If the speaker-label step fails on a job, the transcript is still produced with plain `Them` and the job
records a `speaker labels failed: ...` warning.

**GPU helpers.** Settings > Recorders & install > **GPU helpers** holds:

| Setting | Key | Default | Meaning |
|---|---|---|---|
| Use GPU helpers | `compute_offload_enabled` | off | Offer transcription jobs to connected helpers. |
| Wait for a helper (seconds) | `compute_claim_timeout_seconds` | 30 (5 or more, no maximum) | How long a job waits with no GPU helper online before the server runs it. While a helper is online (even busy) jobs queue for it, up to 15 minutes. |
| Speaker labels without a helper | `diarization_without_helper` | `run_here` | `run_here`, `queue` or `skip`: labels for a call that no helper took (shown on Transcription & speakers). `queue` transcribes now without labels and adds them later on a GPU helper (see below). |
| Never transcribe on this server | `compute_never_local` | off | Every transcription, speaker-label job and Find speakers request waits for a GPU helper with no time limit and never runs on the server, not even when no helper is online, after a helper failure, or after a restart (it is offered again; a job helpers keep failing is given up in error after 5 attempts). With Use GPU helpers off the jobs wait. The wait and "without a helper" settings do not apply while it is on. Notes are not affected. |
| Send live transcription to GPU helpers | `live_on_helper` | on | See [Live transcription on a helper](gpu-helper.md#live-transcription-on-a-helper); shown on Transcription & speakers. |

The same block shows the helper pack (status, size, version, **Prepare download**, **Out of date**) and the
connected helpers (name, graphics card, status, last seen, **Revoke**). The Recorders page shows a GPU line
on each recorder that is a helper. A meeting shows where its transcript ran.

Endpoints (`/v1/compute/...`):

- With the main/web token: `POST /helpers` (register; returns the key once), `GET /helpers`,
  `DELETE /helpers/{id}` (revoke), `POST /pack/prepare`, `GET /pack/status`.
- With a helper key (or the main token): `GET /pack/manifest`, `GET /pack/files/{path}` (supports `Range`).
- With a helper key only: `POST /poll`, `GET /jobs/{id}/audio/{track}`, `POST /jobs/{id}/heartbeat`,
  `POST /jobs/{id}/complete`, `POST /jobs/{id}/release`.
- With a helper key, as a WebSocket: `GET /live` (live transcription). The helper opens it and keeps it open
  while it is on and not paused. It sends a `hello` (`models`, `gpu`, `pack_version`); the server then sends one
  `utterance` per finished sentence (`id`, `model`, `track`, `sample_rate`, `pcm_b64`, `deadline`) and the helper
  answers `result` (`segments` with times inside the sentence) or `error` for that `id`. Frames are at most
  1 MiB, a connection has at most 8 requests pending, and the server pings every 20 s. A revoked key closes
  the socket. A helper presence entry carries `live: {connected, served, avg_ms, last_error}`.

**Queue for a GPU helper** (`diarization_without_helper` = `queue`). A call that no helper took is transcribed on
the server without speaker labels and finishes as usual. A speakers-only job (a job record with `kind: "speakers"`,
compute `diarize_only` and `wait_forever`) is then offered to helpers with no time limit; only a helper runs it, never
the server's processor. While GPU helpers are switched off it keeps waiting ("Speaker labels: waiting for a GPU
helper" on the meeting). Audio retention does not delete the audio while such a job is queued or running. Under this
choice a transcription offered to a helper that is online but busy also keeps waiting for it (no 15 minute cap);
only when no helper is online at all is it transcribed here (and its labels queued). In-person meetings keep their
own wait setting.

**Speakers-only jobs and "Find speakers again".** `POST /v1/sessions/{id}/find-speakers` (admin token) returns `{session_id, job_id}`: 400 without audio or with Speaker
labels off, 404 for an unknown meeting, 409 while the meeting is being transcribed or has no transcript, and 409
when the people count leaves nothing to separate (nobody else on the call, or one other person with voice profiles
off), so the button explains itself instead of finishing at once with plain labels. It is idempotent while one is
pending. The job re-diarizes the stored audio (a helper if one is online or the setting is
`queue`, else the server's speakers worker; in-person meetings use the one system track and the "Speaker" prefix,
and a pinned people count is honoured) and re-labels the latest transcript without transcribing: same text, new
labels, voice profiles recorded; finished notes are rebuilt when it ends (none are made for a meeting without
notes). The result is the meeting's newest transcript; a newer
Retranscribe supersedes a pending or finishing one. The meeting's `pipeline.speaker_labels` is
`{state: waiting|queued|running|error, percent, helper_name, error, job_id}` while such a job is not done. A
diarize-only lease carries `"transcribe": false`; helpers skip Whisper and return `speaker_turns` (and
`speaker_turns_mic`, `speaker_embeddings` when asked), and `tracks` may be omitted.

### Voice profiles (People)

An optional layer on top of speaker labels that recognises the same person across meetings by voice. Turn on
**Voice profiles** in Settings > Speaker labels (`voice_profiles_enabled`, off by default). It only works while
Speaker labels is on. While it is off nothing shows: no People tab, no names, no voiceprints, and `/people` and
`/v1/people*` answer 404. Turning it off keeps stored data; **Delete all voice profiles** (Settings, or
`DELETE /v1/people`) removes `<data>/people/` entirely.

**How it works.** Diarization also returns one voice embedding per speaker. A speaker with at least 10 seconds of
speech is compared with each known person, named or not (cosine similarity against the average of their confirmed
and automatic voices; a link you confirmed counts double). Only the voice is compared here, never a name. The best
score decides:

| Voice match score | What happens | What you see |
|---|---|---|
| 0.70 or higher | Linked automatically as that person | Their name, or "Person N" if they are unnamed |
| 0.55 to 0.69 | A new unnamed person, with a suggestion to link | "Person 7" with "Sounds like Sarah?" to confirm or reject |
| Below 0.55 | A new unnamed person | "Person 7", no suggestion |
| Under 10 seconds of speech | Recorded, not linked to anyone | The "Them N" label |

Two speakers in one meeting never join the same person, so two people with the same name on one call stay separate.
The thresholds (`AUTO`, `SUGGEST`, `MIN_SPEECH` and the echo limit `ECHO`) are constants in
`meeting_notes/server/people.py`, to be tuned on real meetings.

**Live names** (`live_voice_names`, default on; Settings > Speaker labels, under Voice profiles). While recording, the
live preview (the server's live views and the client's window) shows a known person's name instead of "Them", from
their voice only. Utterances under 3 seconds stay "Them"; a score of 0.65 or more shows the best match and 0.75 or more
stops the search. On the mic your own voice stays "You". It is display only: nothing is stored, and the transcript and
notes are still made after the meeting. Details: `docs/voice-profiles-design.md` (Live names).

**How names arrive.** Names come after the voice match, in two ways:
- **Introductions.** An unnamed voice that says "I'm Sarah" takes that name when nobody in People matches it. When
  anybody else in People already has that name it only asks "Sounds like Sarah?", whether or not they have a voice,
  because a person with no voice recordings has nothing to compare. A low-confidence name stays an "Introduced as
  Sarah?" suggestion, and another voice is never taken to be you.
- **Names in the notes.** The names the AI writes only label that meeting's Participants list (see Server web UI). They
  never change a voice, combine people or save a spelling.

**Only the same voice combines people.** Two speakers become one person automatically only through the voice match
above. Anything else that combines people is your choice: **Combine**, **Link to a person…**, confirming "Sounds like
Sarah?", or **Use this name**.

**A first name is never saved for a full name.** One word standing for a longer name ("John" for John Kerr) is not kept
as a correction or an "also heard as" spelling, because it would make every John in every meeting John Kerr, in People
and in what the AI is told. Adding one by hand is refused, renaming a participant "John" to "John Kerr" changes that
meeting only, combining "John" into John Kerr does not save it, and existing ones are dropped when `names.json` loads.

**People in the room.** With voice profiles on, the mic track is diarized too. Your own cluster stays "You"; other
voices become `In room 1`, `In room 2`. Clusters under 10 seconds, and clusters that match a system-track voice
(speaker echo), are folded back into you. If the meeting's people count leaves one speaker on the other side (a
1:1), that track is still diarized, capped at one speaker, because that pass is what records the other person's
voice; only a count that leaves nobody on the other side skips it. With voice profiles off a one-person side is
skipped as before.

**Where the data lives.** `<data>/people/`: `people.json`, `voiceprints/<meeting id>.json` and
`clips/<meeting id>/` (up to three clips of 12 seconds or less per speaker, cut when the transcript is made, so they
outlive audio retention). Voiceprints, clips and the profile list are never in Export all, Notion or the agent
output. Names reach the AI notes and the export for named people only; the web UI shows "Person N" for the rest.

**Meeting changes.**
- Trash hides a meeting's voices; restoring brings them back. Emptying the trash, purging an expired meeting or
  deleting one removes its voiceprint and clips, and a person left with no meetings and no name, email or company
  is removed.
- Combining and splitting give the new meetings no voiceprints (their labels would collide); the combined meeting
  gets them when you retranscribe it.
- Retranscribe replaces the meeting's voiceprint and keeps your Yes, Not them, Move and Unlink choices where the
  voice still matches. If the new run has no voices (labelling skipped or failed) the old voiceprint is removed.
- Older meetings are not backfilled. Retranscribe one that still has audio to add it, or use **Find speakers
  again** (no new transcript, the text is kept).
- **Update voice profiles** (meeting menu; `POST /v1/sessions/{id}/reprofile` returns `{session_id,
  speakers, changed}`; the bulk bar and the People page's **Recheck voices** use `POST /v1/voice-recheck` instead)
  matches the meeting's stored voices against the current people again, with no audio:
  confirmed links and your own voice stay, automatic links and suggestions are recomputed, unmatched speakers get a
  person as usual. 404 while the feature is off, 409 when the meeting has no voice data yet.
- **Nightly voice recheck** (Settings > Ingestion > Label speakers; `voice_recheck_enabled` default on,
  `voice_recheck_hour` 0..23 default 2, server local time, `voice_recheck_days` 1..365 default 30). Once a night it
  runs Update voice profiles on every meeting created in the window whose voices include one that is long enough to
  link, not confirmed by hand, and either a suggestion or linked to an unnamed person. Runs only while voice profiles
  are on. A new server waits for the next scheduled hour; a night missed while the server was down is caught up when
  it starts. `GET /v1/voice-recheck` returns `{enabled, hour, days, next_run, last_run, last_result}`;
  `POST /v1/voice-recheck` runs it now (409 while voice profiles are off) and returns `{ran, trigger, days,
  meetings, changed_meetings, changed_speakers, failed, skipped}`. With a body `{"session_ids": [...]}` it
  reprofiles exactly those meetings, all of their voices (trigger `selected`, `days` null; a meeting that is gone or
  has no voice data counts as `skipped`); the Meetings bulk bar's Update voice profiles does that in one call, and
  the People page and Settings have a **Recheck voices** / **Recheck now** button for the windowed run, all worded by
  one shared summary. Naming or renaming a person, combining or merging people, and assigning or confirming a
  voice also start a windowed run in the background a few seconds later (trigger `person`; repeated edits become one
  run, it never overlaps another recheck, and the request that caused it does not wait). The last run is kept in
  `voice_recheck.json` in the data folder.
- **People cleanup** (same section; `people_archive_days` 0..3650 default 180, `people_forget_days` 0..3650 default 90,
  0 = never). At the end of each nightly run and each **Recheck now** (not the `person`-triggered or `selected` runs)
  `people.cleanup` runs. "Last heard" is the newest start time of a visible (not trashed) meeting with a voice linked to
  the person. A named person (not "You") not heard for `people_archive_days` gets `archived: {at, auto: true}` in
  `people.json`: hidden from the People page list (`GET /v1/people` still returns them, with `archived`), still used for
  matching. Anyone archived, by hand too, is restored when heard in a meeting after `archived.at`; a new meeting
  (`record_meeting`), a recent meeting's Update voice profiles, and confirming or assigning a voice to them also clear
  it at once. A person with no name, email or company, not "You" and not archived, not heard for `people_forget_days`
  is forgotten: their voices and samples are removed from the meetings' voiceprints and the person is deleted (the
  meetings and transcripts are untouched). Kept while one of their voices has a question waiting (a suggested name or
  a "sounds like X?") or another voice is suggested to be them. What a cleanup that changed something did is kept as
  `last_cleanup` `{at, archived: [{id, name}], restored: [...], forgotten}` in `people.json`, returned by `GET
  /v1/voice-recheck` (and as `cleanup` in the `POST` result) and shown on the People page and in Settings.

**Name from introductions** (`intro_naming`, default on; Settings > Ingestion > Name from introductions, the fifth step of
the pipeline chart, before Generate notes). After a transcript's speaker labels are recorded (a new meeting, Retranscribe,
Find speakers again), a third kind of bridge job, `intro_names`, is queued when the setting is on, voice profiles are
effective, the AI provider is not `disabled` and the meeting has at least one unnamed voice that is not you (rows of
`people.heard` with `named` false and `is_self` false). **It runs before the meeting's notes:** the notes the meeting is
due (its first notes, or the rebuild after a re-run) wait on the job and are queued when it is done or fails, so they
are written with the names it applied. A hold never lasts more than 20 minutes (`HOLD_SECONDS`), and a bridge that does
not list `intro_names` in `kinds` releases every hold when it asks for work, so the notes are late at worst, never lost.
`GET /v1/bridge/review/claim` offers `split_suggestions` jobs first, then `intro_names` (only to a bridge that lists it
in `kinds`; the bridge sends `notes,split_suggestions,intro_names`), then the notes reviews; a disabled provider or an
expired login holds all three. A job is one file in `<data>/intro_names/` keyed by meeting + transcript job id; a newer job for the same meeting
supersedes the old one. Bridge routes (web token): `GET /v1/bridge/intro-names/workflow.md`,
`GET /v1/bridge/intro-names/{id}/transcript` (a header naming the unnamed voices, the already named ones and "You", then
`[123.4s] Label: text` lines: everything in the first 15 minutes plus later lines that look like introductions with their
neighbours, about 25,000 characters at most), `POST /v1/bridge/intro-names/{id}/complete` with `{"names": [{label, name,
company?, quote, confidence: high|low}]}` (400 for a wrong shape, 409 for a job that is not active) and
`POST /v1/bridge/intro-names/{id}/failure` with `{"error"}`. The server drops an entry whose label is not an unnamed
voice of the meeting, whose quote is not in the excerpt the AI saw (case, spacing and punctuation ignored), whose name's
first word is not in the quote, or whose name is empty or over 60 characters, and keeps one entry per label. A result
for a transcript that is no longer the meeting's newest is dropped. What is applied is described in
`docs/voice-profiles-design.md`; the job's public form is `{status, job_id, session_id, error, applied: [{label, name,
outcome, person_id}]}`. The meeting notes are never regenerated or edited, and applying a name asks the voice recheck
for a run like any People edit.

**Routes** (web token): `GET /v1/people?sort=talking|recent|alpha`, `GET/PATCH/DELETE /v1/people/{id}`,
`POST /v1/people/{id}/merge` (`{into}`; the person page calls it "Combine with..."),
`POST /v1/people/{id}/archive` (`{archived: true|false}`; archive by hand or restore; 400 for the "You" profile or a
non-boolean, 404 for an unknown person; answers the person),
`POST /v1/people/combine` (`{ids: [...], into}`: 400 for fewer than two different people, `into` not in `ids`, or the "You" profile
being combined into someone else; 404 for an unknown id), `POST /v1/people` (`{name, company?}`: a person with no voice yet; 400 for an
empty or already used name), `GET /v1/people/companies` (`{items: [...]}`, distinct, sorted), `GET /v1/people/lookup?names=a&names=b`
(`{items: {name: {person_id, display, via: name|alias}}}`; names matching nobody are left out),
`POST /v1/people/{id}/aliases` (`{wrong}`: "also heard as", the person needs a name) and `DELETE /v1/people/{id}/aliases?wrong=`, `POST /v1/people/appearances` (`{session_id, label, action}` with
`confirm`, `assign` or `unlink`), `POST /v1/people/appearances/intro` (`{session_id, label, action}` with `undo`, `use` or
`dismiss`: answers for a name the introduction job gave or suggested, see **Name from introductions** below; 400 when there is nothing to undo, use
or dismiss), `GET /v1/people/{id}/clips/{session_id}/{name}`, `DELETE /v1/people`. `GET /v1/people/{id}` also returns
`named_from` (the introductions that named this person and still hold: `{session_id, session_name, label, name, quote,
mode: named|merged, at}`) and `intro_suggestion` (`{session_id, session_name, label, name, company, quote}` while the
person has no name), `same_as` (up to 3 people a pending "Sounds like X?" links to this one, either way round:
`{person_id, display, named, is_self, meetings, talk_seconds, sample_url, direction: out|in, appearances: [{session_id,
label}]}`), and each row of `GET /v1/people` has `intro_name`. Pages: `/people` and `/people/{id}`. A person's page
starts with **Might be the same person** (from `same_as`: play a sample, **Combine**, which keeps the named person or
you, or **Not the same**, which answers each of those questions with `reject`) and **Manage** (Combine with...,
Archive, Delete profile), then Details, Also heard as, Voice samples, Meetings and What they said. The GPU helper's `diarization` lease asks for the extra embeddings and the mic
track; helpers need the updated pack, which the server prepares automatically.

Docker: `INSTALL_GPU=true` (build argument) adds the CUDA libraries; `MEETING_NOTES_DEVICE` and
`MEETING_NOTES_DIARIZATION_DEVICE` (`cpu` or `cuda`) pick the devices; `docker/docker-compose.gpu.yml` sets all
three and reserves the GPU.

## Desktop builds and releases

The Windows client is built locally with Nuitka into a self-contained folder and
zipped as `MeetingNotes-Windows.zip`; the server hands that zip to machines that
use its Install page (put it in `<data>/client/`, see the README). The exact
Nuitka command is in the README's Development section and in
`tools/build_windows.ps1`, which runs the whole build locally (`pwsh
tools/build_windows.ps1`: Nuitka, smoke test, zip). The repository has no GitHub
Actions workflows and publishes no GitHub releases: builds are done by hand and
released by copying the zips to the server.

The macOS app cannot be built on Windows. On a Mac (Apple silicon, Xcode Command
Line Tools, no sudo needed) run `tools/build_macos.sh`: it sets up a user-space
Python 3.13 venv with `uv`, compiles the app with Nuitka
(`--macos-create-app-bundle`), writes the Info.plist keys (microphone and screen
capture usage strings, bundle id `lan.meeting.notes`, minimum macOS 13), signs it
ad-hoc (or with a trusted local identity, see below),
runs `--smoke-test` on the binary and produces
`MeetingNotes-macOS.zip` next to `Meeting Notes.app`. Upload that zip to
`<data>/client/` on the server. Manual permission checks are in
[manual-testing.md](manual-testing.md).

**Stable signing identity (once per build Mac).** An ad-hoc signature is new on every
build, so macOS can drop the Microphone / Screen & System Audio Recording grants after a
self-update. Run `tools/macos_signing_setup.sh` once: it creates `$MN_SIGN_DIR` (default
`~/.meeting-notes-signing`, mode 700) with a dedicated keychain `signing.keychain-db`, its
random password in `keychain-password`, and a self-signed "Meeting Notes Local Signing"
code-signing identity (10 years), and prints its SHA-1. It does not touch the login
keychain or the keychain search list, and is safe to re-run. macOS only lets `codesign` use a
self-signed certificate once it is trusted for code signing, which needs the Mac owner's password
(`security add-trusted-cert -r trustRoot -p codeSign <cert.pem>`, a deliberate manual step that is not
done today). Until then `tools/build_macos.sh` signs ad-hoc, and the client's update bar on macOS warns
that permissions may be asked again and links to the manual install. Once trusted, the build
unlocks that keychain and signs with the identity automatically. The first update that
switches an installed Mac from the ad-hoc build to this identity asks for the permissions
one last time. **Never delete the signing directory**: it lives outside
`~/meeting-notes-build` (which is deleted after each build); a new identity would mean
another re-grant. The macOS self-update logs to `~/.meeting-notes/logs/update.log`
(also included in the Logs bundle), as does the Windows installer; the in-app update
runs `/install/update/mac.sh`, rendered for the address the Mac used.

The client's bundled fonts (Barlow and Barlow Condensed, SIL OFL, in
`meeting_notes/client/ui/fonts/`) are package data. The Nuitka command therefore
passes `--include-package-data=meeting_notes` next to
`--include-package=meeting_notes`; keep both flags in any local build, or the
packaged app silently falls back to the system font.

## Recording other people

Recording a conversation without telling the other participants is illegal in
many places, including every two-party-consent jurisdiction. Tell people they
are being recorded. This tool captures only your own machine's audio and does
nothing to hide itself.

Voice profiles (off by default) store a voiceprint of each speaker, which is biometric data. It stays on your
server, never goes into exports, Notion or agent output, and you can delete one person's profile or all of them at
once. Check the consent and biometric-data rules where you and the other people are before turning it on.

## License

MIT. See [LICENSE](LICENSE).
