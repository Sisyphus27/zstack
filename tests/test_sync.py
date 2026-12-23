"""Check upgrades in isolated profiles. No provider or network is used."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from examples.switch import OLD

ROOT = Path(__file__).resolve().parents[1]


class SyncTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name).resolve()

    def run_sync(self, home, *args, ok=True):
        result = subprocess.run(
            [sys.executable, "-B", "install.py", "--home", str(home), "--sync", *args],
            cwd=ROOT, capture_output=True, encoding="utf-8", timeout=20,
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result.stdout

    def profile(self, name):
        home = self.root / name
        for client in (".codex", ".gemini/config"):
            path = home / client / "skills/z-mode/SKILL.md"
            path.parent.mkdir(parents=True)
            path.write_text(OLD.replace("<PSTACK_DIR>", (home / ".pstack").as_posix()),
                            encoding="utf-8")
        return home

    def test_local_paths_do_not_change_release_fingerprint(self):
        digests = set()
        for name in ("machine one", "machine two"):
            home = self.profile(name)
            self.run_sync(home, "--dry-run")
            self.assertFalse((home / ".zstack").exists())
            first = json.loads(self.run_sync(home).splitlines()[-1])
            self.assertEqual(first["switched"], 2)
            self.assertEqual(first["launchers"], ["codex", "gemini"])
            second = json.loads(self.run_sync(home).splitlines()[-1])
            self.assertEqual(second, dict(first, switched=0))
            digests.add(first["sha256"])
        self.assertEqual(len(digests), 1)

    def test_refuse_missing_or_custom_launchers_before_writing(self):
        self.run_sync(self.root, ok=False)
        self.assertFalse((self.root / ".zstack").exists())
        home = self.profile("local")
        custom = home / ".gemini/config/skills/z-mode/SKILL.md"
        custom.write_bytes(b"custom")
        self.run_sync(home, ok=False)
        self.assertEqual(custom.read_bytes(), b"custom")
        self.assertFalse((home / ".zstack").exists())
