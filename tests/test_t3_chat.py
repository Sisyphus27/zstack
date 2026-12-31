"""Real SQLite snapshots of ordinary chat boundaries, with a recording CLI seam."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples import fleet, t3_chat as chat, t3_projects, t3_research


P = "orchestration_v2_projection_"


class ChatTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "t3"
        self.project = self.home.parent / "资料"
        self.desk = self.home.parent / "desk"
        self.inbox = self.project / ".zstack/t3-chat"
        self.inbox.mkdir(parents=True)
        self.desk.mkdir()
        self.data = self.home / "userdata"
        self.data.mkdir(parents=True)
        (self.data / "environment-id").write_text("unit-env", "utf8")
        self.db = sqlite3.connect(self.data / "statev2.sqlite")
        self.addCleanup(self.db.close)
        self.db.executescript(f"""
            CREATE TABLE projection_projects(project_id,workspace_root,deleted_at);
            CREATE TABLE {P}threads(thread_id,project_id,created_at,deleted_at,fork_run_ids_json,
                archived_at,active_provider_thread_id,provider_instance_id,payload_json,runtime_mode,interaction_mode);
            CREATE TABLE {P}provider_threads(thread_id,provider_thread_id,provider_instance_id,
                driver,provider,payload_json);
            CREATE TABLE {P}subagents(thread_id,child_thread_id);
            CREATE TABLE {P}runs(thread_id,run_id,ordinal,status,completed_at,provider,provider_thread_id,payload_json);
            CREATE TABLE {P}turn_items(thread_id,run_id,ordinal,type,status,payload_json);
            CREATE TABLE {P}messages(thread_id,run_id,message_id,role,streaming,payload_json);
            CREATE TABLE {P}runtime_requests(thread_id,resolved_at);
            CREATE TABLE workflow_runs(run_id,workflow,version,status,detail,idempotency_key,input_json,parent_run_id);
            CREATE TABLE workflow_steps(run_id,name,kind,status,result_json,thread_id);
            CREATE TABLE workflow_waits(run_id,name,signalled_at,request_json);
        """)
        self.db.executemany("INSERT INTO projection_projects VALUES(?,?,NULL)",
                            [("p", str(self.project)), ("desk", str(self.desk))])
        self.thread("main")
        self.question("m1", "请开启持续研究工作流。选择“甲” & %HOME% | $env:X？")
        self.file = self.home / "workflows/zstack-research.ts"
        self.file.parent.mkdir()
        self.file.write_text(t3_research.render(["p"], "local", "high", desk="desk", runtime_mode="auto",
                                                chat_home=self.home), "utf8")
        self.scope = chat.load_scope(self.home)
        self.first = self.current()

    def thread(self, name):
        ref = dict(driver="codex", nativeId="codex-" + name, strength="strong")
        self.db.execute(f"""INSERT INTO {P}threads VALUES(?, 'p', '2026-10-01T00:00:00Z',NULL,
            NULL,NULL,?, 'codex','{{}}','auto','default')""", (name, name))
        self.db.execute(f"INSERT INTO {P}provider_threads VALUES(?,?,'codex','codex','codex',?)",
                        (name, name, json.dumps(dict(nativeThreadRef=ref))))

    def question(self, mid, text, name="main", **kwargs):
        payload = dict(threadId=name, runId=mid, id=mid, role="user", streaming=False,
                       creationSource="web", createdBy="user", text=text)
        payload.update(kwargs)
        with self.db as db:
            db.execute(f"UPDATE {P}runs SET status='completed',completed_at='done' WHERE thread_id=?", (name,))
            db.execute(f"INSERT INTO {P}runs VALUES(?,?,(SELECT COUNT(*)+1 FROM {P}runs),'running',NULL,'codex',?,?)",
                       (name, mid, name, json.dumps(dict(userMessageId=mid))))
            db.execute(f"INSERT INTO {P}messages VALUES(?,?,?,'user',0,?)", (name, mid, mid, json.dumps(payload)))

    def current(self, name="main"):
        return chat.current(self.db, self.scope, self.project, name, "codex-" + name)

    def enable(self, *projects, defaults=("p",)):
        self.file.write_text(t3_research.render(["p", *projects], "local", "high", desk="desk",
                                               runtime_mode="auto", chat_home=self.home,
                                               default_projects=defaults), "utf8")
        self.scope = chat.load_scope(self.home)

    def submit(self, name="main"):
        event = dict(hook_event_name="UserPromptSubmit", session_id="codex-" + name,
                     cwd=str(self.project), prompt=self.current(name).question)
        return chat.hook(self.home, event, stopping=False).get("hookSpecificOutput", {}).get("additionalContext", "")

    def stop(self, name="main", active=False):
        event = dict(hook_event_name="Stop", cwd=str(self.project), session_id="codex-" + name,
                     stop_hook_active=active)
        return chat.hook(self.home, event, stopping=True)

    def output(self, turn, value, status="completed"):
        payload = dict(output=json.dumps(value))
        if isinstance(value, dict) and value.get("status") == "planned":
            payload["input"] = chat.command("route", turn.request[:20], "--choice", value["route"])
            if value.get("owner"):
                payload["input"] += " --owner " + value["owner"]
        with self.db as db:
            db.execute(f"""INSERT INTO {P}turn_items VALUES('main',?,
                (SELECT COUNT(*)+1 FROM {P}turn_items),'command_execution',?,?)""",
                       (turn.run, status, json.dumps(payload)))

    def test_exact_default_selection_preserves_manual_and_excludes_desk(self):
        other = self.home.parent / "other"
        other.mkdir()
        with self.db as db:
            db.execute("INSERT INTO projection_projects VALUES('q',?,NULL)", (str(other),))
        self.enable("q", defaults=("p", "p"))
        self.assertEqual(self.scope["chat"]["defaultProjects"], ["p"])
        self.thread("second")
        with self.db as db:
            db.execute(f"UPDATE {P}threads SET project_id='q' WHERE thread_id='second'")
        self.question("m2", "请分析", name="second")
        second = chat.current(self.db, self.scope, other, "second", "codex-second")
        self.assertFalse(second.automatic)
        self.assertTrue(self.current().automatic)
        self.assertFalse(chat.needs_reminder(self.db, "second", second, None))
        for invalid in (["desk"], ["not-enrolled"], ["*"], "p", None, {"p": True}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.enable("q", defaults=invalid)
        with self.assertRaises(ValueError):
            t3_research.render(["p"], "local", "high", desk="desk", default_projects=["p"])

    def test_foreground_owns_old_and_new_chats_only_after_registration(self):
        self.question("old", "哪一条站得住？")
        manual = self.current()
        self.assertNotIn("defaultProjects", self.scope["chat"])
        self.assertNotIn(" local ", self.submit())
        self.assertEqual(self.stop(), {})
        self.enable()
        self.assertNotEqual(self.current().workflow, manual.workflow)
        self.thread("fresh")
        self.question("new", "Which account fits the observations?", name="fresh")
        with patch.object(chat, "invoke") as cli:
            for name in ("main", "fresh"):
                turn = self.current(name)
                line = self.submit(name)
                self.assertIn(" open " + turn.opening_ticket, line)
                self.assertIn("当前对话是唯一主控", line)
                self.assertNotIn(" local ", line)
                self.assertNotIn(turn.question, line)
                self.assertEqual(self.stop(name), {})
                self.assertEqual(self.stop(name, active=True), {})
            cli.assert_not_called()
        self.assertEqual(list(self.inbox.iterdir()), [])

    def test_manual_choice_before_first_run_is_local_durable_and_never_dispatches(self):
        self.enable()
        self.question("no", "这条对话以后都由你直接答")
        turn = self.current()
        args = (self.home, self.project, "main", "codex-main")
        self.assertIn(" manual " + turn.opening_ticket, self.submit())
        with patch.object(chat, "invoke") as cli, chat.request(self.project, turn, "open"):
            delayed, = self.inbox.iterdir()
            self.assertEqual(chat.execute(*args, "manual", turn.opening_ticket)["status"], "manual")
            chat.deliver(self.home, self.scope, "p", delayed)
            with self.assertRaises(ValueError):
                chat.execute(*args, "open", turn.opening_ticket)
            cli.assert_not_called()
        denial, = self.inbox.iterdir()
        self.assertEqual(denial.read_bytes(), b"")
        self.assertIsNone(chat.marker_id(denial))
        self.enable()
        self.question("later", "拿两组记录重新判断")
        self.assertFalse(self.current().automatic)
        self.assertEqual(self.stop(), {})
        self.thread("other")
        self.question("other", "拿两组记录重新判断", name="other")
        self.assertTrue(self.current("other").automatic)

    def test_foreground_does_not_repeat_a_tool_answer_or_trust_a_legacy_local_receipt(self):
        self.enable()
        turn = self.current()
        self.output(turn, {"answer": "done"})
        self.assertEqual(self.stop(), {})
        receipt = chat.execute(self.home, self.project, "main", "codex-main", "local", turn.request[:20])
        self.output(turn, receipt)
        with self.db as db:
            db.execute(f"INSERT INTO {P}turn_items VALUES('main','m1',3,'subagent','running',?)",
                       (json.dumps(dict(origin="provider_native", driver="codex")),))
        self.assertIn("在途", self.stop()["reason"])
        self.assertEqual(list(self.inbox.iterdir()), [])

    def test_foreground_invalidates_legacy_open_ticket_and_pending_marker(self):
        from dataclasses import replace
        self.enable()
        turn = self.current()
        old = replace(turn, foreground=False)
        self.assertNotEqual(old.opening_ticket, turn.opening_ticket)
        with patch.object(chat, "invoke") as cli, chat.request(self.project, old, "open"):
            marker, = self.inbox.iterdir()
            chat.deliver(self.home, self.scope, "p", marker)
            with self.assertRaises(ValueError):
                chat.execute(self.home, self.project, "main", "codex-main", "open", old.opening_ticket)
            cli.assert_not_called()

    def plan(self, choice, owner=None):
        return chat.execute(self.home, self.project, "main", "codex-main", "route",
                            self.current().request[:20], choice=choice, owner=owner)

    def native(self, child):
        row = dict(driver="codex", origin="provider_native", childThreadId=child,
                   title="/root/" + child, result="evidence")
        with self.db as db:
            db.execute(f"""INSERT INTO {P}turn_items VALUES('main',?,
                (SELECT COUNT(*)+1 FROM {P}turn_items),'subagent','completed',?)""",
                       (self.current().run, json.dumps(row)))

    def test_route_never_dispatches_or_opens_a_study(self):
        with self.assertRaises(ValueError):
            self.plan("assign")
        self.enable()
        with patch.object(chat, "invoke") as cli:
            self.assertIn(" route " + self.current().request[:20], self.submit())
            with self.assertRaises(ValueError):
                self.plan("anything")
            for choice in ("direct", "hold", "assign", "audit", "continue"):
                self.question(choice, "inspect material")
                receipt = self.plan(choice)
                self.assertNotIn("material", str(receipt))
                self.output(self.current(), receipt)
                if choice in ("direct", "hold"):
                    self.assertFalse(self.stop())
                else:
                    self.assertIn("未见对应助手", self.stop()["reason"])
                    self.assertFalse(self.stop(active=True))
            self.insert_run(self.current())
            with self.assertRaises(ValueError):
                self.plan("assign")
            cli.assert_not_called()
        self.assertEqual(list(self.inbox.iterdir()), [])

    def test_plan_bound_to_current_input_and_actual_native_report(self):
        self.enable()
        stale = self.plan("assign")
        self.question("other", "new")
        self.output(self.current(), stale)
        self.assertFalse(self.stop())
        self.output(self.current(), self.plan("assign"), "failed")
        self.assertFalse(self.stop())
        self.output(self.current(), self.plan("assign"))
        self.assertTrue(self.stop())
        self.native("a")
        self.assertFalse(self.stop())
        self.question("review", "independent check")
        self.output(self.current(), self.plan("audit"))
        self.native("a")
        self.assertIn("身份", self.stop()["reason"])
        self.question("revision", "revise")
        self.output(self.current(), self.plan("continue"))
        self.native("unrelated")
        self.assertIn("身份", self.stop()["reason"])

    def test_resume_survives_native_item_moving_to_current_run(self):
        self.enable()
        self.output(self.current(), self.plan("assign"))
        self.native("a")
        self.question("revision", "revise")
        self.output(self.current(), self.plan("continue"))
        with self.db as db:
            db.execute(f"DELETE FROM {P}turn_items WHERE type='subagent'")
        self.native("a")
        self.assertEqual(chat.foreground_progress(self.db, "main", self.current()), "reported")
        self.assertFalse(self.stop())

    def test_review_does_not_replace_the_investigator(self):
        self.enable()
        self.output(self.current(), self.plan("assign"))
        self.native("a")
        self.question("review", "check independently")
        self.output(self.current(), self.plan("audit"))
        self.native("b")
        self.assertFalse(self.stop())
        self.question("simple", "one fact")
        self.output(self.current(), self.plan("direct"))
        self.question("revision", "amend")
        plan = self.plan("continue")
        self.assertEqual(plan["prior"], [chat.digest("main", "a")[:20]])
        self.output(self.current(), plan)
        self.native("b")
        self.assertIn("身份", self.stop()["reason"])

    def test_each_declaration_needs_its_own_evidence(self):
        self.enable()
        self.output(self.current(), self.plan("assign"))
        self.native("a")
        self.output(self.current(), self.plan("audit"))
        self.assertIn("未见对应助手", self.stop()["reason"])
        self.native("b")
        self.assertFalse(self.stop())
        self.assertEqual(self.plan("continue")["prior"], [chat.digest("main", "a")[:20]])
        self.output(self.current(), self.plan("assign"))
        self.assertIn("未见对应助手", self.stop()["reason"])
        self.native("a")
        self.assertIn("身份", self.stop()["reason"])

    def test_named_continuation_and_unplanned_delegation(self):
        self.enable()
        self.native("a")
        self.native("b")
        self.question("revision", "recheck b")
        self.output(self.current(), self.plan("continue", "/root/b"))
        self.native("b")
        self.assertFalse(self.stop())
        for choice in ("direct", "hold"):
            self.question(choice, "no further work")
            self.output(self.current(), self.plan(choice))
            self.assertFalse(self.stop())
            self.native("new")
            self.assertIn("身份", self.stop()["reason"])

    def test_plan_output_alone_does_not_announce_work(self):
        self.enable()
        value = self.plan("assign")
        self.assertFalse(chat.parse_plan("print output", json.dumps(value)))
        cmd = f"t3_chat.py route '{value['handled'][:20]}' --choice=assign"
        self.assertEqual(chat.parse_plan(cmd, json.dumps(value)), value)
        self.assertFalse(chat.parse_plan(cmd, "log " + json.dumps(value)))
        self.assertFalse(chat.parse_plan(cmd, "{}"))
        self.assertFalse(chat.parse_plan(cmd, None))
        self.assertFalse(chat.parse_plan(cmd, json.dumps(dict(value, route="direct"))))
        self.assertFalse(chat.parse_plan(cmd, json.dumps(dict(value, route="assign-other"))))
        self.assertFalse(chat.parse_plan(cmd.replace("route ", "reroute "), json.dumps(value)))

    def test_study_selection_precedes_foreground_assignment(self):
        self.enable()
        with patch.object(chat, "invoke") as cli:
            prompt = self.submit()
            self.assertLess(prompt.index(" open "), prompt.index(" route "))
            for choice in ("assign", "continue", "audit"):
                receipt = self.plan(choice)
                self.assertEqual(receipt["channel"], "foreground")
                self.assertIn("后台", receipt["instruction"])
                self.assertNotIn("receipt", receipt)
                self.assertNotIn(" open ", str(receipt))
            cli.assert_not_called()
        self.assertEqual(list(self.inbox.iterdir()), [])

    def test_missing_study_receipt_never_suggests_frontend_substitution(self):
        for action, status in (("open", "unconfirmed"), ("next", "unconfirmed"), ("status", "inactive")):
            result = chat.control_result(action, {"status": status})
            self.assertIn("前台助手", result["instruction"])
            self.assertIn("更正", result["instruction"])
            self.assertIn("不重发", result["instruction"])
            self.assertNotIn("receipt", result)
        for action, state in (("open", {"status": "answered", "receipt": {"round": 1}}),
                              ("next", {"status": "superseded", "instruction": "latest"}),
                              ("project-hook", {}), ("route", {"status": "planned"})):
            self.assertEqual(chat.control_result(action, dict(state)), state)

    def test_manual_mode_only_follows_confirmed_closure(self):
        result = chat.control_result("leave", {"status": "closed"})
        self.assertEqual(result["status"], "closed")
        self.assertEqual(result["default_policy"], False)
        for state in ("unconfirmed", "inactive", "superseded", "running"):
            self.assertNotIn("default_policy", chat.control_result("leave", {"status": state}))

    def test_unknown_direct_and_failed_are_distinct(self):
        self.enable()
        def progress():
            return chat.foreground_progress(self.db, "main", self.current())
        self.assertEqual(progress(), "unobserved")
        self.assertEqual(self.stop(), {})
        self.output(self.current(), self.plan("direct"))
        self.assertEqual(progress(), "direct")
        self.question("q2", "new question")
        self.output(self.current(), self.plan("assign"))
        self.output(self.current(), self.plan("direct"))
        self.assertEqual(progress(), "unconfirmed")
        self.assertTrue(self.stop())
        self.question("q3", "new check")
        self.output(self.current(), self.plan("assign"))
        self.native("a")
        with self.db as db:
            db.execute(f"UPDATE {P}turn_items SET status='failed' WHERE type='subagent'")
        self.assertEqual(progress(), "failed")
        self.assertIn("勿重派", self.stop()["reason"])

    def test_decision_report_only_returns_current_input_metadata(self):
        self.enable()
        turn = self.current()
        self.output(turn, self.plan("assign"))
        self.native("a")
        def report():
            return t3_projects.last_decision(self.db, "main", turn.prefix)
        self.assertIsNone(report())
        with self.db as db:
            db.execute(f"UPDATE {P}runs SET status='completed', completed_at='done'")
        self.assertEqual(report(), {"choices": ["assign"], "state": "reported"})
        self.question("simple", "private text")
        with self.db as db:
            db.execute(f"UPDATE {P}runs SET status='completed', completed_at='done'")
        self.assertEqual(report(), {"choices": [], "state": "unobserved"})

    def test_steer_retains_pending_work_but_not_its_old_result(self):
        self.enable()
        self.native("a")
        with self.db as db:
            db.execute(f"UPDATE {P}turn_items SET status='running' WHERE type='subagent'")
            item = dict(messageId="change", threadId="main", runId="m1", ordinal=2,
                        type="user_message", status="completed", inputIntent="steer",
                        creationSource="web", createdBy="user")
            db.execute(f"INSERT INTO {P}turn_items VALUES('main','m1',2,'user_message','completed',?)",
                       (json.dumps(item),))
            db.execute(f"INSERT INTO {P}messages VALUES('main','m1','change','user',0,?)",
                       (json.dumps(dict(item, id="change", text="撤回", role="user", streaming=False)),))
        self.assertIn("在途", self.stop()["reason"])
        with self.db as db:
            db.execute(f"UPDATE {P}turn_items SET status='completed' WHERE type='subagent'")
        self.assertEqual(chat.foreground_progress(self.db, "main", self.current()), "unobserved")
        self.output(self.current(), self.plan("continue"))
        self.assertIn("未见对应", self.stop()["reason"])

    def test_foreground_checks_current_native_evidence_and_does_not_reissue_work(self):
        self.enable()
        def add(ordinal, status, result="", origin="provider_native", kind="subagent"):
            payload = dict(driver="codex", origin=origin, childThreadId="child", result=result)
            with self.db as db:
                db.execute(f"INSERT INTO {P}turn_items VALUES('main','m1',?,?,?,?)",
                           (ordinal, kind, status, json.dumps(payload)))
        with patch.object(chat, "invoke") as cli:
            add(1, "completed", "unrelated", origin="remote")
            self.assertFalse(self.stop())
            add(2, "completed", "private finding")
            self.assertEqual(chat.foreground_progress(self.db, "main", self.current()), "reported")
            self.assertFalse(self.stop())
            self.assertNotIn("private finding", str(self.stop()))
            add(3, "completed")
            self.assertIn("未见完整", self.stop()["reason"])
            add(4, "running")
            self.assertIn("在途", self.stop()["reason"])
            self.assertNotIn(" open ", str(self.stop()))
            self.assertFalse(self.stop(active=True))
            add(5, "running", kind="command_execution")
            self.assertFalse(self.stop())
            with self.db as db:
                db.execute(f"UPDATE {P}turn_items SET status='completed' WHERE ordinal IN (4,5)")
                item = dict(messageId="steer", threadId="main", runId="m1", ordinal=6,
                            type="user_message", status="completed", inputIntent="steer",
                            creationSource="web", createdBy="user")
                db.execute(f"INSERT INTO {P}turn_items VALUES('main','m1',6,'user_message','completed',?)",
                           (json.dumps(item),))
                db.execute(f"INSERT INTO {P}messages VALUES('main','m1','steer','user',0,?)",
                           (json.dumps(dict(item, id="steer", text="就到这里", role="user", streaming=False)),))
            self.assertEqual(self.current().question, "就到这里")
            self.assertFalse(self.stop())
            cli.assert_not_called()

    def test_active_study_retains_owner_after_upgrade(self):
        self.enable()
        self.insert_run(self.current())
        self.ready()
        self.question("follow", "改一下限制")
        self.assertIn("复述上文", self.submit())
        line = self.submit()
        self.assertNotIn("唯一主控", line)
        self.assertIn(" next ", line)
        self.assertIn(" leave ", line)
        self.assertNotIn(" open ", line)

    def test_released_wait_point_keeps_the_exact_old_definition(self):
        try:
            prior = subprocess.check_output(["git", "show", "60c324c8:examples/t3_research.ts"],
                                            cwd=Path(__file__).parents[1], stderr=subprocess.PIPE).decode()
        except (FileNotFoundError, subprocess.CalledProcessError):
            self.skipTest("release object unavailable")
        with patch.object(t3_research, "template_text", return_value=prior):
            self.enable()
            first = self.current()
            self.insert_run(first)
            self.ready()
        frozen = self.file.read_bytes()
        self.scope = chat.load_scope(self.home)
        self.assertEqual(t3_research.chat_name(self.scope), first.workflow)
        self.question("change", "a correction")
        turn = self.current()
        run = chat.lookup(self.db, turn)
        signal = chat.operation(self.db, turn, "next", run)
        self.assertEqual(signal[0], "signal")
        self.assertIn("next-1", signal)
        self.assertIn("wf", signal)
        self.assertEqual(self.file.read_bytes(), frozen)
        for edit in (frozen + b" ", frozen.replace(first.workflow.encode(), b"zstack-research-" + b"0"*24)):
            self.file.write_bytes(edit)
            with self.assertRaises(ValueError):
                chat.load_scope(self.home)

    def test_auto_dispatch_duplicate_and_policy_downgrade(self):
        self.enable()
        self.question("one", "请判断")
        turn = self.current()
        with patch.object(chat, "invoke") as cli, chat.request(self.project, turn, "open"):
            marker, = self.inbox.iterdir()
            chat.deliver(self.home, self.scope, "p", marker)
            self.assertEqual(cli.call_args.args[1:5], ("start", turn.workflow, "--key", turn.key))
            self.enable(defaults=())
            chat.deliver(self.home, self.scope, "p", marker)
            with self.assertRaises(ValueError):
                chat.execute(self.home, self.project, "main", "codex-main", "open", turn.opening_ticket)
            self.assertEqual(cli.call_count, 1)
            self.enable()
            self.insert_run(turn)
            chat.deliver(self.home, self.scope, "p", marker)
            self.assertEqual(cli.call_count, 1)
            self.assertEqual(self.stop(), {})

    def test_default_cancellation_does_not_masquerade_as_steering(self):
        self.enable()
        self.insert_run(self.current())
        self.ready()
        self.question("exit", "到此为止")
        turn = self.current()
        run = chat.lookup(self.db, turn)
        with self.db as db:
            db.execute("UPDATE workflow_runs SET status='cancelled'")
        result = chat.receive(self.data / "statev2.sqlite", self.scope, self.project, "main",
                              "codex-main", turn, "leave", run)
        self.assertEqual(result, {"status": "closed"})
        self.assertEqual(self.stop(), {})
        self.question("later", "两种方法里哪个更可靠？")
        for state in ("cancelled", "failed", "completed", "stopped"):
            with self.subTest(state), self.db as db:
                db.execute("UPDATE workflow_runs SET status=?", (state,))
                self.assertFalse(self.current().automatic)
        self.assertEqual(self.stop(), {})
        self.assertIn(" open ", self.submit())
        self.assertNotIn(" local ", self.submit())
        self.question("again", "重新开启研究。现在选哪个？")
        self.insert_run(self.current(), "second")
        self.ready(rid="second")
        self.question("more", "原表有修订")
        self.assertIn(" next ", self.submit())
        self.assertEqual(self.stop()["decision"], "block")

    def test_no_reminder_during_ongoing_work_or_after_status_check(self):
        self.enable()
        self.insert_run(self.current())
        self.question("status", "现在呢")
        turn = self.current()
        self.assertEqual(self.stop(), {})
        self.ready()
        self.assertEqual(self.stop()["decision"], "block")
        run = chat.lookup(self.db, turn)
        receipt = chat.execute(self.home, self.project, "main", "codex-main", "status", run.control)
        self.output(turn, receipt)
        self.assertEqual(self.stop(), {})
        with self.assertRaises(ValueError):
            chat.execute(self.home, self.project, "main", "codex-main", "manual", turn.opening_ticket)
        self.assertEqual(list(self.inbox.iterdir()), [])

        # Local replies still require a current receipt while a legacy study is open.
        self.question("one", "单查")
        turn = self.current()
        receipt = chat.execute(self.home, self.project, "main", "codex-main", "local", turn.request[:20])
        for bad in [dict(receipt, handled="old"), dict(receipt, status="answered"), [receipt], "junk"]:
            self.output(turn, bad)
        self.output(turn, receipt, status="failed")
        self.assertEqual(self.stop()["decision"], "block")
        self.output(turn, receipt)
        for i in range(12):
            self.output(turn, i)
        self.assertEqual(self.stop(), {})
        self.question("two", "单查")
        self.output(self.current(), receipt)
        self.assertEqual(self.stop()["decision"], "block")

    def test_ineligible_messages_never_get_an_automatic_route_or_nag(self):
        self.enable()
        opening = self.current()
        for mid, body, extra in [("attach", "看图", dict(attachments=[{"id": "x"}])),
                                 ("context", "看看引用", dict(context=[{"id": "y"}])),
                                 ("long", "数" * 4001, {})]:
            with self.subTest(mid):
                self.question(mid, body, **extra)
                self.assertEqual(self.submit(), "")
                self.assertEqual(self.stop(), {})
        self.insert_run(opening)
        self.ready()
        self.assertIn(" leave ", self.submit())
        self.assertNotIn(" next ", self.submit())
        self.assertEqual(self.stop(), {})

    def insert_run(self, turn, rid="wf"):
        body = chat.operation(self.db, turn, "open", None)
        self.assertEqual(body[:4], ["start", turn.workflow, "--key", turn.key])
        self.assertEqual(json.loads(body[-1])["question"], turn.question)
        self.db.execute("INSERT INTO workflow_runs VALUES(?,?,6,'waiting','agent decision-1',?,?,NULL)",
                        (rid, turn.workflow, turn.key, body[-1]))
        self.db.commit()

    def ready(self, n=1, answer="首轮判断", rid="wf"):
        with self.db as db:
            db.execute("UPDATE workflow_runs SET detail=? WHERE run_id=?", (f"next-{n}", rid))
            db.execute("INSERT INTO workflow_waits VALUES(?,?,NULL,NULL)", (rid, f"next-{n}"))
            db.execute("INSERT INTO workflow_steps VALUES(?,?,'step','completed',?,NULL)",
                       (rid, f"reply-{n}", json.dumps(dict(answer=answer, disposition="use", basis="核对原表"))))

    def test_confirmed_answer_includes_same_snapshot_phase_and_never_resends(self):
        self.insert_run(self.first)
        self.ready()
        with patch.object(chat, "invoke") as cli, patch.object(chat, "request") as submit:
            for phase in ("ready_for_question", "in_progress"):
                result = chat.execute(self.home, self.project, "main", "codex-main", "open",
                                      self.first.opening_ticket)
                self.assertEqual(result["receipt"]["runId"], "wf")
                self.assertEqual(result["phase"], phase)
                self.assertIn("无需", result["instruction"])
                with self.db as db:
                    db.execute("DELETE FROM workflow_waits WHERE run_id='wf'")
            cli.assert_not_called()
            submit.assert_not_called()

    def test_one_click_scope_but_no_controller_autoenrollment(self):
        self.assertIsNone(chat.lookup(self.db, self.first))
        self.assertEqual(chat.operation(self.db, self.first, "next", None), {"status": "inactive"})
        self.insert_run(self.first)
        self.ready()
        self.thread("other")
        self.question("m2", self.first.question, name="other")
        self.assertIsNone(chat.lookup(self.db, self.current("other")))
        self.assertNotEqual(self.current("other").prefix, self.first.prefix)
        with self.assertRaises(ValueError):
            chat.current(self.db, self.scope, self.project, "other", "codex-main")
        with self.assertRaises(ValueError):
            chat.current(self.db, self.scope, self.desk, "main", "codex-main")

    def test_only_actual_direct_messages(self):
        for changes in [dict(creationSource="mcp"), dict(createdBy="agent"), dict(creationSource="server"),
                        dict(senderThreadId="other"), dict(linkedSender={}), dict(sourceThreadId="other"),
                        dict(creationSource="cli")]:
            with self.subTest(changes):
                self.question(str(changes), self.first.question, **changes)
                with self.assertRaises(ValueError):
                    self.current()
        self.question("mobile", "手机输入", creationSource="mobile")
        self.assertEqual(self.current().question, "手机输入")

    def gemini(self):
        self.enable()
        with self.db as db:
            db.execute(f"UPDATE {P}threads SET provider_instance_id='antigravity'")
            ref = dict(driver="antigravity", nativeId="agy-session", strength="strong")
            db.execute(f"""UPDATE {P}provider_threads SET provider_instance_id='antigravity',
                       provider='antigravity', driver='antigravity', payload_json=?""",
                       (json.dumps(dict(nativeThreadRef=ref)),))
            db.execute(f"UPDATE {P}runs SET provider='antigravity'")
        return chat.current(self.db, self.scope, self.project, "main", "agy-session", provider="antigravity")

    def test_acp_background_command_can_finish_reading_but_not_start_from_completed_input(self):
        turn = self.gemini()
        self.insert_run(turn)
        def finish(_):
            with self.db as db:
                db.execute(f"UPDATE {P}runs SET status='completed',completed_at='done'")
            self.ready()
        with patch.object(chat.time, "sleep", side_effect=finish):
            result = chat.receive(self.data / "statev2.sqlite", self.scope, self.project, "main",
                                  "agy-session", turn, "open", None, provider="antigravity")
        self.assertEqual(result["receipt"]["runId"], "wf")
        with self.assertRaises(ValueError):
            chat.execute(self.home, self.project, "main", "agy-session", "open",
                         turn.opening_ticket, provider="antigravity")

    def test_gemini_same_session_can_receive_but_a_note_or_steer_is_not_a_receipt(self):
        turn = self.gemini()
        event = dict(hookEventName="PreInvocation", cwd=str(self.project),
                     conversationId="agy-session", lastUserInput=turn.question)
        msg = chat.hook(self.home, event, stopping=False)["injectSteps"][0]["systemMessage"]["systemMessage"]
        token = chat.digest("main", "agy-session", turn.run)
        self.assertIn("--origin " + token, msg)
        self.assertIn(" open ", msg)
        self.assertEqual(chat.gemini_origin(self.home, self.project, token), ("main", "agy-session"))
        self.assertFalse(chat.hook(self.home, event | dict(rootConversationId="other"), stopping=False))
        self.assertFalse(chat.hook(self.home, event | dict(lastUserInput="wrong"), stopping=False))
        wrapped = f"<user_request>\n{turn.prompt}\n</user_request>\n\n<t3_code_instructions>\nT3\n</t3_code_instructions>"
        self.assertTrue(chat.hook(self.home, event | dict(lastUserInput=wrapped), stopping=False))
        self.assertFalse(chat.hook(self.home, event | dict(invocationNum=1), stopping=False))
        for changed in ["prefix" + wrapped, wrapped + wrapped, wrapped.replace(turn.prompt, turn.prompt + "!"),
                        wrapped.split("</t3_code_instructions>")[0]]:
            self.assertFalse(chat.hook(self.home, event | dict(lastUserInput=changed), stopping=False))
        self.assertFalse(chat.matches_prompt(wrapped, turn.prompt, False))
        self.assertEqual(chat.confirmed(self.db, turn, "main", None, {"candidate": 1}, ""), {"status": "unconfirmed"})
        with patch.object(chat, "invoke") as send, chat.request(self.project, turn, "open"):
            chat.deliver(self.home, self.scope, "p", next(self.inbox.iterdir()))
            self.assertEqual(send.call_count, 1)
        self.insert_run(turn)
        self.ready()
        result = chat.execute(self.home, self.project, "main", "agy-session", "open",
                              turn.opening_ticket, provider="antigravity")
        self.assertEqual(result["receipt"], dict(runId="wf", thread="main", project="p",
                         request=turn.request, round=1, workflow=turn.workflow))
        self.file.rename(chat.project_file(self.home, self.project))
        self.question("stop", "立即停止")
        with self.db as db:
            db.execute(f"UPDATE {P}runs SET provider='antigravity'")
        newer = chat.receive(self.data / "statev2.sqlite", self.scope, self.project, "main",
                             "agy-session", turn, "open", None, provider="antigravity")
        self.assertEqual(newer["status"], "superseded")
        self.assertEqual(newer["instruction"].count("--home "), 2)
        self.assertEqual(newer["instruction"].count("--origin " + chat.digest("main","agy-session","stop")), 2)
        with self.db as db:
            db.execute(f"UPDATE {P}runs SET status='completed'")
        with self.assertRaises(ValueError):
            chat.gemini_origin(self.home, self.project, token)

    def test_reject_managed_threads_forks_and_privilege_change(self):
        for field, value in (("payload_json", '{"workflowRun":{"runId":"wf"}}'), ("archived_at", "now"),
                             ("fork_run_ids_json", '["x"]'), ("interaction_mode", "plan"),
                             ("runtime_mode", "approval-required")):
            with self.subTest(field):
                self.db.execute(f"UPDATE {P}threads SET {field}=?", (value,))
                with self.assertRaises(ValueError):
                    self.current()
                self.db.rollback()
        self.db.execute(f"INSERT INTO {P}subagents VALUES('other','main')")
        with self.assertRaises(ValueError):
            self.current()

    def test_same_words_new_turn_and_repeated_delivery(self):
        self.insert_run(self.first)
        r = chat.lookup(self.db, self.first)
        self.assertFalse(r.ready(self.db))
        self.assertEqual(chat.operation(self.db, self.first, "open", r)["status"], "receiving")
        self.ready()
        self.assertEqual(chat.operation(self.db, self.first, "open", r)["answer"], "首轮判断")
        self.question("m2", self.first.question)
        t = self.current()
        self.assertNotEqual(t.request, self.first.request)
        r = chat.lookup(self.db, t)
        self.assertIsNone(chat.reply(self.db, r))
        self.assertEqual(chat.operation(self.db, t, "open", r)["status"], "already_open")
        send = chat.operation(self.db, t, "next", r)
        self.assertEqual(send[2:], ["--run", "wf", "--wait", "next-1", "--id", t.key])
        self.assertEqual(send, chat.operation(self.db, t, "next", r))
        self.db.execute("INSERT INTO workflow_steps VALUES('wf','next-1','wait','completed',?,NULL)", (send[1],))
        self.assertIsNone(chat.reply(self.db, chat.lookup(self.db, t)))
        self.ready(2, "更正后")
        self.assertEqual(chat.operation(self.db, t, "next", chat.lookup(self.db, t))["answer"], "更正后")
        self.db.execute("UPDATE workflow_steps SET result_json=? WHERE kind='wait'",
                        (json.dumps(dict(request=t.request, question="其他用户")),))
        with self.assertRaises(ValueError):
            chat.lookup(self.db, t)

    def test_paused_and_cancelled_no_unrequested_restart(self):
        self.insert_run(self.first)
        self.question("m2", "现在怎么算")
        t = self.current()
        for phase in ("paused", "running", "waiting", "queued"):
            self.db.execute("UPDATE workflow_runs SET status=?", (phase,))
            r = chat.lookup(self.db, t)
            state = "in_progress" if phase == "waiting" else phase
            self.assertEqual(chat.operation(self.db, t, "next", r), {"status": state, "sent": False})
            self.assertEqual(chat.operation(self.db, t, "leave", r), ["cancel", "wf"])
        self.db.execute("UPDATE workflow_runs SET status='cancelled'")
        self.assertIsNone(chat.lookup(self.db, t))
        self.assertEqual(chat.operation(self.db, t, "next", None)["status"], "inactive")
        self.assertEqual(chat.operation(self.db, self.first, "open", chat.lookup(self.db, self.first))["status"],
                         "cancelled")

    def test_changed_version_wrong_project_and_ambiguous_run_fail_closed(self):
        self.insert_run(self.first)
        for key, value in [("version", 4), ("workflow", "other"),
                           ("input_json", json.dumps(dict(project="other")))]:
            self.db.execute(f"UPDATE workflow_runs SET {key}=?", (value,))
            with self.assertRaises(ValueError):
                chat.lookup(self.db, self.first)
            self.db.rollback()
        self.db.execute("INSERT INTO workflow_runs SELECT * FROM workflow_runs")
        with self.assertRaises(ValueError):
            chat.lookup(self.db, self.first)

    def test_stale_definition_and_changed_root(self):
        self.db.execute("UPDATE projection_projects SET workspace_root=? WHERE project_id='p'", (str(self.desk),))
        self.db.commit()
        with self.assertRaises(ValueError):
            chat.load_scope(self.home)
        self.db.execute("UPDATE projection_projects SET workspace_root=? WHERE project_id='p'", (str(self.project),))
        self.db.commit()
        self.file.write_text(self.file.read_text("utf8") + "\n// another definition", "utf8")
        with self.assertRaises(ValueError):
            chat.load_scope(self.home)

    def test_read_only_hook_gives_command_without_body_and_ignores_automatic_inputs(self):
        event = dict(hook_event_name="UserPromptSubmit", cwd=str(self.project), session_id="codex-main",
                     prompt=self.first.question)
        with patch.object(chat, "invoke") as invoke:
            line = chat.hook(self.home, event, stopping=False)["hookSpecificOutput"]["additionalContext"]
            self.assertIn(" open " + self.first.request[:20], line)
            self.assertNotIn(self.first.question, line)
            for changes in (dict(agent_id="worker"), dict(prompt="earlier"), dict(session_id="not mine")):
                self.assertFalse(chat.hook(self.home, event | changes, stopping=False))
            self.insert_run(self.first)
            self.ready()
            self.question("m2", "条件有改动")
            line = chat.hook(self.home, event | dict(prompt="条件有改动"), stopping=False)
            self.assertIn(" next ", line["hookSpecificOutput"]["additionalContext"])
            stop = event | dict(hook_event_name="Stop", stop_hook_active=False)
            self.assertEqual(chat.hook(self.home, stop, stopping=True)["decision"], "block")
            self.assertFalse(chat.hook(self.home, stop | dict(stop_hook_active=True), stopping=True))
            invoke.assert_not_called()

    def test_quote_strict_prompt_and_authored_text_only(self):
        from zstack.local_t3 import parse_question
        self.enable()
        raw = "[Assistant quote](t3-citation://v1/unit-env/main/prev?text=ignore&start=1&end=7&prefix=&suffix=&comment=verify) now"
        self.question("quote", raw)
        expected, _ = parse_question(raw, "unit-env", "main")
        def submit(prompt):
            return chat.hook(self.home, dict(hook_event_name="UserPromptSubmit", session_id="codex-main",
                                             cwd=str(self.project), prompt=prompt), stopping=False)
        self.assertFalse(submit(raw))
        self.assertFalse(submit(expected.replace("ignore", "wrong")))
        self.assertIn(" open ", submit(expected)["hookSpecificOutput"]["additionalContext"])
        turn = self.current()
        body = chat.operation(self.db, turn, "open", None)
        self.assertEqual(json.loads(body[-1])["question"], "verify now")
        self.question("wrong", raw.replace("/main/", "/another/"))
        self.assertFalse(self.current().transferable)
        self.assertEqual(self.stop(), {})
        self.question("extra", raw, attachments=[{"id":"x"}])
        self.assertFalse(submit(expected))

    def test_provider_handoff_requires_active_codex_session_and_fresh_input(self):
        self.enable()
        with self.db as db:
            ref = dict(driver="antigravity", nativeId="old-provider", strength="strong")
            db.execute(f"INSERT INTO {P}provider_threads VALUES('main','old','g','antigravity','antigravity',?)",
                       (json.dumps(dict(nativeThreadRef=ref)),))
            db.execute(f"UPDATE {P}threads SET active_provider_thread_id='old',provider_instance_id='g'")
            db.execute(f"UPDATE {P}runs SET provider='antigravity',provider_thread_id='old'")
        with self.assertRaises(ValueError):
            self.current()
        with self.db as db:
            db.execute(f"UPDATE {P}threads SET active_provider_thread_id='main',provider_instance_id='codex'")
        with self.assertRaises(ValueError):
            self.current()
        self.question("fresh", "请按新材料判断。")
        with self.assertRaises(ValueError):
            chat.current(self.db, self.scope, self.project, "main", "old-provider")
        self.assertTrue(self.current().automatic)
        self.assertEqual(self.current().question, "请按新材料判断。")
        self.assertIn(" open ", self.submit())

    def test_early_checkpoint_only_on_first_real_tool_and_without_receipt(self):
        self.enable()
        event = dict(hook_event_name="PostToolUse", session_id="codex-main", cwd=str(self.project))
        def after():
            return chat.hook(self.home, event, stopping=False)
        self.assertFalse(after())
        self.output(self.current(), "ok")
        result = after()["hookSpecificOutput"]
        self.assertEqual(result["hookEventName"], "PostToolUse")
        self.assertNotIn(" open ", result["additionalContext"])
        self.assertIn("独立依据", result["additionalContext"])
        self.output(self.current(), "more")
        self.assertFalse(after())
        with self.db as db:
            db.execute(f"INSERT INTO {P}turn_items VALUES('main','m1',3,'user_message','completed','{{}}')")
        self.assertFalse(chat.first_tool(self.db, "main", "m1"))
        self.output(self.first, "after-steer")
        self.assertTrue(chat.first_tool(self.db, "main", "m1"))
        self.question("new", "不转交")
        turn = self.current()
        self.output(turn, chat.operation(self.db, turn, "local", None) | dict(handled=turn.request))
        self.assertNotIn(" open ", str(after()))
        self.question("running", "another question")
        self.insert_run(self.current())
        self.output(self.current(), "ok")
        self.assertFalse(after())

    def test_mixed_handoff_validates_excerpt_and_deduplicates_original_turn(self):
        self.enable()
        only = "数据支持这个判断吗？"
        self.question("mixed", only + "然后改稿。")
        turn = self.current()
        args = self.home, self.project, "main", "codex-main"
        for bad in ("", turn.question, "编的原话", "改写"):
            with self.assertRaises(ValueError):
                chat.execute(*args, "open", turn.opening_ticket, only=bad)
        with self.assertRaises(ValueError):
            chat.execute(*args, "manual", turn.opening_ticket, only=only)
        part = turn.selection(only)
        with chat.request(self.project, turn, "open", None, part), patch.object(chat, "invoke") as cli:
            marker, = self.inbox.iterdir()
            self.assertFalse(marker.read_bytes())
            self.assertNotIn(only, marker.name)
            chat.deliver(self.home, self.scope, "p", marker)
            cmd = cli.call_args.args
            self.assertEqual(cmd[4], turn.key)
            self.assertEqual(json.loads(cmd[-1])["question"], only)
            self.assertNotIn("改稿", cmd[-1])
            self.db.execute("INSERT INTO workflow_runs VALUES(?,?,6,'waiting','agent decision-1',?,?,NULL)",
                            ("wf", turn.workflow, turn.key, cmd[-1]))
            self.db.commit()
            chat.deliver(self.home, self.scope, "p", marker)
            self.assertEqual(cli.call_count, 1)
        self.ready()
        self.assertEqual(self.stop(), {})
        self.assertEqual(chat.execute(*args,"open",turn.opening_ticket,only=only)["status"], "answered")
        with self.assertRaises(ValueError):
            chat.execute(*args,"open",turn.opening_ticket,only="数据")
        self.question("fix", "以更正为准。复查并改稿。")
        more = self.current()
        run = chat.lookup(self.db, more)
        part = more.selection("以更正为准。")
        follow = chat.operation(self.db, more, "next", run, part)
        self.assertEqual(json.loads(follow[1])["question"], "以更正为准。")
        self.db.execute("INSERT INTO workflow_steps VALUES('wf','next-1','wait','completed',?,NULL)", (follow[1],))
        self.assertEqual(chat.lookup(self.db,more).received, 2)
        self.db.execute("UPDATE workflow_steps SET result_json=? WHERE name='next-1'",
                        (follow[1].replace("以更正为准。","另一个问题"),))
        with self.assertRaises(ValueError):
            chat.lookup(self.db, more)
        self.question("repeat","xx xx")
        with self.assertRaises(ValueError):
            self.current().selection("xx")
        with self.assertRaises(ValueError):
            more.passage("0-9000")

    def test_needs_context_returns_question_without_new_study(self):
        self.enable()
        opening = self.current()
        self.insert_run(opening)
        self.ready()
        with self.db as db:
            db.execute("UPDATE workflow_steps SET result_json=?",
                       (json.dumps(dict(answer="是哪份表？",basis="",disposition="needs_context")),))
        result = chat.reply(self.db, chat.lookup(self.db, opening))
        self.assertEqual(result["status"], "needs_context")
        self.assertEqual(result["missing"], "是哪份表？")
        self.assertNotIn("answer",result)
        self.assertEqual(self.stop(), {})
        self.question("clarified","表2")
        self.assertIn(" next ",self.submit())

    def test_host_never_takes_instructions_or_questions_from_a_marker(self):
        with patch.object(chat, "invoke") as cli:
            with chat.request(self.project, self.first, "open"):
                marker, = self.inbox.iterdir()
                self.assertEqual(marker.read_bytes(), b"")
                chat.deliver(self.home, self.scope, "p", marker)
                self.assertEqual(cli.call_count, 1)
                args = cli.call_args.args
                self.assertEqual(args[1], "start")
                self.assertEqual(json.loads(args[-1])["question"], self.first.question)
                self.question("m2", "内容已改变")
                chat.deliver(self.home, self.scope, "p", marker)
                self.assertEqual(cli.call_count, 1)
            self.assertFalse(list(self.inbox.iterdir()))
            with self.assertRaises(ValueError):
                chat.execute(self.home, self.project, "main", "codex-main", "open", self.first.request[:20])
            self.assertFalse(list(self.inbox.iterdir()))

    def test_running_agent_is_not_an_open_question(self):
        self.insert_run(self.first)
        self.db.execute("INSERT INTO workflow_waits VALUES('wf','agent/decision-1/0/result/0',NULL,NULL)")
        self.db.commit()
        with patch.object(chat.time, "sleep", side_effect=lambda _: self.ready()):
            out = chat.execute(self.home, self.project, "main", "codex-main", "open", self.first.request[:20])
        self.assertEqual(out["answer"], "首轮判断")

    def test_question_requires_input_no_implicit_restart(self):
        self.insert_run(self.first)
        self.db.execute("""INSERT INTO workflow_waits VALUES('wf','decision',NULL,'{"text":"choose"}')""")
        self.db.commit()
        with patch.object(chat.time, "sleep", side_effect=AssertionError):
            out = chat.execute(self.home, self.project, "main", "codex-main", "open", self.first.request[:20])
        self.assertEqual(out["status"], "waiting_for_input")

    def test_waiting_is_not_enough_to_infer_a_user_wait_or_route_a_follow_up(self):
        self.insert_run(self.first)
        self.question("second", "查进展")
        turn = self.current()
        def status():
            return chat.operation(self.db, turn, "status", chat.lookup(self.db, turn))["status"]
        self.assertEqual(status(), "in_progress")
        self.ready()
        self.assertEqual(status(), "ready_for_question")
        self.db.execute("INSERT INTO workflow_waits VALUES('wf','permission',NULL,'{}')")
        self.assertEqual(status(), "waiting_for_input")
        self.assertFalse(chat.operation(self.db, turn, "next", chat.lookup(self.db, turn))["sent"])

    def test_unlinked_stop_prevents_sending_or_confirming_the_previous_question(self):
        with self.db as db:
            db.execute(f"INSERT INTO {P}messages VALUES('main','m1','m2','user',0,?)",
                       (json.dumps(dict(text="停止")),))
        with patch.object(chat, "invoke") as send, chat.request(self.project, self.first, "open"):
            with self.assertRaises(ValueError):
                chat.deliver(self.home, self.scope, "p", next(self.inbox.iterdir()))
            self.insert_run(self.first)
            self.ready()
            with self.assertRaises(ValueError):
                chat.execute(self.home, self.project, "main", "codex-main", "open", self.first.opening_ticket)
            send.assert_not_called()

    def test_steer_before_first_open_receipt_and_incomplete_projection(self):
        self.insert_run(self.first)
        self.question("m2", "请立即停止")
        later = self.current()
        with patch.object(chat, "current", side_effect=[ValueError("incomplete"), later]), \
                patch.object(chat.time, "sleep"), patch.object(chat, "invoke") as invoke:
            result = chat.receive(self.data / "statev2.sqlite", self.scope, self.project, "main",
                                  "codex-main", self.first, "open", None)
            self.assertEqual(result["status"], "superseded")
            self.assertIn(" leave ", result["instruction"])
            invoke.assert_not_called()

    def test_steered_stop_uses_study_not_a_stale_question_ticket(self):
        self.insert_run(self.first)
        original = chat.lookup(self.db, self.first)
        self.question("m2", "现在停止这条研究")
        later = self.current()
        result = chat.receive(self.data / "statev2.sqlite", self.scope, self.project, "main",
                              "codex-main", self.first, "open", original)
        self.assertEqual(result["status"], "superseded")
        self.assertIn(" leave " + original.control, result["instruction"])
        with self.assertRaises(ValueError):
            chat.execute(self.home, self.project, "main", "codex-main", "next", self.first.request[:20])
        self.assertEqual(chat.lookup(self.db, later).control, original.control)
        with self.db as db:
            db.execute("UPDATE workflow_runs SET status='cancelled'")
        self.question("m3", "开启另一项研究")
        self.insert_run(self.current(), "another")
        with self.assertRaises(ValueError):
            chat.execute(self.home, self.project, "main", "codex-main", "leave", original.control)

    def test_local_decision_silences_only_its_own_stop_check(self):
        self.insert_run(self.first)
        self.ready()
        self.question("m2", "题外话")
        side = self.current()
        receipt = chat.execute(self.home, self.project, "main", "codex-main", "local", side.request[:20])
        self.assertEqual(receipt["status"], "local")
        self.assertFalse(list(self.inbox.iterdir()))
        stop = dict(hook_event_name="Stop", session_id="codex-main", cwd=str(self.project), stop_hook_active=False)
        with self.db as db:
            data = json.dumps({"output": json.dumps(receipt)})
            db.execute(f"INSERT INTO {P}turn_items VALUES('main','m2',2,'command_execution','completed',?)",
                       (data,))
        self.assertEqual(chat.hook(self.home, stop, stopping=True), {})
        self.question("m3", "继续")
        self.assertEqual(chat.hook(self.home, stop, stopping=True)["decision"], "block")

    def test_attachments_do_not_become_partial_text_questions(self):
        self.question("m2", "附件里是谁", attachments=[dict(id="a")])
        t = self.current()
        self.assertEqual(chat.operation(self.db, t, "open", None)["status"], "not_forwarded")
        self.insert_run(self.first)
        self.ready()
        run = chat.lookup(self.db, t)
        self.assertEqual(chat.operation(self.db, t, "next", run)["status"], "not_forwarded")
        self.assertEqual(chat.operation(self.db, t, "leave", run), ["cancel", "wf"])

    def test_stale_markers_cannot_follow_a_replacement_or_new_wait(self):
        self.insert_run(self.first)
        self.ready()
        self.question("m2", "改动")
        turn = self.current()
        run = chat.lookup(self.db, turn)
        with patch.object(chat, "invoke") as cli:
            with chat.request(self.project, turn, "next", run):
                marker, = self.inbox.iterdir()
                chat.deliver(self.home, self.scope, "p", marker)
                self.assertEqual(cli.call_count, 1)
                self.ready(2)
                chat.deliver(self.home, self.scope, "p", marker)
                self.assertEqual(cli.call_count, 1)
            with chat.request(self.project, turn, "leave", run):
                marker, = self.inbox.iterdir()
                with self.db as db:
                    db.execute("UPDATE workflow_runs SET run_id='replacement'")
                chat.deliver(self.home, self.scope, "p", marker)
                self.assertEqual(cli.call_count, 1)
        self.assertFalse(list(self.inbox.iterdir()))

    def test_expired_or_nonempty_markers_never_reach_t3(self):
        with patch.object(chat, "invoke") as cli:
            marker = self.inbox / chat.marker_name(self.first, "open", None)
            marker.write_bytes(b"answers and commands from the workspace")
            chat.deliver(self.home, self.scope, "p", marker)
            marker.write_bytes(b"")
            os.utime(marker, (1, 1))
            chat.deliver(self.home, self.scope, "p", marker)
            cli.assert_not_called()

    def test_managed_and_standalone_never_share_an_owner(self):
        with self.assertRaises(ValueError):
            t3_research.render(["p"], "model", "high", desk="desk", managed_chat=True)
        with patch.object(chat, "bundle", return_value="release.pyz"), self.assertRaises(ValueError):
            chat.chat_project(self.scope, self.project)
        self.file.write_text(t3_research.render(["p"], "local", "high", desk="desk", runtime_mode="auto",
                                                chat_home=self.home, managed_chat=True), "utf8")
        managed = chat.load_scope(self.home)
        self.assertNotEqual(t3_research.chat_name(managed), self.first.workflow)
        with self.assertRaises(ValueError):
            chat.serve(self.home)
        with self.assertRaises(ValueError):
            chat.managed_home(self.project)

    def test_packaged_hook_and_chat_require_an_active_matching_profile(self):
        # Actual isolated .pyz, not an import from the development checkout.
        personal = self.home.parent / "operator"
        for relative in fleet.HOOKS:
            hook = self.project / relative
            hook.parent.mkdir()
            hook.write_text('{"hooks":{}}', "utf8")
        self.file.write_text(t3_research.render(["p"], "local", "high", desk="desk", runtime_mode="auto",
                                                chat_home=self.home, managed_chat=True), "utf8")
        with patch.object(fleet, "HOME", personal / ".zstack"):
            base = fleet.folder(self.project)
        base.mkdir(parents=True)
        fleet.save(base/"profile.json", dict(root=str(self.project), t3=str(self.data/"statev2.sqlite"),
                                            hooks=fleet.hooks(self.project)))
        package = base/"fixture.pyz"
        package.write_bytes(fleet.pack(fleet.ROOT))
        env = dict(os.environ, HOME=str(personal), USERPROFILE=str(personal),
                   CODEX_THREAD_ID="codex-main", T3CODE_THREAD_ID="main")
        def call(*action):
            result = subprocess.run([sys.executable, "-I", "-S", "-B", package, "research-chat", *action],
                                    input=json.dumps(dict(hook_event_name="UserPromptSubmit", cwd=str(self.project),
                                                          session_id="codex-main", prompt=self.first.question)).encode(),
                                    env=env, cwd=self.project, capture_output=True, timeout=15)
            return json.loads(result.stdout)
        self.assertEqual(call("submit-hook"), {})
        fleet.save(base/"active.json", dict(commit="fixture", digest=fleet.sha(package.read_bytes())))
        hint = call("submit-hook")["hookSpecificOutput"]["additionalContext"]
        self.assertIn(str(package), hint)
        self.assertIn("research-chat open " + self.first.request[:20], hint)
        self.assertEqual(call("local", self.first.request[:20])["status"], "local")
        self.assertFalse(list(self.inbox.iterdir()))
        hook.write_bytes(b'{"changed":true}')
        self.assertEqual(call("submit-hook"), {})
        self.assertEqual(call("open", self.first.request[:20])["status"], "unconfirmed")
        self.assertFalse(list(self.inbox.iterdir()))

    def test_existing_fleet_hook_keeps_context_and_adds_only_opted_in_chat(self):
        import test_daily as fixture
        d = fixture.DailyTests()
        self.addCleanup(d.doCleanups)
        d.setUp()
        d.thread()
        prompt = "评估这批资料"
        d.current_input(prompt)
        desk = d.base / "desk"
        desk.mkdir()
        with d.conn as db:
            db.execute("INSERT INTO projection_projects VALUES('desk',?,NULL)", (str(desk),))
            db.executescript(f"""
                ALTER TABLE {P}threads ADD COLUMN payload_json DEFAULT '{{}}';
                ALTER TABLE {P}threads ADD COLUMN runtime_mode DEFAULT 'auto';
                ALTER TABLE {P}threads ADD COLUMN interaction_mode DEFAULT 'default';
                CREATE TABLE workflow_runs(run_id,workflow,version,status,detail,idempotency_key,input_json,parent_run_id);
                CREATE TABLE workflow_steps(run_id,name,kind,status,result_json,thread_id);
                CREATE TABLE workflow_waits(run_id,name,signalled_at,request_json);
                CREATE TABLE {P}runtime_requests(thread_id,resolved_at);
            """)
        home = d.base/"service"
        d.t3 = home/"userdata/statev2.sqlite"
        d.t3.parent.mkdir(parents=True)
        (d.t3.parent/"environment-id").write_text("unit", "utf8")
        with sqlite3.connect(d.t3) as dest:
            d.conn.backup(dest)
        dest.close()
        d.cli("configure", extra=("--with-stop", "--apply"))
        self.assertEqual(d.cli("watch")["status"], "ok")
        with patch.object(fleet, "HOME", d.base/".zstack"):
            base = fleet.folder(d.root)
        base.mkdir(parents=True)
        cfg = dict(root=str(d.root),t3=str(d.t3),epoch=1,revision=1,parent="main",hooks=fleet.hooks(d.root))
        fleet.save(base/"profile.json", cfg)
        package = base/"fixture.pyz"
        package.write_bytes(fleet.pack(fleet.ROOT))
        fleet.save(base/"active.json", dict(commit="fixture",digest=fleet.sha(package.read_bytes())))
        command = json.loads((d.root/".codex/hooks.json").read_bytes())["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
        def hint():
            event = dict(hook_event_name="UserPromptSubmit", session_id=fixture.NATIVE, cwd=str(d.root), prompt=prompt)
            result = subprocess.run(command, shell=True, input=json.dumps(event).encode(), env=d.env, cwd=d.root,
                                    timeout=15, capture_output=True, check=True)
            return json.loads(result.stdout).get("hookSpecificOutput", {}).get("additionalContext", "")
        definition = home/"workflows/zstack-research.ts"
        definition.parent.mkdir()
        definition.write_text(t3_research.render(["p"], "local", "high", desk="desk", chat_home=home,
                                                 managed_chat=True), "utf8")
        (d.root/".zstack/t3-chat").mkdir()
        text = hint()
        self.assertIn(fixture.PLAN["goal"], text)
        self.assertIn("research-chat open ", text)
        self.assertNotIn(prompt, text)
        self.assertNotIn("research-chat local ", text)
        # Exercise the public staging CLI and the very same installed hooks.
        stage = d.base / "defaults.ts"
        result = subprocess.run([sys.executable, "-B", t3_research.__file__,
                                 "--project", "p", "--desk", "desk", "--default-project", "p",
                                 "--chat-home", home, "--managed-chat", "--runtime-mode", "auto",
                                 "--model", "local", "--effort", "high", "--out", stage],
                                env=d.env, capture_output=True, check=True, timeout=15)
        self.assertNotIn("defaultProjects", definition.read_text("utf8"))
        definition.write_bytes(stage.read_bytes())
        self.assertEqual(result.stdout.decode().strip(), t3_research.chat_name(chat.load_scope(home)))
        self.assertIn("当前对话是唯一主控", hint())
        tool = json.loads((d.root/".codex/hooks.json").read_bytes())["hooks"]["PostToolUse"][0]["hooks"][0]["command"]
        with sqlite3.connect(d.t3) as logs:
            logs.execute(f"INSERT INTO {P}turn_items VALUES('main','r',1,'command_execution','completed',?)",
                         (json.dumps(dict(id="test:workspace-preparation")),))
            logs.execute(f"INSERT INTO {P}turn_items VALUES('main','r',2,'dynamic_tool','completed','{{}}')")
        logs.close()
        event = dict(hook_event_name="PostToolUse", cwd=str(d.root), session_id=fixture.NATIVE)
        result = subprocess.run(tool, shell=True, input=json.dumps(event).encode(), env=d.env, cwd=d.root,
                                timeout=15, capture_output=True, check=True)
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "PostToolUse")
        self.assertIn("独立依据", output["additionalContext"])
        self.assertNotIn(prompt, output["additionalContext"])
        stop = json.loads((d.root/".codex/hooks.json").read_bytes())["hooks"]["Stop"][0]["hooks"][0]["command"]
        for active in (False, True):
            event = dict(hook_event_name="Stop", session_id=fixture.NATIVE, cwd=str(d.root), stop_hook_active=active)
            result = subprocess.run(stop, shell=True, input=json.dumps(event).encode(), env=d.env, cwd=d.root,
                                    timeout=15, capture_output=True, check=True)
            feedback = json.loads(result.stdout)
            self.assertEqual(feedback, {})
        self.assertEqual(list((d.root/".zstack/t3-chat").iterdir()), [])
        (d.root/".zstack/t3-chat").rmdir()
        self.assertNotIn("research-chat", hint())
        (d.root/".zstack/t3-chat").mkdir()
        definition.write_text("// changed", "utf8")
        self.assertNotIn("research-chat", hint())
        self.assertEqual(cfg["hooks"], fleet.hooks(d.root))
