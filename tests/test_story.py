"""The acceptance unit is a research decision, not just a transport acknowledgement."""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from examples.rehearse import PLAN, rehearse, mcp
from zstack.runtime import apply


class StoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = self.folder / "ledger.db"

    def test_cold_restart_mcp_handoff_unreported_failure_and_independent_work(self):
        result = rehearse(self.folder)
        self.assertEqual(result["expansion_calls"], 0)
        self.assertEqual(result["export_files"], 1)
        self.assertIn(PLAN["goal"],result["resume"])
        self.assertIn(PLAN["tasks"][0]["if_held"],result["resume"])
        self.assertEqual(result["completion_without_receipt"],"missing")
        self.assertEqual(result["previous_controller"],"stale")

    def call(self, action, **payload):
        return apply(self.db,action,dict(project="study",controller="first",epoch=1,**payload))

    def test_focus_is_not_a_goal_change_and_revision_needs_explicit_reason(self):
        self.call("init",plan=PLAN)
        self.call("focus",topic="核对同义词表")
        result, = mcp(self.db,"first",1,("status",{}))
        self.assertEqual((result["goal"],result["focus"]),(PLAN["goal"],"核对同义词表"))
        self.assertEqual(self.call("focus",topic=None)["goal"],PLAN["goal"])
        with self.assertRaises(ValueError):
            self.call("revise",plan=PLAN)
        old=self.call("dispatch",task="baseline",worker="node-c")["brief"]["task"]["attempt"]
        state=self.call("revise",plan=PLAN,reason="更换输入样本，重新取证")
        self.assertEqual((state["revision"],state["epoch"]),(2,2))
        with self.assertRaises(ValueError):
            self.call("dispatch",task="baseline",worker="node-c")
        self.assertEqual(self.call("ingest",task="baseline",attempt=old,snapshot={})["state"],"stale")
        history=self.call("history")["events"]
        self.assertEqual([h["kind"] for h in history][-2:],["retired","revised"])

    def test_bad_graph_does_not_partially_replace_plan(self):
        self.call("init",plan=PLAN)
        for deps in (["unknown"],["sensitivity"],["expand"]):
            other=deepcopy(PLAN)
            other["tasks"][0]["requires"]=deps
            with self.assertRaises(ValueError):
                self.call("revise",reason="review",plan=other)
        self.assertEqual(len(self.call("history")["events"]),1)

    def test_bool_is_not_one_and_success_requires_separate_matching_evidence(self):
        self.call("init",plan=PLAN)
        def report(worker,value,position):
            attempt=self.call("dispatch",task="baseline",worker=worker)["brief"]["task"]["attempt"]
            d=dict(attempt=attempt,task="baseline")
            self.call("bind",thread="demo",**d)
            claim=dict(attempt=attempt,kind="result",summary="test",facts={"same_input":value})
            snap=dict(thread=dict(threadId="demo",status="completed"),hasMore=False,
                      items=[dict(type="assistant_message",status="completed",position=position,
                                  text="ZSTACK/1 "+json.dumps(claim))])
            return d,self.call("ingest",snapshot=snap,**d)["task"]["state"]
        self.assertEqual(report("node-b",1,1)[1],"missing")
        d,state=report("node-c",True,2)
        self.assertEqual(state,"review")
        with self.assertRaises(ValueError):
            self.call("release",task="export")
        self.assertEqual(self.call("verify",source="raw",facts={"same_input":False},**d)["state"],"held")
        with self.assertRaises(ValueError):
            self.call("release",task="export")

    def test_two_reports_in_one_reply_never_erase_negative_evidence(self):
        self.call("init",plan=PLAN)
        attempt=self.call("dispatch",task="baseline",worker="node-b")["brief"]["task"]["attempt"]
        self.call("bind",task="baseline",thread="demo",attempt=attempt)
        lines=["ZSTACK/1 "+json.dumps(dict(attempt=attempt,kind=kind,summary="observed",
                                          facts={"same_input":kind=="result"}))
               for kind in ("counter","result")]
        snap=dict(thread=dict(threadId="demo",status="completed"),hasMore=False,
                  items=[dict(type="assistant_message",position=1,status="completed",text="\n".join(lines))])
        for expected in (2,0):
            res=self.call("ingest",task="baseline",attempt=attempt,snapshot=snap)
            self.assertEqual(res["received"],expected)
            self.assertEqual(res["task"]["state"],"held")
        with self.assertRaises(ValueError):
            self.call("release",task="export")

    def test_unknown_schema_never_downgraded(self):
        self.call("init",plan=PLAN)
        db=sqlite3.connect(self.db)
        self.addCleanup(db.close)
        db.execute("PRAGMA user_version=2")
        with self.assertRaises(ValueError):
            self.call("init",plan=PLAN)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],2)
