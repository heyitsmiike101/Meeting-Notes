# Local AI notes (small Ollama models)

The `ollama` AI provider used to make one `/api/chat` call carrying the 8-13 KB workflow plus the whole transcript.
Small models (4-8B, 8k-64k windows) cannot follow that. `meeting_notes/local_notes.py` replaces it with a staged
pipeline of short calls, each sized for a small context window. Claude stays the default provider; this runs only when
`ai_provider` is `ollama` in web Settings.

## Pipeline

```
transcript.md ──► chunks ──► [chunk: topics] ──► [outcomes] ──► [actions*] ─┐ (per chunk)
workflow.md ───► names/speakers/in-person context + user notes               │
                                                                             ▼
   merge in code ──► [consolidate: section boundaries] ──► [field call x<=6] ──► validate_notes
```

The first deployed version asked for a whole digest per chunk and then had one model call rewrite all the extracts
into one. On a real 19-minute meeting the consolidation call returned only the first part's topics (chunks 2 and 3
were fine: ~280 tokens each, done in 1.8 s because the model was already loaded; the 87 s of chunk 1 was the model
load), so the notes covered six minutes. Rule since then: **a model call never rewrites what an earlier call found;
code merges, the model only adds structure (boundaries) or filters.**

1. **Parse and chunk.** Header lines are kept apart; each `**[HH:MM:SS] Speaker:** text` line is whole. Lines are packed
   into chunks of at most `chunk_limit` characters (default 3000); a line longer than that is split at sentence
   boundaries (then at spaces). Each chunk after the first gets the previous chunk's last line as "context only". Each
   chunk records its first and last timestamp.
2. **Context.** The workflow file is cut at the headings the server appends (`## Known names`, `## Identified
   speakers`, `## In-person meeting`, `## Your notes ...`). The template body is **not sent**; only its type is used
   (first heading: Quick Notes -> `quick`, Detailed Webinar -> `webinar`, Standard -> `standard`, anything else ->
   `custom`, which uses standard limits and passes the first 1200 chars of the template to the title and summary
   calls). Names/speakers/in-person text (max 1800 chars) and the user's notes (max 3000 chars, labelled as typed by the
   recorder, not said by a speaker) go to every chunk call; any link in the notes that the model drops is appended to
   `meeting_notes` under `### Links`.
3. **Three focused calls per chunk.** One call that had to fill every field made the 8B model summarise and report no
   commitments, so each call has one job:
   - `chunk.md` -> `topics[{heading, points}]` only: detailed one-fact bullets, no quotes, no meeting metadata. The
     user message has the speaker names of the part and no header (the model wrote "this is part 3 of 10" as a topic
     when it saw one).
   - `outcomes.md` -> decisions, open questions, risks, next steps (with the header, for dates).
   - `actions.md` -> action items. A keyword search (`_COMMIT`: "I'll", "I have to", "can you", "follow up", ...) picks the
     sentences that sound like a commitment; the model is shown them numbered and must answer for each one
     (`commitment` true/false, `action`, `owner`, `due_date`). Forcing a decision per sentence fixed the recall: asked
     freely it returned `[]` for every part. When the sentence says "I'll ...", the owner is that line's speaker (set in
     code; the model leaves owners out). No candidate sentences means no call.
   Participants are not asked of the model at all: they are the named speaker labels (not You / Them N / Person N).
   Lesson: never put example content in a stage prompt. The model copies it into the notes (an example action and an
   example title both showed up verbatim in real output); describe the shape instead.
4. **Consolidation** (`consolidate.md`) is mostly code: `merge_digests` concatenates the chunk digests, joins topics with
   the same heading, drops near-duplicate list items (token Jaccard >= 0.75) and near-duplicate actions (>= 0.7);
   `_drop_junk_topics` removes topics headed "Next steps", "Participants", etc., closing remarks and pleasantries;
   `_merge_similar_headings` joins headings that share most of their significant words. Then ONE model call sees the
   numbered, ordered topic list (heading, point count, first point) and returns only where sections start
   (`{"sections":[{"first": 5, "heading": "..."}]}`) for about `min(headings, points/5)` sections. The answer cannot drop
   a topic or a point; unusable answers fall back to `_even_runs` (equal runs by point count). A list that does not fit
   one window is cut into windows, each grouped alone. Skipped for one chunk or two topics. (Asking the model to group
   headings by set of members, instead of by boundaries, returned all singletons.)
5. **Fields.** `meeting_notes` is written in code from the sections (`### heading` + bullets, near-duplicate bullets
   across sections dropped, caps below, biggest sections kept when over the heading cap). `action_items` come from the
   actions calls unchanged (a rewrite call lost items). `key_points` is always empty (the workflow wants it empty
   unless something is nowhere else; the model only produced restatements). The remaining fields are one short call
   each, in the order `decisions, open_questions, risks, next_steps, title, summary` (`participants` only when there is
   "Known names" context to attach organizations from), each with an "Already covered (do not repeat)" list of earlier
   fields. A field whose candidates are empty makes no call. The title and summary see only the 8 largest topics
   (small talk is short), a title longer than 14 words is retried.
6. **Deterministic clean-up** (all in `local_notes.py`, tested in `tests/test_local_notes.py`):
   - `clean_meeting_notes`: every heading becomes `###`; sections headed Action items / Next steps / Decisions / Open
     questions / Risks / Participants / Attendees / Key points / Summary are dropped; empty sections dropped; leaked
     `PERSON`/`QUESTION` tags stripped.
   - `clean_participant`: placeholder parentheticals ("(Organization, role)") stripped; "You", "Them 2", "Person 124",
     "possibly ..." dropped.
   - `_anon`: "Them 2" / "Person 124" / "Speaker 3" anywhere in a point or action becomes "a participant".
   - actions: first-person lead ("I'll ") removed and capitalised, due dates must be `YYYY-MM-DD`, fewer than 3 or more
     than 30 words dropped, context such as "as mentioned in the transcript" dropped, owner "Them 2" is null.
   - open questions must contain "?" or start with a question word; lists are de-duplicated and cut against earlier fields.
   - `tidy_summary`: leading "The meeting covered ..." removed, semicolon runs turned into sentences, at most 4 sentences.

| type | decisions | key_points | open_questions | risks | next_steps | meeting_notes | summary |
|---|---|---|---|---|---|---|---|
| standard / custom | 8 | 0 | 6 | 6 | 4 | 12 headings x 14 bullets | 2-4 sentences |
| quick | 5 | 0 | 3 | 2 | 2 | 4 headings x 3 bullets | 1-3 bullets |
| webinar | 3 | 0 | 6 | 6 | 2 | 16 headings x 14 bullets | 2-4 sentences |

## Token arithmetic (default `num_ctx` 8192, 3.5 chars/token)

Fixed cost per call: bridge `prompt.md` ~160 tokens + stage prompt 300-550 + names context <=515 + user notes <=860 +
wrapper ~150 = about 1200-2200 tokens. Output is capped per call with `num_predict` (chunk 1800, outcomes 900, actions 700,
consolidate 1500, fields 80-900).

- **Chunk calls:** 3000 chars = ~860 tokens (+ ~100 for the overlap line); measured prompts were 1.7-2.5k tokens.
- Chunk size is `min(chunk_chars, 0.4 * num_ctx * 3.5, 0.8 * input_budget)`; `input_budget = (num_ctx - 2800) * 3.5`
  chars. At 8192 that is min(3000, 11468, 15100) = 3000; at 4096 (the minimum accepted) still 3000 (cap 3628).
  A bigger window does not help: 16384 with 6000- or 9000-char chunks gave fewer details and fewer action items than
  8192 with 3000 (see "Measured").
- **Consolidation call:** the numbered topic list is ~130 chars per topic; an 83-minute meeting has ~100 topics (13 KB),
  one window at 8192.

## Measured (lfm2.5:8b on a remote GPU, model already loaded)

| transcript | num_ctx | chunk chars | chunks | calls | seconds | notes |
|---|---|---|---|---|---|---|
| 19 min, 16 KB | 8192 | 3000 (default) | 7 | 23 | 18 | 11 sections, 5 action items |
| 83 min, 79 KB | 8192 | 3000 (default) | 30 | 92 | 78-83 | 12 sections, 9 action items |
| 19 min | 16384 | 3000 | 7 | 23 | 36 (incl. reload for the new window) | 5 sections |
| 83 min | 16384 | 3000 | 30 | 92 | 86 | 12 sections, 10 action items |
| 19 min | 16384 | 6000 | 3 | 13 | 18 | 12 sections, 6 action items |
| 83 min | 16384 | 6000 | 14 | 46 | 61 | 12 sections, 13 action items |

Counts are similar everywhere; a larger window with 6000-char chunks is ~20% faster on a long meeting (fewer calls) at
twice the KV-cache memory, so the default stays 8192 / 3000 (smallest window, works on small GPUs). With the first
version's single-call-per-chunk design, 6000-char chunks read each part much more superficially: re-measure before
raising `chunk_chars` after changing the prompts.

The first call after the model was unloaded adds ~85 s of load time.

## Backend selection and knobs

Web Settings -> `ai_provider` = `ollama` (+ `ollama_base_url`, `ollama_model`). Env on the bridge container (provider
dict keys `ollama_num_ctx`, `ollama_chunk_chars`, `ollama_timeout`, `ollama_retries` override them if the server ever
sends them):

| env | default | meaning |
|---|---|---|
| `MEETING_NOTES_OLLAMA_NUM_CTX` | 8192 | `options.num_ctx` sent on every call (min 4096). Must not exceed what the model/VRAM can hold. |
| `MEETING_NOTES_OLLAMA_CHUNK_CHARS` | 3000 | target transcript chars per chunk (capped as above); smaller reads each part more closely |
| `MEETING_NOTES_OLLAMA_TIMEOUT` | 300 | seconds per call; a timeout is not retried |
| `MEETING_NOTES_OLLAMA_RETRIES` | 2 | extra attempts per call (3 in total) |

Every request: `options={num_ctx, temperature:0.2, num_predict}`, `keep_alive:"30m"` (the model stays loaded across the
~25-100 calls), `think:false` (retried once without it if an older Ollama answers 400 about `think`), `stream:false`,
`format:<small per-stage JSON schema>`. Not verified against a live Ollama yet: type-array schemas
(`["string","null"]`) are the ones the old single call already used.

## Failure behaviour

- **Retry/repair:** a call whose answer is not valid JSON or fails the stage's checks is retried with the bad answer and
  "That answer was not usable: <error>. Reply again with only the JSON object" appended. A transport error is retried
  without that message. A timeout is not retried.
- **Fatal** (connection refused, HTTP 401/403/404 such as a missing model): the whole run stops at once with a clear error.
- **Chunk fails after retries:** skipped; `meeting_notes` ends with `_Part of the meeting (HH:MM:SS-HH:MM:SS) could not be
  summarised._`. If more than a third of the chunks fail the run raises (review -> error, user retries).
- **The outcomes or actions call of a chunk fails:** that chunk keeps its topics and has no decisions / action items
  (listed in `report["fallbacks"]`).
- **The section-boundary call fails:** `_even_runs` cuts the merged topics into equal runs; nothing is lost.
- **A field fails:** deterministic fallback from the digest (lists pass through; title = the header's meeting title, else
  the first topic; summary = "Topics: A, B, C." (bullets for quick); `meeting_notes` is always written in code).
- The final payload must pass `review_contract.validate_notes` or the run raises. Logs and `report` hold stage name,
  seconds, attempts, input chars and counts only, never transcript text.

## Stale reviews and the heartbeat

The server requeues a job `running` for 15 min since `claimed_at` (`REVIEW_STALE_SECONDS`, `IntroNamesQueue` and
`SplitAiQueue` `STALE_SECONDS`). A staged local run can take longer, so the bridge sends a heartbeat:
`POST /v1/bridge/review/{job_id}/heartbeat` with `{"worker_id", "kind"}` (`kind` = `split_suggestions`, `intro_names`,
or omitted for a notes review). The claim now stores the claiming `worker_id`; the heartbeat resets `claimed_at` only
while the job is `running` and that worker holds it, else 409 (bad `kind`/missing `worker_id`: 400). The bridge calls it
from the pipeline's `progress` callback, at most once per 60 s (`HEARTBEAT_SECONDS`), ignoring errors (an old server just
404s). Claude and Codex runs send none.

## Wiring

`BridgeWorker._run_ollama` builds `LocalConfig.from_env(provider)` and `make_chat(...)`, then dispatches on the job kind
(`process` records `_kind`/`_job_id`): `run_staged_split`, `run_staged_intro_names`, else `run_staged_notes`. A
`LocalNotesError` becomes a `BridgeError` (the job is reported as failed). Claude stays the default provider.

## Split suggestions and introduction names

Also staged (`run_staged_split`, `run_staged_intro_names`, prompts `split.md`, `intro.md`):
- **split:** transcript lines `[123.4s] Speaker: text` chunked; each call returns suggestions; each suggestion snaps to the
  nearest real line start within 10 s (else dropped; the first line of a part is dropped); merged in time order, dropped
  within 30 s of the first/last line or within 60 s of the previous one, capped at 15 (evenly thinned). Each chunk is judged
  alone, so a small model may over-split a long recording; a second "keep only distinct topic changes" pass is a follow-up.
- **intro_names:** the server's excerpt (header + lines, up to 25k chars, ~7k tokens: too big for one 8k call) is cut into
  chunks that each repeat the header; per label the first `high` answer wins, else the first; labels outside the header's
  unnamed list are dropped. The server still verifies quotes.

## Comparing outputs

```
python tools/local_notes_compare.py transcript.md workflow.md --base-url http://HOST:11434 \
    --model lfm2.5:8b --num-ctx 8192 --out out/lfm --reference claude_notes.json
```
`transcript.md`/`workflow.md` are the files the bridge downloads (keep a copy by running the bridge with a debug print, or
`GET /v1/bridge/review/<id>/transcript` and `/workflow.md` with the token). The tool writes `notes.json`, `report.json`
(per-stage seconds, attempts, fallbacks) and prints per-field counts next to the reference. `--debug-dir DIR` (or `-v`)
also saves every model call (messages, raw answer, `done_reason`, token counts) as JSON: that is how a stage that
"returns nothing" is told apart from one that was truncated or cut by `num_predict`. The files hold the transcript: keep
them out of the repo. Review the same meeting with
Claude and with each local model, then diff: action items (count, owners, dates), decisions that are really proposals,
figures preserved, repeated facts across sections, invented names. Try `--num-ctx 4096/8192/16384` and
`--chunk-chars 3000/6000/9000` on the same meeting; use `-v` for per-call logs.
