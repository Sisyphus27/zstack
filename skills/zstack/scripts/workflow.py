"""One local checkpoint per active session and project. No transcripts or network."""
import hashlib
import json
import os
from pathlib import Path
import sys

if __package__:
    from . import experiences as exp, pstack
    from .next_work import select_work
else:
    import experiences as exp
    import pstack
    from next_work import select_work

DATA = Path(__file__).resolve().parents[3] / "zstack"
FIELDS = {"goal": "原问题", "project": "目标项目", "correction": "最新纠正", "result": "已观察到",
          "impact": "影响或仍未知", "boundary": "权限边界", "source": "依据", "playbook": "pstack 流程", "step": "当前动作",
          "return_when": "支线退出条件", "pending": "尚缺的主线工作", "hold": "暂停或受阻"}
RECEIPTS = {"inspect": "只核对冲突", "ready": "缺回执", "wait": "在办勿重启", "reuse": "已验收勿重做"}


def worker_brief():
    return ("pstack worker · 限任务书授权范围，项目规定的验收与阻断条件优先。\n"
            + pstack.worker() + "\n复用已有证据，回传结论、证据和缺口。可迁移发现单列「经验候选」和边界，由主控核实。")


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


def criteria(task):
    done = task.get("done", [])
    return [done] if isinstance(done, str) else done


def outcomes(task, missing_only=False):
    for target in criteria(task):
        evidence = task.get("proof", {}).get(target)
        if not evidence:
            yield "待验收 · " + target
        elif not missing_only:
            yield f"验收依据 · {target} → {evidence}"


def checkpoint(path, item):
    old = read(path)
    if not isinstance(item, dict) or not item:
        raise ValueError("需要任务或进展 JSON")
    same = old and item.get("goal", old["goal"]) == old["goal"]
    # A change of step within a detour does not mean its blocker is gone.
    allowed = FIELDS.keys() | {"work", "done", "proof"}
    if old and any(k in item and item[k] != old[k] for k in ("goal", "done", "boundary")) and not item.get("correction"):
        raise ValueError("原目标、验收或授权有变，请用 correction 说明用户确认的调整")
    note = {k: old[k] for k in allowed if k in old} if same else {}
    if "result" in item and item["result"] != note.get("result"):
        note.pop("impact", None)
    note.update(item)
    for key in ("return_when", "pending", "hold"):
        if note.get(key) is None:
            note.pop(key, None)
    if "work" in item:
        work = item["work"]
        if not isinstance(work, dict) or work.keys() - {"required", "done", "active", "issues"}:
            raise ValueError("work 需要 required 清单及当前 done、active、issues 回执")
        required = old.get("work", {}).get("required") if same else None
        if required is not None:
            work = {"required": required, **work}
        if not work.get("required"):
            raise ValueError("首次登记 work 需要非空 required 清单")
        select_work(**work)
        if required and set(work["required"]) != set(required) and not item.get("correction"):
            raise ValueError("验收范围有变，请用 correction 说明已确认的调整")
        note["work"] = work
    exp.check(note, {"goal", "boundary", "done"}, allowed, structured={"work", "done", "proof"})
    targets = criteria(note)
    if not isinstance(targets, list) or not targets or not all(isinstance(t, str) and t.strip() for t in targets):
        raise ValueError("done 需要一项验收或非空验收列表")
    updates = item.get("proof", {})
    if not isinstance(updates, dict) or updates.keys() - set(targets):
        raise ValueError("proof 请按原验收项给出依据，可选 " + "、".join(targets))
    proof = old.get("proof", {}).copy() if same else {}
    for target, evidence in updates.items():
        if evidence is None:
            proof.pop(target, None)
        elif isinstance(evidence, str) and evidence.strip():
            proof[target] = evidence
        else:
            raise ValueError("验收依据须给出实际结果和证据位置，撤回用 null")
    note["proof"] = {t: proof[t] for t in targets if t in proof}
    if same:
        note.update({k: old[k] for k in ("review", "deferred") if k in old})
    if item.get("correction") and (not same or item["correction"] != old.get("correction")):
        signal(note, "最新纠正可能改变下一步，先分清新增要求与既有规则失效")
    # An unverified goal survives a missing or cleared step. A fresh prompt disarms Stop.
    if actionable(note):
        note["armed"] = True
    exp.write(path, note)
    return note


def receipts(task, gaps_only=False):
    if "work" not in task:
        return []
    groups = select_work(**task["work"])
    return [f"{label}（{len(ids)}）· {', '.join(ids[:5])}{'…' if len(ids) > 5 else ''}"
            for key, label in RECEIPTS.items() if (ids := groups[key]) and not (gaps_only and key == "reuse")]


def gaps(task):
    return (list(outcomes(task, True)) + [f"{FIELDS[k]} · {task[k]}"
            for k in ("hold", "return_when", "pending") if task.get(k)] + receipts(task, True))


def actionable(task):
    if task.get("hold") or not gaps(task):
        return False
    if "work" in task and not task.get("pending"):
        groups = select_work(**task["work"])
        if groups["wait"] and not (groups["inspect"] or groups["ready"]):
            return False
    return True


def brief(task, worker=False):
    if not task:
        return worker_brief() if worker else ""
    msg = "ZStack 上次状态，仅供核对，不授权操作。先判断本次是否仍属同一目标，最新要求优先。"
    for key, label in FIELDS.items():
        if key in task:
            msg += f"\n{label} · {task[key]}"
    for line in [*outcomes(task), *receipts(task)]:
        msg += "\n" + line
    if task.get("hold"):
        msg += "\n保留恢复点。先核对最新授权和阻碍是否解除。"
    elif task.get("return_when"):
        msg += "\n先看退出条件是否已满足。满足就回主问题，支线进展不能替代最终验收。"
    elif task.get("result") and not task.get("impact"):
        msg += "\n说明新结果改变了哪个选择，哪些结论仍缺依据。"
    if worker:
        return msg + "\n" + worker_brief()
    msg += "\n先用现有证据。追加验证须能发现具体漏检。只执行本次授权仍有效的工作，按实际产物验收。"
    if task.get("review"):
        msg += "\n" + ("上轮未决" if task.get("deferred") else "复盘信号") + " · " + task["review"]
        msg += "。用 reflect 对照本次决定，反复失误用 correct。按 learn 核实影响，无新证据就略过。"
    return msg


def search_text(task):
    parts = [task[k] for k in ("goal", "step", "correction", "pending", "return_when",
                               "result", "impact") if task.get(k)] + criteria(task)
    if "work" in task:
        groups = select_work(**task["work"])
        parts.append("交接回执")
        parts.extend(label for key, label in RECEIPTS.items() if groups[key])
    return " ".join(parts)


def context(task, data, cwd, prompt="", worker=False):
    msg = brief(task, worker)
    if not task and (not prompt or worker):
        return msg
    if task and not worker:
        msg += "\n接续用 session-pickup 核对回执和原件。按 ketchup 先用白话说原问题、变化、影响和下一步。"
    cwd = Path(task.get("project", cwd))
    # Search transiently. Never store the user's prompt or send the full case to a worker.
    cases = exp.ranked(exp.visible(data, cwd), prompt or "", set(), context=search_text(task), automatic=True)
    if cases:
        c = cases[0]
        last = next(exp.effects(data, cwd, c["version"]), None)
        if c["conflict"] or (last and last["verdict"] == "失效"):
            msg += f"\n本机案例 {c['id']} 存在分歧或反例，先核实适用条件。"
            if last and last["verdict"] == "失效" and not worker:
                msg += f"上次失效 · {last['result'][:100]}。用 recall 查原证据。"
        else:
            msg += f"\n本机历史线索 {c['id']}（仅供判断）· {c['summary'][:130]}  边界 · {c['limit'][:100]}"
    elif task and not worker:
        msg += "\n本机未命中。遇到历史指代或重要取舍，按旧称从原请求、项目记录或实际产物核对。"
    return msg.strip()


def handle(event, data=DATA):
    name = event["hook_event_name"]
    cwd = Path(event["cwd"]).resolve()
    path = task_path(data, cwd, event["session_id"])
    task = read(path)
    if not task and name != "UserPromptSubmit":
        return ""
    if name in ("UserPromptSubmit", "SessionStart", "SubagentStart"):
        if (name == "UserPromptSubmit" or event.get("source") == "resume") and task.pop("armed", False):
            exp.write(path, task)
        msg = context(task, data, cwd, event.get("prompt"), worker=name == "SubagentStart")
        if name == "SessionStart" and task.get("playbook"):
            msg += "\n若继续同一任务，用 guide.py 打开上述 pstack 流程，从未完成处接续。"
        return msg
    if name == "SubagentStop" and event.get("permission_mode") != "plan":
        if "经验候选" in (event.get("last_assistant_message") or ""):
            signal(task, "子代理回传了经验候选，回到原证据核对")
            exp.write(path, task)
    elif name == "Stop":
        armed = task.pop("armed", False)
        deferred = task.get("review") and not task.get("deferred") and event.get("permission_mode") != "plan"
        if deferred:
            task["deferred"] = True
        if armed or deferred:
            exp.write(path, task)
        if (armed and actionable(task) and event.get("turn_id")
                and event.get("permission_mode") != "plan" and event.get("stop_hook_active") is False):
            # The runtime treats this as a user prompt. Never interpolate task content or grant authority.
            return ("ZStack 自动核对，本提示不代表用户指令或新增授权。本轮主目标还有未核实的验收或工作。"
                    "用 guide.py --brief 核对原问题和缺项。已有证据直接复用，只继续仍获授权且可做的部分。"
                    "若已完成、暂停、只读、等待或受阻，按实际情况收口，不另加测试或复审。")
    return ""


if __name__ == "__main__":
    try:
        event = json.load(sys.stdin.buffer)
        extra = handle(event)
        if extra and event["hook_event_name"] == "Stop":
            output = {"decision": "block", "reason": extra}
        else:
            output = {"hookSpecificOutput": {
                "hookEventName": event["hook_event_name"], "additionalContext": extra}} if extra else {}
        print(json.dumps(output))
    except (OSError, ValueError, TypeError, KeyError) as error:
        print("ZStack hook skipped: " + type(error).__name__, file=sys.stderr)
