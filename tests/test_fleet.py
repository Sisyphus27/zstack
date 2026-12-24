"""Exercise the release path using temporary local repositories and a synthetic profile."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import install
from examples import fleet, release_channel
from examples.bundle import bundle
from examples.rehearse import PLAN
from zstack.project import activate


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
                files = {n:(install.SKILL/n).read_bytes() for n in
                         ("SKILL.md","harness-t3.md","overlay.md","aris.md","aris_check.py")}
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
