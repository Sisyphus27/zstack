"""Exercise the local adapter with a tiny private, synthetic T3 projection."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from examples.rehearse import PLAN
from zstack.executor import execute
from zstack.intake import collect
from zstack.local_t3 import discover, snapshot
from zstack.runtime import apply


RUNS = "orchestration_v2_projection_runs"
ITEMS = "orchestration_v2_projection_turn_items"
MESSAGES = "orchestration_v2_projection_messages"
CHILDREN = "orchestration_v2_projection_subagents"
THREAD = "test:local"
REPORT = "ZSTACK/1 " + json.dumps(dict(
    attempt="task-1", kind="counter", summary="condition not met", facts={"value": 4}))


class LocalT3Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "本地 #1.sqlite"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript(f"""
          CREATE TABLE {RUNS}(thread_id,run_id,ordinal,status);
          CREATE TABLE {ITEMS}(thread_id,run_id,ordinal,type,status,payload_json);
          CREATE TABLE {MESSAGES}(thread_id,run_id,message_id,role,streaming,payload_json,created_at);
          CREATE TABLE {CHILDREN}(thread_id,child_thread_id);
          INSERT INTO {RUNS} VALUES ('{THREAD}', 'r', 1, 'running');
        """)

    def add(self, pos, text=REPORT, *, thread=THREAD, run="r", role="assistant",
            kind="assistant_message", phase="commentary", streaming=0):
        key = f"synthetic-{thread}-{pos}"
        self.db.execute(f"INSERT INTO {ITEMS} VALUES (?,?,?,?,?,?)",
                        (thread, run, pos, kind, "completed", json.dumps(dict(messageId=key, phase=phase))))
        self.db.execute(f"INSERT INTO {MESSAGES} VALUES (?,?,?,?,?,?,?)",
                        (thread, run, key, role, streaming, json.dumps(dict(text=text)), pos))
        self.db.commit()

    def delegate(self):
        # The delegation belongs to the parent run. The child's own run is "r".
        with self.db:
            for name in ("run_id", "status", "completion_delivery_state"):
                self.db.execute(f"ALTER TABLE {CHILDREN} ADD COLUMN {name}")
            self.db.execute(f"INSERT INTO {RUNS} VALUES ('parent','parent-run',1,'running')")
            self.db.execute(f"INSERT INTO {CHILDREN} VALUES ('parent',?,'parent-run','completed','delivered')",
                            (THREAD,))

    def ticket(self, project):
        ledger = self.path.with_name("ledger.db")
        binding = dict(project=project, controller="host", epoch=1)
        apply(ledger, "init", dict(binding, plan=PLAN))
        order = apply(ledger, "dispatch", dict(binding, task="baseline", worker="node-b"))
        task = dict(binding, task="baseline", attempt=order["brief"]["task"]["attempt"])
        apply(ledger, "bind", dict(task, thread=THREAD))
        return ledger, task

    @staticmethod
    def result(task, value=True):
        return "ZSTACK/1 " + json.dumps(dict(attempt=task["attempt"], kind="result",
                                             summary="same sample?", facts={"same_input": value}))

    def test_child_retry_cannot_complete_an_old_delegation(self):
        self.delegate()
        self.db.execute(f"UPDATE {RUNS} SET status='interrupted' WHERE thread_id=?", (THREAD,))
        self.db.execute(f"INSERT INTO {RUNS} VALUES (?, 'retry', 2, 'completed')", (THREAD,))
        for i, (status, delivery) in enumerate((("interrupted", "disposed"), ("failed", "delivered"),
                                               ("completed", "disposed"), ("completed", "delivered"))):
            with self.subTest(status=status, delivery=delivery):
                ledger, task = self.ticket("study"+str(i))
                self.db.execute(f"UPDATE {CHILDREN} SET status=?, completion_delivery_state=?", (status, delivery))
                self.add(i, self.result(task), run="retry")
                snap = snapshot(self.path, THREAD)
                self.assertNotEqual(snap["thread"]["status"], "completed")
                result = apply(ledger, "ingest", dict(task, snapshot=snap))
                self.assertEqual((result["received"], result["task"]["state"]), (0, "missing"))
                with self.assertRaises(ValueError):
                    apply(ledger, "verify", dict(task, source="raw", facts={"same_input":True}))
                self.add(100+i, self.result(task, False), run="retry")
                result = apply(ledger, "ingest", dict(task, snapshot=snapshot(self.path, THREAD)))
                self.assertEqual(result["task"]["state"], "held")
        with self.db:
            self.db.execute(f"DELETE FROM {RUNS} WHERE thread_id=? AND ordinal=1", (THREAD,))
        self.assertNotEqual(snapshot(self.path, THREAD)["thread"]["status"], "completed")

    def test_child_run_success_does_not_override_delegation_failure(self):
        self.delegate()
        self.db.execute(f"UPDATE {RUNS} SET status='completed' WHERE thread_id=?", (THREAD,))
        self.add(1, self.result({"attempt": "task-1"}))
        self.add(2, REPORT)
        for phase in ("interrupted", "failed", "cancelled"):
            with self.db:
                self.db.execute(f"UPDATE {CHILDREN} SET status=?", (phase,))
            snap = snapshot(self.path, THREAD)
            self.assertEqual(snap["thread"]["status"], phase)
            page = collect(snap, thread=THREAD, attempt="task-1")
            self.assertEqual([r["kind"] for r in page["reports"]], ["counter"])

    def test_disposed_child_cannot_reconfirm_an_accepted_delivery(self):
        self.delegate()
        ledger, task = self.ticket("study")
        self.add(1, self.result(task))

        def ingest():
            return apply(ledger, "ingest", dict(task, snapshot=snapshot(self.path, THREAD)))["task"]

        self.assertEqual(ingest()["state"], "running")
        with self.db:
            self.db.execute(f"UPDATE {RUNS} SET status='completed' WHERE thread_id=?", (THREAD,))
            self.db.execute(f"UPDATE {CHILDREN} SET status='running'")
        self.assertEqual(ingest()["state"], "running")
        self.assertEqual(collect(snapshot(self.path, THREAD), thread=THREAD, attempt=task["attempt"])["reports"], [])
        with self.db:
            self.db.execute(f"UPDATE {CHILDREN} SET status='completed'")
        self.assertEqual(ingest()["state"], "review")
        check = dict(task, source="raw", facts={"same_input": True})
        self.assertEqual(apply(ledger, "verify", check)["state"], "accepted")
        self.assertEqual(apply(ledger, "status", task)["eligible"], ["export"])
        with self.db:
            self.db.execute(f"UPDATE {CHILDREN} SET completion_delivery_state='disposed'")
        with self.assertRaisesRegex(ValueError, "cannot confirm fresh delivery"):
            execute(ledger, dict(task, task="export"), refresh=lambda row: snapshot(self.path, row["thread"]),
                    handlers={("study", 1, "export"): lambda: self.fail("stale execution")})
        self.assertTrue(ingest()["delivery_pending"])
        self.assertEqual(apply(ledger, "status", task)["eligible"], [])
        with self.assertRaises(ValueError):
            apply(ledger, "verify", check)
        with self.assertRaises(ValueError):
            apply(ledger, "release", dict(task, task="export"))

    def test_only_the_owning_turn_can_supply_success_but_counters_survive(self):
        self.db.execute(f"DROP TABLE {CHILDREN}")
        self.db.execute(f"UPDATE {RUNS} SET status='completed'")
        self.add(1, self.result({"attempt":"task-1"}))

        def page():
            return collect(snapshot(self.path, THREAD), thread=THREAD, attempt="task-1")

        self.assertEqual(page()["reports"][0]["kind"], "result")
        self.db.execute(f"INSERT INTO {RUNS} VALUES (?, 'next', 2, 'running')", (THREAD,))
        self.add(2, REPORT, run="next")
        self.add(3, self.result({"attempt":"task-1"}), run="next")
        self.assertEqual([r["kind"] for r in page()["reports"]], ["counter"])
        with self.db:
            self.db.execute(f"UPDATE {RUNS} SET status='completed' WHERE run_id='next'")
        self.assertEqual([r["source"] for r in page()["reports"]], [f"t3:{THREAD}:2", f"t3:{THREAD}:3"])
        with self.db:
            self.db.execute(f"UPDATE {RUNS} SET status='cancelled' WHERE run_id='next'")
        self.assertEqual([r["kind"] for r in page()["reports"]], ["counter"])

    def test_remote_child_outlives_parent_turn(self):
        self.add(1, "Waiting for the remote delivery")
        self.db.execute(f"UPDATE {RUNS} SET status='completed'")
        self.db.execute(f"INSERT INTO {ITEMS} VALUES (?,?,?,?,?,?)",
                        (THREAD, "r", 2, "subagent", "running", "opaque"))
        self.db.commit()
        self.assertEqual(snapshot(self.path, THREAD)["thread"]["status"], "waiting")
        self.db.execute(f"INSERT INTO {RUNS} VALUES (?, 'next', 2, 'completed')", (THREAD,))
        self.add(3, run="next")
        page = collect(snapshot(self.path, THREAD), thread=THREAD, attempt="task-1")
        self.assertTrue(page["terminal"])
        self.assertEqual([r["kind"] for r in page["reports"]], ["counter"])

    def test_empty_success_cannot_promote_a_failed_or_unfinished_run(self):
        ledger = self.path.with_name("synthetic-ledger.db")
        for index, status in enumerate(("failed", "error", "interrupted", "aborted", "canceled",
                                        "cancelled", "waiting", "running", "unexpected")):
            with self.subTest(status=status):
                binding = dict(project="p"+str(index), controller="first", epoch=1)
                apply(ledger, "init", dict(binding, plan=PLAN))
                r = apply(ledger, "dispatch", dict(binding, task="baseline", worker="node-b"))
                task = dict(binding, task="baseline", attempt=r["brief"]["task"]["attempt"])
                apply(ledger, "bind", dict(task, thread=THREAD))
                self.db.execute(f"INSERT INTO {RUNS} VALUES (?, ?, ?, ?)",
                                (THREAD, status, index+2, status))
                self.db.execute(f"INSERT INTO {RUNS} VALUES (?, ?, ?, 'completed')",
                                (THREAD, "empty-"+status, index+100))
                claim = dict(attempt=task["attempt"], kind="result", summary="old", facts={"same_input":True})
                self.add(index, "ZSTACK/1 " + json.dumps(claim), run=status)
                snap = snapshot(self.path, THREAD)
                self.assertEqual(snap["thread"]["status"], "completed")
                row = apply(ledger, "ingest", dict(task, snapshot=snap))["task"]
                self.assertEqual(row["state"], "missing")
                with self.assertRaises(ValueError):
                    apply(ledger, "verify", dict(task, source="original", facts=claim["facts"]))
                with self.assertRaises(ValueError):
                    apply(ledger, "release", dict(binding, task="export"))

    def test_owning_run_metadata_preserves_live_counters_and_defers_success(self):
        self.add(1)
        self.add(2, REPORT.replace('"counter"', '"result"'))
        def reports():
            data = snapshot(self.path, THREAD)
            return collect(data, thread=THREAD, attempt="task-1")["reports"]
        self.assertEqual([r["kind"] for r in reports()], ["counter"])
        self.db.execute(f"UPDATE {RUNS} SET status='completed'")
        self.db.commit()
        self.assertEqual([r["kind"] for r in reports()], ["counter","result"])

    def test_previously_seen_partial_result_cannot_outlive_its_failed_run(self):
        ledger = self.path.with_name("old-partial.db")
        binding = dict(project="old", controller="first", epoch=1)
        apply(ledger, "init", dict(binding, plan=PLAN))
        r = apply(ledger, "dispatch", dict(binding, task="baseline", worker="node-b"))
        task = dict(binding, task="baseline", attempt=r["brief"]["task"]["attempt"])
        apply(ledger, "bind", dict(task, thread=THREAD))
        claim = dict(attempt=task["attempt"], kind="result", summary="old", facts={"same_input":True})
        self.add(1, "ZSTACK/1 " + json.dumps(claim))
        # Simulate a pre-upgrade snapshot without owning-run metadata.
        old = snapshot(self.path, THREAD)
        del old["items"][0]["runStatus"]
        first = apply(ledger, "ingest", dict(task, snapshot=old))
        self.assertEqual((first["received"],first["task"]["state"]), (1,"running"))
        # The host was offline during the failure and only sees the next empty success.
        with self.db:
            self.db.execute(f"UPDATE {RUNS} SET status='failed'")
            self.db.execute(f"INSERT INTO {RUNS} VALUES (?, 'empty', 2, 'completed')", (THREAD,))
        for _ in range(2):
            snap = snapshot(self.path, THREAD)
            state = apply(ledger, "ingest", dict(task, snapshot=snap))["task"]["state"]
            self.assertEqual(state, "missing")
            with self.assertRaises(ValueError):
                apply(ledger, "verify", dict(task, source="old", facts=claim["facts"]))

    def test_discover_only_direct_children_and_opening_user_turn(self):
        self.db.executemany(f"INSERT INTO {CHILDREN} VALUES (?,?)", [
            (THREAD, "a"), (THREAD, "a"), (THREAD, "b"), (THREAD, None),
            ("b", "grandchild"), (THREAD + "-other", "unrelated")])
        self.add(1, thread="grandchild", role="user")
        self.add(1, thread="unrelated", role="user")
        self.add(3, thread="b", role="user")
        self.add(1, "quoted " + REPORT + "\n" + REPORT.replace("task-1", "task-10"),
                 thread="b", role="user")
        self.add(0, thread="a", role="assistant")
        self.assertIsNone(discover(self.path, THREAD, "task-1"))
        self.assertEqual(discover(self.path, THREAD, "task-10"), "b")
        self.add(1, "请核验\r\n" + REPORT + "\r\n", thread="a", role="user")
        self.assertEqual(discover(self.path, THREAD, "task-1"), "a")
        self.assertIsNone(discover(self.path, "' OR 1=1 --", "task-1"))

    def test_discover_rejects_ambiguous_binding(self):
        self.db.executemany(f"INSERT INTO {CHILDREN} VALUES (?,?)", [(THREAD, "a"), (THREAD, "b")])
        self.add(1, thread="a", role="user")
        self.add(1, thread="b", role="user")
        with self.assertRaisesRegex(ValueError, "multiple matches"):
            discover(self.path, THREAD, "task-1")
        self.db.execute(f"DELETE FROM {MESSAGES}")
        self.add(1, REPORT + "\n" + REPORT, thread="a", role="user")
        with self.assertRaisesRegex(ValueError, "multiple matches"):
            discover(self.path, THREAD, "task-1")

    def test_discover_never_splices_ids_or_uses_later_payloads(self):
        self.db.execute(f"INSERT INTO {CHILDREN} VALUES (?,?)", (THREAD, "child"))
        self.add(1, 'ZSTACK/1 {"attempt":"task-"+"1"}\nZSTACK/1 {"nested":{"attempt":"task-1"}}'
                 '\nZSTACK/1 {"attempt":"task-1","attempt":"task-1"}', thread="child", role="user")
        self.db.execute(f"INSERT INTO {MESSAGES} VALUES ('child','r','late','user',0,'invalid',2)")
        self.db.commit()
        self.assertIsNone(discover(self.path, THREAD, "task-1"))
        self.add(0, REPORT + " " * 65536, thread="child", role="user")
        with self.assertRaisesRegex(ValueError, "64 KiB"):
            discover(self.path, THREAD, "task-1")

    def test_public_only_exact_thread_and_stable_ordinals(self):
        self.db.execute(f"INSERT INTO {RUNS} VALUES ('other','r',1,'completed')")
        self.add(3, "other", thread="other")
        self.add(5, "user", role="user")
        self.add(7, "tool", kind="dynamic_tool")
        self.add(9, "reasoning", phase="analysis")
        self.add(23)
        self.add(24, streaming=1)
        data = snapshot(self.path, THREAD)
        self.assertEqual([x["position"] for x in data["items"]], [23, 24])
        result = collect(data, thread=THREAD, attempt="task-1")
        self.assertFalse(result["terminal"])
        self.assertTrue(result["incomplete"])
        self.assertEqual([x["source"] for x in result["reports"]], [f"t3:{THREAD}:23"])
        self.add(8, "earlier message")
        self.assertEqual(snapshot(self.path, THREAD)["items"][1:], data["items"])
        with self.assertRaises(ValueError):
            snapshot(self.path, "' OR 1=1 --")

    def test_live_wal_and_no_inferred_delivery(self):
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA wal_autocheckpoint=0")
        self.add(12, "no delivery", phase="final_answer")
        self.db.execute(f"UPDATE {RUNS} SET status='completed'")
        self.db.commit()
        before = {f.name: f.read_bytes() for f in self.path.parent.iterdir()
                  if not f.name.endswith("-shm")}
        result = collect(snapshot(self.path, THREAD), thread=THREAD, attempt="task-1")
        self.assertEqual(result, dict(reports=[], terminal=True, incomplete=False))
        self.assertEqual(before, {f.name: f.read_bytes() for f in self.path.parent.iterdir()
                                  if not f.name.endswith("-shm")})

    def test_empty_missing_and_unsupported_database(self):
        missing = self.path.with_name("missing.sqlite")
        blank = self.path.with_name("empty.sqlite")
        blank.touch()
        self.assertFalse(collect(snapshot(self.path,THREAD),thread=THREAD,attempt="x")["terminal"])
        self.db.execute(f"UPDATE {RUNS} SET status='completed'")
        self.db.commit()
        self.assertEqual(collect(snapshot(self.path,THREAD),thread=THREAD,attempt="x"),
                         {"reports":[],"terminal":True,"incomplete":False})
        for path in (missing, blank):
            with self.assertRaises(ValueError):
                snapshot(path, THREAD)
        self.assertFalse(missing.exists())
        self.add(1)
        self.db.execute(f"DROP TABLE {MESSAGES}")
        self.db.commit()
        with self.assertRaises(ValueError):
            snapshot(self.path, THREAD)

    def test_skip_rolled_back_items_and_reject_duplicate_or_oversized_data(self):
        self.db.execute(f"INSERT INTO {RUNS} VALUES (?, 'old', 0, 'rolled_back')", (THREAD,))
        self.add(7, run="old")
        self.add(8, "refusal")
        self.assertEqual(len(snapshot(self.path, THREAD)["items"]), 1)
        self.add(8)
        with self.assertRaises(ValueError):
            snapshot(self.path, THREAD)
        for table in (ITEMS, MESSAGES):
            self.db.execute(f"DELETE FROM {table}")
        self.add(3, "x" * (2 * 1024 * 1024 + 1))
        with self.assertRaises(ValueError):
            snapshot(self.path, THREAD)
