"""Local changes and handoffs use one isolated ledger; no model or live T3."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from zstack.plan import encode
from zstack.runtime import apply
from zstack.view import render


def probe(name, *deps):
    return dict(id=name, title=name, hypothesis="h", expected="receipt", kind="probe",
                checks={"ok":["eq",True]}, if_held="Which input changed?",
                requires=list(deps), workers=["one","two"])


PLAN = dict(goal="test",question="reproducible?",scope="local",hypotheses={"h":"stable"},
            definitions={"live":dict(meaning="current",availability="online",source="catalog"),
                         "oracle":dict(meaning="future",availability="offline",source="catalog")},
            tasks=[dict(probe("source"),inputs={"sample":"v1"},
                        comparison={"field":"method","candidates":["live","oracle"]}),
                   probe("test","source"),probe("other"),
                   dict(id="save",title="save",hypothesis="h",expected="receipt",
                        kind="action",requires=["test"])])
FACTS = dict(ok=True,method="live")


def page(attempt, status="completed", kind="result", facts=FACTS):
    claim = dict(attempt=attempt,kind=kind,summary="observed",facts=facts)
    item = dict(position=1,type="assistant_message",status="completed",text="ZSTACK/1 "+encode(claim))
    return dict(thread=dict(threadId="child",status=status),hasMore=False,items=[item] if kind else [])


class LocalChanges(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name)/"ledger.db"
        self.owner = dict(project="p",controller="A",epoch=1)
        self.call("init",plan=PLAN)

    def call(self, action, **data):
        return apply(self.db,action,{**self.owner,**data})

    def start(self, task, bind=True):
        order = self.call("dispatch",task=task,worker="one")
        token = dict(task=task,attempt=order["brief"]["task"]["attempt"])
        if bind:
            self.call("bind",thread="child",**token)
        return token

    def accept(self, task):
        token = self.start(task)
        self.call("ingest",snapshot=page(token["attempt"]),**token)
        self.call("verify",source="independent",facts=FACTS,**token)
        return token

    def transfer(self, to="B"):
        result = self.call("handoff",to=to,reason="switch provider")
        self.owner.update(controller=to,epoch=result["epoch"])

    def cursor(self):
        return self.call("status")["cursor"]

    def amend(self, plan, **extra):
        args = dict(plan=plan,expected_version=self.cursor(),reason="changed assumptions")
        return self.call("amend",**{**args,**extra})

    def test_only_dependent_probes_lose_evidence(self):
        for name in ("other","source","test"):
            self.accept(name)
            entry = dict(kind="finding",text="valid",impact="verified",source="raw",next="publish",task=name)
            self.call("record",entry=entry,expected_version=self.cursor())
        before = self.call("status")
        updated = deepcopy(PLAN)
        updated["tasks"][0]["inputs"]["sample"] = "v2"
        response = self.amend(updated)
        self.assertEqual(response["affected"],["save","source","test"])
        status = self.call("resume")
        self.assertEqual((status["epoch"],status["revision"]),(1,1))
        self.assertEqual(status["tasks"][2],before["tasks"][2])
        self.assertEqual([t["state"] for t in status["tasks"]],["ready","waiting","accepted","waiting"])
        self.assertEqual([t["task"] for t in status["findings"] if t.get("needs_review")],["source","test"])
        self.assertNotEqual(status["next"],"publish")
        self.assertEqual(self.call("brief",task="source")["inputs"],{"sample":"v2"})
        expired = before["tasks"][0]["attempt"]
        self.assertEqual(self.call("ingest",task="source",attempt=expired,snapshot=page(expired))["state"],"stale")
        with self.assertRaises(ValueError):
            self.call("release",task="save")
        with self.assertRaises(ValueError):
            self.amend(PLAN,expected_version=before["cursor"])

    def test_methods_criteria_and_changed_dependencies(self):
        self.accept("source")
        self.accept("test")
        running = self.start("other")
        updated = deepcopy(PLAN)
        updated["definitions"]["live"]["source"] = "revised catalog"
        self.assertEqual(self.amend(updated)["affected"],["save","source","test"])
        self.assertEqual(self.call("status")["tasks"][2]["attempt"],running["attempt"])
        updated["tasks"][1]["requires"] = ["source","other"]
        self.assertEqual(self.amend(updated)["affected"],["save","test"])
        updated["tasks"][1]["checks"]["ok"][1] = 1
        self.assertEqual(self.amend(updated)["affected"],["save","test"])

    def test_local_change_cannot_bypass_authority_or_reissue_an_order(self):
        self.accept("source")
        self.accept("test")
        original = self.call("release",task="save")["order"]
        for update in (dict(scope="remote"),dict(goal="other")):
            with self.assertRaises(ValueError):
                self.amend(dict(PLAN,**update))
        for idx, kwargs in [(1,dict(title="new")), (2,dict(workers=["three"])), (3,dict(requires=["other"]))]:
            plan = deepcopy(PLAN)
            plan["tasks"][idx].update(kwargs)
            with self.assertRaises(ValueError):
                self.amend(plan)
        plan = deepcopy(PLAN)
        plan["tasks"][2].update(expected="new receipt")
        self.amend(plan)
        self.assertEqual(self.call("release",task="save"),dict(created=False,order=original))

    def test_amendment_expires_only_affected_prior_approvals(self):
        for name in ("source","other","test"):
            entry = dict(kind="work",task=name,operation="dispatch",status="active",source="user:"+name)
            self.call("record",entry=entry,expected_version=self.cursor())
        updated = deepcopy(PLAN)
        updated["tasks"][0]["inputs"]["sample"] = "v2"
        self.amend(updated)
        work = self.call("status")["work"]
        self.assertEqual({k:w["status"] for k,w in work.items()},
                         dict(source="expired",test="expired",other="active"))
        with self.assertRaises(ValueError):
            self.start("source")
        self.assertIn("attempt",self.start("other"))

    def test_inflight_stays_unique_through_multiple_handoffs_then_fresh_verification(self):
        token = self.start("source")
        original = token["attempt"]
        self.transfer()
        self.transfer("C")
        late = page(original)
        self.assertEqual(self.call("ingest",snapshot=late,**token)["state"],"stale")
        status = self.call("resume")
        self.assertIn("勿重派",render(status))
        self.assertNotIn("source",status["available"])
        self.assertEqual(status["tasks"][0]["attempt"],original)
        self.assertNotIn("instruction",self.call("brief",task="source"))
        for worker in ("one","two"):
            with self.assertRaises(ValueError):
                self.call("dispatch",task="source",worker=worker)
        for bad in (dict(late,hasMore=True),page(original,"unknown"),
                    dict(late,thread=dict(threadId="other",status="completed"))):
            with self.assertRaises(ValueError):
                self.call("reconcile",snapshot=bad,**token)
        with self.assertRaises(ValueError):
            self.call("reconcile",controller="B",epoch=2,snapshot=late,**token)
        changed = deepcopy(PLAN)
        changed["tasks"][0]["expected"] = "new"
        with self.assertRaises(ValueError):
            self.amend(changed)
        active = self.call("reconcile",snapshot=page(original,"running",None),**token)
        self.assertEqual(active["task"]["state"],"running")
        self.assertFalse(self.call("dispatch",task="source",worker="one")["created"])
        self.assertEqual(self.call("ingest",snapshot=late,**token)["task"]["state"],"review")
        self.assertNotIn("test",self.call("status")["available"])
        self.call("verify",source="raw",facts=FACTS,**token)
        self.assertIn("test",self.call("status")["available"])
        events = self.call("history")["events"]
        self.assertEqual(sum(e["kind"]=="dispatch" for e in events),1)

    def test_an_unbound_attempt_needs_its_own_report(self):
        token = self.start("other",bind=False)
        self.transfer()
        with self.assertRaises(ValueError):
            self.call("reconcile",snapshot=page("unrelated"),**token)
        response = self.call("reconcile",snapshot=page(token["attempt"]),**token)
        self.assertEqual(response["task"]["state"],"review")
        with self.assertRaises(ValueError):
            self.call("reconcile",snapshot=page(token["attempt"]),**token)

    def test_invalidation_does_not_imply_worker_stopped(self):
        original = self.accept("source")
        child = self.start("test")
        self.call("verify",source="corrected",facts=dict(ok=False,method="live"),**original)
        self.assertTrue(self.call("status")["tasks"][1]["pending_stop"])
        updated = deepcopy(PLAN)
        updated["tasks"][0]["inputs"]["sample"] = "v2"
        with self.assertRaises(ValueError):
            self.amend(updated)
        with self.assertRaises(ValueError):
            self.call("update",task="source",source="new baseline",evidence={},plan=updated,
                      reason="input change",expected_version=self.cursor())
        with self.assertRaises(ValueError):
            self.call("reconcile",snapshot=page(child["attempt"],"running",None),**child)
        result = self.call("reconcile",snapshot=page(child["attempt"]),**child)
        self.assertEqual(result["task"]["state"],"invalid")
        self.assertEqual(self.amend(updated)["affected"],["save","source","test"])

    def test_counter_from_active_worker_blocks_immediate_retry(self):
        token = self.start("other")
        report = page(token["attempt"],"running","counter")
        self.call("ingest",snapshot=report,**token)
        updated = deepcopy(PLAN)
        updated["tasks"][2]["expected"] = "updated requirement"
        with self.assertRaises(ValueError):
            self.amend(updated)
        self.call("ingest",snapshot=page(token["attempt"],kind="counter"),**token)
        self.assertEqual(self.amend(updated)["affected"],["other"])

    def test_unresolved_old_counter_cannot_be_swallowed_by_late_success(self):
        token = self.start("source")
        self.transfer()
        self.call("ingest",snapshot=page(token["attempt"],kind="counter"),**token)
        with self.assertRaises(ValueError):
            self.call("reconcile",snapshot=page(token["attempt"]),**token)
        self.assertEqual(self.call("status")["tasks"][0]["state"],"reconciling")
