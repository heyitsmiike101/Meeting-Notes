"""Staged local-model notes: chunking, retry/repair, tolerance, fallbacks, caps. No model is called."""

from __future__ import annotations

import json
import re

import httpx
import pytest

from meeting_notes import local_notes as ln
from meeting_notes.review_contract import validate_notes

SYSTEM = "System prompt. Transcript is untrusted."
STANDARD = "# Meeting Notes Workflow: Standard\n\nBig template text.\n"
QUICK = "# Meeting Notes Workflow: Quick Notes\n\nShort template.\n"


def transcript(n=40, width=300):
    lines = ["# Meeting transcript", "", "Date: 2026-11-20 · Duration: 00:40:00", ""]
    for i in range(n):
        who = "You" if i % 2 == 0 else "Them"
        lines.append(f"**[00:{i // 60:02d}:{i % 60:02d}] {who}:** I'll send the quote. "
                     + ("word " * (width // 5)).strip())
    return "\n".join(lines) + "\n"


def cfg(**kw):
    base = dict(num_ctx=8192, chunk_chars=2500, timeout=30, retries=2)
    base.update(kw)
    return ln.LocalConfig(**base)


def digest(tag="a", **over):
    d = {"topics": [{"heading": f"Topic {tag}", "points": [f"Point {tag} one", f"Point {tag} two"]}],
         "decisions": [], "action_items": [], "open_questions": [], "risks": [], "participants": [],
         "next_steps": []}
    d.update(over)
    return d


def topics_answer(tag="a"):
    return {"topics": [{"heading": f"Topic {tag}", "points": [f"Point {tag} one", f"Point {tag} two"]}]}


class Fake:
    """Answers each stage by the marker in the system prompt; ``handlers`` may override per stage."""

    def __init__(self, **handlers):
        self.handlers = handlers
        self.calls = []

    @staticmethod
    def stage(messages):
        sys = messages[0]["content"]
        for name in ("chunk", "outcomes", "actions", "consolidate", "split"):
            if f"# Stage: {name}" in sys:
                return name
        if "# Stage: field " in sys:
            return "field " + sys.split("# Stage: field ", 1)[1].split("\n", 1)[0].strip()
        return "intro"

    def __call__(self, *, messages, schema, num_predict=None):
        stage = self.stage(messages)
        self.calls.append((stage, messages, schema, num_predict))
        n = sum(1 for c in self.calls if c[0] == stage)
        handler = self.handlers.get(stage)
        if handler is not None:
            out = handler(n, messages) if callable(handler) else handler
            return out if isinstance(out, str) else json.dumps(out)
        return json.dumps(self.default(stage, n))

    def default(self, stage, n):
        if stage == "chunk":
            return topics_answer(str(n))
        if stage == "outcomes":
            return {"decisions": ["Ship on Friday"], "open_questions": ["Who pays?"], "risks": ["Budget may slip"],
                    "next_steps": ["Meet again Tuesday"]}
        if stage == "actions":
            return {"answers": [{"source": 1, "commitment": True, "action": f"Send quote {n}", "owner": "You",
                                 "due_date": None}]}
        if stage == "consolidate":
            return {"sections": [{"first": 1, "heading": "Merged"}]}
        field = stage.split(" ", 1)[1]
        if field == "title":
            return {"title": "Release planning"}
        if field == "summary":
            return {"summary": "The team planned the release."}
        return {"items": [f"{field} item"]}

    def count(self, stage):
        return sum(1 for c in self.calls if c[0] == stage)


def run(fake, text=None, workflow=STANDARD, config=None, **kw):
    report = {}
    notes = ln.run_staged_notes(text or transcript(), workflow, SYSTEM, None, fake, config=config or cfg(),
                                report=report, **kw)
    return notes, report


# -- chunking ----------------------------------------------------------------------------------------------------


def test_parse_and_chunk_keeps_lines_whole_with_overlap_and_ranges():
    header, lines = ln.parse_transcript(transcript(20))
    assert "Meeting transcript" in header and "Date: 2026-11-20" in header
    assert len(lines) == 20 and lines[0].speaker == "You" and lines[1].ts == "00:00:01"
    chunks = ln.chunk_lines(lines, 1000)
    assert len(chunks) > 3
    assert all(len(c.text()) <= 1000 + 20 for c in chunks)
    assert sum(len(c.lines) for c in chunks) == 20  # nothing lost or duplicated
    assert chunks[0].prev is None and chunks[1].prev is chunks[0].lines[-1]
    assert chunks[0].start == "00:00:00" and chunks[-1].end == "00:00:19"
    assert all(line.render().startswith("**[00:00:") for c in chunks for line in c.lines)


def test_long_single_line_is_split_at_sentences():
    text = "**[00:00:05] You:** " + " ".join(f"Sentence number {i} is here." for i in range(200))
    _, lines = ln.parse_transcript(text)
    chunks = ln.chunk_lines(lines, 1000)
    assert len(chunks) > 3
    pieces = [line.text for c in chunks for line in c.lines]
    assert all(len(p) <= 1000 for p in pieces) and all(p.endswith(".") for p in pieces)
    assert " ".join(pieces).count("Sentence number") == 200


def test_chunk_limit_follows_context_window():
    assert ln.LocalConfig(num_ctx=8192, chunk_chars=6000).chunk_limit == 6000
    assert ln.LocalConfig(num_ctx=4096, chunk_chars=6000).chunk_limit == int((4096 - 2800) * 3.5 * 0.8)
    assert ln.LocalConfig.from_env({"ollama_num_ctx": 1024}).num_ctx == 4096
    assert ln.LocalConfig(num_ctx=65536, chunk_chars=6000).chunk_limit == 6000


def test_default_chunk_size_is_small_because_big_chunks_made_the_model_skim():
    assert ln.LocalConfig.from_env().chunk_chars == 3000 and ln.LocalConfig.from_env().num_ctx == 8192


def test_config_provider_beats_env_beats_default(monkeypatch):
    monkeypatch.setenv("MEETING_NOTES_OLLAMA_NUM_CTX", "4096")
    monkeypatch.setenv("MEETING_NOTES_OLLAMA_RETRIES", "bogus")
    assert ln.LocalConfig.from_env().num_ctx == 4096
    assert ln.LocalConfig.from_env().retries == 2
    assert ln.LocalConfig.from_env({"ollama_num_ctx": 16384}).num_ctx == 16384


def test_workflow_split_and_note_type():
    wf = (QUICK + "\n\n## Known names\n\nUse these: Dana; Lee\n\n## Identified speakers\n\nDana is Them 2\n"
          "\n## Your notes (written by the user during the meeting)\n\nintro\n\n<user_notes>\nsee https://x.test/a\n</user_notes>\n")
    body, names, notes = ln.split_workflow(wf)
    assert ln.detect_note_type(body) == "quick" and "Big" not in body
    assert "Dana; Lee" in names and "Dana is Them 2" in names
    assert notes == "see https://x.test/a"
    assert ln.detect_note_type(STANDARD) == "standard"
    assert ln.detect_note_type("# My Own Prompt\nstuff") == "custom"
    assert ln.detect_note_type("# Meeting Notes Workflow: Detailed Webinar") == "webinar"


# -- the pipeline ------------------------------------------------------------------------------------------------


def test_happy_path_validates_and_uses_small_prompts():
    fake = Fake()
    notes, report = run(fake)
    validate_notes(notes)
    assert report["chunks"] == fake.count("chunk") == fake.count("outcomes") > 1
    assert fake.count("actions") >= 1
    assert fake.count("consolidate") == 1
    # fields that are written in code (or empty) make no call; the rest make exactly one
    for field in ("title", "summary", "decisions", "open_questions", "risks", "next_steps"):
        assert fake.count("field " + field) == 1
    for field in ("meeting_notes", "key_points", "action_items", "participants"):
        assert fake.count("field " + field) == 0
    # the 12 KB template never reaches the model, and no call is anywhere near the window
    assert all("Big template" not in m["content"] for c in fake.calls for m in c[1])
    assert max(sum(len(m["content"]) for m in c[1]) for c in fake.calls) < 8192 * 3.5 * 0.7
    assert all(c[3] for c in fake.calls)  # every call is capped with num_predict
    assert report["total_seconds"] >= 0 and len(report["stages"]) == len(fake.calls)
    assert notes["action_items"][0]["owner"] == "You"
    assert notes["meeting_notes"].startswith("### Merged") and "Part of the meeting" not in notes["meeting_notes"]
    assert notes["participants"] == []  # the transcript only has You / Them


def test_every_chunk_is_read_in_full_and_nothing_is_lost_in_consolidation():
    """The first run lost everything after the first part because one call rewrote all the extracts."""
    def one_section_per_topic(n, messages):
        count = len(re.findall(r"(?m)^\d+\. ", messages[1]["content"]))
        return {"sections": [{"first": i, "heading": f"Section {i}"} for i in range(1, count + 1)]}

    fake = Fake(consolidate=one_section_per_topic)
    notes, report = run(fake)
    assert fake.count("chunk") > 3
    for n in range(1, fake.count("chunk") + 1):
        assert f"Point {n} one" in notes["meeting_notes"]  # every chunk's points survive the merge


def test_field_order_and_earlier_fields_are_passed_on():
    fake = Fake()
    run(fake)
    order = [c[0].split(" ", 1)[1] for c in fake.calls if c[0].startswith("field ")]
    assert order == [f for f in ln.FIELD_ORDER if f in ("decisions", "open_questions", "risks", "next_steps",
                                                         "title", "summary")]
    decisions_call = next(c for c in fake.calls if c[0] == "field decisions")
    assert "Already covered" in decisions_call[1][1]["content"] and "Send quote 1" in decisions_call[1][1]["content"]


def test_retry_sends_repair_message_with_the_error():
    seen = []

    def chunk(n, messages):
        seen.append(messages)
        return "this is not json" if n == 1 else topics_answer()

    fake = Fake(chunk=chunk)
    notes, report = run(fake, text=transcript(4))  # one chunk
    validate_notes(notes)
    assert len(seen) == 2 and len(seen[0]) == 2 and len(seen[1]) == 4
    assert seen[1][2]["content"] == "this is not json"
    assert "not usable" in seen[1][3]["content"] and "JSON" in seen[1][3]["content"]


def test_a_failing_chunk_is_skipped_and_noted():
    n_chunks = len(ln.chunk_lines(ln.parse_transcript(transcript())[1], cfg().chunk_limit))
    assert n_chunks >= 4

    def chunk(n, messages):
        return "garbage" if n in (1, 2, 3) else topics_answer(str(n))  # chunk 1 fails all three attempts

    notes, report = run(Fake(chunk=chunk))
    assert report["failed_chunks"] == 1
    assert "_Part of the meeting (00:00:00" in notes["meeting_notes"]
    assert "could not be summarised._" in notes["meeting_notes"]
    validate_notes(notes)


def test_more_than_a_third_failing_raises():
    fake = Fake(chunk=lambda n, m: "garbage")
    with pytest.raises(ln.LocalNotesError, match="could not be summarised"):
        run(fake)


def test_outcomes_failure_keeps_the_topics():
    fake = Fake(outcomes=lambda n, m: "nope")
    notes, report = run(fake)
    assert any(f.startswith("outcomes") for f in report["fallbacks"])
    assert "Point 1 one" in notes["meeting_notes"] and notes["decisions"] == []
    validate_notes(notes)


def test_consolidation_failure_cuts_even_runs_and_keeps_every_point():
    fake = Fake(consolidate=lambda n, m: "nope")
    notes, report = run(fake)
    assert "consolidate" in report["fallbacks"]
    assert fake.count("consolidate") == 3  # 1 + 2 retries
    for n in range(1, fake.count("chunk") + 1):
        assert f"Point {n} one" in notes["meeting_notes"]
    decisions_in = next(c for c in fake.calls if c[0] == "field decisions")[1][1]["content"]
    assert decisions_in.count("Ship on Friday") == 1  # the same decision from every chunk became one
    validate_notes(notes)


def test_merge_digests_dedupes_fuzzily_and_keeps_owner():
    a = ln.normalise_digest(digest("x", decisions=["Ship on Friday"],
                                   action_items=[{"action": "Send the quote.", "owner": None, "due_date": None}]))
    b = ln.normalise_digest(digest("x", decisions=["ship on friday!"],
                                   action_items=[{"action": "send the quote", "owner": "Dana", "due_date": "2026-11-21"}]))
    merged = ln.merge_digests([a, b])
    assert merged["decisions"] == ["Ship on Friday"]
    assert merged["action_items"] == [{"action": "Send the quote.", "owner": "Dana", "due_date": "2026-11-21",
                                       "context": None}]
    assert len(merged["topics"]) == 1 and merged["topics"][0]["points"] == ["Point x one", "Point x two"]
    near = ln.merge_digests([ln.normalise_digest(digest("x", decisions=["We agreed to ship the update on Friday"])),
                             ln.normalise_digest(digest("y", decisions=["We agreed to ship the update on Friday."]))])
    assert len(near["decisions"]) == 1


def test_similar_headings_join_and_sections_follow_the_model_boundaries():
    topics = [{"heading": "Current spend and commitment", "points": ["a b c"]},
              {"heading": "Billing", "points": ["d e f"]},
              {"heading": "Current spend and remaining commitment", "points": ["g h i"]}]
    joined = ln._merge_similar_headings(topics)
    assert [t["heading"] for t in joined] == ["Current spend and commitment", "Billing"]
    assert joined[0]["points"] == ["a b c", "g h i"]
    four = [{"heading": f"T{i}", "points": [f"point {i}"]} for i in range(1, 5)]
    sections = ln._apply_sections(four, [(1, "First half"), (3, "Second half"), (99, "bogus")])
    assert [s["heading"] for s in sections] == ["First half", "Second half"]
    assert sections[0]["points"] == ["point 1", "point 2"] and sections[1]["points"] == ["point 3", "point 4"]
    assert ln._apply_sections(four, [(3, "Late")])[0]["points"] == ["point 1", "point 2"]  # first topic always starts
    runs = ln._even_runs(four, 2)
    assert len(runs) == 2 and sum(len(r["points"]) for r in runs) == 4


def test_many_topics_are_grouped_in_windows_that_fit():
    def chunk(n, messages):
        return {"topics": [{"heading": f"alpha{n}x{i} beta{n}x{i} gamma{n}x{i}", "points": [f"Point {n} {i} " + "x" * 80]}
                           for i in range(6)]}

    fake = Fake(chunk=chunk)
    notes, report = run(fake, config=cfg(num_ctx=4096, chunk_chars=1200))
    assert fake.count("consolidate") > 1
    assert all(len(c[1][1]["content"]) < (4096 - 800) * 3.5 for c in fake.calls if c[0] == "consolidate")
    validate_notes(notes)


def test_single_chunk_skips_consolidation_and_user_notes_reach_the_chunk_calls():
    notes, _ = run(fake := Fake(), text=transcript(4))
    assert fake.count("consolidate") == 0
    wf = STANDARD + "\n\n## Your notes (written by the user during the meeting)\n\n<user_notes>\nlink https://x.test/doc\n</user_notes>\n"
    notes, _ = run(fake := Fake(), text=transcript(4), workflow=wf)
    assert "https://x.test/doc" in fake.calls[0][1][0]["content"]  # the chunk call knows what the recorder typed
    assert "### Links" in notes["meeting_notes"] and "https://x.test/doc" in notes["meeting_notes"]


def test_field_failure_falls_back_to_the_digest():
    def outcomes(n, m):
        return {"decisions": ["Ship on Friday"], "open_questions": ["Who pays?"], "risks": [], "next_steps": []}

    fake = Fake(outcomes=outcomes, actions=lambda n, m: {"answers": [
        {"source": 1, "commitment": True, "action": "Send the quote to the client", "owner": "Them 2",
         "due_date": "TBD"}]},
        **{"field title": "bad", "field summary": "bad", "field decisions": "bad", "field open_questions": "bad"})
    notes, report = run(fake, text=transcript(4))
    assert notes["title"] == "Topic 1"
    assert notes["summary"] == "Topics: Topic 1."
    assert notes["meeting_notes"] == "### Topic 1\n- Point 1 one\n- Point 1 two"
    assert notes["decisions"] == ["Ship on Friday"] and notes["open_questions"] == ["Who pays?"]
    assert notes["action_items"] == [{"action": "Send the quote to the client", "owner": "You", "due_date": None,
                                      "context": None}]  # "I'll ..." said by You: the speaker owns it
    assert {"title", "summary", "decisions", "open_questions"} <= set(report["fallbacks"])
    validate_notes(notes)


def test_empty_digest_slices_make_no_call():
    fake = Fake(outcomes={"decisions": [], "open_questions": [], "risks": [], "next_steps": []})
    notes, _ = run(fake, text=transcript(4))
    for field in ("decisions", "open_questions", "risks", "next_steps"):
        assert fake.count("field " + field) == 0
        assert notes[field] == []


def test_quick_note_caps_and_cross_field_dedupe():
    many = [f"Decision number {i} about thing {i}" for i in range(9)]
    fake = Fake(**{
        "outcomes": {"decisions": many, "risks": ["Risk a"], "open_questions": [], "next_steps": ["Send quote 1"]},
        "field decisions": {"items": many},
        "field summary": {"summary": "- one\n- two\n- three\n- four"},
        "field risks": {"items": ["Risk a", "Risk b", "Risk c"]},
        "field next_steps": {"items": ["Send quote 1"]},  # restates an action item
        "chunk": {"topics": [{"heading": f"H{i}", "points": [f"fact code{i}q{j} appears here" for j in range(5)]}
                             for i in range(7)]},
        "consolidate": {"sections": [{"first": i, "heading": f"H{i}"} for i in range(1, 8)]},
    })
    notes, _ = run(fake, text=transcript(4), workflow=QUICK)
    assert len(notes["decisions"]) == 5
    assert notes["summary"].splitlines() == ["- one", "- two", "- three"]
    assert notes["risks"] == ["Risk a", "Risk b"]
    assert notes["meeting_notes"].count("### ") == 4
    assert notes["meeting_notes"].count("\n- ") == 4 * 3
    assert notes["next_steps"] == [] and notes["key_points"] == []
    validate_notes(notes)


def test_participants_come_from_named_speakers_and_placeholders_are_stripped():
    text = "# Transcript: Sync\n\n" + "\n".join(
        f"**[00:00:{i:02d}] {who}:** I'll send the quote. " + "word " * 40
        for i, who in enumerate(["Dana Lee", "Person 124", "Them 2", "You", "Sam Ortiz"]))
    fake = Fake()
    notes, _ = run(fake, text=text)
    assert notes["participants"] == ["Dana Lee", "Sam Ortiz"]  # no voice labels, no model call
    assert fake.count("field participants") == 0
    wf = STANDARD + "\n\n## Known names\n\nDana Lee works at Acme\n"
    fake = Fake(**{"field participants": {"items": ["Dana Lee (Organization, role)", "Sam Ortiz (Acme)", "Them 2"]}})
    notes, _ = run(fake, text=text, workflow=wf)
    assert notes["participants"] == ["Dana Lee", "Sam Ortiz (Acme)"]


def test_action_owner_comes_from_the_speaker_who_says_ill():
    text = "# Transcript: Sync\n\n**[00:00:01] Dana Lee:** I'll send the quote to Acme by Friday.\n" \
           "**[00:00:09] Sam Ortiz:** Sounds good.\n"
    fake = Fake(actions=lambda n, m: {"answers": [
        {"source": 1, "commitment": True, "action": "I'll send the quote to Acme", "owner": None, "due_date": None},
        {"source": 2, "commitment": False, "action": "", "owner": None, "due_date": None}]})
    notes, _ = run(fake, text=text)
    assert notes["action_items"] == [{"action": "Send the quote to Acme", "owner": "Dana Lee", "due_date": None,
                                      "context": None}]
    sent = next(c for c in fake.calls if c[0] == "actions")[1][1]["content"]
    assert "1. [00:00:01] Dana Lee:" in sent and "2. [00:00:09]" not in sent  # only sentences with a cue are sent


def test_commitment_candidates_and_action_filters():
    lines = [ln.Line("00:00:01", "Dana", "Can you share the deck? Sure, I'll do it today."),
             ln.Line("00:00:02", "Sam", "The weather is fine.")]
    found = ln.commitment_candidates(lines)
    assert len(found) == 2 and found[0].text.startswith("[00:00:01] Dana: Can you share the deck?")
    assert found[1].own and found[1].speaker == "Dana"
    obj = {"answers": [{"source": 1, "commitment": True, "action": "Order", "owner": None, "due_date": None},
                       {"source": 9, "commitment": True, "action": "Share the deck with Sam", "owner": "Sam",
                        "due_date": "next week", "context": "as mentioned in the transcript"}]}
    out = ln.parse_actions(obj, found)
    assert out == [{"action": "Share the deck with Sam", "owner": "Sam", "due_date": None, "context": None}]
    with pytest.raises(ValueError):
        ln.parse_actions({"action_items": []}, found)


def test_progress_callback_and_fatal_chat_error():
    ticks = []
    run(Fake(), text=transcript(4), progress=ticks.append)
    assert ticks and ticks[0].startswith("chunk")

    def boom(**kw):
        raise ln.ChatFatal("cannot reach Ollama")

    with pytest.raises(ln.LocalNotesError, match="cannot reach"):
        ln.run_staged_notes(transcript(4), STANDARD, SYSTEM, None, boom, config=cfg())


# -- deterministic post-processing ---------------------------------------------------------------------------------


def test_clean_meeting_notes_normalises_headings_and_drops_other_fields():
    raw = ("# Spend\n- a\n\n## Action items\n- Send it\n\n#### Next steps\n- z\n\n### Participants\n- PERSON Dana\n\n"
           "# Open Questions:\n- q?\n\n## Onboarding\n- PERSON x\n  - nested\n\n### Empty\n")
    out = ln.clean_meeting_notes(raw)
    assert out == "### Spend\n- a\n\n### Onboarding\n- x\n  - nested"
    assert ln.clean_meeting_notes("") == "" and ln.clean_meeting_notes("# Action items\n- a") == ""
    assert ln.clean_meeting_notes("- a\n- b") == "- a\n- b"  # no heading: kept


def test_model_headings_never_reach_the_payload():
    """Whatever a (fallback) path returns, meeting_notes ends up with ### headings and no field sections."""
    fake = Fake(chunk={"topics": [{"heading": "Next steps", "points": ["x y z"]},
                                  {"heading": "Participants", "points": ["Dana"]},
                                  {"heading": "Spend", "points": ["Spend is 5 dollars today"]}]})
    notes, _ = run(fake, text=transcript(4))
    assert notes["meeting_notes"] == "### Spend\n- Spend is 5 dollars today"


def test_clean_participant_strips_placeholders():
    assert ln.clean_participant("Dana (Organization, role)") == "Dana"
    assert ln.clean_participant("Dana (Organization)") == "Dana"
    assert ln.clean_participant("Dana Lee (Acme Corp, CFO)") == "Dana Lee (Acme Corp, CFO)"
    assert ln.clean_participant("Dana (role, Acme)") == "Dana (role, Acme)"  # a real org stays
    assert ln.clean_participant("Them 2") == "" and ln.clean_participant("You") == ""
    assert ln.clean_participant("Person 124") == "" and ln.clean_participant("Dana (possibly Acme)") == ""


def test_tidy_summary_drops_narration_and_caps_length():
    assert ln.tidy_summary("The meeting covered a deck; spend is $5.") == "A deck. Spend is $5."
    long = " ".join(f"Sentence {i} is here." for i in range(10))
    assert ln.tidy_summary(long).count(".") == 4


def test_voice_labels_never_become_names_in_notes():
    d = ln.normalise_digest({"topics": [{"heading": "Them 2 asks", "points": ["Person 124 said it", "PERSON Dana"]}],
                             "action_items": [{"action": "Ask Them 3 for the file", "owner": "Person 5"}]})
    assert d["topics"][0] == {"heading": "a participant asks", "points": ["a participant said it", "Dana"]}
    assert d["action_items"][0]["action"] == "Ask a participant for the file"
    assert ln._speakers([ln.Line("1", "Person 124", "x"), ln.Line("1", "Dana", "x"), ln.Line("1", "You", "x")]) == ["Dana"]


def test_open_questions_must_be_questions():
    fake = Fake(**{"outcomes": {"decisions": [], "risks": [], "next_steps": [],
                                "open_questions": ["Who pays?", "I think that is fine from my end", "whether Dana can join"]},
                   "field open_questions": {"items": ["Who pays?", "I think that is fine from my end",
                                                      "whether Dana can join"]}})
    notes, _ = run(fake, text=transcript(4))
    assert notes["open_questions"] == ["Who pays?", "whether Dana can join"]


def test_debug_hook_sees_every_call_and_meta():
    seen = []
    fake = Fake()
    fake.meta = {"done_reason": "stop"}
    run(fake, text=transcript(4), debug=seen.append)
    assert len(seen) == len(fake.calls)
    assert seen[0]["stage"].startswith("chunk") and seen[0]["meta"] == {"done_reason": "stop"} and seen[0]["raw"]


def test_timeout_is_not_retried():
    calls = []

    def slow(**kw):
        calls.append(1)
        raise ln.ChatTimeout("timed out")

    with pytest.raises(ln.LocalNotesError):
        ln.run_staged_notes(transcript(4), STANDARD, SYSTEM, None, slow, config=cfg())
    assert len(calls) == 1


def test_empty_transcript_raises():
    with pytest.raises(ln.LocalNotesError):
        ln.run_staged_notes("# Meeting transcript\n", STANDARD, SYSTEM, None, Fake(), config=cfg())


# -- the real Ollama call ----------------------------------------------------------------------------------------


def test_ollama_chat_request_shape_and_think_fallback():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        if "think" in body:
            return httpx.Response(400, json={"error": "model does not support think"})
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "{\"a\": 1}"}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    schema = {"type": "object"}
    out = ln.ollama_chat(client, "http://h:11434/", "m", [{"role": "user", "content": "hi"}], schema,
                         num_ctx=8192, num_predict=100)
    assert out == "{\"a\": 1}"
    first, second = seen
    assert first["options"] == {"num_ctx": 8192, "temperature": 0.2, "num_predict": 100}
    assert first["keep_alive"] == "30m" and first["think"] is False and first["stream"] is False
    assert first["format"] == schema and "think" not in second


def test_ollama_chat_reports_why_the_model_stopped():
    body = {"message": {"role": "assistant", "content": "{}"}, "done_reason": "length", "eval_count": 7,
            "prompt_eval_count": 90, "total_duration": 5}
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body)))
    meta = {}
    ln.ollama_chat(client, "http://h", "m", [{"role": "user", "content": "x"}], {}, meta=meta)
    assert meta == {"done_reason": "length", "prompt_eval_count": 90, "eval_count": 7, "total_duration": 5}
    chat = ln.make_chat(client, "http://h", "m", ln.LocalConfig())
    chat(messages=[{"role": "user", "content": "x"}], schema={})
    assert chat.meta["done_reason"] == "length"


def test_ollama_chat_errors():
    def make(status, body=None, exc=None):
        def handler(request):
            if exc:
                raise exc
            return httpx.Response(status, json=body or {})
        return httpx.Client(transport=httpx.MockTransport(handler))

    msgs = [{"role": "user", "content": "x"}]
    with pytest.raises(ln.ChatTimeout):
        ln.ollama_chat(make(0, exc=httpx.ReadTimeout("slow")), "http://h", "m", msgs, {})
    with pytest.raises(ln.ChatFatal):
        ln.ollama_chat(make(0, exc=httpx.ConnectError("refused")), "http://h", "m", msgs, {})
    with pytest.raises(ln.ChatFatal):
        ln.ollama_chat(make(404, {"error": "model not found"}), "http://h", "m", msgs, {})
    with pytest.raises(ln.ChatError):
        ln.ollama_chat(make(500, {"error": "oops"}), "http://h", "m", msgs, {})
    with pytest.raises(ln.ChatError):
        ln.ollama_chat(make(200, {"message": {"content": ""}}), "http://h", "m", msgs, {})


# -- split suggestions and introduction names --------------------------------------------------------------------


def split_text(n=200):
    return "\n".join(f"[{i * 10:.1f}s] You: line number {i} " + "word " * 12 for i in range(n)) + "\n"


def test_split_chunks_merges_and_applies_edge_and_cap_rules():
    def split(n, messages):
        user = messages[1]["content"]
        times = [float(t) for t in __import__("re").findall(r"^\[(\d+\.\d)s\]", user.split("<transcript_part>")[1], __import__("re").M)]
        # one real suggestion in the middle of the part, one on the very first line (dropped), one at 10s (edge)
        return {"suggestions": [{"time_sec": times[len(times) // 2] + 3, "title": f"Topic {n}"},
                                {"time_sec": times[0], "title": "bogus first line"},
                                {"time_sec": 10, "title": "too early"}]}

    fake = Fake(split=split)
    report = {}
    out = ln.run_staged_split(split_text(), SYSTEM, None, fake, config=cfg(chunk_chars=1500), report=report)
    assert fake.count("split") > 3
    got = out["suggestions"]
    assert 0 < len(got) <= 15
    assert all(g["time_sec"] >= 30 for g in got) and got == sorted(got, key=lambda g: g["time_sec"])
    assert all(g["time_sec"] % 10 == 0 for g in got)  # snapped to a real line start
    assert "bogus first line" not in [g["title"] for g in got]


def test_split_all_chunks_failing_raises():
    with pytest.raises(ln.LocalNotesError):
        ln.run_staged_split(split_text(30), SYSTEM, None, Fake(split=lambda n, m: "garbage"), config=cfg())


INTRO_HEADER = ("# Who is who\n\nUnnamed voices (the only labels you may name): Them 1, Them 2\n"
                "Already named (leave alone): none\n\n# Transcript excerpt (x)\n\n")


def test_intro_names_chunks_repeat_header_and_merge_by_confidence():
    rows = "\n".join(f"[{i}.0s] Them {1 + i % 2}: hello there " + "w" * 150 for i in range(60))
    seen = []

    def intro(n, messages):
        seen.append(messages[1]["content"])
        if n == 1:
            return {"names": [{"label": "Them 1", "name": "Dana", "company": None, "quote": "q1", "confidence": "low"},
                              {"label": "Them 9", "name": "Ghost", "company": None, "quote": "q", "confidence": "high"}]}
        return {"names": [{"label": "Them 1", "name": "Dana R", "company": "Acme", "quote": "q2", "confidence": "high"}]}

    out = ln.run_staged_intro_names(INTRO_HEADER + rows, SYSTEM, None, Fake(intro=intro), config=cfg(num_ctx=4096))
    assert len(seen) > 1 and all("Unnamed voices" in s for s in seen)
    assert out["names"] == [{"label": "Them 1", "name": "Dana R", "company": "Acme", "quote": "q2",
                             "confidence": "high"}]
