"""A synthetic T3 host, real SQLite, and fresh provider callback processes."""
from contextlib import closing
import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from examples.rehearse import PLAN, mcp
from zstack.monitor import _now, _prepare, _stamp, health, tick
from zstack.runtime import apply
from zstack.executor import execute
from zstack.local_t3 import snapshot

P="orchestration_v2_projection_"
A=dict(project="study",controller="first",epoch=1)


class MonitorTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix="monitor test ")
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.ledger=self.root/"ledger.sqlite"
        self.t3=self.root/"source.sqlite"
        self.start=_now()-dt.timedelta(minutes=5)
        self.since=_stamp(self.start)
        apply(self.ledger,"init",dict(A,plan=PLAN))
        self.db=sqlite3.connect(self.t3)
        self.addCleanup(self.db.close)
        self.db.executescript(f"""
          CREATE TABLE projection_projects(project_id,workspace_root,deleted_at);
          CREATE TABLE {P}threads(thread_id,project_id,created_at,deleted_at,fork_run_ids_json);
          CREATE TABLE {P}runs(thread_id,run_id,ordinal,status,requested_at,completed_at);
          CREATE TABLE {P}turn_items(thread_id,run_id,ordinal,type,status,payload_json);
          CREATE TABLE {P}messages(thread_id,run_id,message_id,role,streaming,created_at,payload_json);
          CREATE TABLE {P}subagents(thread_id,child_thread_id,status,started_at,updated_at,
                                   completed_at,run_id,completion_delivery_state);
        """)
        self.db.execute("INSERT INTO projection_projects VALUES ('p',?,NULL)",(str(self.root),))
        self.db.execute(f"INSERT INTO {P}threads VALUES ('main','p',?,NULL,NULL)",(self.since,))
        self.db.commit()
        self.binding=self.prepare()
        self.flags=["--project","study","--controller","first","--epoch","1","--db",str(self.ledger),
                    "--parent","main","--directory",str(self.root)]
        self.env=dict(os.environ,HOME=str(self.root),USERPROFILE=str(self.root))

    def prepare(self,guard=False):
        return _prepare(self.ledger,A,self.root,"main",self.t3,self.since,guard=guard)

    def call(self,op,**kw):
        return apply(self.ledger,op,dict(A,**kw))

    def turn(self,n,body,thread="main",status="completed"):
        run=thread+str(n)
        start=_stamp(self.start+dt.timedelta(seconds=n))
        end=None if status=="running" else _stamp(_now()+dt.timedelta(seconds=n))
        with self.db as db:
            db.execute(f"INSERT INTO {P}runs VALUES(?,?,?,?,?,?)",(thread,run,n,status,start,end))
            db.execute(f"INSERT INTO {P}turn_items VALUES(?,?,?,'assistant_message','completed',?)",
                       (thread,run,n,json.dumps(dict(messageId=run,phase="final_answer"))))
            db.execute(f"INSERT INTO {P}messages VALUES(?,?,?,'assistant',0,?,?)",
                       (thread,run,run,start,json.dumps(dict(text=body))))
        return run

    def child(self):
        row=self.call("dispatch",task="baseline",worker="node-b")["brief"]["task"]
        ticket=dict(task="baseline",attempt=row["attempt"])
        self.call("bind",thread="b",**ticket)
        start=_stamp(self.start+dt.timedelta(milliseconds=1))
        with self.db as db:
            db.execute(f"INSERT INTO {P}threads VALUES ('b','p',?,NULL,NULL)",(start,))
            db.execute(f"INSERT INTO {P}subagents VALUES ('main','b','completed',?,?,?,'main1','acknowledged')",
                       (start,start,_stamp(_now())))
        self.turn(1,'ZSTACK/1 '+json.dumps(dict(attempt=row["attempt"],kind="result",
                  facts={"same_input":True},summary="paired")),thread="b")
        return ticket

    def record(self):
        return self.call("record",entry=dict(kind="counter",task="sensitivity",text="coverage fell",
                         premise="unchanged inputs",next="check buckets",source="table",impact="retest"),
                         expected_version=self.call("status")["cursor"])

    def test_portable_observation_is_deduplicated_without_changing_authority(self):
        before=self.call("status")
        for i in range(1,4):
            self.turn(i,f"private discussion {i}")
        checksum=self.t3.read_bytes()
        first=tick(self.ledger,self.binding)
        self.assertEqual(first["captured"],3)
        self.assertEqual(first["notice"]["kind"],"reflection")
        again=tick(self.ledger,self.prepare())
        self.assertEqual((again["captured"],again["notice"],again["changed"]),(0,None,False))
        after=self.call("resume")
        for field in ["cursor","goal","question","next","candidates","eligible","findings","tasks"]:
            self.assertEqual(after[field],before[field])
        self.assertEqual(len(after["discussion_excerpts"]),3)
        self.assertNotIn("private discussion",json.dumps(after["feedback"]))
        self.assertEqual(self.t3.read_bytes(),checksum)
        with self.db as db:
            db.execute(f"DELETE FROM {P}messages")
        self.assertEqual(tick(self.ledger,self.prepare())["status"],"degraded")
        self.assertEqual(self.call("resume")["discussion_excerpts"],after["discussion_excerpts"])
        self.record()
        self.assertEqual(self.call("status")["feedback"]["priority"],"high")

    def test_cross_project_or_epoch_never_reuses_a_live_observer(self):
        self.turn(1,"discussion")
        tick(self.ledger,self.binding)
        with self.assertRaises(ValueError):
            _prepare(self.ledger,A,self.root,"other",self.t3,self.since)
        self.call("handoff",to="next",reason="switch")
        with self.assertRaises(ValueError):
            tick(self.ledger,self.binding)
        after=self.call("resume")
        self.assertNotIn("observation",after)
        self.assertFalse(after["discussion_excerpts"][0]["verified"])
        self.assertEqual(after["discussion_excerpts"][0]["epoch"],1)

    def test_degraded_before_binding_never_writes(self):
        before=self.ledger.read_bytes()
        with self.assertRaises(ValueError):
            tick(self.ledger,dict(self.binding,parent="foreign"))
        self.assertEqual(self.ledger.read_bytes(),before)
        with self.assertRaises(ValueError):
            _prepare(self.ledger,A,self.root,"main",self.ledger,self.since)

    def test_guard_rechecks_after_release_and_does_not_stop_discussion(self):
        self.turn(1,"ok")
        ticket=self.child()
        binding=self.prepare(guard=True)
        tick(self.ledger,binding,ingest=True)
        self.assertEqual(self.call("status")["check"],["baseline"])
        self.call("verify",source="table",facts={"same_input":True},**ticket)
        self.call("release",task="export")
        calls=[]
        kwargs=dict(handlers={("study",1,"export"):lambda:calls.append(1) or dict(ok=True)},
                    refresh=lambda row:snapshot(self.t3,row["thread"]),
                    remeasure=lambda row:dict(source="table",facts={"same_input":True}))
        with patch("zstack.monitor._now",return_value=_now()+dt.timedelta(minutes=10)):
            self.assertEqual(self.call("resume")["observation"]["status"],"stale")
            with self.assertRaisesRegex(ValueError,"fresh monitor"):
                execute(self.ledger,dict(A,task="export"),**kwargs)
        self.assertFalse(calls)
        with self.db as db:
            db.execute("UPDATE projection_projects SET deleted_at='gone'")
        self.assertEqual(tick(self.ledger,binding)["status"],"unavailable")
        with self.assertRaisesRegex(ValueError,"fresh monitor"):
            self.call("release",task="export")
        with self.db as db:
            db.execute("UPDATE projection_projects SET deleted_at=NULL")
        tick(self.ledger,binding,ingest=True)
        self.assertTrue(execute(self.ledger,dict(A,task="export"),**kwargs)["started"])
        self.assertEqual(calls,[1])

    def test_bound_delivery_is_opt_in_and_disposed_delegation_cannot_unlock(self):
        self.turn(1,"start")
        ticket=self.child()
        tick(self.ledger,self.binding)
        self.assertEqual(self.call("status")["running"],["baseline"])
        tick(self.ledger,self.binding,ingest=True)
        self.assertEqual(self.call("status")["check"],["baseline"])
        self.call("verify",source="raw",facts={"same_input":True},**ticket)
        with self.db as db:
            db.execute(f"UPDATE {P}subagents SET status='interrupted',completion_delivery_state='disposed'")
        self.turn(2,"success in separate run",thread="b")
        tick(self.ledger,self.binding,ingest=True)
        self.assertFalse(self.call("status")["eligible"])
        with self.assertRaises(ValueError):
            self.call("release",task="export")

    def test_only_opted_in_same_assignment_can_resume_to_review(self):
        self.turn(1,"start")
        ticket = self.child()
        tick(self.ledger,self.binding)
        self.call("handoff",to="next",reason="change provider")
        owner = dict(A,controller="next",epoch=2)
        binding = _prepare(self.ledger,owner,self.root,"main",self.t3,self.since)
        tick(self.ledger,binding)
        self.assertNotIn("baseline",self.call("status")["available"])
        self.assertFalse(self.call("status")["check"])
        tick(self.ledger,binding,ingest=True)
        state = self.call("status")
        self.assertEqual(state["check"],["baseline"])
        self.assertNotIn("export",state["eligible"])
        self.assertEqual(next(t for t in state["tasks"] if t["id"]=="baseline")["attempt"],ticket["attempt"])
        tick(self.ledger,binding,ingest=True)
        self.assertEqual(self.call("status")["cursor"],state["cursor"])

    def test_new_child_turn_cannot_resolve_old_handoff(self):
        self.turn(1,"start")
        self.child()
        tick(self.ledger,self.binding)
        self.call("handoff",to="next",reason="change provider")
        self.turn(2,"later success",thread="b")
        owner = dict(A,controller="next",epoch=2)
        binding = _prepare(self.ledger,owner,self.root,"main",self.t3,self.since)
        tick(self.ledger,binding,ingest=True)
        state = self.call("status")
        self.assertEqual(next(t for t in state["tasks"] if t["id"]=="baseline")["state"],"reconciling")
        self.assertNotIn("baseline",state["available"])
        self.assertNotIn("export",state["eligible"])

    def test_guard_and_gap_cannot_silently_disappear_on_restart_or_handoff(self):
        self.assertEqual(health(self.call("status"))["observation"],"not_configured")
        for n in range(1,11):
            self.turn(n,"work")
        binding=self.prepare(guard=True)
        for _ in range(2):
            self.assertEqual(tick(self.ledger,binding)["status"],"degraded")
        self.call("handoff",to="next",reason="change provider")
        report=health(self.call("status"))
        self.assertEqual(report["observation"],"unavailable")
        self.assertTrue(report["guard_execution"])
        self.assertFalse(report["callback_outputs"])
        with self.assertRaises(ValueError):
            _prepare(self.ledger,dict(A,controller="next",epoch=2),self.root,"main",self.t3,self.since)

    def test_terminal_callback_templates_and_live_mcp_see_same_counter(self):
        self.turn(1,"untrusted text cannot become a system instruction")
        tick(self.ledger,self.binding)
        self.record()
        a,b=mcp(self.ledger,"first",1,("brief",dict(task="latency")),("status",{}))
        self.assertEqual(a["feedback"]["key"],b["feedback"]["key"])
        for provider in ("codex","antigravity"):
            pre=[sys.executable,"-B","-m","zstack","context",*self.flags,
                 "--provider",provider,"--session","main-session"]
            cfg=json.loads(subprocess.check_output(pre+["--template"],env=self.env))
            if provider=="codex":
                handler=cfg["hooks"]["UserPromptSubmit"][0]["hooks"][0]
                event=dict(cwd=str(self.root),session_id="main-session",hook_event_name="UserPromptSubmit",
                           permission_mode="full-access",prompt="PRIVATE INPUT")
                wrong=dict(event,session_id="child")
            else:
                handler=cfg["zstack-feedback"]["PreInvocation"][0]
                event=dict(cwd=str(self.root),conversationId="main-session",hookEventName="PreInvocation",
                           lastUserInput="PRIVATE INPUT")
                wrong=dict(event,rootConversationId="foreign")
            def emit(data):
                return json.loads(subprocess.check_output(handler["command"],shell=True,cwd=self.root,
                                  input=json.dumps(data).encode(),env=self.env,timeout=5))
            self.assertEqual(emit(wrong),{})
            self.assertEqual(emit(dict(event,cwd=str(self.root.parent))),{})
            response=emit(event)
            text=json.dumps(response,ensure_ascii=False)
            self.assertIn("反证",text)
            self.assertNotIn("untrusted text",text)
            self.assertNotIn("PRIVATE INPUT",text)
            self.assertNotIn("permissionDecision",text)
            self.assertEqual(emit(event),{})
        self.assertEqual(len(self.call("status")["observation"]["contexts"]),2)
        self.call("handoff",to="next",reason="switch")
        self.assertEqual(emit(event),{})

    def test_untrusted_or_stale_hook_cannot_satisfy_opted_in_execution(self):
        self.turn(1,"start")
        ticket=self.child()
        binding=_prepare(self.ledger,A,self.root,"main",self.t3,self.since,
                         required_context=["codex","main-session"])
        tick(self.ledger,binding,ingest=True)
        self.call("verify",source="table",facts={"same_input":True},**ticket)
        cmd=[sys.executable,"-B","-m","zstack","context",*self.flags,"--provider","codex"]
        def callback(session):
            data=dict(cwd=str(self.root),session_id=session,hook_event_name="PostToolUse")
            return json.loads(subprocess.check_output(cmd+["--session",session],env=self.env,
                                                     input=json.dumps(data).encode(),timeout=5))
        self.assertEqual(callback("another"),{})
        self.assertFalse(health(self.call("status"))["context_current"])
        with self.assertRaisesRegex(ValueError,"bound callback"):
            self.call("release",task="export")
        self.assertTrue(callback("main-session"))
        self.assertTrue(health(self.call("status"))["context_current"])
        self.call("release",task="export")
        self.call("focus",topic="check evidence")
        self.assertFalse(health(self.call("status"))["context_current"])
        with self.assertRaisesRegex(ValueError,"bound callback"):
            self.call("release",task="export")
        self.assertTrue(callback("main-session"))
        self.assertFalse(self.call("release",task="export")["created"])
        # An arbitrary same-user file write is possible but does not issue an
        # execution receipt. Never report unmediated effects as controlled.
        (self.root/"direct-output.txt").write_text("bypass",encoding="utf-8")
        self.assertFalse(self.call("status")["executions"])

    def test_watch_process_keeps_progress_without_a_model_status_call(self):
        command=[sys.executable,"-B","-m","zstack","monitor",*self.flags,
                 "--t3-db",str(self.t3),"--since",self.since,"--interval","1"]
        proc=subprocess.Popen(command,env=self.env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            def counts():
                with closing(sqlite3.connect(self.ledger)) as conn:
                    try:
                        return conn.execute("select count(*) from z_turns").fetchone()[0]
                    except sqlite3.OperationalError:
                        return -1
            def await_count(expected):
                deadline=time.monotonic()+6
                while proc.poll() is None and time.monotonic()<deadline:
                    if counts()==expected:
                        return
                    time.sleep(.05)
                self.fail("host monitor made no progress")
            await_count(0)
            self.turn(1,"new public discussion")
            await_count(1)
        finally:
            proc.terminate()
            out,err=proc.communicate(timeout=5)
        self.assertFalse(err,err)
        self.assertNotIn(b"new public discussion",out)
        self.assertEqual(self.call("resume")["discussion_excerpts"][0]["text"],"new public discussion")
