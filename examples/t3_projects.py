"""Reconcile explicitly approved T3 folders. Never grant trust or change a shared workflow."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples import fleet, local_hooks, t3_chat as chat, t3_research
from examples.bundle import bundle
from zstack.local_t3 import _current_input, _open
from zstack.plan import fields, project_key
from zstack.project import activate, _checked

ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, StopIteration, sqlite3.Error,
          zipfile.BadZipFile, subprocess.SubprocessError)


def inventory(home):
    with _open(home / "userdata/statev2.sqlite") as db:
        return dict(db.execute("""SELECT project_id,workspace_root FROM projection_projects
                                WHERE archived_at IS NULL AND deleted_at IS NULL"""))


def local(path):
    return path.is_absolute() and ".." not in path.parts and not path.as_posix().startswith("//")


def absolute(value):
    path = Path(value)
    if not local(path) or path != path.resolve(strict=True) or not path.is_dir():
        raise ValueError("expected existing canonical directory")
    return path


def overlaps(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def settings(home, file):
    data = chat.decode(_checked(file))
    fields(data, ("environment", "desk", "model", "effort", "runtimeMode", "roots"),
           ("parents", "default"))
    if data["environment"] != (home / "userdata/environment-id").read_text("utf8").strip():
        raise ValueError("wrong T3 environment")
    if type(data.get("default", False)) is not bool:
        raise ValueError("expected boolean default")
    for name in ("roots", "parents"):
        values = data.get(name, [])
        if not isinstance(values, list):
            raise ValueError("expected directory list")
        paths = {Path(x) for x in values}
        for path in paths:
            # A missing pre-approved directory cannot disable other projects.
            # Check existence and canonical spelling again at the actual write.
            if (not local(path) or path.parent == path
                    or path == Path.home() or overlaps(path, home)
                    or file.is_relative_to(path)):
                raise ValueError("unsafe authority directory")
        data[name] = paths
    return data


def seed(root):
    return dict(project=project_key(root.name), task="review", focus="待核实的用户问题", evidence={},
                plan=dict(goal="按用户确认的项目目标核查材料", question="哪些证据影响当前判断？",
                          scope="仅限本项目已授权的只读材料。首次确认前不推定研究目标或执行权限。",
                          hypotheses={"support": "原件支持当前判断"},
                          tasks=[dict(id="review", kind="probe", title="核对依据", hypothesis="support",
                                      expected="核实依据与缺口", requires=[], workers=["local"],
                                      checks={"rows": ["gt", 0]}, if_held="核对反例和局限")]))


def publish(path, body):
    # Stage directly beside the target. A private temp directory on Windows
    # would carry an owner-only ACL into the workflow, breaking Auto readers.
    draft = path.with_suffix("." + secrets.token_hex(12) + ".tmp")
    with draft.open("xb") as stream:
        stream.write(body.encode())
    try:
        if os.name == "nt":
            draft.rename(path)  # refuses a concurrent destination on Windows
        else:
            os.link(draft, path)
    finally:
        draft.unlink(missing_ok=True)


def install(home, root, project, config, *, apply):
    """Reserve one real directory for one ID before creating any project-owned files."""
    folder = home / "userdata/zstack-projects"
    path = chat.project_file(home, root)
    binding = folder / (path.stem + ".json")
    body = t3_research.render([project], config["model"], config["effort"], desk=config["desk"],
                              runtime_mode=config["runtimeMode"], chat_home=home,
                              default_projects=[project] if config.get("default") else [])
    command = chat.command("project-hook", "--home", str(home))
    commands = dict(codex=command, antigravity=command)
    state = root / ".zstack"
    expected = dict(root=str(root), project=project, definition=chat.digest(body), command=command)
    old = _checked(binding)
    if old is None:
        if (os.path.lexists(state) or os.path.lexists(path) or fleet.profile(root)
                or any(os.path.lexists(root / name) for name in fleet.HOOKS)):
            raise ValueError("existing installation or hooks need review")
    else:
        record = chat.decode(old)
        if "hooks" in record and record["binding"]["definition"] != expected["definition"]:
            installed = _checked(path).decode("utf8")
            t3_research.previous_name(installed, body)
            body = installed
            expected["definition"] = chat.digest(body)
        if record.get("binding", record) != expected:
            raise ValueError("registration changed; review required")
        if "hooks" in record:
            if (absolute(state) != state or record["hooks"] != hook_hashes(root)
                    or _checked(path) != body.encode() or not (state / "v10.pyz").is_file()):
                raise ValueError("installed files changed; review required")
            return chat.scope_for(home, root)
    spec = seed(root)
    # A pending reservation is not consent to merge files created during a retry.
    if any(os.path.lexists(root / name) for name in fleet.HOOKS) or fleet.profile(root):
        raise ValueError("existing installation or hooks need review")
    for name in ("AGENTS.md", "GEMINI.md"):
        local_hooks._git_guard(root, name, False)
    local_hooks.configure(root, commands, stop=True)
    if inventory(home).get(project) != str(root) or absolute(root) != root:
        raise ValueError("T3 project moved")
    if not apply:
        return None
    if old is None:
        fleet.save(binding, expected)
    if not os.path.lexists(state):
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            package = Path(tmp) / "project.pyz"
            bundle(spec, package)
            activate(package, root)
    else:
        if absolute(state) != state or not (state / "decision.sqlite").is_file():
            raise ValueError("incomplete state; review required")
        with zipfile.ZipFile(state / "v10.pyz") as z:
            if chat.decode(z.read("project.json")) != spec:
                raise ValueError("different project seed")
    (state / "t3-chat").mkdir(exist_ok=True)
    chat.inbox(root)
    with local_hooks.stage(root, commands, apply=True, stop=True, fresh=True):
        if not os.path.lexists(path):
            publish(path, body)
        if _checked(path) != body.encode():
            raise ValueError("different definition")
        scope = chat.scope_for(home, root)
        fleet.save(binding, dict(binding=expected, hooks=hook_hashes(root)))
        return scope


def hook_hashes(root):
    for name in fleet.HOOKS:
        absolute((root / name).parent)
        if _checked(root / name) is None:
            raise ValueError("missing project hook")
    return fleet.hooks(root)


def last_decision(db, thread, prefix):
    """Read only the latest completed input. Do not infer intent from its text."""
    row = _current_input(db, thread, "codex", completed=True, require_complete=True)
    if not row or row[3] != "user":
        return None
    run, _, ordinal, _, text = row
    request = chat.digest(prefix, run, ordinal, text.strip())
    return chat.foreground_record(db, thread, run, request)


def audit(home, projects, *, decisions=False):
    """Per-dialogue facts only. A project or provider note never counts as a study."""
    result = []
    with _open(home / "userdata/statev2.sqlite") as db:
        for project, scope in projects.items():
            directory = Path(scope["chat"]["roots"][project])
            for thread, provider in db.execute("""
                SELECT t.thread_id,t.provider_instance_id FROM orchestration_v2_projection_threads t
                WHERE t.project_id=? AND t.deleted_at IS NULL AND t.archived_at IS NULL
                  AND json_extract(t.payload_json,'$.workflowRun') IS NULL
                  AND (t.fork_run_ids_json IS NULL OR t.fork_run_ids_json='[]')
                  AND NOT EXISTS (SELECT 1 FROM orchestration_v2_projection_subagents s
                                  WHERE s.child_thread_id=t.thread_id)""", (project,)):
                prefix = "zc-" + chat.digest(scope["chat"]["environment"], project, thread) + "-"
                rows = db.execute("""SELECT run_id,status,workflow,version,detail FROM workflow_runs
                    WHERE parent_run_id IS NULL AND idempotency_key GLOB ?
                    AND json_extract(input_json,'$.project')=? ORDER BY started_at DESC LIMIT 1""",
                                  (prefix+"*", project)).fetchall()
                item = dict(project=project, thread=thread, provider=provider,
                            default_policy=chat.default_open(db, scope, directory, project, prefix))
                if rows:
                    rid, status, name, version, detail = rows[0]
                    item.update(runId=rid, status=status, version=version, step=detail,
                                current_definition=name == t3_research.chat_name(scope) and version == 6)
                    item["answers"] = db.execute("""SELECT count(*) FROM workflow_steps
                        WHERE run_id=? AND kind='step' AND name GLOB 'reply-[0-9]*'
                        AND status='completed'""", (rid,)).fetchone()[0]
                else:
                    item["status"] = "no_run"
                    if decisions and provider == "codex" and item["default_policy"]:
                        item["decision"] = last_decision(db, thread, prefix)
                result.append(item)
    return result


def reconcile(home, config, apply=False):
    entries = inventory(home)
    desk = absolute(entries[config["desk"]])
    shared = {}
    if os.path.lexists(home / "workflows/zstack-research.ts"):
        scope = chat.load_scope(home)
        shared = {p: scope for p in scope["projects"]}
    report, owners = {}, {}
    for project, value in entries.items():
        root = Path(value)
        if project == config["desk"]:
            report[project] = "intake"
        elif project in shared:
            report[project] = "shared"
        elif root not in config["roots"] and root.parent not in config["parents"]:
            report[project] = "outside_policy"
        else:
            try:
                absolute(root)
                if (root == Path.home() or overlaps(root, home) or overlaps(root, desk)
                        or any(overlaps(root, Path(other)) for pid, other in entries.items()
                               if pid != project and Path(other) != Path.home())):
                    raise ValueError("unsafe or overlapping project")
                scope = install(home, root, project, config, apply=apply)
                if scope is None:
                    report[project] = "eligible"
                    continue
                owners[project] = scope
                report[project] = "installed_verify_hooks"
            except ERRORS as exc:
                report[project] = "review: " + str(exc)
    return report, owners, shared


def scan(home, file):
    report, owners, shared = reconcile(home, settings(home, file), apply=True)
    return owners, dict(projects=report, folders=inventory(home), dialogs=audit(home, {**shared, **owners}))


def dispatch(home, scope, project, marker):
    try:
        chat.deliver(home, scope, project, marker)
    except ERRORS as exc:
        print("delivery unconfirmed", project, type(exc).__name__, file=sys.stderr, flush=True)


def poll(home, owners, previous, pool):
    seen = {}
    for project, scope in owners.items():
        try:
            path = chat.inbox(Path(scope["chat"]["roots"][project]))
            for marker in path.iterdir():
                identity = chat.marker_id(marker)
                if identity:
                    seen[marker] = identity
                    if previous.get(marker) != identity:
                        pool.submit(dispatch, home, scope, project, marker)
        except ERRORS as exc:
            print("inbox unavailable", project, type(exc).__name__, file=sys.stderr, flush=True)
    return seen


def watch(home, file, once=False):
    folder = home / "userdata/zstack-projects"
    for path in (folder, home / "workflows"):
        path.mkdir(exist_ok=True)
        absolute(path)
    with fleet.lock(folder, name="registration.lock"), ThreadPoolExecutor() as pool:
        if once:
            print(json.dumps(scan(home, file)[1], ensure_ascii=False))
            return
        owners, previous = {}, {}
        last = None
        next_check = 0
        pending = None
        while True:
            # Neither a slow Git preflight nor one T3 CLI call should consume
            # the short delivery window of another live conversation.
            if pending is None and time.monotonic() >= next_check:
                pending = pool.submit(scan, home, file)
            if pending is not None and pending.done():
                try:
                    owners, report = pending.result()
                except ERRORS as exc:
                    owners, report = {}, dict(suspended=type(exc).__name__, reason=str(exc))
                if report != last:
                    print(json.dumps(report, ensure_ascii=False), flush=True)
                    last = report
                pending = None
                next_check = time.monotonic() + 3
            previous = poll(home, owners, previous, pool)
            time.sleep(.4)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["list", "apply", "watch"])
    cli.add_argument("--home", required=True, type=Path)
    cli.add_argument("--policy", type=Path)
    cli.add_argument("--decisions", action="store_true", help="include last completed foreground decision")
    args = cli.parse_args()
    if args.decisions and (args.action != "list" or not args.policy):
        cli.error("--decisions requires list and --policy")
    home = absolute(args.home)
    absolute(home / "userdata")
    if args.policy is None:
        if args.action != "list":
            cli.error("apply and watch require --policy")
        print(json.dumps(dict(folders=inventory(home)), ensure_ascii=False))
        return
    file = args.policy.absolute()
    if file.resolve(strict=True) != file:
        cli.error("expected canonical policy path")
    if args.action == "list":
        report, owners, shared = reconcile(home, settings(home, file))
        print(json.dumps(dict(projects=report, folders=inventory(home),
                              dialogs=audit(home, {**shared, **owners}, decisions=args.decisions)), ensure_ascii=False))
    else:
        watch(home, file, once=args.action == "apply")


if __name__ == "__main__":
    main()
