"""Apply the same plan-defined method constraints to a brief, claim and independent measurement."""
from .plan import compare


def comparison(plan, spec):
    rule = spec["comparison"]
    field = rule["field"]
    pinned = spec["checks"].get(field)
    online, excluded = [], {}
    for name in rule["candidates"]:
        availability = plan["definitions"][name]["availability"]
        if availability == "offline":
            excluded[name] = "仅离线可用"
        elif availability != "online":
            excluded[name] = "尚未确认线上可用"
        elif pinned and name != pinned[1]:
            excluded[name] = "不符合本任务指定的对照方法"
        else:
            online.append(name)
    return dict(rule, online=online, excluded=excluded)


def assess(plan, spec, facts):
    """An availability flag in the report cannot establish method eligibility."""
    missing, negative = compare(spec["checks"], facts)
    if "comparison" not in spec:
        return missing, negative
    rule = comparison(plan, spec)
    field = rule["field"]
    method = facts.get(field)
    if not isinstance(method, str) or not method.strip():
        if field not in missing:
            missing.append(field)
    elif method not in rule["online"]:
        reason = rule["excluded"].get(method, "不在本任务候选范围")
        if method not in plan["definitions"]:
            reason = "计划中未定义该方法"
        negative.append(f"{field}（{reason}）")
    return missing, negative
