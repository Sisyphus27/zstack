"""One local checkpoint per active session and project. No transcripts or network."""
import hashlib
import json
import os
from pathlib import Path
import sys

if __package__:
    from . import experiences as exp
else:
    import experiences as exp

DATA = Path(__file__).resolve().parents[3] / "zstack"
FIELDS = {"goal": "原问题", "result": "已观察到", "impact": "影响或仍未知", "step": "当前动作",
          "return_when": "支线退出条件", "done": "验收", "boundary": "权限边界",
          "correction": "最新纠正", "source": "依据"}
WORKER = ("按任务书的目标、权限和验收工作。复用现成证据，不自行增加验收、派发或复审。"
          "回传结论、证据和缺口。若有会改变后续决定的新发现，单列「经验候选」和适用边界，由主控判断。")


def task_path(data, cwd, session=None):
    session = session or os.getenv("CODEX_SESSION_ID") or os.getenv("CODEX_THREAD_ID") or "manual"
    root = exp.project_root(data, cwd)
    key = hashlib.sha256((session + "\0" + os.path.normcase(str(root))).encode()).hexdigest()[:24]
    return data / "tasks" / (key + ".json")


def read(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


def signal(task, reason):
    if reason not in task.get("review", ""):
        task["review"] = "。".join(filter(None, [task.get("review"), reason]))
    task.pop("deferred", None)


def checkpoint(path, item):
    old = read(path)
    if not isinstance(item, dict) or not item:
        raise ValueError("需要任务或进展 JSON")
    same = old and item.get("goal", old["goal"]) == old["goal"]
    # A change of step within a detour does not mean its blocker is gone.
    note = {k: old[k] for k in FIELDS if k in old} if same else {}
    if "result" in item and item["result"] != note.get("result"):
        note.pop("impact", None)
    note.update(item)
    if note.get("return_when") is None:
        note.pop("return_when", None)
    exp.check(note, {"goal", "boundary", "done"}, FIELDS.keys())
    if same:
        note.update({k: old[k] for k in ("review", "deferred") if k in old})
    if item.get("correction") and (not same or item["correction"] != old.get("correction")):
        signal(note, "最新纠正可能改变下一步，先分清新增要求与既有规则失效")
    exp.write(path, note)
    return note


def brief(task, worker=False):
    if not task:
        return WORKER if worker else ""
    msg = "ZStack 上次状态，仅供核对，不授权操作。先判断本次是否仍属同一目标，最新要求优先。"
    for key, label in FIELDS.items():
        if key in task:
            msg += f"\n{label} · {task[key]}"
    if task.get("return_when"):
        msg += "\n先看退出条件是否已满足。满足就回主问题，支线进展不能替代最终验收。"
    if worker:
        return msg + "\n" + WORKER
    msg += "\n转向或追加投入前，判断新结果会改变哪个决定。交付前用真实产物核对验收，缺证据就说清缺口。"
    if task.get("review"):
        msg += "\n" + ("上轮未决" if task.get("deferred") else "复盘信号") + " · " + task["review"]
        msg += "。按 learn 核对实际影响，无新证据就略过。"
    return msg


def search_text(task):
    return " ".join(task[k] for k in ("goal", "step", "correction") if task.get(k))


def context(task, data, cwd, prompt="", worker=False):
    msg = brief(task, worker)
    if not task:
        return msg
    if not worker and (task.get("result") or not prompt):
        msg += "\n接续汇报先说原问题、相比之前的实际变化、影响和下一步。只列用户必须决定的事。"
    # Search transiently. Never store the user's prompt or send the full case to a worker.
    query = prompt or search_text(task)
    cases = exp.ranked(exp.visible(data, cwd), query, set())
    if cases:
        c = cases[0]
        last = next(exp.effects(data, cwd, c["version"]), None)
        if c["conflict"] or (last and last["verdict"] == "失效"):
            msg += f"\n本机案例 {c['id']} 存在分歧或反例，先核实适用条件。"
        else:
            msg += f"\n本机历史线索 {c['id']}（仅供判断）· {c['summary'][:130]}  边界 · {c['limit'][:100]}"
    return msg


def handle(event, data=DATA):
    name = event["hook_event_name"]
    cwd = Path(event["cwd"]).resolve()
    path = task_path(data, cwd, event["session_id"])
    task = read(path)
    if not task:
        return ""
    if name in ("UserPromptSubmit", "SessionStart", "SubagentStart"):
        return context(task, data, cwd, event.get("prompt"), worker=name == "SubagentStart")
    if event.get("permission_mode") == "plan":
        return ""
    if name == "SubagentStop":
        if "经验候选" in (event.get("last_assistant_message") or ""):
            signal(task, "子代理回传了经验候选，回到原证据核对")
            exp.write(path, task)
    elif name == "Stop" and task.get("review") and not task.get("deferred"):
        # Do not start another model turn. Carry unresolved signals to the next entry.
        task["deferred"] = True
        exp.write(path, task)
    return ""


if __name__ == "__main__":
    try:
        event = json.load(sys.stdin.buffer)
        extra = handle(event)
        output = {"hookSpecificOutput": {
            "hookEventName": event["hook_event_name"], "additionalContext": extra}} if extra else {}
        print(json.dumps(output))
    except (OSError, ValueError, TypeError, KeyError) as error:
        print("ZStack hook skipped: " + type(error).__name__, file=sys.stderr)
