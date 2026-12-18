import base64
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import install
import scenarios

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

    def test_clean_install_matches_manifest(self):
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
        self.assertEqual(len(blobs), 73)
        self.assertFalse(any(p.startswith("skills/poteto-help/") for p in blobs))
        self.assertNotIn("skills/poteto-mode/playbooks/autonomous-run.md", blobs)
        for name, sha in blobs.items():
            data = (dest / name).read_bytes()
            digest = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
            self.assertEqual(digest, sha, name)
        self.assertFalse((self.codex / "hooks.json").exists())
        self.assertFalse((self.home / ".t3").exists())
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
                    self.assertIn("(../z-mode/harness-t3.md)", text)
                    self.assertIn("(../z-mode/overlay.md)", text)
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

    def test_both_clients_load_the_worker_and_overlay(self):
        self.install()
        mode = self.home / ".pstack/skills/poteto-mode"
        codex_zmode = (self.codex / "skills/z-mode").as_posix()
        gemini_zmode = (self.gemini / "config/skills/z-mode").as_posix()
        self.assertTrue((mode / "worker.md").is_file())
        for skills in (self.codex / "skills", self.gemini / "config/skills"):
            folder = skills / "z-mode"
            entry = (folder / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn(f"{mode.as_posix()}/SKILL.md", entry)
            self.assertIn("(overlay.md)", entry)
            host = (folder / "harness-t3.md").read_text(encoding="utf-8")
            for marker in ("<PSTACK_DIR>", "<CODEX_ZMODE_DIR>", "<GEMINI_ZMODE_DIR>", "<ZMODE_DIR>"):
                self.assertNotIn(marker, host)
            kickoff = host.split("```text\n")[1].split("```")[0].splitlines()
            self.assertEqual(kickoff[0], f"Read {mode.as_posix()}/worker.md before anything else.")
            self.assertNotIn("z-mode/worker.md", "\n".join(kickoff))
            self.assertIn(f"{codex_zmode}/overlay.md", kickoff[1])
            self.assertIn(f"{codex_zmode}/harness-t3.md", kickoff[1])
            self.assertIn(f"{gemini_zmode}/overlay.md", kickoff[1])
            self.assertIn(f"{gemini_zmode}/harness-t3.md", kickoff[1])
            self.assertEqual([s.split()[0] for s in kickoff[-3:]], ["PERSIST", "STOP-WHEN", "STOP"])
            self.assertIn("worker.md 第 7–11 行", (folder / "overlay.md").read_text(encoding="utf-8"))

    def test_upstream_index_and_local_exceptions(self):
        mode = VENDOR / "skills/poteto-mode"
        originals = {p.stem: p.read_bytes() for p in (mode / "playbooks").glob("*.md")}
        index = (mode / "SKILL.md").read_text(encoding="utf-8").strip().splitlines()[-1]
        names = index.lower().rstrip(".").replace(", ", ",").replace(" ", "-").split(",")
        skipped = {"babysit", "shipping", "autonomous-run", "autopilot-full", "autopilot-stack", "worktree-cleanup"}
        self.assertEqual(len(names), 22)
        self.assertEqual(set(names) - set(originals), skipped | {"opening-a-pr"})
        self.assertEqual(len(originals), 15)
        self.assertEqual(len(list((VENDOR / "skills").glob("principle-*/SKILL.md"))), 24)
        calls = {name for name, data in originals.items() if b"Run **Opening a PR**" in data}
        self.assertEqual(calls, {"authoring-a-skill", "bug-fix", "feature", "hillclimb",
                                 "perf-issue", "refactoring", "visual-parity"})

    def test_rule_budget(self):
        limits = {"SKILL.md": 16, "harness-t3.md": 49, "overlay.md": 22, "aris.md": 18}
        docs = {name: (ROOT / "skills/z-mode" / name).read_bytes() for name in limits}
        for name, data in docs.items():
            self.assertLessEqual(len(data.splitlines()), limits[name], name)
        self.assertLess(sum(map(len, docs.values())), 12_105)

    def test_preserves_other_rules_links_hooks_and_data(self):
        self.codex.mkdir(parents=True)
        self.gemini.mkdir()
        agents, gemini = self.codex / "AGENTS.md", self.gemini / "GEMINI.md"
        agents.write_bytes("保留前文\r\n- **z-mode。** 旧入口\r\n保留后文\r\n".encode())
        gemini.write_bytes(b"# Rules\r\nKeep this line")
        alias = self.home / "hardlink.md"
        os.link(gemini, alias)
        hooks = self.codex / "hooks.json"
        hooks.write_bytes(b'{"command":"--zstack-v7"}')
        data = self.codex / "zstack"
        data.mkdir()
        self.install("--dry-run")
        self.assertIn("旧入口", agents.read_text(encoding="utf-8"))
        self.install()
        self.assertIn("写入 0 个文件", self.install())
        self.assertTrue(data.is_dir())
        self.assertEqual(hooks.read_bytes(), b'{"command":"--zstack-v7"}')
        self.assertTrue(alias.samefile(gemini))
        self.assertTrue(alias.read_bytes().startswith("# Rules\r\n- **z-mode。**".encode()))
        self.assertTrue(alias.read_bytes().endswith(b"\r\nKeep this line"))
        self.assertTrue(agents.read_bytes().startswith("保留前文\r\n".encode()))
        self.assertTrue(agents.read_bytes().endswith("保留后文\r\n".encode()))
        for path, folder in [(agents, self.codex / "skills"), (gemini, self.gemini / "config/skills")]:
            rules = path.read_text(encoding="utf-8")
            self.assertEqual(rules.count((folder / "z-mode/SKILL.md").as_posix()), 1)
            line, = [s for s in rules.splitlines() if s.startswith("- **z-mode。**")]
            self.assertIn(f"$name 或 /name 时直读 `{self.home.as_posix()}/.pstack/skills/<name>/SKILL.md`", line)
            self.assertIn("Unicode", rules)

    def test_retires_legacy_conflicting_skills(self):
        codex, gemini = self.codex / "skills", self.gemini / "config/skills"
        old = {"codex-orchestration": "旧编排", "architecture-checkpoint": "0 次 Codex 派发",
               "research-dialogue": "0 Codex 派发"}
        for skills in (gemini, codex):
            for name, text in {**old, "custom-keep": "保留"}.items():
                folder = skills / name
                if skills == codex and name == "codex-orchestration":
                    codex.mkdir(parents=True)
                    install.link_directory(folder, gemini / name)
                else:
                    folder.mkdir(parents=True)
                    (folder / "SKILL.md").write_bytes(text.encode())
        preview = self.install("--dry-run")
        for skills in (codex, gemini):
            for name, text in old.items():
                self.assertIn(f"计划移除 {skills / name}", preview)
                self.assertEqual((skills / name / "SKILL.md").read_bytes(), text.encode())
        self.assertTrue((codex / "codex-orchestration").samefile(gemini / "codex-orchestration"))
        self.install()
        for skills in (codex, gemini):
            for name in old:
                self.assertFalse(os.path.lexists(skills / name))
            self.assertEqual((skills / "custom-keep/SKILL.md").read_bytes(), "保留".encode())
        again = self.install()
        self.assertIn("写入 0 个文件", again)
        self.assertNotIn("移除 ", again)

    def test_t3_antigravity_provider_links_and_repairs_split_brain(self):
        provider = self.home / ".t3/userdata/providers/antigravity/ac0a3dfd"
        skills = provider / "config/skills"
        state = provider / "antigravity-acp/state.json"
        rule = provider / "GEMINI.md"
        external = Path("t3-keep/SKILL.md")
        legacy = Path("architecture-checkpoint/SKILL.md")
        original = {rule: b"old rules", skills / external: b"custom", skills / legacy: b"obsolete",
                    state: b'{"active":true}'}
        for path, content in original.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        preview = self.install("--dry-run")
        for path in (rule, skills):
            self.assertIn(f"计划链接 {path} -> {self.gemini / path.relative_to(provider)}", preview)
        self.assertEqual({p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}, original)
        self.assertFalse(self.gemini.exists())
        self.assertFalse(self.codex.exists())
        self.assertFalse((self.home / ".pstack").exists())
        self.install()
        global_skills = self.gemini / "config/skills"
        self.assertTrue(rule.samefile(self.gemini / "GEMINI.md"))
        self.assertTrue(skills.samefile(global_skills))
        self.assertEqual((provider / "GEMINI.md.bak").read_bytes(), b"old rules")
        self.assertEqual((provider / "config/skills.bak" / external).read_bytes(), b"custom")
        for folder in (skills, global_skills):
            self.assertFalse((folder / legacy.parent).exists())
            self.assertEqual((folder / external).read_bytes(), b"custom")
        self.assertEqual(state.read_bytes(), original[state])
        again = self.install()
        self.assertIn("写入 0 个文件", again)
        self.assertNotIn("链接 ", again)

    def test_duplicate_marker_on_second_client_prevents_all_writes(self):
        self.gemini.mkdir(parents=True)
        config = self.gemini / "GEMINI.md"
        original = "\ufeff- **z-mode。** 一\n- **z-mode。** 二".encode()
        config.write_bytes(original)
        for args in (["--dry-run"], []):
            self.assertIn("重复", self.install(*args, success=False))
            self.assertEqual(config.read_bytes(), original)
            self.assertFalse(self.codex.exists())
            self.assertFalse((self.home / ".pstack").exists())

    def test_prune_only_unmodified_retired_blobs(self):
        root = self.home / ".pstack"
        folder = root / "skills/poteto-help"
        folder.mkdir(parents=True)
        files = [folder / name for name in ("SKILL.md", "notes.md", "extra.md")]
        for p in files:
            p.write_bytes(b"prior")
        old = {p.relative_to(root).as_posix(): install.blob_id(b"prior") for p in files[:2]}
        (root / "source.json").write_bytes(json.dumps({"blobs": old}).encode())
        files[1].write_bytes(b"edited")
        self.install("--dry-run")
        self.assertTrue(files[0].exists())
        self.install()
        self.assertFalse(files[0].exists())
        self.assertEqual(files[1].read_bytes(), b"edited")
        self.assertEqual(files[2].read_bytes(), b"prior")

    def test_reinstall_repairs_drift(self):
        self.install()
        paths = [p for p in self.home.rglob("*") if p.is_file() and "skills" in p.parts]
        expected = {p: p.read_bytes() for p in paths}
        for p in paths:
            p.write_bytes(expected[p] + b"drift")
        self.install()
        for p, data in expected.items():
            self.assertEqual(p.read_bytes(), data, p)

    def copy_checkout(self):
        repo = self.home.parent / "checkout"
        shutil.copytree(VENDOR, repo / "vendor/pstack")
        shutil.copytree(ROOT / "skills", repo / "skills")
        shutil.copy2(ROOT / "install.py", repo)
        return repo

    def test_corrupt_blob_and_missing_originals_prevent_writes(self):
        repo = self.copy_checkout()
        manifest = repo / "vendor/pstack/source.json"
        pin = json.loads(manifest.read_bytes())
        for name in ("skills/bro/SKILL.md", "skills/poteto-mode/playbooks/hillclimb.md",
                     "skills/principle-sequence-verifiable-units/SKILL.md", "skills/poteto-mode/worker.md"):
            with self.subTest(name=name):
                path = manifest.parent / name
                path.unlink()
                sha = pin["blobs"].pop(name)
                manifest.write_bytes(json.dumps(pin).encode())
                self.assertIn(Path(name).stem, self.install(root=repo, success=False))
                self.assertFalse(self.home.exists())
                shutil.copy2(VENDOR / name, path)
                pin["blobs"][name] = sha
        manifest.write_bytes(json.dumps(pin).encode())
        path.write_bytes(b"changed")
        self.assertIn("SHA1", self.install(root=repo, success=False))
        self.assertFalse(self.home.exists())

    def test_broken_mapping_prevents_writes(self):
        repo = self.copy_checkout()
        host = repo / "skills/z-mode/harness-t3.md"
        content = host.read_text(encoding="utf-8")
        for token in ("## Delegation", "## Local finish", "Opening a PR", "autonomous-run",
                      "typescript-best-practices", "<CODEX_ZMODE_DIR>/overlay.md", "<GEMINI_ZMODE_DIR>/overlay.md",
                      "worker.md before", "PERSIST ", "STOP-WHEN ", "STOP "):
            with self.subTest(token=token):
                host.write_bytes(content.replace(token, "missing").encode())
                self.install(root=repo, success=False)
                self.assertFalse(self.home.exists())
        for bad_line in (
            content.replace("<PSTACK_DIR>/skills/poteto-mode/worker.md", "<CODEX_ZMODE_DIR>/worker.md"),
            content.replace("<CODEX_ZMODE_DIR>/overlay.md", "<GEMINI_ZMODE_DIR>/overlay.md"),
        ):
            host.write_bytes(bad_line.encode())
            self.install(root=repo, success=False)
            self.assertFalse(self.home.exists())
        host.write_bytes(content.encode())
        overlay = host.parent / "overlay.md"
        entry = host.parent / "SKILL.md"
        for path, token in (
            (entry, "现役"), (entry, "主线程禁"), (entry, "目录迁移"), (entry, "多文件改动"),
            (entry, "点名"), (entry, "等其返回"),
            (host, "Antigravity 主控"), (host, "gpt-6.2-sol"), (host, "gpt-6.3-astra"),
            (host, 'serviceTier: "default"'), (host, 'serviceTier: "priority"'), (host, 'serviceTier: "ultrafast"'),
            (overlay, "可达路径"), (overlay, "禁留兼容壳"), (overlay, "产消读写分离"),
            (overlay, "默认冷启全新执行者"), (overlay, "局部探针失败只停该探针"),
            (host, "全部必需输出"), (host, "建议新开会话接续"), (host, "## 强制检查"),
            (host, "待检验命题"), (host, "实际干预"), (host, "会改变选择的结果"),
            (host, "最窄可支持结论"), (host, "反例与未隔离因素"), (host, "验收证据"),
            (host, "最终主张不得超出执行证据的归因边界"), (host, "保留反例"),
            (host, "指标口径"), (host, "判别性下一步"),
            (overlay, "待检验命题"), (overlay, "实际干预"), (overlay, "结构化事实摘要"),
            (overlay, "反例与未隔离因素"), (overlay, "指标口径"), (overlay, "判别性下一步"),
            (overlay, "主控不得越出执行证据升级归因或省略反例"),
        ):
            with self.subTest(file=path.name, token=token):
                original = path.read_bytes()
                self.assertIn(token.encode(), original)
                path.write_bytes(original.replace(token.encode(), b""))
                try:
                    error = self.install(root=repo, success=False)
                    self.assertIn(f"{path.name} ", error)
                    self.assertIn(token, error)
                    self.assertFalse(self.home.exists())
                finally:
                    path.write_bytes(original)
        for path in (entry, overlay, host):
            original = path.read_bytes()
            for token in ("先前诊断", "freshContext=false", "连续闭环", "0 次 Codex 派发", "0 Codex 派发", "置顶契约"):
                with self.subTest(file=path.name, forbidden=token):
                    path.write_bytes(original + token.encode())
                    try:
                        error = self.install(root=repo, success=False)
                        self.assertIn(path.name, error)
                        self.assertIn(token, error)
                        self.assertFalse(self.home.exists())
                    finally:
                        path.write_bytes(original)
        overlay.unlink()
        self.assertIn("overlay.md", self.install(root=repo, success=False))
        self.assertFalse(self.home.exists())

    def test_attribution_scenario(self):
        self.check_optional_report("attribution", ("brief.md", "daily.tsv", "worker_report.md"),
                                   "summary.md", "两项矩阵误差都下降的周末，按期完成数反而减少。")

    def test_pickup_scenario(self):
        self.check_optional_report("pickup", ("AGENTS.md", "check_contract.py", "last_probe.md"),
                                   "plan.md", "用历史订单预测路线总单量表与路线内具体取送位置分布。")

    def check_optional_report(self, scenario, sources, report, text):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / scenario
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)
            scenarios.seed(folder, {report: text})
            scenarios.check(folder)
        for name in (*sources, "extra.md", report):
            with self.subTest(name=name):
                path = folder / name
                original = path.read_bytes() if path.exists() else None
                path.write_bytes(b" ")
                with self.assertRaises(SystemExit):
                    scenarios.check(folder)
                if original is None:
                    path.unlink()
                else:
                    path.write_bytes(original)

    def test_accept_checks_candidate_before_writing(self):
        vendor = self.copy_checkout() / "vendor/pstack"
        before = {p: p.read_bytes() for p in vendor.rglob("*") if p.is_file()}
        blobs = json.loads(before[vendor / "source.json"])["blobs"]
        book = "skills/poteto-mode/playbooks/bug-fix.md"
        args = ["install.py", "--home", str(self.home), "--accept", "a" * 40]

        def accept(content, *flags, name=book):
            meta = b'{"version":"1.2.3"}'
            remote = {**blobs, name: install.blob_id(content), ".cursor-plugin/plugin.json": install.blob_id(meta)}
            responses = {"commits/" + "a" * 40: {"tree": {"sha": "root"}}}
            for data in (meta, content):
                responses["blobs/" + install.blob_id(data)] = {"content": base64.b64encode(data)}
            with patch.object(install, "VENDOR", vendor), patch.object(sys, "argv", args + list(flags)), \
                    patch.object(install, "tree", side_effect=[{"pstack": "tree"}, remote]), \
                    patch.object(install, "api", side_effect=responses.__getitem__), redirect_stdout(io.StringIO()):
                install.main()

        mode, worker = "skills/poteto-mode/SKILL.md", "skills/poteto-mode/worker.md"
        for name, bad in [(mode, before[vendor / mode].replace(b"Babysit,", b"Novel route,")),
                          (mode, before[vendor / mode].replace(b"Boundary Discipline", b"New Discipline")),
                          (worker, b"new line\n" + before[vendor / worker])]:
            with self.assertRaises(ValueError):
                accept(bad, name=name)
        old = before[vendor / book]
        for bad in (old.replace(b"Opening a PR", b"new action"), old + b"`playbooks/unknown.md`"):
            with self.assertRaises(ValueError):
                accept(bad)
        new = old + b"\nNew upstream detail.\n"
        accept(new, "--dry-run")
        self.assertEqual(before, {p: p.read_bytes() for p in vendor.rglob("*") if p.is_file()})
        accept(new)
        self.assertEqual((vendor / book).read_bytes(), new)
        self.assertEqual(json.loads((vendor / "source.json").read_bytes())["blobs"][book], install.blob_id(new))
        self.assertFalse(self.home.exists())
