"""Synthetic projection replay only. No T3 client, provider or real ledger."""
from contextlib import closing
import datetime as dt
import json
import sqlite3
import unittest
from unittest.mock import patch

import test_monitor as fixture
from examples.daily import _probe
from test_monitor import P
from zstack.feedback import select_delegations
from zstack.monitor import _stamp, health, tick
from zstack.observe import _excerpt


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.m = fixture.MonitorTests()
        self.addCleanup(self.m.doCleanups)
        self.m.setUp()

    def poll(self):
        return tick(self.m.ledger, self.m.binding)

    def test_old_project_keeps_the_original_question_as_history_only(self):
        self.m.turn(1,"read only")
        self.poll()
        before=self.m.call("status")
        self.assertIsNone(before["evidence_version"])
        self.assertEqual(before["working"]["branches"],[])
        for original in ("baseline","sensitivity"):
            r=self.m.call("resume",original_task=original)
            link,=r["working"]["branches"]
            self.assertEqual(link["task"],original)
            self.assertEqual(link["state"],"historical")
            self.assertEqual(link["parent_question"],r["question"])
            self.assertEqual(link["return_when"],r["expected"])
            self.assertEqual(link["impact"],r["hypotheses"][r["task"]["hypothesis"]])
            for k in ("cursor","available","eligible","default_task","evidence_version"):
                self.assertEqual(r[k],before[k])
        self.assertFalse(self.m.call("resume",original_task="retired")["working"]["branches"])
        self.assertEqual(before,self.m.call("status"))
        self.m.child()
        active=self.m.call("resume",original_task="sensitivity")["working"]["branches"]
        self.assertEqual([(b["task"],b["state"]) for b in active],[("baseline","running")])

    def test_recent_boundary_moves_with_valid_parent_window(self):
        for ordinal in range(1, 10):
            self.m.turn(ordinal, "controller")
            self.poll()
        observation = self.m.call("status")["observation"]
        self.assertEqual(observation["status"], "ok")
        self.assertEqual(observation["window_start"], _stamp(self.m.start + dt.timedelta(seconds=2)))

    def populate(self, count, live=1):
        self.m.turn(1, "controller")
        with self.m.db as db:
            for n in range(count):
                name = f"worker{n:03d}"
                start = _stamp(self.m.start + dt.timedelta(seconds=2+n))
                end = _stamp(self.m.start + dt.timedelta(seconds=3+n)) if n >= live else None
                phase, delivery = ("completed", "acknowledged") if end else ("running", None)
                db.execute(f"INSERT INTO {P}threads VALUES (?,'p',?,NULL,NULL)", (name,start))
                db.execute(f"INSERT INTO {P}subagents VALUES ('main',?,?,?,?,?,'main1',?)",
                           (name,phase,start,start,end,delivery))
                db.execute(f"INSERT INTO {P}runs VALUES (?,?,1,?,?,?)", (name,name+"-1",phase,start,end))

    def test_page_unseen_keep_active_then_recheck_correction_without_timestamp_change(self):
        self.populate(130)
        before = self.m.t3.read_bytes()
        cursor = self.m.call("status")["cursor"]
        for status in ("degraded", "degraded", "ok", "ok"):
            poll = self.poll()
            self.assertEqual(poll["status"], status)
            self.assertEqual(len(poll["children"]), 64)
            self.assertEqual(poll["children"].count("running"), 1)
        self.assertFalse(self.poll()["changed"])
        self.assertEqual(before, self.m.t3.read_bytes())
        state = self.m.call("status")
        self.assertEqual(len(state["delegation_events"]), 130)
        key, = [k for k,s in state["delegation_sources"].items() if s["thread"]=="worker001"]
        self.assertNotIn("worker001", {r["thread"] for r in state["observation"]["children"]})
        with self.m.db as db:
            db.execute(f"UPDATE {P}runs SET status='failed' WHERE thread_id='worker001'")
        self.assertIn("failed", self.poll()["children"])
        state = self.m.call("status")
        item, = [event for event in state["delegation_events"] if event["key"]==key]
        self.assertEqual((item["version"], item["status"]), (2, "failed"))
        self.assertEqual(state["cursor"], cursor)
        self.assertEqual(len(state["delegation_events"]), 130)
        self.assertEqual(self.poll()["status"], "ok")
        later = self.m.call("status")
        self.assertNotIn("worker001", {r["thread"] for r in later["observation"]["children"]})
        self.assertIn(item, select_delegations(later))

    def test_native_children_without_run_ordinals_do_not_starve_older_returns(self):
        self.populate(65, live=0)
        with self.m.db as db:
            db.execute(f"ALTER TABLE {P}subagents ADD COLUMN origin")
            db.execute(f"ALTER TABLE {P}subagents ADD COLUMN subagent_id")
            db.execute(f"DELETE FROM {P}runs WHERE thread_id!='main'")
            db.execute(f"""UPDATE {P}subagents SET origin='provider_native',
                           subagent_id=child_thread_id,updated_at=completed_at,completion_delivery_state=NULL""")
        self.assertEqual(self.poll()["status"],"degraded")
        self.assertEqual(self.poll()["status"],"ok")
        self.assertEqual(self.m.call("resume")["working"]["unmanaged_observed"]["completed"],65)
        self.assertIsNone(health(self.m.call("status"))["observed_run"])
        with self.m.db as db:
            db.execute(f"UPDATE {P}subagents SET origin=NULL WHERE child_thread_id='worker000'")
        self.assertIn("unknown",self.poll()["children"])

    def test_oversized_live_set_stays_incomplete_until_covered(self):
        self.populate(65, live=65)
        with patch("zstack.monitor.tick", wraps=tick) as polls:
            self.assertEqual(_probe(self.m.ledger, self.m.binding)["status"], "degraded")
            self.assertEqual(polls.call_count, 1)
        for _ in range(2):
            self.assertEqual(self.poll()["status"], "degraded")
        with self.m.db as db:
            end = _stamp(self.m.start + dt.timedelta(seconds=200))
            db.execute(f"UPDATE {P}runs SET status='completed',completed_at=? WHERE thread_id LIKE 'worker%'", (end,))
            db.execute(f"UPDATE {P}subagents SET status='completed',completed_at=?", (end,))
        self.assertEqual(self.poll()["status"], "degraded")
        self.assertEqual(self.poll()["status"], "ok")
        self.assertEqual(len(self.m.call("status")["delegation_events"]), 65)

    def test_upgrade_probe_pages_only_its_private_copy_and_stops_on_other_issues(self):
        self.populate(130, live=0)
        before = self.m.ledger.read_bytes()
        with patch("zstack.monitor.tick", wraps=tick) as polls:
            result = _probe(self.m.ledger, self.m.binding)
            self.assertEqual((result["status"], result["captured"], polls.call_count), ("ok", 1, 3))
        self.assertEqual(self.m.ledger.read_bytes(), before)
        self.assertNotIn("observation", self.m.call("status"))
        with self.m.db as db:
            db.execute(f"DELETE FROM {P}messages")
        with patch("zstack.monitor.tick", wraps=tick) as polls:
            self.assertEqual(_probe(self.m.ledger, self.m.binding)["status"], "degraded")
            self.assertEqual(polls.call_count, 1)

    def test_old_worker_retry_and_skipped_run_are_not_a_single_success(self):
        self.populate(66)
        for _ in range(3):
            self.poll()
        with self.m.db as db:
            for name, ordinal, status in (("worker001", 2, "failed"), ("worker001", 3, "completed"),
                                          ("worker002", 3, "completed")):
                start = _stamp(self.m.start + dt.timedelta(seconds=100 + ordinal*2))
                end = _stamp(self.m.start + dt.timedelta(seconds=101 + ordinal*2))
                db.execute(f"INSERT INTO {P}runs VALUES (?,?,?,?,?,?)",
                           (name,f"{name}-{ordinal}",ordinal,status,start,end))
                db.execute(f"UPDATE {P}subagents SET started_at=?,completed_at=? WHERE child_thread_id=?",
                           (start,end,name))
        self.assertEqual(self.poll()["status"], "degraded")
        state = self.m.call("status")
        def phases(name):
            return [e["status"] for e in state["delegation_events"]
                    if state["delegation_sources"][e["key"]]["thread"] == name]
        self.assertCountEqual(phases("worker001"), ["completed", "failed", "completed"])
        self.assertIn("gap", phases("worker002"))

    def test_inline_names_only_as_part_of_prose(self):
        prose = "已核对 `parser.py`，保留 `method-2` 和 `alpha_1`。"
        hidden = ("\n`private`\n运行 `python3 private.py`\n缺失 `private\n"
                  "\n> 引用 `private`\n```py\n代码 `private`\n```\n"
                  "ZSTACK/3 `private`\n例如 `private`\n\n<!-- `private` -->")
        self.assertEqual(_excerpt(prose + hidden), ("已核对 parser.py，保留 method-2 和 alpha_1。", False))

    def test_upgrade_preserves_old_frame_recovers_empty_and_detects_correction(self):
        self.m.turn(1, "复查 `case_2`。")
        self.m.turn(2, "## 记录\n已核对 `module.py`。")
        with patch("zstack.observe._excerpt", side_effect=lambda raw, **kw: _excerpt(raw, inline=False)), \
             patch("zstack.observe._display", return_value=(1,"记录")):
            self.assertEqual(self.poll()["captured"], 1)
        sql = "SELECT t.body, s.digest FROM z_turns t JOIN z_turn_sources s ON t.id=s.id WHERE t.run='main2'"
        with closing(sqlite3.connect(self.m.ledger)) as conn:
            old = conn.execute(sql).fetchone()
            result = self.poll()
            self.assertEqual((result["status"], result["captured"]), ("ok", 1))
            self.assertEqual(conn.execute(sql).fetchone(), old)
            self.assertEqual(conn.execute("SELECT renderer FROM z_turn_sources").fetchall(), [(2,), (2,)])
        self.assertEqual(self.poll()["captured"], 0)
        excerpts = self.m.call("resume")["discussion_excerpts"]
        # The recovered first turn has a newer row ID but an older completion time.
        self.assertEqual([item["text"] for item in excerpts], ["记录\n已核对 module.py。", "复查 case_2。"])
        with self.m.db as db:
            db.execute(f"UPDATE {P}messages SET payload_json=? WHERE run_id='main2'",
                       (json.dumps({"text":"## 记录\n已核对 `other.py`。"}),))
        self.assertEqual(self.poll()["status"], "degraded")
        self.assertEqual(self.m.call("resume")["discussion_excerpts"], excerpts)
