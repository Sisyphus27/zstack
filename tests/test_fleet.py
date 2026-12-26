"""Exercise the release path using temporary local repositories and a synthetic profile."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import test_daily as fixture

import install
from examples import fleet, release_channel
from examples.bundle import bundle
from examples.rehearse import PLAN
from zstack.project import activate
from zstack.storage import transaction


@unittest.skipUnless(shutil.which("git") and shutil.which("ssh-keygen"),"needs Git and OpenSSH")
class FleetTests(unittest.TestCase):
    def test_home_git_requires_external_private_backup(self):
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp).resolve()
            home, private = d/"home", d/"private"
            base = home/".zstack/deploy/test"
            base.mkdir(parents=True)
            (home/".git").mkdir()
            private.mkdir()
            cfg = dict(root=str(d/"study"),repo=str(d/"source"))
            with self.assertRaises(ValueError):
                fleet.backup_parent(base,cfg)
            cfg["backup_parent"] = str(private)
            self.assertEqual(fleet.backup_parent(base,cfg),private)
            (private/".git").touch()
            with self.assertRaises(ValueError):
                fleet.backup_parent(base,cfg)

    def test_idle_rebind_updates_profile_and_excludes_maintenance(self):
        d=fixture.DailyTests()
        self.addCleanup(d.doCleanups)
        d.setUp()
        d.thread()
        d.cli("configure",extra=("--apply",))
        d.cli("watch")
        d.thread("next",native="new",born="2026-01-01T00:00:03Z")
        d.thread("maintenance",born="2026-01-01T00:00:04Z")
        with d.conn as conn:
            for field in ("status","completion_delivery_state"):
                conn.execute(f"ALTER TABLE {fixture.P}subagents ADD COLUMN {field}")
            conn.execute(f"INSERT INTO {fixture.P}runs VALUES ('maintenance','m',1,'running',?,NULL)",
                         ("2026-01-01T00:00:05Z",))
        with patch.object(fleet,"HOME",d.base/".zstack"):
            base=fleet.folder(d.root)
            base.mkdir(parents=True)
            path=base/"profile.json"
            cfg=dict(repo=str(fleet.ROOT),root=str(d.root),t3=str(d.t3),epoch=1,revision=1,
                     parent="main",maintenance="maintenance",hooks=fleet.hooks(d.root))
            fleet.save(path,cfg)
            args=SimpleNamespace(parent="maintenance",to="two",reason="rotate",handoff=None,apply=True)
            with self.assertRaises(ValueError):
                fleet.rebind(d.root,args)
            self.assertEqual(fleet.read(path),cfg)
            check=d.cli("check")
            self.assertEqual((check["observation"],check["unmonitored_threads"]),("ok",1))
            candidate=b"observer fixture"
            (base/"release.pyz").write_bytes(candidate)
            receipt=dict(commit="release",digest=fleet.sha(candidate),version="10.4.0",
                         sha256="runtime",package_sha256="package")
            fleet.save(base/"active.json",receipt)
            now=int(time.time())
            fleet.save(base/"health.json",dict(observer="ok",channel="current",commit="release",tick=now,checked=now))
            with patch.object(release_channel,"_git",return_value="release"), patch.object(
                    fleet,"run",side_effect=[check,dict(receipt,pending=0)]):
                status=fleet.status(d.root)
            self.assertEqual((status["bound_parent"],status["observation"],status["coverage"],
                              status["unmonitored_threads"]),("main","ok","partial",1))
            self.assertFalse(status["ok"])
            covered=dict(check,coverage="full",unmonitored_threads=0)
            with patch.object(release_channel,"_git",return_value="release"), patch.object(
                    fleet,"run",side_effect=[covered,dict(receipt,pending=0)]):
                self.assertTrue(fleet.status(d.root)["ok"])
            (base/"active.json").unlink()  # Resume with the real source hook.
            args.parent="next"
            with d.conn as conn:
                conn.execute(f"INSERT INTO {fixture.P}runs VALUES ('next','n',1,'running',?,NULL)",
                             ("2026-01-01T00:00:05Z",))
            with self.assertRaisesRegex(ValueError,"busy"):
                fleet.rebind(d.root,args)
            self.assertEqual(fleet.read(path),cfg)
            with d.conn as conn:
                conn.execute(f"UPDATE {fixture.P}runs SET status='completed',completed_at=? WHERE thread_id='next'",
                             ("2026-01-01T00:00:06Z",))
            before=d.db.read_bytes()
            with patch("examples.daily.apply",side_effect=ValueError("synthetic handoff conflict")):
                with self.assertRaisesRegex(ValueError,"synthetic handoff"):
                    fleet.rebind(d.root,args)
            self.assertEqual(fleet.read(path),cfg)
            self.assertEqual(fleet.hooks(d.root),cfg["hooks"])
            self.assertEqual(d.db.read_bytes(),before)
            self.assertTrue(fleet.rebind(d.root,args)["applied"])
            new=fleet.read(path)
            self.assertEqual((new["parent"],new["epoch"],new["hooks"]),("next",2,fleet.hooks(d.root)))
            self.assertEqual(new["maintenance"],cfg["maintenance"])
            self.assertNotEqual(new["hooks"],cfg["hooks"])
            self.assertEqual(new["hooks"][".codex/hooks.json"],cfg["hooks"][".codex/hooks.json"])
            self.assertEqual(d.hook(),{})
            self.assertEqual(d.installed_codex(),{})
            self.assertIn("hookSpecificOutput",d.installed_codex(session="new"))

    def test_migrate_enrolled_codex_requires_current_observer_and_preserves_registration(self):
        d=fixture.DailyTests()
        self.addCleanup(d.doCleanups)
        d.setUp()
        d.thread()
        d.cli("configure",extra=("--apply",))
        d.cli("watch")
        hook=d.legacy_codex()
        original=hook.read_bytes()
        with d.conn as conn:
            for field in ("status","completion_delivery_state"):
                conn.execute(f"ALTER TABLE {fixture.P}subagents ADD COLUMN {field}")
        with patch.object(fleet,"HOME",d.base/".zstack"):
            base=fleet.folder(d.root)
            base.mkdir(parents=True)
            path=base/"profile.json"
            cfg=dict(repo=str(fleet.ROOT),root=str(d.root),t3=str(d.t3),epoch=1,revision=1,
                     parent="main",since=None,hooks=fleet.hooks(d.root))
            fleet.save(path,cfg)
            command=[sys.executable,"-I","-S","-B",str(fleet.ROOT/"examples/fleet.py"),
                     "migrate-hooks","--directory",str(d.root)]
            d.cli("migrate-hooks",extra=("--apply",),code=1)
            observer=base/"release.pyz"
            observer.write_bytes(b"old observer")
            fleet.save(base/"active.json",dict(commit="release",digest=fleet.sha(observer.read_bytes())))
            d.invoke([*command,"--apply"],code=1)
            self.assertEqual(hook.read_bytes(),original)
            self.assertEqual(fleet.read(path),cfg)
            observer.write_bytes(fleet.pack(fleet.ROOT))
            receipt=dict(commit="release",digest=fleet.sha(observer.read_bytes()))
            fleet.save(base/"active.json",receipt)
            self.assertEqual(d.invoke(command)["changed"],[".codex/hooks.json"])
            self.assertEqual(hook.read_bytes(),original)
            self.assertTrue(d.invoke([*command,"--apply"])["applied"])
            self.assertFalse(d.invoke([*command,"--apply"])["applied"])
            self.assertEqual(fleet.read(path),dict(cfg,hooks=fleet.hooks(d.root)))
            self.assertEqual(fleet.read(base/"active.json"),receipt)
            self.assertIn("hookSpecificOutput",d.installed_codex())
            original=json.loads(hook.read_bytes())["hooks"]
            d.cli("configure",extra=("--with-stop","--apply"),code=1)
            self.assertTrue(d.invoke([*command,"--with-stop","--apply"])["applied"])
            updated=json.loads(hook.read_bytes())["hooks"]
            self.assertEqual(updated["Stop"][:-1],original["Stop"])
            for key in ("UserPromptSubmit","PostToolUse"):
                self.assertEqual(updated[key],original[key])
            self.assertEqual(fleet.read(path),dict(cfg,hooks=fleet.hooks(d.root)))
            self.assertFalse(d.invoke([*command,"--apply"])["applied"])
            self.assertTrue(d.invoke([*command,"--without-stop","--apply"])["applied"])
            self.assertEqual(json.loads(hook.read_bytes())["hooks"],original)
            self.assertEqual(fleet.read(path),dict(cfg,hooks=fleet.hooks(d.root)))

    def test_rebind_after_plan_update_refreshes_enrolled_profile(self):
        for pre_enrolled in (False, True):
            with self.subTest(pre_enrolled=pre_enrolled):
                self._check_rebind_after_plan_update(pre_enrolled)

    def _check_rebind_after_plan_update(self, pre_enrolled):
        d=fixture.DailyTests()
        self.addCleanup(d.doCleanups)
        d.setUp()
        d.thread()
        d.cli("configure",extra=("--apply",))
        self.assertEqual(d.cli("watch")["status"],"ok")
        with d.conn as conn:
            for field in ("status","completion_delivery_state"):
                conn.execute(f"ALTER TABLE {fixture.P}subagents ADD COLUMN {field}")

        with patch.object(fleet,"HOME",d.base/".zstack"):
            base=fleet.folder(d.root)
            base.mkdir(parents=True)
            path=base/"profile.json"
            old=dict(repo=str(fleet.ROOT),root=str(d.root),t3=str(d.t3),epoch=1,revision=1,
                     parent="main",hooks=fleet.hooks(d.root))
            fleet.save(path,old)
            observer=base/"release.pyz"
            package=fleet.pack(fleet.ROOT)
            observer.write_bytes(package)
            receipt=dict(commit="release",digest=fleet.sha(package),version="10.4.0",
                         sha256="runtime",package_sha256="package")
            fleet.save(base/"active.json",receipt)
            updated=d.update_plan()
            self.assertEqual((updated["epoch"],updated["revision"]),(2,2))
            if pre_enrolled:
                d.actor["epoch"]=2
                binding=fixture.monitor._prepare(d.db,d.actor,d.root,"main",d.t3,None)
                self.assertEqual(fixture.monitor.tick(d.db,binding)["status"],"ok")
            self.assertEqual(fleet.read(path),old)
            done=d.invoke([sys.executable,"-I","-S","-B",str(fleet.ROOT/"examples/fleet.py"),
                           "rebind","--directory",str(d.root),"--parent","main","--to","host",
                           "--reason","resume observation","--apply"])
            self.assertTrue(done["applied"])
            self.assertEqual(done["changed_hooks"],[".agents/hooks.json"])
            self.assertEqual(fleet.hooks(d.root)[".codex/hooks.json"],old["hooks"][".codex/hooks.json"])
            self.assertEqual(fleet.read(base/"active.json"),receipt)
            profile=fleet.read(path)
            self.assertEqual((profile["epoch"],profile["revision"],profile["parent"]),(3,2,"main"))
            self.assertEqual(profile["hooks"],fleet.hooks(d.root))
            with transaction(d.db,read=True) as conn:
                binding=json.loads(conn.execute("SELECT binding FROM z_watch WHERE epoch=3").fetchone()[0])
            self.assertEqual((binding["epoch"],binding["revision"],binding["parent"]),(3,2,"main"))
            for name in done["changed_hooks"]:
                hooks=(d.root/name).read_text(encoding="utf-8")
                for option in ("--epoch 3","--revision 2","--parent main"):
                    self.assertIn(option,hooks)
            watched=d.cli("watch",epoch=3,revision=2)
            self.assertEqual(watched["status"],"ok")
            self.assertFalse(watched.get("isolated"))
            self.assertIn("hookSpecificOutput",d.installed_codex())
            state=d.call("status")
            self.assertEqual((state["epoch"],state["revision"],state["observation"]["bound_parent"]),
                             (3,2,"main"))
            now=int(time.time())
            fleet.save(base/"health.json",dict(observer=watched["status"],channel="current",
                      commit=receipt["commit"],tick=now,checked=now))
            run=fleet.run

            def run_checks(path,*args):
                if path==observer:
                    return run(path,*args)
                self.assertEqual(path,fleet.ROOT/"examples/managed_update.py")
                return dict(receipt,pending=0)

            with patch.dict(os.environ,d.env), patch.object(release_channel,"_git",return_value="release"), \
                    patch.object(fleet,"run",side_effect=run_checks):
                status=fleet.status(d.root)
            self.assertTrue(status["ok"])
            self.assertEqual((status["bound_parent"],status["observation"]),("main","ok"))

    def test_signed_update_and_isolated_observer(self):
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp).resolve()
            home, src, bare = d/"profile", d/"source", d/"upstream"
            root = d/"study"
            root.mkdir()
            db = d/"test.sqlite"
            with sqlite3.connect(db) as conn:
                conn.executescript("""
                    CREATE TABLE projection_projects(project_id,workspace_root,deleted_at);
                    CREATE TABLE orchestration_v2_projection_threads(
                        project_id,thread_id,deleted_at,archived_at,created_at,fork_run_ids_json);
                    CREATE TABLE orchestration_v2_projection_subagents(
                        thread_id,child_thread_id,status,completion_delivery_state);
                    CREATE TABLE orchestration_v2_projection_runs(thread_id,ordinal,status);
                """)
                conn.execute("INSERT INTO projection_projects VALUES(1,?,NULL)",(str(root),))
            conn.close()
            with redirect_stdout(StringIO()):
                _, originals = install.local_files()
                files = {n:(install.SKILL/n).read_bytes() for n in install.SKILL_FILES}
                install.install(home,originals,files,False,provider_repair=False)
                install.sync(home,False)
            seed = d/"test.zip"
            bundle(dict(project="study",task="baseline",focus="synthetic",plan=PLAN,evidence={}),seed)
            activate(seed,root)
            for path in fleet.HOOKS:
                (root/path).parent.mkdir(exist_ok=True)
                (root/path).write_bytes(b"{}")
            ledger = root/".zstack/decision.sqlite"
            original = ledger.read_bytes()
            env = {k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
            env.update(HOME=str(home),USERPROFILE=str(home),GIT_ALLOW_PROTOCOL="file",
                       GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull)
            with patch.dict(os.environ,env,clear=True), patch.object(fleet,"HOME",home/".zstack"):
                def run(*cmd):
                    return subprocess.check_output(cmd,stderr=subprocess.PIPE,timeout=30)
                def git(*args):
                    run("git","-C",str(src),*args)
                run("git","init","-b","main",src)
                run("git","init","--bare","-b","main",bare)
                for name in ("examples","zstack","skills","vendor"):
                    shutil.copytree(install.ROOT/name,src/name,ignore=shutil.ignore_patterns("__pycache__"))
                shutil.copy(install.ROOT/"install.py",src)
                git("config","user.name","test")
                git("config","user.email","test@example.invalid")
                git("remote","add","origin",bare.as_uri())
                git("add",".")
                git("commit","-m","initial")
                git("push","origin","main")
                key = d/"key"
                run("ssh-keygen","-q","-t","ed25519","-N","","-C","test","-f",key)
                public = " ".join(key.with_suffix(".pub").read_text().split()[:2])
                first = release_channel.publish(src,bare.as_uri(),key,public)
                client = d/"client"
                run("git","clone",bare.as_uri(),client)
                cfg = dict(repo=str(client),root=str(root),t3=str(db),epoch=1,revision=1,
                           origin=bare.as_uri(),public=public,hooks=fleet.hooks(root),
                           since="2025-01-01T00:00:00Z")
                app = client/"examples/fleet.py"
                receipt = fleet.run(app,"enroll","--origin",cfg["origin"],"--public",public,
                     "--epoch","1","--revision","1","--directory",root,"--first-since",cfg["since"],
                     "--t3-db",db)
                self.assertEqual(receipt["commit"],first)
                self.assertIsNone(fleet.probe(cfg,first))
                base = fleet.folder(root)
                self.assertEqual(fleet.run(client/"examples/daily.py","watch",*fleet.options(cfg),
                                           "--once")["status"],"waiting_for_first_parent")
                with (src/"examples/daily.py").open("a") as f:
                    f.write("\n# Updated observer\n")
                git("commit","-am","update")
                git("push","origin","main")
                self.assertIsNone(fleet.probe(cfg,first))
                second = release_channel.publish(src,bare.as_uri(),key,public)
                self.assertEqual(fleet.probe(cfg,first),second)
                conn = sqlite3.connect(db)
                with conn:
                    conn.execute("INSERT INTO orchestration_v2_projection_threads VALUES(1,'t',NULL,NULL,NULL,NULL)")
                    conn.execute("INSERT INTO orchestration_v2_projection_runs VALUES('t',1,'running')")
                with self.assertRaisesRegex(ValueError,"busy"):
                    fleet.apply(base,cfg,second)
                with conn:
                    conn.execute("DELETE FROM orchestration_v2_projection_threads")
                conn.close()
                self.assertEqual(fleet.read(base/"active.json"),receipt)
                updated = fleet.apply(base,cfg,second)
                self.assertNotEqual(receipt["digest"],updated["digest"])
                self.assertEqual(updated["commit"],second)
                self.assertEqual(fleet.run(client/"examples/daily.py","check",*fleet.options(cfg))["status"],
                                 "waiting_for_first_parent")
                self.assertEqual(ledger.read_bytes(),original)
