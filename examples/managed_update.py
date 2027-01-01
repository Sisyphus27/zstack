"""Offline convergence for an existing, idle installation. No hook or trust edits.

Run this file from an authenticated release with -I -S -B. The caller serializes
upgrades, stops the observer and checks the controller is idle. Never install
code from a project package. Keep all backups private, outside source control.
"""
import argparse
from contextlib import redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import zipfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import install
from examples import migrate_project as project
from examples.switch import RESEARCH, check_launcher, research_guide, switch
from zstack import __version__


class ManualReview(ValueError):
    """Files outside the supported automatic migration need attention."""


# 1df4592, skills/z-mode/harness-t3.md before expanding <PSTACK_DIR>.
_A6_MAPPING = "44c3a4aa933fac7a16591c5cb8dcbc429e50cc2dd8d6eccbc0489af769ff5503"
# a96157f, from the same template.
_V10_3_1_MAPPING = "eed3953e7cc0a45236c4d958b4444d78866d763450be49ab2d091e2443f64099"
# 37b3c3f, shared with 10.4.0 through 10.8.1.
_V0_10_9_MAPPING = "8bd78c03d13bb40b538f5e681a0c6732d004970544c870b0d039a2f008f491cb"
# 731ce75, shared by 0.10.10 through 0.10.12.
_V0_10_12_MAPPING = "0907af9e74aaf999545ef679455b35e7714a895602f6da0d90a7dc32b47ff604"
# 0f4cdb7, shared by 0.10.13 through 0.11.2.
_V0_11_2_MAPPING = "1200fdda9f415616b0201790b3bfbb376305ded8818a1143d44caa0c73b9c4b4"
# 10.8.1 vendor/pstack/source.json, also shipped in 0.10.9.
_PSTACK_PRIORS = {"401a34a6fa0babee57d8da10e671ae4305b38fb7db4af56a6643214fcd39e648"}


def _check_rules(home):
    # Full installation can retire skills and rewrite customized files.
    # Compare only. In particular, never replace hard-linked provider rules.
    base = home / ".pstack"
    expected = {}
    mappings = {}
    for client, rules in ((".codex/skills", ".codex/AGENTS.md"),
                          (".gemini/config/skills", ".gemini/GEMINI.md")):
        skills = home / client
        codex = client.startswith(".codex/")
        skill = skills / "z-mode"
        try:
            expected[home / rules] = install.rules(home / rules, skill, base)
        except ValueError:
            # A daily entry must not be taken over by a legacy rollout.
            raise ManualReview() from None
        if codex:
            expected[skill / "agents/openai.yaml"] = install.SHORTCUT_POLICY
        for name in ("harness-t3.md", "overlay.md", "aris.md", "aris_check.py"):
            raw = (install.SKILL / name).read_bytes()
            fileset = mappings if name == "harness-t3.md" else expected
            fileset[skill / name] = raw.replace(b"<PSTACK_DIR>", base.as_posix().encode()).replace(
                b"<ZMODE_DIR>", skill.as_posix().encode())
        for name in install.SHORTCUTS:
            path = skills / name / "SKILL.md"
            if path.is_file() and install.SHORTCUT_MARKER.encode() not in path.read_bytes():
                continue  # Installer leaves unrelated third-party skills alone.
            expected[path] = install.shortcut(name, base, codex=codex)
            if codex:
                expected[path.parent / "agents/openai.yaml"] = install.SHORTCUT_POLICY
    if any(not p.is_file() or p.read_bytes() != raw for p, raw in expected.items()):
        raise ManualReview()
    return mappings


def _render(home):
    # Use the real --sync implementation in a disposable profile. No user
    # profile writes during preflight, even for a version that adds files.
    prefix = Path(".zstack/runtime")
    launchers = [Path(d) / "z-mode/SKILL.md" for d in (".codex/skills", ".gemini/config/skills")]
    if set(switch(home, dry=True)) - {home / p for p in launchers}:
        raise ManualReview()
    install.sync(home, True)
    template = (install.SKILL / "SKILL.md").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp).resolve()
        for rel in launchers:
            (stage / rel).parent.mkdir(parents=True)
            (stage / rel).write_bytes(template.replace("<PSTACK_DIR>", (stage / ".pstack").as_posix()).encode())
        with redirect_stdout(StringIO()) as out:
            install.sync(stage, False)
        digest = json.loads(out.getvalue().splitlines()[-1])["sha256"]
        desired = {home / p.relative_to(stage): p.read_bytes() for p in (stage / prefix).rglob("*") if p.is_file()}
    for rel in launchers:
        guide, content = research_guide(home / rel, (home / ".pstack").as_posix())
        desired[guide] = content
        desired[home / rel] = template.replace("<PSTACK_DIR>", (home / ".pstack").as_posix()).encode()
    return desired, digest


def _bytes(p):
    if p.as_posix().endswith("/z-mode/" + RESEARCH) and not os.path.lexists(p):
        if p.resolve() != p:
            raise ManualReview()
        return None
    if p.resolve(strict=True) != p or install.is_link(p):
        raise ManualReview()
    return project._required(p)


def _pstack(base, desired, existing):
    # local_files verifies the authenticated release. A self-declared local
    # manifest must never authorize overwriting edits. No add/remove/rename.
    pin, files = install.local_files()
    manifest = base / "source.json"
    raw = _bytes(manifest)
    if raw != files["source.json"] and sha256(raw).hexdigest() not in _PSTACK_PRIORS:
        raise ManualReview()
    previous = json.loads(raw)["blobs"]
    if previous.keys() != pin["blobs"].keys():
        raise ManualReview()
    for name, blob in previous.items():
        path = base / name
        old = _bytes(path)
        if install.blob_id(old) != blob:
            raise ManualReview()
        existing[path], desired[path] = old, files[name]
    # Write the new manifest only after all corresponding files.
    existing[manifest], desired[manifest] = raw, files["source.json"]


def _preflight(home, root):
    mappings = _check_rules(home)
    desired, digest = _render(home)
    desired.update(mappings)
    existing = {p: _bytes(p) for p in desired}
    _pstack(home / ".pstack", desired, existing)
    # Validate the same bytes we back up, including both launchers. Only
    # an exact prior mapping expanded for this home can be replaced.
    prefix = (home / ".pstack").as_posix()
    base = prefix.encode()
    for path, target in mappings.items():
        entry = path.with_name("SKILL.md")
        if check_launcher(entry, prefix, desired[entry]) != existing[entry]:
            raise ManualReview()
        old = existing[path]
        if old != target:
            template = old.replace(base, b"<PSTACK_DIR>")
            if (template.replace(b"<PSTACK_DIR>", base) != old or
                    sha256(template).hexdigest() not in (_A6_MAPPING, _V10_3_1_MAPPING,
                                                         _V0_10_9_MAPPING, _V0_10_12_MAPPING, _V0_11_2_MAPPING)):
                raise ManualReview()
    runtime = home / ".zstack/runtime/zstack"
    if {p.name for p in runtime.glob("*.py")} != install.RUNTIME_FILES:
        raise ManualReview()
    preview = project.migrate(root)
    _, target = project._upgrade(project._snapshot(root))
    with zipfile.ZipFile(BytesIO(target[".zstack/v10.pyz"])) as z:
        code = {n: z.read(n) for n in z.namelist() if n != "project.json"}
    package = project._hash(code)
    # A local manifest alone cannot establish the provenance of old code.
    installed = {"__main__.py": code["__main__.py"]}
    for name in install.RUNTIME_FILES:
        if code["zstack/" + name] != desired[runtime / name]:
            raise ValueError("release mismatch")
        installed["zstack/" + name] = existing[runtime / name]
    if installed != code and project._hash(installed) not in project._RELEASES:
        raise ManualReview()
    manifest = {"format": "zstack-runtime/1", "files": {
        n: install.blob_id(existing[runtime / n]) for n in install.RUNTIME_FILES}}
    if existing[runtime.parent / ".zstack-runtime.json"] != (json.dumps(
            manifest, sort_keys=True, indent=2) + "\n").encode():
        raise ManualReview()
    changes = [p for p in desired if existing[p] != desired[p]]
    result = dict(version=__version__, sha256=digest, package_sha256=package, applied=False,
                  host_pending=len(changes), pending=len(changes) + len(preview["changes"]))
    return result, existing, desired, changes


def update(action, directory, home, backup=None):
    if install.is_link(directory) or install.is_link(home):
        raise ManualReview()
    root = directory.resolve(strict=True)
    home = home.resolve(strict=True)
    report, before, target, changes = _preflight(home, root)
    if action == "check" or not report["pending"]:
        return report
    if action != "apply" or backup is None:
        raise ValueError("new backup required")
    folder = project._private(backup, root)
    folder.mkdir(mode=0o700)
    for p in changes:
        if before[p] is None:
            continue
        saved = folder / "host" / p.relative_to(home)
        saved.parent.mkdir(parents=True, exist_ok=True)
        with saved.open("xb") as f:
            f.write(before[p])
            f.flush()
            os.fsync(f.fileno())
    done = []
    migrated = False
    try:
        if any(_bytes(p) != raw for p, raw in before.items()):
            raise ValueError("concurrent host change")
        for p in changes:
            if _bytes(p) != before[p]:
                raise ValueError("concurrent file change")
            if before[p] is None:
                p.parent.mkdir(exist_ok=True)
                if p.resolve()!=p:
                    raise ManualReview()
                with p.open("xb") as f:
                    f.write(target[p])
            else:
                project._write(p, target[p])
            done.append(p)
        migrated = project.migrate(root, apply=True, backup=folder / "project")["applied"]
        after = _preflight(home, root)[0]
        if after != dict(report, pending=0, host_pending=0):
            raise ValueError("postflight failed")
        return dict(after, applied=True)
    except BaseException:
        try:
            if migrated:
                project.migrate(root, apply=True, rollback=folder / "project")
        finally:
            conflicts = []
            for p in reversed(done):
                try:
                    raw = _bytes(p)
                    if raw == target[p]:
                        project._write(p, before[p])
                    elif raw != before[p]:
                        conflicts.append(p)
                except (OSError, ValueError):
                    conflicts.append(p)
            if conflicts:
                raise ManualReview()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "apply"])
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    try:
        with redirect_stdout(StringIO()):
            result = update(**vars(args))
    except Exception as error:
        print(json.dumps({"error": "manual_review" if isinstance(error, ManualReview) else "update_failed"}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
