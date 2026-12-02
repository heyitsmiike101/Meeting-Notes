"""A SQLite index over sessions and jobs, so the web UI and JSON API can list,
search, and paginate without walking the sessions directory on every request.

Why this exists: this server is meant to accumulate hundreds or thousands of
real recordings over the life of a deployment, and answering "list sessions,
newest first, page 3, matching this search term" by globbing
``sessions/*/session.json`` and stat-ing every session's audio files on every
page load does not scale to that -- it gets slower with every meeting ever
recorded, forever. So every write that already knows what changed (a new
session's meta, a job's state, a written transcript) updates this index
incrementally, and every read that lists or searches goes through SQLite
instead of the filesystem.

The database is a read-optimization, not the source of truth: everything in
it is derived from files already on disk (session.json, job records,
transcripts), so ``Store.reindex()`` can always rebuild it from scratch if
it's ever missing, corrupt, or suspected stale. That's also why it lives in
the data root as a plain file rather than needing its own backup story, and
why every table here is a cache of on-disk state rather than something
anything else treats as authoritative.

WAL mode is turned on because this database is hit from several threads at
once in normal operation: request handlers (via FastAPI's threadpool), the
job worker thread, and the retention worker thread. A single ``threading.Lock``
around every statement keeps this module simple (SQLite's Python driver is not
safe to share across threads without one when opened with
``check_same_thread=False``) at the cost of serializing writes -- fine here,
since none of these are hot paths compared to actually running Whisper.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Dict, List, Optional

from . import board as board_mod
from . import search_query

_SCHEMA_SESSIONS = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created REAL NOT NULL,
    duration_sec REAL,
    device TEXT,
    platform TEXT,
    has_audio INTEGER NOT NULL DEFAULT 0,
    audio_bytes INTEGER NOT NULL DEFAULT 0,
    latest_job_id TEXT,
    latest_state TEXT,
    latest_progress REAL,
    latest_error TEXT,
    updated REAL NOT NULL,
    note_type_tag TEXT
)
"""

_SCHEMA_JOBS = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    state TEXT,
    progress REAL,
    error TEXT,
    created REAL NOT NULL,
    updated REAL NOT NULL
)
"""

_SCHEMA_JOBS_INDEX = "CREATE INDEX IF NOT EXISTS jobs_session_idx ON jobs(session_id)"
_SCHEMA_JOBS_STATE_INDEX = "CREATE INDEX IF NOT EXISTS jobs_state_idx ON jobs(state)"
_SCHEMA_SESSIONS_CREATED_INDEX = "CREATE INDEX IF NOT EXISTS sessions_created_idx ON sessions(created)"

# The newest review for each session.  It deliberately lives separately from
# ``sessions`` because ordinary session metadata writes must not accidentally
# overwrite its state.  It is still derived from the review JSON files and is
# rebuilt with the rest of this read index.
_SCHEMA_REVIEW_STATUSES = """
CREATE TABLE IF NOT EXISTS review_statuses (
    session_id TEXT PRIMARY KEY,
    review_id TEXT NOT NULL,
    status TEXT NOT NULL,
    created REAL NOT NULL,
    template_id TEXT,
    template_name TEXT,
    updated REAL
)
"""

# What the newest finished notes say, for search: their title and the people on them (matched as
# substrings), and their body text in an FTS5 table (``notes_text``, created below).
_SCHEMA_NOTES_META = """
CREATE TABLE IF NOT EXISTS notes_meta (
    session_id TEXT PRIMARY KEY,
    title TEXT,
    attendees TEXT
)
"""


def _like(text: str) -> str:
    """A LIKE pattern (with ESCAPE of a backslash) matching text as a substring; percent, underscore and backslash are literal."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class Index:
    """Owns the ``index.sqlite`` connection and every statement against it."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        # check_same_thread=False: this connection is shared across the
        # request threadpool, the job worker thread, and the retention
        # worker thread. self._lock (not sqlite3's own thread-affinity
        # check) is what makes that safe.
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self.needs_session_rebuild = False
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute(_SCHEMA_SESSIONS)
            self._ensure_session_columns()
            self._conn.execute(_SCHEMA_JOBS)
            self._ensure_job_columns()
            self._conn.execute(_SCHEMA_JOBS_INDEX)
            self._conn.execute(_SCHEMA_JOBS_STATE_INDEX)
            self._conn.execute(_SCHEMA_REVIEW_STATUSES)
            self._ensure_session_columns()  # again: review_statuses exists now
            self._conn.execute(_SCHEMA_SESSIONS_CREATED_INDEX)
            self.fts_enabled = self._ensure_transcript_table()
            self._conn.execute(_SCHEMA_NOTES_META)
            self._ensure_notes_table()
            self._conn.commit()

    def _ensure_job_columns(self) -> None:
        """A ``kind`` column on jobs from older releases (NULL = a transcription job)."""
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(jobs)").fetchall()}
        if "kind" not in columns:
            self._conn.execute("ALTER TABLE jobs ADD COLUMN kind TEXT")

    def _ensure_session_columns(self) -> None:
        """Small in-place migrations for indexes created by older releases."""
        columns = {
            row[1] for row in self._conn.execute("PRAGMA table_info(sessions)").fetchall()
        }
        for name in ("device", "platform", "note_type_tag"):
            if name not in columns:
                self._conn.execute(f"ALTER TABLE sessions ADD COLUMN {name} TEXT")
                if name == "note_type_tag" and columns:
                    # An index from an older release: its rows have no tag until they are rebuilt.
                    self.needs_session_rebuild = True
        review_columns = {
            row[1] for row in self._conn.execute("PRAGMA table_info(review_statuses)").fetchall()
        }
        for name in ("template_id", "template_name"):
            if review_columns and name not in review_columns:
                self._conn.execute(f"ALTER TABLE review_statuses ADD COLUMN {name} TEXT")
        if review_columns and "updated" not in review_columns:
            # When the review last changed (NULL on rows from older releases; the Queue history falls back to created).
            self._conn.execute("ALTER TABLE review_statuses ADD COLUMN updated REAL")

    def _ensure_transcript_table(self) -> bool:
        """Create the transcript-text table, preferring FTS5 full-text search.

        FTS5 is a compile-time option in SQLite; most builds (including
        Python's bundled ``sqlite3`` on recent CPython) have it, but nothing
        here should hard-fail on a build that doesn't. Falls back to a plain
        table searched with ``LIKE`` -- slower and less precise, but the same
        query shape from the caller's point of view (see
        ``_matching_transcript_ids``).
        """
        try:
            self._conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS transcript_text "
                "USING fts5(session_id UNINDEXED, text)"
            )
            return True
        except sqlite3.OperationalError:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS transcript_text ("
                "session_id TEXT PRIMARY KEY, text TEXT)"
            )
            return False

    def _ensure_notes_table(self) -> None:
        """The notes-body table, FTS5 when this SQLite has it (same fallback as the transcript table)."""
        try:
            self._conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS notes_text USING fts5(session_id UNINDEXED, text)"
            )
        except sqlite3.OperationalError:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS notes_text (session_id TEXT PRIMARY KEY, text TEXT)"
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- sessions ----------------------------------------------------------

    def upsert_session(
        self,
        *,
        session_id: str,
        name: str,
        created: float,
        duration_sec: Optional[float],
        has_audio: bool,
        audio_bytes: int,
        latest_job_id: Optional[str],
        latest_state: Optional[str],
        latest_progress: Optional[float],
        latest_error: Optional[str],
        updated: float,
        device: Optional[str] = None,
        platform: Optional[str] = None,
        note_type_tag: Optional[str] = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO sessions (
                    session_id, name, created, duration_sec, device, platform, has_audio, audio_bytes,
                    latest_job_id, latest_state, latest_progress, latest_error, updated, note_type_tag
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    name=excluded.name,
                    created=excluded.created,
                    duration_sec=excluded.duration_sec,
                    device=excluded.device,
                    platform=excluded.platform,
                    has_audio=excluded.has_audio,
                    audio_bytes=excluded.audio_bytes,
                    latest_job_id=excluded.latest_job_id,
                    latest_state=excluded.latest_state,
                    latest_progress=excluded.latest_progress,
                    latest_error=excluded.latest_error,
                    updated=excluded.updated,
                    note_type_tag=excluded.note_type_tag
                """,
                (
                    session_id,
                    name,
                    created,
                    duration_sec,
                    device,
                    platform,
                    1 if has_audio else 0,
                    audio_bytes,
                    latest_job_id,
                    latest_state,
                    latest_progress,
                    latest_error,
                    updated,
                    note_type_tag or None,
                ),
            )
            self._conn.commit()

    def get_session(self, session_id: str) -> Optional[dict]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT sessions.*, review_statuses.review_id, review_statuses.status AS review_status
                FROM sessions LEFT JOIN review_statuses USING (session_id)
                WHERE sessions.session_id = ?
                """,
                (session_id,),
            ).fetchone()
            return _row_to_session(row) if row else None

    def get_many(self, session_ids: List[str]) -> Dict[str, dict]:
        """Live index rows for several ids at once (``session_id`` -> row); unknown ids are absent."""
        found: Dict[str, dict] = {}
        ids = list(dict.fromkeys(session_ids))
        with self._lock:
            for start in range(0, len(ids), 500):  # stay under SQLite's variable limit
                chunk = ids[start:start + 500]
                marks = ",".join("?" * len(chunk))
                rows = self._conn.execute(
                    f"SELECT * FROM sessions WHERE session_id IN ({marks})", chunk
                ).fetchall()
                for row in rows:
                    found[row["session_id"]] = dict(row)
        return found

    def count_with_audio(self) -> int:
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) FROM sessions WHERE has_audio = 1").fetchone()[0]

    def all_session_ids(self) -> List[str]:
        with self._lock:
            return [r[0] for r in self._conn.execute("SELECT session_id FROM sessions").fetchall()]

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            self._conn.execute("DELETE FROM jobs WHERE session_id = ?", (session_id,))
            self._conn.execute("DELETE FROM transcript_text WHERE session_id = ?", (session_id,))
            self._conn.execute("DELETE FROM review_statuses WHERE session_id = ?", (session_id,))
            self._delete_notes(session_id)
            self._conn.commit()

    def query_sessions(
        self,
        *,
        q: Optional[str] = None,
        state: Optional[str] = None,
        page: int = 1,
        per_page: int = 50,
        note_type: Optional[str] = None,
        note_type_ids: Optional[List[str]] = None,
        default_note_type: Optional[str] = None,
        sort: Optional[str] = None,
        direction: Optional[str] = None,
        note_type_names: Optional[Dict[str, str]] = None,
        notion_ids: Optional[List[str]] = None,
    ) -> Dict:
        """Paginated, optionally filtered/searched session listing.

        ``q`` is the search query language (``search_query.py``): bare words match a session's name, the
        computer it was recorded on, board number, transcript, notes or attendees; ``title:``,
        ``attendee:``, ``notes:`` and ``transcript:`` filters narrow to one place; every term must
        match. ``state`` matches ``latest_state``
        exactly. Both go through parameterized SQL -- nothing here ever
        f-strings user input into a query, only column names/placeholders
        this module itself controls.

        ``sort`` names a Meetings column (``_sort_sql``), ``direction`` is ``asc`` or ``desc``; without them the
        list is newest first. Ties always fall back to the start time, so pages never overlap or skip.
        """
        page = max(int(page), 1)
        per_page = max(1, min(int(per_page), 200))

        where: List[str] = []
        params: List = []
        if state:
            where.append("latest_state = ?")
            params.append(state)
        parsed = search_query.parse(q)
        if parsed.terms:
            all_ids = None
            for term in parsed.terms:
                if term.field is None and board_mod.parse_board_query(term.text) and all_ids is None:
                    all_ids = self.all_session_ids()
                clause, clause_params = self._term_clause(term, all_ids)
                where.append(clause)
                params.extend(clause_params)
        if note_type:
            # The meeting's note type: its newest notes' type when it has notes, else the recorder's tag;
            # either one falls back to the default when it is empty or names a type that no longer exists
            # (the same rule the list's chips use).
            known = [str(t) for t in (note_type_ids or []) if t] or [str(note_type)]
            clause, clause_params = _note_type_sql(known, str(default_note_type or ""))
            where.append(f"{clause} = ?")
            params.extend([*clause_params, str(note_type)])
        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        order_sql, order_params = _sort_sql(sort, direction, note_type_names, default_note_type, notion_ids)

        with self._lock:
            total = self._conn.execute(
                f"SELECT COUNT(*) FROM sessions LEFT JOIN review_statuses USING (session_id) {where_sql}", params
            ).fetchone()[0]
            rows = self._conn.execute(
                f"""
                SELECT sessions.*, review_statuses.review_id, review_statuses.status AS review_status,
                       review_statuses.template_id AS review_template_id,
                       review_statuses.template_name AS review_template_name
                FROM sessions LEFT JOIN review_statuses USING (session_id)
                {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?
                """,
                [*params, *order_params, per_page, (page - 1) * per_page],
            ).fetchall()

        return {
            "items": [_row_to_session(r) for r in rows],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    def _term_clause(self, term, all_ids: Optional[List[str]]) -> tuple:
        """SQL (and its parameters) for one search term, all of it against indexed tables."""
        like = _like(term.text)
        name = "sessions.name LIKE ? ESCAPE '\\'"
        notes_title = "sessions.session_id IN (SELECT session_id FROM notes_meta WHERE title LIKE ? ESCAPE '\\')"
        attendee = "sessions.session_id IN (SELECT session_id FROM notes_meta WHERE attendees LIKE ? ESCAPE '\\')"
        if term.field == "title":
            return f"({name} OR {notes_title})", [like, like]
        if term.field == "attendee":
            return attendee, [like]
        if term.field in ("notes", "transcript"):
            sub, sub_params = self._text_subquery(
                "notes_text" if term.field == "notes" else "transcript_text", term.text
            )
            return f"sessions.session_id IN ({sub})", sub_params
        # A bare term may match almost anywhere.
        parts = [name, "sessions.device LIKE ? ESCAPE '\\'", notes_title, attendee]
        params: List = [like, like, like, like]
        digits = board_mod.parse_board_query(term.text)
        if digits and all_ids:
            ids = board_mod.matching_ids(all_ids, digits)
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                parts.append(f"sessions.session_id IN ({','.join('?' for _ in chunk)})")
                params.extend(chunk)
        for table in ("transcript_text", "notes_text"):
            sub, sub_params = self._text_subquery(table, term.text)
            parts.append(f"sessions.session_id IN ({sub})")
            params.extend(sub_params)
        return "(" + " OR ".join(parts) + ")", params

    def _text_subquery(self, table: str, text: str) -> tuple:
        """``SELECT session_id`` from one of the text tables for a word or phrase.

        With FTS5 the text is quoted as one phrase, so its query operators (``-``, ``AND``, ``*``,
        ``col:``) are just text; a phrase FTS5 cannot parse, or a build without FTS5, uses LIKE."""
        if self._table_is_fts(table):
            phrase = '"' + text.replace('"', '""') + '"'
            if self._fts_phrase_ok(table, phrase):
                return f"SELECT session_id FROM {table} WHERE {table} MATCH ?", [phrase]
        return f"SELECT session_id FROM {table} WHERE text LIKE ? ESCAPE '\\'", [_like(text)]

    def _table_is_fts(self, table: str) -> bool:
        with self._lock:
            row = self._conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()
        return bool(row and row[0] and "fts5" in row[0].lower())

    def _fts_phrase_ok(self, table: str, phrase: str) -> bool:
        with self._lock:
            try:
                self._conn.execute(f"SELECT 1 FROM {table} WHERE {table} MATCH ? LIMIT 1", (phrase,)).fetchall()
                return True
            except sqlite3.OperationalError:
                return False

    # -- notes (what the newest finished notes say) -----------------------

    def _delete_notes(self, session_id: str) -> None:
        self._conn.execute("DELETE FROM notes_meta WHERE session_id = ?", (session_id,))
        self._conn.execute("DELETE FROM notes_text WHERE session_id = ?", (session_id,))

    def set_notes(self, session_id: str, *, title: str, attendees: List[str], body: str) -> None:
        """Replace a session's searchable notes (its newest finished notes)."""
        with self._lock:
            self._delete_notes(session_id)
            self._conn.execute(
                "INSERT INTO notes_meta (session_id, title, attendees) VALUES (?, ?, ?)",
                (session_id, title, "\n".join(attendees)),
            )
            self._conn.execute(
                "INSERT INTO notes_text (session_id, text) VALUES (?, ?)", (session_id, body)
            )
            self._conn.commit()

    def clear_notes(self, session_id: str) -> None:
        with self._lock:
            self._delete_notes(session_id)
            self._conn.commit()

    def newest_review_id(self, session_id: str) -> Optional[str]:
        with self._lock:
            row = self._conn.execute(
                "SELECT review_id FROM review_statuses WHERE session_id = ?", (session_id,)
            ).fetchone()
            return row[0] if row else None

    def set_transcript_text(self, session_id: str, text: str) -> None:
        with self._lock:
            if self.fts_enabled:
                # FTS5 has no ON CONFLICT / UPSERT support in older SQLite
                # builds -- delete-then-insert is the portable way to replace
                # a row.
                self._conn.execute(
                    "DELETE FROM transcript_text WHERE session_id = ?", (session_id,)
                )
                self._conn.execute(
                    "INSERT INTO transcript_text (session_id, text) VALUES (?, ?)",
                    (session_id, text),
                )
            else:
                self._conn.execute(
                    "INSERT INTO transcript_text (session_id, text) VALUES (?, ?) "
                    "ON CONFLICT(session_id) DO UPDATE SET text=excluded.text",
                    (session_id, text),
                )
            self._conn.commit()

    # -- jobs ----------------------------------------------------------------

    def upsert_job(
        self,
        *,
        job_id: str,
        session_id: str,
        state: Optional[str],
        progress: Optional[float],
        error: Optional[str],
        created: float,
        updated: float,
        kind: Optional[str] = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO jobs (job_id, session_id, state, progress, error, created, updated, kind)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    state=excluded.state,
                    progress=excluded.progress,
                    error=excluded.error,
                    updated=excluded.updated,
                    kind=excluded.kind
                """,
                (job_id, session_id, state, progress, error, created, updated, kind),
            )
            self._conn.commit()

    def jobs_for_session(self, session_id: str) -> List[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs WHERE session_id = ? ORDER BY created DESC", (session_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def all_jobs(self) -> List[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM jobs ORDER BY created DESC").fetchall()
            return [dict(r) for r in rows]

    def jobs_in_states(self, states, *, updated_since: Optional[float] = None, limit: Optional[int] = None) -> List[dict]:
        """Job rows whose state is one of ``states``, oldest first (the Queue page); ``updated_since`` keeps only
        rows written at or after that time (recent failures), newest first, up to ``limit``."""
        states = list(states)
        if not states:
            return []
        marks = ",".join("?" for _ in states)
        sql, args = f"SELECT * FROM jobs WHERE state IN ({marks})", list(states)
        if updated_since is not None:
            sql += " AND updated >= ?"
            args.append(float(updated_since))
        sql += " ORDER BY updated DESC" if updated_since is not None else " ORDER BY created ASC"
        if limit is not None:
            sql += " LIMIT ?"
            args.append(int(limit))
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    def finished_jobs(self, *, before: Optional[tuple] = None, since: Optional[float] = None, limit: int = 100) -> List[dict]:
        """Jobs in any state but queued/running (done, error, cancelled, ...), newest first by ``updated``.
        ``before`` = ``(updated, job_id)`` of the last row already seen; ``since`` drops rows older than that time."""
        sql = "SELECT * FROM jobs WHERE state IS NOT NULL AND state NOT IN ('queued', 'running')"
        args: list = []
        if since is not None:
            sql += " AND updated >= ?"
            args.append(float(since))
        if before is not None:
            sql += " AND (updated < ? OR (updated = ? AND job_id < ?))"
            args += [float(before[0]), float(before[0]), str(before[1])]
        sql += " ORDER BY updated DESC, job_id DESC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    def history_signature(self) -> tuple:
        """(newest, count) of the finished jobs and of the finished reviews: changes when history does."""
        with self._lock:
            jobs = self._conn.execute(
                "SELECT MAX(updated), COUNT(*) FROM jobs WHERE state IS NOT NULL AND state NOT IN ('queued', 'running')"
            ).fetchone()
            reviews = self._conn.execute(
                "SELECT MAX(COALESCE(updated, created)), COUNT(*) FROM review_statuses "
                "WHERE status NOT IN ('queued', 'running')"
            ).fetchone()
            return tuple(jobs) + tuple(reviews)

    def finished_reviews(self, *, before: Optional[tuple] = None, since: Optional[float] = None, limit: int = 100) -> List[dict]:
        """Each meeting's newest review that is not queued/running, newest first by ``finished`` (``updated``, or
        ``created`` for rows an older release wrote). ``before`` = ``(finished, review_id)``."""
        sql = ("SELECT *, COALESCE(updated, created) AS finished FROM review_statuses "
               "WHERE status NOT IN ('queued', 'running')")
        args: list = []
        if since is not None:
            sql += " AND COALESCE(updated, created) >= ?"
            args.append(float(since))
        if before is not None:
            sql += (" AND (COALESCE(updated, created) < ? OR (COALESCE(updated, created) = ? AND review_id < ?))")
            args += [float(before[0]), float(before[0]), str(before[1])]
        sql += " ORDER BY finished DESC, review_id DESC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    def reviews_in_statuses(self, statuses) -> List[dict]:
        """Each session's newest review whose status is one of ``statuses``, oldest first."""
        statuses = list(statuses)
        if not statuses:
            return []
        marks = ",".join("?" for _ in statuses)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM review_statuses WHERE status IN ({marks}) ORDER BY created ASC", statuses
            ).fetchall()
            return [dict(r) for r in rows]

    # -- review status ----------------------------------------------------

    def upsert_review_status(
        self, *, session_id: str, review_id: str, status: str, created: float,
        template_id: Optional[str] = None, template_name: Optional[str] = None,
        updated: Optional[float] = None,
    ) -> None:
        """Record a review lifecycle state if it is this session's newest.

        Updates to an older regenerated review must not displace the current
        note.  Updates to the current review retain its original ``created``
        value, so the id match is also allowed to update its status.
        """
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO review_statuses (session_id, review_id, status, created, template_id, template_name, updated)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    review_id=excluded.review_id,
                    status=excluded.status,
                    created=excluded.created,
                    template_id=excluded.template_id,
                    template_name=excluded.template_name,
                    updated=excluded.updated
                WHERE review_statuses.review_id=excluded.review_id
                   OR excluded.created >= review_statuses.created
                """,
                (session_id, review_id, status, created, template_id or None, template_name or None, updated),
            )
            self._conn.commit()

    def clear_review_statuses(self) -> None:
        """Discard cached review state before rebuilding it from JSON files."""
        with self._lock:
            self._conn.execute("DELETE FROM review_statuses")
            self._conn.execute("DELETE FROM notes_meta")
            self._conn.execute("DELETE FROM notes_text")
            self._conn.commit()

    # -- rebuild ---------------------------------------------------------

    def clear(self) -> None:
        """Empty every table, ahead of a full rebuild from disk (see
        ``Store.reindex``). Deliberately not ``DROP TABLE`` -- that would
        need every ``CREATE`` (FTS5-or-fallback included) re-run, whereas
        clearing rows against tables that already exist is simpler and just
        as complete."""
        with self._lock:
            self._conn.execute("DELETE FROM sessions")
            self._conn.execute("DELETE FROM jobs")
            self._conn.execute("DELETE FROM transcript_text")
            self._conn.execute("DELETE FROM review_statuses")
            self._conn.execute("DELETE FROM notes_meta")
            self._conn.execute("DELETE FROM notes_text")
            self._conn.commit()

    def sessions_between(self, created_lo: float, created_hi: float) -> List[dict]:
        """Sessions whose start time falls in ``[created_lo, created_hi]``, oldest first
        (used for the "looks like a continuation" hint; bounded by the time window)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT session_id, name, created, duration_sec, device FROM sessions "
                "WHERE created BETWEEN ? AND ? ORDER BY created",
                (created_lo, created_hi),
            ).fetchall()
            return [dict(r) for r in rows]


def _note_type_sql(known: List[str], default: str) -> tuple:
    """SQL (and its parameters) for a meeting's note type id, by the rule ``query_sessions`` documents."""
    marks = ",".join("?" for _ in known)
    return (
        "(CASE WHEN review_statuses.review_id IS NOT NULL THEN"
        f" (CASE WHEN review_statuses.template_id IN ({marks}) THEN review_statuses.template_id ELSE ? END)"
        f" ELSE (CASE WHEN sessions.note_type_tag IN ({marks}) THEN sessions.note_type_tag ELSE ? END) END)",
        [*known, default, *known, default],
    )


def _sort_sql(sort, direction, note_type_names, default_note_type, notion_ids) -> tuple:
    """ORDER BY for one Meetings column. Ascending puts finished work first: Complete, Yes."""
    way = "ASC" if direction == "asc" else "DESC"
    newest = "sessions.created DESC, sessions.session_id DESC"
    if sort == "name":
        return f"sessions.name COLLATE NOCASE {way}, {newest}", []
    if sort == "transcript":
        rank = "CASE sessions.latest_state WHEN 'done' THEN 0 WHEN 'running' THEN 1 WHEN 'queued' THEN 2 WHEN 'error' THEN 3 ELSE 4 END"
        return f"{rank} {way}, {newest}", []
    if sort == "notes":
        rank = "CASE review_statuses.status WHEN 'done' THEN 0 WHEN 'running' THEN 1 WHEN 'queued' THEN 1 ELSE 2 END"
        return f"{rank} {way}, {newest}", []
    if sort == "notion":
        return f"sessions.session_id NOT IN (SELECT value FROM json_each(?)) {way}, {newest}", [json.dumps(notion_ids or [])]
    if sort == "type" and note_type_names:
        clause, params = _note_type_sql(list(note_type_names), str(default_note_type or ""))
        whens = " ".join("WHEN ? THEN ?" for _ in note_type_names)
        names = [value for pair in note_type_names.items() for value in pair]
        return f"CASE {clause} {whens} ELSE '' END COLLATE NOCASE {way}, {newest}", [*params, *names]
    return (f"sessions.created {way}, sessions.session_id {way}" if sort == "time" else newest), []


def _row_to_session(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["has_audio"] = bool(d.get("has_audio"))
    review_id = d.pop("review_id", None)
    review_status = d.pop("review_status", None)
    d["review"] = (
        {"review_id": review_id, "status": review_status}
        if review_id and review_status
        else {"status": "none"}
    )
    return d
