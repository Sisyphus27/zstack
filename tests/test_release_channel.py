"""Offline signed-channel checks using disposable keys and a file-only Git remote."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from examples import release_channel as channel


def run(*args):
    return subprocess.check_output(args, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   timeout=30).decode("utf-8").strip()


def key(path):
    run("ssh-keygen", "-q", "-t", "ed25519", "-C", "test", "-N", "", "-f", path)
    return " ".join(path.with_suffix(".pub").read_text().split()[:2])


@unittest.skipUnless(shutil.which("git") and shutil.which("ssh-keygen"), "requires Git and OpenSSH")
class ReleaseChannelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, HOME=str(root))
        isolated = patch.dict(os.environ, env, clear=True)
        isolated.start()
        self.addCleanup(isolated.stop)
        self.repo, self.remote, self.client = root / "source", root / "bare repo", root / "client"
        self.origin = self.remote.as_uri()
        self.private = root / "signing key"
        self.public = key(self.private)
        run("git", "init", "--bare", "-b", "main", self.remote)
        run("git", "init", "-b", "main", self.repo)
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "test")
        self.git("remote", "add", "origin", self.origin)
        self.first = self.commit("first")
        self.git("push", "origin", "main")
        run("git", "clone", self.origin, self.client)

    def git(self, *args):
        return run("git", "-C", self.repo, *args)

    def commit(self, text):
        (self.repo / "item").write_text(text)
        self.git("add", "item")
        self.git("commit", "-m", text)
        return self.git("rev-parse", "HEAD")

    def publish(self):
        return channel.publish(self.repo, self.origin, self.private, self.public)

    def fetch(self):
        return channel.fetch(self.client, self.origin, self.public)

    def test_explicit_publication_and_fast_forward(self):
        self.assertIsNone(channel.tip(self.client, self.origin))
        self.assertEqual(self.publish(), self.first)
        self.assertEqual(self.publish(), self.first)
        self.assertEqual(self.fetch(), self.first)
        second = self.commit("second")
        with self.assertRaises(ValueError):
            self.publish()
        self.git("push", "origin", "main")
        self.assertEqual(self.fetch(), self.first)
        self.assertEqual(self.publish(), second)
        self.assertEqual(self.fetch(), second)
        self.assertEqual((self.client / "item").read_text(), "first")
        run("git", "-C", self.client, "merge", "--ff-only", second)
        run("git", "-C", self.remote, "update-ref", channel.CHANNEL, self.first)
        with self.assertRaises(ValueError):
            self.fetch()
        run("git", "-C", self.remote, "update-ref", channel.CHANNEL, second)
        run("git", "-C", self.remote, "update-ref", channel.TAGS + second, channel.TAGS + self.first)
        with self.assertRaises(ValueError):
            self.fetch()
        with self.assertRaises(ValueError):
            self.publish()

    def test_dirty_checkout_wrong_signer_and_wrong_origin(self):
        extra = self.repo / "untracked"
        extra.touch()
        with self.assertRaises(ValueError):
            self.publish()
        extra.unlink()
        self.publish()
        with self.assertRaises(ValueError):
            channel.fetch(self.client, self.origin, key(self.private.parent / "other"))
        with self.assertRaises(ValueError):
            channel.fetch(self.client, self.repo.as_uri(), self.public)
        self.git("remote", "set-url", "--push", "origin", self.client.as_uri())
        with self.assertRaises(ValueError):
            self.publish()
