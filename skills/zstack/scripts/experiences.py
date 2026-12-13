"""Local, project-scoped cases and evidence of their use. No network access."""
import hashlib
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

FIELDS = {"summary", "scope", "evidence", "decision", "limit", "source"}
SECRET = re.compile(r"(?i)github_pat_|gh[pousr]_[a-z0-9]{16,}|sk-[\w-]{16,}|-----BEGIN .*PRIVATE KEY|"
                    r"\b(?:password|api[_-]?key|token|secret)\s*[:=]\s*\S+|bearer\s+\S+")


def encode(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()


def key(case):
    body = {k: v for k, v in case.items() if k != "id"}
    return "L" + hashlib.sha256(encode(body)).hexdigest()[:24]


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(encode(obj))
    Path(f.name).replace(path)


def check(obj, required, allowed, *, structured=("on",)):
    if not isinstance(obj, dict) or set(obj) - allowed or not required.issubset(obj):
        raise ValueError("检查字段，必填 " + ", ".join(sorted(required)))
    if any(not isinstance(v, str) or not v.strip() for k, v in obj.items() if k not in structured):
        raise ValueError("请使用非空字符串")
    if SECRET.search(json.dumps(obj, ensure_ascii=False)):
        raise ValueError("请移除疑似凭据再保存")


def projects(data):
    settings = data / "local.json"
    return json.loads(settings.read_bytes()).get("projects", {}) if settings.exists() else {}


def project_root(data, cwd):
    cwd = cwd.resolve()
    mapped = {Path(p).resolve() for p in projects(data).values()}
    for folder in (cwd, *cwd.parents):
        if folder in mapped or (folder / ".git").exists():
            return folder
    return cwd


def records(data):
    # V6 folders, including undelivered records, are now strictly local inputs.
    result = {}
    for folder in ("outbox", "experiences", "private"):
        for path in sorted((data / folder).glob("*.json")):
            result[path.stem] = json.loads(path.read_bytes())
    for old in (data / "cases.json", data / "local-cases.json"):
        if not old.exists():
            continue
        for case in json.loads(old.read_bytes()):
            if case in result.values():
                continue
            rev = key(case)
            if any(c["id"] == case["id"] and not c.get("parents") for c in result.values()):
                case["id"] = rev
            result[rev] = case
    return result


def visible(data, cwd, *, history=False):
    mapping = projects(data)
    groups = {}
    for rev, case in records(data).items():
        scope = case["scope"]
        root = Path(mapping.get(scope, scope))
        if scope != "*" and not (root.is_absolute() and cwd.is_relative_to(root.resolve())):
            continue
        if not history and scope in mapping and case["source"].startswith(scope + "/"):
            case["source"] = root.as_posix() + case["source"][len(scope):]
        groups.setdefault(case["id"], {})[rev] = case
    for versions in groups.values():
        replaced = {p for c in versions.values() for p in c.get("parents", [])}
        heads = versions.keys() - replaced
        for rev, case in versions.items():
            if history or rev in heads:
                yield {**case, "version": rev, "conflict": len(heads) > 1 and rev in heads, "current": rev in heads}


def save(data, cwd, case, parents=()):
    if not isinstance(case, dict):
        raise ValueError("需要一条 JSON 对象")
    parents = sorted(set(parents))
    current = {c["version"]: c for c in visible(data, cwd, history=True)}
    scope = current[parents[0]]["scope"] if parents else project_root(data, cwd).as_posix()
    case = {"scope": scope, **case}
    check(case, FIELDS, FIELDS | {"archived", "on", "cues"})
    tags = case.get("on", [])
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise ValueError("on 应为方法名列表")
    root = Path(projects(data).get(case["scope"], case["scope"]))
    if case["scope"] != "*" and not (root.is_absolute() and cwd.is_relative_to(root.resolve())):
        raise ValueError("请选择当前项目范围，省略 scope 可自动识别")
    if parents:
        first = current[parents[0]]
        if any(current[p]["scope"] != case["scope"] or current[p]["id"] != first["id"] for p in parents):
            raise ValueError("只合并同一范围下同一条经验的版本")
        case.update(parents=parents, id=first["id"])
    rev = key(case)
    case.setdefault("id", rev)
    if rev not in current:
        write(data / "experiences" / (rev + ".json"), case)
    return case["id"], rev


def effect(data, cwd, rev, item):
    fields = {"action", "result", "source", "verdict"}
    check(item, fields, fields)
    if item["verdict"] not in ("有效", "失效", "未决"):
        raise ValueError("verdict 取 有效、失效 或 未决")
    if not any(c["version"] == rev for c in visible(data, cwd, history=True)):
        raise ValueError("当前项目没有该经验版本")
    item = {**item, "scope": project_root(data, cwd).as_posix()}
    write(data / "effects" / rev / (key(item) + ".json"), item)


def effects(data, cwd, rev):
    root = project_root(data, cwd).as_posix()
    for path in sorted((data / "effects" / rev).glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        item = json.loads(path.read_bytes())
        if item["scope"] == root:
            yield item


def terms(text):
    words = re.findall(r"[a-z0-9][a-z0-9_-]*|[\u3400-\u9fff]+", text.lower())
    return {token for word in words for token in (
        [word] if word.isascii() or len(word) < 2 else [word[i:i+2] for i in range(len(word)-1)])}


def relevance(words, main, other, *, exact=False):
    hits = (main | other) & words
    if len(hits) < 2 and not (exact or any(t.isascii() and not t.isdigit() for t in hits)):
        return 0
    return 2 * len(hits & main) + len(hits)


def ranked(cases, query, methods, show_all=False, *, context="", automatic=False):
    # Cues are alternative descriptions of a situation, never routing rules.
    common = terms("没有 为什么 怎么 如何 一下 这个 需要 可以 之前 我们 问题 继续 现在 刚才 还是 "
                   "决定 是否值得 比较 说明 同样")
    wanted, background = terms(query) - common, terms(context) - common
    scored = []
    for case in cases:
        if case.get("archived") and not case["conflict"]:
            continue
        tags = set(case.get("on", []))
        symptoms = terms(case["summary"] + " " + case.get("cues", ""))
        evidence = terms(case["evidence"])
        if automatic and not context:
            # Two overlapping Chinese pairs may be one short word. Require more context
            # or a named term plus another match, without counting the remedy or exceptions.
            hits = wanted & (symptoms | evidence)
            named = any(t.isascii() and not t.isdigit() for t in hits)
            if len(hits) < (2 if named else 3):
                continue
        main = symptoms | terms(" ".join([case["decision"], *tags]))
        other = evidence | terms(case["limit"])
        # A specific new request wins. A short follow-up should not erase the original problem.
        direct = relevance(wanted, main, other, exact=not automatic and len(wanted) == 1)
        related = relevance(background, main, other)
        if show_all or not (query.strip() or context or methods) or tags & methods or direct or related:
            score = (direct, related, bool(tags & methods), case["conflict"], case["scope"] != "*")
            scored.append((score, case))
    return [c for _, c in sorted(scored, key=lambda pair: pair[0], reverse=True)]
