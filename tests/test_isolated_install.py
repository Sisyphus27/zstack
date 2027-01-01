from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import install


class IsolatedInstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "isolated home"

    def run_install(self, *args):
        argv = ["install.py", "--home", str(self.home), "--legacy", "--no-provider-repair", *args]
        out = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stdout(out), \
                patch.object(install, "provider_repairs", side_effect=AssertionError("provider scan")), \
                patch.object(install, "repair_providers", side_effect=AssertionError("provider repair")):
            install.main()
        return out.getvalue()

    def test_full_install_skips_provider_scan_and_repair(self):
        self.run_install("--dry-run")
        self.assertFalse(self.home.exists())
        self.run_install()
        self.assertFalse((self.home / ".t3").exists())
        self.assertTrue((self.home / ".pstack/source.json").is_file())
        for rules, skills in ((".codex/AGENTS.md", ".codex/skills"),
                              (".gemini/GEMINI.md", ".gemini/config/skills")):
            self.assertIn(b"<!-- z-mode:begin -->", (self.home / rules).read_bytes())
            for path in ("z-mode/SKILL.md", "z-mode/harness-t3.md", "z-mode/overlay.md", "arena/SKILL.md"):
                self.assertTrue((self.home / skills / path).is_file(), path)

    def test_existing_hard_link_shares_update_and_private_files_stay_local(self):
        gemini = self.home / ".gemini"
        providers = self.home / ".t3/userdata/providers/antigravity"
        rules = gemini / "GEMINI.md"
        linked = providers / "shared/GEMINI.md"
        custom = providers / "private/GEMINI.md"
        private = providers / "private/config/skills/local/SKILL.md"
        shortcut = gemini / "config/skills/arena/SKILL.md"
        for path in (rules, linked, private, shortcut):
            path.parent.mkdir(parents=True, exist_ok=True)
        rules.write_bytes(b"custom rule\n<!-- z-mode:begin -->\nold\n<!-- z-mode:end -->\n")
        os.link(rules, linked)
        for path in (custom, private, shortcut):
            path.write_bytes(b"local content")
        before = rules.read_bytes()
        self.run_install("--dry-run")
        self.assertEqual(linked.read_bytes(), before)
        self.run_install()
        self.assertIn("写入 0 个文件", self.run_install())
        self.assertTrue(linked.samefile(rules))
        self.assertTrue(linked.read_bytes().startswith(b"custom rule\n"))
        self.assertNotIn(b"\nold\n", linked.read_bytes())
        for path in (custom, private, shortcut):
            self.assertEqual(path.read_bytes(), b"local content")
        self.assertFalse((gemini / "config/skills/local").exists())
        self.assertFalse((linked.parent / "config").exists())
