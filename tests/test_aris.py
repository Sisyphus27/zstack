"""Exercise the deployed entry point on small, anonymized receipt shapes."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name) / "组会 notes"
        self.project.mkdir()
        subprocess.run([sys.executable, "-B", ROOT / "install.py", "--home", tmp.name],
                       check=True, capture_output=True)
        self.checker = Path(tmp.name) / ".codex/skills/z-mode/aris_check.py"

    def invoke(self, *args, code=1):
        result = subprocess.run([sys.executable, "-B", self.checker, *args], cwd=self.project,
                                env=dict(os.environ, CODEX_HOME=str(self.checker.parents[2])),
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)
        return json.loads(result.stdout)

    def test_call_outcome_does_not_override_the_verdict(self):
        call = self.project / "review.meta.json"
        data = dict(status="ok", review_completed=True, review_scope_complete=True,
                    review_positive=False, verdict="no", claim_supported="no",
                    integrity_status="pass", acceptance_status="provisional")
        call.write_text(json.dumps(data))
        row = self.invoke("receipt", call)[0]
        self.assertEqual(row["claim_supported"], "no")
        self.assertFalse(row["review_positive"])
        data.update(review_positive=True, verdict="yes", acceptance_status="accepted",
                    review_independence="cross-family", reported_reviewer_model="other-family",
                    reviewer_model_source="host-session-event", independence_verified=True)
        call.write_text(json.dumps(data))
        self.assertIn("Claim not established", self.invoke("receipt", call)[0]["attention"])
        data.update(claim_supported="yes")
        call.write_text(json.dumps(data))
        self.invoke("receipt", call, code=0)
        for changed in (dict(independence_verified="unverified"), dict(reviewer_model_source="requested"),
                        dict(verdict="PASS_WITH_CAVEATS"), dict(review_independence="deterministic")):
            call.write_text(json.dumps({**data, **changed}))
            self.invoke("receipt", call)
        data.update(review_completed=False, status="error", verdict="PASS (file only)")
        call.write_text(json.dumps(data))
        self.invoke("receipt", call)

    def test_checkpoint_and_warning_are_not_an_accepted_paper(self):
        folder = self.project / "paper"
        meta = folder / ".aris"
        meta.mkdir(parents=True)
        (meta / "assurance.txt").write_text("submission")
        (folder / "PAPER_PLAN.md").touch()
        self.assertIn("PAPER_PLAN.md", self.invoke("receipt", folder)[0]["evidence"])
        (meta / "audit-verifier-report.json").write_text(json.dumps(dict(
            submission_blocking=False, overall_assurance="provisional", assurance="submission",
            audits=[dict(audit="kill-argument", status="OK", verdict="WARN", stale=False)])))
        row = self.invoke("receipt", folder)[0]
        self.assertEqual(row["overall_assurance"], "provisional")
        self.assertEqual(row["audits"][0]["verdict"], "WARN")
        (meta / "audit-verifier-report.json").write_text(json.dumps(dict(
            submission_blocking=False, overall_assurance="accepted", assurance="submission",
            audits=[dict(audit="kill-argument", status="OK", verdict="PASS", stale=False)])))
        self.assertIn("Saved report", str(self.invoke("receipt", folder)[0]["attention"]))

    def test_review_permission_comes_from_the_current_invocation(self):
        skill = self.project / ".agents/skills/idea-discovery"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").touch()
        tools = self.project / ".aris/tools"
        tools.mkdir(parents=True)
        (tools / "run_state.py").touch()
        (tools / "idea_discovery_gate.py").write_text('REQUIRED_PHASES = ("research-lit",)')
        (tools / "reviewer_route.py").write_text(
            '''print('{"transport":"native","host":"codex","backend":"codex",'''
            '''"fresh_tool":"spawn_agent","continuation_tool":"send_input"}')''')
        self.assertIn("spawn_agent", str(self.invoke("preflight", "idea-discovery")["missing"]))
        cmd = ("preflight", "idea-discovery", "--allow", "spawn_agent")
        self.assertIn("research-lit", str(self.invoke(*cmd)["missing"]))
        child = skill.parent / "research-lit/SKILL.md"
        child.parent.mkdir()
        child.touch()
        self.assertEqual(self.invoke(*cmd, code=0)["review_limit"], "provisional")
        self.invoke(*cmd, "--continue-review")
        self.invoke(*cmd, "followup_task", "--continue-review", code=0)
        (tools / "verify_paper_audits.sh").write_text('MANDATORY_AUDITS=(\n  "A.json|claim-audit"\n)\n')
        paper = self.invoke("preflight", "research-pipeline", "--submission", "--venue", "IEEE_CONF",
                            "--allow", "spawn_agent")
        self.assertIn("claim-audit", str(paper["missing"]))
        self.assertTrue(paper["required_options"]["AUTO_WRITE"])
        self.assertEqual(paper["review_limit"], "provisional")
        if sys.version_info >= (3, 11):
            (self.checker.parents[2] / "config.toml").write_text(
                f'[[skills.config]]\npath = "{child.as_posix()}"\nenabled = false\n', encoding="utf-8")
            self.assertIn("disabled", str(self.invoke(*cmd)["missing"]))
