"""One signed release, independent local installations. No remote project data."""
import argparse
import concurrent.futures
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import tempfile
import time
import zipfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples import release_channel as channel
from zstack.local_t3 import _open
from zstack.journal import _root

HOME = Path.home() / ".zstack"
ROOT = Path(__file__).resolve().parents[1]
PY = [sys.executable, "-I", "-S", "-B"]
HOOKS = (".codex/hooks.json", ".agents/hooks.json")
ENTRY = b"""import sys
sys.stdout.reconfigure(encoding="utf-8")
if sys.argv[1]=='watch' and '--once' not in sys.argv:
    from examples.fleet import supervise
    supervise(sys.argv[2:])
elif sys.argv[1]=='research-chat':
    from examples.t3_chat import main
    del sys.argv[1]
    raise SystemExit(main())
else:
    from examples.daily import main
    raise SystemExit(main())
"""


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def folder(root):
    return HOME / "deploy" / sha(os.path.normcase(str(root)).encode())


def read(path):
    return json.loads(path.read_bytes())


def profile(root):
    path=folder(root)/"profile.json"
    if not os.path.lexists(path):
        return None
    from zstack.project import _checked
    cfg=json.loads(_checked(path))
    require(Path(cfg["root"])==root and path.resolve()==path,"wrong or linked profile")
    return cfg


def save(path, data):
    handle, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(json.dumps(data, sort_keys=True).encode())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def run(*args):
    proc = subprocess.run([*PY, *args], stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=40, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if proc.returncode:
        raise ValueError("local check failed")
    return json.loads(proc.stdout.splitlines()[-1])


@contextmanager
def lock(base, *, name="update.lock"):
    # OS releases this lock if the process dies. Never remove another owner's lock.
    path=base/name
    if (path.is_symlink() or getattr(path,"is_junction",lambda: False)()
            or path.exists() and (not path.is_file() or path.stat().st_nlink!=1)):
        raise ValueError("unsafe lock path")
    with path.open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def hooks(root):
    return {n: sha((root/n).read_bytes()) for n in HOOKS}


def idle(cfg):
    # Consult lifecycle metadata only. Include unfinished direct workers even
    # when the last parent turn has already ended.
    terminal = ("completed","failed","error","cancelled","canceled","aborted","interrupted","rolled_back")
    with _open(Path(cfg["t3"])) as db:
        db.create_function("workspace_key",1,_root)
        sql = """SELECT t.thread_id FROM orchestration_v2_projection_threads t
            JOIN projection_projects p ON p.project_id=t.project_id
            WHERE workspace_key(p.workspace_root)=? AND p.deleted_at IS NULL
            AND t.deleted_at IS NULL AND t.archived_at IS NULL"""
        ids = {r[0] for r in db.execute(sql,(_root(cfg["root"]),))}
        if cfg.get("parent") and cfg["parent"] not in ids:
            return False
        if cfg.get("maintenance") and cfg["maintenance"]!=cfg.get("parent"):
            ids.discard(cfg["maintenance"])
        for tid in list(ids):
            for child,phase,delivery in db.execute("""SELECT child_thread_id,status,completion_delivery_state
                      FROM orchestration_v2_projection_subagents WHERE thread_id=?""",(tid,)):
                if phase in ("queued","preparing","starting","running","waiting") or (
                        phase=="completed" and delivery in ("pending","queued")):
                    return False
                if child:
                    ids.add(child)
        for tid in ids:
            row = db.execute("""SELECT status FROM orchestration_v2_projection_runs
                      WHERE thread_id=? ORDER BY ordinal DESC LIMIT 1""",(tid,)).fetchone()
            if row and row[0] not in terminal:
                return False
    return True


def clean(repo):
    require(channel._git(repo,"symbolic-ref","HEAD")==channel.MAIN and
            not channel._git(repo,"status","--porcelain","--untracked-files=all"),
            "expected a clean main checkout")


def archive(repo, commit, dest):
    # Take bytes from the signed tree, never from untracked or ignored files.
    raw = channel._run(repo, "git", "archive", "--format=zip", commit)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for item in z.infolist():
            name = item.filename
            require(not Path(name).is_absolute() and ".." not in Path(name).parts and
                    "\\" not in name and ":" not in name and
                    (item.external_attr >> 28) != 10, "unsafe release member")
        z.extractall(dest)


def pack(src):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        def put(name, data):
            z.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
        chat = (src/"examples/t3_chat.py").is_file()
        put("__main__.py",ENTRY)
        put("examples/__init__.py",b"")
        for name in ("fleet","release_channel","daily"):
            put("examples/"+name+".py",(src/"examples"/(name+".py")).read_bytes())
        if chat:
            for name in ("t3_chat.py","t3_research.py","t3_research.ts"):
                put("examples/"+name,(src/"examples"/name).read_bytes())
        for p in sorted((src/"zstack").glob("*.py")):
            put("zstack/"+p.name,p.read_bytes())
    return buffer.getvalue()


def options(cfg):
    scope = ["--parent",cfg["parent"]] if cfg.get("parent") else ["--first-since",cfg["since"]]
    return ["--directory",cfg["root"],"--t3-db",cfg["t3"],"--epoch",str(cfg["epoch"]),
            "--revision",str(cfg["revision"]),*scope]


def backup_parent(base, cfg):
    # Some users keep a dotfiles repository at HOME. Never put private
    # project backups anywhere in that repository, even if gitignored.
    path = Path(cfg.get("backup_parent", base))
    require(path.is_absolute() and path.resolve(strict=True)==path and path.is_dir(),
            "use an existing private backup directory")
    require(not any(os.path.lexists(p/".git") for p in (path,*path.parents)) and
            not any(path.is_relative_to(Path(cfg[k])) for k in ("root","repo")),
            "backup must be outside source control and the project")
    return path


def apply(base, cfg, commit):
    repo, root = Path(cfg["repo"]), Path(cfg["root"])
    with lock(base), tempfile.TemporaryDirectory() as tmp:
        enrolled=profile(root)
        require(not enrolled or all(enrolled.get(k)==cfg.get(k)
                for k in ("parent","epoch","revision","hooks")),"profile changed")
        active = read(base/"active.json") if (base/"active.json").exists() else None
        if active:
            channel._ancestor(repo,active["commit"],commit)
        parent = backup_parent(base,cfg)
        clean(repo)
        channel._ancestor(repo,"HEAD",commit)
        require(hooks(root)==cfg["hooks"],"review changed hooks")
        require(idle(cfg),"busy")
        src = Path(tmp).resolve()
        archive(repo,commit,src)
        script = src/"examples/managed_update.py"
        preview = run(script,"check","--directory",root)
        payload = pack(src)
        candidate = base/(commit+".pyz")
        if not candidate.exists():
            with candidate.open("xb") as stream:
                stream.write(payload)
        require(not candidate.is_symlink() and candidate.read_bytes()==payload,"observer changed")
        check = run(candidate,"check",*options(cfg))
        require(check["status"] in ("waiting_for_first_parent","bound","ready"),"invalid binding")
        # Never use a live watch as a preflight. The candidate must exercise
        # its own monitor on a private copy before any release files change.
        sample = run(candidate,"probe",*options(cfg))
        require(sample.get("isolated") is True and
                sample.get("status") in ("ok","waiting_for_first_parent"),"observer probe failed")
        clean(repo)
        require(idle(cfg) and hooks(root)==cfg["hooks"],"busy")
        # The reviewed hook dispatches via active.json. Fetching or advancing
        # the source cannot by itself change the active observer.
        if channel._git(repo,"rev-parse","HEAD")!=commit:
            channel._git(repo,"merge","--ff-only","--no-edit",commit)
        require(channel._git(repo,"rev-parse","HEAD")==commit,"source changed")
        require(idle(cfg),"busy")
        backup = parent/("backup-"+str(time.time_ns()))
        result = run(script,"apply","--directory",root,"--backup",backup)
        require(result["pending"]==0 and all(result[k]==preview[k] for k in
                ("version","sha256","package_sha256")),"incomplete migration")
        receipt = dict(commit=commit,digest=sha(payload),installed=int(time.time()),
                       **{k:result[k] for k in ("version","sha256","package_sha256")})
        save(base/"active.json",receipt)
        return receipt


def probe(cfg, current):
    repo = Path(cfg["repo"])
    hint = channel.tip(repo,cfg["origin"])
    require(hint,"no release")
    if hint==current:
        return None
    return channel.fetch(repo,cfg["origin"],cfg["public"])


def between_checks(root, seconds):
    """Only an enrolled project with an operator-installed chat inbox can wake
    the active package. Keep this separate from observer probes and hooks."""
    end = time.monotonic() + seconds
    try:
        directory = root/".zstack/t3-chat"
        if not directory.is_dir() or directory.resolve()!=directory:
            return
        from examples.t3_chat import marker_id
        seen = set()
        while time.monotonic() < end:
            for marker in directory.iterdir():
                try:
                    identity = marker_id(marker)
                except FileNotFoundError:
                    continue
                if not identity or (marker,identity) in seen:
                    continue
                seen.add((marker,identity))
                # Use the newly active release even after an in-place upgrade.
                base = folder(root)
                active = read(base/"active.json")
                package = base/(active["commit"]+".pyz")
                require(package.resolve(strict=True)==package and package.parent==base and
                        sha(package.read_bytes())==active["digest"],"invalid chat owner")
                run(package,"research-chat","dispatch",marker)
            time.sleep(min(.5,max(0,end-time.monotonic())))
    finally:
        time.sleep(max(0,end-time.monotonic()))


def supervise(argv):
    root = Path(argv[argv.index("--directory")+1]).resolve()
    base = folder(root)
    cfg = read(base/"profile.json")
    require(Path(cfg["root"])==root,"wrong root")
    log = dict(pid=os.getpid(), channel="checking")
    future = pending = None
    due = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        while True:
            start = time.monotonic()
            try:
                cfg = profile(root)
                current = read(base/"active.json")
                if future and future.done():
                    job, future = future, None
                    due = start + 300
                    pending = job.result()
                    log.update(channel="verified" if pending else "current",checked=int(time.time()))
                if pending:
                    if not idle(cfg):
                        log.update(channel="waiting_idle")
                    else:
                        target, pending = pending, None
                        current = apply(base,cfg,target)
                        log.update(channel="current")
                if not future and not pending and start>=due:
                    future = pool.submit(probe,cfg,current["commit"])
            except Exception as err:
                log.update(channel="retry",reason=type(err).__name__)
                due = start + 120
            try:
                current = read(base/"active.json")
                package = base/(current["commit"]+".pyz")
                require(sha(package.read_bytes())==current["digest"],"invalid observer")
                result = run(package,"watch",*options(profile(root)),"--once")
                require(not result.get("isolated"),"inactive observer")
                log.update(observer=result["status"],commit=current["commit"],tick=int(time.time()))
            except Exception:
                log.update(observer="unavailable")
            try:
                if log["channel"]!="retry":
                    log.pop("reason",None)
                save(base/"health.json",log)
            except OSError:
                pass
            try:
                between_checks(root,max(1,15-(time.monotonic()-start)))
                log.pop("chat_error",None)
            except Exception as err:
                log["chat_error"]=type(err).__name__


def status(root):
    base = folder(root)
    cfg, active, health = [read(base/n) for n in ("profile.json","active.json","health.json")]
    observer = base/(active["commit"]+".pyz")
    check = run(observer,"check",*options(cfg)) if sha(observer.read_bytes())==active["digest"] else {}
    require(active["commit"]==channel._git(Path(cfg["repo"]),"rev-parse","HEAD"),"source differs")
    verify = run(Path(cfg["repo"])/"examples/managed_update.py","check","--directory",root)
    bound=check.get("bound_parent",cfg.get("parent"))
    if "coverage" in check:
        scope={k:check[k] for k in ("coverage","unmonitored_threads")}
    elif bound:
        from zstack.observe import coverage
        scope=coverage(Path(cfg["t3"]),root,bound,cfg.get("maintenance"))
    else:
        scope=dict(coverage="unknown",unmonitored_threads=None)
    age = int(time.time())-health.get("tick",0)
    ok = (0<=age<60 and active["commit"]==health.get("commit") and
          active["commit"]==channel._git(Path(cfg["repo"]),"rev-parse","HEAD")
          and health.get("observer") in ("ok","waiting_for_first_parent")
          and health.get("channel")=="current" and 0<=time.time()-health.get("checked",0)<420
          and scope["coverage"]!="partial"
          and hooks(root)==cfg["hooks"] and not verify["pending"] and
          all(active[k]==verify[k] for k in ("sha256","package_sha256","version")) and
          (check.get("status")=="waiting_for_first_parent" or
           (check.get("status")=="bound" and check.get("observation")=="ok")))
    return dict(active,health=health,age=age,ok=ok,as_of=check.get("as_of"),
                bound_parent=bound,observation=check.get("observation"),**scope)


def _check_hook_runtime(base):
    # The launcher delegates to the active archive. During a rollout an older
    # observer may still be selected and cannot parse a newer hook command.
    active=read(base/"active.json")
    archive=base/(active["commit"]+".pyz")
    require(archive.parent==base and not archive.is_symlink(),"invalid observer path")
    payload=archive.read_bytes()
    require(sha(payload)==active["digest"],"observer changed")
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as package:
            installed=package.read("examples/daily.py")
    except (KeyError,zipfile.BadZipFile) as exc:
        raise ValueError("invalid observer package") from exc
    require(installed.splitlines()==(ROOT/"examples/daily.py").read_bytes().splitlines(),
            "update the active observer before changing hooks")


def rebind(root, args):
    from examples import daily
    from zstack.project import _checked, _write

    base=folder(root)
    with lock(base):
        cfg=profile(root)
        require(cfg and Path(cfg["repo"])==ROOT,"use the enrolled source checkout")
        require(hooks(root)==cfg["hooks"] and idle(cfg),"busy or changed hooks")
        migration=getattr(args,"action",None)=="migrate-hooks"
        if migration or (base/"active.json").exists():
            _check_hook_runtime(base)
        path=base/"profile.json"
        original=_checked(path)

        @contextmanager
        def stage_profile(directory,parent,epoch,revision):
            require(_checked(path)==original and idle(cfg),"profile changed or project busy")
            target=dict(cfg,hooks=hooks(directory))
            if not migration:
                target.update(parent=parent,epoch=epoch,revision=revision,since=None)
            updated=json.dumps(target,sort_keys=True).encode()
            save(path,target)
            try:
                require(_checked(path)==updated,"profile changed during rebind")
                yield
            except BaseException:
                if _checked(path)==updated:
                    _write(path,original)
                raise

        local=SimpleNamespace(**vars(args))
        local.directory=root
        local.t3_db=Path(cfg["t3"])
        local.epoch,local.revision=cfg["epoch"],cfg["revision"]
        if migration:
            local.parent,local.first_since=cfg.get("parent"),cfg.get("since")
            return daily.migrate_hooks(local,stage_profile=stage_profile)
        return daily.rebind(local,maintenance=cfg.get("maintenance"),stage_profile=stage_profile)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action",required=True)
    publish = sub.add_parser("publish")
    publish.add_argument("--origin")
    enroll = sub.add_parser("enroll")
    enroll.add_argument("--origin",required=True)
    enroll.add_argument("--public",required=True)
    enroll.add_argument("--maintenance-thread")
    enroll.add_argument("--backup-parent",type=Path)
    enroll.add_argument("--epoch",type=int,required=True)
    enroll.add_argument("--revision",type=int,required=True)
    enroll.add_argument("--t3-db",type=Path,default=Path.home()/".t3/userdata/statev2.sqlite")
    group = enroll.add_mutually_exclusive_group(required=True)
    group.add_argument("--parent")
    group.add_argument("--first-since")
    check = sub.add_parser("status")
    switch = sub.add_parser("rebind")
    migrate = sub.add_parser("migrate-hooks")
    migrate.add_argument("--apply",action="store_true")
    from examples.daily import handoff_options, stop_options
    stop_options(migrate)
    handoff_options(switch)
    switch.add_argument("--parent",required=True)
    for command in (enroll,check,switch,migrate):
        command.add_argument("--directory",type=Path,required=True)
    a = parser.parse_args()
    if a.action=="publish":
        if not a.origin:
            origins = {d["origin"] for f in (HOME/"deploy").glob("*/profile.json")
                       for d in [read(f)] if Path(d["repo"])==ROOT}
            require(len(origins)==1,"specify the reviewed origin")
            a.origin = origins.pop()
        private = HOME/"release-signing/release"
        public = " ".join(private.with_suffix(".pub").read_text().split()[:2])
        require(os.name=="posix" and not private.stat().st_mode & 0o077,"private signing file needed")
        return dict(published=channel.publish(ROOT,a.origin,private,public))
    root = a.directory.resolve(strict=True)
    if a.action=="status":
        return status(root)
    if a.action in ("rebind","migrate-hooks"):
        a.directory=root
        return rebind(root,a)
    cfg = dict(repo=str(ROOT),root=str(root),public=a.public,origin=a.origin,hooks=hooks(root),
               t3=str(a.t3_db.resolve(strict=True)),epoch=a.epoch,revision=a.revision,
               since=a.first_since,parent=a.parent,maintenance=a.maintenance_thread)
    base = folder(root)
    require(not (base/"active.json").exists(),"already enrolled")
    if a.backup_parent:
        cfg["backup_parent"] = str(a.backup_parent.absolute())
    if (base/"profile.json").exists():
        previous = read(base/"profile.json")
        # A prior incomplete enrollment may add its missing backup location.
        if "backup_parent" not in previous and a.backup_parent:
            previous["backup_parent"] = cfg["backup_parent"]
        require(previous==cfg,"enrollment differs")
    clean(ROOT)
    commit = channel.fetch(ROOT,a.origin,a.public)
    require(commit==channel._git(ROOT,"rev-parse","HEAD"),"first enroll from the signed checkout")
    base.mkdir(mode=0o700,parents=True,exist_ok=True)
    require(base.resolve()==base,"linked enrollment directory")
    backup_parent(base,cfg)
    save(base/"profile.json",cfg)
    return apply(base,cfg,commit)


if __name__=="__main__":
    try:
        answer = main()
        print(json.dumps(answer))
        raise SystemExit(0 if answer.get("ok",True) else 1)
    except (ValueError,KeyError,IndexError,OSError,subprocess.SubprocessError) as error:
        sys.exit("Deployment not confirmed: "+str(error))
