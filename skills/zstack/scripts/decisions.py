"""Local pstack show-me-your-work logs. Only explicit checkpoints, never prompts."""
from datetime import datetime, timezone
import hashlib
import os

if __package__:
    from . import experiences as exp, pstack, workflow
else:
    import experiences as exp
    import pstack
    import workflow


def folder(data, project):
    key = hashlib.sha256(os.path.normcase(str(project)).encode()).hexdigest()[:24]
    return data / "decisions" / key


def cell(value):
    value = " ".join(value.replace("\t", " ").splitlines()).strip()
    return "'" + value if value.startswith(("=", "+", "-", "@")) else value


def record(data, project, path, task, phase, decision, why, evidence, result):
    template = pstack.ROOT / "skills/show-me-your-work/references/decision-log-template.tsv"
    goal = hashlib.sha256(task["goal"].encode()).hexdigest()[:12]
    log = folder(data, project) / f"{path.stem}-{goal}.tsv"
    log.parent.mkdir(parents=True, exist_ok=True)
    row = [datetime.now(timezone.utc).isoformat(timespec="seconds"), phase, decision, why, evidence, result]
    with log.open("a", encoding="utf-8", newline="") as output:
        if not output.tell():
            output.write(template.read_text(encoding="utf-8"))
        output.write("\t".join(map(cell, row)) + "\n")


def checkpoint(data, project, path, old, task):
    def log(*fields):
        record(data, project, path, task, *fields)

    if not old.get("project") or task["goal"] != old["goal"]:
        old = {}
        log("start", task["goal"], "、".join(workflow.criteria(task)),
            task.get("source", ""), "待验收")
    if any(task.get(k) != old.get(k) for k in ("correction", "result", "impact", "hold")):
        correction = task.get("correction") if task.get("correction") != old.get("correction") else None
        log(task.get("playbook", "进展"), correction or task.get("step", task["goal"]),
            task.get("impact", ""), task.get("source", ""),
            task.get("hold") or task.get("result", "待核实"))
    if task.get("work") != old.get("work"):
        log("交接", task["goal"], "按回执接续", task.get("source", ""), " / ".join(workflow.receipts(task)))
    for target, proof in task["proof"].items():
        if old.get("proof", {}).get(target) != proof:
            log("验收", target, task["goal"], proof, "已核对")
    for target in old.get("proof", {}).keys() - task["proof"].keys():
        log("纠正", target, task.get("correction", "撤回依据"), task.get("source", ""), "不再采信")


def recall(data, project, query):
    """Return the last decision plus the best matching evidence in each relevant run."""
    words = exp.terms(query)
    matches = []
    for log in folder(data, project).glob("*.tsv"):
        rows = log.read_text(encoding="utf-8").splitlines()[1:]
        if not rows:
            continue
        scores = [len(words & exp.terms(row)) for row in rows]
        score = max(scores)
        if words and not score:
            continue
        # Opening and final rows often repeat the goal. Also show the matching decision between them.
        hit = max(range(1, len(rows)-1), key=lambda i: (scores[i], i), default=0)
        selected = [rows[i].replace("\t", " · ") for i in sorted({0, hit, len(rows)-1})]
        matches.append((score, log.stat().st_mtime, str(log) + "\n" + "\n".join(selected)))
    if matches:
        return "本项目决策线索（核对原件，不授予权限）\n" + "\n".join(m[2] for m in sorted(matches, reverse=True)[:3])
    return ""
