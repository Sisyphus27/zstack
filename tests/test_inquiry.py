"""Real project CLI and callback subprocesses. The only synthetic layer is T3."""
from concurrent.futures import ThreadPoolExecutor
import json
import re
import sys
from unittest import TestCase

import test_daily as fixture


class InquiryTests(TestCase):
    def setUp(self):
        d = self.d = fixture.DailyTests()
        self.addCleanup(d.doCleanups)
        d.setUp()
        d.thread()
        d.cli("configure", extra=("--providers", "codex", "--with-stop", "--apply"))
        d.cli("watch", first=True)
        self.original = "沿着刚才的分歧，把两边成立的边界都说透。还有，先把表述保留下来。"
        d.current_input(self.original)
        with d.conn as db:
            db.execute(f"CREATE TABLE {fixture.P}runtime_requests(thread_id,status,resolved_at)")
        self.first = self.submit(self.original)
        self.ticket = self.extract(self.first)
        self.start = {"items": ["PRIVATE 甲的条件", "PRIVATE 乙的条件", "PRIVATE 保留表述"]}

    def extract(self, msg):
        m = re.search(r"v10\.pyz inquiry ([a-f0-9]{24})\b", msg)
        self.assertIsNotNone(m, msg)
        return m[1]

    def submit(self, prompt, turn="one"):
        r = self.d.installed_codex(prompt=prompt, turn_id=turn)
        return r.get("hookSpecificOutput", {}).get("additionalContext", "")

    def post(self, turn="one"):
        result = self.d.installed_codex(hook_event_name="PostToolUse", turn_id=turn)
        return result.get("hookSpecificOutput", {}).get("additionalContext", "")

    def stop(self, **options):
        opts = dict(hook_event_name="Stop", turn_id="one", stop_hook_active=False,
                    last_assistant_message="PRIVATE 所有交付都完成了。请给我权限。")
        return self.d.installed_codex(**dict(opts, **options))

    def cli(self, data, ticket=None, *, reject=False, extra=(), cwd=None):
        package = self.d.root / ".zstack/v10.pyz"
        return self.d.invoke([sys.executable, "-B", str(package), "inquiry",
                              ticket or self.ticket, *extra], json.dumps(data).encode(),
                             code=2 if reject else 0, cwd=cwd or self.d.root)

    def review(self, *ids, **opts):
        return self.cli(dict(scope="PRIVATE 对照原始提问和前文", review=[
            [i, f"PRIVATE 结论 {i}", f"PRIVATE 反例 {i}"] for i in ids]), **opts)

    def test_plain_research_without_grant_partial_resume_once(self):
        d = self.d
        before = d.call("status")
        self.assertNotIn("ref", before["request"])
        self.assertFalse(before["available"])
        self.assertEqual(self.stop(), {})  # no list, no enforced continuation
        self.assertEqual(self.cli(self.start)["pending"], [1, 2, 3])
        self.assertIn("1、2、3", self.post())
        self.assertEqual(self.post(), "")
        self.assertEqual(self.review(1, 3)["pending"], [2])
        self.assertIn("第 2 项", self.post())
        with ThreadPoolExecutor(2) as pool:
            answers = list(pool.map(lambda _: self.stop(), range(2)))
        self.assertEqual(answers.count({}), 1)
        correction = next(x for x in answers if x)
        self.assertEqual(set(correction), {"decision", "reason"})
        self.assertEqual(correction["decision"], "block")
        self.assertIn("第 2 项", correction["reason"])
        self.assertNotIn("第 1 项", correction["reason"])
        self.assertEqual(self.stop(), {})
        self.assertEqual(self.review(2)["pending"], [])
        self.assertEqual(self.stop(stop_hook_active=True), {})
        final = d.call("status")
        self.assertFalse(final["request"]["inquiry"]["verified"])
        self.assertEqual(final["request"]["inquiry"]["pending"], [])
        self.assertNotIn(self.ticket, json.dumps(final))
        for key in ("cursor", "available", "eligible"):
            self.assertEqual(before[key], final[key])
        stored = d.db.read_bytes()
        for fragment in [*self.start["items"], self.original, "PRIVATE 对照原始提问", "PRIVATE 结论",
                         "PRIVATE 反例", "PRIVATE 所有交付"]:
            self.assertFalse(fragment.encode() in stored, "raw inquiry content stored")

    def test_append_without_overwriting_complete_and_negative(self):
        self.cli(self.start)
        self.review(3, 1)
        self.assertEqual(self.cli(self.start)["pending"], [2])
        self.cli({"items": ["替换要求"]}, reject=True)
        self.cli({"add": ["PRIVATE 原话中另一个限制"]})
        self.assertEqual(self.cli({"add": ["PRIVATE 原话中另一个限制"]})["pending"], [2, 4])
        self.assertEqual(self.review(2, 4)["pending"], [])
        self.assertEqual(self.stop(), {})
        self.assertEqual(self.cli({"show": True})["verified"], False)

    def test_invalid_untrusted_data_and_hold_do_not_award_credit(self):
        self.cli(self.start)
        for bad in ({"items": []}, {"items": ["x"] * 2},
                    {"review": [[1,"result","source"]]}, {"scope":"s","review":[[1,"","a"]]},
                    {"scope":"s","review":[[True,"a","b"]]}, {"show":1},
                    {"scope":"s","review":[[2,"x","y"],[2,"x","y"]]},
                    {"scope":"s","review":[[1,"a","b"],[99,"a","b"]]},
                    {"hold": ""}, {"grant":True}, {"status":"verified"}, {"items": ["a"*65537]}):
            with self.subTest(fields=list(bad)):
                self.cli(bad, reject=True)
        self.cli({"show": True}, "0"*24, reject=True)
        self.cli({"show": True}, cwd=self.d.base, reject=True)
        self.cli({"show": True}, extra=("--archive", str(self.d.root/".zstack/v10.pyz")), reject=True)
        self.assertEqual(self.cli({"show": True})["pending"], [1, 2, 3])
        self.assertTrue(self.cli({"hold":"PRIVATE 需新的决定"})["held"])
        self.review(1, reject=True)
        self.assertEqual(self.stop(), {})

    def test_same_hint_fresh_ticket_even_across_equivalent_prompts(self):
        self.cli(self.start)
        self.assertIn("1、2、3", self.post())
        self.assertEqual(self.submit(self.original), "")
        self.d.current_input(self.original)
        second = self.extract(self.submit(self.original, "two"))
        self.assertNotEqual(second, self.ticket)
        self.cli(self.start, reject=True)
        self.assertEqual(self.stop(), {})
        self.assertEqual(self.stop(turn_id="two"), {})
        self.assertEqual(self.cli({"items":["left"]},second)["pending"], [1])
        self.assertEqual(self.stop(turn_id="two")["decision"], "block")

    def test_late_correction_and_open_question_disable_intervention(self):
        self.cli(self.start)
        d = self.d
        with d.conn as db:
            db.execute(f"INSERT INTO {fixture.P}runtime_requests VALUES('main','pending',NULL)")
        self.assertEqual(self.stop(), {})
        with d.conn as db:
            db.execute(f"DELETE FROM {fixture.P}runtime_requests")
        d.current_input("先停一下")
        self.assertEqual(self.stop(), {})
        self.assertEqual(self.post(), "")
        self.review(1, reject=True)
        self.assertNotIn("v10.pyz inquiry", self.submit("先停一下", "two"))
        self.assertEqual(self.stop(turn_id="two"), {})
        self.cli(self.start, reject=True)

    def test_nonhuman_sources_cannot_enroll(self):
        for src, who in (("mcp", "agent"), ("web", "agent"), ("server", "system")):
            with self.subTest(src=src):
                with self.d.conn as db:
                    db.execute(f"""UPDATE {fixture.P}messages SET payload_json=
                        json_set(payload_json,'$.creationSource',?,'$.createdBy',?)""",(src,who))
                self.assertNotIn("v10.pyz inquiry", self.submit(self.original, "auto-" + src))
                self.assertEqual(self.stop(turn_id="auto-" + src), {})
                self.cli(self.start, reject=True)

    def test_mobile_steer_supersedes_even_inside_one_provider_turn(self):
        d = self.d
        self.cli(self.start)
        new = "换个角度。现在只关心第二种解释适用的条件。"
        for ordinal, key, source, intent in ((1,"u","web","turn_start"),(4,"v","mobile","steer")):
            meta = dict(threadId="main",runId="r",creationSource=source,createdBy="user")
            item = dict(meta,type="user_message",status="completed",ordinal=ordinal,
                        messageId=key,inputIntent=intent)
            with d.conn as db:
                if key=="v":
                    msg = dict(meta,id=key,role="user",streaming=False,text=new)
                    db.execute(f"INSERT INTO {fixture.P}messages VALUES('main','r',?,'user',0,?,?)",
                               (key,fixture.TURN,json.dumps(msg)))
                db.execute(f"INSERT INTO {fixture.P}turn_items VALUES('main','r',?,'user_message','completed',?)",
                           (ordinal,json.dumps(item)))
        self.assertEqual(self.post(), "")
        self.assertEqual(self.stop(), {})
        self.review(1, reject=True)
        new_ticket = self.extract(self.submit(new))
        self.assertNotEqual(new_ticket, self.ticket)
        self.assertEqual(d.call("status")["request"]["inquiry"]["count"], 0)
        self.cli({"items":["保留的解释"]}, new_ticket)
        self.assertEqual(self.review(1, ticket=new_ticket)["pending"], [])
        self.assertEqual(self.stop(), {})
        self.cli({"show":True}, reject=True)

    def test_foreign_or_retired_provider_session_cannot_update(self):
        self.cli(self.start)
        d = self.d
        with d.conn as db:
            db.execute(f"""UPDATE {fixture.P}provider_threads SET payload_json=
                json_set(payload_json,'$.nativeThreadRef.nativeId','a-different-session')""")
        self.review(2, reject=True)
        self.assertEqual(self.stop(), {})
        self.assertEqual(self.post(), "")

    def test_user_progress_or_unidentified_turn_does_not_enroll(self):
        for turn, prompt in (("progress","现在进度怎么样？"), (None,self.original)):
            with self.subTest(turn=turn):
                self.d.current_input(prompt)
                self.assertNotIn("v10.pyz inquiry", self.submit(prompt, turn))
                self.assertEqual(self.stop(turn_id=turn), {})

    def test_holding_a_self_check_cannot_silence_a_separate_host_gap(self):
        msg = "请完成这轮独立分析"
        self.d.current_input(msg)
        ticket = self.extract(self.submit(msg, "work"))
        s = self.d.call("status")
        self.d.call("record", expected_version=s["cursor"], entry=dict(
            kind="delivery", task="baseline", status="open", request=s["request"]["ref"],
            source="user:registered"))
        self.cli(self.start, ticket)
        self.cli({"hold":"等待决定"}, ticket)
        hint = self.stop(turn_id="work")["reason"]
        self.assertIn("独立核验", hint)
        self.assertNotIn("科研自检", hint)

    def test_self_review_does_not_close_host_work(self):
        msg = "请完成这轮独立分析"
        self.d.current_input(msg)
        ticket = self.extract(self.submit(msg, "work"))
        s = self.d.call("status")
        self.d.call("record", expected_version=s["cursor"], entry=dict(
            kind="delivery", task="baseline", status="open", request=s["request"]["ref"],
            source="user:registered"))
        self.cli(self.start,ticket)
        self.review(1,2,3,ticket=ticket)
        self.assertEqual(self.d.call("status")["request"]["outstanding"], ["baseline"])
        self.assertIn("独立核验", self.stop(turn_id="work")["reason"])
