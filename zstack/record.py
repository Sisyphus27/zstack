"""Project memory. Only trusted hosts append decisions, never the T3 reader."""
import json

from .plan import dependents, encode, fields, key, text, validate
from .semantics import comparison
from .view import brief, index, view


def _cursor(conn, state):
    seq = conn.execute("SELECT max(seq) FROM events WHERE project=?", (state["project"],)).fetchone()[0]
    return dict(project=state["project"], revision=state["revision"], epoch=state["epoch"],
                controller=state["controller"], seq=seq)


def _events(conn, state, kinds):
    query = ("SELECT * FROM events WHERE project=? AND kind IN (" +
             ",".join("?" for _ in kinds) + ") ORDER BY seq")
    for row in conn.execute(query, (state["project"], *kinds)):
        yield row, json.loads(row["detail"])


def _memory(conn, state):
    pending, decisions, findings, executions, candidates = {}, {}, {}, {}, {}
    latest = project_decision = phase_decision = None
    phase_boundary = 0
    late = {}
    for row, detail in _events(conn, state, ("memo", "execution", "candidate", "late_counter", "amended")):
        if row["kind"] == "amended":
            if row["revision"] == state["revision"]:
                phase_decision = None
                phase_boundary = row["seq"]
                affected = {None, *detail["affected"]}
                for task in affected:
                    candidates.pop(task, None)
                    if task in findings:
                        findings[task]["needs_review"] = True
                if latest and latest["task"] in affected:
                    latest = None
            continue
        if row["kind"] == "late_counter":
            # Preserve the sender's epoch, not the receiving controller's.
            late[row["seq"]] = dict(detail, seq=row["seq"], at=row["at"])
            continue
        item = dict(detail, seq=row["seq"], revision=row["revision"], epoch=row["epoch"],
                    at=row["at"], task=row["task"])
        if row["kind"] == "candidate":
            if row["revision"] == state["revision"]:
                candidates[item["task"]] = item
            continue
        if row["kind"] == "execution":
            # A later receipt replaces the reservation, never a different order.
            item["context"] = item.get("receipt",{}).get("context","unspecified")
            executions[item["order"]] = item
            continue
        kind = item["kind"]
        if kind in ("counter", "question"):
            pending[item["seq"]] = item
        if kind == "resolve":
            pending.pop(item["target"], None)
            late.pop(item["target"], None)
        if row["revision"] != state["revision"]:
            continue
        if "candidate" in item:
            prior = candidates.get(item["task"])
            if prior and prior["seq"]==item["candidate"]:
                del candidates[item["task"]]
        if kind == "finding":
            findings[item["task"]] = item
        if kind in ("decision", "resolve"):
            decisions[item["task"]] = item
        if kind == "decision" and item["task"] is None:
            project_decision = item
            if "delegation" not in item:
                phase_decision = item if "phase" in item else None
                phase_boundary = row["seq"]
        latest = item
    return dict(late_counters=list(late.values()),
                candidates=sorted(candidates.values(),key=lambda r:r["seq"],reverse=True),
                counters=[v for v in pending.values() if v["kind"]=="counter"],
                decisions_needed=[v for v in pending.values() if v["kind"]=="question"],
                findings=list(findings.values()), decisions=list(decisions.values()),
                latest=latest, project_decision=project_decision, phase_decision=phase_decision,
                phase_boundary=phase_boundary,
                executions=list(executions.values()))


def _blocked(state, counters):
    """A counter scopes to one branch. Unmapped prior revisions need reconciliation."""
    affected = set()
    for item in counters:
        if item["task"] not in state["slots"]:
            return set(state["slots"])
        affected.add(item["task"])
    return dependents(state["plan"], affected) if affected else affected


def work_state(conn,state):
    """Host-only grants survive handoff, never a change to the approved inputs."""
    work={}
    for row,data in _events(conn,state,("work","amended","revised")):
        if row["kind"]=="work":
            work[row["task"]]=dict(data,seq=row["seq"])
        else:
            for name in (data["affected"] if row["kind"]=="amended" else work):
                if name in work:
                    work[name]["status"]="expired"
    for name,entry in work.items():
        slot=state["slots"].get(name,{})
        if entry["status"]=="active" and (slot.get("state")=="accepted" or
                slot.get("execution",{}).get("stage")=="finished"):
            entry["status"]="delivered"
    return work


def _work(conn,state,entry,note):
    # This API is deliberately absent from MCP and both provider adapters. The
    # enrolling host checks an original user instruction, never a worker report.
    fields(entry,("kind","task","operation","status","source"),("exclude","request",))
    name=key(entry["task"])
    spec=index(state).get(name)
    if not spec or entry["operation"]!=("dispatch" if spec["kind"]=="probe" else "release"):
        raise ValueError("work outside task scope")
    source=key(entry["source"])
    if not source.startswith("user:") or not source[5:].strip():
        raise ValueError("expected host-verified user reference")
    if entry["status"] not in ("active","paused","closed"):
        raise ValueError("invalid work status")
    if entry["status"]=="active":
        from .context import _request
        request=_request(conn,state)
        if request and request["mode"]!="execute":
            raise ValueError("no current implementation request")
        if entry.get("request")!=(request or {}).get("ref"):
            raise ValueError("missing or changed request reference")
        if any(d["source"]==source and r["task"]==name for r,d in _events(conn,state,("work",))):
            raise ValueError("cannot replay a previous user reference")
    if "exclude" in entry:
        text(entry["exclude"],"exclude",512)
    note("work",name,dict(entry,stop=spec["expected"]))


def deliveries(conn, state, request):
    """Return only the current input's host-registered evidence obligations."""
    if not request or not request.get("ref"):
        return {}
    rows = conn.execute("""SELECT task,kind,detail FROM events WHERE project=? AND revision=? AND epoch=?
                           AND seq>? AND kind IN ('delivery','amended','baseline') ORDER BY seq""",
                        (state["project"],state["revision"],state["epoch"],request["after"]))
    result = {}
    for name, kind, raw in rows:
        if kind=="baseline":
            result.clear()
            continue
        item = json.loads(raw)
        if kind=="amended":
            for affected in item["affected"]:
                result.pop(affected,None)
        elif item["request"]==request["ref"]:
            result[name] = item["status"]
    return result


def _delivery(conn, state, entry, note):
    """Host only, like work. No grant, dispatch, change of hypothesis or tool execution."""
    from .context import _request
    from .plan import compare
    fields(entry, ("kind","request","task","status","source"), ("facts",))
    request = _request(conn,state)
    if (not request or not request.get("anchor") or request["mode"]!="execute"
            or entry["request"]!=request.get("ref")):
        raise ValueError("no matching live user request")
    name = key(entry["task"])
    spec = index(state).get(name)
    if not spec or spec["kind"]!="probe":
        raise ValueError("expected an evidence task")
    source = key(entry["source"])
    status = entry["status"]
    prior = deliveries(conn,state,request).get(name)
    if status=="open":
        if prior or not source.startswith("user:") or not source[5:]:
            raise ValueError("expected a new host-verified user reference")
    elif status in ("verified","blocked","withdrawn"):
        if prior!="open" or source.lower().startswith("t3:"):
            raise ValueError("expected an open delivery and independent receipt")
    else:
        raise ValueError("unknown delivery status")
    if status=="verified":
        facts = entry.get("facts")
        checks = spec["checks"]
        if (not source.startswith("checker:") or not source[8:]
                or not isinstance(facts,dict) or facts.keys()!=checks.keys()
                or len(encode(facts).encode())>65536 or compare(checks,facts)[0]):
            raise ValueError("complete independently verified facts required")
        # A valid negative result also completes a research question.
    elif "facts" in entry:
        raise ValueError("only verified evidence may include facts")
    note("delivery",name,entry)


def _scope(conn,state,task):
    from .context import _request, permitted
    return permitted(work_state(conn,state),_request(conn,state),task)


def require_clear(conn, state, task):
    if not _scope(conn,state,task):
        raise ValueError("outside approved work boundary")
    if index(state)[task]["kind"]=="action":
        from .monitor import require_live
        require_live(conn,state)
    if task in _blocked(state, _memory(conn, state)["counters"]):
        raise ValueError("unresolved project counter")


def _baseline(conn, state):
    row = conn.execute("""SELECT seq,detail FROM events WHERE project=? AND revision=?
                          AND kind='baseline' ORDER BY seq DESC LIMIT 1""",
                       (state["project"],state["revision"])).fetchone()
    return dict(json.loads(row["detail"]), seq=row["seq"]) if row else None


def _flag_counter(row):
    row["counter_pending"] = True
    row.pop("workers", None)
    if row["state"] == "eligible":
        row.update(state="waiting", reason="尚有未解决的项目反证")


def overview(conn, state, *, live_callback=False):
    """Read one consistent version of the plan, work queues and durable decisions."""
    result = view(state)
    memory = _memory(conn, state)
    project_decision = memory.pop("project_decision")
    phase_decision = memory.pop("phase_decision")
    baseline = _baseline(conn, state)
    boundary = max(memory.pop("phase_boundary"), baseline["seq"] if baseline else 0)
    exploration = _exploration(conn, state, boundary)
    phase = None
    if phase_decision and (not baseline or phase_decision["seq"] > baseline["seq"]):
        phase = dict(phase_decision["phase"], text=phase_decision["text"],
                     source=phase_decision["source"], seq=phase_decision["seq"])
    result.update(memory, cursor=_cursor(conn, state), evidence=baseline["evidence"] if baseline else {},
                  evidence_source=baseline["source"] if baseline else None,
                  evidence_version=baseline["seq"] if baseline else None,
                  default_task=baseline["task"] if baseline else None)
    affected = _blocked(state, memory["counters"])
    result["eligible"] = [t for t in result["eligible"] if t not in affected]
    result["available"] = [t for t in result["available"] if t not in affected]
    rows = result["tasks"]
    for row in rows:
        if row["id"] in affected:
            _flag_counter(row)
    for item in memory["findings"]:
        scope = [r for r in rows if r["id"] == item["task"] or item["task"] is None]
        if "delegation" in item:
            # A correction reopens this result without rewriting its original evidence.
            current_event = conn.execute("""SELECT version,disposition FROM z_delegations
                WHERE project=? AND event=? ORDER BY version DESC LIMIT 1""",
                (state["project"],item["delegation"])).fetchone()
            version = item["delegation_version"]
            if not current_event or tuple(current_event) not in ((version,"pending"),(version+1,"adopt")):
                item["needs_review"] = True
        if ((baseline and item["seq"] < baseline["seq"]) or
                any(r.get("counter_pending") or r.get("delivery_pending") or
                    r["state"] in ("held","invalid","review","missing","reconciling") for r in scope)):
            item["needs_review"] = True
    result.update(running=[r["id"] for r in rows if r["state"]=="running"],
                  reconciling=[r["id"] for r in rows if r["state"]=="reconciling"],
                  pending=[r["id"] for r in rows if r["state"]=="waiting"],
                  blocked=[r["id"] for r in rows if r["state"] in ("held","invalid","missing","reconciling")
                           or r.get("delivery_pending") or r.get("counter_pending")],
                  issued=[r["id"] for r in rows if r["state"]=="issued" and not r.get("execution")],
                  uncertain=[x for x in memory["executions"] if x["stage"]!="finished"])
    if result["uncertain"]:
        follow = "先核对已保留执行权的操作及实际回执，不重跑"
    elif memory["counters"]:
        follow = memory["counters"][0]["next"]
    elif result["discuss"]:
        follow = result["discuss"][0]
    elif result.get("late_counters"):
        follow = "核对旧任期反证及所影响的前提"
    elif any(r["state"] == "reconciling" for r in rows):
        follow = "核对原工单的运行状态和交付，勿重派"
    elif result["blocked"]:
        follow = "先核对受阻任务与缺失的交付"
    elif result["check"]:
        follow = "核对待验任务的独立原件"
    elif memory["decisions_needed"]:
        follow = memory["decisions_needed"][0]["text"]
    elif any(item.get("needs_review") for item in result["findings"]):
        follow = "按当前基准复核原结论"
    elif memory["latest"]:
        follow = memory["latest"]["next"]
    else:
        follow = result["focus"] or result["question"]
    result["next"] = follow
    result["candidate_review"] = [item["seq"] for item in memory["candidates"]]
    from .feedback import assess
    from .monitor import current, check_context, pending_delegations
    result["delegation_events"], result["delegation_sources"] = pending_delegations(conn,state)
    observed = current(conn,state)
    if observed is not None:
        result["observation"] = observed
    from .context import apply_request
    apply_request(conn,state,result,live_callback=live_callback)
    result["feedback"] = assess(result,observed)
    superseded=False
    if state["revision"]==1 and not baseline and project_decision and result["focus"]:
        first=conn.execute("""SELECT kind,detail FROM events WHERE project=? AND kind<>'init'
                              ORDER BY seq LIMIT 1""",(state["project"],)).fetchone()
        # Bundles record their seed focus immediately after init.
        superseded=first["kind"]!="focus" or json.loads(first["detail"])["topic"]!=result["focus"]
    if observed or superseded or phase or exploration:
        result["working"] = working_view(result,index(state),project_decision if superseded else None,phase=phase)
        if exploration:
            result["working"]["exploration"] = exploration
    check_context(conn,result)
    return result


def _exploration(conn, state, boundary):
    """One provisional clue across handoffs, never a decision, grant or new cursor."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='z_exploration'").fetchone():
        return None
    row = conn.execute("""SELECT topic, source FROM z_exploration WHERE project=? AND revision=?
                          AND after_seq>=?""", (state["project"],state["revision"],boundary)).fetchone()
    if row:
        return dict(topic=row["topic"], source=json.loads(row["source"]), verified=False)


def explore(conn, state, topic, source):
    conn.execute("""CREATE TABLE IF NOT EXISTS z_exploration(
                    project TEXT PRIMARY KEY, revision INTEGER, after_seq INTEGER,
                    topic TEXT NOT NULL, source TEXT NOT NULL)""")
    if topic is None:
        conn.execute("DELETE FROM z_exploration WHERE project=?", (state["project"],))
    else:
        conn.execute("INSERT OR REPLACE INTO z_exploration VALUES(?,?,?,?,?)",
                     (state["project"],state["revision"],_cursor(conn,state)["seq"],topic,encode(source)))


def _branch(result,specs,row):
    return dict(task=row["id"],parent_question=result["question"],
                impact=result["hypotheses"].get(row["hypothesis"],row["hypothesis"]),
                return_when=specs[row["id"]]["expected"],state=row["state"],
                **{k:row[k] for k in ("worker","attempt","receipt") if k in row})


def working_view(result,specs,project_decision=None,*,phase=None):
    """A bounded projection. No observer action can grant work or amend evidence."""
    from .feedback import select_delegations
    selected=select_delegations(result)
    active=[row for row in result["tasks"] if row["state"] in
            ("running","review","held","missing","reconciling")]
    due=(result.get("request") or {}).get("outstanding",())
    active.extend(r for r in result["tasks"] if r["id"] in due and r not in active)
    focus=active or [r for r in result["tasks"] if r["id"]==result["default_task"]]
    managed=0
    unmanaged=dict(active=0,failed=0,completed=0)
    for item in result["delegation_events"]:
        if item["task"] or result["delegation_sources"][item["key"]]["attempt"]:
            managed+=1
        else:
            status=item["status"]
            group="active" if status in ("running","waiting") else "completed" if status=="completed" else "failed"
            unmanaged[group]+=1
    working = dict(
        goal=result["goal"],question=result["question"],prior_focus=result["focus"],
        scope=result["scope"],observation=(result.get("observation") or {}).get("status","not_configured"),
        plan_superseded=project_decision is not None,latest_project_decision=project_decision,
        branches=[_branch(result,specs,row) for row in focus[:4]],
        delegates=[{k:v for k,v in item.items() if k in
                   ("ref","task","status","correction","disposition")} for item in selected],
        unresolved=len(result["delegation_events"]),
        managed_unresolved=managed,unmanaged_observed=unmanaged,
        risk_refs=[item["seq"] for item in result["counters"]+result["late_counters"]],
        decisions=[item["seq"] for item in result["decisions"]],
        boundary=result.get("request",{}).get("stop"),
        caution="仅为接续线索。旧讨论与委派均不授权，先核原件和最新纠偏。")
    if phase:
        working["phase"] = phase
    return working


def _online(plan):
    return sorted({name for task in plan["tasks"] if "comparison" in task
                   for name in comparison(plan, task)["online"]})


def task_brief(conn, state, name):
    result = brief(state, name)
    work=work_state(conn,state).get(name)
    if work:
        result["work"]=work
        if work.get("exclude") and result.get("instruction"):
            result["instruction"]="排除对象　"+encode(work["exclude"])+"\n"+result["instruction"]
    if not _scope(conn,state,name):
        result.pop("instruction",None)
        result.pop("protocol",None)
        result["task"].pop("workers",None)
        result["task"]["scope_pending"]=True
    scope = _blocked(state, _memory(conn, state)["counters"])
    if name in scope:
        _flag_counter(result["task"])
        result.pop("instruction", None)
        result.pop("protocol", None)
    return result


def resume(conn, state, task=None, *, original_task=None):
    result = overview(conn, state)
    from .monitor import recent
    result["discussion_excerpts"] = recent(conn,state)
    specs = index(state)
    default = result["default_task"]
    if not default and state["revision"] == 1 and original_task in specs:
        default = original_task
    name = key(task) if task is not None else default or next(iter(specs))
    b = brief(state, name)
    selected = next(row for row in result["tasks"] if row["id"] == name)
    # Early bundles had no evidence update. Only resume knows the original
    # selection. Never invent one from task order or revive a prior revision.
    working=result.get("working")
    if (working and not working["plan_superseded"] and not working["branches"] and task is None and name==default
            and not result["default_task"] and result["evidence_version"] is None):
        link=_branch(result,specs,selected)
        link.update(state="historical",notice="初始计划，仅供追溯。先核用户最新纠偏，不据此启动或恢复任务。")
        working["branches"]=[link]
    result.update(task=selected, expected=b["expected"], hypothesis=b["hypothesis"],
                  comparison=b.get("comparison",{}),
                  supports=[t["id"] for t in specs.values() if name in t["requires"]])
    # These method sets are only for validating historical discussion candidates.
    timeline = {}
    for row, d in _events(conn, state, ("init","revised","amended")):
        if row["kind"]=="init":
            result["activation_methods"] = _online(d["plan"])
        else:
            timeline[row["at"]] = _online(d["plan"])
    result["method_timeline"] = timeline
    return result


def _pending(conn, state, event, version):
    # Polling deliberately does not advance the decision cursor. Check both.
    from .monitor import _delegations
    event = key(event)
    row = next((r for r in _delegations(conn,state["project"]) if r["event"]==event),None)
    if not row or type(version) is not int or row["version"] != version:
        raise ValueError("unknown, closed or changed delegation")
    return row, json.loads(row["body"])


def _disposition(conn, state, entry, note):
    from .monitor import _advance
    fields(entry, ("kind","key","version","action"), ("task","reason","evidence","revisit"))
    row, observed = _pending(conn,state,entry["key"],entry["version"])
    task = entry.get("task",observed["task"])
    if (task is not None and key(task) not in state["slots"]) or (
            observed["task"] in state["slots"] and task != observed["task"]):
        raise ValueError("wrong delegation scope")
    if "reason" in entry:
        text(entry["reason"],"reason")
    action = entry["action"]
    if action in ("defer","verify"):
        text(entry.get("revisit"),"revisit")
        if "evidence" in entry:
            raise ValueError("revisit cannot close a delegation")
    elif action in ("adopt","reject"):
        seq = entry.get("evidence")
        if type(seq) is not int or not 0 < seq < 2**63 or "revisit" in entry:
            raise ValueError("a recorded evidence reference is required")
        evidence = conn.execute("""SELECT kind,task,detail FROM events
                                  WHERE project=? AND revision=? AND seq=?""",
                                (state["project"],state["revision"],seq)).fetchone()
        if not evidence or evidence["task"] != task:
            raise ValueError("wrong evidence scope")
        detail = json.loads(evidence["detail"])
        adopt = action == "adopt"
        if adopt and observed["status"] != "completed":
            raise ValueError("no completed child turn")
        if adopt and task in _blocked(state,_memory(conn,state)["counters"]):
            raise ValueError("unresolved project counter")
        if evidence["kind"] == "memo":
            allowed = ("finding",) if adopt else ("counter","decision")
            if (detail["kind"] not in allowed or detail.get("delegation") != row["event"]
                    or detail.get("delegation_version") != row["version"]
                    or adopt and observed["attempt"]):
                raise ValueError("require evidence linked to this delegation version")
            current = overview(conn,state)[detail["kind"]+"s"]
            if not any(f["seq"]==seq and not f.get("needs_review") for f in current):
                raise ValueError("delegation evidence no longer current")
            if detail["kind"] == "decision":
                text(entry.get("reason"),"reason for inapplicability")
        else:
            slot = state["slots"].get(task,{})
            expected = "accepted" if adopt else "held"
            if (not observed["attempt"] or observed["attempt"] != slot.get("attempt")
                    or slot.get("attempt") != detail.get("attempt") or slot.get("state") != expected
                    or evidence["kind"] != expected or slot.get("delivery_pending")
                    or not slot.get("verification")
                    or any(detail.get(k)!=v for k,v in slot["verification"].items())):
                raise ValueError("independent verification for this attempt required")
    else:
        raise ValueError("unsupported delegation disposition")
    note("delegation",task,entry)
    _advance(conn,row,action,disposition_seq=_cursor(conn,state)["seq"])


def _record(conn, state, entry, note):
    if isinstance(entry,dict) and entry.get("kind")=="delivery":
        return _delivery(conn,state,entry,note)
    if isinstance(entry,dict) and entry.get("kind")=="work":
        return _work(conn,state,entry,note)
    if isinstance(entry,dict) and entry.get("kind")=="delegation":
        return _disposition(conn,state,entry,note)
    fields(entry, ("kind","text","source","impact","next"),
           ("task","target","premise","candidate","delegation","delegation_version","phase"))
    kind = entry["kind"]
    if kind not in ("finding","counter","question","decision","resolve"):
        raise ValueError("unsupported decision type")
    for field in ("source","text","impact","next"):
        text(entry[field], field)
    if "phase" in entry:
        if kind != "decision" or {"task","candidate","delegation","delegation_version"} & entry.keys():
            raise ValueError("phase requires a stand-alone project decision")
        source = entry["source"]
        if not source.startswith("user:") or not source[5:].strip():
            raise ValueError("expected host-verified user reference")
        phase = entry["phase"]
        fields(phase, ("question","tension"))
        for field in ("question","tension"):
            text(phase[field], field, 512)
    if "task" in entry and key(entry["task"]) not in state["slots"]:
        raise ValueError("unknown record task")
    if (kind=="counter") != ("premise" in entry) or (kind=="resolve") != ("target" in entry):
        raise ValueError("a counter needs a premise and a resolution needs a target")
    if kind in ("finding","resolve") and entry["source"].strip().casefold().startswith("t3:"):
        raise ValueError("independent basis for finding or resolution required")
    if "delegation" in entry or "delegation_version" in entry:
        _, observed = _pending(conn,state,entry.get("delegation"),entry.get("delegation_version"))
        if (kind not in ("finding","counter","decision")
                or entry["source"].strip().casefold().startswith("t3:")
                or observed["task"] in state["slots"] and entry.get("task") != observed["task"]
                or kind=="finding" and (observed["status"]!="completed" or observed["attempt"])):
            raise ValueError("require independent, scope-matched delegation evidence")
    if "candidate" in entry:
        if type(entry["candidate"]) is not int or not any(
                c["seq"] == entry["candidate"] and c["task"] == entry.get("task")
                for c in _memory(conn,state)["candidates"]):
            raise ValueError("unknown or superseded candidate")
    if kind=="counter":
        text(entry["premise"], "premise")
    if kind=="resolve":
        pending = _memory(conn,state)
        target = entry["target"]
        match = next((v for v in pending["counters"] + pending["decisions_needed"] + pending["late_counters"]
                      if type(target) is int and v["seq"]==target), None)
        if not match or entry.get("task") != (match["task"] if match["task"] in state["slots"] else None):
            raise ValueError("unresolved target and matching scope required")
        if match["kind"] == "counter" and match["source"].strip() == entry["source"].strip():
            raise ValueError("new evidence is required to resolve a counter")
    note("memo",entry.get("task"),entry)


def _candidate(state, entry, note):
    # This operation has no access to the mutable task slots or execution log.
    fields(entry, ("finding","next"), ("task","methods","source"))
    for field in ("finding","next"):
        text(entry[field], field)
    if "source" in entry:
        text(entry["source"], "source")
    methods = entry.get("methods", [])
    if not isinstance(methods,list) or len(methods)>256 or len({key(m) for m in methods})!=len(methods):
        raise ValueError("expected distinct method IDs")
    if "task" in entry:
        task = index(state).get(key(entry["task"]))
        if task is None:
            raise ValueError("unknown candidate task")
        allowed = comparison(state["plan"],task)["online"] if "comparison" in task else []
    else:
        allowed = []
    if set(methods)-set(allowed):
        raise ValueError("method outside current task")
    note("candidate",entry.get("task"),entry)


def change(conn, state, action, data, note, change_state):
    """An expected cursor binds the host to a single project, revision and read."""
    from .runtime import _authority
    _authority(state,data)
    common = ("project","controller","epoch","expected_version")
    if encode(data.get("expected_version")) != encode(_cursor(conn,state)):
        raise ValueError("stale project version; read resume before deciding again")
    if action=="note":
        fields(data,common+("entry",))
        _candidate(state,data["entry"],note)
    elif action=="record":
        fields(data,common+("entry",))
        _record(conn,state,data["entry"],note)
    elif action=="update":
        fields(data,common+("source","evidence","task"),("plan","reason","focus"))
        source = text(data["source"],"source")
        if source.strip().casefold().startswith("t3:"):
            raise ValueError("snapshot must identify independent material")
        if not isinstance(data["evidence"],dict) or len(encode(data["evidence"]).encode())>524288:
            raise ValueError("invalid evidence snapshot")
        if any(s["state"] in ("running","review","reconciling") or s.get("pending_stop") or
               s["state"]=="issued" and s.get("execution",{}).get("stage")!="finished"
               for s in state["slots"].values()):
            raise ValueError("active work or unconfirmed execution; update deferred")
        if "plan" in data:
            validate(data["plan"])
            text(data.get("reason"),"reason")
            change_state(conn,state,"revise",data,note)
        elif "reason" in data:
            raise ValueError("reason requires a plan revision")
        elif any(s["state"]=="accepted" for s in state["slots"].values()):
            raise ValueError("verified dependencies require an explicit new plan revision")
        task = key(data["task"])
        if task not in state["slots"]:
            raise ValueError("unknown default task")
        if "focus" in data:
            state["focus"] = text(data["focus"],"focus")
        note("baseline",task,dict(source=source, evidence=data["evidence"],task=task))
    else:
        raise ValueError("unknown project change")
    return dict(committed=True,cursor=_cursor(conn,state))
