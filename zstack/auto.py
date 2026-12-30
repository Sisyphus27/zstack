"""Foreground observation of one explicitly named local-v1 project and T3 parent."""
import argparse
import json
from pathlib import Path
import sqlite3
import time
from zipfile import BadZipFile

from . import monitor
from .intake import _unique
from .plan import encode, project_key
from .project import _checked, seed
from .record import overview
from .storage import transaction
from .view import phase_lines


_ERRORS = (ValueError, OSError, sqlite3.Error, BadZipFile, KeyError, TypeError, RuntimeError)


def _local(directory):
    root = Path(directory).expanduser().resolve(strict=True)
    home = root / ".zstack"
    db, package = home / "decision.sqlite", home / "v10.pyz"
    if (home.is_symlink() or getattr(home, "is_junction", lambda: False)()
            or any(f.is_symlink() or not f.is_file() or f.stat().st_nlink != 1 for f in (db, package))):
        raise ValueError("expected a local project installation")
    config = json.loads(_checked(home / "settings.json") or b"{}", object_pairs_hook=_unique)
    project = project_key(config["project"])
    if (config.get("capture") != "local-v1" or root.name.casefold() != project.casefold()
            or seed(package)["project"] != project):
        raise ValueError("not a matching local-v1 project")
    return root, db, project


def _read(conn, project):
    row = conn.execute("SELECT body FROM projects WHERE id=?", (project,)).fetchone()
    if not row:
        raise ValueError("unknown local project")
    state = json.loads(row[0])
    if state["project"] != project:
        raise ValueError("ledger mismatch")
    current = monitor._row(conn, project, state["epoch"])
    return state, json.loads(current["binding"]) if current else {}


def prepare(directory, parent, t3_db=None):
    """Freeze the actor once. monitor.tick verifies the T3 root before first write."""
    root, db, project = _local(directory)
    with transaction(db, read=True) as conn:
        state, prior = _read(conn, project)
        if not prior:
            last = monitor._last_binding(conn, project)
            if last and last["epoch"] != state["epoch"]:
                raise ValueError("explicitly enroll the new epoch before restarting observation")
    actor = {k:state[k] for k in ("project", "controller", "epoch")}
    if t3_db is None:
        t3_db = prior.get("t3") or Path.home()/".t3"/"userdata"/"statev2.sqlite"
    # A missing since starts now, or preserves this exact binding's prior window.
    binding = monitor._prepare(db, actor, root, parent, t3_db, None,
                               guard=prior.get("guard", False),
                               required_context=prior.get("required_context"))
    return db, binding


def feedback(directory, parent, *, epoch=None):
    """Read only trusted project fields. This never acknowledges a provider callback."""
    from .context import _short
    try:
        root, db, project = _local(directory)
        with transaction(db, read=True, timeout=0.3) as conn:
            state, binding = _read(conn, project)
            if (not binding or binding["parent"] != parent or Path(binding["directory"]) != root
                    or epoch is not None and (type(epoch) is not int or epoch != state["epoch"])
                    or any(state[k] != binding[k] for k in ("controller","project","revision","epoch"))):
                return ""
            status = overview(conn, state)
        # Do not interpolate a notice: it can contain excerpts or a proposed task.
        request=status.get("request") or {}
        live=request and request.get("active",True)
        phase = (status.get("working") or {}).get("phase")
        lines = phase_lines(phase, limit=36) if phase else [
            "目标　"+_short(status["goal"])[:54], "问题　"+_short(status["question"])[:54]]
        lines.append(("本轮" if live else "旧建议待核")+"　"+_short(status["next"])[:54])
        risks = []
        if status["uncertain"]:
            risks.append("回执待核，勿重跑")
        if status["counters"] or any(r["state"] == "held" for r in status["tasks"]):
            risks.append("存在反证，核对受影响分支")
        elif status["late_counters"]:
            risks.append("旧任期反证待核")
        if status["observation"]["status"] != "ok":
            risks.append("观测不完整")
        if risks:
            lines.append("风险　"+"，".join(risks))
        return "\n".join(lines)
    except _ERRORS:
        return ""


def _poll(db, binding, interval):
    if _local(binding["directory"])[1:] != (db, binding["project"]):
        raise ValueError("local binding changed")
    try:
        return monitor.tick(db, binding, interval=interval, ingest=False)
    except ValueError:
        # The first read may precede the thread's appearance in the projection.
        # Retry only before enrollment and never re-read a new actor to do so.
        with transaction(db, read=True) as conn:
            monitor._state(conn, binding)
            if monitor._row(conn, binding["project"], binding["epoch"]):
                raise
        return dict(status="unavailable", changed=False, captured=0, children=[])


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--directory", required=True)
    cli.add_argument("--parent", required=True)
    cli.add_argument("--t3-db")
    cli.add_argument("--once", action="store_true")
    cli.add_argument("--interval", type=float, default=15)
    args = cli.parse_args(argv)
    if not 1 <= args.interval <= 3600:
        cli.error("interval must be between 1 and 3600 seconds")
    try:
        db, binding = prepare(args.directory, args.parent, args.t3_db)
        interval = args.interval
        if binding["guard"]:
            # A slower poll must not extend an existing execution freshness limit.
            with transaction(db, read=True) as conn:
                row = monitor._row(conn, binding["project"], binding["epoch"])
                interval = min(interval, row["ttl"]/4)
        previous = None
        while True:
            result = _poll(db, binding, interval)
            status = result["status"]
            if status != previous or result["changed"]:
                print(encode(dict(status=status, captured=result["captured"],
                                  children=len(result["children"]))), flush=True)
            if args.once:
                return 0 if status == "ok" else 1
            previous = status
            time.sleep(interval)
    except KeyboardInterrupt:
        return 130
    except _ERRORS:
        # Do not expose paths, project content, T3 payloads or exception details.
        print(encode(dict(status="stopped", reason="check_binding")), flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
