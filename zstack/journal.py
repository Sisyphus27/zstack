"""Read-only T3 discussion candidates. Replay never authorizes actions."""
from bisect import bisect_right
from collections import deque
from datetime import datetime
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re

from .intake import _identifier, _truncated, _unique
from .local_t3 import _open
from .plan import encode, key

__all__ = ["read"]

_PREFIX = "ZSTACK/3 "
_LIMITS = {"base": 128, "finding": 320, "next": 320, "method": 96}
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z")

# Choose the last assistant item before checking phase, status, message linkage
# or text. An interrupted/corrected final cannot revive an earlier example.
_MESSAGES = """
SELECT utc(r.completed_at), t.thread_id, i.ordinal, m.message_id,
       utc(t.created_at), {start}, {sent},
       CASE WHEN count(*)=1 AND length(CAST(m.payload_json AS BLOB)) <= 4194304
              AND CASE WHEN json_valid(i.payload_json)
                       THEN json_extract(i.payload_json,'$.phase')='final_answer' END
            THEN frame(t.thread_id,i.payload_json,m.payload_json) ELSE '' END
FROM projection_projects p
CROSS JOIN orchestration_v2_projection_threads t ON t.project_id=p.project_id
CROSS JOIN orchestration_v2_projection_runs r ON r.thread_id=t.thread_id
CROSS JOIN orchestration_v2_projection_turn_items i
  ON i.thread_id=t.thread_id AND i.run_id=r.run_id
LEFT JOIN orchestration_v2_projection_messages m
  ON m.thread_id=t.thread_id AND m.run_id=r.run_id
 AND m.message_id=CASE WHEN json_valid(i.payload_json)
                       THEN json_extract(i.payload_json, '$.messageId') END
WHERE same_root(p.workspace_root) AND p.deleted_at IS NULL AND t.deleted_at IS NULL
 AND (t.fork_run_ids_json IS NULL OR t.fork_run_ids_json='[]')
 AND NOT EXISTS (SELECT 1 FROM orchestration_v2_projection_subagents s
                 WHERE s.child_thread_id=t.thread_id)
 AND r.status='completed' AND utc(r.completed_at)>:since
 AND i.type='assistant_message' AND i.status='completed'
 AND i.ordinal=(SELECT max(last.ordinal) FROM orchestration_v2_projection_turn_items last
                WHERE last.thread_id=t.thread_id AND last.run_id=r.run_id
                  AND last.type='assistant_message')
 AND CASE WHEN json_valid(i.payload_json)
          THEN coalesce(json_extract(i.payload_json,'$.phase'),'') IN ('','final_answer')
          ELSE 1 END
 AND (m.message_id IS NULL OR (m.role='assistant' AND m.streaming=0))
GROUP BY t.thread_id, r.run_id
ORDER BY utc(r.completed_at), t.thread_id, r.ordinal, i.ordinal, m.message_id
"""


def _messages(db):
    # Only known column names enter the query. Older projections may have
    # no run clock. A dated opening request can establish the turn boundary
    # without reading any user content. A reply timestamp alone cannot.
    run = {row[1] for row in db.execute("PRAGMA table_info(orchestration_v2_projection_runs)")}
    msg = {row[1] for row in db.execute("PRAGMA table_info(orchestration_v2_projection_messages)")}
    clocks = ["r." + name for name in ("requested_at", "created_at", "started_at") if name in run]
    if "created_at" in msg:
        clocks.append("""(SELECT min(utc(u.created_at)) || 'Z'
                         FROM orchestration_v2_projection_messages u
                         WHERE u.thread_id=t.thread_id AND u.run_id=r.run_id AND u.role='user')""")
    start = "coalesce(" + ",".join(clocks + ["NULL"]) + ")" if clocks else "NULL"
    sent = "m.created_at" if "created_at" in msg else "NULL"
    return _MESSAGES.format(start=start, sent=sent)


def _root(value):
    if not isinstance(value, str):
        return None
    win = PureWindowsPath(value)
    if win.is_absolute():
        return str(win).casefold()
    posix = PurePosixPath(value)
    return str(posix) if posix.is_absolute() else None


def _utc(value):
    if isinstance(value, str) and _TIME.fullmatch(value):
        try:
            # SQLite time functions round to milliseconds.
            seconds, _, fraction = value[:-1].partition(".")
            return datetime.fromisoformat(seconds).isoformat() + "." + fraction.ljust(6, "0")
        except ValueError:
            pass
    return None


def _frame(thread, item, message):
    """Return None for ordinary output, '' for uncertain provenance, or one line."""
    try:
        item = json.loads(item, object_pairs_hook=_unique)
        message = json.loads(message, object_pairs_hook=_unique)
        for data in (item, message):
            if (not isinstance(data, dict) or data.get("sourceThreadId", thread) != thread
                    or data.get("phase", "final_answer") != "final_answer" or _truncated(data)):
                return ""
        text = message.get("text")
        if not isinstance(text, str):
            return ""
    except (ValueError, TypeError, RecursionError):
        return ""
    if _PREFIX not in text:
        return None
    lines = text.rstrip(" \t\r\n").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    last = lines.pop()
    if not last.startswith(_PREFIX):
        return None
    fence = None
    for line in lines:
        match = _FENCE.fullmatch(line)
        if match:
            marker, rest = match.groups()
            if fence is None:
                fence = marker
            elif marker.startswith(fence) and not rest.strip():
                fence = None
    if fence is not None:
        return None
    # Bound the data SQLite must sort, including deliberately oversized lines.
    try:
        last[:8193].encode()
    except UnicodeError:
        return ""
    return last[:8193]


def _parse(line, online):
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
    if entry["method"] and key(entry["method"]) not in online:
        raise ValueError("方法不在可用线上集合中")
    return entry


def _methods(online):
    # Legacy callers supply one set. A project with edits can supply the
    # immutable activation set, eligibility changes by UTC time, and today's
    # selection. The latter is for display only, never cursor reconstruction.
    if not isinstance(online, dict):
        return online, lambda start, end: online
    if "current" not in online or "at_activation" not in online:
        raise ValueError("missing journal method sets")
    changes = {}
    for timestamp, methods in online.get("timeline", {}).items():
        when = _utc(timestamp)
        if not when or when in changes:
            raise ValueError("invalid journal method timeline")
        changes[when] = methods
    times = sorted(changes)
    sets = [online["at_activation"]] + [changes[time] for time in times]

    def eligible(start, end):
        # With only a new thread's birth as a lower bound, require the method
        # to have remained available throughout the possible start interval.
        first, last = bisect_right(times, start), bisect_right(times, end)
        if first == last:
            return sets[first]
        return set(sets[first]).intersection(*sets[first + 1:last + 1])

    return online["current"], eligible


def _candidate(row, cutoff, eligible):
    done, thread, ordinal, message, born, start, sent, line = row
    if line is None:
        return None
    if not line:
        raise ValueError("无法核实最终答复来源或完整性")
    _identifier(thread)
    _identifier(message)
    exact = start is not None
    start = _utc(start) if exact else born
    if (type(ordinal) is not int or ordinal < 0 or not born or not start
            or not born <= start <= done or start <= cutoff
            or (sent is not None and not start <= (_utc(sent) or "") <= done)):
        raise ValueError("无法核实激活后的新轮次")
    entry = _parse(line, eligible(start, start if exact else done))
    # Keep the v10 digest independent of annotations and the selected task.
    target = sha256(encode([thread, message, entry]).encode()).hexdigest()[:16]
    parent = entry.pop("base")
    return parent, target, dict(entry, source=f"t3:{thread}:{ordinal}")


def read(t3, directory, since, base, online):
    """Rebuild the cursor from a single read-only snapshot, with no durable state."""
    if not PureWindowsPath(str(directory)).is_absolute():
        directory = Path(directory).expanduser().resolve()
    root = _root(str(directory))
    cutoff = _utc(since)
    if not cutoff or not root or len(_identifier(base)) > _LIMITS["base"]:
        raise ValueError("invalid journal deployment")
    current, eligible = _methods(online)
    cursor, count = base, 0
    notes, issues = deque(maxlen=5), deque(maxlen=5)
    consumed = set()
    with _open(t3) as db:
        db.create_function("same_root", 1, lambda path: _root(path) == root)
        db.create_function("utc", 1, _utc)
        db.create_function("frame", 3, _frame)
        rows = db.execute(_messages(db), {"since": cutoff})
        for _, group in groupby(rows, key=lambda row: row[0]):
            # Equal completion times do not establish order. Follow only
            # unique links, never break a tie with a thread's lexical ID.
            pending = {}
            for row in group:
                try:
                    candidate = _candidate(row, cutoff, eligible)
                except ValueError as exc:
                    issues.append(str(exc))
                    continue
                if candidate:
                    parent, target, note = candidate
                    pending[parent] = None if parent in pending else (target, note)
            while cursor in pending and pending[cursor] is not None:
                target, note = pending.pop(cursor)
                consumed.add(cursor)
                cursor = target
                if note["method"] and note["method"] not in current:
                    note["method_status"] = "historical"
                notes.append(note)
                count += 1
            if cursor in pending:
                issues.append("同一时刻存在并发交接，无法判定先后")
                break
            if pending.keys() & consumed:
                issues.append("交接游标已过期")
            if pending.keys() - consumed:
                issues.append("交接历史断链，缺少可核对的前序记录")
                break
    return dict(cursor=cursor, notes=list(notes), issues=list(issues), count=count,
                status="degraded" if issues else "ok")
