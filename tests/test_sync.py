"""Two devices and one local-only Git remote. Never use GitHub in these checks."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from skills.zstack.scripts import experiences as exp, guide, sync

ROOT = Path(__file__).resolve().parents[1]
CASE = dict(summary="check scope", scope="*", evidence="example", decision="keep both",
            limit="same number", source="test fixture")


def git(folder, *args):
    return subprocess.check_output(["git", *args], cwd=folder)


class ExperienceTests(unittest.TestCase):
    def test_legacy_scope_and_privacy(self):
        with tempfile.TemporaryDirectory() as td:
            data = Path(td).resolve()
            project = data / "project"
            (data / "local.json").write_bytes(exp.encode({"projects": {"P": str(project)}}))
            exp.write_once(data / "experiences/E08.json", exp.encode(dict(CASE, id="E08")))
            local = dict(CASE, id="E08", scope="P", summary="project only")
            (data / "local-cases.json").write_bytes(exp.encode([local]))
            self.assertEqual([c["id"] for c in exp.visible(data, data)], ["E08"])
            self.assertEqual(len(list(exp.visible(data, project))), 2)
            with self.assertRaises(ValueError):
                exp.save(data, dict(CASE, source="C:/Users/me/log"))
            exp.save(data, dict(CASE, source="C:/Users/me/log"), private=True)
            self.assertFalse((data / "outbox").exists())

    @patch.dict(os.environ, GIT_ALLOW_PROTOCOL="file", ZSTACK_OFFLINE="0")
    @patch.object(sync, "check_private", return_value=None)
    def test_two_devices(self, _):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td).resolve()
            git(tmp, "clone", "-q", "--bare", "--single-branch", "--no-hardlinks", str(ROOT), "remote.git")
            a, b = tmp / "a", tmp / "b"
            for device in (a, b):
                git(tmp, "clone", "-q", "--no-hardlinks", "remote.git", device.name)
                (device / "local.json").write_bytes(exp.encode({"repo": str(device), "projects": {}}))
            git(a, "add", "local.json")
            staged = git(a, "diff", "--cached")
            base = exp.save(a, CASE)
            other = exp.save(b, dict(CASE, evidence="independent observation"))
            private = exp.save(a, dict(CASE, summary="local only"), private=True)
            self.assertFalse(sync.sync(a, force=True))  # A foreign origin must leave the queue intact.
            with patch.object(sync.Exchange, "verify_origin"):
                publish = sync.Exchange.publish
                def race(client, tip, pending):
                    if client.data == a and not (b / "experiences" / (other + ".json")).exists():
                        self.assertTrue(sync.sync(b, force=True))
                    return publish(client, tip, pending)

                with patch.object(sync.Exchange, "publish", race):
                    self.assertTrue(sync.sync(a))
                self.assertTrue(sync.sync(b, force=True))
                self.assertIn(other, exp.records(a))
                self.assertIn(base, exp.records(b))
                self.assertNotIn(private, exp.records(b))
                self.assertEqual(staged, git(a, "diff", "--cached"))
                self.assertNotIn(b"local.json", git(tmp / "remote.git", "ls-tree", "--name-only", "main"))

                edit = exp.save(a, dict(CASE, decision="narrow the scope"), [base])
                archive = exp.save(b, dict(CASE, archived="superseded"), [base])
                for device in (a, b, a):
                    self.assertTrue(sync.sync(device, force=True))
                    if device == b:
                        versions = [c for c in exp.visible(b, b) if c["id"] == base]
                        self.assertEqual({c["version"] for c in versions if c["conflict"]}, {edit, archive})
                exp.save(a, dict(CASE, archived="resolved"), [edit, archive])
                for device in (a, b):
                    self.assertTrue(sync.sync(device, force=True))
                    with patch.object(guide, "DATA", device):
                        self.assertNotIn(base, guide.read_guides([], device))
                        self.assertIn("resolved", guide.read_guides([base], device))
                    self.assertEqual(4, sum(c["id"] == base for c in exp.visible(device, device, history=True)))
