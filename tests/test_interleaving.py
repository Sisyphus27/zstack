"""Boundary checks for concurrent callers and reordered evidence, on temporary databases."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from zstack.executor import execute
from zstack.runtime import apply
from zstack.view import render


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

    def run_action(self, handler, *, remeasure=None, controller="first", epoch=1):
        def measure(row):
            return {"source":"original", "facts":{"count":2}}
        return execute(self.db, dict(project="p", controller=controller, epoch=epoch, task="expand"),
                       handlers={("p",1,"expand"):handler}, remeasure=remeasure or measure,
                       refresh=lambda row:page(row["attempt"],1))

    def test_reverify_accepted_is_auditable_and_invalidates_only_the_affected_chain(self):
        old = self.accept("source")
        self.accept("check")
        self.accept("independent")
        args = dict(task="source", attempt=old, facts={"count":2})
        with self.assertRaises(ValueError):
            self.request("verify", **args, source=" T3:thread:1")
        corrected = self.request("verify", **args, source="second reading")
        self.assertEqual(corrected["state"], "accepted")
        self.assertEqual(corrected["verification"]["source"], "second reading")
        # A different count still passes the threshold but contradicts the report.
        self.request("verify", task="source", attempt=old, facts={"count":3}, source="second reading")
        state = self.request("status")
        self.assertEqual({r["id"]:r["state"] for r in state["tasks"]},
                         dict(source="held", check="invalid", independent="accepted", expand="waiting"))
        audit = [e["detail"]["source"] for e in self.request("history")["events"]
                 if e["task"]=="source" and e["kind"] in ("accepted","held")]
        self.assertEqual(audit, ["original", "second reading", "second reading"])
        with self.assertRaises(ValueError):
            self.request("verify", **args, source="original")

    def test_omitted_receipt_suspends_release_even_for_indirect_prerequisites(self):
        old = self.accept("source")
        self.accept("check")
        for snap in (page(old), dict(page(old,1),hasMore=True)):
            self.request("ingest", task="source", attempt=old, snapshot=snap)
            self.assertEqual(self.request("status")["eligible"], [])
            with self.assertRaises(ValueError):
                self.request("release", task="expand")
            self.request("ingest", task="source", attempt=old, snapshot=page(old,1))
            self.assertEqual(self.request("status")["eligible"], ["expand"])
        seen=[]
        def read(row):
            seen.append(row["id"])
            return dict(source="independent", facts={"count":0 if row["id"]=="source" else 2})
        with self.assertRaisesRegex(ValueError,"independent measurements changed"):
            self.run_action(lambda:self.fail("stale source"), remeasure=read)
        self.assertCountEqual(seen, ["source", "check"])
        self.assertEqual(self.request("status")["eligible"], [])

    def test_unreserved_order_moves_once_and_reserved_or_finished_never_replay(self):
        old = self.accept("source")
        self.accept("check")
        original = self.request("release",task="expand")["order"]
        self.request("handoff",to="second",reason="replace controller")
        with self.assertRaises(ValueError):
            self.run_action(lambda:self.fail("stale controller"))
        calls=[]
        def start():
            calls.append(1)
            return {"ok":True}
        second = dict(controller="second",epoch=2)
        with ThreadPoolExecutor(max_workers=4) as pool:
            result = list(pool.map(lambda _:self.run_action(start, **second), range(4)))
        self.assertEqual(sum(r["started"] for r in result), 1)
        self.assertEqual(calls, [1])
        transfer = self.request("release",task="expand", **second)
        self.assertEqual(transfer, dict(created=False,order=dict(original,epoch=2)))
        self.request("handoff",to="third",reason="reconnect",**second)
        third = dict(controller="third",epoch=3)
        self.assertFalse(self.run_action(start, **third)["started"])
        self.request("verify",task="source",attempt=old,facts={"count":0},source="correction",**third)
        status = self.request("resume")
        self.assertEqual(status["tasks"][-1]["execution"]["receipt"], {"ok":True})
        self.assertIn("已执行并收到回执", render(status))
        self.assertIn("无法自动撤销", render(status))
        self.assertFalse(self.run_action(start, **third)["started"])
        events = self.request("history")["events"]
        self.assertEqual([e["kind"] for e in events if e["kind"] in ("issued","order_transferred")],
                         ["issued","order_transferred"])
        self.assertEqual(calls, [1])

    def test_handoff_during_effect_preserves_reservation_and_uncertainty(self):
        self.accept("source")
        self.accept("check")
        second = dict(controller="second",epoch=2)
        def retry():
            return self.run_action(lambda:self.fail("repeat"), **second)
        def launch():
            self.request("handoff",to="second",reason="while reserved")
            self.assertEqual(retry()["execution"]["stage"], "reserved")
            raise OSError("no receipt")
        with self.assertRaises(OSError):
            self.run_action(launch)
        self.assertEqual(retry()["execution"]["stage"], "uncertain")
        status = self.request("resume")
        self.assertIn("while reserved", render(status))
        self.assertIn(status["uncertain"][0]["order"], render(status))
        self.assertEqual(self.request("release",task="expand",**second)["order"]["epoch"], 1)

    def test_new_project_counter_after_issue_prevents_reservation(self):
        self.accept("source")
        self.accept("check")
        def interpose(db, action, args):
            result = apply(db,action,args)
            if action=="release":
                self.request("record", expected_version=self.request("status")["cursor"],
                             entry=dict(kind="counter",task="source",source="audit",text="bad sample",
                                        impact="invalidates expansion",next="reread",premise="paired inputs"))
            return result
        with patch("zstack.executor.apply", side_effect=interpose):
            with self.assertRaisesRegex(ValueError,"unresolved project counter"):
                self.run_action(lambda:self.fail("effect called"))
        status = self.request("resume")
        self.assertNotIn("execution",status["tasks"][-1])
        self.assertIn("bad sample", render(status))
        with self.assertRaises(ValueError):
            self.request("release",task="expand")

    def test_new_original_after_preflight_must_be_remeasured_before_reservation(self):
        old = self.accept("source")
        self.accept("check")
        def interpose(db, action, args):
            result = apply(db,action,args)
            if action=="release":
                self.request("verify",task="source",attempt=old,source="replacement",facts={"count":2})
            return result
        with patch("zstack.executor.apply", side_effect=interpose):
            with self.assertRaisesRegex(ValueError,"changed prerequisites"):
                self.run_action(lambda:self.fail("stale independent original"))
        self.assertNotIn("execution",self.request("status")["tasks"][-1])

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
