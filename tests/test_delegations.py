"""Synthetic T3 projection only. No credentials, network or provider processes."""
import datetime as dt
import json
import sqlite3
import unittest
from types import SimpleNamespace

import test_monitor as fixture
from test_monitor import P
from zstack.context import fingerprint, respond
from zstack.monitor import _stamp, _now, tick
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
        self.assertIn("委派待核",render(b))
        self.assertFalse(self.poll()["changed"])
        self.m.record()
        self.assertEqual(self.m.call("status")["feedback"]["priority"],"high")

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
