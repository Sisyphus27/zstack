"""Bridge one verified ordinary T3 chat turn to the opt-in local research workflow.

The operator may opt named projects into research by default. The chat lead
interprets intent, but cannot supply a question, workflow ID or destination.
"""
import argparse
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples import fleet, t3_research
from zstack.intake import _unique
from zstack.local_t3 import _open, active_user_input, matches_session, parse_question
from zstack.project import DIVISION


def digest(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def project_file(home, directory):
    return home / "workflows" / ("zstack-project-" + digest(os.path.normcase(str(directory))) + ".ts")


def load_scope(home, file=None):
    file = file or home / "workflows/zstack-research.ts"
    if file.is_symlink() or file.resolve().parent != home / "workflows" or file.stat().st_nlink != 1:
        raise ValueError("unexpected definition path")
    text = file.read_text("utf8")
    header = next(line for line in text.splitlines() if line.startswith("const scope = "))
    scope = json.loads(header.removeprefix("const scope = ").removesuffix(";"), object_pairs_hook=_unique)
    model = scope["model"]
    expected = t3_research.render(scope["projects"], model["model"], model["options"][0]["value"],
                                  desk=scope["desk"], runtime_mode=scope["runtimeMode"], chat_home=home,
                                  managed_chat=scope["chat"].get("managed") is True,
                                  default_projects=scope["chat"].get("defaultProjects", ()))
    if text != expected:
        scope["_pinned"] = t3_research.previous_name(text, expected)
    return scope


def scope_for(home, directory):
    """An added project never changes the name or contents of a running definition."""
    path = project_file(home, directory)
    if not os.path.lexists(path):
        return load_scope(home)
    scope = load_scope(home, path)
    if len(scope["projects"]) != 1 or scope["chat"].get("managed"):
        raise ValueError("invalid individual definition")
    chat_project(scope, directory)
    if os.path.lexists(home / "workflows/zstack-research.ts"):
        shared = load_scope(home)
        if any(directory.is_relative_to(root) or Path(root).is_relative_to(directory)
               for root in shared["chat"]["roots"].values()):
            raise ValueError("overlapping registration")
    return scope


@dataclass(frozen=True)
class Turn:
    project: str
    prefix: str
    request: str
    question: str
    workflow: str
    run: str
    plain: bool
    # Cancelling a run changes the next opening policy, not the identity
    # of the message whose cancellation receipt we are still awaiting.
    automatic: bool = field(compare=False)
    prompt: str = field(default="", repr=False)
    foreground: bool = field(default=False, compare=False)

    @property
    def opening_mode(self):
        return "explicit-background" if self.foreground else "default"

    @property
    def key(self):
        return self.prefix + self.request

    @property
    def opening_ticket(self):
        if self.automatic:
            return digest(self.workflow, self.request, self.opening_mode)[:20]
        return self.request[:20]

    @property
    def transferable(self):
        return self.plain and len(self.question.encode()) <= 12000

    def selection(self, only):
        """Only the user can supply text. A mixed turn can select one exact passage."""
        if only is None:
            return ""
        if not self.transferable or not only.strip() or only == self.question:
            raise ValueError("expected a read-only part of this question")
        start = self.question.index(only)
        if start != self.question.rindex(only):
            raise ValueError("ambiguous excerpt")
        return f"{start}-{start+len(only)}"

    def passage(self, selection):
        if not selection:
            return self.question
        if not re.fullmatch(r"[0-9]{1,5}-[0-9]{1,5}", selection):
            raise ValueError("invalid excerpt")
        start, end = map(int, selection.split("-"))
        text = self.question[start:end]
        if self.selection(text) != selection:
            raise ValueError("stale or invalid excerpt")
        return text


def default_open(db, scope, directory, project, prefix):
    """Default only until this chat opts out or its first study ends.

    T3 is the durable record of terminated studies, even across reconfiguration.
    A local denial covers opting out before there is a study to cancel.
    """
    if project not in scope["chat"].get("defaultProjects", ()):
        return False
    if os.path.lexists(inbox(directory) / (prefix + "manual")):
        return False
    return not db.execute("""SELECT 1 FROM workflow_runs
        WHERE idempotency_key GLOB ? AND parent_run_id IS NULL
        AND status IN ('completed','cancelled','stopped','failed') LIMIT 1""",
                          (prefix + "*",)).fetchone()


def current(db, scope, directory, thread, session, *, ending=False, provider="codex", collecting=False):
    if not session or not thread or thread.startswith("workflow:"):
        raise ValueError("missing chat identity")
    if provider not in ("codex", "antigravity") or not matches_session(
            db, directory, thread, provider=provider, session=session):
        raise ValueError("different provider session")
    row = db.execute("""
        SELECT project_id, json_extract(payload_json,'$.workflowRun'), runtime_mode, interaction_mode
        FROM orchestration_v2_projection_threads WHERE thread_id=?""", (thread,)).fetchone()
    if not row or row[1] is not None or row[0] not in scope["projects"] or row[3] == "plan":
        raise ValueError("not a registered chat")
    if scope["runtimeMode"] == "auto" and row[2] not in ("auto", "full-access"):
        raise ValueError("cannot raise the permission mode")
    project = row[0]
    if directory != Path(scope["chat"]["roots"][project]):
        raise ValueError("unexpected project root")
    user = active_user_input(db, thread, ending=ending, provider=provider, collecting=collecting)
    if not user:
        raise ValueError("not a current user message")
    run, ordinal, question = user
    env = scope["chat"]["environment"]
    prefix = "zc-" + digest(env, project, thread) + "-"
    request = digest(prefix, run, ordinal, question)
    # The workflow can only accept plain text. Never forward a caption
    # without the user's attached data, including in a steered turn.
    extra = db.execute("""
        SELECT 1 FROM orchestration_v2_projection_messages
        WHERE thread_id=? AND run_id=? AND role='user' AND (
          COALESCE(json_type(payload_json,'$.attachments'),'array')!='array'
          OR json_array_length(payload_json,'$.attachments')>0
          OR json_type(payload_json,'$.linkedSender') IS NOT NULL
          OR COALESCE(json_type(payload_json,'$.context'),'array')!='array'
          OR json_array_length(payload_json,'$.context')>0
        ) LIMIT 1""", (thread, run)).fetchone()
    parsed = parse_question(question, env, thread)
    prompt, authored = parsed if parsed else (question, "")
    automatic = default_open(db, scope, directory, project, prefix)
    return Turn(project, prefix, request, authored.strip(), t3_research.chat_name(scope), run,
                not extra and parsed is not None, automatic, prompt.strip(),
                foreground=automatic and provider == "codex")


def decode(raw):
    return json.loads(raw, object_pairs_hook=_unique)


def bundle():
    return getattr(getattr(__spec__, "loader", None), "archive", None)


def managed_home(directory):
    """An archived runtime can only service its own enrolled local project."""
    from examples.daily import _inactive_bundle
    if not bundle() or _inactive_bundle(directory):
        raise ValueError("inactive chat owner")
    profile = fleet.profile(directory)
    if not profile or profile["hooks"] != fleet.hooks(directory):
        raise ValueError("missing or changed enrollment")
    database = Path(profile["t3"])
    home = database.parent.parent
    if database != home / "userdata/statev2.sqlite" or database.resolve(strict=True) != database:
        raise ValueError("unexpected database")
    return home


def chat_project(scope, directory):
    # An explicitly trusted standalone client can also ask a managed owner.
    # Only the registered owner may actually pass work to T3.
    if bundle() and not scope["chat"].get("managed"):
        raise ValueError("not enrolled for managed chat")
    (project,) = [p for p in scope["projects"] if Path(scope["chat"]["roots"][p]) == directory]
    return project


@dataclass(frozen=True)
class Run:
    id: str
    status: str
    detail: str | None
    control: str
    received: int | None = None
    selection: str = ""

    @property
    def finished(self):
        return self.status in ("completed", "cancelled", "stopped", "failed")

    def ready(self, db):
        if self.status != "waiting" or not re.fullmatch(r"next-[1-9][0-9]*", self.detail or ""):
            return False
        return bool(db.execute("""SELECT 1 FROM workflow_waits WHERE run_id=? AND name=?
                               AND signalled_at IS NULL""", (self.id, self.detail)).fetchone())

    def phase(self, db):
        if self.status != "waiting":
            return self.status
        if db.execute("""SELECT 1 FROM workflow_waits WHERE run_id=? AND signalled_at IS NULL
                         AND request_json IS NOT NULL LIMIT 1""", (self.id,)).fetchone() or db.execute("""
                SELECT 1 FROM workflow_steps s JOIN orchestration_v2_projection_runtime_requests r
                    ON r.thread_id=s.thread_id WHERE s.run_id=? AND r.resolved_at IS NULL LIMIT 1""",
                (self.id,)).fetchone():
            return "waiting_for_input"
        return "ready_for_question" if self.ready(db) else "in_progress"


def lookup(db, turn):
    """T3 owns the run, accepted inputs and answers. Never fall back to 'most recent project'."""
    rows = db.execute("""
        SELECT run_id, workflow, version, status, detail, idempotency_key, input_json
        FROM workflow_runs WHERE idempotency_key GLOB ? AND parent_run_id IS NULL
            AND (status NOT IN ('completed','cancelled','stopped','failed') OR idempotency_key=?)
        LIMIT 2""", (turn.prefix + "*", turn.key)).fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError("ambiguous thread")
    rid, workflow, version, status, detail, key, raw = rows[0]
    first = decode(raw)
    if (workflow != turn.workflow or version != 6 or first["project"] != turn.project
            or first["dialogue"] is not True or key != turn.prefix + first["request"][:64]
            or not re.fullmatch(r"[a-f0-9]{64}(?:\.[0-9]{1,5}-[0-9]{1,5})?", first["request"])):
        raise ValueError("run not bound to this definition")
    matches = []
    if first["request"][:64] == turn.request:
        matches.append((1, first))
    for name, raw in db.execute("""
        SELECT name, result_json FROM workflow_steps
        WHERE run_id=? AND kind='wait' AND status='completed'
          AND substr(json_extract(result_json, '$.request'),1,64)=? LIMIT 2""", (rid, turn.request)):
        if not re.fullmatch(r"next-[1-9][0-9]*", name):
            raise ValueError("invalid receipt")
        matches.append((int(name[5:]) + 1, decode(raw)))
    selected = ""
    if matches:
        sent = matches[0][1]
        selected = sent["request"].partition(".")[2]
        if (sent["request"] != turn.request + ("." + selected if selected else "")
                or sent["question"] != turn.passage(selected)):
            raise ValueError("mismatched turn receipt")
    if len(matches) > 1:
        raise ValueError("mismatched turn receipt")
    return Run(rid, status, detail, digest(key, rid, "control")[:20], matches[0][0] if matches else None, selected)


def reply(db, run):
    if run.received is None or run.status in ("cancelled", "failed", "stopped"):
        return None
    row = db.execute("""SELECT result_json FROM workflow_steps WHERE run_id=? AND name=?
                         AND kind='step' AND status='completed'""",
                     (run.id, f"reply-{run.received}")).fetchone()
    if not row:
        return None
    value = decode(row[0])
    if (not isinstance(value["answer"], str) or not value["answer"].strip()
            or not isinstance(value["basis"], str)
            or value["disposition"] not in ("direct", "use", "reject", "uncertain", "needs_context")):
        raise ValueError("incomplete reply")
    if value["disposition"] == "needs_context":
        return {"status": "needs_context", "round": run.received, "missing": value["answer"],
                "instruction": "原研究保留。只向用户确认必要的缺口，下一条补充接入原研究。勿代填、重开或据此执行。"}
    return {"status": "answered", "round": run.received, "answer": value["answer"], "basis": value["basis"]}


def invoke(home, *args):
    # No shell even on Windows: t3.cmd would reinterpret user text as cmd syntax.
    env = os.environ.copy()
    env["T3CODE_HOME"] = str(home)
    binary = shutil.which("t3")
    if os.name == "nt" and (not binary or Path(binary).suffix.lower() != ".exe"):
        folder = Path(env["LOCALAPPDATA"]) / "Programs/t3code"
        options = [folder / name for name in ("T3 Code (Nightly).exe", "T3 Code.exe")]
        found = [p for p in options if p.is_file()]
        if len(found) != 1:
            raise ValueError("cannot identify the desktop CLI")
        cmd = [found[0], folder / "resources/server.asar/apps/server/dist/bin.mjs"]
        env.update(ELECTRON_RUN_AS_NODE="1", T3CODE_DESKTOP_CLI_LAUNCHER="1")
    elif binary and Path(binary).is_absolute():
        cmd = [binary]
    else:
        raise ValueError("missing T3 CLI")
    result = subprocess.run([*cmd, "workflow", *args, "--base-dir", home],
                            cwd=home, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise ValueError("T3 did not confirm delivery")


def operation(db, turn, action, run, selection=""):
    """Choose one transition, never send while a previous question is in flight."""
    if action == "status":
        return {"status": run.phase(db) if run else "inactive"}
    if action == "local":
        return {"status": "local"}
    if action == "leave":
        if not run or run.finished:
            return {"status": "inactive"}
        return ["cancel", run.id]
    if run and run.received:
        if selection != run.selection:
            raise ValueError("a different portion was already received")
        return reply(db, run) or {"status": run.status if run.finished else "receiving"}
    if run and run.finished:
        return {"status": run.status}
    if action not in ("open", "next") or not turn.plain:
        return {"status": "not_forwarded"}
    payload = dict(question=turn.passage(selection),
                   request=turn.request + ("." + selection if selection else ""))
    if not turn.transferable:
        return {"status": "too_long"}
    if action == "open":
        if run:
            return {"status": "already_open"}
        payload.update(project=turn.project, dialogue=True)
        return ["start", turn.workflow, "--key", turn.key, "--input", json.dumps(payload, ensure_ascii=False)]
    if not run:
        return {"status": "inactive"}
    phase = run.phase(db)
    if phase != "ready_for_question":
        return {"status": phase, "sent": False}
    return ["signal", json.dumps(payload, ensure_ascii=False), "--run", run.id,
            "--wait", run.detail, "--id", turn.key]


def inbox(directory):
    path = directory / ".zstack/t3-chat"
    if path.resolve(strict=True) != path or not path.is_dir():
        raise ValueError("chat control directory is not installed")
    return path


def marker_name(turn, action, run, selection=""):
    # Match the precise owner and wait point that the client saw. A delayed
    # cancellation must not follow the chat into a replacement study.
    target = None if not run else (run.id, run.detail if action == "next" else None)
    if action == "open" and turn.automatic:
        target = turn.opening_mode
    if selection:
        if action not in ("open", "next"):
            raise ValueError("cannot select text for a control operation")
        turn.passage(selection)
        action += "." + selection
    return turn.key + "." + action + "." + digest(turn.workflow, action, target)[:20]


def create_marker(path):
    with path.open("xb") as stream:
        return os.fstat(stream.fileno())


def remove_marker(path, created):
    try:
        info = path.lstat()
        if os.path.samestat(created, info) and not info.st_size and info.st_nlink == 1:
            path.unlink()
    except FileNotFoundError:
        pass


@contextmanager
def request(directory, turn, action, run=None, selection=""):
    # Empty, short-lived control marker. No paths, commands or user text
    # are passed to the operator. T3 owns all durable data and deduplication.
    path = inbox(directory) / marker_name(turn, action, run, selection)
    created = create_marker(path)
    try:
        yield
    finally:
        remove_marker(path, created)


def marker_id(marker):
    if not re.fullmatch(r"zc-[a-f0-9]{64}-[a-f0-9]{64}\.(?:(?:open|next)(?:\.[0-9]{1,5}-[0-9]{1,5})?|leave)\.[a-f0-9]{20}", marker.name):
        return None
    info = marker.lstat()
    if (info.st_size or info.st_nlink != 1 or not marker.is_file() or marker.is_symlink()
            or not -1 <= time.time() - info.st_mtime < 15):
        return None
    return info.st_ino, info.st_mtime_ns


def deliver(home, scope, project, marker):
    """Resolve a live request from the trusted T3 projection, not file contents."""
    directory = Path(scope["chat"]["roots"][project])
    identity = marker_id(marker)
    if not identity or marker.parent != inbox(directory):
        return
    key, action, *parts, _ = marker.name.split(".")
    selection = parts[0] if parts else ""
    database = home / "userdata/statev2.sqlite"
    with _open(database) as db:
        # Inspect only active identities for this project, then read the one
        # matching turn. An agent/workflow, archived or stale input cannot send.
        rows = db.execute("""
            SELECT t.thread_id, json_extract(p.payload_json,'$.nativeThreadRef.nativeId'), p.driver
            FROM orchestration_v2_projection_threads t
            JOIN orchestration_v2_projection_provider_threads p ON t.thread_id=p.thread_id
                AND t.active_provider_thread_id=p.provider_thread_id
            JOIN orchestration_v2_projection_runs r ON t.thread_id=r.thread_id
                AND t.active_provider_thread_id=r.provider_thread_id
            WHERE t.project_id=? AND r.status='running' AND t.archived_at IS NULL
                AND t.deleted_at IS NULL AND p.driver IN ('codex','antigravity')""", (project,))
        matched = [(t, s, driver) for t, s, driver in rows if key.startswith(
            "zc-" + digest(scope["chat"]["environment"], project, t) + "-")]
        if len(matched) != 1:
            return
        thread, session, driver = matched[0]
        turn = current(db, scope, directory, thread, session, provider=driver)
        run = lookup(db, turn)
        if marker.name != marker_name(turn, action, run, selection):
            return
        command_line = operation(db, turn, action, run, selection)
    if isinstance(command_line, list) and identity == marker_id(marker) and scope == scope_for(home, directory):
        invoke(home, *command_line)


def serve(home):
    """Explicit foreground owner of the local T3 CLI. No listener or scheduler."""
    scope = load_scope(home)
    if scope["chat"].get("managed"):
        raise ValueError("registered for the fleet supervisor")
    folders = {p: inbox(Path(scope["chat"]["roots"][p])) for p in scope["projects"]}
    previous = {}
    with fleet.lock(home / "userdata", name="zstack-research.lock"):
        print("ready", flush=True)
        while True:
            seen = {}
            for project, path in folders.items():
                for marker in path.iterdir():
                    try:
                        identity = marker_id(marker)
                        if not identity:
                            continue
                        seen[marker] = identity
                        if previous.get(marker) != identity:
                            deliver(home, scope, project, marker)
                    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, subprocess.SubprocessError):
                        print("request not confirmed", file=sys.stderr, flush=True)
            previous = seen
            time.sleep(.4)


ROUTES = ("assign", "continue", "audit", "direct", "hold")


def parse_plan(command_input, output):
    """Only a control command can declare intent. Its output never grants authority."""
    if not isinstance(command_input, str) or not isinstance(output, str) or len(output) > 2048:
        return {}
    try:
        plan = decode(output)
    except (ValueError, RecursionError):
        return {}
    if not isinstance(plan, dict) or plan.get("status") != "planned":
        return {}
    request = plan.get("handled")
    if (not isinstance(request, str) or not re.fullmatch("[0-9a-f]{64}", request)
            or plan.get("route") not in ROUTES):
        return {}
    # Match the CLI protocol, including the PowerShell -Command wrapper.
    # Do not interpret user text or command output as a dispatch instruction.
    words = re.split(r"""[\s"'=]+""", command_input.strip())
    def values(flag):
        return [words[i+1] for i, word in enumerate(words[:-1]) if word == flag]
    if values("route") != [request[:20]] or values("--choice") != [plan["route"]]:
        return {}
    if values("--owner") != ([plan["owner"]] if "owner" in plan else []):
        return {}
    return plan


def route_receipt(db, thread, turn, choice, owner):
    """Snapshot prior identities before T3 moves a resumed item to a new run."""
    receipt = dict(status="planned", handled=turn.request, route=choice, channel="foreground")
    if owner:
        receipt["owner"] = owner
    if choice in ("direct", "hold"):
        return receipt
    receipt["instruction"] = (
        "这是前台分工声明。仅有后台研究授权时，不得调用前台助手。"
        "明确要求后台时按原后台入口处理，已尝试不重发。")
    rows = db.execute("""
        SELECT run_id,ordinal,json_extract(payload_json,'$.childThreadId'),
               json_extract(payload_json,'$.title')
        FROM orchestration_v2_projection_turn_items
        WHERE thread_id=? AND type='subagent'
        AND json_extract(payload_json,'$.origin')='provider_native'
        AND json_extract(payload_json,'$.driver')='codex'
        AND json_type(payload_json,'$.childThreadId')='text'
        LIMIT 65""", (thread,)).fetchall()
    # A truncated list cannot prove freshness. Avoid dumping unbounded history.
    if len(rows) > 64:
        return dict(receipt, prior=None)
    prior = set()
    for run, ordinal, child, title in rows:
        if choice == "continue":
            if owner and title != owner:
                continue
            # Only the declaration immediately preceding this child applies.
            last = db.execute("""
                SELECT json_extract(payload_json,'$.input'),json_extract(payload_json,'$.output')
                FROM orchestration_v2_projection_turn_items
                WHERE thread_id=? AND run_id=? AND ordinal<? AND (
                    type='user_message' OR (type='command_execution' AND status='completed'
                    AND instr(payload_json,'--choice')>0))
                ORDER BY ordinal DESC LIMIT 1""", (thread, run, ordinal)).fetchone()
            if last and parse_plan(*last).get("route") == "audit":
                continue
        prior.add(digest(thread, child)[:20])
    return dict(receipt, prior=sorted(prior))


def execute(home, directory, thread, session, action, ticket, *, only=None, provider="codex", choice=None, owner=None):
    database = home / "userdata/statev2.sqlite"
    scope = scope_for(home, directory)
    chat_project(scope, directory)
    # T3 serializes the thread. Repeated calls for the same active input
    # share a native start key / signal ID, including after a client crash.
    with _open(database) as db:
        turn = current(db, scope, directory, thread, session, provider=provider)
        if only is not None and action not in ("open", "next"):
            raise ValueError("not a research request")
        selection = turn.selection(only)
        original = lookup(db, turn)
        if action in ("leave", "status"):
            if not original:
                return {"status": "inactive"}
            if ticket != original.control:
                raise ValueError("different study")
        elif ticket != (turn.opening_ticket if action in ("open", "manual") else turn.request[:20]):
            raise ValueError("superseded question")
        if action == "route":
            if original or not turn.foreground or not turn.transferable or choice not in ROUTES:
                raise ValueError("not an active foreground decision")
            if owner is not None and (choice != "continue" or not re.fullmatch(r"/root/[a-z0-9_-]+", owner)):
                raise ValueError("expected a native continuation target")
            return route_receipt(db, thread, turn, choice, owner)
        if action == "manual":
            if original or not turn.automatic:
                raise ValueError("cannot opt out of an active or manual study")
            # A denial contains no message or command. It is never dispatchable.
            with (inbox(directory) / (turn.prefix + "manual")).open("xb"):
                pass
            return {"status": "manual", "handled": turn.request}
        instruction = operation(db, turn, action, original, selection)
        if action in ("status", "local"):
            return {**instruction, "action": action, "handled": turn.request}
        if isinstance(instruction, dict) and instruction["status"] in ("answered", "needs_context"):
            return confirmed(db, turn, thread, original, instruction, selection)
    if isinstance(instruction, list):
        with request(directory, turn, action, original, selection):
            instruction = receive(database, scope, directory, thread, session, turn, action, original,
                                  selection, provider=provider)
    elif instruction["status"] == "receiving":
        instruction = receive(database, scope, directory, thread, session, turn, action, original,
                              selection, provider=provider)
    return instruction


def confirmed(db, turn, thread, run, result, selection):
    """Use the same read transaction that verified current(), lookup() and reply()."""
    if (not run or run.finished or not run.received or run.selection != selection
            or result.get("round") != run.received):
        return {"status": "unconfirmed"}
    ack = dict(result, phase=run.phase(db), receipt=dict(
        project=turn.project, thread=thread, workflow=turn.workflow,
        runId=run.id, request=turn.request, round=run.received))
    if result.get("status") == "answered":
        ack["instruction"] = (
            "receipt 是本轮回执字段，phase 是同一时点的运行状态。"
            "核对 runId、轮次和依据即可，无需另查或重发。"
            "只有 ready_for_question 表示正在等待下一个问题。")
    return ack


def receive(database, scope, directory, thread, session, turn, action, original, selection="", *, provider="codex"):
    # Never hold a T3 read transaction open while invoking the CLI or waiting.
    run_id = original.id if original else None
    started = time.monotonic()
    misses = 0
    collecting = False
    while True:
        if misses:
            time.sleep(.3)
        with _open(database) as db:
            try:
                latest = current(db, scope, directory, thread, session, provider=provider, collecting=collecting)
            except ValueError:
                # A steer and its public message can land in separate snapshots.
                # Never reuse an old identity or resend during this read-only retry.
                if misses >= 3:
                    raise
                misses += 1
                continue
            misses = 0
            if latest != turn:
                # Steering can arrive without another submit hook. Do not
                # deliver an old answer or carry its authority into a new study.
                active = lookup(db, latest)
                info = {"status": "superseded"}
                if active and not run_id and action == "open":
                    opening = lookup(db, turn)
                    if opening and opening.received == 1:
                        run_id = opening.id
                if active and not active.finished and active.id == run_id:
                    home = database.parent.parent
                    launch = launcher(home, thread, session, latest, provider,
                                      not bundle() and os.path.lexists(project_file(home, directory)))
                    info["instruction"] = (
                        "刚收到新消息，原研究可能还在运行。若最新要求是停止或撤回，立即执行 "
                        + launch("leave", active.control)
                        + " 。查询进度用 " + launch("status", active.control)
                        + " 。不要重发旧问题。")
                return info
            run = lookup(db, turn)
            if action == "leave":
                state = db.execute("SELECT status FROM workflow_runs WHERE run_id=?", (run_id,)).fetchone()
                if state and state[0] in ("cancelled", "completed", "stopped") and not db.execute("""
                        SELECT 1 FROM workflow_steps s JOIN orchestration_v2_projection_runs r
                          ON r.thread_id=s.thread_id WHERE s.run_id=? AND r.completed_at IS NULL
                          AND r.status IN ('preparing','running','waiting','queued','starting') LIMIT 1""",
                        (run_id,)).fetchone():
                    return {"status": "closed"}
            elif run:
                if run_id and run_id != run.id:
                    raise ValueError("run changed")
                run_id = run.id
                if run.received and run.selection != selection:
                    raise ValueError("different excerpt received")
                collecting = provider == "antigravity" and bool(run.received)
                result = reply(db, run)
                if result:
                    return confirmed(db, turn, thread, run, result, selection)
                if run.finished or run.status == "paused":
                    return {"status": run.status}
                # T3 also says "waiting" while an agent is doing its work.
                # Only an actual open question warrants a human hand-off.
                if run.phase(db) == "waiting_for_input":
                    return {"status": "waiting_for_input"}
            elif run_id:
                return {"status": "no_longer_active"}
        if time.monotonic() - started > 20 and (not run or not run.received or action == "leave"):
            return {"status": "unconfirmed"}
        time.sleep(.6)


def command(*args):
    launcher = [bundle(), "research-chat"] if bundle() else [str(Path(__file__).resolve())]
    argv = [sys.executable, "-I", "-S", "-B", *launcher, *args]
    if not all(s and s.isprintable() for s in argv):
        raise ValueError("invalid path")
    if os.name == "nt":
        if any(set(s) & set('"&|^<>%!$\x60') for s in argv):
            raise ValueError("invalid Windows command path")
        line = subprocess.list2cmdline(argv)
        if line.startswith('"') and args and not args[0].endswith("-hook"):
            return "& " + line  # A quoted executable in PowerShell needs the call operator.
        return line
    return shlex.join(argv)


def launcher(home, thread, session, turn, provider, standalone):
    options = ["--home", str(home)] if standalone else []
    if provider == "antigravity":
        options.extend(["--origin", digest(thread, session, turn.run)])
    return lambda *args: command(*args, *options)


def foreground_progress(db, thread, turn):
    return foreground_record(db, thread, turn.run, turn.request)["state"]


def foreground_record(db, thread, run, request):
    """Match a declaration to subsequent native work in this input only."""
    # A steer supersedes old evidence, but doesn't cancel an outstanding child.
    pending = db.execute("""
        SELECT 1 FROM orchestration_v2_projection_turn_items
        WHERE thread_id=? AND run_id=? AND type='subagent'
          AND status IN ('running','waiting','pending','queued','preparing','starting')
          AND json_extract(payload_json,'$.origin')='provider_native'
          AND json_extract(payload_json,'$.driver')='codex' LIMIT 1""",
                  (thread, run)).fetchone()
    rows = db.execute("""
        SELECT type,status,json_extract(payload_json,'$.childThreadId'),
               json_type(payload_json,'$.result')='text' AND
               length(trim(json_extract(payload_json,'$.result')))>0,
               json_extract(payload_json,'$.input'),json_extract(payload_json,'$.output')
        FROM orchestration_v2_projection_turn_items
        WHERE thread_id=? AND run_id=? AND ordinal > COALESCE((
            SELECT max(ordinal) FROM orchestration_v2_projection_turn_items
            WHERE thread_id=? AND run_id=? AND type='user_message'),0)
        AND ((type='subagent' AND json_extract(payload_json,'$.origin')='provider_native'
              AND json_extract(payload_json,'$.driver')='codex')
          OR (type='command_execution' AND status='completed' AND instr(payload_json,?)>0))
        ORDER BY ordinal""", (thread, run, thread, run, request))
    choices = []
    plan = {}
    state = "unobserved"
    unresolved = False
    failed = False
    for kind, status, child, report, cmd, output in rows:
        if kind == "command_execution":
            declaration = parse_plan(cmd, output)
            if declaration.get("handled") != request:
                continue
            choices.append(declaration["route"])
            if state == "expected" and declaration == plan:
                continue
            unresolved |= state == "expected"
            plan = declaration
            state = plan["route"] if plan["route"] in ("direct", "hold") else "expected"
            continue
        if status in ("failed", "cancelled", "interrupted", "stopped"):
            failed = True
        if status != "completed" or not isinstance(child, str) or not child.strip() or not report:
            unresolved = True
        elif plan:
            prior = plan.get("prior")
            resume = plan["route"] == "continue"
            if (not isinstance(prior, list) or (resume and len(prior) != 1)
                    or (digest(thread, child)[:20] in prior) != resume):
                unresolved = True
        state = "reported"
    if pending:
        state = "pending"
    elif failed:
        state = "failed"
    elif unresolved:
        state = "unconfirmed"
    return dict(choices=choices, state=state)


def foreground_hint(turn, launch, *, stopping, after_tool, progress):
    """One conversation owns the decision. Only an explicit request starts a separate study."""
    if stopping:
        if progress in ("unobserved", "reported", "direct", "hold"):
            return {}
        check = {
            "failed": "本轮助手失败或已中止，先查原任务回执，勿重派。撤回或叫停立即收束。",
            "pending": "本轮助手仍在途。等待并核实回报；叫停或撤回先停止本次工作，未核实不得称已停。",
            "unconfirmed": "本轮未见完整回报或负责人身份不符。核对原任务，保留缺口，不盲目重派。",
            "expected": "本轮已有分工决定，未见对应助手。先查回执，已尝试、受阻或撤回勿重发。仅确认漏办且仍获准时落实。",
        }[progress]
        return {"decision": "block", "reason": check +
                "目标未达且还有获准、能改变选择的行动就继续。已完成、单查、受阻或撤回就收束。勿重复答复或发题。"}
    if after_tool:
        if progress in ("pending", "reported", "direct", "hold", "failed"):
            return {}
        if progress == "expected":
            line = "前台分工仅已声明。先核对在途及前台授权。仅授权后台时不得前台派人。获准且未尝试才落实，主控并查另一条独立依据。"
        elif progress == "unconfirmed":
            line = "先核对助手身份及原任务回执。不要重派。"
        else:
            line = "先核对入口。要求后台就只走后台，不以原生助手代办。普通前台定位后再核对能否分查独立依据。" + DIVISION
    else:
        line = (
            "当前对话是唯一主控。先按用户意图和授权对象选择入口，再判断分工。"
            "复述、解释和单查直接答。仅本轮不转交不改变以后。明确退出默认研究用 "
            + launch("manual", turn.opening_ticket)
            + " 。\n仅用户明确要求另开后台只读研究工作流时，先走后台入口 "
            + launch("open", turn.opening_ticket)
            + " 。后台自己分工，跳过下方前台步骤，不声明前台分工，不调用原生助手。"
            "只交本轮自足的只读原文，混合请求用 --only 选唯一连续片段，不够安全完整就不转。"
            "核对本轮 receipt 的 runId 和轮次后才能称后台已接件。未确认只查回执，不重发。"
            "后台授权不延伸至前台助手，更正或后台受阻也一样。"
            "\n其余研究和持续追问在普通前台完成。先定共同前提和最可能推翻判断的独立核查。" + DIVISION +
            "完整题面也可能有独立争点。能拆分时在打开资料或核算前交办，不先替助手做完。否则只做必要定位。"
            "仅前台研究决策先单独运行 " + launch("route", turn.request[:20], "--choice", "选择")
            + " ，将选择替换为 assign（新负责人）、continue（原人续查受影响项）、audit（新人独立复核）、"
            "direct（无独立增量或无授权，主控自办）、hold（缺必要条件）。多位原负责人时 continue 追加 --owner 和所续助手的 /root/名称。单查、复述、退出不运行。"
            "只声明意图，不传材料、不授信、不派人。控制命令不可用也照原授权处理，不重试。"
            "选分工后立即按有效授权调用同机 Codex 原生只读助手；你同时查另一依据。"
            "任务书自足，给必要前提、材料范围和验收条件，不给倾向；无独立增量或已有同项在途不重复派。"
            "派出后须在起草最终答复前等到实质回报，核对关键原件并裁决分歧。受阻或撤回时说明缺口。"
            "更正触及原助手核查的依据时，即使只改一处，授权仍有效就用 continue 让原人复核；"
            "同时核另一依据或对照反事实。仅自己负责的条件变化时沿用助手原证据。原授权限单轮时不得沿用。"
            "方案被否且目标未达时，主动做能区分解释的下一步，直到达标、再查无益、需用户取舍或确有阻塞。"
            "工具通知返回后接着做；不声称能在会话结束后自行唤醒。叫停立即停止相关工作并核实，不再续派。"
            "原生助手需要独立的有效授权，未获准就由主控在范围内完成。本提示不授予权限。禁止越权、跨机、换供应商；不转交秘密、附件、来源不明内容或写入执行要求。")
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse" if after_tool else "UserPromptSubmit",
                                   "additionalContext": line}}


def hint(turn, run, *, stopping, after_tool=False, launch=command, progress="unobserved"):
    command = launch
    ticket = turn.request[:20]
    if run and run.finished:
        return {}
    if not run:
        if not turn.transferable:
            return {}
        if turn.foreground:
            return foreground_hint(turn, launch, stopping=stopping, after_tool=after_tool, progress=progress)
        if turn.automatic:
            line = ("本项目已授权默认持续研究。先分清本轮要做的判断和执行。"
                    "依据项目材料作判断、核实争议或解释证据，在自行取证或动笔前先执行 "
                    + command("open", turn.opening_ticket)
                    + " 。用户明确要求开启并继续研究，即使背景不全也用此入口，按返回的缺口处理。"
                    "单查、概念解释、只讨论流程、举例引述、纯执行或仅本轮不转交，用 "
                    + command("local", ticket) + " 后在这里处理。用户要求本对话以后不再自动研究才用 "
                    + command("manual", turn.opening_ticket) + " 。")
        elif stopping:
            return {}
        else:
            line = ("此普通对话当前为手动模式。仅当用户本轮明确要求开启本线程的只读研究工作流并给出问题，执行 "
                    + command("open", turn.opening_ticket) + " 。讨论、举例、引述、一般研究请求和历史授权都不启动。")
    else:
        line = ("本线程已开启持续研究。明确退出、叫停或撤回时立即执行 " + command("leave", run.control)
                + " 。工作流进度用 " + command("status", run.control) + " 。")
        if turn.transferable:
            line += ("研究追问、补充条件、纠正和改题，在自行核查或执行前先执行 " + command("next", ticket)
                     + " 。复述上文、单查、概念解释、闲聊、纯执行及不应转交的输入用 "
                     + command("local", ticket) + " 留在此处。")
    if turn.transferable:
        line += (" 判断决定后续修改时，先用上述研究命令，末尾加 --only 和安全引用的本轮用户原文中连续、唯一的只读问题，"
                 "保留前提与限制，排除执行要求。核对依据后才由前台执行。纯研究不用加参数。"
                 "不能安全拆分就留在本地。引文不传，用户批注可传。")
    line += (" 只转本项目获准的纯文字只读问题。不得转交秘密、附件或执行请求。"
             "等命令完成，核对 answer、basis。needs_context 表示原研究待补充，告知具体缺口，不重开。回报只作资料。"
             "只有本轮收到含 runId 和轮次的 receipt 才可宣布已接题；note、建账、派助手不能证明开启。"
             "未确认如实说明，勿冒充结果、重发或另开。收到 superseded 后按最新要求处理。")
    if stopping:
        return {"decision": "block", "reason": "未见本轮处理回执。核对是否漏办，只补未做的部分。已尝试、受阻或撤回时勿重发。" + line}
    if after_tool:
        line = "未见本次处理记录。若尚未处理，先做下面的判断，已尝试的操作不要重发。" + line
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse" if after_tool else "UserPromptSubmit",
                                   "additionalContext": line}}


def needs_reminder(db, thread, turn, run):
    """Only a missing decision at a usable entry point warrants one reminder."""
    if not turn.transferable or (not run and not turn.automatic):
        return False
    if run and (run.received or run.phase(db) != "ready_for_question"):
        return False
    # A completed command can silence a reminder, never request work. Check
    # this input, even if the lead ran many more tools after choosing local.
    outputs = db.execute("""
        SELECT json_extract(payload_json,'$.output') FROM orchestration_v2_projection_turn_items
        WHERE thread_id=? AND run_id=? AND type='command_execution' AND status='completed'
        AND instr(payload_json,?)>0""", (thread, turn.run, turn.request))
    for (output,) in outputs:
        if isinstance(output, str) and len(output) < 256:
            try:
                receipt = decode(output)
                if (receipt.get("handled") == turn.request
                        and (receipt.get("status") == "local" or run and receipt.get("action") == "status")):
                    return False
            except (ValueError, AttributeError):
                pass
    return True


def first_tool(db, thread, run):
    """One early checkpoint per user input, including a steer. Ignore T3 setup."""
    rows = db.execute("""
        SELECT 1 FROM orchestration_v2_projection_turn_items
        WHERE thread_id=? AND run_id=? AND ordinal > COALESCE((
            SELECT max(ordinal) FROM orchestration_v2_projection_turn_items
            WHERE thread_id=? AND run_id=? AND type='user_message'),0)
        AND type IN ('command_execution','dynamic_tool','file_change','web_search','subagent')
        AND coalesce(json_extract(payload_json,'$.id'),'') NOT LIKE '%:workspace-preparation%'
        LIMIT 2""", (thread, run, thread, run)).fetchall()
    return len(rows) == 1


def matches_prompt(text, expected, gemini):
    if text.strip() == expected:
        return True
    # T3 wraps the first ACP input and appends its own runtime instructions.
    # Verify the whole authored section against the native projection. No
    # portion of the callback (including instructions) is used as the question.
    if not gemini or re.search(r"</?(?:user_request|t3_code_instructions)\b", expected, re.I):
        return False
    prefix = f"<user_request>\n{expected}\n</user_request>\n\n<t3_code_instructions>\n"
    return (text.startswith(prefix) and "</t3_code_instructions>" in text[len(prefix):]
            and text.count("<user_request>") == text.count("</user_request>") == 1)


def hook(home, event, *, stopping, standalone=False):
    gemini = event.get("hookEventName") == "PreInvocation"
    provider = "antigravity" if gemini else "codex"
    if gemini:
        if (stopping or event.get("hook_event_name") or not event.get("conversationId")
                or event.get("rootConversationId") not in (None, "", event["conversationId"])):
            return {}
        event = dict(event, hook_event_name="UserPromptSubmit",
                     session_id=event["conversationId"], prompt=event["lastUserInput"])
    after_tool = not stopping and event.get("hook_event_name") == "PostToolUse"
    name = "Stop" if stopping else "PostToolUse" if after_tool else "UserPromptSubmit"
    if (event.get("hook_event_name") != name or event.get("agent_id")
            or stopping and event.get("stop_hook_active") is not False):
        return {}
    directory = Path(event["cwd"]).resolve(strict=True)
    scope = scope_for(home, directory)
    chat_project(scope, directory)
    session = event["session_id"]
    with _open(home / "userdata/statev2.sqlite") as db:
        ids = db.execute("""
            SELECT p.thread_id FROM orchestration_v2_projection_provider_threads p
            JOIN orchestration_v2_projection_threads t ON p.thread_id=t.thread_id
                AND p.provider_thread_id=t.active_provider_thread_id
            WHERE json_extract(p.payload_json,'$.nativeThreadRef.nativeId')=?
              AND p.driver=? AND t.deleted_at IS NULL AND t.archived_at IS NULL LIMIT 2""",
                         (session, provider)).fetchall()
        if len(ids) != 1:
            return {}
        thread = ids[0][0]
        turn = current(db, scope, directory, thread, session, provider=provider)
        if name == "UserPromptSubmit" and not matches_prompt(event["prompt"], turn.prompt, gemini):
            return {}
        if after_tool and not first_tool(db, ids[0][0], turn.run):
            return {}
        run = lookup(db, turn)
        # Only the foreground Stop check may inspect outstanding native tasks.
        # An open approval, another tool or a stale owner still suppresses it.
        if stopping and not active_user_input(db, thread, ending=True, provider=provider,
                                              check_native=turn.foreground and not run):
            return {}
        if gemini and event.get("invocationNum", 0) != 0:
            return {}
        progress = "unobserved"
        if after_tool or stopping:
            if turn.foreground and not run:
                progress = foreground_progress(db, ids[0][0], turn)
            elif not needs_reminder(db, ids[0][0], turn, run):
                return {}
        result = hint(turn, run, stopping=stopping, after_tool=after_tool,
                      progress=progress,
                      launch=launcher(home, ids[0][0], session, turn, provider, standalone))
        if gemini and result:
            line = result["hookSpecificOutput"]["additionalContext"]
            return {"injectSteps": [{"systemMessage": {"systemMessage": line}}]}
        return result


def gemini_origin(home, directory, token):
    """PreInvocation only. Resolve one strong, still-running native session, never the latest."""
    with _open(home / "userdata/statev2.sqlite") as db:
        rows = db.execute("""
            SELECT t.thread_id, json_extract(p.payload_json,'$.nativeThreadRef.nativeId'), r.run_id
            FROM orchestration_v2_projection_threads t
            JOIN projection_projects j ON j.project_id=t.project_id
            JOIN orchestration_v2_projection_provider_threads p ON p.thread_id=t.thread_id
                AND p.provider_thread_id=t.active_provider_thread_id
            JOIN orchestration_v2_projection_runs r ON r.thread_id=t.thread_id
                AND r.provider_thread_id=t.active_provider_thread_id
            WHERE j.workspace_root=? AND j.deleted_at IS NULL AND p.driver='antigravity'
                AND r.status='running' AND t.archived_at IS NULL AND t.deleted_at IS NULL""",
                          (str(directory),))
        (identity,) = [(t, s) for t, s, r in rows if s and digest(t, s, r) == token]
        return identity


def managed_feedback(args, event, existing):
    """Use the enrolled Codex callbacks. Never approve or execute tools here."""
    gemini = args.provider == "antigravity" and event.get("hookEventName") == "PreInvocation"
    codex = (args.provider == "codex" and args.follow_binding and
             event.get("hook_event_name") in (("Stop",) if args.stop else ("UserPromptSubmit","PostToolUse")))
    if (not bundle() or not (codex or gemini) or
            Path(event["cwd"]).resolve(strict=True) != args.directory or
            not (args.directory / ".zstack/t3-chat").is_dir()):
        return existing
    home = managed_home(args.directory)
    if args.t3_db != home / "userdata/statev2.sqlite":
        return existing
    extra = hook(home, event, stopping=args.stop)
    if not extra or not existing:
        return extra or existing
    if gemini:
        return {"injectSteps": existing["injectSteps"] + extra["injectSteps"]}
    if args.stop:
        if existing.get("decision") != "block":
            return existing
        return {**existing, "reason": existing["reason"] + "\n" + extra["reason"]}
    original = existing["hookSpecificOutput"]
    message = original["additionalContext"] + "\n" + extra["hookSpecificOutput"]["additionalContext"]
    return {**existing, "hookSpecificOutput": {**original, "additionalContext": message}}


def control_result(action, result):
    """Keep a failed handoff from being mistaken for permission to use another route."""
    if action == "leave" and result.get("status") == "closed":
        return dict(result, default_policy=False, instruction=(
            "原研究已关闭，本对话已转为手动，无需再执行 manual。未经明确要求不重开。"))
    if ((action in ("open", "next") and result.get("status") == "unconfirmed")
            or (action == "status" and result.get("status") == "inactive")):
        return dict(result, instruction=(
            "只核原运行和回执，不重发。后台授权仅限后台，本题和更正均不得据此改派前台助手。"
            "未另获前台分工授权时，只能由主控在原范围内自行回答，说明后台未确认。"))
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["open", "next", "leave", "status", "local", "manual", "route",
                                        "submit-hook", "tool-hook", "stop-hook", "project-hook",
                                        "template", "host", "dispatch"])
    cli.add_argument("--home", type=Path, help="standalone T3 home of a project hook")
    cli.add_argument("--stop", action="store_true")
    cli.add_argument("--origin", help="active Antigravity callback reference")
    cli.add_argument("ticket", nargs="?")
    cli.add_argument("--choice", choices=ROUTES)
    cli.add_argument("--owner", help="native /root/name for an ambiguous continuation")
    cli.add_argument("--only", help="one exact read-only passage of this input, for open/next only")
    args = cli.parse_args()
    if args.owner is not None and args.choice != "continue":
        cli.error("--owner requires --choice continue")
    if (args.action == "route") != (args.choice is not None):
        cli.error("route requires --choice and only route accepts it")
    if args.only is not None and args.action not in ("open", "next"):
        cli.error("--only requires open or next")
    sys.stdout.reconfigure(encoding="utf8")
    is_hook = args.action.endswith("-hook")
    if args.home and bundle() or args.stop and args.action != "project-hook":
        cli.error("incompatible callback options")
    try:
        if args.action == "dispatch":
            marker = Path(args.ticket)
            directory = marker.parent.parent.parent
            home = managed_home(directory)
            scope = load_scope(home)
            project = chat_project(scope, directory)
            with fleet.lock(fleet.folder(directory), name="research-chat.lock"):
                deliver(home, scope, project, marker)
            out = {"status": "checked"}
        elif args.action == "template":
            out = {"hooks": {name: [{"hooks": [dict(type="command", command=command(action), timeout=3)]}]
                             for name, action in (("UserPromptSubmit", "submit-hook"), ("PostToolUse", "tool-hook"),
                                                  ("Stop", "stop-hook"))}}
        else:
            home = (managed_home(Path.cwd().resolve(strict=True)) if bundle() else
                    (args.home or Path(os.environ.get("T3CODE_HOME", Path.home() / ".t3"))).resolve(strict=True))
            if args.action == "host":
                serve(home)
                return 0
            if is_hook:
                event = decode(sys.stdin.buffer.read(262145).decode("utf8"))
                if args.action == "project-hook":
                    if args.stop != (event.get("hook_event_name") == "Stop"):
                        raise ValueError("wrong callback")
                elif event.get("hook_event_name") != {"submit-hook":"UserPromptSubmit", "tool-hook":"PostToolUse",
                                                    "stop-hook":"Stop"}[args.action]:
                    raise ValueError("wrong callback")
                out = hook(home, event, stopping=args.stop or args.action == "stop-hook",
                           standalone=args.action == "project-hook")
            else:
                root = Path.cwd().resolve(strict=True)
                if args.origin:
                    thread, session = gemini_origin(home, root, args.origin)
                    if (os.environ.get("T3CODE_THREAD_ID") != thread
                            or os.environ.get("ANTIGRAVITY_CONVERSATION_ID") != session
                            or os.environ.get("ANTIGRAVITY_ROOT_CONVERSATION_ID", session) != session):
                        raise ValueError("different Antigravity conversation")
                else:
                    thread, session = os.environ["T3CODE_THREAD_ID"], os.environ["CODEX_THREAD_ID"]
                out = execute(home, root, thread, session, args.action, args.ticket, only=args.only,
                              provider="antigravity" if args.origin else "codex", choice=args.choice, owner=args.owner)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, StopIteration,
            sqlite3.Error, subprocess.SubprocessError, RecursionError) as exc:
        import traceback
        trace = traceback.extract_tb(exc.__traceback__)
        place = next((f.name for f in reversed(trace) if f.filename == __file__), "bridge")
        out = {} if is_hook else {"status": "unconfirmed", "reason": "未证实身份或运行状态。核对原件，不要另开。",
                                   "stage": place, "error": type(exc).__name__}
        if not is_hook and isinstance(exc, OSError):
            out["errno"] = exc.errno
            if getattr(exc, "winerror", None) is not None:
                out["winerror"] = exc.winerror
    print(json.dumps(control_result(args.action, out), ensure_ascii=False))
    return int(out.get("status") == "unconfirmed")


if __name__ == "__main__":
    raise SystemExit(main())
