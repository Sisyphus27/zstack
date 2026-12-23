"""Exercise the stdio protocol without running a model or creating a database."""
import io
import json
import unittest
from unittest.mock import call, patch

from zstack.bridge import serve


def rpc(rid, method, **params):
    msg = dict(jsonrpc="2.0", method=method, params=params)
    if rid is not None:
        msg["id"] = rid
    return (json.dumps(msg, ensure_ascii=False) + "\n").encode()


def tool(rid, action, **args):
    return rpc(rid, "tools/call", name="zstack_" + action, arguments=args)


INIT = rpc(0, "initialize", protocolVersion="2025-06-18", capabilities={},
           clientInfo={"name": "test", "version": "1"})
READY = rpc(None, "notifications/initialized")


class BridgeTests(unittest.TestCase):
    def setUp(self):
        runtime = patch("zstack.runtime.apply", return_value={"goal": "目标\n核验", "controller":"neon", "epoch":4})
        self.apply = runtime.start()
        self.addCleanup(runtime.stop)

    def session(self, *messages):
        output = io.StringIO()
        serve("db", "研究", "neon", 4, inp=io.BytesIO(b"".join(messages)), out=output)
        return [json.loads(line) for line in output.getvalue().splitlines()]

    def test_handshake_and_only_four_tools(self):
        replies = self.session(READY, tool(1, "status"), INIT, rpc(2, "tools/list"),
                               READY, rpc("q", "ping"), rpc(3, "tools/list"))
        self.assertEqual([m["id"] for m in replies], [1, 0, 2, "q", 3])
        self.assertEqual(replies[0]["error"]["code"], -32002)
        self.assertEqual(replies[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(replies[2]["error"]["code"], -32002)
        self.assertEqual(replies[3]["result"], {})
        schemas = {v["name"]: v["inputSchema"] for v in replies[4]["result"]["tools"]}
        self.assertEqual(set(schemas), {"zstack_status", "zstack_brief", "zstack_propose",
                                        "zstack_dispatch"})
        for spec in schemas.values():
            self.assertFalse(spec["additionalProperties"])
            self.assertFalse({"project", "controller", "epoch"} & spec["properties"].keys())
        self.apply.assert_not_called()

    def test_projection_and_unicode(self):
        proposal = dict(parent="diag", title="查因", expected="可复核的反例")
        responses = self.session(INIT, READY, tool(1, "status"), tool(2, "brief", task="diag"),
                                 tool(3, "propose", **proposal), tool(4, "propose", **proposal,
                                                                    reason="对照翻转"),
                                 tool(5, "dispatch", task="diag", worker="node-a"))
        common = dict(project="研究", controller="neon", epoch=4)
        self.assertEqual(self.apply.call_args_list, [
            call("db", "status", {"project": "研究"}),
            call("db", "brief", dict(common, task="diag")),
            call("db", "propose", dict(common, **proposal)),
            call("db", "propose", dict(common, **proposal, reason="对照翻转")),
            call("db", "dispatch", dict(common, task="diag", worker="node-a")),
        ])
        for response in responses[1:]:
            result = response["result"]
            self.assertFalse(result["isError"])
            self.assertEqual(result["content"][0]["type"], "text")
            self.assertEqual(json.loads(result["content"][0]["text"]), self.apply.return_value)

    def test_cannot_replace_binding_bypass_gate_or_dispatch_via_notification(self):
        dispatch = dict(task="check", worker="node-a")
        calls = [tool(i, "dispatch", **dispatch, **{key: value}) for i, (key, value)
                 in enumerate([("project", "other"), ("controller", "codex"), ("epoch", 5),
                               ("command", "run")], 1)]
        calls.extend([tool(5, "takeover"), tool(6, "dispatch", task="check"),
                      tool(7, "brief", task=True), tool(8, "brief", task=" "),
                      rpc(9, "tools/call", name=[], arguments={}),
                      rpc(10, "tools/call", name="zstack_dispatch", arguments=[]),
                      tool(11, "evidence"), tool(12, "release")])
        replies = self.session(INIT, READY, tool(None, "dispatch", **dispatch), *calls)
        self.assertEqual([m["error"]["code"] for m in replies[1:]], [-32602] * len(calls))
        self.apply.assert_not_called()

    def test_malformed_frames_and_runtime_errors_do_not_end_session(self):
        self.apply.side_effect = [ValueError("旧任期"), RuntimeError("private"), {"epoch": 4, "controller": "neon"}]
        replies = self.session(INIT, READY, b"\xff\n", b"{\n", b"[]\n", rpc(False, "ping"),
                               rpc(1, "unavailable"), tool(2, "dispatch", task="A", worker="node-a"),
                               tool(3, "brief", task="A"), tool(4, "status"))
        self.assertEqual([m["error"]["code"] for m in replies[1:6]],
                         [-32700, -32700, -32600, -32600, -32601])
        self.assertTrue(replies[6]["result"]["isError"])
        self.assertEqual(replies[6]["result"]["content"][0]["text"], "旧任期")
        self.assertEqual(replies[7]["error"]["code"], -32603)
        self.assertNotIn("private", str(replies))
        self.assertEqual(json.loads(replies[8]["result"]["content"][0]["text"])["epoch"], 4)

    def test_long_lived_server_rejects_read_after_handoff(self):
        self.apply.side_effect = [dict(controller="neon", epoch=4), dict(controller="desk", epoch=5, goal="private")]
        _, first, second = self.session(INIT, READY, tool(1, "status"), tool(2, "status"))
        self.assertFalse(first["result"]["isError"])
        self.assertTrue(second["result"]["isError"])
        self.assertNotIn("private", str(second))

    def test_epoch_rejects_bool_zero_and_strings(self):
        for epoch in (True, 0, "4"):
            with self.assertRaises(ValueError):
                serve("db", "p", "c", epoch, inp=io.BytesIO(), out=io.StringIO())
