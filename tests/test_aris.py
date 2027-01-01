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
        subprocess.run([sys.executable, "-B", ROOT / "install.py", "--legacy", "--home", tmp.name],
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
        data.update(claim_supported="yes", audit_scope="development data", confidence="high")
        (self.project / "review.response.md").write_text("Review evidence and verdict.")
        call.write_text(json.dumps(data))
        self.assertEqual(self.invoke("receipt", call, code=0)[0]["audit_scope"], "development data")
        for changed in (dict(confidence="low"), dict(pending_external_review=True),
                        dict(independence_verified="unverified"), dict(reviewer_model_source="requested"),
                        dict(verdict="PASS_WITH_CAVEATS"), dict(review_independence="deterministic")):
            call.write_text(json.dumps({**data, **changed}))
            self.invoke("receipt", call)
        data.update(review_completed=False, status="error", verdict="PASS (file only)")
        call.write_text(json.dumps(data))
        self.invoke("receipt", call)

    def test_multiclaim_verdict_exposes_unsupported_claims_and_integrity_warnings(self):
        call = self.project / "CLAIM_VERDICT.json"
        call.write_text(json.dumps(dict(claims=[
            dict(claim_id="C1", claim_supported="yes", integrity_status="PASS"),
            dict(claim_id="C2", claim_supported=True),
            dict(claim_id="C4", claim_supported="no", integrity_status="warn",
                 acceptance_status="provisional", review_independence="same-family"),
            dict(claim_id="C5", claim_supported="no", integrity_status="warn",
                 acceptance_status="provisional", review_independence="same-family"),
        ])))
        row = self.invoke("receipt", call, code=1)[0]
        self.assertEqual(row["unsupported_claims"], ["C4", "C5"])
        self.assertEqual(row["integrity_warnings"], ["C4", "C5"])
        self.assertEqual(row["verdict_ceiling"], "attention_required")
        self.assertIn("Claims not established: C4, C5", row["attention"])
        self.assertIn("Check claim integrity: C4, C5", row["attention"])

    def test_nested_verdict_ceiling_uses_the_only_remaining_attention(self):
        call = self.project / "review.meta.json"
        (self.project / "review.response.md").write_text("Review evidence and verdict.")
        data = dict(status="ok", purpose="claim-review", review_completed=True,
                    review_scope_complete=True, review_positive=True, verdict="pass",
                    acceptance_status="accepted", review_independence="cross-family",
                    independence_verified=True, reported_reviewer_model="other-family",
                    reviewer_model_source="backend-reported")
        provisional = "Acceptance unconfirmed or provisional"
        unverified = "Independent identity unverified. Preserve the recorded verdict."
        missing = "Missing evidence reported"
        for child, review, notes, ceiling in (
            ({}, {}, [], "accepted"),
            (dict(missing_evidence=["", None], reviewer_model_source="host-session-event"), {}, [], "accepted"),
            (dict(missing_evidence=["comparison"]), {}, [missing], "attention_required"),
            (dict(missing_evidence="comparison"), {}, [missing], "attention_required"),
            (dict(confidence="low"), {}, ["Low confidence in claim review"], "attention_required"),
            (dict(acceptance_status="provisional"), {}, [provisional], "provisional"),
            (dict(review_independence="same-family"), {}, [provisional], "provisional"),
            (dict(independence_verified=False), {}, [unverified], "provisional"),
            (dict(reviewer_model_source="requested"), {}, [unverified], "provisional"),
            (dict(reported_reviewer_model=""), {}, [unverified], "provisional"),
            (dict(reported_reviewer_model="   "), {}, [unverified], "provisional"),
            (dict(reported_reviewer_model=False), {}, [unverified], "provisional"),
            (dict(reported_reviewer_model="unknown"), {}, [unverified], "provisional"),
            (dict(reported_reviewer_model=None), {}, [unverified], "provisional"),
            ({}, dict(independence_verified=False), [unverified], "provisional"),
            (dict(review_completed=False), dict(independence_verified=False),
             ["Incomplete or unconfirmed review", unverified], "attention_required"),
            (dict(review_positive=False, review_independence="same-family"), {},
             ["No positive review", provisional], "attention_required"),
        ):
            with self.subTest(child=child, review=review):
                claims = [dict(claim_id="C1", claim_supported="yes"),
                          dict(claim_id="C2", claim_supported="yes", **child)]
                call.write_text(json.dumps({**data, **review, "claims": claims}))
                row = self.invoke("receipt", call, code=int(bool(notes)))[0]
                self.assertEqual(row["attention"], notes)
                self.assertEqual(row["verdict_ceiling"], ceiling)
                self.assertNotIn("unsupported_claims", row)
                self.assertNotIn("integrity_warnings", row)

    def test_complete_receipt_requires_body_and_evidence(self):
        call = self.project / "complete.meta.json"
        data = dict(status="ok", review_completed=True, review_scope_complete=True,
                    review_positive=True, verdict="pass", acceptance_status="accepted",
                    review_independence="cross-family", independence_verified=True,
                    reported_reviewer_model="other-family", reviewer_model_source="host-session-event")
        call.write_text(json.dumps(data))
        self.assertEqual(self.invoke("receipt", call)[0]["attention"], ["Review response body missing"])
        (self.project / "complete.response.md").write_text("Review evidence and verdict.")
        for missing, notes in [
            ("", []), ([], []), (["", None], []), ("comparison", ["Missing evidence reported"]),
            (["", "comparison"], ["Missing evidence reported"]),
        ]:
            with self.subTest(missing=missing):
                call.write_text(json.dumps({**data, "missing_evidence": missing}))
                self.assertEqual(self.invoke("receipt", call, code=int(bool(notes)))[0]["attention"], notes)
        call.write_text(json.dumps(data))
        self.assertEqual(self.invoke("receipt", call, code=0)[0]["attention"], [])

    def test_review_scope_and_source(self):
        doc = self.project / "001.response.md"
        doc.write_text("Review of development results only.")
        call = self.project / "001.meta.json"
        call.write_text(json.dumps(dict(
            status="ok", purpose="claim-review", claim_supported="no",
            diagnostic_supported="partial", integrity_status="pass",
            confidence="high", audit_scope="previous development scores only",
            additional_diagnostics="local only")))
        row = self.invoke("receipt", call)[0]
        self.assertEqual(row["response_path"], str(doc))
        self.assertEqual(row["audit_scope"], "previous development scores only")
        self.assertEqual(row["additional_diagnostics"], "local only")
        self.assertEqual(row["diagnostic_supported"], "partial")
        self.assertEqual(row["confidence"], "high")
        other = self.project / "round.response.txt"
        doc.rename(other)
        call.write_text(json.dumps(dict(status="ok", response_file=other.name,
                                        parsed_verdict="verdict.json")))
        legacy = self.invoke("receipt", call)[0]
        self.assertEqual(legacy["response_path"], str(other))
        self.assertEqual(legacy["parsed_verdict"], "verdict.json")
        self.assertNotIn("claim_supported", legacy)
        other.unlink()
        self.assertIsNone(self.invoke("receipt", call)[0]["response_path"])

    def test_resume_policy_is_preserved(self):
        state = self.project / "run.json"
        for advances in (True, False):
            state.write_text(json.dumps(dict(
                run_id="r", policy=dict(provisional_advances=advances),
                phases=[dict(phase="review", status="provisional")])))
            row = self.invoke("receipt", state)[0]
            self.assertIs(row["policy"]["provisional_advances"], advances)
            self.assertEqual(row["verdict_ceiling"], "attention_required")

    def test_checkpoint_and_warning_are_not_an_accepted_paper(self):
        folder = self.project / "paper"
        meta = folder / ".aris"
        meta.mkdir(parents=True)
        (meta / "assurance.txt").write_text("submission")
        (folder / "PAPER_PLAN.md").touch()
        checkpoint = self.invoke("receipt", folder)[0]
        self.assertIn("PAPER_PLAN.md", checkpoint["evidence"])
        self.assertEqual(checkpoint["verdict_ceiling"], "attention_required")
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
        self.assertNotIn("AUTO_WRITE", paper["required_options"])
        self.assertEqual(paper["required_options"]["assurance"], "submission")
        self.assertEqual(paper["declared_tools"], ["spawn_agent"])
        self.assertEqual(paper["review_limit"], "provisional")

    @unittest.skipIf(sys.version_info < (3, 11), "skills.config requires tomllib")
    def test_preflight_honors_codex_skill_disable_rules(self):
        name = "auto-review-loop"
        skill = self.project / ".agents/skills" / name / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.touch()
        tools = self.project / ".aris/tools"
        tools.mkdir(parents=True)
        (tools / "reviewer_route.py").write_text(
            '''print('{"transport":"native","host":"codex","backend":"codex",'''
            '''"fresh_tool":"spawn_agent","continuation_tool":"send_input"}')''')
        config = self.checker.parents[2] / "config.toml"
        cmd = ("preflight", name, "--allow", "spawn_agent", "send_input")
        for selector, disabled in (
            (f'path = "{skill.as_posix()}"', True),
            (f'name = "{name}"', True),
            (f'name = "aris:{name}"', True),
            (f'name = "pages:{name}"', False),
        ):
            with self.subTest(selector=selector):
                config.write_text(f"[[skills.config]]\n{selector}\nenabled = false\n", encoding="utf-8")
                result = self.invoke(*cmd, code=int(disabled))
                self.assertEqual(result["missing"], [f"{name} disabled in {config}"] if disabled else [])
