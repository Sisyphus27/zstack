"""Calculate a fresh decision view on every read, including after a cold restart."""
from .plan import encode
from .semantics import comparison

LABELS = {
    "ready":"待派发", "running":"执行中", "review":"待核原件", "accepted":"已核验",
    "held":"存在反证或冲突", "missing":"缺有效交付", "waiting":"等待前提",
    "invalid":"前提已失效", "eligible":"前提已通过，待受控放行", "issued":"已签发",
}


def index(state):
    return {t["id"]: t for t in state["plan"]["tasks"]}


def card(state, spec):
    name = spec["id"]
    slot = state["slots"][name]
    missing = [key for key in spec["requires"] if state["slots"][key]["state"] != "accepted"]
    result = slot["state"]
    if result == "ready":
        result = "waiting" if missing else ("eligible" if spec["kind"] == "action" else "ready")
    if result == "missing" and missing:
        result = "waiting"
    row = dict(id=name, title=spec["title"], hypothesis=spec["hypothesis"], state=result,
               requires=spec["requires"], pending=missing)
    if "comparison" in spec:
        row["comparison"] = comparison(state["plan"], spec)
    for k in ("worker","attempt","thread","summary","source","facts","verification","reason","execution"):
        if k in slot:
            row[k] = slot[k]
    if "execution" in row:
        ended = row["execution"]["stage"]=="finished"
        row["summary"] = "受控执行已返回回执" if ended else "已保留执行权，结果待核，不自动重跑"
    if row.get("state") == "held":
        row["question"] = spec["if_held"]
    if result in ("ready","missing"):
        row["workers"] = [w for w in spec["workers"] if w not in slot.get("failed", [])]
    return row


def view(state):
    plan = state["plan"]
    cards = [card(state,t) for t in plan["tasks"]]
    return dict(project=state["project"], controller=state["controller"], epoch=state["epoch"],
                revision=state["revision"], goal=plan["goal"], question=plan["question"],
                scope=plan["scope"], hypotheses=plan["hypotheses"], focus=state.get("focus"),
                definitions=plan.get("definitions",{}),
                handoff=state.get("handoff"), tasks=cards,
                discuss=[r["question"] for r in cards if r["state"]=="held"],
                available=[r["id"] for r in cards if r.get("workers")],
                check=[r["id"] for r in cards if r["state"]=="review"],
                eligible=[r["id"] for r in cards if r["state"]=="eligible"],
                parked=state.get("parked",[]), last_decision=state.get("decision"))


def brief(state, name):
    specs = index(state)
    if name not in specs:
        raise ValueError("unknown task")
    spec = specs[name]
    row = card(state,spec)
    p = state["plan"]
    parents = {k:card(state,specs[k]) for k in spec["requires"]}
    b = dict(goal=p["goal"], question=p["question"], hypothesis=p["hypotheses"][spec["hypothesis"]],
             scope=p["scope"], task=row, expected=spec["expected"], prerequisites=parents,
             focus=state.get("focus"), definitions=p.get("definitions",{}),
             epoch=state["epoch"], revision=state["revision"])
    if "comparison" in row:
        b["comparison"] = row["comparison"]
    if spec["kind"]=="probe":
        b["checks"] = spec["checks"]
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
            "不增派。出现反证立即在本线程报告 counter，受阻报 blocked，进度用 progress。"
            "完成用 result 填入实际 facts，独立一行，保留 attempt。示例\n"+b["protocol"])
    return b


def render(status):
    """A decision-first resume. The full trace stays in history and status."""
    lines = ["研究目标　"+status["goal"], "当前问题　"+status["question"]]
    if status.get("focus"):
        lines.append("正在深入　"+status["focus"])
    if status.get("last_decision"):
        lines.append("上次决策　"+status["last_decision"])
    rows = status["tasks"]
    holds = {r["id"] for r in rows if r["state"] in ("held","invalid")}
    for r in rows:
        if r["id"] in holds:
            detail = r.get("summary") or ""
            lines.append("需要复核　"+r["title"]+"。"+detail+("　"+r["reason"] if r.get("reason") else ""))
        elif holds.intersection(r["pending"]):
            lines.append("暂停　"+r["title"]+"，前置证据存在冲突。")
    for item in dict.fromkeys(status["discuss"]):
        lines.append("值得讨论　"+item)
    remaining = [r for r in rows if r["id"] not in holds and not holds.intersection(r["pending"])]
    # Aggregate without hiding a lost acknowledgement or an unresolved dependency.
    for state in ("missing","review","eligible","ready","running","waiting","accepted","issued"):
        titles = []
        for r in remaining:
            if r["state"] != state:
                continue
            title = r["title"]
            if r.get("reason"):
                title+="（"+r["reason"]+"）"
            if state in ("accepted","issued") and r.get("summary"):
                title+="。"+r["summary"]
            titles.append(title)
        if titles:
            lines.append(LABELS[state]+"　"+"、".join(titles))
    if status["parked"]:
        lines.append("未列入执行计划　"+"、".join(x["title"] for x in status["parked"]))
    return "\n".join(lines)
