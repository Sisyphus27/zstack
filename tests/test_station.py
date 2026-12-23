"""Exercise the generated project launchers without a user profile or a live T3."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from zstack.runtime import apply
from zstack.station import prepare


PLAN = dict(goal="合成目标 R37", question="合成问题 Q52", scope="本地样例 S63",
            hypotheses={"h": "可判别假设 H81"}, tasks=[
                dict(id="measure", kind="probe", title="测量 T71", hypothesis="h",
                     expected="原件 E41", workers=["node"], requires=[],
                     checks={"count": ["gt", 0]}, if_held="后续问题 F93")])


class StationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.a, self.b = root / "first 甲", root / "second 乙"
        self.db = root / "control" / "ledger.db"
        self.owner = dict(project="p", controller="first", epoch=1)
        apply(self.db, "init", dict(self.owner, plan=PLAN))
        prepare(self.a, self.db, "p", "first", 1, codex=True)
        prepare(self.b, self.db, "p", "second", 2)

    def relay(self, folder, *args, inactive=False):
        run = subprocess.run([sys.executable, "-B", "relay.py", *args], cwd=folder,
                             capture_output=True, encoding="utf-8", timeout=30)
        if inactive:
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("retired or inactive binding", run.stderr)
            self.assertEqual(run.stdout, "")
            return
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    @staticmethod
    def files(folder):
        return {p.relative_to(folder).as_posix(): p.read_bytes()
                for p in folder.rglob("*") if p.is_file()}

    def test_read_only_dispatch_requests_then_rechecks_authoritative_ticket(self):
        folder = self.a.parent / "readonly"
        prepare(folder, self.db, "p", "first", 1, outbox=True)
        original = self.files(folder)
        order = dict(self.owner,task="measure",worker="node")
        result = self.relay(folder,"dispatch","measure","node")
        self.assertEqual(result,dict(request=order,pending=True))
        self.assertEqual(self.relay(folder,"status")["available"],["measure"])
        issued = apply(self.db,"dispatch",order)["brief"]["task"]["attempt"]
        self.assertEqual(self.relay(folder,"brief","measure")["task"]["attempt"],issued)
        self.assertFalse(self.relay(folder,"dispatch","measure","node")["created"])
        self.assertEqual(self.files(folder),original)

    def test_real_mcp_cold_handoff_only_reads_research_from_ledger(self):
        before = [self.files(folder) for folder in (self.a, self.b)]
        self.assertEqual(before[0]["AGENTS.md"], before[1]["AGENTS.md"])
        self.assertNotIn(".codex/config.toml", before[1])
        # Launch the exact generated command from a different directory.
        config = dict(line.split(" = ", 1) for line in
                      before[0][".codex/config.toml"].decode().splitlines() if " = " in line)
        messages = [
            dict(id=1, method="initialize", params={"protocolVersion": "2025-06-18"}),
            dict(method="notifications/initialized"),
            dict(id=2, method="tools/call", params=dict(name="zstack_status", arguments={}))]
        data = "".join(json.dumps(dict(m, jsonrpc="2.0")) + "\n" for m in messages)
        reply = subprocess.check_output([json.loads(config["command"]), *json.loads(config["args"])],
                                        cwd=self.a.parent, input=data, encoding="utf-8", timeout=20)
        result = json.loads(reply.splitlines()[-1])["result"]
        self.assertEqual(json.loads(result["content"][0]["text"])["goal"], PLAN["goal"])
        self.relay(self.b, "status", inactive=True)
        ticket = self.relay(self.a, "dispatch", "measure", "node")["brief"]["task"]["attempt"]
        binding = dict(self.owner, task="measure", attempt=ticket)
        apply(self.db, "bind", dict(binding, thread="child"))
        observation = "实测结果 C99"
        report = dict(attempt=ticket, kind="counter", summary=observation, facts={"count": 0})
        snap = dict(thread=dict(threadId="child", status="running"), hasMore=False,
                    items=[dict(position=1, type="assistant_message", status="completed",
                                text="ZSTACK/1 " + json.dumps(report))])
        apply(self.db, "ingest", dict(binding, snapshot=snap))
        apply(self.db, "handoff", dict(self.owner, to="second", reason="冷接管"))
        self.relay(self.a, "status", inactive=True)
        state = self.relay(self.b, "status")
        self.assertEqual((state["question"], state["discuss"]), (PLAN["question"], ["后续问题 F93"]))
        task = self.relay(self.b, "brief", "measure")["task"]
        self.assertEqual((task["state"], task["summary"]), ("held", observation))
        for folder, original in zip((self.a, self.b), before):
            self.assertEqual(self.files(folder), original)
            for value in (PLAN["goal"], PLAN["question"], "后续问题 F93", observation, ticket):
                for content in original.values():
                    self.assertNotIn(value.encode(), content)
                    self.assertNotIn(json.dumps(value)[1:-1].encode(), content)

    def test_nonempty_directory_cannot_be_repurposed(self):
        for directory in (self.a, self.b):
            with self.subTest(directory=directory.name):
                (directory / "local.txt").write_text("keep", encoding="utf-8")
                before = self.files(directory)
                with self.assertRaises(ValueError):
                    prepare(directory, self.db, "other", "third", 3, codex=True)
                self.assertEqual(self.files(directory), before)
