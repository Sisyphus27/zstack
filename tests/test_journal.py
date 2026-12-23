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
            CREATE TABLE orchestration_v2_projection_runs(
                thread_id,run_id,ordinal,status,completed_at);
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
        message = "msg-" + name
        with self.db as db:
            db.execute("INSERT INTO orchestration_v2_projection_threads VALUES(?,?,?,?,?)",
                       (name, project, fork, created, deleted))
            db.execute("INSERT INTO orchestration_v2_projection_runs VALUES(?,?,?,?,?)",
                       (name, name, 1, run, completed))
            db.execute("INSERT INTO orchestration_v2_projection_turn_items VALUES(?,?,?,?,?,?)",
                       (name, name, 7, kind, status, json.dumps(dict(messageId=message, phase=phase))))
            db.execute("INSERT INTO orchestration_v2_projection_messages VALUES(?,?,?,?,?,?)",
                       (name, name, message, role, streaming,
                        json.dumps(dict(text=frame() if body is None else body))))

    def read(self, directory=None):
        return read(self.path, directory or self.directory, SINCE, "start", {"online"})

    def test_completion_order_competing_controllers_and_replay(self):
        self.add("z", "上下文\r\n" + frame() + "\r\n普通文本", fork="[]", phase=None)
        first = self.read()
        self.assertNotEqual(first["cursor"], "start")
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
            dict(created=SINCE), dict(created="2025-12-31T00:00:00Z"),
            dict(fork='["old"]'), dict(deleted=DONE), dict(project="other"),
            dict(project="deleted"), dict(run="failed"), dict(run="running"),
            dict(run="rolled_back"), dict(completed=None), dict(status="failed"),
            dict(status="running"), dict(kind="command_execution"), dict(role="user"),
            dict(phase="analysis"), dict(streaming=1)]):
            self.add(str(i), **changes)
        self.add("ordinary", "引用 " + frame() + "\n> " + frame())
        self.assertEqual(self.read(), dict(cursor="start", notes=[], issues=[], count=0))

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
        self.assertEqual(result["issues"], [])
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
