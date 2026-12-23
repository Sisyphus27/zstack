"""A dedicated station binds only after its expected fresh user turn."""
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from examples.follow import locate, requested


class FollowTests(unittest.TestCase):
    def test_opening_checks(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / 'projection.sqlite'
            c = sqlite3.connect(db)
            try:
                c.executescript("""
                    CREATE TABLE projection_projects(project_id,workspace_root);
                    CREATE TABLE orchestration_v2_projection_threads(thread_id,project_id,fork_run_ids_json,created_at);
                    CREATE TABLE orchestration_v2_projection_runs(thread_id,ordinal,provider);
                    CREATE TABLE orchestration_v2_projection_messages(thread_id,role,payload_json);
                    INSERT INTO orchestration_v2_projection_threads VALUES ('n','p',NULL,'2026-01-01T03:00:00.000Z');
                    INSERT INTO orchestration_v2_projection_runs VALUES ('n',1,'x');
                """)
                c.execute("INSERT INTO projection_projects VALUES('p',?)",(str(Path(tmp).resolve()),))
                def get(since="2026-01-01T02:00:00.000Z",provider="x"):
                    c.commit()
                    return locate(db,tmp,provider,"继续",since)
                self.assertIsNone(get())
                q="INSERT INTO orchestration_v2_projection_messages VALUES ('n','user',?)"
                c.execute(q,(json.dumps(dict(text="继续",attachments=[])),))
                self.assertEqual(get(),"n")
                with self.assertRaises(ValueError):
                    get(provider="other")
                with self.assertRaises(ValueError):
                    get(since="2026-01-01T03:00:00.000Z")
                for msg in (dict(text="继续",attachments=["hint"]),dict(text="继续，提示")):
                    c.execute("UPDATE orchestration_v2_projection_messages SET payload_json=?",(json.dumps(msg),))
                    with self.assertRaises(ValueError):
                        get()
                c.execute("UPDATE orchestration_v2_projection_messages SET payload_json=?",(json.dumps(dict(text="继续")),))
                c.execute(q,(json.dumps(dict(text="继续")),))
                with self.assertRaises(ValueError):
                    get()
            finally:
                c.close()


class RequestTests(unittest.TestCase):
    order = dict(project="p", controller="codex", epoch=2, task="baseline", worker="node-b")
    command = "/bin/zsh -lc 'python3 -B relay.py dispatch baseline node-b'"
    output = json.dumps(dict(request=order, pending=True))

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "projection.sqlite"
        self.conn = sqlite3.connect(self.db)
        self.addCleanup(self.conn.close)
        self.conn.executescript("""
            CREATE TABLE orchestration_v2_projection_runs(thread_id,run_id,status,ordinal);
            CREATE TABLE orchestration_v2_projection_turn_items(thread_id,type,status,payload_json,run_id);
        """)

    def matches(self, *, thread="n", run_thread="n", run_status="running", ordinal=1,
                run_id="r", kind="command_execution", status="completed", **changes):
        payload = dict(dict(input=self.command, output=self.output, exitCode=0), **changes)
        with self.conn as c:
            c.execute("DELETE FROM orchestration_v2_projection_runs")
            c.execute("DELETE FROM orchestration_v2_projection_turn_items")
            c.execute("INSERT INTO orchestration_v2_projection_runs VALUES(?,?,?,?)",
                      (run_thread, "r", run_status, ordinal))
            c.execute("INSERT INTO orchestration_v2_projection_turn_items VALUES(?,?,?,?,?)",
                      (thread, kind, status, json.dumps(payload), run_id))
        return requested(self.db, "n", self.order)

    def test_first_run_exact_completed_command(self):
        self.assertTrue(self.matches())
        self.assertTrue(self.matches(run_status="completed", output=self.output+"\n"))

    def test_wrong_thread_run_or_non_command_never_requests_work(self):
        for changes in (dict(thread="other", run_thread="other"), dict(thread="other"),
                        dict(run_thread="other"), dict(run_id="other"), dict(ordinal=2),
                        dict(run_status="failed"), dict(run_status="cancelled"),
                        dict(status="running"), dict(status="failed"),
                        dict(kind="assistant_message", text=self.output)):
            with self.subTest(**changes):
                self.assertFalse(self.matches(**changes))

    def test_exit_input_and_output_must_agree_with_authorized_order(self):
        for code in (False, 0.0, "0", 1, None):
            with self.subTest(code=code):
                self.assertFalse(self.matches(exitCode=code))
        for command in (self.command.replace("node-b", "node-c"), self.command+" && true"):
            with self.subTest(command=command):
                self.assertFalse(self.matches(input=command))
        for key, value in dict(project="q", controller="other", epoch=1, task="other", worker="node-c").items():
            with self.subTest(key=key):
                wrong = dict(self.order, **{key:value})
                self.assertFalse(self.matches(output=json.dumps(dict(request=wrong, pending=True))))
        for output in ("", "claimed " + self.output, json.dumps(dict(request=self.order, pending=False))):
            with self.subTest(output=output):
                self.assertFalse(self.matches(output=output))
