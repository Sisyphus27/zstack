"""Read local T3 v2 public output or find a directly delegated work order."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3

from .intake import _ACTIVE, _PREFIX, _TERMINAL, _identifier, _unique, _truncated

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


# Only the active, bound T3 root can supply conversation references. Message
# roles alone do not distinguish the project owner from a server wake or MCP.
def _input_record(db, parent, run, message):
    if not isinstance(message, str) or not message:
        return "unknown", None
    records = db.execute("""
        SELECT CASE WHEN length(CAST(payload_json AS BLOB))<=131072 THEN payload_json END
        FROM orchestration_v2_projection_messages
        WHERE thread_id=? AND run_id=? AND message_id=? AND role='user' AND streaming=0 LIMIT 2
    """, (parent,run,message)).fetchall()
    if len(records)!=1 or not records[0][0]:
        return "unknown", None
    m = json.loads(records[0][0],object_pairs_hook=_unique)
    if (not isinstance(m,dict) or (m.get("threadId"),m.get("runId"),m.get("id"),m.get("role"))
            != (parent,run,message,"user") or m.get("streaming") is not False or _truncated(m)):
        return "unknown", None
    if (m.get("creationSource") in ("server","mcp") or m.get("createdBy")=="agent"
            or m.get("senderThreadId") or m.get("linkedSender")):
        return "automatic", None
    if (m.get("creationSource")=="web" and m.get("createdBy")=="user"
            and isinstance(m.get("text"),str) and m["text"].strip()):
        return "user", m["text"]
    return "unknown", None


def callback_origin(db, parent, provider, raw):
    """Check the current native run, not the observer's last cached parent."""
    from .observe import _columns
    if (not {"thread_id","run_id","ordinal","status","provider","provider_thread_id","payload_json"}
            <= _columns(db,"runs")
            or not {"thread_id","active_provider_thread_id"} <= _columns(db,"threads")
            or not {"thread_id","run_id","role","streaming","message_id","payload_json"}
            <= _columns(db,"messages")):
        return "unknown"
    rows=db.execute("""
        SELECT r.run_id,r.status,r.provider,r.provider_thread_id=t.active_provider_thread_id,
               CASE WHEN json_valid(r.payload_json)
                    THEN json_extract(r.payload_json,'$.userMessageId') END, r.ordinal
        FROM orchestration_v2_projection_runs r JOIN orchestration_v2_projection_threads t USING(thread_id)
        WHERE r.thread_id=? ORDER BY r.ordinal DESC LIMIT 2""",(parent,)).fetchall()
    if not rows or type(rows[0][5]) is not int or len(rows)>1 and rows[0][5]==rows[1][5]:
        return "unknown"
    run,phase,driver,active,message,_=rows[0]
    if driver!=provider or not active or phase not in _ACTIVE:
        return "unknown"
    origin, text=_input_record(db,parent,run,message)
    if origin=="user" and (not isinstance(raw,str) or raw.strip()!=text.strip()):
        return "unknown"
    return origin


def conversation(binding, recent, digests=None):
    """Read-only, untrusted evidence for local resume only. Never store user text.

    Walk human inputs independently of the small monitoring window. Check
    the owning run again on every read so edits/deletions are not permanent
    memories. No subagent bodies, attachments, commands or tool results.
    """
    from .observe import _binding, _columns, _answer, _state, _time
    from .journal import _root, _utc
    import re
    parent = binding["parent"]
    cutoff = _time(binding["since"])
    with _open(binding["t3"]) as db:
        _,born = _binding(db,parent,_root(binding["directory"]))
        if "archived_at" in _columns(db,"threads") and not db.execute(
                "SELECT 1 FROM orchestration_v2_projection_threads WHERE thread_id=? AND archived_at IS NULL",
                (parent,)).fetchone():
            raise ValueError("archived parent")
        db.create_function("utc",1,_utc)
        # Use the author and native turn match before limiting the number of
        # references. Automatic notifications must not evict the original request.
        # CASE guards JSON extraction. Missing or malformed sources survive
        # as gaps so that a damaged row cannot hide unrelated corrections.
        rows=db.execute("""
            SELECT r.run_id,r.ordinal,r.status,r.requested_at,r.completed_at,m.message_id
            FROM orchestration_v2_projection_runs r
            LEFT JOIN orchestration_v2_projection_messages m ON r.thread_id=m.thread_id AND r.run_id=m.run_id
              AND m.role='user' AND m.streaming=0
              AND m.message_id=CASE WHEN json_valid(r.payload_json)
                                    THEN json_extract(r.payload_json,'$.userMessageId') END
            WHERE r.thread_id=? AND r.status='completed' AND utc(r.requested_at)>?
              AND CASE WHEN json_valid(m.payload_json) THEN
                   json_extract(m.payload_json,'$.creationSource')='web'
                   AND json_extract(m.payload_json,'$.createdBy')='user'
                   AND json_extract(m.payload_json,'$.senderThreadId') IS NULL
                   AND json_extract(m.payload_json,'$.linkedSender') IS NULL
                  ELSE 1 END
            ORDER BY r.ordinal DESC LIMIT 25""", (parent,cutoff[:-1])).fetchall()
        lines=[]
        incomplete=False
        for rec in rows[:24]:
            if len(lines)>=4:
                break
            try:
                state=_state(parent,rec[:5],born,cutoff)
                origin, raw=_input_record(db,parent,rec[0],rec[5])
                if not state or sum(r[1]==rec[1] for r in rows)!=1 or origin!="user":
                    incomplete=True
                    continue
                if re.fullmatch(r"(?:请|那就)?(?:继续|接着来|continue|resume|现在进度如何|进度如何|现在什么情况|汇报一下|status)[呀吧。.!！ ？?]*",raw.strip(),re.I):
                    continue
                # The assistant prose filter can invert a user's prohibition
                # by removing the line introducing a quoted command. Preserve
                # wording and keep an explicit gap between any two fragments.
                raw.encode("utf-8")
                cut=len(raw)>480
                quote=raw[:256]+"\n〔中间省略，须查原文〕\n"+raw[-208:] if cut else raw
            except (ValueError,TypeError,RecursionError,sqlite3.Error):
                incomplete=True
                continue
            lines.append(dict(turn=rec[1],at=state["completed_at"],quote=quote,
                              shortened=cut,verified=False))
        visible=[]
        for item in recent:
            if item.get("thread")!=parent or item.get("epoch")!=binding["epoch"]:
                continue
            runs=db.execute("""SELECT run_id,ordinal,status,requested_at,completed_at
                FROM orchestration_v2_projection_runs WHERE thread_id=? AND run_id=? LIMIT 2""",
                (parent,item["run"])).fetchall()
            if len(runs)!=1 or runs[0][2]!="completed":
                continue
            try:
                state=_state(parent,runs[0],born,cutoff)
                sources={}
                ans=_answer(db,state,"created_at",sources) if state else None
            except (ValueError,TypeError,RecursionError,sqlite3.Error):
                continue
            if (ans and ans["message"]==item["message"] and
                    sources[state["run"]][0]==(digests or {}).get(item["id"]) and
                    sources[state["run"]][2]==item["text"]):
                visible.append(item)
    return dict(inputs=lines, excerpts=visible,
                status="incomplete" if incomplete or len(visible)!=len(recent) else "ok")
