"""Bound native T3 user inputs and automatic wakes on a temporary projection."""
from contextlib import closing
import json
import sqlite3
import subprocess
import sys
import unittest

import test_daily as fixture
from test_daily import P
from zstack.local_t3 import callback_input, callback_origin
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
        with self.d.conn as db:
            db.execute(f"INSERT INTO {P}runs VALUES(?,?,?,?,?,?,?,?,?)",
                       (thread, run, n, phase, when, None if phase=="running" else when,
                        provider, active, json.dumps(dict(userMessageId=message))))
        self.message(n, message, text, thread=thread, **overrides)

    def message(self, n, message, text, *, thread="main", **overrides):
        when = f"2026-01-01T00:01:{n:02d}Z"
        run = f"r{n}"
        body = dict(threadId=thread, runId=run, id=message, role="user", streaming=False,
                    creationSource="web", createdBy="user", text=text)
        body.update(overrides)
        with self.d.conn as db:
            db.execute(f"INSERT INTO {P}messages VALUES(?,?,?,'user',0,?,?)",
                       (thread, run, message, when, json.dumps(body)))

    def link_input(self, n, message, position, *, source="mobile", intent="steer",
                   status="completed", **overrides):
        run = f"r{n}"
        body = dict(threadId="main", runId=run, type="user_message", status=status,
                    ordinal=position, messageId=message, createdBy="user",
                    creationSource=source, inputIntent=intent)
        body.update(overrides)
        with self.d.conn as db:
            db.execute(f"INSERT INTO {P}turn_items VALUES ('main',?,?,'user_message',?,?)",
                       (run, position, status, json.dumps(body)))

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

    def test_native_mobile_opening_input_without_turn_items(self):
        d = self.d
        text = "先暂停 PRIVATE-mobile"
        self.run_input(1, text, creationSource="mobile")
        with d.conn as db:
            db.execute(f"DROP TABLE {P}turn_items")
        self.assertEqual(callback_origin(d.conn, "main", "antigravity", text), "user")
        self.assertEqual(callback_input(d.conn, "main", "antigravity", text), ("user", None))
        self.finish(1)
        working = self.cli("resume")["working"]
        self.assertEqual(working["source_status"], "ok")
        self.assertEqual([row["quote"] for row in working["inputs"]], [text])

    def test_latest_native_steer_controls_callback_and_resume_order(self):
        d = self.d
        first = "请执行 PRIVATE-initial"
        pause = "先暂停 PRIVATE-pause"
        latest = "只读审查 PRIVATE-review"
        self.run_input(1, "较早的任务说明", phase="completed")
        self.run_input(2, "还有一项约束", phase="completed")
        self.run_input(3, first)
        self.link_input(3, "u3", 32000001, source="web", intent="turn_start")
        d.hook("antigravity", lastUserInput=first)
        self.assertIn("ref", d.call("status")["request"])

        self.message(3, "z-pause", pause, creationSource="mobile")
        self.link_input(3, "z-pause", 32000005)
        d.hook("antigravity", lastUserInput=pause)
        self.assertEqual(d.call("status")["request"]["mode"], "pause")
        self.message(3, "a-review", latest)
        self.link_input(3, "a-review", 32000006, source="web")
        self.message(3, "unlinked", "请执行 PRIVATE-unlinked")
        self.assertEqual(callback_input(d.conn, "main", "antigravity", latest), ("user", 32000006))
        d.hook("antigravity", lastUserInput=latest)
        self.assertEqual(d.call("status")["request"]["mode"], "review")
        for stale in (first, pause, "请执行 PRIVATE-unlinked"):
            with self.subTest(stale=stale):
                self.assertEqual(callback_origin(d.conn, "main", "antigravity", stale), "unknown")
                self.assertEqual(callback_input(d.conn, "main", "antigravity", stale), ("unknown", None))
        d.hook("antigravity", lastUserInput=first)
        self.assertNotIn("ref", d.call("status")["request"])

        self.finish(3)
        self.run_input(4, "继续", phase="completed", creationSource="mobile")
        working = self.cli("resume")["working"]
        self.assertEqual(working["source_status"], "ok")
        self.assertEqual([(row["turn"], row["quote"], row["verified"]) for row in working["inputs"]],
                         [(3, latest, False), (3, pause, False), (3, first, False),
                          (2, "还有一项约束", False)])
        self.assertIn("不构成当前授权", working["input_notice"])
        ledger = d.db.read_bytes()
        for token in (b"PRIVATE-initial", b"PRIVATE-pause", b"PRIVATE-review", b"PRIVATE-unlinked"):
            self.assertNotIn(token, ledger)

    def test_mobile_correction_during_server_wake_is_distinct_from_the_wake(self):
        d = self.d
        self.run_input(1, "请执行 PRIVATE-server", creationSource="server", createdBy="system")
        self.link_input(1, "u1", 1, source="server", intent="turn_start", createdBy="system")
        self.assertEqual(callback_origin(d.conn, "main", "antigravity", "请执行 PRIVATE-server"), "automatic")
        self.message(1, "v1", "先暂停", creationSource="mobile")
        self.link_input(1, "v1", 5)
        self.assertEqual(callback_input(d.conn, "main", "antigravity", "先暂停"), ("user", 5))
        self.assertEqual(callback_input(d.conn, "main", "antigravity", "请执行 PRIVATE-server"), ("unknown", None))
        self.finish(1)
        working = self.cli("resume")["working"]
        self.assertEqual([row["quote"] for row in working["inputs"]], ["先暂停"])

    def test_unverified_steer_cannot_restore_old_or_new_execution_input(self):
        d = self.d
        earlier = "请执行较早任务"
        later = "请执行不同任务"
        cases = [
            (dict(creationSource="mcp"), dict(source="mcp")),
            (dict(senderThreadId="other"), {}),
            (dict(truncated=True), {}),
            (dict(streaming=True), {}),
            (dict(creationSource="web"), {}),
            ({}, dict(intent="turn_start")),
            ({}, dict(status="running")),
            ({}, dict(runId="other")),
            ({}, dict(threadId="other")),
            ({}, dict(messageId="unlinked")),
            ({}, dict(ordinal=99)),
        ]
        for n, (message_changes, link_changes) in enumerate(cases, 1):
            with self.subTest(message=message_changes, link=link_changes):
                self.run_input(n, earlier)
                message = f"steer-{n}"
                self.message(n, message, later, **{"creationSource": "mobile", **message_changes})
                self.link_input(n, message, 5, **link_changes)
                for raw in (earlier, later):
                    self.assertEqual(callback_origin(d.conn, "main", "antigravity", raw), "unknown")
                self.finish(n)
        working = self.cli("resume")["working"]
        self.assertEqual(working["source_status"], "incomplete")
        self.assertEqual([row["quote"] for row in working["inputs"]], [earlier] * 4)

    def test_ambiguous_native_steer_is_neither_current_nor_quoted(self):
        d = self.d
        earlier, later = "请执行较早任务", "先暂停"
        for n, (duplicate_id, duplicate_position) in enumerate(((True, False), (False, True)), 1):
            with self.subTest(duplicate_id=duplicate_id, duplicate_position=duplicate_position):
                self.run_input(n, earlier)
                one, two = f"steer-{n}", f"other-{n}"
                self.message(n, one, later, creationSource="mobile")
                self.link_input(n, one, 5)
                self.assertEqual(callback_input(d.conn, "main", "antigravity", later), ("user", 5))
                if duplicate_id:
                    self.link_input(n, one, 6)
                else:
                    self.message(n, two, later, creationSource="mobile")
                    self.link_input(n, two, 5)
                for raw in (earlier, later):
                    self.assertEqual(callback_input(d.conn, "main", "antigravity", raw), ("unknown", None))
                self.finish(n)
        working = self.cli("resume")["working"]
        self.assertEqual(working["source_status"], "incomplete")
        self.assertEqual([row["quote"] for row in working["inputs"]], [earlier, earlier])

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
        self.message(2, "steer", text, creationSource="mobile")
        self.link_input(2, "steer", 5)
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
