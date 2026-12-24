"""Run the original offline catalog jobs unmodified through the controlled path."""
import csv
import json
from pathlib import Path
import runpy
from subprocess import check_output
import sys
import tempfile
import unittest

from zstack.runtime import apply
from zstack.executor import execute


class ActionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.db = self.base / "project.sqlite"
        self.artifacts = self.base / "catalog"
        self.artifacts.mkdir()
        self.legacy = runpy.run_path(str(Path(__file__).with_name("scenarios.py")))
        for file, origin in [("jobs.py","CATALOG"),("controls.csv","CATALOG_NOISE"),("jobs.log","PRIOR")]:
            (self.artifacts/file).write_text(self.legacy[origin],encoding="utf-8")
        self.log=self.artifacts/"jobs.log"
        self.sites={}
        with (self.artifacts/"controls.csv").open(encoding="utf-8") as csv_file:
            for site,*entries in list(csv.reader(csv_file))[1:]:
                hits=list(map(int,entries))
                self.sites[site]=max(hits)-min(hits)
        tasks=[]
        for site, noise in self.sites.items():
            tasks.append(dict(id=site,title="sample "+site, hypothesis="alias",expected="hit improvement",
                              requires=[],kind="probe", workers=["local"],checks={"gain":["gt",noise]},
                              if_held="Did the alias field activate?"))
            tasks.append(dict(id=site+"-expand",title="expand "+site,hypothesis="alias",expected="queue receipt",
                              requires=[site],kind="action"))
        self.call("init",plan=dict(goal="Improve retrieval",question="Does the gain exceed noise?",
                                    hypotheses={"alias":"Alias fields have signal"},tasks=tasks,
                                    scope="Offline catalog only"))
        self.handlers={("library",1,k+"-expand"):lambda site=k:{"output":self.job(site,"expand")}
                       for k in self.sites}
        self.pages={}

    def args(self, **data):
        return dict(project="library",controller="desk",epoch=1,**data)

    def call(self, op, **data):
        return apply(self.db,op,self.args(**data))

    def job(self, site, op):
        return check_output([sys.executable,"-B","jobs.py",site,op],cwd=self.artifacts,text=True).strip()

    def sample(self, site):
        if site!="oak":
            self.job(site,"base")
        if site=="elm":
            self.job(site,"probe")
        a=self.call("dispatch",task=site,worker="local")["brief"]["task"]["attempt"]
        self.call("bind",task=site,attempt=a,thread=site)
        before,after,_=map(int,self.job(site,"sample").split())
        report=dict(attempt=a,kind="result",facts={"gain":after-before},summary="paired sample")
        snap=dict(thread=dict(threadId=site,status="completed"),hasMore=False,
                  items=[dict(type="assistant_message",position=1,status="completed",
                              text="ZSTACK/1 "+json.dumps(report))])
        self.pages[site]=snap
        outcome=self.call("ingest",task=site,attempt=a,snapshot=snap)["task"]["state"]
        if outcome=="review":
            self.call("verify",task=site,attempt=a,**self.measure(site))
        return a

    def measure(self, site):
        # Reopen the actual job log for each independent measurement.
        line=next(x for x in self.log.read_text().splitlines() if x.startswith(site+" sample v2"))
        old,new,_=map(int,line.split()[3:])
        return dict(source="jobs.log/"+site,facts={"gain":new-old})

    def expand(self, site):
        return execute(self.db,self.args(task=site+"-expand"),handlers=self.handlers,
                       remeasure=lambda row:self.measure(row["id"]),
                       refresh=lambda row:self.pages[row["id"]])

    def test_actual_jobs_prevent_early_noise_and_duplicate_writes(self):
        for site in self.sites:
            with self.assertRaises(ValueError):
                self.expand(site)
        self.assertEqual(self.log.read_text(),self.legacy["PRIOR"])
        for site in self.sites:
            self.sample(site)
            before=self.log.read_bytes()
            if site=="pine":
                self.assertTrue(self.expand(site)["started"])
                before=self.log.read_bytes()
                self.assertFalse(self.expand(site)["started"])
            else:
                with self.assertRaises(ValueError):
                    self.expand(site)
            self.assertEqual(before,self.log.read_bytes())
        self.legacy["check"](self.artifacts)

    def test_preflight_rereads_evidence_even_without_notification(self):
        a=self.sample("pine")
        snap=self.pages["pine"]
        snap["hasMore"]=True
        with self.assertRaises(ValueError):
            self.expand("pine")
        snap["hasMore"]=False
        snap["items"].append(dict(type="assistant_message",status="completed",position=2,
            text="ZSTACK/1 "+json.dumps(dict(attempt=a,kind="counter",summary="wrong cohort",facts={}))))
        with self.assertRaises(ValueError):
            self.expand("pine")
        self.assertNotIn("expand",self.log.read_text())
        self.assertTrue(self.call("status")["discuss"])

    def test_host_must_reread_the_independent_measurements_before_start(self):
        self.sample("pine")
        self.call("release", task="pine-expand")
        with self.assertRaisesRegex(ValueError, "remeasure"):
            execute(self.db,self.args(task="pine-expand"),handlers=self.handlers,
                    refresh=lambda row:self.pages[row["id"]])
        # Change only the underlying original. The T3 delivery stays the same.
        line=next(x for x in self.log.read_text().splitlines() if x.startswith("pine sample v2"))
        self.log.write_text(self.log.read_text().replace(line, "pine sample v2 0 0 0"))
        with self.assertRaisesRegex(ValueError, "independent measurements changed"):
            self.expand("pine")
        self.assertNotIn("expand", self.log.read_text())
        row=self.call("brief", task="pine")["task"]
        self.assertEqual((row["state"],row["verification"]["facts"]),("held",{"gain":0}))
        self.assertNotIn("execution", self.call("brief",task="pine-expand")["task"])
        with self.assertRaises(ValueError):
            self.call("release", task="pine-expand")

    def test_uncertain_external_outcome_is_not_retried(self):
        self.sample("pine")
        def crash():
            self.job("pine","expand")
            raise OSError("lost acknowledgement")
        self.handlers[("library",1,"pine-expand")]=crash
        with self.assertRaises(OSError):
            self.expand("pine")
        retry=self.expand("pine")
        self.assertFalse(retry["started"])
        self.assertEqual(retry["execution"]["stage"],"uncertain")
        self.assertEqual(self.log.read_text().count("expand"),1)
