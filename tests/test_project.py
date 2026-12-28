import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from examples.bundle import bundle
from examples.switch import OLD, V10_3_1, switch
from zstack.project import START, activate, read, seed


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.project=self.root/"study"
        self.project.mkdir()
        self.archive=self.root/"bundle.zip"
        plan=dict(goal="同义词表的覆盖率",question="同条件对照",scope="讨论",hypotheses={"a":"覆盖率增加"},
                  definitions={x:dict(meaning="来源 "+x,source="报告",availability=k) for x,k in
                               [("S","online"),("T","offline"),("M","unknown")]},tasks=[
                    dict(id="m",title="比较",kind="probe",requires=[],workers=["main"],
                         hypothesis="a",expected="核对",if_held="哪些数据缺失？",checks={"ok":["eq",True]},
                         comparison=dict(field="method",candidates=["T","S","M"]))])
        bundle(dict(project="study",task="m",focus="正在核对覆盖率",plan=plan,
                    evidence=dict(total=90)),self.archive)

    def _invoke(self,*args,code=0):
        cmd=[sys.executable,"-I","-S","-B",str(self.project/".zstack"/"v10.pyz"),*args]
        ret=subprocess.run(cmd,cwd=self.root,encoding="utf-8",capture_output=True,timeout=15)
        self.assertEqual(ret.returncode,code,ret.stderr)
        return json.loads(ret.stdout)

    def test_compact_resume_keeps_run_scope_when_child_rows_are_omitted(self):
        import test_monitor as fixture
        from zstack.monitor import _prepare, tick

        activate(self.archive, self.project)
        source = fixture.MonitorTests()
        self.addCleanup(source.doCleanups)
        source.setUp()
        with source.db as db:
            db.execute("UPDATE projection_projects SET workspace_root=?", (str(self.project),))
        source.turn(1, "controller")
        ledger = self.project / ".zstack/decision.sqlite"
        owner = dict(project="study", controller="host", epoch=1)
        binding = _prepare(ledger, owner, self.project, "main", source.t3, source.since)
        tick(ledger, binding)
        report = self._invoke("doctor")["monitor"]
        self.assertEqual(report["observed_run"], dict(run="main1", children={}, confirmed_native={}))
        for flags in ((), ("--full",)):
            obs = self._invoke("resume", *flags)["observation"]
            self.assertEqual(obs["observed_run"], report["observed_run"])
            self.assertEqual(obs["window_counts"], report["children"])
            self.assertEqual("children" in obs, bool(flags))

    def test_keeps_original_and_is_idempotent(self):
        f=self.project/"AGENTS.md"
        prior=b"\xef\xbb\xbf# local\r\nWIP"
        f.write_bytes(prior)
        self.assertTrue(activate(self.archive,self.project)["installed"])
        self.assertFalse(activate(self.archive,self.project)["installed"])
        self.assertTrue(f.read_bytes().startswith(prior))
        self.assertEqual(f.read_bytes().count(START.encode()),1)
        self.assertIn("原生只读子代理", f.read_text(encoding="utf-8-sig"))
        self.assertNotIn("子代理", (self.project/"GEMINI.md").read_text(encoding="utf-8"))
        self.assertNotIn(b"\n", f.read_bytes().replace(b"\r\n", b""))
        ctx=read(self.project/".zstack"/"v10.pyz",t3=self.root/"missing.sqlite")
        self.assertIn("unavailable",ctx["journal"])
        self.assertEqual(ctx["comparison"]["online"],["S"])
        self.assertEqual(ctx["focus"],"正在核对覆盖率")
        self.assertEqual(ctx["eligible"],[])

    def test_portable_read_only_checks(self):
        activate(self.archive,self.project)
        root=self.project/".zstack"
        before={p.name:p.read_bytes() for p in root.iterdir()}
        self.assertTrue(self._invoke("check","S")["allowed"])
        for name in ("T","M","made-up"):
            self.assertFalse(self._invoke("check",name,code=2)["allowed"])
        self.assertEqual(before,{p.name:p.read_bytes() for p in root.iterdir()})

    def test_unmanaged_state_and_wrong_project_are_preserved(self):
        with self.assertRaises(ValueError):
            activate(self.archive,self.root)
        (self.project/".zstack").mkdir()
        with self.assertRaises(ValueError):
            activate(self.archive,self.project)
        self.assertFalse((self.project/"AGENTS.md").exists())

    def test_activate_and_refresh_require_the_matching_project_and_cursor(self):
        source=self.root/"seed.json"
        spec=seed(self.archive)
        source.write_text(json.dumps(spec),encoding="utf-8")
        repo=Path(__file__).resolve().parents[1]
        cmd=[sys.executable,"-B","-m","examples.bundle",str(source),"--activate"]
        wrong=subprocess.run([*cmd,str(self.root)],cwd=repo,capture_output=True,timeout=15)
        self.assertNotEqual(wrong.returncode,0)
        self.assertFalse((self.root/".zstack").exists())
        built=subprocess.run([*cmd,str(self.project)],cwd=repo,capture_output=True,timeout=15)
        self.assertEqual(built.returncode,0,built.stderr)
        archive=self.project/".zstack/v10.pyz"
        cursor=read(archive,journal=False)["cursor"]
        evidence_path=self.root/"refresh.json"
        data=dict(expected_version=cursor,plan=dict(spec["plan"],question="更新后的问题"),task="m",
                  source="report",evidence={"total":91},reason="研究转向",focus="复核新范围")
        evidence_path.write_text(json.dumps(data),encoding="utf-8")
        command=[sys.executable,"-I","-S","-B",str(archive),"update",str(evidence_path)]
        done=subprocess.run(command,cwd=self.project,capture_output=True,timeout=15)
        self.assertEqual(done.returncode,0,done.stderr)
        fresh=read(archive,journal=False)
        self.assertEqual((fresh["revision"],fresh["question"],fresh["focus"],fresh["evidence"]),
                         (2,"更新后的问题","复核新范围",{"total":91}))
        stale=subprocess.run(command,cwd=self.project,capture_output=True,timeout=15)
        self.assertEqual(stale.returncode,2,stale.stderr)
        self.assertEqual(read(archive,journal=False)["cursor"],fresh["cursor"])

    def test_profile_switch_guards_custom_edits(self):
        files=[self.root/f/"skills/z-mode/SKILL.md" for f in (".gemini/config",".codex")]
        for f in files:
            f.parent.mkdir(parents=True)
            f.write_text(OLD.replace("<PSTACK_DIR>",(self.root/".pstack").as_posix()),encoding="utf-8")
        old=files[0].read_bytes()
        files[0].write_bytes(old+b"manual")
        with self.assertRaises(ValueError):
            switch(self.root)
        self.assertEqual(files[1].read_bytes(),old)
        files[0].write_bytes(old)
        self.assertEqual(len(switch(self.root,True)),2)
        self.assertEqual(len(switch(self.root)),2)
        self.assertEqual(switch(self.root),[])
        target=files[0].read_bytes()
        for path in files:
            path.write_bytes(V10_3_1.replace("<PSTACK_DIR>",(self.root/".pstack").as_posix()).encode())
        self.assertEqual(len(switch(self.root)),2)
        self.assertEqual([path.read_bytes() for path in files],[target,target])
