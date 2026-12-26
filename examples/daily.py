"""Project-scoped T3 observer and native provider feedback. No global settings.

Run the trusted copy outside the research checkout. 'configure --apply'
creates project hook files. Rebinding keeps the reviewed Codex command stable.
No provider trust edits or permission decisions.
"""
import argparse
import json
import os
from pathlib import Path
import shlex
import sqlite3
import sys
import tempfile
import time
from contextlib import nullcontext
from types import SimpleNamespace

if __name__ == "__main__" and __package__ in (None, ""):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) > 2 and sys.argv[1] in ("watch", "hook", "check") and "--directory" in sys.argv:
        # Keep the reviewed command stable. Enrolled projects run the installed
        # release even when this checkout has an ordinary development commit.
        import hashlib
        import runpy
        root = Path(sys.argv[sys.argv.index("--directory")+1]).resolve()
        identity = hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()
        folder = Path.home()/".zstack"/"deploy"/identity
        if (folder/"active.json").is_file():
            try:
                active = json.loads((folder/"active.json").read_bytes())
                bundle = folder / (active["commit"] + ".pyz")
                if bundle.parent.resolve()!=folder.resolve() or bundle.is_symlink() or (
                        hashlib.sha256(bundle.read_bytes()).hexdigest()!=active["digest"]):
                    raise ValueError("invalid installed observer")
                runpy.run_path(str(bundle),run_name="__main__")
            except Exception:
                if sys.argv[1]!="hook":
                    raise
                print("{}")
            raise SystemExit(0)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from zstack import auto, context, monitor
from zstack.intake import _identifier, _unique
from zstack.journal import _root, _utc
from zstack.local_t3 import _open, callback_input, active_user_input
from zstack.observe import _binding, coverage, primary_threads
from zstack.plan import encode, fields, key, text
from zstack.runtime import apply
from zstack.storage import transaction

PROVIDERS = ("codex", "antigravity")
P = "orchestration_v2_projection_"


def _match(conn, root, parent, *, provider=None, session=None):
    """T3 provider_session_id is NOT the provider's native session id."""
    _binding(conn, parent, _root(str(root)))
    if not conn.execute(f"""SELECT 1 FROM {P}threads WHERE thread_id=?
            AND archived_at IS NULL AND deleted_at IS NULL""",(parent,)).fetchone():
        return False
    if not provider:
        return True
    rows = conn.execute(f"""
        SELECT t.thread_id, p.provider_instance_id, t.provider_instance_id
        FROM {P}provider_threads p JOIN {P}threads t
          ON p.thread_id=t.thread_id AND p.provider_thread_id=t.active_provider_thread_id
        WHERE p.driver=? AND p.provider=?
          AND json_extract(p.payload_json,'$.nativeThreadRef.nativeId')=?
          AND json_extract(p.payload_json,'$.nativeThreadRef.driver')=?
          AND json_extract(p.payload_json,'$.nativeThreadRef.strength')='strong'
          AND t.deleted_at IS NULL AND t.archived_at IS NULL LIMIT 2
    """,(provider, provider, session, provider)).fetchall()
    return (len(rows)==1 and rows[0][0]==parent and bool(rows[0][1])
            and rows[0][1]==rows[0][2])


def _first(conn, root, since):
    # Local project without a controller at deployment: no title guessing.
    # Only a unique, newly created non-fork root in that exact project may enroll.
    if not _utc(since):
        raise ValueError("missing activation date")
    rows = conn.execute(f"""
        SELECT t.thread_id, t.created_at FROM {P}threads t
        JOIN projection_projects p ON p.project_id=t.project_id
        WHERE p.workspace_root=? AND p.deleted_at IS NULL AND t.deleted_at IS NULL
          AND t.thread_id NOT LIKE 'mcp:%' AND t.thread_id NOT LIKE 'thread:%'
          AND t.archived_at IS NULL AND (t.fork_run_ids_json IS NULL OR t.fork_run_ids_json='[]')
          AND NOT EXISTS (SELECT 1 FROM {P}subagents s WHERE s.child_thread_id=t.thread_id)
        LIMIT 2""",(str(root),)).fetchall()
    if not rows:
        return None
    if len(rows)!=1 or (_utc(rows[0][1]) or '')<=_utc(since):
        raise ValueError("expected only a fresh, unique primary thread")
    return _identifier(rows[0][0])


def resolve(args, provider=None, session=None):
    root, db, project = auto._local(args.directory)
    with transaction(db, read=True, timeout=.3) as conn:
        state, bound = auto._read(conn, project)
    if getattr(args, "action", None) == "migrate-hooks" and not bound:
        raise ValueError("expected an existing observation binding")
    if getattr(args, "follow_binding", False):
        # Only an existing, verified watch binding can move a project hook.
        # Never pick a thread from a provider event or a "most recent" lookup.
        if provider != "codex" or not bound:
            return None
        from examples import fleet
        cfg = fleet.profile(root)
        if cfg is None and (fleet.folder(root)/"active.json").exists():
            return None
        if cfg is not None and (Path(cfg["t3"]) != args.t3_db
                or (cfg.get("parent") and cfg["parent"] != bound["parent"])
                or (cfg["epoch"], cfg["revision"]) != (bound["epoch"], bound["revision"])):
            return None
        if (Path(bound["directory"]) != root
                or any(bound[k] != state[k] for k in ("project", "controller", "epoch", "revision"))):
            return None
        args.parent, args.epoch, args.revision = bound["parent"], bound["epoch"], bound["revision"]
    if (state["epoch"] != args.epoch or state["revision"] != args.revision
            or bound.get("guard") or bound.get("required_context")):
        raise ValueError("epoch, revision or execution policy changed")
    parent = args.parent or bound.get("parent")
    if bound and (bound["parent"]!=parent or Path(bound["t3"])!=args.t3_db):
        raise ValueError("scope changed")
    with _open(args.t3_db) as conn:
        if not parent:
            parent = _first(conn, root, args.first_since)
        if not parent:
            return None
        if not _match(conn, root, parent, provider=provider, session=session):
            if provider:
                return None
            raise ValueError("inactive or archived T3 controller")
    db, binding = auto.prepare(root, parent, args.t3_db)
    if binding["epoch"]!=args.epoch or binding["revision"]!=args.revision or binding["guard"]:
        raise ValueError("scope changed during lookup")
    if not bound and args.first_since:
        binding["since"] = _utc(args.first_since)+"Z"
    return db, binding


def callback(args,event):
    if args.provider not in PROVIDERS or not isinstance(event,dict):
        return {}
    sid = _identifier(event.get("session_id" if args.provider=="codex" else "conversationId"))
    args.session = sid
    name=context._input(args,event)
    if not name or name=="Stop" and event.get("stop_hook_active") is not False:
        return {}
    match = resolve(args,args.provider,sid)
    if not match:
        return {}
    db, binding = match
    # Also works when the optional periodic observer is asleep. Never switch
    # project owners or authorize work. Only the input hook classifies the requested reply.
    with transaction(db,read=True,timeout=.25) as conn:
        row = monitor._row(conn,binding["project"],binding["epoch"])
    if not row or name!="PostToolUse" or time.time()-row["heartbeat"]>=20:
        try:
            monitor.tick(db,binding,interval=15)
        except monitor.ConcurrentObservation:
            # A periodic poll may have committed while reading T3. Reuse only
            # its fresh same-scope snapshot and recheck the live input below.
            with transaction(db,read=True,timeout=.25) as conn:
                latest = monitor._row(conn,binding["project"],binding["epoch"])
            if (not latest or latest["binding"]!=encode(binding)
                    or not 0<=time.time()-latest["heartbeat"]<20
                    or row and latest["heartbeat"]<=row["heartbeat"]):
                raise
    origin=steer=None
    if name not in ("PostToolUse","Stop"):
        raw=event.get("prompt" if args.provider=="codex" else "lastUserInput")
        with _open(binding["t3"]) as t3:
            if not _match(t3,args.directory,binding["parent"],provider=args.provider,session=sid):
                return {}
            try:
                origin,steer=callback_input(t3,binding["parent"],args.provider,raw)
            except (ValueError,TypeError,RecursionError,sqlite3.Error):
                # A verified session with an unreadable input still supersedes
                # the previous execution request. Do not silently keep it live.
                origin="unknown"
    for field in ("project","controller","parent"):
        setattr(args,field,binding[field])
    args.db=db

    def live():
        with _open(binding["t3"]) as t3:
            if _match(t3,args.directory,args.parent,provider=args.provider,session=sid):
                return active_user_input(t3,args.parent,ending=name=="Stop")

    return context.respond(args,event,origin=origin,steer=steer,live=live)


def _command(args,provider,*,pinned=False):
    argv=[sys.executable,"-I","-S","-B",str(Path(__file__).resolve()),"hook",
          "--directory",str(args.directory),"--t3-db",str(args.t3_db)]
    if provider == "codex" and not pinned:
        argv.extend(["--provider",provider,"--follow-binding"])
    else:
        scope = ["--parent",args.parent] if args.parent else ["--first-since",args.first_since]
        argv.extend(["--epoch",str(args.epoch),"--revision",str(args.revision),
                     "--provider",provider,*scope])
    if not all(x and x.isprintable() for x in argv):
        raise ValueError("unsupported character in hook path")
    if os.name=="nt":
        if any(set(x)&set('"&|^<>%!$`') for x in argv):
            raise ValueError("unsupported Windows hook path")
        return " ".join('"'+x+'"' if " " in x else x for x in argv)
    return shlex.join(argv)


def _inactive_bundle(root):
    """a6 supervisors run the candidate with the same watch --once as live ticks."""
    archive = getattr(getattr(__spec__, "loader", None), "archive", None)
    if not archive:
        return False  # standalone, unpacked daily.py
    from examples import fleet
    path = Path(archive)
    base = fleet.folder(root)
    if not (base/"active.json").is_file():
        return True
    active = fleet.read(base/"active.json")
    if path.parent != base or path.name != active["commit"]+".pyz":
        return True
    if path.is_symlink() or fleet.sha(path.read_bytes()) != active["digest"]:
        raise ValueError("invalid installed observer")
    return False


def _probe(db, binding):
    from zstack.observe import CHILD_OVERFLOW

    # Keep the original scope for the read-only T3 lookup. Copy committed WAL
    # pages too, then disconnect from the live ledger before the first write.
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder)/"decision.sqlite"
        dest = sqlite3.connect(copy)
        try:
            with transaction(db, read=True) as source:
                source.backup(dest)
            dest.execute("PRAGMA journal_mode=DELETE")
        finally:
            dest.close()
        # A fresh or pre-10.3 ledger can need several pages. A failed probe
        # discards this copy, so the next attempt would start at page one again.
        # Stay inside the fleet timeout and never retry other observation issues.
        deadline = time.monotonic() + 20
        previous = ()
        captured = 0
        while True:
            result = monitor.tick(copy, binding, interval=15)
            captured += result["captured"]
            result["captured"] = captured
            if result["issues"] != [CHILD_OVERFLOW] or time.monotonic() >= deadline:
                return result
            with transaction(copy, read=True) as conn:
                snapshots = tuple(row[0] for row in conn.execute(
                    "SELECT snapshot FROM z_child_cache ORDER BY origin,child"))
            if snapshots == previous:
                return result
            previous = snapshots


def handoff_options(parser):
    parser.add_argument("--to")
    parser.add_argument("--reason")
    parser.add_argument("--handoff",help="UTF-8 JSON with to and reason")
    parser.add_argument("--apply",action="store_true")


def stop_options(parser):
    choice=parser.add_mutually_exclusive_group()
    choice.add_argument("--with-stop",dest="stop_enabled",action="store_true",default=None)
    choice.add_argument("--without-stop",dest="stop_enabled",action="store_false",default=None)


def _handoff(args):
    if args.handoff:
        if args.to is not None or args.reason is not None:
            raise ValueError("use --handoff or --to with --reason")
        from zstack.__main__ import load_file
        entry=load_file(args.handoff)
        fields(entry,("to","reason"))
    else:
        entry=dict(to=args.to,reason=args.reason)
    return dict(to=key(entry["to"]),reason=text(entry["reason"],"reason"))


def _prior_commands(root, previous, provider):
    scope=SimpleNamespace(directory=root,t3_db=Path(previous["t3"]),epoch=previous["epoch"],
                          revision=previous["revision"],parent=previous["parent"])
    yield _command(scope,provider,pinned=True)
    # Hooks installed before the first parent was known use the same cutoff,
    # but can spell the fraction with fewer trailing zeroes.
    seconds, fraction=_utc(previous["since"]).split(".")
    scope.parent=None
    for width in range(len(fraction.rstrip("0")),7):
        scope.first_since=seconds+("."+fraction[:width] if width else "")+"Z"
        yield _command(scope,provider,pinned=True)


def migrate_hooks(args, *, stage_profile=None):
    """Replace only exact installed Codex handlers without rotating the owner."""
    from examples.fleet import lock
    from examples.local_hooks import stage

    root=args.directory
    with lock(root/".zstack",name="rebind.lock") if args.apply else nullcontext():
        _, binding=resolve(args)
        with stage(root,{"codex":_command(args,"codex")},apply=args.apply,
                   stop=getattr(args,"stop_enabled",None),
                   previous=lambda p: tuple(_prior_commands(root,binding,p))) as result:
            if result["applied"] and stage_profile:
                with stage_profile(root,args.parent,args.epoch,args.revision):
                    pass
            return dict(result,action="migrate-hooks")


def rebind(args, *, maintenance=None, stage_profile=None):
    """Validate against local metadata, then advance the ledger with matching hooks."""
    from examples.fleet import lock
    from examples.local_hooks import stage

    handoff=_handoff(args)
    root, db, project=auto._local(args.directory)
    parent=_identifier(args.parent)
    with lock(root/".zstack",name="rebind.lock") if args.apply else nullcontext():
        with transaction(db,read=True) as conn:
            state, current=auto._read(conn,project)
            rows=(conn.execute("SELECT binding FROM z_watch WHERE project=? ORDER BY epoch",(project,)).fetchall()
                  if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='z_watch'").fetchone() else ())
        history=[json.loads(r[0]) for r in rows]
        previous=current or (history[-1] if history else None)
        if not previous:
            raise ValueError("expected an existing observation binding")
        old_version=(previous["epoch"],previous["revision"])
        version=(state["epoch"],state["revision"])
        revised=(not current and previous["epoch"]<state["epoch"] and previous["revision"]<state["revision"])
        enrolled=(next((b for b in history if (b["epoch"],b["revision"])==(args.epoch,args.revision)),None)
                  if stage_profile else None)
        # Fleet's enrolled profile names the installed hooks, even if monitor --once
        # already enrolled the revised epoch. Daily's explicit flags name the ledger.
        valid_caller=(bool(enrolled) and (args.epoch,args.revision)<=version
                      if stage_profile else (args.epoch,args.revision)==version)
        prior_bindings=(enrolled,) if stage_profile else tuple(history)
        stale_hooks=(bool(stage_profile and (args.epoch,args.revision)<version) or revised)
        if (not valid_caller and not stage_profile):
            raise ValueError("expected a matching, unguarded binding and a rebindable parent")
        if not stale_hooks and not stage_profile and len(history)>1:
            from examples.local_hooks import _PATHS, _read
            older={cmd for b in history[:-1] for p in PROVIDERS for cmd in _prior_commands(root,b,p)}
            stale_hooks=any((raw:=_read(root/rel)) is not None and any(cmd.encode() in raw for cmd in older)
                            for rel in _PATHS.values())
        if (not valid_caller or len(parent)>256
                or not (revised or current and old_version==version and previous["controller"]==state["controller"])
                or not stale_hooks and previous["parent"]==parent
                or any(Path(b["directory"])!=root or Path(b["t3"])!=args.t3_db
                       or b.get("guard") or b.get("required_context") for b in (*prior_bindings,previous))):
            raise ValueError("expected a matching, unguarded binding and a rebindable parent")
        with _open(args.t3_db) as conn:
            if parent not in primary_threads(conn,root,maintenance) or not _match(conn,root,parent):
                raise ValueError("expected a top-level controller in this project")

        # Rebind is a handoff even when a plan revision already advanced the epoch.
        epoch,revision=state["epoch"]+1,state["revision"]
        new=SimpleNamespace(directory=root,t3_db=args.t3_db,parent=parent,epoch=epoch,revision=revision)
        commands={provider:_command(new,provider) for provider in PROVIDERS}
        def prior(provider):
            return tuple(cmd for b in prior_bindings for cmd in _prior_commands(root,b,provider))

        result=dict(applied=args.apply,bound_parent=parent,epoch=epoch,revision=revision,controller=handoff["to"])
        with stage(root,commands,apply=args.apply,previous=prior) as hook_result:
            result["changed_hooks"]=hook_result["changed"]
            if args.apply:
                actor={k:state[k] for k in ("project","controller","epoch")}
                with stage_profile(root,parent,epoch,revision) if stage_profile else nullcontext():
                    apply(db,"handoff",dict(actor,**handoff),rebind=(previous,parent))
        return result


def command(args):
    if args.action in ("rebind","migrate-hooks"):
        from examples import fleet
        if fleet.profile(args.directory) is not None:
            raise ValueError(f"use fleet {args.action} for an enrolled project")
        return rebind(args) if args.action=="rebind" else migrate_hooks(args)
    if args.action=="configure":
        from examples.local_hooks import configure
        from examples import fleet
        if fleet.profile(args.directory) is not None:
            raise ValueError("use fleet migrate-hooks for an enrolled project")
        if not args.remove:
            result=resolve(args)
            if args.parent and not result:
                raise ValueError("unverified parent")
        return configure(args.directory,{p:_command(args,p) for p in args.providers},
                         apply=args.apply,remove=args.remove,stop=getattr(args,"stop_enabled",None))
    if args.action=="check":
        result=resolve(args)
        if not result:
            return dict(status="waiting_for_first_parent",bound_parent=None,
                        coverage="unknown",unmonitored_threads=None)
        from zstack.record import overview
        db,binding=result
        with transaction(db,read=True) as conn:
            status=overview(conn,monitor._state(conn,binding))
            captured=conn.execute("SELECT count(*) FROM z_turns WHERE project=? AND epoch=?",
                         (binding["project"],binding["epoch"])).fetchone()[0] if status.get("observation") else 0
        info=monitor.health(status)
        from examples import fleet
        profile=fleet.profile(args.directory) or {}
        return dict(info,captured=captured,status="bound" if info["bound_parent"] else "ready",
                    **coverage(args.t3_db,args.directory,info["bound_parent"],profile.get("maintenance")))
    try:
        isolated = args.action=="probe" or (args.once and _inactive_bundle(args.directory))
    except auto._ERRORS:
        print(encode(dict(status="unavailable")))
        return 1
    last=None
    while True:
        try:
            result=resolve(args)
            if result:
                obs=_probe(*result) if isolated else monitor.tick(*result,interval=15)
                summary=dict(status=obs["status"],children=len(obs["children"]))
                summary["would_capture" if isolated else "captured"]=obs["captured"]
            else:
                summary=dict(status="waiting_for_first_parent")
        except auto._ERRORS:
            summary=dict(status="unavailable")
        if isolated:
            summary["isolated"]=True
        if summary!=last:
            print(encode(summary),flush=True)
            last=summary
        if args.once or isolated:
            return None if summary["status"] in ("ok","waiting_for_first_parent") else 1
        time.sleep(15)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("configure","watch","probe","check","hook","rebind","migrate-hooks"))
    cli.add_argument("--directory",required=True,type=Path)
    cli.add_argument("--t3-db",type=Path,default=Path.home()/".t3/userdata/statev2.sqlite")
    scope=cli.add_mutually_exclusive_group(required=True)
    scope.add_argument("--parent")
    scope.add_argument("--first-since")
    scope.add_argument("--follow-binding",action="store_true")
    cli.add_argument("--epoch",type=int)
    cli.add_argument("--revision",type=int)
    cli.add_argument("--provider",choices=PROVIDERS)
    cli.add_argument("--providers",choices=PROVIDERS,nargs="+",default=PROVIDERS)
    handoff_options(cli)
    stop_options(cli)
    cli.add_argument("--stop",action="store_true",help="receive only the optional Codex Stop event")
    cli.add_argument("--remove",action="store_true")
    cli.add_argument("--once",action="store_true")
    args=cli.parse_args()
    if args.stop and (args.action!="hook" or not args.follow_binding or args.provider!="codex"):
        cli.error("--stop requires a bound Codex hook")
    if args.stop_enabled is not None and (args.action not in ("configure","migrate-hooks") or args.remove):
        cli.error("Stop selection requires configure or migrate-hooks")
    if args.follow_binding:
        if (args.action != "hook" or args.provider != "codex"
                or args.epoch is not None or args.revision is not None):
            cli.error("--follow-binding is only for a project Codex hook without version flags")
    elif args.epoch is None or args.revision is None:
        cli.error("--epoch and --revision are required for a pinned scope")
    if args.action=="rebind" and (not args.parent or args.remove or args.once):
        cli.error("rebind requires --parent")
    if args.action=="migrate-hooks" and (args.remove or args.once):
        cli.error("migrate-hooks only upgrades installed Codex hooks")
    if args.action!="rebind" and any((args.to,args.reason,args.handoff)):
        cli.error("handoff options require rebind")
    if args.action=="hook":
        try:
            args.directory=args.directory.resolve(strict=True)
            args.t3_db=args.t3_db.resolve(strict=True)
            raw=sys.stdin.buffer.read(2097153)
            value=callback(args,json.loads(raw,object_pairs_hook=_unique)) if len(raw)<=2097152 else {}
        except Exception:
            # Provider callbacks are best effort and must never interrupt an active turn.
            value={}
        print(encode(value))
        return 0
    args.directory=args.directory.resolve()
    args.t3_db=args.t3_db.resolve()
    if args.action=="check":
        try:
            result=command(args)
        except auto._ERRORS:
            print(encode(dict(status="unavailable")))
            return 1
    else:
        result=command(args)
    if isinstance(result,dict):
        print(encode(result))
        return 0
    return result


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except auto._ERRORS as exc:
        sys.exit("Check project binding and existing settings: "+str(exc))
