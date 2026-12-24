"""Exercise project restart and legacy T3 loss using only disposable local data."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples.bundle import bundle
from zstack.project import activate, read
from zstack.runtime import apply


def plan(method=None):
    task = dict(id="lookup", kind="probe", title="核对样例", requires=[], hypothesis="h",
                workers=["reviewer"], expected="一条命中", checks={"hits": ["eq", 1]},
                if_held="哪些样例还没有复核？")
    result = dict(goal="核对目录", question="样例能否命中？", scope="合成样例",
                  hypotheses={"h": "能命中"}, tasks=[task])
    if method:
        result["definitions"] = {
            name: dict(meaning="查询方式 " + name, source="合成清单",
                       availability="online" if name == method else "offline")
            for name in ("first", "second")}
        task["comparison"] = dict(field="method", candidates=["first", "second"])
    return result


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.project = root / "study"
        self.project.mkdir()
        self.archive = self.project / ".zstack" / "v10.pyz"
        self.db = self.archive.parent / "decision.sqlite"
        self.t3 = root / "synthetic.sqlite"
        self.conn = sqlite3.connect(self.t3)
        self.addCleanup(self.conn.close)
        self.conn.executescript("""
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
        with self.conn as db:
            db.execute("INSERT INTO projection_projects VALUES ('p',?,NULL)", (str(self.project),))

    def package(self, method=None):
        seed = self.project.parent / "seed.zip"
        bundle(dict(project="study", task="lookup", focus="核对命中", plan=plan(method),
                    evidence={"fixture": 1}), seed)
        # Anchor the original synthetic turns well before any test-time revision.
        activation = datetime(2000, 1, 1, tzinfo=timezone.utc)
        with patch("zstack.project.dt.datetime") as clock:
            clock.now.return_value = activation
            activate(seed, self.project)
        return self.resume()

    def resume(self):
        state = read(self.archive, t3=self.t3)
        self.assertNotIn("protocol", state)
        return state

    def discussion(self, state, name, timestamp, method=""):
        base = state["journal"]["cursor"]
        text = "ZSTACK/3 " + json.dumps(dict(base=base, finding="未经核对的讨论 " + name,
                                             next="请复核", method=method))
        with self.conn as db:
            db.execute("""INSERT INTO orchestration_v2_projection_threads
                          VALUES (?,'p',NULL,?,NULL)""", (name, timestamp))
            db.execute("""INSERT INTO orchestration_v2_projection_runs
                          VALUES (?, ?, 1,'completed',?,?)""", (name, name, timestamp, timestamp))
            db.execute("""INSERT INTO orchestration_v2_projection_turn_items
                          VALUES (?, ?, 7,'assistant_message','completed',?)""",
                       (name, name, json.dumps(dict(messageId=name, phase="final_answer"))))
            db.execute("""INSERT INTO orchestration_v2_projection_messages
                          VALUES (?, ?, ?,'assistant',0,?)""", (name, name, name, json.dumps(dict(text=text))))
        return self.resume()

    def test_deleted_ancestor_cannot_erase_or_replace_a_host_finding(self):
        initial = self.package()
        first = self.discussion(initial, "first", "2000-01-02T00:00:00Z")
        second = self.discussion(first, "second", "2000-01-03T00:00:00Z")
        self.assertEqual(second["journal"]["count"], 2)
        self.assertEqual(second["cursor"], initial["cursor"])
        self.assertEqual(second["findings"], [])
        entry = dict(kind="finding", text="正式复核命中一条", source="合成索引第 1 行",
                     impact="保留样例", next="核对下一条")
        apply(self.db, "record", dict(project="study", controller="host", epoch=1,
                                      expected_version=second["cursor"], entry=entry))
        saved = self.resume()
        self.assertNotEqual(saved["cursor"], second["cursor"])
        self.assertEqual([f["text"] for f in saved["findings"]], [entry["text"]])
        with self.conn as db:
            db.execute("DELETE FROM orchestration_v2_projection_threads WHERE thread_id='first'")
        restored = self.resume()
        self.assertEqual(restored["journal"]["status"], "degraded")
        self.assertIn("断链", restored["journal"]["issues"][-1])
        self.assertEqual(restored["journal"]["count"], 0)
        for field in ("cursor", "findings", "next", "evidence"):
            self.assertEqual(restored[field], saved[field])

        # A degraded legacy projection cannot disable local candidate capture.
        self.assertIn("capture", restored)
        payload = dict(expected_version=restored["cursor"],
                       entry=dict(finding="另有一条待核结果", next="复核候选"))
        result = subprocess.run([sys.executable, "-I", "-S", "-B", str(self.archive), "note", "-"],
                                input=json.dumps(payload), cwd=self.project, capture_output=True,
                                encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertIs(receipt["verified"], False)
        absent = read(self.archive, t3=self.project.parent / "absent.sqlite")
        self.assertEqual(absent["journal"]["status"], "unavailable")
        self.assertNotIn("protocol", absent)
        self.assertEqual(absent["candidates"][0]["seq"], receipt["candidate"])
        self.assertEqual(absent["candidates"][0]["finding"], payload["entry"]["finding"])
        self.assertEqual(absent["findings"], saved["findings"])
        self.assertEqual(absent["next"], saved["next"])

    def test_revision_freezes_prior_method_eligibility_without_reviving_old_methods(self):
        original = self.package("first")
        old = self.discussion(original, "old", "2000-01-02T00:00:00Z", "first")
        self.assertEqual(old["journal"]["count"], 1)
        apply(self.db, "update", dict(project="study", controller="host", epoch=1,
                                      expected_version=old["cursor"], task="lookup",
                                      plan=plan("second"), reason="更新方法清单",
                                      evidence={"fixture": 2}, source="合成清单第二版"))
        revised = self.resume()
        self.assertEqual(revised["revision"], 2)
        self.assertEqual(revised["comparison"]["online"], ["second"])
        self.assertEqual(revised["journal"]["cursor"], old["journal"]["cursor"])
        self.assertEqual(revised["journal"]["notes"][0]["method_status"], "historical")
        new = self.discussion(revised, "new", "2100-01-01T00:00:00Z", "second")
        self.assertEqual(new["journal"]["count"], 2)
        self.assertEqual(new["journal"]["status"], "ok")
        invalid = self.discussion(new, "invalid", "2100-01-02T00:00:00Z", "first")
        self.assertEqual(invalid["journal"]["status"], "degraded")
        self.assertEqual(invalid["journal"]["cursor"], new["journal"]["cursor"])
        self.assertEqual(invalid["cursor"], revised["cursor"])
        self.assertEqual(invalid["findings"], revised["findings"])
