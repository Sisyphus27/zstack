"""Bound native T3 user inputs and automatic wakes on a temporary projection."""
from contextlib import closing
import json
import sqlite3
import subprocess
import sys
import unittest

import test_daily as fixture
from test_daily import P
from zstack.local_t3 import callback_origin
from zstack.project import read


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.d = fixture.DailyTests()
        self.addCleanup(self.d.doCleanups)
        self.d.setUp()
        self.d.thread(provider="antigravity")
        self.archive = self.d.db.with_name("v10.pyz")
        with self.d.conn as conn:
            for column in ("provider", "provider_thread_id", "payload_json"):
                conn.execute(f"ALTER TABLE {P}runs ADD COLUMN {column} TEXT")
        self.d.cli("watch", first=True)

    def cli(self,*argv,cwd=None,code=0):
        result=subprocess.run([sys.executable,"-I","-S","-B",str(self.archive),*argv],
                              cwd=cwd or self.d.root,env=self.d.env,capture_output=True,timeout=10)
        self.assertEqual(result.returncode,code,result.stderr)
        return json.loads(result.stdout)

    def run_input(self, n, text, *, provider="antigravity", thread="main",
                  active="active-main", phase="running", **overrides):
        when = f"2026-01-01T00:01:{n:02d}Z"
        run, message = f"r{n}", f"u{n}"
        body = dict(threadId=thread, runId=run, id=message, role="user", streaming=False,
                    creationSource="web", createdBy="user", text=text)
        body.update(overrides)
        with self.d.conn as db:
            db.execute(f"INSERT INTO {P}runs VALUES(?,?,?,?,?,?,?,?,?)",
                       (thread, run, n, phase, when, None if phase=="running" else when,
                        provider, active, json.dumps(dict(userMessageId=message))))
            db.execute(f"INSERT INTO {P}messages VALUES(?,?,?,'user',0,?,?)",
                       (thread, run, message, when, json.dumps(body)))

    def finish(self, n, answer=None):
        run, message = f"r{n}", f"a{n}"
        with self.d.conn as db:
            db.execute(f"UPDATE {P}runs SET status='completed',completed_at=requested_at WHERE run_id=?", (run,))
            if answer:
                body = dict(threadId="main",runId=run,role="assistant",streaming=False,
                            id=message,text=answer,creationSource="provider")
                db.execute(f"INSERT INTO {P}turn_items VALUES ('main',?,1,'assistant_message','completed',?)",
                           (run,json.dumps(dict(messageId=message,phase="final_answer"))))
                db.execute(f"INSERT INTO {P}messages VALUES ('main',?,?,'assistant',0,?,?)",
                           (run,message,f"2026-01-01T00:01:{n:02d}Z",json.dumps(body)))

    def test_server_wakes_and_native_provider_switch_preserve_human_correction(self):
        d = self.d
        cursor = d.call("status")["cursor"]
        instruction = "只读核查 PRIVATE-human，如果是旧版就先不管"
        self.run_input(1, instruction)
        self.assertTrue(d.hook("antigravity",lastUserInput=instruction))
        self.finish(1)
        for n in range(2, 15):
            wake = "请执行 PRIVATE-server"
            self.run_input(n, wake, creationSource="server")
            d.hook("antigravity",lastUserInput=wake)
            state = d.call("status")
            self.assertEqual(state["observation"]["parent"]["run"], f"r{n}")
            self.assertEqual(state["request"]["mode"], "automatic")
            self.assertNotIn("ref", state["request"])
            self.finish(n)
        with d.conn as db:
            ref = dict(nativeThreadRef=dict(driver="codex",nativeId="second-native",strength="strong"))
            db.execute(f"UPDATE {P}threads SET active_provider_thread_id='second' WHERE thread_id='main'")
            db.execute(f"INSERT INTO {P}provider_threads VALUES ('main','second','instance','codex','codex','other',?)",
                       (json.dumps(ref),))
        self.run_input(15, "继续", provider="codex", active="second")
        self.assertFalse(d.hook("antigravity",lastUserInput="请执行"))
        self.assertFalse(d.hook(session="other",prompt="继续"))
        before = d.t3.read_bytes()
        event = dict(session="second-native",turn_id="c15",prompt="继续")
        hook = d.hook(**event)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("命中即停止",hook)
        self.assertIn("只读审查",hook)
        self.assertFalse(d.hook(**event))
        ledger = d.db.read_bytes()
        self.assertNotIn(b"PRIVATE-human",ledger)
        self.assertNotIn(b"PRIVATE-server",ledger)
        result = self.cli("resume")
        self.assertEqual(result["cursor"],cursor)
        self.assertEqual(result["working"]["source_status"],"ok")
        item, = result["working"]["inputs"]
        self.assertEqual((item["turn"],item["quote"],item["verified"]),(1,instruction,False))
        self.assertEqual(result["request"]["mode"],"resume")
        self.assertFalse(result["available"])
        self.assertEqual(d.t3.read_bytes(),before)
        self.assertEqual(d.db.read_bytes(),ledger)
        self.assertNotIn(b"PRIVATE-human",d.db.read_bytes())

    def test_input_identity_and_freshness_before_and_after_projection(self):
        d = self.d
        text = "请执行 PRIVATE-intent"
        d.hook("antigravity",lastUserInput=text)
        self.assertEqual(d.call("status")["request"]["mode"],"unknown")
        self.run_input(1,text)
        d.hook("antigravity",lastUserInput="现在部署")
        self.assertEqual(d.call("status")["request"]["mode"],"unknown")
        d.hook("antigravity",lastUserInput=text)
        self.assertEqual(d.call("status")["request"]["mode"],"execute")
        self.finish(1)
        d.hook("antigravity",lastUserInput=text)
        self.assertEqual(d.call("status")["request"]["mode"],"unknown")
        self.assertNotIn("ref",d.call("status")["request"])
        self.assertNotIn(b"PRIVATE-intent",d.db.read_bytes())

    def test_forged_role_unlinked_payload_and_ambiguous_run_cannot_supply_user_text(self):
        text = "请执行 PRIVATE-fake"
        cases = [("automatic",dict(creationSource="mcp")),("automatic",dict(senderThreadId="child")),
                 ("automatic",dict(createdBy="agent")),("unknown",dict(creationSource="unknown")),
                 ("unknown",dict(threadId="foreign")),("unknown",dict(runId="other")),
                 ("unknown",dict(id="other")),("unknown",dict(role="assistant")),
                 ("unknown",dict(streaming=True)),("unknown",dict(truncated=True))]
        for n,(origin,changes) in enumerate(cases,1):
            with self.subTest(changes=changes):
                self.run_input(n,text,**changes)
                self.assertEqual(callback_origin(self.d.conn,"main","antigravity",text),origin)
                self.finish(n)
        self.run_input(11,text,active="retired")
        self.assertEqual(callback_origin(self.d.conn,"main","antigravity",text),"unknown")
        self.run_input(12,text)
        with self.d.conn as db:
            db.execute(f"UPDATE {P}runs SET ordinal=12 WHERE run_id='r11'")
        self.assertEqual(callback_origin(self.d.conn,"main","antigravity",text),"unknown")
        self.assertFalse(self.cli("resume")["working"]["inputs"])

    def test_missing_native_reference_never_falls_back_to_other_user_messages(self):
        d = self.d
        d.thread("sibling",native="other-native")
        self.run_input(1,"请执行 PRIVATE-sibling",thread="sibling",phase="completed")
        text="请执行 PRIVATE-unlinked"
        self.run_input(2,text)
        with d.conn as db:
            db.execute(f"UPDATE {P}runs SET payload_json=? WHERE run_id='r2'",
                       (json.dumps(dict(userMessageId="u1")),))
        d.hook("antigravity",lastUserInput=text)
        self.assertEqual(d.call("status")["request"]["mode"],"unknown")
        self.finish(2)
        self.assertFalse(self.cli("resume")["working"]["inputs"])

    def test_corrupt_input_cannot_keep_a_previous_execution_request(self):
        d = self.d
        self.run_input(1,"请执行第一项")
        d.hook("antigravity",lastUserInput="请执行第一项")
        self.assertIn("ref",d.call("status")["request"])
        self.finish(1)
        self.run_input(2,"暂停")
        with d.conn as db:
            db.execute(f"UPDATE {P}messages SET payload_json=? WHERE message_id='u2'", ("{",))
        d.hook("antigravity",lastUserInput="暂停")
        request=d.call("status")["request"]
        self.assertEqual(request["mode"],"unknown")
        self.assertNotIn("ref",request)
        self.finish(2)
        self.run_input(3,"这条也有损坏",phase="completed")
        with d.conn as db:
            db.execute(f"UPDATE {P}runs SET payload_json=? WHERE run_id='r3'", ("{",))
        self.run_input(4,"请只读审查")
        self.assertEqual(callback_origin(d.conn,"main","antigravity","请只读审查"),"user")
        self.finish(4)
        working=self.cli("resume")["working"]
        self.assertEqual(working["source_status"],"incomplete")
        self.assertEqual([r["turn"] for r in working["inputs"]],[4,1])

    def test_legacy_or_incomplete_native_projection_is_unknown(self):
        with closing(sqlite3.connect(":memory:")) as db:
            self.assertEqual(callback_origin(db,"main","codex","请执行"),"unknown")
            db.execute(f"CREATE TABLE {P}runs(thread_id,run_id,status)")
            self.assertEqual(callback_origin(db,"main","codex","请执行"),"unknown")

    def test_only_installed_local_resume_reads_user_quotes_verbatim(self):
        text="请勿执行，例如以下命令\n`python experiment.py`\n先给方案。PRIVATE-quote"
        self.run_input(1,text,phase="completed")
        self.run_input(2,"背景"*300+"不许启动。",phase="completed")
        for view in (read(self.archive),self.cli("brief","baseline"),self.cli("doctor"),
                     self.cli("resume","--archive",str(self.archive)),self.cli("resume",cwd=self.d.base),
                     self.cli("check","missing",code=2)):
            self.assertNotIn("PRIVATE-quote",json.dumps(view))
            self.assertFalse(view.get("working",{}).get("inputs"))
        local=self.cli("resume")["working"]
        long,short=local["inputs"]
        self.assertEqual(short["quote"],text)
        self.assertFalse(short["verified"] or short["shortened"])
        self.assertTrue(long["shortened"])
        self.assertIn("省略",long["quote"])
        self.assertTrue(long["quote"].endswith("不许启动。"))
        self.assertLessEqual(len(long["quote"]),480)
        self.assertIn("不构成当前授权",local["input_notice"])
        self.assertNotIn(b"PRIVATE-quote",self.d.db.read_bytes())

    def test_digest_not_visible_prefix_protects_assistant_evidence(self):
        d=self.d
        self.run_input(1,"核对完整报告")
        self.finish(1,"x"*1300+"原结论")
        d.cli("watch")
        original=self.cli("resume")
        self.assertEqual(len(original["discussion_excerpts"][0]["text"]),1200)
        with d.conn as db:
            db.execute(f"""UPDATE {P}messages SET payload_json=json_set(payload_json,'$.text',?)
                           WHERE message_id='a1'""",("x"*1300+"出现反证",))
        changed=self.cli("resume")
        self.assertEqual(changed["working"]["source_status"],"incomplete")
        self.assertFalse(changed["discussion_excerpts"])
        self.assertEqual(changed["working"]["inputs"],original["working"]["inputs"])
        with d.conn as db:
            db.execute(f"""UPDATE {P}messages SET payload_json=json_set(payload_json,'$.text',?)
                           WHERE message_id='a1'""",("x"*1300+"原结论",))
        with closing(sqlite3.connect(d.db)) as ledger:
            ledger.execute("DROP TABLE z_turn_sources")
        legacy=self.cli("resume")
        self.assertFalse(legacy["discussion_excerpts"])
        self.assertIn("缺少原文指纹",legacy["working"]["source_warning"])

    def test_missing_assistant_message_preserves_unaffected_user_inputs(self):
        d = self.d
        for n in (1,2):
            self.run_input(n,f"审查方案 {n}")
            self.finish(n,f"结果 {n}")
        d.cli("watch")
        with d.conn as db:
            db.execute(f"DELETE FROM {P}messages WHERE message_id='a1'")
        result=self.cli("resume")
        self.assertEqual(result["working"]["source_status"],"incomplete")
        self.assertEqual([r["turn"] for r in result["working"]["inputs"]],[2,1])
        self.assertEqual([r["run"] for r in result["discussion_excerpts"]],["r2"])

    def test_zip_resume_rechecks_source_after_deletion_rollback_and_archive(self):
        d = self.d
        self.run_input(1, "检查阶段一")
        self.finish(1, "阶段一检查完毕")
        self.run_input(2, "核对阶段二")
        self.finish(2, "已核对 `module.py`。")
        self.run_input(3, "继续", phase="completed")
        d.cli("watch")
        result = self.cli("resume")
        self.assertEqual([row["turn"] for row in result["working"]["inputs"]],[2,1])
        self.assertEqual(len(result["discussion_excerpts"]),2)
        with d.conn as db:
            db.execute(f"DELETE FROM {P}messages WHERE run_id='r1'")
            db.execute(f"UPDATE {P}runs SET status='rolled_back' WHERE run_id='r2'")
        result = self.cli("resume")
        self.assertFalse(result["working"]["inputs"])
        self.assertFalse(result["discussion_excerpts"])
        self.assertNotEqual(result["working"]["source_status"],"ok")
        with d.conn as db:
            db.execute(f"UPDATE {P}threads SET archived_at=created_at")
        self.assertEqual(self.cli("resume")["working"]["source_status"],"unavailable")
