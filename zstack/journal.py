"""Replay voluntary handoffs from a local T3 project. Notes are claims, never actions."""
from collections import deque
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath, PureWindowsPath

from .intake import _identifier, _unique
from .local_t3 import _open
from .plan import encode, key

__all__ = ["read"]

_PREFIX = "ZSTACK/3 "
_LIMITS = {"base": 128, "finding": 320, "next": 320, "method": 96}

# Filter by workspace before inspecting message data. No user, reasoning,
# tool, pending or rolled-back text is part of the replay.
_MESSAGES = """
SELECT t.thread_id, i.ordinal, m.message_id, frames(json_extract(m.payload_json, '$.text'))
FROM projection_projects p
CROSS JOIN orchestration_v2_projection_threads t ON t.project_id=p.project_id
CROSS JOIN orchestration_v2_projection_runs r ON r.thread_id=t.thread_id
CROSS JOIN orchestration_v2_projection_turn_items i
  ON i.thread_id=t.thread_id AND i.run_id=r.run_id
CROSS JOIN orchestration_v2_projection_messages m
  ON m.thread_id=t.thread_id AND m.run_id=r.run_id
 AND m.message_id=CASE WHEN json_valid(i.payload_json)
                       THEN json_extract(i.payload_json, '$.messageId') END
WHERE same_root(p.workspace_root) AND p.deleted_at IS NULL AND t.deleted_at IS NULL
 AND (t.fork_run_ids_json IS NULL OR t.fork_run_ids_json='[]')
 AND utc(t.created_at)>:since AND r.status='completed' AND utc(r.completed_at)>:since
 AND i.type='assistant_message' AND i.status='completed'
 AND CASE WHEN json_valid(i.payload_json)
          THEN coalesce(json_extract(i.payload_json,'$.phase'),'') IN ('','commentary','final_answer') END
 AND m.role='assistant' AND m.streaming=0
 AND CASE WHEN length(CAST(m.payload_json AS BLOB)) <= 4194304 AND json_valid(m.payload_json)
          THEN json_type(m.payload_json, '$.text')='text'
           AND instr(json_extract(m.payload_json, '$.text'), 'ZSTACK/3 ') END
ORDER BY utc(r.completed_at), t.thread_id, r.ordinal, i.ordinal, m.message_id
"""


def _root(value):
    if not isinstance(value, str):
        return None
    win = PureWindowsPath(value)
    if win.is_absolute():
        return str(win).casefold()
    posix = PurePosixPath(value)
    return str(posix) if posix.is_absolute() else None


def _utc(value):
    if isinstance(value, str) and value.endswith("Z"):
        try:
            # SQLite's time functions round to milliseconds. Preserve the
            # deployment boundary even when the two clocks differ in precision.
            return datetime.fromisoformat(value[:-1]).isoformat(timespec="microseconds")
        except ValueError:
            pass
    return None


def _frames(text):
    if not isinstance(text, str):
        return ""
    return "\n".join(line for line in text.split("\n") if line.startswith(_PREFIX))


def _parse(line, cursor, online):
    if len(line) > 8192:
        raise ValueError("交接行过长")
    try:
        entry = json.loads(line[len(_PREFIX):], object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError("交接 JSON 无效") from None
    if not isinstance(entry, dict) or entry.keys() != _LIMITS.keys():
        raise ValueError("交接字段不完整或多余")
    for name, limit in _LIMITS.items():
        value = entry[name]
        if name == "method" and value == "":
            continue
        if (not isinstance(value, str) or not value.isprintable()
                or not value.strip() or len(value) > limit):
            raise ValueError(f"交接字段 {name} 无效")
    if entry["base"] != cursor:
        raise ValueError("交接游标已过期")
    if entry["method"] and key(entry["method"]) not in online:
        raise ValueError("方法不在可用线上集合中")
    return entry


def read(t3, directory, since, base, online):
    """Rebuild the cursor from the current projection, without persisting anything."""
    if not PureWindowsPath(str(directory)).is_absolute():
        directory = Path(directory).expanduser().resolve()
    root = _root(str(directory))
    cutoff = _utc(since)
    if not cutoff or not root or len(_identifier(base)) > _LIMITS["base"]:
        raise ValueError("invalid journal deployment")
    cursor, count = base, 0
    notes, issues = deque(maxlen=5), deque(maxlen=5)
    with _open(t3) as db:
        db.create_function("same_root", 1, lambda path: _root(path) == root)
        db.create_function("utc", 1, _utc)
        db.create_function("frames", 1, _frames)
        for thread, ordinal, message, lines in db.execute(_MESSAGES, {"since": cutoff}):
            for line in lines.split("\n"):
                if not line:
                    continue
                try:
                    entry = _parse(line, cursor, online)
                    _identifier(thread)
                    _identifier(message)
                    if type(ordinal) is not int or ordinal < 0:
                        raise ValueError("交接来源无效")
                except ValueError as exc:
                    issues.append(str(exc))
                    continue
                cursor = sha256(encode([thread, message, entry]).encode()).hexdigest()[:16]
                del entry["base"]
                notes.append(dict(entry, source=f"t3:{thread}:{ordinal}"))
                count += 1
    return dict(cursor=cursor, notes=list(notes), issues=list(issues), count=count)
