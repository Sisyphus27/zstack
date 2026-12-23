"""A completed T3 turn can precede delivery of a delegated result."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples.rehearse import PLAN
from zstack.__main__ import sync
from zstack.runtime import apply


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
