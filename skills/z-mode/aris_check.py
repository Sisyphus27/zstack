"""Read local ARIS evidence. No model calls, project writes or workflow state."""
import argparse
import ast
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def helper(project, name):
    path = project / ".aris/tools" / name
    manifest = project / ".aris/installed-skills-codex.txt"
    if not path.is_file() and manifest.is_file():
        for line in manifest.read_text(encoding="utf-8-sig").splitlines():
            key, _, value = line.partition("\t")
            if key == "repo_root":
                return Path(value) / "tools" / name
    return path


def verifier(project, paper=None):
    """Use the stock submission verifier with this interpreter, also under Git Bash."""
    script = helper(project, "verify_paper_audits.sh")
    bash = "bash"
    if os.name == "nt" and shutil.which("git"):
        git_bash = Path(shutil.which("git")).parents[1] / "bin/bash.exe"
        if git_bash.is_file():
            bash = str(git_bash)
    shim = 'python3() { "$ARIS_PY" -B "$@"; }; export -f python3; '
    env = dict(os.environ, ARIS_PY=Path(sys.executable).as_posix(), PYTHONUTF8="1")
    if paper is None:
        command = shim + 'bash -n "$1" && bash -c \'python3 -c "import json, hashlib"\''
        subprocess.run([bash, "-c", command, "aris", script.as_posix()], env=env, check=True)
        return
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "report.json"
        result = subprocess.run([bash, "-c", shim + 'bash "$@"', "aris", script.as_posix(),
                                 paper.as_posix(), "--assurance", "submission", "--json-out",
                                 out.as_posix()], env=env, capture_output=True)
        if not out.is_file():
            raise ValueError(result.stderr.decode(errors="replace").strip() or "No verifier report")
        return dict(read(out), verifier_exit=result.returncode)


def preflight(args):
    project = Path.cwd()
    skills = set(args.skills)
    missing = []
    options = {}
    if args.submission:
        skills.add("paper-writing")
        options["assurance"] = "submission"
        if args.venue:
            options["VENUE"] = args.venue
        else:
            missing.append("Confirm VENUE for submission")
        script = helper(project, "verify_paper_audits.sh")
        if script.is_file():
            names = re.findall(r'^\s*"[^"|]+\.json\|([\w-]+)"', script.read_text(encoding="utf-8"), re.M)
            if not names:
                missing.append("Check MANDATORY_AUDITS in " + str(script))
            skills.update(names)
            try:
                verifier(project)
            except (OSError, subprocess.CalledProcessError) as exc:
                missing.append(f"Bash / python3: {exc}")
        else:
            missing.append(str(script))
    if "idea-discovery" in skills:
        if not helper(project, "run_state.py").is_file():
            missing.append("run_state.py")
        gate = helper(project, "idea_discovery_gate.py")
        # Read the official phase list without importing the project or running a gate.
        phases = ()
        if gate.is_file():
            for node in ast.parse(gate.read_bytes()).body:
                if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "REQUIRED_PHASES":
                    phases = ast.literal_eval(node.value)
        if not phases:
            missing.append(f"Check REQUIRED_PHASES in {gate}")
        skills.update(phases)

    disabled_paths = set()
    disabled_names = set()
    config = Path(os.getenv("CODEX_HOME", Path.home() / ".codex")) / "config.toml"
    if args.host == "codex" and config.is_file():
        try:
            import tomllib
        except ImportError:
            missing.append("Check skills.config with Python 3.11+ or inspect " + str(config))
        else:
            entries = tomllib.loads(config.read_text(encoding="utf-8-sig")).get("skills", {}).get("config", [])
            disabled_entries = [entry for entry in entries if entry.get("enabled") is False]
            disabled_paths = {Path(entry["path"]).expanduser().resolve() for entry in disabled_entries
                              if entry.get("path")}
            disabled_names = {entry["name"] for entry in disabled_entries if isinstance(entry.get("name"), str)}
    for name in sorted(skills):
        skill = project / ".agents/skills" / name / "SKILL.md"
        if not skill.is_file():
            missing.append(str(skill))
        elif skill.resolve() in disabled_paths or name in disabled_names or f"aris:{name}" in disabled_names:
            missing.append(f"{name} disabled in {config}")

    router = helper(project, "reviewer_route.py")
    route = None
    if router.is_file():
        cmd = [sys.executable, "-B", router, "--project", project, "--host", args.host]
        for key in ("reviewer", "model", "effort", "tier"):
            if getattr(args, key):
                cmd.extend(["--" + key, getattr(args, key)])
        route = json.loads(subprocess.check_output(cmd))
        tools = ["fresh_tool"]
        if args.continue_review or "auto-review-loop" in skills:
            tools.append("continuation_tool")
        allowed = set(args.allow)
        if route.get("transport") == "native" and "followup_task" in allowed:
            allowed.add("send_input")  # T3's native continuation of the same Codex agent
        for key in tools:
            if route.get(key) not in allowed:
                missing.append(route.get(key) or key)
    else:
        missing.append(str(router))
    same_family = route and (route.get("host") in {"codex", "claude-code"}
                             and route.get("host") == route.get("backend"))
    return dict(skills=sorted(skills), route=route, missing=missing, required_options=options,
                checked_layout=".agents/skills", checked_host=args.host,
                declared_tools=sorted(set(args.allow)),
                review_limit="provisional" if same_family else "check actual reviewer evidence")


def read(path):
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict) or not data:
        raise ValueError(f"Expected a receipt object in {path}")
    return data


def response_path(path, data):
    if not path.name.endswith(".meta.json"):
        return None
    declared = data.get("response_file")
    if isinstance(declared, str) and declared:
        candidate = path.parent / declared
    else:
        candidate = path.with_name(path.name.removesuffix(".meta.json") + ".response.md")
    return str(candidate) if candidate.is_file() and candidate.stat().st_size else None


def receipt(path, verify=False):
    row = {"source": str(path)}
    if path.is_dir():
        stage = path / ".aris/assurance.txt"
        row["requested"] = stage.read_text(encoding="utf-8-sig").strip() if stage.exists() else None
        row["evidence"] = [s for s in ("PAPER_PLAN.md", "PAPER_ACCEPTANCE_CONTRACT.md",
                           "checkpoint", "PAPER_IMPROVEMENT_STATE.json", "main.pdf") if (path / s).exists()]
        traces = path / ".aris/traces"
        if traces.is_dir():
            row["traces"] = str(traces)
            summary = Path(".aris/meta/usage-summary.json")
            if summary.is_file():
                roots = read(summary).get("coverage", {}).get("trace_roots")
                if roots is not None:
                    row["root_in_summary"] = any(Path(p).resolve() == traces.resolve() for p in roots)
        report = path / ".aris/audit-verifier-report.json"
        if verify:
            data = verifier(Path.cwd(), path.resolve())
        elif not report.is_file():
            return dict(row, attention=["No final report here. Check stage and any author pause."],
                        verdict_ceiling="attention_required")
        else:
            data = read(report)
            row["source"] = str(report)
    elif verify:
        raise ValueError("--verify needs a paper directory")
    else:
        data = read(path)
    notes = []
    provisional_note = None
    if "audits" in data:
        row.update(data)
        if data.get("assurance") != "submission" or data.get("overall_assurance") != "accepted":
            notes.append("No accepted submission assurance")
        elif not verify:
            notes.append("Saved report only. Use --verify on the current manuscript before delivery.")
        if (data.get("submission_blocking") is not False or data.get("verifier_exit")
                or data.get("any_problem") or not data["audits"]):
            notes.append("Check verifier")
        for audit in data["audits"]:
            if (audit.get("stale") is not False or audit.get("status") != "OK"
                    or audit.get("verdict") not in ("PASS", "NOT_APPLICABLE")):
                notes.append(audit.get("audit", "audit"))
    elif "phases" in data:
        row.update(run_id=data.get("run_id"), phases=data["phases"], gates=data.get("gates"),
                   policy=data.get("policy"), executor_model=data.get("executor_model"))
        notes.append("State for resuming only. Check original verdicts.")
    else:
        fields = ("purpose status review_completed review_scope_complete review_positive verdict "
                  "claim_supported integrity_status review_independence acceptance_status "
                  "reported_reviewer_model reviewer_model_source independence_verified what_results_support "
                  "what_results_dont_support missing_evidence routing_action "
                  "confidence diagnostic_supported audit audit_scope additional_diagnostics "
                  "suggested_claim_revision next_experiments_needed pending_external_review "
                  "contribution comparability timestamp parsed_verdict")
        row.update({k: data[k] for k in fields.split() if k in data})
        row["response_path"] = response_path(path, data)
        if row["response_path"] is None:
            notes.append("Review response body missing")
        claims = data.get("claims")
        claims = claims if isinstance(claims, list) else []
        unsupported = []
        warnings = []
        for index, claim in enumerate(claims, 1):
            if not isinstance(claim, dict):
                raise ValueError(f"Expected a claim object at position {index} in {path}")
            claim_id = claim.get("claim_id") or claim.get("id") or f"#{index}"
            if claim.get("claim_supported") not in ("yes", True):
                unsupported.append(claim_id)
            if "integrity_status" in claim and str(claim["integrity_status"]).lower() != "pass":
                warnings.append(claim_id)
        reviews = (data, *claims)
        for review in reviews:
            missing = review.get("missing_evidence")
            if (isinstance(missing, str) and missing.strip()) or (
                    isinstance(missing, list) and any(
                        item.strip() if isinstance(item, str) else item for item in missing)):
                notes.append("Missing evidence reported")
                break
        if unsupported:
            row["unsupported_claims"] = unsupported
            notes.append("Claims not established: " + ", ".join(map(str, unsupported)))
        if warnings:
            row["integrity_warnings"] = warnings
            notes.append("Check claim integrity: " + ", ".join(map(str, warnings)))

        complete_statuses = ("ok", "success", "completed", "fallback_used")
        positive_verdicts = ("pass", "yes", "ready", "accepted", "proceed", "keep")
        if any(review.get("pending_external_review") is True for review in reviews):
            notes.append("External review pending")
        review_flags = ("review_completed", "review_scope_complete")
        if (data.get("status") not in complete_statuses
                or any(data.get(key) is not True for key in review_flags)
                or any(claim.get("status", "ok") not in complete_statuses
                       or any(claim.get(key, True) is not True for key in review_flags) for claim in claims)):
            notes.append("Incomplete or unconfirmed review")
        if data.get("review_positive") is not True or any(
                claim.get("review_positive", True) is not True for claim in claims):
            notes.append("No positive review")
        elif any(str(review.get("verdict", "")).strip().lower() not in positive_verdicts
                 for review in reviews if review is data or "verdict" in review):
            notes.append("Read the qualified or workflow-specific verdict")
        has_top_claim = "claim_supported" in data
        is_claim_review = has_top_claim or bool(claims) or data.get("purpose") == "claim-review"
        if (has_top_claim or (is_claim_review and not claims)) and data.get("claim_supported") not in ("yes", True):
            notes.append("Claim not established")
        if is_claim_review and any(review.get("confidence") == "low" for review in reviews):
            notes.append("Low confidence in claim review")
        if "integrity_status" in data and str(data["integrity_status"]).lower() != "pass":
            notes.append("Check integrity audit")
        if (data.get("acceptance_status") != "accepted" or data.get("review_independence") != "cross-family"
                or any(claim.get("acceptance_status", "accepted") != "accepted"
                       or claim.get("review_independence", "cross-family") != "cross-family" for claim in claims)):
            provisional_note = "Acceptance unconfirmed or provisional"
        elif any(
            review.get("independence_verified", data.get("independence_verified")) is not True
            or review.get("reviewer_model_source", data.get("reviewer_model_source"))
            not in ("backend-reported", "host-session-event")
            or not isinstance(model := review.get("reported_reviewer_model", data.get("reported_reviewer_model")), str)
            or not model.strip()
            or model.strip().lower() == "unknown"
            for review in reviews
        ):
            provisional_note = "Independent identity unverified. Preserve the recorded verdict."
        if provisional_note:
            notes.append(provisional_note)
    if row.get("root_in_summary") is False:
        notes.append("Output traces absent from project summary")
    ceiling = "accepted"
    if notes:
        ceiling = "provisional" if notes == [provisional_note] else "attention_required"
    return dict(row, attention=notes, verdict_ceiling=ceiling)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("preflight", help="Check a review-bearing stage from the project root")
    start.add_argument("skills", nargs="+")
    start.add_argument("--allow", nargs="+", default=[], help="Tools declared available and authorized by caller")
    start.add_argument("--continue-review", action="store_true")
    start.add_argument("--host", default="codex")
    for name in ("reviewer", "model", "effort", "tier", "venue"):
        start.add_argument("--" + name)
    start.add_argument("--submission", action="store_true")
    check = commands.add_parser("receipt", help="Inspect saved evidence, not the whole research conclusion")
    check.add_argument("paths", type=Path, nargs="+")
    check.add_argument("--verify", action="store_true", help="Rerun stock submission verifier to temporary JSON")
    args = parser.parse_args()
    if args.command == "preflight":
        result = preflight(args)
        attention = bool(result["missing"])
    else:
        result = [receipt(p, args.verify) for p in args.paths]
        attention = any(r["attention"] for r in result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(attention)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except (OSError, ValueError, SyntaxError, subprocess.CalledProcessError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
