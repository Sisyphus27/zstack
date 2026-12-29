"""A completed T3 turn can precede delivery of a delegated result."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples.rehearse import PLAN
from zstack.__main__ import sync
from zstack.runtime import apply
from zstack.view import render


class LateReceiptTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "ledger.db"

    def call(self, action, **args):
        return apply(self.db, action, dict(project=self.project, controller="first", epoch=1, **args))

    def start(self, project):
        self.project = project
        self.call("init", plan=PLAN)
        order = self.call("dispatch", task="baseline", worker="node-b")
        self.attempt = order["brief"]["task"]["attempt"]
        self.call("bind", task="baseline", attempt=self.attempt, thread="child")

    def page(self, kind=None, value=True, status="completed", pos=1):
        report = dict(attempt=self.attempt, kind=kind, summary="test", facts={"same_input":value})
        items = [dict(position=pos, type="assistant_message", status="completed",
                      text="ZSTACK/1 " + json.dumps(report))] if kind else []
        return dict(thread=dict(threadId="child", status=status), items=items, hasMore=False)

    def ingest(self, page):
        return self.call("ingest", task="baseline", attempt=self.attempt, snapshot=page)

    def test_resume_distinguishes_a_claim_from_evidence_of_work(self):
        self.project = "study"
        self.call("init", plan=PLAN)
        first = self.call("dispatch", task="baseline", worker="node-b")
        self.attempt = first["brief"]["task"]["attempt"]

        def check(receipt, wording):
            resume = self.call("resume")
            row = next(t for t in resume["tasks"] if t["id"] == "baseline")
            self.assertEqual(row["receipt"], receipt)
            self.assertIn(wording, render(resume))
            self.assertNotIn("执行中", render(resume))
            self.assertFalse(self.call("dispatch", task="baseline", worker="node-b")["created"])

        check("claimed", "未绑定")
        self.call("bind", task="baseline", attempt=self.attempt, thread="child")
        check("bound", "未见回报")
        self.ingest(self.page("progress", status="running"))
        check("progress", "已有进度")
        self.ingest(self.page("result", status="running", pos=2))
        check("reported", "待核终态")
        self.ingest(self.page("result", pos=2))
        self.assertIn("待核原件", render(self.call("resume")))
        self.assertNotIn("export", self.call("status")["eligible"])

    def test_blocked_work_is_visible_even_while_the_thread_is_open(self):
        self.start("study")
        self.ingest(self.page("blocked", status="running"))
        self.assertIn("已报受阻", render(self.call("resume")))

    def test_poll_until_complete_receipt_then_require_verification(self):
        self.start("study")
        final = self.page("result")
        pages = [self.page(), dict(final, hasMore=True), self.page(), final, final]
        with patch("zstack.local_t3.snapshot", side_effect=pages):
            for expected in ("missing", "missing", "missing", "review", "review"):
                self.assertEqual(sync(self.db, self.project, None)["baseline"]["state"], expected)
        self.assertEqual([e["kind"] for e in self.call("history")["events"]][-3:],
                         ["missing", "report", "review"])
        with self.assertRaises(ValueError):
            self.call("release", task="export")
        self.call("verify", task="baseline", attempt=self.attempt, source="raw", facts={"same_input":True})
        self.assertEqual(self.call("status")["eligible"], ["export"])

    def test_late_success_never_clears_failure_or_conflicting_evidence(self):
        for label, page_args in (("failure", dict(status="failed")), ("blocked", dict(kind="blocked")),
                                 ("mistyped", dict(kind="result", value=1)), ("counter", dict(kind="counter")),
                                 ("negative", dict(kind="result", value=False))):
            with self.subTest(label=label):
                self.start(label)
                self.ingest(self.page())
                self.ingest(self.page(**page_args))
                state = self.ingest(self.page("result", pos=2))["task"]["state"]
                self.assertEqual(state, "missing" if label == "failure" else "held")

    def test_partial_result_cannot_supply_a_later_empty_terminal_page(self):
        self.start("partial")
        full = self.page("result")
        self.assertEqual(self.ingest(dict(full, hasMore=True))["task"]["state"], "running")
        self.assertEqual(self.ingest(self.page())["task"]["state"], "missing")
        with self.assertRaises(ValueError):
            self.call("verify", task="baseline", attempt=self.attempt, source="original",
                      facts={"same_input":True})
        with self.assertRaises(ValueError):
            self.call("release", task="export")
        self.assertEqual(self.ingest(full)["task"]["state"], "review")

    def test_unsuccessful_owning_run_cannot_suppress_negative_measurements(self):
        self.start("negative")
        snap = self.page("result", value=False)
        snap["items"][0]["runStatus"] = "interrupted"
        self.assertEqual(self.ingest(snap)["task"]["state"], "held")
        self.assertEqual(self.ingest(self.page("result", pos=2))["task"]["state"], "held")

    def test_retired_counter_is_scoped_deduplicated_and_never_authorizes(self):
        self.start("retired")
        self.call("handoff", to="second", reason="rotate")
        before = self.call("status")
        self.assertEqual(self.ingest(self.page("result")), dict(state="stale", received=0))
        bad = self.page("counter")
        bad["thread"]["threadId"] = "other"
        with self.assertRaises(ValueError):
            self.ingest(bad)
        self.assertEqual(self.call("status"), before)
        counter = self.page("counter", value=False, status="running")
        with patch("zstack.local_t3.snapshot", return_value=counter) as read:
            update = sync(self.db, self.project, "synthetic")
            read.assert_called_once_with("synthetic", "child")
            self.assertEqual(update["retired:"+self.attempt], dict(state="stale", received=1))
            self.assertEqual(sync(self.db, self.project, "synthetic"), {})
        current = self.call("status")
        self.assertEqual(current["tasks"], before["tasks"])
        self.assertEqual(current["eligible"], before["eligible"])
        entry, = current["late_counters"]
        self.assertEqual((entry["epoch"], entry["task"], entry["source"], entry["attempt"]),
                         (1, "baseline", "t3:child:1", self.attempt))
        self.assertEqual(self.call("history")["events"][-1]["kind"], "late_counter")
        self.assertEqual(self.ingest(self.page("result", value=False, pos=2))["received"], 1)
        self.assertEqual(len(self.call("status")["late_counters"]), 2)

    def test_replacement_or_handoff_retires_missing_attempt(self):
        for op in ("dispatch", "handoff"):
            with self.subTest(op=op):
                self.start(op)
                self.ingest(self.page())
                if op == "dispatch":
                    self.call(op, task="baseline", worker="node-c")
                else:
                    self.call(op, to="second", reason="transfer")
                    self.assertEqual(sync(self.db, self.project, None), {})
                self.assertEqual(self.ingest(self.page("result"))["state"], "stale")
