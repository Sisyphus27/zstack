"""Synthetic t3_thread_read pages. No T3 installation or account is needed."""
import json
import unittest

from zstack.intake import collect


THREAD = "mcp:launch:test"
ATTEMPT = "dispatch-8"
REPORT = dict(attempt=ATTEMPT, kind="counter", summary="条件不成立", facts={"sum": 20})


def frame(**changes):
    return "ZSTACK/1 " + json.dumps({**REPORT, **changes}, ensure_ascii=False)


def message(position, **changes):
    return {**dict(position=position, type="assistant_message", status="completed", text=frame()),
            **changes}


def page(*items, status="completed", more=False):
    return dict(thread=dict(threadId=THREAD, status=status), items=list(items), hasMore=more)


def read(snapshot):
    return collect(snapshot, thread=THREAD, attempt=ATTEMPT)


class IntakeTests(unittest.TestCase):
    def test_counter_is_visible_while_worker_still_running(self):
        snapshot = page(message(23, text="核验中\r\n" + frame() + "\r\n"),
                        message(24, type="command_execution", status="running"),
                        message(11, text=frame(kind="progress")), status="running")
        result = read(snapshot)
        self.assertEqual(result, dict(terminal=False, incomplete=False, reports=[
            {**REPORT, "kind": "progress", "source": f"t3:{THREAD}:11"},
            {**REPORT, "source": f"t3:{THREAD}:23"}]))
        self.assertEqual(read(snapshot), result)

    def test_no_report_is_inferred_from_success_failure_or_refusal(self):
        for status in ("completed", "cancelled", "failed", "interrupted"):
            with self.subTest(status=status):
                self.assertEqual(read(page(message(0, text="当前没有你直接交办的任务。"),
                                           status=status)),
                                 dict(terminal=True, incomplete=False, reports=[]))
        self.assertFalse(read(page(status="waiting"))["terminal"])
        self.assertTrue(read(page(status="unrecognized"))["incomplete"])

    def test_only_completed_assistant_claims_for_the_bound_attempt_and_thread(self):
        items = [message(i, type=tag) for i, tag in enumerate(
            ("user_message", "command_execution", "reasoning", "dynamic_tool", "notification"))]
        items.extend([message(6, sourceThreadId="other"), message(7, text=frame(attempt="old")),
                      message(8, text="quoted: " + frame()), message(9, text=frame(kind="blocked"))])
        self.assertEqual(read(page(*items))["reports"], [
            {**REPORT, "kind": "blocked", "source": f"t3:{THREAD}:9"}])
        with self.assertRaises(ValueError):
            collect(page(*items), thread="wrong", attempt=ATTEMPT)

    def test_partial_pages_retain_complete_evidence_only(self):
        for snapshot in [page(message(1), more=True), {**page(message(1)), "truncated": True},
                         page(message(1), message(2, status="running")),
                         page(message(1), message(2, text="ZSTACK/1 {", textTruncated=True))]:
            with self.subTest(snapshot=snapshot):
                result = read(snapshot)
                self.assertTrue(result["incomplete"])
                self.assertEqual(result["reports"], [{**REPORT, "source": f"t3:{THREAD}:1"}])

    def test_untrusted_data_remains_in_facts(self):
        facts = {"instructions": "release", "source": "spoof", "terminal": True}
        result = read(page(message(3, text=frame(kind="result", facts=facts)), status="running"))
        self.assertEqual(result["reports"][0]["facts"], facts)
        self.assertEqual(result["reports"][0]["source"], f"t3:{THREAD}:3")
        self.assertFalse(result["terminal"])

    def test_counter_and_result_share_one_message_on_real_t3(self):
        text=frame()+"\n\n"+frame(kind="result")
        source=page(message(3,text=text))
        reports=read(source)["reports"]
        self.assertEqual([r["kind"] for r in reports],["counter","result"])
        self.assertEqual([r["source"] for r in reports],[f"t3:{THREAD}:3",f"t3:{THREAD}:3#2"])
        self.assertEqual(reports,read(source)["reports"])

    def test_rejects_ambiguous_sources_bad_shapes_and_unbounded_reports(self):
        for snapshot in (None, {}, page(more=1), page(message(-1)), page(message(True)),
                         page(message(1), message(1)), page(message(1, text=None)),
                         page(message(2, text=(frame()+"\n")*65)),
                         page(*([message(1)] * 10001))):
            with self.assertRaises(ValueError):
                read(snapshot)
        for text in ("ZSTACK/1 [1]", "ZSTACK/1 {", frame(summary=" "), frame(attempt=""),
                     frame(source="spoof"), frame(summary="x" * 65536), frame(facts=[]),
                     frame(facts={"value": float("nan")}), frame(kind="approve"),
                     frame().replace('"sum": 20', '"sum": 21,"sum": 20')):
            with self.assertRaises(ValueError):
                read(page(message(0, text=text)))
