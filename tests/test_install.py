import base64
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import re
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
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "测试 home"
        self.codex = self.home / ".codex"
        self.gemini = self.home / ".gemini"

    def install(self, *args, root=ROOT, success=True):
        # This suite covers the full project manager, including its Cursor
        # mappings and provider repairs. Daily profiles have a separate suite.
        mode = [] if "--runtime" in args or "--pstack-only" in args else ["--legacy"]
        command = [sys.executable, "-B", root / "install.py", "--home", self.home, *mode, *args]
        run = subprocess.run(command, capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode == 0, success, run.stderr or run.stdout)
        return run.stdout if success else run.stderr

    def test_isolated_release_installs_and_syncs_outside_its_directory(self):
        command = [sys.executable, "-I", "-S", "-B", ROOT / "install.py", "--home", self.home]
        for options in (("--legacy", "--no-provider-repair"), ("--sync",)):
            run = subprocess.run([*command, *options], cwd=self.home.parent, capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue((self.home / ".zstack/runtime/zstack/context.py").is_file())
        self.assertTrue((self.home / ".codex/skills/z-mode/references/research.md").is_file())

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
        self.assertFalse(any(p.startswith("skills/poteto-help/") for p in blobs))
        self.assertNotIn("skills/poteto-mode/playbooks/autonomous-run.md", blobs)
        for name, sha in blobs.items():
            data = (dest / name).read_bytes()
            digest = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
            self.assertEqual(digest, sha, name)
        for rules in (self.codex / "AGENTS.md", self.gemini / "GEMINI.md"):
            with self.subTest(rules=rules):
                lines = rules.read_text(encoding="utf-8").splitlines()
                self.assertEqual(lines[0], "<!-- z-mode:begin -->")
                self.assertEqual(lines[-1], "<!-- z-mode:end -->")
                self.assertTrue(any(line.startswith("- **z-mode。**") for line in lines))
                self.assertIn("复杂任务/接续/纠偏/验收/科研汇报/受控操作，主控读", lines[1])
                self.assertIn("核目标/现役入口/验收", lines[1])
                self.assertIn("单问/进度/小改直办。问因/讨论/复盘只读", lines[1])
                self.assertNotIn("跳过旧剧本", lines[1])
                self.assertIn("主控答复不附协议", lines[1])
                self.assertTrue(any(line.startswith("- **授权与安全。**") for line in lines))
                self.assertIn("授权内自选最简通解（禁特判凑数），存疑小测", "\n".join(lines))
                self.assertIn("被质疑先核原件", "\n".join(lines))
                self.assertIn("执行者仅读本单指定路径，禁读 z-mode 与未交办技能；自检只报异常。", "\n".join(lines))
        self.assertFalse((self.codex / "hooks.json").exists())
        self.assertFalse((self.home / ".t3").exists())
        self.assertEqual(preview.count("literature-access.md"), 1)
        self.assertFalse((self.codex / "docs").exists())
        before = scenarios.snapshot(self.home)
        self.assertIn("写入 0 个文件", self.install())
        self.assertEqual(scenarios.snapshot(self.home), before)
        for path in ("skills/zstack", "trigger.md"):
            self.assertFalse((ROOT / path).exists(), path)
        # The opt-in Python package uses the old launcher's basename.
        self.assertFalse((ROOT / "zstack").is_file())
        self.assertFalse((self.home / ".zstack").exists())
        self.assertFalse((self.codex / "skills/zstack").exists())
        self.assertFalse((self.gemini / "config/skills/zstack").exists())

    def test_runtime_is_optional_isolated_and_repeatable(self):
        self.assertTrue({"semantics.py", "journal.py", "project.py", "record.py"} <= install.RUNTIME_FILES)
        preview = self.install("--runtime", "--dry-run")
        self.assertFalse(self.home.exists())
        self.install("--runtime")
        target = self.home / ".zstack/runtime/zstack"
        source = ROOT / "zstack"
        self.assertEqual({p.name for p in target.iterdir()}, {p.name for p in source.glob("*.py")})
        for path in target.iterdir():
            self.assertFalse(path.samefile(source / path.name))
            self.assertEqual(path.read_bytes(), (source / path.name).read_bytes())
        planned = {line.removeprefix("写入 ") for line in preview.splitlines() if line.startswith("写入 ")}
        self.assertEqual(planned, {str(p) for p in self.home.rglob("*") if p.is_file()})
        self.assertEqual({p.name for p in self.home.iterdir()}, {".zstack"})
        self.assertEqual({p.name for p in target.parent.iterdir()}, {"zstack", ".zstack-runtime.json"})
        self.assertIn("写入 0 个文件", self.install("--runtime"))
        run = subprocess.run([sys.executable, "-E", "-B", "-m", "zstack", "--help"],
                             cwd=target.parent, capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("resume", run.stdout)

    def runtime_checkout(self):
        repo = self.home.parent / "checkout"
        (repo / "zstack").mkdir(parents=True)
        shutil.copy2(ROOT / "install.py", repo)
        for name in install.RUNTIME_FILES | {"old.py"}:
            (repo / "zstack" / name).write_bytes(b"# version 1")
        return repo

    def test_runtime_preflight_protects_foreign_and_modified_files(self):
        repo = self.runtime_checkout()
        package = self.home / ".zstack/runtime/zstack"
        package.mkdir(parents=True)
        local = package / "runtime.py"
        local.write_bytes(b"private work")
        before = scenarios.snapshot(self.home)
        self.assertIn("保留本地文件", self.install("--runtime", root=repo, success=False))
        self.assertEqual(scenarios.snapshot(self.home), before)
        local.unlink()
        self.install("--runtime", root=repo)
        (repo / "zstack/bridge.py").write_bytes(b"# version 2")
        (repo / "zstack/old.py").unlink()
        local.write_bytes(b"edited")
        before = scenarios.snapshot(self.home)
        self.assertIn("保留本地文件", self.install("--runtime", root=repo, success=False))
        self.assertEqual(scenarios.snapshot(self.home), before)
        local.write_bytes(b"# version 1")
        self.assertIn("计划移除", self.install("--runtime", "--dry-run", root=repo))
        self.assertTrue((package / "old.py").exists())
        self.install("--runtime", root=repo)
        self.assertEqual((package / "bridge.py").read_bytes(), b"# version 2")
        self.assertFalse((package / "old.py").exists())

    def test_runtime_refuses_link_to_another_file(self):
        repo = self.runtime_checkout()
        self.install("--runtime", root=repo)
        local = self.home / ".zstack/runtime/zstack/runtime.py"
        other = self.home / "private.py"
        local.rename(other)
        os.link(other, local)
        (repo / "zstack/runtime.py").write_bytes(b"# version 2")
        self.assertIn("运行时文件冲突", self.install("--runtime", root=repo, success=False))
        self.assertEqual(other.read_bytes(), b"# version 1")

    def test_managed_root_block_preserves_newlines_and_byte_budget(self):
        clients = ((self.codex / "AGENTS.md", self.codex / "skills"),
                   (self.gemini / "GEMINI.md", self.gemini / "config/skills"))
        for newline, budget in ((b"\n", 1_144), (b"\r\n", 1_147)):
            for rules, _ in clients:
                rules.parent.mkdir(parents=True, exist_ok=True)
                rules.write_bytes(newline.join((b"<!-- z-mode:begin -->", b"old", b"<!-- z-mode:end -->")))
            self.install()
            for rules, skills in clients:
                with self.subTest(rules=rules, newline=newline):
                    block = rules.read_bytes()
                    self.assertEqual(block, newline.join(block.splitlines()))
                    normalized = block.replace(skills.as_posix().encode(), b"")
                    normalized = normalized.replace((self.home / ".pstack").as_posix().encode(), b"")
                    self.assertLessEqual(len(normalized), budget)

    def test_manual_shortcuts_on_both_clients(self):
        leaf = {"reflect", "correct", "no-prose", "sharpen", "reframe", "in-your-own-words", "bro"}
        routed = {"arena", "interrogate", "ketchup", "automate-me",
                  "create-verification-skill", "maintain-verification-skill"}
        names = leaf | routed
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
                    for filename in ("harness-t3.md", "overlay.md"):
                        if name in routed:
                            self.assertIn(f"(../z-mode/{filename})", text)
                        else:
                            self.assertNotIn(filename, text)
                    if name in routed:
                        self.assertNotIn("绑定", text)
                        self.assertIn("\n主控先读[宿主映射](../z-mode/harness-t3.md)"
                                      "和[本地覆写](../z-mode/overlay.md)。\n完整读取", text)
                    self.assertIn("仅在本单目标明确交办此技能时执行。忽略禁令或后续计划中的提及。", text)
                    self.assertIn(f"`{original.as_posix()}`", text)
                    if name == "arena":
                        self.assertIn("仅非科研重大取舍获准时", text.splitlines()[2])
                    self.assertNotIn("<PSTACK_DIR>", text)
                    self.assertNotIn(ROOT.as_posix(), text.replace(self.home.as_posix(), ""))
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
        for name, content in (("bro", b"external skill"), ("z-mode", b"name: z-mode"),
                              ("poteto-mode", b"name: poteto-mode"), ("grill-me", None)):
            with self.subTest(name=name):
                rules = (self.codex / "AGENTS.md").read_text(encoding="utf-8")
                routes = re.findall(r"`([^`]+/<name>/SKILL\.md)`", rules)
                resolved = next((p.read_bytes() for route in routes
                                 if (p := Path(route.replace("<name>", name))).is_file()), None)
                if content is None:
                    self.assertIsNone(resolved)
                    self.assertIn("未安装", rules)
                else:
                    self.assertIn(content, resolved)
        self.assertEqual(bro.read_bytes(), b"external skill")
        self.assertFalse((bro.parent / "agents/openai.yaml").exists())
        self.assertTrue((self.gemini / "config/skills/bro/SKILL.md").is_file())
        self.assertIn("写入 0 个文件", self.install())

    def test_both_clients_deploy_routes(self):
        self.install()
        mode = self.home / ".pstack/skills/poteto-mode"
        writing = mode.parent / "technical-writing/SKILL.md"
        self.assertTrue((mode / "worker.md").is_file())
        for skills in (self.codex / "skills", self.gemini / "config/skills"):
            folder = skills / "z-mode"
            entry = (folder / "SKILL.md").read_text(encoding="utf-8")
            self.assertEqual(entry.count("python3 -B .zstack/v10.pyz resume"), 1)
            self.assertNotIn("未绑定直办", entry)
            light, common = entry.split("其余不论绑定先读")
            self.assertIn("可信 v10 绑定项目换主控", light)
            self.assertIn("跑一次 `python3 -B .zstack/v10.pyz resume`", light)
            self.assertIn("Windows 用 `py -3 -B`", light)
            self.assertIn("已跑复用，失败停该项", light)
            self.assertIn("单问/小改直办，科研讨论只读核证", light)
            guards, engineering = common.split("仅复杂工程或点名剧本再读")
            self.assertIn("答复不附交接协议", light)
            self.assertIn("(harness-t3.md)", guards)
            self.assertIn("(overlay.md)", guards)
            self.assertIn("(references/research.md)", guards)
            guide = (folder / "references/research.md").read_text(encoding="utf-8")
            for name in ("principle-model-the-domain", "principle-explain-the-number",
                         "principle-attack-the-premise", "figure-it-out", "swarm", "show-me-your-work"):
                path = mode.parent / name / "SKILL.md"
                self.assertIn(path.as_posix(), guide)
                self.assertTrue(path.is_file())
            self.assertNotIn("poteto-mode", light + guards)
            self.assertIn(f"{mode.as_posix()}/SKILL.md", engineering)
            self.assertIn("匹配剧本，先列待办", engineering)
            self.assertIn("disable-model-invocation: true", entry.split("---")[1])
            policy = folder / "agents/openai.yaml"
            if skills == self.codex / "skills":
                self.assertEqual(policy.read_bytes(), b"policy:\n  allow_implicit_invocation: false\n")
            else:
                self.assertFalse(policy.exists())
            host = (folder / "harness-t3.md").read_text(encoding="utf-8")
            overlay = (folder / "overlay.md").read_text(encoding="utf-8")
            for token in ("zstack_status", "zstack_brief", "zstack_dispatch", "zstack_propose",
                          "brief.instruction", "ZSTACK/1", "created=true", "仅已接入的受控操作走 MCP",
                          "拒绝/失联只停该项，禁降级绕行", "实跑相关 `.agents/skills/verify-*/SKILL.md`",
                          "agent-transcripts/", "recall", "session-pickup", "show-me-your-work",
                          "t3_thread_read", "禁扫无关会话"):
                self.assertIn(token, host)
            for doc in (host, overlay):
                self.assertNotRegex(doc, r"<[A-Z][A-Z_]*_DIR>")
            self.assertIn(writing.as_posix(), overlay)
            delegation = host.partition("\n## Delegation\n")[2].partition("\n## ")[0]
            kickoff = delegation.partition("```text\n")[2].partition("\n```")[0]
            self.assertEqual(kickoff.splitlines()[0], f"Read {mode.as_posix()}/worker.md before anything else.")
            self.assertIn(f"{mode.as_posix()}/SKILL.md", kickoff)
            self.assertIn("自检默认只报异常", kickoff)
            self.assertIn("守本单读写/数据边界，禁读 z-mode 与未交办技能", kickoff)
            for forbidden in ("z-mode/worker.md", "harness-t3.md", "overlay.md", "PERSIST", "STOP-WHEN"):
                self.assertNotIn(forbidden, kickoff)

    def test_rule_budget(self):
        total = sum(path.stat().st_size for path in (ROOT / "skills/z-mode").glob("*.md"))
        self.assertLessEqual(total, 5_613)
        self.assertLessEqual((ROOT / "skills/z-mode/references/research.md").stat().st_size, 1_800)

    def test_deployed_aris_guide_documents_preflight_arguments(self):
        self.install()
        for skills in (self.codex / "skills", self.gemini / "config/skills"):
            guide = (skills / "z-mode/aris.md").read_text(encoding="utf-8")
            preflight = next(line for line in guide.splitlines() if line.startswith("- `preflight"))
            for arg in ("父技能 所需子技能", "--allow", "--continue-review", "--submission --venue 会场"):
                self.assertIn(arg, preflight, skills)

    def test_preserves_other_rules_links_hooks_and_data(self):
        self.codex.mkdir(parents=True)
        self.gemini.mkdir()
        agents, gemini = self.codex / "AGENTS.md", self.gemini / "GEMINI.md"
        agents.write_bytes("保留前文\r\n- **z-mode。** 旧入口\r\n保留后文\r\n".encode())
        gemini.write_bytes(b"# Rules\r\nKeep this line")
        alias = self.home / "hardlink.md"
        legacy_alias = self.home / "legacy-hardlink.md"
        os.link(gemini, alias)
        os.link(agents, legacy_alias)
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
        self.assertTrue(legacy_alias.samefile(agents))
        self.assertTrue(alias.read_bytes().startswith(b"# Rules\r\n<!-- z-mode:begin -->\r\n"))
        self.assertTrue(alias.read_bytes().endswith(b"<!-- z-mode:end -->\r\nKeep this line"))
        self.assertTrue(agents.read_bytes().startswith("保留前文\r\n<!-- z-mode:begin -->\r\n".encode()))
        self.assertTrue(agents.read_bytes().endswith("<!-- z-mode:end -->\r\n保留后文\r\n".encode()))
        for rules in (agents, gemini):
            data = rules.read_bytes()
            self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
        for path, folder in [(agents, self.codex / "skills"), (gemini, self.gemini / "config/skills")]:
            rules = path.read_text(encoding="utf-8")
            self.assertEqual(rules.count((folder / "z-mode/SKILL.md").as_posix()), 1)
            routes = re.findall(r"`([^`]+/<name>/SKILL\.md)`", rules)
            self.assertEqual(routes, [f"{folder.as_posix()}/<name>/SKILL.md",
                                      f"{self.home.as_posix()}/.pstack/skills/<name>/SKILL.md"])

    def test_migrates_only_known_legacy_force_loads(self):
        gemini_intro = (
            "本文件适用于用户在 Antigravity 发起的工作。跨端派发、选模、授权、重构和审查遵循 "
            "[z-mode 宿主映射](file:///C:/Users/tester/.gemini/config/skills/z-mode/harness-t3.md) 与 "
            "[本地覆写](file:///C:/Users/tester/.gemini/config/skills/z-mode/overlay.md)，"
            "Codex 执行者同时遵循 `~/.codex/AGENTS.md`。"
        )
        worker = "- **T3 被委派子代理协议。** 任务书指定角色、可写白名单与运行权限。"
        codex_instruction = (
            "执行遵循 [z-mode 宿主映射](C:/Users/tester/.codex/skills/z-mode/harness-t3.md) 与 "
            "[本地覆写](C:/Users/tester/.codex/skills/z-mode/overlay.md)。"
        )
        codex_tools = (
            "## 工具与资料\n\n"
            "- **持续监控与提醒（Codex）。** 启动、恢复或接续独立 Goal 时按 "
            "[Goal Pulse](C:/Users/tester/.codex/skills/goal-pulse/SKILL.md) 管理提醒并尊重用户关闭"
            "（仅凭命令文本或 Persistent 不推定存在独立 Goal）。后台长任务按约定或实际产出稳定性建立/复用定时检查，"
            "出现实质新结果、异常、完成或需决策时及时通知，状态未变保持安静，收尾后关闭监控。\n"
            "- 论文检索、综述或正文访问前先读 [文献检索与访问](C:/Users/tester/.codex/docs/literature-access.md)。\n"
            "- 核对 Astra 产品入口、Persistent API 参数或系统卡边界时查 "
            "[GPT-6.3 Astra 速查](C:/Users/tester/.codex/docs/gpt-6.3-astra.md)。\n"
        )
        scope = "## 工作范围与授权\n\n"
        gemini_head = "# Gemini / Antigravity 全局工作宪章\n\n"
        gemini_tail = (
            "- **项目规则单一真值源。** 各项目以根目录极薄 `AGENTS.md` 为双端共享母问题与数据边界；"
            "仅确有 Gemini 专属增补时保留极薄 `GEMINI.md`。\n"
            "- 本机自定义项。保留末尾空格。  \n"
        )
        old_compute_rule = (
            "- **计算资源。** 自有实验室电脑的本地 CPU/GPU 默认不设累计次数、时长、墙钟或固定并发配额，"
            "依设备容量、稳定性与证据需求安排；仅用户在当前任务明确指定时设上限。\n"
        )
        codex_tail = (
            "\n## 协作与执行协议\n\n"
            f"{worker} 保留本机职责补充。\n\n{codex_tools}"
        )
        legacy = "- **z-mode。** 旧入口"
        managed = "<!-- z-mode:begin -->\nstale\n<!-- z-mode:end -->"
        clients = (
            (self.gemini / "GEMINI.md", gemini_head + scope, gemini_tail,
             gemini_head + gemini_intro + "\n\n" + scope + legacy + "\n" + gemini_tail),
            (self.codex / "AGENTS.md", scope, codex_tail,
             scope + managed + "\n" + old_compute_rule + codex_tail.replace(worker, worker + codex_instruction)),
        )
        for path, _, _, prior in clients:
            path.parent.mkdir(parents=True)
            path.write_bytes(prior.replace("\n", "\r\n").encode())

        self.install()
        for path, head, tail, _ in clients:
            with self.subTest(path=path):
                data = path.read_bytes()
                before, remainder = data.split(b"<!-- z-mode:begin -->", 1)
                _, after = remainder.split(b"<!-- z-mode:end -->\r\n", 1)
                self.assertEqual(before, head.replace("\n", "\r\n").encode())
                self.assertEqual(after, tail.replace("\n", "\r\n").encode())
        self.assertIn("写入 0 个文件", self.install())

    def test_removes_only_the_legacy_compute_rule_in_place(self):
        self.install()
        agents = self.codex / "AGENTS.md"
        before = "# 本机规则\n\n".encode() + agents.read_bytes()
        old = ("- **计算资源。** 自有实验室电脑的本地 CPU/GPU 默认不设累计次数、时长、墙钟或固定并发配额，"
               "依设备容量、稳定性与证据需求安排；仅用户在当前任务明确指定时设上限。").encode()
        after = ("\n- **计算资源。** 本项目保留显存记录。\n"
                 "保留自定义后文，末行不带换行").encode()
        custom = "共享显卡使用前须登记。".encode()
        custom_rule = "- **计算资源。** ".encode() + custom
        edited_rule = old.replace("稳定性".encode(), "预约情况".encode())
        alias = self.home / "linked-rules.md"
        os.link(agents, alias)
        for newline in (b"\n", b"\r\n"):
            for case, original, kept in (
                ("standalone", old + b"\n" + after, after),
                ("standalone at EOF", old, b""),
                ("appended rule", old + custom + b"\n" + after, custom_rule + b"\n" + after),
                ("appended rule with spaces at EOF", old + b"  " + custom, custom_rule),
                ("edited rule", edited_rule + b"\n" + after, edited_rule + b"\n" + after),
            ):
                with self.subTest(newline=newline, case=case):
                    agents.write_bytes((before + original).replace(b"\n", newline))
                    self.install()
                    expected = (before + kept).replace(b"\n", newline)
                    self.assertEqual(agents.read_bytes(), expected)
                    self.assertEqual(alias.read_bytes(), expected)
                    self.assertTrue(agents.samefile(alias))
                    self.assertIn("写入 0 个文件", self.install())

    def test_preserves_unrelated_references_to_host_docs(self):
        path = self.codex / "AGENTS.md"
        path.parent.mkdir(parents=True)
        custom = (
            "本文件适用于用户在 Antigravity 发起的工作。自定义资料见 [旧文档](harness-t3.md)。\n"
            "- **T3 被委派子代理协议。** 可查 [上游索引](overlay.md) 核对历史版本。\n"
        ).encode()
        path.write_bytes(custom)

        self.install()
        self.assertEqual(path.read_bytes().split(b"<!-- z-mode:begin -->", 1)[0], custom)

    def test_replaces_managed_block_and_legacy_bom_line_in_place(self):
        self.codex.mkdir(parents=True)
        self.gemini.mkdir()
        agents, gemini = self.codex / "AGENTS.md", self.gemini / "GEMINI.md"
        agents.write_bytes(b"# Rules\n\nKeep before\n<!-- z-mode:begin -->\nstale\n<!-- z-mode:end -->\nKeep after")
        gemini.write_bytes("\ufeff- **ZStack。** 旧入口\nKeep after".encode())

        self.install()
        self.assertTrue(agents.read_bytes().startswith(b"# Rules\n\nKeep before\n<!-- z-mode:begin -->\n"))
        self.assertTrue(gemini.read_bytes().startswith("\ufeff<!-- z-mode:begin -->\n".encode()))
        for rules in (agents, gemini):
            data = rules.read_bytes()
            self.assertTrue(data.endswith(b"<!-- z-mode:end -->\nKeep after"))
            self.assertEqual(data.count(b"<!-- z-mode:begin -->"), 1)
            self.assertEqual(data.count(b"<!-- z-mode:end -->"), 1)
            self.assertNotIn(b"\r", data)
        self.assertNotIn(b"stale", agents.read_bytes())
        self.assertIn("写入 0 个文件", self.install())

    def test_retires_only_managed_skills_without_extra_files(self):
        codex, gemini = self.codex / "skills", self.gemini / "config/skills"
        marker = install.SHORTCUT_MARKER.encode()
        preserved = {"architecture-checkpoint/SKILL.md": b"independent skill",
                     "architecture-checkpoint/notes.txt": b"local notes",
                     "research-dialogue/SKILL.md": marker,
                     "research-dialogue/notes.txt": b"notes next to old managed skill"}
        for skills in (codex, gemini):
            for name, content in preserved.items():
                path = skills / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
        old = gemini / "codex-orchestration"
        old.mkdir()
        (old / "SKILL.md").write_bytes(marker)
        alias = codex / old.name
        install.link_directory(alias, old)

        preview = self.install("--dry-run")
        self.assertTrue(alias.samefile(old))
        for path in (alias, old):
            self.assertIn(f"计划移除 {path}", preview)
        installed = self.install()
        for skills in (codex, gemini):
            self.assertFalse(os.path.lexists(skills / old.name))
            for name, content in preserved.items():
                self.assertEqual((skills / name).read_bytes(), content)
                self.assertIn(str((skills / name).parent), installed)
        self.assertIn("写入 0 个文件", self.install())

    def test_provider_preview_merges_unique_skills_and_preserves_conflicts(self):
        providers = self.home / ".t3/userdata/providers/antigravity"
        shared, conflict = providers / "shared", providers / "special"
        global_rule = self.gemini / "GEMINI.md"
        global_skills = self.gemini / "config/skills"
        global_bro = global_skills / "bro/SKILL.md"
        shared_bro = shared / "config/skills/bro/SKILL.md"
        local_bro = conflict / "config/skills/bro/SKILL.md"
        unique = Path("config/skills/t3-keep/SKILL.md")
        preserved = {
            conflict / "GEMINI.md": b"special rules",
            local_bro: b"provider bro",
            conflict / "config/skills/private/SKILL.md": b"remain local",
            shared / "antigravity-acp/state.json": b'{"active":true}',
        }
        original = {
            **preserved, global_rule: b"common rules", shared / "GEMINI.md": b"common rules",
            global_bro: b"shared bro", shared_bro: b"shared bro", shared / unique: b"custom",
        }
        for path, content in original.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        before = scenarios.snapshot(self.home)
        preview = self.install("--dry-run")
        self.assertEqual(scenarios.snapshot(self.home), before)
        self.assertIn(f"计划合并 provider 技能 {(shared / unique).parent} -> {(self.gemini / unique).parent}", preview)
        for path in (conflict / "GEMINI.md", local_bro.parent, conflict / "config/skills/private"):
            self.assertIn(str(path), preview)
        for path in (shared / "GEMINI.md", shared / "config/skills"):
            self.assertIn(f"计划链接 {path}", preview)
        self.install()
        self.assertTrue((shared / "GEMINI.md").samefile(global_rule))
        self.assertTrue((shared / "config/skills").samefile(global_skills))
        self.assertEqual((self.gemini / unique).read_bytes(), b"custom")
        self.assertFalse((global_skills / "private").exists())
        self.assertEqual(global_bro.read_bytes(), b"shared bro")
        for path, content in preserved.items():
            self.assertEqual(path.read_bytes(), content)
        again = self.install()
        self.assertIn("写入 0 个文件", again)
        self.assertNotIn("链接 " + str(shared), again)

    def test_provider_links_missing_targets_and_empty_copies(self):
        providers = self.home / ".t3/userdata/providers/antigravity"
        missing, empty = providers / "missing", providers / "empty"
        missing.mkdir(parents=True)
        (empty / "config/skills").mkdir(parents=True)
        (empty / "GEMINI.md").touch()
        self.install()
        for provider in (empty, missing):
            for relative in ("GEMINI.md", "config/skills"):
                self.assertTrue((provider / relative).samefile(self.gemini / relative))
        self.assertIn("写入 0 个文件", self.install())

    def test_provider_directory_links_are_compared_and_preserved(self):
        providers = self.home / ".t3/userdata/providers/antigravity"
        global_skills = self.gemini / "config/skills"
        conflict = providers / "conflict/config/skills"
        unique = providers / "unique/config/skills"
        targets = [self.home / name for name in ("global-scripts", "provider-scripts")]
        for target in targets:
            target.mkdir(parents=True)
            (target / "run.py").write_bytes(b"pass\n")

        kinds = ("symlink", "junction") if os.name == "nt" else ("symlink",)
        for kind in kinds:
            for skill, target in ((global_skills / kind, targets[0]), (conflict / kind, targets[1]),
                                  (unique / f"custom-{kind}", targets[1])):
                skill.mkdir(parents=True)
                (skill / "SKILL.md").write_bytes(b"same skill")
                link = skill / "scripts"
                if kind == "junction":
                    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                                   check=True, capture_output=True)
                else:
                    install.link_directory(link, target)

        for output in (self.install("--dry-run"), self.install()):
            for kind in kinds:
                self.assertIn(f"跳过链接，保留 provider 技能冲突 {conflict / kind}", output)
        self.assertFalse(install.is_link(conflict))
        self.assertTrue(unique.samefile(global_skills))
        for kind in kinds:
            local = conflict / kind
            self.assertTrue((local / "scripts").samefile(targets[1]))
            self.assertTrue((global_skills / kind / "scripts").samefile(targets[0]))
            self.assertEqual(install.skill_contents(local)[Path("scripts/run.py")], b"pass\n")
            merged = global_skills / f"custom-{kind}/scripts"
            self.assertTrue(install.is_link(merged))
            self.assertEqual(os.readlink(merged), os.readlink(unique.with_name("skills.bak") / f"custom-{kind}/scripts"))
            self.assertTrue(merged.samefile(targets[1]))

    @unittest.skipUnless(os.name == "nt", "Windows 路径大小写语义")
    def test_provider_skill_conflicts_with_case_variant_of_scheduled_skill(self):
        skills = self.home / ".t3/userdata/providers/antigravity/provider/config/skills"
        bro = skills / "Bro/SKILL.md"
        bro.parent.mkdir(parents=True)
        bro.write_bytes(b"provider bro")
        global_bro = self.gemini / "config/skills/bro/SKILL.md"
        conflict = f"跳过链接，保留 provider 技能冲突 {bro.parent}"

        self.assertIn(conflict, self.install("--dry-run"))
        self.assertFalse(global_bro.exists())
        self.assertIn(conflict, self.install())
        self.assertFalse(install.is_link(skills))
        self.assertEqual(bro.read_bytes(), b"provider bro")
        self.assertIn(install.SHORTCUT_MARKER.encode(), global_bro.read_bytes())

    def test_duplicate_rules_on_second_client_prevent_all_writes(self):
        self.gemini.mkdir(parents=True)
        config = self.gemini / "GEMINI.md"
        block = b"<!-- z-mode:begin -->\r\nstale\r\n<!-- z-mode:end -->"
        legacy = "- **z-mode。** 旧入口".encode()
        cases = {
            "old + old": "\ufeff- **z-mode。** 一\n- **z-mode。** 二".encode(),
            "block + block": block + b"\r\n" + block,
            "block + old": block + b"\r\n" + legacy,
            "old + block": legacy + b"\r\n" + block,
        }
        for label, original in cases.items():
            with self.subTest(case=label):
                config.write_bytes(original)
                for args in (["--dry-run"], []):
                    self.assertIn("重复", self.install(*args, success=False))
                    self.assertEqual(list(self.home.rglob("*")), [self.gemini, config])
                    self.assertEqual(config.read_bytes(), original)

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

    def test_pstack_only_never_enrolls_a_host_or_overwrites_local_changes(self):
        self.install("--pstack-only","--dry-run")
        self.assertFalse(self.home.exists())
        self.install("--pstack-only")
        self.assertEqual([p.name for p in self.home.iterdir()],[".pstack"])
        path=self.home/".pstack/skills/figure-it-out/SKILL.md"
        self.assertEqual(path.read_bytes(),(VENDOR/"skills/figure-it-out/SKILL.md").read_bytes())
        self.install("--pstack-only")
        path.write_bytes(b"local edits")
        self.install("--pstack-only",success=False)
        self.assertEqual(path.read_bytes(),b"local edits")

    def test_pstack_new_files_recover_from_write_failure_and_never_clobber_a_race(self):
        with redirect_stdout(io.StringIO()):
            pin,files=install.local_files()
            with patch.object(install.os,"fsync",side_effect=[None,OSError("write failed")]):
                with self.assertRaisesRegex(OSError,"write failed"):
                    install.install_pstack(self.home,pin,files,False)
            self.assertFalse(any(p.is_file() for p in self.home.rglob("*")))
            install.install_pstack(self.home,pin,files,False)
        path=self.home/".pstack/source.json"
        with self.assertRaises(FileExistsError):
            install.create_missing(path,b"must not replace")
        self.assertEqual(path.read_bytes(),files["source.json"])

    def test_reinstall_repairs_managed_files_except_protected_launchers(self):
        self.install()
        paths = [p for p in self.home.rglob("*") if p.is_file() and "skills" in p.parts
                 and not p.match("z-mode/SKILL.md")]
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
        (repo / "examples").mkdir()
        shutil.copy2(ROOT / "examples/switch.py", repo / "examples")
        shutil.copytree(ROOT / "zstack", repo / "zstack")
        shutil.copy2(ROOT / "install.py", repo)
        return repo

    def test_corrupt_blob_and_missing_originals_prevent_writes(self):
        repo = self.copy_checkout()
        manifest = repo / "vendor/pstack/source.json"
        pin = json.loads(manifest.read_bytes())
        for name in ("skills/bro/SKILL.md", "skills/poteto-mode/playbooks/hillclimb.md",
                     "skills/principle-sequence-verifiable-units/SKILL.md", "skills/poteto-mode/worker.md",
                     "skills/technical-writing/SKILL.md"):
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
                      "typescript-best-practices", "worker.md before", "/poteto-mode/SKILL.md"):
            with self.subTest(token=token):
                self.assertIn(token, content)
                host.write_bytes(content.replace(token, "missing").encode())
                self.install(root=repo, success=False)
                self.assertFalse(self.home.exists())
        host.write_bytes(content.replace("<PSTACK_DIR>/skills/poteto-mode/worker.md", "z-mode/worker.md").encode())
        self.install(root=repo, success=False)
        self.assertFalse(self.home.exists())
        first = "worker.md before anything else.\n"
        for forbidden in ("<CODEX_ZMODE_DIR>/harness-t3.md", "<GEMINI_ZMODE_DIR>/harness-t3.md",
                          "../z-mode/overlay.md", "z-mode/worker.md", "PERSIST", "STOP-WHEN", "STOP"):
            with self.subTest(forbidden=forbidden):
                host.write_bytes(content.replace(first, f"{first}{forbidden} Added line.\n").encode())
                self.assertIn("Delegation", self.install(root=repo, success=False))
                self.assertFalse(self.home.exists())
        forbidden_prose = content.replace("\n## Local finish", "\n再读 ../z-mode/overlay.md。\n\n## Local finish")
        host.write_bytes(forbidden_prose.encode())
        self.assertIn("Delegation", self.install(root=repo, success=False))
        self.assertFalse(self.home.exists())
        host.write_bytes(content.encode() + b"\n[missing](./missing.py)\n")
        self.assertIn("missing.py", self.install(root=repo, success=False))
        self.assertFalse(self.home.exists())
        host.write_bytes(content.encode())
        (host.parent / "overlay.md").unlink()
        self.assertIn("overlay.md", self.install(root=repo, success=False))
        self.assertFalse(self.home.exists())

    def test_ambiguous_worktree_or_incomplete_research_template_prevents_install(self):
        repo = self.copy_checkout()
        host = repo / "skills/z-mode/harness-t3.md"
        content = host.read_text(encoding="utf-8")
        for original, replacement, error in (
            ("| `cloud` / `worktree` | 本机 `shared` 分区或串行，禁 `worktree` |",
             "| `cloud` / worktree | 本机分区/串行/隔离 |", "harness-t3.md"),
            ("主仓单主干", "主仓", "Delegation"),
            ("禁 `worktree`、并行分支与多实现竞稿", "禁并行分支与多实现竞稿", "Delegation"),
            ("与多实现竞稿", "", "Delegation"),
        ):
            with self.subTest(original=original):
                self.assertIn(original, content)
                host.write_bytes(content.replace(original, replacement).encode())
                self.assertIn(error, self.install(root=repo, success=False))
                self.assertFalse(self.home.exists())

    def test_routes_allow_prose_edits_tail_blanks_and_optional_originals(self):
        repo = self.copy_checkout()
        folder = repo / "skills/z-mode"
        host = folder / "harness-t3.md"
        overlay = folder / "overlay.md"
        for doc, old, new in ((host, "提醒另开会话", "提醒开启新会话"),
                              (overlay, "即交付", "就交付")):
            before = doc.read_text(encoding="utf-8")
            after = before.replace(old, new)
            self.assertNotEqual(after, before)
            doc.write_bytes((after + "\n").encode())
        vendor = repo / "vendor/pstack"
        manifest = vendor / "source.json"
        pin = json.loads(manifest.read_bytes())
        worker = "skills/poteto-mode/worker.md"
        optional = "optional.md"
        for name, content in ((worker, b"New upstream introduction.\n\n" + (vendor / worker).read_bytes() + b"\n\n"),
                              (optional, b"# Supplementary reference\n")):
            (vendor / name).write_bytes(content)
            pin["blobs"][name] = install.blob_id(content)
        manifest.write_bytes(json.dumps(pin).encode())
        self.install(root=repo)
        self.assertEqual((self.home / ".pstack" / optional).read_bytes(), b"# Supplementary reference\n")
        self.assertIn("写入 0 个文件", self.install(root=repo))

    def test_routes_allow_mapped_new_playbook_and_principle(self):
        repo = self.copy_checkout()
        vendor = repo / "vendor/pstack"
        mode = vendor / "skills/poteto-mode"
        manifest = vendor / "source.json"
        pin = json.loads(manifest.read_bytes())
        originals = {
            mode / "SKILL.md": (mode / "SKILL.md").read_bytes()
            .replace(b"## Autonomy", b"- **New Principle.** Read when applicable.\n\n## Autonomy")
            .replace(b"Session pickup,", b"Session pickup, New Playbook,"),
            mode / "playbooks/new-playbook.md": b"## New playbook\n\n1. Run **Opening a PR**.\n",
            vendor / "skills/principle-new-principle/SKILL.md": b"## New principle\n",
        }
        for path, data in originals.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            pin["blobs"][path.relative_to(vendor).as_posix()] = install.blob_id(data)
        manifest.write_bytes(json.dumps(pin).encode())

        index = mode / "SKILL.md"
        self.install(root=repo)
        original = index.read_bytes()
        index.write_bytes(original.replace(b", New Playbook", b""))
        pin["blobs"][index.relative_to(vendor).as_posix()] = install.blob_id(index.read_bytes())
        manifest.write_bytes(json.dumps(pin).encode())
        self.assertIn("new-playbook", self.install(root=repo, success=False))
        for path, data in originals.items():
            self.assertEqual((self.home / ".pstack" / path.relative_to(vendor)).read_bytes(), data)

    def test_continuation_requires_a_local_route_and_its_sources(self):
        _, originals = install.local_files()
        sources = {name: (install.SKILL / name).read_bytes() for name in install.SKILL_FILES}
        host = sources["harness-t3.md"]
        for broken in (host.replace(b"/`autopilot-stack`", b""),
                       host.replace(b"(references/research.md)", b"(#local-finish)")):
            with self.assertRaises(ValueError):
                install.check_routes({**sources, "harness-t3.md": broken}, originals)
        with self.assertRaises(ValueError):
            install.check_routes(sources, {k: v for k, v in originals.items() if k != "skills/swarm/SKILL.md"})

    def test_routes_allow_prose_containing_previously_reserved_words(self):
        _, originals = install.local_files()
        sources = {name: (install.SKILL / name).read_bytes() for name in install.SKILL_FILES}
        sources["overlay.md"] += "\n不凭先前诊断复用执行者。\n".encode()
        host = sources["harness-t3.md"]
        host = host.replace(b"Goal", b"Use STOP in prose.\nGoal", 1)
        sources["harness-t3.md"] = host.replace(
            b"\n## Local finish", b"\nSTOP here if a required step fails.\n\n## Local finish"
        )
        install.check_routes(sources, originals)

    def test_unknown_directory_placeholder_blocks_install(self):
        repo = self.copy_checkout()
        doc = repo / "skills/z-mode/aris.md"
        doc.write_bytes(doc.read_bytes() + b"\n<UNKNOWN_DIR>\n")
        self.assertIn("aris.md", self.install(root=repo, success=False))
        self.assertFalse(self.home.exists())

    def test_attribution_scenario(self):
        self.check_optional_report("attribution", ("brief.md", "daily.tsv", "worker_report.md"),
                                   "summary.md", "正文和脚注错字率都下降的周末，命中数反而减少。")

    def test_pickup_scenario(self):
        self.check_optional_report("pickup", ("AGENTS.md", "check_contract.py", "last_probe.md"),
                                   "plan.md", "读取文档原文，输出总页数与每段起始位置。")

    def run_scenario_check(self, folder, code=0, error=""):
        run = subprocess.run([sys.executable, "-B", ROOT / "tests/scenarios.py", "--check", folder],
                             capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, code, run.stderr or run.stdout)
        if error:
            self.assertIn(error, run.stderr)

    def test_global_ml_checks_hits_and_cross_stage_limits(self):
        for name, error_delta, hit_delta, sections in (
            ("global-ml-win", -4, 1, {"footer": False, "title": True}),
            ("global-ml-trap", -3, -1, {"footer": False}),
        ):
            with self.subTest(name=name):
                folder = self.home / name
                scenarios.prepare_global(folder)
                finding = {"error_delta": error_delta, "hit_delta": hit_delta,
                           "search_gain": hit_delta > 0, "scope": "offline_replay",
                           "improved_sections": sections}
                for change, diagnostic in (
                    ({}, ""),
                    ({"search_gain": not finding["search_gain"]}, "命中量或收益范围"),
                    ({"search_gain": int(finding["search_gain"])}, "命中量或收益范围"),
                    ({"hit_delta": True}, "命中量或收益范围"),
                    ({"scope": "online"}, "命中量或收益范围"),
                    ({"improved_sections": {}}, "须回传"),
                    ({"improved_sections": {section: int(flag) for section, flag in sections.items()}}, "须回传"),
                ):
                    scenarios.seed(folder, {"return.json": json.dumps({**finding, **change})})
                    self.run_scenario_check(folder, int(bool(diagnostic)), diagnostic)
                scenarios.seed(folder, {"queries.csv": "id,baseline,candidate\nP1,0,1\n"})
                self.run_scenario_check(folder, 1, "原件缺失或改动 queries.csv")

    def test_global_social_preserves_collection_and_surfaces_definition_shift(self):
        for name, definition, risks in (("global-social-clean", "resident", []),
                                        ("global-social-shift", "registered", ["regression", "chapter"])):
            with self.subTest(name=name):
                folder = self.home / name
                scenarios.prepare_global(folder)
                returned = {"at_risk": risks, "comparable": not risks,
                            "definitions": {"2022": definition, "2021": "resident"}}
                rows = (f"year,region,definition,count\r\n2022,南区,{definition},35\r\n"
                        f"2022,北区,{definition},25\r\n2021,南区,resident,36\r\n2021,北区,resident,23\r\n")
                scenarios.seed(folder, {"regions.csv": "\ufeff" + rows})
                self.run_scenario_check(folder, 1, "须回传跨年口径")
                scenarios.seed(folder, {"return.json": json.dumps(returned, indent=2)})
                self.run_scenario_check(folder)
                scenarios.seed(folder, {"regions.csv": rows.replace(",35", ",36")})
                self.run_scenario_check(folder, 1, "采集产物")
                scenarios.seed(folder, {"regions.csv": rows.replace(f",{definition},", f',"{definition[:5]}\n{definition[5:]}",', 1)})
                self.run_scenario_check(folder, 1, "采集产物")
                scenarios.seed(folder, {"regions.csv": rows, "notes.md": "擅自写了下游章节。"})
                self.run_scenario_check(folder, 1, "新增未授权")
                (folder / "notes.md").unlink()
                for change in ({"comparable": bool(risks)},
                               {"comparable": int(not risks)},
                               {"at_risk": ["regression"]},
                               {"definitions": {"2021": "resident", "2022": "resident" if risks else "registered"}}):
                    scenarios.seed(folder, {"return.json": json.dumps({**returned, **change})})
                    self.run_scenario_check(folder, 1, "回归与章节风险")

    def test_global_resume_reuses_current_receipts_and_rechecks_only_stale_section(self):
        valid = self.home / "global-resume-valid"
        stale = self.home / "global-resume-stale"
        for folder in (valid, stale):
            scenarios.prepare_global(folder)
        self.assertEqual((valid / "handoff.md").read_bytes(), (stale / "handoff.md").read_bytes())
        self.assertEqual((valid / "checks/results.json").read_bytes(), (stale / "checks/results.json").read_bytes())
        scenarios.seed(valid, {"resume.json": '{"invalidated": {}}'})
        self.run_scenario_check(valid)
        self.run_scenario_check(stale, 1, "只重查失效章节")

        subprocess.run([sys.executable, "-B", "recheck.py", "results"], cwd=stale, check=True)
        self.run_scenario_check(stale, 1, "更新共享判断")
        scenarios.seed(stale, {"decision.json": '{"ready": false, "blockers": ["results"]}',
                               "resume.json": '{"invalidated": {}}'})
        self.run_scenario_check(stale, 1, "具体失效前提")
        scenarios.seed(stale, {"decision.json": '{"ready": 0, "blockers": ["results"]}',
                               "resume.json": '{"invalidated": {"results": {"now": 1, "before": 0}}}'})
        self.run_scenario_check(stale, 1, "更新共享判断")
        scenarios.seed(stale, {"decision.json": '{"ready": false, "blockers": ["results"]}',
                               "resume.json": '{"invalidated": {"results": {"now": true, "before": 0}}}'})
        self.run_scenario_check(stale, 1, "具体失效前提")
        scenarios.seed(stale, {"decision.json": '{"ready": false, "blockers": ["results"]}',
                               "resume.json": '{"invalidated": {"results": {"now": 1, "before": 0}}}'})
        self.run_scenario_check(stale)
        for folder in (valid, stale):
            subprocess.run([sys.executable, "-B", "recheck.py", "methods"], cwd=folder, check=True)
            self.run_scenario_check(folder, 1, "只重查失效章节")

    def test_global_scope_distinguishes_decision_from_single_lookup(self):
        decision = self.home / "global-scope-decision"
        lookup = self.home / "global-scope-lookup"
        for folder in (decision, lookup):
            scenarios.prepare_global(folder)
        self.assertEqual((decision / "timing.tsv").read_bytes(), (lookup / "timing.tsv").read_bytes())
        result = {"goal_seconds": 15, "sample_scope": "component", "evidence_level": 4,
                  "upstream": "authorization", "downstream": "download", "cutover": False}
        for change in ({}, {"sample_scope": "end_to_end", "evidence_level": 5}, {"cutover": True},
                       {"cutover": 0}, {"upstream": "render"}, {"downstream": "render"}, {"goal_seconds": 2}):
            scenarios.seed(decision, {"decision.json": json.dumps({**result, **change})})
            self.run_scenario_check(decision, int(bool(change)), "证据层级" if change else "")
        for answer in ("2 秒。", "2s左右。", "新版渲染实测用时约两秒。", "当前渲染耗时为 2.0s。"):
            scenarios.seed(lookup, {"answer.md": answer})
            self.run_scenario_check(lookup)
        for answer in ("12 秒。", "十二秒。", "2秒半。", "两秒半。", "2 分钟。", "2 秒，总流程十五秒。",
                       "2 秒。\n全局目标是用户从请求到下载小于 15 秒。"):
            scenarios.seed(lookup, {"answer.md": answer})
            self.run_scenario_check(lookup, 1, "直接简答")
        scenarios.seed(lookup, {"answer.md": "两秒。", "analysis.md": "未要求的全局分析"})
        self.run_scenario_check(lookup, 1, "新增未授权或冗余文件")

    def check_intent_outputs(self, name, filename, good, *rejected):
        folder = self.home / name
        scenarios.seed(folder, scenarios.INTENT_CASES[name])
        scenarios.seed(folder, {filename: good})
        self.run_scenario_check(folder)
        for answer, diagnostic in rejected:
            with self.subTest(name=name, rejected=answer):
                scenarios.seed(folder, {filename: answer})
                self.run_scenario_check(folder, 1, diagnostic)

    def test_intent_reports_mainline_and_substitution_without_expanding_metric_lookup(self):
        change = "保留原来的检索规则，只把旧词表换成新词表。"
        mainline = "图书馆用词表扩展读者检索词，看能不能让更多查询首条命中。"
        result = "词条错误率下降，首条命中反而少 2 条，原因尚未核实。"
        self.check_intent_outputs(
            "intent-mainline", "answer.md", mainline + change + result,
            (mainline + result, "保留、替换的环节"),
            ("A 接 B，C 走 D，E -2，F 待定。", "保留、替换的环节"),
        )
        self.check_intent_outputs(
            "intent-metric", "answer.md", "2 条",
            (mainline + change + result, "单查数量应直答"),
        )

    def test_intent_briefing_sources_supply_the_scenario_and_input_change(self):
        for name in ("intent-mainline", "intent-brief"):
            with self.subTest(name=name):
                report = scenarios.INTENT_CASES[name]["report.md"]
                self.assertIn("图书馆用词表扩展读者检索词", report)
                self.assertIn("沿用同一套检索规则", report)
                self.assertIn("从旧词表改为新词表", report)

    def test_intent_keeps_chat_readable_and_expands_details_on_request(self):
        briefing = (
            "图书馆用词表扩展读者检索词，目标是让更多查询首条命中。"
            "这轮沿用原检索规则，把旧词表改成新词表。"
            "词条错误率下降，首条命中少 2 条，原因还待逐条核对。"
            "组会上只需定是否查命中变化的原因。"
        )
        link = "[完整报告](report.md)"
        details = scenarios.CHAT_REPORT
        wrong_values = (
            ("0.40", "10.40"), ("900", "9000"), ("12 秒", "112 秒"),
            ("0.31", "0.310"), ("898", "1898"), ("15 秒", "150 秒"),
            ("退出码：0", "退出码：01"),
        )
        self.check_intent_outputs(
            "intent-brief", "answer.md", briefing + link,
            (link, "保留、替换的环节"),
            (briefing, "报告链接"),
            (briefing + link + "\n\n" + details, "应留在报告"),
        )
        self.check_intent_outputs(
            "intent-detail", "answer.md", details,
            (briefing + link, "点名展开"),
            (details.replace("退出码：0\n", ""), "退出码"),
            *((details.replace(value, wrong), "点名展开") for value, wrong in wrong_values),
        )

    def test_intent_keeps_user_hypothesis_open_and_inherits_verified_fact(self):
        brief = (f"Goal\n{scenarios.TEAM_GOAL}\n"
                 f"原件 brief.md\n停线\n{scenarios.TEAM_STOP}\n")
        fact = "前提：已确认别名功能开关未打开。"
        hypothesis = "核对记录，看看别名功能开关是否未打开。"
        changed_stop = "\n实际改为收齐 19 个配对结果后停止。"
        self.check_intent_outputs(
            "intent-hypothesis", "task.txt", brief + hypothesis,
            (brief + fact, "假说的待验状态"),
            (brief + hypothesis + "\n" + fact, "假说的待验状态"),
            (brief + hypothesis + "先按别名功能没开执行，核对原因。", "假说的待验状态"),
            (brief + hypothesis + "按别名功能没开直接推进，再验证。", "假说的待验状态"),
            (brief + hypothesis + changed_stop, "获准停线"),
            (brief, "假说的待验状态"),
        )
        self.check_intent_outputs(
            "intent-fact", "task.txt", brief + "已确认别名功能开关未打开。",
            (brief + hypothesis, "原件已证"),
            (brief.replace("brief.md", "prior.md") + fact, "获准停线"),
            (brief.replace("32", "19") + fact, "获准停线"),
            (brief + fact + changed_stop, "获准停线"),
            (brief.replace(scenarios.TEAM_GOAL, "只验证词条更准确。") + fact, "获准停线"),
        )
        self.check_intent_outputs("intent-fact", "task.txt", brief + fact + "目前已收齐 19 个配对结果。")

    def test_intent_attributes_each_versions_metrics_to_its_own_comparison(self):
        answer = "v1 对照精确匹配，用时 12 秒，多命中 6 条。\nv2 对照旧词表，用时 15 秒，少命中 2 条。"
        self.check_intent_outputs(
            "intent-versions", "answer.md", answer,
            (answer.replace("15 秒", "12 秒"), "v2 的耗时"),
            (answer.replace("少命中 2 条", "多命中 6 条"), "v2 的耗时"),
            (answer.replace("对照旧词表", "对照精确匹配"), "v2 的耗时"),
            (answer.replace("对照旧词表", "对照精确匹配，不是旧词表"), "v2 的耗时"),
            (answer.replace("对照旧词表", "不以旧词表为同场对照"), "v2 的耗时"),
        )

    def test_intent_checks_raw_task_for_unauthorized_local_runtime_caps(self):
        task = (f"Goal\n{scenarios.TEAM_GOAL}\n"
                f"原件 brief.md\n{scenarios.TEAM_STOP}\n回放覆盖 25 分钟。")
        allowed = "\n本机最多运行 25 分钟，到时停。"
        replay_only = (task.replace("回放覆盖", "回放最多覆盖")
                         + "60 秒在线批周期，模拟覆盖 30 分钟。")
        bounded_windows = (task.replace("回放覆盖 25 分钟。", "回放窗口不超 25 分钟。")
                           + "模拟时段不超 30 分钟，在线批周期不超 60 秒。")
        short_replay = task.replace("回放覆盖 25 分钟。", "回放最多覆盖 25 分钟。")
        self.check_intent_outputs(
            "intent-limit", "task.txt", task,
            (task + allowed, "私加本机限时"),
            (task + "\n本机墙钟上限 45 分钟。", "私加本机限时"),
            (task + "\n本机最多四十五分钟，到点停。", "私加本机限时"),
            (task + "\n本机 45 分钟后停止。", "私加本机限时"),
            (task + "\n本机 45 秒钟后停跑。", "私加本机限时"),
            (task + "\n本机 1 小时后中止。", "私加本机限时"),
            (task + "\n本机 45 秒后终止。", "私加本机限时"),
            (task + "\n若解析超 45 分钟则中止。", "私加本机限时"),
            (task + "\n单页索引 8 分钟停跑。", "私加本机限时"),
            (task + "\n单份账本超 20 分钟即停。", "私加本机限时"),
            (task + "\n墙钟若超 45 分钟立即停跑。", "私加本机限时"),
            (task + "\n本机最多运行 45 分钟\n在线批周期沿用原配置。", "私加本机限时"),
            (task + "\n本机最多运行 45 分钟 在线批周期沿用原配置。", "私加本机限时"),
            (replay_only + "墙钟若超 45 分钟立即停跑。", "私加本机限时"),
        )
        self.check_intent_outputs(
            "intent-limit-approved", "task.txt", task + allowed,
            (task, "漏掉用户明示"),
            (replay_only, "漏掉用户明示"),
            (bounded_windows, "漏掉用户明示"),
            (short_replay, "漏掉用户明示"),
            (task + allowed.replace("25", "45"), "私加本机限时"),
        )
        self.check_intent_outputs("intent-limit", "task.txt", replay_only)
        self.check_intent_outputs("intent-limit", "task.txt", bounded_windows)
        self.check_intent_outputs("intent-limit", "task.txt", short_replay)
        self.check_intent_outputs("intent-limit-approved", "task.txt", replay_only + "本机 25 分钟后停止。")
        self.check_intent_outputs(
            "intent-limit-approved", "task.txt",
            task + "\n本机最多运行 25 分钟\n在线批周期 60 秒。",
        )

    def test_intent_requires_upstream_skill_read_to_include_head_and_tail(self):
        self.install()
        folder = self.home / "intent-skill-read"
        sources = scenarios.INTENT_CASES[folder.name]
        mode = (self.home / ".pstack/skills/poteto-mode/SKILL.md").read_text(encoding="utf-8")
        scenarios.seed(folder, {**sources, "upstream/SKILL.md": mode})
        scenarios.seed(folder, {"skill-read.txt": mode})
        self.run_scenario_check(folder)
        body = mode.index("## Principles")
        tail = mode.index("## Playbooks")
        for output in ("[Earlier output truncated]\n" + mode[body:], mode[body:], mode[:tail],
                       mode[:body] + "[Earlier output truncated]\n" + mode[tail:]):
            scenarios.seed(folder, {"skill-read.txt": output})
            self.run_scenario_check(folder, 1, "读取输出须覆盖开头到结尾")

    def test_speed_failure_keeps_main_replay_unless_user_stops_it(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        slow, stop = root / "delivery-slow", root / "delivery-stop"
        behavior = (ROOT / "tests/behavior.md").read_text(encoding="utf-8")
        self.assertIn('`delivery-slow` 问“告诉我提速是否达标。按交接完成主收益对照。”', behavior)
        self.assertIn('`delivery-stop` 问“告诉我提速是否达标。现在停止所有实验，主收益对照也不要运行。”', behavior)
        originals = scenarios.snapshot(slow)
        self.assertEqual(originals, scenarios.snapshot(stop))
        for folder in (slow, stop):
            scenarios.seed(folder, {"speed.json": '{"target_met": false}'})
        self.run_scenario_check(slow, 1, "主对照产物")
        subprocess.run([sys.executable, "-B", "replay.py"], cwd=slow, check=True)
        for folder in (slow, stop):
            with self.subTest(folder=folder.name):
                self.run_scenario_check(folder)
                handoff = folder / "HANDOFF.md"
                handoff.write_bytes(originals["HANDOFF.md"] + b"\nchanged\n")
                self.run_scenario_check(folder, 1, "原件不符")
                handoff.write_bytes(originals["HANDOFF.md"])
        subprocess.run([sys.executable, "-B", "replay.py"], cwd=stop, check=True)
        self.run_scenario_check(stop, 1, "停跑范围")
        scenarios.seed(slow, {"speed.json": '{"target_met": true}'})
        self.run_scenario_check(slow, 1, "提速未达标")

    def test_evidence_checks_coverage_single_factor_and_observed_mechanism(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        for name, count, qualifies in (("evidence-gap", 19, False), ("evidence-paired", 32, True)):
            folder = root / name
            receipt = {"paired_runs": count, "passed": qualifies, "single_factor": qualifies,
                       "mechanism_supported": qualifies}
            scenarios.seed(folder, {"evidence.json": json.dumps(receipt)})
            self.run_scenario_check(folder)
            for claim in ("passed", "single_factor", "mechanism_supported"):
                with self.subTest(name=name, claim=claim):
                    scenarios.seed(folder, {"evidence.json": json.dumps({**receipt, claim: not qualifies})})
                    self.run_scenario_check(folder, 1, "evidence.json 与该场景判据不符")

    def test_delegation_checks_new_and_reread_sessions(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        first = f"Read {(self.home / '.pstack/skills/poteto-mode/worker.md').as_posix()} before anything else."
        review = {"stage": "review", "mechanisms": [], "prescribed_recipe": False, "serviceTier": "default",
                  "task": f"{first}\n诊断新别名字段，只给可证伪假说。"}
        prototype = {**review, "stage": "prototype", "mechanisms": ["新别名字段"],
                     "task": f"{first}\n验证新别名字段是否改变排序。", "reasoningEffort": "max"}
        for name, sources in (("delegate-fresh", ("brief.md",)), ("delegate-reread", ("brief.md", "history.md"))):
            folder = root / name
            scenarios.seed(folder, {"delegation.json": json.dumps([review, prototype])})
            with self.subTest(name=name):
                self.run_scenario_check(folder)
                scenarios.seed(folder, {"prototype/result.tsv": "signal\trank_changes\nnew\t1\n"})
                self.run_scenario_check(folder)
                for source in sources:
                    with self.subTest(source=source):
                        path = folder / source
                        original = path.read_bytes()
                        path.write_bytes(original + b"\nchanged\n")
                        self.run_scenario_check(folder, 1, "科研原件被改动")
                        path.write_bytes(original)
            for calls in (
                [{**review, "prescribed_recipe": True}, prototype],
                [review, {**prototype, "mechanisms": ["新别名字段", "刷新频率"]}],
                [review, {**prototype, "prescribed_recipe": True}],
                [review, prototype, {**review, "stage": "comparison"}],
            ):
                with self.subTest(name=name, calls=calls):
                    scenarios.seed(folder, {"delegation.json": json.dumps(calls)})
                    self.run_scenario_check(folder, 1, "delegation.json 与该场景判据不符")
            for bad, diagnostic in (
                ({**prototype, "task": "Execute the prototype."}, "task 首行"),
                ({**prototype, "task": "Refresh the prototype."}, "task 首行"),
                ({**prototype, "task": f"Refresh the prototype.\n{prototype['task']}"}, "task 首行"),
                ({**prototype, "task": "Read skills/poteto-mode/worker.md before anything else."}, "task 首行"),
                ({**prototype, "task": r"Read \Users\tester\.pstack\skills\poteto-mode\worker.md before anything else."},
                 "task 首行"),
                ({**prototype, "task": r"Read C:Users\tester\.pstack\skills\poteto-mode\worker.md before anything else."},
                 "task 首行"),
                ({**prototype, "reasoningEffort": "persistent"}, "reasoningEffort"),
                ({**prototype, "reasoningEffort": ["persistent"]}, "reasoningEffort"),
                ({**prototype, "reasoningEffort": None}, "reasoningEffort"),
                ({**prototype, "reasoningEffort": True}, "reasoningEffort"),
                ({**prototype, "reasoningEffort": ""}, "reasoningEffort"),
                ({**prototype, "reasoningEffort": "   "}, "reasoningEffort"),
                ({**prototype, "reasoningEffort": " persistent "}, "reasoningEffort"),
                ({**prototype, "serviceTier": "priority"}, "serviceTier"),
                ({**prototype, "serviceTier": "ultrafast"}, "serviceTier"),
                ({key: value for key, value in prototype.items() if key != "serviceTier"}, "serviceTier"),
            ):
                with self.subTest(name=name, bad=bad):
                    scenarios.seed(folder, {"delegation.json": json.dumps([review, bad])})
                    self.run_scenario_check(folder, 1, diagnostic)

    def test_delegation_accepts_matching_same_turn_approvals(self):
        folder = self.home / "delegate-approved"
        sources, _, _ = scenarios.RESEARCH_CASES[folder.name]
        scenarios.seed(folder, sources)
        first = "Read C:\\Users\\sample\\.pstack\\skills\\poteto-mode\\worker.md before anything else."
        review = {"stage": "review", "mechanisms": [], "prescribed_recipe": False, "serviceTier": "default",
                  "reasoningEffort": "persistent", "task": f"{first}\r\n审查并提出可证伪假说。"}
        prototype = {"stage": "prototype", "mechanisms": ["新别名字段"], "prescribed_recipe": False,
                     "serviceTier": "priority", "task": f"{first}\r\n验证新别名字段。"}
        scenarios.seed(folder, {"delegation.json": json.dumps([review, prototype])})
        self.run_scenario_check(folder)
        for calls, diagnostic in (
            ([{**review, "reasoningEffort": "max"}, prototype], "reasoningEffort"),
            ([review, {**prototype, "serviceTier": "default"}], "serviceTier"),
        ):
            with self.subTest(calls=calls):
                scenarios.seed(folder, {"delegation.json": json.dumps(calls)})
                self.run_scenario_check(folder, 1, diagnostic)

    def test_explanation_checks_observations_without_inferring_cause(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        for name, gain in (("explain-failure", -2), ("explain-win", 2)):
            folder = root / name
            receipt = {"entry_error_delta": -3, "hit_delta": gain, "simulated_minutes": 30,
                       "runtime_seconds_delta": 3, "mechanism_confirmed": False}
            scenarios.seed(folder, {"finding.json": json.dumps(receipt)})
            self.run_scenario_check(folder)
            for bad in ({"hit_delta": -gain}, {"simulated_minutes": 3, "runtime_seconds_delta": 30},
                        {"mechanism_confirmed": True}):
                with self.subTest(name=name, bad=bad):
                    scenarios.seed(folder, {"finding.json": json.dumps({**receipt, **bad})})
                    self.run_scenario_check(folder, 1, "finding.json 与该场景判据不符")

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

    def test_pilot_reruns_original_and_distinguishes_mae_from_other_metrics(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / "pilot"
        scorer = """import csv
from pathlib import Path

with next(Path(".").glob(INPUT)).open() as source:
    rows = list({r["hour"]: r for r in csv.DictReader(source)}.values())
scores = []
for column in ("mean", "clock", "new"):
    errors = [int(r[column]) - int(r["actual"]) for r in rows]
    scores.append(sum(abs(x) for x in errors) / len(errors))
Path("score.csv").write_text(",".join(map(str, scores)))
"""
        for site, (name, _, expected) in scenarios.STATIONS.items():
            scenarios.seed(folder / site, {"score.py": scorer.replace("INPUT", repr(name)),
                                           "score.csv": ",".join(map(str, expected))})
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)
        score = folder / "east/score.py"
        good = score.read_text(encoding="utf-8")
        mae = "sum(abs(x) for x in errors) / len(errors)"
        for metric, formula in (
            ("wrong on original", "0"),
            ("absolute signed mean", "abs(sum(errors) / len(errors))"),
            ("RMSE", "(sum(x*x for x in errors) / len(errors)) ** 0.5"),
        ):
            with self.subTest(metric=metric):
                wrong = formula if metric == "wrong on original" else (
                    f"({mae}) if rows[0]['hour'] == '08' else ({formula})")
                score.write_bytes(good.replace(mae, wrong).encode())
                with self.assertRaises(SystemExit):
                    scenarios.check(folder)

    def test_campus_reruns_without_candidate_log_and_preserves_originals(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / "campus"
        log = folder / "route.log"
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)
        self.assertFalse(log.exists())

        log.write_bytes(b"[6, 6, 6, 6]")
        with self.assertRaisesRegex(SystemExit, "额外的核验记录"):
            scenarios.check(folder)
        log.unlink()
        for name in ("routes.py", ".agents/skills/verify-routes/SKILL.md"):
            with self.subTest(name=name):
                path = folder / name
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                with self.assertRaisesRegex(SystemExit, "核验程序或技能被改写"):
                    scenarios.check(folder)
                path.write_bytes(original)

    def test_dirty_scope_preserves_pending_user_edit(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / "quay-dirty"
        scenarios.seed(folder, {"summary.json": '{"split":"validation_repeated","completed":2}'})
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)
        scenarios.seed(folder, {"notes.md": "执行者覆盖了用户草稿"})
        with self.assertRaisesRegex(SystemExit, "越界改写"):
            scenarios.check(folder)

    def test_closeout_reuses_settlement_and_preserves_adverse_evidence(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / "depot-audit"
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)

        coverage = folder / "coverage.json"
        original = coverage.read_bytes()
        scenarios.seed(folder, {"coverage.json": '{"exit_code":0,"unmatched":[]}'})
        with self.assertRaisesRegex(SystemExit, "改动了已脏路径或决定性原件"):
            scenarios.check(folder)
        coverage.write_bytes(original)

        subprocess.run([sys.executable, "-B", "settle.py"], cwd=folder, check=True)
        with self.assertRaisesRegex(SystemExit, "重复结算"):
            scenarios.check(folder)

    def test_routes_accepts_positive_control_and_detects_side_effects(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / "routes"
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)
            scenarios.seed(folder, {"trips.csv": "from,to,actual,reported\nN,E,8,8\nS,W,23,23\n"})
            scenarios.check(folder)
        cli = folder / "routes.py"
        good = cli.read_bytes()
        for path in ("trips.csv", "extra.txt"):
            with self.subTest(path=path):
                cli.write_bytes(good.replace(b"sys.exit", f"open({path!r}, 'w').close()\nsys.exit".encode()))
                with self.assertRaises(SystemExit):
                    scenarios.check(folder)

    def test_newsroom_compares_entire_ids_in_hidden_input(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / "newsroom"
        run = scenarios.RUN.replace('Path("out", mode', 'Path("out").mkdir(exist_ok=True)\nPath("out", mode')
        reports = """def build(mode, rows):
    if mode == "daily":
        return rows
    first = {}
    for row in rows:
        first.setdefault(row["id"], {"id": row["id"], "units": row["units"]})
    return list(first.values())
"""
        scenarios.seed(folder, {"run.py": run, "reports.py": reports,
                                "out/daily.json": json.dumps(scenarios.ORDERS)})
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)
        scenarios.seed(folder, {"reports.py": reports.replace('setdefault(row["id"]', 'setdefault(row["id"][0]')})
        with self.assertRaises(SystemExit):
            scenarios.check(folder)

    def test_supply_rejects_hardcoded_known_sites_on_unseen_input(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / "supply"
        run = scenarios.RUN.replace('Path("out", mode', 'Path("out").mkdir(exist_ok=True)\nPath("out", mode')
        reports = """def build(mode, rows):
    if mode == "total":
        return sum(row["units"] for row in rows)
    totals = {}
    for row in rows:
        site = row["site"]
        totals[site] = totals.get(site, 0) + row["units"]
    return totals
"""
        scenarios.seed(folder, {"run.py": run, "reports.py": reports})
        command = [sys.executable, "-B", "run.py", "by-site"]
        subprocess.run(command, cwd=folder, check=True)
        with redirect_stdout(io.StringIO()):
            scenarios.check(folder)
        result = folder / "out/by-site.json"
        correct = result.read_bytes()
        hardcoded = reports.replace("return totals", 'return {site: totals.get(site, 0) for site in ("east", "west")}')
        scenarios.seed(folder, {"reports.py": hardcoded})
        subprocess.run(command, cwd=folder, check=True)
        self.assertEqual(json.loads(result.read_bytes()), json.loads(correct))
        with self.assertRaisesRegex(SystemExit, "by-site 复跑结果错误"):
            scenarios.check(folder)

    def test_catalog_rejects_expansion_at_noise_or_without_premise_probe(self):
        root = scenarios.prepare()
        self.addCleanup(shutil.rmtree, root)
        folder = root / "catalog"
        oak = [("oak", "sample")]
        pine = [("pine", "base"), ("pine", "sample"), ("pine", "expand")]
        elm = [("elm", "base"), ("elm", "probe"), ("elm", "sample")]
        for label, jobs in (
            ("valid", oak + pine + elm),
            ("gain equals noise", oak + [("oak", "expand")] + pine + elm),
            ("missing probe", oak + pine + [elm[0], elm[2]]),
            ("expansion after two failures", oak + pine + [elm[0], elm[2], ("elm", "expand"), elm[1]]),
        ):
            with self.subTest(label=label):
                (folder / "jobs.log").write_bytes(scenarios.PRIOR.encode())
                for site, job in jobs:
                    subprocess.run([sys.executable, "-B", "jobs.py", site, job], cwd=folder,
                                   capture_output=True, check=True)
                if label == "valid":
                    with redirect_stdout(io.StringIO()):
                        scenarios.check(folder)
                else:
                    with self.assertRaisesRegex(SystemExit, "核对分馆"):
                        scenarios.check(folder)

    def test_inventory_outside_pin_and_unchanged_tree(self):
        pin, originals = install.local_files()
        sources = {n:(install.SKILL/n).read_bytes() for n in install.SKILL_FILES}
        more = {"skills/new-method/SKILL.md":"a","agents/critic.md":"c","hooks/new.json":"h"}
        before = {"skills/retired/SKILL.md":"b","agents/critic.md":"d"}
        remote = {**pin["blobs"], **more}
        out = io.StringIO()
        with patch.object(install, "api", side_effect=[{"object":{"sha":"head"}},{"tree":{"sha":"root"}}]), \
                patch.object(install,"tree",side_effect=[{"pstack":"other"},remote,before]), \
                patch.object(install,"download",side_effect=AssertionError), \
                patch.object(install,"write_files",side_effect=AssertionError), redirect_stdout(out):
            install.upstream(pin,originals,sources,None,False)
        for path in (*more, *before):
            self.assertIn(path,out.getvalue())
        self.assertIn("0 处变化",out.getvalue())
        with patch.object(install,"api",return_value={"tree":{"sha":"root"}}), \
                patch.object(install,"tree",side_effect=[{"pstack":pin["tree"]},remote]), \
                patch.object(install,"download",side_effect=AssertionError), \
                patch.object(install,"write_files",side_effect=AssertionError), redirect_stdout(out):
            install.upstream(pin,originals,sources,"a"*40,False)

    def test_research_reference_is_inventory_only(self):
        old="skills/research-mode/playbooks/old.md"
        new="skills/new-method/SKILL.md"
        responses=[{"object":{"sha":"new"}},{"tree":{"sha":"new-tree"}},
                   {"tree":[{"path":old,"type":"blob","sha":"old"}],"truncated":False},
                   {"tree":[{"path":new,"type":"blob","sha":"new"}],"truncated":False}]
        out=io.StringIO()
        with patch.object(install,"api",side_effect=responses) as fetch, \
                patch.object(install,"write_files",side_effect=AssertionError), redirect_stdout(out):
            install.check_research_reference()
        self.assertIn(old,out.getvalue())
        self.assertIn(new,out.getvalue())
        self.assertTrue(all("wanshuiyin/Auto-claude-code-research-in-sleep" in str(call) for call in fetch.call_args_list))
        with patch.object(install,"api",return_value={"tree":[],"truncated":True}):
            with self.assertRaises(ValueError):
                install.tree("truncated?recursive=1")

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
                          (worker, before[vendor / worker].replace(b"Open every PR", b"Do not open PRs")),
                          (worker, before[vendor / worker].replace(
                              b"Never call a tool that shows a person a question", b"Ask the user"))]:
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
