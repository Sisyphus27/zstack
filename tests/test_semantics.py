"""Method eligibility must survive delegation and be checked against independent evidence."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from zstack.executor import execute
from zstack.plan import validate
from zstack.runtime import apply


METHODS = {
    "live": dict(meaning="current sample", availability="online", source="spec/1"),
    "cached": dict(meaning="previous sample", availability="online", source="spec/2"),
    "manual": dict(meaning="manual annotation", availability="offline", source="spec/3"),
    "unsure": dict(meaning="unverified input", availability="unknown", source="spec/4"),
    "other": dict(meaning="different stream", availability="online", source="spec/5"),
}
RULE = dict(field="method", candidates=["live","manual","unsure","cached"])
BASE = dict(kind="probe", hypothesis="h", expected="raw samples", workers=["worker"],
            checks={"gain":["gt",0]}, if_held="Which data were available?")
PLAN = dict(goal="measure benefit", question="Does it generalize?", scope="synthetic",
            hypotheses={"h":"past data help"}, definitions=METHODS, tasks=[
                dict(BASE, id="test", title="compare", requires=[], comparison=RULE),
                dict(BASE, id="child", title="replicate", requires=["test"]),
                dict(kind="action", id="publish", title="publish", hypothesis="h",
                     expected="receipt", requires=["test"])])


class SemanticsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "ledger.db"

    def call(self, action, **values):
        return apply(self.db, action, dict(self.binding, **values))

    def start(self, name="p"):
        self.binding = dict(project=name, controller="first", epoch=1)
        self.call("init", plan=PLAN)
        self.call("focus", topic="Which stream?")
        brief = self.call("dispatch", task="test", worker="worker")["brief"]
        self.ticket = dict(task="test", attempt=brief["task"]["attempt"])
        self.call("bind", thread="child", **self.ticket)
        return brief

    def page(self, facts, kind="result", pos=1):
        claim = dict(attempt=self.ticket["attempt"], kind=kind, summary=kind, facts=facts)
        return dict(thread=dict(threadId="child",status="completed"), hasMore=False, items=[
            dict(type="assistant_message", position=pos, status="completed",
                 text="ZSTACK/1 "+json.dumps(claim))])

    def ingest(self, *args):
        return self.call("ingest", snapshot=self.page(*args), **self.ticket)["task"]

    def verify(self, facts):
        return self.call("verify", source="raw/run1", facts=facts, **self.ticket)

    def test_strict_definition_and_candidate_schema(self):
        for entry in (dict(source=" "), dict(meaning=False), dict(availability="yes"), dict(extra=1)):
            definitions = dict(METHODS, live=dict(METHODS["live"], **entry))
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                validate(dict(PLAN, definitions=definitions))
        for rule in (None, dict(RULE, field=""), dict(RULE, extra=1), dict(RULE, field="gain"),
                     *[dict(RULE, candidates=c) for c in ([], "live", ["live","live"],
                       ["manual","unsure"], ["live","new"])]):
            plan = deepcopy(PLAN)
            plan["tasks"][0]["comparison"] = rule
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                validate(plan)
        plan = deepcopy(PLAN)
        plan["tasks"][2]["comparison"] = RULE
        with self.assertRaises(ValueError):
            validate(plan)

    def test_focus_definition_and_selected_method_survive_handoff_to_child(self):
        brief = self.start()
        self.assertEqual(brief["comparison"]["online"], ["live","cached"])
        self.assertEqual(set(brief["comparison"]["excluded"]), {"manual","unsure"})
        self.assertIn("Which stream?", brief["instruction"])
        self.assertIn(brief["comparison"]["excluded"]["manual"], brief["instruction"])
        facts = dict(method="cached", gain=2)
        self.assertEqual(self.ingest(facts)["state"], "review")
        self.assertEqual(self.verify(facts)["state"], "accepted")
        self.call("focus", topic="Now replicate")
        self.call("handoff", to="second", reason="transfer")
        self.binding.update(controller="second", epoch=2)
        status = self.call("status")
        self.assertEqual(status["tasks"][0]["comparison"], brief["comparison"])
        child = self.call("dispatch", task="child", worker="worker")["brief"]
        self.assertEqual(child["prerequisites"]["test"]["comparison"], brief["comparison"])
        for obj in (status, child, self.call("brief", task="publish")):
            self.assertEqual(obj["focus"], "Now replicate")
            self.assertEqual(obj["definitions"], METHODS)
        for term in ("Now replicate", "previous sample", "spec/2", '"selected":"cached"'):
            self.assertIn(term, child["instruction"])

    def test_method_required_even_when_worker_claims_online(self):
        for n, method in enumerate((None, True, ["live"], "unlisted", "other", "manual", "unsure")):
            with self.subTest(method=method):
                self.start("p"+str(n))
                facts = dict(online=True, gain=2)
                if method is not None:
                    facts["method"] = method
                state = self.ingest(facts)["state"]
                self.assertEqual(state, "held" if isinstance(method,str) else "missing")
                with self.assertRaises(ValueError):
                    self.verify(dict(gain=2, method="live"))
                with self.assertRaises(ValueError):
                    self.call("release", task="publish")

    def test_independent_verifier_must_identify_the_same_online_control(self):
        for method in ("cached","manual","other","undefined"):
            with self.subTest(method=method):
                self.start(method)
                self.ingest(dict(method="live", gain=2))
                with self.assertRaises(ValueError):
                    self.verify(dict(online=True, gain=2))
                row = self.verify(dict(method=method, gain=2))
                self.assertEqual(row["state"], "held")
                self.assertEqual(row["facts"]["method"], "live")
                self.assertEqual(row["verification"]["facts"]["method"], method)
                self.assertEqual(self.call("status")["eligible"], [])

    def test_counter_without_method_survives_late_result_and_stops_execution(self):
        self.start()
        facts = dict(method="live", gain=2)
        self.ingest(facts)
        self.verify(facts)
        self.call("release", task="publish")
        page = self.page(facts)
        page["items"] += self.page({"gain":-1}, "counter", 2)["items"]
        with self.assertRaises(ValueError):
            execute(self.db, dict(self.binding, task="publish"), refresh=lambda row:page,
                    handlers={("p",1,"publish"):lambda:self.fail("unexpected action")})
        row = self.ingest(facts, "result", 3)
        self.assertEqual((row["state"], row["summary"], row["facts"]), ("held","counter",{"gain":-1}))
