"""One supervised handoff trial in a new, single-thread T3 project (source tree)."""
import argparse
import json
from pathlib import Path
from time import monotonic, sleep

from zstack.__main__ import sync
from zstack.local_t3 import _open
from zstack.runtime import apply
from zstack.plan import encode, key
from zstack.intake import _unique


def requested(t3, tid, order):
    """Only an exact, successful station command may request the preapproved ticket."""
    command = "python3 -B relay.py dispatch " + key(order["task"]) + " " + key(order["worker"])
    expected = encode(dict(request=order, pending=True))
    with _open(t3) as conn:
        for (body,) in conn.execute("""
            SELECT i.payload_json FROM orchestration_v2_projection_turn_items i
            JOIN orchestration_v2_projection_runs r
              ON i.thread_id=r.thread_id AND i.run_id=r.run_id
            WHERE i.thread_id=? AND i.type='command_execution' AND i.status='completed'
              AND r.ordinal=1 AND r.status IN ('running','completed')
              AND length(i.payload_json)<=65536 LIMIT 100
        """, (tid,)):
            try:
                item = json.loads(body, object_pairs_hook=_unique)
                if not isinstance(item,dict) or type(item.get("exitCode")) is not int or item["exitCode"] != 0:
                    continue
                if item.get("input") not in (f"/bin/zsh -lc '{command}'", f"/bin/bash -lc '{command}'"):
                    continue
                if encode(json.loads(item["output"], object_pairs_hook=_unique)) == expected:
                    return True
            except (KeyError, AttributeError, ValueError, TypeError, RecursionError):
                continue
    return False


def locate(t3, directory, provider, opening, since):
    with _open(t3) as conn:
        rows = conn.execute("""
            SELECT t.thread_id, t.fork_run_ids_json, r.provider, t.created_at
            FROM orchestration_v2_projection_threads AS t
            JOIN projection_projects AS p ON p.project_id=t.project_id
            LEFT JOIN orchestration_v2_projection_runs AS r
              ON r.thread_id=t.thread_id AND r.ordinal=1
            WHERE p.workspace_root=? LIMIT 2
        """, (str(Path(directory).resolve(strict=True)),)).fetchall()
        if not rows:
            return
        if len(rows) != 1:
            raise ValueError("expected a dedicated project with one thread")
        tid, fork, model, created = rows[0]
        if fork not in (None, "[]") or created <= since:
            raise ValueError("expected a new non-forked thread after handoff")
        if not model:
            return
        if model != provider:
            raise ValueError("unexpected provider")
        msgs = conn.execute("""
            SELECT payload_json FROM orchestration_v2_projection_messages
            WHERE thread_id=? AND role='user' LIMIT 2
        """, (tid,)).fetchall()
        if not msgs:
            return
        entry = json.loads(msgs[0][0])
        if len(msgs) > 1 or entry.get("text") != opening or entry.get("attachments"):
            raise ValueError("unexpected input in handoff trial")
        return tid


def follow(a):
    ctx = dict(project=a.project)
    cursor, since = 0, None
    while True:
        events = apply(a.db, "history", dict(ctx, after=cursor))["events"]
        for e in events:
            if e["kind"] == "handoff" and e["epoch"] == a.epoch:
                since = e["at"]
            cursor = e["seq"]
        if len(events) < 100:
            break
    if not since:
        raise ValueError("missing handoff event")
    deadline = monotonic() + a.timeout
    while monotonic() < deadline:
        status = apply(a.db, "status", ctx)
        if (status["controller"], status["epoch"]) != (a.controller, a.epoch):
            raise ValueError("stale controller")
        card = next(x for x in status["tasks"] if x["id"] == a.task)
        tid = locate(a.t3_db, a.directory, a.provider, a.opening, since)
        if tid and a.outbox and card["state"] == "ready":
            order = dict(ctx, controller=a.controller, epoch=a.epoch, task=a.task, worker=a.worker)
            if requested(a.t3_db, tid, order):
                card = apply(a.db, "dispatch", order)["brief"]["task"]
                print("approved request received", flush=True)
        if tid and card["state"] == "running":
            if card.get("worker") != a.worker or card.get("thread", tid) != tid:
                raise ValueError("unexpected assignment")
            if not card.get("thread"):
                apply(a.db, "bind", dict(ctx, task=a.task, controller=a.controller,
                      epoch=a.epoch, attempt=card["attempt"], thread=tid))
                print("bound", tid, flush=True)
            result = sync(a.db, a.project, a.t3_db)
            if any("error" in v for v in result.values()):
                raise ValueError(str(result))
            if result.get(a.task, {}).get("state") != "running":
                print(json.dumps(result), flush=True)
                return
        elif card["state"] not in ("ready", "running"):
            raise ValueError("check task state: " + card["state"])
        sleep(0.5 if a.outbox else 2)
    raise TimeoutError("no terminal receipt within the trial window")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ["db","project","t3-db","directory","provider","controller","task","worker"]:
        cli.add_argument("--"+name, required=True)
    cli.add_argument("--epoch", required=True, type=int)
    cli.add_argument("--outbox", action="store_true")
    cli.add_argument("--opening", default="继续")
    cli.add_argument("--timeout", default=600, type=int)
    follow(cli.parse_args())
