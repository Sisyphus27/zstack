"""An opt-in local execution boundary for trusted hosts.

The caller registers handlers in code, outside any model-supplied data. A crash
after reservation leaves an uncertain run, never an automatic second launch.
"""
import json
from .intake import collect, confirms
from .plan import encode
from .runtime import apply, _authority, _task
from .storage import transaction
from .view import confirmed


def _record(db, data, order, stage, *, checked=None, **extra):
    with transaction(db) as conn:
        pr = data["project"]
        s = json.loads(conn.execute("SELECT body FROM projects WHERE id=?", (pr,)).fetchone()[0])
        spec, slot = _task(s, data) if s["revision"]==order["revision"] else (None,None)
        if stage=="reserved":
            from .record import require_clear
            _authority(s,data)
            if (not spec or order["epoch"]!=s["epoch"] or slot["state"]!="issued"
                    or not checked or not confirmed(s).issuperset(checked)
                    or not set(spec["requires"]).issubset(checked)
                    or any(_evidence(s["slots"][k]) != evidence for k, evidence in checked.items())
                    or any(s["slots"][k]["attempt"]!=a for k,a in order["prerequisites"].items())):
                raise ValueError("changed prerequisites or expired order")
            if slot.get("execution"):
                return False
            require_clear(conn, s, spec["id"])
            extra["remeasured"] = {k:s["slots"][k]["verification"]["source"] for k in checked}
        detail = dict(order=order["id"], stage=stage, **extra)
        if slot is not None:
            slot["execution"] = detail
            conn.execute("UPDATE projects SET body=? WHERE id=?", (encode(s),pr))
        conn.execute("INSERT INTO events(project,revision,epoch,kind,task,detail) VALUES(?,?,?,?,?,?)",
                     (pr,order["revision"],order["epoch"],"execution",order["task"],encode(detail)))
    return True


def _evidence(row):
    """Pin all measurements, including indirect ones, until reservation."""
    return encode([row["attempt"], row["source"], row["verification"]])


def execute(db, data, *, refresh, handlers, remeasure=None):
    """Reconcile all sources, reserve, then invoke one registered, no-argument effect.

    refresh receives a task card and must return a full fresh public snapshot.
    remeasure must independently reread the originals for each card and return
    {"source": ..., "facts": ...}. A legacy caller can still inspect a previous
    execution or report a challenge, but cannot start a new effect.
    Key handlers by (project, revision, task) to exclude code from the plan.
    """
    s=apply(db,"status",{"project":data["project"]})
    _authority(s,data)
    tasks={r["id"]:r for r in s["tasks"]}
    name=data["task"]
    handler=handlers.get((data["project"],s["revision"],name))
    if (name not in tasks or tasks[name]["kind"] != "action" or not callable(handler)
            or tasks[name]["state"] not in ("eligible","issued","waiting")):
        raise ValueError("action unavailable or unregistered")
    if tasks[name].get("execution"):
        return dict(started=False,execution=tasks[name]["execution"])
    pending=list(tasks[name]["requires"])
    reviewed={}
    while pending:
        k=pending.pop()
        if k in reviewed:
            continue
        row=tasks[k]
        if row["state"]!="accepted":
            raise ValueError("unverified prerequisite")
        pending.extend(row["requires"])
        snap=refresh(dict(row))
        page=collect(snap, thread=row["thread"], attempt=row["attempt"])
        # Record a newly observed challenge even if this launch is refused.
        response=apply(db,"ingest",dict(project=s["project"], task=k,
                                        attempt=row["attempt"],snapshot=snap))
        if (not confirms(page,snap["thread"]["status"],row["source"])
                or response.get("task",{}).get("state")!="accepted"
                or response["task"].get("delivery_pending")):
            raise ValueError("cannot confirm fresh delivery")
        reviewed[k]=response["task"]
    if not callable(remeasure):
        raise ValueError("new execution requires remeasure(row) to reread independent measurements")
    checked={}
    for k,row in reviewed.items():
        check=remeasure(dict(row))
        if not isinstance(check,dict) or set(check) != {"source","facts"}:
            raise ValueError("remeasure must return independent source and facts")
        verified=apply(db,"verify",dict(data,task=k,attempt=row["attempt"],**check))
        if verified["state"]!="accepted":
            raise ValueError("independent measurements changed")
        checked[k]=_evidence(verified)
    order=apply(db,"release",data)["order"]
    if not _record(db,data,order,"reserved",checked=checked):
        return dict(started=False,order=order["id"])
    try:
        receipt=handler()
        if not isinstance(receipt,dict) or not receipt or len(encode(receipt))>8192:
            raise ValueError("handler must return a bounded receipt")
    except BaseException:
        _record(db,data,order,"uncertain")
        raise
    _record(db,data,order,"finished",receipt=receipt)
    return dict(started=True,order=order["id"],receipt=receipt)
