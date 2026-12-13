import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor/pstack"


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "测试 home"
        self.codex = self.home / ".codex"
        self.gemini = self.home / ".gemini"

    def install(self, *args, root=ROOT, success=True):
        command = [sys.executable, "-B", root / "install.py", "--home", self.home, *args]
        run = subprocess.run(command, capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode == 0, success, run.stderr or run.stdout)
        return run.stdout if success else run.stderr

    def test_clean_install_matches_manifest_and_retires_v11(self):
        self.assertIn("harness-t3.md", self.install("--dry-run"))
        self.assertFalse(self.home.exists())
        self.install()
        dest = self.home / ".pstack"
        self.assertEqual((dest / "source.json").read_bytes(), (VENDOR / "source.json").read_bytes())
        blobs = json.loads((dest / "source.json").read_bytes())["blobs"]
        actual = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
        self.assertEqual(actual, set(blobs) | {"source.json"})
        for name, sha in blobs.items():
            data = (dest / name).read_bytes()
            digest = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
            self.assertEqual(digest, sha, name)
        self.assertFalse((self.codex / "hooks.json").exists())
        for path in ("skills/zstack", "trigger.md", "zstack"):
            self.assertFalse((ROOT / path).exists(), path)

    def test_migration_preserves_rules_links_hooks_and_data(self):
        clients = [(self.codex / "skills", self.codex / "AGENTS.md"),
                   (self.gemini / "config/skills", self.gemini / "GEMINI.md")]
        for skills, path in clients:
            (skills / "zstack").mkdir(parents=True)
            (skills / "zstack/SKILL.md").write_bytes(b"old")
        fallback = self.home / ".agents/skills/zstack"
        (fallback / "scripts").mkdir(parents=True)
        (fallback / "scripts/guide.py").touch()
        agents, gemini = clients[0][1], clients[1][1]
        agents.write_bytes("保留前文\r\n- **ZStack。** 旧入口\r\n保留后文\r\n".encode())
        gemini.write_bytes(b"# Rules\r\nKeep this line")
        alias = self.home / "hardlink.md"
        os.link(gemini, alias)
        data = self.codex / "zstack"
        data.mkdir()
        (data / "local-cases.json").write_bytes(b'["previous"]')
        hooks = self.codex / "hooks.json"
        old = {"type": "command", "command": "python workflow.py --zstack-v7"}
        other = {"type": "command", "command": "check --zstack-v70", "timeout": 6}
        config = {"version": 1, "hooks": {
            "Stop": [{"hooks": [old]}],
            "SessionStart": [{"matcher": "resume", "hooks": [old, other]}],
        }}
        hooks.write_text(json.dumps(config), encoding="utf-8")

        preview = self.install("--dry-run")
        self.assertIn("zstack-v11-archive", preview)
        self.assertEqual(json.loads(hooks.read_bytes()), config)
        self.assertTrue(data.is_dir())
        self.assertIn("旧入口", agents.read_text(encoding="utf-8"))
        self.install()
        self.install()
        for skills, path in clients:
            self.assertFalse((skills / "zstack").exists())
            skill = skills / "z-mode"
            for name in ("SKILL.md", "harness-t3.md"):
                text = (skill / name).read_text(encoding="utf-8")
                self.assertNotIn("<PSTACK_DIR>", text)
                self.assertIn((self.home / ".pstack").as_posix(), text)
            rules = path.read_text(encoding="utf-8")
            self.assertEqual(rules.count((skill / "SKILL.md").as_posix()), 1)
        self.assertFalse(fallback.exists())
        self.assertNotIn("旧入口", agents.read_text(encoding="utf-8"))
        self.assertTrue(agents.read_bytes().startswith("保留前文\r\n".encode()))
        self.assertTrue(agents.read_bytes().endswith("保留后文\r\n".encode()))
        self.assertTrue(alias.samefile(gemini))
        self.assertTrue(alias.read_bytes().startswith(b"# Rules\r\nKeep this line\r\n"))
        self.assertEqual(json.loads(hooks.read_bytes()), {"version": 1, "hooks": {
            "SessionStart": [{"matcher": "resume", "hooks": [other]}]}})
        self.assertFalse(data.exists())
        archived = self.codex / "zstack-v11-archive/local-cases.json"
        self.assertEqual(archived.read_bytes(), b'["previous"]')

    def test_corrupt_blob_fails_before_writes(self):
        repo = self.home.parent / "checkout"
        shutil.copytree(VENDOR, repo / "vendor/pstack")
        shutil.copy2(ROOT / "install.py", repo)
        (repo / "vendor/pstack/skills/why/SKILL.md").write_bytes(b"changed")
        error = self.install(root=repo, success=False)
        self.assertIn("skills/why/SKILL.md", error)
        self.assertFalse(self.home.exists())
