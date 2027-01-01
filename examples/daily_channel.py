"""Publish and update the standalone daily entry. No project or T3 state required."""
import argparse
from contextlib import contextmanager, redirect_stdout
from hashlib import sha256
import importlib.util
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
from zipfile import ZipFile

if __package__:
    from . import release_channel as signed
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import release_channel as signed


BRANCH = signed.DAILY
BUNDLE = Path(".local/share/zstack-daily")
CLIENT = Path(".local/share/zstack-daily-update")
STATE = Path(".local/state/zstack-daily/channel")
TOOLS = ("daily_channel.py", "release_channel.py")


def digest(data):
    return sha256(data).hexdigest()


def direct(path):
    if path.resolve() != path or path.is_symlink():
        raise ValueError(f"redirected path: {path}")
    return path


def read(path):
    direct(path)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(f"unsafe file: {path}")
    return path.read_bytes()


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def publish(repo, origin, key):
    """Only a clean publishing checkout at the reviewed, already pushed main."""
    if (signed._git(repo, "symbolic-ref", "HEAD") != signed.MAIN or
            signed._git(repo, "status", "--porcelain", "--untracked-files=all")):
        raise ValueError("expected a clean main checkout")
    sha = signed._git(repo, "rev-parse", "HEAD")
    refs = signed._refs(repo, origin, True, channel=BRANCH)
    if refs[signed.MAIN] != sha:
        raise ValueError("review and push main first")
    if not key.is_absolute() or not direct(key).is_file() or key.is_relative_to(repo):
        raise ValueError("unsafe signing key path")
    public = " ".join(read(key.with_suffix(".pub")).decode().split()[:2])
    if refs.get(BRANCH) == sha:
        return signed.fetch(repo, origin, public, channel=BRANCH)
    if BRANCH in refs:
        signed._ancestor(repo, refs[BRANCH], sha)
    # Check the committed package, not working-tree files or legacy release artifacts.
    with tempfile.TemporaryDirectory() as tmp:
        load_bundle(repo, sha, Path(tmp).resolve())
    return signed.push_signed(repo, origin, key, public, sha, refs, BRANCH)


def load_bundle(repo, sha, stage):
    """Call only after SSH verification, or on the publisher's reviewed main."""
    raw = signed._run(repo, "git", "archive", "--format=zip", sha, "--",
                      "install.py", "vendor/pstack", *("examples/" + t for t in TOOLS))
    tools = {}
    with ZipFile(io.BytesIO(raw)) as archive:
        for entry in archive.infolist():
            if entry.is_dir():
                continue
            name = entry.filename
            rel = PurePosixPath(name)
            if (rel.is_absolute() or ".." in rel.parts or str(rel) != name or
                    "\\" in name or ":" in name or (entry.external_attr >> 28) == 10):
                raise ValueError("unsafe package entry")
            if name in {"examples/" + t for t in TOOLS}:
                tools[rel.name] = archive.read(entry)
            elif name == "install.py" or name.startswith("vendor/pstack/"):
                dest = stage / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as f:
                    f.write(archive.read(entry))
            else:
                raise ValueError("unexpected package entry")
    if set(tools) != set(TOOLS):
        raise ValueError("incomplete daily client")
    for name, data in tools.items():
        compile(data, name, "exec")
    spec = importlib.util.spec_from_file_location("daily_install", stage / "install.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    pin, files = module.local_files()
    if not callable(module.daily_plan):
        raise ValueError("unsupported daily installer")
    return module, pin, files, tools


@contextmanager
def exclusive(state):
    direct(state).mkdir(parents=True, mode=0o700, exist_ok=True)
    # Keep the bare cache and personal-rule backups out of home dotfile repos.
    ignore = direct(state / ".gitignore")
    if not ignore.exists():
        with ignore.open("xb") as f:
            f.write(b"*\n")
    path = direct(state / "update.lock")
    with path.open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def cache(state, origin):
    repo = direct(state / "source.git")
    if not repo.exists():
        signed._git(state, "init", "--bare", "--quiet", "--template=", str(repo))
        signed._git(repo, "remote", "add", "origin", origin)
    if signed._git(repo, "rev-parse", "--is-bare-repository") != "true":
        raise ValueError("expected a dedicated bare cache")
    return repo


def backup(state, home, changes):
    folder = Path(tempfile.mkdtemp(prefix="before-", dir=state))
    manifest = {}
    for path, (before, after) in changes.items():
        name = path.relative_to(home).as_posix()
        manifest[name] = {"old": None if before is None else digest(before), "new": digest(after)}
        if before is not None:
            saved = folder / name
            saved.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            saved.write_bytes(before)
            if read(saved) != before:
                raise ValueError("backup mismatch")
    (folder / "manifest.json").write_bytes(encode(manifest))
    return str(folder)


def managed_hashes(home, plan, *, before=False):
    """Pin only our portion of the two shared user files."""
    versions = {}
    for path, (old, new) in plan.items():
        if path.is_relative_to(home / ".pstack"):
            continue
        raw = old if before else new
        if raw is None:
            continue
        if path in (home / ".codex/AGENTS.md", home / ".gemini/GEMINI.md"):
            begin, end = b"<!-- z-mode:begin -->", b"<!-- z-mode:end -->"
            if begin not in raw or end not in raw:
                continue
            raw = raw[raw.index(begin):raw.index(end) + len(end)]
        versions[path.relative_to(home).as_posix()] = digest(raw)
    return versions


def update(home, *, enrollment=None, apply=False):
    """First use pins origin, public key and exact revision. Updates never re-enroll."""
    state = home / STATE
    with exclusive(state):
        profile = state / "active.json"
        if enrollment is not None:
            if os.path.lexists(profile):
                raise ValueError("already enrolled")
            previous = None
            config = enrollment
        else:
            previous = read(profile)
            config = json.loads(previous)
        origin, public, base = (config[k] for k in ("origin", "public", "commit"))
        if not re.fullmatch("[a-f0-9]{40}", base):
            raise ValueError("invalid pinned revision")
        repo = cache(state, origin)
        sha = signed.fetch(repo, origin, public, channel=BRANCH, previous=base)
        if previous is None and sha != base:
            raise ValueError("unexpected enrollment revision")
        # Retain verified history in the private cache. The rollback floor is
        # active.json, never the head of this cache or the user's source tree.
        signed._git(repo, "update-ref", "refs/zstack/verified", sha)
        with tempfile.TemporaryDirectory(dir=state) as tmp:
            stage = Path(tmp)
            module, pin, files, tools = load_bundle(repo, sha, stage)
            package = home / BUNDLE
            module.INSTALLER = package / "install.py"
            managed = {home / name: v for name, v in config.get("managed", {}).items()}
            plan = module.daily_plan(home, pin, files, previous=managed)
            if previous is not None:
                current = managed_hashes(home, plan, before=True)
                for name, expected in config["managed"].items():
                    if current.get(name) != expected:
                        raise ValueError(f"locally removed or edited entry: {name}")
                if any(old is None for path, (old, _) in plan.items()
                       if path.is_relative_to(home / ".pstack")):
                    raise ValueError("locally removed PStack original")
            # Verify the previous distribution separately from the user's PStack.
            vendor = package / "vendor/pstack"
            installed = config.get("installed", {})
            if previous is not None:
                for name, expected in installed.items():
                    path = home / name
                    if not path.is_relative_to(package) and not path.is_relative_to(home / CLIENT):
                        raise ValueError("unexpected distribution path")
                    if digest(read(path)) != expected:
                        raise ValueError(f"locally edited package: {name}")
            payload = {package / "install.py": read(stage / "install.py")}
            payload.update({home / CLIENT / name: data for name, data in tools.items()})
            dist = module.pstack_plan(vendor, pin, files, initial=previous is None)
            for path, data in payload.items():
                old = module._installed_bytes(path)
                if previous is None and old is not None and old != data:
                    if path != module.INSTALLER or digest(old) != config.get("adopt"):
                        raise ValueError(f"unrecognized installation: {path}")
                dist[path] = old, data
            hashes = {p.relative_to(home).as_posix(): digest(data) for p, (_, data) in dist.items()}
            if previous is not None and installed.keys() != hashes.keys():
                raise ValueError("unexpected distribution inventory")
            record = dict(origin=origin, public=public, commit=sha, installed=hashes,
                          managed=managed_hashes(home, plan))
            # One transaction for the fixed package paths, user entries and last good revision.
            changes = {p: pair for p, pair in {**dist, **plan, profile: (previous, encode(record))}.items()
                       if pair[0] != pair[1]}
            if previous is not None and sha == base and changes:
                raise ValueError("local installation changed without a release")
            result = dict(commit=sha, pending=len(changes), applied=False)
            if changes and apply:
                result["backup"] = backup(state, home, changes)
                module._apply_plan(changes, False, shared_rule=home / ".gemini/GEMINI.md")
                result["applied"] = True
            return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    pub = actions.add_parser("publish")
    pub.add_argument("--origin", required=True)
    enroll = actions.add_parser("enroll")
    enroll.add_argument("--origin", required=True)
    enroll.add_argument("--public", required=True, help="pinned SSH public key")
    enroll.add_argument("--commit", required=True, help="reviewed first daily commit")
    enroll.add_argument("--adopt", help="SHA-256 of an existing standalone installer")
    enroll.add_argument("--apply", action="store_true")
    actions.add_parser("check")
    actions.add_parser("update")
    args = parser.parse_args()
    home = Path.home().resolve()
    if args.action == "publish":
        return {"published": publish(Path(__file__).resolve().parents[1], args.origin,
                                     home / ".zstack/release-signing/release")}
    enrollment = None
    if args.action == "enroll":
        enrollment = dict(origin=args.origin, public=args.public, commit=args.commit, adopt=args.adopt)
    with redirect_stdout(io.StringIO()):
        return update(home, enrollment=enrollment, apply=args.action == "update" or
                      (args.action == "enroll" and args.apply))


if __name__ == "__main__":
    try:
        result = main()
    except Exception as exc:
        if sys.stderr is not None:
            print(str(exc), file=sys.stderr)
        sys.exit(1)
    if sys.stdout is not None:
        print(json.dumps(result, ensure_ascii=False))
