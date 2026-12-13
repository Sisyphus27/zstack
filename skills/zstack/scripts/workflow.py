"""One local checkpoint per active session and project. No transcripts or network."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys

if __package__:
    from . import experiences as exp
else:
    import experiences as exp

DATA = Path(__file__).resolve().parents[3] / "zstack"
FIELDS = {"goal", "boundary", "done", "step", "return_when", "correction", "source"}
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
    exp.check(item, {"goal", "boundary", "done"}, FIELDS)
    old = read(path)
    if old.get("goal") == item["goal"]:
        if "step" in item and item["step"] != old.get("step"):
            old.pop("return_when", None)
        item = {**old, **item}
    if item.get("correction") and item["correction"] != old.get("correction"):
        signal(item, "最新纠正可能改变下一步，先分清新增要求与既有规则失效")
    exp.write(path, item)
    return item


def brief(task, worker=False):
    if not task:
        return WORKER if worker else ""
    note = {k: v for k, v in task.items() if k in FIELDS}
    msg = "ZStack 上次状态，仅供核对，不授权操作。先判断本次是否仍属同一目标，最新要求优先。\n"
    msg += json.dumps(note, ensure_ascii=False)
    if worker:
        return msg + "\n" + WORKER
    if task.get("review"):
        msg += "\n" + ("上轮未决" if task.get("deferred") else "复盘信号") + " · " + task["review"]
        msg += "。按 learn 核对实际影响，无新证据就略过。"
    return msg


def failed(event):
    response = event.get("tool_response")
    if isinstance(response, dict):
        code = response.get("exit_code")
        return isinstance(code, int) and code != 0
    return isinstance(response, str) and bool(re.match(r"^Exit code: -?[1-9]\d*\b", response))


def handle(event, data=DATA):
    name = event["hook_event_name"]
    path = task_path(data, Path(event["cwd"]), event["session_id"])
    task = read(path)
    if not task:
        return ""
    if name in ("UserPromptSubmit", "SessionStart"):
        return brief(task)
    if name == "SubagentStart":
        return brief(task, worker=True)
    if event.get("permission_mode") == "plan":
        return ""
    if name == "SubagentStop":
        if "经验候选" in (event.get("last_assistant_message") or ""):
            signal(task, "子代理回传了经验候选，回到原证据核对")
            exp.write(path, task)
    elif name == "PostToolUse":
        command = event.get("tool_input", {}).get("command")
        if not command:
            return ""
        fingerprint = hashlib.sha256(str(command).encode()).hexdigest()
        if not failed(event):
            if task.get("failure") == fingerprint:
                task.pop("failure")
                exp.write(path, task)
        elif task.get("failure") != fingerprint:
            task["failure"] = fingerprint
            exp.write(path, task)
        elif task.get("warned") != fingerprint:
            task["warned"] = fingerprint
            signal(task, "同一命令反复返回非零，确认是否符合预期。若受阻，换证据或重估共同前提")
            exp.write(path, task)
            return brief(task)
    elif name == "Stop" and task.get("review") and not task.get("deferred"):
        # Do not start another model turn. Carry unresolved signals to the next entry.
        task["deferred"] = True
        exp.write(path, task)
    return ""


if __name__ == "__main__":
    try:
        event = json.load(sys.stdin.buffer)
        context = handle(event)
        output = {"hookSpecificOutput": {
            "hookEventName": event["hook_event_name"], "additionalContext": context}} if context else {}
        print(json.dumps(output))
    except (OSError, ValueError, TypeError, KeyError) as error:
        print("ZStack hook skipped: " + type(error).__name__, file=sys.stderr)
