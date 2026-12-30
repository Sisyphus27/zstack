"""Bounded, declarative task graph. No arbitrary expressions or shell commands."""
import json
import math
import re
from graphlib import TopologicalSorter, CycleError


def encode(obj):
    try:
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8").decode("utf-8")
    except (ValueError, TypeError, RecursionError) as e:
        raise ValueError("invalid JSON value") from e


def text(s, field, limit=2048):
    if not isinstance(s, str) or not s.strip() or len(s) > limit or "\0" in s:
        raise ValueError(f"invalid {field}")
    return s


def key(s):
    if not re.fullmatch(r"[\w][\w.:-]{0,95}", text(s, "identifier")):
        raise ValueError("invalid identifier")
    return s


def project_key(s):
    """A project keeps its actual folder name. Task and worker IDs stay strict."""
    if not re.fullmatch(r"\w[\w.:+ -]{0,95}", text(s, "project")) or s.endswith(" "):
        raise ValueError("invalid project identifier")
    return s


def fields(obj, required, optional=()):
    if not isinstance(obj, dict) or set(required)-obj.keys() or obj.keys()-set(required)-set(optional):
        raise ValueError(f"expected {required}, optional {optional}")


def number(x):
    return type(x) is int or (type(x) is float and math.isfinite(x))


def _definitions(plan):
    if "definitions" not in plan:
        return {}
    methods = plan["definitions"]
    if not isinstance(methods, dict) or not 1 <= len(methods) <= 256:
        raise ValueError("expected 1..256 method definitions")
    for name, entry in methods.items():
        key(name)
        fields(entry, ("meaning","availability","source"))
        text(entry["meaning"], "meaning")
        text(entry["source"], "source")
        if entry["availability"] not in ("online","offline","unknown"):
            raise ValueError("invalid method availability")
    return methods


def _comparison(spec, methods):
    rule = spec["comparison"]
    fields(rule, ("field","candidates"))
    field = key(rule["field"])
    ids = rule["candidates"]
    if (not isinstance(ids, list) or not ids or len(ids) > len(methods)
            or len({key(i) for i in ids}) != len(ids) or any(i not in methods for i in ids)):
        raise ValueError("comparison needs unique, defined candidates")
    online = [i for i in ids if methods[i]["availability"] == "online"]
    if not online:
        raise ValueError("comparison needs an online candidate")
    if field in spec["checks"]:
        op, method = spec["checks"][field]
        if op != "eq" or method not in online:
            raise ValueError("comparison field must identify an eligible online method")


def validate(plan):
    fields(plan, ("goal","question","hypotheses","tasks","scope"), ("definitions",))
    methods = _definitions(plan)
    for k in ("goal","question","scope"):
        text(plan[k], k)
    hyps = plan["hypotheses"]
    if not isinstance(hyps, dict) or not 1 <= len(hyps) <= 64:
        raise ValueError("hypotheses must be a nonempty mapping")
    for h, title in hyps.items():
        key(h)
        text(title, "hypothesis")
    tasks = plan["tasks"]
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 256:
        raise ValueError("expected 1..256 tasks")
    graph = {}
    for t in tasks:
        base = ("id","title","hypothesis","expected","requires","kind")
        extra = ("workers","checks","if_held") if isinstance(t,dict) and t.get("kind") == "probe" else ()
        fields(t, base + extra, ("comparison","inputs") if extra else ())
        name = key(t["id"])
        if name in graph or key(t["hypothesis"]) not in hyps:
            raise ValueError("duplicate task or missing hypothesis")
        text(t["title"], "title")
        text(t["expected"], "expected evidence")
        deps = t["requires"]
        if not isinstance(deps, list) or len({key(x) for x in deps}) != len(deps):
            raise ValueError("invalid dependencies")
        graph[name] = deps
        if t["kind"] == "action":
            if not deps:
                raise ValueError("an action needs evidence prerequisites")
            continue
        if t["kind"] != "probe":
            raise ValueError("unknown task kind")
        workers = t["workers"]
        if (not isinstance(workers, list) or not workers
                or len({key(x) for x in workers}) != len(workers)):
            raise ValueError("invalid authorized workers")
        text(t["if_held"], "scientific follow-up")
        inputs = t.get("inputs", {})
        if not isinstance(inputs, dict) or len(inputs) > 64:
            raise ValueError("expected at most 64 input references")
        for label, reference in inputs.items():
            key(label)
            text(reference, "input reference")
        if not isinstance(t["checks"], dict) or not 1 <= len(t["checks"]) <= 64:
            raise ValueError("probe needs checks")
        for fact, rule in t["checks"].items():
            key(fact)
            if not isinstance(rule, list) or len(rule) != 2:
                raise ValueError("use [operator, target]")
            op, target = rule
            if op == "eq" and (type(target) in (str, bool) or number(target)):
                continue
            if op not in ("gt","ge","lt","le") or not number(target):
                raise ValueError("bad operator or target")
        if "comparison" in t:
            _comparison(t, methods)
    probes = {t["id"] for t in tasks if t["kind"] == "probe"}
    if any(set(dep)-probes for dep in graph.values()):
        raise ValueError("dependencies must be known evidence probes")
    try:
        tuple(TopologicalSorter(graph).static_order())
    except CycleError as e:
        raise ValueError("cyclic dependencies") from e
    if len(encode(plan)) > 262144:
        raise ValueError("plan too large")


def dependents(plan, roots):
    """Include downstream tasks, never siblings which merely share an input."""
    graph = {task["id"]:task["requires"] for task in plan["tasks"]}
    affected = set(roots)
    for name in TopologicalSorter(graph).static_order():
        if affected.intersection(graph[name]):
            affected.add(name)
    return affected


def amendment(previous, plan):
    """Compute a local invalidation without changing the registered actions or authority."""
    validate(plan)
    old = {t["id"]:t for t in previous["tasks"]}
    if (any(previous[k] != plan[k] for k in ("goal","question","scope"))
            or list(old) != [t["id"] for t in plan["tasks"]]
            or previous["hypotheses"].keys() != plan["hypotheses"].keys()):
        raise ValueError("project or task identity changed; use revise")
    changed = set()
    for task in plan["tasks"]:
        name = task["id"]
        prior = old[name]
        different = encode(task) != encode(prior)  # true and 1 are distinct criteria
        if (task["kind"] != prior["kind"] or task.get("workers") != prior.get("workers")
                or (different and task["kind"] == "action")):
            raise ValueError("changing actions or authorized workers requires revise")
        methods = task.get("comparison", {}).get("candidates", [])
        hypothesis = task["hypothesis"]
        if (different or previous["hypotheses"][hypothesis] != plan["hypotheses"][hypothesis]
                or any(previous.get("definitions", {}).get(k) != plan["definitions"][k] for k in methods)):
            changed.add(name)
    if not changed:
        raise ValueError("no task inputs or requirements changed")
    return dependents(plan, changed)


def compare(checks, facts):
    """A typed result. Missing data never counts as negative research evidence."""
    missing, negative = [], []
    for k, (op, target) in checks.items():
        actual = facts.get(k)
        if not (number(actual) and number(target)):
            if op != "eq" or type(actual) is not type(target):
                missing.append(k)
            elif actual != target:
                negative.append(k)
        elif not {"eq":actual == target, "gt":actual > target, "ge":actual >= target,
                  "lt":actual < target, "le":actual <= target}[op]:
            negative.append(k)
    return missing, negative
