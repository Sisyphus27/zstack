"""Native hook subprocesses on a temporary local binding and a synthetic T3 DB."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from examples import daily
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

    def invoke(self, cmd, payload=None, *, code=0):
        result = subprocess.run(cmd, shell=isinstance(cmd,str), cwd=self.base, env=self.env,
                                input=payload, capture_output=True, timeout=10)
        self.assertNotIn(b"PRIVATE",result.stderr+result.stdout)
        self.assertEqual(result.returncode,code,result.stderr)
        if not code:
            self.assertEqual(result.stderr,b"")
        return json.loads(result.stdout) if result.stdout else None

    def cli(self, action, *, first=False, parent="main", code=0, payload=None, extra=()):
        scope = ["--first-since",SINCE] if first else ["--parent",parent]
        cmd = [sys.executable,"-I","-S","-B",str(Path(daily.__file__).resolve()),action,
               "--directory",str(self.root),"--t3-db",str(self.t3),"--epoch","1","--revision","1",
               *scope,*extra]
        if action=="watch":
            cmd.append("--once")
        return self.invoke(cmd,payload,code=code)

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
        return self.invoke(daily._command(scope,provider),json.dumps(event).encode())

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
        for i, name in enumerate(("mcp:launch:one","mcp:task","thread:two")):
            self.thread(name,native=f"native-{i}")
            self.assertEqual(self.hook(first=True,session=f"native-{i}"),{})
        self.assertEqual(self.cli("watch",first=True)["status"],"waiting_for_first_parent")
        self.assertNotIn("observation",self.call("status"))
        self.thread()
        self.assertIn("hookSpecificOutput",self.hook(first=True))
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

    def test_missing_projection_does_not_echo_its_path_or_hook_data(self):
        self.t3 = self.base/"PRIVATE missing.sqlite"
        self.assertEqual(self.hook(),{})
        self.assertEqual(self.cli("watch",code=1)["status"],"unavailable")
        self.assertEqual(self.cli("check",code=1)["status"],"unavailable")
        self.assertFalse(self.t3.exists())
