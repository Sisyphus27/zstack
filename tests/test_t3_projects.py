"""Check registration with real local T3 tables, a real project package and no model calls."""
import json
from pathlib import Path
import sqlite3
import subprocess
import threading
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples import t3_chat as chat, t3_projects as projects, t3_research


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "studio"
        self.state = self.home / "userdata"
        (self.state / "zstack-projects").mkdir(parents=True)
        (self.home / "workflows").mkdir()
        (self.state / "environment-id").write_text("test", "utf8")
        self.db = sqlite3.connect(self.state / "statev2.sqlite")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE projection_projects(project_id,workspace_root,archived_at,deleted_at)")
        self.desk = self.add("desk")
        self.parent = self.base / "approved"
        self.parent.mkdir()
        self.config = dict(environment="test", desk="desk", model="local", effort="high",
                           runtimeMode="auto", parents=[str(self.parent)], roots=[], default=True)
        self.policy = self.base / "policy.json"

    def add(self, name, parent=None):
        root = (parent or self.base) / name
        root.mkdir()
        with self.db as db:
            db.execute("INSERT INTO projection_projects VALUES(?,?,NULL,NULL)", (name, str(root)))
        return root

    def sync(self, apply=True):
        self.policy.write_text(json.dumps(self.config), "utf8")
        cfg = projects.settings(self.home, self.policy)
        return projects.reconcile(self.home, cfg, apply=apply)[0]

    def test_new_directory_recovers_after_restart_but_does_not_implicitly_trust(self):
        self.assertEqual(self.sync(), {"desk": "intake"})
        root = self.add("岭南", self.parent)
        other = self.add("private")
        self.assertEqual(self.sync(False)["岭南"], "eligible")
        self.assertEqual(list(root.iterdir()), [])
        self.assertEqual(self.sync()["岭南"], "installed_verify_hooks")
        self.assertEqual(list(other.iterdir()), [])
        self.assertEqual(list(self.desk.iterdir()), [])
        self.assertTrue((root / ".zstack/v10.pyz").is_file())
        self.assertTrue((root / ".zstack/t3-chat").is_dir())
        self.assertFalse((root / ".codex/config.toml").exists())
        hook = root / ".codex/hooks.json"
        self.assertEqual(set(json.loads(hook.read_bytes())["hooks"]), {"UserPromptSubmit","PostToolUse","Stop"})
        self.assertIn("PreInvocation", (root / ".agents/hooks.json").read_text("utf8"))
        definition = chat.project_file(self.home, root)
        same = [(x, x.stat().st_mtime_ns, x.read_bytes()) for x in (definition, hook, root / "AGENTS.md")]
        self.add("second", self.parent)
        self.assertEqual(self.sync()["second"], "installed_verify_hooks")
        for x, stamp, data in same:
            self.assertEqual((stamp, data), (x.stat().st_mtime_ns, x.read_bytes()))
        hook.write_text("{}", "utf8")
        self.assertIn("review", self.sync()["岭南"])
        self.assertEqual(hook.read_bytes(), b"{}")

    def test_folder_punctuation_preserves_exact_identity_without_relaxing_task_ids(self):
        from zstack import auto, plan
        root = self.add("Studio A+B", self.parent)
        with self.db as db:
            db.execute("UPDATE projection_projects SET project_id='studio' WHERE workspace_root=?", (str(root),))
        self.assertEqual(self.sync()["studio"], "installed_verify_hooks")
        self.assertEqual(auto._local(root)[2], root.name)
        with self.assertRaises(ValueError):
            plan.key(root.name)
        for name in ("../x", "x/y", "x\\y", "x\n", "x & y", "x "):
            with self.assertRaises(ValueError):
                plan.project_key(name)

    def test_existing_shared_definition_remains_pinned(self):
        old = self.add("old")
        file = self.home / "workflows/zstack-research.ts"
        file.write_text(t3_research.render(["old"], "local", "high", desk="desk", chat_home=self.home,
                                           managed_chat=True, default_projects=["old"]), "utf8")
        before = file.read_bytes()
        scope = chat.scope_for(self.home, old)
        new = self.add("new", self.parent)
        self.assertEqual(self.sync()["old"], "shared")
        self.assertEqual(chat.scope_for(self.home, new)["projects"], ["new"])
        self.assertEqual(file.read_bytes(), before)
        self.assertEqual(chat.scope_for(self.home, old), scope)
        file.write_text(t3_research.render(["old","new"], "local", "high", desk="desk",
                                           chat_home=self.home), "utf8")
        with self.assertRaises(ValueError):
            chat.scope_for(self.home, new)

    def test_previous_registration_and_definition_are_not_rewritten(self):
        try:
            prior = subprocess.check_output(["git", "show", "60c324c8:examples/t3_research.ts"],
                                            cwd=Path(__file__).parents[1], stderr=subprocess.PIPE).decode()
        except (FileNotFoundError, subprocess.CalledProcessError):
            self.skipTest("release object unavailable")
        root = self.add("old", self.parent)
        with patch.object(t3_research, "template_text", return_value=prior):
            self.assertEqual(self.sync()["old"], "installed_verify_hooks")
            name = t3_research.chat_name(chat.scope_for(self.home, root))
        f = chat.project_file(self.home, root)
        original = f.read_bytes()
        self.assertEqual(self.sync()["old"], "installed_verify_hooks")
        self.assertEqual(t3_research.chat_name(chat.scope_for(self.home, root)), name)
        self.assertEqual(f.read_bytes(), original)
        self.config["effort"] = "medium"
        self.assertTrue(self.sync()["old"].startswith("review"))
        self.config["effort"] = "high"
        f.write_bytes(original + b"// edit")
        self.assertTrue(self.sync()["old"].startswith("review"))

    def test_deleted_archived_duplicate_and_recycled_ids(self):
        a = self.add("a", self.parent)
        b = self.add("b", self.parent)
        c = self.add("c", self.parent)
        with self.db as db:
            db.execute("UPDATE projection_projects SET deleted_at='gone' WHERE project_id='a'")
            db.execute("UPDATE projection_projects SET archived_at='old' WHERE project_id='b'")
            db.execute("INSERT INTO projection_projects VALUES('alias',?,NULL,NULL)", (str(c),))
        row = self.sync()
        self.assertEqual(set(row), {"desk", "c", "alias"})
        self.assertTrue(all(row[k].startswith("review") for k in ("c", "alias")))
        self.assertTrue(all(not list(x.iterdir()) for x in [a,b,c]))
        with self.db as db:
            db.execute("DELETE FROM projection_projects WHERE project_id='alias'")
        self.assertEqual(self.sync()["c"], "installed_verify_hooks")
        with self.db as db:
            db.execute("UPDATE projection_projects SET project_id='recycled' WHERE project_id='c'")
        self.assertIn("review", self.sync()["recycled"])
        with self.assertRaises(ValueError):
            chat.scope_for(self.home, c)

    def test_no_writes_on_conflict_and_recovery_after_publish_error(self):
        a = self.add("a", self.parent)
        (a / ".codex").mkdir()
        hook = a / ".codex/hooks.json"
        hook.write_bytes(b"{}")
        b = self.add("b", self.parent)
        with patch.object(projects, "publish", side_effect=OSError("io")):
            report = self.sync()
        self.assertTrue(report["b"].startswith("review"))
        self.assertFalse((b / ".agents/hooks.json").exists())
        self.assertFalse((a / ".zstack").exists())
        self.assertEqual(hook.read_bytes(), b"{}")
        self.assertEqual(self.sync()["b"], "installed_verify_hooks")
        self.config["environment"] = "foreign"
        with self.assertRaises(ValueError):
            self.sync()

    def test_pending_registration_never_merges_new_user_hooks(self):
        root = self.add("pending", self.parent)
        with patch.object(projects, "publish", side_effect=OSError("io")):
            self.assertIn("review", self.sync()["pending"])
        hook = root / ".codex/hooks.json"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b'{"hooks":{}}')
        self.assertIn("review", self.sync()["pending"])
        self.assertEqual(hook.read_bytes(), b'{"hooks":{}}')
        self.assertFalse(chat.project_file(self.home, root).exists())

    def test_one_missing_folder_or_git_timeout_does_not_stop_other_chats(self):
        missing = self.add("missing")
        self.config["roots"].append(str(missing))
        missing.rmdir()
        slow = self.add("slow", self.parent)
        self.add("ok", self.parent)
        def check(root, *args):
            if root == slow:
                raise subprocess.TimeoutExpired("git", 10)
        with patch.object(projects.local_hooks, "_git_guard", side_effect=check):
            report = self.sync()
        self.assertIn("review", report["slow"])
        self.assertIn("review", report["missing"])
        self.assertEqual(report["ok"], "installed_verify_hooks")

    def test_live_markers_are_independent_and_unchanged_markers_are_not_replayed(self):
        root = self.add("ok", self.parent)
        self.sync()
        owners = {"ok": chat.scope_for(self.home, root)}
        for n in ("a", "b"):
            (chat.inbox(root) / ("zc-" + n*64 + "-" + n*64 + ".leave." + n*20)).touch()
        entered, release = threading.Barrier(3), threading.Event()
        def slow(*args):
            entered.wait(timeout=5)
            release.wait(timeout=5)
        with patch.object(chat, "deliver", side_effect=slow) as action, projects.ThreadPoolExecutor(2) as pool:
            previous = projects.poll(self.home, owners, {}, pool)
            try:
                entered.wait(timeout=5)
                self.assertEqual(previous, projects.poll(self.home, owners, previous, pool))
            finally:
                release.set()
        self.assertEqual(action.call_count, 2)
