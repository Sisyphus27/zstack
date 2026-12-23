import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from examples.bundle import bundle
from examples.switch import OLD, switch
from zstack.project import START, activate, read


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

    def test_keeps_original_and_is_idempotent(self):
        f=self.project/"AGENTS.md"
        prior=b"\xef\xbb\xbf# local\r\nWIP"
        f.write_bytes(prior)
        self.assertTrue(activate(self.archive,self.project)["installed"])
        self.assertFalse(activate(self.archive,self.project)["installed"])
        self.assertTrue(f.read_bytes().startswith(prior))
        self.assertEqual(f.read_bytes().count(START.encode()),1)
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
