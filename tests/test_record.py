"""Offline project handoff guarantees, including both sides of the CLI boundary."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from examples.bundle import bundle
from examples.rehearse import PLAN, mcp
from zstack.executor import execute
from zstack.project import activate, capture, read
from zstack.runtime import apply


class RecordTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name).resolve()
        self.workspace = self.root/"study"
        self.workspace.mkdir()
        spec = dict(project="study", task="sensitivity", focus="look at query overlap",
                    evidence={"sample":"one"}, plan=PLAN)
        bundle(spec,self.root/"seed.zip")
        activate(self.root/"seed.zip", self.workspace)
        self.folder = self.workspace/".zstack"
        self.package = self.folder/"v10.pyz"
        self.db = self.folder/"decision.sqlite"
        self.binding = dict(controller="host",epoch=1,project="study")

    def call(self,op,**kwargs):
        return apply(self.db, op, dict(self.binding,**kwargs))

    def snapshot(self,**kw):
        return read(self.package,t3=self.root/"missing",**kw)

    def memo(self, kind, **extra):
        entry=dict(kind=kind, text="a conclusion",source="report/table-3",
                   impact="affects one branch",next="check coverage")
        return self.call("record",entry=dict(entry,**extra),expected_version=self.snapshot()["cursor"])

    def start(self):
        row = self.call("dispatch",task="baseline",worker="node-b")["brief"]["task"]
        self.ticket = dict(task="baseline",attempt=row["attempt"])
        self.call("bind",thread="b",**self.ticket)
        self.facts = {"same_input":True}
        data = dict(kind="result",attempt=row["attempt"],facts=self.facts,summary="paired")
        self.page = dict(thread=dict(threadId="b",status="completed"), hasMore=False,
                         items=[dict(type="assistant_message",position=1,status="completed",
                                     text="ZSTACK/1 "+json.dumps(data))])

    def accept(self):
        self.start()
        self.call("ingest",snapshot=self.page,**self.ticket)
        self.call("verify",facts=self.facts,source="samples",**self.ticket)

    def test_default_task_cannot_hide_other_work(self):
        initial=self.snapshot()
        self.assertEqual(initial["comparison"],{})
        self.assertEqual(initial["supports"],["expand"])
        self.start()
        self.assertEqual(self.snapshot()["running"],["baseline"])
        self.call("ingest",snapshot=self.page,**self.ticket)
        self.call("propose",parent="latency",title="diagnostic",expected="variance")
        self.call("handoff",to="new",reason="switch client")
        cold=self.snapshot()
        self.assertEqual(cold["task"],initial["task"])
        self.assertEqual(cold["check"],["baseline"])
        self.assertEqual(cold["parked"][0]["title"],"diagnostic")
        self.assertEqual(cold["handoff"],dict(previous="host",reason="switch client"))
        self.assertEqual(cold["controller"],"new")
        self.assertEqual(cold["evidence"],initial["evidence"])
        self.assertEqual(self.snapshot(task="baseline")["check"],["baseline"])

    def test_counters_remain_visible_resolution_is_explicit_and_scoped(self):
        self.accept()
        self.memo("finding",task="sensitivity")
        counter=self.memo("counter",task="sensitivity",premise="same sample",text="x"*700)
        self.memo("question",text="Which corpus?")
        for i in range(8):
            self.memo("decision",text=str(i))
        state=self.snapshot()
        self.assertEqual(len(state["counters"][0]["text"]),700)
        self.assertTrue(state["findings"][0]["needs_review"])
        self.assertEqual(state["decisions_needed"][0]["text"],"Which corpus?")
        self.assertIn("expand",state["blocked"])
        self.assertNotIn("sensitivity",state["available"])
        self.assertNotIn("workers",self.call("brief",task="sensitivity")["task"])
        with self.assertRaises(ValueError):
            self.call("dispatch",task="sensitivity",worker="node-a")
        with self.assertRaises(ValueError):
            self.memo("resolve",target=counter["cursor"]["seq"],task="sensitivity")
        self.assertEqual(state["eligible"],["export"])
        self.assertEqual(state["next"],"check coverage")
        with self.assertRaises(ValueError):
            self.memo("resolve",target=counter["cursor"]["seq"],task="baseline")
        with self.assertRaises(ValueError):
            self.memo("resolve",target=counter["cursor"]["seq"],task="sensitivity",source="T3:raw")
        self.memo("resolve",target=counter["cursor"]["seq"],task="sensitivity",source="input/v2")
        self.assertEqual(self.snapshot()["counters"],[])
        self.assertEqual(self.snapshot()["eligible"],["export"])

    def test_outstanding_challenge_blocks_signed_order_and_does_not_undo_receipt(self):
        self.accept()
        self.call("release",task="export")
        self.assertEqual(self.snapshot()["issued"],["export"])
        counter=self.memo("counter",task="baseline",premise="same input")
        calls=[]
        def run():
            return execute(self.db,dict(self.binding,task="export"),refresh=lambda row:self.page,
                           remeasure=lambda row:dict(source="samples",facts=self.facts),
                           handlers={("study",1,"export"):lambda:calls.append(1) or {"rows":3}})
        with self.assertRaises(ValueError):
            self.call("release",task="export")
        with self.assertRaises(ValueError):
            run()
        self.assertEqual(calls,[])
        self.memo("resolve",task="baseline",target=counter["cursor"]["seq"],source="input/v2")
        self.assertTrue(run()["started"])
        self.memo("counter",task="baseline",premise="same input")
        self.assertFalse(run()["started"])
        state=self.snapshot()
        self.assertEqual(state["executions"][0]["receipt"],{"rows":3})
        self.assertEqual(state["issued"],[])
        self.assertEqual(calls,[1])
        self.assertIn("export",state["blocked"])
        self.call("revise",plan=PLAN,reason="revisit assumptions")
        state=self.snapshot()
        self.assertEqual(state["executions"][0]["revision"],1)
        self.assertEqual(state["counters"][0]["revision"],1)
        self.assertEqual(state["revision"],2)
        self.assertEqual(state["evidence"],{})
        self.assertIn("evidence_warning",state)

    def test_concurrent_stale_branch_cannot_overwrite_any_change(self):
        cursor=self.snapshot()["cursor"]
        def write(i):
            try:
                capture(self.package,dict(expected_version=cursor,entry=dict(finding=str(i),next="n")))
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(write,range(2))),1)
        result=self.snapshot()
        self.assertEqual(len(result["candidates"]),1)
        self.assertEqual(result["findings"],[])
        self.assertEqual(result["cursor"]["seq"],cursor["seq"]+1)
        self.call("handoff",to="other",reason="switch")
        with self.assertRaises(ValueError):
            capture(self.package,dict(expected_version=result["cursor"],entry=dict(finding="x",next="n")))

    def test_note_does_not_become_a_fact_or_public_protocol(self):
        for f in ("AGENTS.md","GEMINI.md"):
            rules=(self.workspace/f).read_text(encoding="utf-8")
            self.assertIn("主控答复不附",rules)
            self.assertNotIn("ZSTACK/3", rules)
            self.assertNotIn("停用旧",rules)
        cur=self.snapshot()["cursor"]
        entry=dict(finding="private candidate "*40,next="new question",task="baseline")
        for addition in (dict(kind="decision"),dict(verified=True),dict(execution={"stage":"finished"}),
                         dict(scope="any"),dict(methods=["made-up"]),dict(comparison={"online":["x"]})):
            with self.assertRaises(ValueError):
                capture(self.package,dict(expected_version=cur,entry=dict(entry,**addition)))
        self.assertEqual(self.snapshot()["cursor"],cur)
        run=subprocess.run([sys.executable,"-I","-S","-B",str(self.package),"note","-"],
                           input=json.dumps(dict(expected_version=cur,entry=entry)),capture_output=True,
                           cwd=self.root,text=True,timeout=10)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual(json.loads(run.stdout),dict(candidate=cur["seq"]+1,verified=False))
        self.assertNotIn("private candidate",run.stdout+run.stderr)
        after=self.snapshot()
        self.assertNotIn("protocol",after)
        self.assertEqual(after["findings"],[])
        self.assertEqual(after["executions"],[])
        self.assertEqual(after["eligible"],[])
        self.assertEqual(after["candidates"][0]["finding"],entry["finding"])
        self.memo("finding",task="baseline",candidate=cur["seq"]+1)
        self.assertFalse(self.snapshot()["candidates"])
        self.assertEqual(self.snapshot()["findings"][0]["source"],"report/table-3")

    def test_update_is_atomic_and_retains_prior_interpretations(self):
        self.memo("finding",text="prior")
        self.memo("counter",task="sensitivity",premise="prior settings")
        prior=self.snapshot()
        plan=deepcopy(PLAN)
        plan["tasks"]=plan["tasks"][1:3]
        plan["question"]="new question"
        data=dict(expected_version=prior["cursor"],plan=plan,reason="change inputs",focus="re-evaluate",
                  evidence={"sample":"two"},source="batch-2")
        with self.assertRaises(ValueError):
            self.call("update",task="wrong",**data)
        self.assertEqual(self.snapshot(),prior)
        self.call("update",task="baseline",**data)
        current=self.snapshot()
        self.assertEqual(current["evidence"],data["evidence"])
        self.assertEqual(current["question"],plan["question"])
        self.assertEqual(current["task"]["id"],"baseline")
        self.assertEqual(current["revision"],2)
        self.assertEqual(current["findings"],[])
        self.assertEqual(current["counters"],prior["counters"])
        self.assertIn("prior",[e["detail"].get("text") for e in self.call("history")["events"]])
        self.assertEqual((self.root/"seed.zip").read_bytes(),self.package.read_bytes())

    def test_after_handoff_closed_late_issue_stays_closed_without_losing_history(self):
        self.start()
        self.call("handoff",to="new",reason="switch")
        self.binding.update(controller="new",epoch=2)
        content=dict(kind="counter",attempt=self.ticket["attempt"],summary="correction",facts={})
        self.page["items"][0]["text"]="ZSTACK/1 "+json.dumps(content)
        self.call("ingest",snapshot=self.page,**self.ticket)
        review=self.snapshot()["late_counters"][0]
        self.assertEqual(review["epoch"],1)
        self.call("revise",reason="new run",plan=PLAN)
        self.binding.update(epoch=3)
        self.assertEqual(self.snapshot()["late_counters"],[review])
        self.memo("resolve",task="baseline",target=review["seq"],source="independent/rows")
        self.assertEqual(self.snapshot()["late_counters"],[])
        self.assertIn("late_counter",[r["kind"] for r in self.call("history")["events"]])

    def test_cold_mcp_and_portable_read_after_real_host_cli_write(self):
        a,=mcp(self.db,"host",1,("status",{}))
        self.assertEqual(a["cursor"],self.snapshot()["cursor"])
        payload=dict(controller="host",epoch=1,expected_version=a["cursor"],
                     entry=dict(kind="decision",text="preserve pairing",source="policy",
                                impact="inference limited",next="which rows?"))
        result=subprocess.run([sys.executable,"-B","-m","zstack","call","record",
                               "--project","study","--db",str(self.db)],
                              input=json.dumps(payload).encode(),capture_output=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.call("handoff",to="second",reason="same project")
        b,=mcp(self.db,"second",2,("status",{}))
        project=self.snapshot()
        self.assertEqual(b["next"],"which rows?")
        self.assertEqual(b["decisions"][0]["text"],"preserve pairing")
        for field in ("goal","question","scope","cursor","next","decisions","tasks","handoff"):
            self.assertEqual(project[field],b[field])

    def test_no_snapshot_replacement_under_active_work(self):
        self.start()
        before=self.snapshot()
        with self.assertRaises(ValueError):
            self.call("update",plan=PLAN,reason="replace",source="data",task="sensitivity",
                      evidence={},expected_version=before["cursor"])
        self.assertEqual(self.snapshot(),before)

    def test_portable_and_host_read_same_state_without_creating_files(self):
        self.memo("decision",text="preserve scope")
        before={p.name:p.read_bytes() for p in self.folder.iterdir()}
        env=dict(os.environ,HOME=str(self.root),USERPROFILE=str(self.root))
        def invoke(*args,code=0):
            p=subprocess.run([sys.executable,"-B",*args],capture_output=True,env=env,timeout=10)
            self.assertEqual(p.returncode,code,p.stderr)
            return json.loads(p.stdout)
        a=invoke(str(self.package),"resume")
        b=invoke("-m","zstack","resume","--db",str(self.db),"--project","study","--json")
        for k in ("tasks","evidence","decisions","cursor","next","hypothesis","supports"):
            self.assertEqual(a[k],b[k])
        self.assertNotIn("protocol",a)
        self.assertFalse(invoke(str(self.package),"check","absent",code=2)["allowed"])
        self.assertEqual(invoke(str(self.package),"doctor")["journal"],"unavailable")
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.folder.iterdir()})

    def test_ledger_read_does_not_create_wal_sidecars(self):
        conn=sqlite3.connect(self.db)
        try:
            self.assertEqual(conn.execute("PRAGMA journal_mode=WAL").fetchone()[0],"wal")
        finally:
            conn.close()
        before=set(self.folder.iterdir())
        with self.assertRaisesRegex(ValueError,"sidecars"):
            self.snapshot()
        self.assertEqual(set(self.folder.iterdir()),before)
