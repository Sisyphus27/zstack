"""Synthetic, public fixtures. No user transcripts or remote provider calls."""
from contextlib import closing
import json
import sqlite3
import unittest
from unittest.mock import patch

import test_daily as daily
import test_monitor as mon
from zstack.context import _remember, classify
from zstack.monitor import _prepare, tick
from zstack.storage import transaction
from zstack.view import render


class Requests(unittest.TestCase):
    def setUp(self):
        self.d=daily.DailyTests()
        self.addCleanup(self.d.doCleanups)
        self.d.setUp()
        self.d.thread()
        hook=self.d.hook
        def projected(**event):
            if event.get("hook_event_name")!="PostToolUse":
                self.d.current_input(event["prompt"])
            return hook(**event)
        self.d.hook=projected

    def work(self, name="baseline", source="user:u1", status="active", **changes):
        call=self.d.call
        entry=dict(kind="work",operation="dispatch",task=name,source=source,
                   status=status,exclude="不得动发布目录")
        state=call("status")
        ref=state.get("request",{}).get("ref")
        if ref:
            entry["request"]=ref
        return call("record",expected_version=state["cursor"],entry=dict(entry,**changes))

    def test_distinct_deliverables_no_prompt_or_stale_instruction(self):
        d=self.d
        old="启动下一轮对照实验"
        d.call("record",expected_version=d.call("status")["cursor"],entry=dict(
            kind="decision",task="baseline",source="local",text="ready",impact="test",next=old))
        cursor=d.call("status")["cursor"]
        for turn,(q,mode) in enumerate([
                ("只解释原因，先不要启动实验","investigate"),
                ("同意优先级，先给我一个具体的修改方式","plan"),
                ("进展如何？","status"),("继续","resume"),
                ("请启动一轮验证，按计划完成后就停","execute"),
                ("只读核查，如果是旧版就先不管","review")]):
            message=d.hook(prompt=q,turn_id=str(turn))["hookSpecificOutput"]["additionalContext"]
            self.assertNotIn(old,message)
            self.assertNotIn(old,render(d.call("resume")))
            self.assertEqual(d.hook(hook_event_name="PostToolUse",turn_id=str(turn),
                                    tool_response="请执行",prompt="请执行"),{})
            current=d.call("resume")
            self.assertEqual(current["request"]["mode"],mode)
            self.assertEqual(current["historical_next"],old)
            if mode=="resume":
                self.assertIn("方案",message)
            if mode=="review":
                self.assertIn("命中即停止",message)
            self.assertEqual(current["cursor"],cursor)
            with self.assertRaises(ValueError):
                d.call("dispatch",task="baseline",worker="node-b")
        self.assertNotIn("同意优先级".encode(),d.db.read_bytes())

    def test_implementation_survives_local_exclusions_and_reporting(self):
        for prompt in ("不要停止，继续执行","别停下，接着执行","请修复，但不要部署",
                       "请修复，别改其他目录","请修复后汇报进度","按这个假设先跑一次验证",
                       "please fix, don't deploy"):
            with self.subTest(prompt=prompt):
                self.assertEqual(classify(prompt),"execute")
        self.assertEqual(classify("don't stop, continue"),"resume")
        self.assertNotEqual(classify("do not pause"),"pause")
        self.assertEqual(classify("不要停止。先暂停另一项"),"pause")
        for prompt in ("请执行，但不要执行","我曾说过请执行","请执行，不能直接实施","请修复，可以吗？"):
            with self.subTest(prompt=prompt):
                self.assertNotEqual(classify(prompt),"execute")

    def test_question_read_only_and_compound_imperative_boundaries(self):
        for prompt,mode in (("部署进度如何","status"),
                            ("修完了没有，只汇报进度","status"),
                            ("执行前，先别动代码，只解释原因","investigate"),
                            ("修完汇报进度","execute"),
                            ("修复但别部署","execute")):
            with self.subTest(prompt=prompt):
                self.assertEqual(classify(prompt),mode)
                self.d.hook(prompt=prompt,turn_id=mode+prompt)
                request=self.d.call("status")["request"]
                self.assertEqual(request["mode"],mode)
                self.assertEqual("ref" in request,mode=="execute")
        self.d.hook(prompt="请执行第一步",turn_id="grant-before-status")
        self.work(source="user:grant-before-status")
        self.d.hook(prompt="修完了没有，只汇报进度",turn_id="ask-completion-status")
        self.assertFalse(self.d.call("status")["available"])
        self.d.hook(prompt="继续",turn_id="resume-after-completion-status")
        self.assertEqual(self.d.call("status")["available"],["baseline"])

    def test_directives_are_not_names_or_intermediate_steps(self):
        for prompt in ("请验证 Stop 回调。", "那你先验证一下，T3 上的 Codex 能不能正常使用这个 Stop 回调。",
                       "请验证数据表是否完整。", "请测试程序能否正常读取配置。",
                       "请测试 pause 事件。", "请修改 stop.py", "please fix Stop hook",
                       "我想搞清楚引入新预测信号究竟值不值得，帮我把这项分析做完。",
                       "先分析误差，再把分仓决策做完，并核对结果。",
                       "先核对观测单位，然后完成分组验证", "先判断原因，再修复并验证，别部署",
                       "那你就直接开始改吧，改完之后做一次完整的端到端测试。我还想知道之前的能力借鉴过来了吗"):
            with self.subTest(prompt=prompt):
                self.assertEqual(classify(prompt),"execute")
        for prompt in ("stop", "please stop now", "pause the run", "先暂停", "先停一下",
                       "stop processing the data", "请现在 stop working", "这项工作先停",
                       "请执行。Stop!", "请修复，先停止", "请 stop 这个任务"):
            with self.subTest(prompt=prompt):
                self.assertEqual(classify(prompt),"pause")
        for prompt in ("Stop hook 怎么工作？", "解释 pause 的语义", "stop.py 的用途是什么",
                       "停止按钮有什么用？", "研究一下什么条件会使执行停止。",
                       "请说明 Stop 回调", "Stop 回调触发了吗？", "how does stop work?"):
            with self.subTest(prompt=prompt):
                self.assertNotIn(classify(prompt), ("pause","execute"))
        for prompt in ("先分析误差，再决定是否部署", "先分析，再把模型改好可以吗？",
                       "他说，帮我把这项分析做完", "我想知道，如果可行，再执行",
                       "先分析，如果合适再执行", "先分析，再做方案，等我批准",
                       "我举个例子，先分析，再执行", "我想知道你说过，帮我把这项分析做完",
                       "我想举一个例子，帮我执行程序", "我想转述原话，帮我修改文件",
                       "请执行。先别执行", "只分析误差，帮我把这项分析做完",
                       "请部署，能不能？", "请先验证，可以吗？", "请验证是否部署？", "请部署 app.py 吗？",
                       "先分析以前说过的建议，再验证", "先分析，再看要不要做"):
            with self.subTest(prompt=prompt):
                self.assertNotEqual(classify(prompt),"execute")
        self.assertEqual(classify("目标改成只核对可行性，先不要做后续实验。"),"investigate")
        self.assertEqual(classify("请你先分析误差，再做完核对。"),"execute")
        self.assertEqual(classify("请验证停止回调。"),"execute")

    def test_investigation_does_not_stop_at_the_first_finding(self):
        reply=self.d.hook(prompt="帮我分析未来需求输入应该是什么",turn_id="analysis")
        guidance=reply["hookSpecificOutput"]["additionalContext"]
        self.assertIn("只读",guidance)
        self.assertNotIn("建议即停",guidance)
        self.assertIn("本轮",guidance)
        self.assertIn("references/research.md",guidance)
        self.assertFalse(self.d.call("status")["available"])
        for n,q in enumerate(("进度怎么样","请暂停")):
            message=self.d.hook(prompt=q,turn_id="short"+str(n))
            self.assertNotIn("references/research.md",message["hookSpecificOutput"]["additionalContext"])

    def test_plan_update_keeps_callback_work_gate_until_new_enrollment(self):
        d=self.d
        self.assertTrue(d.hook(prompt="先暂停",turn_id="paused"))
        old=d.call("status")
        self.assertEqual(old["request"]["mode"],"pause")
        self.assertNotIn("work",old)
        updated=d.update_plan()
        self.assertEqual((updated["epoch"],updated["revision"]),(2,2))
        d.actor["epoch"]=2
        with self.assertRaisesRegex(ValueError,"work boundary"):
            d.call("dispatch",task="baseline",worker="node-b")
        request=d.call("status")["request"]
        self.assertEqual((request["mode"],request["deliverable"]),("resume","unknown"))
        self.assertNotIn("ref",request)
        with self.assertRaisesRegex(ValueError,"no current implementation request"):
            self.work()

        binding=_prepare(d.db,d.actor,d.root,"main",d.t3,None)
        tick(d.db,binding)
        self.assertTrue(d.hook(prompt="请执行第一步",turn_id="new-work",epoch=2,revision=2))
        self.assertIn("ref",d.call("status")["request"])
        with self.assertRaisesRegex(ValueError,"work boundary"):
            d.call("dispatch",task="baseline",worker="node-b")
        self.work(source="user:new-work")
        self.assertTrue(d.call("dispatch",task="baseline",worker="node-b")["created"])

    def test_completed_automatic_wake_keeps_formal_next_and_closes_gate(self):
        d=self.d
        d.cli("watch",first=True)
        d.hook(prompt="请执行第一项",turn_id="first")
        self.work()
        plan_next="核对正式决策的样本范围"
        d.call("record",expected_version=d.call("status")["cursor"],entry=dict(
            kind="decision",source="local",text="保留同批样例",impact="固定口径",next=plan_next))
        live=self.invocation("请执行第一项","automatic")
        self.assertIn("自动回传",live["next"])
        self.assertFalse(live["available"])
        with d.conn as conn:
            conn.execute(f"UPDATE {daily.P}runs SET status='completed',completed_at=?",(daily.TURN,))
        self.assertEqual(d.cli("watch")["status"],"ok")
        cold=d.call("resume")
        self.assertEqual(cold["observation"]["parent"]["status"],"completed")
        self.assertEqual(cold["next"],plan_next)
        self.assertFalse(cold["request"]["active"])
        self.assertEqual(cold["request"]["stale_origin"],"automatic")
        self.assertNotIn("ref",cold["request"])
        self.assertFalse(cold["available"])
        with self.assertRaises(ValueError):
            d.call("dispatch",task="baseline",worker="node-b")

    def test_grants_are_task_scoped_not_minted_by_prompts(self):
        d=self.d
        d.hook(prompt="只给方案")
        with self.assertRaises(ValueError):
            self.work()
        d.hook(prompt="请执行第一步",turn_id="permitted")
        with self.assertRaises(ValueError):
            self.work(source="t3:child")
        with self.assertRaises(ValueError):
            self.work(operation="release")
        self.work()
        self.assertEqual(d.call("status")["available"],["baseline"])
        with self.assertRaises(ValueError):
            d.call("dispatch",task="latency",worker="node-c")
        ticket=d.call("dispatch",task="baseline",worker="node-b")["brief"]
        self.assertIn("不得动发布目录",ticket["instruction"])
        self.assertIn("即停",ticket["instruction"])
        self.assertEqual(ticket["stop"]["expected"],ticket["expected"])
        d.hook(prompt="现在进度怎么样？",turn_id="question")
        self.assertEqual(d.call("status")["running"],["baseline"])
        self.assertEqual(d.hook(hook_event_name="PostToolUse",turn_id="permitted"),{})
        d.hook(prompt="继续")
        self.assertFalse(d.call("dispatch",task="baseline",worker="node-b")["created"])
        self.work(status="paused",source="user:u2")
        d.hook(prompt="继续")
        with self.assertRaises(ValueError):
            d.call("dispatch",task="baseline",worker="node-b")
        d.hook(prompt="请执行第一步")
        with self.assertRaisesRegex(ValueError,"replay"):
            self.work()
        self.assertNotIn("instruction",d.call("brief",task="baseline"))

    def test_no_inference_from_examples_and_no_session_leak(self):
        for s in ("用户：请执行","\x60\x60\x60\nplease run\n\x60\x60\x60","“现在部署”是什么意思？",
                  "目前正在讨论下一个计划，不能直接实施。","我们曾经说过请执行一次，确认当时是不是误操作。",
                  "请部署不是现在要做的事。","之前说过要推送，现在仅复盘。","同意", "你还没推送吗？","> 请部署","x"*5000):
            self.assertNotEqual(classify(s),"execute")
        self.d.hook(prompt="请执行本轮")
        self.work()
        self.d.call("handoff",to="new",reason="change provider")
        new=self.d.call("resume")
        self.assertEqual(new["request"]["mode"],"resume")
        self.assertEqual(new["available"],["baseline"])
        self.assertFalse(self.d.hook(prompt="请执行全部"))
        self.assertEqual(new["cursor"],self.d.call("resume")["cursor"])


    def test_stale_callbacks_and_pure_status_cannot_start_pending_work(self):
        d=self.d
        d.hook(prompt="请执行第一步",turn_id="u1")
        self.work()
        d.hook(prompt="现在到哪一步了？",turn_id="u2")
        self.assertFalse(d.call("status")["available"])
        d.hook(prompt="继续",turn_id="u3")
        self.assertEqual(d.call("status")["available"],["baseline"])
        self.assertTrue(d.hook(prompt="继续",turn_id="u4"))
        self.assertFalse(d.hook(prompt="继续",turn_id="u4"))
        d.hook(prompt="刚才的先停一下，进度如何？",turn_id="u5")
        self.assertFalse(d.hook(prompt="请执行第一步",turn_id="u1"))
        self.assertEqual(d.call("status")["request"]["mode"],"pause")
        for turn,q in enumerate(("继续","进度如何","继续","先给方案","继续",
                "请把修改的思路先讲清楚，其他的之后再说。","我在纠结要不要直接提交，先帮我分析一下。",
                "现在执行另外一项操作")):
            d.hook(prompt=q,turn_id="other-"+str(turn))
            self.assertFalse(d.call("status")["available"])
            with self.assertRaises(ValueError):
                d.call("dispatch",task="baseline",worker="node-b")
        self.work(name="latency",source="user:new")
        self.assertEqual(d.call("status")["available"],["latency"])
        d.hook(prompt="先暂停")
        d.call("handoff",to="second",reason="switch")
        self.assertFalse(d.call("resume")["available"])

    def test_new_user_boundary_invalidates_admin_read_even_when_cursor_did_not_move(self):
        d=self.d
        d.hook(prompt="现在执行第一项",turn_id="1")
        first=d.call("status")
        d.hook(prompt="现在执行第二项",turn_id="2")
        self.assertEqual(first["cursor"],d.call("status")["cursor"])
        with self.assertRaisesRegex(ValueError,"changed request"):
            self.work(request=first["request"]["ref"])
        self.assertFalse(d.call("status")["available"])

    def invocation(self, raw, origin, *, turn=None, steer=None):
        # Two real inputs can arrive before the next observation poll.
        state=self.d.call("status")
        provider="codex" if turn else "antigravity"
        ident=(state["project"],state["epoch"],provider,"native-session")
        event=dict(prompt=raw,turn_id=turn) if turn else dict(lastUserInput=raw)
        name="UserPromptSubmit" if turn else "PreInvocation"
        with transaction(self.d.db) as conn:
            _remember(conn,state,ident,event,name,"cached-run",origin=origin,steer=steer)
        return self.d.call("status")

    def test_verified_steer_replaces_only_earlier_input_of_current_turn(self):
        def request(text, ordinal=None, turn="same"):
            return self.invocation(text,"user",turn=turn,steer=ordinal)["request"]
        self.assertIn("ref",request("请执行"))
        self.assertEqual(request("先暂停",5)["mode"],"pause")
        self.assertEqual(request("请执行")["mode"],"pause")
        self.assertNotIn("ref",request("请执行",4))
        ref=request("请执行第二项",6)["ref"]
        self.assertEqual(request("请执行第二项",6)["ref"],ref)
        self.assertEqual(request("先暂停",turn="later")["mode"],"pause")
        self.assertEqual(request("请执行",7)["mode"],"pause")

    def test_exclusions_and_read_only_survive_interruptions_and_resume(self):
        self.d.hook(prompt="只读核查，如果是旧版就先不管",turn_id="review")
        self.d.hook(prompt="现在进度如何",turn_id="progress")
        self.assertIn("命中即停止",self.d.call("status")["request"]["stop"])
        for raw,origin,mode in (("请执行","automatic","automatic"),
                                ("请执行","unknown","unknown"),
                                ("同意选项 A","user","unknown"),
                                ("继续","user","resume")):
            request=self.invocation(raw,origin)["request"]
            self.assertEqual((request["mode"],request["deliverable"]),(mode,"review"))
            self.assertIn("命中即停止",request["stop"])
            self.assertIn("只读审查",request["stop"])
            self.assertNotIn("ref",request)
        self.assertNotIn("命中即停止",self.invocation("请给新方案","user")["request"]["stop"])

    def test_superseded_seed_shows_current_scope_in_non_resume_callback(self):
        d=self.d
        with transaction(d.db) as conn:
            conn.execute("DELETE FROM events WHERE kind='baseline'")
        note=dict(kind="decision",source="local",text="以新数据定义为准",impact="转向",next="核对新来源")
        d.call("record",expected_version=d.call("status")["cursor"],entry=dict(note,task="baseline"))
        d.hook(prompt="进度如何",turn_id="task-only")
        self.assertFalse(d.call("resume")["working"]["plan_superseded"])
        d.call("record",expected_version=d.call("status")["cursor"],entry=note)
        self.assertFalse(d.call("resume")["working"]["plan_superseded"])
        d.call("focus",topic="转向当前主要问题")
        message=d.hook(prompt="进度如何",turn_id="whole-project")["hookSpecificOutput"]["additionalContext"]
        view=d.call("resume",original_task="baseline")
        for current in (message,render(view)):
            self.assertIn("转向当前主要问题",current)
            self.assertIn("以新数据定义为准",current)
        self.assertNotIn(view["question"],message)
        self.assertTrue(view["working"]["plan_superseded"])
        self.assertFalse(view["working"]["branches"])
        d.call("record",expected_version=view["cursor"],entry=dict(note,kind="question"))
        state=d.call("status")
        d.call("record",expected_version=state["cursor"],entry=dict(
            note,kind="resolve",target=state["decisions_needed"][0]["seq"],text="单独问题已核实"))
        self.assertEqual(d.call("resume")["working"]["latest_project_decision"]["text"],note["text"])

    def test_resolving_project_question_keeps_original_plan_in_callback(self):
        d=self.d
        with transaction(d.db) as conn:
            conn.execute("DELETE FROM events WHERE kind='baseline'")
        d.call("focus",topic="核对原计划的输入")
        note=dict(source="local",impact="原计划不变",next="沿原计划核对")
        d.call("record",expected_version=d.call("status")["cursor"],entry=dict(
            note,kind="question",text="输入是否已准备好？"))
        state=d.call("status")
        target=state["decisions_needed"][0]["seq"]
        d.call("record",expected_version=state["cursor"],entry=dict(
            note,kind="resolve",target=target,text="输入已经准备好"))
        message=d.hook(prompt="进度如何",turn_id="resolved")["hookSpecificOutput"]["additionalContext"]
        view=d.call("resume")
        self.assertEqual(view["revision"],1)
        self.assertIsNone(view["evidence_version"])
        self.assertFalse(view["decisions_needed"])
        self.assertFalse(view["working"]["plan_superseded"])
        self.assertIn("问题　"+view["question"],message)
        self.assertNotIn("全项目决策",message)

    def test_no_turn_id_never_reuses_authorization_from_cached_run(self):
        for origin,task in ((None,"baseline"),("user","latency")):
            first=self.invocation("现在执行第一项",origin)["request"]
            self.work(name=task,source="user:"+task)
            second=self.invocation("现在执行第二项",origin)
            self.assertNotEqual(first["ref"],second["request"]["ref"])
            self.assertFalse(second["available"])
            with self.assertRaisesRegex(ValueError,"changed request"):
                self.work(name=task,source="user:other",request=first["ref"])
            with self.assertRaises(ValueError):
                self.d.call("dispatch",task=task,worker="node-b" if task=="baseline" else "node-c")

    def test_automatic_or_ambiguous_inputs_do_not_reactivate_work(self):
        for i,(origin,raw) in enumerate((("automatic","请执行第一项"),
                                         ("unknown","继续"),("user",None))):
            turn="input-"+str(i)
            first=self.invocation("请执行第一项","user",turn=turn)
            self.work(source="user:"+turn)
            duplicate=self.invocation("请执行第一项","user",turn=turn)
            self.assertEqual(first["request"]["ref"],duplicate["request"]["ref"])
            self.assertEqual(duplicate["available"],["baseline"])
            # A wake can echo both the old text and the old provider turn.
            wake=self.invocation(raw,origin,turn=turn if origin!="user" else None)
            self.assertNotIn("ref",wake["request"])
            self.assertFalse(wake["available"])
            self.assertFalse(self.invocation("请执行第一项","user",turn=turn)["available"])
            self.assertFalse(self.invocation("继续","user")["available"])
        self.d.call("handoff",to="next",reason="switch")
        self.assertFalse(self.d.call("resume")["available"])

    def test_amend_only_expires_affected_work(self):
        d=self.d
        d.hook(prompt="现在执行两步")
        self.work()
        self.work(name="latency")
        import copy
        plan=copy.deepcopy(daily.PLAN)
        plan["tasks"][1]["inputs"]={"file":"v2"}
        d.call("amend",plan=plan,expected_version=d.call("status")["cursor"],reason="new input")
        state=d.call("resume")
        self.assertEqual(state["work"]["baseline"]["status"],"expired")
        self.assertEqual(state["available"],["latency"])
        self.assertTrue(d.call("dispatch",task="latency",worker="node-c")["created"])


class Provenance(unittest.TestCase):
    def setUp(self):
        self.m=mon.MonitorTests()
        self.addCleanup(self.m.doCleanups)
        self.m.setUp()
        self.original="## Heading\n"+"a"*1300
        self.m.turn(1,self.original)
        self.poll()

    def poll(self):
        return tick(self.m.ledger,self.m.binding)

    def replace(self,text):
        with self.m.db as db:
            db.execute(f"UPDATE {mon.P}messages SET payload_json=?",(json.dumps(dict(text=text)),))

    def test_full_source_change_beyond_excerpt_is_detected(self):
        self.replace(self.original+"x")
        self.assertEqual(self.poll()["status"],"degraded")
        self.replace("    code")
        self.assertEqual(self.poll()["status"],"degraded")

    def test_new_display_preserves_bytes_and_legacy_unknown_identity(self):
        with closing(sqlite3.connect(self.m.ledger)) as db:
            before=db.execute("select body from z_turns").fetchone()
            with patch("zstack.observe._display",return_value=(2,"Other heading")):
                self.assertEqual(self.poll()["status"],"ok")
            self.assertEqual(self.m.call("resume")["discussion_excerpts"][0]["text"],"Other heading")
            self.assertEqual(before,db.execute("select body from z_turns").fetchone())
            db.execute("DROP TABLE z_turn_sources")
            self.m.call("resume")
            self.assertIsNone(db.execute("select 1 from sqlite_master where name='z_turn_sources'").fetchone())
            self.assertEqual(self.poll()["captured"],0)
            self.assertEqual(db.execute("select count(*) from z_turn_sources").fetchone()[0],0)

    def test_status_plan_pause_and_replay_cannot_start_already_issued_order(self):
        from types import SimpleNamespace
        from zstack.context import respond
        from zstack.executor import execute
        from zstack.local_t3 import snapshot
        m=self.m
        ticket=m.child()
        tick(m.ledger,m.binding,ingest=True)
        m.call("verify",source="raw",facts={"same_input":True},**ticket)
        args=SimpleNamespace(directory=m.root,db=m.ledger,parent="main",provider="codex",
                             session="root",**mon.A)

        def submit(turn,prompt):
            return respond(args,dict(cwd=str(m.root),session_id="root",turn_id=turn,
                                     hook_event_name="UserPromptSubmit",prompt=prompt))

        def enroll(source):
            state=m.call("status")
            m.call("record",expected_version=state["cursor"],entry=dict(kind="work",task="export",
                   operation="release",status="active",source=source,request=state["request"]["ref"]))

        submit("a","请执行一次导出")
        enroll("user:approved")
        m.call("release",task="export")
        calls=[]
        def launch():
            return execute(m.ledger,dict(mon.A,task="export"),
                           handlers={("study",1,"export"):lambda:calls.append(1) or dict(ok=True)},
                           refresh=lambda row:snapshot(m.t3,row["thread"]),
                           remeasure=lambda row:dict(source="raw",facts={"same_input":True}))

        for i,prompt in enumerate(("进度如何？","请给方案","继续","暂停一下","继续","请执行其他工作")):
            submit(str(i),prompt)
            self.assertEqual(submit("a","请执行一次导出"),{})
            with self.assertRaisesRegex(ValueError,"work boundary"):
                launch()
            self.assertFalse(calls)
        submit("b","请执行一次导出")
        enroll("user:confirmed")
        self.assertTrue(launch()["started"])
        self.assertEqual(calls,[1])
