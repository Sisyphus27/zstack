"""Exercise the real Git/SSH path with disposable keys and file-only remotes."""
from contextlib import ExitStack, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from examples import daily_channel as daily
from examples import release_channel as signed

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    return subprocess.check_output(args, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   timeout=40).decode().strip()


@unittest.skipUnless(shutil.which("git") and shutil.which("ssh-keygen"), "requires Git and OpenSSH")
class DailyChannelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, HOME=str(self.base), USERPROFILE=str(self.base))
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, env, clear=True))
        stack.enter_context(redirect_stdout(io.StringIO()))
        self.repo = self.base / "publish"
        self.remote = self.base / "origin.git"
        self.origin = self.remote.as_uri()
        self.key = self.base / "signing"
        run("ssh-keygen", "-q", "-t", "ed25519", "-C", "test", "-N", "", "-f", self.key)
        self.public = " ".join(self.key.with_suffix(".pub").read_text().split()[:2])
        run("git", "init", "--bare", "-b", "main", self.remote)
        run("git", "init", "-b", "main", self.repo)
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("remote", "add", "origin", self.origin)
        shutil.copytree(ROOT / "vendor/pstack", self.repo / "vendor/pstack")
        shutil.copyfile(ROOT / "install.py", self.repo / "install.py")
        (self.repo / "examples").mkdir()
        for name in daily.TOOLS:
            shutil.copyfile(ROOT / "examples" / name, self.repo / "examples" / name)
        (self.repo / "examples/managed_update.py").write_text("raise RuntimeError('legacy')")
        self.first = self.commit("first")
        self.git("push", "origin", "main:" + signed.CHANNEL)
        self.home = self.base / "user 空格"
        self.home.mkdir()
        self.config = dict(origin=self.origin, public=self.public, commit=self.first)

    def git(self, *args):
        return run("git", "-C", self.repo, *args)

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-m", message)
        self.git("push", "origin", "main")
        return self.git("rev-parse", "HEAD")

    def publish(self):
        return daily.publish(self.repo, self.origin, self.key)

    def enroll(self, home=None):
        return daily.update(home or self.home, enrollment=self.config, apply=True)

    def change(self):
        script = self.repo / "install.py"
        raw = script.read_bytes()
        script.write_bytes(raw.replace("科研方法索引".encode(), "方法索引新版".encode()))
        self.assertNotEqual(raw, script.read_bytes())
        return self.commit("second")

    def test_three_independent_clients_follow_daily_only_and_preserve_local_text(self):
        self.assertEqual(self.publish(), self.first)
        self.assertEqual(self.publish(), self.first)
        homes = [self.home, self.base / "b", self.base / "c"]
        for h in homes:
            rules = h / ".gemini/GEMINI.md"
            rules.parent.mkdir(parents=True)
            rules.write_bytes(b"local " + h.name.encode() + b"\n")
            os.link(rules, h / "peer")
            self.assertTrue(self.enroll(h)["applied"])
            self.assertFalse((h / ".zstack").exists())
            self.assertFalse((h / ".codex/skills/z-mode").exists())
            self.assertFalse((h / daily.CLIENT / "managed_update.py").exists())
        second = self.change()
        self.assertEqual(daily.update(self.home, apply=True)["commit"], self.first)
        self.assertEqual(self.publish(), second)
        self.assertEqual(run("git", "-C", self.remote, "rev-parse", signed.CHANNEL), self.first)
        for h in homes:
            rules = h / ".gemini/GEMINI.md"
            with rules.open("ab") as f:
                f.write(b"personal addition\n")
            old = rules.read_bytes()
            check = daily.update(h)
            self.assertGreater(check["pending"], 0)
            self.assertEqual(rules.read_bytes(), old)
            after = daily.update(h, apply=True)
            self.assertEqual(after["commit"], second)
            self.assertEqual((Path(after["backup"]) / ".gemini/GEMINI.md").read_bytes(), old)
            self.assertTrue(rules.samefile(h / "peer"))
            self.assertTrue(rules.read_bytes().startswith(b"local " + h.name.encode()))
            self.assertTrue(rules.read_bytes().endswith(b"personal addition\n"))
            self.assertIn("方法索引新版", rules.read_text(encoding="utf8"))
            stamp = rules.stat().st_mtime_ns
            self.assertEqual(daily.update(h, apply=True)["pending"], 0)
            self.assertEqual(rules.stat().st_mtime_ns, stamp)

    def test_wrong_key_wrong_tag_stale_floor_and_downgrade(self):
        self.publish()
        key = self.base / "other"
        run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key)
        other = " ".join(key.with_suffix(".pub").read_text().split()[:2])
        with self.assertRaises(ValueError):
            daily.update(self.home, enrollment=dict(self.config, public=other), apply=True)
        self.assertFalse((self.home / daily.BUNDLE).exists())
        self.enroll()
        second = self.change()
        self.publish()
        with self.assertRaisesRegex(ValueError, "enrollment revision"):
            self.enroll(self.base / "late")
        self.assertEqual(daily.update(self.home, apply=True)["commit"], second)
        run("git", "-C", self.remote, "update-ref", signed.DAILY, self.first)
        with self.assertRaises(ValueError):
            daily.update(self.home, apply=True)
        run("git", "-C", self.remote, "update-ref", signed.DAILY, second)
        run("git", "-C", self.remote, "update-ref", signed.DAILY_TAGS + second, signed.DAILY_TAGS + self.first)
        with self.assertRaises(ValueError):
            daily.update(self.home, apply=True)
        self.assertEqual(json.loads((self.home / daily.STATE / "active.json").read_bytes())["commit"], second)

    def test_unrecognized_installer_and_edited_guide_stop_before_activation(self):
        self.publish()
        package = self.home / daily.BUNDLE
        package.mkdir(parents=True)
        installer = package / "install.py"
        installer.write_bytes(b"original")
        with self.assertRaisesRegex(ValueError, "unrecognized installation"):
            self.enroll()
        self.assertEqual(installer.read_bytes(), b"original")
        self.assertFalse((self.home / ".codex").exists())
        self.config.update(adopt=daily.digest(b"original"))
        self.enroll()
        old = installer.read_bytes()
        self.change()
        self.publish()
        guide = self.home / ".codex/docs/zstack-research.md"
        guide.write_bytes(b"edited")
        with self.assertRaises(ValueError):
            daily.update(self.home, apply=True)
        self.assertEqual(installer.read_bytes(), old)
        self.assertEqual(guide.read_bytes(), b"edited")
        installer.write_bytes(b"mine")
        with self.assertRaises(ValueError):
            daily.update(self.home, apply=True)
        self.assertEqual(installer.read_bytes(), b"mine")

    def test_failure_recording_revision_restores_both_hosts_and_bundle(self):
        self.publish()
        self.enroll()
        self.change()
        self.publish()
        state = self.home / daily.STATE

        def snapshot():
            return {p: p.read_bytes() for base in [daily.BUNDLE, daily.CLIENT, ".pstack", ".gemini", ".codex"]
                    for p in (self.home / base).rglob("*") if p.is_file()}

        before = snapshot()
        original = os.replace

        def fail_last(source, dest):
            if Path(dest) == state / "active.json":
                raise OSError("last write failed")
            return original(source, dest)

        with patch.object(os, "replace", fail_last), self.assertRaisesRegex(OSError, "last write"):
            daily.update(self.home, apply=True)
        self.assertEqual(snapshot(), before)
        self.assertEqual(json.loads((state / "active.json").read_bytes())["commit"], self.first)

    def test_update_never_reinstates_a_removed_entry(self):
        self.publish()
        self.enroll()
        rules = self.home / ".codex/AGENTS.md"
        rules.write_bytes(b"personal only\n")
        for release in (False, True):
            if release:
                self.change()
                self.publish()
            with self.assertRaisesRegex(ValueError, "removed or edited entry"):
                daily.update(self.home, apply=True)
            self.assertEqual(rules.read_bytes(), b"personal only\n")
