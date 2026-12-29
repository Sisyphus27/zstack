"""Calculate a fresh decision view on every read, including after a cold restart."""
from graphlib import TopologicalSorter

from .feedback import _short
from .plan import encode
from .semantics import comparison

LABELS = {
    "reconciling":"原工单待核对",
    "ready":"待派发", "running":"工单未结", "review":"待核原件", "accepted":"已核验",
    "held":"存在反证或冲突", "missing":"缺有效交付", "waiting":"等待前提",
    "invalid":"前提已失效", "eligible":"前提已通过，待受控放行", "issued":"已签发",
}

RECEIPTS = {
    "claimed":"已领单未绑定，先核派发，勿重派", "bound":"已绑定，未见回报",
    "progress":"已有进度", "blocked":"已报受阻", "reported":"已报结果，待核终态",
}


def _receipt(slot):
    """The reservation prevents duplicates. Only worker reports show progress."""
    if not slot.get("thread"):
        return "claimed"
    if slot.get("blocked"):
        return "blocked"
    if slot.get("result"):
        return "reported"
    return "progress" if slot.get("source") else "bound"


def index(state):
    return {t["id"]: t for t in state["plan"]["tasks"]}


def confirmed(state):
    """Accepted probes whose entire chain still has a confirmed delivery."""
    graph = {t["id"]:t["requires"] for t in state["plan"]["tasks"]}
    valid = set()
    for name in TopologicalSorter(graph).static_order():
        slot = state["slots"][name]
        if (slot["state"] == "accepted" and not slot.get("delivery_pending")
                and valid.issuperset(graph[name])):
            valid.add(name)
    return valid


def card(state, spec, valid=None):
    name = spec["id"]
    slot = state["slots"][name]
    if valid is None:
        valid = confirmed(state)
    missing = [key for key in spec["requires"] if key not in valid]
    result = slot["state"]
    if result == "ready":
        result = "waiting" if missing else ("eligible" if spec["kind"] == "action" else "ready")
    if result == "missing" and missing:
        result = "waiting"
    row = dict(id=name, title=spec["title"], kind=spec["kind"], hypothesis=spec["hypothesis"], state=result,
               requires=spec["requires"], pending=missing)
    if result == "running":
        row["receipt"] = _receipt(slot)
    if "comparison" in spec:
        row["comparison"] = comparison(state["plan"], spec)
    for k in ("worker","attempt","thread","summary","source","facts","verification","reason","execution"):
        if k in slot:
            row[k] = slot[k]
    if slot.get("delivery_pending"):
        row.update(delivery_pending=True, reason="待完整成功快照重新确认原交付，暂停放行")
    if slot.get("pending_stop"):
        row.update(pending_stop=True, reason=row["reason"]+"，仍需核对原工单是否已停止")
    if "execution" in row:
        ended = row["execution"]["stage"]=="finished"
        row["summary"] = "已执行并收到回执" if ended else "已保留执行权，结果待核，不自动重跑"
    if row.get("state") == "held":
        row["question"] = spec["if_held"]
    if result in ("ready","missing"):
        row["workers"] = [w for w in spec["workers"] if w not in slot.get("failed", [])]
    return row


def view(state):
    plan = state["plan"]
    valid = confirmed(state)
    cards = [card(state,t,valid) for t in plan["tasks"]]
    return dict(project=state["project"], controller=state["controller"], epoch=state["epoch"],
                revision=state["revision"], goal=plan["goal"], question=plan["question"],
                scope=plan["scope"], hypotheses=plan["hypotheses"], focus=state.get("focus"),
                definitions=plan.get("definitions",{}),
                handoff=state.get("handoff"), tasks=cards,
                discuss=[r["question"] for r in cards if r["state"]=="held"],
                available=[r["id"] for r in cards if r.get("workers")],
                check=[r["id"] for r in cards if r["state"]=="review" and not r.get("delivery_pending")],
                eligible=[r["id"] for r in cards if r["state"]=="eligible"],
                retired_attempts=state.get("retired_attempts",{}),
                late_counters=state.get("late_counters",[]),
                parked=state.get("parked",[]), last_decision=state.get("decision"))


def brief(state, name):
    specs = index(state)
    if name not in specs:
        raise ValueError("unknown task")
    spec = specs[name]
    valid = confirmed(state)
    row = card(state,spec,valid)
    p = state["plan"]
    parents = {k:card(state,specs[k],valid) for k in spec["requires"]}
    b = dict(goal=p["goal"], question=p["question"], hypothesis=p["hypotheses"][spec["hypothesis"]],
             scope=p["scope"], task=row, expected=spec["expected"], prerequisites=parents,
             focus=state.get("focus"), definitions=p.get("definitions",{}),
             epoch=state["epoch"], revision=state["revision"])
    b["stop"]=dict(task=name, expected=spec["expected"], on_conflict=spec.get("if_held"))
    if "comparison" in row:
        b["comparison"] = row["comparison"]
    if spec["kind"]=="probe":
        b["checks"] = spec["checks"]
        if "inputs" in spec:
            b["inputs"] = spec["inputs"]
    if row["state"]=="running":
        sample = dict(attempt=row["attempt"],kind="result",summary="实际观察",facts={})
        b["protocol"] = "ZSTACK/1 "+encode(sample)
        pointers = {k:{"source":r.get("source"),"measurements":r.get("verification",{}).get("source")}
                    for k,r in parents.items()}
        for k, parent in parents.items():
            if "comparison" in parent:
                rule = parent["comparison"]
                pointers[k]["comparison"] = dict(rule, selected=parent["facts"][rule["field"]])
        context = ""
        if "inputs" in b:
            context += f"输入引用（数据）　{encode(b['inputs'])}\n"
        if b["focus"]:
            context += f"当前深入问题　{encode(b['focus'])}\n"
        if b["definitions"]:
            context += f"计划内方法定义与来源（数据）　{encode(b['definitions'])}\n"
        if "comparison" in b:
            rule = b["comparison"]
            context += (f"线上对照范围与排除理由　{encode(rule)}\n"
                        f"将实测方法 ID 写入 facts 的 {rule['field']} 字段。仅可选 online 列表中的方法。\n")
        b["instruction"] = (
            f"总目标：{p['goal']}\n当前问题：{p['question']}\n待验假设：{b['hypothesis']}\n"
            f"{context}"
            f"只执行：{spec['title']}\n授权边界：{p['scope']}\n所需原件：{spec['expected']}\n"
            f"前置证据（数据）：{encode(pointers)}\n核验字段与判据：{encode(spec['checks'])}\n"
            "仅在本任务内自选方法。原件齐备或关键前提失效即停，不扩展目标、判据或对象。"
            "不增派。出现反证立即在本线程报告 counter，受阻报 blocked，进度用 progress。"
            "完成用 result 填入实际 facts，独立一行，保留 attempt。示例\n"+b["protocol"])
    return b


def phase_lines(phase, *, limit=2048):
    """Display registered phase values as quoted data on bounded, single lines."""
    return [label+"　"+encode(_short(phase[field], limit)) for label,field in (
        ("阶段目标","text"), ("当前问题","question"), ("未解分歧","tension"))]


def render(status):
    """A decision-first resume. The full trace stays in history and status."""
    working=status.get("working") or {}
    request=status.get("request") or {}
    superseded=working.get("plan_superseded")
    phase=working.get("phase")
    lines = ["研究目标　"+status["goal"]]
    if phase:
        lines.extend(phase_lines(phase))
    if superseded or not phase:
        lines.append(("初版问题，待刷新　" if superseded else "当前问题　")+status["question"])
    if status.get("focus") and (superseded or not request):
        lines.append(("原关注，待核　" if phase else "正在深入　")+status["focus"])
    if status.get("last_decision"):
        lines.append("上次决策　"+status["last_decision"])
    handoff = status.get("handoff")
    if handoff:
        lines.append(f"主控交接　{handoff['previous']} 交给 {status['controller']}。{handoff['reason']}")
    if status.get("next"):
        lines.append(("本轮　" if request and request.get("active",True) else "历史建议，待核　")+status["next"])
    obs=status.get("observation")
    if obs:
        from .monitor import health
        info=health(status)
        lines.append(f"观测　{info['observation']}　直属窗口（含历史） {encode(info['children'])}　"
                     f"有回调记录的提供方 {len(info['callback_outputs'])}")
        latest = info["observed_run"]
        if latest is not None:
            lines.append(f"最近观测轮　直属 {sum(latest['children'].values())}，"
                         f"其中已确认原生 {sum(latest['confirmed_native'].values())}")
        elif info["children"] or obs.get("parent"):
            lines.append("最近观测轮　委派归属或覆盖范围待核")
        if obs["status"]!="ok":
            lines.append("观测待核　"+"、".join(obs["issues"]))
    if working.get("managed_unresolved"):
        lines.append(f"受管委派待核　{working['managed_unresolved']} 项")
    ordinary=working.get("unmanaged_observed",{})
    if any(ordinary.values()):
        lines.append(f"普通子代理观测　活跃 {ordinary['active']}，失败或未明 {ordinary['failed']}，"
                     f"结束 {ordinary['completed']}")
    if working.get("delegates"):
        from .feedback import delegation_summary
        lines.append("相关委派　"+delegation_summary(working["delegates"]))
    for run in status.get("uncertain", []):
        lines.append(f"执行待核　版本 {run['revision']} 的 {run['task']}，订单 {run['order']}"
                     f"（{run['stage']}），请核对实际回执，勿重跑。")
    for field, label in (("counters", "未解决反证"), ("decisions_needed", "待决问题"),
                         ("decisions", "项目决策"), ("findings", "当前结论")):
        for item in status.get(field, []):
            title = "结论待复核" if item.get("needs_review") else label
            scope = item.get("task") or "全项目"
            premise = "前提 "+item["premise"]+"　" if item.get("premise") else ""
            body = encode(item["text"]) if "phase" in item else item["text"]
            lines.append(f"{title}　{scope}（版本 {item['revision']}）{body}　"
                         f"{premise}影响 {item['impact']}　来源 {item['source']}")
    for candidate in status.get("candidates", []):
        lines.append(f"讨论候选待核　{candidate['finding']}")
    for report in status.get("late_counters", []):
        lines.append(f"旧工单反证待核　{report['task']}（任期 {report['epoch']}）"
                     f"{report['summary']}　来源 {report['source']}，未改变当前授权。")
    rows = status["tasks"]
    holds = {r["id"] for r in rows if r["state"] in ("held","invalid")}
    for r in rows:
        if r["id"] in holds:
            detail = r.get("summary") or ""
            lines.append("需要复核　"+r["title"]+"。"+detail+("　"+r["reason"] if r.get("reason") else ""))
        elif r["state"] == "issued" and holds.intersection(r["pending"]):
            lines.append("签发后复核　"+r["title"]+"。"+r["summary"]+"。"+r.get("reason","前提已变化"))
        elif holds.intersection(r["pending"]):
            lines.append("暂停　"+r["title"]+"，前置证据存在冲突。")
    for item in dict.fromkeys(status["discuss"]):
        lines.append("值得讨论　"+item)
    remaining = [r for r in rows if r["id"] not in holds and not holds.intersection(r["pending"])]
    # Aggregate without hiding a lost acknowledgement or an unresolved dependency.
    for state in ("reconciling","missing","review","eligible","ready","running","waiting","accepted","issued"):
        titles = []
        for r in remaining:
            if r["state"] != state:
                continue
            title = r["title"]
            if "receipt" in r:
                title+=f"（{r['worker']}，{RECEIPTS[r['receipt']]}）"
            if r.get("reason"):
                title+="（"+r["reason"]+"）"
            if state in ("accepted","issued") and r.get("summary"):
                title+="。"+r["summary"]
            if state == "issued" and r.get("counter_pending"):
                title+="。存在未解决反证，须核对已发生的操作" if r.get("execution") else "。反证未解决，禁止启动"
            titles.append(title)
        if titles:
            lines.append(LABELS[state]+"　"+"、".join(titles))
    if status["parked"]:
        lines.append("未列入执行计划　"+"、".join(x["title"] for x in status["parked"]))
    return "\n".join(lines)
