"""Only synthetic projection data. No live T3 process, project or home directory."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from zstack.local_t3 import _open
from zstack.observe import observe


SINCE = "2026-01-01T00:00:00Z"
BEFORE = "2025-12-31T23:00:00Z"
START = "2026-01-01T00:00:00.000001Z"
DONE = "2026-01-01T00:00:02.000001Z"
THREADS = "orchestration_v2_projection_threads"
RUNS = "orchestration_v2_projection_runs"
ITEMS = "orchestration_v2_projection_turn_items"
MESSAGES = "orchestration_v2_projection_messages"
CHILDREN = "orchestration_v2_projection_subagents"


class ObserveTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "观测 #1.sqlite"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript(f"""
            CREATE TABLE projection_projects(project_id,workspace_root,deleted_at);
            CREATE TABLE {THREADS}(thread_id,project_id,created_at,deleted_at,fork_run_ids_json);
            CREATE TABLE {RUNS}(thread_id,run_id,ordinal,status,requested_at,completed_at);
            CREATE TABLE {ITEMS}(thread_id,run_id,ordinal,type,status,payload_json);
            CREATE TABLE {MESSAGES}(thread_id,run_id,message_id,role,streaming,created_at,payload_json);
            CREATE TABLE {CHILDREN}(thread_id,child_thread_id,status,started_at,updated_at,completed_at);
        """)
        self.db.executemany("INSERT INTO projection_projects VALUES(?,?,?)", [
            ("p", str(self.root), None), ("other", str(self.root)+"2", None),
            ("deleted", str(self.root), DONE)])
        self.thread("parent", born=BEFORE)

    def thread(self, name, *, project="p", born=START, fork=None, deleted=None, parent=None):
        self.db.execute(f"INSERT INTO {THREADS} VALUES(?,?,?,?,?)", (name, project, born, deleted, fork))
        if parent:
            self.db.execute(f"INSERT INTO {CHILDREN} VALUES(?,?,NULL,NULL,NULL,NULL)", (parent, name))

    def turn(self, ordinal, status="completed", *, thread="parent", started=START, done=DONE):
        run = f"{thread}-r{ordinal}"
        self.db.execute(f"INSERT INTO {RUNS} VALUES(?,?,?,?,?,?)",
                        (thread, run, ordinal, status, started, done))
        return run

    def message(self, run, text="sensitive", *, thread="parent", pos=7, phase="final_answer",
                kind="assistant_message", status="completed", role="assistant", streaming=0,
                at=START, **extra):
        msg = f"{run}-m{pos}"
        self.db.execute(f"INSERT INTO {ITEMS} VALUES(?,?,?,?,?,?)", (
            thread, run, pos, kind, status, json.dumps(dict(messageId=msg, phase=phase))))
        self.db.execute(f"INSERT INTO {MESSAGES} VALUES(?,?,?,?,?,?,?)", (
            thread, run, msg, role, streaming, at, json.dumps(dict(text=text, **extra))))

    def observe(self, parent="parent", root=None):
        self.db.commit()
        return observe(self.path, root or self.root, parent, since=SINCE)

    def test_exact_binding_excludes_deleted_forks_children_and_foreign_workspaces(self):
        self.thread("elsewhere", project="other")
        self.thread("child", parent="parent")
        self.thread("fork", fork='["prior"]')
        self.thread("deleted", deleted=DONE)
        self.thread("project-gone", project="deleted")
        for name in ("elsewhere", "fork", "child", "deleted", "project-gone", "unknown", "' OR 1=1"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.observe(name)
        with self.assertRaises(ValueError):
            self.observe(root=self.root.parent)

    def test_post_activation_final_only_with_stable_identity_and_real_latest_state(self):
        self.thread("sibling")
        self.message(self.turn(1, thread="sibling"), thread="sibling")
        self.message(self.turn(1, started=BEFORE))
        self.message(self.turn(2, started=SINCE))
        run = self.turn(3)
        self.message(run, pos=1, phase="commentary")
        self.message(run, pos=2, kind="command_execution")
        self.message(run, pos=3, phase="analysis")
        self.message(run, "保留待核结论")
        self.message(self.turn(4, "failed"))
        self.message(self.turn(5, "cancelled"))
        self.message(self.turn(6, "running", done=None))
        self.db.commit()
        before = self.path.read_bytes()
        result = self.observe()
        self.assertEqual(result, self.observe())
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["parent"], dict(thread="parent", run="parent-r6", status="running",
                                                started_at=START, completed_at=None, at=START))
        self.assertEqual(result["excerpts"], [dict(thread="parent", run=run, message=run+"-m7",
                                                  text="保留待核结论", at=DONE, verified=False,
                                                  truncated=False)])
        self.assertNotIn("sensitive", str(result))

    def test_phase_less_acp_requires_exact_terminal_message_and_node(self):
        self.db.executescript(f"""
            ALTER TABLE {RUNS} ADD COLUMN provider;
            ALTER TABLE {RUNS} ADD COLUMN provider_thread_id;
            ALTER TABLE {RUNS} ADD COLUMN payload_json;
            CREATE TABLE orchestration_v2_projection_nodes(
                thread_id,run_id,node_id,root_node_id,kind,status);
            INSERT INTO {RUNS} VALUES ('parent','r',1,'completed','{START}','{DONE}',
              'antigravity','pt','{{"rootNodeId":"root"}}');
            INSERT INTO orchestration_v2_projection_nodes VALUES
               ('parent','r','node','root','assistant_message','completed');
            INSERT INTO {ITEMS} VALUES ('parent','r',2,'checkpoint','completed','{{}}');
        """)
        data=dict(threadId="parent", runId="r", nodeId="node", text="sample answer",streaming=False)
        item=dict(data,messageId="m",providerThreadId="pt",type="assistant_message",
                  nativeItemRef=dict(driver="antigravity"),status="completed",parentItemId=None)
        message=dict(data, id="m",role="assistant",creationSource="provider")
        self.db.execute(f"INSERT INTO {ITEMS} VALUES ('parent','r',1,'assistant_message','completed',?)",
                        (json.dumps(item),))
        self.db.execute(f"INSERT INTO {MESSAGES} VALUES ('parent','r','m','assistant',0,?,?)",
                        (START,json.dumps(message)))
        result=self.observe()
        self.assertEqual(result["status"],"ok")
        self.assertEqual(result["excerpts"][0]["text"],data["text"])
        self.assertFalse(result["excerpts"][0]["verified"])
        for stmt in [
            f"UPDATE {RUNS} SET provider='codex'",
            f"UPDATE {ITEMS} SET type='command_execution' WHERE ordinal=2",
            f"UPDATE {MESSAGES} SET payload_json=json_set(payload_json,'$.text','other')",
            f"UPDATE {ITEMS} SET payload_json=json_set(payload_json,'$.parentItemId','sub')",
            "UPDATE orchestration_v2_projection_nodes SET root_node_id='different'",
            f"UPDATE {ITEMS} SET payload_json=json_set(payload_json,'$.phase',NULL)",
        ]:
            with self.subTest(stmt=stmt):
                self.db.execute("SAVEPOINT test")
                self.db.execute(stmt)
                self.assertIsNone(self._read_draft())
                self.db.execute("ROLLBACK TO test")
                self.db.execute("RELEASE test")

    def _read_draft(self):
        from zstack.observe import _answer
        state=dict(thread="parent",run="r",started_at=START,completed_at=DONE)
        try:
            return _answer(self.db,state,"created_at")
        except ValueError:
            return None

    def test_excludes_examples_protocol_quotes_code_and_unclosed_fences(self):
        text = ("核对清单。\n```py\nsensitive\n```\n> sensitive\n"
                "    sensitive\n示例：\nsensitive\n\nZSTACK/3 sensitive\n"
                "复查目录。\n~~~\nsensitive")
        self.message(self.turn(1), text)
        self.message(self.turn(2), "ZSTACK/1 sensitive")
        self.message(self.turn(3), "Example: sensitive")
        result = self.observe()
        self.assertEqual([x["text"] for x in result["excerpts"]], ["核对清单。\n复查目录。"])
        self.assertNotIn("sensitive", str(result))

    def test_invalid_public_projection_never_reuses_an_earlier_item(self):
        for n, options in enumerate([
                dict(phase=None), dict(role="user"), dict(status="running"), dict(streaming=1),
                dict(sourceThreadId="someone"), dict(textTruncated=True), dict(at=BEFORE),
                dict(kind="assistant_message", phase="commentary")]):
            run = self.turn(n)
            self.message(run, pos=1)
            self.message(run, **options)
        result = self.observe()
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["excerpts"], [])
        self.assertNotIn("sensitive", str(result))

    def test_broken_duplicate_or_unsupported_latest_run_cannot_inherit_success(self):
        self.assertEqual(self.observe()["parent"]["status"], "unknown")
        self.message(self.turn(1), "原先的公开答复")
        for n, changes in enumerate([dict(status="rolled_back"), dict(done=None), dict(done=BEFORE),
                                     dict(started=None), dict(started="not a timestamp")], 2):
            self.message(self.turn(n, **changes))
            result = self.observe()
            self.assertEqual(result["status"], "degraded")
            self.assertEqual(result["parent"]["status"], "unknown")
            self.assertNotIn("sensitive", str(result))
        self.turn(8)
        self.turn(8)
        self.assertEqual(self.observe()["parent"]["status"], "unknown")

    def test_unknown_or_malformed_message_link_does_not_read_another_run(self):
        self.message(self.turn(1))
        self.message(self.turn(2))
        self.db.execute(f"UPDATE {MESSAGES} SET run_id='parent-r2' WHERE run_id='parent-r1'")
        self.db.execute(f"UPDATE {ITEMS} SET payload_json='not-json' WHERE run_id='parent-r2'")
        result = self.observe()
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["excerpts"], [])
        self.assertNotIn("sensitive", str(result))

    def test_only_direct_child_lifecycle_never_child_messages(self):
        self.turn(1, "waiting", done=None)
        for child, status in (("live","running"), ("queued","preparing"), ("done","completed"),
                              ("stopped","interrupted"), ("error","failed")):
            self.thread(child, parent="parent")
            self.turn(1, thread=child)
            run = self.turn(2, status, thread=child, done=None if child in ("live", "queued") else DONE)
            self.message(run, thread=child)
        self.thread("grandchild", parent="live")
        self.thread("sibling")
        self.thread("other-child", parent="sibling")
        statements = []

        @contextmanager
        def trace(path):
            with _open(path) as db:
                db.set_trace_callback(statements.append)
                yield db

        with patch("zstack.observe._open", trace):
            result = self.observe()
        self.assertFalse(any(f"FROM {table}" in sql for sql in statements for table in (ITEMS, MESSAGES)))
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["parent"]["status"], "waiting")
        self.assertEqual({c["thread"]: c["status"] for c in result["children"]},
                         dict(live="running", queued="waiting", done="completed",
                              stopped="failed", error="failed"))
        self.assertNotIn("sensitive", str(result))

    def test_no_child_completion_assumed_from_dispatch_or_parent_success(self):
        self.turn(1)
        self.thread("missing-run", parent="parent")
        self.thread("outside", project="other", parent="parent")
        self.thread("removed", deleted=DONE, parent="parent")
        self.thread("before", born=BEFORE, parent="parent")
        self.turn(1, thread="before", started=BEFORE)
        self.db.execute(f"UPDATE {CHILDREN} SET status='completed' WHERE child_thread_id='missing-run'")
        result = self.observe()
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["parent"]["status"], "completed")
        child, = result["children"]
        self.assertEqual((child["thread"], child["run"], child["at"], child["status"]),
                         ("missing-run", None, None, "unknown"))

    def test_native_lifecycle_requires_its_own_origin_owner_link_and_interval(self):
        parent = self.turn(1)
        later = self.turn(2, started=DONE)
        self.thread("worker", parent="parent", born="2026-01-01T00:00:01.412Z")
        for col in ("origin", "run_id", "subagent_id", "completion_delivery_state"):
            self.db.execute(f"ALTER TABLE {CHILDREN} ADD COLUMN {col}")
        # The provider reports start time in whole seconds. The thread clock is finer.
        start = "2026-01-01T00:00:01.000Z"
        defaults = dict(origin="provider_native", run_id=parent, subagent_id="assignment",
                        status="completed", started_at=start, completed_at=DONE,
                        updated_at=DONE, completion_delivery_state=None)
        for expected, override in (
            ("completed", {}), ("waiting", {"completion_delivery_state":"pending"}),
            ("failed", {"status":"interrupted"}), ("unknown", {"completion_delivery_state":"disposed"}),
            ("running", {"status":"running", "completed_at":None}),
            ("unknown", {"origin":"delegated"}), ("unknown", {"origin":None}),
            ("unknown", {"run_id":"other"}), ("unknown", {"subagent_id":None}),
            ("unknown", {"run_id":later}),
            ("unknown", {"started_at":"2026-01-01T00:00:01.320Z"}),
            ("unknown", {"started_at":BEFORE}), ("unknown", {"completed_at":None}),
            ("unknown", {"completed_at":start}), ("unknown", {"started_at":None}),
            ("unknown", {"updated_at":start}),
            ("unknown", {"completion_delivery_state":"unrecognized"}),
        ):
            with self.subTest(override=override):
                values = dict(defaults, **override)
                self.db.execute(f"UPDATE {CHILDREN} SET "+",".join(k+"=?" for k in values),
                                tuple(values.values()))
                result = self.observe()
                child, = result["children"]
                self.assertEqual((child["status"],child["run"],child.get("ordinal")),
                                 (expected,None,None))
                self.assertEqual(result["status"], "degraded" if expected=="unknown" else "ok")
        self.db.execute(f"UPDATE {CHILDREN} SET completion_delivery_state=NULL")
        self.db.execute(f"INSERT INTO {RUNS} SELECT * FROM {RUNS} WHERE run_id=?", (parent,))
        self.assertEqual(self.observe()["children"][0]["status"],"unknown")
        self.db.execute(f"DELETE FROM {RUNS} WHERE rowid=last_insert_rowid()")
        self.assertEqual(self.observe()["children"][0]["status"],"completed")
        self.db.execute(f"INSERT INTO {CHILDREN} SELECT * FROM {CHILDREN}")
        self.assertEqual(self.observe()["children"][0]["status"],"unknown")

    def test_bounded_window_and_explicit_truncation(self):
        for n in range(10):
            self.message(self.turn(n), "句" * 1500)
        for n in range(65):
            name = f"child-{n}"
            self.thread(name, parent="parent")
            self.turn(1, thread=name)
        result = self.observe()
        self.assertTrue(result["more"])
        self.assertEqual([x["run"] for x in result["excerpts"]], [f"parent-r{i}" for i in range(2,10)])
        self.assertTrue(all(x["truncated"] and len(x["text"]) == 1200 for x in result["excerpts"]))
        self.assertEqual(len(result["children"]), 64)
        self.assertEqual(result["status"], "degraded")

    def test_live_wal_is_visible_missing_sidecars_never_created(self):
        self.db.commit()
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA wal_autocheckpoint=0")
        self.message(self.turn(1), "尚未检查点的公开结论")
        self.db.commit()
        log = Path(str(self.path) + "-wal")
        before = log.read_bytes()
        self.assertEqual(self.observe()["excerpts"][0]["text"], "尚未检查点的公开结论")
        self.assertEqual(log.read_bytes(), before)
        self.db.close()
        with self.assertRaises(ValueError):
            observe(self.path, self.root, "parent", since=SINCE)
        self.assertFalse(log.exists())
        self.assertFalse(Path(str(self.path) + "-shm").exists())

    def test_many_inactive_delegations_do_not_hide_new_run_in_an_old_thread(self):
        for n in range(150):
            child = f"historical-{n:03d}"
            self.thread(child, parent="parent", born=BEFORE)
            self.turn(1, thread=child, started=BEFORE, done=SINCE)
        self.db.execute(f"UPDATE {CHILDREN} SET started_at=?,updated_at=?", (BEFORE, SINCE))
        self.turn(2, "running", thread="historical-149", done=None)
        self.thread("new", parent="parent")
        self.turn(1, thread="new")
        result = self.observe()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["issues"], [])
        self.assertEqual({c["thread"]: c["status"] for c in result["children"]},
                         {"historical-149":"running", "new":"completed"})

    def test_interrupted_disposed_delegation_cannot_inherit_later_child_success(self):
        parent_run = self.turn(1)
        self.thread("worker", parent="parent")
        self.turn(1, "interrupted", thread="worker")
        latest = self.turn(2, thread="worker", started="2026-01-01T01:00:00Z",
                           done="2026-01-01T02:00:00Z")
        self.db.execute(f"ALTER TABLE {CHILDREN} ADD COLUMN run_id")
        self.db.execute(f"ALTER TABLE {CHILDREN} ADD COLUMN completion_delivery_state")
        self.db.execute(f"""UPDATE {CHILDREN} SET run_id=?,status='interrupted',
                            completion_delivery_state='disposed',started_at=?,completed_at=?""",
                        (parent_run, START, DONE))
        child, = self.observe()["children"]
        self.assertEqual(child["parent_run"], parent_run)
        self.assertEqual(child["run"], latest)
        self.assertEqual(child["delegation"], "interrupted")
        self.assertEqual(child["delivery"], "disposed")
        self.assertEqual(child["status"], "failed")
        self.assertEqual(child["at"], DONE)
        self.db.execute(f"UPDATE {CHILDREN} SET status='completed'")
        child, = self.observe()["children"]
        self.assertEqual(child["status"], "unknown")

    def test_active_event_times_are_scoped_to_the_current_run_with_no_payload_access(self):
        run = self.turn(1, "running", done=None)
        self.thread("worker", parent="parent")
        worker_run = self.turn(2, "running", thread="worker", done=None)
        self.thread("closed", parent="parent")
        closed_run = self.turn(1, thread="closed")
        self.db.execute("""CREATE TABLE orchestration_v2_events(
                        sequence,thread_id,run_id,occurred_at,payload_json)""")
        later = "2026-01-01T04:00:00Z"
        self.db.executemany("""INSERT INTO orchestration_v2_events
                            VALUES(?,?,?,?,'sensitive')""", [
            (1, "parent", run, DONE), (2, "worker", worker_run, "2026-01-01T02:00:00Z"),
            (3, "unrelated", run, later), (4, "worker", "other-run", later),
            (5, "closed", closed_run, later)])
        statements = []

        @contextmanager
        def trace(path):
            with _open(path) as db:
                db.set_trace_callback(statements.append)
                yield db

        with patch("zstack.observe._open", trace):
            result = self.observe()
        self.assertEqual(result["parent"]["status"], "running")
        self.assertEqual(result["parent"]["at"], DONE)
        self.assertEqual({c["thread"]:c["at"] for c in result["children"]},
                         {"worker":"2026-01-01T02:00:00.000000Z", "closed":DONE})
        queries = [sql for sql in statements if "FROM orchestration_v2_events" in sql]
        self.assertEqual(len(queries), 2)
        self.assertFalse(any("payload_json" in sql or "closed" in sql for sql in queries))
        self.assertNotIn("sensitive", str(result))

    def test_space_separators_are_display_only_and_raw_message_stays_identifiable(self):
        raw = "研究\u3000问题\nA\u00a0B\u2009C\u202fD\n> 隐去\u3000引文"
        run = self.turn(1)
        self.message(run, raw)
        self.db.commit()
        sources = {}
        result = observe(self.path, self.root, "parent", since=SINCE, sources=sources)
        self.assertEqual(result["status"], "ok")
        excerpt, = result["excerpts"]
        self.assertEqual(excerpt["text"], "研究 问题\nA B C D")
        self.assertFalse(excerpt["verified"])
        self.assertEqual(sources[run][0], hashlib.sha256(raw.encode()).hexdigest())
        self.assertEqual(sources[run][2], excerpt["text"])

    def test_space_separators_never_mask_controls_or_hidden_formatting(self):
        for i, char in enumerate(("\0", "\t", "\u200b", "\u202e", "\ufeff"), 1):
            self.message(self.turn(i), "甲\u3000" + char + "乙")
        self.message(self.turn(6), "另一轮仍可用。")
        result = self.observe()
        self.assertEqual(result["status"], "degraded")
        self.assertEqual([x["text"] for x in result["excerpts"]], ["另一轮仍可用。"])

    def test_multiline_protocol_html_and_oversized_payload_never_enter_an_excerpt(self):
        self.message(self.turn(1), '合成样例核对完成。\nZSTACK/3 {\n  "key":"sensitive"\n}\n'
                     '<!--\nsensitive\n-->\n<pre>\nsensitive\n</pre>\n仍待独立核验。')
        self.message(self.turn(2), "sensitive" * 30000)
        self.message(self.turn(3), messageId="other")
        result = self.observe()
        self.assertEqual(result["status"], "degraded")
        self.assertNotIn("sensitive", str(result))
        self.assertEqual([x["text"] for x in result["excerpts"]],
                         ["合成样例核对完成。\n仍待独立核验。"])

    def test_no_success_with_pending_delivery_duplicate_assignment_or_reopened_child(self):
        self.thread("worker", parent="parent")
        self.turn(1, thread="worker")
        self.db.execute(f"ALTER TABLE {CHILDREN} ADD COLUMN completion_delivery_state")
        self.db.execute(f"""UPDATE {CHILDREN} SET status='completed',completion_delivery_state='pending',
                            started_at=?,completed_at=?""", (START, DONE))
        child, = self.observe()["children"]
        self.assertEqual(child["status"], "waiting")
        self.db.execute(f"UPDATE {CHILDREN} SET completion_delivery_state='delivered'")
        self.turn(2, thread="worker", started="2026-01-02T00:00:00Z", done="2026-01-02T12:00:00Z")
        child, = self.observe()["children"]
        self.assertEqual(child["status"], "unknown")
        self.db.execute(f"INSERT INTO {CHILDREN} SELECT * FROM {CHILDREN}")
        result = self.observe()
        self.assertEqual(result["status"], "degraded")
        child, = result["children"]
        self.assertEqual(child["status"], "unknown")
        self.assertIsNone(child["run"])
