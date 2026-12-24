"""Synthetic T3 projections only. No live project or T3 client is involved."""
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from zstack.journal import read


SINCE = "2026-01-01T00:00:00Z"
CREATED = "2026-01-01T00:00:00.001Z"
DONE = "2026-01-01T00:00:02Z"
ENTRY = dict(base="start", finding="保留假设", next="复核结果", method="online")


def frame(**changes):
    return "ZSTACK/3 " + json.dumps(dict(ENTRY, **changes), ensure_ascii=False)


class JournalTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name).resolve()
        self.path = self.directory / "synthetic.sqlite"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE projection_projects(project_id,workspace_root,deleted_at);
            CREATE TABLE orchestration_v2_projection_threads(
                thread_id,project_id,fork_run_ids_json,created_at,deleted_at);
            CREATE TABLE orchestration_v2_projection_subagents(thread_id,child_thread_id);
            CREATE TABLE orchestration_v2_projection_runs(
                thread_id,run_id,ordinal,status,completed_at,started_at);
            CREATE TABLE orchestration_v2_projection_turn_items(
                thread_id,run_id,ordinal,type,status,payload_json);
            CREATE TABLE orchestration_v2_projection_messages(
                thread_id,run_id,message_id,role,streaming,payload_json);
        """)
        self.db.executemany("INSERT INTO projection_projects VALUES(?,?,?)", [
            ("p", str(self.directory), None), ("other", str(self.directory)+"2", None),
            ("deleted", str(self.directory), DONE), ("win", "C:/Data/Toy_Index/", None)])
        self.db.commit()

    def add(self, name, body=None, *, created=CREATED, completed=DONE, fork=None,
            project="p", deleted=None, run="completed", status="completed",
            kind="assistant_message", phase="final_answer", role="assistant", streaming=0):
        with self.db as db:
            db.execute("INSERT INTO orchestration_v2_projection_threads VALUES(?,?,?,?,?)",
                       (name, project, fork, created, deleted))
        self.turn(name, name, body, started=created, completed=completed, run=run,
                  status=status, kind=kind, phase=phase, role=role, streaming=streaming)

    def turn(self, thread, name, body=None, *, started=CREATED, completed=DONE, run="completed",
             status="completed", kind="assistant_message", phase="final_answer",
             role="assistant", streaming=0):
        message = "msg-" + name
        with self.db as db:
            db.execute("INSERT INTO orchestration_v2_projection_runs VALUES(?,?,?,?,?,?)",
                       (thread, name, 1, run, completed, started))
            db.execute("INSERT INTO orchestration_v2_projection_turn_items VALUES(?,?,?,?,?,?)",
                       (thread, name, 7, kind, status, json.dumps(dict(messageId=message, phase=phase))))
            db.execute("INSERT INTO orchestration_v2_projection_messages VALUES(?,?,?,?,?,?)",
                       (thread, name, message, role, streaming,
                        json.dumps(dict(text=frame() if body is None else body))))

    def read(self, directory=None):
        return read(self.path, directory or self.directory, SINCE, "start", {"online"})

    def test_completion_order_competing_controllers_and_replay(self):
        self.add("z", "上下文\r\n" + frame() + "\r\n  \r\n", fork="[]")
        first = self.read()
        self.assertEqual(first["cursor"], "da09df31081d4e9b")  # Original v10 cursor.
        self.assertEqual(first["notes"], [dict(finding="保留假设", next="复核结果",
                                              method="online", source="t3:z:7")])
        self.add("a", frame(base=first["cursor"], method="", finding="第二条"),
                 completed="2026-01-01T00:00:04Z")
        self.add("b", completed="2026-01-01T00:00:03.100Z")
        before = self.path.read_bytes()
        result = self.read()
        self.assertEqual(result["issues"], ["交接游标已过期"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["notes"][-1]["finding"], "第二条")
        self.assertEqual(result, self.read())
        self.assertEqual(before, self.path.read_bytes())

    def test_excludes_other_threads_and_nonpublic_or_incomplete_output(self):
        for i, changes in enumerate([
            dict(completed=SINCE), dict(completed="2025-12-31T00:00:00Z"),
            dict(fork='["old"]'), dict(deleted=DONE), dict(project="other"),
            dict(project="deleted"), dict(run="failed"), dict(run="running"),
            dict(run="rolled_back"), dict(completed=None), dict(status="failed"),
            dict(status="running"), dict(kind="command_execution"), dict(role="user"),
            dict(phase="analysis"), dict(phase="commentary"), dict(streaming=1)]):
            self.add(str(i), **changes)
        self.add("ordinary", "引用 " + frame() + "\n> " + frame())
        self.assertEqual(self.read(), dict(cursor="start", notes=[], issues=[], count=0, status="ok"))

    def test_windows_paths_are_case_and_separator_insensitive(self):
        self.add("windows", project="win")
        self.assertEqual(self.read(r"c:\data\TOY_index")["count"], 1)
        self.assertEqual(self.read(r"c:\data\TOY_index2")["count"], 0)
        self.assertEqual(self.read()["count"], 0)

    def test_malformed_projection_and_mismatched_message_are_never_used(self):
        for name in ("a", "b", "c", "d"):
            self.add(name)
        with self.db as db:
            db.execute("UPDATE orchestration_v2_projection_messages SET payload_json='bad' WHERE run_id='a'")
            db.execute("UPDATE orchestration_v2_projection_turn_items SET payload_json='bad' WHERE run_id='b'")
            db.execute("UPDATE orchestration_v2_projection_messages SET run_id='d' WHERE run_id='c'")
        result = self.read()
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(len(result["issues"]), 3)
        self.assertEqual([n["source"] for n in result["notes"]], ["t3:d:7"])

    def test_invalid_or_offline_frames_do_not_advance_or_leak_content(self):
        missing = {k:v for k,v in ENTRY.items() if k != "method"}
        for i, bad in enumerate([
            "ZSTACK/3 {", "ZSTACK/3 " + json.dumps(missing),
            frame()[:-1] + ', "method":"online"}', frame(extra="sensitive"),
            frame(finding=""), frame(finding="x"*321), frame(next="\n"),
            frame(next=1), frame(method=None), frame(method="not online"),
            frame(method="sensitive"), frame(base="old"), frame() + "x"*8192]):
            self.add(str(i), bad)
            result = self.read()
            self.assertEqual(result["cursor"], "start")
            self.assertEqual(result["count"], 0)
            self.assertEqual(len(result["issues"]), min(i+1, 5))
            self.assertNotIn("sensitive", str(result))
        self.add("valid", frame(method=""))
        self.assertEqual(self.read()["count"], 1)

    def test_tail_bounded_but_count_and_chain_cover_full_history(self):
        for i in range(8):
            self.add(str(i), frame(base=self.read()["cursor"], finding=str(i)))
        result = self.read()
        self.assertEqual(result["count"], 8)
        self.assertEqual([n["finding"] for n in result["notes"]], list("34567"))
        self.db.execute("UPDATE orchestration_v2_projection_runs SET status='rolled_back' WHERE run_id='3'")
        self.db.commit()
        self.assertEqual(self.read()["count"], 3)

    def test_excludes_children_even_if_parent_is_deleted_or_in_another_project(self):
        self.add("parent", project="other", deleted=DONE)
        self.add("child", frame(finding="sensitive"))
        self.add("grandchild", frame(finding="sensitive"))
        with self.db as db:
            db.executemany("INSERT INTO orchestration_v2_projection_subagents VALUES(?,?)",
                           [("parent", "child"), ("child", "grandchild")])
        self.assertEqual(self.read()["count"], 0)
        self.add("controller")
        self.assertEqual(self.read()["notes"][0]["source"], "t3:controller:7")
        with self.db as db:
            db.execute("DROP TABLE orchestration_v2_projection_subagents")
        with self.assertRaisesRegex(ValueError, "unsupported"):
            self.read()

    def test_only_last_nonblank_unfenced_line_of_final_answer(self):
        example = frame(finding="sensitive")
        for n, text in enumerate([
                example + "\n正文", "  " + example, "> " + example, "    " + example,
                "```text\n" + example + "\n```", "```\n" + example, "~~~\n" + example,
                "   ````json\n```\n" + example, "~~~\n```\n" + example]):
            self.add(str(n), text)
        self.assertEqual(self.read()["count"], 0)
        self.add("answer", example + "\n```json\n" + example + "\n```\n" + frame() + "\n\n")
        result = self.read()
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["issues"], [])
        self.assertNotIn("sensitive", str(result))

    def test_never_fall_back_to_earlier_message_in_same_run(self):
        self.add("r", frame(finding="sensitive"))
        with self.db as db:
            db.execute("""INSERT INTO orchestration_v2_projection_turn_items
                     VALUES ('r','r',8,'assistant_message','completed',?)""",
                       (json.dumps(dict(messageId="last", phase="final_answer")),))
            db.execute("""INSERT INTO orchestration_v2_projection_messages
                     VALUES ('r','r','last','assistant',0,?)""", (json.dumps(dict(text="没有交接")),))
        self.assertEqual(self.read()["count"], 0)
        with self.db as db:
            db.execute("""UPDATE orchestration_v2_projection_messages SET payload_json=?
                          WHERE message_id='last'""", (json.dumps(dict(text=frame())),))
        result = self.read()
        self.assertEqual(result["notes"][0]["source"], "t3:r:8")
        self.assertNotIn("sensitive", str(result))
        with self.db as db:
            db.execute("UPDATE orchestration_v2_projection_messages SET streaming=1 WHERE message_id='last'")
        self.assertEqual(self.read()["count"], 0)

    def test_ambiguous_output_does_not_claim_provenance(self):
        self.add("no-phase", phase=None)
        self.add("foreign")
        self.add("cut")
        with self.db as db:
            db.execute("""UPDATE orchestration_v2_projection_turn_items
                          SET payload_json=? WHERE run_id='foreign'""",
                       (json.dumps(dict(messageId="msg-foreign", phase="final_answer",
                                        sourceThreadId="child")),))
            db.execute("""UPDATE orchestration_v2_projection_messages
                          SET payload_json=? WHERE run_id='cut'""",
                       (json.dumps(dict(text=frame(), textTruncated=True)),))
        result = self.read()
        self.assertEqual(result["count"], 0)
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(len(result["issues"]), 3)

    def test_old_thread_requires_a_fresh_turn_not_just_a_new_completion(self):
        old = "2025-12-31T23:58:00Z"
        self.add("old", frame(finding="sensitive"), created=old)
        self.turn("old", "edge", frame(finding="sensitive"), started=SINCE)
        self.turn("old", "unknown", frame(finding="sensitive"), started=None)
        self.turn("old", "future", frame(finding="sensitive"), started="2027-01-01T00:00:00Z")
        self.turn("old", "invalid", frame(finding="sensitive"), started="2026-01-01T08:00:00+08:00Z")
        self.assertEqual(self.read()["count"], 0)
        self.turn("old", "fresh", started="2026-01-01T00:00:00.000001Z")
        result = self.read()
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["notes"][0]["source"], "t3:old:7")
        self.assertEqual(result["status"], "degraded")
        self.assertNotIn("sensitive", str(result))

    def test_request_metadata_can_establish_new_turn_without_reading_user_content(self):
        self.add("old", "no handoff", created="2025-12-31T00:00:00Z", completed=SINCE)
        self.turn("old", "fresh", started=None)
        with self.db as db:
            db.execute("ALTER TABLE orchestration_v2_projection_messages ADD COLUMN created_at")
            db.execute("UPDATE orchestration_v2_projection_messages SET created_at=?", (DONE,))
        self.assertEqual(self.read()["status"], "degraded")
        self.assertEqual(self.read()["count"], 0)
        with self.db as db:
            db.execute("""INSERT INTO orchestration_v2_projection_messages
                          VALUES('old','fresh','request','user',0,'not JSON',?)""", (CREATED,))
        self.assertEqual(self.read()["count"], 1)
        with self.db as db:
            # The earlier timestamp sorts *after* the later fractional ISO
            # string lexically. Compare normalized instants before taking min.
            db.execute("""INSERT INTO orchestration_v2_projection_messages
                          VALUES('old','fresh','early','user',0,'not JSON',?)""", (SINCE,))
        self.assertEqual(self.read()["count"], 0)
        with self.db as db:
            db.execute("DELETE FROM orchestration_v2_projection_messages WHERE message_id='early'")
            db.execute("""UPDATE orchestration_v2_projection_messages SET created_at=?
                          WHERE message_id='msg-fresh'""", (SINCE,))
        self.assertEqual(self.read()["count"], 0)

    def test_method_eligibility_at_turn_start_survives_selection_change(self):
        boundary = "2026-01-01T00:00:01Z"
        self.add("before")
        first = self.read()
        self.add("after", frame(base=first["cursor"], method="new"), created=boundary,
                 completed="2026-01-01T00:00:03Z")

        def switched(current):
            return read(self.path, self.directory, SINCE, "start",
                        dict(at_activation={"online"}, timeline={boundary: {"new"}}, current=current))

        active = switched({"new"})
        self.assertEqual(active["count"], 2)
        self.assertEqual(active["issues"], [])
        self.assertEqual(active["notes"][0]["method_status"], "historical")
        self.assertNotIn("method_status", active["notes"][1])
        other = switched(set())
        self.assertEqual(other["cursor"], active["cursor"])
        self.assertEqual(other["count"], 2)
        self.assertEqual(other["notes"][1]["method_status"], "historical")
        self.add("now-offline", frame(base=active["cursor"], finding="sensitive"),
                 created=boundary, completed="2026-01-01T00:00:04Z")
        rejected = switched({"online", "new"})
        self.assertEqual(rejected["cursor"], active["cursor"])
        self.assertEqual(rejected["status"], "degraded")
        self.assertNotIn("sensitive", str(rejected))

    def test_no_comparison_task_needs_no_method_or_timeline(self):
        self.add("generic", frame(method=""))
        result = read(self.path, self.directory, SINCE, "start",
                      dict(at_activation=set(), current=set()))
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["status"], "ok")

    def test_equal_completion_times_follow_links_and_stop_at_a_tied_parent(self):
        self.add("z")
        self.add("a", frame(base=self.read()["cursor"], finding="第二项"))
        prefix = self.read()
        self.assertEqual([n["source"] for n in prefix["notes"]], ["t3:z:7", "t3:a:7"])
        for thread in ("b", "c"):
            self.add(thread, frame(base=prefix["cursor"], finding="sensitive"))
        result = self.read()
        self.assertEqual(result["cursor"], prefix["cursor"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["status"], "degraded")
        self.assertIn("并发", result["issues"][-1])
        self.assertNotIn("sensitive", str(result))

    def test_missing_ancestor_stops_replay_before_a_later_stale_branch(self):
        self.add("first")
        prefix = self.read()
        self.add("missing", frame(base=prefix["cursor"]), completed="2026-01-01T00:00:03Z")
        self.add("orphan", frame(base=self.read()["cursor"], finding="sensitive"),
                 completed="2026-01-01T00:00:04Z")
        self.add("stale", frame(base=prefix["cursor"], finding="sensitive"),
                 completed="2026-01-01T00:00:05Z")
        with self.db as db:
            db.execute("""UPDATE orchestration_v2_projection_threads SET deleted_at=?
                          WHERE thread_id='missing'""", (DONE,))
        result = self.read()
        self.assertEqual(result["cursor"], prefix["cursor"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["status"], "degraded")
        self.assertIn("断链", result["issues"][-1])
        self.assertNotIn("sensitive", str(result))

    def test_no_turn_clock_cannot_backdate_a_method_across_a_revision(self):
        self.add("new", "ordinary")
        self.turn("new", "uncertain", started=None)
        self.assertEqual(self.read()["count"], 1)
        result = read(self.path, self.directory, SINCE, "start",
                      dict(at_activation={"online"}, timeline={"2026-01-01T00:00:01Z": set()},
                           current=set()))
        self.assertEqual(result["count"], 0)
        self.assertEqual(result["status"], "degraded")
