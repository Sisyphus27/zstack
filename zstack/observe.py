"""Read a bounded T3 projection for one explicitly bound controller.

Run completion describes T3's lifecycle only. Public excerpts are unverified
context, never work receipts, state transitions or an instruction channel.
"""
import json
import hashlib
from pathlib import Path, PureWindowsPath
import re
import unicodedata

from .intake import _ACTIVE, _TERMINAL, _identifier, _truncated, _unique
from .journal import _FENCE, _root, _utc
from .local_t3 import _open

__all__ = ["observe"]

_ROUNDS, _CHILDREN, _TEXT = 8, 64, 1200
CHILD_OVERFLOW = "直接子代理超出观测上限"
_TABLE = "orchestration_v2_projection_"
_EXAMPLE = re.compile(r"示例|例子|举例|例如|比如|样例[：:]|\b(?:examples?|for instance)\b|sample:|e\.g\.", re.I)
_CODE = re.compile(r"ZSTACK\s*/\s*\d|`|<[/!a-z]|^([>{}\[\]$]|::|#!|python[3 ]|def |import |from .+ import )", re.I)
_IDENTIFIER = re.compile(r"(?<![\\`])`(\w[\w.-]{0,95})`(?!`)")


def _id(value):
    if len(_identifier(value)) > 256:
        raise ValueError("oversized T3 identifier")
    return value


def _time(value):
    normalized = _utc(value)
    if not normalized:
        raise ValueError("missing or invalid T3 timestamp")
    return normalized + "Z"


def _columns(db, name):
    return {r[1] for r in db.execute("PRAGMA table_info(" + _TABLE + name + ")")}


def _binding(db, parent, root):
    rows = db.execute("""
        SELECT t.project_id, p.workspace_root, t.created_at
        FROM orchestration_v2_projection_threads t
        JOIN projection_projects p ON p.project_id=t.project_id
        WHERE t.thread_id=? AND t.deleted_at IS NULL AND p.deleted_at IS NULL
          AND (t.fork_run_ids_json IS NULL OR t.fork_run_ids_json='[]')
          AND NOT EXISTS (SELECT 1 FROM orchestration_v2_projection_subagents s
                          WHERE s.child_thread_id=t.thread_id)
        LIMIT 2
    """, (parent,)).fetchall()
    if len(rows) != 1 or _root(rows[0][1]) != root:
        raise ValueError("unverified T3 controller or project root")
    return _id(rows[0][0]), _time(rows[0][2])


def primary_candidate_sql(db):
    """Only for discovery. An explicit binding is checked independently."""
    query = """t.thread_id NOT LIKE 'mcp:%' AND t.thread_id NOT LIKE 'thread:%'
               AND t.thread_id NOT LIKE 'workflow:%'"""
    if "payload_json" in _columns(db,"threads"):
        # Workflow steps can be separate root threads, not child agents.
        query += " AND json_extract(t.payload_json, '$.workflowRun') IS NULL"
    return query


def primary_threads(db, directory, maintenance=None, *, bound_parent=None):
    """Workspace-scoped lifecycle metadata, with no titles or message reads."""
    db.create_function("workspace_key",1,_root)
    db.create_function("utc",1,_utc)
    clocks = ("completed_at","updated_at","started_at","requested_at","created_at")
    columns = _columns(db,"runs")
    activity = ",".join(f"utc(r.{name})" for name in clocks if name in columns)
    latest = (f"(SELECT max(coalesce({activity},NULL)) FROM {_TABLE}runs r "
              "WHERE r.thread_id=t.thread_id)") if activity else "NULL"
    return dict(db.execute(f"""
        SELECT t.thread_id, max(coalesce(utc(t.created_at),''),coalesce({latest},''))
        FROM {_TABLE}threads t JOIN projection_projects p ON p.project_id=t.project_id
        WHERE workspace_key(p.workspace_root)=? AND p.deleted_at IS NULL
          AND t.archived_at IS NULL AND t.deleted_at IS NULL
          AND (t.fork_run_ids_json IS NULL OR t.fork_run_ids_json='[]')
          AND (t.thread_id=? OR ({primary_candidate_sql(db)} AND t.thread_id<>?))
          AND NOT EXISTS (SELECT 1 FROM {_TABLE}subagents s WHERE s.child_thread_id=t.thread_id)
    """,(_root(str(directory)),bound_parent,maintenance or "")))


def coverage(t3, directory, parent, maintenance=None):
    with _open(t3) as db:
        threads=primary_threads(db,directory,maintenance,bound_parent=parent)
    cutoff=threads.pop(parent,None)
    if not cutoff:
        return dict(coverage="unknown",unmonitored_threads=None)
    count=sum(at>cutoff for at in threads.values())
    return dict(coverage="partial" if count else "full",unmonitored_threads=count)


def _unknown(thread):
    return dict(thread=thread, run=None, status="unknown", at=None, started_at=None, completed_at=None)


def _state(thread, row, born, cutoff):
    run, ordinal, phase, requested, finished = row
    start = _time(requested)
    if start <= cutoff:
        return None
    if start < born or type(ordinal) is not int or ordinal < 0:
        raise ValueError("inconsistent T3 run metadata")
    if phase in _ACTIVE and finished is None:
        status = "running" if phase == "running" else "waiting"
        end = None
    elif phase in _TERMINAL:
        status = "completed" if phase == "completed" else "failed"
        end = _time(finished)
        if end < start:
            raise ValueError("inconsistent T3 run timestamps")
    else:
        raise ValueError("unsupported T3 run status")
    return dict(thread=thread, run=_id(run), status=status, at=end or start,
                started_at=start, completed_at=end)


def _excerpt(text, *, inline=True):
    """Keep plain public prose. Drop fenced, quoted and illustrative material."""
    if not isinstance(text, str):
        raise ValueError("missing T3 final answer")
    lines, fence, example, block = [], None, False, None
    for line in text.splitlines():
        plain = line.strip()
        if block:
            if block in plain.casefold():
                block = None
            continue
        marker = _FENCE.fullmatch(line)
        if marker:
            kind, rest = marker.groups()
            if fence is None:
                fence = kind
            elif kind.startswith(fence) and not rest.strip():
                fence = None
            continue
        if fence is not None:
            continue
        if not plain:
            example = False
            continue
        if plain.casefold().startswith(("<!--", "<pre", "<code", "<script")):
            end = next(end for start, end in (("<!--", "-->"), ("<pre", "</pre>"),
                                               ("<code", "</code>"), ("<script", "</script>"))
                       if plain.casefold().startswith(start))
            block = None if end in plain.casefold() else end
            continue
        if plain.startswith("{") or re.match(r"ZSTACK/\d+\s+\{", plain, re.I):
            block = None if "}" in plain else "}"
            continue
        if _EXAMPLE.search(plain):
            example = True
        if inline and "`" in plain:
            # Keep names embedded in prose, never standalone code or commands.
            # Unpaired and non-identifier spans still hit _CODE below.
            if not re.search(r"[^\W\d_]", _IDENTIFIER.sub("", plain)):
                continue
            plain = _IDENTIFIER.sub(r"\1", plain)
        if example or line.startswith(("    ", "\t")) or _CODE.search(plain):
            continue
        if not plain.isprintable():
            # Normalize only space separators in the excerpt. The source digest
            # still covers the original text, including its exact spacing.
            plain = "".join(" " if unicodedata.category(c) == "Zs" else c for c in plain)
            if not plain.isprintable():
                raise ValueError("invalid T3 final answer")
        lines.append(plain)
    prose = "\n".join(lines)
    return prose[:_TEXT], len(prose) > _TEXT


def _payload(raw, state):
    data = json.loads(raw, object_pairs_hook=_unique)
    if (not isinstance(data, dict) or _truncated(data)
            or data.get("sourceThreadId", state["thread"]) != state["thread"]
            or data.get("threadId", state["thread"]) != state["thread"]
            or data.get("runId", state["run"]) != state["run"]
            or data.get("phase", "final_answer") != "final_answer"
            or data.get("role", "assistant") != "assistant"):
        raise ValueError("invalid T3 final answer provenance")
    return data


def _acp_final(db, state, item, ordinal, body):
    """The ACP adapter has no phase. Require an independent, matching terminal item.

    A missing phase in a different provider, a later tool, or a nested response
    never qualifies. This is observation only, not a delivery or verification.
    """
    if (item.get("type") != "assistant_message" or item.get("status") != "completed"
            or item.get("streaming") is not False or item.get("parentItemId") is not None
            or item.get("nativeItemRef", {}).get("driver") != "antigravity"
            or item.get("threadId") != state["thread"] or item.get("runId") != state["run"]
            or body.get("threadId") != state["thread"] or body.get("runId") != state["run"]
            or body.get("id") != item["messageId"] or body.get("creationSource") != "provider"
            or body.get("role") != "assistant" or body.get("streaming") is not False
            or item.get("text") != body.get("text") or not item.get("nodeId")
            or item["nodeId"] != body.get("nodeId") or not item.get("providerThreadId")):
        return False
    row=db.execute("""
        SELECT 1 FROM orchestration_v2_projection_runs r
        JOIN orchestration_v2_projection_nodes n USING(thread_id,run_id)
        WHERE r.thread_id=? AND r.run_id=? AND r.provider='antigravity'
          AND r.status='completed' AND r.provider_thread_id=?
          AND n.node_id=? AND n.kind='assistant_message' AND n.status='completed'
          AND n.root_node_id=json_extract(r.payload_json,'$.rootNodeId')
          AND NOT EXISTS (
              SELECT 1 FROM orchestration_v2_projection_turn_items x
              WHERE x.thread_id=r.thread_id AND x.run_id=r.run_id AND x.ordinal>?
                AND (x.type!='checkpoint' OR x.status!='completed'))
        LIMIT 2""", (state["thread"],state["run"],item["providerThreadId"],
                      item["nodeId"],ordinal)).fetchall()
    return len(row)==1


def _display(prose):
    # Render a safe excerpt without changing the legacy projection.
    return 2, re.sub(r"(?m)^#{1,6} +", "", prose)


def _answer(db, state, sent, sources=None):
    # Select the last assistant item first. Never fall back to an earlier
    # message if the last one is streaming, corrected or has ambiguous links.
    params = (state["thread"], state["run"])
    rows = db.execute("""
        SELECT ordinal,
               CASE WHEN status='completed' AND length(CAST(payload_json AS BLOB))<=65536
                         AND json_valid(payload_json)
                    THEN CASE WHEN json_extract(payload_json,'$.phase')='final_answer'
                              THEN payload_json
                              WHEN json_type(payload_json,'$.phase') IS NULL
                                AND json_extract(payload_json,'$.nativeItemRef.driver')='antigravity'
                                THEN payload_json
                              WHEN json_extract(payload_json,'$.phase') IN ('analysis','commentary','progress')
                              THEN '' END END
        FROM orchestration_v2_projection_turn_items
        WHERE thread_id=? AND run_id=? AND type='assistant_message'
        ORDER BY ordinal DESC LIMIT 2
    """, params).fetchall()
    if not rows or rows[0][1] == "":
        return None
    ordinal, item = rows[0]
    if (type(ordinal) is not int or ordinal < 0 or item is None
            or len(rows) == 2 and rows[1][0] == ordinal):
        raise ValueError("ambiguous T3 public message")
    data = _payload(item, state)
    message = _id(data.get("messageId"))
    rows = db.execute(f"""
        SELECT {sent}, CASE WHEN role='assistant' AND streaming=0
                                  AND length(CAST(payload_json AS BLOB))<=262144
                             THEN payload_json END
        FROM orchestration_v2_projection_messages
        WHERE thread_id=? AND run_id=? AND message_id=? LIMIT 2
    """, (*params, message)).fetchall()
    if len(rows) != 1 or rows[0][1] is None:
        raise ValueError("incomplete T3 public message")
    created, raw = rows[0]
    if created is not None and not state["started_at"] <= _time(created) <= state["completed_at"]:
        raise ValueError("inconsistent T3 public message time")
    body = _payload(raw, state)
    if "phase" not in data and not _acp_final(db,state,data,ordinal,body):
        raise ValueError("unconfirmed terminal ACP message")
    if body.get("messageId", message) != message:
        raise ValueError("conflicting T3 message identity")
    raw_text = body.get("text")
    text, truncated = _excerpt(raw_text)
    if sources is not None:
        digest=hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        sources[state["run"]]=(digest,*_display(text))
        # _capture compares z_turns.body byte-for-byte. Preserve its original
        # projection even when the new display recovers more of the same reply.
        # Empty legacy projections never had a row and may now be captured.
        if "`" in raw_text:
            legacy, clipped = _excerpt(raw_text, inline=False)
            if legacy:
                text, truncated = legacy, clipped
    if not text:
        return None
    return dict(thread=state["thread"], run=state["run"], message=message, at=state["completed_at"],
                text=text, truncated=truncated, verified=False)


def _activity(db, state, events, issues):
    # No payloads. The (run_id, sequence) index bounds this lookup even
    # when the thread has years of history. Silence cannot imply failure.
    if not events or state["status"] != "running" or not state["run"]:
        return
    row = db.execute("""SELECT occurred_at FROM orchestration_v2_events
                        WHERE thread_id=? AND run_id=? ORDER BY sequence DESC LIMIT 1""",
                     (state["thread"], state["run"])).fetchone()
    if row:
        try:
            at = _time(row[0])
            if at < state["started_at"]:
                raise ValueError("event before run")
            state["at"] = max(at, state["at"])
        except ValueError:
            issues.add("运行中轮次的活动时间无法核实")


def _snapshot(row):
    # Only lifecycle metadata, including the run identity and duplicate count.
    # Do not assume T3 advances updated_at on every correction.
    if any(v is not None and type(v) not in (str, int) for v in row):
        return None
    return hashlib.sha256(json.dumps(row, separators=(",", ":")).encode()).hexdigest()


def _direct(db, project, parent, start, cutoff, snapshots):
    # First bound by delegation and project. Filter by activation *before*
    # applying the cap, admitting a new run in a pre-existing child thread.
    columns = _columns(db, "subagents")
    names = ("status", "completion_delivery_state", "run_id", "started_at", "updated_at", "completed_at")
    names += (next((n for n in ("delegation_id", "subagent_id") if n in columns), None),)
    fields = ", ".join("s."+name if name in columns else "NULL" for name in names)
    # T3 projects provider-native activity under the parent's run. Its ID
    # identifies the owner, never a run of the child.
    native = "NULL"
    if {"origin", "run_id"} <= columns:
        native = f"""CASE WHEN s.origin='provider_native' THEN
                      (SELECT max(utc(owner.{start})) FROM orchestration_v2_projection_runs owner
                       WHERE owner.thread_id=s.thread_id AND owner.run_id=s.run_id
                       HAVING count(*)=1)
                     END"""
    # Recheck all active and changed children before spending any of the page
    # on unchanged terminal rows. Only a committed prior poll can cover a row.
    def covered(*row):
        prior = snapshots.get(row[0]) if snapshots else None
        return int(bool(prior and prior == _snapshot(row)))

    db.create_function("covered", 16, covered)
    return db.execute(f"""
        WITH direct(child,born,phase,delivery,owner,started,updated,finished,delegated,native) AS (
            SELECT s.child_thread_id, t.created_at, {fields}, {native}
            FROM orchestration_v2_projection_subagents s
            LEFT JOIN orchestration_v2_projection_threads t
              ON t.thread_id=s.child_thread_id AND t.project_id=? AND t.deleted_at IS NULL
             AND (t.fork_run_ids_json IS NULL OR t.fork_run_ids_json='[]')
            WHERE s.thread_id=?
        ), ranked AS (
            SELECT *, rank() OVER (PARTITION BY child
                      ORDER BY utc(started) DESC, utc(updated) DESC) AS rank FROM direct
        ), latest AS (
            SELECT d.child, d.born, d.phase, d.delivery, d.owner, d.started, d.updated, d.finished, d.delegated,
                   d.native,r.run_id, r.ordinal, r.status, r.{start} AS requested, r.completed_at,
                   count(*) OVER (PARTITION BY d.child) AS copies
            FROM ranked d
            LEFT JOIN orchestration_v2_projection_runs r
              ON d.born IS NOT NULL AND r.thread_id=d.child AND r.ordinal=(
                  SELECT max(last.ordinal) FROM orchestration_v2_projection_runs last
                  WHERE last.thread_id=d.child)
            WHERE d.rank=1 AND (utc(d.born)>? OR utc(d.started)>? OR utc(r.{start})>?)
        )
        SELECT *, covered(child,born,phase,delivery,owner,started,updated,finished,delegated,
                          native,run_id,ordinal,status,requested,completed_at,copies) AS seen
        FROM latest
        ORDER BY seen,
                 CASE WHEN status IN ('running','waiting','queued','preparing','starting')
                        OR phase IN ('running','waiting','queued','preparing','starting')
                        OR delivery IN ('pending','queued') THEN 0 ELSE 1 END,
                 coalesce(utc(completed_at), utc(finished), utc(requested),
                          utc(started), utc(born)) DESC, child
        LIMIT ?
    """, (project, parent, cutoff[:-1], cutoff[:-1], cutoff[:-1], _CHILDREN + 1)).fetchall()


def _delegation(state, phase, delivery, started, updated, finished, cutoff, native_floor):
    # A later conversation in the same child thread cannot repair a failed
    # or disposed delegation. Only the lifecycle of this assignment counts.
    start, update, end = (_time(v) if v is not None else None for v in (started, updated, finished))
    if start and end and end < start:
        raise ValueError("inconsistent delegation timestamps")
    if native_floor and phase == "completed" and state["delegation_id"]:
        # T3 can truncate native starts to whole seconds. A fractional start
        # must actually follow both thread creation and the owner's request.
        if (not start or start <= cutoff or not end or end < native_floor
                or start < native_floor and start != native_floor[:19]+".000000Z"
                or update and update < end):
            raise ValueError("inconsistent native lifecycle")
        state.update(status="completed", started_at=start, completed_at=end, at=end)
    if any(flag in _TERMINAL and flag != "completed" for flag in (phase,delivery)):
        state.update(status="failed", started_at=start, completed_at=end, at=end or update)
    elif (delivery not in (None,"acknowledged","delivered","pending","queued")
          or start and state["completed_at"] and state["completed_at"] < start):
        state.update(status="unknown", started_at=start, completed_at=end, at=end or update)
    elif phase in _ACTIVE and state["status"] == "unknown" and start and start > cutoff:
        if end or update and update < start:
            raise ValueError("invalid active delegation")
        state.update(status="running" if phase == "running" else "waiting",
                     started_at=start, at=update or start)
    elif state["status"] == "completed" and (phase in _ACTIVE or delivery in ("pending","queued")):
        state.update(status="waiting", completed_at=None, at=max(update or "", state["at"]))
    elif state["status"] == "completed" and (phase not in (None, "completed")
            or end and state["started_at"] > end):
        state.update(status="unknown", completed_at=None, at=None)
    elif state["status"] == "running" and phase in _ACTIVE and update:
        state["at"] = max(update, state["at"])


def _between(db, state, prior, born, start, cutoff):
    """Recover bounded lifecycle changes only. Never reuse today's delivery for an older turn."""
    ordinal = state.get("ordinal")
    if ordinal is None:
        return
    if prior and ordinal == prior[0] and state["run"] == prior[1]:
        return
    if not prior and ordinal <= 1:
        return
    low = prior[0] if prior else 0
    rows = db.execute(f"""SELECT run_id,ordinal,status,{start},completed_at
        FROM orchestration_v2_projection_runs
        WHERE thread_id=? AND ordinal>=? AND ordinal<? ORDER BY ordinal DESC LIMIT ?""",
        (state["thread"],low,ordinal,_ROUNDS+1)).fetchall()
    expected = ordinal - 1
    history = []
    seen = {state["run"]}
    for row in rows:
        if row[1] != expected or len(history) >= _ROUNDS:
            break
        if not prior and (_utc(row[3]) or "Z") <= cutoff[:-1]:
            expected = 0
            break
        try:
            earlier = _state(state["thread"],row,born,cutoff)
        except (TypeError, ValueError):
            break
        if not earlier or earlier["run"] in seen or (
                prior and expected == low and earlier["run"] != prior[1]):
            break
        seen.add(earlier["run"])
        history.append(dict(earlier, ordinal=expected))
        expected -= 1
    if expected >= (low if prior else 1) or prior and ordinal <= low:
        state["gap"] = True
    state["history"] = history[::-1]


def _children(db, parent, project, start, cutoff, events, issues, cursors, snapshots=None):
    rows = _direct(db, project, parent, start, cutoff, snapshots)
    if len(rows) > _CHILDREN and not rows[-1][-1]:
        issues.add(CHILD_OVERFLOW)
    children, seen = [], set()
    for record in rows[:_CHILDREN]:
        child, created, phase, delivery, owner, started, updated, finished, delegated, owner_start, *row = record[:-1]
        if child == parent or created is None:
            issues.add("子代理项目归属未核实")
            continue
        if child in seen:
            continue
        try:
            _id(child)
            seen.add(child)
            born = _time(created)
            if row.pop() != 1:
                raise ValueError("ambiguous child run")
            state = _state(child, row, born, cutoff) if row[0] is not None else None
            state = state or _unknown(child)
            if any(v is not None and not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}", v)
                   for v in (phase, delivery)):
                raise ValueError("invalid delegation metadata")
            state.update(delegation=phase, delivery=delivery, parent_run=_id(owner) if owner is not None else None,
                         delegation_id=_id(delegated) if delegated is not None else None,
                         ordinal=row[1] if state["run"] else None)
            # Only the provider-native projection with a unique owner supplies this timestamp.
            if owner_start:
                state["provider_native"] = True
            if cursors is not None:
                _between(db, state, cursors.get(child), born, start, cutoff)
                if state.get("gap"):
                    issues.add("子代理轮次窗口有缺口，须核对原回执")
            native_floor = None
            if owner_start and all(value is None for value in row):
                native_floor = max(born, owner_start+"Z")
            try:
                _delegation(state, phase, delivery, started, updated, finished, cutoff, native_floor)
            except ValueError:
                if not native_floor:
                    raise
                # A withdrawn native timestamp must invalidate the same
                # assignment, not leave an accepted result beside a new one.
                state.update(_unknown(child))
            _activity(db, state, events, issues)
            if state["status"] == "unknown":
                issues.add("子代理缺少可靠轮次证据")
            elif (cursors is not None and state["status"] in ("completed","failed")
                  and not state.get("gap") and (row[2] in _TERMINAL or native_floor) and phase not in _ACTIVE
                  and delivery not in ("pending","queued")):
                state["snapshot"] = _snapshot(record[:-1])
            children.append(state)
        except (ValueError, TypeError):
            issues.add("子代理状态或时间无法核实")
            if child in seen:
                children.append(dict(_unknown(child), delegation=None, delivery=None, parent_run=None))
    return children, len(rows) > _CHILDREN


def observe(path, directory, parent, *, since, child_cursors=None, child_snapshots=None, sources=None):
    """Observe only post-activation runs, in one read-only SQLite snapshot."""
    _id(parent)
    cutoff = _time(since)
    if not PureWindowsPath(str(directory)).is_absolute():
        directory = Path(directory).expanduser().resolve()
    root = _root(str(directory))
    if not root:
        raise ValueError("invalid observation root")
    issues = set()
    result = dict(parent=_unknown(parent), children=[], excerpts=[], more=False)
    with _open(path) as db:
        project, born = _binding(db, parent, root)
        db.create_function("utc", 1, _utc)
        events = {"thread_id", "run_id", "occurred_at", "sequence"} <= {
            r[1] for r in db.execute("PRAGMA table_info(orchestration_v2_events)")}
        columns = _columns(db, "runs")
        start = next((n for n in ("requested_at", "started_at", "created_at") if n in columns), None)
        if not start:
            raise ValueError("missing T3 run timestamps")
        runs = f"""SELECT run_id,ordinal,status,{start},completed_at
                   FROM orchestration_v2_projection_runs
                   WHERE thread_id=? ORDER BY ordinal DESC LIMIT ?"""
        sent = "created_at" if "created_at" in _columns(db, "messages") else "NULL"
        rows = db.execute(runs, (parent, _ROUNDS + 1)).fetchall()
        result["window"] = []
        result["more"] = len(rows) > _ROUNDS and (_utc(rows[-1][3]) or "") > cutoff[:-1]
        for index, row in enumerate(rows[:_ROUNDS]):
            if any(other != index and (r[1] == row[1] or r[0] == row[0])
                   for other, r in enumerate(rows)):
                issues.add("主线程轮次重复")
                continue
            try:
                state = _state(parent, row, born, cutoff)
                if not state:
                    continue
                result["window"].append(state["run"])
                # A late child can finish just before a new parent wakes up.
                # Its completion still belongs to the current observed window.
                if not result.get("window_start") or state["started_at"] < result["window_start"]:
                    result["window_start"] = state["started_at"]
                if index == 0:
                    result["parent"] = state
                    _activity(db, state, events, issues)
                if state["status"] == "completed":
                    answer = _answer(db, state, sent, sources)
                    if answer:
                        result["excerpts"].append(answer)
            except (ValueError, TypeError, RecursionError):
                issues.add("主线程轮次或最终答复无法核实")
        result["excerpts"].reverse()
        result["children"], result["child_page_truncated"] = _children(
            db, parent, project, start, cutoff, events, issues, child_cursors, child_snapshots)
    return dict(result, status="degraded" if issues else "ok", issues=sorted(issues))
