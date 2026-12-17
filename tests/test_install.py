import hashlib
import json
import os
from pathlib import Path
import re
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
        preview = self.install("--dry-run")
        self.assertFalse(self.home.exists())
        self.install()
        planned = {line.removeprefix("写入 ") for line in preview.splitlines() if line.startswith("写入 ")}
        self.assertEqual(planned, {str(p) for p in self.home.rglob("*") if p.is_file()})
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

    def test_manual_shortcuts_on_both_clients(self):
        names = {"reflect", "correct", "no-prose", "sharpen", "reframe", "interrogate",
                 "in-your-own-words", "ketchup", "bro", "automate-me", "arena",
                 "create-verification-skill", "maintain-verification-skill"}
        self.install()
        for skills in (self.codex / "skills", self.gemini / "config/skills"):
            self.assertEqual({p.name for p in skills.iterdir()}, names | {"z-mode"})
            for name in sorted(names):
                with self.subTest(client=skills, name=name):
                    entry = skills / name / "SKILL.md"
                    text = entry.read_text(encoding="utf-8")
                    original = self.home / ".pstack/skills" / name / "SKILL.md"
                    self.assertTrue(text.startswith(f"---\nname: {name}\ndescription: "))
                    self.assertTrue(original.is_file())
                    if skills == self.codex / "skills":
                        self.assertNotIn("disable-model-invocation:", text)
                    else:
                        self.assertIn("disable-model-invocation: true\n---", text)
                    self.assertNotIn("disable-slash-command: true", text)
                    self.assertIn("\n---\n<!-- z-mode:shortcut -->", text)
                    self.assertIn("(../z-mode/SKILL.md#执行)", text)
                    entrypoint = (skills / "z-mode/SKILL.md").read_text(encoding="utf-8")
                    self.assertIn("## 执行", entrypoint.splitlines())
                    target = skills / "z-mode/harness-t3.md"
                    expected = {"reflect": "learning", "correct": "learning", "no-prose": "learning",
                                "arena": "arena", "automate-me": "automate-me",
                                "interrogate": "interrogate",
                                "create-verification-skill": "verification",
                                "maintain-verification-skill": "verification"}.get(name)
                    anchor = f"#{expected}" if expected else ""
                    self.assertIn(f"(../z-mode/harness-t3.md{anchor})", text)
                    if expected:
                        rules = target.read_text(encoding="utf-8")
                        self.assertIn(f"## {expected}", rules.lower().splitlines())
                        self.assertIn(f"(harness-t3.md#{expected})", entrypoint)
                        if name == "automate-me":
                            guide = self.home / ".pstack/skills/poteto-mode/playbooks/authoring-a-skill.md"
                            self.assertIn(guide.as_posix(), rules)
                            self.assertTrue(guide.is_file())
                    self.assertIn(f"`{original.as_posix()}`", text)
                    self.assertNotIn("<PSTACK_DIR>", text)
                    self.assertNotIn("Ex_TAMP", text)
                    policy = entry.parent / "agents/openai.yaml"
                    if skills == self.codex / "skills":
                        self.assertEqual(policy.read_bytes(), b"policy:\n  allow_implicit_invocation: false\n")
                    else:
                        self.assertFalse(policy.exists())
        self.assertIn("写入 0 个文件", self.install())

    def test_external_skill_skips_only_that_client(self):
        bro = self.codex / "skills/bro/SKILL.md"
        bro.parent.mkdir(parents=True)
        bro.write_bytes(b"external skill")
        for output in (self.install("--dry-run"), self.install()):
            self.assertIn(f"跳过同名外部技能 {bro}", output)
        self.assertEqual(bro.read_bytes(), b"external skill")
        self.assertFalse((bro.parent / "agents/openai.yaml").exists())
        self.assertTrue((self.gemini / "config/skills/bro/SKILL.md").is_file())
        self.assertIn("写入 0 个文件", self.install())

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
            for name in ("SKILL.md", "harness-t3.md", "aris.md", "aris_check.py"):
                text = (skill / name).read_text(encoding="utf-8")
                self.assertNotIn("<PSTACK_DIR>", text)
                self.assertNotIn("<ZMODE_DIR>", text)
                self.assertNotIn("Ex_TAMP", text)
                if name in ("SKILL.md", "harness-t3.md"):
                    self.assertIn((self.home / ".pstack").as_posix(), text)
                for link in re.findall(r"\]\(([\w.-]+\.md)(?:#[\w-]+)?\)", text):
                    self.assertTrue((skill / link).is_file(), link)
            rules = path.read_text(encoding="utf-8")
            self.assertEqual(rules.count((skill / "SKILL.md").as_posix()), 1)
            self.assertIn("T3 聊天禁原生 LaTeX", rules)
        self.assertFalse(fallback.exists())
        self.assertNotIn("旧入口", agents.read_text(encoding="utf-8"))
        self.assertTrue(agents.read_bytes().startswith("保留前文\r\n".encode()))
        self.assertTrue(agents.read_bytes().endswith("保留后文\r\n".encode()))
        self.assertTrue(alias.samefile(gemini))
        alias_bytes = alias.read_bytes()
        self.assertTrue(alias_bytes.startswith("# Rules\r\n- **z-mode。**".encode()))
        self.assertTrue(alias_bytes.endswith(b"\r\nKeep this line"))
        self.assertEqual(json.loads(hooks.read_bytes()), {"version": 1, "hooks": {
            "SessionStart": [{"matcher": "resume", "hooks": [other]}]}})
        self.assertFalse(data.exists())
        archived = self.codex / "zstack-v11-archive/local-cases.json"
        self.assertEqual(archived.read_bytes(), b'["previous"]')

    def test_reinstall_repairs_drift_on_both_clients(self):
        self.install()
        expected = {}
        for skills in (self.codex / "skills", self.gemini / "config/skills"):
            for name in ("SKILL.md", "harness-t3.md", "aris.md", "aris_check.py"):
                path = skills / "z-mode" / name
                source = (ROOT / "skills/z-mode" / name).read_bytes()
                expected[path] = (source.replace(b"<PSTACK_DIR>", (self.home / ".pstack").as_posix().encode())
                                  .replace(b"<ZMODE_DIR>", path.parent.as_posix().encode()))
            for name in ("reflect", "correct", "no-prose", "reframe", "interrogate",
                         "create-verification-skill", "maintain-verification-skill"):
                path = skills / name / "SKILL.md"
                expected[path] = path.read_bytes()
        for path in expected:
            with path.open("ab") as f:
                f.write(b"\nstale local instructions\n")
        self.install()
        for path, content in expected.items():
            self.assertEqual(path.read_bytes(), content, path)

    def copy_checkout(self):
        repo = self.home.parent / "checkout"
        shutil.copytree(VENDOR, repo / "vendor/pstack")
        shutil.copy2(ROOT / "install.py", repo)
        return repo

    def test_missing_shared_section_stops_before_writing(self):
        repo = self.copy_checkout()
        shutil.copytree(ROOT / "skills", repo / "skills")
        guide = repo / "skills/z-mode/harness-t3.md"
        text = guide.read_text(encoding="utf-8")
        for heading in ("Arena", "Tools", "Delegation"):
            with self.subTest(heading=heading):
                guide.write_text(text.replace(f"## {heading}", "## Other"), encoding="utf-8")
                self.assertIn("#" + heading.lower(), self.install(root=repo, success=False))
                self.assertFalse(self.home.exists())

    def test_corrupt_blob_fails_before_writes(self):
        repo = self.copy_checkout()
        (repo / "vendor/pstack/skills/why/SKILL.md").write_bytes(b"changed")
        error = self.install(root=repo, success=False)
        self.assertIn("skills/why/SKILL.md", error)
        self.assertFalse(self.home.exists())

    def test_missing_method_in_manifest_fails_before_writes(self):
        repo = self.copy_checkout()
        shutil.copytree(ROOT / "skills", repo / "skills")
        manifest = repo / "vendor/pstack/source.json"
        pin = json.loads(manifest.read_bytes())
        for name in ("skills/bro/SKILL.md", "skills/poteto-mode/playbooks/hillclimb.md"):
            with self.subTest(name=name):
                path = manifest.parent / name
                del pin["blobs"][name]
                path.unlink()
                manifest.write_text(json.dumps(pin), encoding="utf-8")
                self.assertIn(name, self.install(root=repo, success=False))
                self.assertFalse(self.home.exists())
                shutil.copy2(VENDOR / name, path)
                pin = json.loads((VENDOR / "source.json").read_bytes())
