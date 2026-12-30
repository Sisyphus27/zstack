"""Transactional state machine. Only four non-administrative operations go to MCP."""
import json
from uuid import uuid4

from .intake import collect, confirms
from .plan import amendment, dependents, encode, fields, key, project_key, text, validate
from .semantics import assess
from .storage import transaction
from .view import card, confirmed, index, view


def _new(project, controller, plan, rev=1, epoch=1):
    validate(plan)
    return dict(project=project, controller=key(controller), revision=rev, epoch=epoch,
                plan=plan, slots={t["id"]:{"state":"ready"} for t in plan["tasks"]})


def _authority(state, data):
    if (type(data.get("epoch")) is not int or state["epoch"] != data["epoch"]
            or state["controller"] != data.get("controller")):
        raise ValueError("stale controller or epoch")


def _task(state, data):
    name = key(data.get("task"))
    spec = index(state).get(name)
    if not spec:
        raise ValueError("unknown task")
    return spec, state["slots"][name]


def _attempt(state, data):
    spec, slot = _task(state, data)
    if spec["kind"] != "probe" or key(data.get("attempt")) != slot.get("attempt"):
        raise ValueError("stale or unknown attempt")
    return spec, slot


def _hold(state, task, reason):
    # Invalidate descendants even if a later page contradicts a previously verified result.
    if state["slots"][task].pop("delivery_pending", None):
        state["slots"][task]["pending_stop"] = True
    state["slots"][task].update(state="held", reason=reason)
    affected = dependents(state["plan"], {task})
    for name in affected-{task}:
        s = state["slots"][name]
        if s["state"] in ("accepted","running","review","reconciling"):
            if s["state"] in ("running","reconciling") or s.get("delivery_pending"):
                s["pending_stop"] = True
            s.pop("delivery_pending", None)
            s.update(state="invalid",reason="前置条件发生变化，原工单失效")
        if s["state"] == "issued":
            s["reason"] = ("签发后出现反证，须复核，既有操作无法自动撤销" if s.get("execution")
                           else "签发后出现反证，尚未预约执行，禁止启动")


def _late_result(conn, state, spec, slot):
    if not confirmed(state).issuperset(spec["requires"]):
        return False
    # Check the original terminal event, including for pre-existing ledgers.
    row = conn.execute("""SELECT detail FROM events WHERE project=? AND revision=? AND epoch=?
                          AND task=? AND kind='missing' ORDER BY seq DESC LIMIT 1""",
                       (state["project"], state["revision"], state["epoch"], spec["id"])).fetchone()
    return row is not None and json.loads(row[0]) == dict(attempt=slot["attempt"], status="completed")


def _admissible(state, spec, page):
    yield from page["reports"]
    # An unsuccessful run cannot establish success, even after a later empty
    # turn. A counterexample observed in that run still deserves attention.
    for report in page.get("unconfirmed", []):
        if assess(state["plan"], spec, report["facts"])[1]:
            yield report


def _receive_retired(conn, state, spec, data, note):
    result = dict(state="stale", received=0)
    old = state.get("retired_attempts", {}).get(data["attempt"])
    if not old or old["task"] != spec["id"]:
        return result
    page = collect(data.get("snapshot"), thread=old["thread"], attempt=data["attempt"])
    for claim in _admissible(state, spec, page):
        if claim["kind"] != "counter" and not (
                claim["kind"] == "result" and assess(state["plan"], spec, claim["facts"])[1]):
            continue
        inserted = conn.execute("INSERT OR IGNORE INTO reports VALUES (?,?,?,?)",
                                (state["project"], data["attempt"], claim["source"], encode(claim)))
        if inserted.rowcount:
            report = dict(old, **claim)
            state.setdefault("late_counters", []).append(report)
            note("late_counter", spec["id"], report)
            result["received"] += 1
    return result


def _receive(conn, state, data, note):
    """Gather claims from a bound public thread. Never treat a claim as verification."""
    spec, slot = _task(state, data)
    if (key(data.get("attempt")) != slot.get("attempt") or slot["state"] == "reconciling"
            or slot["state"] == "invalid" and slot.get("pending_stop")):
        return _receive_retired(conn, state, spec, data, note)
    name = spec["id"]
    if not slot.get("thread") or slot["state"] == "invalid":
        raise ValueError("unbound or invalidated attempt")
    snap = data.get("snapshot")
    page = collect(snap, thread=slot["thread"], attempt=slot["attempt"])
    fresh = 0
    for claim in _admissible(state, spec, page):
        src = claim["source"]
        serialized = encode(claim)
        identity = state["project"], slot["attempt"], src
        prior = conn.execute("SELECT body FROM reports WHERE project=? AND attempt=? AND source=?",
                             identity).fetchone()
        if prior:
            if prior[0] != serialized and src not in slot.get("rewritten",[]):
                slot.setdefault("rewritten",[]).append(src)
                _hold(state,name,"同一条来源的内容发生变化")
                note("conflicting_source",name,dict(source=src))
            continue
        conn.execute("INSERT INTO reports VALUES (?,?,?,?)", (*identity,serialized))
        fresh += 1
        note("report",name,claim)
        kind = claim["kind"]
        if slot["state"] == "held":
            continue
        if kind == "progress":
            if slot["state"] == "running" and not slot.get("result"):
                slot.update(summary=claim["summary"],source=src)
            continue
        if kind == "counter":
            slot.update(summary=claim["summary"], facts=claim["facts"], source=src)
            _hold(state,name,"收到反证，暂停相关依赖")
            continue
        if kind == "blocked":
            if slot["state"] in ("review","accepted") or slot.get("result"):
                _hold(state,name,"结果和阻塞信号并存")
            else:
                slot.update(blocked=True,summary=claim["summary"],source=src)
            continue
        facts = claim["facts"]
        missing, negative = assess(state["plan"],spec,facts)
        if slot.get("blocked") or (slot.get("result") and encode(slot["facts"]) != encode(facts)):
            _hold(state,name,"同一工单的结果相互矛盾")
            continue
        if slot["state"] not in ("review", "accepted"):
            slot.update(result=True,summary=claim["summary"],source=src,facts=facts)
        if negative:
            _hold(state,name,"实测未过前置条件 "+"、".join(negative))
        elif missing:
            slot["incomplete_facts"] = missing
    status = snap["thread"]["status"]
    done = page["terminal"] and not page["incomplete"]
    if slot["state"] == "held":
        # A negative observation can arrive before the worker has stopped.
        if not done:
            slot["pending_stop"] = True
        elif slot.pop("pending_stop", None):
            note("stopped", name, dict(attempt=slot["attempt"],status=status))
    if page["terminal"] and status != "completed" and slot["state"] in ("running","missing"):
        slot["terminal_failed"] = True
    valid = (slot.get("result") and confirms(page, status, slot["source"])
             and not slot.get("terminal_failed")
             and not slot.get("incomplete_facts") and not slot.get("blocked"))
    if slot["state"] in ("review", "accepted"):
        # Partial reads cannot revoke a decision, nor serve as a fresh receipt.
        if valid and slot.pop("delivery_pending", None):
            note("delivery_confirmed", name, dict(attempt=slot["attempt"], source=slot["source"]))
        elif not valid and not slot.get("delivery_pending"):
            slot["delivery_pending"] = True
            note("delivery_pending", name, dict(attempt=slot["attempt"], status=status))
    if ((done and slot["state"] == "running")
            or (slot["state"] == "missing" and valid and _late_result(conn,state,spec,slot))):
        if valid:
            slot.update(state="review",reason="执行者已报告，待独立证据核验")
        else:
            failed = slot.setdefault("failed",[])
            if slot["worker"] not in failed:
                failed.append(slot["worker"])
            reason = "线程已终止，未收到完整有效的交付"
            if slot.get("incomplete_facts"):
                reason += "。缺失或类型不符的字段有 " + "、".join(slot["incomplete_facts"])
            slot.update(state="missing",reason=reason)
        note(slot["state"], name, dict(attempt=slot["attempt"],status=status))
    return dict(received=fresh, incomplete=page["incomplete"], task=card(state,spec))


def _verify(state, data, note):
    spec, slot = _attempt(state,data)
    facts = data.get("facts")
    source = text(data.get("source"),"source")
    if not isinstance(facts,dict) or len(encode(facts))>65536 or source.strip().lower().startswith("t3:"):
        raise ValueError("independent measurements required")
    check = dict(source=source,facts=facts)
    if slot["state"] not in ("review", "accepted"):
        raise ValueError("no terminal result eligible for verification")
    missing, negative = assess(state["plan"],spec,facts)
    method_field = spec.get("comparison", {}).get("field")
    different_method = (method_field and method_field not in missing
                        and facts[method_field] != slot["facts"].get(method_field))
    # An incomplete comparison must not conceal an observed discrepancy.
    conflict = negative or any(k not in missing and facts[k] != slot["facts"][k] for k in spec["checks"])
    if missing and not (different_method or conflict):
        raise ValueError("missing or mistyped measurements")
    if not (different_method or conflict):
        if slot.get("delivery_pending") or not confirmed(state).issuperset(spec["requires"]):
            raise ValueError("no confirmed delivery or verified prerequisites")
        if encode(slot.get("verification")) == encode(check) and slot["state"]=="accepted":
            return card(state,spec)
    slot["verification"] = check
    if different_method:
        _hold(state,spec["id"],"独立核验与交付所用的对照方法不一致")
    elif conflict:
        _hold(state,spec["id"],"独立核验与交付或预设条件不符")
    else:
        slot["state"]="accepted"
        slot.pop("reason",None)
    note(slot["state"],spec["id"],dict(attempt=slot["attempt"],**check))
    return card(state,spec)


def _release(conn, state, data, note):
    from .record import require_clear
    spec, slot = _task(state,data)
    name = spec["id"]
    if spec["kind"]!="action" or not confirmed(state).issuperset(spec["requires"]):
        raise ValueError("action not authorized: missing verified prerequisites")
    require_clear(conn, state, name)
    identity = state["project"],state["revision"],name
    prior = conn.execute("SELECT body FROM orders WHERE project=? AND revision=? AND task=?",
                         identity).fetchone()
    prerequisites = {k:state["slots"][k]["attempt"] for k in spec["requires"]}
    if prior:
        order = json.loads(prior[0])
        if order["prerequisites"] != prerequisites or slot["state"] != "issued":
            raise ValueError("changed prerequisites or expired order")
        if order["epoch"] != state["epoch"] and not slot.get("execution"):
            # Transfer the existing, still unreserved order under the writer lock.
            previous = order["epoch"]
            order["epoch"] = state["epoch"]
            conn.execute("UPDATE orders SET body=? WHERE project=? AND revision=? AND task=?",
                         (encode(order), *identity))
            note("order_transferred", name, dict(previous=previous, order=order))
        return dict(created=False,order=order)
    order = dict(project=state["project"],revision=state["revision"],epoch=state["epoch"],
                 task=name,title=spec["title"],scope=state["plan"]["scope"],id=uuid4().hex,
                 prerequisites=prerequisites)
    conn.execute("INSERT INTO orders VALUES (?,?,?,?)", (*identity,encode(order)))
    slot.update(state="issued",summary="已签发一次，尚未预约执行")
    note("issued",name,order)
    return dict(created=True, order=order)


def _reconcile(conn, state, data, note):
    """Adopt only the original attempt, using a fresh matching T3 observation."""
    from .record import _memory
    fields(data, ("project","controller","epoch","task","attempt","snapshot"))
    spec, slot = _attempt(state, data)
    if slot["state"] != "reconciling" and not slot.get("pending_stop"):
        raise ValueError("no pending handoff for this attempt")
    snap, attempt = data["snapshot"], slot["attempt"]
    thread = slot.get("thread")
    if not thread and isinstance(snap, dict) and isinstance(snap.get("thread"), dict):
        thread = snap["thread"].get("threadId")
    page = collect(snap, thread=thread, attempt=attempt)
    if page["incomplete"] or (not slot.get("thread") and not page["reports"]):
        raise ValueError("incomplete or unconfirmed original work; do not redispatch")
    if slot.get("pending_stop"):
        if not page["terminal"]:
            raise ValueError("original work is still active")
        slot.pop("pending_stop")
        state.get("retired_attempts", {}).pop(attempt, None)
        note("stopped",spec["id"],dict(attempt=attempt,thread=thread,status=snap["thread"]["status"]))
        return dict(received=0,incomplete=False,task=card(state,spec))
    if not confirmed(state).issuperset(spec["requires"]):
        raise ValueError("handoff prerequisites no longer confirmed")
    if any(r["attempt"] == attempt for r in _memory(conn, state)["late_counters"]):
        raise ValueError("review the late counter before taking over")
    state.get("retired_attempts", {}).pop(attempt, None)
    slot.update(state="running",thread=thread)
    slot.pop("reason", None)
    note("reconciled",spec["id"],dict(attempt=attempt,thread=thread,status=snap["thread"]["status"]))
    return _receive(conn, state, data, note)


def _amend(conn, state, data, note):
    """Same revision and order keys. Only a changed probe lineage needs fresh evidence."""
    from .record import _cursor
    fields(data, ("project","controller","epoch","expected_version","plan","reason"))
    if encode(data["expected_version"]) != encode(_cursor(conn,state)):
        raise ValueError("stale project version; read resume before deciding again")
    why = text(data["reason"], "reason")
    affected = sorted(amendment(state["plan"], data["plan"]))
    prior = {name:state["slots"][name] for name in affected}
    if any(s["state"] in ("running","reconciling","issued") or s.get("pending_stop")
           or s.get("delivery_pending") for s in prior.values()):
        raise ValueError("cannot amend active work or an issued action")
    for name in affected:
        state["slots"][name] = {"state":"ready"}
    state.update(plan=data["plan"], decision=why)
    note("amended",None,dict(reason=why,affected=affected,plan=data["plan"],prior=prior))
    return dict(committed=True, affected=affected, cursor=_cursor(conn,state))


def _change(conn, state, action, d, note):
    if action=="ingest":
        if "observer_epoch" in d and d["observer_epoch"]!=state["epoch"]:
            raise ValueError("expired observation")
        return _receive(conn,state,d,note)
    _authority(state,d)
    if action=="reconcile":
        return _reconcile(conn, state, d, note)
    if action=="amend":
        return _amend(conn, state, d, note)
    if action=="focus":
        state["focus"] = text(d.get("topic"),"topic") if d.get("topic") is not None else None
        note("focus",None,{"topic":state["focus"]})
        return view(state)
    if action=="handoff":
        who, why = key(d.get("to")), text(d.get("reason"),"reason")
        state["handoff"]=dict(previous=state["controller"],reason=why)
        state.update(controller=who,epoch=state["epoch"]+1)
        for k,s in state["slots"].items():
            if s["state"] in ("running", "missing") and s.get("thread") and s.get("attempt"):
                state.setdefault("retired_attempts", {})[s["attempt"]] = dict(
                    task=k, thread=s["thread"], revision=state["revision"], epoch=state["epoch"]-1,
                    running=s["state"] == "running")
            if s["state"]=="missing" and s.get("attempt"):
                note("superseded",k,dict(attempt=s.pop("attempt")))
                s.pop("thread",None)
            elif s["state"]=="running":
                note("reconcile_pending",k,dict(attempt=s["attempt"]))
                s.update(state="reconciling",reason="交接时原工单仍在途，先核对原线程，勿重派")
        note("handoff",None,dict(to=who,**state["handoff"]))
        return view(state)
    if action=="revise":
        if any(s.get("execution",{}).get("stage") in ("reserved","uncertain")
               for s in state["slots"].values()):
            raise ValueError("resolve the existing execution before changing the plan")
        why = text(d.get("reason"),"reason")
        updated = _new(state["project"],state["controller"],d.get("plan"),
                       state["revision"]+1,state["epoch"]+1)
        note("retired",None,dict(reason=why,prior=view(state)))
        state.clear()
        state.update(updated,decision=why)
        note("revised",None,dict(reason=why,plan=state["plan"]))
        return view(state)
    if action=="propose":
        p = dict(parent=key(d.get("parent")), title=text(d.get("title"),"title"),
                 expected=text(d.get("expected"),"expected"))
        if p["parent"] not in state["slots"]:
            raise ValueError("unknown parent")
        if "reason" in d:
            p["reason"]=text(d["reason"],"reason")
        parked=state.setdefault("parked",[])
        if p not in parked:
            parked.append(p)
            del parked[:-16]
            note("parked",p["parent"],p)
        return dict(state="parked",proposal=p)
    if action=="dispatch":
        from .record import require_clear, task_brief
        spec, slot = _task(state,d)
        require_clear(conn,state,spec["id"])
        worker = key(d.get("worker"))
        if slot["state"]=="running" and slot["worker"]==worker:
            return dict(created=False,brief=task_brief(conn,state,spec["id"]))
        if worker not in card(state,spec).get("workers",[]):
            raise ValueError("not dispatchable, unauthorized worker or exhausted retry")
        new = dict(state="running",attempt=uuid4().hex,worker=worker,failed=slot.get("failed",[]))
        state["slots"][spec["id"]] = new
        note("dispatch",spec["id"],new)
        return dict(created=True,brief=task_brief(conn,state,spec["id"]))
    if action=="bind":
        spec, slot = _attempt(state,d)
        thread = text(d.get("thread"),"thread")
        if slot.get("thread")==thread:
            return card(state,spec)
        if slot["state"]!="running" or slot.get("thread") or not thread.isprintable():
            raise ValueError("attempt cannot be rebound")
        slot["thread"] = thread
        note("bound",spec["id"],dict(thread=thread,attempt=slot["attempt"]))
        return card(state,spec)
    if action=="verify":
        return _verify(state,d,note)
    if action=="release":
        return _release(conn,state,d,note)
    raise ValueError("unknown operation")


def _append_event(conn, state, kind, name, detail):
    conn.execute("INSERT INTO events(project,revision,epoch,kind,task,detail) VALUES(?,?,?,?,?,?)",
                 (state["project"],state["revision"],state["epoch"],kind,name,encode(detail)))


def apply(db, action, data, *, rebind=None):
    """Apply one request atomically. The DB and administrative CLI are trusted."""
    if not isinstance(data,dict):
        raise ValueError("expected object")
    project = project_key(data.get("project"))
    with transaction(db,create=action=="init",read=action in ("status","brief","history","resume")) as conn:
        def note(kind, name, detail):
            _append_event(conn, state, kind, name, detail)
        row = conn.execute("SELECT body FROM projects WHERE id=?",(project,)).fetchone()
        if action=="init":
            if row:
                raise ValueError("project exists; revise explicitly")
            state = _new(project,data.get("controller"),data.get("plan"))
            note("init",None,state)
            result = view(state)
        else:
            if not row:
                raise ValueError("unknown project")
            state=json.loads(row[0])
            if action=="status":
                from .record import overview
                return overview(conn, state)
            if action=="history":
                after = data.get("after",0)
                if type(after) is not int or not 0 <= after < 2**63:
                    raise ValueError("bad event cursor")
                rows = conn.execute("SELECT * FROM events WHERE project=? AND seq>? ORDER BY seq LIMIT 100",
                                    (project,after))
                return {"events":[dict(r,detail=json.loads(r["detail"])) for r in rows]}
            if action=="resume":
                from .record import resume
                return resume(conn, state, data.get("task"), original_task=data.get("original_task"))
            if action=="brief":
                _authority(state,data)
                from .record import overview, task_brief
                result = task_brief(conn,state,key(data.get("task")))
                result["feedback"] = overview(conn,state)["feedback"]
                return result
            if action in ("record", "update", "note"):
                from .record import change
                result = change(conn, state, action, data, note, _change)
            else:
                result = _change(conn,state,action,data,note)
        if rebind is not None:
            if action!="handoff":
                raise ValueError("rebind requires a handoff")
            from .monitor import bind_handoff
            bind_handoff(conn,state,*rebind)
        if action in ("dispatch","propose"):
            from .record import overview
            result["feedback"] = overview(conn,state)["feedback"]
        body=encode(state)
        if not row or body != row[0]:
            conn.execute("INSERT INTO projects VALUES(?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body",
                         (project,body))
        return result


def sync_retired(db, project, t3, retired=None):
    """Look for late challenges only on this project's explicitly retired bindings."""
    from .local_t3 import snapshot
    results = {}
    if retired is None:
        retired = apply(db, "status", {"project": project})["retired_attempts"]
    for attempt, old in retired.items():
        if not old["running"]:
            continue
        try:
            snap = snapshot(t3, old["thread"])
            result = apply(db, "ingest", dict(project=project, task=old["task"],
                                              attempt=attempt, snapshot=snap))
            if result["received"]:
                results["retired:"+attempt] = result
        except ValueError as err:
            results["retired:"+attempt] = {"error":str(err)}
    return results
