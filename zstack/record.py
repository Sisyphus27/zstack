"""Project memory. Only trusted hosts append decisions, never the T3 reader."""
import json

from .plan import encode, fields, key, text, validate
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
    latest = None
    late = {}
    for row, detail in _events(conn, state, ("memo", "execution", "candidate", "late_counter")):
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
        latest = item
    return dict(late_counters=list(late.values()),
                candidates=sorted(candidates.values(),key=lambda r:r["seq"],reverse=True),
                counters=[v for v in pending.values() if v["kind"]=="counter"],
                decisions_needed=[v for v in pending.values() if v["kind"]=="question"],
                findings=list(findings.values()), decisions=list(decisions.values()),
                latest=latest, executions=list(executions.values()))


def _blocked(state, counters):
    """A counter scopes to one branch. Unmapped prior revisions need reconciliation."""
    affected = set()
    for item in counters:
        if item["task"] not in state["slots"]:
            return set(state["slots"])
        affected.add(item["task"])
    changed = True
    while changed:
        size = len(affected)
        for task in state["plan"]["tasks"]:
            if affected.intersection(task["requires"]):
                affected.add(task["id"])
        changed = len(affected) != size
    return affected


def require_clear(conn, state, task):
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


def overview(conn, state):
    """Read one consistent version of the plan, work queues and durable decisions."""
    result = view(state)
    memory = _memory(conn, state)
    baseline = _baseline(conn, state)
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
        if ((baseline and item["seq"] < baseline["seq"]) or
                any(r.get("counter_pending") or r.get("delivery_pending") or
                    r["state"] in ("held","invalid","review","missing") for r in scope)):
            item["needs_review"] = True
    result.update(running=[r["id"] for r in rows if r["state"]=="running"],
                  pending=[r["id"] for r in rows if r["state"]=="waiting"],
                  blocked=[r["id"] for r in rows if r["state"] in ("held","invalid","missing")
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
    from .monitor import current, check_context
    observed = current(conn,state)
    if observed is not None:
        result["observation"] = observed
    result["feedback"] = assess(result,observed)
    check_context(conn,result)
    return result


def _online(plan):
    return sorted({name for task in plan["tasks"] if "comparison" in task
                   for name in comparison(plan, task)["online"]})


def task_brief(conn, state, name):
    result = brief(state, name)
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
    result.update(task=selected, expected=b["expected"], hypothesis=b["hypothesis"],
                  comparison=b.get("comparison",{}),
                  supports=[t["id"] for t in specs.values() if name in t["requires"]])
    # These method sets are only for validating historical discussion candidates.
    timeline = {}
    for row, d in _events(conn, state, ("init","revised")):
        if row["kind"]=="init":
            result["activation_methods"] = _online(d["plan"])
        else:
            timeline[row["at"]] = _online(d["plan"])
    result["method_timeline"] = timeline
    return result


def _record(conn, state, entry, note):
    fields(entry, ("kind","text","source","impact","next"), ("task","target","premise","candidate"))
    kind = entry["kind"]
    if kind not in ("finding","counter","question","decision","resolve"):
        raise ValueError("unsupported decision type")
    for field in ("source","text","impact","next"):
        text(entry[field], field)
    if "task" in entry and key(entry["task"]) not in state["slots"]:
        raise ValueError("unknown record task")
    if (kind=="counter") != ("premise" in entry) or (kind=="resolve") != ("target" in entry):
        raise ValueError("a counter needs a premise and a resolution needs a target")
    if kind in ("finding","resolve") and entry["source"].strip().casefold().startswith("t3:"):
        raise ValueError("independent basis for finding or resolution required")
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
        if any(s["state"] in ("running","review") or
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
