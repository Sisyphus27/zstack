"""Scoped provider callback. Print context only; never allow, deny or run a tool."""
import hashlib
import json
import os
import re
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
        names=("Stop",) if getattr(args,"stop",False) else ("UserPromptSubmit","PostToolUse")
        if (event.get("session_id")!=args.session or event.get("agent_id")
                or name not in names):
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


# These labels can only narrow a reply. Only the trusted host can enroll work.
_STOPS = {
    "status": "仅报已证、在途和阻塞，区分提交、推送、安装与生效。保留原在途任务。",
    "investigate": "只读核实本轮完整问题。追到原件，交代依据、反例、未证项与最小验证建议。",
    "discuss": "只讨论假设、证据边界和分歧，不从历史建议启动工作。",
    "plan": "只交方案、取舍与验收条件即停，未批准实施。",
    "review": "只读审查，交付可复现问题或未证项，不顺带修复。",
    "execute": "按最新明确要求核对交付和排除项。局部完成后回到主问题，授权内继续到核验或确有阻塞。",
    "resume": "接续前核对原交付、未决分支与在途回执。无有效授权时只恢复待决内容。",
    "pause": "暂停所指分支的新动作，核实实际停止回执，保留独立分支。",
    "unknown": "交付范围待核，旧计划不构成授权。",
}


def classify(raw):
    """Reply hints for common requests, never a source of positive authority."""
    if not isinstance(raw, str) or len(raw)>4096:
        return "unknown"
    s=raw.strip().casefold()
    if re.search(r"(?m)^\s*(?:>|\x60{3}|~~~|用户[:：]|assistant:|user:|<[^>]+>)",s):
        return "unknown"
    s=re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"|\x60[^\x60]*\x60', " ", s)
    stop = r"暂停|停一下|停止|停下|先停|先放一放|先搁|先等等|取消|别再往下|先到这里"
    # A negated stop does not establish a pause or a global read-only request.
    english_stop = r"(?:pause|stop)\b"
    s = re.sub(r"(?:不要|别|不用|不必|do not |don['’]t )\s*(?:再)?(?:" + stop + "|" + english_stop + ")", "", s)
    # A control verb may also be an object, label or file name.
    prefix = r"(?:^|[，,；;。.!！\n])\s*(?:(?:请|你|先|现在|立即|马上|please\b|just\b)\s*)*"
    halt = (prefix + english_stop + r"(?=\s*(?:$|[，,；;。!！\n]|\.(?:$|\s)|"
            r"(?:now|please|the|this|all|it|work|[a-z]+ing)\b|这个|那个|当前))")
    directive = (r"(?:" + prefix + r"|先|立即|务必|马上|给我|就|全部|请|决定|我想|把.{1,20})"
                 r"(?:暂停|停止|取消)(?!按钮|键|开关|事件|回调|机制|条件|命令|信号|原因|时间)")
    if (re.search(r"先停|停一下|停下|先放一放|先搁|先等等|别再往下|先到这里",s)
            or re.search(directive,s) or re.search(halt,s)):
        return "pause"
    first = re.split(r"[。!！]|\.(?=\s|$)",s,maxsplit=1)[0].lstrip(" ，,、")
    question = r"[?？]|能否|可否|能不能|吗|是否|假如|如果|据说|了没有|了没|(?:完|好)没(?:有)?"
    inquiry = r"如何|怎么|怎样|什么情况|到哪|多久|有没有"
    reported = (r"(?<!能)不能|不可(?:以)?(?:直接|现在|执行)|不得|并非|不是|不该|不应|无需|暂缓|"
                r"曾经|说过|当时|原话|之前说|提到过|误操作|"
                r"\b(?:never|cannot|should not|used to|previously|instead of)\b")
    action = (r"实施|推进|做完|做|启动|运行|执行|修复|修完|修好|改完|改好|改动|修改|"
              r"部署|推送|提交|发布|更新|验证|测试|完成|放到|跑")
    direct = (r"^(?:(?:请|那你就|那你|那就|你先|直接|现在|先|麻烦|替我|帮我|继续|接着|获准|开始|照)\s*)*"
              r"(?:按.{0,16}?(?:先|计划)\s*)?(?:把.{0,32}?)?(" + action + r"|改(?=吧|一下|代码|$))"
              r"|^(?:please\s+)?(implement|run|deploy|apply|fix)\b")
    if re.search(r"(?:给|要|提|出|写|提供|设计).{0,14}(?:方案|修改方式|实施步骤)|只.{0,3}规划|"
                 r"(?:先|修改的).{0,6}(?:思路|样例|预览)|怎么安排|打算怎么|等我.{0,5}(?:再|批准|同意|确认)|plan only",s):
        return "plan"
    negative = r"(?:不要|别|禁止|不许|不用|先不|没让你)\s*(?:去|再)?\s*"
    english_negative = r"(?:do not|don['’]t)\s+"
    read_only_scope = (r"只读|只(?:要|需)?(?:解释|分析|查|讨论|看|审|列|核对|核实|比较)|read.only|no changes|"
                       r"(?:但是?|不过|现在)\s*仅|" + negative +
                       r"(?:动|修改|改|修|写)(?:代码|文件|任何|(?=$|[，,。.!！；;]))|" +
                       english_negative + r"(?:change|modify|edit)\s+(?:the\s+)?(?:code|files|anything)\b")
    status_only = r"只(?:要|需)?(?:汇报|报告|反馈)(?:一下)?(?:进度|进展|情况|状态)"
    readonly = (read_only_scope + "|" + negative +
                r"(?:动|改|修|写|推|执行|部署|启动|训练|提交|发布)|" + english_negative)
    # A downstream exclusion can start its own clause without punctuation.
    clause = r"[，,；;]|(?:但是?|不过)\s*(?=" + negative + r"(?:部署|推送|提交|发布))"
    parts = re.split(clause,first,maxsplit=2)
    primary = parts[0]
    # A declared goal or a first step may introduce an explicit second
    # directive. Do not search arbitrary quoted/reported clauses for verbs.
    if len(parts)>1 and not re.search(readonly+"|"+reported+r"|比如|举.{0,3}例|例子|假设|转述|说过|如果|假如",primary):
        next_part=parts[1].strip()
        if (re.match(r"^(?:请)?(?:你)?先(?:分析|核对|判断|评估|检查|调查|查清|解释)",primary)
                and re.match(r"^(?:然后|再|接着)",next_part)):
            primary=re.sub(r"^(?:然后|再)\s*","",next_part)
        elif (re.match(r"^我(?:们)?(?:想|要|希望|需要)",primary)
              and re.match(r"^(?:请|帮我|麻烦|替我)",next_part)):
            primary=next_part
    command=re.match(direct,primary)
    nominal = r"\s*(?:的\s*)?(?:之前|前|时候|时|进度|情况|状态|结果|问题|原因|方案|计划)"
    if command and not re.match(nominal,primary[command.end():]):
        verb=command[1] or command[2]
        report = r"(?:完(?:成)?|好|后)[，, ]*(?:再)?(?:汇报|报告)(?:一下)?(?:进度|结果|情况|状态|进展)(?:如何|怎么样|怎样)?"
        negated_verb = "(?:" + negative + "|" + english_negative + ")" + re.escape(verb)
        # In "请验证一下，X 能不能工作" the subordinate clause is the
        # object of the check. Questions about permission stay restrictive.
        check_object = (verb in ("验证","测试") and primary==parts[0]
                        and re.search(r".+(?:能不能|能否|是否).+",first[command.end():].strip())
                        and not re.search(r"如果|假如|[?？]|吗|可以|可否|据说|了没",first))
        if ((check_object or not re.search(question,first))
                and not re.search(reported,first)
                and not re.search(inquiry,re.sub(report," ",first))
                and not re.search(readonly,primary)
                and not re.search(read_only_scope + "|" + status_only + "|" + negated_verb,s)):
            return "execute"
    if re.search(readonly,s):
        return "review" if re.search(r"审|检验|核查|review",s) else "investigate"
    if re.search(r"先.{0,5}(?:讲清|解释|分析|判断|评估|说明)|要不要|是否应该|之后再说",s):
        return "investigate"
    # Only a compact display hint. General question particles, duration and
    # tense cannot distinguish an investigation from a progress request.
    if re.search(r"汇报|进度|进展|到哪|status\b|progress\b",s):
        return "status"
    if re.search(reported + r"|假设",s):
        return "discuss"
    if re.search(r"^(?:请)?(?:独立)?(?:审查|复核|核查|review\b)|冷审",s):
        return "review"
    if not re.search(question,first):
        if re.fullmatch(r"(?:请|那就)?(?:继续|接着来|continue|resume)[呀吧。.!！ ]*",s.strip(" ，,、")) or re.search(
                r"(?:接着|继续).{0,12}(?:上次|剩下|未完|没做完)",first):
            return "resume"
    if re.search(r"查一查|调查|分析|原因|为什么|investigate|explain",s):
        return "investigate"
    if re.search(r"[?？]|区别|讨论|比较|差异|怎么看|discuss|compare",s):
        return "discuss"
    return "unknown"


def _request(conn,state):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='z_requests'").fetchone():
        return None
    row=conn.execute("""SELECT epoch,revision,body FROM z_requests WHERE project=? AND epoch<=? AND revision<=?
                     ORDER BY revision DESC,epoch DESC LIMIT 1""",
                     (state["project"],state["epoch"],state["revision"])).fetchone()
    if not row:
        return None
    if row["revision"]!=state["revision"]:
        # A new plan retires the request, while the project remains managed.
        return dict(mode="resume",deliverable="unknown",owner=None,turn=None,after=0)
    data=json.loads(row["body"])
    if row["epoch"]!=state["epoch"]:
        # Never transfer a provider identity or a positive intent on handoff.
        data.update(mode="resume",owner=None,turn=None)
        data.pop("ref",None)
        data.pop("anchor",None)
        data.pop("inquiry",None)
        data.pop("unsettled",None)
    return data


def _tokens(identity,turn):
    token=hashlib.sha256(encode([identity[0],*identity[2:],turn]).encode()).hexdigest() if (
        isinstance(turn,str) and turn.strip() and len(turn)<=256) else None
    owner=hashlib.sha256(encode(identity).encode()).hexdigest()
    return token,owner


def _anchor(ref,run,steer,raw):
    return hashlib.sha256(encode([ref,run,steer,raw.strip()]).encode()).hexdigest()


def _session_for(conn,state,owner):
    sessions = conn.execute("""SELECT session FROM z_context WHERE project=? AND epoch=?
                               AND provider='codex'""", (state["project"],state["epoch"]))
    return next((s for (s,) in sessions if _tokens(
        (state["project"],state["epoch"],"codex",s), None)[1] == owner), None)


def _inquiry_request(conn, state, binding, ticket):
    """Only the current parent may annotate its own reply. This is not a work ref."""
    from .local_t3 import _open, active_user_input, matches_session
    request = _request(conn, state) or {}
    inquiry = request.get("inquiry")
    if (not inquiry or not ticket or ticket != inquiry["ticket"] or not request.get("turn")
            or any(binding.get(k) != state[k] for k in ("project", "controller", "epoch", "revision"))):
        raise ValueError("inactive inquiry")
    sid = _session_for(conn,state,request["owner"])
    with _open(binding["t3"]) as db:
        if not sid or not matches_session(db, binding["directory"], binding["parent"],
                                          provider="codex", session=sid):
            raise ValueError("inactive parent")
        current = active_user_input(db, binding["parent"], ending=False)
        if not current or inquiry["anchor"] != _anchor(ticket, *current):
            raise ValueError("superseded inquiry")
    return request, current


def _save_request(conn, state, request):
    update = conn.execute("""UPDATE z_requests SET body=?
                             WHERE project=? AND epoch=? AND revision=?""",
                          (encode(request),state["project"],state["epoch"],state["revision"]))
    if update.rowcount != 1:
        raise ValueError("request changed")


def inquiry_status(inquiry):
    """Coverage is a controller claim. Only host receipts can verify evidence."""
    n = len(inquiry.get("items", ()))
    reviewed = inquiry.get("reviewed", {})
    status = dict(count=n, pending=[i for i in range(1,n+1) if str(i) not in reviewed],
                  held=bool(inquiry.get("held")), verified=False)
    changed = [i for i in status["pending"] if str(i) in inquiry.get("superseded", {})]
    if changed:
        status["recheck"] = changed
    if "scope_count" in inquiry:
        status["unlisted"]=max(0,inquiry["scope_count"]-n)
    if "verbatim" in inquiry:
        status["verbatim"]=sorted(map(int,inquiry["verbatim"]))
    if "attempt" in inquiry:
        status["stop_answer"]=dict(missing=inquiry["attempt"]["missing"], public_same=None)
    return status


def literal_fingerprint(ticket, phrase):
    return hashlib.sha256((ticket+"\n"+phrase).encode()).hexdigest()


def _answer_attempt(inquiry, run, message):
    """Compare only explicit, per-turn literal commitments. Never interpret model text."""
    if not isinstance(message,str) or len(message)>16384 or not message.strip():
        return dict(missing=None)
    try:
        digest=hashlib.sha256(message.encode()).hexdigest()
    except UnicodeError:
        return dict(missing=None)
    ticket=inquiry["ticket"]
    normalized=" ".join(message.split())
    # Scan once per distinct width. Bound the work while holding the ledger lock.
    groups={}
    for index,(width,expected) in inquiry.get("verbatim",{}).items():
        groups.setdefault(width,{}).setdefault(expected,[]).append(int(index))
    missing=None
    if len(normalized)*len(groups)<=65536:
        missing=[]
        for width,expected in groups.items():
            for start in range(len(normalized)-width+1):
                expected.pop(literal_fingerprint(ticket,normalized[start:start+width]),None)
                if not expected:
                    break
            missing.extend(i for indices in expected.values() for i in indices)
        missing.sort()
    return dict(missing=missing, run=literal_fingerprint(ticket,run),
                digest=literal_fingerprint(ticket,digest))


def _public_match(conn,state,inquiry,obs):
    """A Stop message may precede a continuation. Compare to the final public source."""
    attempt=inquiry.get("attempt",{})
    parent=obs.get("parent") or {}
    run=parent.get("run")
    if (not run or parent.get("status")!="completed" or obs.get("status")!="ok"
            or attempt.get("run")!=literal_fingerprint(inquiry["ticket"],run)):
        return None
    binding=json.loads(_row(conn,state["project"],state["epoch"])["binding"])
    row=conn.execute("""SELECT s.digest FROM z_turns t JOIN z_turn_sources s ON s.id=t.id
                        WHERE t.project=? AND t.revision=? AND t.epoch=? AND t.parent=? AND t.run=?""",
                     (state["project"],state["revision"],state["epoch"],binding["parent"],run)).fetchone()
    if row and row[0]:
        return attempt["digest"]==literal_fingerprint(inquiry["ticket"],row[0])


def _numbers(ids):
    return "第 " + "、".join(map(str,ids)) + " 项"


def native_returns(obs, run, *, after=None):
    """Opaque versions visible at a review, never a claim that the lead read them."""
    if not obs or not run or (obs.get("parent") or {}).get("run") != run:
        return {}
    # Same-run follow-ups can reuse the delegation ID. Include the interval.
    return {c["event"]: hashlib.sha256(encode([c.get("started_at"), c["completed_at"]]).encode()).hexdigest()
            for c in obs.get("children", ()) if c.get("provider_native") and c.get("event")
            and c.get("parent_run") == run and c["status"] == "completed" and c.get("completed_at")
            and (after is None or (c.get("started_at") or "") > after)}


def _late_returns(inquiry, obs):
    at_review = inquiry.get("returns_at_review")
    run = (obs.get("parent") or {}).get("run")
    if (at_review is None or inquiry.get("held") or not run or obs.get("status") != "ok"
            or obs.get("issues") or obs.get("child_page_truncated") is not False
            or inquiry.get("review_run") != literal_fingerprint(inquiry["ticket"], run)):
        return False
    now = native_returns(obs, run, after=inquiry.get("native_after"))
    return any(at_review.get(k) != v for k, v in now.items())


def _inquiry_hint(inquiry):
    check = inquiry_status(inquiry)
    if check["held"]:
        return "本轮科研自检已停。"
    py = "py -3" if os.name=="nt" else "python3"
    command = f"{py} -B .zstack/v10.pyz inquiry {inquiry['ticket']}"
    if not check["count"]:
        return ("仅多步或多项科研且获准自检时，在项目根运行 " + command +
                '，标准输入 {"items":["可独立漏答的交付"]}。单个研究问题也可登记。改题只列新范围。'
                "单查、进度、暂停不登记。核对码不公开，不授权操作。")
    changed = ("依据已变，复查" + _numbers(check["recheck"]) + "，用新依据复核。"
               if check.get("recheck") else "")
    if check.get("unlisted"):
        return (changed+"按原话复核时比已登记多 "+str(check["unlisted"])+" 项，可能漏列。核对拆分粒度。用 "+
                command+' 和 {"add":["漏项"]} 补登，或更正 scope。只核原授权。')
    if check["pending"]:
        return (changed+"科研自检尚缺" + _numbers(check["pending"]) +
                "。先从最新用户原话和所指前文独立逐项还原，再核对拟交给用户的答复。用 " + command +
                '，标准输入 {"scope":["原话中的交付"],"review":[[1,"给用户的结论及前提","依据"]]}。'
                '只在决定原样保留关键短句时给该行加第四项 {"verbatim":"须原样保留的完整短句"}。'
                '漏列用 {"add":["要点"]}，暂停、受阻或待决定用 {"hold":"原因"}。不批准任何操作。')
    return ("本轮已逐项自检，未独立验真。仅看最终答复，删去哪个前提会让读者得出不同结论？保留该前提和影响选择的反证。"
            + ("已约定原样保留"+_numbers(check["verbatim"])+"的短句。" if check.get("verbatim") else ""))


def _remember(conn,state,identity,event,name,parent_run,*,origin=None,steer=None):
    prior=_request(conn,state)
    turn=event.get("turn_id") if name!="PreInvocation" else None
    token,owner=_tokens(identity,turn)
    if name=="PostToolUse":
        return not prior or (prior["owner"] in (None,owner) and
                            (not token or not prior.get("turn") or token==prior["turn"]))
    # The adapter supplies origin from the bound T3 projection, never from
    # free text. A wake may repeat a previous user turn ID and prompt.
    if origin=="unknown" and token and prior and prior.get("turn")==token:
        # A stale prompt can race the latest projection. Retire the grant but
        # retain the position so a verified, later correction can still land.
        steer=prior.get("steer")
    elif origin not in (None,"user"):
        token=None
    elif token:
        conn.execute("CREATE TABLE IF NOT EXISTS z_seen_requests(token TEXT PRIMARY KEY)")
        if not conn.execute("INSERT OR IGNORE INTO z_seen_requests VALUES(?)",(token,)).rowcount:
            if not prior or token!=prior.get("turn"):
                return False
            # A provider turn may contain several verified T3 user inputs.
            # Only the adapter can supply a newer ordinal, never the hook body.
            if steer is None or steer<=prior.get("steer",0):
                return steer==prior.get("steer")
    raw=event.get("prompt" if name=="UserPromptSubmit" else "lastUserInput")
    # Older runtimes also read this ledger during a staged update. Store
    # non-user events as the restrictive mode they already understand.
    mode=classify(raw) if origin in (None,"user") else "unknown"
    previous=(prior or {}).get("deliverable")
    conditional=bool(origin in (None,"user") and isinstance(raw,str) and len(raw)<=4096 and
                     re.search(r"先不管|忽略旧|跳过旧|不追溯|旧版.{0,12}跳过",raw))
    if mode in ("status","resume","unknown"):
        conditional=conditional or (prior or {}).get("conditional",False)
    else:
        previous=mode
    # A cached parent run can span distinct provider inputs. Only an exact
    # turn token (already handled above) proves request identity. A wake or
    # ambiguous input retains context but cannot revive an older grant, even
    # through a subsequent resume or handoff.
    after=(prior or {}).get("after",0)
    if mode in ("pause","execute","unknown"):
        after=conn.execute("SELECT max(seq) FROM events WHERE project=?",(state["project"],)).fetchone()[0]
    body=dict(mode=mode,deliverable=previous,owner=owner,turn=token,after=after,conditional=conditional)
    # A native answer can trigger Submit before T3 has projected the answer
    # and its resolved request together. Retire the old ticket and grants now.
    # Carry only the inert proposal for the adjacent input, never its authority.
    if (prior and prior["owner"]==owner and origin in ("unknown","user")
            and mode!="pause" and identity[2]=="codex"):
        inquiry=prior.get("inquiry",{})
        if inquiry.get("proposal") and not inquiry.get("held"):
            body["unsettled"]={k:inquiry[k] for k in ("proposal","version")}
        elif prior.get("unsettled") and (origin=="unknown" or not inquiry):
            body["unsettled"]=prior["unsettled"]
    if token and steer is not None:
        body["steer"]=steer
    if origin=="automatic":
        body["origin"]="automatic"
    human = name=="UserPromptSubmit" and origin=="user" and token and parent_run
    # A distinct nonce for feedback, even when no work grant can exist. The
    # controller resolves references to previous answers and chooses the items.
    # Existing restrictive hints only veto; no prompt pattern starts research.
    if human and mode != "pause":
        ticket = os.urandom(12).hex()
        from .record import _cursor
        body["inquiry"] = dict(ticket=ticket, anchor=_anchor(ticket,parent_run,steer,raw),
                               version=_cursor(conn,state))
        if steer is not None:
            # One run can span multiple human requests. Only a demonstrably
            # later start can interrupt the new answer. Keep all evidence.
            body["inquiry"]["native_after"] = _stamp(_now())
    if mode=="execute":
        body["ref"]=os.urandom(16).hex()
        if human:
            body["anchor"]=_anchor(body["ref"],parent_run,steer,raw)
    if body!=prior:
        conn.execute("""CREATE TABLE IF NOT EXISTS z_requests(
                     project TEXT, epoch INTEGER, revision INTEGER, body TEXT NOT NULL,
                     PRIMARY KEY(project,epoch,revision))""")
        conn.execute("INSERT OR REPLACE INTO z_requests VALUES(?,?,?,?)",
                     (state["project"],state["epoch"],state["revision"],encode(body)))
    return True


def apply_request(conn,state,result,*,live_callback=False):
    from .record import deliveries, work_state
    work=work_state(conn,state)
    request=_request(conn,state)
    if not work and not request:
        return
    if work:
        result["work"]=work
    mode=request["mode"] if request else "resume"
    previous=(request or {}).get("deliverable")
    if mode=="unknown" and request.get("origin")=="automatic":
        mode="automatic"
        stop="自动回传，仅核对已有任务及其影响，不据此启动新动作。"
    elif request and request.get("inquiry") and mode not in ("resume","execute"):
        # A legacy mode can restrict work. It cannot settle a research question.
        stop="按原话和所指前文确认交付。只问进度就汇报，讨论、方案、只读审查不实施。旧计划不授权。"
    else:
        stop=_STOPS[mode]
    if (mode!=previous and mode in ("resume","unknown","automatic") and
            previous in ("plan","discuss","investigate","review","pause","unknown")):
        if previous=="pause" or not request.get("inquiry"):
            stop+=" 上次边界仍须核对。"+_STOPS[previous]
        else:
            stop+=" 若在接续，核对上轮方案或只读审查的适用范围，不扩大授权。"
    if (request or {}).get("conditional"):
        stop+=" 若原话确有排除条件，核对后命中即停止该分支。"
    if work:
        active=[t for t,v in work.items() if v["status"]=="active" and permitted(work,request,t)]
        stop+=(" 获准未完 "+ "、".join(active[:4])+"。" if active else " 本轮无可启动的新动作。")
    result["request"]=dict(mode=mode,deliverable=previous)
    if request and request.get("inquiry"):
        check=result["request"]["inquiry"]=inquiry_status(request["inquiry"])
        if _late_returns(request["inquiry"], result.get("observation") or {}):
            check["new_return"]=True
        if "stop_answer" in check:
            check["stop_answer"]["public_same"]=_public_match(
                conn,state,request["inquiry"],result.get("observation") or {})
    if request and mode=="execute":
        result["request"]["ref"]=request["ref"]
        receipts=deliveries(conn,state,request)
        # A host which already enrolled an evidence probe for the very same
        # input need not open a second checklist. Never infer work from a plan.
        if request.get("anchor"):
            for task,item in work.items():
                if (task in result["available"] and permitted(work,request,task)
                        and item["operation"]=="dispatch" and item.get("request")==request["ref"]
                        and item["seq"]>(result.get("evidence_version") or 0)):
                    receipts.setdefault(task,"open")
        if receipts:
            remaining=[t for t,v in receipts.items() if v=="open"]
            result["request"]["outstanding"]=remaining
            if remaining:
                stop+=" 本轮还有交付待独立核实，核对原始要求与已交证据。"
    result["request"]["stop"]=stop
    if mode=="resume":
        # The provider turn and an observed, parent-bound T3 run are separate
        # dedup hints. Neither is evidence for granting or completing a task.
        obs=result.get("observation") or {}
        parent=(obs.get("parent") or {}).get("run")
        result["request"]["event"]=(request or {}).get("turn") or (
            hashlib.sha256(encode(parent).encode()).hexdigest() if parent else None)
    stale_wake=(not live_callback and (request or {}).get("origin")=="automatic"
                and ((result.get("observation") or {}).get("parent") or {}).get("status")=="completed")
    if stale_wake:
        result["request"].update(active=False,stale_origin="automatic",
                                 stop="旧自动回传已结束，接续先核正式判断。本轮无可启动的新动作。")
    else:
        result["historical_next"]=result["next"]
        result["next"]=stop
    for row in result["tasks"]:
        if not permitted(work,request,row["id"]):
            row.pop("workers",None)
            if row["state"] in ("ready","eligible"):
                row.update(scope_pending=True,reason="本轮不启动")
    for group in ("available","eligible"):
        result[group]=[t for t in result[group] if permitted(work,request,t)]


def permitted(work,request,task):
    if work and work.get(task,{}).get("status")!="active":
        return False
    if not request:
        return True
    # Enrollment is a host operation. A hook may narrow the response but can
    # never mint a grant. Existing reservations and evidence intake are unaffected.
    if not work or request["mode"] not in ("execute","resume"):
        return False
    if request["mode"]=="resume" and request.get("deliverable") not in (None,"execute"):
        return False
    return work[task]["seq"]>request["after"]


def fingerprint(result):
    obs=result["observation"]
    children=sorted(encode([c.get(k) for k in ("thread","run","parent_run","status","delivery")])
                    for c in obs.get("children",[]))
    pending=sorted((e["key"],e["version"]) for e in result.get("delegation_events",[]))
    return hashlib.sha256(encode([result["revision"],result["epoch"],result["feedback"]["key"],
        result["focus"],result["next"],obs["status"],obs["trusted_seq"],children,pending,
        {k:v for k,v in result.get("request",{}).items() if k!="ref"},result.get("work")]).encode()).hexdigest()


def _can_check_delegations(result, *, self_check):
    """Keep the project history intact. A reply check concerns just this input."""
    obs = result["observation"]
    parent = obs["parent"]
    if obs.get("child_page_truncated") is not False or not parent.get("run"):
        return False
    for child in obs["children"]:
        if child["status"] == "failed" and child.get("parent_run") and child["parent_run"] != parent["run"]:
            continue
        if child["status"] != "completed":
            return False
    native = native_returns(obs, parent["run"]) if self_check else {}
    for item in result["delegation_events"]:
        # Only ordinary, terminal, unassigned work can age out of this check.
        # Corrections, gaps, explicit dispositions and work orders need the host.
        if (item["status"] not in ("completed", "failed") or item.get("task")
                or item.get("correction") or item["disposition"] != "pending"):
            return False
        order = item["epoch"], item["revision"]
        scope = result["epoch"], result["revision"]
        if order < scope:
            continue
        if order != scope:
            return False
        source = result["delegation_sources"].get(item["key"], {})
        if not source.get("parent_run") or source.get("parent") != parent.get("thread"):
            return False
        if source["parent_run"] != parent["run"]:
            continue
        # A completed native lookup can inform a reply, never satisfy a work order.
        if item["status"] != "completed" or item["key"] not in native:
            return False
    return True


def _finish(conn,state,identity,event,live):
    """Ask for a single same-turn check. Never classify feedback or grant a tool."""
    if not live or event.get("stop_hook_active") is not False:
        return {}
    request=_request(conn,state)
    token,owner=_tokens(identity,event.get("turn_id"))
    if (not token or not request or request.get("conditional")
            or request["owner"]!=owner or request["turn"]!=token):
        return {}
    inquiry = request.get("inquiry", {})
    coverage = inquiry_status(inquiry)
    enrolled = coverage["count"] and not coverage["held"]
    pending = coverage["pending"] if enrolled else []
    unlisted = coverage.get("unlisted") if enrolled else 0
    host = request["mode"]=="execute" and request.get("anchor") and request.get("ref")
    if not (host or enrolled):
        return {}
    result=overview(conn,state,live_callback=True)
    obs=result.get("observation") or {}
    parent=obs.get("parent") or {}
    if (obs.get("status")!="ok" or parent.get("status")!="running" or obs.get("issues")
            or result["working"]["plan_superseded"]
            or any(result.get(k) for k in ("running","uncertain","issued","check","blocked",
                   "counters","late_counters","decisions_needed","reconciling"))
            or any(t.get("pending_stop") for t in result["tasks"])):
        return {}
    # Keep the host's work and its independent receipts separate from reply coverage.
    from .record import deliveries
    receipts=deliveries(conn,state,request)
    if any(v in ("blocked","withdrawn") for v in receipts.values()):
        return {}
    ready={t["id"] for t in result["tasks"] if t["kind"]=="probe" and t["state"]=="ready"}
    opened=result["request"].get("outstanding",())
    work=result.get("work",{})
    host_gap = host and any(t in ready and (t not in work or t in result["available"]) for t in opened)
    if not (host_gap or enrolled):
        return {}
    if not _can_check_delegations(result, self_check=enrolled and not host_gap):
        return {}
    # Re-read the T3 input as late as possible, under the ledger write lock.
    current=live()
    if (not current or current[0]!=parent.get("run")
            or host_gap and request["anchor"]!=_anchor(request["ref"],*current)
            or enrolled and inquiry["anchor"]!=_anchor(inquiry["ticket"],*current)):
        return {}
    missing=[]
    if enrolled:
        # Keep the first attempt, even when the provider repeats the Stop event.
        if "attempt" not in inquiry:
            inquiry["attempt"]=_answer_attempt(inquiry,current[0],event.get("last_assistant_message"))
            conn.execute("""UPDATE z_requests SET body=? WHERE project=? AND epoch=? AND revision=?""",
                         (encode(request),state["project"],state["epoch"],state["revision"]))
        missing=inquiry["attempt"]["missing"]
    late = enrolled and result["request"]["inquiry"].get("new_return")
    if not (host_gap or pending or unlisted or missing or late):
        return {}
    conn.execute("CREATE TABLE IF NOT EXISTS z_stop_once(token TEXT PRIMARY KEY)")
    if not conn.execute("INSERT OR IGNORE INTO z_stop_once VALUES(?)",(token,)).rowcount:
        return {}
    reason = "本轮仍有登记的交付缺少独立核验。" if host_gap else ""
    if late:
        reason += ("自检后新观测到本轮原生助手回传。核对原件，只复查对结论有影响的部分。"
                   "已考虑或无关就直接收束，不重派。")
    if pending:
        if coverage.get("recheck"):
            reason += "依据已变，复查"+_numbers(coverage["recheck"])+"。"
        reason += ("科研自检尚缺" + _numbers(pending) + "。重读最新用户原话和所指前文，逐项核对答复、"
                   "依据和遗漏。用本轮 inquiry 复核，已答部分勿重做。")
    if unlisted:
        reason += "从用户原话还原的交付比登记多 "+str(unlisted)+" 项，检查漏列或拆分差异。"
    if missing:
        reason += (_numbers(missing)+"约定原样保留的短句未在结束消息中找到。核对关键前提是否遗漏，"
                   "已等义说明或依据已变就不必照抄。")
    return dict(decision="block", reason=reason + "只补原已授权且可安全继续的部分。"
                "暂停、改目标、在途、受阻或需新授权就停。此提醒不授权任何操作。")


def phase_question(project, draft):
    """Exactly the fields that can become durable, with no hidden model instructions."""
    payload = draft["content"]
    if draft["action"] == "retire":
        question = f"结束「{project}」的当前阶段「{payload['text']}」并保留历史吗？"
        options = ["结束并记入本地项目", "保留原阶段"]
    else:
        question = (f"把以下内容记为「{project}」的当前阶段，供下次接续吗？"
                    f"\n阶段目标　{payload['text']}\n研究问题　{payload['question']}\n未决分歧　{payload['tension']}")
        options = ["确认并记入本地项目", "不记入，保留原状"]
    return dict(question=question,options=options)


def recover_phase(db,binding):
    """A trusted daily watch can reconcile an answer projected after the last hook."""
    with transaction(db,timeout=0.3) as conn:
        state = _state(conn,binding)
        row = _row(conn,state["project"],state["epoch"])
        if not row or row["binding"]!=encode(binding) or binding["revision"]!=state["revision"]:
            return None
        return _accept_phase(conn,state,binding,identity=None)


def _accept_phase(conn, state, binding, identity):
    """Consume one native confirmation under the same writer lock as the decision."""
    from .local_t3 import _open, matches_session, phase_answer
    from .record import _cursor, change
    from .runtime import _append_event

    request = _request(conn,state) or {}
    turn = request.get("inquiry",{})
    if not turn.get("proposal") and not turn.get("held"):
        turn = request.get("unsettled",{})
    draft = turn.get("proposal")
    if not draft or turn.get("held"):
        return None
    current = _cursor(conn,state)
    proposed = turn["version"]
    # A note is advisory. It may have been appended while the answer was in
    # flight. Re-read under lock and veto every change except a pending note.
    if (dict(proposed,seq=current["seq"])!=current or proposed["seq"]>current["seq"]
            or conn.execute("""SELECT 1 FROM events WHERE project=? AND seq>? AND kind<>'candidate'
                                LIMIT 1""",(state["project"],proposed["seq"])).fetchone()):
        return None
    session = identity[3] if identity else _session_for(conn,state,request["owner"])
    if (not session or identity and request["owner"]!=_tokens(identity,None)[1]
            or binding.get("required_context") and binding["required_context"]!=["codex",session]):
        return None
    with _open(binding["t3"]) as db:
        if not matches_session(db,binding["directory"],binding["parent"],provider="codex",session=session):
            return None
        answer = phase_answer(db,binding["parent"],run=draft["run"],steer=draft["steer"],
                              since=draft["since"],origin_digest=draft["origin_digest"],
                              completed=identity is None,**phase_question(state["project"],draft))
    if answer is None:
        return None
    choice,message = answer
    # One proposal dies with its input. A selected option is not a new work request.
    request.update(mode="unknown",deliverable="unknown",after=current["seq"])
    for field in ("inquiry","unsettled","anchor","ref"):
        request.pop(field,None)
    _save_request(conn,state,request)
    if choice != 0:
        return "用户未采纳阶段提议，原记录不变。"
    content = draft["content"]
    entry = dict(kind="decision",source="user:"+message, text=content["text"],
                 impact="仅更新阶段接续，不改变长期目标、计划或授权。",next="先核对最新用户要求和未解分歧。")
    if draft["action"] == "propose":
        entry["phase"] = dict(question=content["question"],tension=content["tension"])
    else:
        entry["text"] = "结束阶段　"+entry["text"]
    data = dict(project=state["project"],controller=state["controller"],epoch=state["epoch"],
                expected_version=current,entry=entry)
    def note(kind, name, detail):
        _append_event(conn,state,kind,name,detail)
    change(conn,state,"record",data,note,None)
    return "已核实用户选择并更新阶段记录，不改变其他授权。"


def _phase_hint(turn):
    if turn.get("proposal"):
        return "阶段提案待核。只在尚需决定时原样使用命令返回的问题与选项，选择前不生效。以 resume 的 working.phase 为准。"
    py = "py -3" if os.name=="nt" else "python3"
    return (f"仅方向实质变化且获准记录时，在项目根运行 {py} -B .zstack/v10.pyz phase {turn['ticket']}，"
            '标准输入 {"explore":"暂时线索"} 或 {"clear":true}。固定阶段用 '
            '{"propose":{"text":"本阶段目的","question":"问题","tension":"分歧"}}，'
            '结束用 {"retire":true}。后两项用 T3 交互卡原样询问返回的 question 和 options，'
            "选择后核对 resume。追问、转述和猜想不提案。")


def _receipt(conn, identity, name, outcome):
    # Bounded diagnostics, separate from both grants and deduplication. No
    # messages, tool inputs, command lines or model output are retained here.
    conn.execute("""CREATE TABLE IF NOT EXISTS z_hook_receipts(
                 project TEXT, epoch INTEGER, provider TEXT, event TEXT, outcome TEXT,
                 at TEXT, calls INTEGER, PRIMARY KEY(project,epoch,provider,event))""")
    conn.execute("""INSERT INTO z_hook_receipts VALUES(?,?,?,?,?,?,1)
                 ON CONFLICT(project,epoch,provider,event) DO UPDATE SET
                 outcome=excluded.outcome, at=excluded.at, calls=calls+1""",
                 (*identity[:3],name,outcome,_stamp(_now())))


def respond(args, event, *, origin=None, steer=None, live=None):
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
        if live and args.provider=="codex":
            settled = _accept_phase(conn,state,binding,identity)
            if settled:
                _receipt(conn,identity,name,"phase")
                if name=="Stop":
                    return {}
                return {"hookSpecificOutput":{"hookEventName":name,"additionalContext":settled}}
        if name=="Stop":
            reply=_finish(conn,state,identity,event,live)
            _receipt(conn,identity,name,reply.get("decision","allow"))
            return reply
        parent_run=(json.loads(row["body"]).get("parent") or {}).get("run")
        if not _remember(conn,state,identity,event,name,parent_run,origin=origin,steer=steer):
            return {}
        prior=_request(conn,state) or {}
        inquiry=prior.get("inquiry")
        if live and (inquiry or (name=="PostToolUse" and prior.get("anchor"))):
            current=live()
            if (not current or current[0]!=parent_run
                    or inquiry and inquiry["anchor"]!=_anchor(inquiry["ticket"],*current)
                    or prior.get("anchor") and prior["anchor"]!=_anchor(prior["ref"],*current)):
                # Do not echo a superseded goal while a steer races its submit hook.
                _receipt(conn,identity,name,"unconfirmed")
                return {}
        result=overview(conn,state,live_callback=True)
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
            "delegation":"有新委派变化，核对原回执及其对当前判断的影响。",
            "reconciling":"交接中的原工单待核对，勿重派。",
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
        previous=conn.execute("""SELECT stamp FROM z_context WHERE project=? AND epoch=?
                               AND provider=? AND session=?""",identity).fetchone()
        working=result["working"]
        lines=["项目接续信息，仅供核对，不改变授权。", "目标　"+_short(result["goal"])]
        phase=working.get("phase")
        if phase:
            from .view import phase_lines
            lines.append("上次确认的阶段，仅供核对，本轮原话优先。依据　"+encode(_short(phase["source"])))
            lines.extend(phase_lines(phase,limit=120))
            if working["plan_superseded"]:
                lines.append("初版计划待刷新")
        elif working["plan_superseded"]:
            lines.extend(("初版计划待刷新", "当前关注　"+_short(result["focus"]),
                          "全项目决策　"+_short(working["latest_project_decision"]["text"])))
        else:
            lines.append("问题　"+_short(result["question"]))
            if result.get("focus") and result.get("request",{}).get("mode")=="resume":
                lines.append("上次关注，待核　"+_short(result["focus"]))
        if working.get("exploration"):
            lines.append("另有探索线索，见项目 resume 的 working.exploration。仅供核原件，未确认、未授权。")
        if result.get("evidence_version") is None:
            lines.append("旧项目尚无现行证据快照，勿以历史计划覆盖本轮要求。")
        from .feedback import delegation_summary
        counts = _children(obs)
        if counts and any(counts):
            lines.append("直属委派窗口（含历史）　在途 %d，失败或未知 %d，结束 %d。结束不代表已核验。" % counts)
        if working["delegates"]:
            lines.append("相关委派　"+delegation_summary(working["delegates"])+"。在途勿重派。")
        due = result.get("request",{}).get("outstanding",())
        if due and not working["plan_superseded"]:
            for branch in working["branches"]:
                if branch["task"] in due:
                    lines.append("待核证据　"+_short(branch["return_when"]))
        if result.get("request",{}).get("mode")=="resume":
            lines.append("读取本项目 v10.pyz resume 的 working，核对用户修正、尚待复核的结果与返回主问题的条件。")
            if not phase:
                lines.append("没有已登记的现行阶段，先核对用户确认的项目原件。临时追问和模型提议不改写主线。")
            from .view import RECEIPTS
            for row in [t for t in result["tasks"] if t.get("receipt")][:4]:
                lines.append("未结工单　"+row["id"]+"　"+row["worker"]+"　"+RECEIPTS[row["receipt"]])
            for label,field in (("待核","check"),("待接管","reconciling")):
                if result.get(field):
                    lines.append(label+"　"+"、".join(result[field][:4]))
            task=result.get("default_task")
            row=next((x for x in result["tasks"] if x["id"]==task),{})
            rule=row.get("comparison")
            if rule:
                lines.append("线上可用　"+_short("、".join(rule["online"]))+
                             "。离线真值和未确认输入不得作为线上方法。")
        if signal:
            lines.append(signal)
        if obs["status"]!="ok" and category!="observation":
            lines.append("观测暂不完整，不据此推断任务成功。")
        if result.get("request"):
            lines.append("本轮　"+result["request"]["stop"])
            if result["request"]["mode"] not in ("status","pause"):
                lines.append("若需从数据做选择、解释原因或比较假说，即使只读也先读项目指定的 "
                             "z-mode 下 references/research.md。新判断先核授权，安排独立查证与收束。"
                             "首个影响判断的事实在结论前告诉用户。")
            if inquiry and live:
                if result["request"]["inquiry"].get("new_return"):
                    lines.append("自检后新观测到本轮原生助手回传。核原件对照原判断，只复查受影响项，勿重派。")
                if result["request"]["mode"]!="status" or inquiry.get("items"):
                    lines.append(_inquiry_hint(inquiry))
                elif not inquiry.get("held"):
                    lines.append("若还包含多步或多项科研，按项目科研指引，用同一个本轮核对码运行 inquiry 自检。")
                if not inquiry.get("held"):
                    lines.append(_phase_hint(inquiry))
        else:
            lines.append("旧计划仅作参考，先核对当前交付与授权。")
        message="\n".join(lines)
        # A guarded host needs the complete evidence fingerprint. Daily
        # adapters deduplicate what the controller actually sees, not the archive.
        stamp=(fingerprint(result) if binding.get("required_context") else
               hashlib.sha256(encode([message,feedback.get("key"),
                   result.get("request",{}).get("event"),obs["trusted_seq"]]).encode()).hexdigest())
        if previous and previous[0]==stamp:
            _receipt(conn,identity,name,"unchanged")
            return {}
        _receipt(conn,identity,name,"context")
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
