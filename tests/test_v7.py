"""Check the installed workflow and project-local behavior with synthetic data."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from install import configure_hooks
from skills.zstack.scripts import experiences as exp, guide, workflow

CASE = dict(summary="迁移旧格式", evidence="两种格式", decision="先对照读取", limit="只读", source="fixture")


class LocalWorkflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.data, self.project, self.other = root / "data", root / "project", root / "other"
        for project in (self.project, self.other):
            (project / ".git").mkdir(parents=True)
        exp.write(self.data / "local.json", {"projects": {"demo": self.project.as_posix()}})

    def test_installed_playbook_survives_handoff(self):
        home = self.data / "Codex home"
        skill = home / "skills/zstack"
        env = dict(os.environ, CODEX_HOME=str(home), CODEX_SESSION_ID="one")

        def run(script, *args, payload=None):
            output = subprocess.check_output(
                [sys.executable, "-B", str(script), *args], cwd=self.project, env=env, stderr=subprocess.STDOUT,
                input=json.dumps(payload).encode() if payload else b"")
            return output.decode("utf-8")

        run(Path(__file__).resolve().parents[1] / "install.py", "--offline")
        entry = (skill / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`refactoring`", entry)
        self.assertIn("`blast-radius` · Find what a change", entry)
        self.assertIn("`recall` · Reconstruct", entry)
        self.assertNotIn("claude-opus-", entry)
        guide_path = skill / "scripts/guide.py"
        run(guide_path, "--offline", "investigation")
        self.assertFalse((home / "zstack/tasks").exists())
        opened = run(guide_path, "--offline", "--project", str(self.other), "--task", "refactoring",
                     payload=dict(goal="迁移入口", done="输出等价", boundary="样本"))
        run(guide_path, "--offline", "--task", payload=dict(step="对照旧输出"))
        for output in (opened, run(guide_path, "--offline")):
            self.assertIn("equivalence check", output)
            self.assertNotIn("Rebase into", output)
        event = dict(hook_event_name="SubagentStart", session_id="one", cwd=str(self.project))
        hook = json.loads(run(skill / "scripts/workflow.py", payload=event))
        brief = hook["hookSpecificOutput"]["additionalContext"]
        self.assertIn("对照旧输出", brief)
        self.assertIn(self.other.as_posix(), brief)
        self.assertIn("Add no check", brief)
        self.assertNotIn("Open every PR", brief)
        # A local performance win without pending tasks still cannot close the original contract.
        run(guide_path, "--offline", "--task", payload=dict(result="导入提速", source="timings.csv"))
        with self.assertRaises(subprocess.CalledProcessError) as err:
            run(guide_path, "--finish", "导入提速", "--evidence", "timings.csv")
        self.assertIn("待验收 · 输出等价", err.exception.output.decode())
        run(guide_path, "--offline", "--task", payload={"proof": {"输出等价": "diff.txt 两份输出一致"}})
        run(guide_path, "--finish", "迁移完成")
        env["CODEX_SESSION_ID"] = "next"
        self.assertNotIn("diff.txt", run(guide_path, "--find", "输出等价", "recall"))
        recalled = run(guide_path, "--project", str(self.other), "--find", "迁移入口", "recall")
        self.assertIn("diff.txt", recalled)
        self.assertIn("迁移完成", recalled)

    def test_upgrade_and_project_feedback(self):
        exp.write(self.data / "experiences/E01.json", dict(CASE, id="E01", scope="*"))
        exp.write(self.data / "outbox/X01.json", dict(CASE, id="X01", scope="demo"))
        exp.write(self.data / "local-cases.json", [dict(CASE, id="E01", summary="旧版差异", scope="demo")])
        local, rev = exp.save(self.data, self.project / "src", dict(CASE, summary="新格式"))
        exp.effect(self.data, self.project, "E01", dict(action="对照", result="漏项", source="test", verdict="失效"))
        with patch.object(guide, "DATA", self.data):
            report = guide.read_guides([], self.project)
            self.assertTrue(all(t in report for t in ("旧版差异", "X01", local, "本项目有反例")))
            self.assertNotIn("旧版差异", guide.read_guides([], self.project, "新格式"))
            self.assertIn("漏项", guide.read_guides(["E01"], self.project))
            self.assertNotIn("漏项", guide.read_guides(["E01"], self.other))
            self.assertEqual([c["id"] for c in exp.visible(self.data, self.other)], ["E01"])
            exp.save(self.data, self.project, dict(CASE, archived="已解决"), [rev])
            self.assertNotIn(local, guide.read_guides([], self.project, show_all=True))
            self.assertIn("已解决", guide.read_guides([local], self.project))

    def test_upgrade_removes_only_our_tool_hook(self):
        path = self.data / "hooks.json"
        skill = self.data / "skills/zstack"
        other = {"type": "command", "command": "echo keep"}
        old = {"type": "command", "command": "python workflow.py --zstack-v7"}
        exp.write(path, {"hooks": {"PostToolUse": [{"matcher": "^Bash$", "hooks": [old, other]}]}})
        path.write_bytes(configure_hooks(self.data, skill, True)[path])
        hooks = json.loads(path.read_bytes())["hooks"]
        self.assertEqual(hooks.pop("PostToolUse"), [{"matcher": "^Bash$", "hooks": [other]}])
        self.assertEqual(set(hooks), {"SessionStart", "UserPromptSubmit", "SubagentStart", "SubagentStop", "Stop"})
        self.assertFalse(configure_hooks(self.data, skill, True))

    def test_handoff_and_recovery(self):
        def event(name, **fields):
            payload = dict(hook_event_name=name, session_id="one", cwd=str(self.project))
            return workflow.handle({**payload, **fields}, self.data)

        path = workflow.task_path(self.data, self.project, "one")
        self.assertFalse(event("UserPromptSubmit"))
        task = dict(goal="交付转换器", boundary="仅样本", done="可读取")
        workflow.checkpoint(path, dict(task, correction="沿用旧字段", step="定位失败", return_when="可复现"))
        self.assertFalse(event("UserPromptSubmit", session_id="two"))
        self.assertFalse(event("UserPromptSubmit", cwd=str(self.other)))
        self.assertIn("仅样本", event("SubagentStart"))
        event("SubagentStop", last_assistant_message="经验候选 sensitive")
        workflow.checkpoint(path, {"step": "排查原因"})
        self.assertIn("可复现", event("UserPromptSubmit"))
        workflow.checkpoint(path, {"step": "交付", "return_when": None, "result": "读取成功", "impact": "可以迁移"})
        self.assertFalse(event("Stop"))
        context = event("SessionStart")
        self.assertTrue(all(x in context for x in ("上轮未决", "沿用旧字段", "经验候选", "读取成功", "可以迁移")))
        self.assertNotIn("可复现", context)
        self.assertNotIn("sensitive", path.read_text(encoding="utf-8"))

    def test_local_recall_uses_context_without_recording_the_prompt(self):
        path = workflow.task_path(self.data, self.project, "one")
        workflow.checkpoint(path, dict(goal="更新", boundary="样本", done="成功"))
        exp.save(self.data, self.project, dict(CASE, summary="汇报实际变化", cues="唤醒后听不懂代号"))
        exp.save(self.data, self.project, dict(CASE, summary="估计信息增量"))
        event = dict(hook_event_name="UserPromptSubmit", session_id="one", cwd=str(self.project))
        self.assertFalse(workflow.handle(dict(event, session_id="new", prompt="电脑唤醒后鼠标失灵"), self.data))
        before = workflow.read(path)
        before.pop("armed", None)  # New user input disarms a prior continuation.
        hint = workflow.handle(dict(event, prompt="我听不懂，背景信息也没有"), self.data)
        self.assertIn("汇报实际变化", hint)
        self.assertNotIn("估计信息增量", hint)
        self.assertNotIn("汇报实际变化", workflow.handle(dict(event, prompt="没有更新吗"), self.data))
        self.assertEqual(workflow.read(path), before)

    def test_followup_recall_and_changed_subject(self):
        event = dict(hook_event_name="UserPromptSubmit", session_id="one", cwd=str(self.project))
        path = workflow.task_path(self.data, self.project, "one")
        exp.save(self.data, self.project, dict(CASE, summary="复核原始回执", cues="交接数量冲突",
                                               decision="查看独立项目的配置"))
        self.assertIn("复核原始回执", workflow.handle(dict(event, prompt="交接数量冲突怎么办"), self.data))
        self.assertFalse(path.exists())
        self.assertFalse(workflow.handle(dict(event, prompt="看看数量"), self.data))
        self.assertFalse(workflow.handle(dict(event, prompt="独立目录改日报，项目配置不要动"), self.data))
        workflow.checkpoint(path, dict(goal="核收", done="交接数量一致", boundary="模拟", result="有回执"))
        self.assertIn("复核原始回执", workflow.handle(dict(event, prompt="接着做"), self.data))
        exp.save(self.data, self.project, dict(CASE, summary="核对计价公式"))
        self.assertIn("核对计价公式", workflow.handle(dict(event, prompt="先看计价公式"), self.data))

    def test_unfinished_main_work_and_conflicting_receipts(self):
        path = workflow.task_path(self.data, self.project, "one")
        scope = dict(goal="判断漏发是否下降", done="同批对照", boundary="模拟")
        note = workflow.checkpoint(path, dict(scope, return_when="能跑对照", result="耗时下降"))
        self.assertIn("能跑对照", " ".join(workflow.gaps(note)))
        note = workflow.checkpoint(path, dict(return_when=None, work=dict(
            required=["a", "b", "c"], done=["a", "b"], issues=["b"], active=["c"])))
        self.assertIn("已验收勿重做（1）· a", workflow.brief(note, worker=True))
        self.assertEqual(workflow.gaps(note), ["待验收 · 同批对照", "只核对冲突（1）· b", "在办勿重启（1）· c"])
        with self.assertRaises(ValueError):
            workflow.checkpoint(path, {"work": {"required": ["a"], "done": ["a"]}})
        with self.assertRaises(ValueError):
            workflow.checkpoint(path, {"done": "程序提速"})
        note = workflow.checkpoint(path, {"work": {"done": ["a", "b", "c"]}})
        self.assertEqual(workflow.gaps(note), ["待验收 · 同批对照"])
        self.assertFalse(workflow.gaps(workflow.checkpoint(path, {"proof": {"同批对照": "汇总表，漏发未下降"}})))

    def test_stop_only_for_a_current_actionable_gap(self):
        path = workflow.task_path(self.data, self.project, "one")
        event = dict(session_id="one", cwd=str(self.project), hook_event_name="Stop",
                     permission_mode="default", turn_id="t", stop_hook_active=False)
        task = dict(goal="核收", done=["实际回执", "同批对照"], boundary="样本", proof={"实际回执": "已签收"})
        workflow.checkpoint(path, task)
        self.assertTrue(workflow.handle(event, self.data))
        self.assertFalse(workflow.handle(event, self.data))
        workflow.checkpoint(path, {"work": {"required": ["b"], "active": ["b"]}})
        self.assertFalse(workflow.handle(event, self.data))
        task["work"] = {"done": ["b"]}
        for override in (dict(stop_hook_active=True), dict(permission_mode="plan")):
            workflow.checkpoint(path, task)
            self.assertFalse(workflow.handle({**event, **override}, self.data))
        workflow.checkpoint(path, task)
        workflow.handle(dict(event, hook_event_name="UserPromptSubmit", prompt="只问进度"), self.data)
        self.assertFalse(workflow.handle(event, self.data))
        workflow.checkpoint(path, dict(task, hold="等待用户"))
        self.assertFalse(workflow.handle(event, self.data))
        self.assertIn("等待用户", workflow.brief(workflow.read(path)))
