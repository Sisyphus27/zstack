"""Read local T3 v2 public output or find a directly delegated work order."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3

from .intake import _ACTIVE, _PREFIX, _TERMINAL, _identifier, _unique

__all__ = ["snapshot", "discover"]

# The turn ordinal survives a second poll. Never renumber a filtered message
# list, reuse a pagination cursor, or turn a message UUID into a position.
_MESSAGES = """
SELECT t.ordinal, t.status, m.streaming, r.run_id, r.status,
       CASE WHEN length(CAST(m.payload_json AS BLOB)) <= 4194304
            THEN json_extract(m.payload_json, '$.text') END
FROM orchestration_v2_projection_turn_items AS t
JOIN orchestration_v2_projection_messages AS m
  ON m.thread_id=t.thread_id AND m.run_id=t.run_id
 AND m.message_id=json_extract(t.payload_json, '$.messageId')
JOIN orchestration_v2_projection_runs AS r
  ON r.thread_id=t.thread_id AND r.run_id=t.run_id
WHERE t.thread_id=? AND t.type='assistant_message' AND m.role='assistant'
 AND r.status != 'rolled_back'
 AND coalesce(json_extract(t.payload_json,'$.phase'),'') IN ('','commentary','final_answer')
ORDER BY t.ordinal
LIMIT 10001
"""


def _delivery_phase(db, thread, runs):
    """The subagent run_id belongs to its parent. It cannot identify a child retry."""
    phase, _, ordinal = runs[0]
    columns = {row[1] for row in db.execute("PRAGMA table_info(orchestration_v2_projection_subagents)")}
    if "child_thread_id" not in columns:
        return phase
    fields = [key if key in columns else "NULL" for key in ("status", "completion_delivery_state")]
    links = db.execute(f"""
        SELECT {', '.join(fields)} FROM orchestration_v2_projection_subagents
        WHERE child_thread_id=? LIMIT 2
    """, (thread,)).fetchall()
    if not links:
        return phase
    status, delivery = links[0]
    for flag in (status, delivery):
        if flag == "disposed":
            return "interrupted"
        if flag in _TERMINAL and flag != "completed":
            return flag
    # Never transfer a delegated attempt to another turn. A later success
    # cannot restore a disposed delegation or identify which run was assigned.
    if len(links) != 1 or len(runs) != 1 or ordinal != 1:
        return "interrupted"
    if phase == "completed" and "status" in columns and status != "completed":
        return "waiting"
    return phase


def _read(db, thread):
    runs = db.execute("""
        SELECT status, run_id, ordinal FROM orchestration_v2_projection_runs
        WHERE thread_id=? AND status != 'rolled_back'
        ORDER BY ordinal DESC LIMIT 2
    """, (thread,)).fetchall()
    if not runs:
        raise ValueError("T3 thread has no visible run")
    phase = _delivery_phase(db, thread, runs)
    run_id = _identifier(runs[0][1])
    if phase not in _ACTIVE + _TERMINAL:
        raise ValueError("unsupported T3 run status")

    # A controller can finish a turn while a remote child is still running.
    # Inspect lifecycle only, not the child prompt, tool output or transcript.
    if phase == "completed" and db.execute("""
        SELECT 1 FROM orchestration_v2_projection_turn_items
        WHERE thread_id=? AND run_id=? AND type='subagent'
          AND status IN ('queued','preparing','starting','running','waiting') LIMIT 1
    """, (thread, run_id)).fetchone():
        phase = "waiting"
    items = []
    budget = 2 * 1024 * 1024
    for pos, status, streaming, owner, run_status, text in db.execute(_MESSAGES, (thread,)):
        if len(items) >= 10000 or not isinstance(text, str):
            raise ValueError("missing or oversized T3 assistant data")
        if type(pos) is not int or pos < 0 or (items and pos <= items[-1]["position"]):
            raise ValueError("invalid or duplicate T3 assistant ordinal")
        if status not in _ACTIVE + _TERMINAL or streaming not in (0, 1):
            raise ValueError("unsupported T3 assistant status")
        budget -= len(text.encode())
        if budget < 0:
            raise ValueError("T3 assistant output exceeds 2 MiB")
        # The latest run can be an empty success after an interrupted attempt.
        # Keep the owning run with each public message, including live counters.
        items.append(dict(position=pos, type="assistant_message", text=text, runId=owner, runStatus=run_status,
                          status="running" if streaming else status))
    return dict(thread=dict(threadId=thread, runId=run_id, status=phase), items=items, hasMore=False)


@contextmanager
def _open(path):
    try:
        file = Path(path).expanduser().resolve(strict=True)
        if not file.is_file():
            raise ValueError("expected a T3 SQLite file")
        # SQLite may create WAL sidecars even in mode=ro. Never create missing
        # ones or use immutable=1, which can hide uncheckpointed updates.
        with file.open("rb") as stream:
            header = stream.read(20)
        if not header.startswith(b"SQLite format 3\x00"):
            raise ValueError("not a SQLite database")
        if header[18:20] == b"\x02\x02" and not all(
                Path(str(file) + ext).is_file() for ext in ("-wal", "-shm")):
            raise ValueError("T3 WAL sidecars unavailable for read-only access")
        with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("BEGIN")
            yield db
    except (OSError, TypeError, sqlite3.Error) as exc:
        raise ValueError("unreadable or unsupported local T3 v2 database") from exc


def snapshot(path, thread):
    """Return a single consistent, bounded snapshot suitable for intake.collect."""
    _identifier(thread)
    with _open(path) as db:
        return _read(db, thread)


def discover(path, parent, attempt):
    """Find one direct child whose opening user message carries the exact attempt."""
    _identifier(parent)
    _identifier(attempt)
    match = None
    budget = 2 * 1024 * 1024
    with _open(path) as db:
        children = db.execute("""
            SELECT DISTINCT child_thread_id FROM orchestration_v2_projection_subagents
            WHERE thread_id=? AND child_thread_id IS NOT NULL AND child_thread_id!=thread_id
            LIMIT 10001
        """, (parent,))
        for index, (child,) in enumerate(children):
            if index >= 10000:
                raise ValueError("too many direct T3 children")
            _identifier(child)
            row = db.execute("""
                SELECT CASE WHEN length(CAST(payload_json AS BLOB)) <= 4194304
                            THEN json_extract(payload_json, '$.text') END
                FROM (SELECT payload_json FROM orchestration_v2_projection_messages
                      WHERE thread_id=? AND role='user'
                      ORDER BY created_at, message_id LIMIT 1)
            """, (child,)).fetchone()
            if row is None:
                continue
            text = row[0]
            if not isinstance(text, str) or len(text.encode()) > budget:
                raise ValueError("missing or oversized T3 work order")
            budget -= len(text.encode())
            for line in text.split("\n"):
                if not line.startswith(_PREFIX):
                    continue
                if len(line.encode()) > 65536:
                    raise ValueError("T3 work order frame exceeds 64 KiB")
                try:
                    order = json.loads(line[len(_PREFIX):], object_pairs_hook=_unique)
                    json.dumps(order, allow_nan=False, ensure_ascii=False).encode()
                except (ValueError, RecursionError):
                    continue
                if not isinstance(order, dict) or order.get("attempt") != attempt:
                    continue
                if match is not None:
                    raise ValueError("ambiguous T3 work order: multiple matches")
                match = child
    return match
