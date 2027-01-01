"""Offline coverage of the four native ARIS references, without installing ARIS."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import install


METHODS = {"openalex": "openalex_fetch.py", "semantic-scholar": "semantic_scholar_fetch.py",
           "arxiv": "arxiv_fetch.py", "analyze-results": None}


class GlobalArisTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "个人 home"
        profile = patch.dict(os.environ, CODEX_HOME=str(self.home / ".codex"))
        profile.start()
        self.addCleanup(profile.stop)
        self.project = self.home / "政策 资料"
        self.project.mkdir(parents=True)
        self.repo = self.root / "upstream ARIS"
        self.pointer = self.home / ".aris/repo"
        self.write(self.pointer, "\ufeff" + str(self.repo) + "\r\n")
        self.contract = "skills/skills-codex/shared-references/integration-contract.md"
        fixtures = {self.contract: "# Shared contract\n"}
        for name, helper in METHODS.items():
            fixtures[f"skills/skills-codex/{name}/SKILL.md"] = f"---\nname: {name}\n---\n"
            if helper:
                fixtures["tools/" + helper] = "raise SystemExit('lookup ran an upstream tool')\n"
        for path, data in fixtures.items():
            self.write(self.repo / path, data)
        self.pins = {path: install.blob_id(content.encode()) for path, content in fixtures.items()}

    @staticmethod
    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def lookup(self, name="analyze-results", **kwargs):
        # Only the synthetic file checksums change. The distribution's real
        # allowlist is independently exercised by the isolated CLI below.
        with patch.object(install, "ARIS_BLOBS", self.pins):
            return install.locate_aris(self.home, self.project, name, **kwargs)

    def test_four_originals_and_tools_without_a_git_checkout_or_registration(self):
        self.assertEqual(set(self.pins), set(install.ARIS_BLOBS))
        for name, helper in METHODS.items():
            with self.subTest(name=name):
                result = self.lookup(name)
                self.assertEqual(Path(result["skill"]), self.repo / f"skills/skills-codex/{name}/SKILL.md")
                if helper:
                    self.assertEqual(Path(result["helper"]), self.repo / "tools" / helper)
                    self.assertEqual(Path(result["contract"]), self.repo / self.contract)
                else:
                    self.assertNotIn("helper", result)
        self.assertEqual(list(self.project.iterdir()), [])
        self.assertEqual(set(self.home.iterdir()), {self.pointer.parent, self.project})

    def test_official_pointer_only_and_no_project_helper_fallback(self):
        self.write(self.project / "tools/openalex_fetch.py", "raise AssertionError()")
        with patch.dict(os.environ, ARIS_REPO=str(self.project)):
            self.assertEqual(Path(self.lookup("openalex")["helper"]), self.repo / "tools/openalex_fetch.py")
            self.pointer.unlink()
            with self.assertRaisesRegex(ValueError, "repo"):
                self.lookup("openalex")
        for bad in ("", ".", "../upstream", f"{self.repo}\n{self.repo}"):
            self.write(self.pointer, bad)
            with self.assertRaises(ValueError):
                self.lookup()

    def test_tampering_or_missing_component_stops_only_affected_lookup(self):
        for rel in (self.contract, "skills/skills-codex/openalex/SKILL.md", "tools/openalex_fetch.py"):
            path = self.repo / rel
            data = path.read_bytes()
            for changed in (b"edited", None):
                if changed is None:
                    path.unlink()
                else:
                    path.write_bytes(changed)
                with self.subTest(rel=rel, changed=changed), self.assertRaisesRegex(ValueError, path.name):
                    self.lookup("openalex")
                self.lookup()
                path.write_bytes(data)

    def test_hardlinked_helper_is_not_a_trusted_command(self):
        os.link(self.repo / "tools/arxiv_fetch.py", self.project / "unrelated.py")
        with self.assertRaisesRegex(ValueError, "arxiv_fetch"):
            self.lookup("arxiv")

    def test_existing_project_is_not_bypassed_from_a_subdirectory(self):
        for i, rel in enumerate((".agents/skills/analyze-results/SKILL.md", ".codex/skills/analyze-results/SKILL.md",
                                 ".agents/skills/aris/analyze-results/SKILL.md",
                                 ".aris/installed-skills-codex.txt", ".aris/installed-skills.txt")):
            with self.subTest(rel=rel):
                root = self.home / f"project{i}"
                self.project = root / "tables"
                self.project.mkdir(parents=True)
                path = root / rel
                self.write(path, "local")
                with self.assertRaisesRegex(ValueError, "原生"):
                    self.lookup()

    def test_declines_and_native_disables_are_rechecked_after_install(self):
        for where in self.project, self.home:
            for rel, content in (
                (".aris/skills-declined-codex.txt", "openalex\nanalyze-results\n"),
                (".aris/skills-declined.txt", "analyze-results\n"),
                (".gemini/settings.json", '{"skills":{"disabled":["analyze-results"]}}'),
                (".codex/config.toml", '[[skills.config]]\nname="aris:analyze-results"\nenabled=false\n'),
                (".codex/config.toml", '[[skills.config]]\nname="analyze-results"\nenabled=false\n'),
                (".codex/config.toml", '[[skills.config]]\npath="' + self.repo.as_posix() +
                 '/skills/skills-codex/analyze-results/SKILL.md"\nenabled=false\n'),
                (".codex/config.toml", '[[skills.config]]\npath="' + self.project.as_posix() +
                 '/.agents/skills/analyze-results/SKILL.md"\nenabled=false\n'),
            ):
                path = where / rel
                self.write(path, content)
                with self.subTest(path=path, content=content), self.assertRaisesRegex(ValueError, "禁用"):
                    self.lookup()
                self.lookup("arxiv")
                path.unlink()
        self.lookup()

    def test_active_codex_profile_cannot_be_bypassed(self):
        active = self.root / "active"
        self.write(active / "config.toml", '[[skills.config]]\nname="aris:analyze-results"\nenabled=false\n')
        with patch.dict(os.environ, CODEX_HOME=str(active)):
            with self.assertRaisesRegex(ValueError, "禁用"):
                self.lookup()
            self.lookup("arxiv")

    def test_profile_alias_and_bom_settings_respect_specific_disables(self):
        self.write(self.home / ".gemini/settings.json", '\ufeff{"skills":{"disabled":["arxiv"]}}')
        self.lookup()
        with self.assertRaisesRegex(ValueError, "禁用"):
            self.lookup("arxiv")
        active = self.root / "active"
        (active / "sub").mkdir(parents=True)
        alias = active / "sub/.."
        self.write(active / "config.toml", '[[skills.config]]\nname="openalex"\nenabled=false\n')
        with patch.dict(os.environ, CODEX_HOME=str(alias)):
            self.lookup()
            with self.assertRaisesRegex(ValueError, "禁用"):
                self.lookup("openalex")

    def test_windows_extended_disabled_paths(self):
        if os.name != "nt":
            return
        skill = self.repo / "skills/skills-codex/analyze-results/SKILL.md"
        self.write(self.home / ".codex/config.toml",
                   '[[skills.config]]\npath=' + json.dumps("\\\\?\\" + str(skill)) + '\nenabled=false\n')
        with self.assertRaisesRegex(ValueError, "禁用"):
            self.lookup()

    def test_client_native_entry_has_priority_only_in_its_host_but_disables_still_apply(self):
        for directory, client, peer in ((".codex/skills", "codex", "gemini"),
                                        (".gemini/config/skills", "gemini", "codex")):
            name = "openalex" if client == "codex" else "arxiv"
            skill = self.home / directory / name / "SKILL.md"
            self.write(skill, "native")
            with self.assertRaisesRegex(ValueError, "原生"):
                self.lookup(name, client=client)
            self.lookup(name, client=peer)
            self.write(self.home / ".codex/config.toml",
                       f'[[skills.config]]\npath="{skill.as_posix()}"\nenabled=false\n')
            with self.assertRaisesRegex(ValueError, "禁用"):
                self.lookup(name, client=peer)

    def test_incomplete_disable_settings_do_not_enable_fallback(self):
        for path, payload in ((".gemini/settings.json", '{"skills":{"disabled":true}}'),
                              (".codex/config.toml", '[[skills.config]]\nname="analyze-results"\nenabled="false"')):
            config = self.project / path
            self.write(config, payload)
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "禁用"):
                self.lookup()
            config.unlink()

    def test_unrelated_project_config_cannot_disable_current_project(self):
        self.write(self.home / ".codex/config.toml",
                   '[[skills.config]]\npath="' + self.root.as_posix() +
                   '/sibling/.agents/skills/analyze-results/SKILL.md"\nenabled=false\n'
                   '[[skills.config]]\nname="another:analyze-results"\nenabled=false\n')
        self.lookup()
        self.write(self.project / ".codex/config.toml", "[[malformed")
        with self.assertRaises(ValueError):
            self.lookup()

    def test_lookup_command_needs_only_the_installer_and_never_falls_into_setup(self):
        entry = self.root / "standalone.py"
        shutil.copyfile(install.ROOT / "install.py", entry)
        for name in (*METHODS, "research-pipeline", "../openalex"):
            proc = subprocess.run([sys.executable, "-I", "-S", "-B", entry,
                                   "--home", self.home, "--locate-aris", name],
                                  cwd=self.project, capture_output=True, encoding="utf-8", timeout=15)
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertFalse(proc.stdout)
            if name in METHODS:
                self.assertIn("SHA1", proc.stderr)
        self.assertEqual(list(self.project.iterdir()), [])
        self.assertEqual(set(self.home.iterdir()), {self.pointer.parent, self.project})

    def test_isolated_lookup_does_not_import_neighboring_python_modules(self):
        entry = self.root / "install.py"
        shutil.copyfile(install.INSTALLER, entry)
        self.write(self.root / "tomllib.py", 'raise AssertionError("unexpected local import")')
        self.write(self.home / ".codex/config.toml",
                   '[[skills.config]]\nname = "aris:openalex"\nenabled = false\n')
        proc = subprocess.run([sys.executable, "-I", "-S", "-B", entry, "--home", self.home,
                               "--locate-aris", "openalex"],
                              cwd=self.project, capture_output=True, encoding="utf-8", timeout=15)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("禁用", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse(proc.stdout)

    def test_daily_setup_does_not_register_skills_or_overwrite_native_state(self):
        native = self.home / ".codex/skills/openalex/SKILL.md"
        self.write(native, "mine")
        before = self.pointer.read_bytes()
        with redirect_stdout(io.StringIO()):
            pin, files = install.local_files()
            install.install_daily(self.home, pin, files, False)
        self.assertEqual(native.read_bytes(), b"mine")
        self.assertEqual(self.pointer.read_bytes(), before)
        self.assertFalse((self.home / ".agents").exists())
        for client, folder in ((".codex", "skills"), (".gemini", "config/skills")):
            guide = (self.home / client / "docs/zstack-research.md").read_text(encoding="utf-8")
            self.assertIn("--locate-aris", guide)
            self.assertIn("-I -B -X utf8", guide)
            self.assertIn((install.ROOT / "install.py").as_posix(), guide)
            self.assertNotIn(self.repo.as_posix(), guide)
            for name in METHODS:
                skill = self.home / client / folder / name / "SKILL.md"
                if skill != native:
                    self.assertFalse(skill.exists())

    def test_second_daily_upgrade_only_changes_exact_rules_and_guides(self):
        fixture = Path(__file__).with_name("fixtures") / "daily-v2.json"
        saved = json.loads(fixture.read_text(encoding="utf-8"))
        guides = [self.home / client / "docs/zstack-research.md" for client in (".codex", ".gemini")]
        rules = [self.home / ".codex/AGENTS.md", self.home / ".gemini/GEMINI.md"]
        for rule, guide, nl in zip(rules, guides, ("\n", "\r\n")):
            block = nl.join(saved[rule.relative_to(self.home).as_posix()])
            self.write(rule, "# personal\n" + block.replace("<HOME>", self.home.as_posix()) + "\nend\n")
            text = "\n".join(saved[".codex/docs/zstack-research.md"]) + "\n"
            self.write(guide, text.replace("<HOME>", self.home.as_posix()))
        peer = self.root / "provider.md"
        os.link(rules[1], peer)
        original = guides[1].read_bytes()
        guides[1].write_bytes(original + b"personal")

        def snapshot():
            return {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

        with redirect_stdout(io.StringIO()):
            pin, files = install.local_files()
            previous = snapshot()
            with self.assertRaisesRegex(ValueError, "已有科研指引"):
                install.install_daily(self.home, pin, files, False)
            self.assertEqual(snapshot(), previous)
            guides[1].write_bytes(original)
            previous = snapshot()
            install.install_daily(self.home, pin, files, True)
            self.assertEqual(snapshot(), previous)
            install.install_daily(self.home, pin, files, False)
            current = snapshot()
            self.assertEqual({k for k in previous if previous[k] != current[k]}, set(guides + rules))
            self.assertTrue(peer.samefile(rules[1]))
            for rule, guide in zip(rules, guides):
                self.assertTrue(current[rule].startswith(b"# personal\n"))
                self.assertTrue(current[rule].endswith(b"\nend\n"))
                self.assertIn(b"--locate-aris", current[guide])
            install.install_daily(self.home, pin, files, False)
            self.assertEqual(snapshot(), current)
