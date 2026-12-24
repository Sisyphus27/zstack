"""Exercise feedback through a live MCP session and isolated relay, without T3."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from examples.rehearse import PLAN
from zstack.bridge import serve
from zstack.runtime import apply
from zstack.station import prepare


class FeedbackBridgeTests(unittest.TestCase):
    owner = dict(project="study", controller="one", epoch=1)
    brief = ("brief", dict(task="baseline"))
    dispatch = ("dispatch", dict(task="baseline", worker="node-b"))
    proposal = ("propose", dict(parent="baseline", title="检查样本", expected="样本数"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / "project.sqlite"
        apply(self.db, "init", dict(self.owner, plan=PLAN))

    def status(self):
        return apply(self.db, "status", {"project": "study"})

    def counter(self):
        entry = dict(kind="counter", task="sensitivity", text="新增词未触发检索",
                     source="sample.csv", premise="词表已生效", impact="暂停扩大试用", next="核对查询")
        apply(self.db, "record", dict(self.owner, expected_version=self.status()["cursor"], entry=entry))

    def session(self, calls, *, outbox=False):
        def frames():
            yield json.dumps(dict(jsonrpc="2.0", id=0, method="initialize",
                                  params={"protocolVersion": "2025-06-18"}))
            yield json.dumps(dict(jsonrpc="2.0", method="notifications/initialized"))
            for index, (action, args) in enumerate(calls, 1):
                yield json.dumps(dict(jsonrpc="2.0", id=index, method="tools/call",
                                      params={"name": "zstack_" + action, "arguments": args}))

        output = io.StringIO()
        serve(self.db, **self.owner, outbox=outbox, inp=frames(), out=output)
        for line in output.getvalue().splitlines()[1:]:
            result = json.loads(line)["result"]
            content = result["content"][0]["text"]
            yield content if result["isError"] else json.loads(content)

    def test_global_counter_reaches_successful_tools_without_status(self):
        self.counter()
        self.assertNotIn("sensitivity", self.status()["available"])
        for action in (self.brief, self.proposal, self.dispatch):
            first, again = self.session([action, action])
            expected = self.status()["feedback"]
            self.assertTrue(expected["message"])
            self.assertEqual(first["feedback"], expected)
            self.assertEqual(again["feedback"], expected)
            if action == self.dispatch:
                self.assertTrue(first["created"])
                self.assertEqual(again, dict(first, created=False))
            else:
                self.assertEqual(first, again)
        events = apply(self.db, "history", {"project": "study"})["events"]
        for kind in ("parked", "dispatch"):
            self.assertEqual(sum(event["kind"] == kind for event in events), 1)

    def test_refresh_and_handoff_in_one_connection(self):
        def calls():
            yield self.brief
            self.counter()
            yield self.brief
            yield ("dispatch", dict(task="sensitivity", worker="node-a"))
            apply(self.db, "handoff", dict(self.owner, to="two", reason="交接"))
            yield from (self.brief, self.proposal, self.dispatch)

        initial, updated, blocked, *retired = self.session(calls())
        self.assertNotEqual(initial["feedback"]["key"], updated["feedback"]["key"])
        self.assertEqual(blocked, "unresolved project counter")
        self.assertEqual(retired, ["stale controller or epoch"] * 3)
        self.assertEqual(self.status()["running"], [])

    def test_outbox_keeps_pending_relay_contract_and_does_not_issue(self):
        self.counter()
        folder = self.root / "只读"
        prepare(folder, self.db, "study", "one", 1, outbox=True)
        rules = (folder / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("主控答复不附协议", rules)
        self.assertNotIn("ZSTACK/", rules)

        def relay(*args):
            return json.loads(subprocess.check_output(
                [sys.executable, "-B", "relay.py", *args], cwd=folder, encoding="utf-8", timeout=20))

        before = self.db.read_bytes()
        feedback = self.status()["feedback"]
        order = dict(self.owner, **self.dispatch[1])
        pending = dict(request=order, pending=True)
        blocked = ("dispatch", dict(task="sensitivity", worker="node-a"))
        first, again, rejected, denied = self.session(
            [self.dispatch, self.dispatch, self.proposal, blocked], outbox=True)
        self.assertEqual(first, dict(pending, feedback=feedback))
        self.assertEqual(first, again)
        self.assertEqual(rejected, "this station only accepts a supervised dispatch")
        self.assertEqual(denied, "dispatch not available")
        self.assertEqual(relay("dispatch", "baseline", "node-b"), pending)
        self.assertEqual(relay("brief", "baseline")["feedback"], feedback)
        self.assertEqual(before, self.db.read_bytes())

        issued = apply(self.db, "dispatch", order)
        before = self.db.read_bytes()
        duplicate = relay("dispatch", "baseline", "node-b")
        self.assertEqual(duplicate, dict(issued, created=False))
        self.assertEqual(before, self.db.read_bytes())
        apply(self.db, "handoff", dict(self.owner, to="two", reason="交接"))
        self.assertEqual(list(self.session([self.dispatch], outbox=True)), ["stale controller or epoch"])
