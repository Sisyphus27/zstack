"""Host-confirmed project phases use only a disposable ledger and T3 fixture."""
from copy import deepcopy
from datetime import timedelta
import unittest

import test_auto as fixture
from zstack import auto, monitor
from zstack.runtime import apply
from zstack.view import render


ENTRY = dict(kind="decision", text="核对样本覆盖", source="user:turn-1",
             impact="决定核对范围", next="检查索引",
             phase=dict(question="缺失样本来自哪个分组？", tension="区分数据缺失与索引遗漏"))


class PhaseTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture.AutoTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.call = self.fixture.call

    def record(self, **changes):
        entry = dict(ENTRY, **changes)
        if entry["phase"] is None:
            del entry["phase"]
        return self.call("record", entry=entry, expected_version=self.call("status")["cursor"])

    def expected(self, receipt, **changes):
        entry = dict(ENTRY, **changes)
        return dict(entry["phase"], text=entry["text"], source=entry["source"], seq=receipt["cursor"]["seq"])

    def assert_phase(self, expected):
        for op in ("status", "resume"):
            with self.subTest(op=op):
                status = self.call(op)
                self.assertEqual(status["working"]["phase"], expected)
                for field in ("question", "goal"):
                    self.assertEqual(status[field], fixture.PLAN[field])
                    self.assertEqual(status["working"][field], fixture.PLAN[field])

    def assert_no_phase(self):
        for op in ("status", "resume"):
            self.assertNotIn("phase", self.call(op).get("working", {}))

    def test_resume_surfaces_phase_without_observation_and_keeps_plan_and_history(self):
        before = self.call("resume")
        self.assertNotIn("working", before)
        receipt = self.record()
        self.assert_phase(self.expected(receipt))
        after = self.call("resume")
        self.assertNotIn("observation", after)
        self.assertFalse(after["working"]["plan_superseded"])
        for key in ("available", "eligible", "tasks", "evidence"):
            self.assertEqual(after[key], before[key])
        history = self.call("history", after=before["cursor"]["seq"])["events"]
        self.assertEqual([(event["kind"], event["detail"]) for event in history], [("memo", ENTRY)])
        summary = render(after)
        for value in (ENTRY["text"], *ENTRY["phase"].values()):
            self.assertIn(value, summary)
        self.assertNotIn("当前问题　" + fixture.PLAN["question"], summary)

    def test_side_work_discussion_and_handoff_keep_phase(self):
        receipt = self.record()
        self.record(phase=None, task="baseline", text="旁支决定")
        self.call("note", expected_version=self.call("status")["cursor"],
                  entry=dict(finding="临时讨论", next="核对旁支"))
        self.call("focus", topic="旁支问题")
        self.call("propose", parent="baseline", title="旁支提议", expected="样本数")
        self.call("handoff", to="other", reason="轮换主控")
        self.fixture.actor.update(controller="other", epoch=2)
        self.assert_phase(self.expected(receipt))
        self.assertNotIn("正在深入　旁支问题", render(self.call("resume")))

    def test_project_decision_exits_phase_and_allows_explicit_reentry(self):
        first = self.record()
        self.record(phase=None, text="退出该阶段")
        self.assert_no_phase()
        self.record(phase=None, task="baseline")
        self.assert_no_phase()
        second = self.record(source="user:turn-2")
        self.assertNotEqual(first["cursor"]["seq"], second["cursor"]["seq"])
        self.assert_phase(self.expected(second, source="user:turn-2"))

    def test_delegation_decision_does_not_replace_phase(self):
        db, binding = auto.prepare(self.fixture.root, "main", self.fixture.t3)
        monitor.tick(db, binding, ingest=False)
        at = monitor._stamp(monitor._now() + timedelta(seconds=1))
        self.fixture.turn(1, at)
        with self.fixture.conn as conn:
            conn.execute(f"INSERT INTO {fixture.P}threads VALUES ('worker','p',?,NULL,NULL)", (at,))
            conn.execute(f"INSERT INTO {fixture.P}subagents VALUES ('main','worker','running',?,?,NULL)",
                         (at, at))
        monitor.tick(db, binding, ingest=False)
        self.assert_no_phase()
        delegation, = self.call("resume")["delegation_events"]
        self.assertIsNone(delegation["task"])

        receipt = self.record()
        linked = dict(delegation=delegation["key"], delegation_version=delegation["version"])
        with self.assertRaisesRegex(ValueError, "stand-alone project decision"):
            self.record(**linked)
        self.record(phase=None, text="处置普通子代理", **linked)
        self.assert_phase(self.expected(receipt))

    def test_snapshot_amend_and_revision_each_expire_older_phase(self):
        self.record()
        self.call("update", expected_version=self.call("status")["cursor"],
                  task="baseline", source="new material", evidence={"rows": 2})
        self.assert_no_phase()
        self.assertEqual(self.call("status")["decisions"][0]["phase"], ENTRY["phase"])
        receipt = self.record()
        self.assert_phase(self.expected(receipt))

        plan = deepcopy(fixture.PLAN)
        plan["tasks"][0]["title"] += "（新版）"
        self.call("amend", expected_version=self.call("status")["cursor"], plan=plan, reason="刷新前提")
        self.assert_no_phase()
        receipt = self.record()
        self.assert_phase(self.expected(receipt))

        self.call("revise", plan=fixture.PLAN, reason="换版")
        self.fixture.actor["epoch"] += 1
        self.assert_no_phase()
        receipt = self.record()
        self.assert_phase(self.expected(receipt))

    def test_phase_does_not_replace_plan_superseded(self):
        db = self.fixture.base / "legacy.sqlite"
        actor = self.fixture.actor
        apply(db, "init", dict(actor, plan=fixture.PLAN))
        apply(db, "focus", dict(actor, topic="初版关注"))
        apply(db, "focus", dict(actor, topic="已更新关注"))
        cursor = apply(db, "status", actor)["cursor"]
        receipt = apply(db, "record", dict(actor, expected_version=cursor, entry=ENTRY))
        status = apply(db, "resume", actor)
        self.assertTrue(status["working"]["plan_superseded"])
        self.assertEqual(status["working"]["latest_project_decision"]["seq"], receipt["cursor"]["seq"])
        self.assertEqual(status["working"]["phase"], self.expected(receipt))
        self.assertIn("初版问题，待刷新　" + fixture.PLAN["question"], render(status))

    def test_only_valid_project_decisions_can_register_phase(self):
        candidate = self.call("note", expected_version=self.call("status")["cursor"],
                              entry=dict(finding="自动候选", next="回看"))
        cursor = self.call("status")["cursor"]
        with self.assertRaises(ValueError):
            self.call("note", expected_version=cursor,
                      entry=dict(finding="自动候选", next="回看", phase=ENTRY["phase"]))
        invalid = [dict(task="baseline"), dict(task=None), dict(kind="finding"),
                   dict(source="t3:claim"), dict(source="checker:source"), dict(source="user:  "),
                   dict(candidate=candidate["cursor"]["seq"]), dict(delegation="child", delegation_version=1),
                   dict(text=" "), dict(text="x" * 2049), dict(source="user:" + "x" * 2048)]
        invalid += [dict(phase=value) for value in (None, "question", {}, {"question": "missing tension"},
                    dict(ENTRY["phase"], extra="unrecognized"))]
        invalid += [dict(phase=dict(ENTRY["phase"], **{key: value}))
                    for key in ENTRY["phase"] for value in (" ", 1, "x\0", "x" * 513)]
        for change in invalid:
            with self.subTest(fields=list(change)):
                with self.assertRaises(ValueError):
                    self.call("record", entry=dict(ENTRY, **change), expected_version=cursor)
                self.assertEqual(self.call("status")["cursor"], cursor)
        receipt = self.record()
        with self.assertRaisesRegex(ValueError, "stale project version"):
            self.call("record", entry=ENTRY, expected_version=cursor)
        with self.assertRaisesRegex(ValueError, "stale controller or epoch"):
            apply(self.fixture.db, "record", dict(self.fixture.actor, controller="old",
                  entry=ENTRY, expected_version=receipt["cursor"]))
        self.assert_phase(self.expected(receipt))

    def test_auto_shows_same_phase_and_ignores_multiline_layout(self):
        db, binding = auto.prepare(self.fixture.root, "main", self.fixture.t3)
        monitor.tick(db, binding, ingest=False)
        legacy = auto.feedback(self.fixture.root, "main")
        self.assertIn(fixture.PLAN["question"], legacy)
        phase = dict(question="核对缺失？\n伪造状态行", tension="区分数据与索引")
        self.record(phase=phase)
        rendered = [render(self.call("resume")), auto.feedback(self.fixture.root, "main")]
        for summary in rendered:
            self.assertIn(ENTRY["text"], summary)
            self.assertIn("核对缺失？", summary)
            self.assertIn(phase["tension"], summary)
            self.assertNotIn("\n伪造状态行", summary)
            self.assertNotIn(fixture.PLAN["question"], summary)
        self.record(phase=None, text="阶段结束")
        self.assertNotIn("阶段目标", auto.feedback(self.fixture.root, "main"))
