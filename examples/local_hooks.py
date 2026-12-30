"""Preview, add or remove scoped feedback hooks. Never run commands or grant trust."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shlex
import subprocess

from install import is_link
from zstack.intake import _unique
from zstack.project import _checked, _write


_PATHS = {"codex": ".codex/hooks.json", "antigravity": ".agents/hooks.json"}
_EVENTS = ("UserPromptSubmit", "PostToolUse")
_GROUP = "zstack-feedback"


def _command(command):
    if (not isinstance(command, str) or not command or not command.isprintable()
            or command != command.strip() or any(c in command for c in ";&|`$<>%^!")):
        raise ValueError("expected one fixed absolute command")
    argv = shlex.split(command, posix=os.name != "nt")
    if not argv or not Path(argv[0].strip('"')).is_absolute():
        raise ValueError("hook command needs an absolute executable")
    return dict(type="command", command=command, timeout=3)


def _git_guard(root, name, remove):
    """Never change the index or ignore rules. Local excludes work in linked worktrees too."""
    if not any(os.path.lexists(base/".git") for base in (root, *root.parents)):
        return
    env = {k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS="0",
               GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1")

    def git(*args):
        return subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.excludesFile="+os.devnull,
                               *args], cwd=root, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=10)

    index = git("ls-files", "--cached", "--", name)
    if index.returncode or index.stdout:
        raise ValueError("tracked hook or unverifiable Git index: " + name)
    if not remove and git("check-ignore", "--quiet", "--", name).returncode:
        raise ValueError("add " + name + " to the local .git/info/exclude before configuring hooks")


def _conflicts(command, handler):
    if not isinstance(command, str) or command == handler["command"]:
        return True
    normalized = command.casefold().replace("\\", "/").replace('"', "").replace("'", "")
    return ("zstack" in normalized and "context" in normalized
            or re.search(r"(?:^|/)examples/daily\.py\s+hook(?:\s|$)", normalized) is not None)


def _codex(data, handler, remove, prior, stop):
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("unexpected Codex hooks format")
    modified = False
    events = ("Stop",) if stop is False else (*_EVENTS, "Stop")
    for event in events:
        optional = event=="Stop"
        suffix = " --stop" if optional else ""
        target = {"hooks":[_command(handler["command"]+suffix)]}
        old = [{"hooks":[_command(cmd+suffix)]} for cmd in prior]
        uninstall = remove or optional and stop is False
        groups = hooks.get(event, [])
        if not isinstance(groups, list):
            raise ValueError("unexpected Codex hook event")
        found = False
        for index, group in enumerate(groups):
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                raise ValueError("unexpected Codex hook group")
            if group == target or group in old:
                if found:
                    raise ValueError("duplicate Codex feedback hook")
                found = True
                if group in old and group != target:
                    groups[index] = target
                    modified = True
                continue
            for entry in group["hooks"]:
                if not isinstance(entry, dict):
                    raise ValueError("unexpected Codex hook entry")
                if _conflicts(entry.get("command", ""), target["hooks"][0]):
                    raise ValueError("conflicting Codex feedback hook")
        if uninstall and found:
            modified = True
            groups.remove(target)
            if not groups:
                del hooks[event]
        elif not uninstall and not found and (stop is True if optional else not prior):
            if optional and any(not any(g=={"hooks":[handler]} for g in hooks.get(name,()))
                                for name in _EVENTS):
                raise ValueError("Stop requires both scoped feedback hooks")
            modified = True
            hooks[event] = [*groups, target]
    if not modified:
        return
    if hooks:
        data["hooks"] = hooks
    elif remove or stop is False:
        data.pop("hooks", None)


def _merge(provider, raw, command, remove, prior=(), *, stop=None):
    handler = _command(command)
    data = json.loads(raw, object_pairs_hook=_unique) if raw is not None else {}
    if not isinstance(data, dict):
        raise ValueError("expected hook configuration object")
    before = json.dumps(data, allow_nan=False)
    if provider == "codex":
        _codex(data, handler, remove, prior, stop)
    else:
        group = {"PreInvocation":[handler]}
        known = [{"PreInvocation":[_command(cmd)]} for cmd in prior]
        if _GROUP in data and data[_GROUP] != group and data[_GROUP] not in known:
            raise ValueError("conflicting Antigravity feedback hook")
        for key, other in data.items():
            if key != _GROUP and isinstance(other, dict) and isinstance(other.get("PreInvocation"), list):
                if any(isinstance(h, dict) and _conflicts(h.get("command", ""), handler)
                       for h in other["PreInvocation"]):
                    raise ValueError("duplicate Antigravity feedback hook")
        if remove:
            data.pop(_GROUP, None)
        elif not prior or _GROUP in data:
            data[_GROUP] = group
    if before == json.dumps(data, allow_nan=False):
        return raw
    if remove and not data:
        return None
    text = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    if raw and b"\r\n" in raw:
        text = text.replace("\n", "\r\n")
    return text.encode("utf-8-sig" if raw and raw.startswith(b"\xef\xbb\xbf") else "utf-8")


def _read(path):
    if (is_link(path.parent) or is_link(path) or os.path.lexists(path.parent/".git")
            or path.parent.exists() and not path.parent.is_dir()):
        raise ValueError("unsafe project hook location")
    return _checked(path)


def configure(directory: Path, commands: dict, *, apply=False, remove=False, stop=None) -> dict:
    """Merge exact handlers, preserving other keys. Preview unless apply=True."""
    with stage(directory,commands,apply=apply,remove=remove,stop=stop) as result:
        return result


@contextmanager
def stage(directory, commands, *, apply=False, remove=False, previous=None, stop=None, fresh=False):
    """Keep the exact original bytes available until the enclosing operation commits."""
    root = Path(directory).resolve(strict=True)
    codex_home = os.environ.get("CODEX_HOME")
    if (not root.is_dir() or is_link(Path(directory)) or root == root.parent or root == Path.home().resolve()
            or codex_home and root/".codex" == Path(codex_home).absolute()
            or root.name.casefold() in (".codex", ".agents", ".git", ".gemini")):
        raise ValueError("expected a project directory, never a global profile")
    if not isinstance(commands, dict) or not commands or commands.keys() - _PATHS.keys():
        raise ValueError("expected codex and/or antigravity hook commands")
    if stop is not None and (type(stop) is not bool or "codex" not in commands or remove):
        raise ValueError("Stop needs a scoped Codex installation")
    changes = {}
    for provider, name in _PATHS.items():
        if provider not in commands or stop is False and provider!="codex":
            continue
        path = root/name
        raw = _read(path)
        if fresh and raw is not None:
            raise ValueError("existing hooks need review")
        prior = previous(provider) if previous and raw is not None else ()
        if previous and raw is None:
            if provider=="codex" and stop is True:
                raise ValueError("missing Codex hooks")
            continue
        new = _merge(provider, raw, commands[provider], remove, prior, stop=stop)
        if raw != new or not (remove or previous or stop is False):
            _git_guard(root, name, remove or stop is False)
        if raw != new:
            changes[name] = raw, new
    result = dict(action="remove" if remove else "remove-stop" if stop is False else "install",
                  applied=False, changed=list(changes))
    if not apply or not changes:
        yield result
        return
    done, created = [], []
    try:
        for name, (old, new) in changes.items():
            path = root/name
            if not path.parent.exists():
                path.parent.mkdir()
                created.append(path.parent)
            _git_guard(root, name, remove or stop is False)
            if _read(path) != old:
                raise ValueError("hook configuration changed during preflight")
            _write(path, new)
            done.append(name)
        for name, (_, new) in changes.items():
            if _read(root/name) != new:
                raise ValueError("hook configuration changed during installation")
        yield dict(result, applied=True)
    except BaseException:
        for name in reversed(done):
            old, new = changes[name]
            if _read(root/name) == new:
                _write(root/name, old)
        for parent in reversed(created):
            if not is_link(parent) and not any(parent.iterdir()):
                parent.rmdir()
        raise
