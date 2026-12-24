"""The automatic observer runs exclusively against a synthetic T3 projection."""
from contextlib import closing, redirect_stdout
from datetime import timedelta
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples.bundle import bundle
from examples.rehearse import PLAN
from zstack import auto, monitor
from zstack.project import activate
from zstack.runtime import apply


P = "orchestration_v2_projection_"


class AutoTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base/"study"
        self.root.mkdir()
        seed = self.base/"study.zip"
        bundle(dict(project="study", task="baseline", focus="核对分组", plan=PLAN, evidence={}),seed)
        activate(seed, self.root)
        self.db = self.root/".zstack"/"decision.sqlite"
        self.actor = dict(project="study", controller="host", epoch=1)
        self.t3 = self.base/"synthetic.sqlite"
        self.conn = sqlite3.connect(self.t3)
        self.addCleanup(self.conn.close)
        self.conn.executescript(f"""
            CREATE TABLE projection_projects(project_id,workspace_root,deleted_at);
            CREATE TABLE {P}threads(thread_id,project_id,created_at,deleted_at,fork_run_ids_json);
            CREATE TABLE {P}runs(thread_id,run_id,ordinal,status,requested_at,completed_at);
            CREATE TABLE {P}turn_items(thread_id,run_id,ordinal,type,status,payload_json);
            CREATE TABLE {P}messages(thread_id,run_id,message_id,role,streaming,created_at,payload_json);
            CREATE TABLE {P}subagents(thread_id,child_thread_id,status,started_at,updated_at,completed_at);
            INSERT INTO {P}threads VALUES ('main','p','2000-01-01T00:00:00Z',NULL,NULL);
        """)
        with self.conn:
            self.conn.execute("INSERT INTO projection_projects VALUES ('p',?,NULL)",(str(self.root),))
        self.flags = ["--directory",str(self.root),"--parent","main","--t3-db",str(self.t3)]

    def call(self, action, **kwargs):
        return apply(self.db,action,dict(self.actor,**kwargs))

    def invoke(self, code=0, *extra):
        proc = subprocess.run([sys.executable,"-B","-m","zstack.auto",*self.flags,"--once",*extra],
                              env=dict(os.environ, HOME=str(self.base), USERPROFILE=str(self.base)),
                              capture_output=True,timeout=10)
        self.assertEqual(proc.returncode,code,proc.stderr)
        self.assertEqual(proc.stderr,b"")
        self.assertNotIn(b"PRIVATE",proc.stdout)
        return json.loads(proc.stdout)

    def turn(self, n, at):
        m = f"m{n}"
        with self.conn as db:
            db.execute(f"INSERT INTO {P}runs VALUES('main',?,?,'completed',?,?)",(m,n,at,at))
            db.execute(f"INSERT INTO {P}turn_items VALUES('main',?,?,'assistant_message','completed',?)",
                       (m,n,json.dumps(dict(messageId=m,phase="final_answer"))))
            db.execute(f"INSERT INTO {P}messages VALUES('main',?,?,'assistant',0,?,?)",
                       (m,m,at,json.dumps(dict(text=f"PRIVATE discussion {n}"))))

    def test_first_enrollment_excludes_history_and_reuses_real_actor_and_window(self):
        self.call("handoff", to="another", reason="switch")
        self.actor.update(controller="another", epoch=2)
        self.turn(1,"2001-01-01T00:00:00Z")
        before = self.call("status")
        self.assertEqual(self.invoke(),dict(status="ok",captured=0,children=0))
        db, binding = auto.prepare(self.root,"main")
        self.assertEqual(db,self.db)
        for field,value in self.actor.items():
            self.assertEqual(binding[field],value)
        at = monitor._stamp(monitor._now()+timedelta(seconds=1))
        self.turn(2,at)
        with self.conn as c:
            c.execute(f"INSERT INTO {P}threads VALUES ('worker','p',?,NULL,NULL)",(at,))
            c.execute(f"INSERT INTO {P}subagents VALUES ('main','worker','running',?,?,NULL)",(at,at))
        checksum = self.t3.read_bytes()
        self.assertEqual(self.invoke(),dict(status="ok",captured=1,children=1))
        self.assertEqual(self.invoke()["captured"],0)
        self.assertEqual(auto.prepare(self.root,"main",self.t3)[1],binding)
        self.assertEqual(self.t3.read_bytes(),checksum)
        after = self.call("resume")
        self.assertEqual([r["text"] for r in after["discussion_excerpts"]],["PRIVATE discussion 2"])
        for field in ("cursor","tasks","findings","eligible","decisions","candidates"):
            self.assertEqual(before[field],after[field])

    def test_no_initial_write_for_wrong_parent_or_legacy_project(self):
        before = self.db.read_bytes()
        self.assertEqual(auto.feedback(self.root,"main"),"")
        self.assertEqual(self.invoke(1,"--parent","PRIVATE foreign")["status"],"unavailable")
        with self.conn as db:
            db.execute(f"INSERT INTO {P}subagents VALUES ('external','main',NULL,NULL,NULL,NULL)")
        self.assertEqual(self.invoke(1)["status"],"unavailable")
        cfg = self.db.with_name("settings.json")
        cfg.write_text('{"project":"study"}',encoding="utf-8")
        self.assertEqual(self.invoke(2)["status"],"stopped")
        self.assertEqual(self.db.read_bytes(),before)

    def test_cli_retries_initial_outage_recovers_after_disconnect_and_stops_on_handoff(self):
        def connected(value):
            with self.conn as db:
                db.execute("UPDATE projection_projects SET deleted_at=?",(None if value else "gone",))
        connected(False)
        def cycle(seconds):
            self.assertEqual(seconds,15)
            if wait.call_count == 1:
                self.assertNotIn("observation",self.call("status"))
                connected(True)
            elif wait.call_count == 2:
                connected(False)
            elif wait.call_count == 3:
                self.assertIn("观测不完整",auto.feedback(self.root,"main"))
                connected(True)
            elif wait.call_count == 4:
                self.call("handoff",to="next",reason="transfer")
            else:
                self.fail("old monitor followed a new epoch")
        output = io.StringIO()
        with redirect_stdout(output), patch("zstack.auto.time.sleep",side_effect=cycle) as wait:
            self.assertEqual(auto.main(self.flags),2)
        self.assertEqual([json.loads(line)["status"] for line in output.getvalue().splitlines()],
                         ["unavailable","ok","unavailable","ok","stopped"])
        self.assertEqual(auto.feedback(self.root,"main"),"")
        self.assertNotIn("observation",self.call("status"))

        # A process manager restarting the old command must not inherit the new epoch.
        self.assertEqual(self.invoke(2)["status"],"stopped")
        new = dict(self.actor, controller="next", epoch=2)
        explicit = monitor._prepare(self.db,new,self.root,"main",self.t3,None)
        monitor.tick(self.db,explicit)
        self.assertEqual(self.invoke()["status"],"ok")
        self.assertEqual(auto.feedback(self.root,"main",epoch=1),"")

    def test_rollback_and_ambiguous_settings_disable_observation(self):
        db, binding = auto.prepare(self.root,"main",self.t3)
        auto._poll(db,binding,15)
        before = self.db.read_bytes()
        cfg = self.db.with_name("settings.json")
        for data in ('{"project":"study"}','{"project":"study","capture":null,"capture":"local-v1"}'):
            cfg.write_text(data,encoding="utf-8")
            with self.assertRaises(ValueError):
                auto._poll(db,binding,15)
            self.assertEqual(auto.feedback(self.root,"main"),"")
            self.assertEqual(self.db.read_bytes(),before)

    def test_existing_guard_and_context_requirement_cannot_be_relaxed_or_satisfied(self):
        original = monitor._prepare(self.db,self.actor,self.root,"main",self.t3,None,
                                    required_context=["codex","private-session"])
        monitor.tick(self.db,original,interval=10)
        self.invoke(0,"--interval","200")
        self.assertEqual(auto.prepare(self.root,"main")[1],original)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT ttl FROM z_watch").fetchone()[0],45)
        self.assertTrue(auto.feedback(self.root,"main"))
        obs = self.call("status")["observation"]
        self.assertTrue(obs["guard_execution"])
        self.assertFalse(obs["context_current"])
        self.assertEqual(obs["contexts"],[])
        self.call("handoff",to="other",reason="rotate")
        self.assertEqual(self.invoke(2)["status"],"stopped")

    def test_context_contains_only_current_trusted_fields_and_fixed_risks(self):
        self.invoke()
        self.turn(1,monitor._stamp(monitor._now()+timedelta(seconds=1)))
        self.call("propose",parent="baseline",title="PRIVATE proposal",expected="bigger")
        self.call("note",entry=dict(finding="PRIVATE candidate",next="PRIVATE candidate step"),
                  expected_version=self.call("status")["cursor"])
        self.call("record",entry=dict(kind="counter",task="baseline",text="PRIVATE text",
                  premise="PRIVATE input",source="PRIVATE source",impact="PRIVATE impact",next="检查输入"),
                  expected_version=self.call("status")["cursor"])
        self.invoke()
        before = self.db.read_bytes()
        self.assertEqual(auto.feedback(self.root,"other"),"")
        self.assertEqual(auto.feedback(self.root,"main",epoch=2),"")
        self.assertEqual(auto.feedback(self.root,"main",epoch=True),"")
        text = auto.feedback(self.root,"main",epoch=1)
        for value in (PLAN["goal"],PLAN["question"],"检查输入","反证"):
            self.assertIn(value,text)
        self.assertNotIn("PRIVATE",text)
        self.assertLessEqual(len(text),220)
        self.assertEqual(self.db.read_bytes(),before)
