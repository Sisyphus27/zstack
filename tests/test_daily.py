"""Native hook subprocesses on a temporary local binding and a synthetic T3 DB."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from examples import daily, fleet
from examples.bundle import bundle
from examples.rehearse import PLAN
from zstack import monitor
from zstack.project import activate
from zstack.runtime import apply


P = "orchestration_v2_projection_"
SINCE = "2026-01-01T00:00:00Z"
BORN = "2026-01-01T00:00:01Z"
TURN = "2026-01-01T00:00:02Z"
NATIVE = "PRIVATE-native"
INTERNAL = "PRIVATE-provider-session"


class DailyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="PRIVATE daily ")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base/"独立项目"/"study"
        self.root.mkdir(parents=True)
        seed = self.base/"study.zip"
        bundle(dict(project="study",task="baseline",focus="核对输入",plan=PLAN,evidence={}),seed)
        activate(seed,self.root)
        self.db = self.root/".zstack"/"decision.sqlite"
        self.actor = dict(project="study",controller="host",epoch=1)
        self.env = dict(os.environ,HOME=str(self.base),USERPROFILE=str(self.base))
        self.t3 = self.base/"PRIVATE synthetic.sqlite"
        self.conn = sqlite3.connect(self.t3)
        self.addCleanup(self.conn.close)
        self.conn.executescript(f"""
            CREATE TABLE projection_projects(project_id,workspace_root,deleted_at);
            CREATE TABLE {P}threads(thread_id,project_id,created_at,deleted_at,fork_run_ids_json,
                                     archived_at,active_provider_thread_id,provider_instance_id);
            CREATE TABLE {P}provider_threads(thread_id,provider_thread_id,provider_instance_id,
                                              driver,provider,provider_session_id,payload_json);
            CREATE TABLE {P}subagents(thread_id,child_thread_id);
            CREATE TABLE {P}runs(thread_id,run_id,ordinal,status,requested_at,completed_at);
            CREATE TABLE {P}turn_items(thread_id,run_id,ordinal,type,status,payload_json);
            CREATE TABLE {P}messages(thread_id,run_id,message_id,role,streaming,created_at,payload_json);
        """)
        with self.conn as conn:
            conn.executemany("INSERT INTO projection_projects VALUES(?,?,NULL)",
                             [("p",str(self.root)),("foreign",str(self.base))])

    def thread(self, thread="main", *, provider="codex", native=NATIVE, born=BORN, project="p",
               parent=None, archived=None, fork=None, strength="strong"):
        active = "active-"+thread
        ref = dict(driver=provider,nativeId=native,strength=strength)
        with self.conn as conn:
            conn.execute(f"INSERT INTO {P}threads VALUES(?,?,?,NULL,?,?,?,'instance')",
                         (thread,project,born,fork,archived,active))
            conn.execute(f"INSERT INTO {P}provider_threads VALUES(?,?,'instance',?,?,?,?)",
                         (thread,active,provider,provider,INTERNAL,json.dumps(dict(nativeThreadRef=ref))))
            if parent:
                conn.execute(f"INSERT INTO {P}subagents VALUES(?,?)",(parent,thread))

    def current_input(self, prompt):
        # Minimal current native projection for request-boundary tests.
        with self.conn as db:
            if not db.execute(f"SELECT 1 FROM {P}runs").fetchone():
                for name in ("provider","provider_thread_id","payload_json"):
                    db.execute(f"ALTER TABLE {P}runs ADD COLUMN {name} TEXT")
                db.execute(f"INSERT INTO {P}runs VALUES('main','r',1,'running',?,NULL,'codex','active-main',?)",
                           (TURN,json.dumps(dict(userMessageId="u"))))
            db.execute(f"DELETE FROM {P}messages WHERE message_id='u'")
            msg=dict(threadId="main",runId="r",id="u",role="user",streaming=False,
                     creationSource="web",createdBy="user",text=prompt)
            db.execute(f"INSERT INTO {P}messages VALUES ('main','r','u','user',0,?,?)",(TURN,json.dumps(msg)))

    def call(self, action, **kwargs):
        return apply(self.db,action,dict(self.actor,**kwargs))

    def invoke(self, cmd, payload=None, *, code=0, cwd=None):
        result = subprocess.run(cmd, shell=isinstance(cmd,str), cwd=cwd or self.base, env=self.env,
                                input=payload, capture_output=True, timeout=10)
        self.assertNotIn(b"PRIVATE",result.stderr+result.stdout)
        self.assertEqual(result.returncode,code,result.stderr)
        if not code:
            self.assertEqual(result.stderr,b"")
        return json.loads(result.stdout) if result.stdout else None

    def cli(self, action, *, first=False, parent="main", epoch=1, revision=1, code=0, payload=None, extra=()):
        scope = ["--first-since",SINCE] if first else ["--parent",parent]
        cmd = [sys.executable,"-I","-S","-B",str(Path(daily.__file__).resolve()),action,
               "--directory",str(self.root),"--t3-db",str(self.t3),"--epoch",str(epoch),"--revision",str(revision),
               *scope,*extra]
        if action=="watch":
            cmd.append("--once")
        return self.invoke(cmd,payload,code=code)

    def update_plan(self):
        data=dict(expected_version=self.call("status")["cursor"],task="baseline",source="local",
                  evidence={},plan=dict(PLAN,question="核对更新后的问题"),reason="换计划")
        return self.invoke([sys.executable,"-B",str(self.root/".zstack/v10.pyz"),"update","-"],
                           json.dumps(data).encode(),cwd=self.root)["cursor"]

    def hook(self, provider="codex", session=NATIVE, *, first=False, parent="main", revision=1, epoch=1, **changes):
        scope = SimpleNamespace(directory=self.root,t3_db=self.t3,epoch=epoch,revision=revision,
                                parent=None if first else parent,first_since=SINCE if first else None)
        if provider=="codex":
            event = dict(hook_event_name="UserPromptSubmit",session_id=session,prompt="PRIVATE prompt")
        else:
            event = dict(hookEventName="PreInvocation",conversationId=session,lastUserInput="PRIVATE prompt")
        event.update(cwd=str(self.root))
        event.update(changes)
        # Exercise the actual command, including quoting and the isolated Python import path.
        return self.invoke(daily._command(scope,provider,pinned=True),json.dumps(event).encode())

    def test_hook_matches_strong_native_id_only_and_suppresses_duplicates(self):
        self.thread()
        before = self.call("status")["cursor"]
        for sid in ("main","active-main",INTERNAL,"other"):
            self.assertEqual(self.hook(session=sid),{})
        self.assertEqual(self.hook(cwd=str(self.base)),{})
        self.assertEqual(self.hook(agent_id="worker"),{})
        self.assertEqual(self.hook(hook_event_name="PreToolUse"),{})
        self.assertEqual(self.hook("antigravity"),{})
        self.assertNotIn("observation",self.call("status"))
        reply = self.hook()["hookSpecificOutput"]
        self.assertEqual(reply["hookEventName"],"UserPromptSubmit")
        self.assertIn(PLAN["goal"],reply["additionalContext"])
        self.assertNotIn("permissionDecision",reply)
        self.assertEqual(self.hook(hook_event_name="PostToolUse"),{})
        self.assertEqual(self.call("status")["cursor"],before)
        self.call("record",expected_version=before,entry=dict(kind="counter",task="baseline",
                  source="PRIVATE source",text="PRIVATE counter",impact="PRIVATE impact",
                  premise="PRIVATE premise",next="先检查输入"))
        reply = self.hook(hook_event_name="PostToolUse", tool_response="PRIVATE output")
        self.assertIn("反证",reply["hookSpecificOutput"]["additionalContext"])

    def test_unattributed_input_cannot_create_a_request_reference(self):
        self.thread()
        self.hook(prompt="请执行",turn_id="old")
        request=self.call("status")["request"]
        self.assertEqual(request["mode"],"unknown")
        self.assertNotIn("ref",request)

    def test_pause_when_periodic_observer_commits_during_callback(self):
        from unittest.mock import patch
        self.thread()
        self.current_input("请执行")
        self.hook(prompt="请执行",turn_id="start")
        self.assertIn("ref",self.call("status")["request"])
        self.current_input("先暂停")
        with daily.transaction(self.db) as conn:
            conn.execute("UPDATE z_watch SET heartbeat=heartbeat-21")
        args=SimpleNamespace(directory=self.root,t3_db=self.t3,epoch=1,revision=1,
                             parent="main",first_since=None,provider="codex")
        event=dict(cwd=str(self.root),hook_event_name="UserPromptSubmit",session_id=NATIVE,
                   turn_id="stop",prompt="先暂停")
        poll=monitor.tick
        def concurrent(*args,**kwargs):
            poll(*args,**kwargs)
            raise monitor.ConcurrentObservation()
        with patch.object(monitor,"tick",concurrent):
            self.assertTrue(daily.callback(args,event))
        request=self.call("status")["request"]
        self.assertEqual(request["mode"],"pause")
        self.assertNotIn("ref",request)

    def test_antigravity_rejects_child_missing_provider_and_ambiguous_hook_input(self):
        self.thread(provider="antigravity")
        raw = dict(conversationId=NATIVE,hookEventName="PreInvocation",cwd=str(self.root))
        self.assertEqual(self.cli("hook",payload=json.dumps(raw).encode()),{})
        duplicate = '{"conversationId":"wrong",'+json.dumps(raw)[1:]
        self.assertEqual(self.cli("hook",payload=duplicate.encode(),extra=("--provider","antigravity")),{})
        self.assertEqual(self.hook("antigravity",session=INTERNAL),{})
        self.assertEqual(self.hook("antigravity",rootConversationId="different"),{})
        self.assertNotIn("observation",self.call("status"))
        reply = self.hook("antigravity",rootConversationId=NATIVE)
        self.assertIn(PLAN["question"],reply["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertEqual(self.hook("antigravity"),{})

    def test_native_id_must_be_unique_active_and_belong_to_the_bound_parent(self):
        self.thread()
        self.thread("other",native="other-native")
        self.assertEqual(self.hook(session="other-native"),{})
        self.thread("conflicting",native=NATIVE,project="foreign")
        self.assertEqual(self.hook(),{})
        with self.conn as db:
            db.execute(f"DELETE FROM {P}provider_threads WHERE thread_id='conflicting'")
            db.execute(f"UPDATE {P}provider_threads SET provider_instance_id='other' WHERE thread_id='main'")
        self.assertEqual(self.hook(),{})
        with self.conn as db:
            db.execute(f"UPDATE {P}provider_threads SET provider_instance_id='instance',provider_thread_id='retired'")
        self.assertEqual(self.hook(),{})
        with self.conn as db:
            db.execute(f"""UPDATE {P}provider_threads SET provider_thread_id='active-main',
                           payload_json=json_set(payload_json,'$.nativeThreadRef.strength','weak')
                           WHERE thread_id='main'""")
        self.assertEqual(self.hook(),{})
        self.assertNotIn("observation",self.call("status"))

    def test_internal_provider_session_is_never_a_fallback_for_missing_native_id(self):
        self.thread()
        with self.conn as db:
            db.execute(f"""UPDATE {P}provider_threads SET provider_session_id=?,
                           payload_json=json_remove(payload_json,'$.nativeThreadRef.nativeId')""",(NATIVE,))
        self.assertEqual(self.hook(),{})
        self.assertNotIn("observation",self.call("status"))

    def test_first_since_skips_top_level_remote_work_without_losing_the_real_parent(self):
        for i, name in enumerate(("mcp:launch:one","mcp:task","thread:two","workflow:three")):
            self.thread(name,native=f"native-{i}")
            self.assertEqual(self.hook(first=True,session=f"native-{i}"),{})
        self.assertEqual(self.cli("watch",first=True)["status"],"waiting_for_first_parent")
        self.assertNotIn("observation",self.call("status"))
        self.thread()
        self.assertIn("hookSpecificOutput",self.hook(first=True))
        self.assertEqual(self.call("status")["observation"]["parent"]["thread"],"main")

    def test_system_workflow_is_not_a_new_controller_even_with_an_opaque_id(self):
        from zstack.observe import primary_threads
        self.thread("opaque", native="other")
        self.thread()
        with self.conn as db:
            db.execute(f"ALTER TABLE {P}threads ADD COLUMN payload_json TEXT")
            db.execute(f"UPDATE {P}threads SET payload_json=?", (json.dumps({"workflowRun": None}),))
            db.execute(f"UPDATE {P}threads SET payload_json=? WHERE thread_id='opaque'",
                       (json.dumps({"workflowRun":{"runId":"w","step":"reply-1"}}),))
        self.assertEqual(set(primary_threads(self.conn,self.root)), {"main"})
        self.assertEqual(self.cli("watch",first=True)["status"],"ok")
        self.assertEqual(self.call("status")["observation"]["parent"]["thread"],"main")

    def test_explicit_parent_can_identify_a_prefixed_root(self):
        for name in ("mcp:launch:one","thread:two"):
            self.thread(name,native="native-"+name)
            self.assertEqual(self.cli("check",parent=name)["status"],"ready")
        name = "mcp:launch:one"
        self.assertIn("hookSpecificOutput",self.hook(parent=name,session="native-"+name))
        self.assertEqual(self.call("status")["observation"]["parent"]["thread"],name)

    def test_archived_binding_is_unavailable_instead_of_waiting_or_rebinding(self):
        self.thread()
        self.assertEqual(self.cli("watch",first=True)["status"],"ok")
        with self.conn as db:
            db.execute(f"UPDATE {P}threads SET archived_at=?",(TURN,))
        self.thread("fresh",native="new-session")
        for first in (False, True):
            self.assertEqual(self.hook(first=first),{})
            self.assertEqual(self.hook(first=first,session="new-session"),{})
            for action in ("watch","check"):
                self.assertEqual(self.cli(action,first=first,code=1)["status"],"unavailable")
        self.assertFalse(self.call("status")["observation"]["contexts"])

    def test_first_since_waits_then_binds_only_a_unique_new_primary(self):
        self.thread("foreign",native="foreign",project="foreign")
        self.thread("child",native="child",parent="main")
        self.thread("fork",native="fork",fork='["a"]')
        self.thread("old",native="old",archived=TURN)
        self.assertEqual(self.cli("watch",first=True)["status"],"waiting_for_first_parent")
        self.assertNotIn("observation",self.call("status"))
        self.thread()
        with self.conn as db:
            db.execute(f"INSERT INTO {P}runs VALUES('main','r',1,'completed',?,?)",(TURN,TURN))
            db.execute(f"INSERT INTO {P}runs VALUES('child','worker',1,'running',?,NULL)",(TURN,))
            db.execute(f"INSERT INTO {P}turn_items VALUES('main','r',1,'assistant_message','completed',?)",
                       (json.dumps(dict(messageId="m",phase="final_answer")),))
            db.execute(f"INSERT INTO {P}messages VALUES('main','r','m','assistant',0,?,?)",
                       (TURN,json.dumps(dict(text="PRIVATE discussion"))))
        before = self.t3.read_bytes()
        reply = self.hook(first=True)
        self.assertIn(PLAN["goal"],reply["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.cli("watch",first=True)["captured"],0)
        summary = self.cli("check",first=True)
        self.assertEqual((summary["status"],summary["captured"]),("bound",1))
        self.assertEqual(summary["children"],{"running":1})
        self.assertEqual(self.t3.read_bytes(),before)
        excerpt, = self.call("resume")["discussion_excerpts"]
        self.assertFalse(excerpt["verified"])
        self.assertEqual(excerpt["text"],"PRIVATE discussion")

    def test_first_since_rejects_early_equal_or_multiple_primary_threads(self):
        self.thread(born="2025-12-31T23:59:59Z")
        for stamp in ("2025-12-31T23:59:59Z",SINCE):
            with self.conn as db:
                db.execute(f"UPDATE {P}threads SET created_at=?",(stamp,))
            self.assertEqual(self.hook(first=True),{})
        with self.conn as db:
            db.execute(f"UPDATE {P}threads SET created_at=?",(BORN,))
        self.thread("second",native="second")
        self.assertEqual(self.hook(first=True),{})
        self.assertEqual(self.cli("watch",first=True,code=1)["status"],"unavailable")
        self.assertNotIn("observation",self.call("status"))

    def test_probe_and_a6_candidate_watch_use_a_copy_even_with_a_bound_parent(self):
        from examples import fleet
        self.thread()
        self.assertEqual(self.cli("watch",first=True)["status"],"ok")
        with self.conn as db:
            db.execute(f"INSERT INTO {P}runs VALUES('main','r',1,'completed',?,?)",(TURN,TURN))
            db.execute(f"INSERT INTO {P}turn_items VALUES('main','r',1,'assistant_message','completed',?)",
                       (json.dumps(dict(messageId="m",phase="final_answer")),))
            db.execute(f"INSERT INTO {P}messages VALUES('main','r','m','assistant',0,?,?)",
                       (TURN,json.dumps(dict(text="PRIVATE new observation"))))
        cmd = ["--directory",str(self.root),"--t3-db",str(self.t3),"--epoch","1",
               "--revision","1","--first-since",SINCE]
        base = self.base/".zstack/deploy"/fleet.sha(os.path.normcase(str(self.root)).encode())
        base.mkdir(parents=True)
        payload = fleet.pack(fleet.ROOT)
        candidate = base/"candidate.pyz"
        candidate.write_bytes(payload)
        def invoke(*action, code=0):
            return self.invoke([sys.executable,"-I","-S","-B",str(candidate),*action,*cmd], code=code)

        fleet.save(base/"active.json",dict(commit="prior",digest=fleet.sha(payload)))
        before = self.db.read_bytes()
        for action in [("probe",), ("watch","--once")]:
            summary = invoke(*action)
            self.assertEqual((summary["status"],summary["isolated"],summary["would_capture"]),
                             ("ok",True,1))
            self.assertNotIn("captured",summary)
            self.assertEqual(self.db.read_bytes(),before)
        # Only an activated, digest-matched observer can record the new turn.
        fleet.save(base/"active.json",dict(commit="candidate",digest="mismatch"))
        self.assertEqual(invoke("watch","--once",code=1)["status"],"unavailable")
        self.assertEqual(self.db.read_bytes(),before)
        fleet.save(base/"active.json",dict(commit="candidate",digest=fleet.sha(payload)))
        self.assertTrue(invoke("probe")["isolated"])
        self.assertEqual(self.db.read_bytes(),before)
        self.assertEqual(invoke("watch","--once")["captured"],1)
        self.assertEqual(invoke("watch","--once")["captured"],0)
        with self.conn as db:
            db.execute(f"UPDATE {P}messages SET payload_json=?",(json.dumps(dict(text="changed answer")),))
        before = self.db.read_bytes()
        self.assertEqual(invoke("probe",code=1)["status"],"degraded")
        self.assertEqual(self.db.read_bytes(),before)

    def test_disconnect_recovery_and_handoff_keep_the_original_scope(self):
        self.thread()
        self.assertEqual(self.cli("watch")["status"],"ok")
        with self.conn as db:
            db.execute("UPDATE projection_projects SET deleted_at='gone'")
        self.assertEqual(self.hook(),{})
        self.assertEqual(self.cli("watch",code=1)["status"],"unavailable")
        with self.conn as db:
            db.execute("UPDATE projection_projects SET deleted_at=NULL")
        self.assertEqual(self.cli("watch")["status"],"ok")
        self.assertEqual(self.hook(revision=2),{})
        self.assertIn("hookSpecificOutput",self.hook())
        self.call("handoff",to="new",reason="rotate")
        self.assertEqual(self.hook(),{})
        self.assertEqual(self.cli("watch",code=1)["status"],"unavailable")
        self.assertNotIn("observation",self.call("status"))

    def test_check_counts_only_newer_primary_threads_in_the_bound_workspace(self):
        from examples import fleet
        self.thread()
        self.cli("watch",first=True)
        with self.conn as db:
            db.execute(f"INSERT INTO {P}runs VALUES('main','r',1,'completed',?,?)",(TURN,TURN))
        self.thread("older",born=BORN)
        newer="2026-01-01T00:00:03Z"
        self.thread("maintenance",born=newer)
        profile=self.base/".zstack/deploy"/fleet.sha(os.path.normcase(str(self.root)).encode())
        profile.mkdir(parents=True)
        fleet.save(profile/"profile.json",dict(root=str(self.root),maintenance="maintenance"))
        self.thread("archived",born=newer,archived=newer)
        self.thread("foreign",born=newer,project="foreign")
        self.thread("fork",born=newer,fork='["r"]')
        self.thread("child",born=newer,parent="main")
        self.thread("mcp:agent",born=newer)
        self.thread("thread:agent",born=newer)
        self.thread("workflow:agent",born=newer)
        self.thread("deleted",born=newer)
        with self.conn as db:
            db.execute(f"UPDATE {P}threads SET deleted_at=? WHERE thread_id='deleted'",(newer,))
        before=self.db.read_bytes(),self.t3.read_bytes()
        healthy=self.cli("check",first=True)
        self.assertEqual((healthy["bound_parent"],healthy["observation"],healthy["coverage"],
                          healthy["unmonitored_threads"]),("main","ok","full",0))
        self.assertEqual((self.db.read_bytes(),self.t3.read_bytes()),before)
        self.thread("fresh",born=newer)
        partial=self.cli("check",first=True)
        self.assertEqual((partial["observation"],partial["coverage"],partial["unmonitored_threads"]),
                         ("ok","partial",1))
        self.assertNotIn("fresh",json.dumps(partial))
        self.assertNotIn("maintenance",json.dumps(partial))

    def installed_codex(self, session=NATIVE, **changes):
        config=json.loads((self.root/".codex/hooks.json").read_bytes())
        event=dict(hook_event_name="UserPromptSubmit",session_id=session,
                   prompt="PRIVATE prompt",cwd=str(self.root))
        event.update(changes)
        command=config["hooks"][event["hook_event_name"]][0]["hooks"][0]["command"]
        return self.invoke(command,json.dumps(event).encode())

    def legacy_codex(self, *, first=False):
        config=self.root/".codex/hooks.json"
        data=json.loads(config.read_bytes())
        scope=SimpleNamespace(directory=self.root,t3_db=self.t3,parent=None if first else "main",
                              epoch=1,revision=1,first_since=SINCE)
        for event in ("PostToolUse","UserPromptSubmit"):
            data["hooks"][event][0]["hooks"][0]["command"]=daily._command(scope,"codex",pinned=True)
        data["hooks"]["Stop"]=[{"hooks":[{"type":"command","command":"echo custom"}]}]
        config.write_bytes(json.dumps(data).encode())
        return config

    def test_migrate_pinned_codex_preserves_scope_and_unrelated_handlers(self):
        self.thread()
        self.cli("configure",first=True,extra=("--apply",))
        self.cli("watch",first=True)
        config=self.legacy_codex(first=True)
        before=config.read_bytes()
        ledger=self.db.read_bytes()
        other=(self.root/".agents/hooks.json").read_bytes()
        self.assertEqual(self.cli("migrate-hooks",first=True)["changed"],[".codex/hooks.json"])
        self.assertEqual(config.read_bytes(),before)
        self.assertTrue(self.cli("migrate-hooks",first=True,extra=("--apply",))["applied"])
        after=config.read_bytes()
        self.assertEqual(json.loads(after)["hooks"]["Stop"],json.loads(before)["hooks"]["Stop"])
        self.assertNotIn(b"--epoch",after)
        self.assertFalse(self.cli("migrate-hooks",first=True,extra=("--apply",))["applied"])
        self.assertEqual(config.read_bytes(),after)
        self.assertEqual((self.root/".agents/hooks.json").read_bytes(),other)
        self.assertEqual(self.db.read_bytes(),ledger)
        self.assertIn("hookSpecificOutput",self.installed_codex())

    def test_codex_steer_in_same_turn_replaces_intent_without_replaying_grants(self):
        self.thread()
        self.cli("configure",extra=("--apply",))
        self.cli("watch")
        self.current_input("请执行第一项")
        def link(ordinal, key, prompt=None):
            source="mobile" if prompt else "web"
            data=dict(threadId="main",runId="r",creationSource=source,createdBy="user")
            item=dict(data,type="user_message",status="completed",ordinal=ordinal,
                      messageId=key,inputIntent="steer" if prompt else "turn_start")
            with self.conn as db:
                if prompt:
                    msg=dict(data,id=key,role="user",streaming=False,text=prompt)
                    db.execute(f"INSERT INTO {P}messages VALUES('main','r',?,'user',0,?,?)",
                               (key,TURN,json.dumps(msg)))
                db.execute(f"INSERT INTO {P}turn_items VALUES('main','r',?,'user_message','completed',?)",
                           (ordinal,json.dumps(item)))

        def request(prompt):
            self.installed_codex(turn_id="shared",prompt=prompt)
            return self.call("status")["request"]

        link(1,"u")
        first=request("请执行第一项")["ref"]
        link(5,"v","先暂停")
        # An out-of-order callback can arrive after T3 has stored the correction.
        self.assertNotIn("ref",request("请执行第一项"))
        paused=request("先暂停")
        self.assertEqual(paused["mode"],"pause")
        self.assertNotIn("ref",paused)
        self.installed_codex(hook_event_name="PostToolUse",turn_id="shared",prompt="请执行第一项")
        self.assertEqual(self.call("status")["request"]["mode"],"pause")
        link(6,"w","请执行第二项")
        second=request("请执行第二项")["ref"]
        self.assertNotEqual(first,second)
        self.assertEqual(request("请执行第二项")["ref"],second)
        self.assertNotIn("ref",request("请执行第一项"))

    def test_follower_cannot_pick_a_thread_or_revive_retired_registration(self):
        self.thread()
        self.cli("configure",extra=("--apply",))
        self.assertEqual(self.installed_codex(),{})
        self.assertNotIn("observation",self.call("status"))
        self.cli("watch")
        self.assertIn("hookSpecificOutput",self.installed_codex())
        self.call("handoff",to="new",reason="wait for a reviewed binding")
        self.assertEqual(self.installed_codex(prompt="请执行",turn_id="late"),{})
        self.assertNotIn("observation",self.call("status"))

    def test_explicit_rebind_uses_the_same_root_checks_as_first_explicit_binding(self):
        self.thread()
        self.cli("configure",extra=("--providers","codex","--with-stop","--apply"))
        self.cli("watch")
        hooks=self.root/".codex/hooks.json"
        reviewed=hooks.read_bytes()
        other="mcp:launch:other"
        self.thread(other,native="other-session")
        extra=("--to","second","--reason","explicit parent change")
        before=self.db.read_bytes()
        for name, attrs in (("child",dict(parent="main")),("fork",dict(fork='["prior"]')),
                            ("elsewhere",dict(project="foreign")),("old",dict(archived=TURN))):
            thread="mcp:launch:"+name
            self.thread(thread,native=name,**attrs)
            self.cli("rebind",parent=thread,extra=(*extra,"--apply"),code=1)
        self.assertFalse(self.cli("rebind",parent=other,extra=extra)["applied"])
        self.assertEqual(self.db.read_bytes(),before)
        changed=self.cli("rebind",parent=other,extra=(*extra,"--apply"))
        self.assertEqual((changed["bound_parent"],changed["epoch"],changed["changed_hooks"]),(other,2,[]))
        self.assertEqual(hooks.read_bytes(),reviewed)
        self.assertEqual(self.installed_codex(),{})
        self.assertIn("hookSpecificOutput",self.installed_codex(session="other-session"))

    def test_rebind_keeps_reviewed_codex_command_and_rejects_old_session(self):
        self.thread()
        self.cli("configure",first=True,extra=("--apply",))
        self.cli("watch",first=True)
        hook=self.root/".codex/hooks.json"
        reviewed=hook.read_bytes()
        self.assertIn("hookSpecificOutput",self.installed_codex())
        self.thread("next",native="next-native")
        self.thread("child",parent="main")
        extra=("--to","second","--reason","new primary")
        before=self.db.read_bytes()
        self.cli("rebind",parent="child",extra=(*extra,"--apply"),code=1)
        proposed=self.cli("rebind",parent="next",extra=extra)
        self.assertFalse(proposed["applied"])
        self.assertEqual(self.db.read_bytes(),before)
        done=self.cli("rebind",parent="next",extra=(*extra,"--apply"))
        self.assertTrue(done["applied"])
        self.assertEqual((done["bound_parent"],done["epoch"]),("next",2))
        self.assertEqual(hook.read_bytes(),reviewed)
        self.assertEqual(done["changed_hooks"],[".agents/hooks.json"])
        self.assertEqual(self.installed_codex(),{})
        self.assertEqual(self.hook(),{})
        for name in done["changed_hooks"]:
            hooks=(self.root/name).read_text(encoding="utf-8")
            self.assertIn("--epoch 2",hooks)
            self.assertIn("--parent next",hooks)
        self.assertEqual(self.cli("check",first=True,code=1)["status"],"unavailable")
        self.assertIn("hookSpecificOutput",self.installed_codex(session="next-native"))
        self.assertEqual(self.cli("configure",parent="next",epoch=2,extra=("--apply",))["changed"],[])
        result=self.call("status")
        self.assertEqual((result["controller"],result["epoch"],result["observation"]["bound_parent"]),
                         ("second",2,"next"))
        doctor=self.invoke([sys.executable,"-B",str(self.root/".zstack/v10.pyz"),"doctor"])
        self.assertEqual(doctor["bound_parent"],"next")

    def test_daily_observer_cannot_replace_guarded_monitor(self):
        self.thread()
        binding = monitor._prepare(self.db,self.actor,self.root,"main",self.t3,None,
                                   required_context=("codex",NATIVE))
        monitor.tick(self.db,binding)
        self.assertEqual(self.hook(),{})
        self.assertEqual(self.cli("watch",code=1)["status"],"unavailable")
        obs = self.call("status")["observation"]
        self.assertTrue(obs["guard_execution"])
        self.assertFalse(obs["context_current"])
        self.thread("next")
        before=self.db.read_bytes()
        self.cli("rebind",parent="next",extra=("--to","next","--reason","guarded","--apply"),code=1)
        self.assertEqual(self.db.read_bytes(),before)
        self.update_plan()
        before=self.db.read_bytes()
        self.cli("rebind",parent="next",epoch=2,revision=2,
                 extra=("--to","next","--reason","guarded","--apply"),code=1)
        self.assertEqual(self.db.read_bytes(),before)

    def test_rebind_after_plan_update_keeps_codex_definition(self):
        self.thread()
        self.cli("configure",first=True,extra=("--apply",))
        self.cli("watch",first=True)
        updated=self.update_plan()
        self.assertEqual((updated["epoch"],updated["revision"]),(2,2))
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT epoch FROM z_watch").fetchall(),[(1,)])
        self.assertEqual(self.cli("watch",epoch=2,revision=2,code=1)["status"],"unavailable")
        extra=("--to","host","--reason","resume observation","--apply")
        self.cli("rebind",extra=extra,code=1)
        done=self.cli("rebind",epoch=2,revision=2,extra=extra)
        self.assertTrue(done["applied"])
        self.assertEqual((done["bound_parent"],done["epoch"]),("main",3))
        self.assertEqual(done["changed_hooks"],[".agents/hooks.json"])
        for name in done["changed_hooks"]:
            hooks=(self.root/name).read_text(encoding="utf-8")
            for option in ("--epoch 3","--revision 2","--parent main"):
                self.assertIn(option,hooks)
        with closing(sqlite3.connect(self.db)) as conn:
            binding=json.loads(conn.execute("SELECT binding FROM z_watch WHERE epoch=3").fetchone()[0])
        self.assertEqual((binding["epoch"],binding["revision"],binding["parent"]),(3,2,"main"))
        self.assertEqual(self.cli("watch",epoch=3,revision=2)["status"],"ok")
        self.assertEqual(self.hook(),{})
        self.assertIn("hookSpecificOutput",self.installed_codex())
        state=self.call("status")
        self.assertEqual((state["epoch"],state["revision"],state["observation"]["status"]),(3,2,"ok"))

    def test_concurrent_rebind_rejects_second_writer_without_rolling_back_hooks(self):
        self.thread()
        self.cli("configure",extra=("--apply",))
        self.cli("watch")
        self.thread("next",native="next-native")
        args=SimpleNamespace(directory=self.root,t3_db=self.t3,epoch=1,revision=1,parent="next",
                             to="second",reason="new primary",handoff=None,apply=True)
        cmd=[sys.executable,"-I","-S","-B",str(Path(daily.__file__).resolve()),"rebind",
             "--directory",str(self.root),"--t3-db",str(self.t3),"--epoch","1","--revision","1",
             "--parent",args.parent,"--to",args.to,"--reason",args.reason,"--apply"]
        staged={}
        competing=[]

        def commit_after_competitor(*call, **kw):
            staged.update({name:(self.root/name).read_bytes() for name in fleet.HOOKS})
            competing.append(subprocess.run(cmd,cwd=self.base,env=self.env,capture_output=True,timeout=10))
            return apply(*call,**kw)

        with patch.object(daily,"apply",side_effect=commit_after_competitor):
            self.assertTrue(daily.rebind(args)["applied"])
        self.assertEqual(competing[0].returncode,1,competing[0].stderr)
        self.assertEqual({name:(self.root/name).read_bytes() for name in fleet.HOOKS},staged)
        self.assertEqual(self.call("status")["epoch"],2)
        self.assertEqual(self.cli("watch",parent="next",epoch=2)["status"],"ok")
        self.assertIn("hookSpecificOutput",self.hook(parent="next",epoch=2,session="next-native"))

    def test_missing_projection_does_not_echo_its_path_or_hook_data(self):
        self.t3 = self.base/"PRIVATE missing.sqlite"
        self.assertEqual(self.hook(),{})
        self.assertEqual(self.cli("watch",code=1)["status"],"unavailable")
        self.assertEqual(self.cli("check",code=1)["status"],"unavailable")
        self.assertFalse(self.t3.exists())
