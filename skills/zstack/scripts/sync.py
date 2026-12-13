"""Exchange only immutable experience files, without staging the user's checkout."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import urlopen

if __package__:
    from . import experiences
else:
    import experiences

REMOTE = "Sisyphus27/zstack"
PREFIX = "zstack/experiences/"


def check_private():
    if shutil.which("gh"):
        result = subprocess.run(["gh", "api", "--hostname", "github.com", "repos/" + REMOTE],
                                capture_output=True, timeout=12, env={**os.environ, "GH_PROMPT_DISABLED": "1"})
        if not result.returncode:
            info = json.loads(result.stdout)
            if info["private"] and info["full_name"] == REMOTE:
                return
            raise ValueError("目标仓库或私有状态已改变")
    # SSH-only setups: authenticated fetch must work and anonymous Git must require login.
    try:
        with urlopen(f"https://github.com/{REMOTE}.git/info/refs?service=git-upload-pack", timeout=10):
            pass
    except HTTPError as exc:
        if exc.code == 401:
            return
        raise
    raise ValueError("无法确认目标仓库仍为私有，暂不上传")


class Exchange:
    def __init__(self, repo, data):
        self.repo = repo
        self.data = data

    def git(self, *args, raw=None, index=None):
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"}
        for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            env.pop(var, None)
        env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
        if index:
            env["GIT_INDEX_FILE"] = str(index)
        return subprocess.run(["git", *args], cwd=self.repo, env=env, input=raw, capture_output=True,
                              check=True, timeout=25).stdout

    def verify_origin(self):
        allowed = {f"git@github.com:{REMOTE}.git", f"https://github.com/{REMOTE}.git",
                   f"ssh://git@github.com/{REMOTE}.git"}
        for flags in ([], ["--push"]):
            url = self.git("remote", "get-url", *flags, "--all", "origin").decode().strip()
            if url not in allowed and url + ".git" not in allowed:
                raise ValueError("只允许同步到指定的 ZStack 私有仓库")

    def exchange(self):
        self.verify_origin()
        self.git("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
                 "origin", "refs/heads/main:refs/remotes/origin/main")
        tip = self.git("rev-parse", "refs/remotes/origin/main").decode().strip()
        remote = self.git("ls-tree", "-r", "--name-only", tip, "--", PREFIX).decode().splitlines()
        shared = self.data / "experiences"
        received = 0
        for name in remote:
            rev = name.removeprefix(PREFIX).removesuffix(".json")
            if not experiences.VERSION.fullmatch(rev) or rev.startswith("L") or not name.endswith(".json"):
                continue
            dest = shared / (rev + ".json")
            if not dest.exists():
                raw = self.git("show", tip + ":" + name)
                experiences.decode_shared(rev, raw)
                experiences.write_once(dest, raw)
                received += 1

        pending = {}
        for path in sorted((self.data / "outbox").glob("X*.json")):
            raw = path.read_bytes()
            experiences.decode_shared(path.stem, raw)
            if PREFIX + path.name in remote:
                if self.git("show", tip + ":" + PREFIX + path.name) != raw:
                    raise ValueError(f"远端有不同内容，保留双方版本 {path.name}")
                path.unlink(missing_ok=True)
            else:
                pending[path] = raw
        if pending:
            check_private()
            self.publish(tip, pending)
            for path, raw in pending.items():
                experiences.write_once(shared / path.name, raw)
                path.unlink(missing_ok=True)
        return received, len(pending)

    def publish(self, tip, pending):
        # Parent = fetched main, never local HEAD. A competing push rejects this commit.
        with tempfile.TemporaryDirectory() as temp:
            index = Path(temp) / "index"
            self.git("read-tree", tip, index=index)
            for path, raw in pending.items():
                blob = self.git("hash-object", "-w", "--stdin", raw=raw).decode().strip()
                self.git("update-index", "--add", "--cacheinfo", "100644", blob, PREFIX + path.name, index=index)
            tree = self.git("write-tree", index=index).decode().strip()
        commit = self.git("-c", "user.name=ZStack", "-c", "user.email=zstack@users.noreply.github.com",
                          "commit-tree", tree, "-p", tip, "-m", "Sync ZStack experience revisions").decode().strip()
        self.git("push", "--porcelain", "--no-follow-tags", "origin", commit + ":refs/heads/main")


def sync(data, *, force=False):
    settings = data / "local.json"
    if os.getenv("ZSTACK_OFFLINE") == "1" or not settings.exists():
        return False
    stamp = data / ".last-sync"
    try:
        queued = any((data / "outbox").glob("X*.json"))
        if not force and not queued and stamp.exists() and time.time() - stamp.stat().st_mtime < 600:
            return True
        repo = Path(json.loads(settings.read_bytes())["repo"])
        client = Exchange(repo, data)
        try:
            received, sent = client.exchange()
        except subprocess.CalledProcessError as exc:
            if b"[rejected]" not in exc.stdout:
                raise
            received, sent = client.exchange()
        stamp.touch()
        if force or received or sent:
            print(f"经验同步完成，收到 {received} 条，发送 {sent} 条。", file=sys.stderr)
        return True
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            reason = f"git {exc.cmd[1]} 失败，检查网络、仓库和权限"
        else:
            reason = str(exc)
        print(f"经验同步未完成（{reason}）。继续使用本机案例，待发内容保留。", file=sys.stderr)
        return False
