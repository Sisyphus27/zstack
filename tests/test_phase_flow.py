"""Drive the installed callbacks and the project zipapp, starting without a phase."""
import json
import re
import sys
import unittest

import test_daily as fixture
from test_phase_receipt import add_phase_answer


class PhaseFlow(unittest.TestCase):
    def setUp(self):
        d = self.d = fixture.DailyTests()
        self.addCleanup(d.doCleanups)
        d.setUp()
        d.thread()
        d.cli("configure", extra=("--providers", "codex", "--with-stop", "--apply"))
        d.cli("watch", first=True)
        self.package = d.root / ".zstack/v10.pyz"
        self.original = "先弄清每批货去了哪里，成本以后再说。"
        self.proposal = dict(text="核对批次去向", question="漏记发生在哪一段？",
                             tension="交接漏扫和延迟上传都能造成表面缺件")
        self.before = self.resume()
        self.assertNotIn("phase", self.before["working"])

    def resume(self):
        return self.d.invoke([sys.executable, "-B", str(self.package), "resume"], cwd=self.d.root)

    def begin(self, prompt=None, turn="a"):
        prompt = self.original if prompt is None else prompt
        self.d.current_input(prompt)
        event = self.d.installed_codex(turn_id=turn, prompt=prompt)
        message = event["hookSpecificOutput"]["additionalContext"]
        match = re.search(r"v10\.pyz phase ([a-f0-9]{24})\b", message)
        self.assertIsNotNone(match, message)
        self.ticket = match[1]
        return message

    def command(self, payload, *, reject=False, ticket=None):
        return self.d.invoke([sys.executable, "-B", str(self.package), "phase", ticket or self.ticket],
                             json.dumps(payload).encode(), cwd=self.d.root, code=2 if reject else 0)

    def post(self, turn="a"):
        return self.d.installed_codex(hook_event_name="PostToolUse", turn_id=turn)

    def stop(self, turn="a"):
        return self.d.installed_codex(hook_event_name="Stop", turn_id=turn, stop_hook_active=False,
                                      last_assistant_message="已核对可见记录。")

    def test_research_access_does_not_depend_on_wording(self):
        for i, prompt in enumerate((self.original, "Where do batches disappear? Let's hold off on cost.",
                                     "进度差异如何影响漏扫？后面几轮就盯住这点。", "同意",
                                     "「暂停」是系统的哪个状态？", "把交接这个问题留下来。")):
            with self.subTest(prompt=prompt):
                hint = self.begin(prompt, str(i))
                self.assertNotIn("仅报已证", hint)
                self.assertNotIn("只交方案、取舍与验收条件即停", hint)
                self.assertEqual(self.stop(str(i)), {})
        self.assertEqual(self.before["cursor"], self.resume()["cursor"])

    def test_general_questions_keep_the_research_interface_without_execution_rights(self):
        for i, words in enumerate(("收货方有没有独立的交接凭证？", "等待多久会改变出发选择？",
                                   "数据到了没入库和没到货怎么区分？", "How long does calibration take?")):
            with self.subTest(words=words):
                hint = self.begin(words, str(i))
                self.assertIn("v10.pyz inquiry ", hint)
                self.assertFalse(self.resume()["available"])
        compact = self.begin("现在进度怎么样？", "progress")
        self.assertNotIn("v10.pyz inquiry ", compact)
        self.assertEqual(self.before["cursor"], self.resume()["cursor"])

    def test_exploration_is_a_separate_untrusted_clue_without_history_or_work_changes(self):
        self.begin()
        payload = dict(explore="核对仓库交接点的扫码延迟")
        self.assertEqual(self.command(payload), self.command(payload))
        self.assertNotIn(payload["explore"], json.dumps(self.post(), ensure_ascii=False))
        self.assertEqual(self.stop(), {})
        after = self.resume()
        self.assertEqual(after["working"]["exploration"]["topic"], payload["explore"])
        self.assertEqual(after["working"]["exploration"]["source"],
                         dict(thread="main", run="r", steer=None))
        self.assertFalse(after["working"]["exploration"]["verified"])
        self.assertNotIn("phase", after["working"])
        self.assertEqual(after["cursor"], self.before["cursor"])
        self.assertEqual(after["goal"], self.before["goal"])
        self.assertFalse(after["available"])
        self.assertNotIn(self.original.encode(), self.d.db.read_bytes())
        self.begin("刚才的探索放下，先回到原问题。", "b")
        self.command({"clear": True})
        self.assertNotIn("exploration", self.resume()["working"])

    def test_old_reply_category_cannot_override_a_new_unclassified_question(self):
        self.begin("先给个方案。")
        for i, words in enumerate(("旧版就先不管。另一个待解问题是供应和等待的关系。", "同意")):
            hint = self.begin(words, "new"+str(i))
            self.assertNotIn("只交方案、取舍与验收条件即停",hint)
            self.assertFalse(self.resume()["available"])
        self.assertNotIn("phase",self.resume()["working"])

    def test_proposal_does_not_decide_or_authorize(self):
        self.begin()
        proposed = self.command({"propose": self.proposal})
        self.assertEqual(proposed, self.command({"propose": self.proposal}))
        self.assertEqual(proposed["status"], "pending")
        for value in self.proposal.values():
            self.assertIn(value, proposed["question"])
        self.assertNotIn(self.proposal["text"], json.dumps(self.post(), ensure_ascii=False))
        self.command({"propose": dict(self.proposal, text="另外一个目标")}, reject=True)
        self.assertEqual(self.stop(), {})
        after = self.resume()
        self.assertEqual(after["cursor"], self.before["cursor"])
        self.assertNotIn("phase", after["working"])
        self.assertNotIn("ref", after["request"])

    def test_invalid_or_superseded_input_cannot_record(self):
        self.begin()
        old = self.ticket
        for payload in ({"propose":dict(self.proposal, confirmed=True)}, {"confirm":True},
                        {"propose":dict(self.proposal, tension="")}, {"retire":True}, {"explore":"\na\nb"},
                        {"propose":dict(self.proposal, text="伪造\n确认")}, {"clear":1}, {"explore":" "},
                        {"explore":"a", "propose":self.proposal}, {"explore":"x"*1000}):
            self.command(payload, reject=True)
        self.begin("只问数据，不改方向。", "b")
        self.command({"explore":"old"}, ticket=old, reject=True)
        self.d.current_input("随后又改了")
        self.command({"propose":self.proposal}, reject=True)
        self.assertEqual(self.resume()["cursor"], self.before["cursor"])

    def test_automatic_wake_has_no_direction_ticket(self):
        self.begin()
        with self.d.conn as db:
            db.execute(f"""UPDATE {fixture.P}messages SET payload_json=
                json_set(payload_json,'$.creationSource','mcp','$.createdBy','agent')""")
        resp = self.d.installed_codex(prompt=self.original, turn_id="b")
        self.assertNotIn("v10.pyz phase", json.dumps(resp))
        self.command({"propose":self.proposal}, reject=True)
        self.assertEqual(self.resume()["cursor"], self.before["cursor"])

    def answer(self, draft, choice=0, **kw):
        with self.d.conn as db:
            return add_phase_answer(db,"main",run="r",question=draft["question"],
                                    options=draft["options"],choice=choice,**kw)

    def test_confirmation_roundtrip_concurrent_hooks_and_cold_handoff(self):
        from concurrent.futures import ThreadPoolExecutor
        self.begin()
        self.command(dict(explore="先排查时间戳"))
        draft = self.command(dict(propose=self.proposal))
        source = self.answer(draft)
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda _: self.post(), range(2)))
        self.assertEqual(self.stop(), {})
        current = self.resume()
        self.assertEqual(current["cursor"]["seq"], self.before["cursor"]["seq"]+1)
        self.assertNotIn("exploration", current["working"])
        self.assertEqual(current["working"]["phase"], dict(
            self.proposal,source="user:"+source,seq=current["cursor"]["seq"]))
        self.assertEqual(current["goal"], self.before["goal"])
        self.assertEqual(current["question"], self.before["question"])
        self.assertFalse(current["available"])
        self.assertNotIn("ref",current["request"])
        self.command(dict(propose=self.proposal), reject=True)
        self.d.call("handoff",to="new",reason="换主控")
        fresh = self.resume()
        self.assertEqual(fresh["working"]["phase"],current["working"]["phase"])
        self.assertFalse(fresh["available"])
        self.assertEqual(self.post(), {})

    def test_declined_draft_does_not_change_any_decision(self):
        self.begin()
        self.answer(self.command(dict(propose=self.proposal)),choice=1)
        self.post()
        self.assertEqual(self.stop(), {})
        current = self.resume()
        self.assertEqual(current["cursor"],self.before["cursor"])
        self.assertNotIn("phase",current["working"])

    def test_stop_consumes_native_choice_without_blocking_or_creating_a_grant(self):
        self.begin()
        self.answer(self.command(dict(propose=self.proposal)))
        self.assertEqual(self.stop(), {})
        self.assertEqual(self.stop(), {})
        current = self.resume()
        self.assertEqual(current["cursor"]["seq"],self.before["cursor"]["seq"]+1)
        self.assertEqual(current["working"]["phase"]["question"],self.proposal["question"])
        self.assertFalse(current["available"])

    def test_new_run_approval_and_old_ticket_do_not_reopen_work(self):
        self.begin()
        draft = self.command(dict(propose=self.proposal))
        self.answer(draft,answer_run="next")
        self.d.installed_codex(turn_id="b",prompt=draft["question"]+"\n"+draft["options"][0])
        self.assertEqual(self.resume()["working"]["phase"]["text"],self.proposal["text"])
        self.command(dict(explore="旧输入"),reject=True)

    def test_same_words_without_a_native_confirmation_are_not_a_decision(self):
        self.begin()
        draft = self.command(dict(propose=self.proposal))
        self.begin(draft["question"]+"\n"+draft["options"][0],"fake")
        self.assertNotIn("phase",self.resume()["working"])

    def test_newer_evidence_expires_proposal_and_clue(self):
        self.begin()
        self.command({"explore":"当前线索"})
        draft = self.command(dict(propose=self.proposal))
        updated = self.d.call("update",expected_version=self.before["cursor"],source="new",
                              task="baseline",evidence={"updated":True})
        self.answer(draft)
        self.post()
        result = self.resume()
        self.assertEqual(result["cursor"],updated["cursor"])
        self.assertNotIn("phase",result["working"])
        self.assertNotIn("exploration",result["working"])

    def test_exploration_survives_handoff_but_does_not_replace_confirmed_phase(self):
        old = dict(kind="decision",text="原阶段",source="user:old",impact="local",next="核证",
                   phase=dict(question="先前的问题",tension="尚无依据"))
        self.d.call("record",expected_version=self.before["cursor"],entry=old)
        self.begin()
        self.command(dict(explore="排查运单"))
        self.d.call("handoff",to="new",reason="接续")
        fresh = self.resume()["working"]
        self.assertEqual(fresh["phase"]["text"],old["text"])
        self.assertEqual(fresh["exploration"]["topic"],"排查运单")
        self.assertFalse(fresh["exploration"]["verified"])

    def test_retiring_a_phase_requires_its_own_choice(self):
        old = dict(kind="decision",text="原阶段",source="user:old",impact="local",next="核证",
                   phase=dict(question="先前的问题",tension="尚无依据"))
        self.d.call("record",expected_version=self.before["cursor"],entry=old)
        self.begin("这个阶段已经结束，请更新项目记录。")
        draft = self.command(dict(retire=True))
        self.assertIn("原阶段",draft["question"])
        self.assertEqual(self.resume()["working"]["phase"]["text"],"原阶段")
        self.answer(draft)
        self.post()
        self.assertNotIn("phase",self.resume()["working"])

    def close(self):
        p = fixture.P
        end = "2099-01-01T00:00:04Z"
        with self.d.conn as db:
            db.execute(f"UPDATE {p}runs SET status='completed',completed_at=?",(end,))
            db.execute(f"""INSERT INTO {p}turn_items(thread_id,run_id,ordinal,type,status,payload_json)
                           VALUES('main','r',7,'assistant_message','completed',?)""",
                       (json.dumps(dict(messageId="a",phase="final_answer")),))
            db.execute(f"INSERT INTO {p}messages VALUES('main','r','a','assistant',0,?,?)",
                       (end,json.dumps(dict(text="完成记录核对。"))))

    def test_native_confirmation_goes_through_installed_hook_without_a_watch(self):
        self.begin("两组进度差异先留给下轮。")
        self.answer(self.command({"propose":self.proposal}),live=True)
        self.post()
        self.assertEqual(self.resume()["working"]["phase"]["tension"],self.proposal["tension"])
        self.assertEqual(self.stop(),{})
        self.assertEqual(self.resume()["cursor"]["seq"],self.before["cursor"]["seq"]+1)

    def test_submit_before_native_reply_projection_drops_work_but_not_proposal(self):
        self.begin("请执行第一项")
        self.assertIn("ref", self.resume()["request"])
        draft = self.command({"propose": self.proposal})
        # The submit can arrive while T3 still shows just the opening input.
        for _ in range(2):
            self.d.installed_codex(turn_id="a", prompt="new input not projected yet")
        interim = self.resume()
        self.assertEqual(interim["cursor"], self.before["cursor"])
        self.assertNotIn("ref", interim["request"])
        self.assertNotIn("inquiry", interim["request"])
        self.command({"propose":self.proposal}, reject=True)
        source = self.answer(draft)
        self.post()
        after = self.resume()
        self.assertEqual(after["working"]["phase"]["source"], "user:"+source)
        self.assertEqual(after["cursor"]["seq"], self.before["cursor"]["seq"]+1)
        self.assertNotIn("ref", after["request"])
        self.assertFalse(after["available"])

    def test_early_submit_cannot_accept_a_confirmation_followed_by_a_correction(self):
        self.begin()
        draft = self.command({"propose":self.proposal})
        self.d.installed_codex(turn_id="a", prompt="early")
        self.answer(draft)
        self.d.current_input("新情况，不记这条。")
        self.post()
        self.assertEqual(self.stop(), {})
        self.assertEqual(self.resume()["cursor"], self.before["cursor"])

    def test_projected_answer_before_native_runtime_receipt_cannot_decide_until_joined(self):
        self.begin()
        draft = self.command({"propose":self.proposal})
        self.answer(draft)
        with self.d.conn as db:
            db.execute(f"UPDATE {fixture.P}runtime_requests SET status='pending'")
        self.d.installed_codex(turn_id="a", prompt=draft["question"]+"\n"+draft["options"][0])
        self.assertNotIn("phase",self.resume()["working"])
        with self.d.conn as db:
            db.execute(f"UPDATE {fixture.P}runtime_requests SET status='resolved'")
        self.assertEqual(self.stop(),{})
        self.assertEqual(self.resume()["working"]["phase"]["question"],self.proposal["question"])

    def test_detached_proposal_still_requires_real_receipt_after_completion(self):
        self.begin()
        draft = self.command({"propose":self.proposal})
        self.d.installed_codex(turn_id="a", prompt="not projected")
        self.assertEqual(self.stop(), {})
        self.answer(draft)
        self.close()
        self.assertIn("phase", self.d.cli("watch"))
        self.assertNotIn("phase", self.d.cli("watch"))
        self.assertEqual(self.resume()["cursor"]["seq"], self.before["cursor"]["seq"]+1)

    def test_unverified_submit_followed_by_user_pause_cannot_recover_old_work(self):
        self.begin("请执行第一项")
        draft = self.command({"propose":self.proposal})
        self.d.installed_codex(turn_id="a", prompt="early")
        self.d.current_input("暂停")
        self.d.installed_codex(turn_id="b", prompt="暂停")
        current = self.resume()
        self.assertEqual(current["request"]["mode"], "pause")
        self.assertNotIn("inquiry", current["request"])
        # Even a later replay of the earlier input and card cannot revive the lost context.
        self.d.current_input("请执行第一项")
        self.answer(draft)
        self.post("b")
        self.assertNotIn("phase", self.resume()["working"])
        self.assertFalse(self.resume()["available"])

    def test_watch_recovers_late_native_reply_once_without_promoting_a_note(self):
        self.begin()
        self.answer(self.command({"propose":self.proposal}),live=True)
        note=self.d.call("note",expected_version=self.before["cursor"],
                         entry=dict(finding="尚未核实的模型观点",next="核查原件"))
        self.close()
        self.d.cli("check")
        self.d.cli("probe")
        self.assertEqual(self.resume()["cursor"],note["cursor"])
        self.assertIn("phase",self.d.cli("watch"))
        self.assertNotIn("phase",self.d.cli("watch"))
        after = self.resume()
        self.assertEqual(after["cursor"]["seq"],note["cursor"]["seq"]+1)
        self.assertEqual(after["working"]["phase"]["text"],self.proposal["text"])
        self.assertEqual(after["candidates"][0]["finding"],"尚未核实的模型观点")
        self.assertEqual(after["goal"],self.before["goal"])
        self.assertFalse(after["available"])

    def test_completed_watch_never_replays_a_decision_over_an_intervening_change(self):
        self.begin()
        self.answer(self.command({"propose":self.proposal}),live=True)
        updated = self.d.call("record", expected_version=self.before["cursor"],
                              entry=dict(kind="decision",source="user:later",text="换问题",impact="限定",next="先核实"))
        self.close()
        self.assertNotIn("phase",self.d.cli("watch"))
        self.assertEqual(self.resume()["cursor"],updated["cursor"])
        self.assertNotIn("phase",self.resume()["working"])
