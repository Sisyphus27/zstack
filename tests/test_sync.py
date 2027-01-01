"""Check upgrades in isolated profiles. No provider or network is used."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from examples import switch
from examples.switch import OLD, V10A5
from install import RUNTIME_FILES
from test_migrate_project import original_file
from zstack import __version__

ROOT = Path(__file__).resolve().parents[1]


class SyncTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name).resolve()

    def run_install(self, home, *args, ok=True):
        result = subprocess.run(
            [sys.executable, "-B", "install.py", "--home", str(home),
             *(args if "--sync" in args else ("--legacy", *args))],
            cwd=ROOT, capture_output=True, encoding="utf-8", timeout=20,
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result.stdout

    def profile(self, name):
        home = self.root / name
        for client, template in ((".codex", OLD), (".gemini/config", V10A5)):
            path = home / client / "skills/z-mode/SKILL.md"
            path.parent.mkdir(parents=True)
            content = template.replace("<PSTACK_DIR>", (home / ".pstack").as_posix())
            if template == V10A5:
                content = "\ufeff" + content.replace("\n", "\r\n")
            else:
                local = (home / ".pstack/skills/poteto-mode/SKILL.md").as_posix()
                content = content.replace(local, local.replace("/", "\\"))
            path.write_bytes(content.encode())
        return home

    def test_local_paths_do_not_change_release_fingerprint(self):
        digests = set()
        for name in ("machine one", "machine two"):
            home = self.profile(name)
            preview = self.run_install(home, "--sync", "--dry-run")
            self.assertIn("仅同步独立运行时和 z-mode/SKILL.md", preview)
            self.assertFalse((home / ".zstack").exists())
            first = json.loads(self.run_install(home, "--sync").splitlines()[-1])
            self.assertEqual(first["version"], __version__)
            self.assertEqual(first["modules"], len(RUNTIME_FILES))
            self.assertEqual(first["switched"], 2)
            self.assertEqual(first["launchers"], ["codex", "gemini"])
            second = json.loads(self.run_install(home, "--sync").splitlines()[-1])
            self.assertEqual(second, dict(first, switched=0))
            digests.add(first["sha256"])
        self.assertEqual(len(digests), 1)

    def test_sync_is_limited_and_full_install_upgrades_both_routes(self):
        installed = []
        for sync_first in (False, True):
            home = self.profile(f"mixed {sync_first}")
            rules = home / ".codex/AGENTS.md"
            rules.write_bytes(b"retain\n<!-- z-mode:begin -->\nold\n<!-- z-mode:end -->\n")
            mapping = home / ".codex/skills/z-mode/harness-t3.md"
            mapping.write_bytes(b"old mapping")
            shortcut = home / ".gemini/config/skills/arena/SKILL.md"
            shortcut.parent.mkdir()
            shortcut.write_bytes(b"<!-- z-mode:shortcut -->\nold shortcut")
            old = {p: p.read_bytes() for p in (rules, mapping, shortcut)}
            if sync_first:
                self.run_install(home, "--sync")
                self.assertEqual({p: p.read_bytes() for p in old}, old)
                self.assertFalse((home / ".pstack").exists())
            self.run_install(home, "--dry-run")
            self.assertEqual({p: p.read_bytes() for p in old}, old)
            self.run_install(home)
            self.assertTrue(rules.read_bytes().startswith(b"retain\n"))
            self.assertNotIn(b"\nold\n", rules.read_bytes())
            self.assertIn("仅已接入的受控操作", mapping.read_text(encoding="utf-8"))
            self.assertIn("主控先读", shortcut.read_text(encoding="utf-8"))
            self.assertIn("写入 0 个文件", self.run_install(home))
            for _ in range(2):
                status = json.loads(self.run_install(home, "--sync").splitlines()[-1])
                self.assertEqual(status["switched"], 0)
            self.assertIn("写入 0 个文件", self.run_install(home))
            self.assertTrue((home / ".zstack/runtime/zstack/record.py").is_file())
            installed.append({p.relative_to(home): p.read_bytes().replace(home.as_posix().encode(), b"<HOME>")
                              for p in home.rglob("*") if p.is_file()})
        self.assertEqual(installed[0].keys(), installed[1].keys())
        for path, data in installed[0].items():
            self.assertEqual(data, installed[1][path], path)

    def prior_guides(self, version="10.5.0"):
        home = self.profile("existing guides")
        self.run_install(home, "--sync")
        old = original_file(self, version, "skills/z-mode/references/research.md")
        old = old.replace(b"<PSTACK_DIR>", (home / ".pstack").as_posix().encode())
        guides = [home / client / "skills/z-mode/references/research.md"
                  for client in (".codex", ".gemini/config")]
        expected = {p: p.read_bytes() for p in guides}
        for p in guides:
            p.write_bytes(old)
        return home, guides, old, expected

    def test_sync_upgrades_existing_guides_with_unchanged_launchers(self):
        home, guides, old, expected = self.prior_guides()
        self.assertIn("计划切换 2 个入口", self.run_install(home, "--sync", "--dry-run"))
        self.assertTrue(all(p.read_bytes() == old for p in guides))
        updated = json.loads(self.run_install(home, "--sync").splitlines()[-1])
        self.assertEqual(updated["switched"], 2)
        self.assertEqual({p: p.read_bytes() for p in guides}, expected)
        self.assertEqual(json.loads(self.run_install(home, "--sync").splitlines()[-1]),
                         dict(updated, switched=0))

    def test_sync_recognizes_unmodified_10_6_guides_only(self):
        home, guides, old, expected = self.prior_guides("10.6.0")
        guides[0].write_bytes(old+b"local")
        with self.assertRaises(ValueError):
            switch.switch(home)
        self.assertEqual(guides[1].read_bytes(), old)
        guides[0].write_bytes(old)
        self.assertEqual(len(switch.switch(home)), 2)
        self.assertEqual({p:p.read_bytes() for p in guides}, expected)
        self.assertEqual(switch.switch(home), [])

    def test_sync_replaces_only_unedited_0_10_11_guides(self):
        self.check_guide_sync("0.10.11")

    def test_sync_replaces_only_unedited_0_10_12_guides(self):
        self.check_guide_sync("0.10.12")

    def test_sync_replaces_only_unedited_0_10_13_guides(self):
        self.check_guide_sync("0.10.13")

    def check_guide_sync(self, version):
        home, guides, old, expected = self.prior_guides(version)
        guides[1].write_bytes(old+b"custom")
        with self.assertRaises(ValueError):
            switch.switch(home)
        self.assertEqual(guides[0].read_bytes(), old)
        guides[1].write_bytes(old)
        self.assertEqual(len(switch.switch(home)), 2)
        self.assertEqual({p:p.read_bytes() for p in guides}, expected)
        self.assertEqual(switch.switch(home), [])

    def test_guide_upgrade_preserves_concurrent_edits_and_rolls_back(self):
        home, guides, old, expected = self.prior_guides()
        write = switch._write
        def edit_other_guide(path, data):
            write(path, data)
            if path == guides[0] and data == expected[path]:
                guides[1].write_bytes(b"concurrent change")
        with patch.object(switch, "_write", side_effect=edit_other_guide):
            with self.assertRaises(ValueError):
                switch.switch(home)
        self.assertEqual(guides[0].read_bytes(), old)
        self.assertEqual(guides[1].read_bytes(), b"concurrent change")
        self.run_install(home, "--sync", ok=False)
        self.assertEqual(guides[0].read_bytes(), old)

    def test_missing_reference_is_previewed_and_custom_reference_is_not_overwritten(self):
        home = self.profile("research")
        self.run_install(home, "--sync")
        reference = home / ".codex/skills/z-mode/references/research.md"
        installed = reference.read_bytes()
        reference.unlink()
        self.assertIn("计划切换 1 个入口",self.run_install(home, "--sync", "--dry-run"))
        self.assertFalse(reference.exists())
        self.run_install(home, "--sync")
        self.assertEqual(reference.read_bytes(), installed)
        reference.write_bytes(b"local")
        self.run_install(home, "--sync", ok=False)
        self.assertEqual(reference.read_bytes(), b"local")

    def test_refuse_missing_or_custom_launchers_before_writing(self):
        self.run_install(self.root, "--sync", ok=False)
        self.assertFalse((self.root / ".zstack").exists())
        home = self.profile("local")
        custom = home / ".gemini/config/skills/z-mode/SKILL.md"
        current = (ROOT / "skills/z-mode/SKILL.md").read_text(encoding="utf-8")
        current = current.replace("<PSTACK_DIR>", (home / ".pstack").as_posix())
        for content in (custom.read_bytes() + b"custom", b"custom", current.encode() + b"custom",
                        current.replace("单问/小改", "单问\\小改").encode()):
            custom.write_bytes(content)
            before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
            for args in ((), ("--sync",), ("--dry-run",), ("--sync", "--dry-run")):
                self.run_install(home, *args, ok=False)
                self.assertEqual({p: p.read_bytes() for p in home.rglob("*") if p.is_file()}, before)
                self.assertFalse((home / ".zstack").exists())
