"""Read-only project feedback from ledger facts and an optional scoped observation."""
import hashlib

from .plan import encode


def _short(value, limit=28):
    line = " ".join(value.split())
    return line if len(line) <= limit else line[:limit-1] + "…"


def _mainline(rows, default):
    """Include all action prerequisites, even when another task is selected."""
    pending = [k for k,r in rows.items() if r.get("kind") == "action"]
    if default in rows:
        pending.append(default)
    main = set()
    while pending:
        k = pending.pop()
        if k in rows and k not in main:
            main.add(k)
            pending.extend(rows[k].get("requires", []))
    return main or set(rows)


def assess(status, observation=None, *, now=None):
    """Return ranked context and at most one new suggestion; never change a gate.

    'seen' can contain the keys already surfaced by the local host. Freshness
    uses completed turns and trusted progress only. The clock is deliberately
    irrelevant: an idle project and a long-running job need no periodic nag.
    """
    rows = {r["id"]:r for r in status.get("tasks", [])}
    main = _mainline(rows, status.get("default_task"))
    obs = observation or {}
    if any(k in obs and obs[k] != status.get(k) for k in ("project", "revision", "epoch")):
        obs = {}
    rank = {"high":0, "medium":1, "low":2}
    items = {}

    def title(task):
        return _short(rows.get(task, {}).get("title") or task or "全项目")

    def impact(task):
        return "high" if task in main or task not in rows else "medium"

    def add(kind, priority, task, sources, message, *, identity=None):
        sources = [s for s in sources if s]
        # Never use the mutable project cursor, observation time or poll number.
        value = [status["project"], status["revision"], kind, task, sources, identity]
        key = kind + "-" + hashlib.sha256(encode(value).encode()).hexdigest()[:24]
        items[key] = dict(kind=kind, priority=priority, task=task, key=key, sources=sources,
                          message=_short(message, 100))

    for run in status.get("uncertain", []):
        task = run["task"]
        order = run["order"]
        add("uncertain", "high", task, [f"#{run['seq']}", "order:"+order],
            f"〔#{run['seq']}〕{title(task)}的订单 {order[:8]} 尚无确定回执。先核对实际结果，避免重跑。")

    for item in reversed(status.get("counters", [])):
        task, seq = item.get("task"), item["seq"]
        add("counter", impact(task), task, [f"#{seq}"],
            f"〔#{seq}〕{title(task)}有未解决的反证。{_short(item['text'])}，需核对前提「{_short(item['premise'])}」。")

    for row in rows.values():
        if row["state"] == "held":
            task = row["id"]
            source = row.get("verification", {}).get("source")
            add("held", impact(task), task, ["task:"+task, row.get("attempt"), row.get("source"), source],
                f"〔任务 {_short(task,16)}〕{title(task)}的证据有冲突。{row.get('question') or '先复核相关前提。'}",
                identity=row.get("reason"))

    for item in reversed(status.get("late_counters", [])):
        task, seq = item["task"], item["seq"]
        add("late_counter", "medium", task, [f"#{seq}"],
            f"〔#{seq}〕{title(task)}收到任期 {item['epoch']} 的迟到反证，待核对影响，当前授权未变。")

    for item in reversed(status.get("decisions_needed", [])):
        seq = item["seq"]
        add("question", "medium", item.get("task"), [f"#{seq}"],
            f"〔#{seq}〕待决定的问题是「{_short(item['text'], 60)}」。")

    for item in status.get("findings", []):
        task, seq = item.get("task"), item["seq"]
        if item.get("needs_review"):
            add("finding_review", "medium", task, [f"#{seq}"],
                f"〔#{seq}〕{title(task)}的原结论需要按当前证据复核。")

    children = {c["thread"]:c for c in obs.get("children", []) if c.get("thread")}
    parent = obs.get("parent") or {}
    live_children = any(c.get("status") in ("running", "waiting") for c in children.values())
    for task, row in rows.items():
        state = row["state"]
        refs = ["task:"+task, row.get("attempt"), row.get("source")]
        label = f"〔任务 {_short(task,16)}〕{title(task)}"
        if row.get("delivery_pending"):
            add("delivery_pending", "medium", task, refs, label+"缺少完整快照，请重新确认原交付。")
        elif state == "reconciling":
            add("reconciling", "medium", task, refs, label+"原工单待核对，勿重派。")
        elif state == "review":
            add("review", "medium", task, refs, label+"已收到报告，等待独立核对原件。")
        elif state == "missing":
            add("missing", "medium", task, refs, label+"缺有效交付，先核对原工单再决定是否改派。")
        elif state == "running" and obs.get("status") == "ok":
            # A parent can finish while an explicitly bound child is still active.
            bound = row.get("thread")
            observed = children.get(bound)
            if bound and bound == parent.get("thread") and not live_children:
                observed = parent
            if observed and observed.get("status") in ("completed", "failed"):
                add("detached", "medium", task, refs + [observed.get("run")],
                    label+"的绑定轮次已结束，账本仍显示执行中。核对回执，勿重复派发。")
            elif not row.get("thread") and parent.get("status") in ("completed", "failed"):
                add("unbound", "medium", task, refs, label+"已领单但未绑定线程，先核对实际派发情况。")

    events = status.get("delegation_events", [])
    if events:
        first = events[0]
        label = {"gap":"有轮次缺口","unknown":"状态未明","failed":"未成功",
                 "completed":"仅确认轮次结束","waiting":"上次在等待","running":"上次在运行"}
        message = {"defer":"已延期，核对重查条件","verify":"另待核验"}.get(
            first["disposition"],"核对交付，勿据此判定完成")
        priority = "medium" if first["disposition"]=="pending" and first["status"] not in (
            "running","waiting") else "low"
        add("delegation",priority,first["task"],[first["key"]],
            f"〔{first['ref']}〕{label[first['status']]}，{message}。共 {len(events)} 项委派待核。",
            identity=sorted((e["key"],e["version"]) for e in events))

    latest = status.get("latest")
    if latest and latest["kind"] in ("finding", "decision", "resolve") and not latest.get("needs_review"):
        seq = latest["seq"]
        label = "结论" if latest["kind"] == "finding" else "决策"
        add("evidence", "medium", latest.get("task"), [f"#{seq}"],
            f"〔#{seq}〕最新{label}为「{_short(latest['text'], 55)}」。")

    if status.get("handoff"):
        epoch = status["epoch"]
        add("handoff", "low", None, [f"epoch:{epoch}"],
            f"〔任期 {epoch}〕主控已交接。{_short(status['handoff']['reason'])}，请对照当前问题接续。")

    if obs.get("status") in ("stale", "unavailable", "degraded"):
        label = {"stale":"观察已过期", "unavailable":"观察暂不可用", "degraded":"观察不完整"}
        state = obs["status"]
        epoch = status["epoch"]
        add("observation", "medium" if status.get("running") else "low", None,
            [f"epoch:{epoch}", "observation:"+state],
            f"〔任期 {epoch}〕{label[state]}，请以账本为准，核对在途工单的最新状态。")

    for item in status.get("candidates", []):
        seq = item["seq"]
        add("candidate", "low", item.get("task"), [f"#{seq}"],
            f"〔#{seq}〕有一条讨论候选待核对，尚未改变项目结论。")

    if status.get("parked"):
        proposal = status["parked"][-1]
        task = proposal["parent"]
        add("proposal", "low", task, ["task:"+task],
            f"〔任务 {_short(task,16)}〕「{_short(proposal['title'])}」仅为局部提案，先看它能否改变当前判断。",
            identity=proposal)

    turns = obs.get("turns_since_update")
    trusted = obs.get("trusted_seq")
    # The host may have recorded new evidence between two observer polls.
    updated = max((latest or {}).get("seq", 0), status.get("evidence_version") or 0)
    if (obs.get("status") == "ok" and type(turns) is int and turns >= 3
            and type(trusted) is int and trusted > 0 and trusted >= updated
            and not status.get("running") and not live_children):
        add("reflection", "low", None, [f"#{trusted}"],
            f"〔#{trusted}〕已有几轮讨论未更新项目依据。若判断有变化，可顺手记下证据和下一步。")

    ordered = sorted(items.values(), key=lambda i:rank[i["priority"]])
    head = ordered[0] if ordered else {}
    seen = set(obs.get("seen", []))
    notify = next((i for i in ordered if i["key"] not in seen), None)
    return dict(goal=status["goal"], question=status["question"], next=status["next"],
                priority=head.get("priority","none"), message=head.get("message",""),
                key=head.get("key"), items=ordered, notify=notify)
