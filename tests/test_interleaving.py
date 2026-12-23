"""Boundary checks for concurrent callers and reordered evidence, on temporary databases."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from zstack.runtime import apply


def probe(name, *deps):
    return dict(id=name, title=name, hypothesis="H", expected="count", kind="probe",
                checks={"count": ["ge", 1]}, if_held="Which assumption changed?",
                requires=list(deps), workers=["A", "B"])


PLAN = dict(goal="experiment", question="Repeatable?", scope="local",
            hypotheses={"H": "repeatable effect"},
            tasks=[probe("source"), probe("check", "source"), probe("independent"),
                   dict(id="expand", title="expand", hypothesis="H", expected="receipt",
                        kind="action", requires=["check"])])


def page(attempt, *positions, count=2):
    claim = dict(attempt=attempt, kind="result", summary="observed", facts={"count": count})
    return dict(thread=dict(threadId="thread", status="completed"), hasMore=False,
                items=[dict(position=n, type="assistant_message", status="completed",
                            text="ZSTACK/1 " + json.dumps(claim)) for n in positions])


class InterleavingTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "ledger.sqlite"
        self.request("init", plan=PLAN)

    def request(self, action, **values):
        data = dict(project="p", controller="first", epoch=1)
        return apply(self.db, action, {**data, **values})

    def bind(self, task, worker="A"):
        order = self.request("dispatch", task=task, worker=worker)
        attempt = order["brief"]["task"]["attempt"]
        self.request("bind", task=task, attempt=attempt, thread="thread")
        return attempt

    def accept(self, task):
        attempt = self.bind(task)
        self.request("ingest", task=task, attempt=attempt, snapshot=page(attempt, 1))
        self.request("verify", task=task, attempt=attempt, facts={"count": 2}, source="original")
        return attempt

    def test_concurrent_retries_issue_one_order_and_never_cross_project_boundaries(self):
        self.request("init", project="other", plan=PLAN)
        with ThreadPoolExecutor(max_workers=4) as pool:
            orders = list(pool.map(lambda _: self.request("dispatch", task="source", worker="A"),
                                   range(4)))
            self.assertEqual(sum(r["created"] for r in orders), 1)
            self.assertEqual(len({r["brief"]["task"]["attempt"] for r in orders}), 1)
            attempt = self.accept("source")
            self.accept("check")
            results = list(pool.map(lambda _: self.request("release", task="expand"), range(4)))
        self.assertEqual(sum(r["created"] for r in results), 1)
        self.assertEqual(len({r["order"]["id"] for r in results}), 1)
        other = self.request("ingest", task="source", attempt=attempt,
                             snapshot=page(attempt, 1), project="other")
        self.assertEqual(other["state"], "stale")
        with self.assertRaises(ValueError):
            self.request("release", project="other", task="expand")
        self.assertEqual([e["kind"] for e in self.request("history", project="other")["events"]],
                         ["init"])

    def test_handoff_retires_inflight_attempt_without_reopening_failed_worker(self):
        rejected = self.bind("source")
        self.request("ingest", task="source", attempt=rejected, snapshot=page(rejected))
        running = self.bind("source", "B")
        self.request("handoff", to="second", reason="transfer")
        late = self.request("ingest", task="source", attempt=running, snapshot=page(running, 2))
        self.assertEqual(late["state"], "stale")
        with self.assertRaises(ValueError):
            self.request("dispatch", task="source", worker="B")
        with self.assertRaises(ValueError):
            self.request("dispatch", controller="second", epoch=2, task="source", worker="A")

    def test_rewritten_source_invalidates_verified_descendants_only(self):
        old = self.accept("source")
        self.accept("check")
        self.accept("independent")
        self.assertEqual(self.request("status")["eligible"], ["expand"])
        # Changed content still meets the threshold, but cannot replace immutable evidence.
        self.request("ingest", task="source", attempt=old, snapshot=page(old, 1, count=3))
        state = self.request("status")
        self.assertEqual({t["id"]: t["state"] for t in state["tasks"]},
                         dict(source="held", check="invalid", independent="accepted", expand="waiting"))
        with self.assertRaises(ValueError):
            self.request("release", task="expand")

    def test_repeated_report_does_not_make_the_first_source_independent(self):
        attempt = self.bind("source")
        self.request("ingest", task="source", attempt=attempt, snapshot=page(attempt, 1, 2))
        with self.assertRaises(ValueError):
            self.request("verify", task="source", attempt=attempt, source="t3:thread:1",
                         facts={"count": 2})
        self.assertEqual(self.request("status")["check"], ["source"])
