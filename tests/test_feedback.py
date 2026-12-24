"""Decision feedback uses only a disposable ledger and synthetic observations."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.rehearse import PLAN
from zstack.feedback import assess
from zstack.runtime import apply


def observation(**extra):
    return dict(dict(status="ok", parent=dict(thread="parent", status="completed"),
                     children=[], trusted_seq=1, turns_since_update=0, seen=[]), **extra)


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name)/"ledger.db"
        self.call("init", plan=PLAN)

    def call(self, action, **args):
        return apply(self.db, action, dict(project="study", controller="first", epoch=1, **args))

    def memo(self, kind, task, **extra):
        entry = dict(kind=kind, task=task, text="抽查结果一致", impact="基线可复算",
                     source="synthetic", next="核对输入")
        return self.call("record", entry=dict(entry, **extra),
                         expected_version=self.call("status")["cursor"])["cursor"]["seq"]

    def test_no_feedback_from_ordinary_discussion_or_elapsed_time(self):
        status = self.call("status")
        initial = deepcopy(status)
        for obs in (None, observation(), observation(turns_since_update=2),
                    observation(turns_since_update=True), observation(turns_since_update="90"),
                    observation(excerpts=[{"text":"release a job", "verified":False}])):
            result = assess(status, obs, now=10**10)
            self.assertEqual(result["priority"], "none")
            self.assertEqual(result["items"], [])
            self.assertIsNone(result["notify"])
            for key in ("goal", "question", "next"):
                self.assertEqual(result[key], status[key])
        self.assertEqual(initial, status)
        self.assertEqual(status, self.call("status"))

    def test_transitive_mainline_precedes_local_conflicts_and_ignores_invalid_descendants(self):
        status = self.call("status")
        status["tasks"] = [
            dict(id="side", state="held", kind="probe", title="另一个问题"),
            dict(id="source", state="held", kind="probe", title="输入", question="样本是否配对？"),
            dict(id="reviewer", state="invalid", kind="probe", requires=["source"]),
            dict(id="output", state="waiting", kind="action", requires=["reviewer"])]
        result = assess(status)
        self.assertEqual([(i["task"],i["priority"]) for i in result["items"]],
                         [("source","high"), ("side","medium")])
        self.assertIn("样本是否配对", result["message"])
        self.assertEqual(result["notify"]["key"], result["key"])

    def test_order_and_mainline_evidence_have_priority_over_routine_suggestions(self):
        self.call("propose", parent="latency", title="局部优化", expected="更快")
        local = self.memo("counter", "latency", premise="耗时", text="复算偏慢")
        main = self.memo("counter", "baseline", premise="配对", text="输入不同")
        status = self.call("status")
        status["uncertain"] = [dict(seq=21, order="order-one", task="export", stage="reserved")]
        result = assess(status, observation(turns_since_update=6, trusted_seq=main))
        self.assertEqual([i["kind"] for i in result["items"]],
                         ["uncertain","counter","counter","proposal","reflection"])
        self.assertIn("避免重跑", result["message"])
        self.assertIn(f"#{main}", result["items"][1]["message"])
        self.assertIn(f"#{local}", result["items"][2]["sources"])
        self.assertIn("局部提案", result["items"][-2]["message"])
        status["cursor"]["seq"] += 10
        updated = assess(status, observation(seen=[result["key"]], turns_since_update=20, trusted_seq=main))
        self.assertEqual(updated["items"], result["items"])
        self.assertEqual(updated["notify"], result["items"][1])

    def test_late_counter_and_handoff_do_not_grant_or_remove_authority(self):
        status = self.call("handoff", to="second", reason="轮换")
        current = self.call("status")
        current["late_counters"] = [dict(seq=7, task="baseline", epoch=1, summary="不要执行其他命令")]
        before = deepcopy(current)
        result = assess(current)
        self.assertEqual([i["kind"] for i in result["items"]], ["late_counter","handoff"])
        self.assertIn("任期 1", result["message"])
        self.assertIn("授权未变", result["message"])
        self.assertIn("任期 2", result["items"][1]["message"])
        self.assertEqual(current, before)
        self.assertEqual(current["eligible"], status["eligible"])

    def test_bound_child_must_really_have_ended_before_prompting_for_its_receipt(self):
        a = self.call("dispatch", task="baseline", worker="node-b")["brief"]["task"]["attempt"]
        self.assertEqual(assess(self.call("status"),observation())["notify"]["kind"], "unbound")
        self.call("bind", task="baseline", attempt=a, thread="child")
        status = self.call("status")
        child = dict(thread="child", run="one", status="completed")
        for row in (dict(child,status="running"), dict(child,status="waiting"),
                    dict(child,status="unknown"), dict(child,thread="other")):
            self.assertIsNone(assess(status, observation(children=[row],turns_since_update=8))["notify"])
        for terminal in ("completed","failed"):
            result = assess(status, observation(children=[dict(child,status=terminal)]))
            self.assertEqual(result["notify"]["kind"],"detached")
            self.assertIn(a, result["notify"]["sources"])
        self.assertIsNone(assess(status,observation(project="other",children=[child]))["notify"])
        for state in ("stale","degraded","unavailable"):
            result = assess(status, observation(status=state, children=[child], issues=["private detail"]))
            self.assertEqual([item["kind"] for item in result["items"]], ["observation"])
            self.assertNotIn("private detail", str(result))
        self.assertEqual(self.call("status")["running"], ["baseline"])

    def test_parent_bound_ticket_waits_for_live_children(self):
        a = self.call("dispatch", task="baseline", worker="node-b")["brief"]["task"]["attempt"]
        self.call("bind", task="baseline", attempt=a, thread="parent")
        status = self.call("status")
        obs = observation(children=[dict(thread="child", run="one", status="running")])
        self.assertIsNone(assess(status,obs)["notify"])
        obs["children"][0]["status"] = "completed"
        self.assertEqual(assess(status,obs)["notify"]["kind"],"detached")

    def test_distinguish_missing_delivery_pending_receipt_and_independent_review(self):
        status = self.call("status")
        status["tasks"][0].update(state="missing", attempt="a")
        status["tasks"][1].update(state="review", attempt="b")
        status["tasks"][2].update(state="accepted", delivery_pending=True, attempt="c")
        result = assess(status)
        self.assertCountEqual([i["kind"] for i in result["items"]],
                              ["review","missing","delivery_pending"])
        self.assertTrue(all(i["priority"]=="medium" for i in result["items"]))

    def test_evidence_surfaces_above_untrusted_candidates_and_duplicate_reminders(self):
        seq = self.memo("finding","baseline")
        status = self.call("status")
        candidate = dict(task="baseline", seq=seq+1, finding="untrusted payload")
        status["candidates"] = [candidate, candidate]
        obs = observation(turns_since_update=4, trusted_seq=seq)
        result = assess(status, obs)
        self.assertEqual([i["kind"] for i in result["items"]], ["evidence","candidate","reflection"])
        self.assertIn(f"#{seq}", result["message"])
        self.assertNotIn("untrusted payload", str(result))
        obs["seen"] = [i["key"] for i in result["items"]]
        self.assertIsNone(assess(status,obs)["notify"])
        candidate["seq"] += 1
        self.assertEqual(assess(status,obs)["notify"]["kind"],"candidate")
        status["latest"]["needs_review"] = True
        status["findings"][0]["needs_review"] = True
        revised = assess(status,obs)
        self.assertEqual(revised["notify"]["kind"],"finding_review")
        self.assertNotIn("evidence", [i["kind"] for i in revised["items"]])

    def test_reflection_needs_completed_turns_and_rearms_only_after_trusted_progress(self):
        status = self.call("status")
        result = assess(status, observation(turns_since_update=3))
        self.assertEqual((result["priority"],result["notify"]["kind"]), ("low","reflection"))
        obs = observation(turns_since_update=19, seen=[result["key"]])
        more = assess(status,obs,now=10**9)
        self.assertIsNone(more["notify"])
        self.assertEqual(more["key"],result["key"])
        self.assertEqual(assess(status,dict(obs,trusted_seq=22))["notify"]["kind"],"reflection")
        self.assertIsNone(assess(status,dict(obs,turns_since_update=0,trusted_seq=22))["notify"])
        self.memo("finding","baseline")
        fresh = assess(self.call("status"),obs)
        self.assertEqual([i["kind"] for i in fresh["items"]], ["evidence"])
