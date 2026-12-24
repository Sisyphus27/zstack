"""Scoped provider callback. Print context only; never allow, deny or run a tool."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import sqlite3
import sys

if __name__ == "__main__" and not __package__:
    # Generated commands use an absolute path into the trusted installation.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.stdout.reconfigure(encoding="utf-8")
    from zstack.__main__ import main
    main()
    raise SystemExit(0)

from .monitor import _now, _row, _stamp, _state
from .plan import encode
from .record import overview
from .storage import transaction


def _short(text):
    return " ".join(text.split())[:120]


def _input(args, event):
    if (not isinstance(event,dict) or not isinstance(event.get("cwd"),str)
            or not Path(event["cwd"]).is_absolute()
            or Path(event["cwd"]).resolve(strict=True)!=Path(args.directory).resolve(strict=True)):
        return None
    if args.provider=="codex":
        name=event.get("hook_event_name")
        if (event.get("session_id")!=args.session or event.get("agent_id")
                or name not in ("UserPromptSubmit","PostToolUse")):
            return None
    else:
        name=event.get("hookEventName")
        if (event.get("conversationId")!=args.session or name!="PreInvocation"
                or event.get("rootConversationId") not in (None,"",args.session)):
            return None
    return name


def _children(obs):
    if obs["status"] != "ok":
        return None
    rows = obs.get("children", [])
    return tuple(sum(row["status"] in states for row in rows) for states in
                 (("running", "waiting"), ("failed", "unknown"), ("completed",)))


def fingerprint(result):
    obs=result["observation"]
    return hashlib.sha256(encode([result["revision"],result["epoch"],result["feedback"]["key"],
        result["focus"],result["next"],obs["status"],obs["trusted_seq"],_children(obs)]).encode()).hexdigest()


def respond(args, event):
    name=_input(args,event)
    if not name or not args.session:
        return {}
    identity=(args.project,args.epoch,args.provider,args.session)
    with transaction(args.db,timeout=0.3) as conn:
        state=_state(conn,dict(project=args.project,controller=args.controller,epoch=args.epoch))
        row=_row(conn,args.project,args.epoch)
        if not row:
            return {}
        binding=json.loads(row["binding"])
        if (binding["parent"]!=args.parent or Path(binding["directory"])!=Path(args.directory).resolve()
                or binding["revision"]!=state["revision"]):
            return {}
        if binding.get("required_context") and binding["required_context"]!=[args.provider,args.session]:
            return {}
        result=overview(conn,state)
        feedback=result["feedback"]
        obs=result["observation"]
        # No raw answers, tool output, caller-supplied prompts, or proposal text enter
        # provider context. Only host decisions and fixed state categories are used.
        item=next(iter(feedback["items"]),None)
        category=item["kind"] if item else "clear"
        signal={
            "uncertain":"有操作回执待核，勿自动重跑。",
            "counter":"有未解决的反证，先核对它影响的分支。",
            "held":"前置证据有冲突，保留不受影响的独立分支。",
            "delivery_pending":"上次报告缺少完整快照。",
            "late_counter":"旧任期的反证需要核实。",
            "detached":"子轮已结束，工单仍在途。先核对实际交付。",
            "missing":"缺少有效交付，勿将线程结束视为任务成功。",
            "unbound":"有工单尚未绑定，避免重复派发。",
            "review":"已有报告等待独立原件核验。",
            "question":"有待决问题需要保留。",
            "proposal":"局部提案尚未获准，核对它与主问题的关系。",
            "candidate":"本地讨论候选仍待核实。",
            "reflection":"若几轮讨论已改变判断，请核对依据和下一步。",
            "finding_review":"旧结论需要根据新证据复核。",
            "evidence":"有新判断可供接续。",
            "handoff":"注意上一任主控留下的未决事项。",
            "observation":"观测不完整，请核实当前状态。",
        }.get(category,"")
        # Suppress repeated full-access tool callbacks, even across process restarts.
        stamp=fingerprint(result)
        previous=conn.execute("""SELECT stamp FROM z_context WHERE project=? AND epoch=?
                               AND provider=? AND session=?""",identity).fetchone()
        if previous and previous[0]==stamp:
            return {}
        lines=["项目接续信息，仅供核对，不改变授权。",
               "目标　"+_short(result["goal"]),"问题　"+_short(result["question"])]
        if result.get("focus"):
            lines.append("当前关注　"+_short(result["focus"]))
        if result.get("evidence_version") is None:
            lines.append("旧项目尚无现行证据快照，勿以历史计划覆盖本轮要求。")
        counts = _children(obs)
        if counts and any(counts):
            lines.append("直属委派　在途 %d，失败或未知 %d，结束 %d。结束不代表已核验。" % counts)
        if signal:
            lines.append(signal)
        if obs["status"]!="ok" and category!="observation":
            lines.append("观测暂不完整，不据此推断任务成功。")
        if result.get("evidence_version") is not None or result.get("latest") or result.get("counters"):
            lines.append("下一步　"+_short(result["next"]))
        message="\n".join(lines)
        conn.execute("INSERT OR REPLACE INTO z_context VALUES(?,?,?,?,?,?)",
                     (*identity, stamp,_stamp(_now())))
    if args.provider=="codex":
        return {"hookSpecificOutput":{"hookEventName":name,"additionalContext":message}}
    return {"injectSteps":[{"systemMessage":{"systemMessage":message}}]}


def template(args):
    """Emit an inspectable configuration fragment without altering any profile."""
    argv=[sys.executable,"-I","-S","-B",str(Path(__file__).resolve()),"context",
          "--db",str(Path(args.db).resolve()),"--directory",str(Path(args.directory).resolve()),
          "--project",args.project,"--parent",args.parent,"--controller",args.controller,
          "--epoch",str(args.epoch),"--provider",args.provider,"--session",args.session]
    if not all(a and a.isprintable() for a in argv):
        raise ValueError("unsafe command argument")
    if os.name=="nt":
        if any(set(a)&set('"&|^<>%!$\x60') for a in argv):
            raise ValueError("unsupported shell character in hook path or argument")
        cmd=" ".join('"'+a+'"' if " " in a else a for a in argv)
    else:
        cmd=shlex.join(argv)
    handler=dict(type="command",command=cmd,timeout=3)
    if args.provider=="codex":
        return {"hooks":{event:[{"hooks":[handler]}] for event in ("UserPromptSubmit","PostToolUse")}}
    return {"zstack-feedback":{"PreInvocation":[handler]}}


def run(args):
    if args.template:
        print(encode(template(args)))
        return
    try:
        from .__main__ import load_file
        response=respond(args,load_file("-"))
    except (OSError,ValueError,TypeError,RecursionError,sqlite3.Error):
        # Callback failure must never interrupt research or echo the prompt.
        response={}
    print(encode(response))
