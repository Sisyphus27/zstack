"""Synthetic T3 projection only. No credentials, network or provider processes."""
import datetime as dt
import json
import sqlite3
import unittest
from types import SimpleNamespace

import test_monitor as fixture
from test_monitor import P
from zstack.context import fingerprint, respond
from zstack.feedback import assess, select_delegations
from zstack.monitor import _stamp, _now, health, tick
from zstack.view import render


class Delegations(unittest.TestCase):
    def setUp(self):
        self.m = fixture.MonitorTests()
        self.addCleanup(self.m.doCleanups)
        self.m.setUp()
        self.m.turn(1,"controller")

    def child(self, name, status="completed"):
        start = _stamp(self.m.start + dt.timedelta(milliseconds=1))
        with self.m.db as db:
            db.execute(f"INSERT INTO {P}threads VALUES (?,'p',?,NULL,NULL)",(name,start))
            db.execute(f"INSERT INTO {P}subagents VALUES ('main',?,NULL,?,?,NULL,'main1',NULL)",
                       (name,start,start))
        if status:
            self.m.turn(1,"PRIVATE CHILD RESULT",name,status)

    def poll(self, ingest=False):
        return tick(self.m.ledger,self.m.binding,ingest=ingest)

    def events(self):
        return self.m.call("resume")["delegation_events"]

    def record(self, **entry):
        return self.m.call("record",expected_version=self.m.call("status")["cursor"],
                           entry=entry)["cursor"]["seq"]

    def decide(self, event, action, **kw):
        return self.record(kind="delegation",key=event["key"],version=event["version"],
                           action=action,**kw)

    def link(self, event, **kw):
        memo = dict(kind="finding",source="measured output",text="covered",impact="valid",
                    next="resolve",delegation=event["key"],delegation_version=event["version"])
        return self.record(**dict(memo,**kw))

    def native_return(self):
        self.child("assistant", None)
        with self.m.db as db:
            db.execute(f"ALTER TABLE {P}subagents ADD COLUMN origin")
            db.execute(f"ALTER TABLE {P}subagents ADD COLUMN subagent_id")
            db.execute(f"""UPDATE {P}subagents SET origin='provider_native',subagent_id='native',
                           status='completed',started_at=?,completed_at=?,updated_at=?""",
                       tuple(_stamp(self.m.start+dt.timedelta(seconds=s)) for s in (2,3,3)))
        self.assertEqual(self.poll()["status"], "ok")
        event, = self.events()
        return event

    def test_health_separates_latest_owner_from_live_window_and_old_receipts(self):
        self.native_return()
        report = health(self.m.call("status"))
        self.assertEqual(report["observed_run"], dict(
            run="main1", children={"completed": 1}, confirmed_native={"completed": 1}))
        self.assertIn("最近观测轮　直属 1，其中已确认原生 1", render(self.m.call("resume")))
        self.m.turn(2, "no new assignment")
        self.poll()
        status = self.m.call("status")
        report = health(status)
        self.assertEqual(report["children"], {"completed": 1})
        self.assertEqual(report["observed_run"], dict(run="main2", children={}, confirmed_native={}))
        summary = render(self.m.call("resume"))
        self.assertIn("直属窗口（含历史）", summary)
        self.assertIn("最近观测轮　直属 0，其中已确认原生 0", summary)
        self.assertTrue(status["observation"]["children"][0]["current_owner"])
        self.assertEqual(self.events()[0]["disposition"],"pending")
        for state in ("stale", "degraded"):
            status["observation"]["status"] = state
            self.assertIsNone(health(status)["observed_run"])

    def test_unattributed_children_do_not_establish_an_empty_run(self):
        self.child("ordinary")
        self.poll()
        status = self.m.call("status")
        self.assertEqual(health(status)["observed_run"],
                         dict(run="main1", children={"completed": 1}, confirmed_native={}))
        status["observation"]["children"][0]["parent_run"] = None
        self.assertIsNone(health(status)["observed_run"])
        status["observation"].pop("children")
        self.assertIsNone(health(status)["observed_run"])
        status["observation"]["children"] = []
        status["observation"].pop("child_page_truncated", None)
        self.assertIsNone(health(status)["observed_run"])

    def test_in_flight_native_assignment_is_not_a_completed_receipt(self):
        self.native_return()
        run = self.m.turn(2, "still working", status="running")
        with self.m.db as db:
            db.execute(f"""UPDATE {P}subagents SET run_id=?, status='running',
                          started_at=?, completed_at=NULL, updated_at=?""",
                       (run, _stamp(self.m.start + dt.timedelta(seconds=4)), _stamp(_now())))
        self.assertEqual(self.poll()["status"], "ok")
        report = health(self.m.call("status"))
        self.assertEqual(report["observed_run"], dict(
            run=run, children={"running": 1}, confirmed_native={"running": 1}))

    def test_native_return_is_pending_and_an_unseen_followup_invalidates_old_evidence(self):
        before = self.m.call("status")
        event = self.native_return()
        self.assertEqual((event["status"],event["disposition"],event["task"]),("completed","pending",None))
        current = self.m.call("resume")
        self.assertIsNone(current["delegation_sources"][event["key"]]["run"])
        self.assertEqual(current["working"]["unmanaged_observed"],dict(active=0,failed=0,completed=1))
        for field in ("cursor","eligible","findings","tasks"):
            self.assertEqual(current[field],before[field])
        with self.assertRaises(ValueError):
            self.decide(event,"adopt",evidence=current["cursor"]["seq"])
        self.assertFalse(self.poll()["changed"])
        seq = self.link(event)
        self.decide(event,"adopt",evidence=seq)
        # Both the wakeup and its new answer happen between two observations.
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET started_at=?,completed_at=?,updated_at=?",
                       tuple(_stamp(self.m.start+dt.timedelta(seconds=s)) for s in (4,5,5)))
        self.poll()
        changed, = self.events()
        self.assertTrue(changed["correction"])
        self.assertEqual(changed["key"],event["key"])
        self.assertTrue(self.m.call("status")["findings"][0]["needs_review"])
        self.poll()
        self.assertEqual(self.events(),[changed])

    def test_native_time_withdrawal_reopens_the_same_assignment(self):
        event = self.native_return()
        self.decide(event,"adopt",evidence=self.link(event))
        for stamp in (None, "unreadable"):
            with self.m.db as db:
                db.execute(f"UPDATE {P}subagents SET completed_at=?", (stamp,))
            self.assertEqual(self.poll()["status"], "degraded")
            revised, = self.events()
            self.assertEqual((revised["key"],revised["status"],revised["correction"]),
                             (event["key"],"unknown",True))
            self.assertTrue(self.m.call("status")["findings"][0]["needs_review"])
            self.poll()
            self.assertEqual(self.events(), [revised])

    def test_native_followup_in_another_parent_turn_is_a_separate_assignment(self):
        first = self.native_return()
        owner = self.m.turn(2,"related work")
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET run_id=?", (owner,))
        self.poll()
        state = self.m.call("resume")
        latest, = select_delegations(state)
        self.assertNotEqual(latest["key"],first["key"])
        self.assertEqual(state["delegation_sources"][latest["key"]]["parent_run"],owner)
        self.assertEqual(len(state["delegation_events"]),2)
        self.assertEqual(state["working"]["managed_unresolved"],0)
        self.assertEqual(health(state)["observed_run"], dict(
            run=owner, children={"completed": 1}, confirmed_native={"completed": 1}))

    def test_native_lifecycle_cannot_supply_a_bound_receipt(self):
        self.m.child()
        with self.m.db as db:
            db.execute(f"ALTER TABLE {P}subagents ADD COLUMN origin")
            db.execute(f"ALTER TABLE {P}subagents ADD COLUMN subagent_id")
            db.execute(f"DELETE FROM {P}runs WHERE thread_id='b'")
            db.execute(f"""UPDATE {P}subagents SET origin='provider_native',subagent_id='native',
                           started_at=?, updated_at=completed_at""",
                       (_stamp(self.m.start+dt.timedelta(seconds=2)),))
        before = self.m.call("status")
        self.assertEqual(self.poll(ingest=True)["status"],"degraded")
        after = self.m.call("resume")
        event, = after["delegation_events"]
        self.assertEqual((event["task"],event["status"],event["disposition"]),(None,"completed","pending"))
        for field in ("cursor","tasks","eligible","findings"):
            self.assertEqual(after[field],before[field])

    def test_same_counts_swap_changes_fingerprint_not_authority(self):
        before = self.m.call("status")
        self.child("untrusted-thread-a","running")
        self.child("untrusted-thread-b")
        first = self.poll()["notice"]
        self.assertEqual(first["kind"],"delegation")
        a = self.m.call("status")
        self.assertIsNone(self.poll()["notice"])
        with self.m.db as db:
            db.execute(f"UPDATE {P}runs SET status='completed',completed_at=? WHERE status='running'",
                       (_stamp(_now()),))
        self.m.turn(2,"PRIVATE CHILD RESULT","untrusted-thread-b","running")
        second = self.poll()["notice"]
        b = self.m.call("status")
        self.assertNotEqual(first["key"],second["key"])
        self.assertNotEqual(fingerprint(a),fingerprint(b))
        self.assertEqual(before["cursor"],b["cursor"])
        self.assertEqual(before["eligible"],b["eligible"])
        self.assertEqual(len(b["delegation_events"]),3)
        self.assertNotIn("untrusted-thread",json.dumps(b["delegation_events"]))
        self.assertNotIn("untrusted-thread",json.dumps(b["feedback"]))
        self.assertNotIn("PRIVATE CHILD RESULT",json.dumps(b))
        self.assertIn("普通子代理观测",render(b))
        self.assertFalse(self.poll()["changed"])
        self.m.record()
        self.assertEqual(self.m.call("status")["feedback"]["priority"],"high")

    def test_working_counts_managed_and_ordinary_children_separately(self):
        self.m.child()
        self.child("ordinary-live","running")
        self.child("ordinary-failed","failed")
        self.child("ordinary-ended")
        self.poll()
        result=self.m.call("resume")
        work=result["working"]
        self.assertEqual(work["unresolved"],4)
        self.assertEqual(work["managed_unresolved"],1)
        self.assertEqual(work["unmanaged_observed"],dict(active=1,failed=1,completed=1))
        self.assertIn("受管委派待核　1 项",render(result))
        self.assertIn("普通子代理观测　活跃 1，失败或未明 1，结束 1",render(result))

    def test_summary_prioritizes_current_assignment_without_discarding_backlog(self):
        for n in range(23):
            self.child(f"old{n}", "failed" if n < 2 else "completed")
        with self.m.db as db:
            db.execute(f"UPDATE {P}runs SET completed_at=? WHERE thread_id!='main'",
                       (_stamp(self.m.start+dt.timedelta(seconds=2)),))
        self.poll()
        for n in range(2, 11):
            self.m.turn(n, "public")
            self.poll()
        self.child("new-result")
        self.child("in-flight", "running")
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET run_id='main10' WHERE child_thread_id NOT LIKE 'old%'")
        self.poll()
        status = self.m.call("status")
        self.assertEqual(len(status["delegation_events"]), 25)
        self.assertEqual(status["delegation_events"][-1]["status"], "running")
        picked = select_delegations(status)
        self.assertEqual([e["status"] for e in picked], ["running", "completed"])
        for e in picked:
            self.assertIn(e["ref"], render(status))
            self.assertIn(e["ref"], status["feedback"]["message"])
        self.assertNotIn("in-flight", str(status["feedback"]))
        self.assertNotIn(status["delegation_events"][0]["ref"], render(status))
        self.assertEqual(select_delegations(status,dict(status["observation"],status="stale")), [])
        self.assertEqual(select_delegations(status,dict(status["observation"],epoch=9)), [])
        # A hidden change is still traceable, but not a new notification.
        status["delegation_events"][0]["version"] += 1
        self.assertEqual(assess(status)["key"], status["feedback"]["key"])
        self.child("current-risk", "failed")
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET run_id='main10' WHERE child_thread_id='current-risk'")
        self.poll()
        updated = self.m.call("status")
        self.assertEqual([e["status"] for e in select_delegations(updated)],
                         ["failed","running","completed"])
        self.assertNotEqual(status["feedback"]["key"], updated["feedback"]["key"])

    def test_positive_ack_does_not_reopen_adopted_evidence_but_correction_does(self):
        self.child("one")
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET completion_delivery_state='delivered'")
        self.poll()
        event, = self.events()
        self.decide(event,"adopt",evidence=self.link(event))
        self.assertEqual(self.poll()["notice"]["kind"], "evidence")
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET completion_delivery_state='acknowledged'")
        self.assertIsNone(self.poll()["notice"])
        self.assertEqual(self.events(), [])
        status = self.m.call("status")
        self.assertFalse(status["findings"][0].get("needs_review"))
        self.assertEqual(status["observation"]["children"][0]["delivery"], "acknowledged")
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET completion_delivery_state='failed'")
        self.poll()
        status = self.m.call("status")
        corrected, = select_delegations(status)
        self.assertTrue(corrected["correction"])
        self.assertTrue(status["findings"][0]["needs_review"])
        self.assertEqual(select_delegations(status,dict(status["observation"],children=[])),[corrected])
        self.poll()
        self.assertEqual(self.events(), [corrected])

    def test_retry_replaces_the_live_card_only_and_late_completion_reaches_next_parent(self):
        self.child("one", "failed")
        with self.m.db as db:
            db.execute(f"UPDATE {P}runs SET completed_at=? WHERE thread_id='one'",
                       (_stamp(self.m.start+dt.timedelta(seconds=2)),))
        self.poll()
        failed, = self.events()
        self.m.turn(2,"working","one","running")
        for n in range(2, 11):
            self.m.turn(n, "public")
            self.poll()
        status = self.m.call("status")
        live, = select_delegations(status)
        self.assertEqual(live["status"], "running")
        self.assertIn(failed,status["delegation_events"])
        with self.m.db as db:
            db.execute(f"UPDATE {P}runs SET status='completed',completed_at=? WHERE run_id='one2'",
                       (_stamp(self.m.start+dt.timedelta(seconds=10,milliseconds=500)),))
        self.m.turn(11, "follow-up")
        self.poll()
        status = self.m.call("status")
        latest, = select_delegations(status)
        self.assertEqual((latest["key"],latest["status"]),(live["key"],"completed"))
        self.assertIn(failed,status["delegation_events"])
        self.assertFalse(status["eligible"])

    def test_owner_child_run_delivery_and_delegation_are_distinct(self):
        self.child("one")
        with self.m.db as db:
            db.execute(f"ALTER TABLE {P}subagents ADD COLUMN delegation_id")
            db.execute(f"UPDATE {P}subagents SET delegation_id='d1',completion_delivery_state='pending'")
        self.poll()
        first, = self.events()
        self.assertEqual(first["status"],"waiting")
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET completion_delivery_state='delivered'")
        self.poll()
        sent, = self.events()
        self.assertEqual(first["key"],sent["key"])
        self.assertGreater(sent["version"],first["version"])
        self.assertEqual(sent["delivery"],"delivered")
        with self.assertRaises(ValueError):
            self.decide(first,"adopt",evidence=1)
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET run_id='main2',delegation_id='d2'")
        self.poll()
        self.assertEqual(len(self.events()),2)
        self.assertFalse(self.poll()["changed"])

    def test_recovery_backfills_turns_and_keeps_missing_window_explicit(self):
        self.child("one")
        self.poll()
        self.m.turn(2,"failed","one","failed")
        self.m.turn(3,"later","one")
        self.poll()
        self.assertCountEqual([e["status"] for e in self.events()],["completed","failed","completed"])
        self.m.turn(5,"no fourth run","one")
        self.assertEqual(self.poll()["status"],"degraded")
        self.assertEqual(self.events()[0]["status"],"gap")
        self.assertEqual(select_delegations(self.m.call("status"))[0]["status"],"gap")
        self.poll()
        self.assertEqual(self.events()[0]["status"],"gap")
        with self.assertRaises(ValueError):
            self.link(self.events()[0])
        self.assertFalse(self.m.call("status")["findings"])

    def test_pending_dispositions_survive_handoff_and_heartbeat(self):
        self.child("one")
        self.poll()
        event, = self.events()
        for action in ["received","defer","verify","adopt","reject"]:
            with self.assertRaises(ValueError):
                self.decide(event,action)
        with self.assertRaises(ValueError):
            self.link(event,source="t3:ack")
        seq = self.decide(event,"defer",revisit="raw output is ready")
        self.poll()
        later, = self.events()
        self.assertEqual(later["key"],event["key"])
        self.assertEqual(later["disposition"],"defer")
        self.assertEqual(later["disposition_seq"],seq)
        with self.assertRaises(ValueError):
            self.decide(event,"verify",revisit="check source")
        self.decide(later,"verify",revisit="check source")
        self.m.call("handoff",to="second",reason="new provider")
        pending, = self.events()
        self.assertEqual((pending["key"],pending["disposition"]),(later["key"],"verify"))
        self.assertFalse(self.m.call("status")["eligible"])

    def test_disposition_needs_matching_current_evidence_and_does_not_grant_execution(self):
        self.child("one")
        self.child("two")
        self.poll()
        one,two = self.events()
        seq = self.link(one)
        with self.assertRaises(ValueError):
            self.decide(two,"adopt",evidence=seq)
        with self.assertRaises(ValueError):
            self.decide(one,"reject",evidence=seq)
        self.decide(one,"adopt",evidence=seq)
        no = self.link(two,kind="decision",text="excluded by current scope")
        with self.assertRaises(ValueError):
            self.decide(two,"reject",evidence=no)
        self.decide(two,"reject",evidence=no,reason="scope excludes this input")
        self.poll()
        self.assertFalse(self.events())
        self.assertFalse(self.m.call("status")["eligible"])
        with self.assertRaises(ValueError):
            self.decide(one,"adopt",evidence=seq)

    def test_bound_ack_and_delivery_cannot_replace_independent_verification(self):
        ticket = self.m.child()
        self.poll(ingest=True)
        event, = self.events()
        self.assertEqual((event["task"],event["delivery"]),("baseline","acknowledged"))
        before = self.m.call("status")
        with self.assertRaises(ValueError):
            self.decide(event,"adopt",evidence=before["cursor"]["seq"])
        with self.assertRaises(ValueError):
            self.link(event,task="baseline")
        self.m.call("verify",source="artifact",facts={"same_input":True},**ticket)
        after = self.m.call("status")
        self.decide(event,"adopt",evidence=after["cursor"]["seq"])
        self.assertFalse(self.events())
        self.assertEqual(after["eligible"],self.m.call("status")["eligible"])
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET completion_delivery_state='disposed'")
        self.poll(ingest=True)
        reopened, = self.events()
        self.assertEqual(reopened["status"],"unknown")
        self.assertEqual(reopened["key"],event["key"])
        self.assertGreater(reopened["version"],event["version"])
        with self.assertRaises(ValueError):
            self.decide(reopened,"adopt",evidence=after["cursor"]["seq"])

    def test_legacy_read_and_no_run_to_running(self):
        self.poll()
        with sqlite3.connect(self.m.ledger) as db:
            db.execute("DROP TABLE z_delegations")
            self.assertEqual(self.events(),[])
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='z_delegations'").fetchall())
        self.child("pending",None)
        self.poll()
        self.assertEqual([e["status"] for e in self.events()],["unknown"])
        self.m.turn(1,"working","pending","running")
        self.poll()
        self.assertEqual([e["status"] for e in self.events()],["running"])

    def test_handoff_keeps_local_lookup_not_raw_callback_content(self):
        self.child("private-child")
        self.poll()
        event, = self.events()
        for provider in ("codex","antigravity"):
            args = SimpleNamespace(**fixture.A,provider=provider,session="test",db=self.m.ledger,
                                   directory=self.m.root,parent="main")
            payload = dict(cwd=str(self.m.root),session_id="test",conversationId="test",
                           hook_event_name="UserPromptSubmit",hookEventName="PreInvocation",
                           prompt="继续",lastUserInput="继续")
            message = json.dumps(respond(args,payload),ensure_ascii=False)
            self.assertIn(event["ref"],message)
            self.assertNotIn("private-child",message)
            self.assertNotIn("PRIVATE CHILD RESULT",message)
            self.assertEqual(respond(args,payload),{})
        self.m.call("handoff",to="second",reason="new provider")
        self.assertEqual(select_delegations(self.m.call("resume")), [])
        lookup = self.m.call("resume")["delegation_sources"][event["key"]]
        self.assertEqual((lookup["parent_run"],lookup["thread"],lookup["run"]),
                         ("main1","private-child","private-child1"))

    def test_failure_to_deliver_and_new_assignment_cannot_reuse_prior_completion(self):
        self.child("one")
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET completion_delivery_state='failed'")
        self.poll()
        failed, = self.events()
        self.assertEqual(failed["status"],"failed")
        with self.m.db as db:
            db.execute(f"""UPDATE {P}subagents SET run_id='main2',
                       started_at=?,completion_delivery_state='delivered'""",
                       (_stamp(_now()+dt.timedelta(seconds=30)),))
        self.poll()
        self.assertCountEqual([e["status"] for e in self.events()],["failed","unknown"])
        for event in self.events():
            with self.assertRaises(ValueError):
                self.link(event)

    def test_new_counter_revokes_prior_adoption_basis(self):
        ticket = self.m.child()
        self.poll(ingest=True)
        event, = self.events()
        self.m.call("verify",source="first",facts={"same_input":True},**ticket)
        accepted = self.m.call("status")["cursor"]["seq"]
        self.m.call("verify",source="second",facts={"same_input":False},**ticket)
        with self.assertRaises(ValueError):
            self.decide(event,"adopt",evidence=accepted)
        self.decide(event,"reject",evidence=self.m.call("status")["cursor"]["seq"])
        self.assertFalse(self.m.call("status")["delegation_sources"])
        self.assertFalse(self.m.call("status")["eligible"])

    def test_corrected_delivery_reopens_the_linked_finding(self):
        self.child("one")
        self.poll()
        event, = self.events()
        self.decide(event,"adopt",evidence=self.link(event))
        finding, = self.m.call("status")["findings"]
        self.assertFalse(finding.get("needs_review"))
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET completion_delivery_state='failed'")
        self.poll()
        correction, = self.events()
        self.assertEqual((correction["status"],correction["key"]),("failed",event["key"]))
        self.assertTrue(self.m.call("status")["findings"][0]["needs_review"])
